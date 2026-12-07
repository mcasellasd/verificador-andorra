from __future__ import annotations

import asyncio
import html
import io
import json
import logging
import re
import time
from collections.abc import Callable
from contextlib import suppress
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urljoin, urlparse

import httpx
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.corpus.ingestion import chunk_text_preserving_headers, validate_metadata_for_collection
from app.corpus.qdrant_store import CorpusStore, get_corpus_store
from app.integrations.seu_consell_sync import (
    SeuCatalogEntry,
    discover_seu_entries,
    parse_seu_pdf_to_documents,
)
from app.models.corpus import CollectionKey, OfficialDocumentInput

logger = logging.getLogger(__name__)

_HTTP_HEADERS = {
    "User-Agent": "VerificadorAndorraBot/1.0 (+https://www.consellgeneral.ad)",
    "Accept-Language": "ca,en;q=0.8",
}

_CATALAN_MONTHS: dict[str, int] = {
    "gener": 1,
    "febrer": 2,
    "març": 3,
    "marc": 3,
    "abril": 4,
    "maig": 5,
    "juny": 6,
    "juliol": 7,
    "agost": 8,
    "setembre": 9,
    "octubre": 10,
    "novembre": 11,
    "desembre": 12,
}

_TURN_HEADER_RE = re.compile(
    r"(?m)^((?:El|La)\s+(?:M\.\s*I\.\s*)?(?:Sr\.|Sra\.)\s+[^\n:]{2,70}"
    r"|(?:El|La)\s+(?:síndic|síndica)\s+general"
    r"|El\s+cap\s+de\s+Govern):\s*$"
)

_VOTE_CUE_RE = re.compile(
    r"(?:vots?\s+a\s+favor|en\s+contra|abstencions?|per\s+unanimitat|"
    r"per\s+assentiment|s['’]aprova|aprovat\s+per|rebutjat\s+per)",
    re.IGNORECASE,
)

_PAGE_HEADER_RE = re.compile(
    r"(?m)^Diari oficial del Consell General\s+[–-]\s+núm\.\s*\d+/\d{4}\s+[–-]\s+[^\n]+$"
)


class DiariCatalogEntry(BaseModel):
    """Entrada descoberta d'un Diari Oficial del Consell General."""

    dcg_code: str = Field(..., description="Codi normalitzat (ex. 'DCG 01/2023').")
    year: int
    number: int
    title: str
    session_date: date | None = None
    description: str = ""
    agenda_text: str = ""
    detail_url: str
    pdf_url: str
    source: Literal["archive", "portlet"]


class DiariSyncRequest(BaseModel):
    """Paràmetres d'execució d'una sincronització del Consell General."""

    min_year: int | None = Field(default=None, ge=1990, le=2100)
    max_year: int | None = Field(default=None, ge=1990, le=2100)
    max_docs: int | None = Field(default=None, ge=1, le=200)
    include_portlet: bool = True
    include_archive: bool = True
    include_seu_actes: bool = True
    include_seu_bcg: bool = True
    enable_ocr: bool = True
    force: bool = False
    dry_run: bool = False
    background: bool = False


class DiariSyncRunSummary(BaseModel):
    """Resum d'una execució de sincronització incremental."""

    started_at: datetime
    finished_at: datetime
    status: Literal["ok", "partial", "error", "dry_run"]
    discovered_total: int = 0
    already_indexed: int = 0
    processed_docs: int = 0
    chunks_indexed: int = 0
    indexed_codes: list[str] = Field(default_factory=list)
    skipped_codes: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class DiariSyncStatusResponse(BaseModel):
    """Estat actual del servei de sincronització automatitzada."""

    scheduler_enabled: bool
    interval_hours: float
    is_running: bool
    last_run_at: datetime | None = None
    next_run_at: datetime | None = None
    indexed_sessions_count: int = 0
    last_summary: DiariSyncRunSummary | None = None


class _LinkAndBlockExtractor(HTMLParser):
    """Parser lleuger de HTML sense dependències externes."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self._in_a = False
        self._cur_href = ""
        self._cur_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            attr_map = dict(attrs)
            href = (attr_map.get("href") or "").strip()
            if href:
                self._in_a = True
                self._cur_href = href
                self._cur_text = []

    def handle_data(self, data: str) -> None:
        if self._in_a:
            self._cur_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._in_a:
            text = re.sub(r"\s+", " ", "".join(self._cur_text)).strip()
            self.links.append((self._cur_href, text))
            self._in_a = False
            self._cur_href = ""
            self._cur_text = []


def _strip_html(raw_html: str) -> str:
    text = re.sub(r"<(li|p|br|div|h[1-6])[^>]*>", "\n", raw_html, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t\xa0]+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def parse_catalan_or_numeric_date(raw: str) -> date | None:
    """Parseja dates tipus '12/01/2023', '16 de desembre del 2021' o '7 d'octubre del 2021'."""
    cleaned = html.unescape(raw or "").strip()
    m_num = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", cleaned)
    if m_num:
        day, month, year = int(m_num.group(1)), int(m_num.group(2)), int(m_num.group(3))
        with suppress(ValueError):
            return date(year, month, day)

    m_ca = re.search(
        r"\b(\d{1,2})\s+(?:d['’]|de\s+)([a-zçàéèíóòú]+)\s+(?:del?|de)\s+(\d{4})\b",
        cleaned.lower(),
    )
    if m_ca:
        day = int(m_ca.group(1))
        month_name = m_ca.group(2)
        year = int(m_ca.group(3))
        month = _CATALAN_MONTHS.get(month_name)
        if month:
            with suppress(ValueError):
                return date(year, month, day)
    return None


