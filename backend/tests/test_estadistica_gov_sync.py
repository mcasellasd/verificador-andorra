from __future__ import annotations

from datetime import date

import httpx

from app.config import Settings
from app.corpus.qdrant_store import CorpusStore
from app.integrations.estadistica_gov_sync import (
    EstadisticaGovSyncService,
    EstadisticaSyncRequest,
    _classify_estadistica_metadata,
    _infer_period_from_title,
    discover_cass_pdfs,
    discover_sigdde_publications,
    fetch_api_division_document,
    parse_sigdde_publication_detail,
)


def test_classify_estadistica_metadata_routes_agencies_and_tags() -> None:
    org, unit, tags = _classify_estadistica_metadata(
        "A134. Estadística de l’execució trimestral del pressupost del sector públic. 2n trimestre del 2026"
    )
    assert org == "Govern d'Andorra (Pressupost)"
    assert "pressupost" in tags
    assert unit

    org2, _, tags2 = _classify_estadistica_metadata(
        "A142. Índex de Preus de Consum d'Andorra avançat. Novembre del 2026"
    )
    assert org2 == "Departament d'Estadística"
    assert "IPC" in tags2

    org3, _, tags3 = _classify_estadistica_metadata(
        "A115. Estadística de l’energia. Octubre del 2026"
    )
    assert org3 == "Departament d'Estadística"
    assert "FEDA" in tags3


def test_infer_period_from_title() -> None:
    assert _infer_period_from_title("A090. Previsions macroeconòmiques. Període 2026-2031", date(2026, 12, 1)) == "Període 2026-2031"
    assert _infer_period_from_title("A142. IPC avançat. Novembre del 2026", date(2026, 12, 1)) == "Novembre del 2026"
    assert _infer_period_from_title("A062. Característiques dels habitatges. Any 2025", date(2026, 12, 1)) == "Any 2025"


def test_discover_and_parse_sigdde_and_api_with_mock_transport(tmp_path) -> None:
    list_html = """
    <div class="media entrada">
      <a href="https://www.estadistica.ad/portal/apps/sites/#/estadistica-ca/pages/publicacio?Idioma=ca&amp;Id=37275&amp;IdCat=4"></a>
      <span class="mr-4">01/12/2026</span>
      <span class="mr-4">Notes de premsa</span>
      <h4>A142. Índex de Preus de Consum d'Andorra avançat. Novembre del 2026</h4>
    </div>
    """
    detail_html = """
    <html><body>
      <h1>A142. Índex de Preus de Consum d'Andorra avançat. Novembre del 2026</h1>
      <p>La variació interanual estimada de l’IPC és del +4,4% al novembre del 2026.</p>
      <table>
        <tr><th>Indicador</th><th>Oct 2026</th><th>Nov 2026</th></tr>
        <tr><td>IPC anual (%)</td><td>+4,1%</td><td>+4,4%</td></tr>
      </table>
    </body></html>
    """
    api_csv = "Codi;Descripció;2023;2024;2025\n0203010900010001;IPC ANUAL (%) OFICIAL;4,6;2,6;2,7\n"
    cass_html = """
    <html><body>
      <a href="/sites/default/files/documents/RES%20Assalariats%20i%20salari%20per%20sector%20202609.pdf">PDF</a>
      <a href="/sites/default/files/documents/Calendari%202026.pdf">Calendari</a>
    </body></html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/Publicacions/Publicacio" in url:
            return httpx.Response(200, text=detail_html)
        if "/Publicacions" in url:
            return httpx.Response(200, text=list_html)
        if "/estadistiquesdades/api/data" in url:
            return httpx.Response(200, content=api_csv.encode("utf-8"))
        if "cass.ad/estadistiques" in url:
            return httpx.Response(200, text=cass_html)
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as client:
        pubs = discover_sigdde_publications(client, min_year=2025, max_pages=1)
        assert len(pubs) == 1
        assert pubs[0].pub_id == "37275"
        assert pubs[0].pub_date == date(2026, 12, 1)

        docs = parse_sigdde_publication_detail(client, pubs[0], include_pdfs=False)
        assert len(docs) == 1
        assert "+4,4%" in docs[0].text
        assert "| Indicador | Oct 2026 | Nov 2026 |" in docs[0].metadata["taula_markdown"]

        api_doc = fetch_api_division_document(
            client,
            {
                "id_division": 629,
                "code": "api-div-629-ipc-bopa",
                "title": "IPC anual oficial BOPA",
                "indicador": "IPC anual (%)",
                "unitat": "%",
                "organisme": "Departament d'Estadística",
                "start_date": "2023",
                "etiquetes": ["IPC"],
            },
            end_year=2025,
        )
        assert api_doc is not None
        assert "2,7" in api_doc.metadata["taula_markdown"]

        cass_pdfs = discover_cass_pdfs(client, min_year=2025, max_pdfs=10)
        assert len(cass_pdfs) == 1
        assert cass_pdfs[0].periode == "2026-09"

        settings = Settings(
            qdrant_mode="memory",
            demo_mode=True,
            auto_seed_demo_corpus=False,
            estadistica_sync_state_path=str(tmp_path / "est_state.json"),
        )
        store = CorpusStore(settings=settings)
        service = EstadisticaGovSyncService(settings=settings, store=store)
        summary = service.run_sync_blocking(
            EstadisticaSyncRequest(
                min_year=2025,
                max_docs=10,
                max_pages=1,
                include_publicacions=True,
                include_pdfs=False,
                include_api=True,
                include_cass=False,
                include_seed_baseline=True,
            ),
            http_client=client,
        )
        assert summary.status == "ok"
        assert summary.processed_docs >= 6
        assert summary.chunks_indexed >= 6

        # Segona execució incremental: tot ja està indexat
        summary2 = service.run_sync_blocking(
            EstadisticaSyncRequest(
                min_year=2025,
                max_docs=10,
                max_pages=1,
                include_publicacions=True,
                include_pdfs=False,
                include_api=True,
                include_cass=False,
                include_seed_baseline=True,
            ),
            http_client=client,
        )
        assert summary2.processed_docs == 0
        assert summary2.already_indexed >= 6
