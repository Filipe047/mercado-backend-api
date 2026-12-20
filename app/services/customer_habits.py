from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta
from statistics import mean
from typing import Any
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import Customer, Product, Purchase, PurchaseItem, StockRecord


_WEEKDAY_NAMES = (
    "segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
    "sexta-feira", "sábado", "domingo",
)
_TIME_RE = re.compile(r"^(?P<hour>\d{2}):(?P<minute>\d{2})")


def get_customer_purchase_habits(db: Session, customer_id: str) -> dict[str, Any]:
    """Aggregate completed purchase behaviour for exactly one customer.

    This is a read-only SQLAlchemy query with explicit joins. The AI never
    receives a database session or executes SQL; it may call this bounded method.
    Contact details and profile text are deliberately excluded from the result.
    """
    customer = db.get(Customer, customer_id)
    if customer is None:
        return {
            "found": False,
            "purchaseCount": 0,
            "distinctPurchaseDates": 0,
            "products": [],
            "purchases": [],
            "seasonality": [],
            "usualWeekdays": [],
            "usualPurchaseHours": [],
        }

    rows = db.execute(
        select(
            Customer.id,
            Purchase.id,
            Purchase.date,
            Purchase.time,
            Purchase.total,
            Product.id,
            Product.name,
            Product.category,
            Product.unit,
            PurchaseItem.quantity,
            PurchaseItem.price,
            Product.active,
            Product.price,
            StockRecord.on_hand,
            Product.nutrition_verified,
            Product.nutrition_serving_size,
            Product.nutrition_energy_kcal,
            Product.nutrition_protein_g,
            Product.nutrition_carbs_g,
            Product.nutrition_fat_g,
            Product.nutrition_fiber_g,
        )
        .select_from(Customer)
        .join(Purchase, Purchase.customer_id == Customer.id)
        .join(PurchaseItem, PurchaseItem.purchase_id == Purchase.id)
        .join(Product, Product.id == PurchaseItem.product_id)
        .outerjoin(StockRecord, StockRecord.product_id == Product.id)
        .where(Customer.id == customer_id, Purchase.status == "Concluída")
        .order_by(Purchase.date, Purchase.time, Purchase.id, Product.name)
    ).all()

    by_purchase: dict[str, dict[str, Any]] = {}
    by_product: dict[str, dict[str, Any]] = {}
    month_counts: Counter[str] = Counter()
    weekday_counts: Counter[str] = Counter()
    hour_counts: Counter[str] = Counter()
    seen_seasonal_purchases: set[str] = set()

    for row in rows:
        (
            _customer_id,
            purchase_id,
            purchased_on,
            purchased_at,
            total,
            product_id,
            product_name,
            category,
            unit,
            quantity,
            paid_price,
            active,
            current_price,
            on_hand,
            nutrition_verified,
            serving_size,
            energy,
            protein,
            carbs,
            fat,
            fiber,
        ) = row
        time_text = str(purchased_at or "")[:8]
        purchase = by_purchase.setdefault(
            purchase_id,
            {
                "date": purchased_on.isoformat(),
                "time": time_text or None,
                "totalKz": round(float(total or 0), 2),
                "products": [],
            },
        )
        purchase["products"].append(
            {"productId": product_id, "name": product_name, "quantity": int(quantity)}
        )
        if purchase_id not in seen_seasonal_purchases:
            month_counts[f"{purchased_on.month:02d}"] += 1
            weekday_counts[_WEEKDAY_NAMES[purchased_on.weekday()]] += 1
            seen_seasonal_purchases.add(purchase_id)
        match = _TIME_RE.match(time_text)
        if match:
            hour_counts[f"{match.group('hour')}:00"] += 1

        item = by_product.setdefault(
            product_id,
            {
                "productId": product_id,
                "name": product_name,
                "category": category,
                "unit": unit,
                "unitsPurchased": 0,
                "purchaseDates": set(),
                "quantityByPurchase": {},
                "purchaseTimes": [],
                "active": bool(active),
                "inStock": int(on_hand or 0) > 0,
                "stockOnHand": int(on_hand or 0),
                "currentPriceKz": round(float(current_price or 0), 2),
                "nutritionVerified": bool(nutrition_verified),
                "nutritionServingSize": None,
                "energyKcal": None,
                "proteinG": None,
                "carbsG": None,
                "fatG": None,
                "fiberG": None,
            },
        )
        item["unitsPurchased"] += int(quantity)
        item["purchaseDates"].add(purchased_on)
        item["quantityByPurchase"][purchase_id] = item["quantityByPurchase"].get(purchase_id, 0) + int(quantity)
        if time_text:
            item["purchaseTimes"].append(time_text)
        if nutrition_verified:
            item.update(
                {
                    "nutritionServingSize": serving_size,
                    "energyKcal": float(energy) if energy is not None else None,
                    "proteinG": float(protein) if protein is not None else None,
                    "carbsG": float(carbs) if carbs is not None else None,
                    "fatG": float(fat) if fat is not None else None,
                    "fiberG": float(fiber) if fiber is not None else None,
                }
            )

    all_purchase_dates = sorted(
        {date.fromisoformat(p["date"]) for p in by_purchase.values()}
    )
    all_intervals = [
        (next_date - previous_date).days
        for previous_date, next_date in zip(all_purchase_dates, all_purchase_dates[1:])
        if (next_date - previous_date).days > 0
    ]

    co_purchases: dict[str, Counter[str]] = defaultdict(Counter)
    for purchase in by_purchase.values():
        product_ids = {entry["productId"] for entry in purchase["products"]}
        for product_id in product_ids:
            co_purchases[product_id].update(product_ids - {product_id})

    products: list[dict[str, Any]] = []
    for item in by_product.values():
        product_dates = sorted(item.pop("purchaseDates"))
        quantity_by_purchase = item.pop("quantityByPurchase")
        quantity_counts = Counter(quantity_by_purchase.values())
        product_intervals = [
            (next_date - previous_date).days
            for previous_date, next_date in zip(product_dates, product_dates[1:])
            if (next_date - previous_date).days > 0
        ]
        average_product_interval = (
            round(mean(product_intervals), 1)
            if len(product_intervals) >= 2
            else None
        )
        item["completedPurchaseCount"] = len(quantity_by_purchase)
        item["distinctPurchaseDates"] = len(product_dates)
        item["averageQuantityPerPurchase"] = round(
            sum(quantity_by_purchase.values()) / len(quantity_by_purchase), 1
        ) if quantity_by_purchase else None
        item["typicalQuantityPerPurchase"] = (
            min((quantity for quantity, count in quantity_counts.items() if count == max(quantity_counts.values())))
            if quantity_counts else None
        )
        item["averageIntervalDays"] = average_product_interval
        item["estimatedNextRepurchaseDate"] = (
            (product_dates[-1] + timedelta(days=round(mean(product_intervals)))).isoformat()
            if len(product_intervals) >= 2
            else None
        )
        item["purchaseDates"] = [d.isoformat() for d in product_dates[-24:]]
        item["purchaseTimes"] = sorted(set(item["purchaseTimes"]))[-24:]
        item["coPurchasedWith"] = [
            {
                "productId": other_id,
                "name": by_product[other_id]["name"],
                "purchaseCount": count,
            }
            for other_id, count in co_purchases[item["productId"]].most_common(5)
        ]
        products.append(item)

    products.sort(key=lambda item: (-item["unitsPurchased"], item["name"].casefold()))
    recent_purchases = sorted(
        by_purchase.values(), key=lambda purchase: (purchase["date"], purchase["time"] or "")
    )[-20:]
    for purchase in recent_purchases:
        purchase["products"] = purchase["products"][:20]

    return {
        "found": True,
        "purchaseCount": len(by_purchase),
        "distinctPurchaseDates": len(all_purchase_dates),
        "firstPurchaseDate": all_purchase_dates[0].isoformat() if all_purchase_dates else None,
        "lastPurchaseDate": all_purchase_dates[-1].isoformat() if all_purchase_dates else None,
        "averageIntervalDays": round(mean(all_intervals), 1) if len(all_intervals) >= 2 else None,
        "estimatedNextRepurchaseDate": (
            (all_purchase_dates[-1] + timedelta(days=round(mean(all_intervals)))).isoformat()
            if len(all_intervals) >= 2
            else None
        ),
        "seasonality": [
            {"month": month, "completedPurchases": count}
            for month, count in sorted(month_counts.items())
        ],
        "usualWeekdays": [
            {"weekday": weekday, "completedPurchases": count}
            for weekday, count in weekday_counts.most_common(3)
        ],
        "usualPurchaseHours": [
            {"hour": hour, "completedPurchases": count}
            for hour, count in hour_counts.most_common(3)
        ],
        "products": products[:50],
        "purchases": recent_purchases,
        "source": "compras concluídas reais (JOIN Customer → Purchase → PurchaseItem → Product); sem outros clientes",
    }
