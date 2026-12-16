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
