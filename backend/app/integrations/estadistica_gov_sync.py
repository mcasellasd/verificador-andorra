from __future__ import annotations

import asyncio
import csv
import html
import io
import json
import logging
import re
import tempfile
import time
from collections.abc import Callable
from contextlib import suppress
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import httpx
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.corpus.ingestion import (
    chunk_text_preserving_headers,
    format_table_as_markdown,
    parse_pdf_tables_to_markdown,
    validate_metadata_for_collection,
)
from app.corpus.qdrant_store import CorpusStore, get_corpus_store
from app.models.corpus import CollectionKey, OfficialDocumentInput

logger = logging.getLogger(__name__)

_HTTP_HEADERS = {
    "User-Agent": "VerificadorAndorraBot/1.0 (+https://www.estadistica.ad)",
    "Accept-Language": "ca,en;q=0.8",
}

SIGDDE_BASE_URL = "https://sig.govern.ad/SIGDDE.Public"
SIGDDE_API_BASE_URL = "https://sig.govern.ad/Sigdde.Public/estadistiquesdades/api"
ESTADISTICA_PORTAL_PUB_URL = (
    "https://www.estadistica.ad/portal/apps/sites/#/estadistica-ca/pages/publicacio"
)
CASS_STATS_URL = "https://www.cass.ad/estadistiques"

# Divisions oficials comprovades de l'API pública d'Estadística (estadistiquesdades/api/data)
CURATED_API_DIVISIONS: tuple[dict[str, Any], ...] = (
    {
        "id_division": 629,
        "code": "api-div-629-ipc-bopa",
        "title": "IPC anual oficial d'Andorra publicat al BOPA (sèrie històrica oficial)",
        "indicador": "IPC anual (%) oficial (publicat al BOPA)",
        "unitat": "% variació anual",
        "organisme": "Departament d'Estadística",
        "start_date": "2010",
        "etiquetes": ["IPC", "inflació", "BOPA", "preus", "sèrie històrica", "API oficial"],
    },
    {
        "id_division": 2641,
        "code": "api-div-2641-ipc-avancat",
        "title": "IPC avançat d'Andorra (Base 2021) — sèrie mensual oficial",
        "indicador": "IPC avançat (Base 2021)",
        "unitat": "índex / %",
        "organisme": "Departament d'Estadística",
        "start_date": "2023/01",
        "etiquetes": ["IPC", "IPC avançat", "inflació", "preus", "sèrie mensual", "API oficial"],
    },
    {
        "id_division": 797,
        "code": "api-div-797-poblacio-total",
        "title": "Població total del Principat d'Andorra (sèrie històrica oficial)",
        "indicador": "Població total d'Andorra",
        "unitat": "habitants",
        "organisme": "Departament d'Estadística",
        "start_date": "2010",
        "etiquetes": ["població", "demografia", "habitants", "sèrie històrica", "API oficial"],
    },
    {
        "id_division": 798,
        "code": "api-div-798-poblacio-parroquia",
        "title": "Població d'Andorra per parròquia (sèrie històrica oficial)",
        "indicador": "Població per parròquia",
        "unitat": "habitants",
        "organisme": "Departament d'Estadística",
        "start_date": "2012",
        "etiquetes": ["població", "parròquies", "demografia", "sèrie històrica", "API oficial"],
    },
    {
        "id_division": 1247,
        "code": "api-div-1247-immigracio-total",
        "title": "Immigració total a Andorra (sèrie històrica oficial)",
        "indicador": "Immigració total",
        "unitat": "persones",
        "organisme": "Departament d'Estadística",
        "start_date": "2012",
        "etiquetes": ["immigració", "migracions", "població", "sèrie històrica", "API oficial"],
    },
    {
        "id_division": 1251,
        "code": "api-div-1251-immigracio-nacionalitat",
        "title": "Immigració a Andorra per nacionalitat (sèrie històrica oficial)",
        "indicador": "Immigració per nacionalitat",
        "unitat": "persones",
        "organisme": "Departament d'Estadística",
        "start_date": "2015",
        "etiquetes": ["immigració", "nacionalitats", "demografia", "sèrie històrica", "API oficial"],
    },
    {
        "id_division": 409,
        "code": "api-div-409-salari-mitja-total",
        "title": "Salari mitjà total declarat a Andorra (sèrie històrica oficial)",
        "indicador": "Salari mitjà total",
        "unitat": "EUR/mes",
        "organisme": "Departament d'Estadística",
        "start_date": "2015",
        "etiquetes": ["salaris", "salari mitjà", "CASS", "mercat laboral", "sèrie històrica", "API oficial"],
    },
    {
        "id_division": 410,
        "code": "api-div-410-salari-mitja-sector",
        "title": "Salari mitjà per sector d'activitat a Andorra (sèrie històrica oficial)",
        "indicador": "Salari mitjà per sector d'activitat",
        "unitat": "EUR/mes",
        "organisme": "Departament d'Estadística",
        "start_date": "2018",
        "etiquetes": ["salaris", "sectors", "CASS", "mercat laboral", "sèrie històrica", "API oficial"],
    },
    {
        "id_division": 389,
        "code": "api-div-389-assalariats-total",
        "title": "Nombre total de persones assalariades a Andorra (sèrie històrica oficial)",
        "indicador": "Nombre d'assalariats total",
        "unitat": "persones",
        "organisme": "Departament d'Estadística",
        "start_date": "2015",
        "etiquetes": ["assalariats", "ocupació", "CASS", "mercat laboral", "sèrie històrica", "API oficial"],
    },
    {
        "id_division": 455,
        "code": "api-div-455-demandants-ocupacio",
        "title": "Demandants d'ocupació a finals de mes total (sèrie històrica oficial)",
        "indicador": "Demandants d'ocupació (atur registrat)",
        "unitat": "persones",
        "organisme": "Departament d'Estadística",
        "start_date": "2018",
        "etiquetes": ["atur", "demandants", "Servei d'Ocupació", "mercat laboral", "API oficial"],
    },
    {
        "id_division": 743,
        "code": "api-div-743-preu-lloguer",
        "title": "Preu mitjà del lloguer d'habitatges a Andorra (sèrie històrica oficial)",
        "indicador": "Preu mitjà del lloguer d'habitatges",
        "unitat": "EUR/mes",
        "organisme": "Departament d'Estadística",
        "start_date": "2012",
        "etiquetes": ["habitatge", "lloguer", "preus", "sèrie històrica", "API oficial"],
    },
    {
        "id_division": 1528,
        "code": "api-div-1528-sobrecarrega-habitatge",
        "title": "Població amb sobrecàrrega dels costos de l'habitatge a Andorra (sèrie oficial)",
        "indicador": "Sobrecàrrega dels costos de l'habitatge",
        "unitat": "% població",
        "organisme": "Departament d'Estadística",
        "start_date": "2015",
        "etiquetes": ["habitatge", "sobrecàrrega", "condicions de vida", "sèrie històrica", "API oficial"],
    },
    {
        "id_division": 605,
        "code": "api-div-605-pib-agregats",
        "title": "Estimació del Producte Interior Brut (PIB) d'Andorra — Agregats (sèrie històrica oficial)",
        "indicador": "PIB d'Andorra (agregats)",
        "unitat": "M€ / %",
        "organisme": "Departament d'Estadística",
        "start_date": "2012",
        "etiquetes": ["PIB", "macroeconomia", "creixement econòmic", "sèrie històrica", "API oficial"],
    },
    {
        "id_division": 606,
        "code": "api-div-606-pib-vab-sectors",
        "title": "Estimació del PIB — Valor Afegit Brut (VAB) nominal per sectors (sèrie oficial)",
        "indicador": "VAB nominal per sectors",
        "unitat": "M€",
        "organisme": "Departament d'Estadística",
        "start_date": "2015",
        "etiquetes": ["PIB", "VAB", "sectors econòmics", "macroeconomia", "API oficial"],
    },
    {
        "id_division": 98,
        "code": "api-div-98-consum-electric-feda",
        "title": "Consum d'energia elèctrica a Andorra — Clients FEDA (sèrie històrica oficial)",
        "indicador": "Consum d'energia elèctrica (clients FEDA)",
        "unitat": "MWh",
        "organisme": "FEDA",
        "start_date": "2012",
        "etiquetes": ["FEDA", "energia", "consum elèctric", "electricitat", "sèrie històrica", "API oficial"],
    },
    {
        "id_division": 97,
        "code": "api-div-97-consum-energia-tep",
        "title": "Consum total d'energia a Andorra en TEP (sèrie històrica oficial)",
        "indicador": "Consum d'energia en TEP",
        "unitat": "TEP",
        "organisme": "FEDA",
        "start_date": "2012",
        "etiquetes": ["FEDA", "energia", "TEP", "transició energètica", "sèrie històrica", "API oficial"],
    },
    {
        "id_division": 214,
        "code": "api-div-214-turistes-total",
        "title": "Nombre de turistes a Andorra (sèrie històrica oficial)",
        "indicador": "Nombre de turistes",
        "unitat": "turistes",
        "organisme": "Departament d'Estadística",
        "start_date": "2012",
        "etiquetes": ["turisme", "turistes", "visitants", "sèrie històrica", "API oficial"],
    },
)

