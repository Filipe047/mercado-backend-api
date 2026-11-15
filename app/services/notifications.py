from __future__ import annotations

import re
import smtplib
from datetime import date, datetime, time, timedelta, timezone
from email.message import EmailMessage
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.models.entities import Customer, Notification, Product, Purchase, PurchaseItem, StockRecord
from app.schemas.contracts import CampaignCreate, CampaignDraftOut, CampaignDraftRequest


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _new_id() -> str:
    return f"NTF-{uuid4().hex}"


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def create_campaign(db: Session, data: CampaignCreate) -> Notification:
    row = Notification(id=_new_id(), title=data.title, category=data.category,
        schedule_mode="fixed", scheduled_at=data.scheduled_at, status="pending_approval",
        approval_required=True, subject=data.subject, body=data.body,
        dedupe_key=f"campaign:{uuid4().hex}")
    db.add(row); db.commit(); db.refresh(row)
    return row


def list_notifications(db: Session) -> list[Notification]:
    return list(db.scalars(select(Notification).order_by(Notification.scheduled_at, Notification.created_at)).all())


def transition_notification(db: Session, notification_id: str, *, approve: bool) -> Notification:
    row = db.get(Notification, notification_id)
    if row is None:
        raise HTTPException(404, "Notificação não encontrada")
    if row.status != "pending_approval":
        raise HTTPException(409, "A notificação já não está pendente de aprovação")
    if approve and _as_utc(row.scheduled_at) <= _now():
        raise HTTPException(409, "A data passou. Crie uma nova campanha com uma data futura antes de aprovar.")
    row.status = "scheduled" if approve else "cancelled"
    db.commit(); db.refresh(row)
    return row


def _eligible_buyers(db: Session, product_id: str) -> list[Customer]:
    rows = db.execute(
        select(
            Purchase.customer_id,
            PurchaseItem.product_id,
            func.sum(PurchaseItem.quantity).label("units"),
            func.count(func.distinct(Purchase.date)).label("purchase_dates"),
        )
        .join(PurchaseItem, PurchaseItem.purchase_id == Purchase.id)
        .join(Customer, Customer.id == Purchase.customer_id)
        .where(
            Purchase.customer_id.is_not(None),
            Purchase.status == "Concluída",
            Customer.marketing_opt_in.is_(True),
        )
        .group_by(Purchase.customer_id, PurchaseItem.product_id)
    ).all()
    by_customer: dict[str, list[tuple[str, int, int]]] = {}
    for customer_id, bought_product_id, units, purchase_dates in rows:
        by_customer.setdefault(customer_id, []).append(
            (bought_product_id, int(units or 0), int(purchase_dates or 0))
        )
    eligible = []
    for customer_id, products in by_customer.items():
        top_score = max((units, dates) for _, units, dates in products)
        if any(
            bought_product_id == product_id and dates >= 2 and (units, dates) == top_score
            for bought_product_id, units, dates in products
        ):
            customer = db.get(Customer, customer_id)
            if customer and customer.marketing_opt_in:
                eligible.append(customer)
    return eligible


def notify_restock_transition(db: Session, product_id: str, transition_key: str) -> int:
    product = db.get(Product, product_id)
    stock = db.get(StockRecord, product_id)
    if not product or not product.active or not stock or stock.on_hand <= 0:
        return 0
    customers = _eligible_buyers(db, product_id)
    added = 0
    for customer in customers:
        dedupe = f"restock:{transition_key}:{product_id}:{customer.id}"
        if db.scalar(select(Notification.id).where(Notification.dedupe_key == dedupe)):
            continue
        db.add(Notification(id=_new_id(), title=f"{product.name} voltou ao stock", category="stock_restock",
            schedule_mode="fixed", scheduled_at=_now(), status="scheduled", approval_required=False,
            customer_id=customer.id, product_id=product.id, subject=f"{product.name} voltou a estar disponível",
            body=f"Olá, o produto {product.name} que já comprou voltou a estar disponível na loja. Consulte a loja para verificar a disponibilidade actual.",
            trigger_description="Reposição detectada após transição de stock de zero para positivo.", dedupe_key=dedupe))
        added += 1
    if added:
        db.commit()
    return added


