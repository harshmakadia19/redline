from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from pydantic import BaseModel, ValidationError

from ..config import Settings


class AgentResponseError(ValueError):
    pass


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
    def __init__(
        self,
        settings: Settings,
        *,
        client: GeminiClient | None = None,
    ) -> None:
        if not settings.gemini_model:
            raise ValueError("GEMINI_MODEL must be configured")

        if client is None:
            if not settings.gemini_api_key:
                raise ValueError("GEMINI_API_KEY must be configured")
            from google import genai

            client = genai.Client(api_key=settings.gemini_api_key)

        self._client = client
        self._model = settings.gemini_model

    def _generate(
        self,
        prompt: str,
        response_schema: type[BaseModel],
    ) -> BaseModel:
        response = self._client.models.generate_content(
            model=self._model,
            contents=prompt,
            config={
                "response_mime_type": "application/json",
                "response_schema": response_schema,
            },
        )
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
