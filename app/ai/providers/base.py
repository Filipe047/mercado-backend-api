from __future__ import annotations
import logging
import re
from typing import Any
import httpx
from app.ai.contracts import ProviderError

logger = logging.getLogger(__name__)
MAX_PROVIDER_ERROR_DETAIL = 240


def _payload_strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value] if len(value) >= 8 else []
    if isinstance(value, dict):
        return [item for nested in value.values() for item in _payload_strings(nested)]
    if isinstance(value, (list, tuple)):
        return [item for nested in value for item in _payload_strings(nested)]
    return []


def _user_message_strings(value: Any) -> list[str]:
    if isinstance(value, dict):
        messages = []
        if value.get("role") == "user":
            messages.extend(_payload_strings(value.get("content")))
        for nested in value.values():
            messages.extend(_user_message_strings(nested))
        return messages
    if isinstance(value, (list, tuple)):
        return [item for nested in value for item in _user_message_strings(nested)]
    return []


def _provider_error_detail(response: httpx.Response, payload: dict[str, Any], api_key: str) -> str | None:
    """Return only a bounded JSON error message, never response headers or request data."""
    try:
        body = response.json()
    except ValueError:
        return None
    if not isinstance(body, dict):
        return None

    error = body.get("error")
    candidate = error.get("message") if isinstance(error, dict) else error
    if not isinstance(candidate, str):
        candidate = body.get("message") or body.get("detail")
    if not isinstance(candidate, str):
        return None

    detail = re.sub(r"[\x00-\x1f\x7f]+", " ", candidate)
    detail = re.sub(r"\s+", " ", detail).strip()
    sensitive_values = _payload_strings(payload)
    if api_key:
        sensitive_values.append(api_key)
    for secret in sorted(set(sensitive_values), key=len, reverse=True):
        detail = detail.replace(secret, "[conteúdo removido]")
    original_detail = detail.casefold()
    for message in _user_message_strings(payload):
        tokens = re.findall(r"[\w@.+-]{3,}", message.casefold())
        if message.casefold() in original_detail or any(token in original_detail for token in tokens):
            return None
    detail = re.sub(r"\s+", " ", detail).strip()
    if not detail:
        return None
    if len(detail) > MAX_PROVIDER_ERROR_DETAIL:
        detail = detail[: MAX_PROVIDER_ERROR_DETAIL - 1].rstrip() + "…"
    return detail

class HTTPProviderBase:
    name = "provider"

    def __init__(self, *, api_key: str, model: str, base_url: str, timeout: float, transport: httpx.BaseTransport | None = None):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.client = httpx.Client(timeout=httpx.Timeout(timeout), transport=transport)

    def post_json(self, url: str, *, headers: dict[str, str], payload: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self.client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise ProviderError(self.name)
            return data
        except httpx.HTTPStatusError as exc:
            logger.warning("LLM provider %s returned HTTP %s", self.name, exc.response.status_code)
            detail = None
            if exc.response.status_code == 503:
                detail = _provider_error_detail(exc.response, payload, self.api_key)
            raise ProviderError(self.name, exc.response.status_code, detail=detail) from exc
        except (httpx.TimeoutException, httpx.RequestError, ValueError) as exc:
            logger.warning("LLM provider %s request failed (%s)", self.name, type(exc).__name__)
            raise ProviderError(self.name) from exc

    def close(self) -> None:
        self.client.close()