def _normalize_dcg_code(number: int, year: int) -> str:
    return f"DCG {number:02d}/{year}"


def _extract_code_from_text_or_url(text: str, url: str = "") -> tuple[int, int] | None:
    for candidate in (text, url):
        m = re.search(r"(?:DCG|núm\.?|num\.?)\s*0*(\d{1,3})\s*[/\-]\s*(\d{4})", candidate, re.I)
        if m:
            return int(m.group(1)), int(m.group(2))
        m_slug = re.search(r"dcg-0*(\d{1,3})-(\d{4})\b", candidate, re.I)
        if m_slug:
            return int(m_slug.group(1)), int(m_slug.group(2))
        m_file = re.search(r"Diari\s*0*(\d{1,2})(\d{4})", candidate, re.I)
        if m_file:
            return int(m_file.group(1)), int(m_file.group(2))
    return None


def _legislature_from_date(session_date: date | None, year: int) -> str:
    ref = session_date or date(year, 6, 1)
    if ref >= date(2023, 4, 26):
        return "IX Legislatura (2023-2027)"
    if ref >= date(2019, 5, 2):
        return "VIII Legislatura (2019-2023)"
    if ref >= date(2015, 3, 23):
        return "VII Legislatura (2015-2019)"
    if ref >= date(2011, 4, 28):
        return "VI Legislatura (2011-2015)"
    if ref >= date(2009, 5, 19):
        return "V Legislatura (2009-2011)"
    return f"Legislatura ({year})"


def _normalize_url(url: str) -> str:
    return url.strip().rstrip("/")


def _extract_div_blocks(page_html: str, start_marker: str) -> list[str]:
    """Extreu blocs HTML balancejats per etiqueta `<div>` a partir d'una marca."""
    blocks: list[str] = []
    pos = 0
    tag_re = re.compile(r"<(/?)div\b", re.IGNORECASE)
    while True:
        idx = page_html.find(start_marker, pos)
        if idx == -1:
            break
        start = page_html.rfind("<div", 0, idx + 1)
        if start == -1:
            pos = idx + len(start_marker)
            continue
        depth = 0
        end = len(page_html)
        for m in tag_re.finditer(page_html, start):
            if m.group(1) == "/":
                depth -= 1
                if depth <= 0:
                    close_gt = page_html.find(">", m.end())
                    end = (close_gt + 1) if close_gt != -1 else m.end()
                    break
            else:
                depth += 1
        blocks.append(page_html[start:end])
        pos = end
    return blocks


def parse_archive_root_years(
    archive_html: str,
    base_url: str,
    min_year: int,
    max_year: int | None = None,
) -> list[tuple[int, str]]:
    """Extreu totes les carpetes anuals de l'arxiu oficial ordenades de més recent a més antic."""
    parser = _LinkAndBlockExtractor()
    parser.feed(archive_html)
    years: dict[int, str] = {}
    for href, _ in parser.links:
        abs_url = _normalize_url(urljoin(base_url + "/", href))
        path_parts = [p for p in urlparse(abs_url).path.split("/") if p]
        if not path_parts:
            continue
        tail = path_parts[-1]
        m = re.fullmatch(r"(?:any-)?(\d{4})", tail)
        if not m:
            continue
        year = int(m.group(1))
        if year < min_year:
            continue
        if max_year is not None and year > max_year:
            continue
        years.setdefault(year, abs_url)
    return sorted(years.items(), key=lambda item: item[0], reverse=True)


