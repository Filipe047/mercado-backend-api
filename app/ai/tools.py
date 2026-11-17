from __future__ import annotations
import logging
import json
from datetime import date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from typing import Annotated
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session
from app.ai.contracts import ToolDefinition
from app.models.entities import Customer, MonthlyDemand, Product, Purchase, PurchaseItem, StockRecord, Supplier
from app.services.forecast import build_forecasts
from app.services.customer_habits import get_customer_purchase_habits

logger = logging.getLogger(__name__)
LUANDA = ZoneInfo("Africa/Luanda")


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PeriodSegmentArgs(ToolArgs):
    period: Literal["current_month", "last_7_days", "last_30_days", "last_90_days"] = "last_30_days"
    segment: Literal["all", "registered", "visitor"] = "all"


class TopProductsArgs(PeriodSegmentArgs):
    limit: int = Field(default=5, ge=1, le=20)


class StockRiskArgs(ToolArgs):
    limit: int = Field(default=10, ge=1, le=30)
    coverage_threshold_days: int = Field(default=7, ge=1, le=60)


class RestockArgs(ToolArgs):
    limit: int = Field(default=10, ge=1, le=30)


class MonthlyHistoryArgs(ToolArgs):
    months: int = Field(default=12, ge=1, le=36)
    product_id: str | None = Field(default=None, max_length=32)


class CustomerMetricsArgs(ToolArgs):
    customer_id: str | None = Field(default=None, max_length=32)


class CustomerPurchaseHabitsArgs(ToolArgs):
    customer_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]


class ProductLookupArgs(ToolArgs):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    limit: int = Field(default=10, ge=1, le=20)


def _period_range(period: str) -> tuple[date, date]:
    today = datetime.now(LUANDA).date()
    if period == "current_month":
        return today.replace(day=1), today
    days = {"last_7_days": 7, "last_30_days": 30, "last_90_days": 90}.get(period, 30)
    return today - timedelta(days=days - 1), today


def _purchase_filters(period: str, segment: str) -> list[Any]:
    start_date, end_date = _period_range(period)
    filters: list[Any] = [Purchase.date >= start_date, Purchase.date <= end_date, Purchase.status == "Concluída"]
    if segment == "registered":
        filters.append(Purchase.customer_id.is_not(None))
    elif segment == "visitor":
        filters.append(Purchase.customer_id.is_(None))
    return filters


def _sales_totals(db: Session, filters: list[Any]) -> dict[str, Any]:
    count, total = db.execute(select(func.count(Purchase.id), func.coalesce(func.sum(Purchase.total), 0)).where(*filters)).one()
    purchase_count = int(count or 0)
    sales = float(total or 0)
    return {"purchases": purchase_count, "salesKz": round(sales, 2), "averageTicketKz": round(sales / purchase_count, 2) if purchase_count else 0}


def _sales_summary(db: Session, args: PeriodSegmentArgs) -> dict[str, Any]:
    start_date, end_date = _period_range(args.period)
    selected = _sales_totals(db, _purchase_filters(args.period, args.segment))
    result: dict[str, Any] = {"period": args.period, "fromDate": start_date.isoformat(), "toDate": end_date.isoformat(), "segment": args.segment, "currency": "AOA", **selected}
    if args.segment == "all":
        result["bySegment"] = {
            key: _sales_totals(db, _purchase_filters(args.period, key))
            for key in ("registered", "visitor")
        }
    return result


def _top_products(db: Session, args: TopProductsArgs) -> dict[str, Any]:
    start_date, end_date = _period_range(args.period)
    units = func.sum(PurchaseItem.quantity)
    revenue = func.sum(PurchaseItem.quantity * PurchaseItem.price)
    query = (select(Product.id, Product.name, Product.category, Product.unit, units.label("units"), revenue.label("revenue"))
             .join(PurchaseItem, PurchaseItem.product_id == Product.id)
             .join(Purchase, PurchaseItem.purchase_id == Purchase.id)
             .where(Product.active.is_(True), Purchase.date >= start_date, Purchase.date <= end_date, Purchase.status == "Concluída"))
    if args.segment == "registered":
        query = query.where(Purchase.customer_id.is_not(None))
    elif args.segment == "visitor":
        query = query.where(Purchase.customer_id.is_(None))
    rows = db.execute(query.group_by(Product.id, Product.name, Product.category, Product.unit).order_by(desc(units), Product.name).limit(args.limit)).all()
    return {
        "period": args.period, "fromDate": start_date.isoformat(), "toDate": end_date.isoformat(),
        "segment": args.segment, "currency": "AOA",
        "products": [{"productId": r.id, "name": r.name, "category": r.category, "unit": r.unit, "unitsSold": int(r.units or 0), "salesKz": round(float(r.revenue or 0), 2)} for r in rows],
    }


