"""Science provider-owned browser-workflow rules."""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from copy import deepcopy
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from ..extraction.html.parsing import choose_parser
from ..extraction.markdown_render.sections import (
    render_retained_text_from_html,
    render_source_sections,
    source_selector,
)
from ..extraction.section_hints import normalize_section_hint_heading
from ..models.render import render_provider_preview
from ..quality.html_signals import (
    AAAS_DATALAYER_PATTERN,
)
from ..utils import dedupe_authors
from ._html_authors import (
    ATYPON_AUTHOR_COLLAPSE_UI_TEXT,
    ATYPON_AUTHOR_COUNT_PATTERN,
    ATYPON_AUTHOR_NOISE_TEXT,
    AuthorExtractionPipeline,
    AuthorStep,
    extract_property_authors,
    normalized_author_tokens,
)
from ._html_references import (
    NUMBERED_BIBLIOGRAPHY_SELECTORS,
    _reference_label,
    html_citation,
)
from ._science_sections import extract_source_markdown as extract_source_markdown
from ._script_json import extract_assignment_json

SCIENCE_AUTHOR_COUNT_PATTERN = ATYPON_AUTHOR_COUNT_PATTERN
SCIENCE_IGNORED_AUTHOR_TEXT = {
    *ATYPON_AUTHOR_NOISE_TEXT,
    *ATYPON_AUTHOR_COLLAPSE_UI_TEXT,
}


_REFERENCE_REGIONS = "#bibliography, [role='doc-bibliography'], .ref-list, section.article-section__references"
_REFERENCE_ENTRIES = (
    f":is({_REFERENCE_REGIONS}) :is({', '.join(NUMBERED_BIBLIOGRAPHY_SELECTORS)}), "
    ":is(section[data-title='References'], section[data-title='References and Notes']) "
    ":is(li[data-bib-id], li.ref, li:has(.mixed-citation, .ref-content, .citation-content))"
)
_REFERENCE_CONTROLS = ".external-links, .to-citation__wrapper, .citation-links"


def _reference_entries(scope: Tag) -> list[Tag]:
    matches = scope.select(_REFERENCE_ENTRIES)
    selected = {id(node) for node in matches}
    return [
        node for node in matches if not any(id(p) in selected for p in node.parents)
    ]


def _citation_contents(entry: Tag) -> list[Tag]:
    contents = entry.select(".citation-content")
    if contents or entry.css.match(".biblioentry, .citations, [data-has='label']"):
        return contents
    # The alternate numbered list exposes its citations as paragraphs.
    contents = entry.select(".mixed-citation, .ref-content")
    if contents:
        return contents
    paragraph = entry.find("p", recursive=False)
    return [paragraph] if paragraph else []


def _citation_text(content: Tag, source_url: str) -> str:
    clone = deepcopy(content)
    for control in clone.select(_REFERENCE_CONTROLS):
        if control.parent:
            control.decompose()
    return render_retained_text_from_html(clone, source_url=source_url)


def _reference_targets(entry: Tag, content: Tag) -> set[str]:
    owner = content.find_parent(class_="citations")
    return {
        str(node["id"])
        for node in (entry, owner)
        if node and re.fullmatch(r"R\d+", str(node.get("id") or ""))
    }


def _usable_reference_targets(nodes: Sequence[Tag]) -> set[str]:
    return {
        target
        for entry in nodes
        for content in _citation_contents(entry)
        if _citation_text(content, "")
        for target in _reference_targets(entry, content)
    }


