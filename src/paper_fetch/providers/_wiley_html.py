"""Wiley provider-owned browser-workflow rules."""

from __future__ import annotations

import re
import time
import urllib.parse
from collections import Counter
from collections.abc import Callable
from copy import deepcopy
from dataclasses import asdict
from functools import partial
from typing import Any

from bs4 import BeautifulSoup, NavigableString, Tag

from ..common_patterns import HEADING_TAG_PATTERN
from ..extraction.html.assets import (
    extract_formula_assets as extract_generic_formula_assets,
)
from ..extraction.html.assets.assembly import (
    extract_scoped_html_assets as assemble_assets,
)
from ..extraction.html.formula_rules import (
    FORMULA_IMAGE_ATTRS,
    looks_like_formula_image,
)
from ..extraction.html.parsing import choose_parser
from ..extraction.html.provider_rules import provider_html_rules
from ..extraction.html.shared import (
    ContainerScoreKey,
    class_tokens,
    direct_child_tags,
    source_selector,
)
from ..utils import normalize_text
from ._html_authors import (
    ATYPON_AUTHOR_NOISE_TEXT,
    AuthorExtractionPipeline,
    AuthorStep,
    extract_jsonld_authors,
    extract_meta_authors,
    extract_selector_authors,
)
from ._reference_doi import reference_doi
from .browser_workflow.mathjax import restore_runtime_mathml

_DETAILS_PANE = '#pane-pcw-details[role="tabpanel"]'
_EMPTY_DETAILS = f"{_DETAILS_PANE}.empty:has(> div.contentTab:only-child:empty)"
_DETAILS_TAB = (
    'a.details-tab[role="tab"][href="#pane-pcw-details"]'
    '[aria-controls="pane-pcw-details"]:visible'
)


def complete_article(
    page: Any, *, deadline: float, cancel_check: Callable[[], None] | None = None
) -> str:
    """Load the article's lazy Information panel when its placeholder is present."""
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

    from .browser_runtime.navigation import call_browser_operation

    deadline = min(deadline, time.monotonic() + 3)
    operation = {"deadline": deadline, "cancel_check": cancel_check}
    try:
        if not call_browser_operation(
            page.locator(_EMPTY_DETAILS), "count", **operation
        ):
            return "no_placeholder"
        tab = page.locator(_DETAILS_TAB)
        if not call_browser_operation(tab, "count", **operation):
            return "no_visible_tab"
        remaining_ms = int((deadline - time.monotonic()) * 1000)
        if remaining_ms <= 0:
            return "timed_out"
        tab.first.click(timeout=remaining_ms)
        call_browser_operation(
            page.locator(f"{_DETAILS_PANE} > section.info-tab-wrapper"),
            "wait_for",
            state="attached",
            timeout=max(1, int((deadline - time.monotonic()) * 1000)),
            **operation,
        )
    except (TimeoutError, PlaywrightTimeoutError):
        if cancel_check is not None:
            cancel_check()
        return "timed_out"
    return "loaded"


