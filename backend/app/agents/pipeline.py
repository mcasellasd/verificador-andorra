from __future__ import annotations

import asyncio
import uuid
from collections import Counter
from functools import lru_cache

from app.agents.openai_client import DemoReasoningEngine, OpenAIReasoningEngine
from app.config import Settings, get_settings
from app.corpus.qdrant_store import CorpusStore, get_corpus_store
from app.glossary.terminology import AndorraGlossary, get_glossary
from app.models.corpus import CollectionKey
from app.models.verification import (
    ClaimVerificationResult,
    EvidenceFragment,
    ExtractedClaim,
    SessionVerifyRequest,
    StatementVerifyRequest,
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
    ) -> list[EvidenceFragment]:
        collections = forced_collections or claim.target_collections or list(CollectionKey)
        queries = claim.search_queries or [claim.statement]

        # Combinem la cerca principal amb la primera consulta expandida i deduplicam
        merged: dict[str, EvidenceFragment] = {}
        for query in queries[:2]:
            hits = self.store.search(query=query, collections=collections, top_k=top_k)
            for hit in hits:
                key = f"{hit.collection.value}:{hit.title}:{hit.exact_quote[:80]}"
                if key not in merged or hit.relevance_score > merged[key].relevance_score:
                    merged[key] = hit

        # Si les col·leccions prioritàries retornen pocs resultats o baixa rellevància, ampliem a totes 4
        ordered = sorted(merged.values(), key=lambda f: f.relevance_score, reverse=True)
        if not forced_collections and (len(ordered) < 2 or ordered[0].relevance_score < 0.35):
            fallback_hits = self.store.search(
                query=claim.statement, collections=list(CollectionKey), top_k=top_k
            )
            for hit in fallback_hits:
                key = f"{hit.collection.value}:{hit.title}:{hit.exact_quote[:80]}"
                if key not in merged or hit.relevance_score > merged[key].relevance_score:
                    merged[key] = hit
            ordered = sorted(merged.values(), key=lambda f: f.relevance_score, reverse=True)

        selected = ordered[:top_k]
        for idx, frag in enumerate(selected, start=1):
            frag.evidence_id = f"EV-{idx}"
        return selected

    async def _verify_single_claim(
        self,
        claim: ExtractedClaim,
        top_k: int,
        context: str | None = None,
        forced_collections: list[CollectionKey] | None = None,
    ) -> ClaimVerificationResult:
        # Capa A: Recuperació oficial ancorada a Qdrant
        evidence = self._retrieve_evidence_for_claim(
            claim=claim,
            top_k=top_k,
            forced_collections=forced_collections,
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

        # Capa D: Dret Planer (3 línies clares per al ciutadà)
        plain_language = await self.engine.run_plain_language(
            claim=claim,
            verdict=verdict,
            evidence=evidence,
        )

        return ClaimVerificationResult(
            claim=claim,
            evidence=evidence,
            defense=defense,
            audit=audit,
            verdict=verdict,
            plain_language=plain_language,
        )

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
        counts = dict(Counter(r.verdict.verdict.value for r in results))
        return VerificationReport(
            report_id=f"rep-{uuid.uuid4().hex[:10]}",
            mode="single_statement",
            engine_mode=self.engine_mode,
            total_claims=len(results),
            verdict_counts=counts,
            results=results,
        )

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
        counts = dict(Counter(r.verdict.verdict.value for r in results_list))
        return VerificationReport(
            report_id=f"ses-{uuid.uuid4().hex[:10]}",
            mode="session_transcript",
            engine_mode=self.engine_mode,
            session_title=req.session_title,
            session_date=req.session_date,
            total_claims=len(results_list),
            verdict_counts=counts,
            results=results_list,
        )


@lru_cache(maxsize=1)
def get_pipeline() -> FactCheckPipeline:
    return FactCheckPipeline()
