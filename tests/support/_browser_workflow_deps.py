from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from paper_fetch.providers.atypon_browser_workflow import (
    extract_atypon_browser_workflow_markdown,
)
from paper_fetch.providers.browser_runtime.types import BrowserRuntimeConfig
from paper_fetch.providers.browser_workflow.shared import (
    BrowserWorkflowDeps,
    default_browser_workflow_deps,
)


def browser_workflow_deps(**overrides: Any) -> BrowserWorkflowDeps:
    return replace(default_browser_workflow_deps(), **overrides)


def install_browser_workflow_deps(client: Any, **overrides: Any) -> BrowserWorkflowDeps:
    deps = browser_workflow_deps(**overrides)
    client.deps = deps
    return deps


def extract_atypon_fixture_markdown(
    fixture_path,
    source_url: str,
    publisher: str,
    doi: str,
    *,
    title: str | None = None,
):
    metadata = {"doi": doi}
    if title:
        metadata["title"] = title
    html = fixture_path.read_text(encoding="utf-8")
    return extract_atypon_browser_workflow_markdown(
        html,
        source_url,
        publisher,
        metadata=metadata,
    )


def browser_runtime_config(
    tmpdir: str, provider: str, doi: str
) -> BrowserRuntimeConfig:
    tmp = Path(tmpdir)
    return BrowserRuntimeConfig(
        provider=provider,
        doi=doi,
        artifact_dir=tmp / "artifacts",
        headless=True,
        user_agent="paper-fetch-test/1",
    )


def mock_browser_article(
    monkeypatch, tmp_path, *, provider, doi, url, title, publisher, html
):
    """Provide the Crossref response and ready browser DOM at the CLI boundaries."""
    import json
    from unittest.mock import Mock

    from paper_fetch import runtime
    from paper_fetch.cli import fetch_runner
    from paper_fetch.providers.browser_runtime.types import BrowserFetchedHtml
    from paper_fetch.providers.browser_workflow import client
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response

    crossref = "https://api.crossref.org/works/" + doi.replace("/", "%2F")
    message = {
        "DOI": doi,
        "URL": url,
        "title": [title],
        "publisher": publisher,
    }
    http = FixtureHtmlTransport(
        {
            crossref: http_response(
                crossref, json.dumps({"message": message}).encode(), "application/json"
            ),
        }
    )
    fetched = BrowserFetchedHtml(url, url, html, 200, {}, title, "", {})
    deps = browser_workflow_deps(
        load_runtime_config=Mock(
            return_value=browser_runtime_config(str(tmp_path), provider, doi)
        ),
        ensure_runtime_ready=Mock(),
        fetch_html_with_browser=Mock(return_value=fetched),
        fetch_pdf_with_browser=Mock(
            side_effect=AssertionError("Unexpected PDF fallback")
        ),
    )
    monkeypatch.setattr(fetch_runner, "build_runtime_env", dict)
    monkeypatch.setattr(
        runtime, "build_http_transport_for_context", lambda *a, **k: http
    )
    monkeypatch.setattr(http, "close", lambda: None)
    monkeypatch.setattr(client, "default_browser_workflow_deps", lambda: deps)