def recover_document_mathml(
    html: str, *, response: Any, page: Any, source_url: str, doi: str, deadline: float
) -> str:
    """Match a lazy MathJax node only to its own main-document image pair."""
    from playwright.sync_api import Error as PlaywrightError

    from ..extraction.html.signals import detect_html_block
    from ..publisher_identity import normalize_doi
    from ..quality.access_boundary import confirmed_paywall, html_paywall_diagnostics
    from .browser_runtime.navigation import call_browser_operation

    if (
        "fallback__mathEquation" not in html
        or not doi
        or urllib.parse.urldefrag(getattr(response, "url", ""))[0]
        != urllib.parse.urldefrag(source_url)[0]
        or response.request.resource_type != "document"
        or response.request.frame is not page.main_frame
        or not response.request.is_navigation_request()
    ):
        return html

    def article_scope(soup):
        tag = soup.select_one('meta[name="citation_doi"][content]')
        if tag and normalize_doi(tag["content"]) == normalize_doi(doi):
            return _content_scope(soup)
        return None

    rendered = BeautifulSoup(html, choose_parser())
    scope = article_scope(rendered)
    if not scope:
        return html
    restore_runtime_mathml(scope)
    prepare_source_images(scope, source_url)
    targets = [
        n for n in scope.select("math[data-altimg]") if not n.get_text(strip=True)
    ]
    if not targets:
        return html
    try:
        raw = call_browser_operation(response, "body", deadline=deadline).decode(
            "utf-8"
        )
    except (PlaywrightError, TimeoutError, UnicodeDecodeError):
        return html
    document = BeautifulSoup(raw, choose_parser())
    original = article_scope(document)
    if (
        original is None
        or confirmed_paywall(
            html_paywall_diagnostics(
                raw, metadata={"doi": doi}, provider="wiley", source_url=source_url
            )
        )
        or detect_html_block(
            document.title.get_text() if document.title else "",
            document.get_text(" ", strip=True),
            200,
            include_paywall_text=False,
            html_text=raw,
        )
    ):
        return html
    from ..source_snapshot import browser_inputs

    if inputs := browser_inputs.get():
        inputs.primary = html.encode()
        inputs.resources["main-document.html"] = raw.encode()
    return _apply_document_mathml(html, rendered, scope, targets, original, source_url)


def apply_document_mathml(html: str, document: str, source_url: str, doi: str) -> str:
    from ..publisher_identity import normalize_doi

    rendered = BeautifulSoup(html, choose_parser())
    source = BeautifulSoup(document, choose_parser())
    for page in (rendered, source):
        tag = page.select_one('meta[name="citation_doi"][content]')
        if not tag or normalize_doi(tag["content"]) != normalize_doi(doi):
            return html
    scope = _content_scope(rendered)
    original = _content_scope(source)
    if not scope or not original:
        return html
    restore_runtime_mathml(scope)
    prepare_source_images(scope, source_url)
    targets = [
        n for n in scope.select("math[data-altimg]") if not n.get_text(strip=True)
    ]
    return _apply_document_mathml(html, rendered, scope, targets, original, source_url)


def _apply_document_mathml(html, rendered, scope, targets, original, source_url):
    prepare_source_images(original, source_url)
    candidates = original.select("math[data-altimg]")
    counts = Counter(n["data-altimg"] for n in candidates)
    positions = Counter(n["data-altimg"] for n in scope.select("math[data-altimg]"))
    originals = {n["data-altimg"]: n for n in candidates if n.get_text(strip=True)}
    recovered = 0
    for target in targets:
        url = target["data-altimg"]
        if counts[url] == positions[url] == 1 and url in originals:
            native = originals[url]
            native["data-paper-fetch-source"] = source_selector(target)
            target.replace_with(native.extract())
            recovered += 1
    return str(rendered) if recovered else html


def prepare_source_images(container: Any, source_url: str) -> None:
    """Bind official Wiley images before formula rendering or asset discovery."""
    for fallback in container.select(".fallback__mathEquation[data-altimg]"):
        value = str(fallback.get("data-altimg") or "")
        if value.startswith("/cms/asset/"):
            value = urllib.parse.urljoin(source_url, value)
            fallback["data-altimg"] = value
        # The fallback precedes native MathML or its rendered MathJax wrapper.
        # Bind only this adjacent pair; a paragraph may contain many formulas.
        sibling = fallback.next_sibling
        while isinstance(sibling, NavigableString) and not sibling.strip():
            sibling = sibling.next_sibling
        if not isinstance(sibling, Tag):
            continue
        if sibling.name == "math":
            math_nodes = [sibling]
        elif sibling.name == "mjx-container":
            math_nodes = sibling.find_all("math")
        else:
            continue
        if len(math_nodes) != 1 or not value or math_nodes[0].get("data-altimg"):
            continue
        math = math_nodes[0]
        location = str(math.get("location") or "")
        if location:
            location_name = urllib.parse.urlsplit(location).path.rsplit("/", 1)[-1]
            image_name = urllib.parse.urlsplit(value).path.rsplit("/", 1)[-1]
            if location_name != image_name:
                continue
        math["data-altimg"] = value
        math["data-paper-fetch-source"] = source_selector(fallback)
    for image in container.find_all("img"):
        if not looks_like_formula_image(image):
            continue
        for attr in FORMULA_IMAGE_ATTRS:
            value = str(image.get(attr) or "")
            if value.startswith("/cms/asset/"):
                image[attr] = urllib.parse.urljoin(source_url, value)


