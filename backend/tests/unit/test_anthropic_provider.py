"""Stubbed responses only: nothing here calls the real API."""

import json
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest

from invoice_audit.extraction.anthropic_provider import AnthropicProvider, Budget, BudgetExceeded
from invoice_audit.extraction.model_reader import SCHEMA
from invoice_audit.extraction.provider import Message, ProviderRefused


class StubClient:
    def __init__(self, text: str = "{}", stop: str = "end_turn") -> None:
        self.calls: list[dict[str, Any]] = []
        self.messages = SimpleNamespace(create=self._create)
        self._reply = SimpleNamespace(
            content=[SimpleNamespace(type="text", text=text)],
            stop_reason=stop,
            usage=SimpleNamespace(input_tokens=1000, output_tokens=200),
        )

    def _create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self._reply


def make(client: StubClient, limit: str = "3") -> tuple[AnthropicProvider, Budget]:
    budget = Budget(Decimal(limit))
    return AnthropicProvider(budget, client=client), budget  # type: ignore[arg-type]


def test_returns_text_and_counts_the_real_cost() -> None:
    provider, budget = make(StubClient('{"a": 1}'))
    answer = provider.complete("s", [Message("user", "doc")], {"type": "object"})
    assert answer.text == '{"a": 1}'
    # 1000 input and 200 output tokens at 0.10 and 0.50 dollars per million
    assert budget.spent_usd == Decimal("0.0002")
    assert budget.calls == 1


def test_asks_for_the_schema_and_sends_no_sampling_options() -> None:
    client = StubClient()
    provider, _ = make(client)
    provider.complete("s", [Message("user", "doc")], {"type": "object"})
    call = client.calls[0]
    assert call["output_config"]["format"]["schema"] == {"type": "object"}
    assert not {"temperature", "top_p", "top_k"} & set(call)


def test_stops_before_a_call_that_could_pass_the_limit() -> None:
    client = StubClient()
    provider, _ = make(client, limit="0.000001")
    with pytest.raises(BudgetExceeded):
        provider.complete("s", [Message("user", "x" * 3000)], {})
    assert client.calls == []


def test_a_refusal_is_not_trusted() -> None:
    provider, _ = make(StubClient(stop="refusal"))
    with pytest.raises(ProviderRefused):
        provider.complete("s", [Message("user", "doc")], {})


def count_unions(schema: Any) -> int:
    if isinstance(schema, dict):
        here = int("anyOf" in schema or isinstance(schema.get("type"), list))
        return here + sum(count_unions(value) for value in schema.values())
    return sum(count_unions(item) for item in schema) if isinstance(schema, list) else 0


def test_the_invoice_schema_fits_the_limit_on_nullable_parameters() -> None:
    client = StubClient()
    provider, _ = make(client)
    provider.complete("s", [Message("user", "doc")], SCHEMA)
    call = client.calls[0]
    assert count_unions(SCHEMA) > 16  # why the schema is changed at all
    assert count_unions(call["output_config"]["format"]["schema"]) == 0
    assert "empty string" in call["system"]


def test_an_empty_string_comes_back_as_null() -> None:
    reply = '{"po_number": "", "lines": [{"hsn": "", "unit": "Nos"}]}'
    provider, _ = make(StubClient(reply))
    answer = provider.complete("s", [Message("user", "doc")], SCHEMA)
    assert json.loads(answer.text) == {"po_number": None, "lines": [{"hsn": None, "unit": "Nos"}]}


def test_the_reason_for_a_rejected_request_is_kept() -> None:
    client = StubClient()

    def reject(**_: Any) -> Any:
        response = httpx2.Response(400, request=httpx2.Request("POST", "https://api.example.test"))
        body = {"error": {"type": "invalid_request_error", "message": "Schema is too complex"}}
        raise anthropic.BadRequestError("bad", response=response, body=body)

    client.messages.create = reject
    provider, _ = make(client)
    with pytest.raises(ProviderRefused, match="400: Schema is too complex"):
        provider.complete("s", [Message("user", "doc")], {})