# Mapa de codis d'activitat estadística d'Andorra a organisme, unitat i etiquetes
_ACTIVITY_HINTS: list[tuple[re.Pattern[str], str, str, list[str]]] = [
    (
        re.compile(r"\b(A134|A135|A136|pressupost|finances p[uú]bliques|deute p[uú]blic|liquidaci[oó])\b", re.I),
        "Govern d'Andorra (Pressupost)",
        "M€ / %",
        ["pressupost", "finances públiques", "despesa pública", "ingressos públics"],
    ),
    (
        re.compile(r"\b(A142|ipc|[ií]ndex de preus de consum|inflaci[oó])\b", re.I),
        "Departament d'Estadística",
        "% variació",
        ["IPC", "inflació", "preus", "consum"],
    ),
    (
        re.compile(r"\b(A149|salaris?|assalariats?|massa salarial)\b", re.I),
        "Departament d'Estadística",
        "EUR/mes",
        ["salaris", "salari mitjà", "salari medià", "assalariats", "CASS", "treball"],
    ),
    (
        re.compile(r"\b(A059|A062|habitatge|lloguer|immobili[aà]r|construcci[oó])\b", re.I),
        "Departament d'Estadística",
        "habitatges / EUR",
        ["habitatge", "lloguer", "parc d'habitatges", "prestacions lloguer"],
    ),
    (
        re.compile(r"\b(A001|A003|poblaci[oó]|censos? parroquials?|demografia|naixements|defuncions)\b", re.I),
        "Departament d'Estadística",
        "habitants / persones",
        ["població", "demografia", "parròquies", "censos"],
    ),
    (
        re.compile(r"\b(A010|A020|estrangers|perm[ií]s de resid[eè]ncia|autoritzacions de treball|immigraci[oó]|quotes)\b", re.I),
        "Departament d'Estadística",
        "autoritzacions / persones",
        ["immigració", "permisos de residència", "autoritzacions de treball", "quotes", "temporers"],
    ),
    (
        re.compile(r"\b(A123|tur[ií]st|visitants|excursionistes|pernoctacions|ocupaci[oó] hotelera)\b", re.I),
        "Departament d'Estadística",
        "visitants / turistes",
        ["turisme", "visitants", "fronteres", "pernoctacions"],
    ),
    (
        re.compile(r"\b(A115|energia|el[eè]ctric|carburants|A147)\b", re.I),
        "Departament d'Estadística",
        "MWh / tep / EUR",
        ["energia", "FEDA", "consum elèctric", "carburants"],
    ),
    (
        re.compile(r"\b(A088|A089|A090|pib|producte interior brut|previsions macroecon[oò]miques|comptes nacionals)\b", re.I),
        "Departament d'Estadística",
        "M€ / % PIB",
        ["PIB", "macroeconomia", "previsions", "creixement econòmic"],
    ),
    (
        re.compile(r"\b(A019|servei d['’]ocupaci[oó]|atur|demandants)\b", re.I),
        "Departament d'Estadística",
        "persones",
        ["ocupació", "atur", "mercat laboral", "Servei d'Ocupació"],
    ),
    (
        re.compile(r"\b(A053|A054|A055|A056|A057|pensions|prestacions|ajuts econ[oò]mics)\b", re.I),
        "Departament d'Estadística",
        "beneficiaris / EUR",
        ["prestacions socials", "pensions", "ajuts", "afers socials"],
    ),
    (
        re.compile(r"\b(A137|personal del sector p[uú]blic)\b", re.I),
        "Govern d'Andorra (Pressupost)",
        "persones / places",
        ["sector públic", "funció pública", "personal públic"],
    ),
    (
        re.compile(r"\b(A141|comer[cç] exterior|importacions|exportacions|duana)\b", re.I),
        "Departament d'Estadística",
        "M€ / índex",
        ["comerç exterior", "importacions", "exportacions"],
    ),
    (
        re.compile(r"\b(A102|A234|comer[cç] al detall|grans superf[ií]cies|vendes)\b", re.I),
        "Departament d'Estadística",
        "índex / %",
        ["comerç", "vendes", "consum", "conjuntura"],
    ),
    (
        re.compile(r"\b(A118|A239|transport p[uú]blic|vehicles|mobilitat)\b", re.I),
        "Departament d'Estadística",
        "viatgers / vehicles",
        ["mobilitat", "transport públic", "vehicles", "trànsit"],
    ),
    (
        re.compile(r"\b(A175|A177|A178|andorra en xifres|butllet[ií] mensual|actualitat estad[ií]stica)\b", re.I),
        "Departament d'Estadística",
        "indicadors múltiples",
        ["conjuntura", "Andorra en xifres", "indicadors macroeconòmics", "síntesi oficial"],
    ),
    (
        re.compile(r"\b(banca|entitats banc[aà]ries|sistema financer|afa|solv[eè]ncia)\b", re.I),
        "AFA",
        "M€ / %",
        ["AFA", "sistema financer", "banca", "actius sota gestió"],
    ),
]

