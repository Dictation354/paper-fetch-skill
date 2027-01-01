"""Supplementary asset discovery and scoped asset extraction helpers."""

from __future__ import annotations

import urllib.parse
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

from bs4 import Tag

from ....models.objects import ObjectOrigin
from ....utils import normalize_text
from ...attachment_ledger import AttachmentEntry
from ..shared import source_selector


def material_asset(entry: AttachmentEntry, source_url: str) -> dict[str, Any]:
    """One original publisher control, with an identity independent of the file."""
    anchor = entry.control
    if not isinstance(anchor, Tag) or not entry.targets:
        raise ValueError("A material needs an HTML control and a valid target")
    asset = _anchor_fields(anchor, source_url)
    key = source_selector(anchor)
    asset.update(
        anchor_key=key,
        binding_status="bound",
        source_control_selector=key,
        origins=[
            asdict(ObjectOrigin(entry.source, "supplementary", None, "definition"))
        ],
    )
    if entry.source.role == "source_data":
        asset["asset_kind"] = "source_data"
    url = urllib.parse.urlsplit(asset["url"])
    path = url.path
    if "/suppl_file/" in path:
        asset["filename_hint"] = path.rsplit("/", 1)[-1]
    if entry.material_fields:
        entry.material_fields(entry, asset)
    return asset


def attachment_assets(
    entries: Sequence[AttachmentEntry], source_url: str
) -> list[dict[str, Any]]:
    aliases: dict[Any, list[dict[str, Any]]] = {}
    for entry in entries:
        if entry.equivalent_to:
            aliases.setdefault(entry.equivalent_to, []).append(
                asdict(ObjectOrigin(entry.source, "supplementary", None, "reference"))
            )
    assets = []
    for entry in entries:
        if (
            not entry.targets
            or entry.equivalent_to
            or entry.source.role not in {"attachment", "source_data"}
        ):
            continue
        asset = material_asset(entry, source_url)
        asset["origins"].extend(aliases.get(entry.source, ()))
        assets.append(asset)
    return assets


def _anchor_fields(anchor: Tag, source_url: str) -> dict[str, Any]:
    href = normalize_text(str(anchor.get("href") or ""))
    heading = (
        normalize_text(anchor.get_text(" ", strip=True)) or "Supplementary Material"
    )
    absolute_href = urllib.parse.urljoin(source_url, href)
    return {
        "kind": "supplementary",
        "heading": heading,
        "caption": "",
        "section": "supplementary",
        "url": absolute_href,
        "source_href": href,
        "anchor_key": source_selector(anchor),
        **(
            {"source_control_selector": anchor["data-paper-fetch-source"]}
            if anchor.get("data-paper-fetch-source")
            else {}
        ),
        "source_page_url": source_url,
    }
