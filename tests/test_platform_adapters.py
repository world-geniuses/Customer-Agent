import unittest

from bridge.context import ChannelType
from bridge.sender import BrowserSender, get_sender
from Channel.adapters.platform_adapters import ADAPTERS, get_adapter


class AdapterTableTests(unittest.TestCase):
    def test_all_supported_platforms_have_complete_config(self):
        expected = {"pinduoduo", "douyin", "kuaishou", "xiaohongshu",
                    "xianyu", "wechat", "jingdong"}
        self.assertTrue(expected.issubset(set(ADAPTERS)))
        for channel in expected:
            adapter = get_adapter(channel)
            self.assertIsNotNone(adapter, channel)
            self.assertTrue(adapter.chat_url.startswith("https://"), channel)
            self.assertTrue(adapter.chat_area, channel)
            self.assertTrue(adapter.conversation_item, channel)
            self.assertTrue(adapter.message_content, channel)

    def test_unknown_channel_returns_none(self):
        self.assertIsNone(get_adapter("unknown-shop"))


class BrowserSenderRegistryTests(unittest.TestCase):
    def test_browser_channels_use_browser_sender(self):
        for channel_type in (
            ChannelType.KUAISHOU,
            ChannelType.XIAOHONGSHU,
            ChannelType.XIANYU,
            ChannelType.WECHAT,
            ChannelType.JINGDONG,
        ):
            sender = get_sender(channel_type)
            self.assertIsInstance(sender, BrowserSender)
            self.assertEqual(sender.channel, channel_type.value)

    def test_browser_sender_reports_missing_channel(self):
        sender = BrowserSender("kuaishou")
        result = sender.send_text("shop", "user", "buyer", "hello")
        self.assertFalse(result["success"])
        self.assertEqual(result["reason"], "browser_channel_not_running")


if __name__ == "__main__":
    unittest.main()
