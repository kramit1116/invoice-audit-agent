"""Remember model answers in Postgres.

If a worker dies after the model answered but before the extraction was stored, the next worker
finds the answer here. Models are slow on a laptop and cost money elsewhere, so none is asked twice.
"""

import time
from decimal import Decimal
from typing import Any

from opentelemetry.trace import SpanKind
from sqlalchemy.dialects.postgresql import insert

from invoice_audit.db.models import ModelAnswer
from invoice_audit.db.session import Sessions
from invoice_audit.extraction.provider import Completion, Message, Provider, ProviderUnavailable
from invoice_audit.extraction.recording import request_key
from invoice_audit.telemetry import MODEL_SECONDS, MODEL_TOKENS, tracer


class CachedProvider:
    def __init__(
        self, sessions: Sessions, live: Provider, *, attempts: int = 3, pause: float = 1.0
    ) -> None:
        self._sessions = sessions
        self._live = live
        self._attempts = attempts
        self._pause = pause

    @property
    def name(self) -> str:
        return self._live.name

    def complete(self, system: str, messages: list[Message], schema: dict[str, Any]) -> Completion:
        key = request_key(self.name, system, messages, schema)
        with self._sessions() as db:
            stored = db.get(ModelAnswer, key)
        if stored is not None:
            return Completion(
                stored.answer, stored.input_tokens, stored.output_tokens, float(stored.seconds)
            )
        answer = self._ask(system, messages, schema)
        with self._sessions.begin() as db:
            db.execute(
                insert(ModelAnswer)
                .values(
                    key=key,
                    provider=self.name,
                    answer=answer.text,
                    input_tokens=answer.input_tokens,
                    output_tokens=answer.output_tokens,
                    seconds=Decimal(str(round(answer.seconds, 3))),
                )
                .on_conflict_do_nothing()
            )
        return answer

    def _ask(self, system: str, messages: list[Message], schema: dict[str, Any]) -> Completion:
        """Try again when the model is busy. The span has sizes and times, never the text."""
        with tracer.start_as_current_span(
            "chat",
            kind=SpanKind.CLIENT,
            attributes={"gen_ai.operation.name": "chat", "gen_ai.request.model": self.name},
        ) as span:
            for attempt in range(1, self._attempts + 1):
                try:
                    answer = self._live.complete(system, messages, schema)
                    break
                except ProviderUnavailable:
                    if attempt == self._attempts:
                        raise
                    time.sleep(self._pause * 2 ** (attempt - 1))
            span.set_attribute("gen_ai.usage.input_tokens", answer.input_tokens)
            span.set_attribute("gen_ai.usage.output_tokens", answer.output_tokens)
        MODEL_SECONDS.labels(self.name).observe(answer.seconds)
        MODEL_TOKENS.labels(self.name, "input").inc(answer.input_tokens)
        MODEL_TOKENS.labels(self.name, "output").inc(answer.output_tokens)
        return answer
