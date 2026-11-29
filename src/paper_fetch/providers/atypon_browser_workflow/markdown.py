"""Markdown extraction entrypoints for Atypon browser workflows."""

from __future__ import annotations

import copy
from collections.abc import Mapping
from dataclasses import asdict
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from ...extraction.html.parsing import choose_parser
from ...extraction.html.renderer import clean_rendered_markdown, render_html_markdown
from ...extraction.html.semantics import collect_html_section_hints
from ...extraction.html.signals import HtmlExtractionFailure
from ...formula.validation import capture_formula_diagnostics, formula_document
from ...metadata.types import ProviderMetadata
from ...models import SemanticLosses
from ...publisher_identity import normalize_doi
from ...quality.html_availability import (
    HTML_CONTAINER_DROP_BROWSER_WORKFLOW,
    HtmlQualityAssessor,
    availability_failure_message,
    clean_container,
    html_container_evidence,
    select_best_container,
)
from ...utils import normalize_text
from .._atypon_browser_workflow_profiles import publisher_profile as _publisher_profile
from .._html_section_markdown import render_html_fragment_markdown
from .normalization import (
    _drop_table_blocks,
    _normalize_abstract_blocks,
    _normalize_special_blocks,
)
from .postprocess import (
    _abstract_block_texts_from_payloads,
    _abstract_section_payloads,
    _ensure_body_markdown_heading,
    _inject_inline_table_blocks,
    _missing_abstract_markdown,
    _postprocess_browser_workflow_markdown,
)
from .profile import (
    _container_selection_policy,
    _content_fragment_html,
    _node_language_hint,
    _noise_profile_for_publisher,
    extract_page_title,
)


@formula_document(new_document=True)
def extract_browser_workflow_markdown(
    html_text: str,
    source_url: str,
    publisher: str,
    *,
    metadata: ProviderMetadata | Mapping[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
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
    container_policy = _container_selection_policy(publisher)
    container = select_best_container(soup, publisher, policy=container_policy)
    if container is None:
        raise HtmlExtractionFailure(
            "article_container_not_found",
            "Could not identify the main article container in publisher HTML.",
        )
    container_evidence = html_container_evidence(container, policy=container_policy)

    clean_container(
        container, publisher, drop_profile=HTML_CONTAINER_DROP_BROWSER_WORKFLOW
    )
    availability_dom = BeautifulSoup("", choose_parser())
    availability_dom.append(copy.deepcopy(container))
    from ...extraction.html.assets import extract_figure_assets

    profile = _publisher_profile(publisher)
    if profile.prepare_source_images is not None:
        profile.prepare_source_images(container, source_url)
    asset_container = _clone_container(container)
    _normalize_abstract_blocks(asset_container)
    hook = profile.dom_hooks.asset_figure_extraction
    if hook is not None:
        hook(asset_container)
    _drop_table_blocks(asset_container)
    figure_assets = extract_figure_assets(
        _content_fragment_html(asset_container, publisher=publisher), source_url
    )

    for anchor in container.select("a[href]"):
        if not str(anchor["href"]).startswith(("#", "javascript:")):
            anchor["href"] = urljoin(source_url, str(anchor["href"]))
    losses = SemanticLosses()
    rendered_captions: list[dict[str, str]] = []
    table_entries = _normalize_special_blocks(
        container,
        publisher,
        losses,
        rendered_captions=rendered_captions if publisher == "science" else None,
    )
    abstract_sections = _abstract_section_payloads(container)
    abstract_block_texts = _abstract_block_texts_from_payloads(abstract_sections)
    body_container = _clone_container(container)
    hook = profile.dom_hooks.body_container
    if hook is not None:
        hook(body_container)
    section_hints = collect_html_section_hints(
        body_container,
        title=title,
        language_hint_resolver=_node_language_hint,
    )
    container_html = _content_fragment_html(body_container, publisher=publisher)
    noise_profile = _noise_profile_for_publisher(publisher)
    markdown = render_html_markdown(
        container_html,
        source_url,
        trafilatura_backend=None,
        noise_profile=noise_profile,
        cleaned_html=True,
        renderer=render_html_fragment_markdown,
    )
    if abstract_sections:
        markdown = _ensure_body_markdown_heading(markdown, title=title)
    abstract_markdown = _missing_abstract_markdown(
        container, markdown, publisher=publisher
    )
    if abstract_markdown:
        markdown = clean_rendered_markdown(
            f"{abstract_markdown}\n\n{markdown}", noise_profile=noise_profile
        )
    if title and f"# {title}" not in markdown:
        markdown = f"# {title}\n\n{markdown}".strip() + "\n"
    markdown = _inject_inline_table_blocks(
        markdown, table_entries=table_entries, publisher=publisher
    )
    markdown = _postprocess_browser_workflow_markdown(
        markdown,
        title=title,
        publisher=publisher,
        figure_assets=figure_assets,
        table_entries=table_entries,
        abstract_block_texts=abstract_block_texts,
    )

    quality_metadata = dict(metadata or {})
    if title and not quality_metadata.get("title"):
        quality_metadata["title"] = title
    diagnostics = HtmlQualityAssessor(publisher).assess(
        markdown,
        quality_metadata,
        html_text=html_text,
        structure_dom=availability_dom,
        title=title,
        final_url=source_url,
        container_tag=container.name,
        container_text_length=len(" ".join(container.stripped_strings)),
        container_evidence=container_evidence,
        section_hints=section_hints,
    )
    if not diagnostics.accepted:
        raise HtmlExtractionFailure(
            diagnostics.reason, availability_failure_message(diagnostics)
        )

    capture_formula_diagnostics(losses, count_fallbacks=True)
    extraction_payload = {
        **(
            {"rendered_figure_captions": rendered_captions} if rendered_captions else {}
        ),
        "semantic_losses": asdict(losses),
        "title": title,
        "abstract_text": normalize_text(abstract_sections[0]["text"])
        if abstract_sections
        else ("\n\n".join(abstract_block_texts) if abstract_block_texts else None),
        "abstract_sections": abstract_sections,
        "section_hints": section_hints,
        "container_tag": container.name,
        "container_selector": container_evidence.selector,
        "container_scope": container_evidence.scope,
        "container_synthetic": container_evidence.synthetic,
        "container_text_length": len(" ".join(container.stripped_strings)),
        "availability_diagnostics": diagnostics.to_dict(),
    }
    profile = _publisher_profile(publisher)
    if profile.finalize_extraction is not None:
        markdown, extraction_payload = profile.finalize_extraction(
            html_text,
            source_url,
            markdown,
            extraction_payload,
            metadata=metadata,
        )
    return markdown, extraction_payload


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


def _clone_container(container: Tag) -> Tag:
    return copy.deepcopy(container)


def _title_is_doi(title: str | None, metadata: Mapping[str, Any]) -> bool:
    normalized_title = normalize_text(title)
    if not normalized_title:
        return False
    doi = normalize_doi(str(metadata.get("doi") or ""))
    return bool(doi and normalize_doi(normalized_title) == doi)


def extract_atypon_browser_workflow_markdown(
    html_text: str,
    source_url: str,
    publisher: str,
    *,
    metadata: ProviderMetadata | Mapping[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    return extract_browser_workflow_markdown(
        html_text,
        source_url,
        publisher,
        metadata=metadata,
    )


__all__ = [
    "extract_atypon_browser_workflow_markdown",
    "extract_browser_workflow_markdown",
]
