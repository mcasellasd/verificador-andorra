from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import ValidationError

from app.agents.pipeline import FactCheckPipeline, get_pipeline
from app.config import Settings, get_settings
from app.corpus.ingestion import ingest_document, parse_pdf_tables_to_markdown
from app.corpus.qdrant_store import CorpusStore, get_corpus_store
from app.glossary.terminology import AndorraGlossary, get_glossary
from app.integrations.article_extractor import fetch_article_text
from app.integrations.consell_general_sync import (
    DiariSyncRequest,
    DiariSyncRunSummary,
    DiariSyncService,
    DiariSyncStatusResponse,
    get_diari_sync_service,
)
from app.integrations.estadistica_gov_sync import (
    EstadisticaGovSyncService,
    EstadisticaSyncRequest,
    EstadisticaSyncRunSummary,
    EstadisticaSyncStatusResponse,
    get_estadistica_sync_service,
)
from app.integrations.rssand_client import (
    RssandIngestRequest,
    RssandIngestResponse,
    RssandNewsResponse,
    RssandParliamentaryResponse,
    RssandVerifyNewsRequest,
    build_statement_from_news,
    fetch_rssand_news,
    fetch_rssand_parliamentary,
    ingest_from_rssand,
)
from app.integrations.x_client import (
    XAccountConfig,
    XAccountsStatusResponse,
    XAccountUpsertRequest,
    XExtractionError,
    XInspectRequest,
    XPostItem,
    XPostsResponse,
    XRadarScanSummary,
    XRadarService,
    XVerifyRequest,
    XVerifyResponse,
    build_statement_from_x_post,
    get_x_radar_service,
)
from app.models.corpus import CollectionKey, OfficialDocumentInput, QdrantCollectionStatus
from app.models.verification import (
    EvidenceFragment,
    SessionVerifyRequest,
    StatementVerifyRequest,
    VerificationReport,
)

router = APIRouter(prefix="/api", tags=["verificador"])


@router.get("/health")
def health_check(
    settings: Settings = Depends(get_settings),
    store: CorpusStore = Depends(get_corpus_store),
    pipeline: FactCheckPipeline = Depends(get_pipeline),
) -> dict[str, Any]:
    statuses = store.inspect_collections()
    return {
        "status": "ok",
        "engine_mode": pipeline.engine_mode,
        "embedding_provider": store.embedding_provider,
        "embedding_model": store.embedding_model,
        "vector_size": store.vector_size,
        "rerank_provider": store.rerank_provider,
        "rerank_model": store.rerank_model,
        "phoenix_enabled": bool(settings.phoenix_collector_endpoint.strip()),
        "qdrant_mode": settings.qdrant_mode,
        "qdrant_url": settings.qdrant_url if settings.qdrant_mode == "remote" else settings.qdrant_local_path,
        "rssand_api_url": settings.rssand_api_url,
        "total_documents": sum(s.points_count for s in statuses),
        "collections_ready": sum(1 for s in statuses if s.exists),
    }


@router.post("/verify/statement", response_model=VerificationReport)
async def verify_statement(
    request: StatementVerifyRequest,
    pipeline: FactCheckPipeline = Depends(get_pipeline),
) -> VerificationReport:
    return await pipeline.verify_statement(request)


@router.post("/verify/session", response_model=VerificationReport)
async def verify_session(
    request: SessionVerifyRequest,
    pipeline: FactCheckPipeline = Depends(get_pipeline),
) -> VerificationReport:
    return await pipeline.verify_session(request)


@router.get("/corpus/inspect", response_model=list[QdrantCollectionStatus])
def inspect_corpus(
    store: CorpusStore = Depends(get_corpus_store),
) -> list[QdrantCollectionStatus]:
    return store.inspect_collections()


@router.get("/corpus/search", response_model=list[EvidenceFragment])
def search_corpus(
    q: str = Query(..., min_length=3, description="Consulta sobre el corpus oficial d'Andorra."),
    collection: CollectionKey | None = Query(default=None),
    top_k: int = Query(default=5, ge=1, le=15),
    store: CorpusStore = Depends(get_corpus_store),
) -> list[EvidenceFragment]:
    collections = [collection] if collection else None
    return store.search(query=q, collections=collections, top_k=top_k)


