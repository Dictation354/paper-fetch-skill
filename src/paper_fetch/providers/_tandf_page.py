"""Taylor & Francis page."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urljoin, urlparse

from bs4 import Tag

from ..provider_catalog import host_matches_domain
from ._tandf_tables import (
    _TANDF_TABLE_BATCH_SIZE,
    _TANDF_TABLE_DOWNLOAD_SELECTOR,
    _collect_tandf_csv_table_entries,
    _fetch_tandf_csv_table_batch,
    _hydrate_tandf_csv_table_batch,
    _hydrate_tandf_embedded_tables_from_page,
    _tandf_table_deadline,
    viewer_fragment,
)


def _hydrate_tandf_figure_originals(
    selected: Tag, entries: list[tuple[str, str]]
) -> int:
    """Associate popup originals with body figures before scripts are removed."""

    originals: dict[str, set[str]] = {}
    for figure_id, content in entries:
        control = selected.find(
            "a", attrs={"data-popup-event-type": "fig", "data-id": figure_id}
        )
        fragment = viewer_fragment("figure", figure_id, content, control)
        # A labelled viewer puts the original directly beside its caption.
        # The caption can contain its own formula bitmaps and MathJax controls.
        panel = f"figure-content-{figure_id}"
        images = (
            fragment.select(f".{panel} > img[src]")
            if fragment.find(class_=panel)
            else fragment.select("img[src]")
        )
        if len(images) != 1:
            continue
        try:
            original = urljoin("https://www.tandfonline.com", str(images[0]["src"]))
            parsed = urlparse(original)
        except ValueError:
            continue
        if (
            parsed.scheme != "https"
            or not host_matches_domain(parsed.hostname, "tandfonline.com")
            or not parsed.path.startswith("/cms/asset/")
            or parsed.username is not None
            or parsed.password is not None
        ):
            continue
        originals.setdefault(figure_id, set()).add(original)
    hydrated = 0
    for figure in selected.select(".figureView"):
        ids = {
            str(control.get("data-id"))
            for control in figure.select(
                ':scope > a[data-popup-event-type="fig"][data-id]:has(img)'
            )
        }
        if len(ids) != 1:
            continue
        candidates = originals.get(ids.pop(), set())
        images = figure.select(
            ':scope > a[data-popup-event-type="fig"][data-id] img[src]'
        )
        if len(candidates) != 1 or len(images) != 1:
            continue
        image = images[0]
        original = next(iter(candidates))
        preview = urljoin("https://www.tandfonline.com", str(image["src"]))
        if original == preview or image.get("data-full-size"):
            continue
        image["data-full-size"] = original
        image["data-paper-fetch-inline-src"] = original
        hydrated += 1
    return hydrated


def prepare_browser_page(
    page: Any,
    *,
    timeout_ms: int | None = None,
    cancel_check: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Hydrate bounded T&F CSV or already-loaded same-page table payloads."""

    if cancel_check is not None:
        cancel_check()
    result: dict[str, Any] = {
        "attempted": True,
        "table_controls": 0,
        "tables_hydrated": 0,
        "csv_tables_hydrated": 0,
        "embedded_tables": 0,
        "embedded_tables_hydrated": 0,
        "table_failures": 0,
        "truncated": False,
    }
    locator = getattr(page, "locator", None)
    if not callable(locator):
        result["attempted"] = False
        return result
    links = locator(_TANDF_TABLE_DOWNLOAD_SELECTOR)
    count = max(0, int(links.count()))
    result["table_controls"] = count
    deadline = _tandf_table_deadline(timeout_ms)
    hydrated_table_ids: set[str] = set()
    for start in range(0, count, _TANDF_TABLE_BATCH_SIZE):
        if deadline is not None and time.monotonic() >= deadline:
            result["timed_out"] = True
            result["truncated"] = True
            result["tables_unfinished"] = result.get("tables_unfinished", 0) + (
                count - start
            )
            break
        stop = min(count, start + _TANDF_TABLE_BATCH_SIZE)
        entries = _collect_tandf_csv_table_entries(links, start, stop, deadline, result)
        batch_results = _fetch_tandf_csv_table_batch(page, entries, deadline, result)
        hydrated_table_ids.update(
            _hydrate_tandf_csv_table_batch(
                page,
                entries,
                batch_results,
                deadline,
                result,
            )
        )
        if result.get("timed_out"):
            result["truncated"] = True
            result["tables_unfinished"] = result.get("tables_unfinished", 0) + (
                count - stop
            )
            break
    _hydrate_tandf_embedded_tables_from_page(
        page,
        hydrated_table_ids,
        deadline,
        result,
    )
    return result
