from __future__ import annotations

from datetime import date
from pathlib import Path

import httpx

from app.config import Settings
from app.corpus.qdrant_store import CorpusStore
from app.integrations import consell_general_sync as cgs
from app.integrations import seu_consell_sync as scs
from app.models.corpus import CollectionKey

SEU_SIDEBAR_HTML = """
<html><body>
  <nav>
    <a href="/normativaMilloradaAnunciPublic/categories/66">Actes del Ple del Consell General 2026</a>
    <a href="/normativaMilloradaAnunciPublic/categories/61">Actes del Ple del Consell General 2025</a>
    <a href="/normativaMilloradaAnunciPublic/categories/59">Actes del Ple del Consell General 2024</a>
    <a href="/normativaMilloradaAnunciPublic/categories/40">Actes del Ple del Consell General 2023</a>
    <a href="/normativaMilloradaAnunciPublic/categories/65">BCG 2026</a>
    <a href="/normativaMilloradaAnunciPublic/categories/64">BCG 2025</a>
    <a href="/normativaMilloradaAnunciPublic/categories/62">BCG 2024</a>
    <a href="/normativaMilloradaAnunciPublic/categories/63">BCG 2023</a>
  </nav>
</body></html>
"""

SEU_ACTES_2026_P1_HTML = SEU_SIDEBAR_HTML + """
<div class="dElementPublicacioDefecte">
  <div class="contingut">
    <div class="titol">Acta 19/26 del Ple del Consell General</div>
    <div class="data-registre-publicacions"><span>30/11/2026 15:57</span></div>
    <div class="top"><p>Sessió ordinària del Ple del Consell General del dia 29 d'octubre del 2026, a les 9.30h.</p></div>
    <div class="bottom">
      <div class="documentsAdjunts">
        <ul><li><a href="/documentPublic/download/3602">Acta 19/26 del Ple del Consell General (Pdf, 2499,18 Kb)</a></li></ul>
      </div>
    </div>
  </div>
</div>
<a href="/normativaMilloradaAnunciPublic/categories/66?max=10&amp;offset=10">Següent</a>
"""

SEU_ACTES_2026_P2_HTML = """
<div class="dElementPublicacioDefecte">
  <div class="contingut">
    <div class="titol">Acta 18/26 del Ple del Consell General</div>
    <div class="data-registre-publicacions"><span>20/11/2026 11:00</span></div>
    <div class="top"><p>Sessió ordinària del Ple del Consell General del dia 15 d'octubre del 2026.</p></div>
    <div class="bottom">
      <div class="documentsAdjunts">
        <ul><li><a href="/documentPublic/download/3556">Acta 18/26 del Ple del Consell General</a></li></ul>
      </div>
    </div>
  </div>
</div>
"""

SEU_BCG_2026_HTML = """
<div class="dElementPublicacioDefecte">
  <div class="contingut">
    <div class="titol">BCG 100-2026</div>
    <div class="data-registre-publicacions"><span>30/11/2026 12:00</span></div>
    <div class="top"><p>Butlletí del Consell General núm. 100/2026 de 30 de novembre del 2026.</p></div>
    <div class="bottom">
      <div class="documentsAdjunts">
        <ul><li><a href="/documentPublic/download/3601">BCG 100-2026 (Pdf, 484,56 Kb)</a></li></ul>
      </div>
    </div>
  </div>
</div>
"""

SCANNED_STAMP_ONLY_TEXT = """
PÀGINA: 1 de 2 DATA I HORA DE LA GENERACIÓ DE LA CÒPIA: 30/11/2026 13:01
Aquest document és una còpia autèntica del document electrònic original. Podeu comprovar la seva validesa a https://registre.consellgeneral.ad/Consellers/ValidarDocuments.aspx?csv=abc
emprant el codi segur de verificació.
DOCUMENTS
TIPUS: Acta
NOM: Acta PLE 29-10-2026 PLE 0019-2026
UNITAT: Secretari General
ORIGEN: Administració
CODI SEGUR DE VERIFICACIÓ: abc
IDENTIFICADOR: ES_XXXXXXXXX_2026_0000073214
ESTAT D'ELABORACIÓ: Signat/validat
NIVELL D'ACCÉS:
REFERÈNCIES
SIGNATURES
CONSELL GENERAL (SIGNATURA): 27/11/2026 14:49
CARLES ENSENYAT REIG: 27/11/2026 15:36
EXPEDIENTS: 1210C-0394/2026, 1210C-0397/2026, 1210C-0416/2026, 1210C\ufffd0492/2026, 1210C-0507/2026
1210C-0416/2026, 1210C-0511/2026
\uf0b7
-
"""


