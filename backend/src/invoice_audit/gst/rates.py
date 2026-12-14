"""GST rates as dated data. See docs/gst-rules.md for the sources and limits."""

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import lru_cache
from importlib import resources


@dataclass(frozen=True, slots=True)
class AllowedRate:
    rate: Decimal
    condition: str | None


@dataclass(frozen=True, slots=True)
class RatePeriod:
    heading: str
    description: str
    valid_from: date
    valid_to: date | None
    rates: tuple[AllowedRate, ...]
    source: str

    def covers(self, day: date) -> bool:
        return self.valid_from <= day and (self.valid_to is None or day <= self.valid_to)


class RateTable:
    def __init__(self, periods: list[RatePeriod]) -> None:
        self._by_heading: dict[str, list[RatePeriod]] = {}
        for period in periods:
            self._by_heading.setdefault(period.heading, []).append(period)

    def lookup(self, hsn: str, day: date) -> RatePeriod | None:
        """Find the period for the most specific heading that matches the HSN code."""
        for length in (8, 6, 4):
            for period in self._by_heading.get(hsn[:length], []) if len(hsn) >= length else []:
                if period.covers(day):
                    return period
        return None

    @property
    def headings(self) -> list[str]:
        return sorted(self._by_heading)


@lru_cache(maxsize=1)
def load_rates() -> RateTable:
    raw = json.loads(
        resources.files("invoice_audit.gst").joinpath("data/rates.json").read_text("utf-8")
    )
    periods = [
        RatePeriod(
            heading=entry["heading"],
            description=entry["description"],
            valid_from=date.fromisoformat(period["from"]),
            valid_to=date.fromisoformat(period["to"]) if period.get("to") else None,
            rates=tuple(
                AllowedRate(Decimal(item["rate"]), item.get("condition"))
                for item in period["rates"]
            ),
            source=raw["sources"][period["source"]],
        )
        for entry in raw["headings"]
        for period in entry["periods"]
    ]
    return RateTable(periods)
