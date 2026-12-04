import unittest
from unittest import mock

from bridge.context import ChannelType
from bridge.sender import DouyinSender, PinduoduoSender, get_sender


class SenderRegistryTests(unittest.TestCase):
    def test_douyin_has_its_own_sender(self):
        self.assertIsInstance(get_sender(ChannelType.DOUYIN), DouyinSender)
        self.assertIsInstance(get_sender("douyin"), DouyinSender)

    def test_pinduoduo_sender_unchanged(self):
        self.assertIsInstance(get_sender(ChannelType.PINDUODUO), PinduoduoSender)

    def test_no_cross_channel_fallback(self):
        """未注册渠道必须返回 None，不能回退到拼多多。"""
        self.assertIsNone(get_sender(ChannelType.TAOBAO))
        self.assertIsNone(get_sender("taobao"))

    def test_none_defaults_to_pinduoduo(self):
        self.assertIsInstance(get_sender(None), PinduoduoSender)


class DouyinSenderDelegationTests(unittest.TestCase):
    def test_send_text_uses_douyin_send_message(self):
        fake = mock.Mock()
        fake.send_text.return_value = {"success": True}
        with mock.patch(
            "Channel.douyin.utils.API.send_message.SendMessage",
            return_value=fake,
        ) as cls:
            result = DouyinSender().send_text("shop", "user", "conv-1", "你好")

        cls.assert_called_once_with("shop", "user")
        fake.send_text.assert_called_once_with("conv-1", "你好")
        self.assertEqual(result, {"success": True})

    def test_other_methods_map_to_douyin_api(self):
        fake = mock.Mock()
        with mock.patch(
            "Channel.douyin.utils.API.send_message.SendMessage",
            return_value=fake,
        ):
            sender = DouyinSender()
            sender.send_image("shop", "user", "conv-1", "http://img")
            sender.send_product_card("shop", "user", "conv-1", 123, 2)
            sender.get_cs_list("shop", "user")
            sender.transfer_to_cs("shop", "user", "conv-1", "cs-1")

        fake.send_image.assert_called_once_with("conv-1", "http://img")
        fake.send_mallGoodsCard.assert_called_once_with("conv-1", 123, 2)
        fake.getAssignCsList.assert_called_once_with()
        fake.move_conversation.assert_called_once_with("conv-1", "cs-1")


if __name__ == "__main__":
    unittest.main()