def calendar_events(db: Session, start_date: date, end_date: date) -> list[dict]:
    if start_date > end_date:
        raise HTTPException(422, "startDate não pode ser posterior a endDate")
    start = datetime.combine(start_date, time.min, tzinfo=timezone.utc)
    end = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=timezone.utc)
    fixed = list(db.scalars(select(Notification).where(Notification.scheduled_at >= start, Notification.scheduled_at < end, Notification.status.notin_(["cancelled", "failed"])).order_by(Notification.scheduled_at)).all())
    events = [row for row in fixed]
    materialized_dynamic = {
        (row.customer_id, row.product_id, _as_utc(row.scheduled_at).date())
        for row in fixed
        if row.category == "personalized_recommendation"
        and row.schedule_mode == "dynamic"
        and row.customer_id
        and row.product_id
    }
    # Forecast-only entries: purchase dates must be distinct, real completed purchases.
    receipts = db.execute(select(Purchase.customer_id, PurchaseItem.product_id, Purchase.date)
        .join(PurchaseItem, PurchaseItem.purchase_id == Purchase.id)
        .where(Purchase.customer_id.is_not(None), Purchase.status == "Concluída")
        .order_by(Purchase.customer_id, PurchaseItem.product_id, Purchase.date)).all()
    grouped: dict[tuple[str, str], set[date]] = {}
    for cust_id, product_id, purchased in receipts:
        grouped.setdefault((cust_id, product_id), set()).add(purchased)
    for (cust_id, product_id), dates in grouped.items():
        ordered = sorted(dates)
        if len(ordered) < 3:
            continue
        intervals = [(b-a).days for a, b in zip(ordered, ordered[1:]) if (b-a).days > 0]
        if len(intervals) < 2:
            continue
        cycle = round(sum(intervals) / len(intervals))
        if cycle <= 0:
            continue
        opportunity = ordered[-1] + timedelta(days=cycle)
        if opportunity < start_date or opportunity > end_date or opportunity > date.today() + timedelta(days=60):
            continue
        if (cust_id, product_id, opportunity) in materialized_dynamic:
            continue
        customer = db.get(Customer, cust_id); product = db.get(Product, product_id); stock = db.get(StockRecord, product_id)
        if not customer or not customer.marketing_opt_in or not product or not product.active or not stock or stock.on_hand <= 0:
            continue
        events.append({"id": f"forecast-{cust_id}-{product_id}-{opportunity.isoformat()}", "title": f"Previsão de recompra: {product.name}",
            "category": "personalized_recommendation", "schedule_mode": "dynamic",
            "scheduled_at": datetime.combine(opportunity, time(hour=9), tzinfo=timezone.utc), "status": "scheduled",
            "approval_required": False, "customer_id": cust_id, "product_id": product_id,
            "subject": "Previsão de oportunidade de recompra", "body": "Evento preditivo calculado a partir de compras históricas; não é um email preparado nem enviado.",
            "created_at": datetime.now(timezone.utc), "trigger_description": f"Previsão informativa baseada em {len(ordered)} datas reais observadas e média de {cycle} dias entre compras; não é compromisso de compra."})
    def sort_date(row):
        value = row.scheduled_at if isinstance(row, Notification) else row["scheduled_at"]
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
    return sorted(events, key=sort_date)


