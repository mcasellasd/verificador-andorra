from __future__ import annotations

import base64
import html
import io
import logging
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import urljoin

import httpx
from pydantic import BaseModel, Field

from app.config import Settings
from app.corpus.ingestion import chunk_text_preserving_headers, validate_metadata_for_collection
from app.models.corpus import CollectionKey, OfficialDocumentInput

logger = logging.getLogger(__name__)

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

_VOTE_CUE_RE = re.compile(
    r"(?:vots?\s+a\s+favor|en\s+contra|abstencions?|per\s+unanimitat|"
    r"per\s+assentiment|s['’]aprova|aprovat\s+per|rebutjat\s+per|desestimat)",
    re.IGNORECASE,
)

_CSV_STAMP_LINE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^PÀGINA:\s*\d+\s+de\s+\d+\b", re.I),
    re.compile(r"^Aquest document és una còpia autèntica", re.I),
    re.compile(r"^https?://registre\.consellgeneral\.ad/\S*$", re.I),
    re.compile(r"^(?:emprant\s+)?el codi segur de verificaci[oó]\.?$", re.I),
    re.compile(r"^emprant$", re.I),
    re.compile(r"^(?:DOCUMENTS|REFERÈNCIES|SIGNATURES)$"),
    re.compile(r"^(?:TIPUS|NOM|UNITAT|ORIGEN|CODI SEGUR DE VERIFICACIÓ|IDENTIFICADOR|ESTAT D'ELABORACIÓ|NIVELL D'ACCÉS|EXPEDIENTS):.*$", re.I),
    re.compile(r"^(?:1210C[\-\uFFFD\u2010-\u2015]\d{1,5}/\d{4}[\s,]*)+$", re.I),
    re.compile(r"^[A-ZÀ-Ú0-9 ()'’.\-/]+:\s*\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2}$"),
    re.compile(r"^[•\uf0b7·▪▫\-–—\s]+$"),
)

_REFUSAL_SUBSTRINGS: tuple[str, ...] = (
    "ho sento, però no puc",
    "no puc transcriure",
    "no puc ajudar-te amb això",
    "i'm sorry, but i can't",
    "i'm sorry, i cannot",
    "i cannot transcribe",
    "i can't transcribe",
    "i cannot assist",
    "i can't assist",
)

_AGENDA_POINT_RE = re.compile(
    r"(?m)(?=^(?:Punt\s+\d+|Primer|Segon|Tercer|Quart|Cinquè|Sisè|Setè|Vuitè|Novè|Desè|[1-9]\d?\.)\s*[:.\-–—])"
)


class SeuCatalogEntry(BaseModel):
    """Entrada descoberta a la Seu Electrònica del Consell General (Actes o BCG)."""

    doc_code: str = Field(..., description="Codi normalitzat (ex. 'ACTA 19/2026' o 'BCG 100/2026').")
    kind: Literal["acta", "bcg"]
    year: int
    number: int
    title: str
    session_date: date | None = None
    description: str = ""
    category_url: str
    pdf_url: str


def _strip_html(raw_html: str) -> str:
    text = re.sub(r"<(li|p|br|div|h[1-6])[^>]*>", "\n", raw_html, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t\xa0]+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _normalize_url(url: str) -> str:
    return url.strip().rstrip("/")


def _parse_date(raw: str) -> date | None:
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
        month = _CATALAN_MONTHS.get(m_ca.group(2))
        year = int(m_ca.group(3))
        if month:
            with suppress(ValueError):
                return date(year, month, day)
    return None


def _legislature_from_date(session_date: date | None, year: int) -> str:
    ref = session_date or date(year, 6, 1)
    if ref >= date(2023, 4, 26):
        return "IX Legislatura (2023-2027)"
    if ref >= date(2019, 5, 2):
        return "VIII Legislatura (2019-2023)"
    return f"Legislatura ({year})"


def _extract_vote_result(text: str) -> str:
    if not _VOTE_CUE_RE.search(text):
        return ""
    sentences = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text).strip())
    matched = [s for s in sentences if _VOTE_CUE_RE.search(s)]
    return " ".join(matched[:2]).strip()[:320]


def _extract_div_blocks(page_html: str, start_marker: str) -> list[str]:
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


