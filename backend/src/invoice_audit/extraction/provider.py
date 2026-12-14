"""The one thing the rest of the code knows about a language model."""

from dataclasses import dataclass
from typing import Any, Protocol


class ProviderUnavailable(RuntimeError):
    """The model did not answer: timeout, connection error or overload. Worth retrying."""


class ProviderRefused(RuntimeError):
    """The model answered, but not usably. Trying the same request again will not help."""


@dataclass(frozen=True, slots=True)
class Message:
    role: str  # "user" or "assistant"
    text: str


@dataclass(frozen=True, slots=True)
class Completion:
    text: str
    input_tokens: int
    output_tokens: int
    seconds: float


class Provider(Protocol):
    """Given text, return JSON that follows a schema. No tools, no state, no other abilities."""

    @property
    def name(self) -> str: ...

    def complete(
        self, system: str, messages: list[Message], schema: dict[str, Any]
    ) -> Completion: ...
