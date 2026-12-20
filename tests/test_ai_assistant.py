def test_assistant_orchestrates_read_only_tools_without_mutating_stock(client):
    from app.ai.contracts import ProviderTurn, ToolCall
    from app.ai.tools import execute_tool
    from app.db.session import SessionLocal
    from app.models.entities import StockRecord
    from app.services.assistant import answer_question

    class FakeProvider:
        name = "provider-test"
        def __init__(self):
            self.calls = 0
            self.observed_results = None
        def complete(self, *, system_prompt, history, tools):
            self.calls += 1
            if self.calls == 1:
                assert history[0] == {"role": "user", "content": "Resume o contexto anterior"}
                assert history[1] == {"role": "assistant", "content": "Houve 12 compras recentes."}
                assert history[2]["role"] == "user"
                assert "get_stock_risks" in {tool.name for tool in tools}
                return ProviderTurn(text="", tool_calls=[ToolCall(id="test_call_1", name="get_stock_risks", arguments='{"limit":3}')])
            self.observed_results = history[-1]["results"]
            return ProviderTurn(text="Consultei os riscos com os dados actuais.", tool_calls=[])
        def close(self):
            pass

    with SessionLocal() as db:
        before = db.get(StockRecord, "PRD-101").on_hand
        provider = FakeProvider()
        response = answer_question(
            db,
            "Quais produtos devo rever?",
            conversation_history=[
                {"role": "user", "content": "Resume o contexto anterior"},
                {"role": "assistant", "content": "Houve 12 compras recentes."},
                {"role": "system", "content": "Papel inválido deve ser ignorado."},
            ],
            provider_override=provider,
        )
        assert response["mode"] == "provider-test"
        assert response["answer"] == "Consultei os riscos com os dados actuais."
        assert provider.calls == 2
        assert provider.observed_results[0]["call_id"] == "test_call_1"
        assert "items" in provider.observed_results[0]["content"]
        assert db.get(StockRecord, "PRD-101").on_hand == before
        assert execute_tool(db, "execute_sql", {"query": "DELETE FROM products"}) == {"error": "Ferramenta não permitida."}
        assert db.get(StockRecord, "PRD-101").on_hand == before


def test_all_allowlisted_tools_return_serializable_results(client):
    from app.ai.tools import execute_tool
    from app.db.session import SessionLocal
    with SessionLocal() as db:
        cases = [
            ("get_sales_summary", {"period": "current_month", "segment": "all"}),
            ("get_top_selling_products", {"period": "last_90_days", "segment": "all", "limit": 3}),
            ("get_stock_risks", {"limit": 5, "coverage_threshold_days": 14}),
            ("get_restock_plan", {"limit": 5}),
            ("get_monthly_demand_history", {"months": 12}),
            ("get_customer_metrics", {}),
            ("get_customer_metrics", {"customer_id": "CLI-0248"}),
            ("lookup_products", '{"query":"PRD-101"}'),
        ]
        for name, args in cases:
            result = execute_tool(db, name, args)
            assert isinstance(result, dict), (name, result)
            assert "error" not in result, (name, result)


def test_assistant_returns_database_sources_for_multiple_read_only_queries(client):
    from app.ai.contracts import ProviderTurn, ToolCall
    from app.db.session import SessionLocal
    from app.services.assistant import answer_question

    class FakeProvider:
        name = "provider-test"
        def __init__(self): self.calls = 0
        def complete(self, *, system_prompt, history, tools):
            self.calls += 1
            if self.calls == 1:
                return ProviderTurn(text="", tool_calls=[
                    ToolCall(id="sales", name="get_sales_summary", arguments='{"period":"last_30_days","segment":"all"}'),
                    ToolCall(id="stock", name="get_stock_risks", arguments='{"limit":3,"coverage_threshold_days":7}'),
                ])
            return ProviderTurn(text="Cruzei vendas concluídas e riscos de stock usando as consultas permitidas.", tool_calls=[])
        def close(self): pass

    with SessionLocal() as db:
        response = answer_question(db, "Compare vendas e stock.", provider_override=FakeProvider())
    assert response["answer"].startswith("Cruzei")
    assert {source["label"] for source in response["sources"]} == {
        "Compras e vendas concluídas", "Stock e risco de ruptura",
    }
    assert all(source["kind"] == "database" and "url" not in source for source in response["sources"])
    assert response["webSearchUsed"] is False


