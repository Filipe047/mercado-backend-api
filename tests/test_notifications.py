from datetime import date, timedelta
import time
from types import SimpleNamespace
from uuid import uuid4

from app.db.session import SessionLocal
from app.models.entities import Customer, MarketingMessage, Product, Purchase, PurchaseItem, StockRecord


def _customer(client, headers, *, consent=True, suffix=None):
    suffix = suffix or uuid4().hex[:10]
    response = client.post("/api/v1/customers", headers=headers, json={
        "name": f"Cliente Teste {suffix}", "email": f"marketing-{suffix}@example.com",
        "phone": "+244923456789", "marketingOptIn": consent,
    })
    assert response.status_code == 201, response.text
    return response.json()


def _product(client, headers, suffix=None):
    suffix = suffix or uuid4().hex[:8]
    response = client.post("/api/v1/products", headers=headers, json={
        "name": f"Arroz de Teste {suffix}", "category": "Mercearia", "price": 1450,
        "unit": "kg", "onHand": 20,
        "nutritionServingSize": "100 g", "nutritionEnergyKcal": 130,
        "nutritionProteinG": 2, "nutritionSource": "Rótulo verificado",
        "nutritionVerified": True,
    })
    assert response.status_code == 201, response.text
    return response.json()


def _add_purchases(customer_id, products, *, prefix):
    today = date.today()
    with SessionLocal() as db:
        for idx, purchased in enumerate((today - timedelta(days=60), today - timedelta(days=30), today)):
            purchase = Purchase(id=f"{prefix}-{idx}", customer_id=customer_id, date=purchased,
                time=f"{10 + idx:02d}:15", total=1450, channel="Loja", status="Concluída")
            purchase.items.extend(PurchaseItem(product_id=p["id"], quantity=1, price=p["price"]) for p in products)
            db.add(purchase)
        # A pending purchase is intentionally excluded from profile counts.
        pending = Purchase(id=f"{prefix}-PENDING", customer_id=customer_id, date=today,
            time="20:00", total=1, channel="Loja", status="Em revisão")
        pending.items.append(PurchaseItem(product_id=products[0]["id"], quantity=1, price=1))
        db.add(pending)
        db.commit()


def _generated(client, headers, customers):
    response = client.post("/api/v1/marketing/messages/generate", headers=headers, json={
        "audience": "selected", "customerIds": [c["id"] for c in customers],
    })
    assert response.status_code == 200, response.text
    assert response.json()["generatedCount"] == len(customers)
    return response.json()["messages"]


def test_legacy_notification_routes_and_openapi_are_removed(client, auth_headers):
    from app.main import app
    assert client.get("/api/v1/notifications", headers=auth_headers).status_code == 404
    assert client.get("/api/v1/notifications/calendar", headers=auth_headers).status_code == 404
    paths = app.openapi()["paths"]
    assert not any("notification" in path for path in paths)
    assert "/api/v1/marketing/messages/generate" in paths


def test_eligible_customers_and_read_only_habits_join_and_filters(client, auth_headers):
    opted = _customer(client, auth_headers, consent=True)
    non_opted = _customer(client, auth_headers, consent=False)
    product = _product(client, auth_headers)
    _add_purchases(opted["id"], [product], prefix=f"HABIT-{uuid4().hex[:8]}")
    eligible = client.get("/api/v1/marketing/customers/eligible", headers=auth_headers)
    assert eligible.status_code == 200
    assert any(row["id"] == opted["id"] for row in eligible.json())
    assert all(row["id"] != non_opted["id"] for row in eligible.json())
    profile = client.get(f"/api/v1/marketing/customers/{opted['id']}/habits", headers=auth_headers)
    assert profile.status_code == 200, profile.text
    data = profile.json()
    assert data["purchaseCount"] == 3
    assert data["distinctPurchaseDates"] == 3
    assert data["averageIntervalDays"] == 30
    assert data["estimatedNextRepurchaseDate"]
    assert len(data["products"][0]["purchaseDates"]) == 3
    assert data["products"][0]["nutritionVerified"] is True
    assert "email" not in data and "phone" not in data and "cardId" not in data
    with SessionLocal() as db:
        from app.services.customer_habits import get_customer_purchase_habits
        assert get_customer_purchase_habits(db, non_opted["id"])["purchaseCount"] == 0


