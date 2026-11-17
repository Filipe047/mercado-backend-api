from __future__ import annotations
from datetime import date, datetime
from decimal import Decimal
from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.base import Base

class ProductCategory(Base):
    __tablename__ = "product_categories"
    name: Mapped[str] = mapped_column(String(80), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)

class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # CLI-####
    card_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)  # cardId: CART-####
    name: Mapped[str] = mapped_column(String(160), index=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    phone: Mapped[str] = mapped_column(String(40))
    since: Mapped[date] = mapped_column(Date)
    spend: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"))
    visits: Mapped[int] = mapped_column(Integer, default=0)
    favorite: Mapped[str] = mapped_column(String(80), default="Sem histórico")
    status: Mapped[str] = mapped_column(String(16), default="Novo")
    marketing_opt_in: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    marketing_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    purchases: Mapped[list[Purchase]] = relationship(back_populates="customer")
    __table_args__ = (CheckConstraint("spend >= 0", name="ck_customer_spend_nonnegative"), CheckConstraint("visits >= 0", name="ck_customer_visits_nonnegative"))

class Supplier(Base):
    __tablename__ = "suppliers"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # FOR-###
    name: Mapped[str] = mapped_column(String(160), index=True)
    category: Mapped[str] = mapped_column(String(120))
    contact: Mapped[str] = mapped_column(String(40))
    email: Mapped[str] = mapped_column(String(254), unique=True)
    lead_time: Mapped[int] = mapped_column(Integer)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    movements: Mapped[list[StockMovement]] = relationship(back_populates="supplier")
    __table_args__ = (CheckConstraint("lead_time >= 0", name="ck_supplier_lead_time_nonnegative"),)

class Product(Base):
    __tablename__ = "products"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # PRD-###
    name: Mapped[str] = mapped_column(String(160), index=True)
    category: Mapped[str] = mapped_column(String(80), index=True)
    price: Mapped[Decimal] = mapped_column(Numeric(14, 2))  # Kz / AOA
    unit: Mapped[str] = mapped_column(String(40))
    icon: Mapped[str] = mapped_column(String(40), default="□")
    tone: Mapped[str] = mapped_column(String(40), default="mint")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    nutrition_serving_size: Mapped[str | None] = mapped_column(String(80), nullable=True)
    nutrition_energy_kcal: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    nutrition_protein_g: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    nutrition_carbs_g: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    nutrition_fat_g: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    nutrition_fiber_g: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    nutrition_source: Mapped[str | None] = mapped_column(String(500), nullable=True)
    nutrition_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    nutrition_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    barcode: Mapped[BarcodeRecord | None] = relationship(back_populates="product", uselist=False, cascade="all, delete-orphan")
    stock: Mapped[StockRecord | None] = relationship(back_populates="product", uselist=False, cascade="all, delete-orphan")
    purchase_items: Mapped[list[PurchaseItem]] = relationship(back_populates="product")
    movements: Mapped[list[StockMovement]] = relationship(back_populates="product")
    monthly_demand: Mapped[list[MonthlyDemand]] = relationship(back_populates="product", cascade="all, delete-orphan")
    __table_args__ = (CheckConstraint("price > 0", name="ck_product_price_positive"),)

class BarcodeRecord(Base):
    __tablename__ = "barcodes"
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), unique=True, index=True)
    product: Mapped[Product] = relationship(back_populates="barcode")

class StockRecord(Base):
    __tablename__ = "stock"
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    on_hand: Mapped[int] = mapped_column(Integer, default=0)
    minimum: Mapped[int] = mapped_column(Integer, default=0)
    unit: Mapped[str] = mapped_column(String(40))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    product: Mapped[Product] = relationship(back_populates="stock")
    __table_args__ = (CheckConstraint("on_hand >= 0", name="ck_stock_on_hand_nonnegative"), CheckConstraint("minimum >= 0", name="ck_stock_minimum_nonnegative"),)

class Purchase(Base):
    __tablename__ = "purchases"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)  # CX-... / SIM-...
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("customers.id", ondelete="RESTRICT"), nullable=True, index=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    time: Mapped[str] = mapped_column(String(5))  # HH:mm, matching the Angular DTO
    total: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    channel: Mapped[str] = mapped_column(String(24), default="Loja")
    status: Mapped[str] = mapped_column(String(24), default="Concluída")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    customer: Mapped[Customer | None] = relationship(back_populates="purchases")
    items: Mapped[list[PurchaseItem]] = relationship(back_populates="purchase", cascade="all, delete-orphan", order_by="PurchaseItem.id")
    __table_args__ = (CheckConstraint("total >= 0", name="ck_purchase_total_nonnegative"), Index("ix_purchase_date_customer", "date", "customer_id"))

