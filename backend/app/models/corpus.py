from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class CollectionKey(str, Enum):
    BOPA_LLEIS = "bopa_lleis"
    CONSELL_GENERAL = "consell_general"
    ESTADISTICA_GOV = "estadistica_gov"
    JUSTICIA_TC_TSJ = "justicia_tc_tsj"


class NormativeStatus(str, Enum):
    VIGENT = "vigent"
    MODIFICADA = "modificada"
    DEROGADA = "derogada"
    EN_TRAMIT = "en_tramit"


class BopaNormativeMetadata(BaseModel):
    """Metadades estrictes per a la col·lecció `bopa_lleis`."""

    titol: str = Field(..., description="Títol complet de la norma o disposició.")
    data_publicacio: date = Field(..., description="Data de publicació al BOPA (YYYY-MM-DD).")
    rang_normatiu: Literal[
        "Constitució",
        "Llei qualificada",
        "Llei",
        "Decret legislatiu",
        "Decret",
        "Reglament",
        "Ordinació comunal",
        "Edicte / Acord",
    ]
    article: str = Field(..., description="Article, disposició addicional o derogatòria (ex. 'Art. 14.2').")
    num_bopa: str = Field(..., description="Referència oficial del BOPA (ex. 'BOPA núm. 142/2024').")
    estat_vigencia: NormativeStatus = Field(default=NormativeStatus.VIGENT)
    organ_emissor: str = Field(default="Consell General", description="Consell General, Govern o Comú corresponent.")
    url_oficial: str = Field(..., description="Enllaç directe al BOPA o text consolidat oficial.")
    etiquetes: list[str] = Field(default_factory=list)


class ConsellGeneralMetadata(BaseModel):
    """Metadades estrictes per a la col·lecció `consell_general`."""

    titol_sessio: str = Field(..., description="Sessió o debat (ex. 'Debat d'Orientació Política 2025').")
    data_sessio: date = Field(..., description="Data de la sessió parlamentària.")
    legislatura: str = Field(..., description="Legislatura (ex. 'IX Legislatura (2023-2027)').")
    orador: str = Field(..., description="Nom del conseller/a general o membre del Govern.")
    grup_parlamentari: str = Field(..., description="Grup parlamentari o càrrec institucional.")
    expedient_id: str = Field(default="", description="Identificador d'expedient, projecte o proposició de llei.")
    resultat_votacio: str = Field(
        default="",
        description="Resum del sentit del vot si escau (ex. 'A favor: DA, CC | En contra: PS, Concòrdia').",
    )
    url_oficial: str = Field(..., description="Enllaç al Diari de Sessions o fitxa d'expedient del Consell General.")
    etiquetes: list[str] = Field(default_factory=list)


class EstadisticaMetadata(BaseModel):
    """Metadades estrictes per a la col·lecció `estadistica_gov`."""

    titol_taula: str = Field(..., description="Nom oficial de la taula o sèrie estadística.")
    data_publicacio: date = Field(..., description="Data de publicació o actualització oficial.")
    indicador: str = Field(..., description="Indicador principal (ex. 'Preu mitjà del lloguer', 'IPC anual', 'Autoritzacions immigració').")
    periode: str = Field(..., description="Període cobert (ex. '2020-2025', 'Q3 2025', 'Exercici 2024').")
    unitat: str = Field(..., description="Unitat de mesura (ex. 'EUR/mes', '% variació interanual', 'persones', 'M€').")
    organisme: Literal[
        "Departament d'Estadística",
        "Govern d'Andorra",
        "Govern d'Andorra (Pressupost)",
        "CASS",
        "AFA",
        "FEDA",
        "Comú",
        "APDA",
        "Consell Superior de la Justícia",
        "ANC-AD",
        "Andorra–UE",
    ] = "Departament d'Estadística"
    taula_markdown: str = Field(
        default="",
        description="Taula estructurada en Markdown (columnes alineades per any/període per evitar errors de parsing PDF).",
    )
    url_oficial: str = Field(..., description="Enllaç oficial a estadistica.ad o portal institucional.")
    etiquetes: list[str] = Field(default_factory=list)


class JusticiaMetadata(BaseModel):
    """Metadades estrictes per a la col·lecció `justicia_tc_tsj`."""

    titol_resolucio: str = Field(..., description="Títol o resum identificatiu de la sentència/acte.")
    data_resolucio: date = Field(..., description="Data de la resolució judicial.")
    tribunal: Literal["Tribunal Constitucional", "Tribunal Superior de Justícia"]
    num_resolucio: str = Field(..., description="Número d'expedient o sentència (ex. 'STC 2024-18-RE').")
    materia: str = Field(..., description="Matèria jurídica (ex. 'Competències comunals', 'Dret de propietat').")
    doctrina_clau: str = Field(..., description="Resum estricte de la doctrina establerta.")
    url_oficial: str = Field(..., description="Enllaç a tribunalconstitucional.ad o portal jurisprudència.")
    etiquetes: list[str] = Field(default_factory=list)


class OfficialDocumentInput(BaseModel):
    """Document llest per ser indexat a Qdrant en una de les 4 col·leccions oficials."""

    id: str | None = Field(default=None, description="Identificador determinista opcional.")
    collection: CollectionKey
    text: str = Field(..., min_length=20, description="Fragment literal oficial a indexar.")
    metadata: dict[str, Any] = Field(..., description="Metadades validades segons l'esquema de la col·lecció.")


class QdrantCollectionStatus(BaseModel):
    logical_key: CollectionKey
    collection_name: str
    display_name: str
    description: str
    exists: bool
    points_count: int
    vector_size: int | None = None
    sample_payload_keys: list[str] = Field(default_factory=list)
    mapped_fields: dict[str, str] = Field(default_factory=dict)