def _stock_rows(db: Session) -> list[dict[str, Any]]:
    return build_forecasts(db)


def _stock_risk(db: Session, args: StockRiskArgs) -> dict[str, Any]:
    forecasts = _stock_rows(db)
    rows = []
    for item in forecasts:
        below_minimum = item["onHand"] <= item["minimum"]
        low_cover = item["monthlyUnits"] > 0 and item["daysOfCover"] <= args.coverage_threshold_days
        if not (below_minimum or low_cover):
            continue
        rows.append({
            "productId": item["product"].id, "name": item["product"].name, "unit": item["product"].unit,
            "onHand": item["onHand"], "minimum": item["minimum"], "monthlyDemandForecast": item["monthlyUnits"],
            "daysOfCover": item["daysOfCover"] if item["monthlyUnits"] else None,
            "reorderUnits": item["reorderUnits"], "confidence": item["confidence"],
            "risk": "below_minimum" if below_minimum else "low_cover",
        })
    rows.sort(key=lambda row: (row["risk"] != "below_minimum", row["daysOfCover"] if row["daysOfCover"] is not None else 10**6))
    return {"items": rows[:args.limit], "count": len(rows), "coverageThresholdDays": args.coverage_threshold_days, "note": "A cobertura só é calculada quando existe procura positiva observada ou prevista."}


def _restock_plan(db: Session, args: RestockArgs) -> dict[str, Any]:
    forecasts = _stock_rows(db)
    suppliers = list(db.scalars(select(Supplier).where(Supplier.active.is_(True))).all())
    result = []
    for item in forecasts:
        if item["reorderUnits"] <= 0:
            continue
        product = item["product"]
        supplier = next((s for s in suppliers if product.category.casefold() in s.category.casefold()), None)
        lead_time = supplier.lead_time if supplier else 3
        days_cover = item["daysOfCover"] if item["monthlyUnits"] else None
        if item["onHand"] <= item["minimum"]:
            timing = "rever agora: stock no mínimo ou abaixo"
        elif days_cover is None:
            timing = "rever nível mínimo; sem histórico suficiente para estimar a data"
        elif days_cover <= lead_time + 7:
            timing = "planear reposição agora considerando prazo de entrega e margem de segurança"
        else:
            timing = f"rever em cerca de {max(0, days_cover - lead_time - 7)} dias"
        result.append({
            "productId": product.id, "name": product.name, "category": product.category, "unit": product.unit,
            "onHand": item["onHand"], "minimum": item["minimum"], "monthlyDemandForecast": item["monthlyUnits"],
            "daysOfCover": days_cover, "supplierLeadTimeDays": lead_time,
            "suggestedQuantity": item["reorderUnits"], "confidence": item["confidence"], "timing": timing,
        })
    result.sort(key=lambda row: (row["onHand"] > row["minimum"], row["daysOfCover"] if row["daysOfCover"] is not None else 10**6))
    return {"items": result[:args.limit], "count": len(result), "method": "previsão determinística do backend; não cria encomendas"}


def _monthly_history(db: Session, args: MonthlyHistoryArgs) -> dict[str, Any]:
    filters = [MonthlyDemand.source != "demo-synthetic"]
    if args.product_id:
        filters.append(MonthlyDemand.product_id == args.product_id)
    rows = db.execute(
        select(MonthlyDemand.month, func.sum(MonthlyDemand.registered_units), func.sum(MonthlyDemand.visitor_units))
        .where(*filters).group_by(MonthlyDemand.month).order_by(desc(MonthlyDemand.month)).limit(args.months)
    ).all()
    history = [{"month": row[0], "registeredUnits": int(row[1] or 0), "visitorUnits": int(row[2] or 0), "totalUnits": int((row[1] or 0) + (row[2] or 0))} for row in reversed(rows)]
    return {"productId": args.product_id, "months": history, "count": len(history), "sourcePolicy": "exclui registos demo-synthetic"}


