"""Taylor & Francis Online provider-owned Atypon extraction rules."""

from __future__ import annotations

import csv
import io
import json
import re
import time
from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import asdict
from functools import partial
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup, NavigableString, Tag

from ..extraction.html import assets as html_assets
from ..extraction.html.assets.figures import _figure_assets_from_soup_node
from ..extraction.html.assets.supplementary import _supplementary_asset_from_anchor
from ..extraction.html.parsing import choose_parser
from ..extraction.html.signals import HtmlExtractionFailure, detect_html_block
from ..extraction.markdown_render.formulas import (
    html_formula_latex_from_node,
    render_inline_latex_markdown,
)
from ..formula.validation import capture_formula_diagnostics
from ..models import Section, SemanticLosses, normalize_markdown_text
from ..provider_catalog import host_matches_domain
from ..quality.html_availability import (
    HtmlQualityAssessor,
    require_source_html_fulltext,
)
from ..reason_codes import OFFICIAL_FULL_SIZE_NOT_EXPOSED
from ..utils import normalize_text
from ._html_authors import (
    AuthorExtractionPipeline,
    AuthorStep,
    extract_jsonld_authors,
    extract_meta_authors,
)
from ._html_references import _clean_reference_text, _reference_doi, _reference_year
from ._html_section_markdown import (
    _render_html_list,
    mark_source_selectors,
    render_retained_text_from_html,
    render_source_sections,
    render_source_table_cell,
    source_section_payload,
    source_selector,
)
from ._reference_doi import reference_doi
from ._script_json import extract_assignment_json
from .atypon_browser_workflow.formulas import (
    _normalize_display_formula_blocks,
    _normalize_inline_formula_image_nodes,
    _normalize_inline_math_nodes,
    _structured_latex_from_math_node,
)
from .browser_runtime.navigation import navigator_for, recover_get_result

TANDF_JSONLD_ARTICLE_TYPES = frozenset({"article", "scholarlyarticle"})
# SITE_UI_COPY_REGRESSION_MARKER: Taylor & Francis article chrome selectors are
# owned by the provider cleanup policy and locked by provider fixture tests.
# STRUCTURAL_UI_COPY_HOOK: cleanup applies only inside T&F article HTML.
TANDF_DOM_CHROME_SELECTORS = (
    ".article-metrics",
    ".articleMetrics",
    ".article-tools",
    ".articleTool",
    ".article-toolbar",
    ".article-navigation",
    ".ArticleMetrics",
    ".citation-tools",
    ".citationTools",
    ".download-citation",
    ".relatedContent",
    ".recommendations",
    ".rightsLink",
    ".share-tools",
    ".toc-widget",
    ".sticky-nav",
    "[data-module-name='relatedArticles']",
    "script",
    "style",
    "#mathJaxToggle",
    "#embedded-pdf-target",
    ".pb-dropzone",
    ".figureView .show-full-size",
    ".figureView .long-desc button.show-more",
    ".tableView .tableDownloadOption",
    ".supplemental-material-container .figshare_widget.share_widget:empty",
    ".needAccess",
)
TANDF_SUPPLEMENTARY_TEXT_TOKENS = (
    "supplementary material",
    "supplemental material",
    "supplementary data",
    "supplemental data",
    "supporting information",
)
TANDF_SITE_RULE_OVERRIDES = {
    "candidate_selectors": [
        "#itemFullTextId",
        "#html_fulltext",
        ".hlFld-Fulltext",
        ".articleSection",
        ".article-body",
        ".article-content",
        "article",
    ],
    "remove_selectors": list(TANDF_DOM_CHROME_SELECTORS),
}


def _extract_jsonld_authors(html_text: str) -> list[str]:
    return extract_jsonld_authors(
        html_text,
        article_types=TANDF_JSONLD_ARTICLE_TYPES,
    )


_AUTHOR_PIPELINE = AuthorExtractionPipeline(
    AuthorStep(
        "meta",
        partial(extract_meta_authors, keys={"citation_author", "dc.creator"}),
    ),
    AuthorStep("jsonld", _extract_jsonld_authors),
)

_TANDF_TABLE_DOWNLOAD_SELECTOR = (
    '.tableDownloadOption[id$="-table-wrapper"] '
    'a[href*="/action/downloadTable"][href*="downloadType=CSV"]'
)
_TANDF_TABLE_BATCH_SIZE = 24
_TANDF_MAX_TABLE_ROWS = 1_000
_TANDF_MAX_TABLE_COLUMNS = 100
_TANDF_MAX_TABLE_CSV_CHARS = 2_000_000
_TANDF_TABLE_FETCH_MS = 2_000
_TANDF_TABLE_FETCH_CONCURRENCY = 4
_TANDF_READ_EMBEDDED_TABLES_SCRIPT = r"""
({ start, batchSize, maxRows, maxColumns, maxChars }) => {
  const source = window.tandf && window.tandf.tfviewerdata;
  const entries = source && Array.isArray(source.tables) ? source.tables : [];
  const tables = [];
  entries.slice(start, start + batchSize).forEach((entry) => {
    const tableId = entry && typeof entry.id === "string" ? entry.id : "";
    const content = entry && typeof entry.content === "string" ? entry.content : "";
    if (!/^[A-Za-z0-9_-]+$/.test(tableId) || !content || content.length > maxChars) {
      return;
    }
    const documentFragment = new DOMParser().parseFromString(content, "text/html");
    const table = documentFragment.querySelector("table");
    if (!table) {
      return;
    }
    table.querySelectorAll(".ref-lnk .off-screen").forEach((label) => label.remove());
    const rows = Array.from(table.querySelectorAll("tr"))
      .slice(0, maxRows)
      .map((row) => Array.from(row.querySelectorAll(":scope > th, :scope > td"))
        .slice(0, maxColumns)
        .map((cell) => (cell.textContent || "").replace(/\s+/g, " ").trim()))
      .filter((row) => row.some(Boolean));
    if (!rows.length) {
      return;
    }
    const caption = table.querySelector("caption");
    tables.push({
      tableId,
      caption: caption ? (caption.textContent || "").replace(/\s+/g, " ").trim() : "",
      rows,
    });
  });
  return {
    total: entries.length,
    tables,
  };
}
"""
_TANDF_FETCH_TABLE_CSV_BATCH_SCRIPT = """
async ({ entries, perTableTimeoutMs, totalTimeoutMs, concurrency }) => {
  const startedAt = performance.now();
  const deadline = startedAt + Math.max(1, totalTimeoutMs);
  const results = new Array(entries.length);
  let cursor = 0;

  const fetchOne = async (entry, index) => {
    let targetUrl;
    try {
      targetUrl = new URL(entry.href, window.location.href);
    } catch (error) {
      return { index, tableId: entry.tableId, ok: false, error: "invalid_url" };
    }
    if (targetUrl.origin !== window.location.origin) {
      return { index, tableId: entry.tableId, ok: false, error: "cross_origin" };
    }
    const remainingMs = Math.floor(deadline - performance.now());
    if (remainingMs <= 0) {
      return { index, tableId: entry.tableId, ok: false, error: "total_timeout" };
    }
    const timeoutMs = Math.max(1, Math.min(perTableTimeoutMs, remainingMs));
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const response = await fetch(targetUrl.href, {
        credentials: "same-origin",
        headers: { Accept: "text/csv" },
        signal: controller.signal,
      });
      const controls = document.getElementById(`${entry.tableId}-table-wrapper`);
      const target = controls ? controls.closest(".tableView") : null;
      const caption = target ? target.querySelector(".captionText") : null;
      return {
        index,
        tableId: entry.tableId,
        ok: response.ok,
        status: response.status,
        contentType: response.headers.get("content-type") || "",
        headers: {'cf-mitigated': response.headers.get('cf-mitigated') || ''},
        text: await response.text(),
        caption: caption ? (() => {
          const copy = caption.cloneNode(true);
          copy.querySelectorAll(".ref-lnk .off-screen").forEach((label) => label.remove());
          return copy.textContent || "";
        })() : "",
      };
    } catch (error) {
      return {
        index,
        tableId: entry.tableId,
        ok: false,
        status: 0,
        error: error && error.name ? error.name : "fetch_failed",
      };
    } finally {
      clearTimeout(timer);
    }
  };

  const worker = async () => {
    while (true) {
      const index = cursor++;
      if (index >= entries.length) {
        return;
      }
      results[index] = await fetchOne(entries[index], index);
    }
  };
  const workerCount = Math.min(Math.max(1, concurrency), entries.length || 1);
  await Promise.all(Array.from({ length: workerCount }, () => worker()));
  return {
    results,
    timedOut: performance.now() >= deadline,
    concurrency: workerCount,
  };
}
"""
_TANDF_INJECT_TABLE_SCRIPT = """
({ tableId, caption, rows }) => {
  const controls = document.getElementById(`${tableId}-table-wrapper`);
  const target = controls ? controls.closest(".tableView") : null;
  if (!target || !Array.isArray(rows) || rows.length === 0) {
    return false;
  }
  const existing = target.querySelector(
    `table[data-paper-fetch-hydrated-table="${tableId}"]`
  );
  if (existing) {
    return true;
  }
  const table = document.createElement("table");
  table.className = "topbot";
  table.setAttribute("data-paper-fetch-hydrated-table", tableId);
  if (caption) {
    const captionNode = document.createElement("caption");
    captionNode.textContent = caption;
    table.appendChild(captionNode);
  }
  const thead = document.createElement("thead");
  const tbody = document.createElement("tbody");
  rows.forEach((row, rowIndex) => {
    const tr = document.createElement("tr");
    row.forEach((value) => {
      const cell = document.createElement(rowIndex === 0 ? "th" : "td");
      cell.textContent = value == null ? "" : String(value);
      tr.appendChild(cell);
    });
    (rowIndex === 0 ? thead : tbody).appendChild(tr);
  });
  table.appendChild(thead);
  table.appendChild(tbody);
  target.appendChild(table);
  return true;
}
"""


