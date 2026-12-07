from __future__ import annotations

import asyncio
import hashlib
import html
import json
import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from app.config import Settings, get_settings, load_x_accounts_config
from app.integrations.rssand_client import classify_political_controversy
from app.models.corpus import CollectionKey
from app.models.verification import StatementVerifyRequest, VerificationReport

logger = logging.getLogger(__name__)

_X_STATUS_URL_RE = re.compile(
    r"https?://(?:www\.|mobile\.)?(?:x\.com|twitter\.com|fxtwitter\.com|vxtwitter\.com)/"
    r"(?:(?P<handle>[A-Za-z0-9_]{1,30})|i/web)/status/(?P<tweet_id>\d+)(?:[/?#][^\s]*)?",
    re.IGNORECASE,
)

_HANDLE_MENTION_RE = re.compile(r"^@?([A-Za-z0-9_]{1,30})$")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_TCO_URL_RE = re.compile(r"\s*https?://t\.co/[A-Za-z0-9]+\b")
_WHITESPACE_RE = re.compile(r"\s+")

_X_ROUTINE_GREETING_RE = re.compile(
    r"^\s*(bon dia|bona tarda|bona nit|bon cap de setmana|feliç diada|bon nadal|"
    r"bones festes|moltes felicitats|enhorabona|gràcies a tots|moltes gràcies)\b",
    re.IGNORECASE,
)

_X_CLAIM_ACTION_RE = re.compile(
    r"\b(hem aprovat|hem reduït|hem augmentat|hem invertit|hem creat|garantim|assegurem|"
    r"reduirem|baixarem|pujarem|destinem|destinarem|invertirem|prohibeix|obliga|estableix|"
    r"la llei|el decret|el bopa|el pressupost|el govern|l['’]oposició|mentida|fals|"
    r"no és cert|enganya|amaga|retalla|retallades|rècord|històric|duplicat|triplicat)\b",
    re.IGNORECASE,
)

_X_QUANTITATIVE_RE = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(%|milions|m€|euros|€|mil|anys|mesos|dies|pisos|habitatges|"
    r"places|persones|treballadors|empreses|vots|punts)\b",
    re.IGNORECASE,
)


class XExtractionError(RuntimeError):
    """Error controlat quan no es pot obtenir el text d'una piulada des d'una URL d'X."""


class ParsedXUrl(BaseModel):
    handle: str
    tweet_id: str
    canonical_url: str


class XAccountConfig(BaseModel):
    handle: str
    display_name: str
    role: str = ""
    category: Literal["institucio", "govern", "parlament", "partit", "altre"] = "altre"
    party: str = ""
    enabled: bool = True


class XPostItem(BaseModel):
    post_id: str
    tweet_id: str | None = None
    url: str = ""
    author_handle: str = ""
    author_name: str = ""
    author_role: str = ""
    text: str
    thread_context: str | None = None
    quoted_text: str | None = None
    quoted_author: str | None = None
    published_at: str = ""
    captured_at: str = ""
    origin: Literal["manual", "radar_api", "radar_rss"] = "manual"
    extraction_method: str = "manual_text"
    source_badge: str = "X / Piulada"
    is_monitored_account: bool = False
    is_political_claim: bool = False
    is_verifiable_claim: bool = False
    controversy_score: int = 0
    detected_actors: list[str] = Field(default_factory=list)
    detected_signals: list[str] = Field(default_factory=list)
    extracted_quote: str | None = None


class XInspectRequest(BaseModel):
    url_or_text: str = Field(..., min_length=5, max_length=4000)
    author_handle: str | None = None
    author_name: str | None = None
    thread_context: str | None = None


class XVerifyRequest(BaseModel):
    url_or_text: str = Field(..., min_length=5, max_length=4000)
    author_handle: str | None = None
    author_name: str | None = None
    thread_context: str | None = None
    collections: list[CollectionKey] | None = None
    top_k: int = Field(default=6, ge=2, le=12)
    save_to_radar: bool = True


class XVerifyResponse(BaseModel):
    post: XPostItem
    report: VerificationReport


class XAccountUpsertRequest(BaseModel):
    handle: str = Field(..., min_length=1, max_length=40)
    display_name: str | None = None
    role: str = ""
    category: Literal["institucio", "govern", "parlament", "partit", "altre"] = "altre"
    party: str = ""
    enabled: bool = True


class XRadarScanSummary(BaseModel):
    started_at: str
    finished_at: str
    provider: Literal["x_api_v2", "rss_bridge", "manual_only"]
    status: Literal["ok", "partial", "manual_only", "error"]
    accounts_checked: int = 0
    fetched_posts: int = 0
    new_posts: int = 0
    controversial_posts: int = 0
    message: str = ""
    errors: list[str] = Field(default_factory=list)


class XAccountsStatusResponse(BaseModel):
    provider_mode: Literal["x_api_v2", "rss_bridge", "manual_only"]
    scheduler_enabled: bool
    interval_minutes: int
    is_scanning: bool
    last_scan_at: str | None = None
    next_scan_at: str | None = None
    total_accounts: int
    enabled_accounts: int
    total_posts_captured: int
    controversial_posts_count: int
    last_summary: XRadarScanSummary | None = None
    accounts: list[XAccountConfig] = Field(default_factory=list)


