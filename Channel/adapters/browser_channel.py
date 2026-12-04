"""通用浏览器客服渠道：按平台适配器驱动客服工作台（Playwright）。

与闪回的方案一致：不逆向平台协议，而是打开官方客服网页，用选择器
读会话、读消息、填输入框发送。新增平台只需在 platform_adapters 里加配置。
"""
from __future__ import annotations

import asyncio
import hashlib
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from bridge.context import ChannelType, Context, ContextType
from Channel.adapters.platform_adapters import PlatformAdapter, get_adapter
from utils.logger_loguru import get_logger
from utils.runtime_path import get_data_path

logger = get_logger("BrowserChannel")

_CHANNEL_TYPES = {
    "pinduoduo": ChannelType.PINDUODUO,
    "douyin": ChannelType.DOUYIN,
    "kuaishou": ChannelType.KUAISHOU,
    "xiaohongshu": ChannelType.XIAOHONGSHU,
    "xianyu": ChannelType.XIANYU,
    "wechat": ChannelType.WECHAT,
    "jingdong": ChannelType.JINGDONG,
}


_INSTANCES: Dict[str, "BrowserChatChannel"] = {}


def instance_key(channel: str, shop_id, user_id) -> str:
    return f"{channel}|{shop_id}|{user_id}"


def register_instance(ch) -> None:
    _INSTANCES[instance_key(ch.channel, ch.shop_id, ch.user_id)] = ch


def get_instance(channel: str, shop_id, user_id) -> Optional["BrowserChatChannel"]:
    return _INSTANCES.get(instance_key(channel, shop_id, user_id))




def extract_goods_id(text: str, adapter: PlatformAdapter) -> str:
    match = re.search(adapter.goods_id_pattern, text or "")
    return match.group(1) if match else ""


def extract_order_no(text: str, adapter: PlatformAdapter) -> str:
    match = re.search(adapter.order_no_pattern, text or "")
    return match.group(1) if match else ""


def classify_message(text: str, has_image: bool, adapter: PlatformAdapter):
    """把一条消息归类：image / goods_card / order_card / text。

    规则与闪回一致：有图片地址优先当图片；文本里出现订单号当订单卡；
    命中商品卡标记或能解析出商品 ID 当商品卡；否则按普通文本。
    """
    text = (text or "").strip()
    if has_image:
        return "image", {"text": text}
    order_no = extract_order_no(text, adapter)
    if order_no or any(marker in text for marker in adapter.card_text_markers if "订单" in marker):
        return "order_card", {"text": text, "order_no": order_no}
    goods_id = extract_goods_id(text, adapter)
    if goods_id or any(marker in text for marker in adapter.card_text_markers):
        return "goods_card", {"text": text, "goods_id": goods_id}
    return "text", {"text": text}