class PurchaseItem(Base):
    __tablename__ = "purchase_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    purchase_id: Mapped[str] = mapped_column(ForeignKey("purchases.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"), index=True)
    quantity: Mapped[int] = mapped_column(Integer)
    price: Mapped[Decimal] = mapped_column(Numeric(14, 2))  # preço unitário pago; snapshot histórico
    purchase: Mapped[Purchase] = relationship(back_populates="items")
    product: Mapped[Product] = relationship(back_populates="purchase_items")
    __table_args__ = (CheckConstraint("quantity > 0", name="ck_purchase_item_quantity_positive"), CheckConstraint("price >= 0", name="ck_purchase_item_price_nonnegative"), UniqueConstraint("purchase_id", "product_id", name="uq_purchase_product"))

class StockMovement(Base):
    __tablename__ = "stock_movements"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"), index=True)
    quantity: Mapped[int] = mapped_column(Integer)  # magnitude; type determines stock direction
    date: Mapped[date] = mapped_column(Date, index=True)
    supplier_id: Mapped[str | None] = mapped_column(ForeignKey("suppliers.id", ondelete="SET NULL"), nullable=True)
    supplier_name: Mapped[str | None] = mapped_column(String(160))  # preserves frontend's optional display field
    reason: Mapped[str | None] = mapped_column(String(240))
    type: Mapped[str] = mapped_column(String(24))  # Entrada | Perda | Devolução
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    product: Mapped[Product] = relationship(back_populates="movements")
    supplier: Mapped[Supplier | None] = relationship(back_populates="movements")
    __table_args__ = (CheckConstraint("quantity > 0", name="ck_stock_movement_quantity_positive"),)

class MonthlyDemand(Base):
    __tablename__ = "monthly_demand"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    month: Mapped[str] = mapped_column(String(7), index=True)  # YYYY-MM, exactly as Angular MonthlyDemand
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    registered_units: Mapped[int] = mapped_column(Integer)
    visitor_units: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(32), default="demo-synthetic")
    product: Mapped[Product] = relationship(back_populates="monthly_demand")
    __table_args__ = (UniqueConstraint("month", "product_id", name="uq_demand_month_product"), CheckConstraint("registered_units >= 0 AND visitor_units >= 0", name="ck_demand_units_nonnegative"))


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    title: Mapped[str] = mapped_column(String(160))
    category: Mapped[str] = mapped_column(String(40), index=True)
    schedule_mode: Mapped[str] = mapped_column(String(16))
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(24), index=True)
    approval_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("customers.id", ondelete="SET NULL"), nullable=True, index=True)
    product_id: Mapped[str | None] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True)
    subject: Mapped[str] = mapped_column(String(240))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    trigger_description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    dedupe_key: Mapped[str] = mapped_column(String(240), unique=True, index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    sending_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

class MarketingGenerationBatch(Base):
    __tablename__ = "marketing_generation_batches"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    generated_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

class MarketingDeliveryBatch(Base):
    __tablename__ = "marketing_delivery_batches"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued", index=True)
    interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    total: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (CheckConstraint("interval_seconds >= 1 AND interval_seconds <= 3600", name="ck_marketing_batch_interval"),)

class MarketingMessage(Base):
    __tablename__ = "marketing_messages"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True)
    generation_batch_id: Mapped[str] = mapped_column(ForeignKey("marketing_generation_batches.id", ondelete="RESTRICT"), nullable=False, index=True)
    delivery_batch_id: Mapped[str | None] = mapped_column(ForeignKey("marketing_delivery_batches.id", ondelete="SET NULL"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft", index=True)
    subject: Mapped[str] = mapped_column(String(180), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    recommended_products: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    reason: Mapped[str] = mapped_column(String(1000), nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3, server_default="3")
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sending_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (CheckConstraint("attempt_count >= 0 AND max_attempts >= 1", name="ck_marketing_message_attempts"),)

class MarketingQueueItem(Base):
    __tablename__ = "marketing_queue"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_id: Mapped[str] = mapped_column(ForeignKey("marketing_messages.id", ondelete="RESTRICT"), nullable=False, unique=True, index=True)
    delivery_batch_id: Mapped[str] = mapped_column(ForeignKey("marketing_delivery_batches.id", ondelete="RESTRICT"), nullable=False, index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued", index=True)
    safe_to_retry: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (UniqueConstraint("delivery_batch_id", "position", name="uq_marketing_queue_order"),)

class MarketingWorkerLease(Base):
    __tablename__ = "marketing_worker_leases"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    owner_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