def parse_archive_year_page(year_html: str, year: int, year_url: str) -> list[DiariCatalogEntry]:
    """Parseja una pàgina anual de l'arxiu oficial (ex. `/any-2023`)."""
    blocks = _extract_div_blocks(year_html, 'class="item visualIEFloatFix"')
    entries: list[DiariCatalogEntry] = []

    for block in blocks:
        extractor = _LinkAndBlockExtractor()
        extractor.feed(block)

        detail_url = ""
        pdf_url = ""
        title = ""
        for href, text in extractor.links:
            if "sendto_form" in href:
                continue
            abs_href = urljoin(year_url + "/", href)
            if "/at_download/" in abs_href or abs_href.lower().endswith(".pdf"):
                if not pdf_url:
                    pdf_url = abs_href
            elif not detail_url and ("dcg-" in abs_href.lower() or text.upper().startswith("DCG")):
                detail_url = abs_href
                title = text or title

        if not pdf_url and not detail_url:
            continue

        desc_match = re.search(r'<div class="description">(.*?)</div>', block, re.S | re.I)
        description = _strip_html(desc_match.group(1)) if desc_match else ""

        date_match = re.search(r"Casa de la Vall,\s*<span>([^<]+)</span>", block, re.I)
        session_date = parse_catalan_or_numeric_date(date_match.group(1) if date_match else description)

        agenda_match = re.search(
            r'id="parent-fieldname-contingut-[^"]*">(.*?)</div>',
            block,
            re.S | re.I,
        )
        agenda_text = _strip_html(agenda_match.group(1)) if agenda_match else ""

        parsed_code = _extract_code_from_text_or_url(f"{title} {block}", pdf_url or detail_url)
        num = parsed_code[0] if parsed_code else (len(entries) + 1)
        entry_year = parsed_code[1] if parsed_code else year
        dcg_code = _normalize_dcg_code(num, entry_year)

        entries.append(
            DiariCatalogEntry(
                dcg_code=dcg_code,
                year=entry_year,
                number=num,
                title=title or dcg_code,
                session_date=session_date,
                description=description,
                agenda_text=agenda_text,
                detail_url=_normalize_url(detail_url or pdf_url),
                pdf_url=pdf_url or detail_url,
                source="archive",
            )
        )
    return entries


def parse_portlet_listing_page(
    portlet_html: str,
    portlet_url: str,
) -> tuple[list[dict[str, Any]], str | None]:
    """Parseja el portlet de portada (`/portlet-portada/diari-del-consell-general`)."""
    blocks = _extract_div_blocks(portlet_html, 'class="tileItem')
    items: list[dict[str, Any]] = []
    for block in blocks:
        extractor = _LinkAndBlockExtractor()
        extractor.feed(block)
        detail_url = ""
        title = ""
        for href, text in extractor.links:
            if "noticia." in href or "diari-del-consell-general/" in href:
                detail_url = urljoin(portlet_url + "/", href)
                title = text
                break
        if not detail_url:
            continue
        desc_match = re.search(r'class="description">([^<]*)<', block, re.I)
        raw_date = html.unescape(desc_match.group(1)).strip() if desc_match else ""
        items.append(
            {
                "title": title or "Diari de sessions del Consell General",
                "detail_url": _normalize_url(detail_url),
                "raw_date": raw_date,
                "session_date": parse_catalan_or_numeric_date(raw_date),
            }
        )

    next_url: str | None = None
    next_match = re.search(r'<a[^>]*href="([^"]*b_start:int=\d+[^"]*)"[^>]*>\s*Seg', portlet_html, re.I)
    if next_match:
        next_url = urljoin(portlet_url + "/", html.unescape(next_match.group(1)))
    return items, next_url


def parse_portlet_detail_page(
    detail_html: str,
    detail_url: str,
    fallback_title: str,
    fallback_date: date | None,
) -> DiariCatalogEntry | None:
    """Extreu l'enllaç PDF i l'ordre del dia d'una fitxa `noticia.*` del portlet."""
    extractor = _LinkAndBlockExtractor()
    extractor.feed(detail_html)

    pdf_url = ""
    pdf_label = ""
    for href, text in extractor.links:
        abs_href = urljoin(detail_url + "/", href)
        if abs_href.lower().endswith(".pdf") or "/at_download/" in abs_href:
            pdf_url = abs_href
            pdf_label = text
            break

    if not pdf_url:
        return None

    body_match = re.search(r'id="parent-fieldname-text"[^>]*>(.*?)</div>', detail_html, re.S | re.I)
    agenda_text = _strip_html(body_match.group(1)) if body_match else ""

    parsed_code = _extract_code_from_text_or_url(f"{pdf_label} {agenda_text}", pdf_url)
    session_date = fallback_date or parse_catalan_or_numeric_date(detail_html)
    if parsed_code:
        num, year = parsed_code
    elif session_date:
        year = session_date.year
        num = abs(hash(pdf_url)) % 900 + 100
    else:
        return None

    dcg_code = _normalize_dcg_code(num, year)
    return DiariCatalogEntry(
        dcg_code=dcg_code,
        year=year,
        number=num,
        title=pdf_label or fallback_title or dcg_code,
        session_date=session_date,
        description=agenda_text.splitlines()[0] if agenda_text else "",
        agenda_text=agenda_text,
        detail_url=_normalize_url(detail_url),
        pdf_url=pdf_url,
        source="portlet",
    )


