from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.api.dependencies import AdminUser
from app.db.session import get_db
from app.models.entities import Supplier
from app.schemas.contracts import SupplierCreate, SupplierOut

router = APIRouter(prefix="/suppliers", tags=["Fornecedores"])
DB = Annotated[Session, Depends(get_db)]

@router.get("", response_model=list[SupplierOut])
def suppliers(db: DB, admin: AdminUser, active: bool | None = True):
    stmt = select(Supplier).order_by(Supplier.id)
    if active is not None:
        stmt = stmt.where(Supplier.active.is_(active))
    return list(db.scalars(stmt).all())

@router.get("/{supplierId}", response_model=SupplierOut)
def supplier(supplierId: str, db: DB, admin: AdminUser):
    row = db.get(Supplier, supplierId)
    if not row:
        raise HTTPException(404, "Fornecedor não encontrado")
    return row

@router.post("", response_model=SupplierOut, status_code=201)
def create(payload: SupplierCreate, db: DB, admin: AdminUser):
    ids = db.scalars(select(Supplier.id)).all()
    largest = max((int(value.rsplit("-", 1)[-1]) for value in ids if value.rsplit("-", 1)[-1].isdigit()), default=0)
    row = Supplier(id=f"FOR-{largest + 1:03d}", **payload.model_dump())
    db.add(row)
    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(409, "Já existe fornecedor com este email") from exc
    db.refresh(row)
    return row
