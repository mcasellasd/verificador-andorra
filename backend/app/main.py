from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import router
from app.config import get_settings
from app.integrations.consell_general_sync import get_diari_sync_service
from app.integrations.estadistica_gov_sync import get_estadistica_sync_service
from app.integrations.x_client import get_x_radar_service

logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        sync_service = None
        est_sync_service = None
        x_radar_service = None
        if settings.qdrant_mode != "memory" and not settings.is_demo_mode:
            if settings.diari_sync_enabled:
                sync_service = get_diari_sync_service()
                sync_service.start_scheduler()
            if settings.estadistica_sync_enabled:
                est_sync_service = get_estadistica_sync_service()
                est_sync_service.start_scheduler()
        if settings.x_radar_enabled:
            x_radar_service = get_x_radar_service()
            x_radar_service.start_scheduler()
        try:
            yield
        finally:
            if sync_service is not None:
                await sync_service.stop_scheduler()
            if est_sync_service is not None:
                await est_sync_service.stop_scheduler()
            if x_radar_service is not None:
                await x_radar_service.stop_scheduler()

    app = FastAPI(
        title="Verificador Institucional d'Andorra",
        description=(
            "Motor RAG + agents adversaris (Defensa, Auditor, Àrbitre i Dret Planer) "
            "ancorat exclusivament als corpus oficials del Principat d'Andorra."
        ),
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={"detail": f"Error intern del servidor ({type(exc).__name__}): {exc}"},
        )

    app.include_router(router)
    return app


app = create_app()
