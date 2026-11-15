from datetime import date
from typing import Annotated
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from app.api.dependencies import AdminUser
from app.db.session import get_db
from app.schemas.contracts import CampaignCreate, CampaignDraftOut, CampaignDraftRequest, NotificationOut, NotificationRetryRequest
from app.services.notifications import calendar_events, create_campaign, draft_campaign_content, list_notifications, retry_individual_notification, transition_notification

router = APIRouter(tags=["Notificações", "Produtos"])
DB = Annotated[Session, Depends(get_db)]

@router.get("/notifications", response_model=list[NotificationOut])
def notifications(db: DB, admin: AdminUser):
    return list_notifications(db)

@router.get("/notifications/calendar", response_model=list[NotificationOut])
def notification_calendar(db: DB, admin: AdminUser,
    start_date: date = Query(alias="startDate"), end_date: date = Query(alias="endDate")):
    return calendar_events(db, start_date, end_date)

@router.post("/notifications/campaigns", response_model=NotificationOut, status_code=201)
def campaign(payload: CampaignCreate, db: DB, admin: AdminUser):
    return create_campaign(db, payload)

@router.post("/notifications/campaigns/draft", response_model=CampaignDraftOut)
def campaign_draft(payload: CampaignDraftRequest, admin: AdminUser):
    return draft_campaign_content(payload)

@router.post("/notifications/{notification_id}/approve", response_model=NotificationOut)
def approve(notification_id: str, db: DB, admin: AdminUser):
    return transition_notification(db, notification_id, approve=True)

@router.post("/notifications/{notification_id}/reject", response_model=NotificationOut)
def reject(notification_id: str, db: DB, admin: AdminUser):
    return transition_notification(db, notification_id, approve=False)

@router.post("/notifications/{notification_id}/retry", response_model=NotificationOut)
def retry(notification_id: str, payload: NotificationRetryRequest, db: DB, admin: AdminUser):
    if payload.acknowledge_possible_duplicate is not True:
        from fastapi import HTTPException
        raise HTTPException(422, "Confirme que o envio anterior pode ter sido aceite.")
    return retry_individual_notification(db, notification_id)