def deduplicate_entries(entries: list[DiariCatalogEntry]) -> list[DiariCatalogEntry]:
    """Deduplica entrades entre l'arxiu i el portlet prioritzant la més completa."""
    by_key: dict[str, DiariCatalogEntry] = {}
    seen_pdfs: dict[str, str] = {}

    for entry in entries:
        pdf_key = _normalize_url(entry.pdf_url).lower()
        code_key = entry.dcg_code.upper()
        existing_key = seen_pdfs.get(pdf_key) or (code_key if code_key in by_key else None)

        if existing_key and existing_key in by_key:
            prev = by_key[existing_key]
            # Preferim l'entrada de l'arxiu o la que tingui més metadades d'ordre del dia
            prev_score = (1 if prev.source == "archive" else 0) + (1 if prev.agenda_text else 0)
            new_score = (1 if entry.source == "archive" else 0) + (1 if entry.agenda_text else 0)
            merged = entry if new_score > prev_score else prev
            if not merged.agenda_text:
                merged = merged.model_copy(update={"agenda_text": prev.agenda_text or entry.agenda_text})
            if not merged.session_date:
                merged = merged.model_copy(update={"session_date": prev.session_date or entry.session_date})
            by_key[existing_key] = merged
        else:
            by_key[code_key] = entry
            seen_pdfs[pdf_key] = code_key

    return sorted(by_key.values(), key=lambda e: (e.year, e.number), reverse=True)


def extract_pdf_text(pdf_bytes: bytes) -> str:
    """Extreu el text natiu d'un PDF amb `pypdfium2` (ràpid) i fallback a `pdfplumber`."""
    try:
        import pypdfium2 as pdfium  # type: ignore[import-untyped]

        doc = pdfium.PdfDocument(pdf_bytes)
        pages_text: list[str] = []
        try:
            for page_index in range(len(doc)):
                page = doc[page_index]
                textpage = page.get_textpage()
                try:
                    raw = textpage.get_text_range() or ""
                finally:
                    textpage.close()
                    page.close()
                if raw.strip():
                    pages_text.append(raw.replace("\r\n", "\n").replace("\r", "\n"))
        finally:
            doc.close()
        joined = "\n".join(pages_text).strip()
        if joined:
            return joined
    except Exception as exc:
        logger.debug("Fallback a pdfplumber per extracció PDF: %s", exc)

    import pdfplumber

    pages_text = []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            txt = (page.extract_text() or "").strip()
            if txt:
                pages_text.append(txt)
    return "\n".join(pages_text).strip()


def _clean_speaker_label(raw_label: str) -> str:
    cleaned = re.sub(r"\s+", " ", raw_label).strip()
    cleaned = re.sub(r"^(?:El|La)\s+(?:M\.\s*I\.\s*)?(?:Sr\.|Sra\.)\s+", "", cleaned)
    cleaned = re.sub(r"^(?:El|La)\s+", "", cleaned)
    return cleaned.strip()


def _build_speaker_group_map(header_text: str) -> dict[str, str]:
    """Detecta membres del Govern i càrrecs a la capçalera d'assistència."""
    role_map: dict[str, str] = {}
    gov_match = re.search(
        r"(?:És present|Assisteix[^.\n]*?)\s+el\s+M\.\s*I\.\s*Sr\.\s+([^,\n]+),\s*Cap de Govern(.*?)(?:Assisteix també|Un cop oberta)",
        header_text,
        re.S | re.I,
    )
    if gov_match:
        cap_name = re.sub(r"\s+", " ", gov_match.group(1)).strip()
        role_map[cap_name.lower()] = "Govern d'Andorra (Cap de Govern)"
        ministers_block = gov_match.group(2)
        for m_min in re.finditer(
            r"(?:Srs?\.|Sres?\.)?\s*([A-ZÀ-Ú][a-zà-úçñïü'’\-]+(?:\s+[A-ZÀ-Ú][a-zà-úçñïü'’\-]+){1,3}),\s*ministr[ea]",
            ministers_block,
        ):
            name = re.sub(r"\s+", " ", m_min.group(1)).strip()
            role_map[name.lower()] = "Govern d'Andorra"
    return role_map


def _resolve_speaker_group(speaker: str, speaker_group_map: dict[str, str]) -> str:
    low = speaker.lower()
    if "síndic" in low or "sindicatura" in low:
        return "Sindicatura"
    if "cap de govern" in low or "ministr" in low:
        return "Govern d'Andorra"
    for known_name, group in speaker_group_map.items():
        if low in known_name or known_name.startswith(low):
            return group
    return "Consell General"


def _extract_vote_result(text: str) -> str:
    if not _VOTE_CUE_RE.search(text):
        return ""
    sentences = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text).strip())
    matched = [s for s in sentences if _VOTE_CUE_RE.search(s)]
    summary = " ".join(matched[:2]).strip()
    return summary[:320]


def _extract_header_metadata(raw_text: str, entry: DiariCatalogEntry) -> tuple[str, date, str]:
    head = raw_text[:4000]
    m_leg = re.search(r"([IVX]+\s+Legislatura)", head)
    session_date = entry.session_date or parse_catalan_or_numeric_date(head) or date(entry.year, 1, 1)
    legislature = _legislature_from_date(session_date, entry.year)
    if m_leg and "(" not in legislature:
        legislature = f"{m_leg.group(1)} ({entry.year})"

    m_desc = re.search(r"(?m)^(Sessió\s+[^\n]{5,140})$", head)
    session_title = entry.description or (m_desc.group(1).strip() if m_desc else "")
    title = f"{entry.dcg_code} — {session_title}" if session_title else entry.dcg_code
    return title, session_date, legislature


