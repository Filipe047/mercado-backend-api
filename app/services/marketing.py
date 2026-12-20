from __future__ import annotations
import json
import logging
import re
import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from statistics import mean
from typing import Any, Callable
from uuid import uuid4
from zoneinfo import ZoneInfo
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session
from app.ai.contracts import ProviderConfigurationError, ProviderError
from app.ai.marketing_tools import GET_CUSTOMER_PURCHASE_HABITS, execute_marketing_tool
from app.ai.providers.factory import create_provider
from app.core.config import settings
from app.db.session import SessionLocal
from app.services.email_delivery import DeliveryFailure, send_marketing_email as _send_email
from app.models.entities import (Customer, MarketingDeliveryBatch, MarketingGenerationBatch,
    MarketingMessage, MarketingQueueItem, MarketingWorkerLease, Product, StockRecord)
from app.schemas.contracts import GenerateMessagesRequest, MarketingQueueRequest
from app.services.customer_habits import get_customer_purchase_habits

logger = logging.getLogger(__name__)
LUANDA = ZoneInfo("Africa/Luanda")

def _id(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex}"

def _now() -> datetime:
    return datetime.now(timezone.utc)

def _acquire_worker_lease(db: Session) -> str | None:
    token = uuid4().hex
    now = _now()
    lease_seconds = max(int(settings.smtp_timeout_seconds) * 5 + 60, 120)
    result = db.execute(update(MarketingWorkerLease).where(
        MarketingWorkerLease.id == "global",
        or_(MarketingWorkerLease.lease_expires_at.is_(None), MarketingWorkerLease.lease_expires_at <= now),
    ).values(owner_token=token, lease_expires_at=now + timedelta(seconds=lease_seconds)))
    db.commit()
    return token if result.rowcount == 1 else None

def _release_worker_lease(db: Session, token: str, *, cooldown_seconds: int = 0) -> None:
    expires_at = _now() + timedelta(seconds=max(0, cooldown_seconds)) if cooldown_seconds else None
    try:
        db.execute(update(MarketingWorkerLease).where(
            MarketingWorkerLease.id == "global", MarketingWorkerLease.owner_token == token,
        ).values(owner_token=None, lease_expires_at=expires_at))
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Não foi possível libertar o lease do worker de marketing")