def parse_seu_year_categories(
    page_html: str,
    base_url: str,
    kind: Literal["acta", "bcg"],
    min_year: int,
    max_year: int | None = None,
) -> list[tuple[int, str]]:
    """Extreu les subcategories anuals d'Actes o BCG dins `seu.consellgeneral.ad`."""
    pattern = (
        re.compile(r"Actes\s+del\s+Ple\s+del\s+Consell\s+General\s+(\d{4})\b", re.I)
        if kind == "acta"
        else re.compile(r"BCG\s+(\d{4})\b", re.I)
    )
    categories: dict[int, str] = {}
    for href, inner in re.findall(
        r'<a[^>]+href="([^"]*?/normativaMilloradaAnunciPublic/categories/\d+[^"]*)"[^>]*>(.*?)</a>',
        page_html,
        re.S | re.I,
    ):
        label = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", inner)).strip())
        m = pattern.search(label)
        if not m:
            continue
        year = int(m.group(1))
        if year < min_year:
            continue
        if max_year is not None and year > max_year:
            continue
        abs_url = _normalize_url(urljoin(base_url + "/", html.unescape(href)))
        categories.setdefault(year, abs_url)
    return sorted(categories.items(), key=lambda item: item[0], reverse=True)


def parse_seu_category_page(
    page_html: str,
    base_url: str,
    category_url: str,
    kind: Literal["acta", "bcg"],
    year: int,
) -> tuple[list[SeuCatalogEntry], str | None]:
    """Parseja una pàgina de llistat de `dElementPublicacioDefecte` i l'enllaç `Següent`."""
    blocks = _extract_div_blocks(page_html, 'class="dElementPublicacioDefecte"')
    entries: list[SeuCatalogEntry] = []

    for block in blocks:
        title_match = re.search(r'<div class="titol"[^>]*>(.*?)</div>', block, re.S | re.I)
        title = _strip_html(title_match.group(1)) if title_match else ""

        reg_match = re.search(
            r'<div class="data-registre-publicacions"[^>]*>.*?<span>([^<]+)</span>',
            block,
            re.S | re.I,
        )
        publish_raw = html.unescape(reg_match.group(1)).strip() if reg_match else ""

        top_match = re.search(r'<div class="top"[^>]*>(.*?)</div>', block, re.S | re.I)
        description = _strip_html(top_match.group(1)) if top_match else ""

        dl_matches = re.findall(
            r'<a[^>]+href="([^"]*?/documentPublic/download/(\d+)[^"]*)"[^>]*>(.*?)</a>',
            block,
            re.S | re.I,
        )
        if not dl_matches:
            continue

        pdf_href, dl_id, dl_label_raw = dl_matches[0]
        dl_label = _strip_html(dl_label_raw)
        pdf_url = _normalize_url(urljoin(base_url + "/", html.unescape(pdf_href)))

        combined_label = f"{title} {dl_label} {description}"
        if kind == "acta":
            m_code = re.search(r"Acta\s*0*(\d{1,3})\s*/\s*(\d{2,4})", combined_label, re.I)
            if m_code:
                num = int(m_code.group(1))
                raw_yr = int(m_code.group(2))
                entry_year = (2000 + raw_yr) if raw_yr < 100 else raw_yr
            else:
                num = int(dl_id)
                entry_year = year
            doc_code = f"ACTA {num:02d}/{entry_year}"
        else:
            m_code = re.search(r"BCG\s*0*(\d{1,3})\s*[-/]\s*(\d{2,4})", combined_label, re.I)
            if m_code:
                num = int(m_code.group(1))
                raw_yr = int(m_code.group(2))
                entry_year = (2000 + raw_yr) if raw_yr < 100 else raw_yr
            else:
                num = int(dl_id)
                entry_year = year
            doc_code = f"BCG {num:03d}/{entry_year}"

        session_date = _parse_date(description) or _parse_date(title) or _parse_date(publish_raw)
        entries.append(
            SeuCatalogEntry(
                doc_code=doc_code,
                kind=kind,
                year=entry_year,
                number=num,
                title=title or dl_label or doc_code,
                session_date=session_date,
                description=description,
                category_url=category_url,
                pdf_url=pdf_url,
            )
        )

    next_url: str | None = None
    for href, inner in re.findall(r'<a[^>]+href="([^"]*offset=\d+[^"]*)"[^>]*>(.*?)</a>', page_html, re.S | re.I):
        label = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", inner)).strip()).lower()
        if label.startswith("següent") or label.startswith("seguent"):
            next_url = urljoin(base_url + "/", html.unescape(href))
            break

    return entries, next_url