def test_habits_count_purchases_not_distinct_dates_and_find_typical_quantity(client, auth_headers):
    customer = _customer(client, auth_headers)
    product = _product(client, auth_headers)
    today = date.today()
    with SessionLocal() as db:
        for idx, (purchased_on, quantity) in enumerate(((today, 2), (today, 2), (today - timedelta(days=30), 5))):
            purchase = Purchase(id=f"SAME-DAY-{uuid4().hex[:10]}-{idx}", customer_id=customer["id"],
                date=purchased_on, time=f"{10 + idx:02d}:00", total=quantity * product["price"],
                channel="Loja", status="Concluída")
            purchase.items.append(PurchaseItem(product_id=product["id"], quantity=quantity, price=product["price"]))
            db.add(purchase)
        db.commit()
        from app.services.customer_habits import get_customer_purchase_habits
        habits = get_customer_purchase_habits(db, customer["id"])
    item = habits["products"][0]
    assert habits["purchaseCount"] == 3
    assert habits["distinctPurchaseDates"] == 2
    assert item["completedPurchaseCount"] == 3
    assert item["distinctPurchaseDates"] == 2
    assert item["typicalQuantityPerPurchase"] == 2
    assert item["averageQuantityPerPurchase"] == 3


def test_habits_tool_is_registered_scoped_and_does_not_expose_customer_pii(client, auth_headers):
    from app.ai.marketing_tools import GET_CUSTOMER_PURCHASE_HABITS, execute_marketing_tool
    from app.services.customer_habits import get_customer_purchase_habits
    customer = _customer(client, auth_headers)
    product = _product(client, auth_headers)
    _add_purchases(customer["id"], [product], prefix=f"TOOL-{uuid4().hex[:8]}")
    key = uuid4().hex
    with SessionLocal() as db:
        result = execute_marketing_tool(db, GET_CUSTOMER_PURCHASE_HABITS.name,
            {"profile_key": key}, {key: customer["id"]})
        assert result["purchaseCount"] == 3
        assert "purchases" not in result and "totalKz" not in str(result)
        assert customer["email"] not in str(result)
        assert customer["name"] not in str(result)
        assert execute_marketing_tool(db, "run_sql", "SELECT *", {key: customer["id"]}) == {"error": "Ferramenta não permitida."}
        assert get_customer_purchase_habits(db, customer["id"])["found"] is True


def test_global_worker_lease_serializes_database_sessions(client, auth_headers):
    import app.services.marketing as service
    with SessionLocal() as first, SessionLocal() as second:
        owner = service._acquire_worker_lease(first)
        assert owner
        assert service._acquire_worker_lease(second) is None
        service._release_worker_lease(first, owner, cooldown_seconds=1)
        assert service._acquire_worker_lease(second) is None
        time.sleep(1.05)
        next_owner = service._acquire_worker_lease(second)
        assert next_owner
        service._release_worker_lease(second, next_owner)


def test_provider_receives_minimized_context_and_generated_ids_are_backend_validated(client, auth_headers):
    from app.schemas.contracts import GenerateMessagesRequest
    from app.services.marketing import generate_messages
    customer = _customer(client, auth_headers)
    product = _product(client, auth_headers)
    _add_purchases(customer["id"], [product], prefix=f"AI-{uuid4().hex[:8]}")
    seen = []
    class FakeProvider:
        name = "fake"
        def complete(self, *, system_prompt, history, tools):
            seen.append((system_prompt, history, tools))
            assert len(tools) == 1 and tools[0].name == "get_customer_purchase_habits"
            return SimpleNamespace(text='{"subject":"Uma sugestão para si","body":"Veja se esta escolha combina com o que costuma comprar.","recommendedProductIds":["INVALID-ID",' + repr(product["id"]).replace("'", '"') + ']}', tool_calls=[])
        def close(self):
            pass
    with SessionLocal() as db:
        result = generate_messages(db, GenerateMessagesRequest(audience="selected", customerIds=[customer["id"]]),
            provider_factory=FakeProvider)
    provider_input = str(seen)
    assert customer["email"] not in provider_input
    assert customer["name"] not in provider_input
    assert customer["phone"] not in provider_input
    assert "cardId" not in provider_input
    assert "purchaseDates" not in provider_input and "totalKz" not in provider_input
    assert "purchaseCount" in provider_input and "averageIntervalDays" in provider_input
    assert result["generatedCount"] == 1
    msg = result["messages"][0]
    assert [p["productId"] for p in msg["recommendedProducts"]] == [product["id"]]
    assert msg["recommendedProducts"][0]["typicalQuantity"] == 1
    assert msg["recommendedProducts"][0]["availableQuantity"] == 1
    assert msg["basketTotalKz"] == product["price"]
    assert msg["availableBasketTotalKz"] == product["price"]
    assert customer["name"] in msg["body"]


