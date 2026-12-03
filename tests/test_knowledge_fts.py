"""FTS5 knowledge retrieval tests (no network, temporary SQLite only)."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database.knowledge_service import KnowledgeService
from database.models import (
    Base,
    Channel,
    ProductKnowledge,
    Shop,
)


class KnowledgeFTSTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.engine = create_engine(f"sqlite:///{Path(self.tmp.name) / 'kb.db'}")
        self.addCleanup(self.engine.dispose)
        self.sessions = sessionmaker(bind=self.engine)
        Base.metadata.create_all(self.engine)
        with mock.patch(
            "database.knowledge_service.db_manager",
            SimpleNamespace(Session=self.sessions, engine=self.engine),
        ):
            self.knowledge = KnowledgeService()
        with self.sessions() as session:
            session.add(Channel(id=1, channel_name="pinduoduo"))
            session.flush()
            session.add_all([
                Shop(id=1, channel_id=1, shop_id="shop-1", shop_name="店铺一"),
                Shop(id=2, channel_id=1, shop_id="shop-2", shop_name="店铺二"),
            ])
            session.commit()

    def _add_cs(self, title, content, shop_id=1, enabled=True, tags=None):
        return self.knowledge.add_customer_service(
            shop_id=shop_id,
            title=title,
            content=content,
            tags=tags,
            enabled=enabled,
        )

    def test_query_terms_are_or_ed_for_natural_language_recall(self):
        self._add_cs(
            "过敏包退",
            "过敏请提供照片联系客服处理，确认后可退",
        )

        result = self.knowledge.search_knowledge(
            shop_id="shop-1", query="面霜过敏可以退吗"
        )

        titles = [item.title for item in result["customer_service_knowledge"]]
        self.assertIn("过敏包退", titles)

    def test_title_match_ranks_before_content_only_match(self):
        self._add_cs("退货地址", "请把商品寄回售后地址")
        self._add_cs("售后说明", "退货地址请联系客服确认")

        result = self.knowledge.search_knowledge(
            shop_id="shop-1", query="退货地址"
        )

        titles = [item.title for item in result["customer_service_knowledge"]]
        self.assertEqual(titles[0], "退货地址")

    def test_disabled_customer_service_is_not_returned(self):
        self._add_cs("退货地址", "请寄回售后地址", enabled=False)

        result = self.knowledge.search_knowledge(
            shop_id="shop-1", query="退货地址"
        )

        self.assertEqual(result["customer_service_knowledge"], [])

    def test_search_is_scoped_to_shop(self):
        self._add_cs("退货地址", "店铺一退货地址")
        self._add_cs("退货地址", "店铺二退货地址", shop_id=2)

        result = self.knowledge.search_knowledge(
            shop_id="shop-1", query="退货地址"
        )

        self.assertEqual(len(result["customer_service_knowledge"]), 1)
        self.assertEqual(result["customer_service_knowledge"][0].shop_id, 1)

    def test_existing_rows_are_indexed_lazily(self):
        with self.sessions() as session:
            session.add(ProductKnowledge(
                shop_id=1,
                goods_id=99,
                goods_name="冬季保湿面霜",
                extracted_content="适合干性皮肤，含神经酰胺",
            ))
            session.commit()

        result = self.knowledge.search_knowledge(
            shop_id="shop-1", query="干性皮肤用什么面霜"
        )

        names = [item.goods_name for item in result["product_knowledge"]]
        self.assertIn("冬季保湿面霜", names)

    def test_product_search_uses_name_and_extracted_content(self):
        self.knowledge.add_or_update_product(
            shop_id=1,
            goods_id=100,
            goods_name="氨基酸洗面奶",
            extracted_content="温和清洁，适合敏感肌",
        )
        self.knowledge.add_or_update_product(
            shop_id=1,
            goods_id=101,
            goods_name="控油洁面",
            extracted_content="适合油性皮肤",
        )

        result = self.knowledge.search_knowledge(
            shop_id="shop-1", query="敏感肌洗面奶"
        )

        names = [item.goods_name for item in result["product_knowledge"]]
        self.assertEqual(names[0], "氨基酸洗面奶")

    def test_update_and_delete_refresh_customer_service_index(self):
        cs = self._add_cs("退货地址", "请寄回售后地址")

        self.knowledge.update_customer_service(
            cs.id, title="换货流程", content="换货请先联系客服"
        )
        old = self.knowledge.search_knowledge(
            shop_id="shop-1", query="退货地址"
        )
        new = self.knowledge.search_knowledge(
            shop_id="shop-1", query="换货流程"
        )
        self.assertEqual(old["customer_service_knowledge"], [])
        self.assertEqual(new["customer_service_knowledge"][0].title, "换货流程")

        self.knowledge.delete_customer_service(cs.id)
        deleted = self.knowledge.search_knowledge(
            shop_id="shop-1", query="换货流程"
        )
        self.assertEqual(deleted["customer_service_knowledge"], [])

    def test_like_fallback_when_fts_is_unavailable(self):
        self._add_cs("退货地址", "请寄回售后地址")
        self.knowledge._fts.available = False

        result = self.knowledge.search_knowledge(
            shop_id="shop-1", query="退货地址"
        )

        self.assertEqual(
            result["customer_service_knowledge"][0].title, "退货地址"
        )

    def test_rrf_fuses_fts_and_vector_ranks(self):
        fused = self.knowledge._rrf([1, 2], [2, 3], 3)
        self.assertEqual(fused[0], 2)
        self.assertIn(1, fused)
        self.assertIn(3, fused)


if __name__ == "__main__":
    unittest.main()