def deduplicate_seu_entries(entries: list[SeuCatalogEntry]) -> list[SeuCatalogEntry]:
    by_code: dict[str, SeuCatalogEntry] = {}
    seen_pdfs: set[str] = set()
    for entry in entries:
        pdf_key = _normalize_url(entry.pdf_url).lower()
        code_key = entry.doc_code.upper()
        if code_key in by_code or pdf_key in seen_pdfs:
            continue
        by_code[code_key] = entry
        seen_pdfs.add(pdf_key)
    return sorted(
        by_code.values(),
        key=lambda e: (e.year, e.session_date or date(e.year, 1, 1), e.number),
        reverse=True,
    )


def discover_seu_entries(
    client: httpx.Client,
    settings: Settings,
    min_year: int,
    max_year: int | None = None,
    include_actes: bool = True,
    include_bcg: bool = True,
    max_pages_per_category: int = 15,
) -> list[SeuCatalogEntry]:
    """Descobreix Actes del Ple i Butlletins (BCG) publicats a `seu.consellgeneral.ad`."""
    base_url = settings.seu_sync_base_url.rstrip("/")
    discovered: list[SeuCatalogEntry] = []

    root_actes_url = f"{base_url}/normativaMilloradaAnunciPublic/categories/{settings.seu_sync_actes_root_category}"
    root_resp = client.get(root_actes_url)
    root_resp.raise_for_status()
    root_html = root_resp.text

    category_jobs: list[tuple[Literal["acta", "bcg"], int, str]] = []
    if include_actes:
        for year, cat_url in parse_seu_year_categories(
            root_html, base_url=base_url, kind="acta", min_year=min_year, max_year=max_year
        ):
            category_jobs.append(("acta", year, cat_url))

    if include_bcg:
        bcg_cats = parse_seu_year_categories(
            root_html, base_url=base_url, kind="bcg", min_year=min_year, max_year=max_year
        )
        if not bcg_cats:
            bcg_root_url = f"{base_url}/normativaMilloradaAnunciPublic/categories/{settings.seu_sync_bcg_root_category}"
            bcg_resp = client.get(bcg_root_url)
            bcg_resp.raise_for_status()
            bcg_cats = parse_seu_year_categories(
                bcg_resp.text, base_url=base_url, kind="bcg", min_year=min_year, max_year=max_year
            )
        for year, cat_url in bcg_cats:
            category_jobs.append(("bcg", year, cat_url))

    for kind, year, start_url in category_jobs:
        next_url: str | None = start_url
        visited: set[str] = set()
        for _ in range(max_pages_per_category):
            if not next_url or next_url in visited:
                break
            visited.add(next_url)
            try:
                resp = client.get(next_url)
                resp.raise_for_status()
            except httpx.HTTPError as exc:
                logger.warning("Error consultant Seu Electrònica (%s): %s", next_url, exc)
                break
            page_entries, next_url = parse_seu_category_page(
                resp.text,
                base_url=base_url,
                category_url=start_url,
                kind=kind,
                year=year,
            )
            discovered.extend(page_entries)

    return deduplicate_seu_entries(discovered)


def strip_seu_csv_stamp(page_text: str) -> str:
    """Elimina el segell lateral de còpia autèntica / signatures electròniques de la Seu."""
    cleaned_lines: list[str] = []
    for raw_line in (page_text or "").replace("\r\n", "\n").replace("\r", "\n").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if any(pat.match(line) for pat in _CSV_STAMP_LINE_PATTERNS):
            continue
        cleaned_lines.append(line)
    return "\n".join(cleaned_lines).strip()


