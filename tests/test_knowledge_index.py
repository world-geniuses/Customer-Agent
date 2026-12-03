"""Chunking and sqlite-vec indexing tests with a fake embedding provider."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from database.knowledge_index import (
    KnowledgeIndexService,
    chunk_customer_service,
)
from database.knowledge_service import KnowledgeService
from database.models import Base, Channel, CustomerServiceKnowledge, KnowledgeChunk, Shop


class FakeEmbeddingClient:
    model_name = "fake-embedding"
    dimensions = 8

    def embed_texts(self, texts):
        vectors = []
        for text in texts:
            seed = sum(ord(char) for char in text) % 7
            vectors.append([float(seed + index) for index in range(self.dimensions)])
        return vectors, {"total_tokens": len(texts) * 4}


class KnowledgeIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.engine = create_engine(f"sqlite:///{Path(self.tmp.name) / 'kb.db'}")
        self.addCleanup(self.engine.dispose)
        self.sessions = sessionmaker(bind=self.engine)
        Base.metadata.create_all(self.engine)
        with self.sessions() as session:
            session.add(Channel(id=1, channel_name="pinduoduo"))
            session.flush()
            session.add(Shop(id=1, channel_id=1, shop_id="s1", shop_name="店"))
            session.commit()

    def _service(self):
        with mock.patch(
            "database.knowledge_service.db_manager",
            SimpleNamespace(Session=self.sessions, engine=self.engine),
        ):
            return KnowledgeService()

    def test_chunking_keeps_short_qa_together_and_splits_long_text(self):
        short = chunk_customer_service("退货地址", "请寄回售后地址")
        self.assertEqual(len(short), 1)
        self.assertIn("退货地址", short[0])

        long_text = "第一段。" * 300
        chunks = chunk_customer_service("售后说明", long_text)
        self.assertGreater(len(chunks), 1)

    def test_index_customer_service_creates_chunks_and_vectors(self):
        service = self._service()
        cs = service.add_customer_service(1, "退货地址", "请寄回售后地址")
        indexer = KnowledgeIndexService(
            self.engine,
            self.sessions,
            config_getter=lambda: {
                "enabled": True,
                "api_key": "test",
                "model_name": "fake-embedding",
                "dimensions": 8,
            },
            client_factory=lambda config: FakeEmbeddingClient(),
        )
        self.addCleanup(indexer.close)

        self.assertTrue(indexer.index_customer_service(cs.id, FakeEmbeddingClient()))

        with self.sessions() as session:
            chunks = session.scalars(
                select(KnowledgeChunk).where(
                    KnowledgeChunk.knowledge_type == "customer_service",
                    KnowledgeChunk.knowledge_id == cs.id,
                )
            ).all()
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].status, "indexed")
        self.assertEqual(chunks[0].embedding_dim, 8)

        store = indexer._vector_store
        self.assertIsNotNone(store)
        results = store.search(1, "customer_service", [1.0] * 8, 5)
        self.assertEqual(results[0][0], chunks[0].id)

    def test_product_info_indexes_globally_and_respects_allowlist(self):
        service = self._service()
        product = service.create_product_info(
            name="敏感肌修护面霜", content="适合敏感肌，修护屏障"
        )
        indexer = KnowledgeIndexService(
            self.engine,
            self.sessions,
            config_getter=lambda: {
                "enabled": True,
                "api_key": "test",
                "model_name": "fake-embedding",
                "dimensions": 8,
            },
            client_factory=lambda config: FakeEmbeddingClient(),
        )
        self.addCleanup(indexer.close)

        self.assertTrue(
            indexer.index_product_info(product.id, FakeEmbeddingClient())
        )

        with self.sessions() as session:
            chunk = session.scalars(
                select(KnowledgeChunk).where(
                    KnowledgeChunk.knowledge_type == "product_info",
                    KnowledgeChunk.knowledge_id == product.id,
                )
            ).first()
        self.assertIsNotNone(chunk)
        self.assertIsNone(chunk.shop_id)
        self.assertEqual(chunk.status, "indexed")

        hit = indexer.search_vectors(
            1, "敏感肌面霜", 5, product_ids={product.id}
        )
        self.assertEqual(hit["product_info"], [product.id])

        miss = indexer.search_vectors(
            1, "敏感肌面霜", 5, product_ids=set()
        )
        self.assertEqual(miss["product_info"], [])

    def test_delete_source_removes_chunks_and_vectors(self):
        service = self._service()
        cs = service.add_customer_service(1, "退货地址", "请寄回售后地址")
        indexer = KnowledgeIndexService(
            self.engine,
            self.sessions,
            config_getter=lambda: {
                "enabled": True,
                "api_key": "test",
                "model_name": "fake-embedding",
                "dimensions": 8,
            },
            client_factory=lambda config: FakeEmbeddingClient(),
        )
        self.addCleanup(indexer.close)
        indexer.index_customer_service(cs.id, FakeEmbeddingClient())

        indexer.delete_customer_service(cs.id)

        with self.sessions() as session:
            count = session.query(KnowledgeChunk).filter(
                KnowledgeChunk.knowledge_type == "customer_service",
                KnowledgeChunk.knowledge_id == cs.id,
            ).count()
        self.assertEqual(count, 0)
        self.assertEqual(
            indexer._vector_store.search(1, "customer_service", [1.0] * 8, 5),
            [],
        )


if __name__ == "__main__":
    unittest.main()
