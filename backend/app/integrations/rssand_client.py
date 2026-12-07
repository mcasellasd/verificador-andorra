from __future__ import annotations

import hashlib
import html
import re
from datetime import date, datetime
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from app.corpus.ingestion import ingest_document
from app.corpus.qdrant_store import CorpusStore
from app.models.corpus import CollectionKey, OfficialDocumentInput
from app.models.verification import StatementVerifyRequest

PRESS_SOURCE_IDS = frozenset(
    {
        "bondia",
        "elperiodic",
        "andorraara",
        "altaveu",
        "digitalandorra",
    }
)

OFFICIAL_SOURCE_TO_AGENCY: dict[str, str] = {
    "govern": "Govern d'Andorra",
    "afa": "AFA",
    "apda": "APDA",
    "justicia_ad": "Consell Superior de la Justícia",
    "anc_ad": "ANC-AD",
    "andorra_ue": "Andorra–UE",
}

_EXCLUDED_ROUTINE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(morabanc|fc andorra|preeuropeu|sub-19|sub-21|campionat|lliga|partit|derrota|victòria|"
        r"caam|esquí|cursa|tennis|bàsquet|futbol|atletisme|medalla|podi)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(atropellament|accident de trànsit|retencions|talls de trànsit|neu|meteorologia|previsió del temps|"
        r"concert|teatre|cinema|festival|exposició|espectacle|voluminosos|reciclatge|"
        r"prevenció de residus|pirates informàtics|hackeig|filtració de dades|tsmc|gootloader)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(senat d['’]erc|erc per lleida|generalitat de catalunya|congreso de los diputados|"
        r"govern espanyol|pedro sánchez|hitler|donald trump)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(licita un acord marc|campanya del comú .* per acabar amb|s['’]ha reunit amb la nova junta|"
        r"aborda amb el col·legi oficial|obre convocatòria per a dues noves places)\b",
        re.IGNORECASE,
    ),
)

_POLITICAL_ACTORS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Cap de Govern / Espot", re.compile(r"\b(cap de govern|xavier espot|espot)\b", re.IGNORECASE)),
    ("Govern d'Andorra", re.compile(r"\b(el govern|govern afirma|govern defensa|govern nega|govern anuncia|govern proposa|govern manté|executiu andorrà|l['’]executiu|govern)\b", re.IGNORECASE)),
    ("Ministre / Ministra", re.compile(r"\b(ministre|ministra|marsol|conxita marsol|ladó|llovera|molné|jover|ramon lladós|trini marín|raül ferré|helena mas|guillem casals)\b", re.IGNORECASE)),
    ("Consell General", re.compile(r"\b(consell general|conseller general|consellera general|consellers generals|síndic general|síndica general|ple del consell|hemicicle|grup parlamentari|majoria parlamentària)\b", re.IGNORECASE)),
    ("Demòcrates (DA)", re.compile(r"\b(demòcrates|grup parlamentari demòcrata|partit demòcrata)\b", re.IGNORECASE)),
    ("Concòrdia", re.compile(r"\b(concòrdia|escalé|cerni escalé)\b", re.IGNORECASE)),
    ("Partit Socialdemòcrata (PS)", re.compile(r"\b(partit socialdemòcrata|socialdemòcrates|pere baró|judith salazar|susanna vela)\b", re.IGNORECASE)),
    ("Andorra Endavant (AE)", re.compile(r"\b(andorra endavant|carine montaner)\b", re.IGNORECASE)),
    ("Ciutadans Compromesos / Liberals", re.compile(r"\b(ciutadans compromesos|liberals d['’]andorra|acció per andorra)\b", re.IGNORECASE)),
    ("Oposició parlamentària", re.compile(r"\b(l['’]oposició|oposició)\b", re.IGNORECASE)),
    ("Comuns / Cònsols", re.compile(r"\b(cònsol major|cònsol menor|cònsols|els comuns|comú d['’]|comú de)\b", re.IGNORECASE)),
    ("Sindicats / Patronal", re.compile(r"\b(unió sindical|usda|sindicat|patronal|confederació empresarial|cea)\b", re.IGNORECASE)),
)