WILEY_AUTHOR_NOISE_TEXT = {
    *ATYPON_AUTHOR_NOISE_TEXT,
    "orcid",
    "search for more papers by this author",
}
WILEY_AUTHOR_SELECTOR_CANDIDATES = (
    ".loa-authors-trunc a.author-name",
    ".loa-authors-trunc p.author-name",
    ".accordion-tabbed a.author-name",
    ".accordion-tabbed p.author-name",
)
WILEY_JSONLD_ARTICLE_TYPES = frozenset({"article", "scholarlyarticle", "newsarticle"})
WILEY_SUPPORTING_SECTION_SELECTORS = (
    "section.article-section__supporting",
    "section[data-suppl]",
)
WILEY_SUPPLEMENTARY_DOWNLOAD_PATH_SEGMENT = "downloadsupplement"
WILEY_SUPPLEMENTARY_FILENAME_QUERY_KEYS = ("file", "filename", "attachment", "download")


def find_supporting_information_sections(container: Any) -> list[Any]:
    if not isinstance(container, Tag):
        return []

    sections = container.select(", ".join(WILEY_SUPPORTING_SECTION_SELECTORS))
    if sections:
        return sections
    return container.select(
        ".accordion__content[role=region][aria-labelledby=support-information-section]"
    )


def _node_author_text(node: Any) -> str:
    clone = deepcopy(node)
    for link in clone.find_all("a"):
        if link.get("data-test") in {"orcid-link", "author-search-link"} or (
            urllib.parse.urlsplit(str(link.get("href", ""))).hostname == "orcid.org"
            or (
                "moreInfoLink" in link.get("class", [])
                and normalize_text(link.get_text(" ", strip=True)).casefold()
                in WILEY_AUTHOR_NOISE_TEXT
            )
        ):
            link.decompose()
    return normalize_text(clone.get_text(" ", strip=True))


def _extract_jsonld_authors(html_text: str) -> list[str]:
    return extract_jsonld_authors(html_text, article_types=WILEY_JSONLD_ARTICLE_TYPES)


def _extract_dom_authors(html_text: str) -> list[str]:
    return extract_selector_authors(
        html_text,
        selectors=WILEY_AUTHOR_SELECTOR_CANDIDATES,
        ignored_text=WILEY_AUTHOR_NOISE_TEXT,
        node_text=_node_author_text,
        reject_email=True,
        reject_affiliation=True,
    )


_AUTHOR_PIPELINE = AuthorExtractionPipeline(
    AuthorStep("meta", partial(extract_meta_authors, keys={"citation_author"})),
    AuthorStep("jsonld", _extract_jsonld_authors),
    AuthorStep("dom", _extract_dom_authors),
)


def extract_authors(html_text: str) -> list[str]:
    return _AUTHOR_PIPELINE(html_text)


def wiley_before_block_normalization(container: Any) -> None:
    restore_runtime_mathml(container)

    for paragraph in container.select("div.paragraph-element"):
        paragraph["role"] = "paragraph"
    # Wiley calls numbered display layouts "inline-equation". Map that
    # publisher convention before the shared nearest-container classifier.
    for node in container.select("div.inline-equation"):
        if node.select_one(".inline-equation__label") is not None:
            node["class"] = [
                token for token in node.get("class", []) if token != "inline-equation"
            ] + ["display-equation"]


def _content_scope(soup):
    full = soup.select_one(".article-section__full, article [property~=articleBody]")
    if full is not None:
        return full.find_parent("article") or full
    return soup.select_one(".article__body, article > .article-section__content")


def extract_asset_html_scopes(root: Tag, *, source_url: str) -> tuple[str, str]:
    from ..extraction.html.shared import mark_asset_sources

    mark_asset_sources(root)
    scope = _content_scope(root) or root
    sections = find_supporting_information_sections(scope)
    supplementary_html = "\n".join(str(node) for node in sections)
    for node in sections:
        node.decompose()
    for node in scope.select(
        ".article-section__abstract, [role=doc-abstract], .article-section__references li[data-bib-id], [data-pb-dropzone='citedBy-dropzone']"
    ):
        node.decompose()
    return str(scope), supplementary_html


