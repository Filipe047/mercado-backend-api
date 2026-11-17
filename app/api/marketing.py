from typing import Annotated, Literal
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from app.api.dependencies import AdminUser
from app.db.session import get_db
from app.schemas.contracts import (CustomerHabitsOut, EligibleCustomer, GenerateMessagesRequest,
    GenerateMessagesResult, MarketingBatchProgress, MarketingMessageEdit, MarketingMessageOut,
    MarketingQueueRequest, MarketingQueueResult)
from app.services import marketing
from app.services.customer_habits import get_customer_purchase_habits

router = APIRouter(prefix="/marketing", tags=["Mensagens Inteligentes"])
DB = Annotated[Session, Depends(get_db)]
MessageStatus = Literal["draft", "approved", "queued", "sending", "sent", "failed"]

@router.get("/customers/eligible", response_model=list[EligibleCustomer])
def customers_eligible(db: DB, admin: AdminUser):
    return marketing.eligible_customers(db)

@router.get("/customers/{customerId}/habits", response_model=CustomerHabitsOut)
def customer_habits(customerId: str, db: DB, admin: AdminUser):
    profile = get_customer_purchase_habits(db, customerId)
    if not profile.get("found"):
        raise HTTPException(404, "Cliente não encontrado")
    return profile

@router.post("/messages/generate", response_model=GenerateMessagesResult)
def generate_messages(payload: GenerateMessagesRequest, db: DB, admin: AdminUser):
    return marketing.generate_messages(db, payload)

@router.get("/messages", response_model=list[MarketingMessageOut])
def messages(db: DB, admin: AdminUser, status: MessageStatus | None = Query(default=None)):
    return marketing.list_messages(db, status)

@router.patch("/messages/{id}", response_model=MarketingMessageOut)
def edit_message(id: str, payload: MarketingMessageEdit, db: DB, admin: AdminUser):
    return marketing.edit_message(db, id, payload.subject, payload.body)

@router.post("/messages/{id}/approve", response_model=MarketingMessageOut)
def approve_message(id: str, db: DB, admin: AdminUser):
    return marketing.approve_message(db, id)

@router.post("/messages/{id}/regenerate", response_model=MarketingMessageOut)
def regenerate_message(id: str, db: DB, admin: AdminUser):
    return marketing.regenerate_message(db, id)

@router.post("/queue", response_model=MarketingQueueResult, status_code=201)
def queue_messages(payload: MarketingQueueRequest, db: DB, admin: AdminUser):
    return marketing.enqueue_messages(db, payload)

@router.get("/batches", response_model=list[MarketingBatchProgress])
def batches(db: DB, admin: AdminUser):
    return marketing.list_batches(db)

@router.get("/batches/{batchId}", response_model=MarketingBatchProgress)
def batch(batchId: str, db: DB, admin: AdminUser):
    return marketing.get_batch(db, batchId)