def _customer_metrics(db: Session, args: CustomerMetricsArgs) -> dict[str, Any]:
    if not args.customer_id:
        total = int(db.scalar(select(func.count(Customer.id))) or 0)
        spend = float(db.scalar(select(func.coalesce(func.sum(Customer.spend), 0))) or 0)
        average_visits = float(db.scalar(select(func.coalesce(func.avg(Customer.visits), 0))) or 0)
        statuses = db.execute(select(Customer.status, func.count(Customer.id)).group_by(Customer.status)).all()
        categories = db.execute(
            select(Product.category, func.sum(PurchaseItem.quantity).label("units"), func.count(func.distinct(Purchase.id)).label("purchases"))
            .join(PurchaseItem, PurchaseItem.product_id == Product.id)
            .join(Purchase, PurchaseItem.purchase_id == Purchase.id)
            .where(Purchase.customer_id.is_not(None), Purchase.status == "Concluída")
            .group_by(Product.category)
            .order_by(desc("units"), Product.category)
            .limit(8)
        ).all()
        return {
            "scope": "all_customers",
            "customerCount": total,
            "registeredSpendKz": round(spend, 2),
            "averageVisits": round(average_visits, 2),
            "topCategoriesPurchased": [{"category": str(category), "units": int(units or 0), "purchases": int(purchases or 0)} for category, units, purchases in categories],
            "byStatus": {str(status): int(count) for status, count in statuses},
            "piiIncluded": False,
        }
    customer = db.get(Customer, args.customer_id)
    if customer is None:
        return {"error": "Cliente não encontrado."}
    count, total, last_date = db.execute(
        select(func.count(Purchase.id), func.coalesce(func.sum(Purchase.total), 0), func.max(Purchase.date))
        .where(Purchase.customer_id == customer.id, Purchase.status == "Concluída")
    ).one()
    purchased = db.execute(
        select(Product.id, Product.name, func.sum(PurchaseItem.quantity).label("units"))
        .join(PurchaseItem, PurchaseItem.product_id == Product.id)
        .join(Purchase, PurchaseItem.purchase_id == Purchase.id)
        .where(Purchase.customer_id == customer.id, Purchase.status == "Concluída")
        .group_by(Product.id, Product.name).order_by(desc("units")).limit(5)
    ).all()
    purchased_categories = db.execute(
        select(Product.category, func.sum(PurchaseItem.quantity).label("units"), func.count(func.distinct(Purchase.id)).label("purchases"))
        .join(PurchaseItem, PurchaseItem.product_id == Product.id)
        .join(Purchase, PurchaseItem.purchase_id == Purchase.id)
        .where(Purchase.customer_id == customer.id, Purchase.status == "Concluída")
        .group_by(Product.category).order_by(desc("units"), Product.category).limit(5)
    ).all()
    return {
        "scope": "one_customer", "customerId": customer.id, "visits": customer.visits,
        "lifetimeSpendKz": round(float(customer.spend or 0), 2),
        "status": customer.status, "completedPurchases": int(count or 0), "purchaseTotalKz": round(float(total or 0), 2),
        "lastPurchaseDate": last_date.isoformat() if last_date else None,
        "topProducts": [{"productId": row.id, "name": row.name, "units": int(row.units or 0)} for row in purchased],
        "topCategoriesPurchased": [{"category": str(category), "units": int(units or 0), "purchases": int(purchases or 0)} for category, units, purchases in purchased_categories],
        "piiIncluded": False,
    }


def _customer_purchase_habits(db: Session, args: CustomerPurchaseHabitsArgs) -> dict[str, Any]:
    profile = get_customer_purchase_habits(db, args.customer_id)
    if not profile.get("found"):
        return {"error": "Cliente não encontrado."}
    return profile


