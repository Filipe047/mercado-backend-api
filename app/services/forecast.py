from datetime import datetime
import math
from zoneinfo import ZoneInfo
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload
from fastapi import HTTPException
from app.models.entities import Customer, MonthlyDemand, Product, Purchase, PurchaseItem, StockRecord, Supplier

LUANDA = ZoneInfo("Africa/Luanda")


def _average(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _real_monthly_rows(product: Product) -> list[MonthlyDemand]:
    return sorted((row for row in product.monthly_demand if row.source != "demo-synthetic"), key=lambda row: row.month)


def build_forecasts(db: Session) -> list[dict]:
    products = list(db.scalars(select(Product).where(Product.active.is_(True)).options(selectinload(Product.stock), selectinload(Product.monthly_demand)).order_by(Product.id)).unique().all())
    suppliers = list(db.scalars(select(Supplier).where(Supplier.active.is_(True))).all())
    current_month = datetime.now(LUANDA).date().replace(day=1)
    actual_rows = db.execute(
        select(PurchaseItem.product_id, Purchase.customer_id.is_(None).label("visitor"), func.sum(PurchaseItem.quantity))
        .join(Purchase)
        .where(Purchase.date >= current_month, Purchase.status == "Concluída")
        .group_by(PurchaseItem.product_id, Purchase.customer_id.is_(None))
    ).all()
    actual_total: dict[str, int] = {}
    actual_registered: dict[str, int] = {}
    actual_visitors: dict[str, int] = {}
    for product_id, visitor, units in actual_rows:
        quantity = int(units or 0)
        actual_total[product_id] = actual_total.get(product_id, 0) + quantity
        bucket = actual_visitors if visitor else actual_registered
        bucket[product_id] = bucket.get(product_id, 0) + quantity

    result = []
    for product in products:
        history = _real_monthly_rows(product)
        if history:
            last_three = history[-3:]
            last_twelve = history[-12:]
            avg_three = _average([row.registered_units + row.visitor_units for row in last_three])
            avg_twelve = _average([row.registered_units + row.visitor_units for row in last_twelve])
            recent_registered = sum(row.registered_units for row in last_three)
            recent_total = recent_registered + sum(row.visitor_units for row in last_three)
            registered_share = recent_registered / recent_total if recent_total else 0.0
        else:
            # Sem observações mensais, não inventa baseline nem repartição por segmento.
            avg_three = avg_twelve = 0.0
            current_total = actual_total.get(product.id, 0)
            registered_share = actual_registered.get(product.id, 0) / current_total if current_total else 0.0

        monthly_units = max(0, round(avg_three * .65 + avg_twelve * .25 + actual_total.get(product.id, 0) * .10))
        registered_units = round(monthly_units * registered_share)
        visitor_units = monthly_units - registered_units
        stock = product.stock
        on_hand = stock.on_hand if stock else 0
        minimum = stock.minimum if stock else 0
        trend_percent = round(((avg_three - avg_twelve) / avg_twelve) * 100) if avg_twelve else 0
        lead_time = next((supplier.lead_time for supplier in suppliers if product.category.casefold() in supplier.category.casefold()), 3)
        reorder_units = max(0, math.ceil((monthly_units / 30) * (lead_time + 7) + minimum - on_hand))
        result.append({
            "product": product,
            "monthlyUnits": monthly_units,
            "registeredUnits": registered_units,
            "visitorUnits": visitor_units,
            "averageMonthlyUnits": round(avg_twelve),
            "trendPercent": trend_percent,
            "daysOfCover": int(on_hand / (monthly_units / 30)) if monthly_units else 0,
            "onHand": on_hand,
            "minimum": minimum,
            "reorderUnits": reorder_units,
            "confidence": "Indicativa" if len(history) >= 12 else "Baixa",
        })
    return sorted(result, key=lambda row: row["monthlyUnits"], reverse=True)


def monthly_totals(db: Session) -> list[dict]:
    months = list(db.scalars(select(MonthlyDemand.month).where(MonthlyDemand.source != "demo-synthetic").distinct().order_by(MonthlyDemand.month)).all())
    totals = []
    for month in months:
        rows = list(db.scalars(select(MonthlyDemand).where(MonthlyDemand.month == month, MonthlyDemand.source != "demo-synthetic")).all())
        totals.append({"month": month, "registeredUnits": sum(row.registered_units for row in rows), "visitorUnits": sum(row.visitor_units for row in rows)})
    return totals


def customer_recommendation(db: Session, customer_id: str | None) -> dict:
    forecasts = build_forecasts(db)
    if not customer_id:
        visitor_product = max(forecasts, key=lambda row: row["visitorUnits"], default=None)
        if visitor_product and visitor_product["visitorUnits"] > 0:
            return {"customer": None, "productName": visitor_product["product"].name, "reason": "Tendência agregada calculada a partir das compras avulsas registadas/importadas."}
        return {"customer": None, "productName": "sem dados suficientes", "reason": "Ainda não há compras avulsas suficientes para gerar uma recomendação agregada."}
    customer = db.get(Customer, customer_id)
    if not customer:
        raise HTTPException(404, "Cliente não encontrado")
    purchases = list(db.scalars(select(Purchase).where(Purchase.customer_id == customer.id, Purchase.status == "Concluída").options(selectinload(Purchase.items))).all())
    counts: dict[str, int] = {}
    for purchase in purchases:
        for item in purchase.items:
            counts[item.product_id] = counts.get(item.product_id, 0) + item.quantity
    product_id = max(counts, key=counts.get) if counts else None
    product = db.get(Product, product_id) if product_id else None
    if product:
        return {"customer": customer, "productName": product.name, "reason": "Produto mais frequente nas compras concluídas deste perfil."}
    return {"customer": customer, "productName": "sem histórico suficiente", "reason": "Este perfil ainda não tem compras concluídas associadas para personalização."}
