from __future__ import annotations

from datetime import date
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.config import Settings
from app.corpus.qdrant_store import CorpusStore, HashEmbedder
from app.integrations import consell_general_sync as cgs
from app.main import create_app
from app.models.corpus import CollectionKey

ARCHIVE_ROOT_HTML = """
<html><body>
  <a href="https://www.consellgeneral.ad/ca/arxiu/diari-oficial-del-consell-general-1/any-2023">2023</a>
  <a href="https://www.consellgeneral.ad/ca/arxiu/diari-oficial-del-consell-general-1/any-2021">2021</a>
  <a href="https://www.consellgeneral.ad/ca/arxiu/diari-oficial-del-consell-general-1/any-2018">2018</a>
</body></html>
"""

ARCHIVE_2023_HTML = """
<div id="content-core">
  <div class="item visualIEFloatFix">
    <h2 class="headline">
      <a href="https://www.consellgeneral.ad/ca/arxiu/diari-oficial-del-consell-general-1/any-2023/dcg-01-2023" class="summary url">DCG 01/2023</a>
    </h2>
    <div class="description">Sessió ordinària celebrada el dia 12 de gener del 2023</div>
    <div class="field field-legis"><label>Casa de la Vall, <span>12/01/2023</span></label></div>
    <div class="field field-legis">
      <a href="https://www.consellgeneral.ad/ca/arxiu/diari-oficial-del-consell-general-1/any-2023/dcg-01-2023/at_download/pdf">Diari 1-2023.pdf</a>
    </div>
    <div class="field field-legis">
      <div id="parent-fieldname-contingut-1">
        <ul><li>Punt Únic: Preguntes al Govern amb resposta oral.</li></ul>
      </div>
    </div>
  </div>
</div>
"""

PORTLET_HTML = """
<div id="content-core">
  <div class="tileItem visualIEFloatFix pos-relative">
    <h3 class="tileHeadline">
      <a href="https://www.consellgeneral.ad/ca/portlet-portada/diari-del-consell-general/noticia.2023-02-22.7070035525" class="summary url stretched-link">Diari de sessions del Consell General</a>
    </h3>
    <p class="tileBody"><span class="description">16/12/2021</span></p>
  </div>
  <div class="tileItem visualIEFloatFix pos-relative">
    <h3 class="tileHeadline">
      <a href="https://www.consellgeneral.ad/ca/portlet-portada/diari-del-consell-general/noticia.2017-01-01.111" class="summary url stretched-link">Diari de sessions antic</a>
    </h3>
    <p class="tileBody"><span class="description">10/01/2017</span></p>
  </div>
</div>
"""

PORTLET_DETAIL_HTML = """
<div id="parent-fieldname-text" class="plain">
  <p><a href="https://www.consellgeneral.ad/ca/arxiu/diari-oficial-del-consell-general-1/any-2021/Diari272021.pdf">DCG 27/2021</a></p>
  <ul><li>Punt únic: Projecte de llei de mesures urgents.</li></ul>
</div>
"""

SAMPLE_PDF_TEXT = """Diari Oficial del
Consell General
Any 2023 – VIII Legislatura – Núm. 1/2023
Sessió ordinària celebrada el dia 12 de gener del 2023
És present el M. I. Sr. Xavier Espot Zamora, Cap de Govern, acompanyat dels
M. I. Srs. Cèsar Marquina, ministre de Finances; Ester Molné, ministra de Justícia.
Assisteix també el secretari general.

La Sra. síndica general:
Obrim la sessió.

El Sr. Pere López:
En relació amb les factures endarrerides amb proveïdors de l'Administració pública, el mes de maig el Govern va informar d'un deute de 12 milions d'euros i volem saber quina és la situació real dels pagaments a dia d'avui i el compliment del termini legal de 60 dies.

El Sr. Cèsar Marquina:
Tal com ha apuntat el senyor López, el termini legal és de 60 dies. Al maig els imports endarrerits ascendien a 12 milions d'euros i a dia d'avui s'han reduït fins a 3 milions d'euros gràcies al reforç administratiu.

La Sra. síndica general:
Sotmetem a votació el projecte de llei: s'aprova per assentiment unànime de la cambra, amb 28 vots a favor, 0 en contra i 0 abstencions.
"""