def _product_lookup(db: Session, args: ProductLookupArgs) -> dict[str, Any]:
    query_text = args.query.strip()
    products = list(db.scalars(select(Product).where(Product.active.is_(True), (Product.id == query_text) | Product.name.ilike(f"%{query_text}%")).order_by(Product.name).limit(args.limit)).all())
    stock_map = {row.product_id: row for row in db.scalars(select(StockRecord).where(StockRecord.product_id.in_([p.id for p in products]))).all()} if products else {}
    return {"products": [{
        "productId": product.id, "name": product.name, "category": product.category, "unit": product.unit,
        "priceKz": float(product.price), "onHand": stock_map[product.id].on_hand if product.id in stock_map else 0,
        "minimum": stock_map[product.id].minimum if product.id in stock_map else 0,
    } for product in products], "count": len(products), "currency": "AOA"}


TOOL_SPECS: tuple[ToolDefinition, ...] = (
    ToolDefinition("get_sales_summary", "Resume vendas realizadas num período e separa compras de clientes registados e avulsos. Use para totais, volume, ticket médio e comparação de segmentos.", PeriodSegmentArgs),
    ToolDefinition("get_top_selling_products", "Lista produtos activos ordenados por unidades realmente vendidas no período indicado. Use para perguntas sobre maior procura/vendas.", TopProductsArgs),
    ToolDefinition("get_stock_risks", "Consulta produtos no mínimo/abaixo do mínimo ou com cobertura real prevista baixa. A cobertura sem histórico não é inventada.", StockRiskArgs),
    ToolDefinition("get_restock_plan", "Calcula quantidades e timing sugeridos a partir do stock e da previsão determinística do backend. É somente recomendação: nunca cria encomendas.", RestockArgs),
    ToolDefinition("get_monthly_demand_history", "Consulta histórico mensal agregado por segmento, excluindo dados marcados demo-synthetic. Use para sazonalidade e padrões de consumo.", MonthlyHistoryArgs),
    ToolDefinition("get_customer_metrics", "Consulta métricas agregadas e comportamento de compra. Sem customer_id devolve contagens, média de visitas e categorias calculadas das compras concluídas; com ID devolve visitas, gasto e produtos/categorias comprados. Nunca inclui email, telefone, nome, número de cartão ou texto livre de perfil.", CustomerMetricsArgs),
    ToolDefinition("get_customer_purchase_habits", "Analisa os hábitos de compra de um único cliente identificado pelo customer_id: frequência, produtos adquiridos, datas e horas observadas, intervalo médio, recompra provável, sazonalidade mensal e produtos comprados em conjunto. Devolve apenas factos de compras concluídas; nunca inclui contactos ou dados pessoais. Use para perguntas de hábitos, frequência ou recompra de um cliente.", CustomerPurchaseHabitsArgs),
    ToolDefinition("lookup_products", "Procura produtos activos por ID ou nome e devolve preço/stock para responder a perguntas de catálogo.", ProductLookupArgs),
)
TOOL_MAP = {tool.name: tool for tool in TOOL_SPECS}
HANDLERS = {
    "get_sales_summary": _sales_summary,
    "get_top_selling_products": _top_products,
    "get_stock_risks": _stock_risk,
    "get_restock_plan": _restock_plan,
    "get_monthly_demand_history": _monthly_history,
    "get_customer_metrics": _customer_metrics,
    "get_customer_purchase_habits": _customer_purchase_habits,
    "lookup_products": _product_lookup,
}


def execute_tool(db: Session, name: str, arguments: Any) -> dict[str, Any]:
    """Execute apenas consultas registradas; nunca aceita SQL ou nomes dinâmicos de tabela."""
    spec = TOOL_MAP.get(name)
    handler = HANDLERS.get(name)
    if spec is None or handler is None:
        return {"error": "Ferramenta não permitida."}
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            return {"error": "Argumentos inválidos para esta consulta."}
    try:
        parsed = spec.arguments_model.model_validate(arguments)
    except (ValidationError, TypeError, ValueError):
        return {"error": "Argumentos inválidos para esta consulta."}
    try:
        return handler(db, parsed)
    except Exception as exc:
        logger.error("Read-only assistant tool failed: name=%s type=%s", name, type(exc).__name__)
        return {"error": "A consulta não pôde ser concluída."}