def _extract_native_pages(pdf_bytes: bytes) -> list[str]:
    try:
        import pypdfium2 as pdfium  # type: ignore[import-untyped]

        doc = pdfium.PdfDocument(pdf_bytes)
        pages: list[str] = []
        try:
            for idx in range(len(doc)):
                page = doc[idx]
                tp = page.get_textpage()
                try:
                    pages.append(strip_seu_csv_stamp(tp.get_text_range() or ""))
                finally:
                    tp.close()
                    page.close()
        finally:
            doc.close()
        return pages
    except Exception as exc:
        logger.debug("Fallback a pdfplumber per Seu PDF: %s", exc)

    import pdfplumber

    pages = []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            pages.append(strip_seu_csv_stamp(page.extract_text() or ""))
    return pages


def _render_pdf_pages_jpeg_b64(pdf_bytes: bytes, page_indices: list[int]) -> dict[int, str]:
    import pypdfium2 as pdfium  # type: ignore[import-untyped]

    rendered: dict[int, str] = {}
    doc = pdfium.PdfDocument(pdf_bytes)
    try:
        for idx in page_indices:
            if idx < 0 or idx >= len(doc):
                continue
            page = doc[idx]
            bitmap = page.render(scale=1.5)
            try:
                pil_img = bitmap.to_pil()
                if pil_img.mode != "RGB":
                    pil_img = pil_img.convert("RGB")
                buf = io.BytesIO()
                pil_img.save(buf, format="JPEG", quality=82)
                rendered[idx] = base64.b64encode(buf.getvalue()).decode("ascii")
            finally:
                bitmap.close()
                page.close()
    finally:
        doc.close()
    return rendered


def _is_refusal_text(text: str) -> bool:
    low = (text or "").strip().lower()
    if not low or len(low) > 600:
        return False
    return any(marker in low for marker in _REFUSAL_SUBSTRINGS)


def ocr_pdf_pages_with_deepinfra(
    pdf_bytes: bytes,
    page_indices: list[int],
    api_key: str,
    model: str = "Qwen/Qwen3-VL-30B-A3B-Instruct",
) -> dict[int, str]:
    """Transcriu pàgines escanejades en català amb Qwen3-VL via DeepInfra en paral·lel."""
    if not page_indices:
        return {}

    rendered = _render_pdf_pages_jpeg_b64(pdf_bytes, page_indices)
    if not rendered:
        return {}

    prompt = (
        "Extreu el text en català d'aquesta acta pública del Consell General d'Andorra "
        "(ometent la capçalera de verificació electrònica CSV/signatures). "
        "Preserva noms propis, números d'expedient, articles, xifres i resultats de votacions sense resumir."
    )

    with httpx.Client(timeout=60.0) as http:
        def _ocr_one(item: tuple[int, str]) -> tuple[int, str]:
            idx, b64_img = item
            last_exc: Exception | None = None
            for attempt in range(3):
                try:
                    resp = http.post(
                        "https://api.deepinfra.com/v1/openai/chat/completions",
                        headers={"Authorization": f"Bearer {api_key}"},
                        json={
                            "model": model,
                            "temperature": 0.0,
                            "max_tokens": 3000,
                            "messages": [
                                {
                                    "role": "user",
                                    "content": [
                                        {"type": "text", "text": prompt},
                                        {
                                            "type": "image_url",
                                            "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"},
                                        },
                                    ],
                                }
                            ],
                        },
                    )
                    if resp.status_code in {429, 500, 502, 503, 504} and attempt < 2:
                        time.sleep(1.5 * (attempt + 1))
                        continue
                    resp.raise_for_status()
                    text = (resp.json()["choices"][0]["message"]["content"] or "").strip()
                    cleaned = strip_seu_csv_stamp(text)
                    if _is_refusal_text(cleaned):
                        logger.warning("Resposta de rebuig descartada a pàgina %s (%s)", idx + 1, model)
                        return idx, ""
                    return idx, cleaned
                except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                    last_exc = exc
                    if attempt < 2:
                        time.sleep(1.5 * (attempt + 1))
                        continue
            logger.warning("Error OCR DeepInfra pàgina %s (%s): %s", idx + 1, model, last_exc)
            return idx, ""

        results: dict[int, str] = {}
        with ThreadPoolExecutor(max_workers=min(6, len(rendered))) as pool:
            for idx, text in pool.map(_ocr_one, rendered.items()):
                if text:
                    results[idx] = text
        return results


