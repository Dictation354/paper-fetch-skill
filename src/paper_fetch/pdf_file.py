"""Temporary PDF input shared by validation, conversion and archival."""

from __future__ import annotations

import shutil
import tempfile
import weakref
from pathlib import Path


class PdfFile:
    """Own the staging directory until the last result or payload releases it."""

    def __init__(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="paper-fetch-pdf-"))
        self.path = root / "article.pdf"
        self.cleanup = weakref.finalize(self, shutil.rmtree, root)

    def prefix(self, size: int) -> bytes:
        with self.path.open("rb") as stream:
            return stream.read(size)
