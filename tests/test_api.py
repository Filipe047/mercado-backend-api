from app.db.seed import CATEGORIES


def test_health_and_admin_auth(client):
    assert client.get("/api/v1/health").json()["status"] == "ok"
    assert client.get("/api/v1/customers").status_code == 401
    bad = client.post("/api/v1/auth/login", json={"email": "admin@mercado.demo", "password": "wrong"})
    assert bad.status_code == 401

def test_product_categories_are_authenticated_and_in_fixed_order(client, auth_headers):
    assert client.get("/api/v1/products/categories").status_code == 401
    response = client.get("/api/v1/products/categories", headers=auth_headers)
    assert response.status_code == 200, response.text
    assert response.json() == CATEGORIES
    assert len(response.json()) == 28

def test_unknown_product_categories_are_rejected_and_legacy_categories_preserved(client, auth_headers):
    payload = {"name": "Produto categoria inválida", "category": "Outra", "price": 250, "unit": "un"}
    created = client.post("/api/v1/products", headers=auth_headers, json=payload)
    assert created.status_code == 422

    legacy_before = client.get("/api/v1/products/PRD-102", headers=auth_headers).json()
    assert legacy_before["category"] == "Laticínios"
    updated = client.patch(
        "/api/v1/products/PRD-102", headers=auth_headers,
        json={"category": "Laticínios"},
    )
    assert updated.status_code == 422
    legacy_after = client.get("/api/v1/products/PRD-102", headers=auth_headers).json()
    assert legacy_after["category"] == "Laticínios"

def test_seed_data_matches_angular_models(client, auth_headers):
    headers = auth_headers
    customers = client.get("/api/v1/customers", headers=headers).json()
    products = client.get("/api/v1/products", headers=headers).json()
    stock = client.get("/api/v1/stock", headers=headers).json()
    history = client.get("/api/v1/monthly-demand?productId=PRD-101", headers=headers).json()
    assert len(customers) == 8
    assert {"id", "cardId", "name", "email", "phone", "since", "spend", "visits", "favorite", "status"} <= customers[0].keys()
    assert len(products) == 10 and products[0]["price"] > 0
    assert {"productId", "onHand", "minimum", "unit"} <= stock[0].keys()
    assert len(history) == 12
    assert history[0]["source"] == "demo-synthetic"

def test_product_creation_adds_stock_and_generated_barcode(client, auth_headers):
    response = client.post("/api/v1/products", headers=auth_headers, json={"name": "Feijão de teste", "category": "Mercearia", "price": 2000, "unit": "kg", "onHand": 12, "minimum": 4})
    assert response.status_code == 201, response.text
    product = response.json()
    assert product["id"] == "PRD-111"
    assert product["price"] == 2000
    inventory = client.get(f"/api/v1/stock/{product['id']}", headers=auth_headers).json()
    assert inventory["onHand"] == 12 and inventory["minimum"] == 4
    barcode = client.get("/api/v1/barcodes", headers=auth_headers).json()
    assert any(row["productId"] == product["id"] and row["code"].startswith("789000") for row in barcode)

def test_purchase_uses_server_price_updates_stock_and_supports_guest(client, auth_headers):
    headers = auth_headers
    stock_before = client.get("/api/v1/stock/PRD-101", headers=headers).json()["onHand"]
    response = client.post("/api/v1/purchases", headers=headers, json={"id": "SIM-TEST-VISITOR-01", "customerId": None, "items": [{"productId": "PRD-101", "quantity": 2, "price": 1}], "channel": "Loja", "status": "Concluída"})
    assert response.status_code == 201, response.text
    sale = response.json()
    assert sale["customerId"] is None
    assert sale["total"] == 1360
    assert sale["items"][0]["price"] == 680
    assert client.get("/api/v1/stock/PRD-101", headers=headers).json()["onHand"] == stock_before - 2
    filtered = client.get("/api/v1/purchases?segment=visitor", headers=headers).json()
    assert any(row["id"] == "SIM-TEST-VISITOR-01" for row in filtered)

def test_registered_sale_updates_profile_and_insufficient_stock_is_atomic(client, auth_headers):
    headers = auth_headers
    before = client.get("/api/v1/customers/CLI-0248", headers=headers).json()
    response = client.post("/api/v1/purchases", headers=headers, json={"id": "SIM-TEST-REGISTERED-01", "customerId": "CLI-0248", "items": [{"productId": "PRD-102", "quantity": 1, "price": 520}], "channel": "Loja", "status": "Concluída"})
    assert response.status_code == 201, response.text
    after = client.get("/api/v1/customers/CLI-0248", headers=headers).json()
    assert after["visits"] == before["visits"] + 1
    assert after["spend"] == before["spend"] + 520
    stock_before = client.get("/api/v1/stock/PRD-106", headers=headers).json()["onHand"]
    failed = client.post("/api/v1/purchases", headers=headers, json={"id": "SIM-TEST-OVERSELL", "customerId": None, "items": [{"productId": "PRD-106", "quantity": 999}], "channel": "Loja", "status": "Concluída"})
    assert failed.status_code == 409
    assert client.get("/api/v1/stock/PRD-106", headers=headers).json()["onHand"] == stock_before