_DECLARATIVE_VERBS_RE = re.compile(
    r"\b(afirma|assegura|defensa|denuncia|acusa|critica|lamenta|adverteix|alerta|nega|desmenteix|"
    r"contradiu|reclama|exigeix|retreu|qüestiona|replica|insisteix|promet|garanteix|sosté|"
    r"planteja|descarta|carrega contra|posa en dubte|titlla|veu insuficient|rebutja|qüestiona|"
    r"diu que|va indicar|va assegurar|va defensar|va denunciar|va criticar|va negar|vol reforçar)\b",
    re.IGNORECASE,
)

_CONTROVERSY_TOPICS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("habitatge i lloguers", re.compile(r"\b(lloguer|lloguers|habitatge|pròrroga|pròrrogues|desnonament|programa 30-40|pisos)\b", re.IGNORECASE)),
    ("fiscalitat i pressupost", re.compile(r"\b(igi|irpf|impost|impostos|rebaixa fiscal|fiscalitat|pressupost|partida pressupostària|dèficit|superàvit|estalvi)\b", re.IGNORECASE)),
    ("treball, salaris i pensions", re.compile(r"\b(vaga|protestes|salari|salaris|pensions|cass|accidents laborals|poder adquisitiu|cost de la vida|reivindicacions)\b", re.IGNORECASE)),
    ("immigració i quotes", re.compile(r"\b(immigració|permisos de residència|quotes|inversió estrangera|residència passiva)\b", re.IGNORECASE)),
    ("UE i Acord d'Associació", re.compile(r"\b(acord d['’]associació|referèndum|unió europea|sobirania)\b", re.IGNORECASE)),
    ("debat legislatiu / conflicte", re.compile(r"\b(polèmica|crisi|conflicte|bloqueig|enfrontament|esmena|moció|inconstitucional|llei òmnibus|derogació|seguretat jurídica|votació)\b", re.IGNORECASE)),
)

_FACTUAL_CLAIM_RE = re.compile(
    r"(\b\d+(?:[.,]\d+)?\s*(%|milions|m€|euros|€|anys|mesos|persones|pisos|sol·licituds|treballadors|víctimes|vots)\b|"
    r"\b(la llei|només preveu|no estableix|prohibeix|obliga|doblat|triplicat|rècord|ampliable|mai|sempre|cap)\b)",
    re.IGNORECASE,
)

_QUOTE_RE = re.compile(r"(?:«([^»]{18,260})»|“([^”]{18,260})”|\"([^\"]{18,260})\")")


class PoliticalControversyAssessment(BaseModel):
    eligible: bool = False
    score: int = 0
    detected_actors: list[str] = Field(default_factory=list)
    detected_signals: list[str] = Field(default_factory=list)
    extracted_quote: str | None = None


def classify_political_controversy(
    title: str,
    snippet: str,
    source_id: str,
    is_press: bool,
) -> PoliticalControversyAssessment:
    """Detecta declaracions polítiques controvertides o afirmacions públiques auditables.

    Filtra notícies corrents (esports, successos, agenda, ciberseguretat externa, licitacions)
    i prioritza afirmacions fetes per actors polítics andorrans amb càrrega controvertida o verificable.
    """
    full_text = f"{title} {snippet}".strip()
    if not full_text:
        return PoliticalControversyAssessment()

    for excl in _EXCLUDED_ROUTINE_PATTERNS:
        if excl.search(full_text):
            return PoliticalControversyAssessment()

    actors = [label for label, pat in _POLITICAL_ACTORS if pat.search(full_text)]
    has_declarative = bool(_DECLARATIVE_VERBS_RE.search(full_text))
    topics = [label for label, pat in _CONTROVERSY_TOPICS if pat.search(full_text)]
    has_factual = bool(_FACTUAL_CLAIM_RE.search(full_text))

    quote_match = _QUOTE_RE.search(full_text)
    extracted_quote: str | None = None
    if quote_match:
        extracted_quote = next((g.strip() for g in quote_match.groups() if g), None)

    score = 0
    signals: list[str] = []

    if actors:
        score += 30
        if len(actors) >= 2:
            score += 10
            signals.append("Enfrontament / múltiples actors polítics")

    if has_declarative:
        score += 28
        signals.append("Declaració o postura atribuïda")

    if extracted_quote:
        score += 14
        signals.append("Cita literal detectada")

    if topics:
        score += 20
        signals.append(f"Tema sensible: {topics[0]}")

    if has_factual:
        score += 15
        signals.append("Xifra o afirmació normativa contrastable")

    if is_press or source_id == "consell_noticies":
        score += 5

    score = min(score, 100)

    # Criteri d'elegibilitat estricte per evitar notícies corrents:
    # - A premsa/Consell: cal actor polític + (declaració/cita O tema controvertit + dada factual) i score >= 55.
    # - A altres fonts oficials (Govern, AFA, etc.): només si és una afirmació de política pública controvertida (>= 70).
    if is_press or source_id == "consell_noticies":
        eligible = bool(
            actors
            and (has_declarative or extracted_quote or (topics and has_factual))
            and score >= 55
        )
    else:
        eligible = bool(
            actors
            and topics
            and (has_declarative or has_factual)
            and score >= 70
        )

    return PoliticalControversyAssessment(
        eligible=eligible,
        score=score,
        detected_actors=actors[:4],
        detected_signals=signals[:4],
        extracted_quote=extracted_quote,
    )


