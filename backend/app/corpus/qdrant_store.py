from __future__ import annotations

import hashlib
import logging
import math
import re
import time
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

from app.config import Settings, get_settings, load_corpus_mapping
from app.glossary.terminology import AndorraGlossary, get_glossary, normalize_text
from app.models.corpus import CollectionKey, OfficialDocumentInput, QdrantCollectionStatus
from app.models.verification import EvidenceFragment
from app.observability.phoenix_tracing import emit_phoenix_span, now_ns

logger = logging.getLogger(__name__)


def deterministic_point_id(raw_id: str | None) -> str:
    if raw_id:
        try:
            return str(uuid.UUID(raw_id))
        except ValueError:
            return str(uuid.uuid5(uuid.NAMESPACE_URL, f"andorra-verificador:{raw_id}"))
    return str(uuid.uuid4())


class HashEmbedder:
    """Embedder determinista local per a mode demo i proves sense consum d'API.

    Combina unigrams i bigrams normalitzats (sense accents) en un vector unitari
    per permetre cerca per similitud cosinus a Qdrant sense dependències externes.
    """

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim

    def embed(self, text: str) -> list[float]:
        norm = normalize_text(text)
        tokens = re.findall(r"[a-z0-9]{2,}", norm)
        vec = [0.0] * self.dim
        if not tokens:
            vec[0] = 1.0
            return vec

        features = list(tokens)
        features.extend(f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1))

        for feat in features:
            digest = hashlib.sha256(feat.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "big") % self.dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            weight = 1.4 if "_" in feat else 1.0
            vec[idx] += sign * weight

        norm_val = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm_val for v in vec]

    def embed_batch(self, texts: list[str], batch_size: int = 32) -> list[list[float]]:
        return [self.embed(text) for text in texts]


class OpenAIEmbedder:
    """Wrapper per als embeddings d'OpenAI (`text-embedding-3-small` / `large`)."""

    def __init__(self, api_key: str, model: str, dim: int) -> None:
        from openai import OpenAI

        self.client = OpenAI(api_key=api_key)
        self.model = model
        self.dim = dim
        self._cache: dict[str, list[float]] = {}

    def _remember(self, text: str, vec: list[float]) -> None:
        if len(self._cache) >= 256:
            self._cache.pop(next(iter(self._cache)))
        self._cache[text] = vec

    def embed(self, text: str) -> list[float]:
        cached = self._cache.get(text)
        if cached is not None:
            return cached
        response = self.client.embeddings.create(
            model=self.model,
            input=text,
            dimensions=self.dim,
        )
        vec = list(response.data[0].embedding)
        self._remember(text, vec)
        return vec

    def embed_batch(self, texts: list[str], batch_size: int = 32) -> list[list[float]]:
        if not texts:
            return []
        results: list[list[float] | None] = [self._cache.get(t) for t in texts]
        missing_indices = [idx for idx, vec in enumerate(results) if vec is None]
        for start in range(0, len(missing_indices), max(1, batch_size)):
            batch_idxs = missing_indices[start : start + max(1, batch_size)]
            batch_inputs = [texts[idx] for idx in batch_idxs]
            response = self.client.embeddings.create(
                model=self.model,
                input=batch_inputs,
                dimensions=self.dim,
            )
            ordered = sorted(response.data, key=lambda item: getattr(item, "index", 0))
            for idx, item in zip(batch_idxs, ordered):
                vec = list(item.embedding)
                results[idx] = vec
                self._remember(texts[idx], vec)
        return [vec if vec is not None else [] for vec in results]


