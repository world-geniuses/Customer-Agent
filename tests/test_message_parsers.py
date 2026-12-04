import unittest

from Channel.adapters.message_parsers import (
    card_dedupe_key,
    parse_pdd_message,
    parse_pigeon_card,
)


class PddMessageParserTests(unittest.TestCase):
    def test_text_from_buyer(self):
        out = parse_pdd_message({
            "type": 0, "sub_type": None, "content": "有运费险吗",
            "from": {"role": "user"}, "msg_id": "m1",
        })
        self.assertEqual(out["side"], "left")
        self.assertEqual(out["body"], "有运费险吗")

    def test_image_message(self):
        out = parse_pdd_message({
            "type": 1, "content": "", "info": {"image_url": "https://img/x.jpg"},
            "from": {"role": "user"},
        })
        self.assertTrue(out["is_image"])
        self.assertEqual(out["image_src"], "https://img/x.jpg")

    def test_goods_card_sub_type_0(self):
        out = parse_pdd_message({
            "type": 0, "sub_type": 0, "content": "",
            "info": {"goodsName": "猫碗", "goodsID": "994103594791"},
            "from": {"role": "user"},
        })
        self.assertEqual(out["product_title"], "猫碗")
        self.assertEqual(out["product_id"], "994103594791")

    def test_order_card_type_8(self):
        out = parse_pdd_message({
            "type": 8, "info": {"goodsName": "猫抓板", "statusDesc": "待发货"},
            "from": {"role": "user"},
        })
        self.assertIn("[订单卡]", out["body"])
        self.assertIn("待发货", out["body"])

    def test_goods_spec_type_64(self):
        out = parse_pdd_message({
            "type": 64, "from": {"role": "user"},
            "info": {"data": {"goods_info": {
                "goodsName": "猫碗", "goodsSpec": "粉色", "goodsID": "994103594791"}}},
        })
        self.assertIn("[商品规格]", out["body"])
        self.assertEqual(out["product_id"], "994103594791")

    def test_system_message_ignored(self):
        self.assertIsNone(parse_pdd_message({"type": 0, "from": {"role": "system"}}))
        self.assertIsNone(parse_pdd_message({"type": 1002, "from": {"role": "user"}}))


class PigeonCardParserTests(unittest.TestCase):
    def test_card_fields(self):
        card = parse_pigeon_card({
            "cardId": "c1", "templateType": "goods_card",
            "staticData": {
                "b_title": "猫抓板 订单 1234567890123456",
                "b_good": {"product_name": "猫抓板"},
                "order_status": "待发货",
                "sell_num_desc": "x2",
            },
        })
        self.assertEqual(card["card_id"], "c1")
        self.assertEqual(card["order_no"], "1234567890123456")
        self.assertEqual(card["product"], "猫抓板")
        self.assertEqual(card["status"], "待发货")

    def test_order_no_from_field_preferred(self):
        card = parse_pigeon_card({
            "staticData": {"shop_order_id": "9988776655443322", "b_title": "订单"},
        })
        self.assertEqual(card["order_no"], "9988776655443322")

    def test_dedupe_key(self):
        card = {"card_id": "c1", "template": "goods_card",
                "order_no": "", "status": "", "title": "猫碗"}
        self.assertEqual(card_dedupe_key(card), "c1|goods_card|||猫碗")


if __name__ == "__main__":
    unittest.main()
