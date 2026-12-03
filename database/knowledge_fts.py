"""SQLite FTS5 index for product and customer-service knowledge.

The application originally used ``LIKE '%word%'`` with every jieba token
AND-ed together.  That misses many natural-language questions because every
colloquial word has to appear in the document.  This module keeps the same
SQLite database but adds a pre-tokenized FTS5 index:

- documents and queries are segmented with jieba before indexing/matching;
- query terms are OR-ed for recall, and ``bm25()`` ranks the matches;
- the base tables stay authoritative; FTS only stores document ids.

FTS5 is optional.  If the SQLite build does not include it, ``available`` is
False and the caller falls back to the old LIKE search.
"""
from __future__ import annotations

import jieba
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from database.models import CustomerServiceKnowledge, Product, ProductKnowledge
from utils.logger_loguru import get_logger

logger = get_logger("KnowledgeFTS")

SCHEMA_VERSION = "3"
MAX_QUERY_TERMS = 12

# 知识类型 -> FTS kind 列里的单值 token。产品知识（product_info）全局共享，
# 用 shop_id=0 写入，作用域查询不会命中；商品链接沿用历史类型名 product。
_KIND_TOKENS = {
    "product": "link",
    "product_info": "product",
    "customer_service": "customer",
}

# 口语里的高频虚词/疑问词：保留会让 OR 召回命中几乎全部文档，
# 既拖慢 BM25 排序，也把真正相关的文档淹没。
_QUERY_STOPWORDS = frozenset({
    "这个", "那个", "哪个", "什么", "怎么", "怎样", "如何",
    "可以", "能否", "是否", "请问", "一下", "帮我", "想要",
    "需要", "我们", "你们", "他们", "以及", "还是", "就是",
    "这样", "那样", "的话",
})


def _is_content_token(token: str) -> bool:
    """Keep words/CJK characters; drop punctuation-only jieba tokens."""
    return any(ch.isalnum() or "\u4e00" <= ch <= "\u9fff" for ch in token)


