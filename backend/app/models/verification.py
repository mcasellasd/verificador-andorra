from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models.corpus import CollectionKey


class ClaimType(str, Enum):
    """Classificació temàtica de la Capa B segons la font primària andorrana."""

    DADA_QUANTITATIVA = "DADA_QUANTITATIVA"
    NORMATIVA_PROCEDIMENTAL = "NORMATIVA_PROCEDIMENTAL"
    HEMEROTECA_PARLAMENTARIA = "HEMEROTECA_PARLAMENTARIA"
    NO_VERIFICABLE_OPINIO = "NO_VERIFICABLE_OPINIO"


class VerdictLabel(str, Enum):
    """Veredictes estructurats de l'Agent 3 (Àrbitre)."""

    CERT = "CERT"
    CERT_FORA_DE_CONTEXT = "CERT_FORA_DE_CONTEXT"
    IMPRECIS = "IMPRECIS"
    FALS = "FALS"
    NO_VERIFICABLE = "NO_VERIFICABLE"


class ExtractedClaim(BaseModel):
    claim_id: str = Field(..., description="Identificador curt de l'afirmació (ex. 'AF-01').")
    statement: str = Field(..., description="Afirmació atòmica i verificable extreta del discurs.")
    speaker: str | None = Field(default=None, description="Orador o actor polític/institucional.")
    claim_type: ClaimType
    target_collections: list[CollectionKey] = Field(
        default_factory=list,
        description="Col·leccions Qdrant oficials prioritàries per contrastar aquesta afirmació.",
    )
    search_queries: list[str] = Field(
        default_factory=list,
        description="Consultes precises adaptades al glossari institucional andorrà.",
    )
    detected_glossary_terms: list[str] = Field(
        default_factory=list,
        description="Termes jurídics/institucionals andorrans identificats.",
    )
    is_verifiable: bool = Field(
        default=True,
        description="Indica si és una afirmació factual contrastable o purament valorativa.",
    )
    rationale_extraction: str = Field(
        default="",
        description="Per què s'ha classificat en aquesta categoria i quina font oficial requereix.",
    )


