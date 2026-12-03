"""Knowledge chunking, embedding and sqlite-vec indexing.

Indexing is deliberately decoupled from the source CRUD path: source tables are
committed first, then a single background worker chunks and embeds the changed
row.  The index is derived data, so an embedding failure never rolls back the
user's knowledge.
"""
from __future__ import annotations

import hashlib
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from database.knowledge_vector_store import KnowledgeVectorStore
from database.models import (
    CustomerServiceKnowledge,
    KnowledgeChunk,
    Product,
    ProductKnowledge,
)
from utils.logger_loguru import get_logger

logger = get_logger("KnowledgeIndex")

MAX_CHUNK_CHARS = 700
CHUNK_OVERLAP = 80
MAX_EMBED_BATCH = 64


def _split_long_text(text: str, max_chars: int = MAX_CHUNK_CHARS) -> List[str]:
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    parts: List[str] = []
    current = ""
    for paragraph in text.split("\n\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        candidate = f"{current}\n\n{paragraph}".strip() if current else paragraph
        if len(candidate) <= max_chars:
            current = candidate
            continue
        if current:
            parts.append(current)
        if len(paragraph) <= max_chars:
            current = paragraph
            continue
        # Long paragraph: split on sentence punctuation; hard-wrap sentences
        # that still exceed the chunk budget.
        sentence = ""
        for piece in re.split(r"(?<=[。！？；;\n])", paragraph):
            if not piece:
                continue
            if len(sentence) + len(piece) <= max_chars:
                sentence += piece
                continue
            if sentence.strip():
                parts.append(sentence.strip())
            sentence = piece
            while len(sentence) > max_chars:
                parts.append(sentence[:max_chars].strip())
                sentence = sentence[max_chars:]
        if sentence.strip():
            parts.append(sentence.strip())
        current = ""
    if current.strip():
        parts.append(current.strip())

    # Add overlap so a boundary sentence remains retrievable from both sides.
    if len(parts) <= 1:
        return parts
    overlapped = [parts[0]]
    for part in parts[1:]:
        prefix = overlapped[-1][-CHUNK_OVERLAP:]
        overlapped.append(f"{prefix}{part}".strip())
    return overlapped


def chunk_customer_service(
    title: str,
    content: str,
    aliases: Optional[str] = None,
) -> List[str]:
    """Build one or more chunks from a Q&A row."""
    body = "\n".join(
        part for part in (content, aliases) if part and str(part).strip()
    )
    return [
        f"{title}\n{part}".strip()
        for part in _split_long_text(body)
        if part.strip()
    ]


def chunk_product(product: ProductKnowledge) -> List[str]:
    body_parts = [
        product.goods_name,
        f"价格：{product.price}" if product.price else "",
        product.specifications or "",
        product.extracted_content or "",
    ]
    body = "\n".join(part for part in body_parts if part)
    return _split_long_text(body)


def chunk_product_info(product: Product) -> List[str]:
    """Build chunks from a global product's curated knowledge."""
    body_parts = [
        product.name,
        product.aliases or "",
        product.category or "",
        product.tags or "",
        product.content or "",
    ]
    body = "\n".join(part for part in body_parts if part)
    return _split_long_text(body)


class KnowledgeIndexService:
    """Chunk + embed source knowledge into sqlite-vec."""

    def __init__(
        self,
        engine,
        session_factory: sessionmaker,
        *,
        config_getter: Optional[Callable[[], Dict[str, Any]]] = None,
        client_factory: Optional[Callable[[Dict[str, Any]], Any]] = None,
    ):
        self.engine = engine
        self._session_factory = session_factory
        self._config_getter = config_getter or self._default_config
        if client_factory is None:
            from utils.embedding_provider import create_embedding_client

            client_factory = create_embedding_client
        self._client_factory = client_factory
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="kb-index"
        )
        self._lock = threading.RLock()
        self._vector_store: Optional[KnowledgeVectorStore] = None
        self._vector_key = None

    @staticmethod
    def _default_config() -> Dict[str, Any]:
        from config import config

        return dict(config.get("embedding", {}) or {})

    def close(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _embedding_config(self) -> Dict[str, Any]:
        return dict(self._config_getter() or {})

    def is_enabled(self) -> bool:
        return self._enabled()

    def search_vectors(
        self,
        shop_id: int,
        query: str,
        limit_per_type: int = 20,
        product_ids: Optional[set[int]] = None,
    ) -> Dict[str, List[int]]:
        """Return source ids ordered by best chunk distance, per type.

        Query embedding is done once and reused for links, customer service
        and global products.  ``product_ids`` limits product hits to the
        products bound to the current shop.  Any provider/vector failure
        returns an empty mapping so the caller can fall back to FTS.
        """
        config = self._embedding_config()
        if not self._enabled():
            return {}
        store = self._vector_store_for_config(config)
        if store is None or not store.available:
            return {}
        try:
            client = self._client(config)
            vectors, usage = client.embed_texts([query])
            if not vectors:
                return {}
            query_vector = vectors[0]
            logger.info(
                "knowledge vector query: "
                f"tokens={usage.get('total_tokens', 0)}"
            )
        except Exception as exc:
            logger.warning(
                "query embedding failed; falling back to FTS: "
                f"error_type={type(exc).__name__}"
            )
            return {}

        result: Dict[str, List[int]] = {}
        for knowledge_type in ("product", "customer_service", "product_info"):
            if knowledge_type == "product_info" and product_ids is None:
                result[knowledge_type] = []
                continue
            try:
                if knowledge_type == "product_info":
                    rows = store.search_global(
                        knowledge_type,
                        query_vector,
                        max(int(limit_per_type) * 5, 50),
                    )
                else:
                    rows = store.search(
                        shop_id, knowledge_type, query_vector, limit_per_type
                    )
            except Exception as exc:
                logger.warning(
                    "vector search failed; falling back to FTS: "
                    f"type={knowledge_type} error_type={type(exc).__name__}"
                )
                continue
            if not rows:
                result[knowledge_type] = []
                continue
            chunk_ids = [chunk_id for chunk_id, _ in rows]
            with self._session_factory() as session:
                chunks = session.scalars(
                    select(KnowledgeChunk).where(
                        KnowledgeChunk.id.in_(chunk_ids)
                    )
                ).all()
            by_id = {chunk.id: chunk for chunk in chunks}
            best: Dict[int, float] = {}
            for chunk_id, distance in rows:
                chunk = by_id.get(chunk_id)
                if chunk is None:
                    continue
                current = best.get(chunk.knowledge_id)
                if current is None or distance < current:
                    best[chunk.knowledge_id] = distance
            if knowledge_type == "product_info":
                allowed = {int(value) for value in product_ids or set()}
                best = {
                    source_id: distance
                    for source_id, distance in best.items()
                    if source_id in allowed
                }
            result[knowledge_type] = [
                source_id
                for source_id, _ in sorted(
                    best.items(), key=lambda item: item[1]
                )[: int(limit_per_type)]
            ]
        return result

    def _enabled(self) -> bool:
        config = self._embedding_config()
        return bool(config.get("enabled")) and bool(config.get("api_key"))

    def _vector_store_for_config(
        self, config: Dict[str, Any]
    ) -> Optional[KnowledgeVectorStore]:
        model = str(config.get("model_name") or "embedding-3")
        dimensions = int(config.get("dimensions") or 1024)
        key = (model, dimensions)
        if self._vector_store is None or self._vector_key != key:
            try:
                self._vector_store = KnowledgeVectorStore(
                    self.engine, model, dimensions
                )
                self._vector_key = key
            except Exception as exc:
                logger.warning(
                    "向量索引初始化失败: "
                    f"error_type={type(exc).__name__}"
                )
                self._vector_store = None
        return self._vector_store

    def _client(self, config: Dict[str, Any]):
        return self._client_factory(config)

    # ------------------------------------------------------------------
    # Public async hooks
    # ------------------------------------------------------------------
    def submit_customer_service(self, cs_id: int) -> None:
        if not self._enabled():
            return
        self._executor.submit(self._guard, self.index_customer_service, cs_id)

    def submit_product(self, product_id: int) -> None:
        if not self._enabled():
            return
        self._executor.submit(self._guard, self.index_product, product_id)

    def submit_product_info(self, product_id: int) -> None:
        if not self._enabled():
            return
        self._executor.submit(
            self._guard, self.index_product_info, product_id
        )

    def submit_delete_customer_service(self, cs_id: int) -> None:
        # Deletion must clean derived data even if embedding is currently off.
        self._executor.submit(self._guard, self.delete_customer_service, cs_id)

    def submit_delete_product(self, product_id: int) -> None:
        self._executor.submit(self._guard, self.delete_product, product_id)

    def submit_delete_product_info(self, product_id: int) -> None:
        self._executor.submit(
            self._guard, self.delete_product_info, product_id
        )

    def submit_rebuild_shop(self, shop_id: int) -> None:
        if not self._enabled():
            return
        self._executor.submit(self._guard, self.rebuild_shop, shop_id)

    def submit_rebuild_all(self) -> None:
        if not self._enabled():
            return
        self._executor.submit(self._guard, self.rebuild_all)

    def _guard(self, func, *args) -> None:
        try:
            func(*args)
        except Exception as exc:
            logger.error(
                "knowledge indexing job failed: "
                f"function={getattr(func, '__name__', 'unknown')} "
                f"error_type={type(exc).__name__}"
            )

    # ------------------------------------------------------------------
    # Synchronous indexing
    # ------------------------------------------------------------------
    def _delete_chunks(
        self, session: Session, knowledge_type: str, knowledge_id: int
    ) -> List[int]:
        chunks = session.scalars(
            select(KnowledgeChunk).where(
                KnowledgeChunk.knowledge_type == knowledge_type,
                KnowledgeChunk.knowledge_id == int(knowledge_id),
            )
        ).all()
        ids = [chunk.id for chunk in chunks]
        for chunk in chunks:
            session.delete(chunk)
        return ids

    def _index_source(
        self,
        *,
        knowledge_type: str,
        knowledge_id: int,
        shop_id: Optional[int],
        title: str,
        chunk_texts: List[str],
        tags: Optional[str],
        enabled: bool,
        client,
        store: KnowledgeVectorStore,
    ) -> bool:
        # Phase 1: delete old chunks and commit before touching the vec table.
        with self._session_factory() as session:
            old_ids = self._delete_chunks(
                session, knowledge_type, knowledge_id
            )
            session.commit()
        if old_ids:
            store.delete_chunks(old_ids)

        if not enabled or not chunk_texts:
            return True

        # Phase 2: persist chunk rows and commit; no open write transaction
        # while the embedding HTTP request runs.
        with self._session_factory() as session:
            chunks = [
                KnowledgeChunk(
                    knowledge_type=knowledge_type,
                    knowledge_id=int(knowledge_id),
                    shop_id=int(shop_id) if shop_id is not None else None,
                    chunk_index=index,
                    title=title,
                    content=text,
                    tags=tags,
                    enabled=True,
                    content_hash=hashlib.sha256(
                        text.encode("utf-8")
                    ).hexdigest(),
                    embedding_model=getattr(client, "model_name", None),
                    embedding_dim=getattr(client, "dimensions", None),
                    status="pending",
                )
                for index, text in enumerate(chunk_texts)
            ]
            session.add_all(chunks)
            session.flush()
            entries = [
                {
                    "id": chunk.id,
                    "content": chunk.content,
                    "shop_id": chunk.shop_id or 0,
                    "knowledge_type": chunk.knowledge_type,
                }
                for chunk in chunks
            ]
            session.commit()

        # Phase 3: embed without holding a SQLite write transaction.
        try:
            vectors: List[List[float]] = []
            for start in range(0, len(entries), MAX_EMBED_BATCH):
                batch = entries[start:start + MAX_EMBED_BATCH]
                batch_vectors, usage = client.embed_texts(
                    [item["content"] for item in batch]
                )
                if len(batch_vectors) != len(batch):
                    raise ValueError("embedding count mismatch")
                vectors.extend(batch_vectors)
                logger.info(
                    f"knowledge chunks embedded: count={len(batch)} "
                    f"tokens={usage.get('total_tokens', 0)}"
                )
        except Exception as exc:
            with self._session_factory() as session:
                session.execute(
                    KnowledgeChunk.__table__.update()
                    .where(
                        KnowledgeChunk.id.in_(
                            [item["id"] for item in entries]
                        )
                    )
                    .values(status="failed")
                )
                session.commit()
            logger.warning(
                "knowledge embedding failed: "
                f"type={knowledge_type} id={knowledge_id} "
                f"error_type={type(exc).__name__}"
            )
            return False

        # Phase 4: mark indexed, then write vectors (separate sqlite-vec
        # connection, after the chunk transaction has committed).
        with self._session_factory() as session:
            for entry, vector in zip(entries, vectors):
                chunk = session.get(KnowledgeChunk, entry["id"])
                if chunk is None:
                    continue
                chunk.status = "indexed"
                chunk.embedding_model = getattr(client, "model_name", None)
                chunk.embedding_dim = len(vector)
            session.commit()

        try:
            for entry, vector in zip(entries, vectors):
                store.upsert(
                    entry["id"],
                    entry["shop_id"],
                    entry["knowledge_type"],
                    vector,
                )
        except Exception as exc:
            logger.warning(
                "向量写入失败: "
                f"type={knowledge_type} id={knowledge_id} "
                f"error_type={type(exc).__name__}"
            )
            return False
        return True

    def index_customer_service(self, cs_id: int, client=None) -> bool:
        with self._lock:
            config = self._embedding_config()
            store = self._vector_store_for_config(config)
            if store is None or not store.available:
                return False
            client = client or self._client(config)
            with self._session_factory() as session:
                source = session.get(CustomerServiceKnowledge, int(cs_id))
                if source is None:
                    return False
                chunk_texts = chunk_customer_service(
                    source.title, source.content, source.aliases
                )
                return self._index_source(
                    knowledge_type="customer_service",
                    knowledge_id=source.id,
                    shop_id=source.shop_id,
                    title=source.title,
                    chunk_texts=chunk_texts,
                    tags=source.tags,
                    enabled=bool(source.enabled),
                    client=client,
                    store=store,
                )

    def index_product(self, product_id: int, client=None) -> bool:
        with self._lock:
            config = self._embedding_config()
            store = self._vector_store_for_config(config)
            if store is None or not store.available:
                return False
            client = client or self._client(config)
            with self._session_factory() as session:
                source = session.get(ProductKnowledge, int(product_id))
                if source is None:
                    return False
                return self._index_source(
                    knowledge_type="product",
                    knowledge_id=source.id,
                    shop_id=source.shop_id,
                    title=source.goods_name,
                    chunk_texts=chunk_product(source),
                    tags=None,
                    enabled=True,
                    client=client,
                    store=store,
                )

    def index_product_info(self, product_id: int, client=None) -> bool:
        with self._lock:
            config = self._embedding_config()
            store = self._vector_store_for_config(config)
            if store is None or not store.available:
                return False
            client = client or self._client(config)
            with self._session_factory() as session:
                source = session.get(Product, int(product_id))
                if source is None:
                    return False
                return self._index_source(
                    knowledge_type="product_info",
                    knowledge_id=source.id,
                    shop_id=None,
                    title=source.name,
                    chunk_texts=chunk_product_info(source),
                    tags=source.tags,
                    enabled=bool(source.enabled),
                    client=client,
                    store=store,
                )

    def delete_customer_service(self, cs_id: int) -> None:
        with self._lock:
            with self._session_factory() as session:
                ids = self._delete_chunks(session, "customer_service", cs_id)
                session.commit()
            if ids and self._vector_store is not None:
                self._vector_store.delete_chunks(ids)

    def delete_product(self, product_id: int) -> None:
        with self._lock:
            with self._session_factory() as session:
                ids = self._delete_chunks(session, "product", product_id)
                session.commit()
            if ids and self._vector_store is not None:
                self._vector_store.delete_chunks(ids)

    def delete_product_info(self, product_id: int) -> None:
        with self._lock:
            with self._session_factory() as session:
                ids = self._delete_chunks(session, "product_info", product_id)
                session.commit()
            if ids and self._vector_store is not None:
                self._vector_store.delete_chunks(ids)

    def delete_shop_type(self, shop_id: int, knowledge_type: str) -> None:
        with self._lock:
            with self._session_factory() as session:
                chunks = session.scalars(
                    select(KnowledgeChunk).where(
                        KnowledgeChunk.shop_id == int(shop_id),
                        KnowledgeChunk.knowledge_type == knowledge_type,
                    )
                ).all()
                ids = [chunk.id for chunk in chunks]
                for chunk in chunks:
                    session.delete(chunk)
                session.commit()
            if ids and self._vector_store is not None:
                self._vector_store.delete_chunks(ids)

    def _clear_all_chunks(self) -> None:
        with self._session_factory() as session:
            chunks = session.scalars(select(KnowledgeChunk)).all()
            ids = [chunk.id for chunk in chunks]
            for chunk in chunks:
                session.delete(chunk)
            session.commit()
        if ids and self._vector_store is not None:
            self._vector_store.delete_chunks(ids)

    def rebuild_shop(self, shop_id: int) -> None:
        self.delete_shop_type(shop_id, "customer_service")
        self.delete_shop_type(shop_id, "product")
        with self._session_factory() as session:
            cs_ids = [
                row[0]
                for row in session.execute(
                    select(CustomerServiceKnowledge.id).where(
                        CustomerServiceKnowledge.shop_id == int(shop_id)
                    )
                ).fetchall()
            ]
            product_ids = [
                row[0]
                for row in session.execute(
                    select(ProductKnowledge.id).where(
                        ProductKnowledge.shop_id == int(shop_id)
                    )
                ).fetchall()
            ]
        for cs_id in cs_ids:
            self.index_customer_service(cs_id)
        for product_id in product_ids:
            self.index_product(product_id)

    def rebuild_all(self) -> None:
        self._clear_all_chunks()
        with self._session_factory() as session:
            cs_ids = [
                row[0]
                for row in session.execute(
                    select(CustomerServiceKnowledge.id)
                ).fetchall()
            ]
            product_ids = [
                row[0]
                for row in session.execute(select(ProductKnowledge.id)).fetchall()
            ]
            product_info_ids = [
                row[0]
                for row in session.execute(select(Product.id)).fetchall()
            ]
        for cs_id in cs_ids:
            self.index_customer_service(cs_id)
        for product_id in product_ids:
            self.index_product(product_id)
        for product_id in product_info_ids:
            self.index_product_info(product_id)

    def status_counts(self) -> Dict[str, int]:
        with self._session_factory() as session:
            rows = session.execute(
                select(KnowledgeChunk.status)
            ).fetchall()
        counts: Dict[str, int] = {}
        for (status,) in rows:
            key = status or "unknown"
            counts[key] = counts.get(key, 0) + 1
        return counts


__all__ = [
    "KnowledgeIndexService",
    "chunk_customer_service",
    "chunk_product",
    "chunk_product_info",
]
