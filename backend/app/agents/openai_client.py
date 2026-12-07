from __future__ import annotations

import logging
import re
from typing import TypeVar

from pydantic import BaseModel, Field

from app.agents.prompts import (
    ARBITER_SYSTEM_PROMPT,
    AUDIT_SYSTEM_PROMPT,
    DEFENSE_SYSTEM_PROMPT,
    DRET_PLANER_SYSTEM_PROMPT,
    EXTRACTOR_SYSTEM_PROMPT,
    OFFICIAL_CONTEXT_SYSTEM_PROMPT,
    VERDICT_LABELS_CA,
)
from app.config import Settings
from app.glossary.terminology import AndorraGlossary, normalize_text
from app.models.corpus import CollectionKey
from app.models.verification import (
    ArbiterVerdict,
    AuditAnalysis,
    CitationLink,
    ClaimType,
    DefenseAnalysis,
    EvidenceFragment,
    ExtractedClaim,
    OfficialContextBrief,
    PlainLanguageSummary,
    VerdictLabel,
)
from app.observability.phoenix_tracing import emit_phoenix_span, now_ns

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class _ExtractedClaimsEnvelope(BaseModel):
    claims: list[ExtractedClaim]


class _ArbiterRawOutput(BaseModel):
    verdict: VerdictLabel
    confidence: float = Field(ge=0.0, le=1.0)
    justification: str
    key_official_quote: str
    cited_evidence_ids: list[str] = Field(default_factory=list)


class _OfficialContextRawOutput(BaseModel):
    topic_title: str
    why_context_mode: str
    legal_framework: list[str] = Field(default_factory=list)
    official_data: list[str] = Field(default_factory=list)
    parliamentary_record: list[str] = Field(default_factory=list)
    key_questions_to_watch: list[str] = Field(default_factory=list)
    key_official_quote: str
    cited_evidence_ids: list[str] = Field(default_factory=list)


_YES_NO_FACTCHECK_QUESTION_RE = re.compile(
    r"^\s*(?:[¿¡]?\s*)?(?:es cert|és cert|es veritat|és veritat|es fals|és fals|es legal|és legal|"
    r"es obligatori|és obligatori|prohibeix la llei|permet la llei|va votar)\b",
    re.IGNORECASE,
)

_OPEN_CONTEXT_QUESTION_RE = re.compile(
    r"^\s*(?:[¿¡]?\s*)?(?:que diu|què diu|com han evolucionat|com funciona|quin es|quin és|"
    r"quina es|quina és|quins son|quins són|quines son|quines són|que implica|què implica|"
    r"que preveu|què preveu|on puc|quan entra|quants|quantes|explica|context oficial)\b",
    re.IGNORECASE,
)


def is_open_context_question(text: str) -> bool:
    """Detecta preguntes informatives obertes («Què diu la llei...», «Com han evolucionat...»)."""
    stripped = (text or "").strip()
    if not stripped:
        return False
    if _YES_NO_FACTCHECK_QUESTION_RE.search(stripped):
        return False
    return stripped.endswith("?") or bool(_OPEN_CONTEXT_QUESTION_RE.search(stripped))


def format_evidence_block(evidence: list[EvidenceFragment]) -> str:
    if not evidence:
        return "CAP FRAGMENT OFICIAL RECUPERAT AL CORPUS QDRANT."
    blocks: list[str] = []
    for ev in evidence:
        header = f"[{ev.evidence_id}] ({ev.collection.value} | {ev.reference_code or ev.title} | Data: {ev.date or 'N/D'} | Score: {ev.relevance_score:.2f})"
        parts = [header, f"Títol: {ev.title}", f"URL: {ev.source_url or 'N/D'}", f"Fragment literal: {ev.exact_quote}"]
        if ev.table_markdown:
            parts.append(f"Taula oficial (Markdown):\n{ev.table_markdown}")
        blocks.append("\n".join(parts))
    return "\n\n---\n\n".join(blocks)