def refine_selected_container(node: Tag, score_key: ContainerScoreKey) -> Tag:
    article_candidates = [
        candidate
        for candidate in [node, *list(node.find_all("article"))]
        if normalize_text(getattr(candidate, "name", "")).lower() == "article"
    ]
    if not article_candidates:
        return node

    def has_direct_abstract_child(candidate: Any) -> bool:
        for child in direct_child_tags(candidate):
            tokens = class_tokens(child)
            if {"abstract-group", "metis-abstract"} <= tokens:
                return True
            if "article-section__abstract" in tokens:
                return True
            if child.select_one(".article-section__abstract") is not None:
                return True
        return False

    def has_direct_body_child(candidate: Any) -> bool:
        for child in direct_child_tags(candidate):
            if "article-section__full" in class_tokens(child):
                return True
        return False

    def candidate_key(candidate: Any) -> tuple[int, int, int, int, int, float]:
        has_direct_abstract = has_direct_abstract_child(candidate)
        has_direct_body = has_direct_body_child(candidate)
        return (
            1 if has_direct_abstract and has_direct_body else 0,
            1 if has_direct_abstract else 0,
            1 if has_direct_body else 0,
            1 if normalize_text(candidate.get("lang") or "") else 0,
            *score_key(candidate),
        )

    best_candidate = max(article_candidates, key=candidate_key)
    return (
        best_candidate if candidate_key(best_candidate) > candidate_key(node) else node
    )


def _take_references(scope, source_url):
    from ..extraction.markdown_render.sections import render_retained_text_from_html
    from ._html_references import _reference_doi, _reference_year

    references: list[dict[str, str | None]] = []
    for node in scope.select(".article-section__references li[data-bib-id]"):
        target = node.select_one(".extra-links .data-doi")
        hidden_doi = reference_doi(target.get_text(" ", strip=True)) if target else None
        for control in node.select(":scope > .bullet, :scope > .extra-links"):
            control.decompose()
        doi = _reference_doi(node) or hidden_doi
        raw = render_retained_text_from_html(node, source_url=source_url)
        if raw:
            references.append(
                dict(
                    label=f"{len(references) + 1}.",
                    raw=raw,
                    doi=doi,
                    year=_reference_year(node, raw),
                )
            )
            node.decompose()
    return references


