import unittest

from Channel.adapters.browser_channel import classify_message, extract_goods_id, extract_order_no
from Channel.adapters.platform_adapters import get_adapter


class MessageClassifyTests(unittest.TestCase):
    def setUp(self):
        self.pdd = get_adapter("pinduoduo")
        self.dy = get_adapter("douyin")

    def test_plain_text(self):
        kind, _ = classify_message("这个多少钱", False, self.pdd)
        self.assertEqual(kind, "text")

    def test_image_wins_over_text(self):
        kind, _ = classify_message("[图片]", True, self.dy)
        self.assertEqual(kind, "image")

    def test_order_card_detected_by_order_no(self):
        kind, payload = classify_message("订单号：210012345678", False, self.pdd)
        self.assertEqual(kind, "order_card")
        self.assertEqual(payload["order_no"], "210012345678")

    def test_goods_card_detected_by_marker_and_goods_id(self):
        kind, payload = classify_message("[商品] 商品ID:994103594791", False, self.pdd)
        self.assertEqual(kind, "goods_card")
        self.assertEqual(payload["goods_id"], "994103594791")

    def test_extract_helpers(self):
        self.assertEqual(extract_goods_id("goodsId=123456789", self.pdd), "123456789")
        self.assertEqual(extract_order_no("orderId: 9876543210", self.pdd), "9876543210")


if __name__ == "__main__":
    unittest.main()
