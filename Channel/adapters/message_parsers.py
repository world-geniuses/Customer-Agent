"""从闪回客户端移植的消息解析逻辑（纯函数，便于测试）。

对应逆向到的两段实现：
  pddMessage(m)       拼多多协议消息 → 正文/图片/商品/订单/规格
  pigeonCardOf(schema) 抖音飞鸽卡片 schema → 标题/订单号/商品/金额
"""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

PDD_IGNORE_TYPES = {20, 24, 30, 31, 41, 97, 1002}

# 抖音飞鸽卡片里，标题中可能内嵌 16~20 位订单号
_ORDER_IN_TITLE = re.compile(r"(\d{16,20})")


def _s(value: Any) -> str:
    if value is None or isinstance(value, (dict, list)):
        return ""
    return str(value).strip()


def parse_pdd_message(message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """拼多多消息归一化；返回 None 表示忽略（系统/未知来源）。"""
    if not isinstance(message, dict):
        return None
    try:
        msg_type = int(message.get("type"))
    except (TypeError, ValueError):
        return None
    if msg_type in PDD_IGNORE_TYPES:
        return None

    role = _s((message.get("from") or {}).get("role")).lower()
    side = "left" if role == "user" else "right" if role == "mall_cs" else ""
    if not side:
        return None

    info = message.get("info") if isinstance(message.get("info"), dict) else {}
    out: Dict[str, Any] = {
        "body": "",
        "is_image": False,
        "image_src": "",
        "product_title": "",
        "product_id": "",
        "side": side,
        "msg_id": _s(message.get("msg_id")),
    }
    content = message.get("content") if isinstance(message.get("content"), str) else ""

    if msg_type == 0:
        sub = message.get("sub_type")
        sub = int(sub) if sub is not None else None
        if sub in (0, 2):
            out["product_title"] = _s(info.get("goodsName") or info.get("goods_name"))
            out["product_id"] = _s(info.get("goodsID") or info.get("goodsId") or info.get("goods_id"))
            out["body"] = content or f"[商品卡] {out['product_title']}".strip()
        elif sub == 1:
            order = _s(info.get("goodsName") or info.get("goods_name")
                       or info.get("orderSn") or info.get("order_sn"))
            out["body"] = f"[订单信息] {order}".strip() if order else "[订单信息]"
        else:
            out["body"] = content
    elif msg_type == 1:
        out["is_image"] = True
        out["image_src"] = _s(info.get("image_url") or content)
        out["body"] = "[图片]"
    elif msg_type == 5:
        out["body"] = _s(info.get("description")) or content or "[表情]"
    elif msg_type == 8:
        name = _s(info.get("goodsName") or info.get("goods_name"))
        status = _s(info.get("statusDesc") or info.get("status_desc")
                    or info.get("afterSalesStatus") or info.get("after_sales_status"))
        out["body"] = f"[订单卡] {name} {status}".strip()
    elif msg_type == 14:
        out["body"] = "[视频]"
    elif msg_type == 64:
        data = info.get("data") if isinstance(info.get("data"), dict) else {}
        goods = data.get("goods_info") if isinstance(data.get("goods_info"), dict) else data
        name = _s(goods.get("goodsName") or goods.get("goods_name"))
        spec = _s(goods.get("goodsSpec") or goods.get("spec") or goods.get("goods_spec"))
        out["body"] = f"[商品规格] {name} {spec}".strip()
        goods_id = _s(goods.get("goodsID") or goods.get("goodsId") or goods.get("goods_id"))
        if name or goods_id:
            out["product_title"], out["product_id"] = name, goods_id
    else:
        out["body"] = content
    return out


def parse_pigeon_card(schema: Dict[str, Any]) -> Dict[str, Any]:
    """抖音飞鸽卡片 schema → 结构化卡片信息。"""
    if not isinstance(schema, dict):
        return {}
    static = schema.get("staticData") if isinstance(schema.get("staticData"), dict) else {}
    good = static.get("b_good") if isinstance(static.get("b_good"), dict) else {}

    title = (_s(static.get("b_title")) or _s(static.get("title"))
             or _s(static.get("c_title")))
    order_no = (_s(static.get("order_id")) or _s(static.get("shop_order_id"))
                or _s(static.get("order_no")))
    if not order_no:
        match = _ORDER_IN_TITLE.search(title)
        if match:
            order_no = match.group(1)

    return {
        "card_id": _s(schema.get("cardId") or schema.get("card_id")),
        "template": _s(schema.get("templateType")),
        "scene": _s(schema.get("cardSourceScene"))[:80],
        "title": title[:120],
        "status": _s(static.get("order_status")) or _s(static.get("tag_content")),
        "order_no": order_no,
        "product": (_s(static.get("product_name")) or _s(good.get("product_name")))[:120],
        "amount": _s(static.get("sell_num_desc"))[:60],
    }


def card_dedupe_key(card: Dict[str, Any]) -> str:
    """卡片去重键：cardId + 模板 + 订单号 + 状态 + 标题（与闪回一致）。"""
    return "|".join(
        _s(card.get(key)) for key in
        ("card_id", "template", "order_no", "status", "title")
    )
