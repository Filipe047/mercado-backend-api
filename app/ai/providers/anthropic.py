from __future__ import annotations
import json
from typing import Any
import httpx
from app.ai.contracts import ProviderTurn, ToolCall, ToolDefinition
from app.ai.providers.base import HTTPProviderBase

class AnthropicProvider(HTTPProviderBase):
    name = "anthropic"

    def __init__(self, *, api_key: str, model: str, base_url: str = "https://api.anthropic.com", timeout: float = 30, max_tokens: int = 1200, api_version: str = "2026-10-21", transport: httpx.BaseTransport | None = None):
        super().__init__(api_key=api_key, model=model, base_url=base_url, timeout=timeout, transport=transport)
        self.max_tokens = max_tokens
        self.api_version = api_version

    def _messages(self, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for item in history:
            role = item.get("role")
            if role == "user":
                result.append({"role": "user", "content": str(item.get("content", ""))})
            elif role == "assistant":
                blocks: list[dict[str, Any]] = []
                if item.get("content"):
                    blocks.append({"type": "text", "text": str(item["content"])})
                for call in item.get("tool_calls", []):
                    blocks.append({"type": "tool_use", "id": call["id"], "name": call["name"], "input": call.get("arguments", {})})
                if blocks:
                    result.append({"role": "assistant", "content": blocks})
            elif role == "tool_results":
                blocks = []
                for entry in item.get("results", []):
                    content = json.dumps(entry.get("content", {}), ensure_ascii=False)
                    result_block: dict[str, Any] = {"type": "tool_result", "tool_use_id": entry["call_id"], "content": content}
                    if entry.get("is_error"):
                        result_block["is_error"] = True
                    blocks.append(result_block)
                if blocks:
                    result.append({"role": "user", "content": blocks})
        return result

    def complete(self, *, system_prompt: str, history: list[dict[str, Any]], tools: list[ToolDefinition]) -> ProviderTurn:
        definitions = [{"name": tool.name, "description": tool.description, "input_schema": tool.schema()} for tool in tools]
        payload = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system_prompt,
            "messages": self._messages(history),
        }
        if definitions:
            payload["tools"] = definitions
            payload["tool_choice"] = {"type": "auto", "disable_parallel_tool_use": True}
        data = self.post_json(f"{self.base_url}/v1/messages", headers={"x-api-key": self.api_key, "anthropic-version": self.api_version, "Content-Type": "application/json"}, payload=payload)
        text_parts: list[str] = []
        calls: list[ToolCall] = []
        for block in data.get("content", []):
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and block.get("text"):
                text_parts.append(str(block["text"]))
            elif block.get("type") == "tool_use":
                calls.append(ToolCall(id=str(block.get("id", "")), name=str(block.get("name", "")), arguments=block.get("input", {})))
        return ProviderTurn(text="\n".join(text_parts).strip(), tool_calls=calls)