class BrowserChatChannel:
    """一个账号一个实例：独立浏览器上下文 + 轮询循环。"""

    def __init__(self, channel: str, shop_id: str, user_id: str, username: str):
        self.adapter: PlatformAdapter = get_adapter(channel)  # type: ignore[assignment]
        if self.adapter is None:
            raise ValueError(f"没有该平台的适配器: {channel}")
        self.channel = channel
        self.shop_id = str(shop_id)
        self.user_id = str(user_id)
        self.username = str(username)
        self._stop = asyncio.Event()
        self._seen: Dict[str, float] = {}
        self._context = None
        self._page = None
        self._playwright = None
        self._on_message: Optional[Callable[[Context], Any]] = None
        self.loop: Optional[asyncio.AbstractEventLoop] = None

    # ---------- 生命周期 ----------
    def _profile_dir(self) -> Path:
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{self.channel}_{self.shop_id}_{self.user_id}")
        digest = hashlib.sha256(safe.encode()).hexdigest()[:10]
        path = get_data_path() / "user_data" / f"{safe[:48]}-{digest}"
        path.mkdir(parents=True, exist_ok=True)
        return path

    async def start(self, on_message: Callable[[Context], Any], on_status: Callable[..., Any] = None):
        from playwright.async_api import async_playwright

        self._on_message = on_message
        self.loop = asyncio.get_running_loop()
        register_instance(self)
        self._playwright = await async_playwright().start()
        self._context = await self._playwright.chromium.launch_persistent_context(
            str(self._profile_dir()),
            headless=False,
            args=["--disable-blink-features=AutomationControlled", "--disable-notifications"],
        )
        self._page = self._context.pages[0] if self._context.pages else await self._context.new_page()
        await self._page.goto(self.adapter.chat_url, wait_until="domcontentloaded", timeout=60000)
        if on_status:
            on_status("connected")
        await self._poll_loop()

    async def stop(self):
        self._stop.set()
        try:
            if self._context:
                await self._context.close()
        except Exception:
            pass
        try:
            if self._playwright:
                await self._playwright.stop()
        except Exception:
            pass

    def request_stop(self):
        self._stop.set()

    # ---------- 采集 ----------
    def _needs_login(self) -> bool:
        url = (self._page.url or "").lower()
        return any(needle.lower() in url for needle in self.adapter.login_url_needles)

    async def _poll_loop(self):
        while not self._stop.is_set():
            try:
                if self._needs_login():
                    logger.warning(f"{self.adapter.label} 需要登录: {self._page.url}")
                    await asyncio.sleep(5)
                    continue
                await self._scan_conversations()
            except Exception as exc:
                logger.warning(f"{self.adapter.label} 轮询异常: {type(exc).__name__}")
            await asyncio.sleep(3)

    async def _scan_conversations(self):
        items = self._page.locator(self.adapter.conversation_item)
        count = min(await items.count(), 10)
        for index in range(count):
            item = items.nth(index)
            buyer = await self._buyer_id(item)
            if not buyer:
                continue
            try:
                await item.click(timeout=2000)
            except Exception:
                continue
            await self._page.wait_for_timeout(600)
            for item in await self._read_items():
                text = item["text"] or item["url"]
                key = hashlib.sha1(f"{buyer}|{item['kind']}|{text}".encode()).hexdigest()
                if key in self._seen:
                    continue
                self._seen[key] = time.time()
                if self._is_auto_message(item["text"]):
                    continue
                await self._emit(buyer, item)
            if len(self._seen) > 20000:
                self._seen.clear()

    async def _buyer_id(self, item) -> str:
        try:
            if self.adapter.buyer_id_attr:
                value = await item.get_attribute(self.adapter.buyer_id_attr)
                if value:
                    return str(value)
            if self.adapter.buyer_id_pattern:
                html = await item.inner_html()
                match = re.search(self.adapter.buyer_id_pattern, html)
                if match:
                    return match.group(1)
        except Exception:
            pass
        return ""

    async def _read_items(self) -> List[Dict[str, Any]]:
        """读消息节点，产出 {kind, text, url} 结构。"""
        nodes = self._page.locator(self.adapter.message_content)
        count = min(await nodes.count(), 50)
        items: List[Dict[str, Any]] = []
        for index in range(max(0, count - 20), count):
            node = nodes.nth(index)
            try:
                text = (await node.inner_text(timeout=1000)).strip()
            except Exception:
                text = ""
            url = ""
            try:
                images = node.locator(self.adapter.image_selector)
                if await images.count() > 0:
                    url = (await images.first.get_attribute("src")) or ""
            except Exception:
                url = ""
            if not text and not url:
                continue
            kind, payload = classify_message(text, bool(url), self.adapter)
            items.append({"kind": kind, "text": payload.get("text", ""),
                          "url": url, "goods_id": payload.get("goods_id", ""),
                          "order_no": payload.get("order_no", "")})
        return items

    async def _read_messages(self) -> List[str]:
        nodes = self._page.locator(self.adapter.message_content)
        count = min(await nodes.count(), 50)
        texts: List[str] = []
        for index in range(max(0, count - 20), count):
            try:
                text = (await nodes.nth(index).inner_text(timeout=1000)).strip()
            except Exception:
                continue
            if text:
                texts.append(text)
        return texts

    def _is_auto_message(self, text: str) -> bool:
        return any(marker in text for marker in self.adapter.auto_message_markers)

    async def _emit(self, buyer: str, item):
        channel_type = _CHANNEL_TYPES.get(self.channel, ChannelType.PINDUODUO)
        if isinstance(item, str):
            item = {"kind": "text", "text": item, "url": ""}
        kind = item.get("kind", "text")
        if kind == "image" and item.get("url"):
            ctx_type, content = ContextType.IMAGE, item["url"]
        elif kind == "goods_card":
            ctx_type = ContextType.GOODS_CARD
            content = f"[商品卡] {item.get('text','')} 商品ID:{item.get('goods_id','')}"
        elif kind == "order_card":
            ctx_type = ContextType.ORDER_INFO
            content = f"[订单卡] {item.get('text','')} 订单号:{item.get('order_no','')}"
        else:
            ctx_type, content = ContextType.TEXT, item.get("text", "")
        context = Context(
            type=ctx_type,
            content=content,
            channel_type=channel_type,
            kwargs={
                "shop_id": self.shop_id,
                "user_id": self.user_id,
                "username": self.username,
                "from_uid": buyer,
                "msg_id": f"{buyer}-{int(time.time() * 1000)}",
            },
        )
        if self._on_message:
            result = self._on_message(context)
            if asyncio.iscoroutine(result):
                await result

    # ---------- 发送 ----------
    async def send_text(self, recipient_uid: str, text: str) -> bool:
        """切换到目标会话并发送文本。"""
        items = self._page.locator(self.adapter.conversation_item)
        count = min(await items.count(), 20)
        for index in range(count):
            item = items.nth(index)
            if await self._buyer_id(item) != str(recipient_uid):
                continue
            await item.click(timeout=3000)
            await self._page.wait_for_timeout(500)
            box = self._page.locator(self.adapter.input_selector or self.adapter.message_content).last
            await box.click(timeout=3000)
            await self._page.keyboard.type(text)
            await self._page.keyboard.press(self.adapter.send_key)
            return True
        return False
