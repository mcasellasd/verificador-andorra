from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.corpus.qdrant_store import CorpusStore
from app.models.corpus import (
    BopaNormativeMetadata,
    CollectionKey,
    ConsellGeneralMetadata,
    EstadisticaMetadata,
    JusticiaMetadata,
    OfficialDocumentInput,
)


METADATA_SCHEMA_BY_COLLECTION = {
    CollectionKey.BOPA_LLEIS: BopaNormativeMetadata,
    CollectionKey.CONSELL_GENERAL: ConsellGeneralMetadata,
    CollectionKey.ESTADISTICA_GOV: EstadisticaMetadata,
    CollectionKey.JUSTICIA_TC_TSJ: JusticiaMetadata,
}


def validate_metadata_for_collection(collection: CollectionKey, raw_metadata: dict[str, Any]) -> dict[str, Any]:
    """Valida les metadades estrictes segons l'esquema Pydantic de cada col·lecció oficial."""
    schema_cls = METADATA_SCHEMA_BY_COLLECTION[collection]
    validated = schema_cls.model_validate(raw_metadata)
    return validated.model_dump(mode="json")


def format_table_as_markdown(rows: list[list[Any]]) -> str:
    """Converteix una matriu de cel·les (p. ex. extreta d'un PDF estadístic) a Markdown alineat.

    Preservar la correspondència exacta entre columnes i anys evita que els LLM confonguin
    xifres de diferents exercicis pressupostaris o sèries estadístiques.
    """
    cleaned_rows: list[list[str]] = []
    for row in rows:
        if not row:
            continue
        cells = [str(cell).replace("\n", " ").strip() if cell is not None else "" for cell in row]
        if any(cells):
            cleaned_rows.append(cells)

    if not cleaned_rows:
        return ""

    max_cols = max(len(r) for r in cleaned_rows)
    padded = [r + [""] * (max_cols - len(r)) for r in cleaned_rows]

    header = padded[0]
    separator = ["---"] * max_cols
    body = padded[1:]

    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(separator) + " |",
    ]
    for row in body:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def parse_pdf_tables_to_markdown(pdf_path: str | Path) -> list[dict[str, Any]]:
    """Extreu text i taules estructurades (en Markdown i JSON) d'un PDF oficial d'Andorra."""
    try:
        import pdfplumber
    except ImportError as exc:
        raise RuntimeError(
            "Cal instal·lar `pdfplumber` per extreure taules de fitxers PDF."
        ) from exc

    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(f"No s'ha trobat el fitxer PDF: {path}")

    extracted_pages: list[dict[str, Any]] = []
    with pdfplumber.open(str(path)) as pdf:
        for page_idx, page in enumerate(pdf.pages, start=1):
            raw_text = (page.extract_text() or "").strip()
            raw_tables = page.extract_tables() or []
            markdown_tables = [
                md for table in raw_tables if (md := format_table_as_markdown(table))
            ]
            extracted_pages.append(
                {
                    "page": page_idx,
                    "text": raw_text,
                    "tables_markdown": markdown_tables,
                    "tables_raw": raw_tables,
                }
            )
    return extracted_pages


def chunk_text_preserving_headers(text: str, max_chars: int = 1400, overlap_chars: int = 180) -> list[str]:
    """Divideix textos llargs del BOPA o diaris de sessions preservant paràgrafs i articles."""
    cleaned = text.strip()
    if len(cleaned) <= max_chars:
        return [cleaned] if cleaned else []

    paragraphs = [p.strip() for p in cleaned.split("\n\n") if p.strip()]
    chunks: list[str] = []
    current = ""

    for para in paragraphs:
        if len(current) + len(para) + 2 <= max_chars:
            current = f"{current}\n\n{para}".strip()
        else:
            if current:
                chunks.append(current)
                tail = current[-overlap_chars:] if overlap_chars > 0 else ""
                current = f"{tail}\n\n{para}".strip()
            else:
                # Paràgraf únic més llarg que max_chars
                for start in range(0, len(para), max_chars - overlap_chars):
                    chunks.append(para[start : start + max_chars].strip())
                current = ""

    if current:
        chunks.append(current)
    return chunks


def ingest_document(store: CorpusStore, doc: OfficialDocumentInput) -> int:
    """Valida metadades estrictes, fragmenta si cal i indexa el document a Qdrant."""
    validated_meta = validate_metadata_for_collection(doc.collection, doc.metadata)
    chunks = chunk_text_preserving_headers(doc.text)
    if not chunks:
        return 0

    docs_to_upsert: list[OfficialDocumentInput] = []
    for idx, chunk in enumerate(chunks):
        chunk_id = f"{doc.id}-chunk-{idx + 1}" if doc.id and len(chunks) > 1 else doc.id
        meta = dict(validated_meta)
        meta["chunk_index"] = idx + 1
        meta["total_chunks"] = len(chunks)
        docs_to_upsert.append(
            OfficialDocumentInput(
                id=chunk_id,
                collection=doc.collection,
                text=chunk,
                metadata=meta,
            )
        )
    return store.upsert_documents(docs_to_upsert)


def ingest_json_file(store: CorpusStore, json_path: str | Path) -> int:
    """Ingesta un fitxer JSON amb una llista de documents `OfficialDocumentInput`."""
    raw = json.loads(Path(json_path).read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else raw.get("documents", [])
    total = 0
    for item in items:
        doc = OfficialDocumentInput.model_validate(item)
        total += ingest_document(store, doc)
    return total
