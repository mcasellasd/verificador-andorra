from __future__ import annotations

import httpx
import pytest

from app.agents.openai_client import is_open_context_question
from app.agents.pipeline import FactCheckPipeline
from app.config import Settings
from app.corpus.qdrant_store import CorpusStore
from app.integrations.article_extractor import (
    extract_article_text_from_html,
    fetch_article_text,
    is_safe_public_article_url,
)
from app.models.verification import StatementVerifyRequest, VerdictLabel


def _demo_pipeline() -> FactCheckPipeline:
    settings = Settings(
        DEMO_MODE=True,
        OPENAI_API_KEY="",
        QDRANT_MODE="memory",
        AUTO_SEED_DEMO_CORPUS=True,
    )
    store = CorpusStore(settings=settings)
    return FactCheckPipeline(settings=settings, store=store)


def test_safe_article_url_blocks_private_and_local_hosts():
    assert is_safe_public_article_url("https://www.govern.ad/ca/noticies/exemple") is True
    assert is_safe_public_article_url("http://127.0.0.1:8001/secret") is False
    assert is_safe_public_article_url("http://localhost:3000/api") is False
    assert is_safe_public_article_url("http://192.168.1.10/admin") is False
    assert is_safe_public_article_url("http://rsshub.railway.internal:1200/feed") is False
    assert is_safe_public_article_url("ftp://example.com/file") is False


def test_extract_article_text_strips_nav_and_cookies():
    sample_html = """
    <html><body>
      <nav><p>Inici | Actualitat | Subscriu-te al butlletí diari</p></nav>
      <article>
        <p>Acceptar totes les galetes i la política de privacitat del portal.</p>
        <p>El Govern d'Andorra ha presentat avui les dades actualitzades sobre l'evolució del lloguer i la liquidació pressupostària del 2024.</p>
        <p>Segons les declaracions fetes al Consell General, l'executiu afirma que el tipus general de l'IGI és del 4,5% i que els lloguers han pujat un 100% en cinc anys.</p>
      </article>
      <footer><p>Tots els drets reservats 2026.</p></footer>
    </body></html>
    """
    text, count = extract_article_text_from_html(sample_html)
    assert count == 2
    assert "galetes" not in text.lower()
    assert "drets reservats" not in text.lower()
    assert "4,5%" in text


@pytest.mark.asyncio
async def test_fetch_article_text_handles_success_and_http_error():
    html_ok = (
        "<html><body><article>"
        "<p>El ministre d'Economia ha defensat avui les mesures de pròrroga dels contractes d'arrendament d'habitatge habitual a Andorra.</p>"
        "<p>Durant la compareixença ha indicat que la renda mitjana global dels pisos de lloguer se situa en 1.045 euros mensuals segons Estadística.</p>"
        "</article></body></html>"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if "ok-article" in str(request.url):
            return httpx.Response(200, text=html_ok, headers={"content-type": "text/html; charset=utf-8"})
        return httpx.Response(403, text="Forbidden")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ok = await fetch_article_text("https://www.govern.ad/ok-article", client=client)
        blocked = await fetch_article_text("https://www.govern.ad/blocked", client=client)

    assert ok.fetched_ok is True
    assert ok.paragraph_count == 2
    assert "1.045 euros" in ok.text
    assert blocked.fetched_ok is False
    assert "403" in blocked.note


def test_open_context_question_detector():
    assert is_open_context_question("Quin és el tipus general de l'IGI a Andorra?") is True
    assert is_open_context_question("Com han evolucionat els lloguers i salaris a Andorra?") is True
    assert is_open_context_question("És cert que els lloguers s'han doblat en cinc anys?") is False
    assert is_open_context_question("Els lloguers s'han doblat en cinc anys.") is False


@pytest.mark.asyncio
async def test_dual_mode_pipeline_fact_check_vs_official_context_and_article():
    pipeline = _demo_pipeline()

    # 1) Afirmació factual concreta -> mode fact_check amb veredicte FALS
    fact_report = await pipeline.verify_statement(
        StatementVerifyRequest(
            statement="El preu mitjà del lloguer a Andorra s'ha doblat des del 2020 i la llei prohibeix recuperar el pis per ús propi."
        )
    )
    assert fact_report.total_claims == 1
    assert fact_report.results[0].analysis_mode == "fact_check"
    assert fact_report.results[0].verdict.verdict == VerdictLabel.FALS

    # 2) Pregunta ciutadana oberta -> mode official_context amb dossier oficial
    question_report = await pipeline.verify_statement(
        StatementVerifyRequest(
            statement="Quin és el tipus general de l'IGI a Andorra i què regula la llei?"
        )
    )
    assert question_report.total_claims == 1
    q_res = question_report.results[0]
    assert q_res.analysis_mode == "official_context"
    assert q_res.official_context is not None
    assert q_res.verdict.verdict_label_ca == "Context oficial"
    assert len(q_res.official_context.citations) >= 1
    assert question_report.verdict_counts.get("CONTEXT_OFICIAL") == 1

    # 3) Article complet amb xifra real dins el cos -> extreu i audita afirmació concreta
    article_body = (
        "El cap de Govern ha defensat la política d'habitatge en roda de premsa.\n\n"
        "Durant l'acte, l'oposició ha assegurat que els lloguers a Andorra s'han doblat en cinc anys "
        "i que la llei prohibeix recuperar el pis per ús propi.\n\n"
        "El Govern ha respost que les pròrrogues busquen estabilitzar el mercat."
    )
    art_report = await pipeline.verify_article_news(
        title="Creuament de declaracions sobre les mesures d'habitatge",
        snippet="Govern i oposició debaten l'impacte de les pròrrogues de lloguer.",
        article_text=article_body,
        speaker="Govern / Oposició",
        context="Premsa andorrana",
        source_article_used=True,
        source_article_chars=len(article_body),
        source_article_note="Article complet llegit.",
    )
    assert art_report.mode == "article_news"
    assert art_report.source_article_used is True
    assert art_report.total_claims >= 1
    assert any(r.analysis_mode == "fact_check" for r in art_report.results)