_SCIENCE_REFERENCE_SNAPSHOT = r"""selector => {
    const candidates = Array.from(document.querySelectorAll(selector))
        .filter(node => !node.parentElement?.closest(selector));
    const bibliography = document.querySelector('#bibliography');
    const clamped = bibliography?.querySelector('#bibliography-collapsible-text[data-method="clamp"]');
    const controls = bibliography ? Array.from(bibliography.querySelectorAll('button, a')) : [];
    const pattern = /^(?:show|view|load)\s+(?:all|more|remaining)(?:\s+references)?(?:\s*\(\d+\))?$/i;
    const control = controls.findIndex(node => {
        // This toggle changes the height of a list already present in the DOM.
        if (clamped && node.matches('button[data-trigger="collapse"]') &&
            node.getAttribute('aria-controls') === clamped.id) return false;
        const style = getComputedStyle(node);
        return pattern.test((node.textContent || '').replace(/\s+/g, ' ').trim())
            && node.getClientRects().length > 0
            && style.visibility !== 'hidden' && style.visibility !== 'collapse'
            && !node.matches(':disabled') && node.getAttribute('aria-disabled') !== 'true';
    });
    return {
        reference_html: candidates.map(node => node.outerHTML).join(''),
        reference_ids: Array.from(document.querySelectorAll('#bibliography .citations[id]'), node => node.id)
            .concat(candidates.map(node => node.id).filter(value => /^R\d+$/.test(value))),
        cited: Array.from(document.querySelectorAll('a[role="doc-biblioref"], a[data-xml-rid]'), node =>
            node.getAttribute('data-xml-rid') || (node.getAttribute('href') || '').split('#').pop()
        ).filter(value => /^R\d+$/.test(value)),
        bibliography_present: Boolean(bibliography), control_index: control,
    };
}"""


def prepare_browser_page(
    page: Any,
    *,
    timeout_ms: int,
    cancel_check: Callable[[], None] | None = None,
) -> Mapping[str, Any]:
    """Wait for extractable references without expanding display-only lists."""
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

    started = time.monotonic()
    budget_ms = max(0, timeout_ms)
    deadline = started + budget_ms / 1000
    previous_fragment: str | None = None
    previous_available: set[str] = set()

    def snapshot() -> tuple[Mapping[str, Any], set[str], set[str], set[str]]:
        nonlocal previous_fragment, previous_available
        if cancel_check is not None:
            cancel_check()
        state = page.evaluate(_SCIENCE_REFERENCE_SNAPSHOT, _REFERENCE_ENTRIES)
        # Reuse the actual extractor's candidate/text rules, including noise-only
        # entries, instead of treating an early ID or linkout as a loaded citation.
        reference_html = state["reference_html"]
        if reference_html != previous_fragment:
            fragment = BeautifulSoup(
                '<div id="reference-snapshot">' + reference_html + "</div>",
                choose_parser(),
            )
            root = fragment.find(id="reference-snapshot")
            # These nodes were already selected in the real document. Do not
            # select them again after losing ancestors such as .ref-list or ol.
            previous_available = _usable_reference_targets(
                [node for node in root.children if isinstance(node, Tag)]
                if root is not None
                else []
            )
            previous_fragment = reference_html
        available = previous_available

        return state, set(state["reference_ids"]), available, set(state["cited"])

    state, before, available, cited = snapshot()
    extractable_before = len(available)
    ids = before
    scrolled = False
    timed_out = False
    while True:
        poll_started = time.monotonic()
        control_index = state["control_index"]
        if control_index < 0 and not cited - available:
            break
        remaining_ms = int(round((deadline - time.monotonic()) * 1000))
        if remaining_ms <= 0:
            timed_out = bool(cited - available or control_index >= 0)
            break
        if cancel_check is not None:
            cancel_check()
        if not scrolled and state["bibliography_present"]:
            scrolled = page.evaluate(
                """() => {
                    const bibliography = document.querySelector('#bibliography');
                    if (!bibliography) return false;
                    bibliography.scrollIntoView();
                    return true;
                }"""
            )
        remaining_ms = int(round((deadline - time.monotonic()) * 1000))
        if control_index >= 0 and remaining_ms > 0:
            with suppress(PlaywrightTimeoutError):
                page.locator("#bibliography").locator("button, a").nth(
                    control_index
                ).filter(
                    has_text=re.compile(
                        r"^(?:show|view|load)\s+(?:all|more|remaining)(?:\s+references)?(?:\s*\(\d+\))?$",
                        re.I,
                    )
                ).click(timeout=min(200, remaining_ms))
        remaining_ms = int(round((deadline - time.monotonic()) * 1000))
        poll_remaining_ms = 200 - int((time.monotonic() - poll_started) * 1000)
        if remaining_ms > 0 and poll_remaining_ms > 0:
            page.wait_for_timeout(min(poll_remaining_ms, remaining_ms))
        state, ids, available, cited = snapshot()
    return {
        "references_before": len(before),
        "references_after": len(ids),
        "extractable_references_before": extractable_before,
        "extractable_references_after": len(available),
        "empty_reference_ids": sorted(ids - available),
        "missing_reference_targets": sorted(cited - available),
        "preparation_budget_ms": budget_ms,
        "preparation_elapsed_ms": round((time.monotonic() - started) * 1000, 3),
        "timed_out": timed_out,
    }


