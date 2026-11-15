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
