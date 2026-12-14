"""Claude behind the same Provider interface. Off by default.

The tests use stubbed responses, so they need no key. Prices are passed in, so a wrong price shows
up in the numbers and cannot hide in code. A hard spending limit stops the run before a call that
could pass it.

The API allows at most 16 nullable parameters in a schema and the invoice schema has 20. So Claude
is asked for an empty string where a value is not printed, and that is turned back into null here.
"""

import json
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import anthropic

from invoice_audit.extraction.provider import (
    Completion,
    Message,
    ProviderRefused,
    ProviderUnavailable,
)

DEFAULT_MODEL = "claude-haiku-5-5"
# Dollars per million tokens for DEFAULT_MODEL, prompts up to 100K tokens, from the Claude API
# documentation as cached on 2026-11-03. Check the current price list before a paid run.
DEFAULT_PRICE = (Decimal("0.10"), Decimal("0.50"))


_NULLABLE_STRING = [{"type": "string"}, {"type": "null"}]
_EMPTY_FOR_NULL = """

The answer format has no null. Use an empty string "" wherever these instructions say null."""


def _without_null(schema: Any) -> Any:
    if isinstance(schema, dict):
        if schema.get("anyOf") == _NULLABLE_STRING:
            return {"type": "string"}
        return {key: _without_null(value) for key, value in schema.items()}
    return [_without_null(item) for item in schema] if isinstance(schema, list) else schema


def _empty_to_null(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _empty_to_null(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_empty_to_null(item) for item in value]
    return None if value == "" else value


def _restore_null(text: str) -> str:
    try:
        return json.dumps(_empty_to_null(json.loads(text)), ensure_ascii=False)
    except ValueError:
        return text  # the reader reports an answer that is not JSON


def _reason(error: anthropic.APIStatusError) -> str:
    """What the API said. It never contains the key."""
    body = error.body if isinstance(error.body, dict) else {}
    detail = body.get("error")
    return str(detail.get("message", ""))[:300] if isinstance(detail, dict) else ""


class BudgetExceeded(RuntimeError):
    """The next call could take the spend over the limit, so it was not made."""


@dataclass(slots=True)
class Budget:
    limit_usd: Decimal
    input_per_mtok: Decimal = DEFAULT_PRICE[0]
    output_per_mtok: Decimal = DEFAULT_PRICE[1]
    spent_usd: Decimal = Decimal(0)
    calls: int = 0
    log: list[tuple[int, int, Decimal]] = field(default_factory=list)

    def cost(self, input_tokens: int, output_tokens: int) -> Decimal:
        return (
            self.input_per_mtok * input_tokens + self.output_per_mtok * output_tokens
        ) / Decimal(1_000_000)

    def worst_case(self, prompt_chars: int, max_output: int) -> Decimal:
        # Three characters per token is pessimistic for English and digits.
        return self.cost(prompt_chars // 3 + 1, max_output)

    def check(self, prompt_chars: int, max_output: int) -> None:
        if self.spent_usd + self.worst_case(prompt_chars, max_output) > self.limit_usd:
            raise BudgetExceeded(
                f"stopped at {self.spent_usd:.4f} USD of {self.limit_usd} USD, {self.calls} calls"
            )

    def record(self, input_tokens: int, output_tokens: int) -> None:
        cost = self.cost(input_tokens, output_tokens)
        self.spent_usd += cost
        self.calls += 1
        self.log.append((input_tokens, output_tokens, cost))


class AnthropicProvider:
    def __init__(
        self,
        budget: Budget,
        model: str = DEFAULT_MODEL,
        *,
        client: anthropic.Anthropic | None = None,
        max_tokens: int = 3000,
    ) -> None:
        # The client reads ANTHROPIC_API_KEY itself; the key never passes through this code.
        self._client = client or anthropic.Anthropic(max_retries=2, timeout=120.0)
        self._model = model
        self._budget = budget
        self._max_tokens = max_tokens

    @property
    def name(self) -> str:
        return f"anthropic/{self._model}"

    def complete(self, system: str, messages: list[Message], schema: dict[str, Any]) -> Completion:
        wanted = _without_null(schema)
        if wanted != schema:
            system += _EMPTY_FOR_NULL
        chars = len(system) + sum(len(message.text) for message in messages)
        self._budget.check(chars, self._max_tokens)
        request: dict[str, Any] = {
            "model": self._model,
            "max_tokens": self._max_tokens,
            "system": system,
            "messages": [{"role": m.role, "content": m.text} for m in messages],
            "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": wanted}},
        }
        started = time.monotonic()
        try:
            response = self._client.messages.create(**request)
        except (
            anthropic.APIConnectionError,
            anthropic.RateLimitError,
            anthropic.InternalServerError,
        ) as error:
            raise ProviderUnavailable(f"anthropic: {type(error).__name__}") from error
        except anthropic.APIStatusError as error:
            raise ProviderRefused(
                f"anthropic answered {error.status_code}: {_reason(error)}"
            ) from error
        self._budget.record(response.usage.input_tokens, response.usage.output_tokens)
        if response.stop_reason in {"refusal", "max_tokens"}:
            raise ProviderRefused(f"anthropic stopped with {response.stop_reason}")
        text = "".join(block.text for block in response.content if block.type == "text")
        if wanted != schema:
            text = _restore_null(text)
        return Completion(
            text,
            response.usage.input_tokens,
            response.usage.output_tokens,
            time.monotonic() - started,
        )