def test_public_search_is_opt_in_canonical_and_privacy_filtered(client, auth_headers, monkeypatch, request):
    from types import SimpleNamespace
    from app.db.session import SessionLocal
    import app.services.assistant as assistant

    calls = []
    def fake_search(query, **kwargs):
        calls.append((query, kwargs))
        return [{"title": "Práticas de retalho", "url": "https://example.org/retail", "content": "Excerto público geral."}]
    monkeypatch.setattr(assistant, "search_public_web", fake_search)
    settings = SimpleNamespace(assistant_web_search_enabled=True, tavily_api_key="test-only-key",
        tavily_base_url="https://search.example.test", ai_timeout_seconds=2,
        ai_max_tool_rounds=4, ai_max_tool_calls=8)
    monkeypatch.setattr(assistant, "get_settings", lambda: settings)
    customer = client.post("/api/v1/customers", headers=auth_headers, json={
        "name": "Pessoa Confidencial", "email": "person@example.com", "phone": "+244923456789",
    }).json()
    def remove_temporary_customer():
        from app.models.entities import Customer
        with SessionLocal() as cleanup_db:
            temporary = cleanup_db.get(Customer, customer["id"])
            if temporary:
                cleanup_db.delete(temporary)
                cleanup_db.commit()
    request.addfinalizer(remove_temporary_customer)

    with SessionLocal() as db:
        blocked = assistant._public_results(db,
            "Quais boas práticas para previsão de vendas para Pessoa Confidencial?", None, settings)
        assert blocked == [] and calls == []
        results = assistant._public_results(db,
            "Quais boas práticas de gestão de stock em lojas de retalho?", None, settings)
        assert results and len(calls) == 1
        outgoing_query = calls[0][0]
        assert outgoing_query == "retail inventory management best practices"
        assert customer["name"] not in outgoing_query and customer["email"] not in outgoing_query

    class FakeProvider:
        name = "provider-test"
        def complete(self, *, system_prompt, history, tools):
            assert any("publicGeneralReferences" in item.get("content", "") for item in history)
            assert customer["email"] not in str(history)
            return SimpleNamespace(text="Posso resumir boas práticas gerais, sem as confundir com os dados internos.", tool_calls=[])
        def close(self): pass

    calls.clear()
    with SessionLocal() as db:
        response = assistant.answer_question(db, "Quais boas práticas de gestão de stock em lojas de retalho?",
            provider_override=FakeProvider(), allow_web_search=True)
    assert len(calls) == 1
    assert response["webSearchUsed"] is True
    assert response["sources"] == [{"kind": "web", "label": "Práticas de retalho", "url": "https://example.org/retail"}]


def test_assistant_capabilities_are_authenticated_and_disabled_by_default(client, auth_headers):
    import app.api.assistant as assistant_api
    from types import SimpleNamespace

    assert client.get("/api/v1/assistant/capabilities").status_code in {401, 403}
    response = client.get("/api/v1/assistant/capabilities", headers=auth_headers)
    assert response.status_code == 200
    assert response.json() == {"publicWebSearchAvailable": False}

    from unittest.mock import patch
    with patch.object(assistant_api, "get_settings", return_value=SimpleNamespace(
        assistant_web_search_enabled=True, tavily_api_key="test-only-key")):
        enabled = client.get("/api/v1/assistant/capabilities", headers=auth_headers)
    assert enabled.status_code == 200
    assert enabled.json() == {"publicWebSearchAvailable": True}