class EvidenceFragment(BaseModel):
    """Fragment recuperat estrictament del corpus oficial indexat a Qdrant."""

    evidence_id: str = Field(..., description="Referència interna (ex. 'EV-1').")
    collection: CollectionKey
    collection_name: str
    title: str
    date: str = ""
    reference_code: str = Field(
        default="",
        description="Article del BOPA, número de sentència, taula estadística o sessió parlamentària.",
    )
    exact_quote: str = Field(..., description="Text literal del document oficial.")
    table_markdown: str | None = Field(
        default=None,
        description="Taula estructurada en Markdown si prové d'estadistica_gov.",
    )
    source_url: str = ""
    relevance_score: float = Field(ge=0.0, le=1.0)
    glossary_boost: float = Field(default=0.0, ge=0.0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class DefenseAnalysis(BaseModel):
    """Agent 1 (Contextualitzador / Defensa)."""

    plausible_interpretation: str = Field(
        ...,
        description="Escenari o lectura sota la qual la declaració podria ser parcialment o totalment certa.",
    )
    supporting_evidence_ids: list[str] = Field(
        default_factory=list,
        description="IDs dels fragments oficials (`EV-*`) que donen suport o context favorable.",
    )
    nuances_and_context: list[str] = Field(
        default_factory=list,
        description="Matisos temporals, definicions alternatives o tràmits previs que expliquen l'afirmació.",
    )
    confidence: float = Field(ge=0.0, le=1.0)


class AuditAnalysis(BaseModel):
    """Agent 2 (Auditor / Fiscalia)."""

    factual_discrepancies: list[str] = Field(
        default_factory=list,
        description="Inexactituds, omissions, disposicions derogatòries o dades oficials que contradiuen o matisen la frase.",
    )
    contradicting_evidence_ids: list[str] = Field(
        default_factory=list,
        description="IDs dels fragments oficials (`EV-*`) que desmenteixen o acoten l'afirmació.",
    )
    legal_or_statistical_check: str = Field(
        ...,
        description="Contrast rigorós amb l'article vigent del BOPA, sèrie completa d'Estadística o votació al Consell General.",
    )
    terminology_warnings: list[str] = Field(
        default_factory=list,
        description="Alertes si la frase confon figures del dret andorrà amb l'espanyol/català o barreja períodes.",
    )
    confidence: float = Field(ge=0.0, le=1.0)


class CitationLink(BaseModel):
    evidence_id: str
    label: str = Field(..., description="Etiqueta visible (ex. 'BOPA núm. 142/2024 — Art. 5').")
    collection: CollectionKey
    source_url: str
    literal_excerpt: str = Field(..., description="Extracte literal clau per a verificació immediata.")


class ArbiterVerdict(BaseModel):
    """Agent 3 (Àrbitre): veredicte neutral i 100% traçable."""

    verdict: VerdictLabel
    verdict_label_ca: str = Field(
        ...,
        description="Etiqueta en català: Cert, Cert però fora de context, Imprecís, Fals o No verificable.",
    )
    confidence: float = Field(ge=0.0, le=1.0)
    justification: str = Field(
        ...,
        description="Argumentació neutral, estrictament ancorada als fragments oficials recuperats.",
    )
    key_official_quote: str = Field(
        ...,
        description="Fragment literal més decisiu del BOPA, Estadística, Consell General o TC/TSJ.",
    )
    citations: list[CitationLink] = Field(default_factory=list)


class PlainLanguageSummary(BaseModel):
    """Capa D (Dret Planer): traducció ciutadana en 3 línies sense tecnicismes."""

    headline: str = Field(..., description="Titular clar d'una línia sobre què diu la font oficial.")
    three_line_summary: list[str] = Field(
        ...,
        min_length=1,
        max_length=4,
        description="Tres frases clares, neutres i comprensibles sense argot jurídic.",
    )
    what_citizens_should_know: str = Field(
        ...,
        description="Impacte pràctic o dada clau per al ciutadà d'Andorra.",
    )


class OfficialContextBrief(BaseModel):
    """Fitxa de Context Oficial quan l'entrada és una pregunta o un debat polític sense veredicte binari."""

    topic_title: str = Field(
        ...,
        description="Títol curt i neutre del tema institucional/públic analitzat.",
    )
    why_context_mode: str = Field(
        ...,
        description="Explicació breu de per què s'ofereix Context Oficial (opinió, promesa futura o consulta oberta).",
    )
    legal_framework: list[str] = Field(
        default_factory=list,
        description="Punts clau del marc legal vigent (BOPA / jurisprudència TC-TSJ) ancorats als fragments recuperats.",
    )
    official_data: list[str] = Field(
        default_factory=list,
        description="Dades o xifres oficials (Estadística, Pressupostos, CASS) ancorades als fragments recuperats.",
    )
    parliamentary_record: list[str] = Field(
        default_factory=list,
        description="Antecedents, debats o votacions recents al Consell General ancorats als fragments recuperats.",
    )
    key_questions_to_watch: list[str] = Field(
        default_factory=list,
        description="Claus pràctiques per a periodistes i ciutadans per seguir o contrastar el debat.",
    )
    citations: list[CitationLink] = Field(default_factory=list)


class ClaimVerificationResult(BaseModel):
    analysis_mode: Literal["fact_check", "official_context"] = Field(
        default="fact_check",
        description="'fact_check' (veredicte sobre afirmació factual) o 'official_context' (dossier oficial sobre tema/opinió/consulta).",
    )
    claim: ExtractedClaim
    evidence: list[EvidenceFragment] = Field(default_factory=list)
    defense: DefenseAnalysis
    audit: AuditAnalysis
    verdict: ArbiterVerdict
    plain_language: PlainLanguageSummary
    official_context: OfficialContextBrief | None = None


class StatementVerifyRequest(BaseModel):
    statement: str = Field(..., min_length=8, description="Declaració pública o titular a verificar.")
    speaker: str | None = Field(default=None, description="Qui fa la declaració (opcional).")
    context: str | None = Field(default=None, description="Context de la declaració (roda de premsa, ple, debat).")
    collections: list[CollectionKey] | None = Field(
        default=None,
        description="Limita la cerca a col·leccions concretes (opcional).",
    )
    top_k: int = Field(default=5, ge=1, le=12)


class SessionVerifyRequest(BaseModel):
    session_title: str = Field(
        default="Sessió del Consell General",
        description="Nom del debat, ple o roda de premsa.",
    )
    session_date: str | None = Field(default=None, description="Data de la sessió (YYYY-MM-DD).")
    transcript: str = Field(
        ...,
        min_length=20,
        description="Transcripció completa o fragment de debat parlamentari.",
    )
    max_claims: int = Field(default=5, ge=1, le=12)
    top_k: int = Field(default=5, ge=1, le=12)


class VerificationReport(BaseModel):
    report_id: str
    mode: str = Field(..., description="'single_statement', 'session_transcript' o 'article_news'")
    engine_mode: str = Field(..., description="'openai' o 'demo'")
    session_title: str | None = None
    session_date: str | None = None
    source_article_used: bool = False
    source_article_chars: int = 0
    source_article_note: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    total_claims: int
    verdict_counts: dict[str, int] = Field(default_factory=dict)
    results: list[ClaimVerificationResult] = Field(default_factory=list)
