import json
import httpx
from app.ai.contracts import ProviderError, ToolCall
from app.ai.providers.anthropic import AnthropicProvider
from app.ai.providers.openai_compatible import OpenAICompatibleProvider
from app.ai.providers.openai_responses import OpenAIResponsesProvider
from app.ai.tools import TOOL_SPECS


def test_openai_responses_function_call_round_trip_is_non_stored_and_sends_tool_result():
    seen = []
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        seen.append((str(request.url), payload))
        if len(seen) == 1:
            return httpx.Response(200, json={"id": "resp_1", "output": [{"type": "function_call", "call_id": "call_1", "name": "get_stock_risks", "arguments": '{"limit":2}'}]})
        return httpx.Response(200, json={"id": "resp_2", "output": [{"type": "message", "content": [{"type": "output_text", "text": "Há dois itens a rever."}]}]})
    provider = OpenAIResponsesProvider(api_key="test-key", model="test-model", max_output_tokens=400, transport=httpx.MockTransport(handler))
    try:
        history = [{"role": "user", "content": "Quais itens devo rever?"}]
        first = provider.complete(system_prompt="sistema", history=history, tools=list(TOOL_SPECS))
        assert first.tool_calls == [ToolCall(id="call_1", name="get_stock_risks", arguments='{"limit":2}')]
        history.extend([
            {"role": "assistant", "content": "", "tool_calls": [{"id": "call_1", "name": "get_stock_risks", "arguments": {"limit": 2}}]},
            {"role": "tool_results", "results": [{"call_id": "call_1", "content": {"items": []}}]},
        ])
        second = provider.complete(system_prompt="sistema", history=history, tools=list(TOOL_SPECS))
        assert second.text == "Há dois itens a rever."
        assert seen[0][0].endswith("/v1/responses")
        assert seen[0][1]["input"][0]["content"] == "Quais itens devo rever?"
        assert seen[0][1]["max_output_tokens"] == 400
        assert seen[0][1]["store"] is False
        assert seen[1][1]["store"] is False
        assert seen[1][1]["input"][0]["role"] == "user"
        assert seen[1][1]["input"][1]["type"] == "function_call"
        assert seen[1][1]["input"][2]["type"] == "function_call_output"
        assert seen[1][1]["input"][2]["call_id"] == "call_1"
    finally:
        provider.close()


def test_deepseek_openai_compatible_tool_cycle_serializes_tool_result():
    seen = []
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        seen.append(payload)
        if len(seen) == 1:
            return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [{"id": "ds_1", "type": "function", "function": {"name": "get_sales_summary", "arguments": '{"period":"current_month"}'}}]}}]})
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "Vendas consultadas.", "tool_calls": []}}]})
    provider = OpenAICompatibleProvider(name="deepseek", api_key="test-key", model="deepseek-test", base_url="https://api.deepseek.com", transport=httpx.MockTransport(handler))
    try:
        history = [{"role": "user", "content": "Resumo de vendas"}]
        first = provider.complete(system_prompt="sistema", history=history, tools=list(TOOL_SPECS))
        assert first.tool_calls[0].name == "get_sales_summary"
        history.extend([
            {"role": "assistant", "content": None, "tool_calls": [{"id": "ds_1", "name": "get_sales_summary", "arguments": {"period": "current_month"}}]},
            {"role": "tool_results", "results": [{"call_id": "ds_1", "content": {"purchases": 3}}]},
        ])
        second = provider.complete(system_prompt="sistema", history=history, tools=list(TOOL_SPECS))
        assert second.text == "Vendas consultadas."
        assert seen[1]["messages"][-1]["role"] == "tool"
        assert seen[1]["messages"][-1]["tool_call_id"] == "ds_1"
        assert json.loads(seen[1]["messages"][-1]["content"]) == {"purchases": 3}
    finally:
        provider.close()


