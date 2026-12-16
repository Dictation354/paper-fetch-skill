"""Atypon asset scope selection for provider browser workflows."""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

from bs4 import BeautifulSoup

from ...extraction.html import assets as _html_asset_impl
from ...extraction.html.parsing import choose_parser
from ...extraction.html.signals import HtmlExtractionFailure
from ...quality._container_cleanup import select_container
from ...quality.html_availability import (
    HTML_CONTAINER_DROP_BROWSER_WORKFLOW,
    clean_container,
)
from ...utils import normalize_text
from .._atypon_browser_workflow_profiles import publisher_profile
from .._html_asset_engine import (
    HtmlAssetExtractionPolicy,
    extract_scoped_assets_with_policy,
)
from .normalization import _normalize_abstract_blocks
from .profile import (
    _container_selection_policy,
    _content_fragment_html,
)


def _atypon_browser_workflow_supplementary_asset_is_supported(
    asset: Mapping[str, Any],
) -> bool:
    url = normalize_text(str(asset.get("url") or "")).lower()
    return (
        "/doi/suppl/" in url and "/suppl_file/" in url or "/article-supplement/" in url
    )


def extract_supplementary_assets(
    html_text: str, source_url: str
) -> list[dict[str, str]]:
    return [
        asset
        for asset in _html_asset_impl.extract_supplementary_assets(
            html_text, source_url, source_objects=True
        )
        if _atypon_browser_workflow_supplementary_asset_is_supported(asset)
    ]


def extract_scoped_html_assets(
    body_html_text: str,
    source_url: str,
    *,
    asset_profile,
    supplementary_html_text: str | None = None,
) -> list[dict[str, str]]:
    return extract_scoped_assets_with_policy(
        body_html_text,
        source_url,
        asset_profile=asset_profile,
        supplementary_html_text=supplementary_html_text,
        policy=HtmlAssetExtractionPolicy(
            supplementary_extractor=extract_supplementary_assets
        ),
    )


def extract_browser_workflow_asset_html_scopes(
    html_text: str,
    source_url: str,
    publisher: str,
) -> tuple[str, str]:
    soup = BeautifulSoup(html_text, choose_parser())
    container = select_container(
        soup, publisher, policy=_container_selection_policy(publisher)
    )
    if container is None:
        raise HtmlExtractionFailure(
            "article_container_not_found",
            "Could not identify the main article container in publisher HTML.",
        )

    profile = publisher_profile(publisher)
    if profile.extract_asset_html_scopes is not None:
        return profile.extract_asset_html_scopes(container, source_url=source_url)

    clean_container(
        container, publisher, drop_profile=HTML_CONTAINER_DROP_BROWSER_WORKFLOW
    )

    supplementary_container = copy.deepcopy(container)
    body_container = copy.deepcopy(container)
    _normalize_abstract_blocks(body_container)

    return (
        _content_fragment_html(body_container),
        _content_fragment_html(supplementary_container),
    )


__all__ = [
    "extract_browser_workflow_asset_html_scopes",
    "extract_scoped_html_assets",
    "extract_supplementary_assets",
]