class RssandNewsItem(BaseModel):
    title: str
    link: str = ""
    date: str = ""
    source: str = "Font oficial"
    source_id: str = ""
    is_press: bool = False
    snippet: str = ""
    practice_area: str = ""
    legal_relevance: str = ""
    legal_stage: str = ""
    document_type: str = ""
    entry_into_force: str | None = None
    is_political_claim: bool = False
    controversy_score: int = 0
    detected_actors: list[str] = Field(default_factory=list)
    detected_signals: list[str] = Field(default_factory=list)
    extracted_quote: str | None = None


class RssandNewsResponse(BaseModel):
    rssand_url: str
    timestamp: str | None = None
    cached: bool = False
    total: int
    controversial_count: int = 0
    press_count: int
    official_count: int
    items: list[RssandNewsItem]


class RssandParliamentaryItem(BaseModel):
    id: str
    title: str
    type: str = ""
    stage: str = ""
    latest_date: str = ""
    latest_action: str = ""
    url: str = ""
    bopa_url: str | None = None
    bopa_reference: str | None = None
    events: list[str] = Field(default_factory=list)


class RssandParliamentaryResponse(BaseModel):
    rssand_url: str
    total: int
    items: list[RssandParliamentaryItem]


class RssandVerifyNewsRequest(BaseModel):
    title: str = Field(..., min_length=4, description="Titular de la notícia o comunicat.")
    snippet: str = Field(default="", description="Entradeta o resum de la notícia.")
    source: str = Field(default="Mitjà andorrà", description="Nom del mitjà o institució.")
    source_id: str = Field(default="", description="Identificador de font a RSSAnd.")
    link: str = Field(default="", description="URL original de la notícia.")
    date: str = Field(default="", description="Data de publicació.")
    practice_area: str = Field(default="", description="Àrea temàtica detectada per RSSAnd.")
    collections: list[CollectionKey] | None = Field(default=None)
    top_k: int = Field(default=5, ge=1, le=10)
    fetch_article: bool = Field(
        default=True,
        description="Si és true i hi ha `link`, llegeix el cos públic de la notícia per extreure afirmacions verificables reals.",
    )


class RssandIngestRequest(BaseModel):
    rssand_url: str | None = Field(default=None, description="Sobreescriu la URL de RSSAnd.")
    include_official_news: bool = Field(
        default=True,
        description="Indexa les 7 fonts institucionals oficials (mai la premsa).",
    )
    include_parliamentary: bool = Field(
        default=True,
        description="Indexa les iniciatives legislatives del Consell General.",
    )
    max_official_news: int = Field(default=40, ge=1, le=150)
    max_parliamentary: int = Field(default=40, ge=1, le=150)


class RssandIngestResponse(BaseModel):
    status: str
    rssand_url: str
    official_news_processed: int
    parliamentary_processed: int
    total_chunks_indexed: int
    collections_updated: list[str]


def _parse_iso_date(raw: str | None) -> date:
    if not raw:
        return date.today()
    cleaned = str(raw).strip()
    match = re.search(r"(\d{4})-(\d{2})-(\d{2})", cleaned)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            pass
    match_dmy = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", cleaned)
    if match_dmy:
        try:
            return date(int(match_dmy.group(3)), int(match_dmy.group(2)), int(match_dmy.group(1)))
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(cleaned.replace("Z", "+00:00")).date()
    except ValueError:
        return date.today()