def build_verified_citations(
    cited_ids: list[str],
    evidence: list[EvidenceFragment],
) -> list[CitationLink]:
    """Assegura traçabilitat del 100%: només permet citar fragments `EV-*` realment recuperats."""
    ev_by_id = {ev.evidence_id: ev for ev in evidence}
    selected_ids = [eid for eid in dict.fromkeys(cited_ids) if eid in ev_by_id]
    if not selected_ids and evidence:
        selected_ids = [ev.evidence_id for ev in evidence[:2]]

    citations: list[CitationLink] = []
    for eid in selected_ids:
        ev = ev_by_id[eid]
        label = f"{ev.reference_code} — {ev.title}" if ev.reference_code else ev.title
        excerpt = ev.exact_quote if len(ev.exact_quote) <= 280 else f"{ev.exact_quote[:277]}..."
        citations.append(
            CitationLink(
                evidence_id=ev.evidence_id,
                label=label[:140],
                collection=ev.collection,
                source_url=ev.source_url,
                literal_excerpt=excerpt,
            )
        )
    return citations


class OpenAIReasoningEngine:
    """Motor real amb OpenAI GPT (Structured Outputs Pydantic)."""

    def __init__(self, settings: Settings, glossary: AndorraGlossary) -> None:
        from openai import AsyncOpenAI

        self.settings = settings
        self.glossary = glossary
        self.client = AsyncOpenAI(api_key=settings.openai_api_key)

    async def _parse_structured(
        self,
        model: str,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
    ) -> T:
        start_ns = now_ns()
        err_msg: str | None = None
        output_json: str | None = None
        token_attrs: dict[str, int] = {}
        try:
            completion = await self.client.beta.chat.completions.parse(
                model=model,
                temperature=0.1,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                response_format=response_model,
            )
            usage = getattr(completion, "usage", None)
            if usage is not None:
                if getattr(usage, "prompt_tokens", None) is not None:
                    token_attrs["llm.token_count.prompt"] = int(usage.prompt_tokens)
                if getattr(usage, "completion_tokens", None) is not None:
                    token_attrs["llm.token_count.completion"] = int(usage.completion_tokens)
                if getattr(usage, "total_tokens", None) is not None:
                    token_attrs["llm.token_count.total"] = int(usage.total_tokens)
            parsed = completion.choices[0].message.parsed
            if parsed is None:
                raise RuntimeError(
                    f"OpenAI no ha retornat una sortida estructurada vàlida per a {response_model.__name__}"
                )
            output_json = parsed.model_dump_json()
            return parsed
        except Exception as exc:
            err_msg = str(exc)
            raise
        finally:
            emit_phoenix_span(
                name=f"openai.{response_model.__name__}",
                span_kind="LLM",
                start_time_ns=start_ns,
                end_time_ns=now_ns(),
                attributes={
                    "llm.provider": "openai",
                    "llm.model_name": model,
                    "app.response_schema": response_model.__name__,
                    **token_attrs,
                },
                input_value=user_prompt,
                output_value=output_json,
                error=err_msg,
                settings=self.settings,
            )

    async def extract_claims(
        self,
        text: str,
        speaker: str | None = None,
        max_claims: int = 5,
        forced_collections: list[CollectionKey] | None = None,
    ) -> list[ExtractedClaim]:
        glossary_ctx = self.glossary.format_prompt_context(text)
        user_prompt = (
            f"ORADOR (si consta): {speaker or 'No especificat'}\n"
            f"MÀXIM D'AFIRMACIONS A EXTREURE: {max_claims}\n"
            f"{glossary_ctx}\n\n"
            f"TEXT A ANALITZAR:\n{text}"
        )
        envelope = await self._parse_structured(
            model=self.settings.openai_model_extractor,
            system_prompt=EXTRACTOR_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            response_model=_ExtractedClaimsEnvelope,
        )
        claims = envelope.claims[:max_claims]
        for idx, claim in enumerate(claims, start=1):
            claim.claim_id = f"AF-{idx:02d}"
            if speaker and not claim.speaker:
                claim.speaker = speaker
            if forced_collections:
                claim.target_collections = forced_collections
            elif not claim.target_collections:
                claim.target_collections = _default_collections_for_type(claim.claim_type)
            detected = [e.term for e in self.glossary.detect_terms(claim.statement)]
            claim.detected_glossary_terms = list(dict.fromkeys([*claim.detected_glossary_terms, *detected]))
            if not claim.search_queries:
                claim.search_queries = [claim.statement]
        return claims

    async def run_defense(
        self,
        claim: ExtractedClaim,
        evidence: list[EvidenceFragment],
        context: str | None = None,
    ) -> DefenseAnalysis:
        glossary_ctx = self.glossary.format_prompt_context(claim.statement)
        user_prompt = (
            f"AFIRMACIÓ A CONTEXTUALITZAR: \"{claim.statement}\"\n"
            f"ORADOR: {claim.speaker or 'No especificat'} | TIPUS: {claim.claim_type.value}\n"
            f"CONTEXT ADICIONAL: {context or 'Cap'}\n"
            f"{glossary_ctx}\n\n"
            f"FRAGMENTS OFICIALS RECUPERATS:\n{format_evidence_block(evidence)}"
        )
        return await self._parse_structured(
            model=self.settings.openai_model_agent,
            system_prompt=DEFENSE_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            response_model=DefenseAnalysis,
        )

    async def run_audit(
        self,
        claim: ExtractedClaim,
        evidence: list[EvidenceFragment],
        context: str | None = None,
    ) -> AuditAnalysis:
        glossary_ctx = self.glossary.format_prompt_context(claim.statement)
        user_prompt = (
            f"AFIRMACIÓ A AUDITAR: \"{claim.statement}\"\n"
            f"ORADOR: {claim.speaker or 'No especificat'} | TIPUS: {claim.claim_type.value}\n"
            f"CONTEXT ADICIONAL: {context or 'Cap'}\n"
            f"{glossary_ctx}\n\n"
            f"FRAGMENTS OFICIALS RECUPERATS:\n{format_evidence_block(evidence)}"
        )
        audit = await self._parse_structured(
            model=self.settings.openai_model_agent,
            system_prompt=AUDIT_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            response_model=AuditAnalysis,
        )
        foreign_warnings = self.glossary.detect_foreign_confusions(claim.statement)
        audit.terminology_warnings = list(dict.fromkeys([*audit.terminology_warnings, *foreign_warnings]))
        return audit

    async def run_arbiter(
        self,
        claim: ExtractedClaim,
        evidence: list[EvidenceFragment],
        defense: DefenseAnalysis,
        audit: AuditAnalysis,
    ) -> ArbiterVerdict:
        user_prompt = (
            f"AFIRMACIÓ ANALITZADA: \"{claim.statement}\"\n"
            f"ORADOR: {claim.speaker or 'No especificat'} | TIPUS: {claim.claim_type.value}\n\n"
            f"INFORME AGENT 1 (CONTEXTUALITZADOR / DEFENSA):\n{defense.model_dump_json(indent=2)}\n\n"
            f"INFORME AGENT 2 (AUDITOR / FISCALIA):\n{audit.model_dump_json(indent=2)}\n\n"
            f"FRAGMENTS OFICIALS RECUPERATS:\n{format_evidence_block(evidence)}"
        )
        raw = await self._parse_structured(
            model=self.settings.openai_model_arbiter,
            system_prompt=ARBITER_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            response_model=_ArbiterRawOutput,
        )
        citations = build_verified_citations(raw.cited_evidence_ids, evidence)
        return ArbiterVerdict(
            verdict=raw.verdict,
            verdict_label_ca=VERDICT_LABELS_CA[raw.verdict.value],
            confidence=raw.confidence,
            justification=raw.justification,
            key_official_quote=raw.key_official_quote,
            citations=citations,
        )

    async def run_plain_language(
        self,
        claim: ExtractedClaim,
        verdict: ArbiterVerdict,
        evidence: list[EvidenceFragment],
    ) -> PlainLanguageSummary:
        user_prompt = (
            f"DECLARACIÓ ORIGINAL: \"{claim.statement}\"\n"
            f"VEREDICTE OFICIAL: {verdict.verdict_label_ca} ({verdict.verdict.value})\n"
            f"JUSTIFICACIÓ DE L'ÀRBITRE: {verdict.justification}\n"
            f"CITA OFICIAL CLAU: {verdict.key_official_quote}\n\n"
            f"FRAGMENTS OFICIALS:\n{format_evidence_block(evidence[:3])}"
        )
        return await self._parse_structured(
            model=self.settings.openai_model_extractor,
            system_prompt=DRET_PLANER_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            response_model=PlainLanguageSummary,
        )

    async def run_official_context(
        self,
        claim: ExtractedClaim,
        evidence: list[EvidenceFragment],
        context: str | None = None,
    ) -> tuple[OfficialContextBrief, str]:
        glossary_ctx = self.glossary.format_prompt_context(claim.statement)
        user_prompt = (
            f"TEMA / DECLARACIÓ / CONSULTA: \"{claim.statement}\"\n"
            f"ORADOR O FONT: {claim.speaker or 'No especificat'}\n"
            f"CONTEXT ADICIONAL: {context or 'Cap'}\n"
            f"{glossary_ctx}\n\n"
            f"FRAGMENTS OFICIALS RECUPERATS DE QDRANT:\n{format_evidence_block(evidence)}"
        )
        raw = await self._parse_structured(
            model=self.settings.openai_model_agent,
            system_prompt=OFFICIAL_CONTEXT_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            response_model=_OfficialContextRawOutput,
        )
        citations = build_verified_citations(raw.cited_evidence_ids, evidence)
        brief = OfficialContextBrief(
            topic_title=raw.topic_title[:120],
            why_context_mode=raw.why_context_mode,
            legal_framework=raw.legal_framework[:3],
            official_data=raw.official_data[:3],
            parliamentary_record=raw.parliamentary_record[:3],
            key_questions_to_watch=raw.key_questions_to_watch[:2],
            citations=citations,
        )
        quote = raw.key_official_quote or (evidence[0].exact_quote[:300] if evidence else "")
        return brief, quote


