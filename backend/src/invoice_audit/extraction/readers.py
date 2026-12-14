"""The ways to read a document: rules, a model, or rules first and the model when in doubt."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from invoice_audit.documents.layout import Line
from invoice_audit.domain.invoice import Extraction
from invoice_audit.extraction.build import build_extraction
from invoice_audit.extraction.doubts import doubtful_gstins, find_doubts
from invoice_audit.extraction.model_reader import read_with_model
from invoice_audit.extraction.provider import Completion, Provider, ProviderUnavailable
from invoice_audit.extraction.rules_reader import read_with_rules


@dataclass(slots=True)
class Reading:
    extraction: Extraction
    calls: list[Completion] = field(default_factory=list)  # model calls, empty for rules


class Reader(Protocol):
    @property
    def name(self) -> str: ...

    def read(self, lines: Sequence[Line]) -> Reading: ...


class RulesReader:
    name = "rules"

    def read(self, lines: Sequence[Line]) -> Reading:
        return Reading(build_extraction(read_with_rules(lines), lines, self.name))


class ModelReader:
    def __init__(self, provider: Provider) -> None:
        self._provider = provider

    @property
    def name(self) -> str:
        return self._provider.name

    def read(self, lines: Sequence[Line]) -> Reading:
        reading = read_with_model(self._provider, lines)
        return Reading(reading.extraction, reading.calls)


class CascadeReader:
    """Rules are exact and free when they understand a layout. The doubts say when they did not."""

    def __init__(self, provider: Provider) -> None:
        self._rules = RulesReader()
        self._model = ModelReader(provider)

    @property
    def name(self) -> str:
        return f"rules, then {self._model.name}"

    def read(self, lines: Sequence[Line]) -> Reading:
        first = self._rules.read(lines)
        doubts = self._doubts(first.extraction)
        if doubts == 0:
            return first
        try:
            second = self._model.read(lines)
        except ProviderUnavailable:
            # A person can still work with what the rules found; every doubt is shown to them.
            first.extraction.notes.append("The model was not available, so only rules were used.")
            return first
        if self._doubts(second.extraction) <= doubts:
            return second
        first.calls = second.calls
        return first

    @staticmethod
    def _doubts(extraction: Extraction) -> int:
        return len(find_doubts(extraction)) + len(doubtful_gstins(extraction.invoice))