def _renew_worker_lease_until_stopped(token: str, stop: threading.Event) -> None:
    lease_seconds = max(int(settings.smtp_timeout_seconds) * 5 + 60, 120)
    heartbeat_seconds = max(1, min(30, lease_seconds // 3))
    while not stop.wait(heartbeat_seconds):
        try:
            with SessionLocal() as lease_db:
                result = lease_db.execute(update(MarketingWorkerLease).where(
                    MarketingWorkerLease.id == "global", MarketingWorkerLease.owner_token == token,
                ).values(lease_expires_at=_now() + timedelta(seconds=lease_seconds)))
                lease_db.commit()
                if result.rowcount != 1:
                    logger.error("Lease do worker de marketing foi perdida durante o processamento")
                    return
        except Exception:
            logger.exception("Falha ao renovar a lease do worker de marketing")

class _Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subject: str = Field(min_length=4, max_length=180)
    body: str = Field(min_length=8, max_length=1000)
    recommendedProductIds: list[str] = Field(default_factory=list, max_length=4)

def eligible_customers(db: Session) -> list[Customer]:
    return list(db.scalars(select(Customer).where(
        Customer.marketing_opt_in.is_(True), Customer.email.is_not(None), Customer.email != ""
    ).order_by(Customer.name, Customer.id)).all())

def _candidates(profile: dict[str, Any]) -> list[dict[str, Any]]:
    # Replenishment candidates first, then real co-purchases, then other habitual items.
    products = [p for p in profile.get("products", []) if p.get("active") and p.get("inStock")]
    by_id = {p["productId"]: p for p in products}
    if not products:
        return []
    today = datetime.now(LUANDA).date().isoformat()
    ranked = sorted(products, key=lambda p: (-int(p.get("completedPurchaseCount", 0)), -int(p.get("unitsPurchased", 0)), p["name"].casefold()))
    due = sorted(
        (p for p in ranked if p.get("estimatedNextRepurchaseDate") and p["estimatedNextRepurchaseDate"] <= today),
        key=lambda p: (p["estimatedNextRepurchaseDate"], -int(p.get("completedPurchaseCount", 0))),
    )
    candidates: dict[str, dict[str, Any]] = {}

    def add(product: dict[str, Any], recommendation_type: str, *, paired_with: str | None = None, co_purchase_count: int = 0) -> None:
        if product["productId"] in candidates or len(candidates) >= 8:
            return
        candidate = dict(product)
        candidate["recommendationType"] = recommendation_type
        candidate["pairedWithName"] = paired_with
        candidate["coPurchaseCount"] = co_purchase_count
        candidates[product["productId"]] = candidate

    for product in due:
        add(product, "replenishment")
    for source in due:
        for relation in source.get("coPurchasedWith", []):
            partner = by_id.get(relation.get("productId"))
            if partner:
                add(partner, "co-purchase", paired_with=source["name"], co_purchase_count=int(relation.get("purchaseCount", 0)))
    for source in ranked:
        if int(source.get("completedPurchaseCount", 0)) < 2:
            continue
        for relation in source.get("coPurchasedWith", []):
            partner = by_id.get(relation.get("productId"))
            if partner:
                add(partner, "co-purchase", paired_with=source["name"], co_purchase_count=int(relation.get("purchaseCount", 0)))
    for product in ranked:
        add(product, "replenishment" if product in due else "historical")
    return list(candidates.values())

def _public_product(p: dict[str, Any]) -> dict[str, Any]:
    verified = bool(p.get("nutritionVerified"))
    return {
        "productId": p["productId"], "name": p["name"], "category": p["category"], "unit": p["unit"],
        "priceKz": p["currentPriceKz"], "nutritionVerified": verified,
        "nutritionServingSize": p.get("nutritionServingSize") if verified else None,
        "energyKcal": p.get("energyKcal") if verified else None,
        "proteinG": p.get("proteinG") if verified else None,
        "carbsG": p.get("carbsG") if verified else None,
        "fatG": p.get("fatG") if verified else None,
        "fiberG": p.get("fiberG") if verified else None,
    }

def _money(value: Any) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

def _snapshot_product(product: dict[str, Any], *, recommended: bool) -> dict[str, Any]:
    quantity = max(1, int(product.get("typicalQuantityPerPurchase") or 1))
    stock = max(0, int(product.get("stockOnHand") or 0))
    active = bool(product.get("active"))
    price = _money(product.get("currentPriceKz"))
    available_quantity = min(quantity, stock) if active else 0
    if not active:
        availability = "inactive"
    elif stock <= 0:
        availability = "out_of_stock"
    elif available_quantity < quantity:
        availability = "partial"
    else:
        availability = "available"
    return {
        **_public_product(product),
        "typicalQuantity": quantity,
        "stockOnHand": stock,
        "availableQuantity": available_quantity,
        "subtotalKz": float(price * quantity),
        "availableSubtotalKz": float(price * available_quantity),
        "availability": availability,
        "recommended": recommended,
    }

def _snapshot_data(row: MarketingMessage) -> tuple[int, list[dict[str, Any]], list[dict[str, Any]]]:
    try:
        stored = json.loads(row.recommended_products or "[]")
    except (ValueError, TypeError):
        return 0, [], []
    if isinstance(stored, dict):
        recommended = stored.get("recommended", [])
        unavailable = stored.get("unavailable", [])
        return int(stored.get("schemaVersion", 0)), recommended if isinstance(recommended, list) else [], unavailable if isinstance(unavailable, list) else []
    # Older messages persisted a plain list. Keep reading them unchanged.
    return 0, stored if isinstance(stored, list) else [], []

def _product_snapshot(profile: dict[str, Any], selected: list[dict[str, Any]]) -> dict[str, Any]:
    selected_ids = {item["productId"] for item in selected}
    unavailable = []
    for product in profile.get("products", []):
        quantity = max(1, int(product.get("typicalQuantityPerPurchase") or 1))
        stock = max(0, int(product.get("stockOnHand") or 0))
        if product["productId"] not in selected_ids and (not product.get("active") or stock < quantity):
            unavailable.append(_snapshot_product(product, recommended=False))
        if len(unavailable) >= 8:
            break
    return {
        "schemaVersion": 2,
        "recommended": [_snapshot_product(product, recommended=True) for product in selected],
        "unavailable": unavailable,
    }

def _validate_product_snapshot(db: Session, row: MarketingMessage) -> str | None:
    version, recommended, unavailable = _snapshot_data(row)
    if not recommended:
        return "A mensagem não contém produtos confirmáveis; gere novamente antes de aprovar ou enviar."
    for item in [*recommended, *unavailable]:
        product_id = item.get("productId")
        product = db.get(Product, product_id) if product_id else None
        stock = db.get(StockRecord, product_id) if product_id else None
        on_hand = max(0, int(stock.on_hand if stock else 0))
        if version < 2:
            if not product or not product.active or on_hand <= 0:
                return "Um produto recomendado já não está activo ou disponível; gere novamente a mensagem."
            if _money(product.price) != _money(item.get("priceKz")):
                return "O preço de um produto mudou desde a geração; gere novamente a mensagem para actualizar a cesta."
            continue
        if not product:
            return "Um produto da cesta já não existe; gere novamente a mensagem."
        if _money(product.price) != _money(item.get("priceKz")):
            return "O preço de um produto mudou desde a geração; gere novamente a mensagem para actualizar a cesta."
        current_status = "inactive" if not product.active else ("out_of_stock" if on_hand == 0 else "available")
        requested = max(1, int(item.get("typicalQuantity") or 1))
        current_available = min(requested, on_hand) if product.active else 0
        if current_available < requested and current_available > 0:
            current_status = "partial"
        if current_status != item.get("availability") or current_available != int(item.get("availableQuantity") or 0):
            return "O stock ou a disponibilidade da cesta mudou desde a geração; gere novamente a mensagem."
    return None

def _recommendation_reason(profile: dict[str, Any], selected: list[dict[str, Any]]) -> str:
    if not selected:
        return "Sugestão baseada no histórico de compras concluídas do cliente."
    first = selected[0]
    if first.get("recommendationType") == "co-purchase" and first.get("pairedWithName"):
        return f"{first['name']} foi comprado junto com {first['pairedWithName']} em {first.get('coPurchaseCount', 0)} compras concluídas; ambos estavam activos e com stock na geração."
    if first.get("recommendationType") == "replenishment" and first.get("estimatedNextRepurchaseDate"):
        return f"{first['name']} tem um intervalo médio observado de {first.get('averageIntervalDays')} dias e a recompra estimada estava prevista para {first['estimatedNextRepurchaseDate']}; o produto estava activo e com stock na geração."
    item = next((x for x in profile.get("products", []) if x["productId"] == first["productId"]), None)
    count = int((item or {}).get("completedPurchaseCount", 0))
    co_buys = (item or {}).get("coPurchasedWith", [])
    if co_buys:
        other = next((x for x in co_buys if x.get("active") and x.get("inStock")), None)
        if other:
            return f"{first['name']} foi comprado junto com {other['name']} em {other['purchaseCount']} compras concluídas; ambos estavam activos e com stock na geração."
    if count >= 2:
        return f"{first['name']} foi comprado em {count} compras concluídas; estava activo com stock na geração."
    return f"{first['name']} consta de uma compra concluída do cliente e estava activo com stock na geração."

def _safe_copy(db: Session, subject: str, body: str, candidates: list[dict[str, Any]]) -> bool:
    text = f"{subject} {body}"
    allowed_names = {p["name"].casefold() for p in candidates}
    cleaned = text
    for name in sorted(allowed_names, key=len, reverse=True):
        cleaned = re.sub(re.escape(name), " ", cleaned, flags=re.I)
    blocked = r"\d|%|\b(kz|aoa|preço|preco|desconto|promoção|promocao|grátis|gratis|oferta|energia|kcal|proteína|proteina|hidratos|gordura|fibra|nutricional|stock|disponível|disponivel|orgânico|organico|natural|saudável|saudavel)\b"
    if re.search(blocked, cleaned, re.I):
        return False
    for name in db.scalars(select(Product.name)).all():
        if name and name.casefold() not in allowed_names and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", cleaned, re.I):
            return False
    return True

def _personalized_body(body: str, customer_name: str) -> str:
    text = body.replace("{customerName}", "").strip()
    text = re.sub(r"^(?:ol[áa]|bom dia|boa tarde|boa noite)[,! .:-]*", "", text, flags=re.I).strip()
    if not text:
        raise HTTPException(502, "A IA não devolveu uma mensagem utilizável. Tente gerar novamente.")
    return f"Olá, {customer_name}, {text}"

def _generate_copy(db: Session, profile: dict[str, Any], candidates: list[dict[str, Any]], *, provider_factory: Callable[[], Any] | None) -> tuple[str, str, list[str]]:
    factory = provider_factory or (lambda: create_provider(settings))
    try:
        provider = factory()
    except ProviderConfigurationError as exc:
        raise HTTPException(503, "O fornecedor de IA não está configurado para gerar mensagens.") from exc
    except ProviderError as exc:
        detail = exc.detail if exc.status_code == 503 and exc.detail else "O fornecedor de IA está temporariamente indisponível."
        raise HTTPException(exc.status_code if exc.status_code in {502, 503} else 502, detail) from exc
    if provider is None:
        raise HTTPException(503, "A IA não está configurada. Configure um provider LLM antes de gerar mensagens.")
    profile_key = uuid4().hex
    scope = {profile_key: "__current_customer__"}
    # Map this request's opaque token to its one customer only inside the registered tool executor.
    # The token itself and facts contain no name, email, phone, card number or customer ID.
    # The actual customer scope is added by the caller to db.info only for this synchronous call.
    scope[profile_key] = str(db.info.get("marketing_customer_id", ""))
    public_habits = {
        "purchaseCount": profile.get("purchaseCount", 0),
        "distinctPurchaseDates": profile.get("distinctPurchaseDates", 0),
        "firstPurchaseDate": profile.get("firstPurchaseDate"),
        "lastPurchaseDate": profile.get("lastPurchaseDate"),
        "averageIntervalDays": profile.get("averageIntervalDays"),
        "estimatedNextRepurchaseDate": profile.get("estimatedNextRepurchaseDate"),
        "seasonality": profile.get("seasonality", []),
        "usualWeekdays": profile.get("usualWeekdays", []),
        "usualPurchaseHours": profile.get("usualPurchaseHours", []),
        "products": [
            {
                "productId": p["productId"], "name": p["name"], "category": p["category"],
                "completedPurchaseCount": p["completedPurchaseCount"],
                "typicalQuantityPerPurchase": p.get("typicalQuantityPerPurchase"),
                "averageIntervalDays": p.get("averageIntervalDays"),
                "estimatedNextRepurchaseDate": p.get("estimatedNextRepurchaseDate"),
                "coPurchasedWith": p.get("coPurchasedWith", [])[:3],
            }
            for p in profile.get("products", [])[:20]
        ],
    }
    candidate_context = [{
        **_public_product(p),
        "previousPurchases": p["completedPurchaseCount"],
        "averageIntervalDays": p.get("averageIntervalDays"),
        "estimatedNextRepurchaseDate": p.get("estimatedNextRepurchaseDate"),
        "coPurchasedWith": p.get("coPurchasedWith", [])[:3],
        "recommendationType": p.get("recommendationType"),
        "pairedWithName": p.get("pairedWithName"),
        "coPurchaseCount": p.get("coPurchaseCount", 0),
        "activeAndInStock": bool(p["active"] and p["inStock"]),
        "typicalQuantityPerPurchase": p.get("typicalQuantityPerPurchase"),
        "stockOnHand": p.get("stockOnHand", 0),
    } for p in candidates]
    history = [{"role": "user", "content": json.dumps({"profileKey": profile_key, "purchaseHabits": public_habits, "candidateProducts": candidate_context}, ensure_ascii=False)}]
    system = (
        "Redige uma mensagem comercial curta, natural, personalizada pelos hábitos observados e em português para uma pessoa cliente do mercado. "
        "O contexto contém compras concluídas e candidatos reais activos com stock observado na geração. Prioriza produtos cuja recompra esteja prevista e produtos historicamente comprados em conjunto; evita recomendações repetitivas ou sem evidência. "
        "Podes consultar mais detalhes somente pela ferramenta get_customer_purchase_habits usando profile_key; não existe SQL livre nem outras ferramentas. "
        "Não inventes preços, descontos, stock futuro, atributos, benefícios, nutrição, datas, quantidades ou estatísticas. Valores nutricionais verificados são apresentados separadamente pela aplicação; não faças alegações de saúde. "
        "Não uses números ou nomes de produtos fora dos candidatos. Não incluas nome, email, telefone, cartão, ID do cliente nem profile_key. O backend acrescentará o nome na saudação. "
        "Escolhe de um a quatro productIds somente da lista candidateProducts, com preferência por combinações observadas. A resposta deve ser JSON exacto: subject, body, recommendedProductIds."
    )
    try:
        for round_idx in range(3):
            turn = provider.complete(system_prompt=system, history=history, tools=[GET_CUSTOMER_PURCHASE_HABITS])
            if not turn.tool_calls:
                draft = _Draft.model_validate_json(turn.text)
                allowed = {p["productId"] for p in candidates}
                chosen_ids = list(dict.fromkeys(x for x in draft.recommendedProductIds if x in allowed))[:4]
                chosen = [p for p in candidates if p["productId"] in chosen_ids]
                if not chosen:
                    raise ValueError("a IA não seleccionou um produto elegível")
                if not _safe_copy(db, draft.subject, draft.body, chosen):
                    raise ValueError("a IA devolveu conteúdo sem suporte nos dados")
                # A product ID outside the backend's candidate set is discarded, never echoed in the output.
                return draft.subject.strip(), draft.body.strip(), [p["productId"] for p in chosen]
            if round_idx == 2:
                raise ValueError("limite de chamadas à ferramenta atingido")
            normalized, results = [], []
            for i, call in enumerate(turn.tool_calls[:2]):
                call_id = call.id or f"habits-{round_idx}-{i}"
                if call.name != GET_CUSTOMER_PURCHASE_HABITS.name:
                    output = {"error": "Ferramenta não permitida."}
                else:
                    output = execute_marketing_tool(db, call.name, call.arguments, scope)
                normalized.append({"id": call_id, "name": call.name, "arguments": call.arguments if isinstance(call.arguments, dict) else {}})
                results.append({"call_id": call_id, "name": call.name, "content": output, "is_error": "error" in output})
            history.append({"role": "assistant", "content": turn.text, "tool_calls": normalized})
            history.append({"role": "tool_results", "results": results})
        raise ValueError("não foi devolvido conteúdo")
    except HTTPException:
        raise
    except ProviderConfigurationError as exc:
        raise HTTPException(503, "O fornecedor de IA não está configurado para gerar mensagens.") from exc
    except ProviderError as exc:
        status = exc.status_code if exc.status_code in {502, 503} else 502
        detail = exc.detail if exc.status_code == 503 and exc.detail else "O fornecedor de IA está temporariamente indisponível."
        raise HTTPException(status, detail) from exc
    except Exception as exc:
        logger.warning("Marketing draft rejected (%s)", type(exc).__name__)
        raise HTTPException(502, "A IA devolveu conteúdo inválido para esta mensagem. Tente gerar novamente.") from exc
    finally:
        provider.close()

def _message_out(db: Session, row: MarketingMessage) -> dict[str, Any]:
    customer = db.get(Customer, row.customer_id)
    version, products, unavailable = _snapshot_data(row)
    basket_total = round(sum(float(p.get("subtotalKz", 0) or 0) for p in products), 2) if version >= 2 else None
    available_total = round(sum(float(p.get("availableSubtotalKz", 0) or 0) for p in products), 2) if version >= 2 else None
    return {
        "id": row.id, "customerId": row.customer_id, "customerName": customer.name if customer else "",
        "generationBatchId": row.generation_batch_id, "status": row.status, "subject": row.subject,
        "body": row.body, "recommendedProducts": products, "unavailableProducts": unavailable,
        "basketTotalKz": basket_total, "availableBasketTotalKz": available_total, "reason": row.reason,
        "deliveryBatchId": row.delivery_batch_id, "attemptCount": row.attempt_count,
        "maxAttempts": row.max_attempts, "lastError": row.last_error,
        "createdAt": row.created_at, "sentAt": row.sent_at,
    }

def generate_messages(db: Session, payload: GenerateMessagesRequest, *, provider_factory: Callable[[], Any] | None = None) -> dict[str, Any]:
    all_eligible = eligible_customers(db)
    if payload.audience == "allEligible":
        targets = all_eligible
    else:
        selected = set(payload.customer_ids or [])
        targets = [c for c in all_eligible if c.id in selected]
    batch = MarketingGenerationBatch(id=_id("GEN"), generated_count=0, skipped_count=0)
    db.add(batch)
    db.flush()
    messages: list[MarketingMessage] = []
    requested_count = len(targets) if payload.audience == "allEligible" else len(set(payload.customer_ids or []))
    skipped = max(0, requested_count - len(targets))
    for customer in targets:
        # Re-check consent and usable email at generation time.
        db.refresh(customer)
        if not customer.marketing_opt_in or not customer.email:
            skipped += 1
            continue
        profile = get_customer_purchase_habits(db, customer.id)
        candidates = _candidates(profile)
        if not profile.get("purchaseCount") or not candidates:
            skipped += 1
            continue
        db.info["marketing_customer_id"] = customer.id
        try:
            subject, body, selected_ids = _generate_copy(db, profile, candidates, provider_factory=provider_factory)
        finally:
            db.info.pop("marketing_customer_id", None)
        allowed = {p["productId"] for p in candidates}
        selected_ids = [pid for pid in selected_ids if pid in allowed]
        selected = [p for p in candidates if p["productId"] in selected_ids]
        if not selected:
            raise HTTPException(502, "A IA não seleccionou produtos elegíveis para esta mensagem.")
        products = _product_snapshot(profile, selected)
        # Customer name/email are added locally after generation, never sent to the provider.
        body = _personalized_body(body, customer.name)
        message = MarketingMessage(
            id=_id("MSG"), customer_id=customer.id, generation_batch_id=batch.id,
            status="draft", subject=subject[:180], body=body[:12000],
            recommended_products=json.dumps(products, ensure_ascii=False),
            reason=_recommendation_reason(profile, selected), attempt_count=0,
            max_attempts=settings.marketing_max_attempts,
        )
        db.add(message)
        messages.append(message)
    batch.generated_count = len(messages)
    batch.skipped_count = skipped
    db.commit()
    for message in messages:
        db.refresh(message)
    return {"generationBatchId": batch.id, "generatedCount": len(messages), "skippedCount": skipped,
            "messages": [_message_out(db, m) for m in messages]}

def list_messages(db: Session, status_filter: str | None = None) -> list[dict[str, Any]]:
    stmt = select(MarketingMessage).order_by(MarketingMessage.created_at.desc(), MarketingMessage.id)
    if status_filter:
        stmt = stmt.where(MarketingMessage.status == status_filter)
    return [_message_out(db, row) for row in db.scalars(stmt).all()]

def _get_message(db: Session, message_id: str) -> MarketingMessage:
    row = db.get(MarketingMessage, message_id)
    if not row:
        raise HTTPException(404, "Mensagem não encontrada")
    return row

def edit_message(db: Session, message_id: str, subject: str, body: str) -> dict[str, Any]:
    row = _get_message(db, message_id)
    if row.status not in {"draft", "approved"}:
        raise HTTPException(409, "Só é possível editar mensagens antes de as enfileirar")
    row.subject, row.body = subject.strip(), body.strip()
    # Editing after approval invalidates that approval; the edited copy must be approved again.
    row.status = "draft"
    db.commit(); db.refresh(row)
    return _message_out(db, row)

def approve_message(db: Session, message_id: str) -> dict[str, Any]:
    row = _get_message(db, message_id)
    if row.status != "draft":
        raise HTTPException(409, "Só é possível aprovar um rascunho")
    customer = db.get(Customer, row.customer_id)
    if not customer or not customer.marketing_opt_in or not customer.email:
        raise HTTPException(409, "O cliente já não tem consentimento activo ou email válido")
    snapshot_error = _validate_product_snapshot(db, row)
    if snapshot_error:
        raise HTTPException(409, snapshot_error)
    row.status = "approved"
    db.commit(); db.refresh(row)
    return _message_out(db, row)

def regenerate_message(db: Session, message_id: str, *, provider_factory: Callable[[], Any] | None = None) -> dict[str, Any]:
    row = _get_message(db, message_id)
    if row.status in {"queued", "sending", "sent"}:
        raise HTTPException(409, "Uma mensagem enfileirada ou enviada não pode ser regenerada")
    customer = db.get(Customer, row.customer_id)
    if not customer or not customer.marketing_opt_in or not customer.email:
        raise HTTPException(409, "O cliente já não tem consentimento activo ou email válido")
    profile = get_customer_purchase_habits(db, customer.id)
    candidates = _candidates(profile)
    if not candidates:
        raise HTTPException(409, "Não há produtos activos com stock e histórico observável para regenerar")
    db.info["marketing_customer_id"] = customer.id
    try:
        subject, body, selected_ids = _generate_copy(db, profile, candidates, provider_factory=provider_factory)
    finally:
        db.info.pop("marketing_customer_id", None)
    allowed = {p["productId"] for p in candidates}
    selected = [p for p in candidates if p["productId"] in {x for x in selected_ids if x in allowed}]
    if not selected:
        raise HTTPException(502, "A IA não seleccionou produtos elegíveis para esta mensagem.")
    body = _personalized_body(body, customer.name)
    if row.delivery_batch_id is not None:
        # Keep the failed delivery immutable and its dedupe key consumed; regeneration is a new draft.
        replacement = MarketingMessage(
            id=_id("MSG"), customer_id=customer.id, generation_batch_id=row.generation_batch_id,
            status="draft", subject=subject[:180],
            body=body[:12000],
            recommended_products=json.dumps(_product_snapshot(profile, selected), ensure_ascii=False),
            reason=_recommendation_reason(profile, selected), attempt_count=0,
            max_attempts=settings.marketing_max_attempts,
        )
        db.add(replacement)
        generation = db.get(MarketingGenerationBatch, row.generation_batch_id)
        if generation:
            generation.generated_count += 1
        db.commit(); db.refresh(replacement)
        return _message_out(db, replacement)
    row.subject, row.body = subject, body
    row.recommended_products = json.dumps(_product_snapshot(profile, selected), ensure_ascii=False)
    row.reason = _recommendation_reason(profile, selected)
    row.status = "draft"
    row.last_error = None
    db.commit(); db.refresh(row)
    return _message_out(db, row)

def enqueue_messages(db: Session, payload: MarketingQueueRequest) -> dict[str, Any]:
    rows = [db.get(MarketingMessage, message_id) for message_id in payload.message_ids]
    if any(row is None for row in rows):
        raise HTTPException(404, "Uma ou mais mensagens não foram encontradas")
    if any(row.status != "approved" for row in rows if row):
        raise HTTPException(409, "Só é possível enfileirar mensagens aprovadas")
    for row in rows:
        customer = db.get(Customer, row.customer_id)
        if not customer or not customer.marketing_opt_in or not customer.email:
            raise HTTPException(409, "Um cliente perdeu consentimento ou já não tem email válido")
        snapshot_error = _validate_product_snapshot(db, row)
        if snapshot_error:
            raise HTTPException(409, snapshot_error)
        if db.scalar(select(MarketingQueueItem.id).where(MarketingQueueItem.message_id == row.id)):
            raise HTTPException(409, "Uma ou mais mensagens já foram enfileiradas anteriormente")
    interval = payload.interval_seconds or settings.marketing_default_interval_seconds
    batch = MarketingDeliveryBatch(id=_id("DLV"), status="queued", interval_seconds=interval, total=len(rows))
    db.add(batch); db.flush()
    for position, row in enumerate(rows):
        row.status = "queued"
        row.delivery_batch_id = batch.id
        db.add(MarketingQueueItem(message_id=row.id, delivery_batch_id=batch.id, position=position, status="queued"))
    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(409, "Não foi possível enfileirar; verifique se alguma mensagem já foi usada") from exc
    return {"deliveryBatchId": batch.id, "queuedCount": len(rows), "intervalSeconds": interval}

def _progress(db: Session, batch: MarketingDeliveryBatch) -> dict[str, Any]:
    counts = dict(db.execute(select(MarketingQueueItem.status, func.count(MarketingQueueItem.id))
        .where(MarketingQueueItem.delivery_batch_id == batch.id).group_by(MarketingQueueItem.status)).all())
    sent, failed, queued, sending = (int(counts.get(k, 0)) for k in ("sent", "failed", "queued", "sending"))
    status = "sending" if sending else ("queued" if queued else ("failed" if failed else "sent"))
    batch.status = status
    return {"id": batch.id, "status": status, "intervalSeconds": batch.interval_seconds, "total": batch.total,
        "sent": sent, "failed": failed, "queued": queued, "progressPercent": round(100 * (sent + failed) / batch.total) if batch.total else 100,
        "createdAt": batch.created_at}

def list_batches(db: Session) -> list[dict[str, Any]]:
    return [_progress(db, b) for b in db.scalars(select(MarketingDeliveryBatch).order_by(MarketingDeliveryBatch.created_at.desc())).all()]

def get_batch(db: Session, batch_id: str) -> dict[str, Any]:
    batch = db.get(MarketingDeliveryBatch, batch_id)
    if batch is None:
        raise HTTPException(404, "Batch não encontrado")
    return _progress(db, batch)

def _set_batch_status(db: Session, batch_id: str) -> None:
    batch = db.get(MarketingDeliveryBatch, batch_id)
    if batch:
        _progress(db, batch)

def process_queue_once(db: Session, *, send_email: Callable[[str, str, str], None] | None = None, delivery_batch_id: str | None = None) -> dict[str, Any] | None:
    token = _acquire_worker_lease(db)
    if token is None:
        return None
    stop_heartbeat = threading.Event()
    heartbeat = threading.Thread(target=_renew_worker_lease_until_stopped, args=(token, stop_heartbeat), daemon=True)
    heartbeat.start()
    cooldown = int(settings.marketing_default_interval_seconds)
    try:
        _recover_interrupted_sends_locked(db)
        result = _process_queue_once_locked(db, send_email=send_email, delivery_batch_id=delivery_batch_id)
        cooldown = max(0, int(result.get("intervalSeconds", cooldown))) if result else 0
        return result
    finally:
        stop_heartbeat.set()
        heartbeat.join(timeout=2)
        _release_worker_lease(db, token, cooldown_seconds=cooldown)

def _process_queue_once_locked(db: Session, *, send_email: Callable[[str, str, str], None] | None = None, delivery_batch_id: str | None = None) -> dict[str, Any] | None:
    statement = select(MarketingQueueItem).where(MarketingQueueItem.status == "queued")
    if delivery_batch_id is not None:
        statement = statement.where(MarketingQueueItem.delivery_batch_id == delivery_batch_id)
    item = db.scalar(statement
        .join(MarketingDeliveryBatch, MarketingDeliveryBatch.id == MarketingQueueItem.delivery_batch_id)
        .order_by(MarketingDeliveryBatch.created_at, MarketingQueueItem.position).with_for_update(skip_locked=True).limit(1))
    if item is None:
        return None
    row = db.get(MarketingMessage, item.message_id)
    customer = db.get(Customer, row.customer_id) if row else None
    if not row or not customer or not customer.marketing_opt_in or not customer.email:
        detail = "Consentimento revogado ou email indisponível antes do envio"
        if row:
            row.status, row.last_error = "failed", detail
        item.status, item.safe_to_retry, item.finished_at = "failed", False, _now()
        _set_batch_status(db, item.delivery_batch_id); db.commit()
        return {"status": "failed", "intervalSeconds": db.get(MarketingDeliveryBatch, item.delivery_batch_id).interval_seconds}
    # Product facts must remain valid up to dispatch; otherwise the message is not sent.
    snapshot_error = _validate_product_snapshot(db, row)
    if snapshot_error:
        row.status, row.last_error = "failed", snapshot_error[:500]
        item.status, item.safe_to_retry, item.finished_at = "failed", False, _now()
        _set_batch_status(db, item.delivery_batch_id); db.commit()
        return {"status": "failed", "intervalSeconds": db.get(MarketingDeliveryBatch, item.delivery_batch_id).interval_seconds}
    # Refresh consent from the database immediately before the SMTP call.
    db.refresh(customer)
    if not customer.marketing_opt_in or not customer.email:
        row.status, row.last_error = "failed", "Consentimento revogado antes do envio"
        item.status, item.safe_to_retry, item.finished_at = "failed", False, _now()
        _set_batch_status(db, item.delivery_batch_id); db.commit()
        return {"status": "failed", "intervalSeconds": db.get(MarketingDeliveryBatch, item.delivery_batch_id).interval_seconds}
    row.status = "sending"
    row.sending_started_at = _now()
    row.attempt_count += 1
    item.status = "sending"
    db.commit()
    try:
        (send_email or _send_email)(customer.email, row.subject, row.body)
        row.status, row.sent_at, row.last_error = "sent", _now(), None
        item.status, item.safe_to_retry, item.finished_at = "sent", False, _now()
        result = "sent"
    except DeliveryFailure as exc:
        row.last_error = (f"Falha segura: {exc}" if exc.safe_to_retry else "Resultado SMTP indeterminado; não repetir automaticamente")[:500]
        if exc.safe_to_retry and row.attempt_count < row.max_attempts:
            row.status, item.status, item.safe_to_retry = "queued", "queued", True
            result = "retrying"
        else:
            row.status, item.status, item.safe_to_retry, item.finished_at = "failed", "failed", False, _now()
            result = "failed"
    except Exception as exc:
        # Unknown failures from the send helper are ambiguous by default; never auto-repeat them.
        row.status, row.last_error = "failed", "Resultado SMTP indeterminado; não repetir automaticamente"
        item.status, item.safe_to_retry, item.finished_at = "failed", False, _now()
        logger.warning("SMTP delivery ambiguous (%s)", type(exc).__name__)
        result = "failed"
    finally:
        row.sending_started_at = None
        _set_batch_status(db, item.delivery_batch_id)
        db.commit()
    return {"status": result, "intervalSeconds": db.get(MarketingDeliveryBatch, item.delivery_batch_id).interval_seconds}

def _recover_interrupted_sends_locked(db: Session) -> int:
    """Mark crashed in-flight messages ambiguous; never automatically retry an uncertain SMTP result."""
    rows = list(db.scalars(select(MarketingQueueItem).where(MarketingQueueItem.status == "sending")).all())
    for item in rows:
        message = db.get(MarketingMessage, item.message_id)
        if message:
            message.status = "failed"
            message.last_error = "Worker interrompido durante SMTP; resultado indeterminado, não repetir automaticamente"
            message.sending_started_at = None
        item.status, item.safe_to_retry, item.finished_at = "failed", False, _now()
        _set_batch_status(db, item.delivery_batch_id)
    if rows:
        db.commit()
    return len(rows)

def recover_interrupted_sends(db: Session) -> int:
    token = _acquire_worker_lease(db)
    if token is None:
        return 0
    try:
        return _recover_interrupted_sends_locked(db)
    finally:
        _release_worker_lease(db, token)
