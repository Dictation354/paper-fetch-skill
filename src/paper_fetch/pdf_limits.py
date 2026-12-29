"""Shared PDF transfer and validation limits."""

from __future__ import annotations

from collections.abc import Mapping

from .config import optional_resource_limit

PDF_MAX_BYTES_ENV_VAR = "PAPER_FETCH_PDF_MAX_BYTES"
DEFAULT_PDF_MAX_BYTES = 150 * 1024 * 1024


def pdf_max_bytes(env: Mapping[str, str] | None = None) -> int | None:
    return optional_resource_limit(PDF_MAX_BYTES_ENV_VAR, env)


__all__ = [
    "DEFAULT_PDF_MAX_BYTES",
    "PDF_MAX_BYTES_ENV_VAR",
    "pdf_max_bytes",
]
