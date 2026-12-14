"""Files on disk, addressed by the SHA-256 of their content."""

import hashlib
import os
import tempfile
from pathlib import Path


class FileStore:
    def __init__(self, root: Path) -> None:
        self._root = root

    @staticmethod
    def digest(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    def save(self, data: bytes) -> str:
        """Write once. A crash cannot leave half a file under the final name."""
        digest = self.digest(data)
        folder = self.folder(digest)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / "original"
        if not target.exists():
            handle, temporary = tempfile.mkstemp(dir=folder)
            with os.fdopen(handle, "wb") as file:
                file.write(data)
            Path(temporary).replace(target)
        return digest

    def folder(self, digest: str) -> Path:
        if len(digest) != 64 or not digest.isalnum():
            raise ValueError("not a SHA-256 digest")
        return self._root / digest[:2] / digest

    def original(self, digest: str) -> Path:
        return self.folder(digest) / "original"

    def page(self, digest: str, number: int) -> Path:
        return self.folder(digest) / f"page-{number}.png"
