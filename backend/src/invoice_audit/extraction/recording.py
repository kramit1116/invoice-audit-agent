"""Keep model answers in a file and play them back.

Used to resume a long evaluation, and to run part of it in CI without a model.
"""

import hashlib
import json
import threading
from pathlib import Path
from typing import Any

from invoice_audit.extraction.provider import Completion, Message, Provider


def request_key(name: str, system: str, messages: list[Message], schema: dict[str, Any]) -> str:
    """Changes when the model, the prompt, the schema or the document text changes."""
    content = json.dumps(
        [name, system, [[message.role, message.text] for message in messages], schema],
        sort_keys=True,
    )
    return hashlib.sha256(content.encode()).hexdigest()


class NotRecorded(LookupError):
    """There is no stored answer and no live model to ask."""


class RecordedProvider:
    def __init__(self, name: str, path: Path, live: Provider | None = None) -> None:
        self._name = name
        self._path = path
        self._live = live
        self._lock = threading.Lock()
        self._answers: dict[str, dict[str, Any]] = {}
        if path.exists():
            with path.open(encoding="utf-8") as file:
                for line in file:
                    entry = json.loads(line)
                    self._answers[entry["key"]] = entry

    @property
    def name(self) -> str:
        return self._name

    def complete(self, system: str, messages: list[Message], schema: dict[str, Any]) -> Completion:
        key = request_key(self._name, system, messages, schema)
        if (entry := self._answers.get(key)) is None:
            if self._live is None:
                raise NotRecorded(f"no recorded answer for this request ({key[:12]})")
            answer = self._live.complete(system, messages, schema)
            entry = {
                "key": key,
                "text": answer.text,
                "input_tokens": answer.input_tokens,
                "output_tokens": answer.output_tokens,
                "seconds": round(answer.seconds, 2),
            }
            with self._lock:
                self._answers[key] = entry
                self._path.parent.mkdir(parents=True, exist_ok=True)
                with self._path.open("a", encoding="utf-8") as file:
                    file.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return Completion(
            entry["text"], entry["input_tokens"], entry["output_tokens"], entry["seconds"]
        )