def test_snapshot_shows_unavailable_habit_items_and_basket_totals(client, auth_headers):
    customer = _customer(client, auth_headers)
    available = _product(client, auth_headers)
    unavailable = _product(client, auth_headers)
    _add_purchases(customer["id"], [available, unavailable], prefix=f"BASKET-{uuid4().hex[:8]}")
    with SessionLocal() as db:
        stock = db.get(StockRecord, unavailable["id"])
        stock.on_hand = 0
        db.commit()
    message = _generated(client, auth_headers, [customer])[0]
    assert len(message["recommendedProducts"]) == 1
    assert message["recommendedProducts"][0]["productId"] == available["id"]
    assert message["basketTotalKz"] == available["price"]
    assert message["availableBasketTotalKz"] == available["price"]
    assert any(item["productId"] == unavailable["id"] and item["availability"] == "out_of_stock"
        for item in message["unavailableProducts"])


def test_price_and_stock_are_revalidated_at_approval_queue_and_dispatch(client, auth_headers, monkeypatch):
    import app.services.marketing as service
    customer = _customer(client, auth_headers)
    product = _product(client, auth_headers)
    _add_purchases(customer["id"], [product], prefix=f"REVALIDATE-{uuid4().hex[:8]}")
    message = _generated(client, auth_headers, [customer])[0]
    with SessionLocal() as db:
        stored = db.get(Product, product["id"])
        stored.price += 100
        db.commit()
    # Stale price is rejected before human approval.
    assert client.post(f"/api/v1/marketing/messages/{message['id']}/approve", headers=auth_headers).status_code == 409
    # Regeneration snapshots the new real price; approval succeeds.
    regenerated = client.post(f"/api/v1/marketing/messages/{message['id']}/regenerate", headers=auth_headers)
    assert regenerated.status_code == 200, regenerated.text
    assert client.post(f"/api/v1/marketing/messages/{message['id']}/approve", headers=auth_headers).status_code == 200
    # A price change after approval is rejected by the queue endpoint.
    with SessionLocal() as db:
        db.get(Product, product["id"]).price += 100
        db.commit()
    queue_response = client.post("/api/v1/marketing/queue", headers=auth_headers, json={"messageIds": [message["id"]]})
    assert queue_response.status_code == 409

    # A fresh snapshot can be queued, but stock changes before SMTP stop delivery.
    regenerated = client.post(f"/api/v1/marketing/messages/{message['id']}/regenerate", headers=auth_headers)
    assert regenerated.status_code == 200
    assert client.post(f"/api/v1/marketing/messages/{message['id']}/approve", headers=auth_headers).status_code == 200
    queued = client.post("/api/v1/marketing/queue", headers=auth_headers,
        json={"messageIds": [message["id"]], "intervalSeconds": 1})
    assert queued.status_code == 201, queued.text
    with SessionLocal() as db:
        db.get(StockRecord, product["id"]).on_hand = 0
        db.commit()
    sent = []
    with SessionLocal() as db:
        result = service.process_queue_once(db, send_email=lambda *args: sent.append(args),
            delivery_batch_id=queued.json()["deliveryBatchId"])
    assert result["status"] == "failed"
    assert sent == []


def test_generation_fails_closed_when_provider_is_missing(client, auth_headers, monkeypatch):
    import app.services.marketing as service
    customer = _customer(client, auth_headers)
    product = _product(client, auth_headers)
    _add_purchases(customer["id"], [product], prefix=f"NOAI-{uuid4().hex[:8]}")
    monkeypatch.setattr(service, "create_provider", lambda _settings: None)

    response = client.post("/api/v1/marketing/messages/generate", headers=auth_headers,
        json={"audience": "selected", "customerIds": [customer["id"]]})
    assert response.status_code == 503
    assert "não está configurada" in response.json()["detail"]
    with SessionLocal() as db:
        assert db.query(MarketingMessage).filter_by(customer_id=customer["id"]).count() == 0


