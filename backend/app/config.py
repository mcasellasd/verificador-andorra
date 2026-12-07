from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "config"


class Settings(BaseSettings):
    """Configuració central del backend del Verificador d'Andorra."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # OpenAI / Embeddings
    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    openai_model_extractor: str = Field(default="gpt-4o-mini", alias="OPENAI_MODEL_EXTRACTOR")
    openai_model_agent: str = Field(default="gpt-4o", alias="OPENAI_MODEL_AGENT")
    openai_model_arbiter: str = Field(default="gpt-4o", alias="OPENAI_MODEL_ARBITER")
    openai_embedding_model: str = Field(
        default="text-embedding-3-small", alias="OPENAI_EMBEDDING_MODEL"
    )
    openai_embedding_dim: int = Field(default=1536, alias="OPENAI_EMBEDDING_DIM")
    embedding_provider: Literal["auto", "openai", "deepinfra", "hash"] = Field(
        default="auto", alias="EMBEDDING_PROVIDER"
    )
    deepinfra_api_key: str = Field(default="", alias="DEEPINFRA_API_KEY")
    deepinfra_embedding_model: str = Field(
        default="BAAI/bge-m3", alias="DEEPINFRA_EMBEDDING_MODEL"
    )
    deepinfra_embedding_dim: int = Field(default=1024, alias="DEEPINFRA_EMBEDDING_DIM")
    rerank_provider: Literal["auto", "deepinfra", "none"] = Field(
        default="auto", alias="RERANK_PROVIDER"
    )
    deepinfra_rerank_model: str = Field(
        default="Qwen/Qwen3-Reranker-4B", alias="DEEPINFRA_RERANK_MODEL"
    )
    rerank_candidates: int = Field(default=24, alias="RERANK_CANDIDATES")
    demo_mode: bool = Field(default=False, alias="DEMO_MODE")

    # Observabilitat opcional (Arize Phoenix OTLP/HTTP)
    phoenix_collector_endpoint: str = Field(default="", alias="PHOENIX_COLLECTOR_ENDPOINT")
    phoenix_project_name: str = Field(
        default="verificador-andorra", alias="PHOENIX_PROJECT_NAME"
    )
    phoenix_capture_content: bool = Field(default=False, alias="PHOENIX_CAPTURE_CONTENT")

    # Integració RSSAnd (actualitat i seguiment parlamentari)
    rssand_api_url: str = Field(
        default="https://actualitat-juridica.up.railway.app", alias="RSSAND_API_URL"
    )

    # Integració X (Twitter): validació de piulades i Radar automàtic
    x_bearer_token: str = Field(default="", alias="X_BEARER_TOKEN")
    x_rss_bridge_url: str = Field(default="", alias="X_RSS_BRIDGE_URL")
    x_radar_enabled: bool = Field(default=True, alias="X_RADAR_ENABLED")
    x_radar_interval_minutes: int = Field(default=30, alias="X_RADAR_INTERVAL_MINUTES")
    x_radar_startup_delay_seconds: int = Field(default=25, alias="X_RADAR_STARTUP_DELAY_SECONDS")
    x_radar_state_path: str = Field(
        default=str(PROJECT_ROOT / "data" / "x_radar_state.json"),
        alias="X_RADAR_STATE_PATH",
    )

    # Qdrant
    qdrant_mode: Literal["remote", "local", "memory"] = Field(
        default="local", alias="QDRANT_MODE"
    )
    qdrant_url: str = Field(default="http://localhost:6333", alias="QDRANT_URL")
    qdrant_api_key: str = Field(default="", alias="QDRANT_API_KEY")
    qdrant_local_path: str = Field(
        default=str(PROJECT_ROOT / "data" / "qdrant_local"), alias="QDRANT_LOCAL_PATH"
    )

    # Overrides opcionals per al Qdrant existent de l'usuari
    qdrant_collection_bopa: str = Field(default="", alias="QDRANT_COLLECTION_BOPA")
    qdrant_collection_consell: str = Field(default="", alias="QDRANT_COLLECTION_CONSELL")
    qdrant_collection_estadistica: str = Field(default="", alias="QDRANT_COLLECTION_ESTADISTICA")
    qdrant_collection_justicia: str = Field(default="", alias="QDRANT_COLLECTION_JUSTICIA")

    auto_seed_demo_corpus: bool = Field(default=True, alias="AUTO_SEED_DEMO_CORPUS")

    # Sincronització automatitzada del Diari oficial del Consell General
    diari_sync_enabled: bool = Field(default=True, alias="DIARI_SYNC_ENABLED")
    diari_sync_interval_hours: float = Field(default=24.0, alias="DIARI_SYNC_INTERVAL_HOURS")
    diari_sync_startup_delay_seconds: int = Field(
        default=45, alias="DIARI_SYNC_STARTUP_DELAY_SECONDS"
    )
    diari_sync_min_year: int = Field(default=2019, alias="DIARI_SYNC_MIN_YEAR")
    diari_sync_max_docs_per_run: int = Field(default=10, alias="DIARI_SYNC_MAX_DOCS_PER_RUN")
    diari_sync_portlet_url: str = Field(
        default="https://www.consellgeneral.ad/ca/portlet-portada/diari-del-consell-general",
        alias="DIARI_SYNC_PORTLET_URL",
    )
    diari_sync_archive_url: str = Field(
        default="https://www.consellgeneral.ad/ca/arxiu/diari-oficial-del-consell-general-1",
        alias="DIARI_SYNC_ARCHIVE_URL",
    )
    diari_sync_state_path: str = Field(
        default=str(PROJECT_ROOT / "data" / "diari_consell_sync_state.json"),
        alias="DIARI_SYNC_STATE_PATH",
    )

    # Sincronització de la Seu Electrònica del Consell General (Actes del Ple + BCG 2023-2026+)
    seu_sync_enabled: bool = Field(default=True, alias="SEU_SYNC_ENABLED")
    seu_sync_base_url: str = Field(
        default="https://seu.consellgeneral.ad", alias="SEU_SYNC_BASE_URL"
    )
    seu_sync_actes_root_category: int = Field(
        default=6, alias="SEU_SYNC_ACTES_ROOT_CATEGORY"
    )
    seu_sync_bcg_root_category: int = Field(
        default=57, alias="SEU_SYNC_BCG_ROOT_CATEGORY"
    )
    seu_sync_ocr_enabled: bool = Field(default=True, alias="SEU_SYNC_OCR_ENABLED")
    seu_sync_ocr_provider: Literal["auto", "deepinfra", "openai", "tesseract"] = Field(
        default="auto", alias="SEU_SYNC_OCR_PROVIDER"
    )
    seu_sync_ocr_model: str = Field(
        default="Qwen/Qwen3-VL-30B-A3B-Instruct", alias="SEU_SYNC_OCR_MODEL"
    )
    seu_sync_max_ocr_pages_per_doc: int = Field(
        default=20, alias="SEU_SYNC_MAX_OCR_PAGES_PER_DOC"
    )

    # Sincronització automatitzada d'Estadística, Pressupostos i CASS (`estadistica_gov`)
    estadistica_sync_enabled: bool = Field(default=True, alias="ESTADISTICA_SYNC_ENABLED")
    estadistica_sync_interval_hours: float = Field(
        default=24.0, alias="ESTADISTICA_SYNC_INTERVAL_HOURS"
    )
    estadistica_sync_startup_delay_seconds: int = Field(
        default=90, alias="ESTADISTICA_SYNC_STARTUP_DELAY_SECONDS"
    )
    estadistica_sync_min_year: int = Field(default=2024, alias="ESTADISTICA_SYNC_MIN_YEAR")
    estadistica_sync_max_docs_per_run: int = Field(
        default=40, alias="ESTADISTICA_SYNC_MAX_DOCS_PER_RUN"
    )
    estadistica_sync_state_path: str = Field(
        default=str(PROJECT_ROOT / "data" / "estadistica_gov_sync_state.json"),
        alias="ESTADISTICA_SYNC_STATE_PATH",
    )

    # API
    backend_host: str = Field(default="0.0.0.0", alias="BACKEND_HOST")
    backend_port: int = Field(default=8000, alias="BACKEND_PORT")
    cors_origins: str = Field(
        default="http://localhost:3000,http://127.0.0.1:3000", alias="CORS_ORIGINS"
    )

    @property
    def is_demo_mode(self) -> bool:
        """Activa el mode demo si s'ha demanat explícitament o falta OPENAI_API_KEY."""
        return self.demo_mode or not self.openai_api_key.strip() or self.openai_api_key.startswith("sk-...")

    @property
    def resolved_embedding_provider(self) -> Literal["openai", "deepinfra", "hash"]:
        """Selecciona el proveïdor d'embeddings coherent amb el corpus Qdrant configurat."""
        if self.embedding_provider != "auto":
            return self.embedding_provider
        if self.qdrant_mode == "remote" and self.deepinfra_api_key.strip():
            return "deepinfra"
        if not self.is_demo_mode:
            return "openai"
        return "hash"

    @property
    def resolved_rerank_provider(self) -> Literal["deepinfra", "none"]:
        """Activa el reranker cross-encoder quan Qdrant és remot i hi ha clau DeepInfra."""
        if self.rerank_provider != "auto":
            return self.rerank_provider
        if self.qdrant_mode == "remote" and self.deepinfra_api_key.strip():
            return "deepinfra"
        return "none"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def resolved_collection_name(self, logical_key: str, default_name: str) -> str:
        override_map = {
            "bopa_lleis": self.qdrant_collection_bopa,
            "consell_general": self.qdrant_collection_consell,
            "estadistica_gov": self.qdrant_collection_estadistica,
            "justicia_tc_tsj": self.qdrant_collection_justicia,
        }
        override = override_map.get(logical_key, "").strip()
        return override or default_name


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


@lru_cache(maxsize=1)
def load_corpus_mapping() -> dict[str, Any]:
    path = CONFIG_DIR / "corpus_mapping.yaml"
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


@lru_cache(maxsize=1)
def load_glossary_config() -> dict[str, Any]:
    path = CONFIG_DIR / "andorra_glossary.yaml"
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


@lru_cache(maxsize=1)
def load_x_accounts_config() -> list[dict[str, Any]]:
    path = CONFIG_DIR / "x_accounts.yaml"
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as fh:
        payload = yaml.safe_load(fh) or {}
    accounts = payload.get("accounts") if isinstance(payload, dict) else []
    return [item for item in accounts if isinstance(item, dict) and item.get("handle")]
