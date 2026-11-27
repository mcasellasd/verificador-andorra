#!/usr/bin/env python3
"""CLI d'operacions del corpus oficial d'Andorra (Qdrant).

Exemples d'ús:
  python scripts/ingest_cli.py inspect
  python scripts/ingest_cli.py seed
  python scripts/ingest_cli.py ingest-json path/al/corpus.json
  python scripts/ingest_cli.py parse-pdf informe_estadistica.pdf --out taules.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.corpus.ingestion import ingest_json_file, parse_pdf_tables_to_markdown
from app.corpus.qdrant_store import get_corpus_store


def main() -> None:
    parser = argparse.ArgumentParser(description="Gestió del corpus oficial d'Andorra a Qdrant")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("inspect", help="Mostra l'estat de les 4 col·leccions Qdrant i els camps payload detectats")
    sub.add_parser("seed", help="Crea les 4 col·leccions (si no existeixen) i carrega el corpus de demostració")

    p_json = sub.add_parser("ingest-json", help="Valida i indexa documents oficials des d'un JSON")
    p_json.add_argument("path", type=Path, help="Ruta al fitxer JSON de documents")

    p_pdf = sub.add_parser("parse-pdf", help="Extreu taules en Markdown d'un PDF estadístic o oficial")
    p_pdf.add_argument("path", type=Path, help="Ruta al fitxer PDF")
    p_pdf.add_argument("--out", type=Path, default=None, help="Ruta opcional de sortida JSON")

    args = parser.parse_args()

    if args.command == "inspect":
        store = get_corpus_store()
        statuses = [s.model_dump(mode="json") for s in store.inspect_collections()]
        print(json.dumps(statuses, indent=2, ensure_ascii=False))
    elif args.command == "seed":
        store = get_corpus_store()
        inserted = store.ensure_collections_and_seed()
        print(f"Documents indexats: {inserted}")
    elif args.command == "ingest-json":
        store = get_corpus_store()
        inserted = ingest_json_file(store, args.path)
        print(f"Fragments validats i indexats des de {args.path}: {inserted}")
    elif args.command == "parse-pdf":
        pages = parse_pdf_tables_to_markdown(args.path)
        rendered = json.dumps(pages, indent=2, ensure_ascii=False)
        if args.out:
            args.out.write_text(rendered, encoding="utf-8")
            print(f"Taules extretes guardades a {args.out}")
        else:
            print(rendered)


if __name__ == "__main__":
    main()
