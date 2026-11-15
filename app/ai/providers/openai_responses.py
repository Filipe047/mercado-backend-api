from __future__ import annotations
import json
from typing import Any
import httpx
from app.ai.contracts import ProviderError, ProviderTurn, ToolCall, ToolDefinition
from app.ai.providers.base import HTTPProviderBase

class OpenAIResponsesProvider(HTTPProviderBase):
    name = "openai"

    def __init__(self, *, api_key: str, model: str, base_url: str = "https://api.openai.com/v1", timeout: float = 30, max_output_tokens: int = 1200, transport: httpx.BaseTransport | None = None):
        super().__init__(api_key=api_key, model=model, base_url=base_url, timeout=timeout, transport=transport)
        self.max_output_tokens = max_output_tokens
        self.context_items: list[dict[str, Any]] | None = None

    def complete(self, *, system_prompt: str, history: list[dict[str, Any]], tools: list[ToolDefinition]) -> ProviderTurn:
        if self.context_items is None:
            input_items: list[dict[str, Any]] = [
                {"role": item["role"], "content": str(item.get("content", ""))}
                for item in history if item.get("role") in {"user", "assistant"} and item.get("content")
            ]
        else:
            results = next((item.get("results", []) for item in reversed(history) if item.get("role") == "tool_results"), [])
            outputs = [{"type": "function_call_output", "call_id": item["call_id"], "output": json.dumps(item["content"], ensure_ascii=False)} for item in results]
            self.context_items.extend(outputs)
            input_items = list(self.context_items)

        definitions = [
            {"type": "function", "name": tool.name, "description": tool.description, "parameters": tool.schema(), "strict": False}
            for tool in tools
        ]
        payload: dict[str, Any] = {
            "model": self.model,
            "instructions": system_prompt,
            "input": input_items,
            "max_output_tokens": self.max_output_tokens,
            "store": False,
        }
        if definitions:
            payload["tools"] = definitions
            payload["tool_choice"] = "auto"
        data = self.post_json(f"{self.base_url}/responses", headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}, payload=payload)
        output_items = data.get("output", [])
        # Retain exact output blocks (including reasoning/tool-call blocks) only in this request's memory.
        self.context_items = input_items + [item for item in output_items if isinstance(item, dict)]
        text_parts: list[str] = []
        calls: list[ToolCall] = []
        for item in output_items:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "function_call":
                calls.append(ToolCall(id=str(item.get("call_id", item.get("id", ""))), name=str(item.get("name", "")), arguments=item.get("arguments", {})))
            elif item.get("type") == "message":
                for block in item.get("content", []):
                    if isinstance(block, dict) and block.get("type") in {"output_text", "text"} and block.get("text"):
                        text_parts.append(str(block["text"]))
        return ProviderTurn(text="\n".join(text_parts).strip(), tool_calls=calls)