def ocr_pdf_pages_with_openai(
    pdf_bytes: bytes,
    page_indices: list[int],
    api_key: str,
    model: str = "gpt-4o-mini",
) -> dict[int, str]:
    """Transcriu pàgines escanejades en català amb visió d'OpenAI en paral·lel."""
    if not page_indices:
        return {}
    from openai import OpenAI

    rendered = _render_pdf_pages_jpeg_b64(pdf_bytes, page_indices)
    if not rendered:
        return {}

    client = OpenAI(api_key=api_key)
    prompt = (
        "Extreu el text en català d'aquesta acta pública del Consell General d'Andorra "
        "(ometent la capçalera de verificació electrònica CSV/signatures). "
        "Preserva noms propis, números d'expedient, articles, xifres i resultats de votacions sense resumir."
    )

    def _ocr_one(item: tuple[int, str]) -> tuple[int, str]:
        idx, b64_img = item
        response = client.chat.completions.create(
            model=model,
            temperature=0.0,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{b64_img}", "detail": "high"},
                        },
                    ],
                }
            ],
        )
        text = (response.choices[0].message.content or "").strip()
        cleaned = strip_seu_csv_stamp(text)
        if _is_refusal_text(cleaned):
            logger.warning("Resposta de rebuig descartada a pàgina %s (%s)", idx + 1, model)
            return idx, ""
        return idx, cleaned

    results: dict[int, str] = {}
    with ThreadPoolExecutor(max_workers=min(4, len(rendered))) as pool:
        for idx, text in pool.map(_ocr_one, rendered.items()):
            if text:
                results[idx] = text
    return results


def _ocr_pdf_pages_with_tesseract(pdf_bytes: bytes, page_indices: list[int]) -> dict[int, str]:
    if not page_indices or not shutil.which("tesseract"):
        return {}
    import pypdfium2 as pdfium  # type: ignore[import-untyped]

    results: dict[int, str] = {}
    doc = pdfium.PdfDocument(pdf_bytes)
    try:
        for idx in page_indices:
            if idx < 0 or idx >= len(doc):
                continue
            page = doc[idx]
            bitmap = page.render(scale=2.0)
            try:
                pil_img = bitmap.to_pil()
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                    tmp_path = Path(tmp.name)
                try:
                    pil_img.save(tmp_path, format="PNG")
                    out = subprocess.check_output(
                        ["tesseract", str(tmp_path), "stdout", "--psm", "6"],
                        text=True,
                        stderr=subprocess.DEVNULL,
                        timeout=30,
                    )
                    cleaned = strip_seu_csv_stamp(out)
                    if cleaned:
                        results[idx] = cleaned
                finally:
                    tmp_path.unlink(missing_ok=True)
            finally:
                bitmap.close()
                page.close()
    except Exception as exc:
        logger.warning("Error executant fallback tesseract: %s", exc)
    finally:
        doc.close()
    return results


