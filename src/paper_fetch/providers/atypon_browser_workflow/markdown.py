"""Markdown extraction entrypoints for Atypon browser workflows."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from bs4 import BeautifulSoup, Tag

from ...extraction.html.object_links import prepare_retained_object_links
from ...extraction.html.signals import HtmlExtractionFailure
from ...extraction.source_ledger import editable_html, html_document
from ...metadata.types import ProviderMetadata
from ...publisher_identity import normalize_doi
from ...utils import normalize_text
from .._registry import browser_page_policy


def extract_page_title(soup: BeautifulSoup) -> str | None:
    from ...extraction.markdown_render.sections import render_retained_text_from_html

    for selector in ["h1", "meta[property='og:title']", "title"]:
        node = soup.select_one(selector)
        if node is None:
            continue
        if node.name == "meta":
            title = normalize_text(
                (getattr(node, "attrs", None) or {}).get("content", "")
            )
        elif node.name == "h1" and not node.find("img"):
            title = render_retained_text_from_html(node)
        else:
            title = normalize_text(node.get_text(" ", strip=True))
        if title:
            return title
    return None


def extract_browser_workflow_markdown(
    html_text: str,
    source_url: str,
    publisher: str,
    *,
    metadata: ProviderMetadata | Mapping[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    profile = browser_page_policy(publisher)
    if profile.extract_source_markdown is None:
        raise ValueError(
            f"Unsupported Atypon browser-workflow Markdown publisher: {publisher!r}"
        )
    with html_document(
        publisher,
        html_text,
        source_url,
        article_id=str((metadata or {}).get("doi") or ""),
    ) as sources:
        soup = editable_html(html_text)
        prepare = profile.prepare_article_links or prepare_retained_object_links
        prepare(soup, source_url)
        title = _preferred_title_from_metadata(extract_page_title(soup), metadata)
        title = " ".join((title or "").split())

        def inventory(extraction):
            extraction["extracted_assets"] = sources.ordered_asset_rows()

        try:
            markdown, extraction = profile.extract_source_markdown(
                soup, source_url, title=title, metadata=metadata, html_text=html_text
            )
        except HtmlExtractionFailure as error:
            if error.partial_extraction:
                inventory(error.partial_extraction[1])
            raise
        inventory(extraction)
        return markdown, extraction


def prepare_controlled_images(soup: Tag, source_url: str) -> None:
    from urllib.parse import urljoin, urlsplit

    from ...extraction.html.assets.figures import _direct_image_link

    for link in soup.select("a[href][aria-controls]"):
        href = str(link["href"])
        if not _direct_image_link(href) or "/view-large/" in urlsplit(href).path:
            continue
        for native in str(link["aria-controls"]).split():
            owner = soup.find(id=native)
            if owner is None or owner.name not in {"img", "figure"}:
                continue
            images = (
                [owner]
                if owner.name == "img"
                else [
                    im for im in owner.select("img") if not im.find_parent("figcaption")
                ]
            )
            if len(images) == 1 and (preview := images[0].get("src")):
                images[0]["data-paper-fetch-full-size-url"] = urljoin(source_url, href)
                images[0]["data-paper-fetch-preview-url"] = urljoin(source_url, preview)


def prepare_collateral_links(soup: Tag, source_url: str) -> None:
    prepare_controlled_images(soup, source_url)
    aliases = {}
    for anchor in soup.select("a[data-xml-rid][href]"):
        identity = str(anchor["data-xml-rid"])
        if (
            identity
            and anchor["href"] == "#core-collateral-" + identity
            and soup.find(id=identity) is not None
        ):
            aliases[str(anchor["href"]).lstrip("#")] = identity
    prepare_retained_object_links(soup, source_url, aliases=aliases)


def prepare_dynamic_links(soup: Tag, source_url: str) -> None:
    # Dynamic bibliographies may be absent from the saved DOM. Their
    # explicit source href remains the publisher's target identity.
    aliases = {
        str(a["href"])[1:]: str(a["href"])[1:]
        for a in soup.select('a[href^="#"]')
        if str(a["href"]) != "#"
    }
    prepare_retained_object_links(soup, source_url, aliases=aliases)


def _preferred_title_from_metadata(
    title: str | None,
    metadata: ProviderMetadata | Mapping[str, Any] | None,
) -> str | None:
    metadata_map = dict(metadata or {})
    metadata_title = normalize_text(str(metadata_map.get("title") or ""))
    if not metadata_title or _title_is_doi(metadata_title, metadata_map):
        return title
    normalized_title = normalize_text(title)
    if not normalized_title or _title_is_doi(normalized_title, metadata_map):
        return metadata_title
    lowered_title = normalized_title.casefold()
    lowered_metadata_title = metadata_title.casefold()
    if lowered_title != lowered_metadata_title and (
        lowered_title.startswith(lowered_metadata_title)
        or lowered_title.endswith(lowered_metadata_title)
    ):
        return metadata_title
    return title


def _title_is_doi(title: str | None, metadata: Mapping[str, Any]) -> bool:
    normalized_title = normalize_text(title)
    if not normalized_title:
        return False
    doi = normalize_doi(str(metadata.get("doi") or ""))
    return bool(doi and normalize_doi(normalized_title) == doi)


extract_atypon_browser_workflow_markdown = extract_browser_workflow_markdown


__all__ = [
    "extract_atypon_browser_workflow_markdown",
    "extract_browser_workflow_markdown",
]
