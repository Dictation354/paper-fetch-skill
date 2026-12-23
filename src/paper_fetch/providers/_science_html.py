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

from ..extraction.html.object_links import resolve_retained_object_links
from ..extraction.html.parsing import choose_parser
from ..extraction.html.tables import render_table_markdown
from ..extraction.markdown_render.sections import (
    render_retained_text_from_html,
    render_source_sections,
    source_selector,
)
from ..extraction.section_hints import normalize_section_hint_heading
from ..models.render import render_section
from ..quality.html_signals import (
    AAAS_DATALAYER_PATTERN,
    SCIENCE_SIGNAL_SET,
    evaluate_datalayer_blocking_signals,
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
    _reference_doi,
    _reference_label,
    _reference_year,
)
from ._science_sections import extract_source_markdown as extract_source_markdown
from ._script_json import extract_assignment_json
from .atypon_browser_workflow.asset_scopes import (
    extract_scoped_html_assets,
)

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
    const controls = bibliography ? Array.from(bibliography.querySelectorAll('button, a')) : [];
    const pattern = /^(?:show|view|load)\s+(?:all|more|remaining)(?:\s+references)?(?:\s*\(\d+\))?$/i;
    const control = controls.findIndex(node => {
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
    """Wait for extractable references and expand only visible publisher controls."""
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


def blocking_fallback_signals(html_text: str) -> list[str]:
    return evaluate_datalayer_blocking_signals(html_text, SCIENCE_SIGNAL_SET)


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
    _normalize_science_table_row_groups(container)


def _normalize_science_table_row_groups(container: Tag) -> None:
    """Single-sample-derived structural rule, limited to Science HTML tables.

    Clamp spans to their source row group and collapse only the existing model
    statistics / single-cell covariate continuation shape, in source order.
    """
    for group in container.select("table > thead, table > tbody, table > tfoot"):
        rows = group.find_all("tr", recursive=False)
        for index, row in enumerate(rows):
            for cell in row.find_all(["th", "td"], recursive=False):
                span_text = str(cell.get("rowspan", "1"))
                if span_text.isdecimal() and int(span_text) > len(rows) - index:
                    cell["rowspan"] = str(len(rows) - index)
        # Model statistics span physical continuation lines of a single
        # covariate list. Collapse only that shape, keeping the source order.
        if group.name != "tbody":
            continue
        for index, row in enumerate(rows):
            cells = row.find_all(["th", "td"], recursive=False)
            if len(cells) < 2:
                continue
            spans = [int(str(cell.get("rowspan", "1"))) for cell in cells[:-1]]
            span = spans[0]
            if span <= 1 or any(value != span for value in spans):
                continue
            continuation = rows[index + 1 : index + span]
            tails = [
                part.find_all(["th", "td"], recursive=False) for part in continuation
            ]
            if any(len(part) != 1 or part[0].has_attr("rowspan") for part in tails):
                continue
            for part in tails:
                previous = cells[-1].get_text().rstrip()
                if not previous.endswith(("*", "/", "−", "-", "+")):
                    cells[-1].append(" ")
                for child in list(part[0].contents):
                    cells[-1].append(child.extract())
            for cell in cells[:-1]:
                cell.attrs.pop("rowspan", None)
            cells[-1].smooth()
            for part in continuation:
                part.decompose()


def render_table_with_missing_trailing_cells(
    node: Tag, *, label: str, caption: str
) -> str | None:
    """Preserve browser column positions for unspanned, short source rows."""
    table = node if node.name == "table" else node.find("table")
    if not isinstance(table, Tag) or table.find("table") is not None:
        return None
    rows = table.find_all("tr")
    if not rows or table.find("tfoot") is not None:
        return None
    thead = table.find("thead")
    if isinstance(thead, Tag) and len(thead.find_all("tr")) != 1:
        return None
    cells = [row.find_all(["th", "td"], recursive=False) for row in rows]
    if not cells[0] or not all(cell.name == "th" for cell in cells[0]):
        return None
    width = len(cells[0])
    if any(
        str(cell.get(attr, "1")) != "1"
        for row in cells
        for cell in row
        for attr in ("rowspan", "colspan")
    ) or any(not row or len(row) > width for row in cells[1:]):
        return None
    missing = [
        (index, len(row)) for index, row in enumerate(cells[1:], 1) if len(row) < width
    ]
    if not missing:
        return None
    clone = deepcopy(node)
    cloned_table = clone if clone.name == "table" else clone.find("table")
    cloned_rows = cloned_table.find_all("tr")
    for index, count in missing:
        for _ in range(width - count):
            cloned_rows[index].append(Tag(name="td"))
    rendered = render_table_markdown(clone, label=label, caption=caption)
    notes = [
        f"Source table note: data row {index} supplies {count} of {width} cells; missing trailing cells are left blank."
        for index, count in missing
    ]
    return rendered + "\n\n" + "\n".join(notes)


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
                section.append(heading_node)
                retained = factory.new_tag("p")
                children[index].replace_with(section)
                for child in children[index + 1 : stop]:
                    retained.append(child.extract())
                section.append(retained)
                # The inline declaration may be followed by another label or
                # independent prose in the same acknowledgement paragraph.
                paragraph.name = "div"


def extract_asset_html_scopes(root: Tag, *, source_url: str) -> tuple[str, str]:
    from ..extraction.html.shared import mark_asset_sources
    from ._science_sections import ABSTRACT, BODY, UI

    mark_asset_sources(root)
    scope = root.select_one('[data-core-wrapper="content"]') or root
    supplements = scope.select(
        "section.core-supplementary-materials, section#supplementary-materials"
    )
    supplementary = "\n".join(str(node.extract()) for node in supplements)
    for component in scope.select(UI):
        if component.parent:
            component.decompose()
    roots = scope.select(f"{BODY}, {ABSTRACT}, article > figure, :scope > figure")
    if scope.css.match(BODY):
        roots = [scope]
    selected = {id(root) for root in roots}
    return "\n".join(
        str(root)
        for root in roots
        if not any(id(parent) in selected for parent in root.parents)
    ), supplementary


def _render_eletters(region: Tag, source_url: str) -> str:
    letters = []
    for comment in region.select(".eletters-comment"):
        description = comment.select_one(".eletters-comment__description")
        if description is None:
            continue
        body = "\n\n".join(
            render_section(section)
            for section in render_source_sections(description, source_url=source_url)
        )
        if not body:
            continue
        title = render_retained_text_from_html(
            comment.select_one(".eletters-comment__title")
        )
        date = render_retained_text_from_html(
            comment.select_one(".eletters-comment__date")
        )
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


def finalize_extraction(
    html_text: str,
    source_url: str,
    markdown_text: str,
    extraction: Mapping[str, Any],
    *,
    metadata: Mapping[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    del metadata
    soup = BeautifulSoup(html_text, choose_parser())
    finalized = dict(extraction)
    # The forum has its own citations and contributors, independent of the paper.
    region = soup.select_one("#backmatter #elettersSection")
    if region is not None:
        letters = _render_eletters(region.extract(), source_url)
        if letters:
            finalized["eletters_markdown"] = letters
    available: set[str] = set()
    for index, entry in enumerate(_reference_entries(soup), start=1):
        parts = []
        for content in _citation_contents(entry):
            raw = _citation_text(content, source_url)
            if raw:
                parts.append((content, raw))
                available.update(_reference_targets(entry, content))
        if not parts:
            continue
        first, first_text = parts[0]
        doi = _reference_doi(first)
        links = first.find_next_sibling()
        if not doi and links and links.css.match(_REFERENCE_CONTROLS):
            doi = _reference_doi(links, include_text=False)
        finalized.setdefault("references", []).append(
            {
                "label": _reference_label(entry, fallback_index=index),
                "raw": "\n\n".join(text for _, text in parts),
                "doi": doi,
                "year": _reference_year(first, first_text),
            }
        )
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

    reference_targets = {
        str(node["id"]): str(node["id"]) for node in soup.select(".citations[id]")
    }
    markdown_text = resolve_retained_object_links(
        markdown_text, source_url, reference_targets
    )
    return markdown_text, finalized


def scoped_asset_extractor(*args: Any, **kwargs: Any) -> list[dict[str, str]]:
    return extract_scoped_html_assets(*args, **kwargs)