def test_parse_seu_year_categories_and_pages() -> None:
    actes_cats = scs.parse_seu_year_categories(
        SEU_SIDEBAR_HTML,
        base_url="https://seu.consellgeneral.ad",
        kind="acta",
        min_year=2024,
    )
    assert [y for y, _ in actes_cats] == [2026, 2025, 2024]
    assert actes_cats[0][1].endswith("/categories/66")

    bcg_cats = scs.parse_seu_year_categories(
        SEU_SIDEBAR_HTML,
        base_url="https://seu.consellgeneral.ad",
        kind="bcg",
        min_year=2024,
    )
    assert [y for y, _ in bcg_cats] == [2026, 2025, 2024]
    assert bcg_cats[0][1].endswith("/categories/65")

    entries_p1, next_url = scs.parse_seu_category_page(
        SEU_ACTES_2026_P1_HTML,
        base_url="https://seu.consellgeneral.ad",
        category_url="https://seu.consellgeneral.ad/normativaMilloradaAnunciPublic/categories/66",
        kind="acta",
        year=2026,
    )
    assert len(entries_p1) == 1
    assert entries_p1[0].doc_code == "ACTA 19/2026"
    assert entries_p1[0].session_date == date(2026, 10, 29)
    assert entries_p1[0].pdf_url == "https://seu.consellgeneral.ad/documentPublic/download/3602"
    assert next_url == "https://seu.consellgeneral.ad/normativaMilloradaAnunciPublic/categories/66?max=10&offset=10"


def test_strip_csv_stamp_and_selective_ocr_for_scanned_acta(monkeypatch) -> None:
    stripped_scanned = scs.strip_seu_csv_stamp(SCANNED_STAMP_ONLY_TEXT)
    assert stripped_scanned == ""

    assert scs._is_refusal_text("Ho sento, però no puc transcriure literalment el text d'aquesta pàgina.")
    assert not scs._is_refusal_text("El Ple del Consell General aprova la llei amb 20 vots a favor.")

    native_with_stamp = SCANNED_STAMP_ONLY_TEXT + "\nACTA 23/24\nSessió tradicional de Sant Tomàs."
    stripped_native = scs.strip_seu_csv_stamp(native_with_stamp)
    assert "ACTA 23/24" in stripped_native
    assert "CODI SEGUR DE VERIFICACIÓ" not in stripped_native
    assert "EXPEDIENTS" not in stripped_native

    # Simulem un PDF amb 1 pàgina escanejada (només segell) i 1 pàgina amb text natiu
    monkeypatch.setattr(
        scs,
        "_extract_native_pages",
        lambda _b: [
            "",
            "Punt 2. Aprovació de la Llei d'habitatge: s'aprova amb 18 vots a favor, 6 en contra i 4 abstencions.",
        ],
    )
    ocr_called_pages: list[int] = []

    def fake_ocr(
        pdf_bytes: bytes,
        page_indices: list[int],
        api_key: str,
        model: str = "Qwen/Qwen3-VL-30B-A3B-Instruct",
    ):
        ocr_called_pages.extend(page_indices)
        return {
            0: "Punt 1. Obertura de la sessió del Ple del Consell General del dia 29 d'octubre del 2026. Preguntes orals al Govern."
        }

    monkeypatch.setattr(scs, "ocr_pdf_pages_with_deepinfra", fake_ocr)

    settings = Settings(
        DEEPINFRA_API_KEY="deepinfra-test-key",
        OPENAI_API_KEY="sk-real-looking-test-key",
        DEMO_MODE=False,
        QDRANT_MODE="memory",
    )
    entry = scs.SeuCatalogEntry(
        doc_code="ACTA 19/2026",
        kind="acta",
        year=2026,
        number=19,
        title="Acta 19/26 del Ple del Consell General",
        session_date=date(2026, 10, 29),
        description="Sessió ordinària del Ple del Consell General del dia 29 d'octubre del 2026.",
        category_url="https://seu.consellgeneral.ad/normativaMilloradaAnunciPublic/categories/66",
        pdf_url="https://seu.consellgeneral.ad/documentPublic/download/3602",
    )

    docs = scs.parse_seu_pdf_to_documents(entry, b"%PDF-fake", settings=settings, enable_ocr=True)
    assert ocr_called_pages == [0]
    assert len(docs) >= 2
    assert all(d.metadata["expedient_id"] == "ACTA 19/2026" for d in docs)
    assert any("18 vots a favor" in d.metadata["resultat_votacio"] for d in docs)
    assert any("ocr_visio" in d.metadata["etiquetes"] for d in docs)

    # Si l'OCR falla en més de la meitat de pàgines escanejades, ha de llançar RuntimeError
    monkeypatch.setattr(scs, "_extract_native_pages", lambda _b: ["", "", "", ""])
    monkeypatch.setattr(scs, "ocr_pdf_pages_with_deepinfra", lambda **_kw: {0: "Només 1 de 4"})
    import pytest

    with pytest.raises(RuntimeError, match="Cobertura OCR insuficient"):
        scs.parse_seu_pdf_to_documents(entry, b"%PDF-fake", settings=settings, enable_ocr=True)


