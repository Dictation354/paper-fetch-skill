"""Wiley preview provenance and acceptance annotations."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from ..utils import normalize_text
from .browser_runtime.types import BROWSER_BODY_READINESS_SECONDS
from .browser_workflow.asset_download import (
    _attempt_from_failure,
    record_preview_attempt,
)
from .browser_workflow.fetchers.readiness import wait_for_atypon_body_dom_ready


def _wiley_control(capture, urls):
    link = _wiley_link(
        capture.page,
        urls,
        capture.remaining_ms,
        capture.set_phase,
        control_selector=capture.asset.get("source_control_selector"),
        article_ready=capture.article_session is not None,
    )
    return link, False


def _wiley_link(
    page, urls, remaining_ms, set_phase, *, article_ready=False, control_selector=None
):
    supporting = page.locator("section.article-section__supporting").first
    selectors: list[str] = []
    for url in urls:
        parsed = urlsplit(url)
        relative = urlunsplit(("", "", parsed.path, parsed.query, parsed.fragment))
        selectors.extend(f"a[href={json.dumps(value)}]" for value in (url, relative))
    if control_selector:
        selectors = [f"{selector}:is({control_selector})" for selector in selectors]
    if article_ready:
        visible = supporting.locator(
            ", ".join(f"{selector}:visible" for selector in selectors)
        ).first
        if visible.is_visible():
            return visible
    link = supporting.locator(", ".join(selectors)).first
    readiness = wait_for_atypon_body_dom_ready(
        page,
        "wiley",
        timeout_seconds=min(BROWSER_BODY_READINESS_SECONDS, remaining_ms() / 1000),
    )
    if not readiness.ready:
        raise ValueError("article_not_ready")
    set_phase("panel_not_ready")
    supporting.wait_for(state="attached", timeout=remaining_ms())
    set_phase("link_missing")
    link.wait_for(state="attached", timeout=remaining_ms())
    panel = link.locator(
        "xpath=ancestor::div[contains(concat(' ', normalize-space(@class), ' '), ' accordion ')][1]"
    )
    set_phase("panel_not_ready")
    for attempt in range(3):
        if link.is_visible():
            break
        control = panel.locator("a.accordion__control").first
        if (
            control.get_attribute("aria-expanded", timeout=min(5000, remaining_ms()))
            != "true"
        ):
            control.click(timeout=min(5000, remaining_ms()))
        try:
            link.wait_for(state="visible", timeout=min(5000, remaining_ms()))
            break
        except Exception:
            if attempt == 2:
                raise
    return link


def activate_wiley_supplement(page, link, remaining_ms):
    if link.get_attribute("target", timeout=remaining_ms()) != "_blank":
        link.evaluate("(node) => node.click()", timeout=remaining_ms())
    else:
        link.click(no_wait_after=True, timeout=remaining_ms())


def annotate_wiley_preview(
    outcome: dict[str, Any],
    original: Mapping[str, Any] | None,
    *,
    recovered: bool,
    browser_attempted: bool,
) -> None:
    if outcome.get("kind") != "figure":
        return
    browser_backend = normalize_text(
        str(
            outcome.get("browser_backend")
            or (original or {}).get("browser_backend")
            or ""
        )
    )
    attempts: list[dict[str, Any]] = list(
        (original or {}).get("recovery_attempts") or []
    )
    if original is not None:
        attempts.append(
            _attempt_from_failure(
                "full_size",
                original,
                browser_backend=browser_backend,
            )
        )
    if recovered:
        outcome["download_tier"] = "preview"
        outcome["preview_accepted"] = False
    record_preview_attempt(
        outcome,
        attempts,
        recovered=recovered,
        browser_backend=browser_backend,
        provider="wiley",
    )


def annotate_downloads(assets):
    for saved in assets:
        if saved.get("kind") == "figure" and saved.get("download_tier") == "preview":
            annotate_wiley_preview(saved, None, recovered=True, browser_attempted=False)
