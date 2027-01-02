"""arXiv official HTML parsing orchestration and shared DOM helpers."""

from __future__ import annotations

import base64
import copy
import re
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, replace
from typing import Any
from urllib.parse import quote, urljoin

from bs4 import NavigableString, Tag

from ..common_patterns import WORD_TOKEN_PATTERN
from ..extraction.markdown_render.sections import (
    BodyEvidence,
    mark_source_selectors,
    render_retained_text_from_html,
    render_source_sections,
    source_section_payload,
    source_selector,
)
from ..extraction.rich_text import read_inline, source_ref
from ..extraction.source_ledger import DocumentSources, editable_html
from ..metadata.types import ProviderMetadata
from ..models.schema import Section
from ..models.segments import Inline, MathInline, Paragraph, Text, walk_content
from ..quality.html_availability import assess_html_fulltext_availability
from ..reason_codes import NO_RESULT
from ..utils import normalize_text
from .base import ProviderFailure

MIN_HTML_MARKDOWN_WORDS = 500
_WORD_PATTERN = WORD_TOKEN_PATTERN
_ARXIV_BASE_CHROME_SELECTORS = ("script", "style")
_ARXIV_AR5IV_SELECTORS: Mapping[str, tuple[str, ...]] = {
    "watermark": ("#watermark-tr", ".ltx_page_header", ".ltx_page_footer"),
    "frontmatter_noise": (
        *_ARXIV_BASE_CHROME_SELECTORS,
        ".ltx_note",
        ".ltx_contact",
        ".ltx_author_notes",
        ".ltx_pubnotes",
        ".ltx_role_email",
        ".ltx_role_orcid",
        ".ltx_role_affiliation",
        "a[href^='mailto:']",
    ),
    "author_creators": (".ltx_creator.ltx_role_author",),
    "author_person_names": (".ltx_personname",),
    "document_title": ("h1.ltx_title_document",),
    "abstract": (".ltx_abstract",),
    "abstract_heading": (".ltx_title_abstract", "h1", "h2", "h3", "h4", "h5", "h6"),
    "bibliography_items": (
        ".ltx_bibliography .ltx_bibitem, .ltx_biblist .ltx_bibitem, section#bib .ltx_bibitem",
    ),
    "reference_noise": (
        *_ARXIV_BASE_CHROME_SELECTORS,
        ".ltx_bib_cited",
    ),
    "reference_title": (".ltx_bib_title",),
    "latexml_error_nodes": (".ltx_ERROR", ".undefined"),
    "math_nodes": ("math.ltx_Math, math.ltx_math_unparsed",),
    "note_nodes": ("span.ltx_note",),
    "note_markers": (".ltx_note_mark", ".ltx_tag_note"),
    "note_content": (".ltx_note_content",),
    "listing_noise": (".ltx_rule", ".ltx_linenumber"),
    "article_chrome": (
        *_ARXIV_BASE_CHROME_SELECTORS,
        "nav",
        ".ltx_page_header, .ltx_page_footer",
        "h1.ltx_title_document",
        "div.ltx_authors",
        "span.ltx_note_frontmatter.ltx_role_submissionid",
        ".ltx_pubnotes_meta > .ltx_pubnotes_content > .ltx_role_submissionid",
        ".ltx_pagination",
    ),
}


@dataclass(frozen=True)
class ArxivHtmlExtraction:
    markdown_text: str
    merged_metadata: ProviderMetadata
    extracted_assets: list[dict[str, Any]]
    body_sections: list[Section]
    diagnostics: dict[str, Any]
    warnings: list[str]
    sources: DocumentSources


def _arxiv_ar5iv_selectors(name: str) -> tuple[str, ...]:
    return _ARXIV_AR5IV_SELECTORS.get(name, ())


def _arxiv_select(node: Any, selector_group: str) -> list[Any]:
    if not isinstance(node, Tag):
        return []
    matches: list[Any] = []
    for selector in _arxiv_ar5iv_selectors(selector_group):
        matches.extend(node.select(selector))
    return matches


def _arxiv_select_one(node: Any, selector_group: str) -> Any:
    if not isinstance(node, Tag):
        return None
    for selector in _arxiv_ar5iv_selectors(selector_group):
        match = node.select_one(selector)
        if isinstance(match, Tag):
            return match
    return None


def _clean_arxiv_frontmatter_text(node: Any) -> str:
    if not isinstance(node, Tag):
        return ""
    clone = copy.deepcopy(node)
    if not isinstance(clone, Tag):
        return ""
    for selector in _arxiv_ar5iv_selectors("frontmatter_noise"):
        for match in clone.select(selector):
            match.decompose()
    # Plain names can end in a literal star. Markdown escaping belongs only
    # in the reading copy of this byline.
    if node.css.match(".ltx_personname") and not node.find(True):
        text = node.get_text()
    else:
        text = render_retained_text_from_html(clone)
    text = text.replace("\u200b", " ")
    text = text.replace("\u2005", " ").replace("\u200a", " ").replace("\u2003", " ")
    text = re.sub(r"\s*\n\s*", " ", text)
    return normalize_text(text)


def _looks_like_html(content_type: str | None, body: bytes) -> bool:
    normalized = normalize_text(content_type).lower()
    if "html" in normalized or "xhtml" in normalized:
        return True
    prefix = body[:512].lstrip().lower()
    return prefix.startswith((b"<!doctype html", b"<html"))


def _markdown_word_count(markdown_text: str) -> int:
    return len(_WORD_PATTERN.findall(normalize_text(markdown_text)))


