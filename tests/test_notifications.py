from datetime import date, datetime, timedelta, timezone


def test_customer_consent_and_product_validation(client, auth_headers):
    headers = auth_headers
    created = client.post("/api/v1/customers", headers=headers, json={
        "name": "Cliente Optin", "email": "optin-validation@example.com", "phone": "+244923456789"
    })
    assert created.status_code == 201, created.text
    customer = created.json()
    assert customer["marketingOptIn"] is False
    assert customer["marketingConsentAt"] is None
    updated = client.patch(f"/api/v1/customers/{customer['id']}", headers=headers, json={"marketingOptIn": True})
    assert updated.status_code == 200
    assert updated.json()["marketingOptIn"] is True
    assert updated.json()["marketingConsentAt"]
    revoked = client.patch(f"/api/v1/customers/{customer['id']}", headers=headers, json={"marketingOptIn": False})
    assert revoked.json()["marketingConsentAt"] is None

    invalid_url = client.post("/api/v1/products", headers=headers, json={
        "name": "Produto imagem inválida", "category": "Mercearia", "price": 10, "unit": "un",
        "imageUrl": "javascript:alert(1)"
    })
    assert invalid_url.status_code == 422
    invalid_nutrition = client.post("/api/v1/products", headers=headers, json={
        "name": "Produto nutriente inválido", "category": "Mercearia", "price": 10, "unit": "un",
        "nutritionProteinG": -0.1
    })
    assert invalid_nutrition.status_code == 422
    valid = client.post("/api/v1/products", headers=headers, json={
        "name": "Produto nutricional", "category": "Mercearia", "price": 10, "unit": "un",
        "nutritionServingSize": "100 g", "nutritionProteinG": 4.5,
        "nutritionSource": "Rótulo do fabricante", "nutritionVerified": True,
    })
    assert valid.status_code == 201, valid.text
    assert valid.json()["nutritionProteinG"] == 4.5
    assert valid.json()["nutritionVerified"] is True
    assert valid.json()["nutritionSource"] == "Rótulo do fabricante"
    assert valid.json()["nutritionVerifiedAt"]
    assert valid.json()["nutritionEnergyKcal"] is None


def test_product_image_url_accepts_http_https_and_persists_on_create_and_update(client, auth_headers):
    created = client.post("/api/v1/products", headers=auth_headers, json={
        "name": "Imagem HTTP", "category": "Mercearia", "price": 10, "unit": "un",
        "imageUrl": "http://images.example.test/item.png",
    })
    assert created.status_code == 201, created.text
    assert created.json()["imageUrl"] == "http://images.example.test/item.png"

    updated = client.patch(f"/api/v1/products/{created.json()['id']}", headers=auth_headers, json={
        "imageUrl": "https://images.example.test/item-secure.png",
    })
    assert updated.status_code == 200, updated.text
    assert updated.json()["imageUrl"] == "https://images.example.test/item-secure.png"

    rejected = client.patch(f"/api/v1/products/{created.json()['id']}", headers=auth_headers, json={
        "imageUrl": "file:///etc/passwd",
    })
    assert rejected.status_code == 422

    oversized = client.patch(f"/api/v1/products/{created.json()['id']}", headers=auth_headers, json={
        "imageUrl": "https://images.example.test/" + "x" * 500,
    })
    assert oversized.status_code == 422


