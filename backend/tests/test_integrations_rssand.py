from __future__ import annotations

from fastapi.testclient import TestClient

from app.agents.pipeline import FactCheckPipeline, get_pipeline
from app.config import Settings, get_settings
from app.corpus.qdrant_store import CorpusStore, get_corpus_store
from app.integrations.rssand_client import (
    RssandNewsItem,
    RssandParliamentaryItem,
    RssandVerifyNewsRequest,
    build_statement_from_news,
    map_official_news_to_documents,
    map_parliamentary_to_documents,
    normalize_rssand_news_item,
)
from app.main import create_app
from app.models.corpus import CollectionKey


def test_embedding_provider_auto_selects_deepinfra_for_remote_qdrant() -> None:
    s = Settings(
        DEMO_MODE=False,
        OPENAI_API_KEY="sk-test-real-key",
        QDRANT_MODE="remote",
        DEEPINFRA_API_KEY="di-test-key",
    )
    assert s.resolved_embedding_provider == "deepinfra"

    s_mem = Settings(
        DEMO_MODE=True,
        QDRANT_MODE="memory",
        DEEPINFRA_API_KEY="di-test-key",
    )
    assert s_mem.resolved_embedding_provider == "hash"


def test_official_news_mapper_excludes_press_and_maps_institutions() -> None:
    raw_items = [
        {
            "title": "Titular de premsa sobre lloguers",
            "link": "https://www.bondia.ad/economia/lloguers",
            "date": "2026-11-20T10:00:00Z",
            "source": "Bondia",
            "sourceId": "bondia",
            "snippet": "Un article periodístic que no pot entrar al corpus oficial.",
        },
        {
            "title": "El Consell General aprova la Llei de mesures d'habitatge",
            "link": "https://www.consellgeneral.ad/ca/noticies/habitatge",
            "date": "2026-11-20T12:00:00Z",
            "source": "Consell General",
            "sourceId": "consell_noticies",
            "snippet": "El Ple ha aprovat la reforma amb 18 vots a favor i 10 en contra.",
            "practiceArea": "Habitatge i urbanisme",
            "legalStage": "Aprovació parlamentària",
        },
        {
            "title": "Comunicat de l'AFA sobre requeriments de solvència bancària 2026",
            "link": "https://www.afa.ad/ca/comunicat-solvencia",
            "date": "2026-11-19T09:00:00Z",
            "source": "AFA (Financer)",
            "sourceId": "afa",
            "snippet": "L'Autoritat Financera Andorrana actualitza els llindars prudencials.",
            "practiceArea": "Financer i assegurances",
        },
    ]
    normalized = [normalize_rssand_news_item(item) for item in raw_items]
    assert normalized[0].is_press is True
    assert normalized[1].is_press is False
    assert normalized[2].is_press is False

    docs = map_official_news_to_documents(normalized)
    assert len(docs) == 2
    by_col = {d.collection: d for d in docs}
    assert CollectionKey.CONSELL_GENERAL in by_col
    assert CollectionKey.ESTADISTICA_GOV in by_col
    assert by_col[CollectionKey.ESTADISTICA_GOV].metadata["organisme"] == "AFA"


def test_parliamentary_mapper_and_verify_news_endpoint() -> None:
    parl_items = [
        RssandParliamentaryItem(
            id="12345",
            title="Projecte de llei de regulació d'arrendaments urbans",
            type="Projecte de llei",
            stage="En fase d'informes",
            latest_date="2026-11-18",
            latest_action="Informe favorable de la Comissió d'Economia",
            url="https://seu.consellgeneral.ad/normativaMilloradaAnunciPublic/registrePublicacio/12345",
            events=["Presentat el 01/10/2026", "Informe favorable el 18/11/2026"],
        )
    ]
    docs = map_parliamentary_to_documents(parl_items)
    assert len(docs) == 1
    assert docs[0].collection == CollectionKey.CONSELL_GENERAL
    assert docs[0].metadata["expedient_id"] == "12345"

    req = RssandVerifyNewsRequest(
        title="El tipus general de l'IGI a Andorra és del 4,5%",
        snippet="Segons dades publicades avui al debat fiscal del Consell General.",
        source="Bondia",
        source_id="bondia",
        link="https://www.bondia.ad/economia/igi",
        date="2026-11-24",
        practice_area="Fiscal i duaner",
    )
    stmt = build_statement_from_news(req)
    assert "4,5%" in stmt.statement
    assert "Bondia" in (stmt.context or "")

    settings = Settings(DEMO_MODE=True, QDRANT_MODE="memory", AUTO_SEED_DEMO_CORPUS=True)
    store = CorpusStore(settings=settings)
    pipeline = FactCheckPipeline(settings=settings, store=store)
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_corpus_store] = lambda: store
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    client = TestClient(app)

    res = client.post("/api/integrations/rssand/verify-news", json=req.model_dump())
    assert res.status_code == 200
    data = res.json()
    assert data["total_claims"] == 1
    assert data["results"][0]["verdict"]["verdict"] in {"CERT", "CERT_FORA_DE_CONTEXT", "IMPRECIS", "FALS", "NO_VERIFICABLE"}