def _mark_table_highlights(figure: Tag) -> None:
    """A printed value and its cell agree on the same, row-specific highlight."""
    for group in figure.select(":scope > table.ltx_tabular > tbody"):
        rows: dict[tuple[int, str], list[dict[int, Tag]]] = {}
        for row in group.find_all("tr", recursive=False):
            cells = row.find_all("td", recursive=False)
            if not cells or row.select_one("[colspan], [rowspan]"):
                continue
            selected: dict[str, dict[int, Tag]] = {}
            for i, cell in enumerate(cells):
                bg = re.fullmatch(
                    r"--ltx-bg-color:(#[0-9a-fA-F]{6});", str(cell.get("style", ""))
                )
                if not bg or not (
                    span := cell.select_one(":scope > span.ltx_text:only-child")
                ):
                    continue
                if (
                    span["class"] == ["ltx_text"]
                    and not span.find(True)
                    and span.get_text(strip=True) == cell.get_text(strip=True) != ""
                    and re.fullmatch(
                        r"(?:font-size:\d+%;)?" + re.escape(bg[0]),
                        str(span.get("style", "")),
                    )
                ):
                    selected.setdefault(bg[1], {})[i] = span
            for color, values in selected.items():
                if len(values) < len(cells):
                    rows.setdefault((len(cells), color), []).append(values)
        for (_, color), series in rows.items():
            # Fixed columns and alternate row shading do not select tasks.
            if any(
                a.keys() - b.keys() and b.keys() - a.keys()
                for a in series
                for b in series
            ):
                fixed = set.intersection(*(set(values) for values in series))
                for values in series:
                    for index in values.keys() - fixed:
                        values[index]["data-paper-fetch-background-color"] = color


def _mark_arxiv_legends(article: Tag) -> None:
    """Retain native text markings when their key and its examples share an owner."""

    def colors(root: Tag) -> list[tuple[Tag, str]]:
        return [
            (span, match[1])
            for span in root.select("span.ltx_text[style]")
            if (
                match := re.fullmatch(
                    r"(?:font-size:\d+%;)?--ltx-fg-color:(#[0-9A-Fa-f]{6});",
                    str(span["style"]),
                )
            )
        ]

    # A pair of bold category names and a pair of italic examples in the
    # same paragraph recur in the article. Require a second, numbered key.
    def font_palette(root: Tag, font: str) -> set[str]:
        return {
            color
            for span, color in colors(root)
            if font in span.get("class", ()) and not span.find(True)
        }

    for paragraph in article.select(
        "p.ltx_p:has(.ltx_font_bold[style]):has(.ltx_font_italic[style])"
    ):
        bold = font_palette(paragraph, "ltx_font_bold")
        italic = font_palette(paragraph, "ltx_font_italic")
        if len(bold) == len(italic) == 2 and any(
            font_palette(key, "ltx_font_bold") == bold
            for key in article.select(
                "figure.ltx_figure > figcaption:has(.ltx_tag_figure)"
            )
        ):
            for span, color in colors(article):
                if span.find(True) or not span.find_parent(["p", "figcaption", "th"]):
                    continue
                font = "ltx_font_bold" if color in bold else "ltx_font_italic"
                if color in bold | italic and font in span.get("class", ()):
                    span["data-paper-fetch-color"] = color

    for figure in article.select("figure.ltx_table"):
        caption = figure.select_one(":scope > figcaption:has(.ltx_tag_table)")
        if not caption:
            continue
        _mark_table_highlights(figure)
        # Underlines on a printed key or a whole table value carry the
        # author's emphasis even when there is no colour palette.
        for span in caption.select("span.ltx_text.ltx_underline"):
            span["data-paper-fetch-underline"] = "true"
        if caption.select_one(".ltx_text.ltx_underline.ltx_font_bold"):
            for span in figure.select(
                "td > .ltx_inline-block:only-child > .ltx_p:only-child"
                " > .ltx_text.ltx_underline.ltx_font_bold:only-child"
            ):
                if span.get_text(strip=True) == span.find_parent("td").get_text(
                    strip=True
                ):
                    span["data-paper-fetch-underline"] = "true"
        for span in figure.select(
            ":is(td, th, span.ltx_td) > span.ltx_text.ltx_underline:only-child"
        ):
            if not any(
                t.strip() for t in span.parent.find_all(string=True, recursive=False)
            ):
                span["data-paper-fetch-underline"] = "true"
        key = colors(caption)
        if not key:
            continue
        cells = [entry for cell in figure.select("table td") for entry in colors(cell)]
        palette = {color for _, color in cells}
        if len(palette) < 2 or not palette.issubset(color for _, color in key):
            continue
        for node, color in (*key, *cells):
            node["data-paper-fetch-color"] = color
            if "ltx_underline" in node.get("class", ()):
                node["data-paper-fetch-underline"] = "true"

    # A single underlined key in the opening paragraph can mark a series
    # of underlined terms in later paragraphs of the same subsection.
    for section in article.select("section.ltx_subsubsection:has(.ltx_underline)"):
        marks = section.select(
            ":scope > .ltx_para > p.ltx_p > span.ltx_text.ltx_underline"
        )
        first = section.select_one(":scope > .ltx_para > p.ltx_p")
        if marks and marks[0].parent is first and marks[-1].parent is not first:
            for mark in marks:
                mark["data-paper-fetch-underline"] = "true"
    for legend in article.select("p.ltx_p:has(.ltx_underline):has(.ltx_ulem_uuline)"):
        section = legend.find_parent("section")
        if not section:
            continue
        for span in section.select(":scope > .ltx_para > .ltx_p > span.ltx_text"):
            if "ltx_underline" in span.get("class", ()):
                span["data-paper-fetch-underline"] = "true"
            elif "ltx_ulem_uuline" in span.get("class", ()):
                span["data-paper-fetch-underline"] = "double"


def _mark_arxiv_math(article: Tag) -> None:
    for math in _arxiv_select(article, "math_nodes"):
        if not math.find_parent("svg"):
            math["data-paper-fetch-alttext-tex"] = "1"


