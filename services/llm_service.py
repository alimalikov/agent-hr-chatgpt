"""
LLM client abstraction — provider-agnostic.

Currently wired to OpenRouter / MiniMax-M2.
Swap the base_url, model, and headers to point at Azure OpenAI or direct OpenAI
without changing the rest of the app.
"""

from __future__ import annotations

import json
import time
import uuid
import logging
from typing import Any, Dict, List, Optional

import requests

from config.settings import (
    OPENROUTER_API_KEY,
    OPENROUTER_BASE_URL,
    OPENROUTER_MODEL,
    DEBUG,
    validate_api_key,
)
from services.flow_logger import log_flow

logger = logging.getLogger(__name__)


class LLMClient:
    """Thin wrapper around the chat-completions endpoint."""

    def __init__(
        self,
        api_key: str = OPENROUTER_API_KEY,
        base_url: str = OPENROUTER_BASE_URL,
        model: str = OPENROUTER_MODEL,
    ):
        self.api_key = api_key
        self.base_url = base_url
        self.model = model

    # ── Core request ─────────────────────────────────────────────────────
    def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ) -> Dict[str, Any]:
        """Send a chat-completion request. Returns parsed JSON or raw text."""
        correlation_id = str(uuid.uuid4())
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        t0 = time.time()
        log_flow(step="Step 3", box="03-LLM", element="LLMClient.chat()",
                action="LLM_REQUEST", path="local_fallback",
                details=f"POST {self.base_url} model={self.model}, messages={len(messages)}",
                data_snapshot={"model": self.model, "temperature": temperature,
                               "max_tokens": max_tokens, "correlation_id": correlation_id},
                arrow_to="03-LLM → OpenRouter/MiniMax M2")
        try:
            resp = requests.post(
                self.base_url, headers=headers, json=payload, timeout=120
            )
            resp.raise_for_status()
        except requests.RequestException as exc:
            logger.error("LLM request failed: %s", exc)
            log_flow(step="Step 3", box="03-LLM", element="LLMClient.chat()",
                    action="LLM_ERROR", path="local_fallback",
                    details=f"LLM request failed: {exc}",
                    data_snapshot={"correlation_id": correlation_id})
            return {
                "_error": str(exc),
                "_correlation_id": correlation_id,
                "_latency_ms": int((time.time() - t0) * 1000),
            }

        latency_ms = int((time.time() - t0) * 1000)
        raw_body = resp.json()
        content = (
            raw_body.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
        )

        # Try to parse content as JSON
        parsed: Optional[Dict] = None
        try:
            # Sometimes models wrap JSON in ```json ... ``` — strip that
            cleaned = content.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[-1]
                if cleaned.endswith("```"):
                    cleaned = cleaned[: cleaned.rfind("```")]
                cleaned = cleaned.strip()
            parsed = json.loads(cleaned)
        except (json.JSONDecodeError, Exception):
            parsed = None

        result: Dict[str, Any] = {
            "_raw_content": content,
            "_parsed": parsed,
            "_correlation_id": correlation_id,
            "_model": self.model,
            "_latency_ms": latency_ms,
        }

        if DEBUG:
            result["_debug_response"] = raw_body

        logger.info(
            "LLM call  model=%s  latency=%dms  parsed=%s  cid=%s",
            self.model,
            latency_ms,
            parsed is not None,
            correlation_id,
        )
        log_flow(step="Step 3", box="03-LLM", element="LLMClient.chat()",
                action="LLM_RESPONSE", path="local_fallback",
                details=f"LLM responded: latency={latency_ms}ms, parsed={parsed is not None}, model={self.model}",
                data_snapshot={"correlation_id": correlation_id, "latency_ms": latency_ms,
                               "parsed_ok": parsed is not None,
                               "content_length": len(content) if content else 0},
                arrow_to="Fallback → recommendation_service.py")
        return result


# ── Module-level singleton (lazy) ────────────────────────────────────────────
_client: Optional[LLMClient] = None


def get_llm_client() -> LLMClient:
    global _client
    if _client is None:
        _client = LLMClient()
    return _client
