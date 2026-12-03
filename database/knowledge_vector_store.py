"""sqlite-vec backed vector index for knowledge chunks.

The normal SQLite tables remain authoritative.  This module owns only the
``knowledge_vectors`` virtual table and the model/dimension metadata needed to
recreate it when the embedding profile changes.
"""
from __future__ import annotations

import sqlite3
import struct
from pathlib import Path
from typing import Iterable, List, Sequence, Tuple

from sqlalchemy.engine import Engine

from utils.logger_loguru import get_logger

logger = get_logger("KnowledgeVectorStore")

META_TABLE = "knowledge_vector_meta"
VECTOR_TABLE = "knowledge_vectors"


class KnowledgeVectorStore:
    def __init__(self, engine: Engine, model_name: str, dimensions: int):
        self.model_name = str(model_name or "")
        self.dimensions = int(dimensions)
        self.path = self._database_path(engine)
        self.available = False
        self._ensure_schema()

    @staticmethod
    def _database_path(engine: Engine) -> str:
        database = getattr(getattr(engine, "url", None), "database", None)
        if not database or database == ":memory:":
            raise ValueError("sqlite-vec requires a file-backed SQLite database")
        return str(Path(database))

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.enable_load_extension(True)
        import sqlite_vec

        sqlite_vec.load(connection)
        connection.enable_load_extension(False)
        return connection

    def _ensure_schema(self) -> None:
        try:
            connection = self._connect()
            try:
                connection.execute(
                    f"CREATE TABLE IF NOT EXISTS {META_TABLE} "
                    "(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
                )
                current_model = connection.execute(
                    f"SELECT value FROM {META_TABLE} WHERE key='model'"
                ).fetchone()
                current_dim = connection.execute(
                    f"SELECT value FROM {META_TABLE} WHERE key='dimensions'"
                ).fetchone()
                expected_model = (self.model_name,)
                expected_dim = (str(self.dimensions),)
                if current_model != expected_model or current_dim != expected_dim:
                    connection.execute(f"DROP TABLE IF EXISTS {VECTOR_TABLE}")
                    connection.execute(
                        f"DELETE FROM {META_TABLE} WHERE key IN ('model','dimensions')"
                    )
                    connection.executemany(
                        f"INSERT INTO {META_TABLE} (key, value) VALUES (?, ?)",
                        [
                            ("model", self.model_name),
                            ("dimensions", str(self.dimensions)),
                        ],
                    )
                connection.execute(
                    f"CREATE VIRTUAL TABLE IF NOT EXISTS {VECTOR_TABLE} USING vec0("
                    "shop_id INTEGER, "
                    "knowledge_type TEXT, "
                    f"embedding float[{self.dimensions}]"
                    ")"
                )
                connection.commit()
                self.available = True
                logger.info(
                    "向量索引已就绪: "
                    f"model={self.model_name} dimensions={self.dimensions}"
                )
            finally:
                connection.close()
        except Exception as exc:
            self.available = False
            logger.warning(
                "sqlite-vec 不可用，语义检索将不可用: "
                f"error_type={type(exc).__name__}"
            )

    def _serialize(self, vector: Sequence[float]) -> bytes:
        values = [float(value) for value in vector]
        if len(values) != self.dimensions:
            raise ValueError(
                f"vector dimension {len(values)} != {self.dimensions}"
            )
        return struct.pack(f"{self.dimensions}f", *values)

    def upsert(
        self,
        chunk_id: int,
        shop_id: int,
        knowledge_type: str,
        vector: Sequence[float],
    ) -> None:
        if not self.available:
            return
        payload = self._serialize(vector)
        connection = self._connect()
        try:
            connection.execute(
                f"DELETE FROM {VECTOR_TABLE} WHERE rowid=?",
                (int(chunk_id),),
            )
            connection.execute(
                f"INSERT INTO {VECTOR_TABLE} "
                "(rowid, shop_id, knowledge_type, embedding) "
                "VALUES (?, ?, ?, ?)",
                (int(chunk_id), int(shop_id), knowledge_type, payload),
            )
            connection.commit()
        finally:
            connection.close()

    def delete_chunks(self, chunk_ids: Iterable[int]) -> None:
        if not self.available:
            return
        ids = [int(value) for value in chunk_ids]
        if not ids:
            return
        connection = self._connect()
        try:
            connection.executemany(
                f"DELETE FROM {VECTOR_TABLE} WHERE rowid=?",
                [(value,) for value in ids],
            )
            connection.commit()
        finally:
            connection.close()

    def search(
        self,
        shop_id: int,
        knowledge_type: str,
        vector: Sequence[float],
        limit: int,
    ) -> List[Tuple[int, float]]:
        if not self.available:
            return []
        payload = self._serialize(vector)
        k = max(1, int(limit))
        connection = self._connect()
        try:
            rows = connection.execute(
                f"SELECT rowid, distance FROM {VECTOR_TABLE} "
                "WHERE embedding MATCH ? AND k = ? "
                "AND shop_id = ? AND knowledge_type = ?",
                (payload, k, int(shop_id), knowledge_type),
            ).fetchall()
            return [(int(row[0]), float(row[1])) for row in rows]
        finally:
            connection.close()

    def search_global(
        self,
        knowledge_type: str,
        vector: Sequence[float],
        limit: int,
    ) -> List[Tuple[int, float]]:
        """Search one type across all shops (used for global products)."""
        if not self.available:
            return []
        payload = self._serialize(vector)
        k = max(1, int(limit))
        connection = self._connect()
        try:
            rows = connection.execute(
                f"SELECT rowid, distance FROM {VECTOR_TABLE} "
                "WHERE embedding MATCH ? AND k = ? AND knowledge_type = ?",
                (payload, k, knowledge_type),
            ).fetchall()
            return [(int(row[0]), float(row[1])) for row in rows]
        finally:
            connection.close()


__all__ = ["KnowledgeVectorStore"]