def _tandf_document_root(node: Tag) -> Tag:
    root = node
    while isinstance(root.parent, Tag):
        root = root.parent
    return root


def _tandf_viewer_payload(root: Tag) -> Mapping[str, Any]:
    for script in root.find_all("script"):
        script_text = script.string if script.string is not None else script.get_text()
        if "tandf.tfviewerdata" not in script_text:
            continue
        candidate = extract_assignment_json(script_text, "tandf.tfviewerdata")
        if isinstance(candidate, Mapping):
            return candidate
    return {}


def _hydrate_tandf_figure_originals(selected: Tag, root: Tag) -> int:
    """Associate popup originals with body figures before scripts are removed."""

    entries = _tandf_viewer_payload(root).get("figures")
    if not isinstance(entries, list):
        return 0
    originals: dict[str, set[str]] = {}
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        figure_id = entry.get("id")
        content = entry.get("content")
        if (
            not isinstance(figure_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]+", figure_id)
            or not isinstance(content, str)
            or len(content) > _TANDF_MAX_TABLE_CSV_CHARS
        ):
            continue
        fragment = BeautifulSoup(content, choose_parser())
        images = fragment.select("img[src]")
        if len(images) != 1:
            continue
        try:
            original = urljoin("https://www.tandfonline.com", str(images[0]["src"]))
            parsed = urlparse(original)
        except ValueError:
            continue
        if (
            parsed.scheme != "https"
            or not host_matches_domain(parsed.hostname, "tandfonline.com")
            or not parsed.path.startswith("/cms/asset/")
            or parsed.username is not None
            or parsed.password is not None
        ):
            continue
        originals.setdefault(figure_id, set()).add(original)
    hydrated = 0
    for figure in selected.select(".figureView"):
        ids = {
            str(control.get("data-id"))
            for control in figure.select(
                ':scope > a[data-popup-event-type="fig"][data-id]:has(img)'
            )
        }
        if len(ids) != 1:
            continue
        candidates = originals.get(ids.pop(), set())
        images = figure.select(
            ':scope > a[data-popup-event-type="fig"][data-id] img[src]'
        )
        if len(candidates) != 1 or len(images) != 1:
            continue
        image = images[0]
        original = next(iter(candidates))
        preview = urljoin("https://www.tandfonline.com", str(image["src"]))
        if original == preview or image.get("data-full-size"):
            continue
        image["data-full-size"] = original
        image["data-paper-fetch-inline-src"] = original
        hydrated += 1
    return hydrated


def _hydrate_tandf_embedded_tables(selected: Tag, root: Tag) -> int:
    """Hydrate tables from the bounded same-page payload in replayed HTML."""

    payload = _tandf_viewer_payload(root)
    entries = payload.get("tables")
    if not isinstance(entries, list):
        return 0
    hydrated = 0
    for batch_start in range(0, len(entries), _TANDF_TABLE_BATCH_SIZE):
        for entry in entries[batch_start : batch_start + _TANDF_TABLE_BATCH_SIZE]:
            if not isinstance(entry, Mapping):
                continue
            table_id = normalize_text(str(entry.get("id") or ""))
            content = str(entry.get("content") or "")
            if (
                not re.fullmatch(r"[A-Za-z0-9_-]+", table_id)
                or not content
                or len(content) > _TANDF_MAX_TABLE_CSV_CHARS
            ):
                continue
            controls = selected.find(id=f"{table_id}-table-wrapper")
            target = controls.find_parent(class_="tableView") if controls else None
            if not isinstance(target, Tag):
                continue
            existing = target.find("table")
            if (
                isinstance(existing, Tag)
                and normalize_text(
                    str(existing.get("data-paper-fetch-hydrated-table") or "")
                )
                != table_id
            ):
                continue
            fragment = BeautifulSoup(content, choose_parser())
            table = fragment.find("table")
            if not isinstance(table, Tag) or table.find(["td", "th"]) is None:
                continue
            footnotes = fragment.select_one(".NLM_table-wrap-foot")
            table["data-paper-fetch-hydrated-table"] = table_id
            hydrated_table = table.extract()
            if isinstance(existing, Tag):
                # Browser capture intentionally injects a bounded row matrix.  The
                # already-loaded publisher payload remains in the captured page and
                # preserves richer rowspan/colspan semantics, so replay restores that
                # representation before the shared table normalizer runs.
                existing.replace_with(hydrated_table)
            else:
                target.append(hydrated_table)
            previous_footnotes = selected.find(
                attrs={"data-paper-fetch-hydrated-table-footnotes": table_id}
            )
            if isinstance(previous_footnotes, Tag):
                previous_footnotes.decompose()
            if isinstance(footnotes, Tag):
                footnotes["data-paper-fetch-hydrated-table-footnotes"] = table_id
                # Keep notes adjacent to, but outside, the table-like container: the
                # shared normalizer replaces that container with a Markdown placeholder.
                target.insert_after(footnotes.extract())
            hydrated += 1
    return hydrated