def _validated_recipient(db: Session, row: Notification) -> tuple[str, Product | None]:
    customer = db.get(Customer, row.customer_id) if row.customer_id else None
    if row.customer_id and (not customer or not customer.marketing_opt_in):
        raise ValueError("consentimento ausente ou revogado")
    product = db.get(Product, row.product_id) if row.product_id else None
    if row.product_id:
        stock = db.get(StockRecord, row.product_id)
        if not product or not product.active or not stock or stock.on_hand <= 0:
            raise ValueError("produto indisponível")
    if not customer:
        raise ValueError("campanha sem destinatário individual; requer segmentação implementada")
    return customer.email, product


def _send_email(recipient: str, subject: str, body: str) -> None:
    if not settings.smtp_configured:
        raise RuntimeError("SMTP não configurado")
    message = EmailMessage(); message["From"] = settings.smtp_from or settings.smtp_username; message["To"] = recipient
    message["Subject"] = subject; message.set_content(body)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=settings.smtp_timeout_seconds) as smtp:
        smtp.ehlo(); smtp.starttls(); smtp.ehlo(); smtp.login(settings.smtp_username, settings.smtp_password); smtp.send_message(message)


def dispatch_due_notifications(db: Session) -> int:
    now = _now()
    stale_before = now - timedelta(minutes=15)
    stale = list(db.scalars(select(Notification).where(
        Notification.status == "sending",
        or_(Notification.sending_started_at.is_(None), Notification.sending_started_at <= stale_before),
    )).all())
    for row in stale:
        row.status = "failed"
        row.sending_started_at = None
        row.last_error = "Resultado do envio indeterminado; verifique antes de qualquer reenvio."
    if stale:
        db.commit()
    due = list(db.scalars(select(Notification).where(Notification.status == "scheduled", Notification.scheduled_at <= now).order_by(Notification.scheduled_at).with_for_update(skip_locked=True)).all())
    sent = 0
    for row in due:
        if row.approval_required or row.status != "scheduled":
            continue
        row.status = "sending"
        row.sending_started_at = now
        row.attempt_count = (row.attempt_count or 0) + 1
        db.commit()
        try:
            if row.category in {"general_campaign", "seasonal_campaign", "extraordinary"}:
                recipients = list(db.scalars(select(Customer).where(Customer.marketing_opt_in.is_(True))).all())
                if not recipients:
                    raise ValueError("sem destinatários com consentimento")
                delivered = 0
                for recipient in recipients:
                    # Re-read consent immediately before each SMTP call.
                    db.refresh(recipient)
                    if recipient.marketing_opt_in:
                        _send_email(recipient.email, row.subject, row.body)
                        delivered += 1
                if not delivered:
                    raise ValueError("sem destinatários com consentimento no momento do envio")
                row.status = "sent"; row.sent_at = _now(); row.last_error = None; sent += 1
            else:
                recipient, _ = _validated_recipient(db, row)
                _send_email(recipient, row.subject, row.body)
                row.status = "sent"; row.sent_at = _now(); row.last_error = None; sent += 1
        except Exception as exc:
            row.status = "failed"
            if row.category in {"general_campaign", "seasonal_campaign", "extraordinary"}:
                row.last_error = "O envio pode ter sido parcial; verifique os destinatários antes de qualquer acção."
            elif isinstance(exc, ValueError):
                row.last_error = str(exc)[:480]
            else:
                row.last_error = f"Falha SMTP ({type(exc).__name__}); o envio pode ter sido aceite. Verifique antes de reenviar."
        finally:
            row.sending_started_at = None
        db.commit()
    return sent


