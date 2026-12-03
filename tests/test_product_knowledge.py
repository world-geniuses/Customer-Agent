"""Global product knowledge, link bindings and scoped retrieval."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database.knowledge_service import KnowledgeService
from database.models import Base, Channel, Shop


class ProductKnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.engine = create_engine(
            f"sqlite:///{Path(self.tmp.name) / 'products.db'}"
        )
        self.addCleanup(self.engine.dispose)
        self.sessions = sessionmaker(bind=self.engine)
        Base.metadata.create_all(self.engine)
        with self.sessions() as session:
            session.add(Channel(id=1, channel_name="pinduoduo"))
            session.flush()
            session.add(Shop(id=1, channel_id=1, shop_id="s1", shop_name="店一"))
            session.add(Shop(id=2, channel_id=1, shop_id="s2", shop_name="店二"))
            session.commit()
        self.service = self._service()

    def _service(self):
        with mock.patch(
            "database.knowledge_service.db_manager",
            SimpleNamespace(Session=self.sessions, engine=self.engine),
        ):
            return KnowledgeService()

    def _add_link(self, shop_id=1, goods_id=100, name="修护面霜"):
        return self.service.add_or_update_product(
            shop_id=shop_id,
            goods_id=goods_id,
            goods_name=name,
            price="99",
        )

    def test_create_update_delete_product(self):
        product = self.service.create_product_info(
            name="修护面霜",
            content="成分：神经酰胺；功效：修护屏障",
            aliases="小棕瓶",
            category="护肤",
            tags="面霜,修护",
        )
        self.assertIsNotNone(product.id)
        self.assertEqual(self.service.count_product_info(), 1)

        updated = self.service.update_product_info(
            product.id, content="成分：神经酰胺、角鲨烷", category="护肤"
        )
        self.assertIn("角鲨烷", updated.content)

        self.assertTrue(self.service.delete_product_info(product.id))
        self.assertEqual(self.service.count_product_info(), 0)

    def test_duplicate_names_are_allowed(self):
        self.service.create_product_info(name="同名产品")
        self.service.create_product_info(name="同名产品")
        self.assertEqual(self.service.count_product_info(), 2)

    def test_auto_bind_matches_name_and_alias(self):
        self.service.create_product_info(name="修护面霜")
        self.service.create_product_info(
            name="氨基酸洗面奶", aliases="氨基酸洁面"
        )

        link = self._add_link(name="修护面霜")
        bound = self.service.list_link_products(1, link.goods_id)
        self.assertEqual([item.name for item in bound], ["修护面霜"])

        alias_link = self._add_link(goods_id=101, name="氨基酸洁面")
        bound = self.service.list_link_products(1, alias_link.goods_id)
        self.assertEqual([item.name for item in bound], ["氨基酸洗面奶"])

    def test_ambiguous_name_is_not_auto_bound(self):
        self.service.create_product_info(name="同名产品")
        self.service.create_product_info(name="同名产品")
        link = self._add_link(name="同名产品")
        self.assertEqual(self.service.list_link_products(1, link.goods_id), [])

    def test_link_can_bind_multiple_products(self):
        first = self.service.create_product_info(name="面霜")
        second = self.service.create_product_info(name="精华")
        link = self._add_link(name="面霜精华套装")

        self.assertTrue(self.service.bind_product(1, link.goods_id, first.id))
        self.assertTrue(self.service.bind_product(1, link.goods_id, second.id))
        names = {
            product.name
            for product in self.service.list_link_products(1, link.goods_id)
        }
        self.assertEqual(names, {"面霜", "精华"})

        self.service.set_link_products(1, link.goods_id, [second.id])
        remaining = self.service.list_link_products(1, link.goods_id)
        self.assertEqual([item.name for item in remaining], ["精华"])

    def test_goods_id_query_returns_link_and_bound_products(self):
        product = self.service.create_product_info(
            name="修护面霜", content="适合敏感肌"
        )
        link = self._add_link(name="修护面霜")
        self.service.bind_product(1, link.goods_id, product.id)

        result = self.service.search_knowledge("s1", goods_id=link.goods_id)

        self.assertEqual(
            result["product_knowledge"][0].goods_id, link.goods_id
        )
        self.assertEqual(result["products"][0].name, "修护面霜")
        self.assertIn("适合敏感肌", result["products"][0].content)

    def test_product_search_is_scoped_to_bound_shops(self):
        product = self.service.create_product_info(
            name="敏感肌修护面霜", content="适合敏感肌使用"
        )
        link = self._add_link(shop_id=1, name="修护面霜")
        self.service.bind_product(1, link.goods_id, product.id)

        found = self.service.search_product_info("s1", "敏感肌面霜")
        self.assertEqual([item.name for item in found], ["敏感肌修护面霜"])

        other_shop = self.service.search_product_info("s2", "敏感肌面霜")
        self.assertEqual(other_shop, [])

    def test_search_knowledge_returns_products_key(self):
        product = self.service.create_product_info(
            name="控油洁面", content="适合油性皮肤"
        )
        link = self._add_link(name="控油洁面")
        self.service.bind_product(1, link.goods_id, product.id)

        result = self.service.search_knowledge("s1", query="油性皮肤")

        self.assertIn("products", result)
        self.assertIn(
            "控油洁面", [item.name for item in result["products"]]
        )

    def test_preview_and_create_products_from_links(self):
        self._add_link(shop_id=1, goods_id=1, name="修护面霜")
        self._add_link(shop_id=1, goods_id=2, name="修护面霜")
        self._add_link(shop_id=2, goods_id=3, name="修护面霜")

        groups = self.service.preview_products_from_links(1)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["link_count"], 2)
        self.assertFalse(groups[0]["existing"])

        created = self.service.create_products_from_groups(groups)
        self.assertEqual(created, 1)
        products = self.service.list_product_info()
        self.assertEqual([item.name for item in products], ["修护面霜"])
        self.assertEqual(
            self.service.count_links_for_product(products[0].id), 2
        )

    def test_creating_product_binds_matching_existing_links(self):
        link = self._add_link(name="修护面霜")
        product = self.service.create_product_info(name="修护面霜")

        bound = self.service.list_link_products(1, link.goods_id)
        self.assertEqual([item.id for item in bound], [product.id])

    def test_delete_product_keeps_links_and_removes_bindings(self):
        product = self.service.create_product_info(name="修护面霜")
        link = self._add_link(name="修护面霜")
        self.service.bind_product(1, link.goods_id, product.id)

        self.assertTrue(self.service.delete_product_info(product.id))
        self.assertIsNotNone(
            self.service.get_product_by_goods_id(1, link.goods_id)
        )
        self.assertEqual(
            self.service.list_link_products(1, link.goods_id), []
        )


if __name__ == "__main__":
    unittest.main()
