from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.corpus.ingestion import validate_metadata_for_collection
from app.glossary.terminology import get_glossary
from app.models.corpus import CollectionKey


def test_glossary_detects_andorran_terms_and_foreign_confusions() -> None:
    glossary = get_glossary()

    terms = [e.term for e in glossary.detect_terms("El Comú aprova una ordinació i la Llei qualificada al BOPA")]
    assert "Comú" in terms
    assert "Ordinació" in terms
    assert "Llei qualificada" in terms
    assert "BOPA" in terms

    warnings = glossary.detect_foreign_confusions(
        "L'Ajuntament ha publicat al BOE una pujada de l'IVA i la LAU."
    )
    assert len(warnings) >= 4
    joined = " ".join(warnings)
    assert "Comú" in joined
    assert "BOPA" in joined
    assert "IGI" in joined


def test_glossary_query_expansion_and_boost() -> None:
    glossary = get_glossary()
    expanded = glossary.expand_query("Competències del Comú en urbanisme")
    assert "parròquia" in expanded or "administració comunal" in expanded

    boost = glossary.compute_glossary_boost(
        query="El tipus general de l'IGI",
        document_text="Llei de l'Impost General Indirecte (IGI) al 4,5%",
        collection_key="bopa_lleis",
    )
    assert boost > 0.0


def test_strict_metadata_validation_rejects_incomplete_bopa_doc() -> None:
    with pytest.raises(ValidationError):
        validate_metadata_for_collection(
            CollectionKey.BOPA_LLEIS,
            {"titol": "Només títol sense BOPA ni data"},
        )

    valid = validate_metadata_for_collection(
        CollectionKey.BOPA_LLEIS,
        {
            "titol": "Llei de prova",
            "data_publicacio": "2025-05-01",
            "rang_normatiu": "Llei",
            "article": "Art. 1",
            "num_bopa": "BOPA núm. 50/2025",
            "url_oficial": "https://www.bopa.ad/prova",
        },
    )
    assert valid["rang_normatiu"] == "Llei"
    assert valid["estat_vigencia"] == "vigent"