def parse_diari_pdf_to_documents(
    entry: DiariCatalogEntry,
    pdf_bytes: bytes,
) -> list[OfficialDocumentInput]:
    """Converteix un PDF del Diari del Consell General en documents llestos per a Qdrant."""
    raw_text = extract_pdf_text(pdf_bytes)
    if not raw_text or len(raw_text) < 40:
        return []

    cleaned = _PAGE_HEADER_RE.sub("", raw_text)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()

    session_title, session_date, legislature = _extract_header_metadata(cleaned, entry)
    speaker_group_map = _build_speaker_group_map(cleaned[:5000])
    base_tags = [
        "diari_sessions",
        "consell_general",
        f"any_{entry.year}",
        legislature.split()[0].lower(),
    ]
    source_url = entry.pdf_url or entry.detail_url

    docs: list[OfficialDocumentInput] = []

    if entry.agenda_text.strip():
        agenda_body = (
            f"{session_title} ({session_date.isoformat()}, {legislature}).\n"
            f"Ordre del dia oficial:\n{entry.agenda_text.strip()}"
        )
        for c_idx, chunk in enumerate(chunk_text_preserving_headers(agenda_body, max_chars=1500, overlap_chars=150), start=1):
            meta = validate_metadata_for_collection(
                CollectionKey.CONSELL_GENERAL,
                {
                    "titol_sessio": session_title,
                    "data_sessio": session_date,
                    "legislatura": legislature,
                    "orador": "Sindicatura / Ordre del dia",
                    "grup_parlamentari": "Consell General",
                    "expedient_id": entry.dcg_code,
                    "resultat_votacio": "",
                    "url_oficial": source_url,
                    "etiquetes": base_tags + ["ordre_del_dia"],
                },
            )
            docs.append(
                OfficialDocumentInput(
                    id=f"dcg-{entry.year}-{entry.number:03d}-agenda-c{c_idx:02d}",
                    collection=CollectionKey.CONSELL_GENERAL,
                    text=chunk,
                    metadata=meta,
                )
            )

    matches = list(_TURN_HEADER_RE.finditer(cleaned))
    if not matches:
        # Fallback per a formats antics sense capçalera d'orador estandarditzada
        chunks = chunk_text_preserving_headers(cleaned, max_chars=1500, overlap_chars=180)
        for c_idx, chunk in enumerate(chunks, start=1):
            if len(chunk) < 40:
                continue
            vote_res = _extract_vote_result(chunk)
            tags = base_tags + (["votacio"] if vote_res else [])
            meta = validate_metadata_for_collection(
                CollectionKey.CONSELL_GENERAL,
                {
                    "titol_sessio": session_title,
                    "data_sessio": session_date,
                    "legislatura": legislature,
                    "orador": "Ple del Consell General",
                    "grup_parlamentari": "Consell General",
                    "expedient_id": entry.dcg_code,
                    "resultat_votacio": vote_res,
                    "url_oficial": source_url,
                    "etiquetes": tags,
                },
            )
            docs.append(
                OfficialDocumentInput(
                    id=f"dcg-{entry.year}-{entry.number:03d}-full-c{c_idx:03d}",
                    collection=CollectionKey.CONSELL_GENERAL,
                    text=chunk,
                    metadata=meta,
                )
            )
        return docs

    for turn_idx, m in enumerate(matches, start=1):
        raw_speaker = m.group(1)
        start_pos = m.end()
        end_pos = matches[turn_idx].start() if turn_idx < len(matches) else len(cleaned)
        body = cleaned[start_pos:end_pos].strip()
        if not body:
            continue

        vote_res = _extract_vote_result(body)
        if len(body) < 90 and not vote_res:
            continue

        speaker = _clean_speaker_label(raw_speaker)
        group = _resolve_speaker_group(speaker, speaker_group_map)
        tags = base_tags + (["votacio"] if vote_res else [])
        chunks = chunk_text_preserving_headers(body, max_chars=1500, overlap_chars=180)
        total_chunks = len(chunks)

        for c_idx, chunk in enumerate(chunks, start=1):
            contextual_text = f"[{entry.dcg_code} · {session_date.isoformat()} · {speaker} ({group})]\n{chunk}"
            meta = validate_metadata_for_collection(
                CollectionKey.CONSELL_GENERAL,
                {
                    "titol_sessio": session_title,
                    "data_sessio": session_date,
                    "legislatura": legislature,
                    "orador": speaker,
                    "grup_parlamentari": group,
                    "expedient_id": entry.dcg_code,
                    "resultat_votacio": vote_res,
                    "url_oficial": source_url,
                    "etiquetes": tags,
                },
            )
            meta["chunk_index"] = c_idx
            meta["total_chunks"] = total_chunks
            docs.append(
                OfficialDocumentInput(
                    id=f"dcg-{entry.year}-{entry.number:03d}-t{turn_idx:04d}-c{c_idx:02d}",
                    collection=CollectionKey.CONSELL_GENERAL,
                    text=contextual_text,
                    metadata=meta,
                )
            )

    return docs