_CASS_PRIORITY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Assalariats\s+i\s+salari\s+per\s+sector", re.I),
    re.compile(r"WEB\d{6}\s+(?:Assalariats|Beneficiaris|Moviment)", re.I),
    re.compile(r"Dimensi[oó]\s+empreses", re.I),
    re.compile(r"Pensions|Jubilaci[oó]|Cotitzants|Mem[oò]ria", re.I),
)


class EstadisticaCatalogEntry(BaseModel):
    """Publicació oficial descoberta al portal del Departament d'Estadística."""

    pub_id: str
    code: str
    title: str
    pub_date: date
    category: str = "Notes de premsa"
    portal_url: str
    detail_url: str


class CassPdfEntry(BaseModel):
    """Document PDF estadístic descobert al portal oficial de la CASS."""

    code: str
    title: str
    pub_date: date
    periode: str
    pdf_url: str
    indicador: str
    etiquetes: list[str] = Field(default_factory=list)


class EstadisticaSyncRequest(BaseModel):
    """Paràmetres d'execució d'una sincronització d'Estadística, Pressupostos i CASS."""

    min_year: int | None = Field(default=None, ge=2010, le=2100)
    max_year: int | None = Field(default=None, ge=2010, le=2100)
    max_docs: int | None = Field(default=None, ge=1, le=1000)
    include_publicacions: bool = True
    include_pdfs: bool = True
    include_api: bool = True
    include_cass: bool = True
    include_seed_baseline: bool = True
    max_pages: int = Field(default=5, ge=1, le=30)
    max_cass_pdfs: int = Field(default=20, ge=0, le=200)
    force: bool = False
    dry_run: bool = False
    background: bool = False


class EstadisticaSyncRunSummary(BaseModel):
    """Resum d'una execució de sincronització de `estadistica_gov`."""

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


class EstadisticaSyncStatusResponse(BaseModel):
    """Estat actual del servei de sincronització d'`estadistica_gov`."""

    scheduler_enabled: bool
    interval_hours: float
    is_running: bool
    last_run_at: datetime | None = None
    next_run_at: datetime | None = None
    indexed_docs_count: int = 0
    last_summary: EstadisticaSyncRunSummary | None = None


def _clean_html_text(fragment: str) -> str:
    text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", fragment, flags=re.S | re.I)
    text = re.sub(r"<br\s*/?>|</p>|</div>|</li>|</tr>|</h[1-6]>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t\r]+", " ", ln).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    return "\n".join(lines)


def _extract_html_tables_as_markdown(fragment: str) -> list[str]:
    tables_md: list[str] = []
    for table_html in re.findall(r"<table[^>]*>(.*?)</table>", fragment, flags=re.S | re.I):
        rows: list[list[str]] = []
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", table_html, flags=re.S | re.I):
            cells = re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, flags=re.S | re.I)
            cleaned = [
                re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c))).strip()
                for c in cells
            ]
            if any(cleaned):
                rows.append(cleaned)
        if len(rows) >= 2:
            md = format_table_as_markdown(rows)
            if md:
                tables_md.append(md)
    return tables_md


def _parse_dmy_date(raw: str) -> date | None:
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", raw)
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def _infer_period_from_title(title: str, fallback_date: date) -> str:
    # Ex: "Període 2026-2031", "Temporada Hivern 2026-2027", "3r trimestre del 2026", "Novembre del 2026", "Any 2025"
    patterns = [
        r"(Per[ií]ode\s+\d{4}\s*[-–]\s*\d{4})",
        r"(Temporada\s+[^.,;]+?\d{4}[-–]\d{4})",
        r"(\d(?:r|n|t)\s+trimestre(?:\s+del?)?\s+\d{4})",
        r"((?:Gener|Febrer|Mar[cç]|Abril|Maig|Juny|Juliol|Agost|Setembre|Octubre|Novembre|Desembre)(?:\s*[-–]\s*(?:Gener|Febrer|Mar[cç]|Abril|Maig|Juny|Juliol|Agost|Setembre|Octubre|Novembre|Desembre))?(?:\s+del?|\s+de)?\s+\d{4})",
        r"(Any\s+\d{4})",
        r"(\d{4}\s*[-–]\s*\d{4})",
        r"(\b20\d{2}\b)",
    ]
    for pat in patterns:
        m = re.search(pat, title, flags=re.I)
        if m:
            return re.sub(r"\s+", " ", m.group(1)).strip()
    return fallback_date.strftime("%Y-%m")