def test_political_controversy_classifier_filters_routine_news_and_detects_political_claims() -> None:
    routine_sports = normalize_rssand_news_item(
        {
            "title": "La sub-19 enceta el Preeuropeu amb derrota",
            "snippet": "El combinat andorrà perd el primer partit.",
            "source": "Bondia",
            "sourceId": "bondia",
        }
    )
    routine_accident = normalize_rssand_news_item(
        {
            "title": "Atropellament en un pas de vianants a l'avinguda Meritxell",
            "snippet": "Els serveis d'emergència s'han mobilitzat aquest matí.",
            "source": "Altaveu",
            "sourceId": "altaveu",
        }
    )
    routine_municipal = normalize_rssand_news_item(
        {
            "title": "Campanya del Comú d&#039;Encamp per acabar amb l’abandonament de voluminosos",
            "snippet": "La iniciativa incideix en la necessitat de seguir el procediment.",
            "source": "Bondia",
            "sourceId": "bondia",
        }
    )
    political_claim = normalize_rssand_news_item(
        {
            "title": "El programa 30-40 acumula fins a 50 sol·licituds pendents de resolució",
            "snippet": "Subtítulo: Govern afirma que la partida pressupostària és ampliable per atendre totes les peticions d'habitatge.",
            "source": "El Periòdic",
            "sourceId": "elperiodic",
        }
    )
    opposition_clash = normalize_rssand_news_item(
        {
            "title": "Concòrdia acusa el Govern de bloquejar la pròrroga dels lloguers",
            "snippet": "«El preu del lloguer s'ha doblat i la llei no protegeix les famílies», denuncia el grup parlamentari.",
            "source": "Altaveu",
            "sourceId": "altaveu",
        }
    )

    assert routine_sports.is_political_claim is False
    assert routine_accident.is_political_claim is False
    assert routine_municipal.is_political_claim is False
    assert routine_municipal.title == "Campanya del Comú d'Encamp per acabar amb l’abandonament de voluminosos"

    assert political_claim.is_political_claim is True
    assert political_claim.controversy_score >= 60
    assert any("Govern" in a for a in political_claim.detected_actors)

    assert opposition_clash.is_political_claim is True
    assert opposition_clash.controversy_score >= 80
    assert opposition_clash.extracted_quote is not None
    assert "doblat" in opposition_clash.extracted_quote


def test_reranker_reorders_candidates_and_falls_back_safely() -> None:
    from app.observability.phoenix_tracing import emit_phoenix_span, now_ns

    settings = Settings(DEMO_MODE=True, QDRANT_MODE="memory", AUTO_SEED_DEMO_CORPUS=True)
    assert settings.resolved_rerank_provider == "none"

    remote_settings = Settings(
        DEMO_MODE=False,
        OPENAI_API_KEY="sk-test",
        QDRANT_MODE="remote",
        DEEPINFRA_API_KEY="di-test",
    )
    assert remote_settings.resolved_rerank_provider == "deepinfra"

    # Phoenix és opt-in: sense endpoint no envia res
    assert (
        emit_phoenix_span(
            name="test.span",
            span_kind="LLM",
            start_time_ns=now_ns(),
            end_time_ns=now_ns(),
            settings=settings,
        )
        is False
    )

    store = CorpusStore(settings=settings)

    class _FakeReranker:
        def score_documents(self, query: str, documents: list[str]) -> list[float]:
            # Posa al capdavant el fragment que contingui "4,5%"
            return [0.99 if "4,5%" in doc else 0.12 for doc in documents]

    store.reranker = _FakeReranker()  # type: ignore[assignment]
    store.rerank_provider = "deepinfra"
    store.rerank_model = "fake-reranker"
    hits = store.search("impost general indirecte tipus", collections=[CollectionKey.BOPA_LLEIS], top_k=2)
    assert hits
    assert "4,5%" in hits[0].exact_quote
    assert hits[0].metadata.get("_rerank_score") == 0.99

    class _FailingReranker:
        def score_documents(self, query: str, documents: list[str]) -> list[float]:
            raise RuntimeError("simulated network timeout")

    store.reranker = _FailingReranker()  # type: ignore[assignment]
    fallback_hits = store.search("IGI 4,5%", collections=[CollectionKey.BOPA_LLEIS], top_k=2)
    assert fallback_hits