def _prepare_source_objects(scope, source_url, losses):
    from ..extraction.markdown_render.sections import render_clean_text_from_html
    from ..markdown.images import render_markdown_image
    from .atypon_browser_workflow.formulas import (
        _normalize_display_formula_blocks,
        _normalize_inline_formula_image_nodes,
        _normalize_inline_math_nodes,
    )

    wiley_before_block_normalization(scope)
    prepare_source_images(scope, source_url)
    _normalize_display_formula_blocks(scope, losses)
    _normalize_inline_math_nodes(scope, losses)
    _normalize_inline_formula_image_nodes(scope, losses)
    for glossary in scope.select(".list-paired__title + .list-paired"):
        title = glossary.find_previous_sibling()
        group = title.wrap(Tag(name="section"))
        group.append(glossary.extract())
    # Wiley lays out paired glossary items in a table with a row heading in
    # every row. Preserve the first definition as a peer of the following ones.
    for pairs in scope.select(".list-paired > table > tbody:only-of-type"):
        rows = pairs.find_all("tr", recursive=False)
        if not rows or not all(
            row.select_one(":scope > th:first-child > li:only-child")
            and row.select_one(":scope > td:nth-child(2):last-child > li:only-child")
            for row in rows
        ):
            continue
        # Retain a caption or explanation beside the paired rows.
        pairs.parent["data-paper-fetch-nonprose"] = "1"
        pairs.parent.name = "div"
        pairs.name = "ul"
        for row in rows:
            row.name = "li"
            for cell in row.find_all(["th", "td"], recursive=False):
                for item in cell.find_all("li", recursive=False):
                    item.unwrap()
                if cell.name == "th":
                    cell.name = "strong"
                    cell.insert_after(" ")
                else:
                    cell.name = "span"
    for node in scope.select("figure.figure"):
        # The linked picture and the two viewer actions are presentation
        # of one figure. Caption descendants and adjacent nodes stay in place.
        label = node.select_one("figcaption .figure__title")
        heading = " ".join(label.stripped_strings) if label else ""
        heading = re.sub(r"^figure\b", "Figure", heading, flags=re.I).rstrip(".")
        for image in node.select("img.figure__image"):
            target = image.get("data-lg-src") or image.get("src")
            if target:
                block = Tag(name="p", attrs={"data-paper-fetch-markdown": "1"})
                block.string = render_markdown_image(
                    "figure",
                    heading or image.get("alt") or "Figure",
                    urllib.parse.urljoin(source_url, target),
                )
                image.replace_with(block)
                picture = block.find_parent("picture")
                if picture:
                    picture.unwrap()
                anchor = block.find_parent("a")
                if anchor:
                    anchor.unwrap()
        if label and heading:
            label.clear()
            label.string = heading + "."
        caption = node.select_one("figcaption .figure__caption-text")
        if label and caption and label.parent.find_next_sibling() is caption:
            header = label.parent
            if header.get_text(" ", strip=True) == label.get_text(" ", strip=True):
                caption.insert(0, " ")
                caption.insert(0, label.extract())
        node.name = "div"
        node["data-paper-fetch-nonprose"] = "1"
        if "article-section__inline-figure" in node.parent.get("class", ()):
            node.parent.name = "div"
    for caption in scope.select(
        ".article-table-content > header.article-table-caption"
    ):
        label = caption.select_one(".table-caption__label")
        if label:
            value = " ".join(label.stripped_strings)
            numbered = re.fullmatch(r"table\s+(\S+?)\.?", value, flags=re.I)
            if numbered:
                label.name = "strong"
                label.string = f"Table {numbered[1]}."
                label.insert_after(" ")
        text = render_clean_text_from_html(caption, collapse_prose_line_breaks=True)
        caption.name = "p"
        caption["data-paper-fetch-markdown"] = "1"
        caption.string = text


def _author_card_sections(article, source_url, article_sections):
    from ..extraction.markdown_render.sections import render_retained_text_from_html
    from ..models.schema import Section

    def credit_words(text: str) -> str:
        return " ".join(re.findall(r"\w+", text.casefold().replace("&", " and ")))

    contribution_sections = [
        credit_words(s.text)
        for s in article_sections
        if s.kind == "back_matter" and s.heading.casefold() == "author contributions"
    ]
    sections = []
    paired: dict[tuple[str, str, bool], tuple[Section, Counter[str]]] = {}
    for card in article.select(".article-citation .author-info"):
        author = card.select_one(":scope > .author-name")
        fields = card.select(
            ":scope > p:not(.author-name), :scope > ul a[href^='mailto:'], "
            ":scope > ul.sm-account a[href]:has(.icon-orcid)"
        )
        if not author or not fields:
            continue
        name = author.get_text(" ", strip=True)
        # This template repeats named CRediT statements in its author cards.
        # Compare the author's complete field with the delivered contribution section.
        if contribution_sections:
            distinct_fields = []
            for field in fields:
                label, separator, roles = field.get_text(" ", strip=True).partition(":")
                if (
                    field.name == "p"
                    and separator
                    and label.casefold() == "contribution"
                ):
                    credit = credit_words(name + " " + roles)
                    if any(
                        " " + credit + " " in " " + text + " "
                        for text in contribution_sections
                    ):
                        continue
                distinct_fields.append(field)
            fields = distinct_fields
        linked = {
            a["href"]
            for field in fields
            if field.name == "p"
            for a in field.select("a[href]")
        }
        parts = [
            render_retained_text_from_html(field, source_url=source_url)
            for field in fields
            if field.name != "a" or field["href"] not in linked
        ]
        panel = re.fullmatch(r"a(m?)(\d+)", str(card.get("id", "")))
        if panel:
            peer = paired.pop((panel[2], name, not bool(panel[1])), None)
            if peer is not None:
                section, counts = peer
                for part in parts:
                    if counts[part]:
                        counts[part] -= 1
                    else:
                        section.text += "\n\n" + part
                continue
        section = Section(
            "",
            2,
            "front_matter",
            "\n\n".join([f"**{name}**", *parts]),
            source_selector(card),
        )
        sections.append(section)
        if panel:
            paired[panel[2], name, bool(panel[1])] = section, Counter(parts)
    return sections


