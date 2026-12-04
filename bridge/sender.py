"""回复发送抽象层。

Message/Agent 层通过本模块获取发送器，避免直接 import 具体渠道（如拼多多），
使处理器链与工具保持渠道无关。新增渠道时实现 ReplySender 并在 _SENDERS 注册。

各发送方法均为同步阻塞调用（HTTP），调用方应在工作线程中执行
（如 asyncio.to_thread）以避免阻塞事件循环。
"""
from __future__ import annotations

from typing import Any, Optional

from bridge.context import ChannelType


class ReplySender:
    """回复发送器抽象基类（传输层）。"""

    def send_text(self, shop_id, user_id, recipient_uid, text: str) -> Any:
        raise NotImplementedError

    def send_image(self, shop_id, user_id, recipient_uid, image_url: str) -> Any:
        raise NotImplementedError

    def send_product_card(self, shop_id, user_id, recipient_uid, goods_id, biz_type: int = 2) -> Any:
        raise NotImplementedError

    def get_cs_list(self, shop_id, user_id) -> Optional[dict]:
        raise NotImplementedError

    def transfer_to_cs(self, shop_id, user_id, recipient_uid, cs_uid) -> Any:
        raise NotImplementedError


class PinduoduoSender(ReplySender):
    """拼多多发送器，封装现有 SendMessage。"""

    def send_text(self, shop_id, user_id, recipient_uid, text):
        from Channel.pinduoduo.utils.API.send_message import SendMessage
        return SendMessage(str(shop_id), str(user_id)).send_text(recipient_uid, text)

    def send_image(self, shop_id, user_id, recipient_uid, image_url):
        from Channel.pinduoduo.utils.API.send_message import SendMessage
        return SendMessage(str(shop_id), str(user_id)).send_image(recipient_uid, image_url)

    def send_product_card(self, shop_id, user_id, recipient_uid, goods_id, biz_type=2):
        from Channel.pinduoduo.utils.API.send_message import SendMessage
        return SendMessage(str(shop_id), str(user_id)).send_mallGoodsCard(recipient_uid, goods_id, biz_type)

    def get_cs_list(self, shop_id, user_id):
        from Channel.pinduoduo.utils.API.send_message import SendMessage
        return SendMessage(str(shop_id), str(user_id)).getAssignCsList()

    def transfer_to_cs(self, shop_id, user_id, recipient_uid, cs_uid):
        from Channel.pinduoduo.utils.API.send_message import SendMessage
        return SendMessage(str(shop_id), str(user_id)).move_conversation(recipient_uid, cs_uid)


class DouyinSender(ReplySender):
    """抖音发送器，封装 Channel.douyin.utils.API.send_message.SendMessage。

    SendMessage 内部已实现 pigeon 协议 → 浏览器桥的降级，本类只做渠道适配。
    """

    @staticmethod
    def _client(shop_id, user_id):
        from Channel.douyin.utils.API.send_message import SendMessage
        return SendMessage(str(shop_id), str(user_id))

    def send_text(self, shop_id, user_id, recipient_uid, text):
        return self._client(shop_id, user_id).send_text(recipient_uid, text)

    def send_image(self, shop_id, user_id, recipient_uid, image_url):
        return self._client(shop_id, user_id).send_image(recipient_uid, image_url)

    def send_product_card(self, shop_id, user_id, recipient_uid, goods_id, biz_type=2):
        return self._client(shop_id, user_id).send_mallGoodsCard(recipient_uid, goods_id, biz_type)

    def get_cs_list(self, shop_id, user_id):
        return self._client(shop_id, user_id).getAssignCsList()

    def transfer_to_cs(self, shop_id, user_id, recipient_uid, cs_uid):
        return self._client(shop_id, user_id).move_conversation(recipient_uid, cs_uid)


class BrowserSender(ReplySender):
    """浏览器渠道发送器：委托运行中的 BrowserChatChannel。"""

    def __init__(self, channel: str):
        self.channel = channel

    def _client(self, shop_id, user_id):
        from Channel.adapters.browser_channel import get_instance

        return get_instance(self.channel, shop_id, user_id)

    def send_text(self, shop_id, user_id, recipient_uid, text):
        import asyncio

        client = self._client(shop_id, user_id)
        if client is None or client.loop is None:
            return {"success": False, "reason": "browser_channel_not_running"}
        future = asyncio.run_coroutine_threadsafe(
            client.send_text(str(recipient_uid), str(text)), client.loop
        )
        try:
            ok = future.result(20)
        except Exception as exc:
            return {"success": False, "reason": type(exc).__name__}
        return {"success": bool(ok)}

    def send_image(self, shop_id, user_id, recipient_uid, image_url):
        return {"success": False, "reason": "browser_image_not_supported"}

    def send_product_card(self, shop_id, user_id, recipient_uid, goods_id, biz_type=2):
        return {"success": False, "reason": "browser_card_not_supported"}

    def get_cs_list(self, shop_id, user_id):
        return None

    def transfer_to_cs(self, shop_id, user_id, recipient_uid, cs_uid):
        return {"success": False, "reason": "browser_transfer_not_supported"}


# 渠道 -> 发送器 注册表
_SENDERS = {
    ChannelType.PINDUODUO: PinduoduoSender(),
    ChannelType.DOUYIN: DouyinSender(),
    ChannelType.KUAISHOU: BrowserSender("kuaishou"),
    ChannelType.XIAOHONGSHU: BrowserSender("xiaohongshu"),
    ChannelType.XIANYU: BrowserSender("xianyu"),
    ChannelType.WECHAT: BrowserSender("wechat"),
    ChannelType.JINGDONG: BrowserSender("jingdong"),
}


def get_sender(channel_type=None) -> Optional[ReplySender]:
    """获取指定渠道的发送器。

    channel_type 为 None 时使用默认渠道（拼多多）。已注册渠道之外的渠道
    返回 None：**不允许跨渠道回退**，否则抖音会话的回复会被拼多多发送器
    发出（或直接报「找不到账户」）。
    """
    if channel_type is None:
        return _SENDERS.get(ChannelType.PINDUODUO)
    if not isinstance(channel_type, ChannelType):
        try:
            channel_type = ChannelType(str(channel_type))
        except ValueError:
            return None
    return _SENDERS.get(channel_type)