def _prepare_arxiv_text_styles(article: Tag) -> None:
    def style_run(node: Tag, tag: str, reset: str) -> None:
        # A caption can reset its font weight immediately after the figure label.
        run = None
        for child in list(node.contents):
            if isinstance(child, Tag) and child.css.match(reset):
                run = None
            elif isinstance(child, Tag) and child.select_one(reset):
                style_run(child, tag, reset)
                run = None
            elif run is None:
                run = Tag(name=tag)
                run["data-paper-fetch-path"] = node["data-paper-fetch-path"]
                child.wrap(run)
            else:
                run.append(child.extract())
            # A generated code run must not turn indentation beside <br>
            # into a second printed line break.
            if tag == "code" and isinstance(child, NavigableString) and "\n" in child:
                child.replace_with(re.sub(r"\s+", " ", child))

    for font, reset, tag in (
        ("ltx_font_bold", ".ltx_font_medium", "strong"),
        ("ltx_font_italic", ".ltx_font_upright", "em"),
        # MathML within typewriter text must remain independently renderable.
        ("ltx_font_typewriter", ".ltx_font_serif, math", "code"),
    ):
        for node in article.select(f".ltx_text.{font}"):
            # Listings need their printed runs intact to match the embedded source.
            if tag == "code" and node.css.match(
                ":is(.ltx_listing, pre, code, math, svg) *"
            ):
                continue
            if node.has_attr("data-paper-fetch-color"):
                continue
            if (
                node.name == "span"
                and not node.has_attr("data-paper-fetch-underline")
                and not node.select_one(reset)
            ):
                if tag == "code":
                    # LaTeXML typewriter text still folds HTML whitespace before a br.
                    node["class"].append("monospace")
                else:
                    node.name = tag
            elif node.name != tag:
                style_run(node, tag, reset)
                node["class"] = [c for c in node.get("class", ()) if c != font]


_LISTING_GLYPHS = {"’": "'", "‘": "`", "…": "...", "—": "---", "”": "''"}


def _printed_diff_line(source: str, row: Tag) -> str | None:
    """A listings escape prints a signed diff row, not literal TeX source."""
    command = re.fullmatch(
        r"~\\diff(add|remove)\{(\\hspace\*\{\d+(?:\.\d+)?cm\})?(.*)\}~", source
    )
    if not command:
        return source
    panel = row.select_one(":scope > span.ltx_inline-block:only-child")
    visible = row.get_text().removesuffix("\n")
    if not panel or panel.get_text() != visible:
        return None
    sign = "+" if command[1] == "add" else "-"
    # Keep the actual space characters. A physical width in cm does not
    # establish a number of source spaces.
    padding = r"[\u2002\u2003\u200a]+" if command[2] else ""
    if re.fullmatch(re.escape(sign) + padding + re.escape(command[3]), visible):
        return visible
    return None


def _listing_parts(text: str, lines: list[Tag]) -> list[str | Tag] | None:
    # Distinct raw runs of spaces can collapse into a single LaTeXML space.
    # Only expand one at that exact token, never across ordinary literal text.
    marked = "!*" in text and not any("!*" in row.get_text() for row in lines)
    highlighted = []
    if marked:
        clean = []
        cursor = length = 0
        for pair in re.finditer(r"!\*(.*?)\*!", text, re.S):
            clean.append(text[cursor : pair.start()])
            length += len(clean[-1])
            highlighted.append((length, length + len(pair[1])))
            clean.append(pair[1])
            length += len(pair[1])
            cursor = pair.end()
        text = "".join(clean) + text[cursor:]
    raw = text.splitlines()
    # LaTeXML omits trailing empty rows. Keep their newlines in the download.
    if len(raw) < len(lines) or any(raw[len(lines) :]):
        return None
    if not marked and r"~\diff" in text:
        for i, line in enumerate(lines):
            value = _printed_diff_line(raw[i], line)
            if value is None:
                return None
            raw[i] = value
        text = "\n".join(raw) + ("\n" if text.endswith("\n") else "")
    offset = 0
    ranges = []
    for source, row in zip(raw, lines, strict=False):
        visible = row.get_text().removesuffix("\n")
        if not marked:
            if visible.strip() == source.strip():
                continue
            visible, source = visible.strip(), source.strip()
        spaces = set()
        cursor = 0
        for t in row.strings:
            if t == " " and "ltx_lst_space" in t.parent.get("class", ()):
                spaces.add(cursor)
            cursor += len(t)
        if not marked:
            start = len(row.get_text()) - len(row.get_text().lstrip())
            spaces = {i - start for i in spaces}
        positions = [offset]
        cursor = 0
        for i, shown in enumerate(visible):
            if cursor == len(source):
                return None
            token = shown if source[cursor] == shown else _LISTING_GLYPHS.get(shown)
            if not token or not source.startswith(token, cursor):
                return None
            cursor += len(token)
            if i in spaces and not visible.startswith(" ", i + 1):
                while source.startswith(" ", cursor):
                    cursor += 1
            positions.append(offset + cursor)
        if cursor != len(source):
            return None
        if marked:
            cursor = 0
            for child in row.contents:
                end = cursor + len(child.get_text())
                if (
                    isinstance(child, Tag)
                    and end <= len(visible)
                    and "ltx_font_typewriter" in child.get("class", ())
                ):
                    if color := re.fullmatch(
                        r"font-size:\d+%;--ltx-fg-color:(#[0-9A-Fa-f]{6});",
                        str(child.get("style", "")),
                    ):
                        ranges.append(
                            (positions[cursor], positions[end], child, color[1])
                        )
                cursor = end
        offset += len(source) + 1
    if not marked:
        return [text]
    # A colour escape and the direct style runs must cover exactly the same
    # characters. Newlines stay in the code, outside the printed spans.
    if not ranges or [
        i for a, b in highlighted for i in range(a, b) if text[i] != "\n"
    ] != [i for a, b, _, _ in ranges for i in range(a, b)]:
        return None
    parts: list[str | Tag] = []
    cursor = 0
    for start, end, printed, shade in ranges:
        span = Tag(name="span")
        span["data-paper-fetch-color"] = shade
        span["data-paper-fetch-path"] = printed["data-paper-fetch-path"]
        span["data-paper-fetch-source"] = source_selector(printed)
        span.string = text[start:end]
        parts.extend((text[cursor:start], span))
        cursor = end
    parts.append(text[cursor:])
    return parts


