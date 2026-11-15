from __future__ import annotations
from typing import Any
import httpx
from app.ai.contracts import AssistantProvider, ProviderConfigurationError
from app.ai.providers.anthropic import AnthropicProvider
from app.ai.providers.openai_compatible import OpenAICompatibleProvider
from app.ai.providers.openai_responses import OpenAIResponsesProvider

DEFAULT_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "deepseek": "https://api.deepseek.com",
    "anthropic": "https://api.anthropic.com",
    "openai-compatible": "http://localhost:8001/v1",
}


def create_provider(settings: Any, *, transport: httpx.BaseTransport | None = None) -> AssistantProvider | None:
    name = settings.ai_provider.strip().lower()
    if name in {"rules", "disabled", "off"}:
        return None
    supported = {"openai", "deepseek", "anthropic", "openai-compatible"}
    if name not in supported:
        raise ProviderConfigurationError("AI_PROVIDER deve ser rules, openai, deepseek, anthropic ou openai-compatible.")
    api_key = (settings.ai_api_key or "").strip()
    model = settings.ai_model.strip()
    if not api_key or not model:
        raise ProviderConfigurationError("Configure AI_API_KEY e AI_MODEL para o provider seleccionado.")
    base_url = (settings.ai_base_url or DEFAULT_BASE_URLS[name]).strip().rstrip("/")
    timeout = float(settings.ai_timeout_seconds)
    if name == "openai":
        return OpenAIResponsesProvider(api_key=api_key, model=model, base_url=base_url, timeout=timeout, max_output_tokens=settings.ai_max_tokens, transport=transport)
    if name == "deepseek":
        return OpenAICompatibleProvider(name=name, api_key=api_key, model=model, base_url=base_url, timeout=timeout, max_tokens=settings.ai_max_tokens, token_parameter="max_tokens", transport=transport)
    if name == "openai-compatible":
        return OpenAICompatibleProvider(name=name, api_key=api_key, model=model, base_url=base_url, timeout=timeout, max_tokens=settings.ai_max_tokens, token_parameter="max_tokens", transport=transport)
    return AnthropicProvider(api_key=api_key, model=model, base_url=base_url, timeout=timeout, max_tokens=settings.ai_max_tokens, api_version=settings.anthropic_version, transport=transport)
