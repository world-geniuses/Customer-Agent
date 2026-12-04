"""平台适配器配置表（逆向自闪回客户端的平台适配层）。

每个平台一份配置，字段语义与闪回一致：
  chat_url              客服工作台地址
  chat_area             聊天消息区容器
  conversation_item     会话列表项
  conversation_active   当前选中会话
  message_content       单条消息正文 / 发送输入框所在区域
  buyer_id_attr         从会话元素属性取买家 ID
  buyer_id_pattern      从头像 URL 提取买家 ID
  auto_message_markers  机器人/系统消息标记，命中则不回复
  login_url_needles     出现这些片段说明需要登录
  list_url              商品列表页
  client_shim           是否需要 Electron/客户端桥接
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass(frozen=True)
class PlatformAdapter:
    channel: str
    label: str
    chat_url: str
    chat_area: str
    conversation_item: str
    message_content: str
    conversation_active: str = ""
    buyer_id_attr: str = ""
    buyer_id_pattern: str = ""
    auto_message_markers: List[str] = field(default_factory=list)
    login_url_needles: List[str] = field(default_factory=list)
    list_url: str = ""
    client_shim: bool = False
    input_selector: str = ""
    send_key: str = "Enter"
    message_left: str = ""
    message_right: str = ""
    message_image: str = ""
    message_card: str = ""
    product_card: str = ""
    send_button: str = ""
    forward_api: str = ""
    raw: Dict[str, object] = field(default_factory=dict)
    # 消息解析（逆向自闪回：卡片/订单/图片在聊天区的识别规则）
    image_selector: str = "img"
    card_selector: str = '[class*="card"], [class*="Card"]'
    card_text_markers: List[str] = field(default_factory=lambda: ["[商品]", "[订单]"])
    goods_id_pattern: str = r'(?:goods[_-]?id|goodsId|商品ID)[^0-9]{0,6}(\d{6,})'
    order_no_pattern: str = r'(?:订单号|order[_-]?no|orderId)[^0-9]{0,6}(\d{8,})' 


ADAPTERS: Dict[str, PlatformAdapter] = {
    "pinduoduo": PlatformAdapter(
        channel="pinduoduo",
        label="拼多多",
        chat_url="https://mms.pinduoduo.com/chat-merchant/index.html",
        chat_area="#merchantChatPanelMain",
        conversation_item=".chat-list > li.chat-item",
        conversation_active=".chat-list li.chat-item.active",
        message_content=".msg-content",
        buyer_id_attr="data-random",
        buyer_id_pattern=r"^(\d+)-",
        auto_message_markers=["机器人"],
        login_url_needles=["login", "mms.pinduoduo.com/login"],
        list_url="https://mms.pinduoduo.com/goods/goods_list",
        card_text_markers=["[商品]", "[订单]", "商品卡", "订单卡"],
    ),
    "douyin": PlatformAdapter(
        channel="douyin",
        label="抖音",
        chat_url="https://im.jinritemai.com/pc_seller_v2/main/workspace",
        chat_area='.messageList, [class*="messageList"]',
        conversation_item='[data-qa-id="conversation-item"]',
        message_content='[data-qa-id="message-content"]',
        buyer_id_pattern=r"tos-cn-avt-0015_([A-Za-z0-9_]+)",
        auto_message_markers=["商家配置发送", "抖音电商智能客服发送", "系统消息", "智能客服"],
        login_url_needles=["login", "passport", "sso"],
        list_url="https://fxg.jinritemai.com/ffa/g/list",
        card_text_markers=["[商品]", "[订单]", "商品卡", "订单卡"],
    ),
    "kuaishou": PlatformAdapter(
        channel="kuaishou",
        label="快手",
        chat_url="https://im.kwaixiaodian.com/workbench",
        chat_area="div.new-workbench-container",
        conversation_item=".SessionBaseCard",
        message_content=".cs-message-matcher-card-wrapper",
        buyer_id_pattern=r"uhead/(?:[^/]+/)*([A-Za-z0-9+=_-]{16,})_s\.jpg",
        auto_message_markers=["[自动消息]"],
        login_url_needles=["login.kwaixiaodian.com", "login", "passport"],
        list_url="https://s.kwaixiaodian.com/zone/goods/v1/list",
        card_text_markers=["[商品]", "[订单]", "商品卡"],
    ),
    "xiaohongshu": PlatformAdapter(
        channel="xiaohongshu",
        label="小红书",
        chat_url="https://walle.xiaohongshu.com/cstools/seller/dashboard",
        chat_area=".farmer-chat-app",
        conversation_item=".chat-item",
        conversation_active=".chat-item.active",
        message_content=".message-bubble-carrier",
        buyer_id_attr="data-key",
        login_url_needles=["customer.xiaohongshu.com", "cstools/login", "login", "passport"],
        list_url="https://ark.xiaohongshu.com/app-item/list/shelf",
        client_shim=True,
        card_text_markers=["[商品]", "[订单]", "商品卡"],
    ),
    "xianyu": PlatformAdapter(
        channel="xianyu",
        label="闲鱼",
        chat_url="https://www.goofish.com/im",
        chat_area='main[class*="chat-main--"]',
        conversation_item='[class*="conversation-item"]',
        message_content='[class*="message-content--"]',
        login_url_needles=["login", "passport", "havanaone", "qrcode"],
        list_url="https://www.goofish.com/personal",
    ),
    "wechat": PlatformAdapter(
        channel="wechat",
        label="微信小店",
        chat_url="https://store.weixin.qq.com/shop/kf",
        chat_area=".home-wrap",
        conversation_item="#session-list-container li.session-item-container",
        message_content="#chat-scroll-view div.msg:has(.message-item)",
        buyer_id_attr="data-room-id",
        auto_message_markers=["系统消息"],
        login_url_needles=["redirect_url="],
        list_url="https://store.weixin.qq.com/shop/goods/list",
    ),
    "jingdong": PlatformAdapter(
        channel="jingdong",
        label="京东",
        chat_url="https://dongdong.jd.com/",
        chat_area="#t-chat-scroll",
        conversation_item=".session-item",
        message_content="#t-chat-scroll .message_left, #t-chat-scroll .message_right",
        login_url_needles=["passport.jd.com", "login"],
        list_url="https://ware.shop.jd.com/rest/shop/ware/publish3",
    ),
}


def get_adapter(channel: Optional[str]) -> Optional[PlatformAdapter]:
    if not channel:
        return None
    return ADAPTERS.get(str(channel).strip().lower())


# ---------------------------------------------------------------------------
# 用逆向生成的完整配置覆盖上面的精简值（缺失的字段保留原值）
# ---------------------------------------------------------------------------
from dataclasses import replace as _replace

from Channel.adapters.platform_configs import PLATFORM_CONFIGS as _CONFIGS

_FIELD_MAP = {
    "chat_url": "chat_url",
    "chat_area": "chat_area",
    "conversation_item": "conversation_item",
    "conversation_active": "conversation_active",
    "message_content": "message_content",
    "message_left": "message_left",
    "message_right": "message_right",
    "message_image": "message_image",
    "message_product_card": "message_card",
    "product_card": "product_card",
    "input": "input_selector",
    "send_button": "send_button",
    "buyer_id_attr": "buyer_id_attr",
    "buyer_id_pattern": "buyer_id_pattern",
    "auto_message_markers": "auto_message_markers",
    "login_url_needles": "login_url_needles",
    "list_url": "list_url",
    "forward_api": "forward_api",
    "client_shim": "client_shim",
}


def _overlay_full_configs() -> None:
    for channel, cfg in _CONFIGS.items():
        adapter = ADAPTERS.get(channel)
        if adapter is None or not isinstance(cfg, dict):
            continue
        updates = {}
        for source, target in _FIELD_MAP.items():
            value = cfg.get(source)
            if value in (None, "", [], {}):
                continue
            if source == "chat_url" and not str(value).startswith("https://"):
                continue
            updates[target] = value
        updates["raw"] = cfg
        ADAPTERS[channel] = _replace(adapter, **updates)


_overlay_full_configs()
