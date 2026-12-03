"""SQLAlchemy models for channel, account and knowledge data."""

from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import declarative_base, relationship


Base = declarative_base()


class Channel(Base):
    __tablename__ = "channels"

    id = Column(Integer, primary_key=True, autoincrement=True)
    channel_name = Column(String(50), unique=True, nullable=False)
    description = Column(String(255))
    shops = relationship("Shop", back_populates="channel", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<Channel(channel_name='{self.channel_name}')>"


class Shop(Base):
    __tablename__ = "shops"
    __table_args__ = (
        UniqueConstraint("channel_id", "shop_id", name="uix_shop_channel_shop"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    channel_id = Column(Integer, ForeignKey("channels.id"), nullable=False)
    shop_id = Column(String(100), nullable=False)
    shop_name = Column(String(100), nullable=False)
    shop_logo = Column(String(255), nullable=True)
    description = Column(String(255))
    channel = relationship("Channel", back_populates="shops")
    accounts = relationship("Account", back_populates="shop", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<Shop(shop_id='{self.shop_id}', shop_name='{self.shop_name}')>"


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("shop_id", "user_id", name="uix_account_shop_user"),
        UniqueConstraint("shop_id", "username", name="uix_account_shop_username"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    shop_id = Column(Integer, ForeignKey("shops.id"), nullable=False)
    user_id = Column(String(100), nullable=False)
    username = Column(String(100), nullable=False)
    # Stored as a DPAPI-protected value on Windows; legacy plaintext rows are
    # still readable for backwards compatibility.
    password = Column(String(255), nullable=False)
    cookies = Column(Text)
    status = Column(Integer, default=None)
    shop = relationship("Shop", back_populates="accounts")

    def __repr__(self):
        return f"<Account(username='{self.username}')>"


class Keyword(Base):
    __tablename__ = "keywords"
    __table_args__ = (UniqueConstraint("keyword", name="uix_keyword_keyword"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    keyword = Column(String(100), nullable=False)

    def __repr__(self):
        return f"<Keyword(keyword='{self.keyword}')>"


class ProductKnowledge(Base):
    """商品链接知识：一个店铺下的一个商品链接。

    表名与类名沿用历史命名，但语义是「链接」而非「产品」：
    同一产品可以对应多个店铺、多个 goods_id 的链接。产品本身的知识
    存放在 :class:`Product`，两者通过 :class:`ProductLinkBinding` 关联。
    """

    __tablename__ = "product_knowledge"
    __table_args__ = (
        UniqueConstraint("shop_id", "goods_id", name="uix_product_knowledge_shop_goods"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    shop_id = Column(Integer, ForeignKey("shops.id", ondelete="CASCADE"), nullable=False)
    goods_id = Column(Integer, nullable=False)
    goods_name = Column(String(255), nullable=False)
    price = Column(String(50), nullable=True)
    price_min = Column(Integer, nullable=True)
    price_max = Column(Integer, nullable=True)
    sold_quantity = Column(Integer, nullable=True)
    thumb_url = Column(String(500), nullable=True)
    specifications = Column(Text, nullable=True)
    extracted_content = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)
    # 未成功提取时保持空；基本信息同步和降级均不能冒充成功提取。
    last_extracted_at = Column(DateTime, nullable=True)
    shop = relationship("Shop", backref="product_knowledge")

    def __repr__(self):
        return f"<ProductKnowledge(goods_id='{self.goods_id}', goods_name='{self.goods_name}')>"


class Product(Base):
    """产品知识：跨店铺、跨链接共享的产品本体。

    链接负责价格、规格、活动等店铺相关内容；产品负责成分、功效、
    适用人群、使用方法等与销售渠道无关的知识。
    """

    __tablename__ = "products"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False)
    aliases = Column(Text, nullable=True)
    category = Column(String(100), nullable=True)
    tags = Column(String(255), nullable=True)
    content = Column(Text, nullable=True)
    enabled = Column(Boolean, default=True, nullable=False)
    source = Column(String(32), default="manual", nullable=False)
    content_hash = Column(String(64), nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    def __repr__(self):
        return f"<Product(name='{self.name}')>"


class ProductLinkBinding(Base):
    """商品链接与产品之间的多对多绑定。

    一个链接可以绑定多个产品（例如组合装同时属于多个单品），
    一个产品也可以被多个店铺的多个链接复用。
    """

    __tablename__ = "product_link_bindings"
    __table_args__ = (
        UniqueConstraint(
            "product_id", "product_knowledge_id",
            name="uix_product_link_binding",
        ),
        Index("ix_product_link_bindings_link", "product_knowledge_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    product_id = Column(
        Integer,
        ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
    )
    product_knowledge_id = Column(
        Integer,
        ForeignKey("product_knowledge.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_at = Column(DateTime, default=datetime.now)

    def __repr__(self):
        return (
            f"<ProductLinkBinding(product_id={self.product_id}, "
            f"link_id={self.product_knowledge_id})>"
        )


class CustomerServiceKnowledge(Base):
    __tablename__ = "customer_service_knowledge"

    id = Column(Integer, primary_key=True, autoincrement=True)
    shop_id = Column(Integer, ForeignKey("shops.id", ondelete="CASCADE"), nullable=False)
    title = Column(String(255), nullable=False)
    content = Column(Text, nullable=False)
    tags = Column(String(255), nullable=True)
    aliases = Column(Text, nullable=True)
    priority = Column(Integer, default=0, nullable=False)
    source = Column(String(32), default="manual", nullable=False)
    content_hash = Column(String(64), nullable=True)
    enabled = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)
    shop = relationship("Shop", backref="customer_service_knowledge")

    def __repr__(self):
        return f"<CustomerServiceKnowledge(title='{self.title}', enabled={self.enabled})>"


class KnowledgeChunk(Base):
    """Chunked knowledge text and its index state.

    The source tables stay authoritative; chunks are derived data used for
    semantic retrieval.  ``status`` is pending / indexing / indexed / failed.
    """

    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        UniqueConstraint(
            "knowledge_type", "knowledge_id", "chunk_index",
            name="uix_knowledge_chunk_source_index",
        ),
        Index(
            "ix_knowledge_chunks_shop_type_status",
            "shop_id", "knowledge_type", "status",
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    knowledge_type = Column(String(32), nullable=False)
    knowledge_id = Column(Integer, nullable=False)
    # 产品知识是全局的，不归属店铺；链接/客服知识仍然带 shop_id。
    shop_id = Column(
        Integer,
        ForeignKey("shops.id", ondelete="CASCADE"),
        nullable=True,
    )
    chunk_index = Column(Integer, default=0, nullable=False)
    title = Column(String(255), nullable=True)
    content = Column(Text, nullable=False)
    tags = Column(String(255), nullable=True)
    enabled = Column(Boolean, default=True, nullable=False)
    content_hash = Column(String(64), nullable=True)
    embedding_model = Column(String(128), nullable=True)
    embedding_dim = Column(Integer, nullable=True)
    status = Column(String(32), default="pending", nullable=False)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    def __repr__(self):
        return (
            f"<KnowledgeChunk(type='{self.knowledge_type}', "
            f"source_id={self.knowledge_id}, index={self.chunk_index})>"
        )


class HandoffMarker(Base):
    """已转人工会话标记，持久化到数据库使标记在进程重启后仍生效。

    session_key 由 bridge.context.make_handoff_key 生成，格式 {channel}|{shop_id}|{uid}，
    必须带 channel 维度，避免同一买家 UID 跨平台互相误判。
    """

    __tablename__ = "handoff_markers"

    session_key = Column(String(255), primary_key=True)
    expiry = Column(Integer, nullable=False)

    def __repr__(self):
        return f"<HandoffMarker(session_key='{self.session_key}', expiry={self.expiry})>"
