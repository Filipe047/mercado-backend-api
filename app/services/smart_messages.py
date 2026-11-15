from __future__ import annotations

import json
import re
import time as time_module
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from statistics import mean
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.ai.contracts import ProviderConfigurationError, ProviderError
from app.ai.providers.factory import create_provider
from app.core.config import settings
from app.models.entities import Customer, Notification, Product, Purchase, PurchaseItem, StockRecord


class GeneratedMessage(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subject: str = Field(min_length=2, max_length=240)
    body: str = Field(min_length=10, max_length=1200)
    reason: str = Field(min_length=10, max_length=500)
    recommended_product_ids: list[str] = Field(default_factory=list, max_length=3)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _id() -> str:
    return f"SIM-{uuid4().hex}"


def _profile(db: Session, customer: Customer) -> dict:
    purchases = list(db.scalars(
        select(Purchase).where(Purchase.customer_id == customer.id, Purchase.status == "Concluída")
        .options(selectinload(Purchase.items).selectinload(PurchaseItem.product))
        .order_by(Purchase.date, Purchase.time)
    ).all())
    product_counter: Counter[str] = Counter()
    product_dates: defaultdict[str, list[date]] = defaultdict(list)
    hours: Counter[int] = Counter()
    months: Counter[int] = Counter()
    for purchase in purchases:
        try:
            hours[int(purchase.time.split(":")[0])] += 1
        except (ValueError, AttributeError):
            pass
        months[purchase.date.month] += 1
        for item in purchase.items:
            product_counter[item.product_id] += item.quantity
            product_dates[item.product_id].append(purchase.date)
    products = {p.id: p for p in db.scalars(select(Product).where(Product.id.in_(list(product_counter) or ["__none__"]))).all()}
    repeat_candidates = []
    for product_id, dates in product_dates.items():
        ordered = sorted(set(dates))
        if len(ordered) >= 2:
            intervals = [(b - a).days for a, b in zip(ordered, ordered[1:]) if (b - a).days > 0]
            if intervals:
                repeat_candidates.append({"productId": product_id, "productName": products.get(product_id).name if products.get(product_id) else product_id, "purchases": len(ordered), "averageIntervalDays": round(mean(intervals))})
    companions: Counter[str] = Counter()
    for purchase in purchases:
        ids = [item.product_id for item in purchase.items]
        for item_id in ids:
            if product_counter[item_id] == max(product_counter.values(), default=0):
                companions.update(other for other in ids if other != item_id)
    available = {p.id: p for p in db.scalars(select(Product).join(StockRecord, StockRecord.product_id == Product.id).where(Product.active.is_(True), StockRecord.on_hand > 0)).all()}
    recommended = []
    for product_id, _ in companions.most_common(5):
        if product_id in available and product_id not in product_counter:
            recommended.append({"id": product_id, "name": available[product_id].name, "category": available[product_id].category, "nutritionVerified": available[product_id].nutrition_verified})
        if len(recommended) == 3:
            break
    return {
        "purchaseCount": len(purchases),
        "productsBought": [{"id": pid, "name": products[pid].name, "units": units} for pid, units in product_counter.most_common(8) if pid in products],
        "repeatCandidates": repeat_candidates[:5],
        "usualPurchaseHour": hours.most_common(1)[0][0] if hours else None,
        "seasonalMonths": [month for month, _ in months.most_common(3)],
        "complementaryProducts": recommended,
    }


def _provider():
    provider = create_provider(settings)
    if provider is None:
        raise HTTPException(503, "Configure um fornecedor de IA para gerar mensagens inteligentes.")
    return provider


def generate_smart_messages(db: Session, customer_id: str | None = None) -> int:
    query = select(Customer).where(Customer.marketing_opt_in.is_(True)).order_by(Customer.name)
    if customer_id:
        query = query.where(Customer.id == customer_id)
    customers = list(db.scalars(query).all())
    if customer_id and not customers:
        raise HTTPException(404, "Cliente não encontrado ou sem consentimento de marketing")
    created = 0
    for customer in customers:
        profile = _profile(db, customer)
        if profile["purchaseCount"] == 0:
            continue
        provider = _provider()
        try:
            turn = provider.complete(
                system_prompt=(
                    "És especialista em relacionamento de uma mercearia em Angola. Cria uma mensagem comercial curta, natural e não repetitiva. "
                    "Usa somente os factos JSON. Personaliza com o marcador {nome}, nunca inventes preços, descontos, stock, benefícios de saúde ou necessidades médicas. "
                    "Recomenda até 3 produtos complementares apenas dos IDs fornecidos. Explica o motivo com base no histórico. Devolve apenas JSON com subject, body, reason e recommended_product_ids."
                ),
                history=[{"role": "user", "content": json.dumps(profile, ensure_ascii=False)}],
                tools=[],
            )
            if turn.tool_calls:
                raise ValueError("A geração não pode executar ferramentas")
            draft = GeneratedMessage.model_validate_json(turn.text)
            valid_ids = {item["id"] for item in profile["complementaryProducts"]} | {item["productId"] for item in profile["repeatCandidates"]}
            if any(item not in valid_ids for item in draft.recommended_product_ids):
                raise ValueError("Produto recomendado não pertence ao contexto validado")
            if db.scalar(select(Notification.id).where(Notification.dedupe_key == f"smart:{customer.id}" , Notification.status.in_(["pending_approval", "queued", "sending"]))):
                continue
            product_names = [p["name"] for p in profile["complementaryProducts"] if p["id"] in draft.recommended_product_ids]
            db.add(Notification(
                id=_id(), title=f"Mensagem inteligente para {customer.name}", category="smart_message",
                schedule_mode="fixed", scheduled_at=_now(), status="pending_approval", approval_required=True,
                customer_id=customer.id, product_id=draft.recommended_product_ids[0] if draft.recommended_product_ids else None,
                subject=draft.subject.strip(), body=draft.body.strip(), trigger_description=draft.reason.strip(),
                dedupe_key=f"smart:{customer.id}", recommended_products=json.dumps(product_names, ensure_ascii=False),
                recommendation_reason=draft.reason.strip(),
            ))
            db.commit(); created += 1
        except (ProviderConfigurationError, ProviderError) as exc:
            db.rollback()
            raise HTTPException(503, "A IA está indisponível neste momento. Tente novamente mais tarde.") from exc
        except (ValidationError, ValueError, json.JSONDecodeError) as exc:
            db.rollback()
            raise HTTPException(502, "A IA não devolveu uma mensagem válida para este cliente.") from exc
        finally:
            provider.close()
    return created


def list_smart_messages(db: Session) -> list[Notification]:
    return list(db.scalars(select(Notification).where(Notification.category == "smart_message").order_by(Notification.created_at.desc())).all())


def update_smart_message(db: Session, notification_id: str, subject: str, body: str) -> Notification:
    row = db.get(Notification, notification_id)
    if not row or row.category != "smart_message":
        raise HTTPException(404, "Mensagem inteligente não encontrada")
    if row.status not in {"pending_approval", "failed"}:
        raise HTTPException(409, "Só é possível editar mensagens pendentes ou falhadas")
    row.subject, row.body = subject.strip(), body.strip()
    row.status, row.last_error = "pending_approval", None
    db.commit(); db.refresh(row)
    return row


def approve_smart_message(db: Session, notification_id: str) -> Notification:
    row = db.get(Notification, notification_id)
    if not row or row.category != "smart_message":
        raise HTTPException(404, "Mensagem inteligente não encontrada")
    if row.status != "pending_approval":
        raise HTTPException(409, "A mensagem já foi revista")
    row.status, row.approval_required = "queued", False
    db.commit(); db.refresh(row)
    return row


def send_smart_messages(db: Session, ids: list[str], interval_seconds: int) -> dict:
    rows = list(db.scalars(select(Notification).where(Notification.category == "smart_message", Notification.id.in_(ids), Notification.status == "queued").order_by(Notification.created_at)).all())
    sent = failed = 0
    for index, row in enumerate(rows):
        if index and interval_seconds:
            time_module.sleep(interval_seconds)
        row.status, row.attempt_count = "sending", (row.attempt_count or 0) + 1
        db.commit()
        try:
            from app.services.notifications import _send_email
            customer = db.get(Customer, row.customer_id)
            if not customer or not customer.marketing_opt_in:
                raise ValueError("consentimento de marketing ausente")
            body = row.body.replace("{nome}", customer.name.split()[0])
            _send_email(customer.email, row.subject, body)
            row.status, row.sent_at, row.last_error = "sent", _now(), None
            sent += 1
        except Exception as exc:
            row.status = "failed"
            row.last_error = str(exc)[:480]
            failed += 1
        db.commit()
    return {"requested": len(ids), "queued": len(rows), "sent": sent, "failed": failed, "remaining": max(0, len(rows) - sent - failed)}


def retry_smart_message(db: Session, notification_id: str) -> Notification:
    row = db.get(Notification, notification_id)
    if not row or row.category != "smart_message":
        raise HTTPException(404, "Mensagem inteligente não encontrada")
    if row.status != "failed" or (row.attempt_count or 0) >= 3:
        raise HTTPException(409, "A mensagem não pode ser reenviada ou atingiu o limite de 3 tentativas")
    row.status, row.last_error = "queued", "Reenfileirada manualmente pelo gestor"
    db.commit(); db.refresh(row)
    return row