def extract_source_markdown(soup, source_url, *, title, metadata, html_text):
    from ..extraction.html.signals import HtmlExtractionFailure
    from ..extraction.markdown_render.sections import (
        mark_source_selectors,
        render_source_sections,
        source_section_payload,
    )
    from ..formula.validation import capture_formula_diagnostics
    from ..models.schema import Section, SemanticLosses
    from ..quality.html_availability import (
        assess_html_fulltext_availability,
        html_container_evidence,
        require_source_html_fulltext,
    )

    scope = _content_scope(soup)
    if scope is None:
        abstract = soup.select_one(".article-section__abstract")
        scope = abstract.parent if abstract else None
    if scope is None:
        raise HtmlExtractionFailure(
            "article_container_not_found",
            "Wiley article content container was not present.",
        )
    container = html_container_evidence(scope)
    has_body = (
        scope.select_one(".article-section__full, [property~=articleBody]") is not None
        or "article-section__full" in scope.get("class", ())
        or "article-section__content" in scope.get("class", ())
    )
    availability_dom = BeautifulSoup("", choose_parser())
    availability_dom.append(deepcopy(scope))
    mark_source_selectors(scope)
    # In the flat article-section__content template the leading abstract
    # and the article body share a parent. Only its first heading starts it.
    if "article-section__content" in scope.get("class", ()):
        first = scope.find(recursive=False)
        if (
            first
            and first.name == "h2"
            and first.get_text(strip=True).casefold() == "abstract"
        ):
            block = Tag(
                name="section",
                attrs={
                    "data-paper-fetch-section-kind": "abstract",
                    "data-paper-fetch-source": first["data-paper-fetch-source"],
                },
            )
            first.insert_before(block)
            for sibling in list(block.next_siblings):
                if (
                    isinstance(sibling, Tag)
                    and sibling is not first
                    and sibling.name in {"h1", "h2"}
                ):
                    break
                block.append(sibling.extract())
    for link in scope.select("a[href]"):
        if not link["href"].startswith("javascript:"):
            link["href"] = urllib.parse.urljoin(source_url, link["href"])
    document_title = scope.find("h1", recursive=False)
    if (
        scope.name == "article"
        and document_title
        and normalize_text(document_title.get_text(" ", strip=True)) == title
    ):
        document_title.decompose()
    references = _take_references(scope, source_url)
    for control in scope.select(
        "[data-pb-dropzone='citedBy-dropzone'], "
        ".article-section__abstract a.lang[data-lang-of], "
        "figcaption .figure-extra a.open-figure-link, figcaption .figure-extra a.ppt-figure-link, "
        ".article-section__supporting .support-info__table-wrapper > .disclaimer_text, "
        ".article-section__references .accordion__control[data-references] > .section__title, "
        ".article-section__references .accordion__control[data-references] > i.icon-section_arrow_d"
    ):
        control.decompose()

    for region in find_supporting_information_sections(scope):
        region["data-paper-fetch-section-kind"] = "supplementary"
    for selector, kind in (
        (".article-section__abstract, [role=doc-abstract]", "abstract"),
        (".article-section__references, .noteList-container", "back_matter"),
    ):
        for region in scope.select(selector):
            region["data-paper-fetch-section-kind"] = kind
    for section in scope.select(
        ".article-section__content, .article-section__sub-content"
    ):
        title_node = section.find(HEADING_TAG_PATTERN, recursive=False)
        if re.fullmatch(r".+-app-\d+", section.get("id", "")):
            section["data-paper-fetch-section-kind"] = "back_matter"
        elif title_node and "article-section__title" in title_node.get("class", ()):
            heading = " ".join(title_node.stripped_strings).casefold()
            if heading in {
                "data availability",
                "data availability statement",
                "code availability",
            }:
                section["data-paper-fetch-section-kind"] = (
                    "code_availability"
                    if heading.startswith("code")
                    else "data_availability"
                )
            elif heading in {
                "acknowledgments",
                "acknowledgements",
                "author contributions",
                "funding information",
                "conflict of interest",
                "conflict of interest statement",
                "ethics statement",
            }:
                section["data-paper-fetch-section-kind"] = "back_matter"

    losses = SemanticLosses()
    _prepare_source_objects(scope, source_url, losses)
    owner = scope.find_parent("article") or scope
    funding_panels = owner.select(
        "#pane-pcw-details .info-tab-wrapper > section.research-funding"
    )
    for panel in funding_panels:
        panel["data-paper-fetch-section-kind"] = "back_matter"
    evidence: list[Section] = []
    sections = render_source_sections(scope, source_url=source_url, evidence=evidence)
    sections[:0] = _author_card_sections(owner, source_url, sections)
    for panel in funding_panels:
        if not any(parent is scope for parent in panel.parents):
            sections.extend(render_source_sections(panel, source_url=source_url))
    markdown, payload = source_section_payload(sections, title=title)
    quality_metadata = dict(metadata or {})
    if payload["abstract_text"]:
        quality_metadata["abstract"] = payload["abstract_text"]
    diagnostics = assess_html_fulltext_availability(
        markdown,
        quality_metadata,
        provider="wiley",
        html_text=html_text,
        structure_dom=availability_dom,
        final_url=source_url,
        title=title,
        container_evidence=container,
        container_tag=scope.name,
        confirmed_body_sections=evidence if has_body else [],
    )
    capture_formula_diagnostics(losses, count_fallbacks=True)
    payload.update(
        container_tag=scope.name,
        container_selector=container.selector,
        container_scope=container.scope,
        container_synthetic=False,
        container_text_length=len(scope.get_text()),
        references=references,
        extracted_authors=extract_authors(html_text),
        keywords=[
            node["content"]
            for node in soup.select("meta[name=citation_keywords][content]")
        ],
        abstract_text=quality_metadata.get("abstract"),
        semantic_losses=asdict(losses),
        availability_diagnostics=diagnostics.to_dict(),
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload


def _wiley_supplementary_link_tokens(anchor: Any) -> tuple[str, ...]:
    href = normalize_text(str(anchor.get("href") or ""))
    if not href:
        return ()

    parsed = urllib.parse.urlsplit(href)
    tokens: list[str] = [urllib.parse.unquote(parsed.path)]
    for values in urllib.parse.parse_qs(parsed.query, keep_blank_values=True).values():
        tokens.extend(str(value) for value in values)
    anchor_text = normalize_text(anchor.get_text(" ", strip=True))
    if anchor_text:
        tokens.append(anchor_text)
    return tuple(
        token for token in (normalize_text(value) for value in tokens) if token
    )


def _wiley_supplementary_download_path_is_supported(path: str) -> bool:
    path_segments = [
        normalize_text(segment).lower()
        for segment in urllib.parse.unquote(path).split("/")
        if normalize_text(segment)
    ]
    return WILEY_SUPPLEMENTARY_DOWNLOAD_PATH_SEGMENT in path_segments


def _wiley_supplementary_filename_is_supported(filename: str) -> bool:
    lowered = normalize_text(filename).lower()
    if not lowered or lowered in {"true", "false", "1", "0"}:
        return False
    return bool(re.search(r"\bsup(?:p|pl|porting)?[-_]", lowered)) or "." in lowered


def _wiley_supplementary_anchor_is_supported(anchor: Any) -> bool:
    if not isinstance(anchor, Tag):
        return False

    href = normalize_text(str(anchor.get("href") or ""))
    if not href or href.startswith("#"):
        return False

    data_test = normalize_text(str(anchor.get("data-test") or "")).lower()
    data_track_action = normalize_text(
        str(anchor.get("data-track-action") or "")
    ).lower()
    if data_test == "supp-info-link" or data_track_action == "view supplementary info":
        return True

    parsed = urllib.parse.urlsplit(href)
    if _wiley_supplementary_download_path_is_supported(parsed.path):
        return True
    filename = _wiley_supplementary_filename(anchor)
    if _wiley_supplementary_filename_is_supported(filename):
        return True
    return any(
        "sup-" in token.lower() for token in _wiley_supplementary_link_tokens(anchor)
    )


def _wiley_filename_from_query_value(value: str) -> str:
    candidate = normalize_text(str(value or ""))
    if not _wiley_supplementary_filename_is_supported(candidate):
        return ""
    return candidate.rsplit("/", 1)[-1]


def _wiley_supplementary_filename(anchor: Any) -> str:
    href = normalize_text(str(anchor.get("href") or ""))
    if not href:
        return ""

    parsed = urllib.parse.urlsplit(href)
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    for key in WILEY_SUPPLEMENTARY_FILENAME_QUERY_KEYS:
        for value in query.get(key, []):
            candidate = _wiley_filename_from_query_value(str(value or ""))
            if candidate:
                return candidate
    path = normalize_text(parsed.path)
    if not path or _wiley_supplementary_download_path_is_supported(path):
        return ""
    filename = urllib.parse.unquote(path).rsplit("/", 1)[-1]
    return filename if _wiley_supplementary_filename_is_supported(filename) else ""


def extract_supplementary_assets(
    html_text: str, source_url: str
) -> list[dict[str, str]]:

    soup = BeautifulSoup(html_text, choose_parser())
    assets = []
    for anchor in soup.find_all("a", href=True):
        if not isinstance(anchor, Tag):
            continue
        if not _wiley_supplementary_anchor_is_supported(anchor):
            continue

        href = normalize_text(str(anchor.get("href") or ""))
        absolute_href = urllib.parse.urljoin(source_url, href)
        if not absolute_href:
            continue

        filename_hint = _wiley_supplementary_filename(anchor)
        heading = (
            normalize_text(anchor.get_text(" ", strip=True))
            or filename_hint
            or "Supporting Information"
        )
        asset = {
            "kind": "supplementary",
            "heading": heading,
            "caption": "",
            "section": "supplementary",
            "url": absolute_href,
            "source_href": href,
            "source_page_url": source_url,
            "anchor_key": source_selector(anchor),
            **(
                {"source_control_selector": str(anchor["data-paper-fetch-source"])}
                if anchor.get("data-paper-fetch-source")
                else {}
            ),
        }
        if filename_hint:
            asset["filename_hint"] = filename_hint
        assets.append(asset)
    return assets


def extract_formula_assets(html_text: str, source_url: str) -> list[dict[str, str]]:
    soup = BeautifulSoup(html_text, choose_parser())
    restore_runtime_mathml(soup)
    prepare_source_images(soup, source_url)
    # Legacy Wiley prose identifies bare equation images with an official
    # media URN. Require the same article and equation key in the asset name.
    for image in soup.select('img[alt^="urn:x-wiley:"][src]'):
        identifier = re.fullmatch(
            r"urn:x-wiley:[^:]+:media:([^:]+):(\1-math-\d+)", image["alt"]
        )
        url = urllib.parse.urlsplit(image["src"])
        if (
            identifier
            and url.hostname == urllib.parse.urlsplit(source_url).hostname
            and url.path.startswith("/cms/asset/")
            and url.path.rsplit("/", 1)[-1].rsplit(".", 1)[0] == identifier[2]
        ):
            image["class"] = [*image.get("class", []), "inline-formula"]
    return extract_generic_formula_assets(
        str(soup),
        source_url,
        noise_profile=provider_html_rules("wiley").noise_profile,
    )


def extract_scoped_html_assets(
    body_html_text: str,
    source_url: str,
    *,
    asset_profile,
    supplementary_html_text: str | None = None,
) -> list[dict[str, str]]:
    return assemble_assets(
        body_html_text,
        source_url,
        asset_profile=asset_profile,
        supplementary_html_text=supplementary_html_text or "",
        formula_extractor=extract_formula_assets,
        supplementary_extractor=extract_supplementary_assets,
    )