def retry_individual_notification(db: Session, notification_id: str) -> Notification:
    row = db.get(Notification, notification_id)
    if row is None:
        raise HTTPException(404, "Notificação não encontrada")
    if row.category not in {"stock_restock", "personalized_recommendation"} or not row.customer_id:
        raise HTTPException(409, "Campanhas gerais podem ter sido enviadas parcialmente e exigem revisão manual.")
    if row.status != "failed":
        raise HTTPException(409, "Só é possível rever um envio falhado.")
    if (row.attempt_count or 0) >= 3:
        raise HTTPException(409, "Limite de tentativas atingido; verifique o endereço e a configuração SMTP.")
    try:
        _validated_recipient(db, row)
    except ValueError as exc:
        raise HTTPException(409, "O cliente já não tem consentimento ou o produto já não está disponível.") from exc
    row.status = "scheduled"
    row.scheduled_at = _now()
    row.sending_started_at = None
    row.last_error = "Reenvio confirmado pelo gestor; o envio anterior pode ter sido aceite."
    db.commit()
    db.refresh(row)
    return row


# The AI only drafts a small text payload; it never receives customer identifiers/contact data
# and has no tools. All factual context is derived from recorded purchase/product data.
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from decimal import Decimal
from app.ai.contracts import ProviderConfigurationError, ProviderError
from app.ai.providers.factory import create_provider
from app.core.config import settings as app_settings

class _PersonalizedDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subject: str = Field(min_length=5, max_length=180)
    body: str = Field(min_length=10, max_length=1200)


class _CampaignDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subject: str = Field(min_length=2, max_length=240)
    body: str = Field(min_length=2, max_length=10000)


def draft_campaign_content(data: CampaignDraftRequest, *, provider_factory=None) -> CampaignDraftOut:
    """Return an editable AI draft; the caller must review and separately approve any send."""
    import json

    factory = provider_factory or (lambda: create_provider(app_settings))
    provider = factory()
    if provider is None:
        raise HTTPException(503, "Configure um fornecedor de IA para preparar rascunhos; também pode escrever a campanha manualmente.")
    safe_brief = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[email removido]", data.brief)
    safe_brief = re.sub(r"(?<!\w)\+?\d[\d\s().-]{7,}\d(?!\w)", "[contacto removido]", safe_brief)
    source_text = " ".join((data.title, safe_brief))
    allowed_numbers = {Decimal(value.replace(",", ".")) for value in re.findall(r"\d+(?:[.,]\d+)?", source_text)}
    try:
        turn = provider.complete(
            system_prompt=(
                "És um redactor de campanhas de uma loja em Angola. Prepara apenas um rascunho curto em português natural. "
                "Usa exclusivamente o título e as orientações fornecidas. Não inventes preços, descontos, stock, "
                "garantias, benefícios nutricionais ou outras condições comerciais. Não incluas números que não "
                "apareçam nas orientações. Não incluas nomes, emails ou telefones de clientes. Não envies, não agendes "
                "e não digas que a campanha já foi aprovada. Devolve somente JSON com subject e body."
            ),
            history=[{"role": "user", "content": json.dumps({"title": data.title, "category": data.category, "brief": safe_brief}, ensure_ascii=False)}],
            tools=[],
        )
        if turn.tool_calls:
            raise ValueError("A resposta não pode executar ferramentas.")
        draft = _CampaignDraft.model_validate_json(turn.text)
        numbers = re.findall(r"\d+(?:[.,]\d+)?", draft.subject + " " + draft.body)
        if any(Decimal(number.replace(",", ".")) not in allowed_numbers for number in numbers):
            raise ValueError("O rascunho introduziu números não indicados pelo gestor.")
        return CampaignDraftOut(subject=draft.subject.strip(), body=draft.body.strip())
    except ProviderConfigurationError as exc:
        raise HTTPException(503, "O fornecedor de IA não está configurado; escreva a campanha manualmente.") from exc
    except ProviderError as exc:
        if exc.status_code == 503:
            detail = "O provider externo de IA está temporariamente indisponível. Escreva a campanha manualmente e tente novamente mais tarde."
            if exc.detail:
                detail += f" Detalhe do fornecedor: {exc.detail}"
            raise HTTPException(503, detail) from exc
        raise HTTPException(502, "Não foi possível preparar o rascunho agora; escreva a campanha manualmente.") from exc
    except Exception as exc:
        raise HTTPException(502, "A IA não devolveu um rascunho válido; escreva a campanha manualmente.") from exc
    finally:
        provider.close()


