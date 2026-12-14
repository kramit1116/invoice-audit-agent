"""Local open-weight model behind a llama.cpp server."""

import time
from typing import Any

import httpx

from invoice_audit.extraction.provider import (
    Completion,
    Message,
    ProviderRefused,
    ProviderUnavailable,
)


class LlamaProvider:
    """Uses the OpenAI-style endpoint. The server turns the schema into a sampling grammar."""

    def __init__(
        self, base_url: str, model: str, *, timeout: float = 180.0, max_tokens: int = 3000
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url, timeout=httpx.Timeout(timeout, connect=5.0), trust_env=False
        )
        self._model = model
        self._max_tokens = max_tokens

    @property
    def name(self) -> str:
        return f"llama.cpp/{self._model}"

    def complete(self, system: str, messages: list[Message], schema: dict[str, Any]) -> Completion:
        body = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                *({"role": message.role, "content": message.text} for message in messages),
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "invoice", "strict": True, "schema": schema},
            },
            "temperature": 0,
            "seed": 1,
            "max_tokens": self._max_tokens,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        started = time.monotonic()
        try:
            response = self._client.post("/v1/chat/completions", json=body)
        except httpx.TransportError as error:
            raise ProviderUnavailable(f"local model: {type(error).__name__}") from error
        if response.status_code >= 500 or response.status_code == 429:
            raise ProviderUnavailable(f"local model answered {response.status_code}")
        if response.status_code >= 400:
            raise ProviderRefused(f"local model answered {response.status_code}")
        data = response.json()
        choice = data["choices"][0]
        if choice["finish_reason"] == "length":
            raise ProviderRefused("the answer was cut off")
        return Completion(
            text=choice["message"]["content"],
            input_tokens=data["usage"]["prompt_tokens"],
            output_tokens=data["usage"]["completion_tokens"],
            seconds=time.monotonic() - started,
        )
