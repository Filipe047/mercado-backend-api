from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.api.dependencies import AdminUser
from app.db.session import get_db
from app.models.entities import Customer, Purchase, StockRecord
from app.schemas.contracts import APIError, AnalyticsDashboard, CustomerRecommendation, MonthlyTotal, ProductForecast, StrategicRecommendation
from app.services.catalog import list_stock
from app.services.ai_recommendations import RecommendationGenerationError, generate_ai_recommendations
from app.ai.contracts import ProviderConfigurationError, ProviderError
from app.services.forecast import build_forecasts, customer_recommendation, monthly_totals
from app.services.sales import list_purchases

router = APIRouter(prefix="/analytics", tags=["Análises e recomendações"])
DB = Annotated[Session, Depends(get_db)]
LUANDA = ZoneInfo("Africa/Luanda")

@router.get("/dashboard", response_model=AnalyticsDashboard)
def dashboard(db: DB, admin: AdminUser):
    today = datetime.now(LUANDA).date()
    total = db.scalar(select(func.coalesce(func.sum(Purchase.total), 0))) or 0
    today_count = db.scalar(select(func.count()).select_from(Purchase).where(Purchase.date == today)) or 0
    customer_count = db.scalar(select(func.count()).select_from(Customer)) or 0
    alerts = list_stock(db, below_minimum=True)
    return {"totalSales": total, "purchasesToday": today_count, "registeredCustomers": customer_count, "productsToRestock": len(alerts), "purchases": list_purchases(db, limit=5), "stockAlerts": alerts}

@router.get("/forecasts", response_model=list[ProductForecast])
def forecasts(db: DB, admin: AdminUser):
    return build_forecasts(db)

@router.get("/monthly-totals", response_model=list[MonthlyTotal])
def monthly_history_totals(db: DB, admin: AdminUser):
    return monthly_totals(db)

@router.get(
    "/recommendations",
    response_model=list[StrategicRecommendation],
    description="Gera acções estratégicas com IA, fundamentadas em indicadores reais e consultas de leitura. Requer provider LLM configurado.",
    responses={
        502: {"model": APIError, "description": "A selecção devolvida pela IA não pôde ser validada."},
        503: {"model": APIError, "description": "Provider de IA não configurado ou temporariamente indisponível."},
    },
)
def recommendations(db: DB, admin: AdminUser):
    try:
        return generate_ai_recommendations(db)
    except ProviderConfigurationError as exc:
        raise HTTPException(status_code=503, detail="As sugestões da IA estão indisponíveis neste momento.") from exc
    except ProviderError as exc:
        if exc.status_code == 503:
            detail = "O provider externo de IA está temporariamente indisponível. Tente novamente mais tarde."
            if exc.detail:
                detail += f" Detalhe do fornecedor: {exc.detail}"
            raise HTTPException(status_code=503, detail=detail) from exc
        raise HTTPException(status_code=503, detail="A IA não está disponível para gerar novas sugestões. Tente novamente mais tarde.") from exc
    except RecommendationGenerationError as exc:
        raise HTTPException(status_code=502, detail="Não foi possível validar as sugestões geradas. Tente novamente.") from exc

@router.get("/customer-recommendation", response_model=CustomerRecommendation)
def customer_suggestion(db: DB, admin: AdminUser, customer_id: str | None = Query(None, alias="customerId")):
    return customer_recommendation(db, customer_id)
