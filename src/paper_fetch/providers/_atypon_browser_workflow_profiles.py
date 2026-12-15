"""Atypon browser-workflow profile dispatch for provider-owned browser routes."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import cache
from importlib import import_module
from types import ModuleType
from typing import Any

from ..quality import html_profiles as _html_profiles
from ..utils import normalize_text
from . import _ams_assets, _ams_dom, _ams_markdown

DEFAULT_SITE_RULE = _html_profiles.DEFAULT_SITE_RULE

__all__ = [
    "ATYPON_BROWSER_WORKFLOW_PROVIDER_NAMES",
    "DEFAULT_SITE_RULE",
    "GENERIC_PROFILE",
    "PublisherProfile",
    "noise_profile_for_publisher",
    "publisher_profile",
    "site_rule_for_publisher",
]


@dataclass(frozen=True)
class PublisherProfile:
    extract_source_markdown: Callable[..., tuple[str, dict[str, Any]]] | None = None
    refine_selected_container: Callable[..., Any] | None = None
    extract_asset_html_scopes: Callable[..., tuple[str, str]] | None = None
    scoped_asset_extractor: Callable[..., list[dict[str, Any]]] | None = None
    prepare_browser_page: Callable[..., Mapping[str, Any] | None] | None = None


ATYPON_BROWSER_WORKFLOW_PROVIDER_NAMES = (
    "science",
    "pnas",
    "elsevier",
    "wiley",
    "ams",
    "acs",
    "iop",
    "aip",
    "tandf",
)


@cache
def _publisher_module(publisher: str | None) -> ModuleType | None:
    normalized = normalize_text(publisher or "").lower()
    if normalized not in ATYPON_BROWSER_WORKFLOW_PROVIDER_NAMES:
        return None
    if normalized == "ams":
        return _ams_dom
    return import_module(f"._{normalized}_html", package=__package__)


GENERIC_PROFILE = PublisherProfile()


def publisher_profile(publisher: str | None) -> PublisherProfile:
    normalized = normalize_text(publisher or "").lower()
    module = _publisher_module(normalized)
    if module is None:
        return GENERIC_PROFILE
    if normalized == "ams":
        return PublisherProfile(
            extract_source_markdown=_ams_markdown.extract_source_markdown,
            refine_selected_container=_ams_dom.refine_selected_container,
            extract_asset_html_scopes=_ams_assets.extract_asset_html_scopes,
            scoped_asset_extractor=_ams_assets.scoped_asset_extractor,
        )
    return PublisherProfile(
        extract_source_markdown=getattr(module, "extract_source_markdown", None),
        refine_selected_container=getattr(module, "refine_selected_container", None),
        extract_asset_html_scopes=getattr(module, "extract_asset_html_scopes", None),
        scoped_asset_extractor=getattr(module, "scoped_asset_extractor", None),
        prepare_browser_page=getattr(module, "prepare_browser_page", None),
    )


def site_rule_for_publisher(publisher: str | None) -> dict[str, Any]:
    return _html_profiles.site_rule_for_publisher(publisher)


def noise_profile_for_publisher(publisher: str | None) -> str:
    return _html_profiles.noise_profile_for_publisher(publisher)
