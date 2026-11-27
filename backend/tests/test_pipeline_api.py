from __future__ import annotations

from fastapi.testclient import TestClient

from app.agents.pipeline import FactCheckPipeline, get_pipeline
from app.config import Settings, get_settings
from app.corpus.qdrant_store import CorpusStore, get_corpus_store
from app.main import create_app


def _build_test_client() -> TestClient:
    settings = Settings(
        DEMO_MODE=True,
        QDRANT_MODE="memory",
        AUTO_SEED_DEMO_CORPUS=True,
    )
    store = CorpusStore(settings=settings)
    pipeline = FactCheckPipeline(settings=settings, store=store)

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_corpus_store] = lambda: store
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    return TestClient(app)


def test_health_and_corpus_inspect_endpoints() -> None:
    client = _build_test_client()

    health = client.get("/api/health")
    assert health.status_code == 200
    payload = health.json()
    assert payload["status"] == "ok"
    assert payload["engine_mode"] == "demo"
    assert payload["collections_ready"] == 4
    assert payload["total_documents"] >= 12

    inspect_res = client.get("/api/corpus/inspect")
    assert inspect_res.status_code == 200
    cols = inspect_res.json()
    assert len(cols) == 4


def test_verify_single_statement_end_to_end() -> None:
    client = _build_test_client()
    res = client.post(
        "/api/verify/statement",
        json={
            "statement": "El preu mitjà del lloguer a Andorra s'ha doblat des del 2020 i la llei prohibeix recuperar el pis per ús propi.",
            "speaker": "Intervenció parlamentària de prova",
            "context": "Debat d'habitatge al Consell General",
        },
    )
    assert res.status_code == 200
    report = res.json()
    assert report["mode"] == "single_statement"
    assert report["total_claims"] == 1
    item = report["results"][0]
    assert item["verdict"]["verdict"] == "FALS"
    assert len(item["verdict"]["citations"]) >= 1
    assert len(item["plain_language"]["three_line_summary"]) == 3


def test_verify_session_transcript_extracts_multiple_claims() -> None:
    client = _build_test_client()
    transcript = (
        "Conseller A: El Pressupost General del 2024 va tancar amb dèficit públic per culpa de la despesa.\n"
        "Consellera B: El Comú té competència en ordenació urbanística parroquial mitjançant el POUP.\n"
        "Conseller C: El tipus general de l'IGI a Andorra és del 4,5%."
    )
    res = client.post(
        "/api/verify/session",
        json={
            "session_title": "Debat d'Orientació Política (prova)",
            "session_date": "2026-10-15",
            "transcript": transcript,
            "max_claims": 3,
        },
    )
    assert res.status_code == 200
    report = res.json()
    assert report["mode"] == "session_transcript"
    assert report["total_claims"] == 3
    verdicts = [r["verdict"]["verdict"] for r in report["results"]]
    assert "FALS" in verdicts
    assert "CERT" in verdicts
