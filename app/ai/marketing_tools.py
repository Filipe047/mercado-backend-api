from __future__ import annotations
from typing import Any
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session
from app.ai.contracts import ToolDefinition
from app.services.customer_habits import get_customer_purchase_habits

class CustomerHabitsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    profile_key: str = Field(min_length=20, max_length=64)

GET_CUSTOMER_PURCHASE_HABITS = ToolDefinition(
    "get_customer_purchase_habits",
    "Consulta somente métricas agregadas de compras concluídas do cliente associado a profile_key opaco desta geração. Devolve frequência, sazonalidade, horários habituais, intervalos e produtos recorrentes; nunca devolve transacções individuais, totais monetários, contactos, cartão ou SQL.",
    CustomerHabitsArgs,
)
MARKETING_TOOL_REGISTRY = {GET_CUSTOMER_PURCHASE_HABITS.name: GET_CUSTOMER_PURCHASE_HABITS}

def execute_marketing_tool(db: Session, name: str, arguments: Any, scopes: dict[str, str]) -> dict[str, Any]:
    """Execute only a registered, scoped read-only tool; no arbitrary SQL is accepted."""
    spec = MARKETING_TOOL_REGISTRY.get(name)
    if spec is None:
        return {"error": "Ferramenta não permitida."}
    if isinstance(arguments, str):
        import json
        try:
            arguments = json.loads(arguments)
        except (ValueError, TypeError):
            return {"error": "Argumentos inválidos para esta consulta."}
    try:
        parsed = spec.arguments_model.model_validate(arguments)
    except (ValidationError, TypeError, ValueError):
        return {"error": "Argumentos inválidos para esta consulta."}
    customer_id = scopes.get(parsed.profile_key)
    if customer_id is None:
        return {"error": "Perfil não disponível neste escopo."}
    profile = get_customer_purchase_habits(db, customer_id)
    if not profile.get("found"):
        return {"error": "Perfil de compras não disponível."}
    return {
        "purchaseCount": profile.get("purchaseCount", 0),
        "distinctPurchaseDates": profile.get("distinctPurchaseDates", 0),
        "firstPurchaseDate": profile.get("firstPurchaseDate"),
        "lastPurchaseDate": profile.get("lastPurchaseDate"),
        "averageIntervalDays": profile.get("averageIntervalDays"),
        "estimatedNextRepurchaseDate": profile.get("estimatedNextRepurchaseDate"),
        "seasonality": profile.get("seasonality", []),
        "usualWeekdays": profile.get("usualWeekdays", []),
        "usualPurchaseHours": profile.get("usualPurchaseHours", []),
        "products": [
            {
                "productId": product.get("productId"),
                "name": product.get("name"),
                "category": product.get("category"),
                "unitsPurchased": product.get("unitsPurchased", 0),
                "completedPurchaseCount": product.get("completedPurchaseCount", 0),
                "averageIntervalDays": product.get("averageIntervalDays"),
                "estimatedNextRepurchaseDate": product.get("estimatedNextRepurchaseDate"),
                "coPurchasedWith": product.get("coPurchasedWith", [])[:3],
            }
            for product in profile.get("products", [])[:20]
        ],
    }
