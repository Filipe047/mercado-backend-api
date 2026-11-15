from datetime import date
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from app.api.dependencies import AdminUser
from app.db.session import get_db
from app.schemas.contracts import PurchaseCreate, PurchaseOut
from app.services.sales import create_purchase, get_purchase, list_purchases

router = APIRouter(prefix="/purchases", tags=["Compras e caixa"])
DB = Annotated[Session, Depends(get_db)]

@router.get("", response_model=list[PurchaseOut])
def purchases(db: DB, admin: AdminUser, customer_id: str | None = Query(None, alias="customerId"), segment: Literal["registered", "visitor"] | None = None, status: str | None = None, start_date: date | None = Query(None, alias="startDate"), end_date: date | None = Query(None, alias="endDate"), limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    if start_date and end_date and start_date > end_date:
        from fastapi import HTTPException
        raise HTTPException(422, "startDate não pode ser posterior a endDate")
    return list_purchases(db, customer_id=customer_id, segment=segment, status=status, start_date=start_date, end_date=end_date, limit=limit, offset=offset)

@router.get("/{purchaseId}", response_model=PurchaseOut)
def purchase(purchaseId: str, db: DB, admin: AdminUser):
    return get_purchase(db, purchaseId)

@router.post("", response_model=PurchaseOut, status_code=201)
def create(payload: PurchaseCreate, db: DB, admin: AdminUser):
    return create_purchase(db, payload)