def discover_diari_entries(
    client: httpx.Client,
    settings: Settings,
    min_year: int,
    max_year: int | None = None,
    include_archive: bool = True,
    include_portlet: bool = True,
    max_portlet_pages: int = 3,
) -> list[DiariCatalogEntry]:
    """Descobreix entrades del Diari des de l'arxiu anual i el portlet de portada."""
    discovered: list[DiariCatalogEntry] = []

    if include_archive:
        root_resp = client.get(settings.diari_sync_archive_url)
        root_resp.raise_for_status()
        year_links = parse_archive_root_years(
            root_resp.text,
            base_url=settings.diari_sync_archive_url,
            min_year=min_year,
            max_year=max_year,
        )
        for year, year_url in year_links:
            try:
                y_resp = client.get(year_url)
                y_resp.raise_for_status()
                discovered.extend(parse_archive_year_page(y_resp.text, year=year, year_url=year_url))
            except httpx.HTTPError as exc:
                logger.warning("Error consultant arxiu anual %s: %s", year_url, exc)

    known_urls = {_normalize_url(e.detail_url) for e in discovered}
    known_dates_years = {(e.session_date, e.year) for e in discovered if e.session_date}

    if include_portlet:
        next_page: str | None = settings.diari_sync_portlet_url
        visited_pages: set[str] = set()
        for _ in range(max_portlet_pages):
            if not next_page or next_page in visited_pages:
                break
            visited_pages.add(next_page)
            try:
                p_resp = client.get(next_page)
                p_resp.raise_for_status()
            except httpx.HTTPError as exc:
                logger.warning("Error consultant portlet %s: %s", next_page, exc)
                break

            items, next_page = parse_portlet_listing_page(p_resp.text, portlet_url=next_page)
            if not items:
                break

            any_recent = False
            for item in items:
                s_date: date | None = item.get("session_date")
                if s_date is not None:
                    if s_date.year < min_year:
                        continue
                    if max_year is not None and s_date.year > max_year:
                        continue
                    any_recent = True
                    if (s_date, s_date.year) in known_dates_years:
                        continue

                d_url = item["detail_url"]
                if d_url in known_urls:
                    continue
                known_urls.add(d_url)

                try:
                    d_resp = client.get(d_url)
                    d_resp.raise_for_status()
                    entry = parse_portlet_detail_page(
                        d_resp.text,
                        detail_url=d_url,
                        fallback_title=item["title"],
                        fallback_date=s_date,
                    )
                    if entry and entry.year >= min_year and (max_year is None or entry.year <= max_year):
                        discovered.append(entry)
                except httpx.HTTPError as exc:
                    logger.warning("Error consultant fitxa %s: %s", d_url, exc)

            if not any_recent:
                break

    return deduplicate_entries(discovered)


