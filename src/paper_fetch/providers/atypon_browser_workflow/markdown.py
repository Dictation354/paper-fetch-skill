"""Markdown extraction entrypoints for Atypon browser workflows."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from bs4 import BeautifulSoup

from ...extraction.html.parsing import choose_parser
from ...formula.validation import formula_document
from ...metadata.types import ProviderMetadata
from ...publisher_identity import normalize_doi
from ...utils import normalize_text
from .._atypon_browser_workflow_profiles import publisher_profile as _publisher_profile
from .profile import extract_page_title


@formula_document(new_document=True)
def extract_browser_workflow_markdown(
    html_text: str,
    source_url: str,
    publisher: str,
    *,
    metadata: ProviderMetadata | Mapping[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    if publisher.strip().lower() == "elsevier":
        from .. import _elsevier_html

        return _elsevier_html.extract_markdown(html_text, source_url, metadata=metadata)
    soup = BeautifulSoup(html_text, choose_parser())
    from ...extraction.html.object_links import prepare_retained_object_links

    aliases = {}
    if publisher == "science":
        for anchor in soup.select("a[data-xml-rid][href]"):
            identity = str(anchor["data-xml-rid"])
            if soup.find(id=identity) is not None:
                aliases[str(anchor["href"]).lstrip("#")] = identity
    elif publisher == "acs":
        for citation in soup.select(".ref-list [data-content-id] .mixed-citation[id]"):
            owner = citation.find_parent(attrs={"data-content-id": True})
            aliases[str(owner["data-content-id"])] = str(citation["id"])
    elif publisher in {"wiley", "iop"}:
        # Dynamic bibliographies may be absent from the saved DOM. Their
        # explicit source href remains the publisher's target identity.
        aliases = {
            str(a["href"])[1:]: str(a["href"])[1:]
            for a in soup.select('a[href^="#"]')
            if str(a["href"]) != "#"
        }
    prepare_retained_object_links(soup, source_url, aliases=aliases)
    title = extract_page_title(soup)
    title = _preferred_title_from_metadata(title, metadata)
    title = " ".join((title or "").split())
    profile = _publisher_profile(publisher)
    if profile.extract_source_markdown is None:
        raise ValueError(
            f"Unsupported Atypon browser-workflow Markdown publisher: {publisher!r}"
        )
    return profile.extract_source_markdown(
        soup, source_url, title=title, metadata=metadata, html_text=html_text
    )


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
