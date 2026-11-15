from dataclasses import dataclass
from typing import Any, Protocol
from pydantic import BaseModel

@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: Any

@dataclass(frozen=True)
class ProviderTurn:
    text: str
    tool_calls: list[ToolCall]

@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    arguments_model: type[BaseModel]

    def schema(self) -> dict[str, Any]:
        return self.arguments_model.model_json_schema()

class AssistantProvider(Protocol):
    name: str
    def complete(self, *, system_prompt: str, history: list[dict[str, Any]], tools: list[ToolDefinition]) -> ProviderTurn: ...
    def close(self) -> None: ...

class ProviderConfigurationError(RuntimeError):
    pass

class ProviderError(RuntimeError):
    def __init__(self, provider: str, status_code: int | None = None, detail: str | None = None):
        super().__init__(f"Provider {provider} request failed")
        self.provider = provider
        self.status_code = status_code
        self.detail = detail