def normalize_rssand_news_item(raw: dict[str, Any]) -> RssandNewsItem:
    source_id = str(raw.get("sourceId") or raw.get("source_id") or "").strip().lower()
    is_press = source_id in PRESS_SOURCE_IDS or str(raw.get("sourceType") or "").lower() == "press"
    title = html.unescape(str(raw.get("title") or "")).strip()
    snippet = html.unescape(str(raw.get("snippet") or "")).strip()
    snippet = re.sub(r"^Subt[íi]tulo:\s*", "", snippet, flags=re.IGNORECASE).strip()

    assessment = classify_political_controversy(
        title=title,
        snippet=snippet,
        source_id=source_id,
        is_press=is_press,
    )
    return RssandNewsItem(
        title=title,
        link=str(raw.get("link") or "").strip(),
        date=str(raw.get("date") or "").strip(),
        source=html.unescape(str(raw.get("source") or "Font oficial")).strip(),
        source_id=source_id,
        is_press=is_press,
        snippet=snippet,
        practice_area=str(raw.get("practiceArea") or raw.get("practice_area") or "").strip(),
        legal_relevance=str(raw.get("legalRelevance") or raw.get("legal_relevance") or "").strip(),
        legal_stage=str(raw.get("legalStage") or raw.get("legal_stage") or "").strip(),
        document_type=str(raw.get("documentType") or raw.get("document_type") or "").strip(),
        entry_into_force=(str(raw["entryIntoForce"]).strip() if raw.get("entryIntoForce") else None),
        is_political_claim=assessment.eligible,
        controversy_score=assessment.score,
        detected_actors=assessment.detected_actors,
        detected_signals=assessment.detected_signals,
        extracted_quote=assessment.extracted_quote,
    )


def normalize_parliamentary_item(raw: dict[str, Any]) -> RssandParliamentaryItem:
    bopa = raw.get("bopa") if isinstance(raw.get("bopa"), dict) else {}
    events_raw = raw.get("events") if isinstance(raw.get("events"), list) else []
    return RssandParliamentaryItem(
        id=str(raw.get("id") or raw.get("registerId") or "").strip(),
        title=str(raw.get("title") or "").strip(),
        type=str(raw.get("type") or raw.get("category") or "").strip(),
        stage=str(raw.get("stage") or "").strip(),
        latest_date=str(raw.get("latestDate") or raw.get("date") or "").strip(),
        latest_action=str(raw.get("latestAction") or "").strip(),
        url=str(raw.get("url") or raw.get("registerUrl") or "").strip(),
        bopa_url=(str(bopa.get("url")).strip() if bopa.get("url") else None),
        bopa_reference=(str(bopa.get("reference") or bopa.get("bopaNumber")).strip() if (bopa.get("reference") or bopa.get("bopaNumber")) else None),
        events=[str(e).strip() for e in events_raw if str(e).strip()],
    )


async def fetch_rssand_news(
    base_url: str,
    kind: Literal["controversial", "all", "press", "official"] = "controversial",
    area: str | None = None,
    query: str | None = None,
    limit: int = 40,
    refresh: bool = False,
) -> RssandNewsResponse:
    target = f"{base_url.rstrip('/')}/api/news"
    params = {"refresh": "true"} if refresh else None
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(target, params=params)
        resp.raise_for_status()
        payload = resp.json()

    raw_items = payload.get("items") if isinstance(payload, dict) else []
    normalized = [normalize_rssand_news_item(item) for item in raw_items if item.get("title")]

    press_count = sum(1 for item in normalized if item.is_press)
    official_count = len(normalized) - press_count
    controversial_count = sum(1 for item in normalized if item.is_political_claim)

    filtered = normalized
    if kind == "controversial":
        filtered = sorted(
            (item for item in filtered if item.is_political_claim),
            key=lambda it: (it.controversy_score, it.date),
            reverse=True,
        )
    elif kind == "press":
        filtered = [item for item in filtered if item.is_press]
    elif kind == "official":
        filtered = [item for item in filtered if not item.is_press]

    if area and area.strip() and area.strip().lower() != "all":
        area_lc = area.strip().lower()
        filtered = [item for item in filtered if item.practice_area.lower() == area_lc]

    if query and query.strip():
        q_lc = query.strip().lower()
        filtered = [
            item
            for item in filtered
            if q_lc in item.title.lower()
            or q_lc in item.snippet.lower()
            or q_lc in item.source.lower()
            or any(q_lc in actor.lower() for actor in item.detected_actors)
        ]

    return RssandNewsResponse(
        rssand_url=base_url.rstrip("/"),
        timestamp=payload.get("timestamp") if isinstance(payload, dict) else None,
        cached=bool(payload.get("cached", False)) if isinstance(payload, dict) else False,
        total=len(filtered),
        controversial_count=controversial_count,
        press_count=press_count,
        official_count=official_count,
        items=filtered[:limit],
    )