def _load_aaas_datalayer(html_text: str) -> Mapping[str, Any] | None:
    payload = extract_assignment_json(html_text, AAAS_DATALAYER_PATTERN)
    return payload if isinstance(payload, Mapping) else None


def _extract_datalayer_authors(html_text: str) -> list[str]:
    payload = _load_aaas_datalayer(html_text)
    if payload is None:
        return []
    page = payload.get("page")
    if not isinstance(page, Mapping):
        return []
    page_info = page.get("pageInfo")
    if not isinstance(page_info, Mapping):
        return []
    return dedupe_authors(normalized_author_tokens(page_info.get("author")))


def _extract_dom_authors(html_text: str) -> list[str]:
    return extract_property_authors(
        html_text,
        selectors=".contributors [property='author']",
        ignored_text=SCIENCE_IGNORED_AUTHOR_TEXT,
        count_pattern=SCIENCE_AUTHOR_COUNT_PATTERN,
    )


_AUTHOR_PIPELINE = AuthorExtractionPipeline(
    AuthorStep("datalayer", _extract_datalayer_authors),
    AuthorStep("dom", _extract_dom_authors),
)


def extract_authors(html_text: str) -> list[str]:
    return _AUTHOR_PIPELINE(html_text)


def science_before_block_normalization(container: Tag) -> None:
    _promote_science_availability(container)


def science_classify_heading(heading: str) -> str | None:
    """AAAS labels include materials and combined data/code statements."""
    label = normalize_section_hint_heading(heading)
    if label in {
        "data availability",
        "data availability statement",
        "data and materials availability",
        "data and code availability",
        "data, code, and materials availability",
    }:
        return "data_availability"
    if label in {
        "code availability",
        "code availability statement",
        "software availability",
    }:
        return "code_availability"
    return None


def _promote_science_availability(container: Tag) -> None:
    """Retain explicitly labelled data/code/material statements through the next peer label."""
    factory = BeautifulSoup("", "html.parser")
    peer_labels = {
        "funding",
        "author contributions",
        "competing interests",
        "acknowledgments",
        "acknowledgements",
    }
    for acknowledgments in container.select(
        "section#acknowledgments, section#acknowledgements"
    ):
        for paragraph in list(acknowledgments.select('p, div[role="paragraph"]')):
            children = list(paragraph.contents)
            labels = []
            for index, node in enumerate(children):
                if not isinstance(node, Tag) or node.name not in {"b", "strong"}:
                    continue
                if any(
                    parent.has_attr("hidden")
                    or parent.get("aria-hidden") == "true"
                    or re.search(
                        r"(?:display\s*:\s*none|visibility\s*:\s*hidden)",
                        str(parent.get("style", "")),
                        re.I,
                    )
                    for parent in [node, *node.parents]
                    if isinstance(parent, Tag)
                ):
                    continue
                heading = node.get_text(" ", strip=True).rstrip(":").strip()
                kind = science_classify_heading(heading)
                if kind or heading.casefold() in peer_labels:
                    labels.append((index, heading, kind))
            for position, (index, heading, kind) in enumerate(labels):
                if kind is None:
                    continue
                stop = (
                    labels[position + 1][0]
                    if position + 1 < len(labels)
                    else len(children)
                )
                section = factory.new_tag(
                    "section",
                    attrs={
                        "class": kind.replace("_", "-"),
                        "data-paper-fetch-source": source_selector(children[index]),
                    },
                )
                heading_node = factory.new_tag("h2")
                heading_node["data-paper-fetch-source"] = section[
                    "data-paper-fetch-source"
                ]
                heading_node.string = heading
                if label_path := children[index].get("data-paper-fetch-path"):
                    heading_node["data-paper-fetch-path"] = label_path
                section.append(heading_node)
                retained = factory.new_tag("p")
                if paragraph_path := paragraph.get("data-paper-fetch-path"):
                    retained["data-paper-fetch-path"] = paragraph_path
                    retained["data-paper-fetch-statement"] = "1"
                children[index].replace_with(section)
                for child in children[index + 1 : stop]:
                    retained.append(child.extract())
                section.append(retained)
                # The inline declaration may be followed by another label or
                # independent prose in the same acknowledgement paragraph.
                paragraph.name = "div"