class DeepInfraEmbedder:
    """Wrapper per als embeddings `BAAI/bge-m3` (1024d) via API OpenAI-compatible de DeepInfra.

    Compatible directament amb les col·leccions de `webapp lleis andorra` (`normativa_chunks`,
    `jurisprudencia_chunks`, `doctrina_chunks`, `bopa_chunks`).
    """

    API_URL = "https://api.deepinfra.com/v1/openai/embeddings"

    def __init__(self, api_key: str, model: str = "BAAI/bge-m3", dim: int = 1024) -> None:
        import httpx

        self.api_key = api_key
        self.model = model
        self.dim = dim
        self._http = httpx.Client(timeout=60.0)
        self._cache: dict[str, list[float]] = {}

    def _remember(self, trimmed: str, vec: list[float]) -> None:
        if len(self._cache) >= 256:
            self._cache.pop(next(iter(self._cache)))
        self._cache[trimmed] = vec

    def _post_embeddings(self, inputs: list[str]) -> list[list[float]]:
        import httpx

        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                response = self._http.post(
                    self.API_URL,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={
                        "model": self.model,
                        "input": inputs,
                        "encoding_format": "float",
                    },
                )
                if response.status_code in {429, 500, 502, 503, 504} and attempt < 2:
                    time.sleep(0.8 * (attempt + 1))
                    continue
                response.raise_for_status()
                payload = response.json()
                data = payload["data"]
                if data and isinstance(data[0], dict) and "index" in data[0]:
                    data = sorted(data, key=lambda item: int(item["index"]))
                return [[float(v) for v in item["embedding"]] for item in data]
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_exc = exc
                if attempt < 2:
                    time.sleep(0.8 * (attempt + 1))
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    def embed(self, text: str) -> list[float]:
        trimmed = text[:6000]
        cached = self._cache.get(trimmed)
        if cached is not None:
            return cached
        vec = self._post_embeddings([trimmed])[0]
        self._remember(trimmed, vec)
        return vec

    def embed_batch(self, texts: list[str], batch_size: int = 32) -> list[list[float]]:
        if not texts:
            return []
        trimmed_list = [t[:6000] for t in texts]
        results: list[list[float] | None] = [self._cache.get(t) for t in trimmed_list]
        missing_indices = [idx for idx, vec in enumerate(results) if vec is None]
        for start in range(0, len(missing_indices), max(1, batch_size)):
            batch_idxs = missing_indices[start : start + max(1, batch_size)]
            batch_inputs = [trimmed_list[idx] for idx in batch_idxs]
            vectors = self._post_embeddings(batch_inputs)
            for idx, vec in zip(batch_idxs, vectors):
                results[idx] = vec
                self._remember(trimmed_list[idx], vec)
        return [vec if vec is not None else [] for vec in results]


class DeepInfraReranker:
    """Cross-encoder reranker (`Qwen/Qwen3-Reranker-4B` / `bge-reranker-v2-m3`) via DeepInfra.

    Llegeix la consulta i cada fragment oficial conjuntament per ordenar la rellevància real
    abans que els agents Defensa i Auditor rebin els fragments `EV-*`.
    """

    BASE_URL = "https://api.deepinfra.com/v1/inference"
    MAX_DOC_CHARS = 1200

    def __init__(self, api_key: str, model: str = "Qwen/Qwen3-Reranker-4B") -> None:
        import httpx

        self.api_key = api_key
        self.model = model
        self._http = httpx.Client(timeout=15.0)

    def score_documents(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        trimmed_docs = [doc[: self.MAX_DOC_CHARS] for doc in documents]
        response = self._http.post(
            f"{self.BASE_URL}/{self.model}",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"queries": [query] * len(trimmed_docs), "documents": trimmed_docs},
        )
        response.raise_for_status()
        data = response.json()
        scores = data.get("scores")
        if not isinstance(scores, list) or len(scores) != len(documents):
            raise ValueError(f"Resposta inesperada del reranker DeepInfra: {str(data)[:180]}")
        return [float(s) for s in scores]