def _classify_estadistica_metadata(
    title: str,
    category: str = "",
) -> tuple[str, str, list[str]]:
    """Retorna (organisme, unitat, etiquetes) a partir del títol oficial."""
    organisme = "Departament d'Estadística"
    unitat = "dades oficials"
    tags: list[str] = ["estadística oficial", "Andorra"]
    if category:
        tags.append(category.lower())

    for pattern, org, unit, extra_tags in _ACTIVITY_HINTS:
        if pattern.search(title):
            organisme = org
            unitat = unit
            tags.extend(extra_tags)
            break

    # Deduplicació preservant ordre
    seen: set[str] = set()
    deduped: list[str] = []
    for tag in tags:
        key = tag.lower().strip()
        if key and key not in seen:
            seen.add(key)
            deduped.append(tag.strip())
    return organisme, unitat, deduped[:10]


def discover_sigdde_publications(
    client: httpx.Client,
    min_year: int = 2024,
    max_year: int | None = None,
    max_pages: int = 5,
    page_size: int = 100,
) -> list[EstadisticaCatalogEntry]:
    """Descobreix publicacions i notes de premsa oficials del Departament d'Estadística."""
    discovered: list[EstadisticaCatalogEntry] = []
    seen_ids: set[str] = set()

    for page in range(1, max_pages + 1):
        url = f"{SIGDDE_BASE_URL}/Publicacions?q=&Idioma=ca&pageSize={page_size}&page={page}"
        resp = client.get(url, headers=_HTTP_HEADERS)
        resp.raise_for_status()
        body = resp.text

        blocks = body.split('<div class="media entrada">')[1:]
        if not blocks:
            break

        page_oldest_year: int | None = None
        for block in blocks:
            id_m = re.search(r"Id=(\d+)", block)
            if not id_m:
                continue
            pub_id = id_m.group(1)
            if pub_id in seen_ids:
                continue

            spans = re.findall(r'<span[^>]*class="mr-4"[^>]*>(.*?)</span>', block, flags=re.S)
            pub_date = _parse_dmy_date(spans[0]) if spans else None
            if pub_date is None:
                pub_date = _parse_dmy_date(block) or date.today()
            category = _clean_html_text(spans[1]) if len(spans) >= 2 else "Notes de premsa"

            title_m = re.search(r"<h[345][^>]*>(.*?)</h[345]>", block, flags=re.S | re.I)
            title = _clean_html_text(title_m.group(1)) if title_m else ""
            if not title:
                continue

            if page_oldest_year is None or pub_date.year < page_oldest_year:
                page_oldest_year = pub_date.year

            if pub_date.year < min_year:
                continue
            if max_year is not None and pub_date.year > max_year:
                continue

            seen_ids.add(pub_id)
            portal_url = f"{ESTADISTICA_PORTAL_PUB_URL}?Idioma=ca&Id={pub_id}&IdCat=4"
            detail_url = f"{SIGDDE_BASE_URL}/Publicacions/Publicacio?Idioma=ca&Id={pub_id}"
            discovered.append(
                EstadisticaCatalogEntry(
                    pub_id=pub_id,
                    code=f"est-pub-{pub_id}",
                    title=title,
                    pub_date=pub_date,
                    category=category or "Notes de premsa",
                    portal_url=portal_url,
                    detail_url=detail_url,
                )
            )

        if page_oldest_year is not None and page_oldest_year < min_year:
            break

    return discovered


