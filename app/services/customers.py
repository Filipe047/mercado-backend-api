from datetime import date, datetime
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from fastapi import HTTPException
from app.models.entities import Customer
from app.schemas.contracts import CustomerCreate, CustomerUpdate

def list_customers(db: Session, q: str | None = None, status: str | None = None) -> list[Customer]:
    stmt = select(Customer).order_by(Customer.name)
    if q:
        term = f"%{q.strip()}%"
        stmt = stmt.where(or_(Customer.id.ilike(term), Customer.card_id.ilike(term), Customer.name.ilike(term), Customer.email.ilike(term), Customer.phone.ilike(term)))
    if status:
        stmt = stmt.where(Customer.status == status)
    return list(db.scalars(stmt).all())

def get_customer(db: Session, customer_id: str) -> Customer:
    customer = db.get(Customer, customer_id)
    if not customer:
        raise HTTPException(404, "Cliente não encontrado")
    return customer

def create_customer(db: Session, data: CustomerCreate) -> Customer:
    email = str(data.email).strip().lower()
    if db.scalar(select(Customer.id).where(func.lower(Customer.email) == email)):
        raise HTTPException(409, "Já existe um cliente com este email")
    largest = 0
    for customer_id, card_id in db.execute(select(Customer.id, Customer.card_id)):
        for value in (customer_id, card_id):
            suffix = value.rsplit("-", 1)[-1]
            largest = max(largest, int(suffix) if suffix.isdigit() else 0)
    number = largest + 1
    while db.get(Customer, f"CLI-{number:04d}") or db.scalar(select(Customer.id).where(Customer.card_id == f"CART-{number:04d}")):
        number += 1
    customer = Customer(id=f"CLI-{number:04d}", card_id=f"CART-{number:04d}", name=data.name.strip(), email=email, phone=data.phone.strip(), since=date.today(), spend=0, visits=0, favorite="Sem histórico", status="Novo", marketing_opt_in=data.marketing_opt_in, marketing_consent_at=(data.marketing_consent_at or datetime.now().astimezone()) if data.marketing_opt_in else None)
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return customer

def update_customer(db: Session, customer_id: str, data: CustomerUpdate) -> Customer:
    customer = get_customer(db, customer_id)
    values = data.model_dump(exclude_unset=True)
    if "email" in values and values["email"]:
        values["email"] = str(values["email"]).lower()
        duplicate = db.scalar(select(Customer.id).where(func.lower(Customer.email) == values["email"], Customer.id != customer_id))
        if duplicate:
            raise HTTPException(409, "Já existe um cliente com este email")
    if values.get("marketing_opt_in") is True and not values.get("marketing_consent_at") and not customer.marketing_opt_in:
        values["marketing_consent_at"] = datetime.now().astimezone()
    if values.get("marketing_opt_in") is False or (customer.marketing_opt_in is False and values.get("marketing_opt_in") is not True):
        values["marketing_consent_at"] = None
    for key, value in values.items():
        setattr(customer, key, value)
    db.commit()
    db.refresh(customer)
    return customer
