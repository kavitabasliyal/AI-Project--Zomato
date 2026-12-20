"""OpenAI-compatible chat client targeting Groq by default."""

from __future__ import annotations

import json
from typing import Any, Optional

import httpx

from app.config import Settings, get_settings


class LLMError(Exception):
    """Raised when the chat completion fails after retries."""


# gpt-oss spends completion tokens on hidden reasoning before it writes JSON.
# Groq's default budget is 1024, which is often used up before any content,
# so the API returns 200 with an empty message and the ranker falls back.
_COMPLETION_TOKEN_BUDGET = 4096


def _limits_reasoning(model: str) -> bool:
    return "gpt-oss" in model.casefold()


class LLMClient:
    """Call Groq (or another OpenAI-compatible host) for chat completions."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        self.settings = settings if settings is not None else get_settings()
        self._http = http_client
        self._owns_http = http_client is None

    def complete(self, messages: list[dict[str, str]]) -> str:
        """Return the assistant message content as a JSON object string.

        Retries once on timeout, HTTP error, or invalid JSON.
        """
        last_error: Exception | None = None
        for _ in range(2):
            try:
                return self._complete_once(messages)
            except (
                httpx.TimeoutException,
                httpx.HTTPError,
                json.JSONDecodeError,
                LLMError,
                KeyError,
                TypeError,
                ValueError,
            ) as exc:
                last_error = exc
        raise LLMError(
            f"LLM completion failed after retry: {last_error}"
        ) from last_error

    def _complete_once(self, messages: list[dict[str, str]]) -> str:
        base = self.settings.llm_base_url.rstrip("/")
        if not base:
            raise LLMError("LLM_BASE_URL is not set")
        if not self.settings.llm_model:
            raise LLMError("LLM_MODEL is not set")

        url = f"{base}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.llm_api_key}",
            "Content-Type": "application/json",
        }
        body: dict[str, Any] = {
            "model": self.settings.llm_model,
            "messages": messages,
            "temperature": self.settings.llm_temperature,
            "max_completion_tokens": _COMPLETION_TOKEN_BUDGET,
            "response_format": {"type": "json_object"},
        }
        if _limits_reasoning(self.settings.llm_model):
            body["reasoning_effort"] = "low"

        client = self._http or httpx.Client(
            timeout=self.settings.llm_timeout_seconds
        )
        try:
            response = client.post(url, headers=headers, json=body)
            response.raise_for_status()
            data = response.json()
            choice = data["choices"][0]
            content = choice["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                finish = choice.get("finish_reason")
                raise LLMError(
                    f"LLM returned empty content (finish_reason={finish})"
                )
            # Validate JSON before returning so invalid payloads trigger retry.
            json.loads(content)
            return content
        finally:
            if self._owns_http and self._http is None:
                client.close()

    def close(self) -> None:
        """Close an owned HTTP client if one was created and retained."""
        if self._owns_http and self._http is not None:
            self._http.close()
            self._http = None