def test_campaign_approval_and_rejection_are_explicit(client, auth_headers):
    headers = auth_headers
    payload = {"title": "Campanha sazonal", "category": "seasonal_campaign", "scheduleMode": "fixed",
        "scheduledAt": (datetime.now(timezone.utc) + timedelta(days=5)).isoformat(),
        "subject": "Campanha de teste", "body": "Conteúdo de teste"}
    response = client.post("/api/v1/notifications/campaigns", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    campaign = response.json()
    assert campaign["status"] == "pending_approval" and campaign["approvalRequired"] is True
    assert client.get("/api/v1/notifications").status_code == 401
    approved = client.post(f"/api/v1/notifications/{campaign['id']}/approve", headers=headers)
    assert approved.status_code == 200 and approved.json()["status"] == "scheduled"
    assert client.post(f"/api/v1/notifications/{campaign['id']}/reject", headers=headers).status_code == 409
    payload["category"] = "extraordinary"
    rejected = client.post("/api/v1/notifications/campaigns", headers=headers, json=payload).json()
    response = client.post(f"/api/v1/notifications/{rejected['id']}/reject", headers=headers)
    assert response.status_code == 200 and response.json()["status"] == "cancelled"
    naive = {**payload, "scheduledAt": (datetime.now() + timedelta(days=2)).isoformat()}
    assert client.post("/api/v1/notifications/campaigns", headers=headers, json=naive).status_code == 422


def test_stock_zero_to_positive_creates_opted_in_buyer_alert(client, auth_headers):
    headers = auth_headers
    customer = client.post("/api/v1/customers", headers=headers, json={
        "name": "Comprador Restock", "email": "buyer-restock@example.com", "phone": "+244923456780", "marketingOptIn": True
    }).json()
    product = client.post("/api/v1/products", headers=headers, json={
        "name": "Arroz Restock Test", "category": "Mercearia", "price": 100, "unit": "kg", "onHand": 2
    }).json()
    for index, purchased_on in enumerate((date.today() - timedelta(days=30), date.today())):
        purchase = client.post("/api/v1/purchases", headers=headers, json={
            "id": f"RESTOCK-OPTIN-PURCHASE-{index}", "customerId": customer["id"], "date": purchased_on.isoformat(),
            "items": [{"productId": product["id"], "quantity": 1}]
        })
        assert purchase.status_code == 201, purchase.text
    assert client.get(f"/api/v1/stock/{product['id']}", headers=headers).json()["onHand"] == 0
    updated = client.patch(f"/api/v1/stock/{product['id']}", headers=headers, json={"onHand": 3})
    assert updated.status_code == 200
    notifications = client.get("/api/v1/notifications", headers=headers).json()
    matches = [item for item in notifications if item["category"] == "stock_restock" and item["productId"] == product["id"]]
    assert len(matches) == 1
    assert matches[0]["customerId"] == customer["id"]
    assert matches[0]["status"] == "scheduled" and matches[0]["approvalRequired"] is False


def test_calendar_includes_dynamic_forecast_from_three_real_purchase_dates(client, auth_headers):
    from app.db.session import SessionLocal
    from app.models.entities import Customer, Notification, Product, Purchase, PurchaseItem, StockRecord
    headers = auth_headers
    customer = client.post("/api/v1/customers", headers=headers, json={
        "name": "Comprador Frequente", "email": "buyer-cycle@example.com", "phone": "+244923456781", "marketingOptIn": True
    }).json()
    product = client.post("/api/v1/products", headers=headers, json={
        "name": "Arroz Frequente", "category": "Mercearia", "price": 100, "unit": "kg", "onHand": 8
    }).json()
    today = date.today()
    with SessionLocal() as db:
        for i, purchased in enumerate((today - timedelta(days=60), today - timedelta(days=30), today)):
            purchase = Purchase(id=f"CYCLE-TEST-{i}", customer_id=customer["id"], date=purchased, time="10:00", total=100, channel="Loja", status="Concluída")
            purchase.items.append(PurchaseItem(product_id=product["id"], quantity=1, price=100))
            db.add(purchase)
        db.commit()
    opportunity = today + timedelta(days=30)
    response = client.get(f"/api/v1/notifications/calendar?startDate={opportunity.isoformat()}&endDate={opportunity.isoformat()}", headers=headers)
    assert response.status_code == 200, response.text
    events = [event for event in response.json() if event["scheduleMode"] == "dynamic"]
    event = next(event for event in events if event["customerId"] == customer["id"] and event["productId"] == product["id"])
    assert "3 datas reais" in event["triggerDescription"]
    assert "não é um email preparado" in event["body"]
    with SessionLocal() as db:
        db.add(Notification(
            id="DYNAMIC-CALENDAR-MATERIALIZED",
            title="Sugestão agendada",
            category="personalized_recommendation",
            schedule_mode="dynamic",
            scheduled_at=datetime.combine(opportunity, datetime.min.time(), tzinfo=timezone.utc),
            status="scheduled",
            approval_required=False,
            customer_id=customer["id"],
            product_id=product["id"],
            subject="Sugestão validada",
            body="Mensagem já preparada para o cliente.",
            trigger_description="Compra dinâmica validada.",
            dedupe_key="dynamic-calendar-materialized-test",
        ))
        db.commit()
    repeated = client.get(
        f"/api/v1/notifications/calendar?startDate={opportunity.isoformat()}&endDate={opportunity.isoformat()}",
        headers=headers,
    )
    materialized = [event for event in repeated.json() if event["customerId"] == customer["id"] and event["productId"] == product["id"]]
    assert len(materialized) == 1 and materialized[0]["id"] == "DYNAMIC-CALENDAR-MATERIALIZED"


def test_smtp_user_alias_is_supported_without_sender_override(monkeypatch):
    from app.core.config import Settings

    monkeypatch.setenv("SMTP_HOST", "smtp.example.invalid")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USER", "test-sender@example.invalid")
    monkeypatch.setenv("SMTP_PASSWORD", "unit-test-only")
    monkeypatch.delenv("SMTP_USERNAME", raising=False)
    configured = Settings(_env_file=None)
    assert configured.smtp_username == "test-sender@example.invalid"
    assert configured.smtp_configured is True


def test_dynamic_recommendation_uses_observed_combo_and_verified_nutrition(client, auth_headers):
    from types import SimpleNamespace
    from app.db.session import SessionLocal
    from app.models.entities import Notification, Purchase, PurchaseItem
    from app.services.notifications import materialize_due_dynamic_recommendations

    customer = client.post("/api/v1/customers", headers=auth_headers, json={
        "name": "Cliente Combinação", "email": "combo-test-unique@example.com",
        "phone": "+244923456782", "marketingOptIn": True,
    }).json()
    primary = client.post("/api/v1/products", headers=auth_headers, json={
        "name": "Arroz combo test", "category": "Mercearia", "price": 100, "unit": "kg", "onHand": 5,
        "nutritionServingSize": "100 g", "nutritionEnergyKcal": 130,
        "nutritionProteinG": 2, "nutritionCarbsG": 26, "nutritionFatG": 1, "nutritionFiberG": 1,
        "nutritionSource": "Rótulo do fabricante", "nutritionVerified": True,
    }).json()
    companion = client.post("/api/v1/products", headers=auth_headers, json={
        "name": "Feijão combo test", "category": "Mercearia", "price": 100, "unit": "kg", "onHand": 5,
        "nutritionServingSize": "100 g", "nutritionEnergyKcal": 120,
        "nutritionProteinG": 5, "nutritionCarbsG": 20, "nutritionFatG": 1, "nutritionFiberG": 6,
        "nutritionSource": "Rótulo do fabricante", "nutritionVerified": True,
    }).json()
    today = date.today()
    with SessionLocal() as db:
        for index, purchased in enumerate((today - timedelta(days=60), today - timedelta(days=30), today)):
            purchase = Purchase(
                id=f"COMBO-CYCLE-{index}", customer_id=customer["id"], date=purchased,
                time="10:00", total=200, channel="Loja", status="Concluída",
            )
            purchase.items.extend([
                PurchaseItem(product_id=primary["id"], quantity=1, price=100),
                PurchaseItem(product_id=companion["id"], quantity=1, price=100),
            ])
            db.add(purchase)
        db.commit()

    class FakeProvider:
        def __init__(self):
            self.inputs = []
            self.closed = False

        def complete(self, *, system_prompt, history, tools):
            self.inputs.extend(history)
            assert tools == []
            return SimpleNamespace(
                text='{"subject":"Sugestão de combinação","body":"Pode combinar Arroz combo test com Feijão combo test na próxima compra."}',
                tool_calls=[],
            )

        def close(self):
            self.closed = True

    fake = FakeProvider()
    with SessionLocal() as db:
        created = materialize_due_dynamic_recommendations(
            db, provider_factory=lambda: fake, today=today + timedelta(days=30)
        )
        assert created == 1
        row = db.query(Notification).filter_by(
            category="personalized_recommendation", customer_id=customer["id"]
        ).one()
        assert row.status == "scheduled"
        assert row.approval_required is False
        assert "Arroz combo test" in row.body and "Feijão combo test" in row.body
        assert "energia: 250 kcal" in row.body
        assert "proteínas: 7 g" in row.body
    assert "combo-test-unique@example.com" not in "".join(item["content"] for item in fake.inputs)
    assert fake.closed is True


def test_security_settings_are_not_usable_without_real_configuration():
    from app.core.config import Settings

    empty = Settings(_env_file=None, secret_key="", admin_email="", admin_password="")
    weak = Settings(_env_file=None, secret_key="short", admin_email="admin@example.com", admin_password="weak")
    strong = Settings(
        _env_file=None,
        secret_key="safe-test-signing-secret-with-more-than-32-characters",
        admin_email="admin@example.com",
        admin_password="test-only-strong-password-2026",
    )
    assert empty.security_configured is False
    assert weak.security_configured is False
    assert strong.security_configured is True


def test_retry_is_manual_and_stale_sending_is_recovered_without_smtp(client, auth_headers, monkeypatch):
    from app.db.session import SessionLocal
    from app.models.entities import Customer, Notification
    import app.services.notifications as notifications_service

    customer = client.post("/api/v1/customers", headers=auth_headers, json={
        "name": "Cliente Reenvio", "email": "retry-test-unique@example.com",
        "phone": "+244923456783", "marketingOptIn": True,
    }).json()
    product = client.post("/api/v1/products", headers=auth_headers, json={
        "name": "Produto Reenvio", "category": "Mercearia", "price": 100, "unit": "un", "onHand": 3,
    }).json()
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        db.add(Notification(
            id="NTF-RETRY-UNIQUE", title="Alerta falhado", category="stock_restock", schedule_mode="dynamic",
            scheduled_at=now - timedelta(minutes=2), status="failed", approval_required=False,
            customer_id=customer["id"], product_id=product["id"], subject="Disponível", body="Já disponível",
            dedupe_key="dedupe-retry-unique", attempt_count=1, last_error="Falha SMTP",
        ))
        db.add(Notification(
            id="NTF-STUCK-UNIQUE", title="Envio interrompido", category="stock_restock", schedule_mode="dynamic",
            scheduled_at=now - timedelta(minutes=30), status="sending", approval_required=False,
            customer_id=customer["id"], product_id=product["id"], subject="Disponível", body="Já disponível",
            dedupe_key="dedupe-stuck-unique", attempt_count=1, sending_started_at=now - timedelta(minutes=20),
        ))
        db.add(Notification(
            id="NTF-CAMPAIGN-FAILED-UNIQUE", title="Campanha parcialmente enviada", category="seasonal_campaign",
            schedule_mode="fixed", scheduled_at=now - timedelta(minutes=2), status="failed", approval_required=True,
            subject="Campanha", body="Mensagem", dedupe_key="dedupe-campaign-failed-unique", attempt_count=1,
            last_error="O envio pode ter sido parcial",
        ))
        db.commit()

    retried = client.post("/api/v1/notifications/NTF-RETRY-UNIQUE/retry", headers=auth_headers,
        json={"acknowledgePossibleDuplicate": True})
    assert retried.status_code == 200, retried.text
    assert retried.json()["status"] == "scheduled" and retried.json()["attemptCount"] == 1
    campaign_retry = client.post("/api/v1/notifications/NTF-CAMPAIGN-FAILED-UNIQUE/retry", headers=auth_headers,
        json={"acknowledgePossibleDuplicate": True})
    assert campaign_retry.status_code == 409
    assert client.post("/api/v1/notifications/NTF-RETRY-UNIQUE/retry", headers=auth_headers,
        json={"acknowledgePossibleDuplicate": False}).status_code == 422

    def fake_smtp(*_args, **_kwargs):
        raise RuntimeError("fake transport, no external request")

    monkeypatch.setattr(notifications_service, "_send_email", fake_smtp)
    with SessionLocal() as db:
        notifications_service.dispatch_due_notifications(db)
        stuck = db.get(Notification, "NTF-STUCK-UNIQUE")
        assert stuck.status == "failed"
        assert "indeterminado" in stuck.last_error
        assert stuck.sending_started_at is None


def test_campaign_ai_draft_has_no_tools_and_is_not_persisted_or_sent():
    from types import SimpleNamespace
    from app.schemas.contracts import CampaignDraftRequest
    from app.services.notifications import draft_campaign_content

    class FakeProvider:
        def __init__(self):
            self.inputs = []
            self.closed = False

        def complete(self, *, system_prompt, history, tools):
            self.inputs.extend(history)
            assert tools == []
            assert "não envies" in system_prompt.lower()
            return SimpleNamespace(
                text='{"subject":"Novidades na loja","body":"Esta semana, aproveite o desconto de 10% em produtos de mercearia."}',
                tool_calls=[],
            )

        def close(self):
            self.closed = True

    fake = FakeProvider()
    draft = draft_campaign_content(
        CampaignDraftRequest(
            title="Destaque de mercearia",
            category="general_campaign",
            brief="Desconto de 10% confirmado. Contacto +244923456789; cliente@example.com.",
        ),
        provider_factory=lambda: fake,
    )
    assert draft.subject == "Novidades na loja"
    assert "10%" in draft.body
    assert "+244923456789" not in fake.inputs[0]["content"]
    assert "cliente@example.com" not in fake.inputs[0]["content"]
    assert fake.closed is True