def parse_sigdde_publication_detail(
    client: httpx.Client,
    entry: EstadisticaCatalogEntry,
    include_pdfs: bool = True,
    max_pdf_bytes: int = 12_000_000,
    max_pdf_pages: int = 12,
) -> list[OfficialDocumentInput]:
    """Llegeix la fitxa oficial d'una publicació (i el seu PDF opcional) en documents indexables."""
    resp = client.get(entry.detail_url, headers=_HTTP_HEADERS)
    resp.raise_for_status()
    page_html = resp.text

    # Extraiem la zona principal del contingut (evitant header/footer)
    body_start = page_html.find("<body")
    main_html = page_html[body_start:] if body_start != -1 else page_html

    # Enllaços a PDFs oficials adjunts
    pdf_urls: list[str] = []
    for raw_href in re.findall(r'href=["\']([^"\']+\.pdf[^"\']*)["\']', main_html, flags=re.I):
        full_url = urljoin(f"{SIGDDE_BASE_URL}/", html.unescape(raw_href))
        if "Politica" in full_url or "Galetes" in full_url:
            continue
        if full_url not in pdf_urls:
            pdf_urls.append(full_url)

    # Text net de la fitxa web
    clean_text = _clean_html_text(main_html)
    # Retallem boilerplate inicial/final
    for marker in ("Activitat estadística i dades relacionades", "Tornar a publicacions"):
        idx = clean_text.find(marker)
        if idx > 120:
            clean_text = clean_text[:idx].strip()

    html_tables = _extract_html_tables_as_markdown(main_html)
    pdf_tables: list[str] = []
    pdf_text_blocks: list[str] = []

    if include_pdfs and pdf_urls:
        primary_pdf_url = pdf_urls[0]
        try:
            pdf_resp = client.get(primary_pdf_url, headers=_HTTP_HEADERS, timeout=30.0)
            if pdf_resp.status_code == 200 and 0 < len(pdf_resp.content) <= max_pdf_bytes:
                with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                    tmp.write(pdf_resp.content)
                    tmp_path = Path(tmp.name)
                try:
                    pages = parse_pdf_tables_to_markdown(tmp_path)
                    for p in pages[:max_pdf_pages]:
                        if p.get("text"):
                            pdf_text_blocks.append(f"[Pàgina {p['page']}]\n{p['text']}")
                        for tbl in p.get("tables_markdown") or []:
                            if tbl and len(pdf_tables) < 6:
                                pdf_tables.append(tbl)
                finally:
                    tmp_path.unlink(missing_ok=True)
        except Exception as exc:
            logger.debug("No s'ha pogut extreure PDF %s: %s", primary_pdf_url, exc)

    combined_tables = html_tables + pdf_tables
    taula_md = "\n\n".join(combined_tables[:4])[:6000]

    parts: list[str] = [
        f"{entry.title} (Data de publicació oficial: {entry.pub_date.isoformat()}).",
    ]
    if clean_text and len(clean_text) > 40:
        parts.append(clean_text)
    if pdf_text_blocks:
        pdf_joined = "\n\n".join(pdf_text_blocks)
        # Limitem a un volum manejable per publicació (evita explosions en anuaris de 150 pàgines)
        parts.append(pdf_joined[:12000])

    full_text = "\n\n".join(parts).strip()
    if len(full_text) < 40:
        return []

    organisme, unitat, etiquetes = _classify_estadistica_metadata(entry.title, entry.category)
    periode = _infer_period_from_title(entry.title, entry.pub_date)
    indicador = re.sub(r"^A\d{3}\.\s*", "", entry.title).strip()[:180]

    metadata = validate_metadata_for_collection(
        CollectionKey.ESTADISTICA_GOV,
        {
            "titol_taula": entry.title[:240],
            "data_publicacio": entry.pub_date.isoformat(),
            "indicador": indicador or entry.title[:180],
            "periode": periode,
            "unitat": unitat,
            "organisme": organisme,
            "taula_markdown": taula_md,
            "url_oficial": pdf_urls[0] if pdf_urls else entry.portal_url,
            "etiquetes": etiquetes,
        },
    )

    chunks = chunk_text_preserving_headers(full_text, max_chars=1400, overlap_chars=160)
    docs: list[OfficialDocumentInput] = []
    for idx, chunk in enumerate(chunks):
        chunk_meta = dict(metadata)
        chunk_meta["chunk_index"] = idx + 1
        chunk_meta["total_chunks"] = len(chunks)
        chunk_meta["source_code"] = entry.code
        # Adjunta la taula markdown al primer fragment per mantenir la mida del payload neta
        if idx > 0:
            chunk_meta["taula_markdown"] = ""
        docs.append(
            OfficialDocumentInput(
                id=f"{entry.code}-chunk-{idx + 1}",
                collection=CollectionKey.ESTADISTICA_GOV,
                text=chunk,
                metadata=chunk_meta,
            )
        )
    return docs


def fetch_api_division_document(
    client: httpx.Client,
    spec: dict[str, Any],
    end_year: int | None = None,
) -> OfficialDocumentInput | None:
    """Consulta l'API CSV oficial de `estadistica.ad` i retorna un document estructurat."""
    end_yr = end_year or date.today().year
    start_date = str(spec.get("start_date", "2015"))
    end_date = f"{end_yr}/12" if "/" in start_date else str(end_yr)
    params = {
        "file": "csv",
        "idDivision": str(spec["id_division"]),
        "startDate": start_date,
        "endDate": end_date,
        "language": "ca",
    }
    url = f"{SIGDDE_API_BASE_URL}/data"
    resp = client.get(url, params=params, headers=_HTTP_HEADERS, timeout=30.0)
    if resp.status_code == 429:
        time.sleep(15.0)
        resp = client.get(url, params=params, headers=_HTTP_HEADERS, timeout=30.0)
    resp.raise_for_status()

    raw_csv = resp.content.decode("utf-8-sig", errors="replace").strip()
    if not raw_csv or raw_csv.startswith("{"):
        return None

    reader = csv.reader(io.StringIO(raw_csv), delimiter=";")
    rows = [r for r in reader if any(cell.strip() for cell in r)]
    if len(rows) < 2:
        return None

    # Limita a les 18 columnes més recents si és una sèrie mensual molt llarga
    header = rows[0]
    if len(header) > 18:
        keep_idxs = [0, 1] + list(range(len(header) - 16, len(header)))
        rows = [[r[i] if i < len(r) else "" for i in keep_idxs] for r in rows]
        header = rows[0]

    # Limita a màxim 30 files per evitar payloads gegants
    if len(rows) > 31:
        rows = rows[:31]

    taula_md = format_table_as_markdown(rows)
    periods = [c.strip() for c in header[2:] if c.strip()]
    periode = f"{periods[0]}-{periods[-1]}" if len(periods) >= 2 else (periods[0] if periods else str(end_yr))

    # Resum narratiu precís amb els darrers valors
    summary_lines = [
        f"Sèrie oficial del Departament d'Estadística d'Andorra (API pública, divisió {spec['id_division']}): {spec['title']}.",
        f"Període cobert: {periode}. Unitat: {spec['unitat']}.",
    ]
    for row in rows[1:8]:
        desc = row[1].strip() if len(row) > 1 else row[0].strip()
        pairs = [
            f"{header[i].strip()}: {row[i].strip()}"
            for i in range(max(2, len(header) - 6), min(len(header), len(row)))
            if row[i].strip()
        ]
        if desc and pairs:
            summary_lines.append(f"- {desc}: " + "; ".join(pairs) + ".")

    text = "\n".join(summary_lines)
    metadata = validate_metadata_for_collection(
        CollectionKey.ESTADISTICA_GOV,
        {
            "titol_taula": spec["title"],
            "data_publicacio": date.today().isoformat(),
            "indicador": spec["indicador"],
            "periode": periode,
            "unitat": spec["unitat"],
            "organisme": spec.get("organisme", "Departament d'Estadística"),
            "taula_markdown": taula_md[:6000],
            "url_oficial": f"{url}?file=csv&idDivision={spec['id_division']}&startDate={start_date}&endDate={end_date}&language=ca",
            "etiquetes": list(spec.get("etiquetes", [])),
        },
    )
    metadata["chunk_index"] = 1
    metadata["total_chunks"] = 1
    metadata["source_code"] = spec["code"]

    return OfficialDocumentInput(
        id=spec["code"],
        collection=CollectionKey.ESTADISTICA_GOV,
        text=text,
        metadata=metadata,
    )