@router.post("/corpus/ingest")
def ingest_official_document(
    document: OfficialDocumentInput,
    store: CorpusStore = Depends(get_corpus_store),
) -> dict[str, Any]:
    try:
        chunks_indexed = ingest_document(store, document)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()) from exc
    return {
        "status": "indexed",
        "collection": document.collection.value,
        "chunks_indexed": chunks_indexed,
    }


@router.post("/corpus/parse-pdf")
async def parse_statistical_pdf(file: UploadFile = File(...)) -> dict[str, Any]:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Cal pujar un fitxer PDF (.pdf).")

    content = await file.read()
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)

    try:
        pages = parse_pdf_tables_to_markdown(tmp_path)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Error processant el PDF: {exc}") from exc
    finally:
        tmp_path.unlink(missing_ok=True)

    return {
        "filename": file.filename,
        "total_pages": len(pages),
        "total_tables": sum(len(p["tables_markdown"]) for p in pages),
        "pages": pages,
    }


@router.get("/glossary")
def list_glossary(glossary: AndorraGlossary = Depends(get_glossary)) -> dict[str, Any]:
    entries = glossary.to_dict_list()
    return {"total_terms": len(entries), "terms": entries}


@router.get("/integrations/rssand/news", response_model=RssandNewsResponse)
async def list_rssand_news(
    kind: Literal["controversial", "all", "press", "official"] = Query(default="controversial"),
    area: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=40, ge=1, le=120),
    refresh: bool = Query(default=False),
    rssand_url: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> RssandNewsResponse:
    base_url = (rssand_url or settings.rssand_api_url).strip()
    try:
        return await fetch_rssand_news(
            base_url=base_url,
            kind=kind,
            area=area,
            query=q,
            limit=limit,
            refresh=refresh,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"No s'ha pogut connectar amb RSSAnd ({base_url}): {exc}",
        ) from exc


