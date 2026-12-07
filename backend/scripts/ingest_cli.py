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
from app.integrations.consell_general_sync import DiariSyncRequest, get_diari_sync_service
from app.integrations.estadistica_gov_sync import (
    EstadisticaSyncRequest,
    get_estadistica_sync_service,
)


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

    p_sync = sub.add_parser(
        "sync-consell",
        help="Sincronitza incrementalment Actes, BCG i Diaris oficials del Consell General cap a Qdrant",
    )
    p_sync.add_argument("--min-year", type=int, default=None, help="Any mínim (per defecte DIARI_SYNC_MIN_YEAR)")
    p_sync.add_argument("--max-year", type=int, default=None, help="Any màxim opcional")
    p_sync.add_argument("--max-docs", type=int, default=None, help="Màxim de documents nous a indexar en aquesta execució")
    p_sync.add_argument(
        "--sources",
        type=str,
        default="all",
        help="Fonts separades per comes: seu_actes, seu_bcg, diari o all (per defecte all)",
    )
    p_sync.add_argument("--no-ocr", action="store_true", help="Desactiva l'OCR per visió en PDFs escanejats")
    p_sync.add_argument("--force", action="store_true", help="Reindexa encara que ja existeixin a Qdrant")
    p_sync.add_argument("--dry-run", action="store_true", help="Només descobreix i compta documents pendents sense baixar PDFs")

    p_est = sub.add_parser(
        "sync-estadistica",
        help="Sincronitza Departament d'Estadística (publicacions + API CSV) i CASS cap a `estadistica_gov`",
    )
    p_est.add_argument("--min-year", type=int, default=None, help="Any mínim (per defecte ESTADISTICA_SYNC_MIN_YEAR)")
    p_est.add_argument("--max-year", type=int, default=None, help="Any màxim opcional")
    p_est.add_argument("--max-docs", type=int, default=None, help="Màxim de documents nous a indexar")
    p_est.add_argument("--max-pages", type=int, default=5, help="Pàgines de publicacions d'estadistica.ad a recórrer")
    p_est.add_argument("--max-cass-pdfs", type=int, default=20, help="Màxim de PDFs estadístics de la CASS")
    p_est.add_argument(
        "--sources",
        type=str,
        default="all",
        help="Fonts separades per comes: publicacions, api, cass, seed o all (per defecte all)",
    )
    p_est.add_argument("--no-pdfs", action="store_true", help="No descarrega els PDFs adjunts de les publicacions")
    p_est.add_argument("--force", action="store_true", help="Reindexa encara que ja existeixin a Qdrant")
    p_est.add_argument("--dry-run", action="store_true", help="Només descobreix i compta documents pendents")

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
    elif args.command == "sync-consell":
        selected_sources = {s.strip().lower() for s in args.sources.split(",") if s.strip()}
        use_all = "all" in selected_sources or not selected_sources
        service = get_diari_sync_service()
        try:
            summary = service.run_sync_blocking(
                DiariSyncRequest(
                    min_year=args.min_year,
                    max_year=args.max_year,
                    max_docs=args.max_docs,
                    include_portlet=use_all or "diari" in selected_sources,
                    include_archive=use_all or "diari" in selected_sources,
                    include_seu_actes=use_all or "seu_actes" in selected_sources,
                    include_seu_bcg=use_all or "seu_bcg" in selected_sources,
                    enable_ocr=not args.no_ocr,
                    force=args.force,
                    dry_run=args.dry_run,
                ),
                progress_cb=lambda msg: print(msg, file=sys.stderr, flush=True),
            )
        except KeyboardInterrupt:
            print(
                "\nSincronització interrompuda per l'usuari. "
                "Els documents ja indexats a Qdrant s'han conservat i es saltaran a la propera execució.",
                file=sys.stderr,
                flush=True,
            )
            raise SystemExit(130)
        print(json.dumps(summary.model_dump(mode="json"), indent=2, ensure_ascii=False))
    elif args.command == "sync-estadistica":
        selected_sources = {s.strip().lower() for s in args.sources.split(",") if s.strip()}
        use_all = "all" in selected_sources or not selected_sources
        service = get_estadistica_sync_service()
        try:
            summary = service.run_sync_blocking(
                EstadisticaSyncRequest(
                    min_year=args.min_year,
                    max_year=args.max_year,
                    max_docs=args.max_docs,
                    max_pages=args.max_pages,
                    max_cass_pdfs=args.max_cass_pdfs,
                    include_publicacions=use_all or "publicacions" in selected_sources,
                    include_pdfs=not args.no_pdfs,
                    include_api=use_all or "api" in selected_sources,
                    include_cass=use_all or "cass" in selected_sources,
                    include_seed_baseline=use_all or "seed" in selected_sources,
                    force=args.force,
                    dry_run=args.dry_run,
                ),
                progress_cb=lambda msg: print(msg, file=sys.stderr, flush=True),
            )
        except KeyboardInterrupt:
            print(
                "\nSincronització d'Estadística interrompuda per l'usuari. "
                "Els documents ja indexats a Qdrant s'han conservat.",
                file=sys.stderr,
                flush=True,
            )
            raise SystemExit(130)
        print(json.dumps(summary.model_dump(mode="json"), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
