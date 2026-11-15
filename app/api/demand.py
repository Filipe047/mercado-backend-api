from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.api.dependencies import AdminUser
from app.db.session import get_db
from app.models.entities import MonthlyDemand, Product
from app.schemas.contracts import MonthlyDemandOut, MonthlyDemandUpsert

router = APIRouter(prefix="/monthly-demand", tags=["Histórico mensal e IA"])
DB = Annotated[Session, Depends(get_db)]

@router.get("", response_model=list[MonthlyDemandOut])
def history(db: DB, admin: AdminUser, product_id: str | None = Query(None, alias="productId"), from_month: str | None = Query(None, alias="fromMonth"), to_month: str | None = Query(None, alias="toMonth")):
    stmt = select(MonthlyDemand).order_by(MonthlyDemand.month, MonthlyDemand.product_id)
    if product_id:
        stmt = stmt.where(MonthlyDemand.product_id == product_id)
    if from_month:
        stmt = stmt.where(MonthlyDemand.month >= from_month)
    if to_month:
        stmt = stmt.where(MonthlyDemand.month <= to_month)
    return list(db.scalars(stmt).all())

@router.put("", response_model=MonthlyDemandOut)
def upsert(payload: MonthlyDemandUpsert, db: DB, admin: AdminUser):
    if not db.get(Product, payload.product_id):
        raise HTTPException(404, "Produto não encontrado")
    row = db.scalar(select(MonthlyDemand).where(MonthlyDemand.month == payload.month, MonthlyDemand.product_id == payload.product_id))
    if row:
        row.registered_units = payload.registered_units
        row.visitor_units = payload.visitor_units
        row.source = payload.source
    else:
        row = MonthlyDemand(**payload.model_dump())
        db.add(row)
    db.commit()
    db.refresh(row)
    return row

@router.post("/import", response_model=list[MonthlyDemandOut])
def import_history(payload: list[MonthlyDemandUpsert], db: DB, admin: AdminUser):
    if len(payload) > 10000:
        raise HTTPException(413, "Importação limitada a 10.000 registos por pedido")
    product_ids = {row.product_id for row in payload}
    known = set(db.scalars(select(Product.id).where(Product.id.in_(product_ids))).all()) if product_ids else set()
    missing = product_ids - known
    if missing:
        raise HTTPException(422, f"Produto(s) inexistente(s): {', '.join(sorted(missing))}")
    try:
        rows = []
        for item in payload:
            row = db.scalar(select(MonthlyDemand).where(MonthlyDemand.month == item.month, MonthlyDemand.product_id == item.product_id))
            if row:
                row.registered_units = item.registered_units
                row.visitor_units = item.visitor_units
                row.source = item.source
            else:
                row = MonthlyDemand(**item.model_dump())
                db.add(row)
            rows.append(row)
        db.commit()
        for row in rows:
            db.refresh(row)
        return rows
    except Exception:
        db.rollback()
        raise