def sum_nutrition_per_serving(products: list[Product]) -> dict[str, Decimal] | None:
    """Sum only fully recorded and explicitly verified values; absent values are never guessed."""
    if not products or any(not product.nutrition_verified for product in products):
        return None
    fields = {
        "energyKcal": "nutrition_energy_kcal", "proteinG": "nutrition_protein_g",
        "carbsG": "nutrition_carbs_g", "fatG": "nutrition_fat_g", "fiberG": "nutrition_fiber_g",
    }
    totals: dict[str, Decimal] = {}
    for public_name, attribute in fields.items():
        values = [getattr(product, attribute) for product in products]
        if any(value is None for value in values):
            continue
        totals[public_name] = sum((Decimal(value) for value in values), Decimal("0"))
    return totals or None


def _purchase_cycles(db: Session) -> list[tuple[str, str, list[date], int]]:
    rows = db.execute(select(Purchase.customer_id, PurchaseItem.product_id, Purchase.date)
        .join(PurchaseItem, PurchaseItem.purchase_id == Purchase.id)
        .where(Purchase.customer_id.is_not(None), Purchase.status == "Concluída")).all()
    grouped: dict[tuple[str, str], set[date]] = {}
    for customer_id, product_id, purchased in rows:
        grouped.setdefault((customer_id, product_id), set()).add(purchased)
    result = []
    for (customer_id, product_id), values in grouped.items():
        dates = sorted(values)
        if len(dates) < 3:
            continue
        intervals = [(b-a).days for a, b in zip(dates, dates[1:]) if (b-a).days > 0]
        if len(intervals) >= 2:
            result.append((customer_id, product_id, dates, round(sum(intervals)/len(intervals))))
    return result


def _most_common_companion(db: Session, customer_id: str, product_id: str) -> Product | None:
    purchase_ids = (
        select(PurchaseItem.purchase_id)
        .join(Purchase, Purchase.id == PurchaseItem.purchase_id)
        .where(
            Purchase.customer_id == customer_id,
            Purchase.status == "Concluída",
            PurchaseItem.product_id == product_id,
        )
    )
    pair_counts = db.execute(
        select(PurchaseItem.product_id, func.count(PurchaseItem.id).label("pair_count"))
        .where(
            PurchaseItem.purchase_id.in_(purchase_ids),
            PurchaseItem.product_id != product_id,
        )
        .group_by(PurchaseItem.product_id)
        .order_by(func.count(PurchaseItem.id).desc(), PurchaseItem.product_id)
    ).all()
    for companion_id, _ in pair_counts:
        companion = db.get(Product, companion_id)
        stock = db.get(StockRecord, companion_id)
        if companion and companion.active and stock and stock.on_hand > 0:
            return companion
    return None