def test_edit_approval_regeneration_individual_and_mass_queue_and_dedupe(client, auth_headers):
    customers, products = [_customer(client, auth_headers) for _ in range(3)], [_product(client, auth_headers) for _ in range(3)]
    for c, p in zip(customers, products):
        _add_purchases(c["id"], [p], prefix=f"FLOW-{uuid4().hex[:8]}")
    messages = _generated(client, auth_headers, customers)
    first = messages[0]
    edited = client.patch(f"/api/v1/marketing/messages/{first['id']}", headers=auth_headers,
        json={"subject": "Assunto editado", "body": "Texto revisto para aprovação."})
    assert edited.status_code == 200 and edited.json()["subject"] == "Assunto editado"
    approved = client.post(f"/api/v1/marketing/messages/{first['id']}/approve", headers=auth_headers)
    assert approved.status_code == 200 and approved.json()["status"] == "approved"
    edited_after_approval = client.patch(f"/api/v1/marketing/messages/{first['id']}", headers=auth_headers,
        json={"subject": "novo assunto", "body": "novo conteúdo"})
    assert edited_after_approval.status_code == 200 and edited_after_approval.json()["status"] == "draft"
    reapproved = client.post(f"/api/v1/marketing/messages/{first['id']}/approve", headers=auth_headers)
    assert reapproved.status_code == 200 and reapproved.json()["status"] == "approved"
    # Draft regeneration returns the record to draft and must be approved again.
    second, third = messages[1], messages[2]
    regenerated = client.post(f"/api/v1/marketing/messages/{second['id']}/regenerate", headers=auth_headers)
    assert regenerated.status_code == 200 and regenerated.json()["status"] == "draft"
    assert client.post(f"/api/v1/marketing/messages/{second['id']}/approve", headers=auth_headers).status_code == 200
    assert client.post(f"/api/v1/marketing/messages/{third['id']}/approve", headers=auth_headers).status_code == 200
    individual = client.post("/api/v1/marketing/queue", headers=auth_headers,
        json={"messageIds": [first["id"]], "intervalSeconds": 3})
    assert individual.status_code == 201 and individual.json()["queuedCount"] == 1
    assert set(individual.json()) == {"deliveryBatchId", "queuedCount", "intervalSeconds"}
    assert individual.json()["intervalSeconds"] == 3
    assert client.post(f"/api/v1/marketing/queue", headers=auth_headers,
        json={"messageIds": [first["id"]]}).status_code == 409
    mass = client.post("/api/v1/marketing/queue", headers=auth_headers,
        json={"messageIds": [second["id"], third["id"]]})
    assert mass.status_code == 201 and mass.json()["queuedCount"] == 2
    mass_progress = client.get(f"/api/v1/marketing/batches/{mass.json()['deliveryBatchId']}", headers=auth_headers)
    assert mass_progress.status_code == 200
    assert mass_progress.json()["total"] == 2 and mass_progress.json()["queued"] == 2


def test_queue_delivery_progress_consent_revalidation_and_no_external_smtp(client, auth_headers, monkeypatch):
    import app.services.marketing as service
    customer = _customer(client, auth_headers)
    product = _product(client, auth_headers)
    _add_purchases(customer["id"], [product], prefix=f"DELIVER-{uuid4().hex[:8]}")
    message = _generated(client, auth_headers, [customer])[0]
    assert client.post(f"/api/v1/marketing/messages/{message['id']}/approve", headers=auth_headers).status_code == 200
    queued = client.post("/api/v1/marketing/queue", headers=auth_headers,
        json={"messageIds": [message["id"]], "intervalSeconds": 1}).json()
    sent = []
    def fake_smtp(to, subject, body):
        sent.append((to, subject, body))
    monkeypatch.setattr(service.settings, "smtp_host", "")  # Test path must not use configured SMTP.
    with SessionLocal() as db:
        result = service.process_queue_once(db, send_email=fake_smtp, delivery_batch_id=queued["deliveryBatchId"])
        assert result["status"] == "sent"
    assert len(sent) == 1 and sent[0][0] == customer["email"]
    progress = client.get(f"/api/v1/marketing/batches/{queued['deliveryBatchId']}", headers=auth_headers).json()
    assert progress["total"] == 1 and progress["sent"] == 1 and progress["queued"] == 0
    assert progress["progressPercent"] == 100


