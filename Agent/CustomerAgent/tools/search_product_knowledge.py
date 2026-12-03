"""搜索产品知识工具

按关键词搜索当前店铺已绑定链接的产品知识（成分、功效、用法等）。
与 get_product_knowledge 的区别：后者按 goods_id 查某个链接，
本工具用于没有具体商品 ID 的产品咨询。
"""
from typing import Optional, Union

from pydantic import BaseModel, Field

from Agent.CustomerAgent.custom.tool_decorator import agent_tool
from core.di_container import container
from database.knowledge_service import KnowledgeService


def _get_knowledge_service() -> KnowledgeService:
    return container.get(KnowledgeService)


class SearchProductKnowledgeParams(BaseModel):
    """搜索产品知识参数"""

    channel_type: Optional[str] = Field(
        default=None, description="渠道类型（受信任注入）"
    )
    query: str = Field(description="搜索关键词，例如「敏感肌 洗面奶」")
    shop_id: Optional[Union[str, int]] = Field(
        default=None, description="店铺ID（必须提供）"
    )


@agent_tool(
    name="search_product_knowledge",
    description=(
        "按关键词搜索产品知识，包括产品成分、功效、适用人群、使用方法。"
        "当用户询问具体产品特性但没有商品ID时使用；"
        "价格、库存、规格请使用 get_product_knowledge。"
    ),
    param_model=SearchProductKnowledgeParams,
)
def search_product_knowledge(params: SearchProductKnowledgeParams) -> str:
    if not params.shop_id:
        return "[错误：缺少店铺ID，无法搜索产品知识]"
    if not (params.query or "").strip():
        return "[错误：缺少搜索关键词]"

    service = _get_knowledge_service()
    products = service.search_product_info(
        shop_id=params.shop_id,
        query=params.query,
        channel_name=params.channel_type,
    )
    return service.format_search_result({"products": products})