def test_anthropic_tool_use_maps_to_tool_result_messages():
    seen = []
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request, json.loads(request.content)))
        if len(seen) == 1:
            return httpx.Response(200, json={"content": [{"type": "tool_use", "id": "ant_1", "name": "lookup_products", "input": {"query": "arroz"}}], "stop_reason": "tool_use"})
        return httpx.Response(200, json={"content": [{"type": "text", "text": "Encontrei o produto."}], "stop_reason": "end_turn"})
    provider = AnthropicProvider(api_key="test-key", model="claude-test", transport=httpx.MockTransport(handler))
    try:
        history = [{"role": "user", "content": "Procura arroz"}]
        first = provider.complete(system_prompt="sistema", history=history, tools=list(TOOL_SPECS))
        assert first.tool_calls[0].id == "ant_1"
        assert seen[0][0].headers["x-api-key"] == "test-key"
        history.extend([
            {"role": "assistant", "content": "", "tool_calls": [{"id": "ant_1", "name": "lookup_products", "arguments": {"query": "arroz"}}]},
            {"role": "tool_results", "results": [{"call_id": "ant_1", "content": {"products": []}}]},
        ])
        second = provider.complete(system_prompt="sistema", history=history, tools=list(TOOL_SPECS))
        assert second.text == "Encontrei o produto."
        assert seen[1][1]["messages"][-1]["content"][0]["type"] == "tool_result"
        assert seen[1][1]["messages"][-1]["content"][0]["tool_use_id"] == "ant_1"
    finally:
        provider.close()


def test_providers_support_text_generation_without_tools():
    requests = []

    def openai_handler(request):
        payload = json.loads(request.content)
        requests.append(("openai", payload))
        return httpx.Response(200, json={"output": [{"type": "message", "content": [{"type": "output_text", "text": "{}"}]}]})

    def compatible_handler(request):
        payload = json.loads(request.content)
        requests.append(("compatible", payload))
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "{}"}}]})

    def anthropic_handler(request):
        payload = json.loads(request.content)
        requests.append(("anthropic", payload))
        return httpx.Response(200, json={"content": [{"type": "text", "text": "{}"}]})

    providers = [
        OpenAIResponsesProvider(api_key="test", model="test", transport=httpx.MockTransport(openai_handler)),
        OpenAICompatibleProvider(name="deepseek", api_key="test", model="test", base_url="https://example.invalid/v1", transport=httpx.MockTransport(compatible_handler)),
        AnthropicProvider(api_key="test", model="test", transport=httpx.MockTransport(anthropic_handler)),
    ]
    try:
        for provider in providers:
            result = provider.complete(system_prompt="return JSON", history=[{"role": "user", "content": "data"}], tools=[])
            assert result.text == "{}"
            assert result.tool_calls == []
    finally:
        for provider in providers:
            provider.close()

    for name, payload in requests:
        assert "tools" not in payload, name
        assert "tool_choice" not in payload, name


def test_openai_compatible_503_preserves_status_and_sanitizes_json_detail():
    api_key = "unit-test-provider-secret"
    customer_message = "customer note 8675309 must stay private"
    requested_urls = []

    def unavailable(request):
        requested_urls.append(str(request.url))
        return httpx.Response(503, json={
            "error": {"message": f"upstream overloaded; key={api_key}; echo={customer_message}"}
        }, headers={"x-private-header": api_key})

    provider = OpenAICompatibleProvider(
        name="coarena", api_key=api_key, model="deepseek-v4-1-flash-1017",
        base_url="https://coarena.ai/api/v1", transport=httpx.MockTransport(unavailable),
    )
    try:
        try:
            provider.complete(
                system_prompt="internal test prompt",
                history=[{"role": "user", "content": customer_message}],
                tools=[],
            )
            raise AssertionError("Expected provider failure")
        except ProviderError as exc:
            assert exc.status_code == 503
            assert exc.detail is not None
            assert "upstream overloaded" in exc.detail
            assert api_key not in exc.detail
            assert customer_message not in exc.detail
            assert "raw request body" not in exc.detail
            assert len(exc.detail) <= 240
        assert requested_urls == ["https://coarena.ai/api/v1/chat/completions"]
    finally:
        provider.close()


def test_openai_compatible_503_omits_detail_that_echoes_a_message_excerpt():
    customer_message = "customer note 8675309 must stay private"

    def unavailable(_request):
        return httpx.Response(503, json={"error": {"message": "upstream failed near 8675309 must stay private"}})

    provider = OpenAICompatibleProvider(
        name="coarena", api_key="unit-test-key", model="test-model",
        base_url="https://coarena.ai/api/v1", transport=httpx.MockTransport(unavailable),
    )
    try:
        try:
            provider.complete(
                system_prompt="system",
                history=[{"role": "user", "content": customer_message}],
                tools=[],
            )
            raise AssertionError("Expected provider failure")
        except ProviderError as exc:
            assert exc.status_code == 503
            assert exc.detail is None
    finally:
        provider.close()