class DiariSyncService:
    """Gestor singleton de sincronització incremental i periòdica del Consell General."""

    def __init__(
        self,
        settings: Settings | None = None,
        store: CorpusStore | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.store = store or get_corpus_store()
        self._lock = asyncio.Lock()
        self._scheduler_task: asyncio.Task[None] | None = None
        self._bg_sync_task: asyncio.Task[None] | None = None
        self._is_running = False
        self._last_run_at: datetime | None = None
        self._next_run_at: datetime | None = None
        self._last_summary: DiariSyncRunSummary | None = None
        self._known_codes: set[str] = set()
        self._load_state()

    def _state_file(self) -> Path:
        return Path(self.settings.diari_sync_state_path)

    def _load_state(self) -> None:
        path = self._state_file()
        if not path.exists():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            self._known_codes = set(raw.get("known_codes", []))
            if raw.get("last_run_at"):
                self._last_run_at = datetime.fromisoformat(raw["last_run_at"])
            if raw.get("last_summary"):
                self._last_summary = DiariSyncRunSummary.model_validate(raw["last_summary"])
        except Exception as exc:
            logger.warning("No s'ha pogut llegir l'estat de sincronització (%s): %s", path, exc)

    def _save_state(self) -> None:
        path = self._state_file()
        payload = {
            "known_codes": sorted(self._known_codes),
            "last_run_at": self._last_run_at.isoformat() if self._last_run_at else None,
            "last_summary": self._last_summary.model_dump(mode="json") if self._last_summary else None,
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            logger.warning("No s'ha pogut desar l'estat de sincronització a %s: %s", path, exc)

    def _collect_indexed_keys(self) -> tuple[set[str], set[str]]:
        indexed = self.store.get_indexed_field_values(
            CollectionKey.CONSELL_GENERAL,
            ["expedient_id", "url_oficial"],
        )
        codes = {
            c.upper()
            for c in indexed.get("expedient_id", set())
            if c.upper().startswith(("DCG ", "ACTA ", "BCG "))
        }
        urls = {_normalize_url(u).lower() for u in indexed.get("url_oficial", set())}
        return codes | {c.upper() for c in self._known_codes}, urls

    def run_sync_blocking(
        self,
        request: DiariSyncRequest | None = None,
        http_client: httpx.Client | None = None,
        progress_cb: Callable[[str], None] | None = None,
    ) -> DiariSyncRunSummary:
        """Executa la descoberta, descàrrega de PDFs nous i indexació incremental a Qdrant."""
        req = request or DiariSyncRequest()
        started_at = datetime.now(timezone.utc)
        min_year = req.min_year or self.settings.diari_sync_min_year
        max_docs = req.max_docs or self.settings.diari_sync_max_docs_per_run

        def _emit(message: str) -> None:
            logger.info(message)
            if progress_cb:
                progress_cb(message)

        _emit("Consultant Qdrant i descobrint documents del Consell General...")
        indexed_codes_set, indexed_urls_set = self._collect_indexed_keys()
        errors: list[str] = []
        discovery_errors: list[str] = []
        indexed_codes: list[str] = []
        skipped_codes: list[str] = []
        chunks_indexed = 0
        processed_docs = 0
        already_indexed = 0

        own_client = http_client is None
        client = http_client or httpx.Client(
            headers=_HTTP_HEADERS,
            timeout=30.0,
            follow_redirects=True,
        )

        try:
            candidates: list[tuple[tuple[int, int, date, int], str, DiariCatalogEntry | SeuCatalogEntry]] = []

            if self.settings.seu_sync_enabled and (req.include_seu_actes or req.include_seu_bcg):
                try:
                    seu_entries = discover_seu_entries(
                        client=client,
                        settings=self.settings,
                        min_year=min_year,
                        max_year=req.max_year,
                        include_actes=req.include_seu_actes,
                        include_bcg=req.include_seu_bcg,
                    )
                    for entry in seu_entries:
                        kind_rank = 2 if entry.kind == "acta" else 1
                        sort_key = (
                            entry.year,
                            kind_rank,
                            entry.session_date or date(entry.year, 1, 1),
                            entry.number,
                        )
                        candidates.append((sort_key, entry.doc_code, entry))
                except httpx.HTTPError as exc:
                    logger.warning("Error consultant la Seu Electrònica: %s", exc)
                    discovery_errors.append(f"Seu Electrònica: {exc}")

            if req.include_archive or req.include_portlet:
                try:
                    diari_entries = discover_diari_entries(
                        client=client,
                        settings=self.settings,
                        min_year=min_year,
                        max_year=req.max_year,
                        include_archive=req.include_archive,
                        include_portlet=req.include_portlet,
                    )
                    for entry in diari_entries:
                        sort_key = (
                            entry.year,
                            0,
                            entry.session_date or date(entry.year, 1, 1),
                            entry.number,
                        )
                        candidates.append((sort_key, entry.dcg_code, entry))
                except httpx.HTTPError as exc:
                    logger.warning("Error consultant el Diari del Consell General: %s", exc)
                    discovery_errors.append(f"Diari Consell General: {exc}")

            if not candidates and discovery_errors:
                errors.extend(discovery_errors)

            candidates.sort(key=lambda item: item[0], reverse=True)

            pending: list[tuple[str, DiariCatalogEntry | SeuCatalogEntry]] = []
            for _sort_key, code, entry in candidates:
                pdf_norm = _normalize_url(entry.pdf_url).lower()
                detail_norm = (
                    _normalize_url(entry.detail_url).lower()
                    if isinstance(entry, DiariCatalogEntry)
                    else ""
                )
                is_known = (
                    code.upper() in indexed_codes_set
                    or pdf_norm in indexed_urls_set
                    or (bool(detail_norm) and detail_norm in indexed_urls_set)
                )
                if is_known and not req.force:
                    already_indexed += 1
                    skipped_codes.append(code)
                else:
                    pending.append((code, entry))

            if req.dry_run:
                finished_at = datetime.now(timezone.utc)
                summary = DiariSyncRunSummary(
                    started_at=started_at,
                    finished_at=finished_at,
                    status="dry_run",
                    discovered_total=len(candidates),
                    already_indexed=already_indexed,
                    processed_docs=0,
                    chunks_indexed=0,
                    indexed_codes=[code for code, _ in pending[:max_docs]],
                    skipped_codes=skipped_codes,
                    errors=errors,
                )
                self._last_summary = summary
                return summary

            batch = pending[:max_docs]
            _emit(
                f"Descoberts {len(candidates)} documents ({already_indexed} ja indexats). "
                f"Processant {len(batch)} nous..."
            )

            for idx, (code, entry) in enumerate(batch, start=1):
                doc_t0 = time.monotonic()
                _emit(f"[{idx}/{len(batch)}] Processant {code}...")
                try:
                    pdf_resp = client.get(entry.pdf_url)
                    pdf_resp.raise_for_status()
                    if isinstance(entry, SeuCatalogEntry):
                        docs = parse_seu_pdf_to_documents(
                            entry,
                            pdf_resp.content,
                            settings=self.settings,
                            enable_ocr=req.enable_ocr,
                            progress_cb=progress_cb,
                        )
                    else:
                        docs = parse_diari_pdf_to_documents(entry, pdf_resp.content)
                    if not docs:
                        err_msg = f"{code}: PDF sense text extraïble"
                        errors.append(err_msg)
                        _emit(f"[{idx}/{len(batch)}] AVÍS {err_msg}")
                        continue
                    upserted = self.store.upsert_documents(docs, batch_size=64)
                    processed_docs += 1
                    chunks_indexed += upserted
                    indexed_codes.append(code)
                    self._known_codes.add(code)
                    self._last_run_at = datetime.now(timezone.utc)
                    self._save_state()
                    elapsed = time.monotonic() - doc_t0
                    _emit(f"[{idx}/{len(batch)}] OK {code}: {upserted} fragments ({elapsed:.1f}s)")
                except Exception as exc:
                    logger.warning("Error indexant %s (%s): %s", code, entry.pdf_url, exc)
                    errors.append(f"{code}: {exc}")
                    _emit(f"[{idx}/{len(batch)}] ERROR {code}: {exc}")

            status: Literal["ok", "partial", "error", "dry_run"]
            if errors and processed_docs == 0:
                status = "error"
            elif errors:
                status = "partial"
            else:
                status = "ok"

            finished_at = datetime.now(timezone.utc)
            summary = DiariSyncRunSummary(
                started_at=started_at,
                finished_at=finished_at,
                status=status,
                discovered_total=len(candidates),
                already_indexed=already_indexed,
                processed_docs=processed_docs,
                chunks_indexed=chunks_indexed,
                indexed_codes=indexed_codes,
                skipped_codes=skipped_codes,
                errors=errors,
            )
            self._last_run_at = finished_at
            self._last_summary = summary
            self._save_state()
            return summary
        except Exception as exc:
            finished_at = datetime.now(timezone.utc)
            errors.append(str(exc))
            summary = DiariSyncRunSummary(
                started_at=started_at,
                finished_at=finished_at,
                status="error",
                discovered_total=0,
                already_indexed=0,
                processed_docs=processed_docs,
                chunks_indexed=chunks_indexed,
                indexed_codes=indexed_codes,
                skipped_codes=skipped_codes,
                errors=errors,
            )
            self._last_run_at = finished_at
            self._last_summary = summary
            self._save_state()
            return summary
        finally:
            if own_client:
                client.close()

    async def run_sync_async(self, request: DiariSyncRequest | None = None) -> DiariSyncRunSummary:
        async with self._lock:
            self._is_running = True
            try:
                return await asyncio.to_thread(self.run_sync_blocking, request)
            finally:
                self._is_running = False

    async def trigger_sync(self, request: DiariSyncRequest) -> DiariSyncRunSummary | DiariSyncStatusResponse:
        if request.background:
            if not self._is_running and (self._bg_sync_task is None or self._bg_sync_task.done()):
                self._bg_sync_task = asyncio.create_task(self.run_sync_async(request))
            return self.get_status()
        return await self.run_sync_async(request)

    def get_status(self) -> DiariSyncStatusResponse:
        indexed_count = len(self._known_codes)
        if indexed_count == 0:
            with suppress(Exception):
                codes, _ = self._collect_indexed_keys()
                indexed_count = len(codes)
        return DiariSyncStatusResponse(
            scheduler_enabled=self.settings.diari_sync_enabled,
            interval_hours=self.settings.diari_sync_interval_hours,
            is_running=self._is_running,
            last_run_at=self._last_run_at,
            next_run_at=self._next_run_at,
            indexed_sessions_count=indexed_count,
            last_summary=self._last_summary,
        )

    async def _scheduler_loop(self) -> None:
        delay = max(1, int(self.settings.diari_sync_startup_delay_seconds))
        interval = max(60.0, float(self.settings.diari_sync_interval_hours) * 3600.0)
        self._next_run_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
        try:
            await asyncio.sleep(delay)
            while True:
                if not self._is_running:
                    await self.run_sync_async(DiariSyncRequest())
                self._next_run_at = datetime.now(timezone.utc) + timedelta(seconds=interval)
                await asyncio.sleep(interval)
        except asyncio.CancelledError:
            self._next_run_at = None
            raise

    def start_scheduler(self) -> None:
        if not self.settings.diari_sync_enabled:
            return
        if self._scheduler_task is None or self._scheduler_task.done():
            self._scheduler_task = asyncio.create_task(self._scheduler_loop())

    async def stop_scheduler(self) -> None:
        for task in (self._scheduler_task, self._bg_sync_task):
            if task and not task.done():
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
        self._scheduler_task = None
        self._bg_sync_task = None
        self._next_run_at = None


@lru_cache(maxsize=1)
def get_diari_sync_service() -> DiariSyncService:
    return DiariSyncService()
