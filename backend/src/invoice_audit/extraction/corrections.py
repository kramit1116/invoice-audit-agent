"""Apply what a reviewer typed. The same parsers are used as for printed text."""

import re
from typing import Any

from pydantic import BaseModel, Field

from invoice_audit.domain.invoice import (
    Extraction,
    FieldInfo,
    FieldStatus,
    InvoiceLine,
    RawInvoice,
    RawLine,
)
from invoice_audit.extraction.build import parse_field, typed_name

_LINE_PATH = re.compile(r"^lines\.(\d{1,3})\.(\w+)$")
_HEADER = {name for name in RawInvoice.model_fields if name != "lines"}
MAX_LINES = 200


class Corrections(BaseModel):
    """`fields` maps a path to new text; null clears it. An index one past the end adds a row."""

    fields: dict[str, str | None] = Field(default_factory=dict, max_length=500)
    removed_lines: list[int] = Field(default_factory=list, max_length=MAX_LINES)


class BadCorrection(ValueError):
    def __init__(self, path: str, message: str) -> None:
        super().__init__(message)
        self.path = path


def apply_corrections(
    extraction: Extraction, raw: Corrections | dict[str, Any]
) -> tuple[Extraction, set[str]]:
    """Returns a new Extraction and the paths that changed."""
    corrections = raw if isinstance(raw, Corrections) else Corrections.model_validate(raw)
    result = extraction.model_copy(deep=True)
    changed: set[str] = set()
    for path, text in sorted(corrections.fields.items(), key=_natural_order):
        _set_field(result, path, text)
        changed.add(path)
        if path.startswith("lines.") and int(path.split(".")[1]) >= len(extraction.invoice.lines):
            changed.add("lines")
    if corrections.removed_lines:
        _remove_lines(result, set(corrections.removed_lines))
        changed.add("lines")
    return result, changed


def _natural_order(item: tuple[str, str | None]) -> list[tuple[int, str]]:
    return [(int(part), "") if part.isdigit() else (0, part) for part in item[0].split(".")]


def _set_field(extraction: Extraction, path: str, text: str | None) -> None:
    target: Any = extraction.invoice
    name = path
    if found := _LINE_PATH.match(path):
        index, name = int(found[1]), found[2]
        if name not in RawLine.model_fields:
            raise BadCorrection(path, "There is no such field.")
        lines = extraction.invoice.lines
        if index > len(lines) or index >= MAX_LINES:
            raise BadCorrection(path, "There is no such row.")
        if index == len(lines):
            lines.append(InvoiceLine())
            for part in RawLine.model_fields:
                extraction.fields[f"lines.{index}.{part}"] = FieldInfo(status=FieldStatus.MISSING)
        target = lines[index]
    elif path not in _HEADER:
        raise BadCorrection(path, "There is no such field.")

    cleaned = (text or "").strip()
    value = parse_field(name, cleaned) if cleaned else None
    if cleaned and value is None:
        raise BadCorrection(path, f"“{cleaned}” is not a valid value.")
    setattr(target, typed_name(name), value)
    before = extraction.fields.get(path)
    extraction.fields[path] = FieldInfo(
        raw=cleaned or None,
        status=FieldStatus.CORRECTED,
        source=before.source if before else None,  # still shows where the reader looked
    )


def _remove_lines(extraction: Extraction, removed: set[int]) -> None:
    kept = [index for index in range(len(extraction.invoice.lines)) if index not in removed]
    extraction.invoice.lines = [extraction.invoice.lines[index] for index in kept]
    header = {
        path: info for path, info in extraction.fields.items() if not path.startswith("lines.")
    }
    for new, old in enumerate(kept):
        for part in RawLine.model_fields:
            header[f"lines.{new}.{part}"] = extraction.fields[f"lines.{old}.{part}"]
    extraction.fields = header