@router.get("/integrations/rssand/parliamentary", response_model=RssandParliamentaryResponse)
async def list_rssand_parliamentary(
    limit: int = Query(default=40, ge=1, le=120),
    refresh: bool = Query(default=False),
    rssand_url: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> RssandParliamentaryResponse:
    base_url = (rssand_url or settings.rssand_api_url).strip()
    try:
        return await fetch_rssand_parliamentary(
            base_url=base_url,
            limit=limit,
            refresh=refresh,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"No s'ha pogut consultar el seguiment parlamentari a RSSAnd ({base_url}): {exc}",
        ) from exc


@router.post("/integrations/rssand/verify-news", response_model=VerificationReport)
async def verify_rssand_news(
    request: RssandVerifyNewsRequest,
    pipeline: FactCheckPipeline = Depends(get_pipeline),
) -> VerificationReport:
    statement_req = build_statement_from_news(request)
    article_text: str | None = None
    article_used = False
    article_chars = 0
    article_note: str | None = None

    if request.fetch_article and request.link.strip():
        extracted = await fetch_article_text(request.link)
        article_used = extracted.fetched_ok
        article_chars = extracted.char_count
        article_note = extracted.note
        if extracted.fetched_ok:
            article_text = extracted.text

    return await pipeline.verify_article_news(
        title=request.title,
        snippet=request.snippet,
        article_text=article_text,
        speaker=statement_req.speaker,
        context=statement_req.context,
        collections=request.collections,
        top_k=request.top_k,
        source_article_used=article_used,
        source_article_chars=article_chars,
        source_article_note=article_note,
    )


@router.post("/integrations/rssand/ingest", response_model=RssandIngestResponse)
async def ingest_rssand_official_sources(
    request: RssandIngestRequest,
    settings: Settings = Depends(get_settings),
    store: CorpusStore = Depends(get_corpus_store),
) -> RssandIngestResponse:
    base_url = (request.rssand_url or settings.rssand_api_url).strip()
    try:
        return await ingest_from_rssand(
            store=store,
            base_url=base_url,
            include_official_news=request.include_official_news,
            include_parliamentary=request.include_parliamentary,
            max_official_news=request.max_official_news,
            max_parliamentary=request.max_parliamentary,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"No s'ha pogut ingerir des de RSSAnd ({base_url}): {exc}",
        ) from exc


@router.get("/corpus/consell-general/sync/status", response_model=DiariSyncStatusResponse)
def get_consell_general_sync_status(
    sync_service: DiariSyncService = Depends(get_diari_sync_service),
) -> DiariSyncStatusResponse:
    return sync_service.get_status()


@router.post(
    "/corpus/consell-general/sync",
    response_model=DiariSyncRunSummary | DiariSyncStatusResponse,
)
async def trigger_consell_general_sync(
    request: DiariSyncRequest | None = None,
    sync_service: DiariSyncService = Depends(get_diari_sync_service),
) -> DiariSyncRunSummary | DiariSyncStatusResponse:
    return await sync_service.trigger_sync(request or DiariSyncRequest())


@router.get("/corpus/estadistica/sync/status", response_model=EstadisticaSyncStatusResponse)
def get_estadistica_sync_status(
    sync_service: EstadisticaGovSyncService = Depends(get_estadistica_sync_service),
) -> EstadisticaSyncStatusResponse:
    return sync_service.get_status()


@router.post(
    "/corpus/estadistica/sync",
    response_model=EstadisticaSyncRunSummary | EstadisticaSyncStatusResponse,
)
async def trigger_estadistica_sync(
    request: EstadisticaSyncRequest | None = None,
    sync_service: EstadisticaGovSyncService = Depends(get_estadistica_sync_service),
) -> EstadisticaSyncRunSummary | EstadisticaSyncStatusResponse:
    return await sync_service.trigger_sync(request or EstadisticaSyncRequest())


@router.get("/integrations/x/accounts", response_model=XAccountsStatusResponse)
def list_x_accounts(
    x_service: XRadarService = Depends(get_x_radar_service),
) -> XAccountsStatusResponse:
    return x_service.get_status()


@router.post("/integrations/x/accounts", response_model=XAccountConfig)
def upsert_x_account(
    request: XAccountUpsertRequest,
    x_service: XRadarService = Depends(get_x_radar_service),
) -> XAccountConfig:
    try:
        return x_service.upsert_account(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/integrations/x/posts", response_model=XPostsResponse)
async def list_x_posts(
    kind: Literal["controversial", "all"] = Query(default="controversial"),
    handle: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=40, ge=1, le=120),
    refresh: bool = Query(default=False),
    x_service: XRadarService = Depends(get_x_radar_service),
) -> XPostsResponse:
    if refresh and x_service.provider_mode != "manual_only":
        await x_service.scan_watchlist()
    return x_service.list_posts(kind=kind, handle=handle, query=q, limit=limit)


@router.post("/integrations/x/inspect", response_model=XPostItem)
async def inspect_x_post(
    request: XInspectRequest,
    x_service: XRadarService = Depends(get_x_radar_service),
) -> XPostItem:
    try:
        return await x_service.inspect_input(request)
    except XExtractionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/integrations/x/verify", response_model=XVerifyResponse)
async def verify_x_post(
    request: XVerifyRequest,
    x_service: XRadarService = Depends(get_x_radar_service),
    pipeline: FactCheckPipeline = Depends(get_pipeline),
) -> XVerifyResponse:
    try:
        post = await x_service.inspect_input(
            XInspectRequest(
                url_or_text=request.url_or_text,
                author_handle=request.author_handle,
                author_name=request.author_name,
                thread_context=request.thread_context,
            )
        )
    except XExtractionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if request.save_to_radar:
        x_service.record_post(post)

    statement_req = build_statement_from_x_post(
        post,
        collections=request.collections,
        top_k=request.top_k,
    )
    report = await pipeline.verify_statement(statement_req)
    return XVerifyResponse(post=post, report=report)


@router.post("/integrations/x/radar/scan", response_model=XRadarScanSummary)
async def trigger_x_radar_scan(
    max_per_account: int = Query(default=8, ge=1, le=25),
    x_service: XRadarService = Depends(get_x_radar_service),
) -> XRadarScanSummary:
    return await x_service.scan_watchlist(max_per_account=max_per_account)
