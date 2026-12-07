from __future__ import annotations

import html
import ipaddress
import logging
import re
from html.parser import HTMLParser
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel

logger = logging.getLogger(__name__)

_WHITESPACE_RE = re.compile(r"\s+")
_BOILERPLATE_RE = re.compile(
    r"\b(acceptar totes les galetes|política de cookies|política de privacitat|"
    r"subscriu-te|butlletí diari|tots els drets reservats|segueix-nos a|"
    r"inicia sessió|ja ets subscriptor|comparteix aquesta notícia)\b",
    re.IGNORECASE,
)

_BLOCKED_HOST_SUFFIXES = (".local", ".internal", ".localhost")
_IGNORED_TAGS = frozenset({"script", "style", "noscript", "nav", "footer", "aside", "form", "svg", "iframe"})


class ExtractedArticle(BaseModel):
    url: str
    text: str = ""
    char_count: int = 0
    paragraph_count: int = 0
    fetched_ok: bool = False
    note: str = ""


class _ParagraphHTMLParser(HTMLParser):
    """Extractor lleuger de paràgrafs sense dependències externes obligatòries."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._ignore_depth = 0
        self._in_article = 0
        self._in_p = False
        self._buf: list[str] = []
        self.article_paragraphs: list[str] = []
        self.all_paragraphs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in _IGNORED_TAGS:
            self._ignore_depth += 1
            return
        if self._ignore_depth > 0:
            return
        if t in {"article", "main"}:
            self._in_article += 1
        elif t in {"p", "blockquote"}:
            self._in_p = True
            self._buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in _IGNORED_TAGS:
            if self._ignore_depth > 0:
                self._ignore_depth -= 1
            return
        if self._ignore_depth > 0:
            return
        if t in {"article", "main"}:
            if self._in_article > 0:
                self._in_article -= 1
        elif t in {"p", "blockquote"} and self._in_p:
            self._in_p = False
            cleaned = _WHITESPACE_RE.sub(" ", html.unescape("".join(self._buf))).strip()
            self._buf = []
            if len(cleaned) >= 35 and not _BOILERPLATE_RE.search(cleaned):
                self.all_paragraphs.append(cleaned)
                if self._in_article > 0:
                    self.article_paragraphs.append(cleaned)

    def handle_data(self, data: str) -> None:
        if self._ignore_depth == 0 and self._in_p:
            self._buf.append(data)


def is_safe_public_article_url(url: str) -> bool:
    """Valida que la URL sigui pública HTTP/HTTPS i no apunti a xarxes privades o localhost."""
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return False
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host or host in {"localhost", "0.0.0.0"}:
        return False
    if any(host.endswith(suffix) for suffix in _BLOCKED_HOST_SUFFIXES):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
    except ValueError:
        if "." not in host:
            return False
    return True


def extract_article_text_from_html(raw_html: str, max_chars: int = 6000) -> tuple[str, int]:
    """Extreu els paràgrafs informatius principals d'un HTML de notícia."""
    parser = _ParagraphHTMLParser()
    parser.feed(raw_html or "")
    parser.close()

    candidates = parser.article_paragraphs if len(parser.article_paragraphs) >= 2 else parser.all_paragraphs
    # Deduplica paràgrafs idèntics conservant l'ordre
    unique_paragraphs = list(dict.fromkeys(candidates))

    selected: list[str] = []
    total_len = 0
    for para in unique_paragraphs:
        if total_len + len(para) > max_chars and selected:
            break
        selected.append(para)
        total_len += len(para) + 2

    return "\n\n".join(selected).strip(), len(selected)


async def fetch_article_text(
    url: str,
    *,
    timeout: float = 8.0,
    max_chars: int = 6000,
    client: httpx.AsyncClient | None = None,
) -> ExtractedArticle:
    """Descarrega i extreu el cos públic d'una notícia (sense saltar mai paywalls ni CAPTCHAs)."""
    target = (url or "").strip()
    if not target:
        return ExtractedArticle(url="", fetched_ok=False, note="Sense enllaç original de notícia.")
    if not is_safe_public_article_url(target):
        return ExtractedArticle(
            url=target,
            fetched_ok=False,
            note="Enllaç no elegible per a lectura externa; anàlisi feta sobre el titular i resum.",
        )

    owns_client = client is None
    http = client or httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=True,
        headers={
            "User-Agent": "VerificadorInstitucionalAndorra/1.0 (+https://actualitat-juridica.up.railway.app)",
            "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ca,es;q=0.8,fr;q=0.6",
        },
    )

    try:
        resp = await http.get(target)
        if resp.status_code != 200:
            return ExtractedArticle(
                url=target,
                fetched_ok=False,
                note=f"El mitjà ha retornat HTTP {resp.status_code}; anàlisi feta sobre el titular i resum.",
            )
        ctype = (resp.headers.get("content-type") or "").lower()
        if "html" not in ctype and "xml" not in ctype:
            return ExtractedArticle(
                url=target,
                fetched_ok=False,
                note="L'enllaç no és una pàgina HTML llegible; anàlisi feta sobre el titular i resum.",
            )

        raw_html = resp.text[:450_000]
        text, para_count = extract_article_text_from_html(raw_html, max_chars=max_chars)
        if len(text) < 180:
            return ExtractedArticle(
                url=target,
                text=text,
                char_count=len(text),
                paragraph_count=para_count,
                fetched_ok=False,
                note="No s'ha trobat prou text públic a l'article; anàlisi feta sobre el titular i resum.",
            )

        return ExtractedArticle(
            url=target,
            text=text,
            char_count=len(text),
            paragraph_count=para_count,
            fetched_ok=True,
            note=f"Article complet llegit ({len(text):,} caràcters · {para_count} paràgrafs).".replace(",", "."),
        )
    except Exception as exc:
        logger.debug("No s'ha pogut descarregar l'article %s: %s", target, exc)
        return ExtractedArticle(
            url=target,
            fetched_ok=False,
            note="No s'ha pogut accedir al cos de l'article; anàlisi feta sobre el titular i resum.",
        )
    finally:
        if owns_client:
            await http.aclose()
