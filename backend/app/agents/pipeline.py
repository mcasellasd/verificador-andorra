from __future__ import annotations

import asyncio
import uuid
from collections import Counter
from functools import lru_cache

from app.agents.openai_client import (
    DemoReasoningEngine,
    OpenAIReasoningEngine,
    is_open_context_question,
)
from app.config import Settings, get_settings
from app.corpus.qdrant_store import CorpusStore, get_corpus_store
from app.glossary.terminology import AndorraGlossary, get_glossary
from app.models.corpus import CollectionKey
from app.models.verification import (
    ArbiterVerdict,
    AuditAnalysis,
    ClaimType,
    ClaimVerificationResult,
    DefenseAnalysis,
    EvidenceFragment,
    ExtractedClaim,
    SessionVerifyRequest,
    StatementVerifyRequest,
    VerdictLabel,
    VerificationReport,
)


class FactCheckPipeline:
    """Orquestrador complet de les 4 capes del Verificador Institucional d'Andorra.

    Capa A: Recuperació estricta al corpus Qdrant oficial + reranking terminològic andorrà.
    Capa B: Extracció d'afirmacions atòmiques i classificació temàtica.
    Capa C: Contrast adversari en paral·lel (Defensa vs. Auditor) + Àrbitre traçable.
    Capa D: Traducció a llenguatge planer (Dret Planer).
    """

    def __init__(
        self,
        settings: Settings | None = None,
        store: CorpusStore | None = None,
        glossary: AndorraGlossary | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.glossary = glossary or get_glossary()
        self.store = store or get_corpus_store()

        if self.settings.is_demo_mode:
            self.engine_mode = "demo"
            self.engine: OpenAIReasoningEngine | DemoReasoningEngine = DemoReasoningEngine(
                glossary=self.glossary
            )
        else:
            self.engine_mode = "openai"
            self.engine = OpenAIReasoningEngine(
                settings=self.settings,
                glossary=self.glossary,
            )

    def _retrieve_evidence_for_claim(
        self,
        claim: ExtractedClaim,
        top_k: int,
        forced_collections: list[CollectionKey] | None = None,
        broad_context: bool = False,
    ) -> list[EvidenceFragment]:
        collections = (
            forced_collections
            or (list(CollectionKey) if broad_context else (claim.target_collections or list(CollectionKey)))
        )
        effective_k = max(top_k, 6) if broad_context else top_k
        primary_query = claim.search_queries[0] if claim.search_queries else claim.statement

        # Una sola cerca + reranking per afirmació (molt més ràpid i evita timeouts en producció)
        hits = self.store.search(query=primary_query, collections=collections, top_k=effective_k)

        # En mode context ampli o si hi ha pocs resultats útils, complementem amb les col·leccions restants
        if not forced_collections and len(collections) < len(CollectionKey) and (
            len(hits) < 2 or hits[0].relevance_score < 0.30
        ):
            missing_collections = [c for c in CollectionKey if c not in collections]
            if missing_collections:
                extra_hits = self.store.search(
                    query=claim.statement, collections=missing_collections, top_k=effective_k
                )
                merged: dict[str, EvidenceFragment] = {}
                for hit in [*hits, *extra_hits]:
                    key = f"{hit.collection.value}:{hit.title}:{hit.exact_quote[:80]}"
                    if key not in merged or hit.relevance_score > merged[key].relevance_score:
                        merged[key] = hit
                hits = sorted(merged.values(), key=lambda f: f.relevance_score, reverse=True)

        selected = hits[:effective_k]
        for idx, frag in enumerate(selected, start=1):
            frag.evidence_id = f"EV-{idx}"
        return selected

    async def _build_official_context_result(
        self,
        claim: ExtractedClaim,
        evidence: list[EvidenceFragment],
        context: str | None = None,
        existing_defense: DefenseAnalysis | None = None,
        existing_audit: AuditAnalysis | None = None,
    ) -> ClaimVerificationResult:
        brief, key_quote = await self.engine.run_official_context(
            claim=claim,
            evidence=evidence,
            context=context,
        )
        verdict = ArbiterVerdict(
            verdict=VerdictLabel.NO_VERIFICABLE,
            verdict_label_ca="Context oficial",
            confidence=round(min(0.92, max(0.55, evidence[0].relevance_score if evidence else 0.45)), 2),
            justification=brief.why_context_mode,
            key_official_quote=key_quote or "Sense fragment literal destacat.",
            citations=brief.citations,
        )
        plain_language = await self.engine.run_plain_language(
            claim=claim,
            verdict=verdict,
            evidence=evidence,
        )
        defense = existing_defense or DefenseAnalysis(
            plausible_interpretation=(
                "No s'ha aplicat un contrast binari Cert/Fals perquè es tracta d'una consulta oberta "
                "o una valoració política; s'han recopilat directament les fonts oficials relacionades."
            ),
            supporting_evidence_ids=[ev.evidence_id for ev in evidence[:3]],
            nuances_and_context=brief.key_questions_to_watch,
            confidence=verdict.confidence,
        )
        audit = existing_audit or AuditAnalysis(
            factual_discrepancies=[],
            contradicting_evidence_ids=[],
            legal_or_statistical_check=(
                f"Fitxa de Context Oficial basada en {len(evidence)} fragments recuperats de Qdrant."
            ),
            terminology_warnings=self.glossary.detect_foreign_confusions(claim.statement),
            confidence=verdict.confidence,
        )
        return ClaimVerificationResult(
            analysis_mode="official_context",
            claim=claim,
            evidence=evidence,
            defense=defense,
            audit=audit,
            verdict=verdict,
            plain_language=plain_language,
            official_context=brief,
        )

    async def _verify_single_claim(
        self,
        claim: ExtractedClaim,
        top_k: int,
        context: str | None = None,
        forced_collections: list[CollectionKey] | None = None,
    ) -> ClaimVerificationResult:
        context_first = (
            not claim.is_verifiable
            or claim.claim_type == ClaimType.NO_VERIFICABLE_OPINIO
            or is_open_context_question(claim.statement)
        )

        # Capa A: Recuperació oficial ancorada a Qdrant
        evidence = self._retrieve_evidence_for_claim(
            claim=claim,
            top_k=top_k,
            forced_collections=forced_collections,
            broad_context=context_first,
        )

        # Mode dual: si és opinió, promesa futura o pregunta oberta, generem directament Context Oficial
        if context_first and evidence:
            return await self._build_official_context_result(
                claim=claim,
                evidence=evidence,
                context=context,
            )

        # Capa C (1 i 2): Execució en paral·lel Defensa vs. Auditor
        defense, audit = await asyncio.gather(
            self.engine.run_defense(claim=claim, evidence=evidence, context=context),
            self.engine.run_audit(claim=claim, evidence=evidence, context=context),
        )

        # Capa C (3): Àrbitre imparcial amb citacions verificades
        verdict = await self.engine.run_arbiter(
            claim=claim,
            evidence=evidence,
            defense=defense,
            audit=audit,
        )

        # Xarxa de seguretat del Mode Dual: si l'Àrbitre conclou NO_VERIFICABLE però tenim
        # documentació oficial rellevant a Qdrant, enriquim la fitxa amb Context Oficial útil.
        if (
            verdict.verdict == VerdictLabel.NO_VERIFICABLE
            and evidence
            and evidence[0].relevance_score >= 0.25
        ):
            return await self._build_official_context_result(
                claim=claim,
                evidence=evidence,
                context=context,
                existing_defense=defense,
                existing_audit=audit,
            )

        # Capa D: Dret Planer (3 línies clares per al ciutadà)
        plain_language = await self.engine.run_plain_language(
            claim=claim,
            verdict=verdict,
            evidence=evidence,
        )

        return ClaimVerificationResult(
            analysis_mode="fact_check",
            claim=claim,
            evidence=evidence,
            defense=defense,
            audit=audit,
            verdict=verdict,
            plain_language=plain_language,
        )

    @staticmethod
    def _count_results(results: list[ClaimVerificationResult]) -> dict[str, int]:
        counts: Counter[str] = Counter()
        for r in results:
            if r.analysis_mode == "official_context":
                counts["CONTEXT_OFICIAL"] += 1
            else:
                counts[r.verdict.verdict.value] += 1
        return dict(counts)

    async def verify_statement(self, req: StatementVerifyRequest) -> VerificationReport:
        claims = await self.engine.extract_claims(
            text=req.statement,
            speaker=req.speaker,
            max_claims=1,
            forced_collections=req.collections,
        )
        # Preservem la declaració literal en mode declaració única
        if claims:
            claims[0].statement = req.statement.strip()

        results = [
            await self._verify_single_claim(
                claim=c,
                top_k=req.top_k,
                context=req.context,
                forced_collections=req.collections,
            )
            for c in claims
        ]
        return VerificationReport(
            report_id=f"rep-{uuid.uuid4().hex[:10]}",
            mode="single_statement",
            engine_mode=self.engine_mode,
            total_claims=len(results),
            verdict_counts=self._count_results(results),
            results=results,
        )

    async def verify_article_news(
        self,
        *,
        title: str,
        snippet: str,
        article_text: str | None,
        speaker: str | None,
        context: str | None,
        collections: list[CollectionKey] | None = None,
        top_k: int = 6,
        source_article_used: bool = False,
        source_article_chars: int = 0,
        source_article_note: str | None = None,
    ) -> VerificationReport:
        """Analitza una notícia sencera: prioritza afirmacions factuals concretes dins l'article
        i, si no n'hi ha, genera una Fitxa de Context Oficial sobre el tema."""
        if article_text and len(article_text.strip()) >= 180:
            full_prompt_text = (
                f"TITULAR: {title.strip()}\n"
                f"{f'RESUM: {snippet.strip()}' if snippet.strip() else ''}\n\n"
                f"COS DE L'ARTICLE:\n{article_text.strip()[:5500]}"
            )
            extracted = await self.engine.extract_claims(
                text=full_prompt_text,
                speaker=speaker,
                max_claims=3,
                forced_collections=collections,
            )
            verifiable = [
                c
                for c in extracted
                if c.is_verifiable and c.claim_type != ClaimType.NO_VERIFICABLE_OPINIO
            ]
            if verifiable:
                selected_claims = verifiable[:2]
            elif extracted:
                selected_claims = extracted[:1]
                selected_claims[0].is_verifiable = False
                selected_claims[0].claim_type = ClaimType.NO_VERIFICABLE_OPINIO
            else:
                selected_claims = []

            if selected_claims:
                results = list(
                    await asyncio.gather(
                        *[
                            self._verify_single_claim(
                                claim=c,
                                top_k=top_k,
                                context=context,
                                forced_collections=collections,
                            )
                            for c in selected_claims
                        ]
                    )
                )
                return VerificationReport(
                    report_id=f"art-{uuid.uuid4().hex[:10]}",
                    mode="article_news",
                    engine_mode=self.engine_mode,
                    session_title=title.strip(),
                    source_article_used=source_article_used,
                    source_article_chars=source_article_chars,
                    source_article_note=source_article_note,
                    total_claims=len(results),
                    verdict_counts=self._count_results(results),
                    results=results,
                )

        # Fallback net al titular/resum quan no s'ha pogut llegir el cos de l'article
        fallback_statement = f"{title.strip()}. {snippet.strip()}".strip() if snippet.strip() else title.strip()
        report = await self.verify_statement(
            StatementVerifyRequest(
                statement=fallback_statement[:3800],
                speaker=speaker,
                context=context,
                collections=collections,
                top_k=top_k,
            )
        )
        report.source_article_used = source_article_used
        report.source_article_chars = source_article_chars
        report.source_article_note = source_article_note
        return report

    async def verify_session(self, req: SessionVerifyRequest) -> VerificationReport:
        claims = await self.engine.extract_claims(
            text=req.transcript,
            max_claims=req.max_claims,
        )
        results = await asyncio.gather(
            *[
                self._verify_single_claim(
                    claim=c,
                    top_k=req.top_k,
                    context=f"{req.session_title} ({req.session_date or 'data no especificada'})",
                )
                for c in claims
            ]
        )
        results_list = list(results)
        return VerificationReport(
            report_id=f"ses-{uuid.uuid4().hex[:10]}",
            mode="session_transcript",
            engine_mode=self.engine_mode,
            session_title=req.session_title,
            session_date=req.session_date,
            total_claims=len(results_list),
            verdict_counts=self._count_results(results_list),
            results=results_list,
        )


@lru_cache(maxsize=1)
def get_pipeline() -> FactCheckPipeline:
    return FactCheckPipeline()
