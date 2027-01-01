"""Shared HTML parser selection helpers."""

from __future__ import annotations

import codecs
import importlib.util
import re
from email.message import Message
from typing import Any

_PARSER: str = "lxml" if importlib.util.find_spec("lxml") is not None else "html.parser"


def choose_parser() -> str:
    """Prefer lxml; html.parser is only a compatibility fallback for minimal installs."""
    return _PARSER


_charset_normalizer_from_bytes: Any
try:
    from charset_normalizer import (
        from_bytes as _imported_charset_normalizer_from_bytes,
    )
except ImportError:  # pragma: no cover - dependency is optional for degraded installs
    _charset_normalizer_from_bytes = None
else:
    _charset_normalizer_from_bytes = _imported_charset_normalizer_from_bytes

HTML_META_CHARSET_PATTERN = re.compile(
    rb"<meta\b[^>]*\bcharset\s*=\s*['\"]?\s*([A-Za-z0-9._:-]+)",
    flags=re.IGNORECASE,
)
HTML_META_HTTP_EQUIV_CONTENT_TYPE_PATTERN = re.compile(
    rb"<meta\b(?=[^>]*http-equiv\s*=\s*['\"]?content-type['\"]?)"
    rb"(?=[^>]*content\s*=\s*['\"][^'\"]*charset\s*=\s*([A-Za-z0-9._:-]+))",
    flags=re.IGNORECASE,
)


def _normalized_encoding(value: str | bytes | None) -> str | None:
    if isinstance(value, bytes):
        raw = value.decode("ascii", errors="ignore")
    else:
        raw = str(value or "")
    encoding = raw.strip().strip("\"'").lower()
    if not encoding:
        return None
    try:
        return codecs.lookup(encoding).name
    except LookupError:
        return None


def _content_type_charset(content_type: str | None) -> str | None:
    if not content_type:
        return None
    message = Message()
    message["content-type"] = content_type
    return _normalized_encoding(message.get_content_charset())


def _html_meta_charset(body: bytes) -> str | None:
    head = body[:8192]
    for pattern in (
        HTML_META_CHARSET_PATTERN,
        HTML_META_HTTP_EQUIV_CONTENT_TYPE_PATTERN,
    ):
        match = pattern.search(head)
        if match is None:
            continue
        encoding = _normalized_encoding(match.group(1))
        if encoding:
            return encoding
    return None


def _decode_with_encoding(body: bytes, encoding: str | None) -> str | None:
    normalized = _normalized_encoding(encoding)
    if not normalized:
        return None
    try:
        return body.decode(normalized)
    except UnicodeDecodeError:
        return None


def decode_html(body: bytes, *, content_type: str | None = None) -> str:
    if body.startswith(codecs.BOM_UTF8):
        decoded = _decode_with_encoding(body, "utf-8-sig")
        if decoded is not None:
            return decoded

    decoded = _decode_with_encoding(body, "utf-8")
    if decoded is not None:
        return decoded

    for encoding in (
        _content_type_charset(content_type),
        _html_meta_charset(body),
    ):
        decoded = _decode_with_encoding(body, encoding)
        if decoded is not None:
            return decoded

    if _charset_normalizer_from_bytes is not None:
        best = _charset_normalizer_from_bytes(body).best()
        if best is not None:
            decoded = str(best)
            if decoded:
                return decoded

    return body.decode("utf-8", errors="replace")