def _render_eletters(region: Tag, source_url: str) -> str:
    letters = []
    for comment in region.select(".eletters-comment"):
        description = comment.select_one(".eletters-comment__description")
        if description is None:
            continue
        body = render_provider_preview(
            render_source_sections(description, source_url=source_url)
        )
        if not body:
            continue
        title_field = comment.select_one(".eletters-comment__title")
        date_field = comment.select_one(".eletters-comment__date")
        title = render_retained_text_from_html(title_field) if title_field else ""
        date = render_retained_text_from_html(date_field) if date_field else ""
        authors = []
        for meta in comment.select(".eletters-comment__meta"):
            fields = [
                render_retained_text_from_html(field, source_url=source_url)
                for field in meta.select(
                    ".eletters-comment__user, .eletters-comment__user-data li"
                )
            ]
            if fields:
                authors.append("- " + " · ".join(fields))
        parts = [
            f"## {title}" if title else "## eLetter",
            date,
            "\n".join(authors),
            body,
        ]
        letters.append("\n\n".join(part for part in parts if part))
    if not letters:
        return ""
    link = urljoin(source_url, "#elettersSection")
    return f"# [eLetters](<{link}>)\n\n" + "\n\n".join(letters) + "\n"


def reference_payload(soup: Tag, source_url: str) -> dict[str, Any]:
    finalized: dict[str, Any] = {}
    # The forum has its own citations and contributors, independent of the paper.
    region = soup.select_one("#backmatter #elettersSection")
    if region is not None:
        letters = _render_eletters(region.extract(), source_url)
        if letters:
            finalized["eletters_markdown"] = letters
    available: set[str] = set()
    for index, entry in enumerate(_reference_entries(soup), start=1):
        parts = [
            part
            for part in _citation_contents(entry)
            if part.get_text(strip=True) or part.select_one("math, img, tex-math")
        ]
        if not parts:
            continue
        # A dropped leading h in a visible DOI is recoverable only when
        # this same citation supplies the complete Crossref destination.
        for part in parts:
            for link in part.select('a[href^="ttps://doi.org/10."]'):
                owner = link.find_parent(class_="citation")
                if (
                    owner
                    and (crossref := owner.select_one(".core-xlink-crossref > a[href]"))
                    and crossref["href"] == "h" + link["href"]
                ):
                    link["href"] = crossref["href"]
        record = html_citation(
            parts,
            source_url=source_url,
            identifiers=parts[0].find_parent(class_="citation") or entry,
            label=_reference_label(entry, fallback_index=index),
            controls=_REFERENCE_CONTROLS,
        )
        if not record:
            continue
        for content in parts:
            if content.get_text(strip=True):
                available.update(_reference_targets(entry, content))
        finalized.setdefault("references", []).append(record)
    cited = {
        str(node.get("data-xml-rid") or str(node.get("href") or "").split("#")[-1])
        for node in soup.select("a[role='doc-biblioref'], a[data-xml-rid]")
    }
    cited = {value for value in cited if re.fullmatch(r"R\d+", value)}
    missing = sorted(cited - available)
    if missing:
        finalized["quality_flags"] = [
            *finalized.get("quality_flags", []),
            "reference_targets_missing",
        ]
        finalized["warnings"] = [
            *finalized.get("warnings", []),
            "Science bibliography is incomplete; missing cited targets: "
            + ", ".join(missing),
        ]
        finalized["missing_reference_targets"] = missing

    return finalized
