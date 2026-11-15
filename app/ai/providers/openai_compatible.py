from __future__ import annotations
import json
from typing import Any
import httpx
from app.ai.contracts import ProviderTurn, ToolCall, ToolDefinition
from app.ai.providers.base import HTTPProviderBase

class OpenAICompatibleProvider(HTTPProviderBase):
    def __init__(self, *, name: str, api_key: str, model: str, base_url: str, timeout: float = 30, max_tokens: int = 1200, token_parameter: str = "max_tokens", transport: httpx.BaseTransport | None = None):
        super().__init__(api_key=api_key, model=model, base_url=base_url, timeout=timeout, transport=transport)
        self.name = name
        self.max_tokens = max_tokens
        self.token_parameter = token_parameter

    def complete(self, *, system_prompt: str, history: list[dict[str, Any]], tools: list[ToolDefinition]) -> ProviderTurn:
        messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for item in history:
            role = item.get("role")
            if role == "user":
                messages.append({"role": "user", "content": str(item.get("content", ""))})
            elif role == "assistant":
                message: dict[str, Any] = {"role": "assistant", "content": item.get("content") or None}
                calls = item.get("tool_calls", [])
                if calls:
                    message["tool_calls"] = [{"id": call["id"], "type": "function", "function": {"name": call["name"], "arguments": json.dumps(call.get("arguments", {}), ensure_ascii=False)}} for call in calls]
                messages.append(message)
            elif role == "tool_results":
                for result in item.get("results", []):
                    messages.append({"role": "tool", "tool_call_id": result["call_id"], "content": json.dumps(result.get("content", {}), ensure_ascii=False)})

        definitions = [{"type": "function", "function": {"name": tool.name, "description": tool.description, "parameters": tool.schema()}} for tool in tools]
        payload: dict[str, Any] = {"model": self.model, "messages": messages, self.token_parameter: self.max_tokens}
        if definitions:
            payload["tools"] = definitions
            payload["tool_choice"] = "auto"
        data = self.post_json(f"{self.base_url}/chat/completions", headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}, payload=payload)
        choices = data.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            return ProviderTurn(text="", tool_calls=[])
        message = choices[0].get("message") or {}
        content = message.get("content")
        text = content if isinstance(content, str) else ""
        calls = []
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            calls.append(ToolCall(id=str(call.get("id", "")), name=str(function.get("name", "")), arguments=function.get("arguments", {})))
        return ProviderTurn(text=text.strip(), tool_calls=calls)
