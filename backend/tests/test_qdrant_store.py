from __future__ import annotations

from app.config import Settings
from app.corpus.qdrant_store import CorpusStore
from app.models.corpus import CollectionKey, OfficialDocumentInput


def _make_memory_store() -> CorpusStore:
    settings = Settings(
        DEMO_MODE=True,
        QDRANT_MODE="memory",
        AUTO_SEED_DEMO_CORPUS=True,
    )
    return CorpusStore(settings=settings)


def test_memory_store_seeds_all_four_collections() -> None:
    store = _make_memory_store()
    statuses = store.inspect_collections()
    assert len(statuses) == 4
    by_key = {s.logical_key: s for s in statuses}
    assert by_key[CollectionKey.BOPA_LLEIS].points_count >= 4
    assert by_key[CollectionKey.ESTADISTICA_GOV].points_count >= 4
    assert by_key[CollectionKey.CONSELL_GENERAL].points_count >= 2
    assert by_key[CollectionKey.JUSTICIA_TC_TSJ].points_count >= 2


def test_search_returns_relevant_bopa_and_estadistica_fragments() -> None:
    store = _make_memory_store()

    igi_hits = store.search(
        query="Quin és el tipus general de l'IGI a Andorra?",
        collections=[CollectionKey.BOPA_LLEIS],
        top_k=3,
    )
    assert igi_hits
    assert "4,5%" in igi_hits[0].exact_quote
    assert igi_hits[0].evidence_id == "EV-1"

    lloguer_hits = store.search(
        query="Evolució del preu mitjà del lloguer 2020 2025",
        collections=[CollectionKey.ESTADISTICA_GOV],
        top_k=3,
    )
    assert lloguer_hits
    assert lloguer_hits[0].table_markdown is not None
    assert "1.045" in lloguer_hits[0].table_markdown


def test_upsert_custom_document_and_retrieve() -> None:
    store = _make_memory_store()
    inserted = store.upsert_documents(
        [
            OfficialDocumentInput(
                id="feda-energia-2025",
                collection=CollectionKey.ESTADISTICA_GOV,
                text="FEDA informa que la producció elèctrica nacional va cobrir el 21,5% de la demanda total del 2025.",
                metadata={
                    "titol_taula": "Balanç elèctric nacional FEDA 2025",
                    "data_publicacio": "2026-01-15",
                    "indicador": "Producció elèctrica pròpia",
                    "periode": "2025",
                    "unitat": "%",
                    "organisme": "FEDA",
                    "url_oficial": "https://www.feda.ad/estadistiques",
                },
            )
        ]
    )
    assert inserted == 1
    hits = store.search("producció elèctrica FEDA 2025", collections=[CollectionKey.ESTADISTICA_GOV], top_k=2)
    assert any("21,5%" in h.exact_quote for h in hits)
