from __future__ import annotations

import logging
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from paper_fetch import service as paper_fetch
from paper_fetch.artifacts import ArtifactStore
from paper_fetch.http import HttpTransport, RequestFailure
from paper_fetch.providers import pnas as pnas_provider
from paper_fetch.providers import science as science_provider
from paper_fetch.providers.base import (
    ProviderArtifacts,
    ProviderClient,
    ProviderContent,
    ProviderFetchResult,
    RawFulltextPayload,
)
from paper_fetch.providers.wiley import WileyClient
from paper_fetch.runtime import RuntimeContext
from paper_fetch.tracing import TraceEvent, merge_trace
from paper_fetch.utils import choose_public_landing_page_url
from tests.support._logging_support import RecordCaptureHandler
from tests.support._paper_fetch_support import (
    FixtureHtmlTransport,
    FixtureProvider,
    fetch_paper_model,
    fulltext_pdf_bytes,
    sample_article,
)

# ruff: noqa: F401


def _typed_payload(
    *,
    provider: str,
    source_url: str,
    content_type: str,
    body: bytes,
    route_kind: str,
    markdown_text: str | None = None,
    reason: str | None = None,
    warnings: list[str] | None = None,
    events: list[TraceEvent] | None = None,
    needs_local_copy: bool = False,
) -> RawFulltextPayload:
    return RawFulltextPayload(
        provider=provider,
        content=ProviderContent(
            route_kind=route_kind,
            source_url=source_url,
            content_type=content_type,
            body=body,
            markdown_text=markdown_text,
            reason=reason,
            needs_local_copy=needs_local_copy,
        ),
        warnings=list(warnings or []),
        trace=list(events or []),
    )


__all__ = [name for name in globals() if not name.startswith("__")]
