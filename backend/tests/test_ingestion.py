from __future__ import annotations

from app.corpus.ingestion import chunk_text_preserving_headers, format_table_as_markdown


def test_format_table_as_markdown_handles_uneven_rows_and_newlines() -> None:
    rows = [
        ["Any", "Renda mitjana\n(EUR/mes)", "Variació"],
        ["2024", "985", "+8,0%"],
        ["2025", "1.045"],
        [None, "", ""],
    ]
    md = format_table_as_markdown(rows)
    lines = md.splitlines()
    assert lines[0] == "| Any | Renda mitjana (EUR/mes) | Variació |"
    assert lines[1] == "| --- | --- | --- |"
    assert lines[2] == "| 2024 | 985 | +8,0% |"
    assert lines[3] == "| 2025 | 1.045 |  |"
    assert len(lines) == 4


def test_chunk_text_preserving_headers_splits_long_text() -> None:
    paragraphs = [f"Article {i}. " + ("Text normatiu oficial del Principat d'Andorra. " * 12) for i in range(1, 6)]
    full_text = "\n\n".join(paragraphs)
    chunks = chunk_text_preserving_headers(full_text, max_chars=700, overlap_chars=80)
    assert len(chunks) >= 3
    assert all(len(c) <= 950 for c in chunks)