def test_consent_is_revalidated_before_smtp_and_safe_retry_is_limited(client, auth_headers):
    import app.services.marketing as service
    customer = _customer(client, auth_headers)
    product = _product(client, auth_headers)
    _add_purchases(customer["id"], [product], prefix=f"RETRY-{uuid4().hex[:8]}")
    message = _generated(client, auth_headers, [customer])[0]
    client.post(f"/api/v1/marketing/messages/{message['id']}/approve", headers=auth_headers)
    consent_batch = client.post("/api/v1/marketing/queue", headers=auth_headers, json={"messageIds": [message["id"]], "intervalSeconds": 1}).json()
    # Revocation after enqueue means the SMTP callback is never entered.
    client.patch(f"/api/v1/customers/{customer['id']}", headers=auth_headers, json={"marketingOptIn": False})
    called = []
    with SessionLocal() as db:
        result = service.process_queue_once(db, send_email=lambda *args: called.append(args), delivery_batch_id=consent_batch["deliveryBatchId"])
        assert result["status"] == "failed"
    assert called == []
    time.sleep(1.05)

    # A distinct eligible recipient demonstrates a safe, bounded retry then success.
    customer2 = _customer(client, auth_headers)
    product2 = _product(client, auth_headers)
    _add_purchases(customer2["id"], [product2], prefix=f"RETRY2-{uuid4().hex[:8]}")
    message2 = _generated(client, auth_headers, [customer2])[0]
    client.post(f"/api/v1/marketing/messages/{message2['id']}/approve", headers=auth_headers)
    retry_batch = client.post("/api/v1/marketing/queue", headers=auth_headers, json={"messageIds": [message2["id"]], "intervalSeconds": 1}).json()
    attempts = {"n": 0}
    def safe_then_ok(*_args):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise service.DeliveryFailure("SMTP recusou antes da entrega", safe_to_retry=True)
    with SessionLocal() as db:
        assert service.process_queue_once(db, send_email=safe_then_ok, delivery_batch_id=retry_batch["deliveryBatchId"])["status"] == "retrying"
    time.sleep(1.05)
    with SessionLocal() as db:
        assert service.process_queue_once(db, send_email=safe_then_ok, delivery_batch_id=retry_batch["deliveryBatchId"])["status"] == "sent"
    assert attempts["n"] == 2
    with SessionLocal() as db:
        saved = db.get(MarketingMessage, message2["id"])
        assert saved.attempt_count == 2 and saved.status == "sent"


def test_ambiguous_send_is_not_retried_and_unapproved_queue_rejected(client, auth_headers):
    import app.services.marketing as service
    customer = _customer(client, auth_headers)
    product = _product(client, auth_headers)
    _add_purchases(customer["id"], [product], prefix=f"AMB-{uuid4().hex[:8]}")
    message = _generated(client, auth_headers, [customer])[0]
    assert client.post("/api/v1/marketing/queue", headers=auth_headers,
        json={"messageIds": [message["id"]]}).status_code == 409
    client.post(f"/api/v1/marketing/messages/{message['id']}/approve", headers=auth_headers)
    ambiguous_batch = client.post("/api/v1/marketing/queue", headers=auth_headers, json={"messageIds": [message["id"]]}).json()
    calls = {"n": 0}
    def ambiguous(*_args):
        calls["n"] += 1
        raise RuntimeError("connection lost during SMTP DATA")
    with SessionLocal() as db:
        assert service.process_queue_once(db, send_email=ambiguous, delivery_batch_id=ambiguous_batch["deliveryBatchId"])["status"] == "failed"
        assert service.process_queue_once(db, send_email=ambiguous, delivery_batch_id=ambiguous_batch["deliveryBatchId"]) is None
    assert calls["n"] == 1


def test_safe_retries_stop_at_the_configured_attempt_limit(client, auth_headers):
    import app.services.marketing as service
    customer = _customer(client, auth_headers)
    product = _product(client, auth_headers)
    _add_purchases(customer["id"], [product], prefix=f"CAP-{uuid4().hex[:8]}")
    message = _generated(client, auth_headers, [customer])[0]
    client.post(f"/api/v1/marketing/messages/{message['id']}/approve", headers=auth_headers)
    batch = client.post("/api/v1/marketing/queue", headers=auth_headers, json={"messageIds": [message["id"]], "intervalSeconds": 1}).json()
    def safe_failure(*_args):
        raise service.DeliveryFailure("servidor recusou antes do envio", safe_to_retry=True)
    with SessionLocal() as db:
        assert service.process_queue_once(db, send_email=safe_failure, delivery_batch_id=batch["deliveryBatchId"])["status"] == "retrying"
    time.sleep(1.05)
    with SessionLocal() as db:
        assert service.process_queue_once(db, send_email=safe_failure, delivery_batch_id=batch["deliveryBatchId"])["status"] == "retrying"
    time.sleep(1.05)
    with SessionLocal() as db:
        assert service.process_queue_once(db, send_email=safe_failure, delivery_batch_id=batch["deliveryBatchId"])["status"] == "failed"
    with SessionLocal() as db:
        assert service.process_queue_once(db, send_email=safe_failure, delivery_batch_id=batch["deliveryBatchId"]) is None
        saved = db.get(MarketingMessage, message["id"])
        assert saved.status == "failed" and saved.attempt_count == saved.max_attempts == 3