def extract_authors(html_text: str) -> list[str]:
    """Extract T&F authors without scraping visible affiliation/contribution UI."""

    return _AUTHOR_PIPELINE(html_text)


def _decompose_matching(container: Any) -> None:
    if not isinstance(container, Tag):
        return
    for selector in TANDF_DOM_CHROME_SELECTORS:
        for node in list(container.select(selector)):
            node.decompose()


def prepare_source_images(container: Any, source_url: str) -> None:
    """Recover explicit formula image sources before rendering/asset discovery."""
    if not isinstance(container, Tag):
        return
    for image in list(container.select("img[data-formula-source]")):
        wrapper = image.find_parent(
            class_=lambda value: value in {"NLM_disp-formula", "NLM_disp-formula-image"}
        )
        if wrapper is None:
            continue
        try:
            data = json.loads(str(image["data-formula-source"]))
        except (TypeError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        raw = str(data.get("src") or "") if data.get("type") == "image" else ""
        url = urljoin(source_url, raw) if raw else ""
        parsed = urlparse(url)
        valid = bool(raw) and (
            (
                parsed.scheme in {"http", "https"}
                and host_matches_domain(parsed.hostname or "", "tandfonline.com")
            )
            or (not source_url and raw.startswith("/cms/asset/"))
        )
        if valid:
            image["src"] = url
            image["class"] = [*image.get("class", []), "inline-equation"]
            del image["data-formula-source"]
        elif image.get("src") == "//:0":
            wrapper["data-tandf-formula-placeholder"] = "true"
            image.decompose()
    # Keep actual TeX data through this provider's script/chrome cleanup.
    for wrapper in container.select(".NLM_disp-formula"):
        for script in list(wrapper.select('script[type^="math/tex"]')):
            latex = html_formula_latex_from_node(script)
            if latex:
                source = BeautifulSoup("<tex-math></tex-math>", choose_parser()).find(
                    "tex-math"
                )
                source.string = latex
                script.replace_with(source)


def _prefer_mathml_over_formula_placeholders(container: Any) -> None:
    """Assign each adjacent image/MathJax pair one formula representation."""

    if not isinstance(container, Tag):
        return

    for image_fallback in list(container.select(".NLM_disp-formula-image")):
        sibling = image_fallback.next_sibling
        while isinstance(sibling, NavigableString) and not str(sibling).strip():
            sibling = sibling.next_sibling
        sibling_classes = (
            set(sibling.get("class") or ()) if isinstance(sibling, Tag) else set()
        )
        if isinstance(sibling, Tag) and "NLM_disp-formula" in sibling_classes:
            latex = _structured_latex_from_math_node(
                sibling, display_mode="disp-formula" in sibling_classes
            )
            if not latex:
                image = image_fallback.find("img", src=True)
                # CHTML glyph order is a display implementation, not source
                # MathML/TeX. Use the paired publisher bitmap when available.
                label = sibling.select_one(".disp_formula_label_div")
                if label is not None:
                    label.extract()
                if image is not None and image.get("src") != "//:0":
                    image.extract()
                else:
                    image = BeautifulSoup("<math></math>", choose_parser()).math
                sibling.clear()
                if label is not None:
                    sibling.append(label)
                sibling.append(image)
            else:
                for rendered in list(sibling.select("mjx-container")):
                    if rendered.find("math") is None:
                        rendered.decompose()
                if (
                    "disp-formula" not in sibling_classes
                    and sibling.find("math") is None
                ):
                    sibling.clear()
                    sibling.append(render_inline_latex_markdown(latex))
                    sibling["data-paper-fetch-markdown"] = "1"
                    sibling.attrs.pop("data-tandf-formula-placeholder", None)
            image_fallback.decompose()

    for math_container in container.select(
        ".NLM_disp-formula, .NLM_disp-formula-image"
    ):
        if (
            (
                math_container.find("mjx-container") is not None
                or math_container.get("data-tandf-formula-placeholder")
            )
            and not _structured_latex_from_math_node(math_container, display_mode=False)
            and math_container.find("img", src=True) is None
        ):
            # A visual MathJax tree alone is not recoverable formula source.
            for rendered in list(math_container.select("mjx-container")):
                rendered.decompose()
            if math_container.find("math") is None:
                math_container.append(
                    BeautifulSoup("<math></math>", choose_parser()).math
                )
        # This marker describes the input image, not the rendered formula.
        # Consume it before shared normalization replaces MathML with Markdown.
        math_container.attrs.pop("data-tandf-formula-placeholder", None)
        if math_container.find("math") is None:
            continue
        for placeholder in list(math_container.select('img[src="//:0"]')):
            placeholder.decompose()


def _mathml_operator_text(node: Any) -> str:
    if not isinstance(node, Tag) or normalize_text(node.name or "").lower() != "mo":
        return ""
    return normalize_text(node.get_text("", strip=True))


def _new_mathml_operator(value: str) -> Tag | None:
    fragment = BeautifulSoup(f"<mo>{value}</mo>", choose_parser())
    node = fragment.find("mo")
    return node.extract() if isinstance(node, Tag) else None


def _restore_tandf_complex_tuple_commas(wrapper: Tag) -> None:
    for fenced in wrapper.find_all("mfenced"):
        if normalize_text(str(fenced.get("open") or "")) != "⟨":
            continue
        for row in fenced.find_all("mrow"):
            children = [child for child in row.children if isinstance(child, Tag)]
            for current, following in zip(children, children[1:], strict=False):
                if current.find("msup") is None or following.name != "mn":
                    continue
                comma = _new_mathml_operator(",")
                if isinstance(comma, Tag):
                    current.insert_after(comma)


def _strip_promoted_formula_leading_punctuation(wrapper: Tag) -> None:
    sibling = wrapper.next_sibling
    while sibling is not None:
        following = sibling.next_sibling
        if isinstance(sibling, NavigableString):
            raw_text = str(sibling)
            if not normalize_text(raw_text):
                sibling = following
                continue
            cleaned = re.sub(r"^\s*[.,;:]\s*", " ", raw_text, count=1)
            if cleaned != raw_text:
                sibling.replace_with(cleaned)
            return
        if isinstance(sibling, Tag) and "NLM_disp-formula-image" in set(
            sibling.get("class") or ()
        ):
            sibling = following
            continue
        return


def _separate_tandf_inline_formula_punctuation(container: Tag) -> None:
    for wrapper in container.select(".NLM_disp-formula"):
        if "disp-formula" in (wrapper.get("class") or []):
            continue
        math = wrapper.find("math")
        if not isinstance(math, Tag):
            continue
        children = [child for child in math.children if isinstance(child, Tag)]
        trailing_space: list[Tag] = []
        while children and children[-1].name == "mspace":
            trailing_space.append(children.pop())
        if (
            children
            and children[-1].name == "mo"
            and children[-1].text in {",", ";", ":"}
        ):
            punctuation = children[-1].get_text()
            children[-1].decompose()
            for space in trailing_space:
                space.decompose()
            math.insert_after(punctuation + (" " if trailing_space else ""))


def _normalize_tandf_formula_containers(container: Any) -> None:
    """Repair bounded publisher MathML artifacts before shared conversion."""

    if not isinstance(container, Tag):
        return
    for wrapper in container.select(".NLM_disp-formula.disp-formula"):
        label = wrapper.select_one(".disp_formula_label_div")
        if isinstance(label, Tag):
            number = re.fullmatch(r"\((\d+[A-Za-z]?)\)", normalize_text(label.text))
            if number:
                wrapper["data-equation-label"] = f"Equation {number.group(1)}."
    promoted_wrappers: list[Tag] = []
    for wrapper in container.select(".NLM_disp-formula"):
        if wrapper.find("mtable") is not None:
            classes = list(wrapper.get("class") or ())
            if "disp-formula" not in classes:
                wrapper["class"] = [c for c in classes if c != "inline-formula"] + [
                    "disp-formula"
                ]
                promoted_wrappers.append(wrapper)
            _restore_tandf_complex_tuple_commas(wrapper)
    for wrapper in promoted_wrappers:
        _strip_promoted_formula_leading_punctuation(wrapper)

    for fenced in container.find_all("mfenced"):
        close = normalize_text(str(fenced.get("close") or ")"))
        descendants = [node for node in fenced.find_all(True) if isinstance(node, Tag)]
        trailing = descendants[-1] if descendants else None
        if (
            isinstance(trailing, Tag)
            and trailing.find_parent("mfenced") is fenced
            and _mathml_operator_text(trailing) == close
        ):
            trailing.decompose()

    for math in container.find_all("math"):
        direct_children = [child for child in math.children if isinstance(child, Tag)]
        root_starts_with_open = bool(
            direct_children
            and _mathml_operator_text(direct_children[0]) in {"(", "[", "{"}
        )
        if not root_starts_with_open:
            for index in range(1, len(direct_children) - 1):
                previous = _mathml_operator_text(direct_children[index - 1])
                current = _mathml_operator_text(direct_children[index])
                following = _mathml_operator_text(direct_children[index + 1])
                if (
                    current
                    in {
                        ")",
                        "]",
                        "}",
                    }
                    and previous == current
                    and following == "="
                ):
                    direct_children[index].decompose()

        for superscript in math.find_all("msup"):
            children = [
                child for child in superscript.children if isinstance(child, Tag)
            ]
            if len(children) < 2:
                continue
            exponent = children[1]
            operators = [
                _mathml_operator_text(node) for node in exponent.find_all("mo")
            ]
            missing_closers = operators.count("(") - operators.count(")")
            for _ in range(max(0, min(missing_closers, 4))):
                closing = _new_mathml_operator(")")
                if isinstance(closing, Tag):
                    exponent.append(closing)


def _normalize_tandf_figure_containers(container: Any) -> None:
    if not isinstance(container, Tag):
        return
    for node in container.select(".figureView"):
        node.name = "figure"
        caption = node.select_one(".short-legend")
        if isinstance(caption, Tag):
            caption.name = "figcaption"
        if description := node.select_one(".long-desc .long-desc-content"):
            description.name = "figcaption"
        if target := node.select_one(
            ':scope > a[data-popup-event-type="fig"][data-id]:has(img)'
        ):
            node["data-id"] = target["data-id"]


def _normalize_tandf_reference_controls(container: Any, source_url: str = "") -> None:
    """Keep visible citation/figure labels and drop screen-reader UI prefixes."""

    for node in list(
        container.select(
            ".ref-lnk .off-screen, "
            "a[data-label='reference'] .off-screen, "
            "a[data-label='footnote'] .off-screen"
        )
    ):
        node.decompose()
    for node in list(container.select("a[data-label='footnote']")):
        label = normalize_text(node.get_text(" ", strip=True))
        if not label:
            node.decompose()
    targets = {}
    for thumbnail in container.select(".figureView a.thumbnail[data-id]"):
        if image := thumbnail.find("img", id=True):
            targets[("fig", thumbnail["data-id"])] = image["id"]
    for viewer in container.select(
        ".tableDownloadOption[id] [data-popup-event-type=table][data-id]"
    ):
        targets[("table", viewer["data-id"])] = viewer.find_parent(
            class_="tableDownloadOption"
        )["id"]
    for node in container.select("button.ref.show-table-fig-ref"):
        target = targets.get((node.get("data-popup-event-type"), node.get("data-id")))
        if target:
            node.name = "a"
            node["href"] = urljoin(source_url, "#" + target)
        else:
            node.unwrap()


def _drop_tandf_formula_previews(container: Tag) -> None:
    def source_image(wrapper):
        image = wrapper.find("img")
        return (image.get("data-formula-source") or image.get("src")) if image else None

    def same_source(left, right):
        # Original locators differ between primary body and popup presentations.
        left, right = deepcopy(left), deepcopy(right)
        left.attrs.pop("data-paper-fetch-source", None)
        right.attrs.pop("data-paper-fetch-source", None)
        return left == right

    displayed: dict[str, list[Tag]] = {}
    for image in container.select(".NLM_disp-formula-image"):
        if not image.find_parent(class_="hidden"):
            key = source_image(image)
            if key and key != "//:0":
                displayed.setdefault(key, []).append(image)
    for reference in container.select('a[data-label="equation"][data-rid]'):
        wrapper = reference.find_parent(class_="ref-lnk")
        preview = wrapper.find_next_sibling() if isinstance(wrapper, Tag) else None
        if not (
            isinstance(preview, Tag)
            and preview.get("id") == reference["data-rid"]
            and "hidden" in (preview.get("class") or [])
        ):
            continue
        for copy_image in preview.select(":scope > .NLM_disp-formula-image"):
            copy_math = copy_image.find_next_sibling()
            for original_image in displayed.get(source_image(copy_image), []):
                original_math = original_image.find_next_sibling()
                if (
                    copy_math
                    and original_math
                    and "NLM_disp-formula" in (copy_math.get("class") or [])
                    and same_source(copy_image, original_image)
                    and same_source(copy_math, original_math)
                ):
                    copy_image.decompose()
                    copy_math.decompose()
                    break


def _normalize_tandf_subitem_headings(container: Tag) -> None:
    for table in list(container.select("table.listgroup")):
        rows = table.find_all("tr")
        if len(rows) != 1:
            continue
        cells = rows[0].find_all("td", recursive=False)
        if len(cells) != 2 or not re.fullmatch(
            r"[a-z]\)", normalize_text(cells[0].text)
        ):
            continue
        heading = cells[1].find(["b", "strong"])
        if heading is None:
            continue
        # A formatted title may be wrapped in a paragraph. Anything else in
        # the cell, including an image with no text, belongs to the list item.
        if any(
            child is not heading
            and heading not in child.parents
            and not (isinstance(child, Tag) and child in heading.parents)
            and (isinstance(child, Tag) or str(child).strip())
            for child in cells[1].descendants
        ):
            continue
        paragraph = BeautifulSoup("<p><b></b></p>", choose_parser()).p
        paragraph.b.append(normalize_text(cells[0].text) + " ")
        for child in list(heading.contents):
            paragraph.b.append(child.extract())
        table.replace_with(paragraph)
    for paragraph in container.find_all("p"):
        bolds = paragraph.find_all(["b", "strong"], recursive=False)
        if len(bolds) == 2 and re.fullmatch(r"[a-z]\)", normalize_text(bolds[0].text)):
            if normalize_text(paragraph.text) == " ".join(
                normalize_text(b.text) for b in bolds
            ):
                bolds[0].append(" ")
                for child in list(bolds[1].contents):
                    bolds[0].append(child.extract())
                bolds[1].decompose()


def tandf_before_block_normalization(container: Any) -> None:
    prepare_source_images(container, "")
    _drop_tandf_formula_previews(container)
    for box in container.select(".supplement-box"):
        link = box.select_one(":scope > a[href]")
        heading = box.select_one(":scope > h3, :scope > h4")
        if (
            link
            and heading
            and urlparse(str(link["href"])).path == "/action/downloadSupplement"
        ):
            # The direct bold title repeats the same file's heading in this widget.
            label = heading.get_text(" ", strip=True)
            if duplicate := box.select_one(":scope > b"):
                if duplicate.get_text(" ", strip=True) == label:
                    duplicate.decompose()
            link.clear()
            for child in list(heading.contents):
                link.append(child.extract())
            heading.replace_with(link.extract())
    _normalize_tandf_subitem_headings(container)
    for table in list(container.select("table.listgroup")):
        factory = BeautifulSoup("", choose_parser())
        rows = [
            row for row in table.find_all("tr") if row.find_parent("table") is table
        ]
        labels = [row.find(["td", "th"]).get_text(strip=True) for row in rows]
        ordered = bool(labels) and all(
            re.fullmatch(r"\(?\d+[.)]?", label) for label in labels
        )
        wrapper = factory.new_tag("ol" if ordered else "ul")
        for row, label in zip(rows, labels, strict=True):
            cells = row.find_all(["td", "th"], recursive=False)
            item = factory.new_tag("li")
            if ordered:
                match = re.search(r"\d+", label)
                assert match is not None
                item["value"] = match[0]
            elif label not in {"•", "–", "-", "▪", ""}:
                item["data-list-item-label"] = label
            for cell in cells[1:]:
                for child in list(cell.contents):
                    item.append(child.extract())
            wrapper.append(item)
        table.replace_with(wrapper)
        if wrapper.find_parent(class_="hlFld-Abstract") is not None:
            block = factory.new_tag("p", attrs={"data-paper-fetch-markdown": "1"})
            block.string = "\n".join(_render_html_list(wrapper, level=2))
            wrapper.replace_with(block)
    _normalize_tandf_reference_controls(container)
    _decompose_matching(container)
    _normalize_tandf_formula_containers(container)
    _separate_tandf_inline_formula_punctuation(container)
    _prefer_mathml_over_formula_placeholders(container)
    _normalize_tandf_figure_containers(container)


def tandf_asset_body_container(container: Any) -> None:
    prepare_source_images(container, "")
    _decompose_matching(container)
    _prefer_mathml_over_formula_placeholders(container)
    _normalize_tandf_figure_containers(container)


def refine_selected_container(node: Tag, **_kwargs: Any) -> Tag:
    """Keep T&F extraction inside the full-text fragment, not page-level chrome."""

    root = _tandf_document_root(node)
    if "hlFld-Fulltext" in set(node.get("class") or ()):
        selected = node
    else:
        candidate = node.select_one(".hlFld-Fulltext")
        selected = candidate if isinstance(candidate, Tag) else node
    _hydrate_tandf_embedded_tables(selected, root)
    _hydrate_tandf_figure_originals(selected, root)
    return selected


def _tandf_table_deadline(timeout_ms: int | None) -> float | None:
    if timeout_ms is None:
        return None
    return time.monotonic() + max(0, int(timeout_ms)) / 1000


def _collect_tandf_csv_table_entries(
    links: Any,
    start: int,
    stop: int,
    deadline: float | None,
    result: dict[str, Any],
) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    controls = links.evaluate_all(
        """(nodes, bounds) => nodes.slice(bounds.start, bounds.stop).map(node => ({
            controlsId: node.id || (node.parentElement && node.parentElement.id) || '',
            href: node.getAttribute('href') || ''
        }))""",
        {"start": start, "stop": stop},
    )
    for index, control in enumerate(controls, start=start):
        if deadline is not None and time.monotonic() >= deadline:
            result["timed_out"] = True
            result["truncated"] = True
            result["tables_unfinished"] = result.get("tables_unfinished", 0) + (
                stop - index
            )
            break
        table_id = normalize_text(str(control.get("controlsId") or "")).removesuffix(
            "-table-wrapper"
        )
        href = normalize_text(str(control.get("href") or ""))
        if not re.fullmatch(r"[A-Za-z0-9_-]+", table_id):
            result["table_failures"] += 1
            continue
        if "/action/downloadTable" not in href:
            result["table_failures"] += 1
            continue
        entries.append({"href": href, "tableId": table_id})
    return entries


def _tandf_csv_batch_budget_ms(
    deadline: float | None,
    entry_count: int,
) -> int:
    if deadline is not None:
        return int((deadline - time.monotonic()) * 1000)
    worker_rounds = (
        entry_count + _TANDF_TABLE_FETCH_CONCURRENCY - 1
    ) // _TANDF_TABLE_FETCH_CONCURRENCY
    return worker_rounds * _TANDF_TABLE_FETCH_MS


def _fetch_tandf_csv_table_batch(
    page: Any,
    entries: list[dict[str, str]],
    deadline: float | None,
    result: dict[str, Any],
) -> list[Any]:
    if not entries:
        return []
    remaining_ms = _tandf_csv_batch_budget_ms(deadline, len(entries))
    if remaining_ms <= 0:
        result["timed_out"] = True
        return []
    recovery_deadline = min(
        deadline or float("inf"), time.monotonic() + remaining_ms / 1000
    )
    try:
        batch = page.evaluate(
            _TANDF_FETCH_TABLE_CSV_BATCH_SCRIPT,
            {
                "entries": entries,
                "perTableTimeoutMs": _TANDF_TABLE_FETCH_MS,
                "totalTimeoutMs": remaining_ms,
                "concurrency": _TANDF_TABLE_FETCH_CONCURRENCY,
            },
        )
    except Exception:
        return []
    raw_results: object
    if isinstance(batch, list):
        raw_results = batch
    elif isinstance(batch, Mapping):
        if batch.get("timedOut"):
            result["timed_out"] = True
        result["table_fetch_concurrency"] = max(0, int(batch.get("concurrency") or 0))
        raw_results = batch.get("results")
    else:
        return []
    if not isinstance(raw_results, list):
        return []

    if navigator_for(page) is None:
        return raw_results
    for index, response in enumerate(raw_results):
        if not isinstance(response, dict):
            continue
        entry = entries[index]
        if recover_get_result(
            page, urljoin(page.url, entry["href"]), response, deadline=recovery_deadline
        ):
            remaining = int((recovery_deadline - time.monotonic()) * 1000)
            if remaining <= 0:
                break
            retried = page.evaluate(
                _TANDF_FETCH_TABLE_CSV_BATCH_SCRIPT,
                {
                    "entries": [entry],
                    "perTableTimeoutMs": min(_TANDF_TABLE_FETCH_MS, remaining),
                    "totalTimeoutMs": remaining,
                    "concurrency": 1,
                },
            )
            retried = (
                retried.get("results", []) if isinstance(retried, Mapping) else retried
            )
            if isinstance(retried, list) and retried:
                raw_results[index] = {**retried[0], "index": index}
    return raw_results


def _tandf_csv_rows(response: Mapping[str, Any]) -> list[list[str]]:
    if not response.get("ok"):
        raise ValueError("T&F table CSV request was not successful")
    content_type = normalize_text(str(response.get("contentType") or ""))
    csv_text = str(response.get("text") or "")
    if "csv" not in content_type.lower() or not csv_text.strip():
        raise ValueError("T&F table endpoint did not return CSV")
    if len(csv_text) > _TANDF_MAX_TABLE_CSV_CHARS:
        raise ValueError("T&F table CSV exceeded the bounded payload size")
    rows = [
        [normalize_text(cell) for cell in row[:_TANDF_MAX_TABLE_COLUMNS]]
        for row in list(csv.reader(io.StringIO(csv_text)))[:_TANDF_MAX_TABLE_ROWS]
    ]
    rows = [row for row in rows if any(row)]
    if not rows:
        raise ValueError("T&F table CSV did not contain rows")
    return rows


_TANDF_INJECT_TABLE_BATCH_SCRIPT = (
    """entries => {
    const inject = ("""
    + _TANDF_INJECT_TABLE_SCRIPT
    + """);
    return entries.map(entry => { try { return Boolean(inject(entry)); } catch (error) { return false; } });
}"""
)


def _apply_tandf_table_batch(
    page: Any,
    payloads: list[dict[str, Any]],
    result: dict[str, Any],
    counter: str,
) -> set[str]:
    if not payloads:
        return set()
    try:
        applied = page.evaluate(_TANDF_INJECT_TABLE_BATCH_SCRIPT, payloads)
    except Exception:
        applied = []
    if not isinstance(applied, list):
        applied = []
    hydrated: set[str] = set()
    for index, payload in enumerate(payloads):
        if index < len(applied) and applied[index]:
            result["tables_hydrated"] += 1
            result[counter] += 1
            hydrated.add(payload["tableId"])
        else:
            result["table_failures"] += 1
    return hydrated


def _hydrate_tandf_csv_table_batch(
    page: Any,
    entries: list[dict[str, str]],
    batch_results: list[Any],
    deadline: float | None,
    result: dict[str, Any],
) -> set[str]:
    payloads: list[dict[str, Any]] = []
    for index, entry in enumerate(entries):
        if deadline is not None and time.monotonic() >= deadline:
            result["timed_out"] = True
            result["table_failures"] += len(entries) - index
            result["tables_unfinished"] = result.get("tables_unfinished", 0) + (
                len(entries) - index
            )
            break
        response = batch_results[index] if index < len(batch_results) else None
        try:
            if not isinstance(response, Mapping):
                raise ValueError("T&F table CSV request was not successful")
            payloads.append(
                {
                    "tableId": entry["tableId"],
                    "caption": normalize_text(response.get("caption")),
                    "rows": _tandf_csv_rows(response),
                }
            )
        except Exception:
            result["table_failures"] += 1
    if deadline is not None and time.monotonic() >= deadline:
        result["timed_out"] = True
        result["table_failures"] += len(payloads)
        result["tables_unfinished"] = result.get("tables_unfinished", 0) + len(payloads)
        return set()
    return _apply_tandf_table_batch(page, payloads, result, "csv_tables_hydrated")


def _tandf_embedded_rows(value: Any) -> list[list[str]]:
    if not isinstance(value, list):
        return []
    rows = [
        [normalize_text(cell) for cell in row[:_TANDF_MAX_TABLE_COLUMNS]]
        for row in value[:_TANDF_MAX_TABLE_ROWS]
        if isinstance(row, list)
    ]
    return [row for row in rows if any(row)]


def _hydrate_tandf_embedded_tables_from_page(
    page: Any,
    hydrated_table_ids: set[str],
    deadline: float | None,
    result: dict[str, Any],
) -> None:
    if deadline is not None and time.monotonic() >= deadline:
        result["timed_out"] = True
        result["truncated"] = True
        return
    start = 0
    total: int | None = None
    while total is None or start < total:
        if deadline is not None and time.monotonic() >= deadline:
            result["timed_out"] = True
            result["truncated"] = True
            if total is not None:
                result["tables_unfinished"] = result.get("tables_unfinished", 0) + max(
                    0, total - start
                )
            return
        try:
            embedded = page.evaluate(
                _TANDF_READ_EMBEDDED_TABLES_SCRIPT,
                {
                    "start": start,
                    "batchSize": _TANDF_TABLE_BATCH_SIZE,
                    "maxRows": _TANDF_MAX_TABLE_ROWS,
                    "maxColumns": _TANDF_MAX_TABLE_COLUMNS,
                    "maxChars": _TANDF_MAX_TABLE_CSV_CHARS,
                },
            )
        except Exception:
            result["embedded_table_error"] = True
            return
        if not isinstance(embedded, Mapping):
            return
        total = max(0, int(embedded.get("total") or 0))
        result["embedded_tables"] = total
        entries = embedded.get("tables")
        if not isinstance(entries, list):
            return
        payloads: list[dict[str, Any]] = []
        for entry in entries:
            if not isinstance(entry, Mapping):
                result["table_failures"] += 1
                continue
            table_id = normalize_text(str(entry.get("tableId") or ""))
            if table_id in hydrated_table_ids:
                continue
            rows = _tandf_embedded_rows(entry.get("rows"))
            if not re.fullmatch(r"[A-Za-z0-9_-]+", table_id) or not rows:
                result["table_failures"] += 1
                continue
            payloads.append(
                {
                    "tableId": table_id,
                    "caption": normalize_text(entry.get("caption")),
                    "rows": rows,
                }
            )
        if deadline is not None and time.monotonic() >= deadline:
            result["timed_out"] = True
            result["truncated"] = True
            result["tables_unfinished"] = result.get("tables_unfinished", 0) + len(
                payloads
            )
            return
        hydrated_table_ids.update(
            _apply_tandf_table_batch(page, payloads, result, "embedded_tables_hydrated")
        )
        start += _TANDF_TABLE_BATCH_SIZE


def prepare_browser_page(
    page: Any,
    *,
    timeout_ms: int | None = None,
    cancel_check: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Hydrate bounded T&F CSV or already-loaded same-page table payloads."""

    if cancel_check is not None:
        cancel_check()
    result: dict[str, Any] = {
        "attempted": True,
        "table_controls": 0,
        "tables_hydrated": 0,
        "csv_tables_hydrated": 0,
        "embedded_tables": 0,
        "embedded_tables_hydrated": 0,
        "table_failures": 0,
        "truncated": False,
    }
    locator = getattr(page, "locator", None)
    if not callable(locator):
        result["attempted"] = False
        return result
    links = locator(_TANDF_TABLE_DOWNLOAD_SELECTOR)
    count = max(0, int(links.count()))
    result["table_controls"] = count
    deadline = _tandf_table_deadline(timeout_ms)
    hydrated_table_ids: set[str] = set()
    for start in range(0, count, _TANDF_TABLE_BATCH_SIZE):
        if deadline is not None and time.monotonic() >= deadline:
            result["timed_out"] = True
            result["truncated"] = True
            result["tables_unfinished"] = result.get("tables_unfinished", 0) + (
                count - start
            )
            break
        stop = min(count, start + _TANDF_TABLE_BATCH_SIZE)
        entries = _collect_tandf_csv_table_entries(links, start, stop, deadline, result)
        batch_results = _fetch_tandf_csv_table_batch(page, entries, deadline, result)
        hydrated_table_ids.update(
            _hydrate_tandf_csv_table_batch(
                page,
                entries,
                batch_results,
                deadline,
                result,
            )
        )
        if result.get("timed_out"):
            result["truncated"] = True
            result["tables_unfinished"] = result.get("tables_unfinished", 0) + (
                count - stop
            )
            break
    _hydrate_tandf_embedded_tables_from_page(
        page,
        hydrated_table_ids,
        deadline,
        result,
    )
    return result


def _references(root: Tag, source_url: str) -> list[dict[str, str | None]]:
    references = []
    for index, node in enumerate(
        root.select(
            "ul.references.numeric-ordered-list > li, #references-Section1 .summation-section > div[id^=FN]"
        ),
        1,
    ):
        candidates = [
            str(n["data-target"]) for n in node.select(".getFTR[data-target]")
        ]
        for anchor in node.select(".extra-links a[href]"):
            query = parse_qs(urlparse(str(anchor["href"])).query)
            for key in ("refDoi", "doiOfLink"):
                candidates.extend(query.get(key, []))
        for tools in node.select(".extra-links"):
            tools.decompose()
        text = _clean_reference_text(
            render_retained_text_from_html(node, source_url=source_url)
        )
        if text:
            doi = _reference_doi(node, include_text=False) or next(
                (
                    value
                    for candidate in candidates
                    if (value := reference_doi(candidate))
                ),
                None,
            )
            references.append(
                dict(
                    label=f"{index}.",
                    raw=text,
                    doi=doi or reference_doi(text),
                    year=_reference_year(node, text),
                )
            )
            node.decompose()
    return references


def _render_source_formulas(root: Tag, losses: SemanticLosses) -> None:
    _normalize_display_formula_blocks(root, losses)
    _normalize_inline_math_nodes(root, losses)
    _normalize_inline_formula_image_nodes(root, losses)
    # Normalized literals retain the publisher wrapper around converted inline
    # math. A table cell must use the literal, including its image fallback.
    for wrapper in root.select(".inline-formula:has([data-paper-fetch-markdown])"):
        if not wrapper.select_one("math, img"):
            wrapper.unwrap()


def extract_source_markdown(soup, source_url, *, title, metadata, html_text):
    body = soup.select_one(
        ".hlFld-Fulltext, #itemFullTextId, #html_fulltext, .article-body, .article-content, .articleSection"
    )
    if body is None:
        body = soup.select_one(
            "article:has(.hlFld-Abstract), article:has(.NLM_sec), .hlFld-Abstract"
        )
    if body is None:
        block = detect_html_block(
            soup.title.get_text(strip=True) if soup.title else "",
            soup.get_text(" ", strip=True),
            None,
            html_text=html_text,
        )
        if block:
            raise block
        raise HtmlExtractionFailure(
            "article_container_not_found",
            "Taylor & Francis article container is missing.",
        )
    root = body.find_parent("article") or body
    if heading := soup.select_one("h1 > .NLM_article-title.hlFld-title"):
        for badge in heading.select(".open_science_badges"):
            badge.decompose()
        title = render_retained_text_from_html(heading, source_url=source_url)
        if root in heading.parents:
            heading.decompose()
    if "hlFld-Abstract" in (root.get("class") or ()):
        root["data-paper-fetch-section-kind"] = "abstract"
    structure_html = str(body)
    for node in root.select(
        ".NLM_sec, .hlFld-Abstract, .figureView, figure, .summation-section, .NLM_disp-formula, .NLM_disp-formula-image, .supplemental-material-container, .data-availability"
    ):
        node["data-paper-fetch-source"] = source_selector(node)
    mark_source_selectors(root)
    _hydrate_tandf_embedded_tables(body, soup)
    _hydrate_tandf_figure_originals(body, soup)
    keywords = [
        a.get_text(" ", strip=True) for a in root.select(".hlFld-KeywordText a.kwd-btn")
    ]
    for widget in root.select(".abstractKeywords .hlFld-KeywordText"):
        widget["data-paper-fetch-section-kind"] = "front_matter"
        widget["data-paper-fetch-source"] = source_selector(widget)
        for keyword in widget.select("a.kwd-btn"):
            owner = keyword.find_parent("ul")
            if owner and (label_id := owner.get("aria-labelledby")):
                label = widget.find(id=label_id, class_="kwd-title")
                if label:
                    label.decompose()
            item = keyword.find_parent("li")
            keyword.decompose()
            if (
                item
                and not item.get_text(strip=True)
                and not item.find(["img", "math"])
            ):
                item.decompose()
    for node in root.select(".NLM_sec"):
        node.name = "section"
    roles = {
        "abstract": ".hlFld-Abstract",
        "back_matter": "#ack, #coi-statement, #infos-holder, #references-Section1",
        "supplementary": ".supplemental-material-container",
        "data_availability": "#data-availability, .data-availability",
    }
    for kind, selector in roles.items():
        for node in root.select(selector):
            node["data-paper-fetch-section-kind"] = kind
    # This layout separates the body and declarations with its second ad slot.
    zones = body.select(":scope > .pb-dropzone")
    if len(zones) >= 2:
        for section in zones[-1].find_next_siblings("section"):
            heading = section.find(["h2", "h3"], recursive=False)
            if heading and heading.get_text(" ", strip=True).casefold() in {
                "data availability statement",
                "data availability",
            }:
                section["data-paper-fetch-section-kind"] = "data_availability"
            elif heading and heading.get_text(" ", strip=True).casefold() in {
                "supplemental material",
                "supplementary material",
            }:
                section["data-paper-fetch-section-kind"] = "supplementary"
    for notes in root.select("#inline_frontnotes + .summation-section"):
        heading = notes.find_previous_sibling()
        notes["data-paper-fetch-section-kind"] = "back_matter"
        notes.insert(0, heading.extract())
    references = _references(root, source_url)
    for region in root.select("#references-Section1"):
        for listing in region.select("ul.references.numeric-ordered-list"):
            heading = listing.find_previous_sibling()
            if (
                heading
                and heading.name in {"h2", "h3"}
                and heading.get_text(" ", strip=True).casefold() == "references"
            ):
                heading.decompose()
    _normalize_tandf_reference_controls(root, source_url)
    prepare_source_images(root, source_url)
    supplements = _extract_tandf_supplementary_assets(
        "".join(map(str, root.select(".supplemental-material-container"))), source_url
    )
    tandf_before_block_normalization(root)
    assets = _body_assets(root, source_url)
    for table in root.select(".tableView"):
        table["data-paper-fetch-nonprose"] = "1"
        external = table.select_one(":scope > .tableCaption .captionText")
        if external:
            if redundant := table.select_one(
                ":scope > table[data-paper-fetch-hydrated-table] > caption"
            ):
                redundant.decompose()
            for label in external.select(".captionLabel"):
                label.name = "strong"
    for foot in root.select(".NLM_table-wrap-foot"):
        foot["data-paper-fetch-nonprose"] = "1"
    losses = SemanticLosses()
    _render_source_formulas(root, losses)
    evidence: list[Section] = []
    sections = render_source_sections(
        root,
        source_url=source_url,
        evidence=evidence,
        render_table_cell=render_source_table_cell,
    )
    for translated in reversed(
        soup.select(".literatumPublicationTitle .NLM_trans-title-group[lang] > h1")
    ):
        sections.insert(
            0,
            Section(
                "",
                2,
                "front_matter",
                render_retained_text_from_html(translated, source_url=source_url),
                source_selector(translated),
                str(translated.parent["lang"]),
            ),
        )
    for section in sections:
        section.text = normalize_markdown_text(section.text.replace("\u2063", ""))
    markdown, payload = source_section_payload(sections, title=title)
    quality_metadata = dict(metadata or {})
    if payload["abstract_text"]:
        quality_metadata["abstract"] = payload["abstract_text"]
    diagnostics = HtmlQualityAssessor("tandf").assess(
        markdown,
        quality_metadata,
        title=title,
        final_url=source_url,
        html_text=html_text,
        structure_html_text=structure_html,
        container_tag=root.name,
        confirmed_body_sections=evidence,
    )
    capture_formula_diagnostics(losses, count_fallbacks=True)
    payload.update(
        extracted_authors=extract_authors(html_text),
        extracted_assets=_mark_tandf_accepted_figure_previews(assets) + supplements,
        references=references,
        keywords=keywords,
        container_scope="article",
        container_selector=source_selector(body),
        container_tag=root.name,
        container_synthetic=False,
        container_text_length=len(root.get_text(" ", strip=True)),
        availability_diagnostics=diagnostics.to_dict(),
        semantic_losses=asdict(losses),
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload


def _body_assets(root: Tag, source_url: str) -> list[dict[str, Any]]:
    assets = []
    for figure in root.select("figure"):
        for image in figure.select("img[src]"):
            image["src"] = urljoin(source_url, str(image["src"]))
        for index, asset in enumerate(
            _figure_assets_from_soup_node(figure, root, source_url), 1
        ):
            asset["anchor_key"] = f"{source_selector(figure)}:image-{index}"
            if preview := asset.get("preview_url"):
                asset["source_href"] = preview
            asset["render_state"] = "inline"
            if descriptions := figure.select(".long-desc-content"):
                asset["caption"] = "\n".join(
                    [
                        asset.get("caption", ""),
                        *(
                            render_retained_text_from_html(desc, source_url=source_url)
                            for desc in descriptions
                        ),
                    ]
                ).strip()
            assets.append(asset)
    for formula in root.select(".NLM_disp-formula, .NLM_disp-formula-image"):
        if formula.select_one("img[src]"):
            for asset in html_assets.extract_formula_assets(str(formula), source_url):
                asset["anchor_key"] = source_selector(formula)
                asset["render_state"] = "inline"
                assets.append(asset)
    return assets


def extract_asset_html_scopes(body: Tag, *, source_url: str) -> tuple[str, str]:
    for node in body.select(".figureView, .NLM_disp-formula, .NLM_disp-formula-image"):
        node["data-paper-fetch-source"] = source_selector(node)
    prepare_source_images(body, source_url)
    _drop_tandf_formula_previews(body)
    tandf_asset_body_container(body)
    supplementary_html = "\n".join(
        str(n) for n in body.select(".supplemental-material-container")
    )
    for node in list(body.select(".supplemental-material-container")):
        node.decompose()
    return str(body), supplementary_html


def _extract_tandf_supplementary_assets(
    html_text: str, source_url: str
) -> list[dict[str, str]]:
    soup = BeautifulSoup(html_text, choose_parser())
    assets = []
    for anchor in soup.select("a[href]"):
        if (
            urlparse(str(anchor["href"])).path.casefold()
            != "/action/downloadsupplement"
        ):
            continue
        asset = _supplementary_asset_from_anchor(anchor, source_url)
        if asset is None:
            continue
        asset["anchor_key"] = source_selector(anchor)
        filenames = parse_qs(urlparse(asset["url"]).query).get("file", [])
        if len(filenames) == 1 and normalize_text(filenames[0]):
            asset["filename_hint"] = filenames[0]
        if box := anchor.find_parent(class_="supplement-box"):
            heading = box.find(["h3", "h4"], recursive=False)
            caption = box.select_one(":scope > .captionText")
            if heading:
                asset["heading"] = render_retained_text_from_html(
                    heading, source_url=source_url
                )
            if caption:
                asset["caption"] = render_retained_text_from_html(
                    caption, source_url=source_url
                )
        assets.append(asset)
    return assets


def _mark_tandf_accepted_figure_previews(
    assets: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    marked: list[dict[str, Any]] = []
    for asset in assets:
        item: dict[str, Any] = dict(asset)
        preview_url = normalize_text(item.get("preview_url"))
        parsed = urlparse(preview_url)
        if (
            normalize_text(item.get("kind")).lower() == "figure"
            and host_matches_domain(parsed.hostname, "tandfonline.com")
            and parsed.path.lower().startswith("/cms/asset/")
        ):
            item["preview_accepted"] = "true"
            if not normalize_text(
                str(item.get("full_size_url") or item.get("download_url") or "")
            ):
                item["provenance"] = [OFFICIAL_FULL_SIZE_NOT_EXPOSED]
        marked.append(item)
    return marked


def scoped_asset_extractor(
    body_html_text: str,
    source_url: str,
    *,
    asset_profile,
    supplementary_html_text: str | None = None,
) -> list[dict[str, Any]]:
    root = BeautifulSoup(body_html_text, choose_parser())
    assets = _body_assets(root, source_url)
    if asset_profile == "all" and supplementary_html_text:
        assets.extend(
            _extract_tandf_supplementary_assets(supplementary_html_text, source_url)
        )
    return _mark_tandf_accepted_figure_previews(assets)
