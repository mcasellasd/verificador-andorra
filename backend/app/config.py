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