def discover_cass_pdfs(
    client: httpx.Client,
    min_year: int = 2025,
    max_pdfs: int = 20,
) -> list[CassPdfEntry]:
    """Descobreix informes estadístics oficials en PDF al portal de la CASS."""
    resp = client.get(CASS_STATS_URL, headers=_HTTP_HEADERS, timeout=25.0)
    resp.raise_for_status()
    raw_links = re.findall(r'href=["\']([^"\']+\.pdf)["\']', resp.text, flags=re.I)

    entries: list[CassPdfEntry] = []
    seen_urls: set[str] = set()

    for href in raw_links:
        full_url = urljoin("https://www.cass.ad", html.unescape(href))
        if full_url in seen_urls:
            continue
        filename = unquote(Path(urlparse(full_url).path).name)
        if not any(pat.search(filename) for pat in _CASS_PRIORITY_PATTERNS):
            continue

        # Detectem any i mes al nom del fitxer (ex. 202609, WEB112026, 202504)
        pub_date: date | None = None
        periode = ""
        m_ym = re.search(r"(20\d{2})(0[1-9]|1[0-2])", filename)
        m_my = re.search(r"WEB(0[1-9]|1[0-2])(20\d{2})", filename, flags=re.I)
        if m_my:
            yr, mo = int(m_my.group(2)), int(m_my.group(1))
            pub_date = date(yr, mo, 1)
            periode = f"{yr}-{mo:02d}"
        elif m_ym:
            yr, mo = int(m_ym.group(1)), int(m_ym.group(2))
            pub_date = date(yr, mo, 1)
            periode = f"{yr}-{mo:02d}"
        else:
            m_y = re.search(r"(20\d{2})", filename)
            if m_y:
                yr = int(m_y.group(1))
                pub_date = date(yr, 1, 1)
                periode = str(yr)

        if pub_date is None or pub_date.year < min_year:
            continue

        seen_urls.add(full_url)
        clean_name = re.sub(r"\.pdf$", "", filename, flags=re.I).replace("_", " ").strip()
        slug = re.sub(r"[^a-z0-9]+", "-", clean_name.lower()).strip("-")[:60]

        tags = ["CASS", "seguretat social", "estadística oficial"]
        if re.search(r"salari|assalariat", clean_name, re.I):
            tags.extend(["salaris", "assalariats", "mercat laboral"])
        if re.search(r"beneficiari|pensi", clean_name, re.I):
            tags.extend(["pensions", "beneficiaris", "prestacions"])
        if re.search(r"empresa|dimensi", clean_name, re.I):
            tags.extend(["empreses", "teixit empresarial"])

        entries.append(
            CassPdfEntry(
                code=f"cass-{slug}",
                title=f"CASS — {clean_name}",
                pub_date=pub_date,
                periode=periode,
                pdf_url=full_url,
                indicador=clean_name,
                etiquetes=tags,
            )
        )

    # Prioritza els més recents primer
    entries.sort(key=lambda e: (e.pub_date, e.code), reverse=True)
    return entries[:max_pdfs]


def parse_cass_pdf_to_documents(
    client: httpx.Client,
    entry: CassPdfEntry,
    max_pdf_bytes: int = 10_000_000,
    max_pdf_pages: int = 8,
) -> list[OfficialDocumentInput]:
    """Descarrega i extreu text i taules Markdown d'un PDF estadístic oficial de la CASS."""
    resp = client.get(entry.pdf_url, headers=_HTTP_HEADERS, timeout=30.0)
    resp.raise_for_status()
    if not resp.content or len(resp.content) > max_pdf_bytes:
        return []

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(resp.content)
        tmp_path = Path(tmp.name)

    text_blocks: list[str] = []
    tables_md: list[str] = []
    try:
        pages = parse_pdf_tables_to_markdown(tmp_path)
        for p in pages[:max_pdf_pages]:
            if p.get("text"):
                text_blocks.append(f"[Pàgina {p['page']}]\n{p['text']}")
            for tbl in p.get("tables_markdown") or []:
                if tbl and len(tables_md) < 4:
                    tables_md.append(tbl)
    finally:
        tmp_path.unlink(missing_ok=True)

    full_text = f"{entry.title} (Període: {entry.periode}).\n\n" + "\n\n".join(text_blocks)
    full_text = full_text[:10000].strip()
    if len(full_text) < 40:
        return []

    metadata = validate_metadata_for_collection(
        CollectionKey.ESTADISTICA_GOV,
        {
            "titol_taula": entry.title[:240],
            "data_publicacio": entry.pub_date.isoformat(),
            "indicador": entry.indicador[:180],
            "periode": entry.periode,
            "unitat": "persones / EUR",
            "organisme": "CASS",
            "taula_markdown": "\n\n".join(tables_md)[:6000],
            "url_oficial": entry.pdf_url,
            "etiquetes": entry.etiquetes,
        },
    )

    chunks = chunk_text_preserving_headers(full_text, max_chars=1400, overlap_chars=150)
    docs: list[OfficialDocumentInput] = []
    for idx, chunk in enumerate(chunks):
        chunk_meta = dict(metadata)
        chunk_meta["chunk_index"] = idx + 1
        chunk_meta["total_chunks"] = len(chunks)
        chunk_meta["source_code"] = entry.code
        if idx > 0:
            chunk_meta["taula_markdown"] = ""
        docs.append(
            OfficialDocumentInput(
                id=f"{entry.code}-chunk-{idx + 1}",
                collection=CollectionKey.ESTADISTICA_GOV,
                text=chunk,
                metadata=chunk_meta,
            )
        )
    return docs


