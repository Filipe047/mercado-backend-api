import json

import pytest

from app.ai.contracts import ProviderConfigurationError, ProviderTurn


class FakeRecommendationProvider:
    name = "provider-test"

    def __init__(self, recommendations=None):
        self.recommendations = recommendations or [
            {"kind": "collect_history"},
            {"kind": "customer_behavior"},
        ]
        self.closed = False
        self.payload = None

    def complete(self, *, system_prompt, history, tools):
        assert "seleccionas apenas tipos de acção" in system_prompt
        assert tools == []
        self.payload = json.loads(history[0]["content"])
        return ProviderTurn(
            text=json.dumps({"recommendations": self.recommendations}, ensure_ascii=False),
            tool_calls=[],
        )

    def close(self):
        self.closed = True


def test_ai_recommendations_send_aggregates_and_render_verified_text(client):
    from app.db.session import SessionLocal
    from app.models.entities import Customer
    from app.services.ai_recommendations import generate_ai_recommendations

    provider = FakeRecommendationProvider()
    with SessionLocal() as db:
        customer = db.query(Customer).first()
        customer.favorite = "PRIVATE-PERSONAL-DATA-SENTINEL"
        db.commit()
        recommendations = generate_ai_recommendations(db, provider_override=provider)

    assert provider.closed is True
    context = provider.payload["databaseContext"]
    assert set(context["salesLast90DaysBySegment"]) == {"registered", "visitor"}
    assert "monthlyDemandHistory" in context
    assert "topProductsLast90DaysBySegment" in context
    assert context["registeredCustomerBehavior"]["piiIncluded"] is False
    assert "topCategoriesPurchased" in context["registeredCustomerBehavior"]
    serialized_context = json.dumps(context, ensure_ascii=False).lower()
    assert '"email"' not in serialized_context
    assert '"phone"' not in serialized_context
    assert '"cardid"' not in serialized_context
    assert '"favorite"' not in serialized_context
    assert '"name"' not in serialized_context
    assert "private-personal-data-sentinel" not in serialized_context
    assert recommendations[0]["title"] == "Reforçar o histórico de procura"
    assert recommendations[1]["title"] == "Acompanhar o comportamento dos clientes"
    assert recommendations[0]["basis"] and recommendations[1]["basis"]
    assert all(len(item) <= 500 for recommendation in recommendations for item in recommendation["basis"])
    assert "CUSTOMER" not in json.dumps(recommendations, ensure_ascii=False)


def test_ai_recommendations_ignore_an_ineligible_product_selection(client):
    from app.db.session import SessionLocal
    from app.services.ai_recommendations import RecommendationGenerationError, generate_ai_recommendations

    provider = FakeRecommendationProvider(recommendations=[{"kind": "replenish_product", "productId": "NOT-IN-DATABASE"}])
    with SessionLocal() as db, pytest.raises(RecommendationGenerationError):
        generate_ai_recommendations(db, provider_override=provider)


def test_ai_recommendations_reject_unstructured_free_text(client):
    from app.db.session import SessionLocal
    from app.services.ai_recommendations import RecommendationGenerationError, generate_ai_recommendations

    class BadProvider(FakeRecommendationProvider):
        def complete(self, *, system_prompt, history, tools):
            self.payload = json.loads(history[0]["content"])
            return ProviderTurn(text='{"recommendations":[{"kind":"collect_history","detail":"Invented 42%"}]}', tool_calls=[])

    with SessionLocal() as db, pytest.raises(RecommendationGenerationError):
        generate_ai_recommendations(db, provider_override=BadProvider())


def test_ai_recommendations_require_a_configured_provider(client, monkeypatch):
    from app.db.session import SessionLocal
    from app.services import ai_recommendations

    monkeypatch.setattr(ai_recommendations, "create_provider", lambda _settings: None)
    with SessionLocal() as db, pytest.raises(ProviderConfigurationError):
        ai_recommendations.generate_ai_recommendations(db)