class DemoReasoningEngine:
    """Motor determinista local (mode demo) ancorat realment als fragments recuperats de Qdrant.

    Permet provar l'arquitectura de 4 capes i la UI abans de configurar `OPENAI_API_KEY`.
    """

    def __init__(self, glossary: AndorraGlossary) -> None:
        self.glossary = glossary

    async def extract_claims(
        self,
        text: str,
        speaker: str | None = None,
        max_claims: int = 5,
        forced_collections: list[CollectionKey] | None = None,
    ) -> list[ExtractedClaim]:
        # Separa intervencions de transcripció (línies amb "Nom: frase") o frases individuals
        raw_segments = [s.strip() for s in re.split(r"(?:\n+|(?<=[.!?])\s+)", text) if len(s.strip()) >= 15]
        if not raw_segments:
            raw_segments = [text.strip()]

        claims: list[ExtractedClaim] = []
        for idx, segment in enumerate(raw_segments[:max_claims], start=1):
            seg_speaker = speaker
            stmt = segment
            speaker_match = re.match(r"^([A-ZÀ-Ü][^:\n]{2,45}):\s+(.+)$", segment)
            if speaker_match:
                seg_speaker = speaker_match.group(1).strip()
                stmt = speaker_match.group(2).strip()

            claim_type = _classify_claim_heuristic(stmt)
            cols = forced_collections or _default_collections_for_type(claim_type)
            detected = [e.term for e in self.glossary.detect_terms(stmt)]

            claims.append(
                ExtractedClaim(
                    claim_id=f"AF-{idx:02d}",
                    statement=stmt,
                    speaker=seg_speaker,
                    claim_type=claim_type,
                    target_collections=cols,
                    search_queries=[stmt, self.glossary.expand_query(stmt)],
                    detected_glossary_terms=detected,
                    is_verifiable=claim_type != ClaimType.NO_VERIFICABLE_OPINIO,
                    rationale_extraction=(
                        f"Classificada com a {claim_type.value} segons els indicadors lèxics i "
                        f"el glossari institucional andorrà ({', '.join(detected) or 'general'})."
                    ),
                )
            )
        return claims

    async def run_defense(
        self,
        claim: ExtractedClaim,
        evidence: list[EvidenceFragment],
        context: str | None = None,
    ) -> DefenseAnalysis:
        if not evidence:
            return DefenseAnalysis(
                plausible_interpretation=(
                    "No s'ha localitzat cap fragment oficial al corpus que avali aquesta declaració "
                    "ni un escenari alternatiu contrastable."
                ),
                supporting_evidence_ids=[],
                nuances_and_context=["Cal indexar la font oficial corresponent abans de validar el context."],
                confidence=0.25,
            )

        top = evidence[0]
        norm = normalize_text(claim.statement)
        nuances: list[str] = [
            f"La font oficial més propera ({top.reference_code or top.title}) tracta directament la matèria citada."
        ]
        if "lloguer" in norm or "arrendament" in norm:
            nuances.append(
                "Cal distingir entre la mitjana global de contractes vigents (1.045 EUR/mes), "
                "els contractes prorrogats (865 EUR/mes) i els nous contractes al mercat lliure (1.380 EUR/mes)."
            )
        if "comu" in norm or "competenc" in norm:
            nuances.append(
                "L'autonomia comunal (POUP i ordinacions) coexisteix amb la competència legislativa general del Consell General."
            )
        if "votat" in norm or "sempre" in norm or "en contra" in norm:
            nuances.append(
                "En tràmit parlamentari un grup pot votar a favor d'un article separat o esmena parcial i abstenir-se o votar en contra del text final."
            )

        return DefenseAnalysis(
            plausible_interpretation=(
                f"Sota una lectura parcial o referida a un subconjunt específic de `{top.title}`, "
                f"l'orador pot estar al·ludint a elements reals recollits a {top.evidence_id} ({top.reference_code or top.collection.value})."
            ),
            supporting_evidence_ids=[ev.evidence_id for ev in evidence[:2]],
            nuances_and_context=nuances,
            confidence=round(min(0.82, max(0.35, top.relevance_score)), 2),
        )

    async def run_audit(
        self,
        claim: ExtractedClaim,
        evidence: list[EvidenceFragment],
        context: str | None = None,
    ) -> AuditAnalysis:
        foreign_warnings = self.glossary.detect_foreign_confusions(claim.statement)
        if not evidence:
            return AuditAnalysis(
                factual_discrepancies=["No existeix evidència oficial recuperada al corpus Qdrant que sustenti l'afirmació."],
                contradicting_evidence_ids=[],
                legal_or_statistical_check="Sense cobertura documental suficient a les col·leccions oficials consultades.",
                terminology_warnings=foreign_warnings,
                confidence=0.30,
            )

        top = evidence[0]
        norm = normalize_text(claim.statement)
        discrepancies: list[str] = []

        # Comprovacions específiques ancorades als fragments oficials recuperats
        if "comu" in norm and ("igi" in norm or "lloguer" in norm or "contractes civils" in norm or "cap competencia" in norm):
            discrepancies.append(
                "La Llei qualificada de delimitació de competències dels Comuns (Art. 3) delimita amb precisió "
                "les competències parroquials (POUP, llicències, ordinacions tributàries) i n'exclou el règim civil de lloguers i impostos estatals."
            )
        if "igi" in norm and not ("4,5" in claim.statement or "4.5" in claim.statement):
            discrepancies.append(
                "L'article 59 de la Llei 11/2012 fixa el tipus general de l'IGI en el 4,5% (amb tipus del 0%, 1%, 2,5% i 9,5% segons el bé o servei)."
            )
        if "lloguer" in norm and any(tok in norm for tok in ["doblat", "100%", "congelat", "prohibeix recuperar", "mai"]):
            discrepancies.append(
                "Les dades oficials d'Estadística (2020-2025) mostren un increment acumulat del +40,3% en la renda mitjana global (de 745 a 1.045 EUR/mes), i l'Art. 4 preveu excepcions per ús propi del propietari o familiars fins a segon grau."
            )
        if "immigracio" in norm and any(tok in norm for tok in ["disparat", "duplicat", "renovacions compten"]):
            discrepancies.append(
                "Les noves autoritzacions de quota general han baixat de 1.320 (2022) a 860 (2025), i l'Art. 24 exclou renovacions i reagrupament familiar del còmput de quotes."
            )
        if any(tok in norm for tok in ["sempre hem votat en contra", "va votar en contra de la prorroga", "tots els grups van votar a favor"]):
            discrepancies.append(
                "El registre oficial de votacions del Consell General mostra matisos entre votacions d'articles separats, esmenes parcials i la votació final en conjunt."
            )
        if any(tok in norm for tok in ["deficit", "fallida", "bancarrota"]) and "pressupost" in norm:
            discrepancies.append(
                "La liquidació pressupostària del Govern d'Andorra recull superàvit operatiu tant el 2023 (+24,5 M€) com el 2024 (+24,4 M€) i previsió positiva el 2025 (+7,3 M€)."
            )
        if foreign_warnings:
            discrepancies.append(
                "La declaració utilitza terminologia aliena a l'ordenament institucional d'Andorra."
            )

        check_summary = (
            f"Contrastat amb {top.evidence_id} ({top.reference_code or top.title}, data {top.date or 'N/D'}). "
            f"Text oficial de referència: «{top.exact_quote[:220]}...»"
        )
        return AuditAnalysis(
            factual_discrepancies=discrepancies,
            contradicting_evidence_ids=[ev.evidence_id for ev in evidence[:2]] if discrepancies else [],
            legal_or_statistical_check=check_summary,
            terminology_warnings=foreign_warnings,
            confidence=round(min(0.90, max(0.45, top.relevance_score + 0.08)), 2),
        )

    async def run_arbiter(
        self,
        claim: ExtractedClaim,
        evidence: list[EvidenceFragment],
        defense: DefenseAnalysis,
        audit: AuditAnalysis,
    ) -> ArbiterVerdict:
        if not evidence or evidence[0].relevance_score < 0.22:
            verdict = VerdictLabel.NO_VERIFICABLE
            justification = (
                "Les col·leccions oficials consultades a Qdrant no contenen cap fragment prou específic "
                "per confirmar ni refutar aquesta afirmació amb garanties de traçabilitat."
            )
            key_quote = "Sense fragment oficial aplicable al corpus actual."
            confidence = 0.40
        else:
            top = evidence[0]
            key_quote = top.exact_quote[:320] + ("..." if len(top.exact_quote) > 320 else "")
            norm = normalize_text(claim.statement)

            strong_false_triggers = [
                "doblat" in norm and "lloguer" in norm,
                "100%" in norm and "lloguer" in norm,
                "prohibeix recuperar" in norm,
                "deficit" in norm and "pressupost" in norm,
                "cap competencia" in norm and "comu" in norm,
                ("igi" in norm and ("21%" in norm or "10%" in norm)),
                "renovacions compten" in norm and "immigracio" in norm,
            ]
            context_triggers = [
                "sempre" in norm,
                "va votar en contra" in norm,
                "nous contractes" in norm,
                "1.380" in norm or "1380" in norm,
                "44.200" in norm or "44200" in norm,
                "no pot" in norm and "comu" in norm,
            ]

            if any(strong_false_triggers):
                verdict = VerdictLabel.FALS
                confidence = 0.88
                justification = (
                    f"L'afirmació contradiu directament la documentació oficial recuperada ({top.evidence_id}: "
                    f"{top.reference_code or top.title}). {' '.join(audit.factual_discrepancies)}"
                )
            elif any(context_triggers) or (audit.factual_discrepancies and defense.supporting_evidence_ids):
                verdict = VerdictLabel.CERT_FORA_DE_CONTEXT if any(context_triggers) else VerdictLabel.IMPRECIS
                confidence = 0.80
                justification = (
                    f"Tot i partir d'una realitat o xifra vinculada a `{top.title}`, l'afirmació omet matisos "
                    f"essencials recollits a {top.evidence_id}: {' '.join(audit.factual_discrepancies) or defense.nuances_and_context[0]}"
                )
            elif audit.terminology_warnings:
                verdict = VerdictLabel.IMPRECIS
                confidence = 0.76
                justification = (
                    f"El fons s'aproxima al que recull {top.evidence_id} ({top.reference_code or top.title}), "
                    f"però utilitza terminologia impropia del marc institucional andorrà: {' '.join(audit.terminology_warnings)}"
                )
            else:
                verdict = VerdictLabel.CERT
                confidence = 0.84
                justification = (
                    f"La declaració és coherent amb la documentació oficial recuperada a {top.evidence_id} "
                    f"({top.reference_code or top.title}), sense discrepàncies rellevants detectades per l'auditoria."
                )

        citations = build_verified_citations(
            [*audit.contradicting_evidence_ids, *defense.supporting_evidence_ids],
            evidence,
        )
        return ArbiterVerdict(
            verdict=verdict,
            verdict_label_ca=VERDICT_LABELS_CA[verdict.value],
            confidence=confidence,
            justification=justification,
            key_official_quote=key_quote,
            citations=citations,
        )

    async def run_plain_language(
        self,
        claim: ExtractedClaim,
        verdict: ArbiterVerdict,
        evidence: list[EvidenceFragment],
    ) -> PlainLanguageSummary:
        if not evidence:
            return PlainLanguageSummary(
                headline="No hi ha prou documentació oficial indexada per comprovar aquesta frase.",
                three_line_summary=[
                    "Hem cercat l'afirmació al BOPA, al Consell General, a Estadística i a la jurisprudència del TC/TSJ.",
                    "Actualment el corpus no conté cap article o sèrie oficial que confirmi ni desmenteixi exactament aquesta dada.",
                    "Per mantenir la neutralitat, el verificador no especula ni respon sense una font primària andorrana.",
                ],
                what_citizens_should_know="Abans de donar per bona una xifra o afirmació legal, cal comprovar si existeix publicació oficial al BOPA o a estadistica.ad.",
            )

        top = evidence[0]
        ref = top.reference_code or top.title
        summary_lines = [
            f"La font oficial aplicable ({ref}) estableix literalment el marc vigent sobre aquesta qüestió.",
            verdict.justification.split(". ")[0].rstrip(".") + ".",
            f"Pots comprovar la literalitat exacta directament a l'enllaç oficial de `{top.collection.value}` adjunt en aquesta fitxa.",
        ]
        return PlainLanguageSummary(
            headline=f"{verdict.verdict_label_ca}: què diu realment {ref}",
            three_line_summary=summary_lines,
            what_citizens_should_know=(
                f"En l'ordenament i les estadístiques oficials d'Andorra, la referència determinant és `{top.title}` "
                f"(actualitzada el {top.date or 'darrer registre oficial'})."
            ),
        )

    async def run_official_context(
        self,
        claim: ExtractedClaim,
        evidence: list[EvidenceFragment],
        context: str | None = None,
    ) -> tuple[OfficialContextBrief, str]:
        legal: list[str] = []
        data_pts: list[str] = []
        parl: list[str] = []
        for ev in evidence:
            ref = ev.reference_code or ev.title
            snippet = ev.exact_quote[:210].rstrip(".")
            line = f"[{ev.evidence_id}] {ref}: {snippet}."
            if ev.collection in (CollectionKey.BOPA_LLEIS, CollectionKey.JUSTICIA_TC_TSJ) and len(legal) < 3:
                legal.append(line)
            elif ev.collection == CollectionKey.ESTADISTICA_GOV and len(data_pts) < 3:
                data_pts.append(line)
            elif ev.collection == CollectionKey.CONSELL_GENERAL and len(parl) < 3:
                parl.append(line)

        is_q = is_open_context_question(claim.statement)
        why = (
            "Consulta informativa sobre el marc institucional d'Andorra: resumim què diuen directament les fonts oficials."
            if is_q
            else "És una declaració de debat polític o valoració sense una dada binària refutable; oferim el context oficial del tema."
        )
        top_title = (
            evidence[0].title[:95]
            if evidence
            else claim.statement[:95].rstrip("?. ")
        )
        citations = build_verified_citations([ev.evidence_id for ev in evidence[:4]], evidence)
        brief = OfficialContextBrief(
            topic_title=f"Context oficial · {top_title}" if evidence else claim.statement[:95],
            why_context_mode=why,
            legal_framework=legal,
            official_data=data_pts,
            parliamentary_record=parl,
            key_questions_to_watch=[
                "Comprovar sempre la versió consolidada al BOPA i la sèrie completa d'Estadística abans de comparar xifres.",
            ],
            citations=citations,
        )
        key_quote = (
            evidence[0].exact_quote[:300]
            if evidence
            else "No s'han localitzat fragments oficials específics al corpus per a aquest tema."
        )
        return brief, key_quote