def _listing_source(listing: Tag, control: Tag) -> list[str | Tag] | None:
    """Only use an embedded source at the position of its own typeset listing."""
    figure = listing.find_parent("figure")
    if not (
        listing.css.match(
            "figure.ltx_float.ltx_lstlisting > .ltx_flex_figure > .ltx_flex_cell > .ltx_figure_panel"
        )
        or not figure
        and listing.css.match("div.ltx_para > div.ltx_listing")
        or figure
        and (
            figure.select_one(":scope > figcaption .ltx_tag_figure")
            or (
                figure is listing.parent
                and figure.css.match("figure.ltx_float.ltx_lstlisting")
                and figure.select_one(":scope > figcaption > .ltx_tag_float")
            )
        )
    ):
        return None
    lines = listing.select(":scope > .ltx_listingline")
    if (
        not lines
        or len(control.parent.contents) != 1
        or len(listing.find_all(recursive=False)) != len(lines) + 1
        or any(s.strip() for s in listing.find_all(string=True, recursive=False))
        or listing.select_one(".ltx_listingline :not(span, em, strong)")
    ):
        return None
    try:
        text = base64.b64decode(
            str(control["href"]).split(",", 1)[1], validate=True
        ).decode()
    except ValueError:
        return None
    if "ltx_lst_numbers_left" in listing.get("class", ()):
        # Exclude only a complete gutter sequence on the comparison copy.
        # These generated numbers are not part of the Python statements.
        lines = [deepcopy(line) for line in lines]
        for number, line in enumerate(lines, 1):
            label = line.select_one(":scope > span.ltx_tag_listingline:first-child")
            if not label or label.string != str(number):
                return None
            label.decompose()
    return _listing_parts(text, lines)


def _prepare_arxiv_lists(article: Tag, sources: DocumentSources) -> dict[str, int]:
    for item in article.select("li.ltx_item"):
        if printed := item.select_one(":scope > .ltx_tag_item"):
            # In a LaTeXML operator marker the TeX annotation is an alternate
            # encoding of the glyph, not a second part of the printed label.
            if annotation := printed.select_one(
                ":scope > math.ltx_Math:only-child > semantics:only-child"
                " > mo:first-child + annotation[encoding='application/x-tex']:last-child"
            ):
                annotation.decompose()
            if printed.select_one("img.ltx_graphics") and not printed.get_text(
                strip=True
            ):
                continue
            marker = printed.get_text(strip=True)
            if item.parent.name == "ol" or not (
                marker in {"•", "◦", "—", "–", "-", "▪"}
                or (annotation is not None and marker in {"∙", "∘"})
            ):
                item["data-list-item-label"] = marker
            printed.decompose()
    listings = article.select("div.ltx_listing")
    for listing in listings:
        program_listing = "ltx_lstlisting" in listing.get("class", ())
        if program_listing:
            control = listing.select_one(
                ':scope > .ltx_listing_data > a[download][href^="data:text/plain;base64,"]'
            )
            if control and (program := _listing_source(listing, control)):
                listing.name = "pre"
                listing.clear()
                listing.extend(program)
                for token in listing.get("class", ()):
                    if token.startswith("ltx_lst_language_"):
                        listing["language"] = token.removeprefix("ltx_lst_language_")
                        break
                continue
            if control and control.string == "⬇":
                control.decompose()
            sources.unresolved_blocks.append(source_ref(listing, "code"))
        for line in listing.select(".ltx_listingline"):
            for marker in _arxiv_select(line, "listing_noise"):
                marker.decompose()
            line.name = "div"
            if program_listing:
                # A visible comment must not turn into a Markdown heading if
                # the download disagrees with the printed listing.
                code = Tag(name="code")
                code["data-paper-fetch-path"] = line["data-paper-fetch-path"]
                code.extend(list(line.contents))
                line.append(code)
    return {"listing_block_count": len(listings)}


def _equation_cell(cell: Tag, formulas: list[Tag]) -> list[Text | Tag] | None:
    """A marked phrase can mix literal text and formulae in the same alignment slot."""
    if len(formulas) == 1 and not any(
        t.strip() for t in cell.strings if not t.find_parent("math")
    ):
        return [formulas[0]]
    marked = cell.select_one(":scope > .ltx_markedasmath")
    if (
        not formulas
        or "ltx_eqn_cell" not in cell.get("class", ())
        or not marked
        or len(cell.contents) != 1
    ):
        return None
    parts: list[Text | Tag] = []
    for i, child in enumerate(marked.contents):
        if isinstance(child, Tag) and child.name == "math":
            parts.append(child)
        elif isinstance(child, str):
            if i == 0:
                role = "equation_prefix"
            elif i == len(marked.contents) - 1:
                role = "equation_suffix"
            else:
                role = "equation_join"
            parts.append(Text(source_ref(marked, role), str(child)))
        else:
            return None
    return parts


