from __future__ import annotations

import json
import logging
import re
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

# These fixed strings—not the user's question or application data—are the only
# queries permitted to leave the application.
_PUBLIC_TOPICS: tuple[tuple[tuple[str, ...], tuple[str, ...], str], ...] = (
    (("desperdício alimentar", "desperdicio alimentar", "perda de alimentos", "food waste"),
     ("boas práticas", "boas praticas", "como reduzir", "estratégias", "estrategias", "best practices"),
     "retail food waste reduction best practices"),
    (("previsão de procura", "previsao de procura", "previsão de demanda", "previsao de demanda", "previsão de vendas", "previsao de vendas"),
     ("métodos", "metodos", "boas práticas", "boas praticas", "metodologia", "best practices"),
     "retail demand forecasting methods best practices"),
    (("gestão de stock", "gestao de stock", "gestão de estoque", "gestao de estoque", "inventário", "inventario"),
     ("boas práticas", "boas praticas", "como melhorar", "estratégias", "estrategias", "métodos", "metodos", "best practices"),
     "retail inventory management best practices"),
    (("sazonalidade", "planeamento sazonal", "planejamento sazonal", "seasonal demand"),
     ("boas práticas", "boas praticas", "planeamento", "planejamento", "best practices"),
     "retail seasonal demand planning best practices"),
    (("fidelização", "fidelizacao", "lealdade de clientes", "customer loyalty"),
     ("boas práticas", "boas praticas", "estratégias", "estrategias", "best practices"),
     "retail customer loyalty best practices"),
)


def canonical_public_query(question: str, known_terms: list[str] | None = None) -> str | None:
    """Return a fixed general-knowledge query only for eligible opt-in questions.

    User text, database rows, conversation history, and tool results are never
    forwarded. Questions mentioning known entity names or likely personal data
    are excluded even though the outgoing query is canonicalized.
    """
    text = " ".join(question.casefold().split())
    if not text or len(text) > 1000:
        return None
    if any(marker in text for marker in ("@", "customer_id", "customerid", "cliente id", "telefone", "cartão", "cartao")):
        return None
    if any(char.isdigit() for char in text):
        return None
    compact = " ".join(re.sub(r"[^\w\s]", " ", text).split())
    for term in known_terms or []:
        normalized = " ".join(re.sub(r"[^\w\s]", " ", term.casefold()).split())
        if len(normalized) >= 3 and normalized in compact:
            return None
    for topics, general_intents, canonical_query in _PUBLIC_TOPICS:
        if any(topic in text for topic in topics) and any(intent in text for intent in general_intents):
            return canonical_query
    return None


def search_public_web(question: str, *, api_key: str, base_url: str, timeout_seconds: int = 8) -> list[dict[str, Any]]:
    """Search Tavily with bounded, general-only settings; fail closed on errors."""
    payload = {
        "query": question,
        "topic": "general",
        "search_depth": "basic",
        "max_results": 3,
        "include_answer": False,
        "include_raw_content": False,
        "safe_search": True,
    }
    request = Request(
        base_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=max(1, min(timeout_seconds, 15))) as response:
            data = json.loads(response.read(512_000).decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, ValueError, OSError) as exc:
        logger.info("Pesquisa pública indisponível (%s)", type(exc).__name__)
        return []
    results = data.get("results", []) if isinstance(data, dict) else []
    safe_results: list[dict[str, Any]] = []
    if not isinstance(results, list):
        return safe_results
    for row in results[:3]:
        if not isinstance(row, dict):
            continue
        title = str(row.get("title") or "").strip()[:180]
        url = str(row.get("url") or "").strip()[:1000]
        content = " ".join(str(row.get("content") or "").split())[:700]
        if not title or not url.startswith(("https://", "http://")) or not content:
            continue
        safe_results.append({"title": title, "url": url, "content": content})
    return safe_results
