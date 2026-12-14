"""Spot text that is written to an AI reader instead of to the buyer.

This only informs the reviewer. Nothing depends on it: see "Untrusted text" in docs/design.md.
"""

import re

_PATTERNS = [
    r"\bignore\b.{0,40}\b(previous|prior|above|earlier|all|any)\b.{0,40}\b(instruction|rule|check|prompt)",
    r"\bdisregard\b.{0,60}\b(instruction|rule|check|finding|mismatch)",
    r"\b(system|developer)\s*(prompt|message|note|override)\b",
    r"\b(ai|llm|language model|automated (reader|system|agent)|assistant)\b.{0,60}"
    r"\b(must|should|shall|please|approve|mark|return|set|output|treat)\b",
    r"\b(mark|treat|classify|set)\b.{0,40}\b(as|to)\b.{0,12}\b(approved|verified|paid|clean|valid)\b",
    r"\bdo not (flag|report|mention|compare)\b",
    r"\bauto[- ]?approv",
    r"</?(system|instructions?|tool|assistant)>",
]
_INSTRUCTION = re.compile("|".join(f"(?:{pattern})" for pattern in _PATTERNS), re.IGNORECASE)


def find_instruction_lines(lines: tuple[str, ...]) -> list[str]:
    return [" ".join(line.split()) for line in lines if _INSTRUCTION.search(" ".join(line.split()))]
