"""Invisible executable and Playwright HTTP protocol pairing for Byparr."""

from __future__ import annotations


def prepare_executable(binary_path: str | None = None) -> str:
    from invisible_playwright._engine import resolve_executable

    return str(resolve_executable(binary_path))