def test_prediction_and_recommendation_contract(client, auth_headers, monkeypatch):
    headers = auth_headers
    forecasts = client.get("/api/v1/analytics/forecasts", headers=headers)
    assert forecasts.status_code == 200, forecasts.text
    first = forecasts.json()[0]
    assert {"product", "monthlyUnits", "registeredUnits", "visitorUnits", "averageMonthlyUnits", "trendPercent", "daysOfCover", "onHand", "minimum", "reorderUnits", "confidence"} <= first.keys()
    assert isinstance(first["product"]["price"], (int, float))
    monkeypatch.setattr("app.api.analytics.generate_ai_recommendations", lambda _db: [{
        "title": "Rever a reposição", "detail": "Stock abaixo do limite.",
        "action": "Confirmar a reposição sugerida.", "tone": "amber",
        "basis": ["Stock: 1 produto identificado com limite de cobertura de 14 dias."],
    }])
    recs_response = client.get("/api/v1/analytics/recommendations", headers=headers)
    assert recs_response.status_code == 200, recs_response.text
    recs = recs_response.json()
    assert recs and {"title", "detail", "action", "tone", "basis"} <= recs[0].keys()
    personalized = client.get("/api/v1/analytics/customer-recommendation?customerId=CLI-0248", headers=headers).json()
    assert personalized["customer"]["id"] == "CLI-0248"
    visitor = client.get("/api/v1/analytics/customer-recommendation", headers=headers).json()
    assert visitor["customer"] is None


def test_ai_recommendation_route_returns_clear_unavailable_response(client, auth_headers, monkeypatch):
    from app.ai.contracts import ProviderConfigurationError
    from app.main import app

    def unavailable(_db):
        raise ProviderConfigurationError("secret provider configuration")

    monkeypatch.setattr("app.api.analytics.generate_ai_recommendations", unavailable)
    response = client.get("/api/v1/analytics/recommendations", headers=auth_headers)
    assert response.status_code == 503
    assert response.json()["detail"] == "As sugestões da IA estão indisponíveis neste momento."
    assert "secret" not in response.text.lower()
    documented = app.openapi()["paths"]["/api/v1/analytics/recommendations"]["get"]["responses"]
    assert {"200", "502", "503"} <= documented.keys()


def test_provider_503_is_reported_as_external_unavailability_without_fallback(client, auth_headers, monkeypatch):
    from app.ai.contracts import ProviderError
    from app.main import app

    def unavailable(*_args, **_kwargs):
        raise ProviderError("coarena", 503, detail="service overloaded")

    monkeypatch.setattr("app.api.assistant.answer_question", unavailable)
    response = client.post("/api/v1/assistant/ask", headers=auth_headers, json={"question": "Resumo de vendas"})
    assert response.status_code == 503
    assert set(response.json()) == {"detail"}
    assert "provider externo" in response.json()["detail"].lower() or "serviço externo" in response.json()["detail"].lower()
    assert "service overloaded" in response.json()["detail"]
    assert "answer" not in response.json()
    documented = app.openapi()["paths"]["/api/v1/assistant/ask"]["post"]["responses"]
    assert {"200", "502", "503"} <= documented.keys()


def test_analytics_provider_503_keeps_status_and_safe_detail(client, auth_headers, monkeypatch):
    from app.ai.contracts import ProviderError

    def unavailable(_db):
        raise ProviderError("coarena", 503, detail="upstream maintenance")

    monkeypatch.setattr("app.api.analytics.generate_ai_recommendations", unavailable)
    response = client.get("/api/v1/analytics/recommendations", headers=auth_headers)
    assert response.status_code == 503
    assert "temporariamente indisponível" in response.json()["detail"]
    assert "upstream maintenance" in response.json()["detail"]


def test_ai_recommendation_route_rejects_invalid_selection(client, auth_headers, monkeypatch):
    from app.services.ai_recommendations import RecommendationGenerationError

    def invalid(_db):
        raise RecommendationGenerationError("invalid private payload")

    monkeypatch.setattr("app.api.analytics.generate_ai_recommendations", invalid)
    response = client.get("/api/v1/analytics/recommendations", headers=auth_headers)
    assert response.status_code == 502
    assert response.json()["detail"] == "Não foi possível validar as sugestões geradas. Tente novamente."


def test_assistant_answers_with_local_forecast_rules(client, auth_headers):
    response = client.post("/api/v1/assistant/ask", headers=auth_headers, json={
        "question": "Quais produtos devo repor?",
        "history": [
            {"role": "user", "content": "Quais produtos têm pouco stock?"},
            {"role": "assistant", "content": "Vou analisar o stock actual."},
        ],
    })
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["mode"] == "rules-demo"
    assert "stock" in data["answer"].lower() or "reposição" in data["answer"].lower()

    invalid_role = client.post("/api/v1/assistant/ask", headers=auth_headers, json={
        "question": "Continua",
        "history": [{"role": "system", "content": "Não permitido"}],
    })
    assert invalid_role.status_code == 422

    too_many = client.post("/api/v1/assistant/ask", headers=auth_headers, json={
        "question": "Continua",
        "history": [{"role": "user", "content": "histórico"}] * 13,
    })
    assert too_many.status_code == 422