def arxiv_equation(node: Tag, base: str) -> Paragraph | None:
    """Keep a LaTeXML equation and all lines sharing its number in one display."""
    from ..extraction.source_objects import declare_image
    from ._arxiv_graphics import equation_diagrams

    table = node.find_parent("table")
    if not table or "ltx_eqn_table" not in table.get("class", ()):
        return None
    if node.name == "tbody":
        rows = node.find_all("tr", recursive=False)
        if len(rows) < 2 or not all(r.find("math") for r in rows):
            return None
        numbers = node.select(".ltx_eqn_eqno")
        if numbers:
            if len(numbers) != 1 or numbers[0].get("rowspan") != str(len(rows)):
                return None
        elif not node.get("id"):
            return None
    else:
        rows = [node]
    items: list[Inline] = []
    diagrams: list[tuple[int, Tag, str]] = []
    label = None
    for i, row in enumerate(rows):
        if i:
            items.append(Text(source_ref(row, "equation_break"), "\n"))
        for cell in row.find_all(["td", "th"], recursive=False):
            classes = cell.get("class", ())
            formulas = cell.find_all("math")
            if not formulas and not cell.get_text(strip=True):
                if "ltx_td" in classes:
                    items.append(Text(source_ref(cell, "equation_slot"), ""))
                continue
            if "ltx_eqn_eqno" in classes:
                number = cell.select_one(".ltx_tag") or cell
                label = Text(
                    source_ref(number, "formula_label"), number.get_text(strip=True)
                )
                continue
            parts = _equation_cell(cell, formulas)
            if not parts:
                return None
            for part in parts:
                if isinstance(part, Text):
                    items.append(part)
                    continue
                math, images = equation_diagrams(part, base)
                value = read_inline(math, source_ref(part, "formula"), source_url=base)
                if len(value) != 1 or not isinstance(value[0], MathInline):
                    return None
                items.append(
                    replace(
                        value[0],
                        display=True,
                        degraded=value[0].degraded or bool(images),
                    )
                )
                diagrams.extend((len(items), image, name) for image, name in images)
    if not any(isinstance(item, MathInline) for item in items):
        return None
    # Only declare objects after confirming the entire display. Otherwise a
    # later prose cell could cause an unowned image to leak into the registry.
    for offset, (position, image, name) in enumerate(diagrams):
        use = declare_image(
            image, source_ref(image, "image"), str(image["src"]), name, formula=True
        )
        items.insert(position + offset, use)
    if label:
        items.append(label)
    return Paragraph(source_ref(node, "equation"), tuple(items))


def _title_badge(article: Tag, printed_title: str | None, source_url: str) -> None:
    """A leading, unreferenced badge sits beside the complete printed title."""
    if not printed_title:
        return
    title = article.select_one(":scope > h1.ltx_title_document")
    if not title:
        return
    badge = title.select_one(
        ':scope > img.ltx_graphics.ltx_img_square[alt="[Uncaptioned image]"]:only-child, '
        ':scope > span.ltx_text:only-child > img.ltx_graphics[alt="[Uncaptioned image]"]:last-child'
    )
    if not badge or badge.get("title"):
        return
    # A logo can stand beside the title, or repeat the zero-width printed
    # name. In the latter case the actual name must remain in the heading.
    lead = badge if badge.parent is title else badge.parent
    alternate = lead.select_one(":scope > span.ltx_text.ltx_inline-block:first-child")
    if not (
        badge.css.match(".ltx_img_square:only-child")
        and not lead.get_text(strip=True)
        or (
            alternate
            and badge.css.match(".ltx_img_landscape:nth-child(2)")
            and not alternate.find(True)
            and alternate.get_text(strip=True) == lead.get_text(strip=True) != ""
            and alternate.get("style") == "width:0.0pt;--ltx-fg-color:#FFFFFF;"
        )
    ):
        return
    if (
        any(str(n).strip() for n in lead.previous_siblings)
        or normalize_text(title.get_text()) != printed_title
        or any(
            node.get("id")
            and article.find(href=urljoin(source_url, "#" + quote(node["id"])))
            for node in (lead, badge)
        )
    ):
        return
    badge.decompose()


def _terminal_declaration(section: Tag, article: Tag) -> bool:
    if section.parent is not article or not section.css.match("section.ltx_section"):
        return False
    children = section.find_all(recursive=False)
    if (
        len(children) < 2
        or not children[0].css.match(".ltx_title")
        or children[0].find(class_="ltx_tag")
        or not children[1].css.match("div.ltx_para")
        or not children[1].select_one(":scope > p.ltx_p:only-child")
    ):
        return False
    return all(
        sub.css.match("section.ltx_subsection")
        and len(sub.find_all(recursive=False)) == 2
        and sub.select_one(
            ":scope > h3.ltx_title:first-child:not(:has(.ltx_tag))"
            " + div.ltx_para:last-child > :is(p.ltx_p, ul.ltx_itemize):only-child"
        )
        is not None
        for sub in children[2:]
    )


def _mark_article_sections(article: Tag) -> None:
    # A teaser, resource list or unheaded paragraph can precede the first chapter.
    for section in article.find_all("section", recursive=False):
        section["data-paper-fetch-independent"] = ""
    # Theorems and proofs are bounded containers. After them, resume the
    # surrounding text instead of attaching the next paragraph to the h6.
    for block in article.select("div.ltx_theorem, div.ltx_proof"):
        block["data-paper-fetch-section-kind"] = ""  # inherit body or appendix
    for node in article.select(
        ".ltx_appendix, .ltx_bibliography, section#bib, .ltx_acknowledgements, .ltx_acknowledgments"
    ):
        node["data-paper-fetch-section-kind"] = "back_matter"
    # LaTeXML also emits unnumbered end statements in ordinary sections.
    # A nested acknowledgement keeps its original Methods/Conclusion owner.
    bibliography = article.select_one(":scope > section.ltx_bibliography")
    if not bibliography:
        return
    # Numbered figures after the bibliography form their own unheaded group.
    # Leaving them in the root stream would resume a pre-chapter teaser.
    tail = [
        item
        for item in bibliography.next_siblings
        if isinstance(item, Tag) or item.strip()
    ]
    if (
        tail
        and bibliography.find_previous_sibling("section", class_="ltx_section")
        and all(
            isinstance(item, Tag)
            and item.css.match("figure.ltx_figure[id]")
            and item.select_one(":scope > figcaption > .ltx_tag_figure")
            for item in tail
        )
    ):
        first = tail[0]
        end = Tag(name="section")
        end["data-paper-fetch-section-kind"] = "back_matter"
        end["data-paper-fetch-independent"] = ""
        end["data-paper-fetch-source"] = source_selector(first)
        end["data-paper-fetch-path"] = first.get("data-paper-fetch-path")
        first.insert_before(end)
        for figure in tail:
            end.append(figure.extract())
    intro = bibliography.find_next_sibling()
    if intro and intro.css.match("div.ltx_para:has(+ section.ltx_appendix)"):
        # An unheaded overview can introduce several following appendices.
        targets = {
            "#" + section["id"]
            for section in intro.find_next_siblings(
                "section", class_="ltx_appendix", id=True
            )
        }
        links = {a["href"] for a in intro.select(":scope > p.ltx_p a.ltx_ref[href]")}
        # A stand-alone paragraph between a completed article and its
        # appendix must not resume a teaser above the first section.
        unlinked = (
            not intro.find("a")
            and intro.select_one(":scope > p.ltx_p:only-child")
            and bibliography.select_one(":scope > .ltx_title, .ltx_bibitem")
            and bibliography.find_previous_sibling("section", class_="ltx_section")
        )
        if unlinked or (links and links <= targets):
            intro["data-paper-fetch-section-kind"] = "back_matter"
            intro["data-paper-fetch-independent"] = ""
    last = bibliography.find_previous_sibling()
    if last and "ltx_para" in last.get("class", []):
        # In an unheaded letter only the concluding, separate acknowledgement
        # immediately before the bibliography has evidence of a change of role.
        paragraph = last.select_one(":scope > .ltx_p:only-child")
        if paragraph:
            label = paragraph.select_one(":scope > .ltx_font_bold:first-child")
            text = " ".join(paragraph.get_text().split())
            if (
                label
                and label.get_text(strip=True).casefold().rstrip(".")
                in {
                    "acknowledgment",
                    "acknowledgement",
                    "acknowledgments",
                    "acknowledgements",
                }
            ) or (
                text.startswith("We thank ")
                and re.search(r"\bwas supported by\b.+\b(?:contracts?|grants?)\b", text)
            ):
                last["data-paper-fetch-section-kind"] = "back_matter"
        return
    while last and last.name == "section":
        heading = last.select_one(":scope > .ltx_title")
        name = normalize_text(heading.get_text()).casefold() if heading else ""
        if (
            heading
            and not heading.find(class_="ltx_tag")
            and (
                name
                in {
                    "acknowledgement",
                    "acknowledgments",
                    "acknowledgements",
                    "acknowledgments and disclosure of funding",
                    "declarations",
                    "supplementary information",
                }
                or (
                    name in {"acknowledgment", "impact statement"}
                    and _terminal_declaration(last, article)
                )
            )
        ):
            last["data-paper-fetch-section-kind"] = "back_matter"
            last = last.find_previous_sibling()
        else:
            # Inspect only the last child of an enclosing numbered section.
            children = last.find_all(recursive=False)
            last = children[-1] if children else None


