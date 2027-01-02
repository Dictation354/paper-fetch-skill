"""IEEE Xplore HTML extraction and asset normalization."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from bs4 import NavigableString, Tag

from ..extraction.markdown_render.sections import (
    BodyEvidence,
    mark_source_selectors,
    render_source_sections,
    source_section_payload,
    source_selector,
)
from ..extraction.source_ledger import Resource, current_sources, editable_html
from ..models.schema import Section
from ..models.segments import Paragraph, SourceRef, Text
from ..publisher_identity import normalize_doi
from ..quality.html_availability import (
    FulltextAvailabilityDiagnostics,
    assess_html_fulltext_availability,
)
from ..reason_codes import NO_RESULT
from ..runtime import RuntimeContext
from ..source_snapshot import SourceInputs
from ..utils import normalize_text
from ._ieee_block_page import _looks_like_ieee_block_page
from ._ieee_supplementary import (
    IEEE_SUPPLEMENTARY_SCOPE,
    _ieee_tag_has_ignored_asset_url,
)
from ._ieee_url import (
    IEEE_MEDIASTORE_PATH_PREFIX,
    _absolute_ieee_asset_url,
    _ieee_asset_url_path,
)
from .base import ProviderFailure

IEEE_SECTION_MARKER_PATTERN = re.compile(
    r"^SECTION\s+([A-Z]+|\d+|Algorithm\s+\d+)([.:]?)$", flags=re.IGNORECASE
)


@dataclass(frozen=True)
class IeeeHtmlExtraction:
    html_text: str
    markdown_text: str
    semantic_losses: dict[str, Any]
    abstract_sections: list[Section]
    extracted_assets: list[dict[str, Any]]
    marker_counts: dict[str, int]
    body_sections: list[Section]
    availability: FulltextAvailabilityDiagnostics | None
    source_inputs: SourceInputs = field(repr=False, compare=False)


def _clean_ieee_article(article: Tag) -> None:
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
        block.name = "figure"
        if "table" in block.get("class", ()):
            block["data-paper-fetch-object-kind"] = "table"
        for caption in block.select(":scope > .figcaption"):
            caption.name = "figcaption"
            _mark_ieee_caption_tex(caption)
            if label := caption.select_one(":scope > .title"):
                block["data-paper-fetch-label"] = label.get_text(" ", strip=True)
                label.name = "strong"
                # A title often ends with a space. The following text can also
                # start with a line break, especially before a TeX expression.
                if label.string and not label.find():
                    label.string.replace_with(label.string.rstrip())
                following = label.next_sibling
                if following and not (
                    isinstance(following, str) and following[0].isspace()
                ):
                    label.insert_after(" ")
        for image in block.select(
            ":scope > .img-wrap > a > img, :scope > .img-wrap > img, :scope > a > img, :scope > img"
        ):
            anchor = image.parent if image.parent.name == "a" else None
            preview = _absolute_ieee_asset_url(str(image.get("src") or ""), source_url)
            target = (
                _absolute_ieee_asset_url(str(anchor.get("href") or ""), source_url)
                if anchor
                else ""
            )
            if not _ieee_asset_url_path(target).startswith(IEEE_MEDIASTORE_PATH_PREFIX):
                target = ""
            if not target and not preview:
                continue
            image["data-paper-fetch-inline-src"] = target or preview
            if preview:
                image["data-paper-fetch-original-url"] = preview
                image["data-paper-fetch-preview-url"] = preview
            if target:
                image["data-paper-fetch-full-size-url"] = target
                if anchor is not None and not anchor.get_text(strip=True):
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
            formula = Tag(
                name="tex-math",
                attrs={"data-paper-fetch-path": text.parent["data-paper-fetch-path"]},
            )
            formula.string = match[1]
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


def _extract_ieee_html(
    html_text: str,
    source_url: str,
    *,
    metadata: Mapping[str, Any],
    context: RuntimeContext | None = None,
    inputs: SourceInputs | None = None,
    route: str = "rest_html",
    response_status: int | None = None,
) -> IeeeHtmlExtraction:
    from ._ieee_metadata import index_landing_responses, landing_input

    if inputs is None and (active := current_sources.get()) is not None:
        # Provider.ensure_html_markdown already owns this extraction.
        return _read_ieee_html(
            html_text,
            source_url,
            metadata=metadata,
            context=context,
            inputs=SourceInputs(
                primary=active.resources["primary"].body, sources=active
            ),
        )
    inputs = inputs or SourceInputs(primary=html_text.encode())
    sources = inputs.sources
    if "landing.json" not in inputs.resources and metadata.get("raw_ieee_metadata"):
        inputs.add_json("landing.json", landing_input(metadata["raw_ieee_metadata"]))
    sources.add(
        Resource(
            "primary",
            "html",
            inputs.primary if inputs.primary is not None else html_text.encode(),
            source_url,
            request_url=inputs.parameters.get("requested_url", ""),
        )
    )
    index_landing_responses(inputs, str(metadata.get("landing_page_url") or source_url))
    with sources.extract("ieee", normalize_doi(str(metadata.get("doi") or "")), route):
        return _read_ieee_html(
            html_text,
            source_url,
            metadata=metadata,
            context=context,
            inputs=inputs,
            response_status=response_status,
        )


def _read_ieee_html(
    html_text: str,
    source_url: str,
    *,
    metadata: Mapping[str, Any],
    context: RuntimeContext | None,
    inputs: SourceInputs,
    response_status: int | None = None,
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

    document = editable_html(html_text)
    article = document.select_one("#article")
    if article is None:
        raise ProviderFailure(
            NO_RESULT, "IEEE dynamic HTML endpoint did not include #article."
        )
    from ..extraction.html.object_links import prepare_retained_object_links

    prepare_retained_object_links(article, source_url)
    mark_source_selectors(article)
    # Xplore can place a section heading and unsegmented column titles directly
    # inside a grid, before its first row. The string supplies no cell boundary.
    for table in article.select(":scope > table, :scope > .section > table"):
        row = table.select_one(":scope > tr:first-child, :scope > h1:first-child + tr")
        if not row:
            continue
        for prefix in reversed(list(row.previous_siblings)):
            if isinstance(prefix, Tag):
                table.insert_before(prefix.extract())
            elif type(prefix) is NavigableString and prefix.strip():
                paragraph = Tag(name="p")
                paragraph["data-paper-fetch-path"] = table["data-paper-fetch-path"]
                paragraph.append(prefix.extract())
                table.insert_before(paragraph)
    for obj in article.select("div.figure.figure-full"):
        obj["data-paper-fetch-source"] = source_selector(obj)
    for region in article.select("div.section, div.section_2, div.algorithm"):
        region["data-paper-fetch-source"] = source_selector(region)
        region.name = "section"
    for heading in article.select("h2 > .header.article-hdr > h2"):
        # Some appendix titles use an empty outer h2 around the actual header.
        heading.parent.parent.unwrap()
    for heading in article.select(
        ".section_2 > .header.article-hdr > h2, .algorithm > .header.article-hdr > h2"
    ):
        heading.name = "h3"
    for region in article.select("section[id]"):
        if re.fullmatch(r"app\d+[a-z]?", str(region["id"]), re.I):
            region["data-paper-fetch-section-kind"] = "back_matter"
    # Xplore places an appendix title and its numbered subsections side by side.
    for title in article.select(":scope > h1"):
        appendix = re.match(r"Appendix ([A-Z])\b", title.get_text(" ", strip=True))
        if not appendix:
            continue
        parent = None
        for part in title.find_next_siblings():
            subhead = part.select_one(":scope > .header.article-hdr > .kicker + h2")
            if (
                part.get("data-paper-fetch-section-kind") != "back_matter"
                or not subhead
                or not (marker := subhead.find_previous_sibling())
                or not re.fullmatch(
                    appendix[1] + r"\.\d+\.", marker.get_text(strip=True)
                )
            ):
                break
            subhead.insert(0, marker.get_text(strip=True) + " ")
            marker.decompose()
            if parent is None:
                parent = title.wrap(
                    Tag(
                        name="section",
                        attrs={"data-paper-fetch-section-kind": "back_matter"},
                    )
                )
            parent.append(part.extract())
    # Acknowledgments may close the article or immediately precede its appendix.
    for heading in article.select(":scope > section + h3"):
        paragraph = heading.find_next_sibling()
        if (
            paragraph is not None
            and paragraph.name == "p"
            and (
                (following := paragraph.find_next_sibling()) is None
                or following.get("data-paper-fetch-section-kind") == "back_matter"
            )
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
    for kind, selector in (
        ("abstract", "section.abstract, #abstract, [role=doc-abstract]"),
        ("supplementary", IEEE_SUPPLEMENTARY_SCOPE),
        ("data_availability", "#data-availability, .data-availability"),
        ("code_availability", "#code-availability, .code-availability"),
    ):
        for region in article.select(selector):
            region["data-paper-fetch-section-kind"] = kind
    _clean_ieee_article(article)
    _annotate_ieee_inline_media_blocks(article, source_url)
    for figure in article.select("figure"):
        # The semantic HTML variant may carry a caption without a media link.
        # Its descendants remain in the surrounding section, outside main-text evidence.
        figure["data-paper-fetch-section-kind"] = ""
        figure["data-paper-fetch-nonprose"] = "1"
    marker_counts = _ieee_marker_counts(article)
    body_evidence: list[BodyEvidence] = []
    sections = render_source_sections(
        article, source_url=source_url, evidence=body_evidence
    )
    if not sections:
        raise ProviderFailure(
            NO_RESULT, "IEEE dynamic HTML endpoint returned an empty #article shell."
        )
    sources = inputs.sources
    if sources.roots.get("subresources/landing.json"):
        if metadata.get("ieee_abstract_blocks") and not any(
            s.kind == "abstract" for s in sections
        ):
            sections.insert(
                0,
                Section(
                    "Abstract",
                    2,
                    "abstract",
                    source_selector="ieee:abstract",
                    segments=metadata["ieee_abstract_blocks"],
                ),
            )
        agencies = []
        for fund in metadata.get("funding") or ():
            if not getattr(fund, "source_selector", ""):
                continue
            key, _, path = fund.source_selector.partition("#")
            ref = SourceRef(key, path, "funding")
            content = [
                Text(SourceRef(key, path + "/fundingName", "funding"), fund.agency)
            ]
            content.extend(
                Text(SourceRef(key, path + "/grantNumber", "funding"), " " + award)
                for award in fund.award_numbers
            )
            agencies.append(Paragraph(ref, tuple(content)))
        if agencies:
            sections.append(
                Section(
                    "Funding",
                    2,
                    "back_matter",
                    source_selector="ieee:fundingAgencies",
                    segments=tuple(agencies),
                    source_order=len(sections),
                )
            )
    markdown_text, payload = source_section_payload(sections, title=None)
    availability = None
    if requested_url := inputs.parameters.get("requested_url"):
        # The API shell is not part of the reading column. Keep the cleaned
        # article in the editable document instead of reparsing its markup.
        article.extract()
        document.clear()
        document.append(article)
        availability = assess_html_fulltext_availability(
            markdown_text,
            metadata,
            provider="ieee",
            html_text=html_text,
            structure_dom=document,
            title=str(metadata.get("title") or ""),
            requested_url=requested_url,
            final_url=source_url,
            response_status=response_status,
            confirmed_body_sections=body_evidence,
        )
    return IeeeHtmlExtraction(
        html_text=str(article),
        markdown_text=markdown_text,
        semantic_losses=payload["semantic_losses"],
        abstract_sections=payload["abstract_sections"],
        body_sections=payload["body_sections"],
        availability=availability,
        source_inputs=inputs,
        extracted_assets=sources.ordered_asset_rows(),
        marker_counts=marker_counts,
    )