def test_parse_catalan_and_numeric_dates() -> None:
    assert cgs.parse_catalan_or_numeric_date("12/01/2023") == date(2023, 1, 12)
    assert cgs.parse_catalan_or_numeric_date("7 d'octubre del 2021") == date(2021, 10, 7)
    assert cgs.parse_catalan_or_numeric_date("16 de desembre del 2021") == date(2021, 12, 16)
    assert cgs.parse_catalan_or_numeric_date("sense data") is None


def test_parse_archive_and_portlet_html_and_deduplicate() -> None:
    years = cgs.parse_archive_root_years(
        ARCHIVE_ROOT_HTML,
        base_url="https://www.consellgeneral.ad/ca/arxiu/diari-oficial-del-consell-general-1",
        min_year=2019,
    )
    assert [y for y, _ in years] == [2023, 2021]

    archive_entries = cgs.parse_archive_year_page(
        ARCHIVE_2023_HTML,
        year=2023,
        year_url="https://www.consellgeneral.ad/ca/arxiu/diari-oficial-del-consell-general-1/any-2023",
    )
    assert len(archive_entries) == 1
    assert archive_entries[0].dcg_code == "DCG 01/2023"
    assert archive_entries[0].session_date == date(2023, 1, 12)
    assert "Preguntes al Govern" in archive_entries[0].agenda_text
    assert archive_entries[0].pdf_url.endswith("/at_download/pdf")

    items, _ = cgs.parse_portlet_listing_page(
        PORTLET_HTML,
        portlet_url="https://www.consellgeneral.ad/ca/portlet-portada/diari-del-consell-general",
    )
    assert len(items) == 2
    assert items[0]["session_date"] == date(2021, 12, 16)

    detail_entry = cgs.parse_portlet_detail_page(
        PORTLET_DETAIL_HTML,
        detail_url=items[0]["detail_url"],
        fallback_title=items[0]["title"],
        fallback_date=items[0]["session_date"],
    )
    assert detail_entry is not None
    assert detail_entry.dcg_code == "DCG 27/2021"

    dup_entry = archive_entries[0].model_copy(update={"source": "portlet", "agenda_text": ""})
    merged = cgs.deduplicate_entries([dup_entry, archive_entries[0], detail_entry])
    assert len(merged) == 2
    assert merged[0].dcg_code == "DCG 01/2023"
    assert merged[0].source == "archive"
    assert "Preguntes al Govern" in merged[0].agenda_text


def test_parse_diari_pdf_segments_turns_and_votes(monkeypatch) -> None:
    monkeypatch.setattr(cgs, "extract_pdf_text", lambda _bytes: SAMPLE_PDF_TEXT)
    entry = cgs.DiariCatalogEntry(
        dcg_code="DCG 01/2023",
        year=2023,
        number=1,
        title="DCG 01/2023",
        session_date=date(2023, 1, 12),
        description="Sessió ordinària celebrada el dia 12 de gener del 2023",
        agenda_text="Punt Únic: Preguntes al Govern amb resposta oral.",
        detail_url="https://www.consellgeneral.ad/dcg-01-2023",
        pdf_url="https://www.consellgeneral.ad/dcg-01-2023/at_download/pdf",
        source="archive",
    )
    docs = cgs.parse_diari_pdf_to_documents(entry, b"%PDF-1.4 fake")
    # Ordre del dia + Pere López + Cèsar Marquina + votació de la Síndica ("Obrim la sessió." filtrat per curt)
    assert len(docs) == 4
    speakers = [d.metadata["orador"] for d in docs]
    assert "Sindicatura / Ordre del dia" in speakers
    assert "Pere López" in speakers
    assert "Cèsar Marquina" in speakers
    assert "síndica general" in speakers

    marquina_doc = next(d for d in docs if d.metadata["orador"] == "Cèsar Marquina")
    assert marquina_doc.metadata["grup_parlamentari"] == "Govern d'Andorra"
    assert marquina_doc.metadata["expedient_id"] == "DCG 01/2023"

    vote_doc = next(d for d in docs if d.metadata["orador"] == "síndica general")
    assert "28 vots a favor" in vote_doc.metadata["resultat_votacio"]
    assert "votacio" in vote_doc.metadata["etiquetes"]