class XPostsResponse(BaseModel):
    provider_mode: Literal["x_api_v2", "rss_bridge", "manual_only"]
    last_scan_at: str | None = None
    total: int
    controversial_count: int
    all_count: int
    monitored_accounts_count: int
    items: list[XPostItem] = Field(default_factory=list)


def normalize_handle(raw: str | None) -> str:
    if not raw:
        return ""
    cleaned = raw.strip().lstrip("@").strip()
    m = _HANDLE_MENTION_RE.match(cleaned)
    return m.group(1) if m else ""


def parse_x_status_url(value: str) -> ParsedXUrl | None:
    """Detecta si el valor conté una URL de piulada d'X / Twitter i n'extreu handle i ID."""
    match = _X_STATUS_URL_RE.search(value.strip())
    if not match:
        return None
    handle = (match.group("handle") or "i").strip()
    tweet_id = match.group("tweet_id").strip()
    if handle.lower() == "i":
        canonical = f"https://x.com/i/web/status/{tweet_id}"
        handle = ""
    else:
        canonical = f"https://x.com/{handle}/status/{tweet_id}"
    return ParsedXUrl(handle=handle, tweet_id=tweet_id, canonical_url=canonical)


def _is_pure_x_url(value: str) -> bool:
    stripped = value.strip()
    if not stripped or "\n" in stripped or " " in stripped:
        return False
    return parse_x_status_url(stripped) is not None