def _classify_claim_heuristic(statement: str) -> ClaimType:
    if is_open_context_question(statement):
        return ClaimType.NO_VERIFICABLE_OPINIO
    norm = normalize_text(statement)
    if any(
        kw in norm
        for kw in [
            "votat",
            "vots",
            "esmena",
            "esmenes",
            "consell general",
            "grup parlamentari",
            "ple",
            "abstencio",
            "majoria",
            "oposicio",
        ]
    ):
        return ClaimType.HEMEROTECA_PARLAMENTARIA
    if any(
        kw in norm
        for kw in [
            "%",
            "eur",
            "euros",
            "milions",
            "preu",
            "ipc",
            "salari",
            "superavit",
            "deficit",
            "pressupost",
            "poblacio",
            "habitants",
            "autoritzacions",
            "doblat",
            "pujat",
            "baixat",
        ]
    ) or bool(re.search(r"\b\d+[.,]?\d*\b", norm)):
        return ClaimType.DADA_QUANTITATIVA
    if any(
        kw in norm
        for kw in [
            "llei",
            "bopa",
            "article",
            "comu",
            "comuns",
            "competencia",
            "competencies",
            "constitucio",
            "constitucional",
            "tribunal",
            "decret",
            "ordinacio",
            "prohibeix",
            "impedeix",
            "igi",
            "prorroga",
            "quota",
            "immigracio",
        ]
    ):
        return ClaimType.NORMATIVA_PROCEDIMENTAL
    if any(
        kw in norm
        for kw in [
            "permetra",
            "oportunitats",
            "identitat",
            "reivindica",
            "defensa que",
            "aposta per",
            "compromis",
            "futur del pais",
            "cooperacio",
        ]
    ):
        return ClaimType.NO_VERIFICABLE_OPINIO
    return ClaimType.NORMATIVA_PROCEDIMENTAL


def _default_collections_for_type(claim_type: ClaimType) -> list[CollectionKey]:
    if claim_type == ClaimType.DADA_QUANTITATIVA:
        return [CollectionKey.ESTADISTICA_GOV, CollectionKey.BOPA_LLEIS]
    if claim_type == ClaimType.HEMEROTECA_PARLAMENTARIA:
        return [CollectionKey.CONSELL_GENERAL, CollectionKey.BOPA_LLEIS]
    if claim_type == ClaimType.NORMATIVA_PROCEDIMENTAL:
        return [CollectionKey.BOPA_LLEIS, CollectionKey.JUSTICIA_TC_TSJ]
    return list(CollectionKey)