class EstadisticaGovSyncService:
    """Servei de sincronització incremental per a la col·lecció `estadistica_gov`."""

    def __init__(
        self,
        settings: Settings | None = None,
        store: CorpusStore | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.store = store or get_corpus_store()
        self._lock = asyncio.Lock()
        self._is_running = False
        self._last_run_at: datetime | None = None
        self._next_run_at: datetime | None = None
        self._last_summary: EstadisticaSyncRunSummary | None = None
        self._known_codes: set[str] = set()
        self._scheduler_task: asyncio.Task[None] | None = None
        self._bg_sync_task: asyncio.Task[None] | None = None
        self._state_path = Path(self.settings.estadistica_sync_state_path)
        self._load_state()

    def _load_state(self) -> None:
        if not self._state_path.exists():
            return
        try:
            raw = json.loads(self._state_path.read_text(encoding="utf-8"))
            self._known_codes = set(raw.get("known_codes") or [])
            if raw.get("last_run_at"):
                self._last_run_at = datetime.fromisoformat(raw["last_run_at"])
            if raw.get("last_summary"):
                self._last_summary = EstadisticaSyncRunSummary.model_validate(raw["last_summary"])
        except Exception as exc:
            logger.warning("No s'ha pogut carregar l'estat de sincronització d'Estadística: %s", exc)

    def _save_state(self) -> None:
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "known_codes": sorted(self._known_codes),
                "last_run_at": self._last_run_at.isoformat() if self._last_run_at else None,
                "last_summary": self._last_summary.model_dump(mode="json") if self._last_summary else None,
            }
            self._state_path.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception as exc:
            logger.warning("No s'ha pogut desar l'estat de sincronització d'Estadística: %s", exc)

    def _collect_indexed_keys(self) -> tuple[set[str], set[str]]:
        values = self.store.get_indexed_field_values(
            CollectionKey.ESTADISTICA_GOV,
            ["source_code", "url_oficial", "titol_taula"],
        )
        codes = set(values.get("source_code", set())) | set(self._known_codes)
        urls = set(values.get("url_oficial", set()))
        return codes, urls

    def run_sync_blocking(
        self,
        request: EstadisticaSyncRequest | None = None,
        progress_cb: Callable[[str], None] | None = None,
        http_client: httpx.Client | None = None,
    ) -> EstadisticaSyncRunSummary:
        req = request or EstadisticaSyncRequest()
        started_at = datetime.now(timezone.utc)
        min_year = req.min_year or self.settings.estadistica_sync_min_year
        max_docs = req.max_docs or self.settings.estadistica_sync_max_docs_per_run

        indexed_codes: list[str] = []
        skipped_codes: list[str] = []
        errors: list[str] = []
        discovered_total = 0
        already_indexed = 0
        processed_docs = 0
        chunks_indexed = 0

        def _log(msg: str) -> None:
            logger.info(msg)
            if progress_cb:
                progress_cb(msg)

        own_client = http_client is None
        client = http_client or httpx.Client(timeout=30.0, follow_redirects=True)

        try:
            existing_codes, existing_urls = self._collect_indexed_keys()

            # 1. Seed baseline oficial (sèries base d'habitatge, IPC, població, pressupost)
            if req.include_seed_baseline:
                from app.corpus.seed_data import get_seed_documents

                seed_est = [
                    d for d in get_seed_documents() if d.collection == CollectionKey.ESTADISTICA_GOV
                ]
                discovered_total += len(seed_est)
                for doc in seed_est:
                    code = doc.id or "seed-est"
                    if not req.force and code in existing_codes:
                        already_indexed += 1
                        skipped_codes.append(code)
                        continue
                    if req.dry_run:
                        continue
                    meta = validate_metadata_for_collection(CollectionKey.ESTADISTICA_GOV, doc.metadata)
                    meta["chunk_index"] = 1
                    meta["total_chunks"] = 1
                    meta["source_code"] = code
                    doc_to_upsert = OfficialDocumentInput(
                        id=code,
                        collection=CollectionKey.ESTADISTICA_GOV,
                        text=doc.text,
                        metadata=meta,
                    )
                    n = self.store.upsert_documents([doc_to_upsert])
                    chunks_indexed += n
                    processed_docs += 1
                    indexed_codes.append(code)
                    self._known_codes.add(code)
                    existing_codes.add(code)

            # 2. API oficial CSV de sèries temporals d'estadistica.ad
            if req.include_api:
                _log(f"Consultant API oficial de sèries d'estadistica.ad ({len(CURATED_API_DIVISIONS)} divisions)...")
                discovered_total += len(CURATED_API_DIVISIONS)
                api_calls_made = 0
                for spec in CURATED_API_DIVISIONS:
                    if processed_docs >= max_docs:
                        break
                    code = spec["code"]
                    if not req.force and code in existing_codes:
                        already_indexed += 1
                        skipped_codes.append(code)
                        continue
                    if req.dry_run:
                        continue
                    try:
                        if api_calls_made > 0:
                            # Respectem el límit oficial de 5 peticions/minut de l'API
                            time.sleep(13.0)
                        api_calls_made += 1
                        doc = fetch_api_division_document(client, spec, end_year=req.max_year)
                        if doc is not None:
                            n = self.store.upsert_documents([doc])
                            chunks_indexed += n
                            processed_docs += 1
                            indexed_codes.append(code)
                            self._known_codes.add(code)
                            existing_codes.add(code)
                            _log(f"  [API] Indexat {code} ({n} fragments)")
                    except Exception as exc:
                        errors.append(f"API {code}: {exc}")

            # 3. Publicacions oficials i notes de premsa d'estadistica.ad (SIGDDE)
            if req.include_publicacions:
                _log(f"Descobrint publicacions oficials d'estadistica.ad (des de {min_year})...")
                try:
                    pubs = discover_sigdde_publications(
                        client,
                        min_year=min_year,
                        max_year=req.max_year,
                        max_pages=req.max_pages,
                    )
                    discovered_total += len(pubs)
                    _log(f"  Trobades {len(pubs)} publicacions oficials.")
                    pub_buffer: list[OfficialDocumentInput] = []
                    pub_buffer_codes: list[str] = []

                    def _flush_pub_buffer() -> None:
                        nonlocal chunks_indexed
                        if not pub_buffer:
                            return
                        n = self.store.upsert_documents(pub_buffer)
                        chunks_indexed += n
                        for c in pub_buffer_codes:
                            indexed_codes.append(c)
                            self._known_codes.add(c)
                            existing_codes.add(c)
                        _log(f"  [PUB BATCH] Indexats {len(pub_buffer_codes)} informes ({n} fragments)")
                        pub_buffer.clear()
                        pub_buffer_codes.clear()

                    for entry in pubs:
                        if processed_docs >= max_docs:
                            break
                        if not req.force and (
                            entry.code in existing_codes or entry.portal_url in existing_urls
                        ):
                            already_indexed += 1
                            skipped_codes.append(entry.code)
                            continue
                        if req.dry_run:
                            continue
                        try:
                            docs = parse_sigdde_publication_detail(
                                client,
                                entry,
                                include_pdfs=req.include_pdfs,
                            )
                            if docs:
                                pub_buffer.extend(docs)
                                pub_buffer_codes.append(entry.code)
                                processed_docs += 1
                                if len(pub_buffer) >= 32 or len(pub_buffer_codes) >= 16:
                                    _flush_pub_buffer()
                        except Exception as exc:
                            errors.append(f"PUB {entry.code}: {exc}")
                    _flush_pub_buffer()
                except Exception as exc:
                    errors.append(f"Descobriment SIGDDE: {exc}")

            # 4. Informes estadístics oficials en PDF de la CASS
            if req.include_cass and req.max_cass_pdfs > 0 and processed_docs < max_docs:
                _log(f"Descobrint informes estadístics oficials de la CASS (des de {min_year})...")
                try:
                    cass_entries = discover_cass_pdfs(
                        client,
                        min_year=min_year,
                        max_pdfs=req.max_cass_pdfs,
                    )
                    discovered_total += len(cass_entries)
                    _log(f"  Trobats {len(cass_entries)} PDFs estadístics de la CASS.")
                    for entry in cass_entries:
                        if processed_docs >= max_docs:
                            break
                        if not req.force and (
                            entry.code in existing_codes or entry.pdf_url in existing_urls
                        ):
                            already_indexed += 1
                            skipped_codes.append(entry.code)
                            continue
                        if req.dry_run:
                            continue
                        try:
                            docs = parse_cass_pdf_to_documents(client, entry)
                            if docs:
                                n = self.store.upsert_documents(docs)
                                chunks_indexed += n
                                processed_docs += 1
                                indexed_codes.append(entry.code)
                                self._known_codes.add(entry.code)
                                existing_codes.add(entry.code)
                                _log(f"  [CASS] {entry.title[:70]} -> {n} fragments")
                        except Exception as exc:
                            errors.append(f"CASS {entry.code}: {exc}")
                except Exception as exc:
                    errors.append(f"Descobriment CASS: {exc}")

            finished_at = datetime.now(timezone.utc)
            status: Literal["ok", "partial", "error", "dry_run"]
            if req.dry_run:
                status = "dry_run"
            elif errors and processed_docs == 0:
                status = "error"
            elif errors:
                status = "partial"
            else:
                status = "ok"

            summary = EstadisticaSyncRunSummary(
                started_at=started_at,
                finished_at=finished_at,
                status=status,
                discovered_total=discovered_total,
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
            summary = EstadisticaSyncRunSummary(
                started_at=started_at,
                finished_at=finished_at,
                status="error",
                discovered_total=discovered_total,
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
        finally:
            if own_client:
                client.close()

    async def run_sync_async(
        self, request: EstadisticaSyncRequest | None = None
    ) -> EstadisticaSyncRunSummary:
        async with self._lock:
            self._is_running = True
            try:
                return await asyncio.to_thread(self.run_sync_blocking, request)
            finally:
                self._is_running = False

    async def trigger_sync(
        self, request: EstadisticaSyncRequest
    ) -> EstadisticaSyncRunSummary | EstadisticaSyncStatusResponse:
        if request.background:
            if not self._is_running and (self._bg_sync_task is None or self._bg_sync_task.done()):
                self._bg_sync_task = asyncio.create_task(self.run_sync_async(request))
            return self.get_status()
        return await self.run_sync_async(request)

    def get_status(self) -> EstadisticaSyncStatusResponse:
        indexed_count = len(self._known_codes)
        if indexed_count == 0:
            with suppress(Exception):
                codes, _ = self._collect_indexed_keys()
                indexed_count = len(codes)
        return EstadisticaSyncStatusResponse(
            scheduler_enabled=self.settings.estadistica_sync_enabled,
            interval_hours=self.settings.estadistica_sync_interval_hours,
            is_running=self._is_running,
            last_run_at=self._last_run_at,
            next_run_at=self._next_run_at,
            indexed_docs_count=indexed_count,
            last_summary=self._last_summary,
        )

    async def _scheduler_loop(self) -> None:
        delay = max(1, int(self.settings.estadistica_sync_startup_delay_seconds))
        interval = max(60.0, float(self.settings.estadistica_sync_interval_hours) * 3600.0)
        self._next_run_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
        try:
            await asyncio.sleep(delay)
            while True:
                if not self._is_running:
                    await self.run_sync_async(EstadisticaSyncRequest())
                self._next_run_at = datetime.now(timezone.utc) + timedelta(seconds=interval)
                await asyncio.sleep(interval)
        except asyncio.CancelledError:
            self._next_run_at = None
            raise

    def start_scheduler(self) -> None:
        if not self.settings.estadistica_sync_enabled:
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
def get_estadistica_sync_service() -> EstadisticaGovSyncService:
    return EstadisticaGovSyncService()