def _clean_tweet_text(raw: str) -> str:
    text = html.unescape(raw or "")
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = _HTML_TAG_RE.sub("", text)
    text = _TCO_URL_RE.sub("", text)
    lines = [_WHITESPACE_RE.sub(" ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln).strip()


def _parse_iso_or_rfc_date(raw: str | None) -> str:
    if not raw:
        return ""
    value = raw.strip()
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc).isoformat()
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return value[:32]


def _parse_oembed_html_text(embed_html: str) -> str:
    match = re.search(r"<p[^>]*>(.*?)</p>", embed_html or "", flags=re.IGNORECASE | re.DOTALL)
    if match:
        return _clean_tweet_text(match.group(1))
    return _clean_tweet_text(embed_html)


def _extract_handle_from_url(url: str | None) -> str:
    if not url:
        return ""
    m = re.search(r"https?://(?:www\.)?(?:x\.com|twitter\.com)/([A-Za-z0-9_]{1,30})", url, re.I)
    if m and m.group(1).lower() not in {"i", "intent", "home", "search"}:
        return m.group(1)
    return ""


async def fetch_tweet_by_url(
    parsed: ParsedXUrl,
    settings: Settings,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Extreu text, autor i context de fil/cita d'una piulada amb cadena de fallback oficial."""
    owns_client = client is None
    http = client or httpx.AsyncClient(
        timeout=15.0,
        follow_redirects=True,
        headers={"User-Agent": "VerificadorAndorra/1.0 (+https://actualitat-juridica.up.railway.app)"},
    )
    errors: list[str] = []

    try:
        # 1) Oficial X API v2 (si hi ha X_BEARER_TOKEN configurat)
        bearer = settings.x_bearer_token.strip()
        if bearer:
            try:
                api_url = f"https://api.x.com/2/tweets/{parsed.tweet_id}"
                resp = await http.get(
                    api_url,
                    headers={"Authorization": f"Bearer {bearer}"},
                    params={
                        "tweet.fields": "created_at,author_id,referenced_tweets,conversation_id,lang,note_tweet",
                        "expansions": "author_id,referenced_tweets.id,referenced_tweets.id.author_id",
                        "user.fields": "name,username",
                    },
                )
                if resp.status_code == 200:
                    payload = resp.json()
                    data = payload.get("data") or {}
                    includes = payload.get("includes") or {}
                    users = {
                        u.get("id"): u
                        for u in (includes.get("users") or [])
                        if isinstance(u, dict) and u.get("id")
                    }
                    ref_tweets = {
                        t.get("id"): t
                        for t in (includes.get("tweets") or [])
                        if isinstance(t, dict) and t.get("id")
                    }
                    author = users.get(data.get("author_id"), {})
                    note_text = (data.get("note_tweet") or {}).get("text")
                    text = _clean_tweet_text(note_text or data.get("text") or "")
                    if text:
                        quoted_text = None
                        quoted_author = None
                        thread_parts: list[str] = []
                        for ref in data.get("referenced_tweets") or []:
                            ref_type = ref.get("type")
                            ref_obj = ref_tweets.get(ref.get("id"))
                            if not ref_obj:
                                continue
                            ref_user = users.get(ref_obj.get("author_id"), {})
                            ref_handle = ref_user.get("username") or ""
                            ref_body = _clean_tweet_text(ref_obj.get("text") or "")
                            if not ref_body:
                                continue
                            if ref_type == "quoted":
                                quoted_text = ref_body
                                quoted_author = f"@{ref_handle}" if ref_handle else ref_user.get("name")
                            elif ref_type == "replied_to":
                                prefix = f"En resposta a @{ref_handle}: " if ref_handle else "En resposta a: "
                                thread_parts.append(f"{prefix}{ref_body}")

                        handle = author.get("username") or parsed.handle
                        return {
                            "tweet_id": parsed.tweet_id,
                            "url": f"https://x.com/{handle}/status/{parsed.tweet_id}" if handle else parsed.canonical_url,
                            "author_handle": handle,
                            "author_name": author.get("name") or (f"@{handle}" if handle else ""),
                            "text": text,
                            "published_at": _parse_iso_or_rfc_date(data.get("created_at")),
                            "quoted_text": quoted_text,
                            "quoted_author": quoted_author,
                            "thread_context": " | ".join(thread_parts) or None,
                            "extraction_method": "x_api_v2",
                        }
                else:
                    errors.append(f"X API v2 HTTP {resp.status_code}")
            except Exception as exc:
                errors.append(f"X API v2: {exc}")

        # 2) FxTwitter API pública (retorna text complet + cita/fil sense claus)
        try:
            fx_handle = parsed.handle or "i"
            fx_url = f"https://api.fxtwitter.com/{fx_handle}/status/{parsed.tweet_id}"
            resp = await http.get(fx_url)
            if resp.status_code == 200:
                payload = resp.json()
                tweet = payload.get("tweet") if isinstance(payload, dict) else None
                if isinstance(tweet, dict) and tweet.get("text"):
                    author = tweet.get("author") or {}
                    handle = author.get("screen_name") or parsed.handle
                    quote = tweet.get("quote") if isinstance(tweet.get("quote"), dict) else None
                    quoted_text = _clean_tweet_text(quote.get("text") or "") if quote else None
                    quoted_author = None
                    if quote and isinstance(quote.get("author"), dict):
                        q_handle = quote["author"].get("screen_name")
                        q_name = quote["author"].get("name")
                        quoted_author = f"{q_name} (@{q_handle})" if q_name and q_handle else (f"@{q_handle}" if q_handle else q_name)
                    replying_to = tweet.get("replying_to")
                    thread_context = f"Resposta en fil a @{replying_to}" if replying_to else None
                    return {
                        "tweet_id": str(tweet.get("id") or parsed.tweet_id),
                        "url": tweet.get("url") or (f"https://x.com/{handle}/status/{parsed.tweet_id}" if handle else parsed.canonical_url),
                        "author_handle": handle,
                        "author_name": author.get("name") or (f"@{handle}" if handle else ""),
                        "text": _clean_tweet_text(tweet.get("text") or ""),
                        "published_at": _parse_iso_or_rfc_date(tweet.get("created_at")),
                        "quoted_text": quoted_text or None,
                        "quoted_author": quoted_author,
                        "thread_context": thread_context,
                        "extraction_method": "fxtwitter",
                    }
            else:
                errors.append(f"fxtwitter HTTP {resp.status_code}")
        except Exception as exc:
            errors.append(f"fxtwitter: {exc}")

        # 3) Oficial X / Twitter oEmbed (públic i documentat)
        try:
            oembed_resp = await http.get(
                "https://publish.twitter.com/oembed",
                params={"url": parsed.canonical_url, "omit_script": "true", "dnt": "true"},
            )
            if oembed_resp.status_code == 200:
                payload = oembed_resp.json()
                text = _parse_oembed_html_text(payload.get("html") or "")
                if text:
                    handle = parsed.handle or _extract_handle_from_url(payload.get("author_url"))
                    return {
                        "tweet_id": parsed.tweet_id,
                        "url": payload.get("url") or parsed.canonical_url,
                        "author_handle": handle,
                        "author_name": payload.get("author_name") or (f"@{handle}" if handle else ""),
                        "text": text,
                        "published_at": "",
                        "quoted_text": None,
                        "quoted_author": None,
                        "thread_context": None,
                        "extraction_method": "twitter_oembed",
                    }
            else:
                errors.append(f"oEmbed HTTP {oembed_resp.status_code}")
        except Exception as exc:
            errors.append(f"oEmbed: {exc}")

        detail_suffix = f" ({'; '.join(errors[:2])})" if errors else ""
        raise XExtractionError(
            "No s'ha pogut llegir automàticament la piulada des de la URL d'X"
            f"{detail_suffix}. Enganxa directament el text de la piulada al mateix camp per auditar-la."
        )
    finally:
        if owns_client:
            await http.aclose()


def assess_x_post(
    *,
    text: str,
    author_handle: str = "",
    author_name: str = "",
    thread_context: str | None = None,
    quoted_text: str | None = None,
    monitored_account: XAccountConfig | None = None,
) -> dict[str, Any]:
    """Avalua si una piulada conté afirmacions polítiques controvertides o fets contrastables."""
    cleaned_text = _clean_tweet_text(text)
    content_snippet = " ".join(
        part for part in [quoted_text or "", thread_context or ""] if part
    ).strip()
    content_only = f"{cleaned_text} {content_snippet}".strip()

    base = classify_political_controversy(
        title=cleaned_text,
        snippet=content_snippet,
        source_id=f"x:{author_handle.lower()}" if author_handle else "x",
        is_press=True,
    )

    score = base.score
    actors = list(base.detected_actors)
    signals = list(base.detected_signals)

    if monitored_account is not None:
        actor_label = monitored_account.party or monitored_account.display_name
        if actor_label and actor_label not in actors:
            actors.insert(0, actor_label)

    has_quant = bool(_X_QUANTITATIVE_RE.search(content_only))
    has_action_claim = bool(_X_CLAIM_ACTION_RE.search(content_only))
    is_routine_greeting = bool(_X_ROUTINE_GREETING_RE.search(cleaned_text)) and not (
        has_quant or has_action_claim or base.score >= 25
    )

    if is_routine_greeting:
        return {
            "is_political_claim": False,
            "is_verifiable_claim": False,
            "controversy_score": 0,
            "detected_actors": actors[:4],
            "detected_signals": [],
            "extracted_quote": None,
        }

    if monitored_account is not None:
        score += 22
        if "Compte polític/institucional monitoritzat" not in signals:
            signals.append("Compte polític/institucional monitoritzat")

    if has_quant:
        score += 18
        if "Dada quantitativa o xifra verificable" not in signals:
            signals.append("Dada quantitativa o xifra verificable")

    if has_action_claim:
        score += 18
        if "Afirmació de gestió, promesa o norma contrastable" not in signals:
            signals.append("Afirmació de gestió, promesa o norma contrastable")

    if quoted_text:
        score += 8
        if "Rèplica o cita d'una altra piulada" not in signals:
            signals.append("Rèplica o cita d'una altra piulada")

    score = min(score, 100)
    is_verifiable = bool(
        has_quant
        or has_action_claim
        or base.score >= 45
        or (monitored_account is not None and score >= 45)
    )
    is_political_claim = bool(
        base.eligible
        or (monitored_account is not None and (has_quant or has_action_claim or score >= 50))
        or (bool(actors) and (has_quant or has_action_claim) and score >= 48)
        or (has_quant and has_action_claim and score >= 52)
    )

    return {
        "is_political_claim": is_political_claim,
        "is_verifiable_claim": is_verifiable,
        "controversy_score": score,
        "detected_actors": actors[:4],
        "detected_signals": signals[:4],
        "extracted_quote": base.extracted_quote,
    }


def build_statement_from_x_post(
    post: XPostItem,
    collections: list[CollectionKey] | None = None,
    top_k: int = 6,
) -> StatementVerifyRequest:
    """Converteix una piulada d'X (amb context de fil/cita) en petició del FactCheckPipeline."""
    statement = post.text.strip()
    if len(statement) < 8:
        statement = f"Piulada de @{post.author_handle or 'compte X'}: {statement}"

    if post.author_name and post.author_handle:
        speaker = f"{post.author_name} (@{post.author_handle})"
    elif post.author_handle:
        speaker = f"@{post.author_handle}"
    elif post.author_name:
        speaker = post.author_name
    elif post.detected_actors:
        speaker = post.detected_actors[0]
    else:
        speaker = "Compte d'X (Twitter)"

    context_parts = ["Font: X / Piulada"]
    if post.author_role:
        context_parts.append(f"Càrrec: {post.author_role}")
    if post.published_at:
        context_parts.append(f"Data: {post.published_at[:10]}")
    if post.url:
        context_parts.append(f"URL: {post.url}")
    if post.quoted_text:
        q_prefix = f"Piulada citada ({post.quoted_author}): " if post.quoted_author else "Piulada citada: "
        context_parts.append(f"{q_prefix}{post.quoted_text[:320]}")
    if post.thread_context:
        context_parts.append(f"Context del fil: {post.thread_context[:360]}")

    return StatementVerifyRequest(
        statement=statement[:3800],
        speaker=speaker,
        context=" | ".join(context_parts),
        collections=collections,
        top_k=top_k,
    )


def _post_id_for(tweet_id: str | None, author_handle: str, text: str) -> str:
    if tweet_id:
        return f"x-{tweet_id}"
    digest = hashlib.sha1(f"{author_handle.lower()}|{text.strip().lower()}".encode("utf-8")).hexdigest()[:14]
    return f"x-txt-{digest}"


class XRadarService:
    """Gestiona la llista de comptes monitoritzats d'X, la captura de piulades i el radar periòdic."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.state_path = Path(self.settings.x_radar_state_path)
        self._lock = asyncio.Lock()
        self._scheduler_task: asyncio.Task[None] | None = None
        self._is_scanning = False
        self._next_scan_at: datetime | None = None
        self._state = self._load_state()

    @property
    def provider_mode(self) -> Literal["x_api_v2", "rss_bridge", "manual_only"]:
        if self.settings.x_bearer_token.strip():
            return "x_api_v2"
        if self.settings.x_rss_bridge_url.strip():
            return "rss_bridge"
        return "manual_only"

    def _default_accounts(self) -> list[XAccountConfig]:
        out: list[XAccountConfig] = []
        for raw in load_x_accounts_config():
            handle = normalize_handle(str(raw.get("handle", "")))
            if not handle:
                continue
            out.append(
                XAccountConfig(
                    handle=handle,
                    display_name=str(raw.get("display_name") or f"@{handle}"),
                    role=str(raw.get("role") or ""),
                    category=raw.get("category") if raw.get("category") in {"institucio", "govern", "parlament", "partit", "altre"} else "altre",
                    party=str(raw.get("party") or ""),
                    enabled=bool(raw.get("enabled", True)),
                )
            )
        return out

    def _load_state(self) -> dict[str, Any]:
        default_state: dict[str, Any] = {
            "custom_accounts": {},
            "posts": {},
            "last_scan_at": None,
            "last_summary": None,
        }
        if not self.state_path.exists():
            return default_state
        try:
            with self.state_path.open("r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                default_state.update(loaded)
        except Exception as exc:
            logger.warning("No s'ha pogut carregar l'estat del Radar d'X (%s): %s", self.state_path, exc)
        return default_state

    def _save_state(self) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            # Limita a les 250 piulades més recents
            posts = self._state.get("posts") or {}
            if isinstance(posts, dict) and len(posts) > 250:
                ordered = sorted(
                    posts.items(),
                    key=lambda kv: (
                        str(kv[1].get("published_at") or ""),
                        str(kv[1].get("captured_at") or ""),
                    ),
                    reverse=True,
                )[:250]
                self._state["posts"] = dict(ordered)
            tmp_path = self.state_path.with_suffix(".tmp")
            with tmp_path.open("w", encoding="utf-8") as fh:
                json.dump(self._state, fh, ensure_ascii=False, indent=2)
            tmp_path.replace(self.state_path)
        except Exception as exc:
            logger.warning("No s'ha pogut desar l'estat del Radar d'X: %s", exc)

    def list_accounts(self) -> list[XAccountConfig]:
        merged: dict[str, XAccountConfig] = {
            acc.handle.lower(): acc for acc in self._default_accounts()
        }
        custom = self._state.get("custom_accounts") or {}
        if isinstance(custom, dict):
            for key, raw in custom.items():
                if not isinstance(raw, dict):
                    continue
                try:
                    acc = XAccountConfig.model_validate(raw)
                    merged[acc.handle.lower()] = acc
                except Exception:
                    continue
        return list(merged.values())

    def get_account_by_handle(self, handle: str | None) -> XAccountConfig | None:
        norm = normalize_handle(handle).lower()
        if not norm:
            return None
        for acc in self.list_accounts():
            if acc.handle.lower() == norm:
                return acc
        return None

    def upsert_account(self, req: XAccountUpsertRequest) -> XAccountConfig:
        handle = normalize_handle(req.handle)
        if not handle:
            raise ValueError("El nom de compte d'X no és vàlid (exemple: @XavierEspot).")
        existing = self.get_account_by_handle(handle)
        account = XAccountConfig(
            handle=handle,
            display_name=(req.display_name or (existing.display_name if existing else f"@{handle}")).strip(),
            role=req.role.strip() or (existing.role if existing else ""),
            category=req.category if req.category != "altre" or not existing else existing.category,
            party=req.party.strip() or (existing.party if existing else ""),
            enabled=req.enabled,
        )
        custom = self._state.setdefault("custom_accounts", {})
        custom[handle.lower()] = account.model_dump()
        self._save_state()
        return account

    def _build_post_item(
        self,
        *,
        text: str,
        tweet_id: str | None = None,
        url: str = "",
        author_handle: str = "",
        author_name: str = "",
        published_at: str = "",
        thread_context: str | None = None,
        quoted_text: str | None = None,
        quoted_author: str | None = None,
        origin: Literal["manual", "radar_api", "radar_rss"] = "manual",
        extraction_method: str = "manual_text",
    ) -> XPostItem:
        clean_handle = normalize_handle(author_handle)
        monitored = self.get_account_by_handle(clean_handle)
        resolved_name = (
            author_name.strip()
            or (monitored.display_name if monitored else "")
            or (f"@{clean_handle}" if clean_handle else "Compte d'X")
        )
        resolved_role = monitored.role if monitored else ""
        cleaned_text = _clean_tweet_text(text)

        assessment = assess_x_post(
            text=cleaned_text,
            author_handle=clean_handle,
            author_name=resolved_name,
            thread_context=thread_context,
            quoted_text=quoted_text,
            monitored_account=monitored,
        )
        now_iso = datetime.now(timezone.utc).isoformat()
        return XPostItem(
            post_id=_post_id_for(tweet_id, clean_handle, cleaned_text),
            tweet_id=tweet_id,
            url=url,
            author_handle=clean_handle,
            author_name=resolved_name,
            author_role=resolved_role,
            text=cleaned_text,
            thread_context=thread_context.strip() if thread_context and thread_context.strip() else None,
            quoted_text=quoted_text.strip() if quoted_text and quoted_text.strip() else None,
            quoted_author=quoted_author.strip() if quoted_author and quoted_author.strip() else None,
            published_at=published_at or now_iso,
            captured_at=now_iso,
            origin=origin,
            extraction_method=extraction_method,
            source_badge="X / Piulada",
            is_monitored_account=monitored is not None,
            **assessment,
        )

    async def inspect_input(
        self,
        req: XInspectRequest,
        client: httpx.AsyncClient | None = None,
    ) -> XPostItem:
        raw_input = req.url_or_text.strip()
        parsed = parse_x_status_url(raw_input)

        if _is_pure_x_url(raw_input) and parsed is not None:
            extracted = await fetch_tweet_by_url(parsed, self.settings, client=client)
            combined_thread = " | ".join(
                p
                for p in [
                    extracted.get("thread_context"),
                    req.thread_context.strip() if req.thread_context else "",
                ]
                if p
            )
            return self._build_post_item(
                text=extracted["text"],
                tweet_id=extracted.get("tweet_id"),
                url=extracted.get("url") or parsed.canonical_url,
                author_handle=req.author_handle or extracted.get("author_handle") or "",
                author_name=req.author_name or extracted.get("author_name") or "",
                published_at=extracted.get("published_at") or "",
                thread_context=combined_thread or None,
                quoted_text=extracted.get("quoted_text"),
                quoted_author=extracted.get("quoted_author"),
                origin="manual",
                extraction_method=extracted.get("extraction_method") or "url",
            )

        # Text enganxat manualment (pot incloure opcionalment una URL d'X incrustada)
        inline_url = parsed.canonical_url if parsed else ""
        inline_handle = (parsed.handle if parsed else "")
        inline_tweet_id = parsed.tweet_id if parsed else None
        cleaned_body = _X_STATUS_URL_RE.sub("", raw_input).strip() if parsed else raw_input
        if not cleaned_body:
            cleaned_body = raw_input

        return self._build_post_item(
            text=cleaned_body,
            tweet_id=inline_tweet_id,
            url=inline_url,
            author_handle=req.author_handle or inline_handle,
            author_name=req.author_name or "",
            thread_context=req.thread_context,
            origin="manual",
            extraction_method="manual_text",
        )

    def record_post(self, post: XPostItem) -> bool:
        posts = self._state.setdefault("posts", {})
        is_new = post.post_id not in posts
        posts[post.post_id] = post.model_dump()
        self._save_state()
        return is_new

    def _all_stored_posts(self) -> list[XPostItem]:
        posts = self._state.get("posts") or {}
        items: list[XPostItem] = []
        if isinstance(posts, dict):
            for raw in posts.values():
                if not isinstance(raw, dict):
                    continue
                try:
                    items.append(XPostItem.model_validate(raw))
                except Exception:
                    continue
        items.sort(
            key=lambda p: (
                p.published_at or p.captured_at or "",
                p.controversy_score,
            ),
            reverse=True,
        )
        return items

    def list_posts(
        self,
        *,
        kind: Literal["controversial", "all"] = "controversial",
        handle: str | None = None,
        query: str | None = None,
        limit: int = 40,
    ) -> XPostsResponse:
        all_items = self._all_stored_posts()
        controversial_items = [p for p in all_items if p.is_political_claim]

        filtered = controversial_items if kind == "controversial" else all_items
        if kind == "controversial":
            filtered = sorted(
                filtered,
                key=lambda p: (p.controversy_score, p.published_at or p.captured_at),
                reverse=True,
            )

        norm_handle = normalize_handle(handle).lower()
        if norm_handle:
            filtered = [p for p in filtered if p.author_handle.lower() == norm_handle]

        if query and query.strip():
            q_lc = query.strip().lower()
            filtered = [
                p
                for p in filtered
                if q_lc in p.text.lower()
                or q_lc in p.author_handle.lower()
                or q_lc in p.author_name.lower()
                or any(q_lc in a.lower() for a in p.detected_actors)
            ]

        enabled_accounts = [a for a in self.list_accounts() if a.enabled]
        return XPostsResponse(
            provider_mode=self.provider_mode,
            last_scan_at=self._state.get("last_scan_at"),
            total=len(filtered),
            controversial_count=len(controversial_items),
            all_count=len(all_items),
            monitored_accounts_count=len(enabled_accounts),
            items=filtered[:limit],
        )

    def get_status(self) -> XAccountsStatusResponse:
        accounts = self.list_accounts()
        all_items = self._all_stored_posts()
        controversial_count = sum(1 for p in all_items if p.is_political_claim)
        last_summary_raw = self._state.get("last_summary")
        last_summary = None
        if isinstance(last_summary_raw, dict):
            try:
                last_summary = XRadarScanSummary.model_validate(last_summary_raw)
            except Exception:
                last_summary = None

        return XAccountsStatusResponse(
            provider_mode=self.provider_mode,
            scheduler_enabled=bool(self.settings.x_radar_enabled and self.provider_mode != "manual_only"),
            interval_minutes=self.settings.x_radar_interval_minutes,
            is_scanning=self._is_scanning,
            last_scan_at=self._state.get("last_scan_at"),
            next_scan_at=self._next_scan_at.isoformat() if self._next_scan_at else None,
            total_accounts=len(accounts),
            enabled_accounts=sum(1 for a in accounts if a.enabled),
            total_posts_captured=len(all_items),
            controversial_posts_count=controversial_count,
            last_summary=last_summary,
            accounts=accounts,
        )

    async def _scan_via_x_api(
        self,
        accounts: list[XAccountConfig],
        max_per_batch: int,
        client: httpx.AsyncClient,
    ) -> tuple[list[XPostItem], list[str]]:
        bearer = self.settings.x_bearer_token.strip()
        headers = {"Authorization": f"Bearer {bearer}"}
        batches: list[list[str]] = []
        current: list[str] = []
        current_len = 0
        for acc in accounts:
            token = f"from:{acc.handle}"
            added_len = len(token) + (4 if current else 0)
            if current and current_len + added_len > 420:
                batches.append(current)
                current = [token]
                current_len = len(token)
            else:
                current.append(token)
                current_len += added_len
        if current:
            batches.append(current)

        collected: list[XPostItem] = []
        errors: list[str] = []
        for batch in batches:
            query = f"({' OR '.join(batch)}) -is:retweet"
            try:
                resp = await client.get(
                    "https://api.x.com/2/tweets/search/recent",
                    headers=headers,
                    params={
                        "query": query,
                        "max_results": str(max(10, min(max_per_batch, 50))),
                        "tweet.fields": "created_at,author_id,referenced_tweets,note_tweet",
                        "expansions": "author_id,referenced_tweets.id,referenced_tweets.id.author_id",
                        "user.fields": "name,username",
                    },
                )
                if resp.status_code != 200:
                    errors.append(f"X API v2 HTTP {resp.status_code}: {resp.text[:160]}")
                    continue
                payload = resp.json()
                includes = payload.get("includes") or {}
                users = {
                    u.get("id"): u
                    for u in (includes.get("users") or [])
                    if isinstance(u, dict) and u.get("id")
                }
                ref_tweets = {
                    t.get("id"): t
                    for t in (includes.get("tweets") or [])
                    if isinstance(t, dict) and t.get("id")
                }
                for raw in payload.get("data") or []:
                    if not isinstance(raw, dict):
                        continue
                    tweet_id = str(raw.get("id") or "")
                    author = users.get(raw.get("author_id"), {})
                    handle = author.get("username") or ""
                    note_text = (raw.get("note_tweet") or {}).get("text")
                    body = note_text or raw.get("text") or ""
                    if not body.strip():
                        continue
                    quoted_text = None
                    quoted_author = None
                    for ref in raw.get("referenced_tweets") or []:
                        if ref.get("type") == "quoted":
                            ref_obj = ref_tweets.get(ref.get("id"))
                            if ref_obj:
                                quoted_text = _clean_tweet_text(ref_obj.get("text") or "")
                                ref_user = users.get(ref_obj.get("author_id"), {})
                                if ref_user.get("username"):
                                    quoted_author = f"@{ref_user['username']}"
                    collected.append(
                        self._build_post_item(
                            text=body,
                            tweet_id=tweet_id or None,
                            url=f"https://x.com/{handle}/status/{tweet_id}" if handle and tweet_id else "",
                            author_handle=handle,
                            author_name=author.get("name") or "",
                            published_at=_parse_iso_or_rfc_date(raw.get("created_at")),
                            quoted_text=quoted_text,
                            quoted_author=quoted_author,
                            origin="radar_api",
                            extraction_method="x_api_v2",
                        )
                    )
            except Exception as exc:
                errors.append(f"Error consultant X API v2: {exc}")
        return collected, errors

    def _build_rss_url(self, handle: str) -> str:
        template = self.settings.x_rss_bridge_url.strip()
        if "{handle}" in template:
            return template.replace("{handle}", handle)
        return f"{template.rstrip('/')}/{handle}/rss"

    def _parse_rss_feed(self, xml_text: str, account: XAccountConfig, max_items: int) -> list[XPostItem]:
        root = ET.fromstring(xml_text)
        posts: list[XPostItem] = []

        # RSS 2.0 (<item>) o Atom (<entry>)
        items = root.findall(".//item")
        if not items:
            items = root.findall(".//{http://www.w3.org/2005/Atom}entry")

        for entry in items[:max_items]:
            title = (
                entry.findtext("title")
                or entry.findtext("{http://www.w3.org/2005/Atom}title")
                or ""
            )
            desc = (
                entry.findtext("description")
                or entry.findtext("{http://www.w3.org/2005/Atom}summary")
                or entry.findtext("{http://www.w3.org/2005/Atom}content")
                or ""
            )
            link = entry.findtext("link") or ""
            if not link:
                link_el = entry.find("{http://www.w3.org/2005/Atom}link")
                if link_el is not None:
                    link = link_el.attrib.get("href", "")
            pub_date = (
                entry.findtext("pubDate")
                or entry.findtext("{http://www.w3.org/2005/Atom}published")
                or entry.findtext("{http://www.w3.org/2005/Atom}updated")
                or ""
            )

            clean_title = _clean_tweet_text(title)
            clean_desc = _clean_tweet_text(desc)
            text = clean_desc if len(clean_desc) >= len(clean_title) else clean_title
            if not text or text.startswith("RT by ") or text.startswith("RT @"):
                continue

            parsed = parse_x_status_url(link)
            canonical = parsed.canonical_url if parsed else link.strip()
            tweet_id = parsed.tweet_id if parsed else None
            posts.append(
                self._build_post_item(
                    text=text,
                    tweet_id=tweet_id,
                    url=canonical,
                    author_handle=account.handle,
                    author_name=account.display_name,
                    published_at=_parse_iso_or_rfc_date(pub_date),
                    origin="radar_rss",
                    extraction_method="rss_bridge",
                )
            )
        return posts

    async def _scan_via_rss_bridge(
        self,
        accounts: list[XAccountConfig],
        max_per_account: int,
        client: httpx.AsyncClient,
    ) -> tuple[list[XPostItem], list[str]]:
        collected: list[XPostItem] = []
        errors: list[str] = []
        for acc in accounts:
            feed_url = self._build_rss_url(acc.handle)
            try:
                resp = await client.get(feed_url)
                if resp.status_code != 200:
                    errors.append(f"@{acc.handle}: HTTP {resp.status_code}")
                    continue
                collected.extend(self._parse_rss_feed(resp.text, acc, max_items=max_per_account))
            except Exception as exc:
                errors.append(f"@{acc.handle}: {exc}")
        return collected, errors

    async def scan_watchlist(
        self,
        *,
        max_per_account: int = 8,
        client: httpx.AsyncClient | None = None,
    ) -> XRadarScanSummary:
        async with self._lock:
            self._is_scanning = True
            started_at = datetime.now(timezone.utc).isoformat()
            provider = self.provider_mode
            enabled_accounts = [a for a in self.list_accounts() if a.enabled]

            try:
                if provider == "manual_only":
                    summary = XRadarScanSummary(
                        started_at=started_at,
                        finished_at=datetime.now(timezone.utc).isoformat(),
                        provider="manual_only",
                        status="manual_only",
                        accounts_checked=len(enabled_accounts),
                        fetched_posts=0,
                        new_posts=0,
                        controversial_posts=sum(
                            1 for p in self._all_stored_posts() if p.is_political_claim
                        ),
                        message=(
                            "Mode manual actiu: configura X_BEARER_TOKEN (API oficial d'X v2) o "
                            "X_RSS_BRIDGE_URL per escanejar automàticament els comptes monitoritzats. "
                            "Totes les piulades que validis manualment s'afegeixen igualment al Radar d'X."
                        ),
                    )
                    self._state["last_summary"] = summary.model_dump()
                    self._save_state()
                    return summary

                owns_client = client is None
                http = client or httpx.AsyncClient(
                    timeout=20.0,
                    follow_redirects=True,
                    headers={"User-Agent": "VerificadorAndorra-XRadar/1.0"},
                )
                try:
                    if provider == "x_api_v2":
                        fetched, errors = await self._scan_via_x_api(
                            enabled_accounts, max_per_batch=max(10, max_per_account * 3), client=http
                        )
                    else:
                        fetched, errors = await self._scan_via_rss_bridge(
                            enabled_accounts, max_per_account=max_per_account, client=http
                        )
                finally:
                    if owns_client:
                        await http.aclose()

                new_count = 0
                controversial_new = 0
                posts_map = self._state.setdefault("posts", {})
                for post in fetched:
                    if post.post_id not in posts_map:
                        new_count += 1
                    if post.is_political_claim:
                        controversial_new += 1
                    posts_map[post.post_id] = post.model_dump()

                finished_at = datetime.now(timezone.utc).isoformat()
                status: Literal["ok", "partial", "error"]
                if errors and not fetched:
                    status = "error"
                elif errors:
                    status = "partial"
                else:
                    status = "ok"

                summary = XRadarScanSummary(
                    started_at=started_at,
                    finished_at=finished_at,
                    provider=provider,
                    status=status,
                    accounts_checked=len(enabled_accounts),
                    fetched_posts=len(fetched),
                    new_posts=new_count,
                    controversial_posts=controversial_new,
                    message=(
                        f"Escaneig completat via {provider}: {len(fetched)} piulades llegides "
                        f"({controversial_new} declaracions controvertides)."
                    ),
                    errors=errors[:10],
                )
                self._state["last_scan_at"] = finished_at
                self._state["last_summary"] = summary.model_dump()
                self._save_state()
                return summary
            finally:
                self._is_scanning = False

    def start_scheduler(self) -> None:
        if not self.settings.x_radar_enabled or self.provider_mode == "manual_only":
            return
        if self._scheduler_task is not None and not self._scheduler_task.done():
            return
        self._scheduler_task = asyncio.create_task(self._scheduler_loop(), name="x-radar-scheduler")

    async def stop_scheduler(self) -> None:
        if self._scheduler_task is not None:
            self._scheduler_task.cancel()
            try:
                await self._scheduler_task
            except asyncio.CancelledError:
                pass
            self._scheduler_task = None
            self._next_scan_at = None

    async def _scheduler_loop(self) -> None:
        delay = max(5, self.settings.x_radar_startup_delay_seconds)
        self._next_scan_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
        await asyncio.sleep(delay)
        interval_sec = max(300, self.settings.x_radar_interval_minutes * 60)
        while True:
            try:
                await self.scan_watchlist()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Error al cicle periòdic del Radar d'X: %s", exc)
            self._next_scan_at = datetime.now(timezone.utc) + timedelta(seconds=interval_sec)
            await asyncio.sleep(interval_sec)


@lru_cache(maxsize=1)
def get_x_radar_service() -> XRadarService:
    return XRadarService()
