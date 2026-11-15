from datetime import datetime
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload
from fastapi import HTTPException
from app.models.entities import Customer, Product, Purchase, PurchaseItem, StockRecord
from app.schemas.contracts import PurchaseCreate

LUANDA = ZoneInfo("Africa/Luanda")

def purchase_query():
    return select(Purchase).options(selectinload(Purchase.items))

def list_purchases(db: Session, customer_id: str | None = None, segment: str | None = None, status: str | None = None, start_date=None, end_date=None, limit: int = 100, offset: int = 0) -> list[Purchase]:
    stmt = purchase_query().order_by(Purchase.date.desc(), Purchase.time.desc(), Purchase.id.desc())
    if customer_id is not None:
        stmt = stmt.where(Purchase.customer_id == customer_id)
    if segment == "registered":
        stmt = stmt.where(Purchase.customer_id.is_not(None))
    elif segment == "visitor":
        stmt = stmt.where(Purchase.customer_id.is_(None))
    if status:
        stmt = stmt.where(Purchase.status == status)
    if start_date:
        stmt = stmt.where(Purchase.date >= start_date)
    if end_date:
        stmt = stmt.where(Purchase.date <= end_date)
    return list(db.scalars(stmt.offset(offset).limit(limit)).unique().all())

def get_purchase(db: Session, purchase_id: str) -> Purchase:
    purchase = db.scalar(purchase_query().where(Purchase.id == purchase_id))
    if not purchase:
        raise HTTPException(404, "Compra não encontrada")
    return purchase

def create_purchase(db: Session, data: PurchaseCreate) -> Purchase:
    now = datetime.now(LUANDA)
    purchase_id = data.id or f"SIM-{now:%Y%m%d}-{uuid4().hex[:8].upper()}"
    if db.get(Purchase, purchase_id):
        raise HTTPException(409, "Já existe uma compra com este identificador")
    customer = db.get(Customer, data.customer_id) if data.customer_id else None
    if data.customer_id and not customer:
        raise HTTPException(404, "Cliente não encontrado")

    stock_rows: dict[str, StockRecord] = {}
    lines: list[PurchaseItem] = []
    total = Decimal("0")
    first_category: str | None = None
    for item in data.items:
        product = db.scalar(select(Product).where(Product.id == item.product_id, Product.active.is_(True)))
        if not product:
            raise HTTPException(404, f"Produto {item.product_id} não encontrado ou inativo")
        stock = db.scalar(select(StockRecord).where(StockRecord.product_id == item.product_id).with_for_update())
        if not stock:
            raise HTTPException(409, f"Produto {item.product_id} ainda não tem stock registado")
        if stock.on_hand < item.quantity:
            raise HTTPException(409, f"Stock insuficiente para {product.name}: disponível {stock.on_hand} {stock.unit}")
        stock_rows[item.product_id] = stock
        unit_price = Decimal(product.price)
        line_total = unit_price * item.quantity
        total += line_total
        first_category = first_category or product.category
        lines.append(PurchaseItem(product_id=product.id, quantity=item.quantity, price=unit_price))
    if customer and customer.status not in {"Ativo", "Novo", "Inativo"}:
        raise HTTPException(422, "Estado do cliente inválido")

    purchase = Purchase(id=purchase_id, customer_id=customer.id if customer else None, date=data.date or now.date(), time=data.time or now.strftime("%H:%M"), total=total, channel="Loja", status="Concluída", items=lines)
    try:
        db.add(purchase)
        for product_id, item in ((line.product_id, line) for line in lines):
            stock_rows[product_id].on_hand -= item.quantity
        if customer:
            customer.spend = Decimal(customer.spend) + total
            customer.visits += 1
            customer.favorite = first_category or customer.favorite
            customer.status = "Ativo"
        db.commit()
    except Exception:
        db.rollback()
        raise
    return get_purchase(db, purchase_id)