def extract_seu_pdf_text(
    pdf_bytes: bytes,
    settings: Settings,
    enable_ocr: bool = True,
    progress_cb: Callable[[str], None] | None = None,
) -> tuple[str, bool]:
    """Extreu text net d'un PDF de la Seu, aplicant OCR només a pàgines escanejades."""
    native_pages = _extract_native_pages(pdf_bytes)
    scanned_indices = [idx for idx, txt in enumerate(native_pages) if len(txt) < 80]

    used_ocr = False
    if scanned_indices and enable_ocr and settings.seu_sync_ocr_enabled:
        target_indices = scanned_indices[: max(1, settings.seu_sync_max_ocr_pages_per_doc)]
        if progress_cb:
            progress_cb(
                f"  -> OCR ({len(target_indices)} pàgines escanejades) amb {settings.seu_sync_ocr_model}..."
            )
        ocr_map: dict[int, str] = {}
        provider = settings.seu_sync_ocr_provider
        has_deepinfra = bool(settings.deepinfra_api_key.strip())

        if provider == "deepinfra" or (provider == "auto" and has_deepinfra):
            if has_deepinfra:
                ocr_map = ocr_pdf_pages_with_deepinfra(
                    pdf_bytes=pdf_bytes,
                    page_indices=target_indices,
                    api_key=settings.deepinfra_api_key,
                    model=settings.seu_sync_ocr_model,
                )
        elif provider == "openai" or (provider == "auto" and not settings.is_demo_mode):
            if not settings.is_demo_mode:
                openai_model = "gpt-4o-mini" if "/" in settings.seu_sync_ocr_model else settings.seu_sync_ocr_model
                ocr_map = ocr_pdf_pages_with_openai(
                    pdf_bytes=pdf_bytes,
                    page_indices=target_indices,
                    api_key=settings.openai_api_key,
                    model=openai_model,
                )
        else:
            ocr_map = _ocr_pdf_pages_with_tesseract(pdf_bytes=pdf_bytes, page_indices=target_indices)

        min_required = max(1, (len(target_indices) + 1) // 2)
        if len(ocr_map) < min_required:
            raise RuntimeError(
                f"Cobertura OCR insuficient ({len(ocr_map)}/{len(target_indices)} pàgines escanejades transcrites)"
            )

        used_ocr = True
        for idx, ocr_text in ocr_map.items():
            native_pages[idx] = ocr_text

    full_text = "\n\n".join(p for p in native_pages if p.strip()).strip()
    return full_text, used_ocr


def _split_acta_sections(full_text: str) -> list[str]:
    parts = [p.strip() for p in _AGENDA_POINT_RE.split(full_text) if p and p.strip()]
    if len(parts) >= 2:
        return parts
    return [full_text]


def parse_seu_pdf_to_documents(
    entry: SeuCatalogEntry,
    pdf_bytes: bytes,
    settings: Settings,
    enable_ocr: bool = True,
    progress_cb: Callable[[str], None] | None = None,
) -> list[OfficialDocumentInput]:
    """Converteix un PDF d'Acta o BCG de la Seu Electrònica en fragments per a Qdrant."""
    full_text, used_ocr = extract_seu_pdf_text(
        pdf_bytes, settings=settings, enable_ocr=enable_ocr, progress_cb=progress_cb
    )
    if not full_text or len(full_text) < 40:
        return []

    session_date = entry.session_date or _parse_date(full_text[:2500]) or date(entry.year, 1, 1)
    legislature = _legislature_from_date(session_date, entry.year)
    desc_short = entry.description.strip()
    if desc_short and len(desc_short) > 140:
        desc_short = desc_short[:137].rstrip() + "..."

    if entry.kind == "acta":
        session_title = f"{entry.doc_code} — {desc_short or entry.title}"
        speaker = "Ple del Consell General (Acta oficial)"
        base_tags = ["acta_ple", "consell_general", "seu_electronica", f"any_{entry.year}"]
        if used_ocr:
            base_tags.append("ocr_visio")
        sections = _split_acta_sections(full_text)
    else:
        session_title = f"{entry.doc_code} — {desc_short or 'Butlletí del Consell General'}"
        speaker = "Butlletí del Consell General (BCG)"
        base_tags = ["bcg", "butlleti", "consell_general", "seu_electronica", f"any_{entry.year}"]
        sections = [full_text]

    raw_chunks: list[str] = []
    for section in sections:
        raw_chunks.extend(chunk_text_preserving_headers(section, max_chars=1500, overlap_chars=180))

    if not raw_chunks:
        return []

    docs: list[OfficialDocumentInput] = []
    total_chunks = len(raw_chunks)
    for idx, chunk in enumerate(raw_chunks, start=1):
        vote_res = _extract_vote_result(chunk)
        tags = list(base_tags)
        if vote_res:
            tags.append("votacio")
        contextual_text = f"[{entry.doc_code} · {session_date.isoformat()} · {speaker}]\n{chunk}"
        meta = validate_metadata_for_collection(
            CollectionKey.CONSELL_GENERAL,
            {
                "titol_sessio": session_title,
                "data_sessio": session_date,
                "legislatura": legislature,
                "orador": speaker,
                "grup_parlamentari": "Consell General",
                "expedient_id": entry.doc_code,
                "resultat_votacio": vote_res,
                "url_oficial": entry.pdf_url,
                "etiquetes": tags,
            },
        )
        meta["chunk_index"] = idx
        meta["total_chunks"] = total_chunks
        docs.append(
            OfficialDocumentInput(
                id=f"seu-{entry.kind}-{entry.year}-{entry.number:03d}-c{idx:03d}",
                collection=CollectionKey.CONSELL_GENERAL,
                text=contextual_text,
                metadata=meta,
            )
        )
    return docs