class KnowledgeFTS:
    """FTS5 index scoped by shop and knowledge type."""

    def __init__(self, engine: Engine):
        self.engine = engine
        self._session_factory = sessionmaker(bind=engine)
        self.available = False
        self._checked = False
        self._error_logged = False
        self._ensure_schema()

    # ------------------------------------------------------------------
    # Schema / tokenization
    # ------------------------------------------------------------------
    def _ensure_schema(self) -> None:
        try:
            with self.engine.begin() as connection:
                connection.execute(text(
                    "CREATE TABLE IF NOT EXISTS knowledge_fts_meta ("
                    "key TEXT PRIMARY KEY, value TEXT NOT NULL)"
                ))
                version = connection.execute(text(
                    "SELECT value FROM knowledge_fts_meta WHERE key='schema_version'"
                )).scalar()
                if version != SCHEMA_VERSION:
                    connection.execute(text("DROP TABLE IF EXISTS knowledge_fts"))
                    connection.execute(text(
                        "CREATE VIRTUAL TABLE knowledge_fts USING fts5("
                        "title, content, tags, kind, "
                        "knowledge_type UNINDEXED, "
                        "knowledge_id UNINDEXED, "
                        "shop_id UNINDEXED, "
                        "enabled UNINDEXED, "
                        "tokenize='unicode61'"
                        ")"
                    ))
                    connection.execute(
                        text(
                            "INSERT OR REPLACE INTO knowledge_fts_meta "
                            "(key, value) VALUES ('schema_version', :version)"
                        ),
                        {"version": SCHEMA_VERSION},
                    )
            self.available = True
            logger.info("知识库 FTS5 索引已就绪")
        except Exception as exc:
            self.available = False
            logger.warning(
                "SQLite FTS5 不可用，知识检索将回退到 LIKE: "
                f"error_type={type(exc).__name__}"
            )

    @staticmethod
    def _tokenize(value) -> str:
        if value is None:
            return ""
        tokens = []
        for token in jieba.cut_for_search(str(value)):
            token = token.strip()
            if token and _is_content_token(token):
                tokens.append(token)
        return " ".join(tokens)

    @classmethod
    def _query_terms(cls, query: str) -> list[str]:
        terms: list[str] = []
        seen = set()
        for token in jieba.cut_for_search(str(query or "")):
            token = token.strip()
            if len(token) < 2 or not _is_content_token(token):
                continue
            if token in _QUERY_STOPWORDS:
                continue
            if token in seen:
                continue
            seen.add(token)
            terms.append(token)
            if len(terms) >= MAX_QUERY_TERMS:
                break
        return terms

    # ------------------------------------------------------------------
    # Index writes
    # ------------------------------------------------------------------
    @staticmethod
    def _kind_token(knowledge_type: str) -> str:
        return _KIND_TOKENS.get(knowledge_type, "customer")

    @staticmethod
    def _insert(
        session: Session,
        *,
        knowledge_type: str,
        knowledge_id: int,
        shop_id: int,
        title,
        content,
        tags,
        enabled: bool,
    ) -> None:
        session.execute(
            text(
                "INSERT INTO knowledge_fts "
                "(title, content, tags, kind, knowledge_type, knowledge_id, shop_id, enabled) "
                "VALUES (:title, :content, :tags, :kind_token, :kind, :kid, :shop, :enabled)"
            ),
            {
                "title": KnowledgeFTS._tokenize(title),
                "content": KnowledgeFTS._tokenize(content),
                "tags": KnowledgeFTS._tokenize(tags),
                "kind_token": KnowledgeFTS._kind_token(knowledge_type),
                "kind": knowledge_type,
                "kid": int(knowledge_id),
                "shop": int(shop_id),
                "enabled": 1 if enabled else 0,
            },
        )

    @staticmethod
    def _delete(session: Session, knowledge_type: str, knowledge_id: int) -> None:
        session.execute(
            text(
                "DELETE FROM knowledge_fts "
                "WHERE knowledge_type=:kind AND knowledge_id=:kid"
            ),
            {"kind": knowledge_type, "kid": int(knowledge_id)},
        )

    def _log_failure(self, action: str, exc: Exception) -> None:
        # A failed write may leave the index short of base rows.  Let the next
        # search re-run the count check and rebuild instead of serving a stale
        # index for the rest of the process lifetime.
        self._checked = False
        if not self._error_logged:
            logger.warning(
                f"FTS 索引{action}失败，后续检索可回退 LIKE: "
                f"error_type={type(exc).__name__}"
            )
            self._error_logged = True

    def index_product(
        self,
        product_id: int,
        shop_id: int,
        goods_name: str,
        extracted_content: str | None,
        specifications: str | None,
    ) -> None:
        if not self.available:
            return
        content = "\n".join(
            part for part in (extracted_content, specifications) if part
        )
        try:
            with self._session_factory() as session:
                self._delete(session, "product", product_id)
                self._insert(
                    session,
                    knowledge_type="product",
                    knowledge_id=product_id,
                    shop_id=shop_id,
                    title=goods_name,
                    content=content,
                    tags="",
                    enabled=True,
                )
                session.commit()
        except Exception as exc:
            self._log_failure("写入(product)", exc)

    def index_product_info(
        self,
        product_id: int,
        name: str,
        content: str | None,
        aliases: str | None,
        tags: str | None,
        enabled: bool,
    ) -> None:
        """Index a global product row.  shop_id=0 keeps it out of shop scans."""
        if not self.available:
            return
        indexed_content = "\n".join(
            part for part in (content, aliases) if part
        )
        try:
            with self._session_factory() as session:
                self._delete(session, "product_info", product_id)
                self._insert(
                    session,
                    knowledge_type="product_info",
                    knowledge_id=product_id,
                    shop_id=0,
                    title=name,
                    content=indexed_content,
                    tags=tags,
                    enabled=enabled,
                )
                session.commit()
        except Exception as exc:
            self._log_failure("写入(product_info)", exc)

    def index_customer_service(
        self,
        cs_id: int,
        shop_id: int,
        title: str,
        content: str,
        tags: str | None,
        enabled: bool,
        *,
        aliases: str | None = None,
    ) -> None:
        if not self.available:
            return
        indexed_content = "\n".join(
            part for part in (content, aliases) if part
        )
        try:
            with self._session_factory() as session:
                self._delete(session, "customer_service", cs_id)
                self._insert(
                    session,
                    knowledge_type="customer_service",
                    knowledge_id=cs_id,
                    shop_id=shop_id,
                    title=title,
                    content=indexed_content,
                    tags=tags,
                    enabled=enabled,
                )
                session.commit()
        except Exception as exc:
            self._log_failure("写入(customer_service)", exc)

    def delete_product(self, product_id: int) -> None:
        if not self.available:
            return
        try:
            with self._session_factory() as session:
                self._delete(session, "product", product_id)
                session.commit()
        except Exception as exc:
            self._log_failure("删除(product)", exc)

    def delete_product_info(self, product_id: int) -> None:
        if not self.available:
            return
        try:
            with self._session_factory() as session:
                self._delete(session, "product_info", product_id)
                session.commit()
        except Exception as exc:
            self._log_failure("删除(product_info)", exc)

    def delete_customer_service(self, cs_id: int) -> None:
        if not self.available:
            return
        try:
            with self._session_factory() as session:
                self._delete(session, "customer_service", cs_id)
                session.commit()
        except Exception as exc:
            self._log_failure("删除(customer_service)", exc)

    def delete_shop_type(self, shop_id: int, knowledge_type: str) -> None:
        if not self.available:
            return
        try:
            with self._session_factory() as session:
                session.execute(
                    text(
                        "DELETE FROM knowledge_fts "
                        "WHERE shop_id=:shop AND knowledge_type=:kind"
                    ),
                    {"shop": int(shop_id), "kind": knowledge_type},
                )
                session.commit()
        except Exception as exc:
            self._log_failure("删除(shop/type)", exc)

    # ------------------------------------------------------------------
    # Rebuild / consistency
    # ------------------------------------------------------------------
    def _rebuild_all(self) -> None:
        with self._session_factory() as session:
            session.execute(text("DELETE FROM knowledge_fts"))
            for product in session.query(ProductKnowledge).all():
                self._insert(
                    session,
                    knowledge_type="product",
                    knowledge_id=product.id,
                    shop_id=product.shop_id,
                    title=product.goods_name,
                    content="\n".join(
                        part
                        for part in (product.extracted_content, product.specifications)
                        if part
                    ),
                    tags="",
                    enabled=True,
                )
            for cs in session.query(CustomerServiceKnowledge).all():
                self._insert(
                    session,
                    knowledge_type="customer_service",
                    knowledge_id=cs.id,
                    shop_id=cs.shop_id,
                    title=cs.title,
                    content="\n".join(
                        part for part in (cs.content, cs.aliases) if part
                    ),
                    tags=cs.tags,
                    enabled=bool(cs.enabled),
                )
            for product in session.query(Product).all():
                self._insert(
                    session,
                    knowledge_type="product_info",
                    knowledge_id=product.id,
                    shop_id=0,
                    title=product.name,
                    content="\n".join(
                        part
                        for part in (product.content, product.aliases)
                        if part
                    ),
                    tags=product.tags,
                    enabled=bool(product.enabled),
                )
            session.commit()
        logger.info("知识库 FTS5 全量索引重建完成")

    def rebuild_shop(self, shop_id: int) -> None:
        """Rebuild one shop (used after bulk imports)."""
        if not self.available:
            return
        try:
            with self._session_factory() as session:
                session.execute(
                    text("DELETE FROM knowledge_fts WHERE shop_id=:shop"),
                    {"shop": int(shop_id)},
                )
                for product in session.query(ProductKnowledge).filter(
                    ProductKnowledge.shop_id == shop_id
                ).all():
                    self._insert(
                        session,
                        knowledge_type="product",
                        knowledge_id=product.id,
                        shop_id=product.shop_id,
                        title=product.goods_name,
                        content="\n".join(
                            part
                            for part in (
                                product.extracted_content,
                                product.specifications,
                            )
                            if part
                        ),
                        tags="",
                        enabled=True,
                    )
                for cs in session.query(CustomerServiceKnowledge).filter(
                    CustomerServiceKnowledge.shop_id == shop_id
                ).all():
                    self._insert(
                        session,
                        knowledge_type="customer_service",
                        knowledge_id=cs.id,
                        shop_id=cs.shop_id,
                        title=cs.title,
                        content="\n".join(
                            part for part in (cs.content, cs.aliases) if part
                        ),
                        tags=cs.tags,
                        enabled=bool(cs.enabled),
                    )
                session.commit()
        except Exception as exc:
            self._log_failure("重建(shop)", exc)

    def ensure_index(self) -> None:
        """Build a missing index once; hooks keep it current afterwards."""
        if not self.available or self._checked:
            return
        self._checked = True
        try:
            with self._session_factory() as session:
                fts_count = int(session.execute(
                    text("SELECT COUNT(*) FROM knowledge_fts")
                ).scalar() or 0)
                product_count = session.query(ProductKnowledge).count()
                info_count = session.query(Product).count()
                cs_count = session.query(CustomerServiceKnowledge).count()
            if fts_count != product_count + info_count + cs_count:
                self._rebuild_all()
        except Exception as exc:
            self._checked = False
            self._log_failure("检查", exc)

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------
    def _run_match(
        self,
        shop_id: int,
        match: str,
        limit: int,
        knowledge_type: str,
    ) -> list[int] | None:
        kind_token = self._kind_token(knowledge_type)
        match = f"kind:{kind_token} AND ({match})"
        sql = (
            "SELECT knowledge_id FROM knowledge_fts "
            "WHERE knowledge_fts MATCH :match "
            "AND shop_id=:shop AND knowledge_type=:kind "
        )
        params = {
            "match": match,
            "shop": int(shop_id),
            "kind": knowledge_type,
            "limit": int(limit),
        }
        if knowledge_type == "customer_service":
            sql += "AND enabled=1 "
        sql += (
            "ORDER BY bm25(knowledge_fts, 5.0, 1.0, 2.0, 0.0) "
            "LIMIT :limit"
        )
        try:
            with self._session_factory() as session:
                return [
                    int(row[0])
                    for row in session.execute(text(sql), params).fetchall()
                ]
        except Exception as exc:
            self._log_failure("查询", exc)
            return None

    def search(
        self,
        shop_id: int,
        query: str,
        limit: int,
        knowledge_type: str,
    ) -> list[int] | None:
        """Return ranked ids, or None when FTS is unavailable/failed.

        Try the precise AND match first: a rare term (order number, product
        name) keeps the candidate set tiny.  Only relax to OR when AND finds
        nothing, which preserves natural-language recall without forcing BM25
        to rank tens of thousands of common-word matches.
        """
        if not self.available:
            return None
        terms = self._query_terms(query)
        if not terms:
            return None

        quoted = [
            f'"{term.replace(chr(34), chr(34) * 2)}"' for term in terms
        ]
        ids = self._run_match(
            shop_id, " AND ".join(quoted), limit, knowledge_type
        )
        if ids or len(terms) == 1:
            return ids
        return self._run_match(
            shop_id, " OR ".join(quoted), limit, knowledge_type
        )

    def _run_global_match(
        self,
        match: str,
        limit: int,
        knowledge_type: str,
    ) -> list[int] | None:
        match = f"kind:{self._kind_token(knowledge_type)} AND ({match})"
        sql = (
            "SELECT knowledge_id FROM knowledge_fts "
            "WHERE knowledge_fts MATCH :match "
            "AND knowledge_type=:kind AND enabled=1 "
            "ORDER BY bm25(knowledge_fts, 5.0, 1.0, 2.0, 0.0) "
            "LIMIT :limit"
        )
        try:
            with self._session_factory() as session:
                return [
                    int(row[0])
                    for row in session.execute(
                        text(sql),
                        {
                            "match": match,
                            "kind": knowledge_type,
                            "limit": int(limit),
                        },
                    ).fetchall()
                ]
        except Exception as exc:
            self._log_failure("查询(global)", exc)
            return None

    def search_global(
        self,
        query: str,
        limit: int,
        knowledge_type: str = "product_info",
        allowed_ids: set[int] | None = None,
    ) -> list[int] | None:
        """Search a global type (product knowledge), optionally by id allowlist.

        Products are not shop-scoped; callers pass the ids bound to the current
        shop.  The allowlist is applied after ranking, so the fetch size is
        widened to avoid returning fewer than ``limit`` rows.
        """
        if not self.available:
            return None
        terms = self._query_terms(query)
        if not terms:
            return None
        if allowed_ids is not None and not allowed_ids:
            return []

        quoted = [
            f'"{term.replace(chr(34), chr(34) * 2)}"' for term in terms
        ]
        fetch_limit = int(limit)
        if allowed_ids is not None:
            fetch_limit = max(int(limit) * 10, 50)

        ids = self._run_global_match(
            " AND ".join(quoted), fetch_limit, knowledge_type
        )
        if not ids and len(terms) > 1:
            ids = self._run_global_match(
                " OR ".join(quoted), fetch_limit, knowledge_type
            )
        if ids is None:
            return None
        if allowed_ids is not None:
            allowed = {int(value) for value in allowed_ids}
            ids = [item for item in ids if item in allowed]
        return ids[: int(limit)]


__all__ = ["KnowledgeFTS"]