async def fetch_rssand_parliamentary(
    base_url: str,
    limit: int = 40,
    refresh: bool = False,
) -> RssandParliamentaryResponse:
    target = f"{base_url.rstrip('/')}/api/parliamentary-tracking"
    params = {"refresh": "true"} if refresh else None
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(target, params=params)
        resp.raise_for_status()
        payload = resp.json()

    raw_initiatives = payload.get("initiatives") if isinstance(payload, dict) else []
    items = [
        normalize_parliamentary_item(init)
        for init in raw_initiatives
        if isinstance(init, dict) and init.get("title")
    ]
    return RssandParliamentaryResponse(
        rssand_url=base_url.rstrip("/"),
        total=len(items),
        items=items[:limit],
    )


def build_statement_from_news(req: RssandVerifyNewsRequest) -> StatementVerifyRequest:
    """Converteix una declaració política detectada a RSSAnd en una petició estructurada de verificació."""
    title = html.unescape(req.title).strip()
    snippet = re.sub(r"^Subt[íi]tulo:\s*", "", html.unescape(req.snippet).strip(), flags=re.IGNORECASE).strip()

    assessment = classify_political_controversy(
        title=title,
        snippet=snippet,
        source_id=req.source_id.lower(),
        is_press=req.source_id.lower() in PRESS_SOURCE_IDS,
    )

    if assessment.extracted_quote:
        statement = f"«{assessment.extracted_quote}» — {title}"
    elif snippet and snippet.lower() not in title.lower():
        if title.lower() in snippet.lower():
            statement = snippet
        else:
            sep = "" if title.endswith((".", "!", "?")) else "."
            statement = f"{title}{sep} {snippet}"
    else:
        statement = title

    if len(statement) < 8:
        statement = f"Declaració recollida per {req.source}: {statement}"

    speaker = (
        ", ".join(assessment.detected_actors[:2])
        if assessment.detected_actors
        else req.source
    )

    context_parts = [f"Recollit a: {req.source}"]
    if req.date:
        context_parts.append(f"Data: {req.date[:10]}")
    if req.practice_area:
        context_parts.append(f"Àrea: {req.practice_area}")
    if assessment.detected_signals:
        context_parts.append(f"Senyals: {', '.join(assessment.detected_signals[:2])}")
    if req.link:
        context_parts.append(f"URL: {req.link}")

    return StatementVerifyRequest(
        statement=statement[:3800],
        speaker=speaker,
        context=" | ".join(context_parts),
        collections=req.collections,
        top_k=req.top_k,
    )


def map_official_news_to_documents(items: list[RssandNewsItem]) -> list[OfficialDocumentInput]:
    """Converteix exclusivament les 7 fonts oficials de RSSAnd a documents del corpus oficial.

    Les notícies de premsa (`is_press=True`) es descarten explícitament per preservar la regla
    de veritat 100% institucional a la Capa A.
    """
    docs: list[OfficialDocumentInput] = []
    for item in items:
        if item.is_press:
            continue
        body_parts = [item.title]
        if item.snippet and item.snippet.lower() != item.title.lower():
            body_parts.append(item.snippet)
        if item.entry_into_force:
            body_parts.append(f"Entrada en vigor detectada: {item.entry_into_force}")
        text = "\n\n".join(part for part in body_parts if part).strip()
        if len(text) < 20:
            continue

        pub_date = _parse_iso_date(item.date)
        digest = hashlib.sha256(f"{item.source_id}:{item.link or item.title}".encode("utf-8")).hexdigest()[:16]
        tags = [t for t in [item.source_id, item.practice_area, item.legal_stage, "rssand"] if t]

        if item.source_id == "consell_noticies":
            docs.append(
                OfficialDocumentInput(
                    id=f"rssand-consell-{digest}",
                    collection=CollectionKey.CONSELL_GENERAL,
                    text=text,
                    metadata={
                        "titol_sessio": item.title[:220],
                        "data_sessio": pub_date.isoformat(),
                        "legislatura": "IX Legislatura (2023-2027)",
                        "orador": "Consell General d'Andorra",
                        "grup_parlamentari": "Comunicat oficial del Consell General",
                        "expedient_id": "",
                        "resultat_votacio": item.legal_stage or "",
                        "url_oficial": item.link or "https://www.consellgeneral.ad/ca/noticies",
                        "etiquetes": tags,
                    },
                )
            )
        else:
            agency = OFFICIAL_SOURCE_TO_AGENCY.get(item.source_id, "Govern d'Andorra")
            docs.append(
                OfficialDocumentInput(
                    id=f"rssand-official-{digest}",
                    collection=CollectionKey.ESTADISTICA_GOV,
                    text=text,
                    metadata={
                        "titol_taula": item.title[:220],
                        "data_publicacio": pub_date.isoformat(),
                        "indicador": item.practice_area or item.document_type or "Comunicat institucional",
                        "periode": str(pub_date.year),
                        "unitat": "comunicat oficial",
                        "organisme": agency,
                        "taula_markdown": "",
                        "url_oficial": item.link or "https://www.govern.ad/ca/actualitat",
                        "etiquetes": tags,
                    },
                )
            )
    return docs


