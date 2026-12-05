from __future__ import annotations

import time
from collections.abc import Mapping
from typing import Protocol

from pydantic import BaseModel, ValidationError

from ..config import Settings


class AgentResponseError(ValueError):
    pass


def _is_rate_limit(exc: Exception) -> bool:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    text = str(exc)
    return code == 429 or "RESOURCE_EXHAUSTED" in text or "429" in text[:20]


def _is_model_unavailable(exc: Exception) -> bool:
    """The model name is wrong or not offered to this API key (e.g. not on the free tier)."""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    text = str(exc)
    return code in (403, 404) or "NOT_FOUND" in text or "is not found" in text


class _Models(Protocol):
    def generate_content(
        self,
        *,
        model: str,
        contents: str,
        config: Mapping[str, object],
    ) -> object: ...


class GeminiClient(Protocol):
    models: _Models


class GeminiAgent:
    # Subclasses set this to pick their model from config ("auditor", "analyst", ...).
    agent_key: str | None = None

    def __init__(
        self,
        settings: Settings,
        *,
        client: GeminiClient | None = None,
    ) -> None:
        if client is None:
            if not settings.gemini_api_key:
                raise ValueError("GEMINI_API_KEY must be configured")
            from google import genai

            client = genai.Client(api_key=settings.gemini_api_key)

        self._client = client
        # Each agent can have its own model (see DEFAULT_AGENT_MODELS in config.py).
        self._model = settings.model_for(self.agent_key)
        self._fallback_model = settings.gemini_fallback_model
        self._max_retries = 3
        self._retry_seconds = 5.0  # free tier: 5s, 10s, 20s back-off
        self.calls: list[dict[str, object]] = []  # token/latency log for the audit trail

    def _call(self, prompt: str, config: Mapping[str, object]) -> object:
        """Call Gemini, waiting and retrying when the free-tier rate limit is hit.

        If the agent's model is used up or unavailable, it tries the fallback model.
        """
        models = [self._model]
        if self._fallback_model and self._fallback_model != self._model:
            models.append(self._fallback_model)
        last_error: Exception | None = None
        for model in models:
            for attempt in range(self._max_retries + 1):
                try:
                    return self._client.models.generate_content(
                        model=model, contents=prompt, config=config
                    )
                except Exception as exc:  # the SDK raises ClientError(429) on rate limits
                    if _is_model_unavailable(exc) and model != models[-1]:
                        last_error = exc
                        break  # try the fallback model straight away
                    if not _is_rate_limit(exc):
                        raise
                    last_error = exc
                    if attempt < self._max_retries:
                        time.sleep(self._retry_seconds * (2**attempt))
        raise AgentResponseError(
            "Gemini rate limit reached on every configured model. Wait a minute "
            "and try again, or change the GEMINI_MODEL_* settings in .env."
        ) from last_error

    def _log_call(self, started: float, response: object) -> None:
        usage = getattr(response, "usage_metadata", None)
        self.calls.append(
            {
                "agent": type(self).__name__,
                "model": self._model,
                "seconds": round(time.perf_counter() - started, 2),
                "input_tokens": getattr(usage, "prompt_token_count", None),
                "output_tokens": getattr(usage, "candidates_token_count", None),
            }
        )

    def _generate(
        self,
        prompt: str,
        response_schema: type[BaseModel],
    ) -> BaseModel:
        """Structured output: Gemini must answer with JSON matching the schema."""
        started = time.perf_counter()
        response = self._call(
            prompt,
            {
                "response_mime_type": "application/json",
                # Plain JSON Schema. Passing the Pydantic class as `response_schema`
                # makes the API reject every request with 400 "Unknown name
                # additionalProperties", because our models use extra="forbid".
                "response_json_schema": response_schema.model_json_schema(),
            },
        )
        self._log_call(started, response)
        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, response_schema):
            return parsed
        if isinstance(parsed, Mapping):
            return response_schema.model_validate(parsed)

        text = getattr(response, "text", None)
        if not isinstance(text, str) or not text.strip():
            raise AgentResponseError("Gemini returned no structured response")
        try:
            return response_schema.model_validate_json(text)
        except ValidationError as exc:
            raise AgentResponseError(
                "Gemini returned a response that does not match the requested schema"
            ) from exc

    def _generate_text(self, prompt: str, *, google_search: bool = False) -> str:
        """Free-text answer, optionally grounded with Google Search."""
        config: dict[str, object] = {}
        if google_search:
            config["tools"] = [{"google_search": {}}]
        started = time.perf_counter()
        response = self._call(prompt, config)
        self._log_call(started, response)
        text = getattr(response, "text", None)
        return text.strip() if isinstance(text, str) else ""