class CorpusStore:
    """Capa A: gestor adaptable del corpus oficial andorrà sobre Qdrant.

    - Suporta connexió a un Qdrant existent (`QDRANT_MODE=remote`) amb mapeig flexible
      de noms de col·lecció i camps payload (`config/corpus_mapping.yaml`).
    - Suporta Qdrant incrustat en disc (`QDRANT_MODE=local`) o en memòria (`memory`).
    - Aplica expansió de consultes i reranking semàntic + lexical basat en el glossari andorrà.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        glossary: AndorraGlossary | None = None,
        client: QdrantClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.glossary = glossary or get_glossary()
        self.mapping = load_corpus_mapping()
        self.collections_cfg: dict[str, dict[str, Any]] = self.mapping.get("collections", {})
        self.fallback_text_fields: list[str] = self.mapping.get("qdrant", {}).get(
            "fallback_text_fields",
            ["text", "content", "page_content", "chunk_text", "fragment", "body"],
        )

        provider = self.settings.resolved_embedding_provider
        self.embedding_provider = provider
        self.use_openai_embeddings = provider == "openai"
        if provider == "deepinfra":
            self.embedder: Any = DeepInfraEmbedder(
                api_key=self.settings.deepinfra_api_key,
                model=self.settings.deepinfra_embedding_model,
                dim=self.settings.deepinfra_embedding_dim,
            )
            self.embedding_model = self.settings.deepinfra_embedding_model
            self.vector_size = self.settings.deepinfra_embedding_dim
        elif provider == "openai":
            self.embedder = OpenAIEmbedder(
                api_key=self.settings.openai_api_key,
                model=self.settings.openai_embedding_model,
                dim=self.settings.openai_embedding_dim,
            )
            self.embedding_model = self.settings.openai_embedding_model
            self.vector_size = self.settings.openai_embedding_dim
        else:
            self.embedder = HashEmbedder(dim=384)
            self.embedding_model = "local-hash-384"
            self.vector_size = 384

        rerank_provider = self.settings.resolved_rerank_provider
        self.rerank_provider = rerank_provider
        if rerank_provider == "deepinfra" and self.settings.deepinfra_api_key.strip():
            self.reranker: DeepInfraReranker | None = DeepInfraReranker(
                api_key=self.settings.deepinfra_api_key,
                model=self.settings.deepinfra_rerank_model,
            )
            self.rerank_model: str | None = self.settings.deepinfra_rerank_model
        else:
            self.reranker = None
            self.rerank_model = None

        self.client = client or self._init_qdrant_client()

        if self.settings.qdrant_mode in {"local", "memory"} and self.settings.auto_seed_demo_corpus:
            self.ensure_collections_and_seed()

    def _init_qdrant_client(self) -> QdrantClient:
        if self.settings.qdrant_mode == "remote":
            from urllib.parse import urlparse

            parsed = urlparse(self.settings.qdrant_url)
            resolved_port = parsed.port or (443 if parsed.scheme == "https" else 6333)
            return QdrantClient(
                url=self.settings.qdrant_url,
                port=resolved_port,
                api_key=self.settings.qdrant_api_key or None,
                timeout=15.0,
                check_compatibility=False,
            )
        if self.settings.qdrant_mode == "memory":
            return QdrantClient(location=":memory:")
        local_dir = Path(self.settings.qdrant_local_path)
        local_dir.mkdir(parents=True, exist_ok=True)
        return QdrantClient(path=str(local_dir))

    def get_collection_name(self, logical_key: CollectionKey) -> str:
        cfg = self.collections_cfg.get(logical_key.value, {})
        default_name = cfg.get("collection_name", logical_key.value)
        return self.settings.resolved_collection_name(logical_key.value, default_name)

    def get_payload_fields(self, logical_key: CollectionKey) -> dict[str, str]:
        return dict(self.collections_cfg.get(logical_key.value, {}).get("payload_fields", {}))

    def collection_exists(self, collection_name: str) -> bool:
        try:
            return bool(self.client.collection_exists(collection_name))
        except Exception as exc:
            logger.warning("No s'ha pogut comprovar la col·lecció %s: %s", collection_name, exc)
            return False

    def ensure_collection(self, logical_key: CollectionKey, vector_size: int | None = None) -> str:
        name = self.get_collection_name(logical_key)
        dim = vector_size or self.vector_size
        if not self.collection_exists(name):
            self.client.create_collection(
                collection_name=name,
                vectors_config=qmodels.VectorParams(
                    size=dim,
                    distance=qmodels.Distance.COSINE,
                ),
            )
        return name

    def upsert_documents(self, docs: list[OfficialDocumentInput], batch_size: int = 64) -> int:
        grouped: dict[CollectionKey, list[OfficialDocumentInput]] = {}
        for doc in docs:
            grouped.setdefault(doc.collection, []).append(doc)

        total = 0
        for logical_key, batch in grouped.items():
            name = self.ensure_collection(logical_key)
            field_map = self.get_payload_fields(logical_key)
            text_key = field_map.get("text", "text")
            title_key = field_map.get("title", "titol")

            prepared_payloads: list[dict[str, Any]] = []
            embed_inputs: list[str] = []
            for doc in batch:
                payload = dict(doc.metadata)
                # Serialitzem dates a ISO string perquè Qdrant accepti JSON pur
                for k, v in list(payload.items()):
                    if hasattr(v, "isoformat"):
                        payload[k] = v.isoformat()
                payload[text_key] = doc.text
                payload["_logical_collection"] = logical_key.value
                prepared_payloads.append(payload)

                title_val = payload.get(title_key, "")
                embed_inputs.append(f"{title_val}\n{doc.text}".strip())

            if hasattr(self.embedder, "embed_batch"):
                vectors = self.embedder.embed_batch(embed_inputs, batch_size=32)
            else:
                vectors = [self.embedder.embed(text) for text in embed_inputs]

            points = [
                qmodels.PointStruct(
                    id=deterministic_point_id(doc.id),
                    vector=vector,
                    payload=payload,
                )
                for doc, vector, payload in zip(batch, vectors, prepared_payloads)
            ]

            step = max(1, batch_size)
            for start in range(0, len(points), step):
                self.client.upsert(collection_name=name, points=points[start : start + step])
            total += len(points)
        return total

    def get_indexed_field_values(
        self,
        logical_key: CollectionKey,
        fields: list[str],
    ) -> dict[str, set[str]]:
        collected: dict[str, set[str]] = {field: set() for field in fields}
        if not fields:
            return collected
        name = self.get_collection_name(logical_key)
        if not self.collection_exists(name):
            return collected
        try:
            offset: Any = None
            while True:
                records, offset = self.client.scroll(
                    collection_name=name,
                    limit=256,
                    offset=offset,
                    with_payload=fields,
                    with_vectors=False,
                )
                for record in records:
                    payload = getattr(record, "payload", None) or {}
                    for field in fields:
                        val = payload.get(field)
                        if val is not None and str(val).strip():
                            collected[field].add(str(val).strip())
                if offset is None or not records:
                    break
        except Exception as exc:
            logger.warning("No s'han pogut llegir valors indexats de %s: %s", name, exc)
        return collected

    def ensure_collections_and_seed(self) -> int:
        from app.corpus.seed_data import get_seed_documents

        seed_docs = get_seed_documents()
        needed: list[OfficialDocumentInput] = []
        for logical_key in CollectionKey:
            name = self.ensure_collection(logical_key)
            info = self.client.get_collection(name)
            if (info.points_count or 0) == 0:
                needed.extend(d for d in seed_docs if d.collection == logical_key)
        if needed:
            return self.upsert_documents(needed)
        return 0

    def inspect_collections(self) -> list[QdrantCollectionStatus]:
        statuses: list[QdrantCollectionStatus] = []
        for logical_key in CollectionKey:
            cfg = self.collections_cfg.get(logical_key.value, {})
            name = self.get_collection_name(logical_key)
            exists = self.collection_exists(name)
            points_count = 0
            vec_size: int | None = None
            sample_keys: list[str] = []

            if exists:
                try:
                    info = self.client.get_collection(name)
                    points_count = int(info.points_count or 0)
                    vectors_cfg = info.config.params.vectors
                    if isinstance(vectors_cfg, qmodels.VectorParams):
                        vec_size = vectors_cfg.size
                    elif isinstance(vectors_cfg, dict) and vectors_cfg:
                        first_vec = next(iter(vectors_cfg.values()))
                        vec_size = getattr(first_vec, "size", None)

                    if points_count > 0:
                        scrolled, _ = self.client.scroll(
                            collection_name=name, limit=1, with_payload=True, with_vectors=False
                        )
                        if scrolled and scrolled[0].payload:
                            sample_keys = sorted(str(k) for k in scrolled[0].payload.keys())
                except Exception as exc:
                    logger.warning("Error inspeccionant col·lecció %s: %s", name, exc)

            statuses.append(
                QdrantCollectionStatus(
                    logical_key=logical_key,
                    collection_name=name,
                    display_name=cfg.get("display_name", logical_key.value),
                    description=cfg.get("description", ""),
                    exists=exists,
                    points_count=points_count,
                    vector_size=vec_size,
                    sample_payload_keys=sample_keys,
                    mapped_fields=self.get_payload_fields(logical_key),
                )
            )
        return statuses

    def _extract_payload_value(
        self,
        payload: dict[str, Any],
        preferred_key: str | None,
        fallbacks: list[str],
        default: str = "",
    ) -> str:
        candidates = ([preferred_key] if preferred_key else []) + fallbacks
        for key in candidates:
            if key and key in payload and payload[key] not in (None, ""):
                return str(payload[key])
        return default

    def _build_reference_code(self, logical_key: CollectionKey, payload: dict[str, Any]) -> str:
        fields = self.get_payload_fields(logical_key)
        if logical_key == CollectionKey.BOPA_LLEIS:
            bopa = (
                payload.get(fields.get("bopa_number", "num_bopa"))
                or payload.get("bopa_number")
                or payload.get("document_id")
                or ""
            )
            art = (
                payload.get(fields.get("article", "article"))
                or payload.get("section_path")
                or payload.get("seccio")
                or ""
            )
            return " — ".join(p for p in [str(bopa).strip(), str(art).strip()] if p)
        if logical_key == CollectionKey.CONSELL_GENERAL:
            exp = payload.get(fields.get("expedient_id", "expedient_id"), "")
            leg = payload.get(fields.get("legislatura", "legislatura"), "")
            return " — ".join(p for p in [f"Exp. {exp}" if exp else "", str(leg)] if p)
        if logical_key == CollectionKey.ESTADISTICA_GOV:
            org = payload.get(fields.get("source_agency", "organisme"), "")
            per = payload.get(fields.get("period", "periode"), "")
            return " — ".join(p for p in [str(org), str(per)] if p)
        if logical_key == CollectionKey.JUSTICIA_TC_TSJ:
            court = (
                payload.get(fields.get("court", "tribunal"))
                or " · ".join(
                    str(v).strip() for v in (payload.get("organ"), payload.get("sala")) if v
                )
            )
            num = (
                payload.get(fields.get("resolution_number", "num_resolucio"))
                or str(payload.get("roj") or "").replace("?", "").strip()
                or payload.get("ecli")
                or ""
            )
            return " — ".join(p for p in [str(court).strip(), str(num).strip()] if p)
        return ""

    def _lexical_overlap_score(self, query: str, doc_text: str) -> float:
        q_tokens = {
            t for t in re.findall(r"[a-z0-9]{3,}", normalize_text(query))
            if t not in {"que", "amb", "per", "dels", "les", "els", "una", "com", "mes", "aquest"}
        }
        if not q_tokens:
            return 0.0
        d_tokens = set(re.findall(r"[a-z0-9]{3,}", normalize_text(doc_text)))
        overlap = len(q_tokens & d_tokens) / len(q_tokens)
        return min(overlap, 1.0)

    def _query_single_collection(
        self,
        logical_key: CollectionKey,
        query_vector: list[float],
        limit: int,
    ) -> list[Any]:
        name = self.get_collection_name(logical_key)
        if not self.collection_exists(name):
            return []
        try:
            # qdrant-client >= 1.12 utilitza `query_points`; mantenim compatibilitat amb `search`
            if hasattr(self.client, "query_points"):
                res = self.client.query_points(
                    collection_name=name,
                    query=query_vector,
                    limit=limit,
                    with_payload=True,
                )
                return list(res.points)
            return list(
                self.client.search(
                    collection_name=name,
                    query_vector=query_vector,
                    limit=limit,
                    with_payload=True,
                )
            )
        except Exception as exc:
            logger.warning("Error cercant a la col·lecció %s: %s", name, exc)
            return []

    def search(
        self,
        query: str,
        collections: list[CollectionKey] | None = None,
        top_k: int = 5,
    ) -> list[EvidenceFragment]:
        """Recupera fragments oficials amb expansió terminològica, reranking cross-encoder i glossari."""
        search_start = now_ns()
        target_collections = collections or list(CollectionKey)
        expanded_query = self.glossary.expand_query(query)
        query_vector = self.embedder.embed(expanded_query)

        per_collection_limit = (
            max(top_k * 3, min(20, max(8, self.settings.rerank_candidates // max(1, len(target_collections)))))
            if self.reranker is not None
            else max(top_k, 5)
        )

        candidates: list[tuple[float, EvidenceFragment]] = []
        seen_quotes: set[str] = set()

        for logical_key in target_collections:
            collection_name = self.get_collection_name(logical_key)
            field_map = self.get_payload_fields(logical_key)
            hits = self._query_single_collection(logical_key, query_vector, limit=per_collection_limit)

            for hit in hits:
                payload: dict[str, Any] = dict(getattr(hit, "payload", None) or {})
                raw_score = float(getattr(hit, "score", 0.0) or 0.0)
                text = self._extract_payload_value(
                    payload,
                    field_map.get("text"),
                    self.fallback_text_fields,
                )
                if not text:
                    continue

                quote_key = normalize_text(text)[:140]
                if quote_key in seen_quotes:
                    continue
                seen_quotes.add(quote_key)

                title = self._extract_payload_value(
                    payload,
                    field_map.get("title"),
                    ["titol", "title", "titol_taula", "titol_sessio", "titol_resolucio", "name"],
                    default="",
                )
                if not title and logical_key == CollectionKey.JUSTICIA_TC_TSJ:
                    organ = str(payload.get("organ") or "").strip()
                    sala = str(payload.get("sala") or "").strip()
                    roj = str(payload.get("roj") or "").replace("?", "").strip()
                    label = " · ".join(x for x in (organ, sala) if x)
                    if roj:
                        label = f"{label} ({roj})" if label else roj
                    title = label or collection_name
                elif not title:
                    title = collection_name
                doc_date = self._extract_payload_value(
                    payload,
                    field_map.get("date"),
                    [
                        "data_publicacio",
                        "data_sessio",
                        "data_resolucio",
                        "data_emissio",
                        "publication_date",
                        "date",
                        "data",
                    ],
                )
                source_url = self._extract_payload_value(
                    payload,
                    field_map.get("source_url"),
                    ["url_oficial", "url", "source_url", "link"],
                )
                table_md = self._extract_payload_value(
                    payload,
                    field_map.get("table_markdown"),
                    ["taula_markdown", "table_markdown"],
                )
                ref_code = self._build_reference_code(logical_key, payload)

                # Puntuació base: similitud vectorial + coincidència lèxica + boost glossari andorrà
                vec_norm = max(0.0, min(1.0, (raw_score + 1.0) / 2.0 if raw_score < 0 else raw_score))
                lexical = self._lexical_overlap_score(query, f"{title} {text} {table_md}")
                glossary_boost = self.glossary.compute_glossary_boost(
                    query, f"{title} {text}", logical_key.value
                )
                combined_score = round(min(1.0, 0.55 * vec_norm + 0.30 * lexical + glossary_boost), 4)

                fragment = EvidenceFragment(
                    evidence_id="",  # s'assigna després d'ordenar
                    collection=logical_key,
                    collection_name=collection_name,
                    title=title,
                    date=doc_date,
                    reference_code=ref_code,
                    exact_quote=text,
                    table_markdown=table_md or None,
                    source_url=source_url,
                    relevance_score=combined_score,
                    glossary_boost=glossary_boost,
                    metadata={k: v for k, v in payload.items() if k not in {field_map.get("text", "text")}},
                )
                candidates.append((combined_score, fragment))

        candidates.sort(key=lambda item: item[0], reverse=True)

        # Cross-encoder reranking (DeepInfra Qwen3-Reranker-4B) amb fallback segur
        if self.reranker is not None and len(candidates) > 1:
            pool = [frag for _, frag in candidates[: max(self.settings.rerank_candidates, top_k * 2)]]
            rerank_start = now_ns()
            rerank_err: str | None = None
            try:
                docs_for_rerank = [
                    f"{frag.title} — {frag.reference_code}\n{frag.exact_quote}"
                    for frag in pool
                ]
                scores = self.reranker.score_documents(query=query, documents=docs_for_rerank)
                reranked: list[tuple[float, EvidenceFragment]] = []
                for frag, r_score in zip(pool, scores):
                    clamped = max(0.0, min(1.0, r_score))
                    final_score = round(min(1.0, 0.88 * clamped + 0.12 * min(1.0, frag.glossary_boost * 4)), 4)
                    frag.relevance_score = final_score
                    frag.metadata["_rerank_score"] = round(clamped, 4)
                    reranked.append((final_score, frag))
                reranked.sort(key=lambda item: item[0], reverse=True)
                candidates = reranked
            except Exception as exc:
                rerank_err = str(exc)
                logger.warning("Reranker DeepInfra no disponible, mantenim ordre base: %s", exc)
            finally:
                emit_phoenix_span(
                    name="qdrant.rerank",
                    span_kind="RERANKER",
                    start_time_ns=rerank_start,
                    end_time_ns=now_ns(),
                    attributes={
                        "reranker.model_name": self.rerank_model,
                        "reranker.provider": self.rerank_provider,
                        "reranker.input_docs": len(pool),
                        "reranker.top_k": top_k,
                        "reranker.top_score": candidates[0][0] if candidates else 0.0,
                    },
                    input_value=query,
                    error=rerank_err,
                    settings=self.settings,
                )

        selected = [frag for _, frag in candidates[:top_k]]
        for idx, frag in enumerate(selected, start=1):
            frag.evidence_id = f"EV-{idx}"

        emit_phoenix_span(
            name="qdrant.retrieve",
            span_kind="RETRIEVER",
            start_time_ns=search_start,
            end_time_ns=now_ns(),
            attributes={
                "retrieval.collections": ",".join(c.value for c in target_collections),
                "retrieval.candidates": len(candidates),
                "retrieval.returned": len(selected),
                "retrieval.top_score": selected[0].relevance_score if selected else 0.0,
            },
            input_value=query,
            output_value="\n".join(f"[{f.evidence_id}] {f.title}" for f in selected),
            settings=self.settings,
        )
        return selected


@lru_cache(maxsize=1)
def get_corpus_store() -> CorpusStore:
    return CorpusStore()
