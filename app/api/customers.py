from typing import Annotated
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from app.api.dependencies import AdminUser
from app.db.session import get_db
from app.schemas.contracts import CustomerCreate, CustomerOut, CustomerUpdate
from app.services.customers import create_customer, get_customer, list_customers, update_customer

router = APIRouter(prefix="/customers", tags=["Clientes"])
DB = Annotated[Session, Depends(get_db)]

@router.get("", response_model=list[CustomerOut])
def customers(db: DB, admin: AdminUser, q: str | None = None, status: str | None = None):
    return list_customers(db, q=q, status=status)

@router.get("/{customerId}", response_model=CustomerOut)
def customer(customerId: str, db: DB, admin: AdminUser):
    return get_customer(db, customerId)

@router.post("", response_model=CustomerOut, status_code=201)
def create(payload: CustomerCreate, db: DB, admin: AdminUser):
    return create_customer(db, payload)

@router.patch("/{customerId}", response_model=CustomerOut)
def patch(customerId: str, payload: CustomerUpdate, db: DB, admin: AdminUser):
    return update_customer(db, customerId, payload)