def materialize_due_dynamic_recommendations(db: Session, *, provider_factory=None, today: date | None = None) -> int:
    """Create a validated, consented draft from real repeat and basket history; never sends it."""
    import json
    import re

    today = today or date.today()
    factory = provider_factory or (lambda: create_provider(app_settings))
    made = 0
    for customer_id, product_id, dates, cycle in _purchase_cycles(db):
        due_date = dates[-1] + timedelta(days=cycle)
        if due_date > today or cycle <= 0:
            continue
        customer = db.get(Customer, customer_id)
        product = db.get(Product, product_id)
        stock = db.get(StockRecord, product_id)
        if not customer or not customer.marketing_opt_in or not product or not product.active or not stock or stock.on_hand <= 0:
            continue
        companion = _most_common_companion(db, customer_id, product_id)
        if companion is None:
            # Do not invent a product pairing when actual co-purchase evidence is absent.
            continue
        pair_ids = sorted((product.id, companion.id))
        dedupe = f"dynamic:{customer_id}:{pair_ids[0]}:{pair_ids[1]}:{due_date.isoformat()}"
        if db.scalar(select(Notification.id).where(Notification.dedupe_key == dedupe)):
            continue
        provider = factory()
        if provider is None:
            continue
        try:
            products = [product, companion]
            serving_sizes = {item.nutrition_serving_size for item in products}
            nutrition_totals = None
            serving_size = None
            if len(serving_sizes) == 1 and None not in serving_sizes:
                serving_size = next(iter(serving_sizes))
                nutrition_totals = sum_nutrition_per_serving(products)
            per_product_nutrition = {
                item.name: {
                    key: str(value)
                    for key, value in (sum_nutrition_per_serving([item]) or {}).items()
                }
                for item in products
            }
            facts = {
                "purchaseCount": len(dates),
                "observedAverageIntervalDays": cycle,
                "combinationProducts": [item.name for item in products],
                "nutritionPerProduct": per_product_nutrition,
                "combinedNutritionPerServing": (
                    {key: str(value) for key, value in nutrition_totals.items()}
                    if nutrition_totals
                    else None
                ),
                "servingSizePerProduct": serving_size,
            }
            turn = provider.complete(
                system_prompt=(
                    "Redige um email curto e neutro que sugira a combinação de produtos indicada, "
                    "usando exclusivamente os factos JSON. Não inventes benefícios, preços, stock exacto, "
                    "descontos ou disponibilidade futura. Não incluas valores numéricos nutricionais no texto; "
                    "o sistema acrescenta apenas os valores verificados. Não peças nem escolhas destinatário. "
                    "Devolve apenas JSON com subject e body, sem campos adicionais."
                ),
                history=[{"role": "user", "content": json.dumps(facts, ensure_ascii=False)}],
                tools=[],
            )
            if turn.tool_calls:
                continue
            draft = _PersonalizedDraft.model_validate_json(turn.text)
            if any(item.name.casefold() not in draft.body.casefold() for item in products):
                continue
            allowed_numbers = {Decimal(cycle)}
            for item in products:
                allowed_numbers.update(
                    Decimal(value.replace(",", "."))
                    for value in re.findall(r"\d+(?:[.,]\d+)?", item.name + " " + (item.nutrition_serving_size or ""))
                )
            draft_numbers = re.findall(r"\d+(?:[.,]\d+)?", draft.subject + " " + draft.body)
            if any(Decimal(number.replace(",", ".")) not in allowed_numbers for number in draft_numbers):
                continue

            body = draft.body.strip()
            if nutrition_totals:
                labels = {
                    "energyKcal": "energia",
                    "proteinG": "proteínas",
                    "carbsG": "hidratos de carbono",
                    "fatG": "gorduras",
                    "fiberG": "fibra",
                }
                values = "; ".join(
                    f"{labels[key]}: {value.normalize():f}".replace(".", ",") + (" kcal" if key == "energyKcal" else " g")
                    for key, value in nutrition_totals.items()
                )
                body += f"\n\nValores registados por porção de {serving_size} de cada produto (soma da combinação): {values}."
            row = Notification(
                id=_new_id(),
                title=f"Sugestão de combinação: {product.name} + {companion.name}",
                category="personalized_recommendation",
                schedule_mode="dynamic",
                scheduled_at=datetime.combine(today, time(hour=9), tzinfo=timezone.utc),
                status="scheduled",
                approval_required=False,
                customer_id=customer.id,
                product_id=product.id,
                subject=draft.subject,
                body=body,
                trigger_description=(
                    f"Oportunidade calculada a partir de {len(dates)} datas reais, intervalo médio de {cycle} dias "
                    "e combinação observada em compras concluídas."
                ),
                dedupe_key=dedupe,
            )
            db.add(row)
            db.commit()
            made += 1
        except Exception:
            db.rollback()
        finally:
            provider.close()
    return made