def map_parliamentary_to_documents(
    items: list[RssandParliamentaryItem],
) -> list[OfficialDocumentInput]:
    """Converteix les iniciatives del seguiment parlamentari de RSSAnd a `consell_general`."""
    docs: list[OfficialDocumentInput] = []
    for item in items:
        lines = [f"{item.type}: {item.title}" if item.type else item.title]
        if item.stage:
            lines.append(f"Estat parlamentari: {item.stage}.")
        if item.latest_action and item.latest_action != item.title:
            lines.append(f"Darrera actuació: {item.latest_action}")
        if item.bopa_reference or item.bopa_url:
            bopa_info = " · ".join(p for p in [item.bopa_reference, item.bopa_url] if p)
            lines.append(f"Publicació BOPA vinculada: {bopa_info}")
        if item.events:
            recent = "; ".join(item.events[-4:])
            lines.append(f"Cronologia oficial: {recent}")

        text = "\n".join(lines).strip()
        if len(text) < 20:
            continue

        pub_date = _parse_iso_date(item.latest_date)
        doc_id = (
            f"rssand-parl-{item.id}"
            if item.id
            else f"rssand-parl-{hashlib.sha256(item.title.encode('utf-8')).hexdigest()[:14]}"
        )
        tags = [t for t in ["consell_general", item.type, item.stage, "rssand_parlamentari"] if t]

        docs.append(
            OfficialDocumentInput(
                id=doc_id,
                collection=CollectionKey.CONSELL_GENERAL,
                text=text,
                metadata={
                    "titol_sessio": item.title[:220],
                    "data_sessio": pub_date.isoformat(),
                    "legislatura": "IX Legislatura (2023-2027)",
                    "orador": "Consell General d'Andorra",
                    "grup_parlamentari": item.type or "Iniciativa legislativa",
                    "expedient_id": item.id,
                    "resultat_votacio": item.stage or "",
                    "url_oficial": item.url
                    or item.bopa_url
                    or "https://seu.consellgeneral.ad/normativaMilloradaAnunciPublic/categories?tipusId=11",
                    "etiquetes": tags,
                },
            )
        )
    return docs


async def ingest_from_rssand(
    store: CorpusStore,
    base_url: str,
    include_official_news: bool = True,
    include_parliamentary: bool = True,
    max_official_news: int = 40,
    max_parliamentary: int = 40,
) -> RssandIngestResponse:
    official_docs: list[OfficialDocumentInput] = []
    parl_docs: list[OfficialDocumentInput] = []

    if include_official_news:
        news_res = await fetch_rssand_news(
            base_url=base_url,
            kind="official",
            limit=max_official_news,
        )
        official_docs = map_official_news_to_documents(news_res.items)

    if include_parliamentary:
        parl_res = await fetch_rssand_parliamentary(
            base_url=base_url,
            limit=max_parliamentary,
        )
        parl_docs = map_parliamentary_to_documents(parl_res.items)

    total_chunks = 0
    touched: set[str] = set()
    for doc in [*official_docs, *parl_docs]:
        chunks = ingest_document(store, doc)
        if chunks > 0:
            total_chunks += chunks
            touched.add(doc.collection.value)

    return RssandIngestResponse(
        status="indexed",
        rssand_url=base_url.rstrip("/"),
        official_news_processed=len(official_docs),
        parliamentary_processed=len(parl_docs),
        total_chunks_indexed=total_chunks,
        collections_updated=sorted(touched),
    )
