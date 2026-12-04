"""IEEE Xplore HTML extraction and asset normalization."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from bs4 import BeautifulSoup, Tag

from ..extraction.html.assets import extract_scoped_html_assets
from ..extraction.html.parsing import choose_parser
from ..extraction.markdown_render.formulas import render_inline_latex_markdown
from ..markdown.citations import normalize_inline_citation_markdown
from ..markdown.images import render_markdown_image
from ..models import Section
from ..models.markdown import normalize_markdown_text
from ..publisher_identity import normalize_doi
from ..reason_codes import NO_RESULT
from ..runtime import RuntimeContext
from ..utils import normalize_text
from ._html_section_markdown import (
    mark_source_selectors,
    render_source_sections,
    source_section_payload,
    source_selector,
)
from ._ieee_asset_identity import (
    IEEE_ASSET_RETRY_POLICY as IEEE_ASSET_RETRY_POLICY,
)
from ._ieee_asset_identity import (
    IEEE_ASSET_URL_FIELDS,
    _dedupe_ieee_assets_by_priority,
)
from ._ieee_asset_identity import (
    IEEE_DOWNLOAD_MERGE_FIELDS as IEEE_DOWNLOAD_MERGE_FIELDS,
)
from ._ieee_asset_identity import (
    reconcile_ieee_downloaded_assets as reconcile_ieee_downloaded_assets,
)
from ._ieee_block_page import _looks_like_ieee_block_page
from ._ieee_metadata import IeeeLandingAttempt
from ._ieee_supplementary import (
    IEEE_SUPPLEMENTARY_SCOPE,
    _extract_ieee_supplementary_assets,
    _ieee_tag_has_ignored_asset_url,
)
from ._ieee_url import (
    IEEE_MEDIASTORE_PATH_PREFIX,
    _absolute_ieee_asset_url,
    _ieee_asset_url_path,
    _is_ignored_ieee_asset_url,
)
from ._payloads import build_provider_payload
from .base import ProviderFailure

IEEE_SECTION_MARKER_PATTERN = re.compile(
    r"^SECTION\s+([A-Z]+|\d+|Algorithm\s+\d+)([.:]?)$", flags=re.IGNORECASE
)


@dataclass(frozen=True)
class IeeeHtmlExtraction:
    html_text: str
    markdown_text: str
    section_hints: list[dict[str, Any]]
    abstract_sections: list[dict[str, Any]]
    extracted_assets: list[dict[str, Any]]
    marker_counts: dict[str, int]
    body_sections: list[Section]
    body_evidence: list[Section]


def retain_ieee_partial_html(
    extraction: IeeeHtmlExtraction,
    attempt: IeeeLandingAttempt,
    source_url: str,
    route_name: str,
    diagnostics: Mapping[str, Any],
) -> None:
    if diagnostics.get("reason") not in {
        "abstract_only",
        "insufficient_body",
    } or diagnostics.get("blocking_fallback_signals"):
        return
    attempt.partial_html.append(
        build_provider_payload(
            provider="ieee",
            route_kind="abstract_only",
            route_name=route_name,
            source_url=source_url,
            content_type="text/html",
            body=extraction.html_text.encode(),
            markdown_text=extraction.markdown_text,
            body_sections=extraction.body_sections,
            merged_metadata=attempt.merged_metadata,
            extracted_assets=extraction.extracted_assets,
            diagnostics={
                "availability_diagnostics": dict(diagnostics),
                "extraction": {
                    "abstract_sections": extraction.abstract_sections,
                    "section_hints": extraction.section_hints,
                },
            },
            reason="Retained source sections after insufficient IEEE main text.",
        )
    )


def _find_ieee_article(html_text: str) -> Tag | None:
    html_for_parse = re.sub(r"^\s*<\?xml[^>]*>\s*", "", html_text)
    soup = BeautifulSoup(html_for_parse, choose_parser())
    article = soup.select_one("#article")
    return article if isinstance(article, Tag) else None


def _clean_ieee_article(article: Tag) -> None:
    for item in article.select(".alg-item.label"):
        item.name = "p"
        for paragraph in list(item.find_all("p", recursive=False)):
            paragraph.insert_before(" ")
            paragraph.unwrap()
    for code in article.find_all("monospace"):
        code.name = "code"
    for node in article.select(
        "accesstype, .document-actions, .article-toolbar, "
        ".figure-full > .img-wrap > .zoom-container > button, "
        ".figure-full > p.links > button.all[ref-type=fig-link], "
        "disp-formula > .formula > .link"
    ):
        node.decompose()
    for node in article.select("img, a[href]"):
        if _ieee_tag_has_ignored_asset_url(node):
            if node.name == "a":
                node.unwrap()
            else:
                node.decompose()
    for marker in article.select(".header.article-hdr > .kicker, .section > .kicker"):
        heading = marker.find_next_sibling()
        number = IEEE_SECTION_MARKER_PATTERN.fullmatch(marker.get_text(" ", strip=True))
        if number and heading and heading.name in {"h2", "h3", "h4"}:
            heading.insert(
                0,
                number[1]
                + (number[2] or ("." if not number[1].startswith("Algorithm") else ""))
                + " ",
            )
            marker.decompose()
    for anchor in list(article.find_all("a")):
        if not isinstance(anchor, Tag):
            continue
        href = normalize_text(str(anchor.get("href") or ""))
        if href.lower().startswith("javascript:"):
            if (
                anchor.has_attr("data-docid")
                and anchor.get_text(" ", strip=True).casefold() == "show all"
                and not _is_ieee_bibliography_anchor(anchor)
            ):
                anchor.decompose()
                continue
            anchor.attrs.pop("href", None)
            if _is_ieee_bibliography_anchor(anchor):
                continue
            anchor.unwrap()
            continue
        for attr in ("onclick", "data-docId", "data-docid", "data-figure-id"):
            anchor.attrs.pop(attr, None)


def _is_ieee_bibliography_anchor(anchor: Tag) -> bool:
    attrs = getattr(anchor, "attrs", None) or {}
    if normalize_text(str(attrs.get("ref-type") or "")).lower() == "bibr":
        return True
    for key in ("anchor", "data-range"):
        value = normalize_text(str(attrs.get(key) or ""))
        if re.fullmatch(r"ref\d+[a-z]?", value, flags=re.IGNORECASE):
            return True
    return False


def _annotate_ieee_inline_media_blocks(article: Tag, source_url: str) -> None:
    for block in article.select("div.figure.figure-full"):
        if not isinstance(block, Tag):
            continue
        asset = _ieee_asset_from_figure_full_block(block, source_url)
        block["data-paper-fetch-nonprose"] = "1"
        for caption in block.select(":scope > .figcaption"):
            _mark_ieee_caption_tex(caption)
            label = caption.select_one(":scope > .title")
            if label:
                title = label.get_text(" ", strip=True)
                figure_number = re.fullmatch(
                    r"(?:Fig\.|Figure)\s*(\d+[a-z]?)\.?", title, re.I
                )
                if figure_number:
                    label.string = f"Figure {figure_number[1]}."
                label.name = "strong"
                label.insert_after(" ")
            # Keep the source order and paragraph breaks within JATS fig captions.
            for fig in caption.find_all("fig", recursive=False):
                first = fig.find("p", recursive=False)
                if first is not None and first is fig.find(True):
                    first.unwrap()
                fig.unwrap()
        if asset is None:
            continue
        for preview in block.select(
            ".img-wrap > a > img, .img-wrap > img, :scope > a > img, :scope > img"
        ):
            anchor = preview.parent if preview.parent.name == "a" else None
            href = anchor.get("href") if anchor else None
            url = _absolute_ieee_asset_url(
                str(href or preview.get("src") or ""), source_url
            )
            replacement = Tag(name="div", attrs={"data-paper-fetch-markdown": "1"})
            replacement.string = render_markdown_image(
                asset["kind"], asset["heading"], url
            )
            preview.replace_with(replacement)
            if anchor is not None:
                anchor.unwrap()


def _mark_ieee_caption_tex(caption: Tag) -> None:
    # Xplore table captions contain literal dollar-delimited TeX character
    # data, unlike its body tex-math elements. Mark only these caption runs.
    for text in list(caption.find_all(string=True)):
        if text.find_parent(["math", "tex-math", "script"]) is not None:
            continue
        value = str(text)
        matches = list(re.finditer(r"(?<![\\$])\$([^$\n]+)\$(?!\$)", value))
        if not matches:
            continue
        cursor = 0
        for match in matches:
            text.insert_before(value[cursor : match.start()])
            formula = Tag(name="span", attrs={"data-paper-fetch-markdown": "1"})
            formula.string = render_inline_latex_markdown(match[1])
            text.insert_before(formula)
            cursor = match.end()
        text.insert_before(value[cursor:])
        text.extract()


def _ieee_marker_counts(article: Tag) -> dict[str, int]:
    return {
        "sections": len(article.select("div.section, div.section_2, section")),
        "headings": len(article.select("h2, h3, h4")),
        "paragraphs": len(article.select("p")),
        "figures": len(article.select("figure, .figure, .fig, [id^='fig']")),
        "tables": len(article.select("table, .table, [id^='table']")),
        "formulas": len(
            article.select("tex-math, .tex-math, math, .formula, .disp-formula")
        ),
    }


def _is_ieee_mediastore_url(url: str) -> bool:
    return _ieee_asset_url_path(url).startswith(IEEE_MEDIASTORE_PATH_PREFIX)


def _looks_like_ieee_large_media_url(url: str) -> bool:
    return bool(re.search(r"-(?:large|full)\.[a-z0-9]+$", _ieee_asset_url_path(url)))


def _looks_like_ieee_small_media_url(url: str) -> bool:
    return bool(
        re.search(
            r"-(?:small|thumb|thumbnail|preview)\.[a-z0-9]+$", _ieee_asset_url_path(url)
        )
    )


def _first_ieee_text(node: Tag, selectors: tuple[str, ...]) -> str:
    for selector in selectors:
        candidate = node.select_one(selector)
        if isinstance(candidate, Tag):
            text = normalize_text(candidate.get_text(" ", strip=True))
            if text:
                return text
    return ""


def _dedupe_ieee_urls(urls: list[str]) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for raw_url in urls:
        url = normalize_text(raw_url)
        if url and url not in seen:
            seen.add(url)
            deduped.append(url)
    return deduped


def _ieee_media_urls_from_attrs(
    node: Tag, source_url: str, *, selector: str, attr_name: str
) -> list[str]:
    urls: list[str] = []
    for tag in node.select(selector):
        if not isinstance(tag, Tag):
            continue
        absolute_url = _absolute_ieee_asset_url(
            normalize_text(str(tag.get(attr_name) or "")), source_url
        )
        if (
            absolute_url
            and _is_ieee_mediastore_url(absolute_url)
            and not _is_ignored_ieee_asset_url(absolute_url)
        ):
            urls.append(absolute_url)
    return _dedupe_ieee_urls(urls)


def _preferred_ieee_url(urls: list[str], *, prefer_large: bool) -> str:
    if prefer_large:
        for url in urls:
            if _looks_like_ieee_large_media_url(url):
                return url
    else:
        for url in urls:
            if _looks_like_ieee_small_media_url(url):
                return url
    return urls[0] if urls else ""


def _ieee_asset_from_figure_full_block(
    block: Tag, source_url: str
) -> dict[str, str] | None:
    class_names = {
        normalize_text(str(item)).lower() for item in (block.get("class") or [])
    }
    kind = "table" if "table" in class_names else "figure"
    href_urls = _ieee_media_urls_from_attrs(
        block,
        source_url,
        selector=":scope > .img-wrap > a, :scope > a",
        attr_name="href",
    )
    image_urls = _ieee_media_urls_from_attrs(
        block,
        source_url,
        selector=":scope > .img-wrap img, :scope > a > img, :scope > img",
        attr_name="src",
    )
    full_size_url = _preferred_ieee_url(
        href_urls, prefer_large=True
    ) or _preferred_ieee_url(image_urls, prefer_large=True)
    preview_url = _preferred_ieee_url(image_urls, prefer_large=False)
    url = full_size_url or preview_url
    if not url:
        return None
    title = _first_ieee_text(block, (".title",))
    caption = _first_ieee_text(block, (".figcaption", "figcaption"))
    image = block.find("img")
    alt_text = (
        normalize_text(str(image.get("alt") or "")) if isinstance(image, Tag) else ""
    )
    identity = re.fullmatch(r"fig(\d+[a-z]?)", str(block.get("id") or ""), re.I)
    if not caption and not title and identity:
        title = "Figure " + identity[1]
    caption = caption or title or alt_text
    asset = {
        "kind": kind,
        "anchor_key": source_selector(block),
        "heading": title
        or caption
        or alt_text
        or ("Table" if kind == "table" else "Figure"),
        "caption": caption,
        "url": url,
        "source_url": url,
        "section": "body",
        "render_state": "inline",
    }
    if preview_url:
        asset["preview_url"] = preview_url
    if full_size_url:
        asset["full_size_url"] = full_size_url
    return asset


def _extract_ieee_body_media_assets(
    article_html: str, source_url: str
) -> list[dict[str, str]]:
    soup = BeautifulSoup(article_html, choose_parser())
    assets: list[dict[str, str]] = []
    for block in soup.select("div.figure.figure-full"):
        if isinstance(block, Tag):
            asset = _ieee_asset_from_figure_full_block(block, source_url)
            if asset is not None:
                assets.append(asset)
    return assets


def _ieee_asset_has_ignored_url(asset: Mapping[str, Any]) -> bool:
    for field in (
        "url",
        "full_size_url",
        "preview_url",
        "original_url",
        "download_url",
        "source_url",
        "figure_page_url",
    ):
        value = normalize_text(str(asset.get(field) or ""))
        if value and _is_ignored_ieee_asset_url(value):
            return True
    return False


def _absolute_ieee_html_asset_fields(
    asset: dict[str, Any], source_url: str
) -> dict[str, Any]:
    for field in IEEE_ASSET_URL_FIELDS:
        value = normalize_text(str(asset.get(field) or ""))
        if value:
            asset[field] = _absolute_ieee_asset_url(value, source_url)
    return asset


def _normalize_ieee_html_assets(
    extracted_assets: list[dict[str, Any]],
    body_media_assets: list[dict[str, str]],
    source_url: str,
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for item in [*body_media_assets, *extracted_assets]:
        asset = _absolute_ieee_html_asset_fields(dict(item), source_url)
        if not _ieee_asset_has_ignored_url(asset):
            candidates.append(asset)
    return _dedupe_ieee_assets_by_priority(
        candidates, merge_fields=IEEE_ASSET_URL_FIELDS
    )


def _extract_ieee_html(
    html_text: str,
    source_url: str,
    *,
    metadata: Mapping[str, Any],
    context: RuntimeContext | None = None,
) -> IeeeHtmlExtraction:
    if _looks_like_ieee_block_page(
        html_text,
        context=context,
        source_url=source_url,
        doi=normalize_doi(str(metadata.get("doi") or "")),
    ):
        raise ProviderFailure(
            NO_RESULT,
            "IEEE dynamic HTML endpoint returned an access, challenge, or unable page.",
        )

    article = _find_ieee_article(html_text)
    if article is None:
        raise ProviderFailure(
            NO_RESULT, "IEEE dynamic HTML endpoint did not include #article."
        )
    from ..extraction.html.object_links import prepare_retained_object_links

    prepare_retained_object_links(article, source_url)
    mark_source_selectors(article)
    for obj in article.select("div.figure.figure-full"):
        obj["data-paper-fetch-source"] = source_selector(obj)
    for region in article.select("div.section, div.section_2"):
        region["data-paper-fetch-source"] = source_selector(region)
        region.name = "section"
    for heading in article.select("h2 > .header.article-hdr > h2"):
        # Some appendix titles use an empty outer h2 around the actual header.
        heading.parent.parent.unwrap()
    for heading in article.select(
        ".section_2 > .header.article-hdr > h2, .algorithm > .header.article-hdr > h2"
    ):
        heading.name = "h3"
    # TBME has a terminal acknowledgement paragraph after the numbered sections.
    for heading in article.select(":scope > section + h3"):
        paragraph = heading.find_next_sibling()
        if (
            paragraph is not None
            and paragraph.name == "p"
            and paragraph.find_next_sibling() is None
            and heading.get_text(" ", strip=True).casefold()
            in {"acknowledgment", "acknowledgments"}
        ):
            wrapper = Tag(
                name="section",
                attrs={
                    "data-paper-fetch-section-kind": "back_matter",
                    "data-paper-fetch-source": source_selector(heading),
                },
            )
            heading.wrap(wrapper)
            wrapper.append(paragraph.extract())
    for region in article.select("section[id]"):
        if re.fullmatch(r"app\d+[a-z]?", str(region["id"]), re.I):
            region["data-paper-fetch-section-kind"] = "back_matter"
    for kind, selector in (
        ("abstract", "section.abstract, #abstract, [role=doc-abstract]"),
        ("supplementary", IEEE_SUPPLEMENTARY_SCOPE),
        ("data_availability", "#data-availability, .data-availability"),
        ("code_availability", "#code-availability, .code-availability"),
    ):
        for region in article.select(selector):
            region["data-paper-fetch-section-kind"] = kind
    _clean_ieee_article(article)
    asset_html = str(article)
    _annotate_ieee_inline_media_blocks(article, source_url)
    for figure in article.select("figure"):
        # The semantic HTML variant may carry a caption without a media link.
        # Its descendants remain in the surrounding section, outside main-text evidence.
        figure["data-paper-fetch-section-kind"] = ""
        figure["data-paper-fetch-nonprose"] = "1"
    marker_counts = _ieee_marker_counts(article)
    body_evidence: list[Section] = []
    sections = render_source_sections(
        article, source_url=source_url, evidence=body_evidence
    )
    if not sections:
        raise ProviderFailure(
            NO_RESULT, "IEEE dynamic HTML endpoint returned an empty #article shell."
        )
    for section in sections:
        section.heading = normalize_inline_citation_markdown(section.heading)
        section.text = normalize_markdown_text(
            normalize_inline_citation_markdown(section.text)
        )
    funding = metadata.get("ieee_verified_funding") or {}
    agencies = [
        " ".join(filter(None, (agency.get("fundingName"), agency.get("grantNumber"))))
        for agency in funding.get("fundingAgency", [])
        if agency.get("fundingName")
    ]
    if agencies:
        sections.append(
            Section(
                "Funding",
                2,
                "back_matter",
                "\n\n".join(agencies),
                "ieee:fundingAgencies",
            )
        )
    body_sections = [s for s in sections if s.kind != "abstract"]
    markdown_text, payload = source_section_payload(sections, title=None)
    cleaned_html = str(article)
    extracted_assets = extract_scoped_html_assets(
        cleaned_html, source_url, asset_profile="body"
    )
    extracted_assets.extend(_extract_ieee_supplementary_assets(asset_html, source_url))
    extracted_assets = _normalize_ieee_html_assets(
        [dict(item) for item in extracted_assets],
        _extract_ieee_body_media_assets(asset_html, source_url),
        source_url,
    )
    return IeeeHtmlExtraction(
        html_text=cleaned_html,
        markdown_text=markdown_text,
        section_hints=payload["section_hints"],
        abstract_sections=payload["abstract_sections"],
        body_sections=body_sections,
        body_evidence=body_evidence,
        extracted_assets=[dict(item) for item in extracted_assets],
        marker_counts=marker_counts,
    )