def test_unified_incremental_sync_with_seu_actes_and_bcg(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        scs,
        "_extract_native_pages",
        lambda pdf_bytes: (
            ["Punt 1. Votació del projecte de llei: s'aprova per unanimitat amb 28 vots a favor."]
            if b"ACTA" in pdf_bytes
            else ["Any 2026 - BCG 100/2026. Resposta escrita del Govern sobre habitatge i cartera digital."]
        ),
    )

    settings = Settings(
        DEMO_MODE=True,
        QDRANT_MODE="memory",
        AUTO_SEED_DEMO_CORPUS=False,
        DIARI_SYNC_ENABLED=False,
        DIARI_SYNC_MIN_YEAR=2026,
        DIARI_SYNC_STATE_PATH=str(tmp_path / "seu_sync_state.json"),
        SEU_SYNC_ENABLED=True,
    )
    store = CorpusStore(settings=settings)
    service = cgs.DiariSyncService(settings=settings, store=store)

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/categories/6") or url.endswith("/categories/66"):
            return httpx.Response(200, text=SEU_ACTES_2026_P1_HTML)
        if "categories/66" in url and "offset=10" in url:
            return httpx.Response(200, text=SEU_ACTES_2026_P2_HTML)
        if url.endswith("/categories/65"):
            return httpx.Response(200, text=SEU_BCG_2026_HTML)
        if url.endswith("/download/3602"):
            return httpx.Response(200, content=b"%PDF-ACTA-19")
        if url.endswith("/download/3556"):
            return httpx.Response(200, content=b"%PDF-ACTA-18")
        if url.endswith("/download/3601"):
            return httpx.Response(200, content=b"%PDF-BCG-100")
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as mock_http:
        req = cgs.DiariSyncRequest(
            min_year=2026,
            max_docs=10,
            include_archive=False,
            include_portlet=False,
            include_seu_actes=True,
            include_seu_bcg=True,
        )
        first = service.run_sync_blocking(req, http_client=mock_http)
        assert first.status == "ok"
        assert first.discovered_total == 3
        assert first.processed_docs == 3
        assert first.indexed_codes == ["ACTA 19/2026", "ACTA 18/2026", "BCG 100/2026"]

        indexed = store.get_indexed_field_values(CollectionKey.CONSELL_GENERAL, ["expedient_id"])
        assert {"ACTA 19/2026", "ACTA 18/2026", "BCG 100/2026"}.issubset(indexed["expedient_id"])

        second = service.run_sync_blocking(req, http_client=mock_http)
        assert second.status == "ok"
        assert second.already_indexed == 3
        assert second.processed_docs == 0
        assert second.chunks_indexed == 0