def _extract_arxiv_html_markdown(
    html_text: str,
    source_url: str,
    *,
    metadata: Mapping[str, Any],
    raw: bytes | None = None,
    bitmap=None,
    catalogue: Mapping[str, Any] | None = None,
) -> ArxivHtmlExtraction:
    from ..arxiv_id import canonical_arxiv_doi
    from ..extraction.source_ledger import Resource

    sources = DocumentSources()
    sources.add(
        Resource(
            "primary",
            "html",
            raw if raw is not None else html_text.encode(),
            source_url,
        )
    )
    sources.remember_metadata(metadata)
    article_id = canonical_arxiv_doi(str(metadata.get("arxiv_id") or "")) or str(
        metadata.get("doi") or source_url
    )
    with sources.extract("arxiv", article_id, "browser_html"):
        return _read_article(
            html_text, source_url, metadata, sources, catalogue=catalogue, bitmap=bitmap
        )


def _read_article(
    html_text: str,
    source_url: str,
    metadata: Mapping[str, Any],
    sources: DocumentSources,
    *,
    bitmap=None,
    catalogue: Mapping[str, Any] | None,
) -> ArxivHtmlExtraction:
    soup = editable_html(html_text)
    article = soup.select_one("article.ltx_document")
    if not isinstance(article, Tag):
        raise ProviderFailure(
            NO_RESULT, "arXiv official HTML did not expose a LaTeXML article body."
        )

    if any(
        "an error in the conversion from latex to xml has occurred"
        in normalize_text(node.get_text(" ", strip=True)).casefold()
        for node in article.select(".ltx_ERROR")
    ):
        raise ProviderFailure(
            NO_RESULT, "arXiv official HTML was not classified as usable full text."
        )
    from ..extraction.html.object_links import prepare_retained_object_links
    from ._arxiv_authors import _clean_official_html_latexml_noise, tabular_author_cells
    from ._arxiv_metadata import (
        _extract_arxiv_html_frontmatter,
        _merge_arxiv_metadata_layers,
        mark_catalogue_frontmatter,
        verified_catalogue,
        watermarked_title,
    )
    from ._arxiv_references import _extract_arxiv_html_references

    if catalogue is None:
        printed_title = watermarked_title(soup, source_url, metadata)
    else:
        catalogue = verified_catalogue(source_url, metadata, catalogue)
        printed_title = catalogue.get("title") if catalogue else None
    mark_catalogue_frontmatter(article, catalogue)
    note_selector = (
        ".ltx_role_thanks .ltx_note_content, .ltx_authors .ltx_author_notes, "
        ".ltx_authors .ltx_personname:has(> .ltx_note.ltx_role_footnote), "
        "h1.ltx_title_document .ltx_pubnote.ltx_role_thanks"
    )
    for node in article.select(
        note_selector + ", span.ltx_note, .ltx_abstract, .ltx_classification"
    ):
        node["data-paper-fetch-source"] = source_selector(node)
    mark_source_selectors(article)
    _mark_arxiv_math(article)
    _mark_article_sections(article)
    _mark_arxiv_legends(article)
    prepare_retained_object_links(article, source_url)
    for link in article.select("a[href]"):
        href = str(link["href"])
        if not href.startswith(("#", "javascript:")):
            link["href"] = urljoin(source_url, href)
    from ._arxiv_graphics import prepare_arxiv_floats, prepare_arxiv_graphics

    # Read title-page layout before either abstract rendering or author notes
    # can register the resource-list badges as independent table graphics.
    _title_badge(article, printed_title, source_url)
    prepare_arxiv_graphics(article, source_url, bitmap)
    html_frontmatter = _extract_arxiv_html_frontmatter(
        soup,
        article,
        source_url,
        metadata=metadata,
        catalogue=catalogue,
    )
    document_title = article.select_one("h1.ltx_title_document")
    if document_title:
        for paragraph in document_title.find_previous_siblings(class_="ltx_para"):
            command = paragraph.select_one(
                ":scope > span.ltx_ERROR.undefined:first-child:has(+ p.ltx_p:last-child)"
            )
            paragraph["data-paper-fetch-section-kind"] = (
                "front_matter"
                if (
                    paragraph.select_one("p.ltx_p .ltx_graphics")
                    and paragraph.select_one("p.ltx_p a.ltx_ref[href]")
                )
                or (command and command.get_text(strip=True) == r"\reportnumber")
                else "back_matter"
            )
    for node in article.select(".ltx_abstract"):
        node["data-paper-fetch-section-kind"] = "abstract"
        if heading := node.select_one(".ltx_title_abstract"):
            heading.name = "h2"
    for field in article.select(
        "span.ltx_note_frontmatter:is(.ltx_role_journal,.ltx_role_ccs), "
        ".ltx_pubnotes_meta > .ltx_pubnotes_content > :is(.ltx_role_journal,.ltx_role_ccs), "
        "div.ltx_dates"
    ):
        selector = source_selector(field)
        for marker in field.select(".ltx_note_mark, .ltx_note_name, .ltx_note_type"):
            marker.decompose()
        value = normalize_text(field.get_text(" ", strip=True))
        if "ltx_role_ccs" in field.get("class", []):
            if value:
                html_frontmatter.setdefault("keywords", []).append(value)
            field.decompose()
        else:
            field.name = "div"
            field["data-paper-fetch-section-kind"] = "back_matter"
            field["data-paper-fetch-source"] = selector
            if "ltx_role_journal" in field.get("class", []):
                field.insert(0, "Journal: ")
    for label in article.select(":scope > div.ltx_keywords > .ltx_title_keywords"):
        # LaTeXML can print the article's keywords directly after this label.
        # Keep the original front-matter block, including its inline content.
        label.parent["data-paper-fetch-section-kind"] = "front_matter"
        terms = "".join(s for s in label.next_siblings if isinstance(s, str))
        html_frontmatter.setdefault("keywords", []).extend(
            term.strip() for term in terms.split(",") if term.strip()
        )
    for classification in article.select(".ltx_classification"):
        label = classification.select_one(".ltx_title_classification")
        if label is None:
            continue
        kind = label.get_text(strip=True).casefold()
        if kind in {"keywords", "pacs"}:
            label.decompose()
            value = normalize_text(classification.get_text(" ", strip=True))
            if kind == "keywords":
                html_frontmatter.setdefault("keywords", []).extend(
                    word.strip() for word in value.split(",") if word.strip()
                )
            else:
                classification.string = "PACS: " + value
                classification["data-paper-fetch-section-kind"] = "back_matter"
            if kind == "keywords":
                classification.decompose()
    abstract = article.select_one(".ltx_abstract")
    if (
        abstract
        and (sibling := abstract.find_next_sibling())
        and (sibling.name == "figure" or "ltx_para" in sibling.get("class", []))
    ):
        # A headingless article starts its body immediately after the abstract.
        body_heading = soup.new_tag(
            "h2", attrs={"data-paper-fetch-generated-heading": ""}
        )
        body_heading["data-paper-fetch-source"] = source_selector(sibling)
        body_heading["data-paper-fetch-path"] = sibling.get("data-paper-fetch-path")
        body_heading.string = "Full text"
        sibling.insert_before(body_heading)
    for field in article.select(
        ".ltx_creator.ltx_role_author > .ltx_annotated_personname > .ltx_role_orcid:has(a[href])"
    ):
        creator = field.parent.parent
        link = field.select_one("a[href]")
        if not link.get_text(strip=True):
            link.string = link.get("title") or link["href"]
        notes = creator.select_one(":scope > .ltx_author_notes")
        if notes is None:
            notes = soup.new_tag(
                "span",
                attrs={
                    "class": "ltx_author_notes",
                    "data-paper-fetch-source": source_selector(field),
                },
            )
            creator.append(notes)
        notes.insert(0, field.extract())
    for mark in article.select(
        ".ltx_personname > .ltx_note.ltx_role_footnotemark, "
        ".ltx_personname .ltx_td > .ltx_note.ltx_role_footnotemark"
    ):
        # A bare reference repeats the number in its pop-up, without a note.
        label = mark.select_one(":scope > sup.ltx_note_mark")
        content = mark.select_one(".ltx_note_content")
        if (
            label
            and content
            and content.select_one(
                ":scope > sup.ltx_note_mark + span.ltx_note_type + span.ltx_tag_note"
            )
        ):
            repeated = content.select(".ltx_note_mark, .ltx_tag_note")
            if (
                len(content.find_all(recursive=False)) == 3
                and all(
                    node.css.match(
                        ".ltx_tag_note > span.ltx_text.ltx_font_medium:only-child"
                    )
                    for node in content.select(
                        ".ltx_tag_note *, .ltx_note_mark *, .ltx_note_type *"
                    )
                )
                and all(
                    n.get_text(strip=True) == label.get_text(strip=True)
                    for n in repeated
                )
                and not any(
                    t.strip() for t in content.find_all(string=True, recursive=False)
                )
            ):
                mark.replace_with(label.extract())
    # One personal-name container can hold the full printed author grid,
    # unit lines and contact. Keep it once ahead of the group declarations.
    grouped = set()
    for name in article.select(".ltx_authors .ltx_personname:has(.ltx_parbox)"):
        cells = tabular_author_cells(name)
        if not cells and not name.has_attr("data-paper-fetch-byline"):
            continue
        grouped.add(id(name.find_parent(class_="ltx_creator")))
        owner = name.find_parent(class_="ltx_authors")
        name["data-paper-fetch-source"] = source_selector(name)
        name["data-paper-fetch-section-kind"] = "front_matter"
        for cell in cells:
            if cell.find_previous_sibling():
                cell.insert_before(" ")
        for row in name.select(":scope > .ltx_parbox > .ltx_p"):
            row.name = "p"
            row.parent.name = "div"
        name.name = "section"
        owner.insert_before(name.extract())
    for note in article.select(note_selector):
        selector = source_selector(note)
        text_owner = note.find_parent(class_="ltx_creator")
        for marker in note.select(".ltx_note_type, .ltx_note_mark, .ltx_tag_note"):
            if id(text_owner) in grouped and "ltx_note_mark" in marker.get("class", ()):
                continue
            if not marker.find_parent(class_="ltx_role_footnote"):
                marker.decompose()
        wrapper = soup.new_tag(
            "section",
            attrs={
                "data-paper-fetch-section-kind": "back_matter",
                "data-paper-fetch-source": selector,
            },
        )
        heading = soup.new_tag("h2", attrs={"data-paper-fetch-source": selector})
        if path := note.get("data-paper-fetch-path") or note.parent.get(
            "data-paper-fetch-path"
        ):
            wrapper["data-paper-fetch-path"] = path
            heading["data-paper-fetch-path"] = path
        heading["data-paper-fetch-generated-heading"] = ""
        heading.string = "Author notes"
        wrapper.append(heading)
        if (
            text_owner
            and (name := text_owner.select_one(".ltx_personname"))
            and name is not note
        ):
            if name.select_one("sup, sub"):
                wrapper.append(deepcopy(name))
                wrapper.append(": ")
            else:
                wrapper.append(name.get_text(" ", strip=True) + ": ")
        outer = (
            note.find_parent(class_="ltx_authors")
            or note.find_parent("h1")
            or note.find_parent(class_="ltx_role_thanks")
            or note
        )
        outer.insert_before(wrapper)
        if "ltx_personname" in note.get("class", ()):
            note.name = "p"
            wrapper.append(note.extract())
            continue
        for country in note.select(
            ".ltx_role_affiliation > .ltx_affiliation_institution + .ltx_affiliation_country"
        ):
            if isinstance(country.previous_sibling, Tag):
                country.insert_before(" ")
        for field in note.select(".ltx_contact"):
            field.name = "p"
        wrapper.extend(list(note.contents))
        if outer is not note and "ltx_role_thanks" in outer.get("class", []):
            outer.decompose()
        else:
            note.decompose()
    for name in article.select(".ltx_authors .ltx_personname:has(br.ltx_break)"):
        owner = name.find_parent(class_="ltx_authors")
        selector = source_selector(name)
        block = soup.new_tag(
            "section",
            attrs={
                "data-paper-fetch-section-kind": "front_matter",
                "data-paper-fetch-source": selector,
            },
        )
        owner.insert_before(block)
        block["data-paper-fetch-path"] = name.get("data-paper-fetch-path")
        block.append(name.extract())
    noise_diagnostics = _clean_official_html_latexml_noise(article)
    _prepare_arxiv_text_styles(article)
    extracted_references = _extract_arxiv_html_references(article, source_url)
    for item in _arxiv_select(article, "bibliography_items"):
        item.decompose()
    for bib in article.select(".ltx_bibliography, section#bib"):
        for heading in bib.select(":scope > .ltx_title_bibliography, :scope > h2"):
            if "ltx_title_bibliography" in heading.get(
                "class", []
            ) or heading.find_next_sibling(class_="ltx_biblist"):
                heading.decompose()
    counts = _prepare_arxiv_lists(article, sources)
    prepare_arxiv_floats(article, source_url)

    for selector in _arxiv_ar5iv_selectors("article_chrome"):
        for node in article.select(selector):
            node.decompose()

    evidence: list[BodyEvidence] = []
    sections = render_source_sections(article, source_url=source_url, evidence=evidence)
    assert sources.registry is not None
    extracted_assets = [
        row for row in sources.ordered_asset_rows() if not row.get("no_binary_required")
    ]
    tables = [part for obj in sources.registry.objects.values() for part in obj.parts]
    missing = sum(t.status == "missing" for t in tables)
    markdown_text, payload = source_section_payload(sections, title=None)
    merged_metadata = _merge_arxiv_metadata_layers(
        metadata, html_metadata=html_frontmatter, references=extracted_references
    )
    if payload["abstract_text"]:
        merged_metadata["abstract"] = payload["abstract_text"]
    diagnostics = assess_html_fulltext_availability(
        markdown_text,
        merged_metadata,
        title=merged_metadata.get("title"),
        confirmed_body_sections=evidence,
        provider="arxiv",
        container_tag="article",
        final_url=source_url,
    ).to_dict()
    words = sum(_markdown_word_count(p) for s in evidence for p in s.paragraphs)
    if words < MIN_HTML_MARKDOWN_WORDS:
        diagnostics.update(
            accepted=False,
            content_kind="abstract_only"
            if merged_metadata.get("abstract")
            else "metadata_only",
            reason="insufficient_body",
        )
    diagnostics.setdefault("extraction", {})
    diagnostics["extraction"] = {
        **dict(diagnostics.get("extraction") or {}),
        "parser": "latexml_html",
        "source_url": source_url,
        "word_count": _markdown_word_count(markdown_text),
        "formula_block_count": sum(
            isinstance(item, MathInline) and item.display
            for section in sections
            for item in walk_content(section.segments)
        ),
        "reference_count": len(extracted_references),
        "asset_count": len(extracted_assets),
        "abstract_sections": payload["abstract_sections"],
        "main_word_count": words,
        **noise_diagnostics,
        **counts,
        "table_block_count": len(tables),
        "table_block_rendered_count": len(tables) - missing,
        "semantic_block_loss_count": missing,
    }
    diagnostics["semantic_losses"] = {
        **payload["semantic_losses"],
        "table_semantic_loss_count": missing,
    }
    return ArxivHtmlExtraction(
        markdown_text=markdown_text,
        merged_metadata=merged_metadata,
        extracted_assets=extracted_assets,
        body_sections=payload["body_sections"],
        diagnostics=diagnostics,
        warnings=["arXiv table body unavailable."] if missing else [],
        sources=sources,
    )
