"""What an upload may be. Checked before anything is parsed."""

from dataclasses import dataclass
from typing import Literal

Kind = Literal["pdf", "png", "jpeg"]

_SIGNATURES: list[tuple[bytes, Kind]] = [
    (b"%PDF-", "pdf"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpeg"),
]


class DocumentRejected(ValueError):
    """The file is not something this system will open. Trying again will not help."""


@dataclass(frozen=True, slots=True)
class Limits:
    max_bytes: int = 10 * 1024 * 1024
    max_pages: int = 5
    max_pixels: int = 40_000_000
    seconds: int = 60
    memory_bytes: int = 2 * 1024**3


def sniff(data: bytes) -> Kind:
    """Decide the type from the content. The file name and content type are not trusted."""
    for signature, kind in _SIGNATURES:
        if data.startswith(signature):
            return kind
    raise DocumentRejected("Only PDF, PNG and JPEG files are accepted.")


def check_size(size: int, limits: Limits) -> None:
    if size == 0:
        raise DocumentRejected("The file is empty.")
    if size > limits.max_bytes:
        raise DocumentRejected(f"The file is larger than {limits.max_bytes // (1024 * 1024)} MB.")