def test_batch_embedder_and_incremental_sync_skip_duplicates(tmp_path: Path, monkeypatch) -> None:
    embedder = HashEmbedder(dim=64)
    vecs = embedder.embed_batch(["Primer text", "Segon text", "Tercer text"], batch_size=2)
    assert len(vecs) == 3
    assert all(len(v) == 64 for v in vecs)

    monkeypatch.setattr(cgs, "extract_pdf_text", lambda _bytes: SAMPLE_PDF_TEXT)

    settings = Settings(
        DEMO_MODE=True,
        QDRANT_MODE="memory",
        AUTO_SEED_DEMO_CORPUS=False,
        DIARI_SYNC_ENABLED=False,
        DIARI_SYNC_MIN_YEAR=2023,
        DIARI_SYNC_STATE_PATH=str(tmp_path / "sync_state.json"),
    )
    store = CorpusStore(settings=settings)
    service = cgs.DiariSyncService(settings=settings, store=store)

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == settings.diari_sync_archive_url:
            return httpx.Response(200, text=ARCHIVE_ROOT_HTML)
        if url.endswith("/any-2023"):
            return httpx.Response(200, text=ARCHIVE_2023_HTML)
        if url.endswith("/at_download/pdf"):
            return httpx.Response(200, content=b"%PDF-1.4 fake")
        if url == settings.diari_sync_portlet_url:
            return httpx.Response(200, text="<div></div>")
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as mock_http:
        first = service.run_sync_blocking(
            cgs.DiariSyncRequest(min_year=2023, max_docs=5),
            http_client=mock_http,
        )
        assert first.status == "ok"
        assert first.discovered_total == 1
        assert first.processed_docs == 1
        assert first.chunks_indexed == 4
        assert first.indexed_codes == ["DCG 01/2023"]

        indexed = store.get_indexed_field_values(
            CollectionKey.CONSELL_GENERAL,
            ["expedient_id", "url_oficial"],
        )
        assert "DCG 01/2023" in indexed["expedient_id"]

        # Segona execució: ha de saltar el document sense tornar a indexar
        second = service.run_sync_blocking(
            cgs.DiariSyncRequest(min_year=2023, max_docs=5),
            http_client=mock_http,
        )
        assert second.status == "ok"
        assert second.already_indexed == 1
        assert second.processed_docs == 0
        assert second.chunks_indexed == 0
        assert second.skipped_codes == ["DCG 01/2023"]


def test_consell_general_sync_api_endpoints(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(cgs, "extract_pdf_text", lambda _bytes: SAMPLE_PDF_TEXT)

    settings = Settings(
        DEMO_MODE=True,
        QDRANT_MODE="memory",
        AUTO_SEED_DEMO_CORPUS=False,
        DIARI_SYNC_ENABLED=False,
        DIARI_SYNC_MIN_YEAR=2023,
        DIARI_SYNC_STATE_PATH=str(tmp_path / "api_sync_state.json"),
    )
    store = CorpusStore(settings=settings)
    service = cgs.DiariSyncService(settings=settings, store=store)

    app = create_app()
    app.dependency_overrides[cgs.get_diari_sync_service] = lambda: service
    client = TestClient(app)

    status_res = client.get("/api/corpus/consell-general/sync/status")
    assert status_res.status_code == 200
    assert status_res.json()["scheduler_enabled"] is False
    assert status_res.json()["is_running"] is False

    # Dry-run simulat amb mock del servei
    monkeypatch.setattr(
        service,
        "run_sync_blocking",
        lambda req: cgs.DiariSyncRunSummary(
            started_at=cgs.datetime.now(cgs.timezone.utc),
            finished_at=cgs.datetime.now(cgs.timezone.utc),
            status="dry_run",
            discovered_total=2,
            already_indexed=1,
            processed_docs=0,
            chunks_indexed=0,
            indexed_codes=["DCG 02/2023"],
            skipped_codes=["DCG 01/2023"],
        ),
    )
    sync_res = client.post(
        "/api/corpus/consell-general/sync",
        json={"min_year": 2023, "dry_run": True, "background": False},
    )
    assert sync_res.status_code == 200
    body = sync_res.json()
    assert body["status"] == "dry_run"
    assert body["indexed_codes"] == ["DCG 02/2023"]
