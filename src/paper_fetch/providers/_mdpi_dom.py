"""MDPI browser-workflow HTML callbacks."""

from __future__ import annotations

import copy
import json
import re
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from bs4 import BeautifulSoup, NavigableString, Tag

from ..extraction.html.formula_rules import (
    is_formula_script_node,
    is_tex_formula_script_node,
    mathml_element_from_html_node,
)
from ..extraction.html.inline import render_html_inline_node
from ..extraction.html.parsing import choose_parser
from ..extraction.html.shared import append_text_block, short_text, soup_root
from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.html.tables import render_table_markdown
from ..extraction.markdown_render.formulas import (
    html_formula_latex_from_node,
    render_html_formula_container,
)
from ..markdown.images import render_markdown_image
from ..markdown.math import protect_markdown_math, restore_markdown_math
from ..utils import normalize_text
from ._article_markdown_math import (
    render_external_mathml_expression,
)

MDPI_NOISE_PROFILE = "mdpi"

MDPI_SITE_RULE_OVERRIDES: dict[str, Any] = {
    "candidate_selectors": [
        ".html-article-content",
        "#article-contents",
        ".prose-article",
        "article",
    ],
    "remove_selectors": [
        ".profile-card-content",
        ".sciprofiles-link",
        ".article-menu",
        ".article__menu",
        ".article-sidebar",
        ".js-browse-figures",
        ".openpopupgallery",
        ".UI_BrowseArticleFigures",
        ".article-citation",
        ".article-metrics",
        ".altmetric-embed",
        ".social-share",
        ".share",
        "#Article_Metrics",
        "#table_of_contents",
        "ul.html-nav",
        "[data-reveal-id*='share']",
        "[data-reveal-id*='help']",
        "[id*='share-modal']",
        "[id*='recommended-articles']",
    ],
    "drop_keywords": {
        "article-menu",
        "article-toolbar",
        "browse-figures",
        "download-citation",
        "main-share",
        "metrics",
        "recommended-articles",
        "sciprofiles",
        "supplementary-modal",
    },
    "drop_text": {
        "Browse Figures",
        "Download PDF",
        "Download XML",
        "Download Citation",
        "Article Metrics",
        "Share and Cite",
        "Submit to this Journal",
    },
}

# SITE_UI_COPY_REGRESSION_MARKER: MDPI-owned article toolbar labels; keep tied to provider cleanup tests.
# STRUCTURAL_UI_COPY_HOOK: provider cleanup policy removes these only from MDPI article chrome.
MDPI_MARKDOWN_PROMO_TOKENS = (
    "browse figures",
    "download citation",
    "download pdf",
    "download xml",
    "share and cite",
    "submit to this journal",
    "article metrics",
    "sciprofiles",
)

MDPI_FRONT_MATTER_EXACT_TEXTS = (
    "article",
    "open access",
    "review",
    "communication",
)

MDPI_FRONT_MATTER_CONTAINS_TOKENS = (
    "academic editor",
    "check for updates",
    "received:",
    "revised:",
    "accepted:",
    "published:",
)

# SITE_UI_COPY_REGRESSION_MARKER: MDPI-owned post-content navigation labels.
# STRUCTURAL_UI_COPY_HOOK: provider cleanup policy uses these as post-body boundaries, not global denylist text.
MDPI_POST_CONTENT_BREAK_TOKENS = (
    "article metrics",
    "further information",
    "mdpi and acs style",
    "submit to this journal",
)

MDPI_EXTRACTION_CLEANUP_SELECTORS = (
    ".profile-card-content",
    ".sciprofiles-link",
    ".js-browse-figures",
    ".openpopupgallery",
    ".UI_BrowseArticleFigures",
    ".google-scholar",
    ".cross-ref",
    ".pub_med",
    "#table_of_contents",
    "ul.html-nav",
    "[data-reveal-id*='share']",
    "[data-reveal-id*='help']",
)

MDPI_SUPPLEMENTARY_TEXT_TOKENS = (
    "supplementary materials",
    "supplementary material",
    "table s",
    "figure s",
)

_ARTICLE_CONTAINER_SELECTORS = (
    ".html-article-content",
    "#article-contents",
    ".prose-article",
    "article",
)
_ABSTRACT_SELECTORS = (
    ".html-abstract",
    "section#html-abstract",
    "#html-abstract",
    "[id='Abstract']",
    ".art-abstract",
)
_NOISY_ANCHOR_CLASSES = {
    "cross-ref",
    "google-scholar",
    "pub_med",
}
_MDPI_INLINE_IMAGE_ATTRS = (
    "data-original",
    "data-large",
    "data-full-size",
    "data-fullsize",
    "data-lg-src",
    "data-hi-res-src",
    "data-lsrc",
    "data-src",
    "src",
)
_MDPI_DISPLAY_LABEL_PATTERN = re.compile(
    r"^\s*(?P<kind>Fig(?:ure)?\.?|Table)\s*(?P<number>[A-Za-z]?\d+[A-Za-z]?(?:\.\d+[A-Za-z]?)*|[A-Za-z]\.\d+[A-Za-z]?)(?P<punct>[.:])?\s*(?P<caption>.*)$",
    flags=re.IGNORECASE | re.DOTALL,
)
_MDPI_DISPLAY_REF_TEMPLATE = r"\b(?:{kind})\s*\.?\s*{number}\b"
_MDPI_DISPLAY_BLOCK_ATTR = "data-paper-fetch-mdpi-display-object"
_MDPI_FORMULA_BLOCK_ATTR = "data-paper-fetch-mdpi-formula-block"
_MDPI_DISPLAY_SECTION_TYPES = {"display-objects"}
_MDPI_DISPLAY_SECTION_IDS = {"figures", "figuresandtables"}
_MDPI_INLINE_WRAPPER_NAMES = ("div", "span")
_MDPI_NON_INLINE_DESCENDANT_NAMES = {
    "article",
    "aside",
    "blockquote",
    "dd",
    "dl",
    "dt",
    "figcaption",
    "figure",
    "footer",
    "form",
    "header",
    "li",
    "main",
    "ol",
    "p",
    "pre",
    "section",
    "table",
    "tbody",
    "td",
    "tfoot",
    "th",
    "thead",
    "tr",
    "ul",
}
_MDPI_NON_INLINE_WRAPPER_CLASSES = {
    "html-disp-formula-info",
    "html-fig-wrap",
    "html-fig_show",
    "html-table-wrap",
    "html-table_show",
    "html-array_table",
    "html-fn_group",
}


@dataclass
class _MdpiDisplayObject:
    kind: str
    key: str
    label: str
    caption: str
    node: Tag
    source_index: int
    ids: tuple[str, ...] = ()


def _class_tokens(node: Tag) -> set[str]:
    raw_classes = node.get("class") or []
    if isinstance(raw_classes, str):
        return {
            normalize_text(item).lower()
            for item in raw_classes.split()
            if normalize_text(item)
        }
    return {
        normalize_text(str(item)).lower()
        for item in raw_classes
        if normalize_text(str(item))
    }


def _has_class(node: Tag, class_name: str) -> bool:
    return class_name.lower() in _class_tokens(node)


def _extract_title(
    soup: BeautifulSoup, metadata: Mapping[str, Any] | None
) -> str | None:
    for selector, attr in (
        ("meta[name='citation_title']", "content"),
        ("meta[name='dc.title']", "content"),
        ("meta[property='og:title']", "content"),
    ):
        node = soup.select_one(selector)
        if node is not None:
            title = normalize_text(str(node.get(attr) or ""))
            if title:
                return title
    node = soup.select_one("h1")
    if node is not None:
        title = normalize_text(node.get_text(" ", strip=True))
        if title:
            return title
    title = normalize_text(str((metadata or {}).get("title") or ""))
    return title or None


def _select_article_container(soup: BeautifulSoup) -> Tag | None:
    for selector in _ARTICLE_CONTAINER_SELECTORS:
        node = soup.select_one(selector)
        if isinstance(node, Tag) and normalize_text(node.get_text(" ", strip=True)):
            return node
    return None


def _new_article_soup() -> tuple[BeautifulSoup, Tag]:
    soup = BeautifulSoup("<article></article>", choose_parser())
    article = soup.find("article")
    if not isinstance(article, Tag):
        raise HtmlExtractionFailure(
            "article_container_not_found",
            "Could not allocate MDPI article container.",
        )
    return soup, article


def _append_fragment(destination: Tag, html_text: str) -> None:
    fragment = BeautifulSoup(html_text, choose_parser())
    source = fragment.body if fragment.body is not None else fragment
    for child in list(source.contents):
        destination.append(child)


def _copy_node(node: Tag) -> Tag | None:
    copied = copy.deepcopy(node)
    if not isinstance(copied, Tag):
        return None
    wrapper = BeautifulSoup("", choose_parser())
    wrapper.append(copied)
    return copied


def _retained_mdpi_statement(node: Tag) -> bool:
    heading = node.find(re.compile(r"^h[1-6]$"))
    return heading is not None and normalize_text(
        heading.get_text(" ", strip=True)
    ).casefold() in {
        "data availability statement",
        "data availability",
        "code availability statement",
        "code availability",
        "abbreviations",
        "author contributions",
        "funding",
        "acknowledgments",
        "acknowledgements",
        "conflicts of interest",
        "institutional review board statement",
        "informed consent statement",
        "supplementary materials",
    }


def _mdpi_retained_link_targets(soup: Tag) -> dict[str, str]:
    targets = {
        str(node["id"]): str(node["id"])
        for node in soup.select("#html-references_list li[id]")
    }
    for wrapper in soup.select(".html-table-wrap[id]"):
        target = str(wrapper["id"])
        targets[target] = target
        for link in wrapper.select('[href^="#"]'):
            popup_id = _href_fragment(link["href"])
            popup = soup.find(id=popup_id)
            if isinstance(popup, Tag) and "html-table_show" in popup.get("class", []):
                # Link to the visible owner, not a hidden lightbox body.
                targets[popup_id] = target
    return targets


def _restore_mdpi_lazy_math(soup: BeautifulSoup, container: Tag) -> None:
    if container.find("mjx-lazy") is None:
        return
    payload = soup.select_one("script#__NUXT_DATA__")
    canonical = soup.select_one("link[rel=canonical][href]")
    if payload is None or canonical is None:
        return
    article_key = (
        urllib.parse.urlsplit(canonical["href"]).path.strip("/").replace("/", "-")
    )
    try:
        state = json.loads(payload.string or "")
        nuxt = state[state[0][1]]
        data = state[nuxt["data"]]
        records = state[data[1]]
        article_record = state[records[article_key]]
        contents = state[article_record["contents"]]
    except (ValueError, IndexError, KeyError, TypeError):
        return
    if not isinstance(contents, str):
        return
    original = BeautifulSoup(contents, choose_parser())
    owners = {node["id"]: node for node in original.select("[id]") if node["id"]}
    # MathJax replaces a math element in-place. Match its host within the
    # nearest identified formula, paragraph, section or table cell.
    for wrapper in container.select("mjx-container:has(> mjx-lazy)"):
        host = wrapper.parent
        path = []
        while isinstance(host, Tag) and host.get("id") not in owners:
            path.append((host.name, len(host.find_previous_siblings(host.name))))
            host = host.parent
        if not isinstance(host, Tag):
            continue
        peer = owners[host["id"]]
        for tag, index in reversed(path):
            siblings = peer.find_all(tag, recursive=False)
            if index >= len(siblings):
                break
            peer = siblings[index]
        else:
            originals = peer.find_all("math", recursive=False)
            slots = wrapper.parent.find_all(["mjx-container", "math"], recursive=False)
            if len(originals) == len(slots):
                index = next(i for i, slot in enumerate(slots) if slot is wrapper)
                wrapper.replace_with(copy.deepcopy(originals[index]))


def _article_container_html(
    html_text: str,
    metadata: Mapping[str, Any] | None,
    source_url: str = "",
) -> tuple[str, str | None, str | None, int]:
    soup = BeautifulSoup(html_text, choose_parser())
    from ..extraction.html.object_links import prepare_retained_object_links

    prepare_retained_object_links(
        soup, source_url, aliases=_mdpi_retained_link_targets(soup)
    )
    title = _extract_title(soup, metadata)
    source_container = _select_article_container(soup)
    if source_container is None:
        raise HtmlExtractionFailure(
            "article_container_not_found",
            "Could not identify the main MDPI article container.",
        )

    _restore_mdpi_lazy_math(soup, source_container)
    article_soup, article = _new_article_soup()
    if title:
        title_node = article_soup.new_tag("h1")
        title_node.string = title
        article.append(title_node)

    old_style_body_nodes: list[Tag] = []
    old_style_display_nodes: list[Tag] = []
    seen_old_style_nodes: set[int] = set()
    for selector in (
        ".art-abstract",
        ".html-body",
    ):
        for node in source_container.select(selector):
            if not isinstance(node, Tag) or id(node) in seen_old_style_nodes:
                continue
            seen_old_style_nodes.add(id(node))
            old_style_body_nodes.append(node)
    for selector in (
        "section[type='display-objects']",
        "#Figures",
        "#FiguresandTables",
    ):
        for node in source_container.select(selector):
            if not isinstance(node, Tag) or id(node) in seen_old_style_nodes:
                continue
            seen_old_style_nodes.add(id(node))
            old_style_display_nodes.append(node)
    # Older MDPI templates place scientific appendices beside .html-body,
    # outside FiguresandTables. Copy only labelled appendices, not generic
    # html-back sections such as supplementary downloads or site declarations.
    old_style_appendices: list[Tag] = []
    for node in source_container.select(
        "section[id^='app'], section.html-notes, section.html-ack, section#html-glossary"
    ):
        heading = node.find(re.compile(r"^h[1-6]$"))
        if (
            _retained_mdpi_statement(node)
            or (
                heading is not None
                and normalize_text(heading.get_text(" ", strip=True))
                .lower()
                .startswith("supplementary")
            )
            or (
                heading is not None
                and normalize_text(heading.get_text(" ", strip=True))
                .lower()
                .startswith("appendix")
            )
        ):
            if not any(
                parent is copied
                for parent in node.parents
                for copied in [*old_style_body_nodes, *old_style_appendices]
            ):
                old_style_appendices.append(node)
    content_nodes = (
        [*old_style_body_nodes, *old_style_appendices, *old_style_display_nodes]
        if old_style_body_nodes
        else [source_container]
    )
    for node in content_nodes:
        copied = _copy_node(node)
        if copied is None:
            continue
        _normalize_mdpi_dom(copied)
        _append_fragment(article, str(copied))
    _append_mdpi_external_tables(soup, source_container, article)
    if len(article.find_all(True)) <= 1:
        raise HtmlExtractionFailure(
            "article_container_not_found",
            "Could not copy the main MDPI article content.",
        )
    _normalize_mdpi_dom(article)
    article_text_length = len(" ".join(article.stripped_strings))
    abstract_text = _extract_abstract_text(article)
    return str(article), title, abstract_text, article_text_length


def _append_mdpi_external_tables(
    soup: BeautifulSoup, source_container: Tag, article: Tag
) -> None:
    external_tables = {
        str(popup["id"]): popup
        for popup in soup.select(".html-table_show[id]")
        if all(parent is not source_container for parent in popup.parents)
    }
    for wrapper in article.select(".html-table-wrap[id]"):
        target = f"table_body_display_{wrapper['id']}"
        popup = external_tables.get(target)
        if popup is not None and _popup_for_wrapper(wrapper, {target: popup}) is popup:
            article.append(copy.deepcopy(popup))
            del external_tables[target]


def _extract_abstract_text(container: Tag) -> str | None:
    for selector in _ABSTRACT_SELECTORS:
        node = container.select_one(selector)
        if isinstance(node, Tag):
            copied = _copy_node(node) or node
            for keyword_node in list(
                copied.select("#html-keywords, #html-keywords-title")
            ):
                keyword_node.decompose()
            from ._html_section_markdown import render_retained_text_from_html

            text = render_retained_text_from_html(copied)
            if text:
                return normalize_text(
                    re.sub(r"^Abstract\s*:?\s*", "", text, flags=re.IGNORECASE)
                )
    return None


def _normalize_mdpi_dom(container: Tag) -> None:
    for definition_list in list(
        container.select("dl.html-simple, dl.html-bullet, dl.html-order")
    ):
        terms = definition_list.find_all("dt", recursive=False)
        definitions = definition_list.find_all("dd", recursive=False)
        labels = [short_text(term) for term in terms]
        ordered = bool(labels) and all(
            re.fullmatch(r"\(?\d+\)?[.)]?", label) for label in labels
        )
        bullets = bool(labels) and all(label in {"–", "-", "•"} for label in labels)
        if len(terms) != len(definitions) or not (ordered or bullets):
            continue
        definition_list.name = "ol" if ordered else "ul"
        for term, definition in zip(terms, definitions, strict=True):
            if ordered:
                match = re.search(r"\d+", short_text(term))
                assert match is not None
                definition["value"] = match[0]
            term.decompose()
            definition.name = "li"
        if definition_list.find_parent(["td", "th"]) is not None:
            for item in definitions:
                item.insert_before(Tag(name="br"))
                item.insert_before(NavigableString("• "))
    for table in list(container.select("#html-glossary table")):
        block = Tag(name="div", attrs={"data-paper-fetch-markdown": "1"})
        block.string = render_table_markdown(table, label="", caption="")
        table.replace_with(block)
    for image in container.select("table img"):
        url = _mdpi_image_url(image, "https://www.mdpi.com")
        if url:
            image["src"] = url
    _normalize_mdpi_mathjax_groups(container)
    # Scientific data/code statements share html-notes with author/ethics UI in
    # both captured MDPI templates. Preserve just the explicitly labelled notes.
    from ._html_section_markdown import render_retained_text_from_html

    for section in container.select("section.html-notes, section#html-glossary"):
        if _retained_mdpi_statement(section):
            section["class"] = [
                c for c in section.get("class", []) if c != "html-notes"
            ]
            for paragraph in section.select(".html-p, p"):
                text = render_retained_text_from_html(paragraph)
                paragraph.clear()
                paragraph.append(text)
                paragraph["data-paper-fetch-markdown"] = "1"
    for selector in MDPI_EXTRACTION_CLEANUP_SELECTORS:
        for node in list(container.select(selector)):
            node.decompose()

    for node in list(container.select("#html-keywords")):
        node.decompose()

    for button in container.select(".html-fig-wrap button.html-media-button"):
        for image in button.find_all("img"):
            button.insert_before(image.extract())

    for node in list(
        container.find_all(
            ["script", "style", "noscript", "template", "iframe", "form", "button"]
        )
    ):
        node.decompose()

    for anchor in list(container.find_all("a")):
        if not isinstance(anchor, Tag):
            continue
        classes = {
            normalize_text(str(value)).lower() for value in anchor.get("class") or []
        }
        href = normalize_text(str(anchor.get("href") or "")).lower()
        text = normalize_text(anchor.get_text(" ", strip=True)).lower()
        if classes & _NOISY_ANCHOR_CLASSES or "scholar.google." in href:
            anchor.decompose()
            continue
        if text in {"google scholar", "crossref", "pubmed"}:
            anchor.decompose()

    _remove_mdpi_abstract_title_colon(container)
    _normalize_mdpi_section_heading_levels(container)
    _normalize_mdpi_formula_dom(container)
    _split_mdpi_paragraph_display_blocks(container)
    _normalize_mdpi_display_objects(container)

    for node in list(container.select(".html-fig-wrap")):
        if isinstance(node, Tag):
            node.name = "figure"
            caption = node.select_one(".html-fig_description")
            if isinstance(caption, Tag):
                caption.name = "figcaption"

    for node in list(container.select(".html-p, div[role='paragraph']")):
        if (
            isinstance(node, Tag)
            and normalize_text(node.name).lower() == "div"
            and node.find(["div", "p"], recursive=False) is None
        ):
            node.name = "p"

    _normalize_mdpi_inline_block_wrappers(container)

    for node in list(container.select(".html-italic")):
        if isinstance(node, Tag) and normalize_text(node.name).lower() == "span":
            node.name = "em"

    for node in list(container.select(".html-bold")):
        if isinstance(node, Tag) and normalize_text(node.name).lower() == "span":
            node.name = "strong"


def _is_mdpi_paragraph_context(node: Tag) -> bool:
    name = normalize_text(node.name or "").lower()
    role = normalize_text(str(node.get("role") or "")).lower()
    return (
        name == "p"
        or _has_class(node, "html-p")
        or (name == "div" and role == "paragraph")
    )


def _is_mdpi_non_inline_wrapper_node(node: Tag) -> bool:
    name = normalize_text(node.name or "").lower()
    if not name:
        return True
    if re.fullmatch(r"h[1-6]", name):
        return True
    if name in _MDPI_NON_INLINE_DESCENDANT_NAMES:
        return True
    if name == "img":
        return True
    if (
        name == "math"
        and normalize_text(str(node.get("display") or "")).lower() == "block"
    ):
        return True
    if node.get(_MDPI_DISPLAY_BLOCK_ATTR):
        return True
    if _class_tokens(node) & _MDPI_NON_INLINE_WRAPPER_CLASSES:
        return True
    role = normalize_text(str(node.get("role") or "")).lower()
    return role in {"figure", "list", "listitem", "math", "table"}


def _is_mdpi_inline_block_wrapper(node: Tag) -> bool:
    name = normalize_text(node.name or "").lower()
    if name not in _MDPI_INLINE_WRAPPER_NAMES:
        return False
    if _is_mdpi_non_inline_wrapper_node(node):
        return False
    for descendant in node.find_all(True):
        if isinstance(descendant, Tag) and _is_mdpi_non_inline_wrapper_node(descendant):
            return False
    return bool(normalize_text(node.get_text(" ", strip=True)) or node.find("math"))


def _normalize_mdpi_inline_block_wrappers(container: Tag) -> None:
    paragraphs = [
        node
        for node in container.find_all(True)
        if isinstance(node, Tag) and _is_mdpi_paragraph_context(node)
    ]
    if _is_mdpi_paragraph_context(container):
        paragraphs.insert(0, container)

    for paragraph in paragraphs:
        wrappers = [
            node
            for node in paragraph.find_all(_MDPI_INLINE_WRAPPER_NAMES)
            if isinstance(node, Tag)
        ]
        for wrapper in reversed(wrappers):
            if _is_mdpi_inline_block_wrapper(wrapper):
                wrapper.name = "span"


def _render_mdpi_inline_text(node: Tag | None) -> str:
    if node is None:
        return ""
    protected, expressions = protect_markdown_math(
        render_html_inline_node(
            node,
            policy="body",
            render_text_styles=False,
            break_render=" ",
        )
    )
    return restore_markdown_math(normalize_text(protected), expressions)


def _render_mdpi_mathml_latex(node: Tag, *, display_mode: bool) -> str:
    source = html_formula_latex_from_node(node)
    if source:
        return source
    element = mathml_element_from_html_node(node)
    if element is None:
        return ""
    return render_external_mathml_expression(element, display_mode=display_mode)


def _mdpi_formula_label(node: Tag) -> str:
    for selector in ("label", ".l", ".html-formula-number"):
        label_node = node.select_one(selector)
        if isinstance(label_node, Tag):
            label = short_text(label_node)
            if label:
                return label
    return ""


def _mdpi_markdown_formula_replacement(
    node: Tag,
    *,
    display_mode: bool,
    label: str = "",
) -> Tag | NavigableString | None:
    latex = _render_mdpi_mathml_latex(node, display_mode=display_mode)
    if not latex:
        return None
    if not display_mode:
        raw = Tag(name="span", attrs={"data-paper-fetch-markdown": "1"})
        raw.string = f"${latex}$"
        return raw

    soup = soup_root(node)
    if soup is None:
        return None
    replacement = soup.new_tag("div")
    replacement[_MDPI_FORMULA_BLOCK_ATTR] = "1"
    replacement["data-paper-fetch-markdown"] = "1"
    for line in ("$$", latex, "$$"):
        append_text_block(replacement, line, soup=soup)
    normalized_label = normalize_text(label)
    if normalized_label:
        append_text_block(replacement, normalized_label, soup=soup)
    return replacement


def _mdpi_formula_content_node(node: Tag) -> Tag:
    content = node.select_one(".f")
    if isinstance(content, Tag):
        return content
    return node


def _mdpi_html_formula_text(node: Tag) -> str:
    content_node = _mdpi_formula_content_node(node)
    rendered = _render_mdpi_inline_text(content_node)
    if rendered:
        return rendered
    copied = _copy_node(content_node)
    if copied is None:
        return ""
    for label_node in list(copied.select("label, .l, .html-formula-number")):
        label_node.decompose()
    return normalize_text(copied.get_text(" ", strip=True))


def _mdpi_formula_text_replacement(node: Tag, *, label: str = "") -> Tag | None:
    formula_text = _mdpi_html_formula_text(node)
    if not formula_text:
        return None
    soup = soup_root(node)
    if soup is None:
        return None
    replacement = soup.new_tag("div")
    replacement[_MDPI_FORMULA_BLOCK_ATTR] = "1"
    replacement["data-paper-fetch-markdown"] = "1"
    append_text_block(replacement, formula_text, soup=soup)
    normalized_label = normalize_text(label)
    if normalized_label:
        append_text_block(replacement, normalized_label, soup=soup)
    return replacement


def _normalize_mdpi_mathjax_groups(container: Tag) -> None:
    """Keep one source representation for an identified MathJax sibling group."""
    for script in list(container.find_all("script")):
        if not is_formula_script_node(script):
            continue
        script_id = str(script.get("id") or "")
        if not script_id.startswith("MathJax-Element-"):
            continue
        frame = script.find_previous_sibling()
        if not isinstance(frame, Tag):
            continue
        frame_node = frame.select_one(".MathJax") or frame
        if str(frame_node.get("id") or "") != f"{script_id}-Frame":
            continue
        preview = frame.find_previous_sibling()
        if not isinstance(preview, Tag) or not _has_class(preview, "MathJax_Preview"):
            preview = None
        display = _has_class(frame, "MathJax_Display") or "mode=display" in str(
            script.get("type") or ""
        )

        math_node = preview.find("math") if preview is not None else None
        if not isinstance(math_node, Tag) or not normalize_text(math_node.get_text()):
            math_node = None
            if not is_tex_formula_script_node(script):
                source = BeautifulSoup(str(script.string or ""), choose_parser())
                math_node = source.find("math")
        if isinstance(math_node, Tag) and normalize_text(math_node.get_text()):
            replacement: Tag | NavigableString = math_node.extract()
            if display:
                replacement["display"] = "block"
        else:
            soup = soup_root(script)
            if soup is None:
                continue
            replacement = soup.new_tag("div" if display else "span")
            replacement["class"] = ["disp-formula" if display else "inline-equation"]
            if is_tex_formula_script_node(script):
                tex = soup.new_tag("tex-math")
                tex.string = str(script.string or "")
                replacement.append(tex)
            rendered = render_html_formula_container(replacement)
            if display:
                replacement.clear()
                replacement.attrs = {
                    _MDPI_FORMULA_BLOCK_ATTR: "1",
                    "data-paper-fetch-markdown": "1",
                }
                for line in rendered.strip().splitlines():
                    append_text_block(replacement, line, soup=soup)
            else:
                replacement = Tag(name="span", attrs={"data-paper-fetch-markdown": "1"})
                replacement.string = rendered
        frame.replace_with(replacement)
        if preview is not None:
            preview.decompose()
        script.decompose()


def _normalize_mdpi_formula_dom(container: Tag) -> None:
    for formula in list(container.select(".html-disp-formula-info")):
        if not isinstance(formula, Tag) or formula.parent is None:
            continue
        replacement = _mdpi_markdown_formula_replacement(
            formula,
            display_mode=True,
            label=_mdpi_formula_label(formula),
        )
        if replacement is None:
            replacement = _mdpi_formula_text_replacement(
                formula,
                label=_mdpi_formula_label(formula),
            )
        if replacement is not None:
            formula.replace_with(replacement)

    for math_node in list(container.select("math[display='block']")):
        if not isinstance(math_node, Tag) or math_node.parent is None:
            continue
        replacement = _mdpi_markdown_formula_replacement(
            math_node,
            display_mode=True,
        )
        if replacement is not None:
            math_node.replace_with(replacement)

    for math_node in list(container.find_all("math")):
        if not isinstance(math_node, Tag) or math_node.parent is None:
            continue
        replacement = _mdpi_markdown_formula_replacement(
            math_node,
            display_mode=False,
        )
        if replacement is not None:
            math_node.replace_with(replacement)


def _copy_mdpi_paragraph_attrs(node: Tag) -> dict[str, Any]:
    attrs: dict[str, Any] = {}
    for key, value in (getattr(node, "attrs", None) or {}).items():
        if key == "id":
            continue
        attrs[key] = copy.copy(value)
    return attrs


def _mdpi_node_has_renderable_content(node: Tag) -> bool:
    return bool(
        normalize_text(node.get_text(" ", strip=True))
        or node.find("img")
        or node.find("math")
    )


def _new_mdpi_split_paragraph(source: Tag, soup: BeautifulSoup) -> Tag:
    paragraph = soup.new_tag("p")
    paragraph.attrs.update(_copy_mdpi_paragraph_attrs(source))
    return paragraph


def _flush_mdpi_split_paragraph(
    parts: list[Tag],
    paragraph: Tag,
    source: Tag,
    soup: BeautifulSoup,
) -> Tag:
    if _mdpi_node_has_renderable_content(paragraph):
        parts.append(paragraph)
    return _new_mdpi_split_paragraph(source, soup)


def _is_mdpi_formula_block_node(node: Tag) -> bool:
    return bool(node.get(_MDPI_FORMULA_BLOCK_ATTR))


def _split_mdpi_paragraph_display_blocks(container: Tag) -> None:
    soup = soup_root(container)
    if soup is None:
        return
    for paragraph in list(container.select(".html-p, div[role='paragraph'], p")):
        if not isinstance(paragraph, Tag) or paragraph.parent is None:
            continue
        formula_blocks = [
            child
            for child in paragraph.find_all(True, recursive=False)
            if isinstance(child, Tag) and _is_mdpi_formula_block_node(child)
        ]
        if not formula_blocks:
            continue

        parts: list[Tag] = []
        current = _new_mdpi_split_paragraph(paragraph, soup)
        for child in list(paragraph.contents):
            if isinstance(child, Tag) and _is_mdpi_formula_block_node(child):
                current = _flush_mdpi_split_paragraph(parts, current, paragraph, soup)
                parts.append(child.extract())
                continue
            current.append(child.extract())
        _flush_mdpi_split_paragraph(parts, current, paragraph, soup)

        if not parts:
            paragraph.decompose()
            continue
        for part in reversed(parts):
            paragraph.insert_after(part)
        paragraph.decompose()


def _display_label_kind(kind: str) -> str:
    return "Table" if normalize_text(kind).lower() == "table" else "Figure"


def _split_mdpi_display_label_caption(kind: str, text: str) -> tuple[str, str]:
    normalized = normalize_text(text)
    if not normalized:
        return "", ""
    match = _MDPI_DISPLAY_LABEL_PATTERN.match(normalized)
    if match is None:
        return "", normalized
    raw_kind = match.group("kind")
    label_kind = "Table" if raw_kind.lower().startswith("table") else "Figure"
    if label_kind.lower() != _display_label_kind(kind).lower():
        label_kind = _display_label_kind(kind)
    label = f"{label_kind} {match.group('number')}."
    caption = normalize_text(match.group("caption"))
    return label, caption


def _mdpi_display_label_number(label: str) -> str:
    match = _MDPI_DISPLAY_LABEL_PATTERN.match(label)
    return normalize_text(match.group("number")) if match is not None else ""


def _mdpi_display_label_from_id(kind: str, node_id: str) -> str:
    suffix = "t" if kind == "table" else "f"
    match = re.search(
        rf"[-_]{suffix}0*([1-9]\d*[A-Za-z]?)$",
        normalize_text(node_id),
        flags=re.IGNORECASE,
    )
    if match is None:
        return ""
    return f"{_display_label_kind(kind)} {match.group(1)}."


def _mdpi_display_key(kind: str, label: str, node_id: str, index: int) -> str:
    if node_id:
        return node_id
    number = _mdpi_display_label_number(label)
    if number:
        return f"{kind}:{number.lower()}"
    return f"{kind}:source:{index}"


def _mdpi_caption_node_text(node: Tag | None) -> str:
    if not isinstance(node, Tag):
        return ""
    text = _render_mdpi_inline_text(node)
    return text or short_text(node)


def _figure_caption_node(wrapper: Tag) -> Tag | None:
    for selector in (".html-fig_description", "figcaption", ".html-caption"):
        node = wrapper.select_one(selector)
        if isinstance(node, Tag):
            return node
    return None


def _figure_display_object(wrapper: Tag, index: int) -> _MdpiDisplayObject | None:
    node_id = normalize_text(str(wrapper.get("id") or ""))
    caption_node = _figure_caption_node(wrapper)
    caption_text = _mdpi_caption_node_text(caption_node)
    label, caption = _split_mdpi_display_label_caption("figure", caption_text)
    if not label:
        label = _mdpi_display_label_from_id("figure", node_id)
    if not label and not wrapper.find("img"):
        return None
    return _MdpiDisplayObject(
        kind="figure",
        key=_mdpi_display_key("figure", label, node_id, index),
        label=label or "Figure",
        caption=caption,
        node=wrapper,
        source_index=index,
        ids=tuple(item for item in (node_id,) if item),
    )


def _href_fragment(value: str | None) -> str:
    href = normalize_text(str(value or ""))
    if not href.startswith("#"):
        return ""
    return urllib.parse.unquote(href[1:])


def _popup_for_wrapper(wrapper: Tag, popup_by_id: Mapping[str, Tag]) -> Tag | None:
    for node in wrapper.find_all(attrs={"href": True}):
        if not isinstance(node, Tag):
            continue
        fragment = _href_fragment(str(node.get("href") or ""))
        popup = popup_by_id.get(fragment)
        if isinstance(popup, Tag):
            return popup
    return None


def _table_caption_node(wrapper: Tag, popup: Tag | None) -> Tag | None:
    for root in (wrapper, popup):
        if not isinstance(root, Tag):
            continue
        for selector in (".html-table_wrap_discription", ".html-caption", "caption"):
            node = root.select_one(selector)
            if isinstance(node, Tag):
                return node
    return None


def _first_mdpi_image_url(node: Tag | None) -> str:
    if not isinstance(node, Tag):
        return ""
    if node.name == "img":
        return _mdpi_image_url(node, "")
    image = node.find("img")
    return _mdpi_image_url(image, "") if isinstance(image, Tag) else ""


def _dedupe_mdpi_text_lines(text: str) -> list[str]:
    lines: list[str] = []
    seen: set[str] = set()
    for line in normalize_text(text).splitlines():
        normalized = normalize_text(line)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        lines.append(normalized)
    return lines


def _render_mdpi_table_object_markdown(
    wrapper: Tag,
    popup: Tag | None,
    *,
    label: str,
    caption: str,
) -> str:
    table = popup.find("table") if isinstance(popup, Tag) else None
    if not isinstance(table, Tag):
        table = wrapper.find("table")
    if isinstance(table, Tag):
        # Some chemical-property tables put key/value pairs in thead.
        # Preserve their row relationships when a value is a structure image.
        head = table.find("thead", recursive=False)
        if head and head.select_one("th + th img") and len(head.select("tr")) > 1:
            head.name = "tbody"
            for th in head.select("th"):
                th.name = "td"
        rendered = normalize_text(
            render_table_markdown(table, label=label, caption=caption)
        )
        if rendered and ("|" in rendered or "\n- " in rendered):
            from ._html_section_markdown import render_retained_text_from_html

            notes = (popup if isinstance(popup, Tag) else wrapper).select(
                ".html-table_foot"
            )
            rendered = "\n\n".join(
                [
                    rendered,
                    *(render_retained_text_from_html(note) for note in notes),
                ]
            ).strip()
            return rendered

    image_url = _first_mdpi_image_url(wrapper) or _first_mdpi_image_url(popup)
    if image_url:
        image_line = render_markdown_image("table", label or "Table", image_url)
        heading = f"**{label}** {caption}".strip() if label else caption
        return normalize_text(
            "\n\n".join(part for part in (image_line, heading) if part)
        )

    heading = f"**{label}** {caption}".strip() if label else caption
    fallback_text = short_text(popup) if isinstance(popup, Tag) else short_text(wrapper)
    lines = _dedupe_mdpi_text_lines(fallback_text)
    if heading:
        heading_plain = normalize_text(re.sub(r"[*_`]+", "", heading))
        lines = [line for line in lines if normalize_text(line) != heading_plain]
        return normalize_text("\n".join([heading, *lines]))
    return normalize_text("\n".join(lines))


def _markdown_display_block(
    reference: Tag, markdown_text: str, kind: str
) -> Tag | None:
    soup = soup_root(reference)
    if soup is None:
        return None
    block = soup.new_tag("div")
    block[_MDPI_DISPLAY_BLOCK_ATTR] = kind
    block.append(NavigableString(markdown_text))
    block["data-paper-fetch-markdown"] = "1"
    return block


def _table_display_object(
    wrapper: Tag,
    popup_by_id: Mapping[str, Tag],
    index: int,
) -> _MdpiDisplayObject | None:
    node_id = normalize_text(str(wrapper.get("id") or ""))
    popup = _popup_for_wrapper(wrapper, popup_by_id)
    caption_text = _mdpi_caption_node_text(_table_caption_node(wrapper, popup))
    label, caption = _split_mdpi_display_label_caption("table", caption_text)
    if not label:
        label = _mdpi_display_label_from_id("table", node_id)
    markdown = _render_mdpi_table_object_markdown(
        wrapper,
        popup,
        label=label or "Table",
        caption=caption,
    )
    if not markdown:
        return None
    block = _markdown_display_block(wrapper, markdown, "table")
    if block is None:
        return None
    return _MdpiDisplayObject(
        kind="table",
        key=_mdpi_display_key("table", label, node_id, index),
        label=label or "Table",
        caption=caption,
        node=block,
        source_index=index,
        ids=tuple(item for item in (node_id,) if item),
    )


def _is_mdpi_display_section(node: Tag) -> bool:
    section_type = normalize_text(str(node.get("type") or "")).lower()
    node_id = normalize_text(str(node.get("id") or "")).lower()
    return (
        section_type in _MDPI_DISPLAY_SECTION_TYPES
        or node_id in _MDPI_DISPLAY_SECTION_IDS
    )


def _collect_mdpi_display_objects(container: Tag) -> list[_MdpiDisplayObject]:
    popup_by_id = {
        normalize_text(str(node.get("id") or "")): node
        for node in container.select(".html-fig_show, .html-table_show")
        if isinstance(node, Tag) and normalize_text(str(node.get("id") or ""))
    }
    display_objects: list[_MdpiDisplayObject] = []
    seen: set[tuple[str, str]] = set()
    for index, node in enumerate(
        list(container.select(".html-fig-wrap, .html-table-wrap"))
    ):
        if not isinstance(node, Tag):
            continue
        appendix = node.find_parent("section", id=re.compile(r"^app"))
        if _has_class(node, "html-fig-wrap"):
            item = _figure_display_object(node, index)
        else:
            item = _table_display_object(node, popup_by_id, index)
        if item is None:
            continue
        dedupe_key = (
            item.kind,
            _mdpi_display_label_number(item.label).lower() or item.key,
        )
        if dedupe_key in seen:
            node.decompose()
            continue
        seen.add(dedupe_key)
        if appendix is not None:
            # Appendix tables belong to that appendix even when cited earlier
            # in the research body. Relocation otherwise empties its section.
            if item.node is not node:
                node.replace_with(item.node)
            continue
        if item.kind == "table":
            node.decompose()
        display_objects.append(item)
    for node in list(container.select(".html-fig_show, .html-table_show")):
        if isinstance(node, Tag):
            node.decompose()
    return display_objects


def _is_inside_mdpi_display_object(node: Tag) -> bool:
    current: Tag | None = node
    while isinstance(current, Tag):
        if (
            current.get(_MDPI_DISPLAY_BLOCK_ATTR)
            or _has_class(current, "html-fig-wrap")
            or _has_class(current, "html-table-wrap")
        ):
            return True
        if _is_mdpi_display_section(current):
            return True
        current = current.parent if isinstance(current.parent, Tag) else None
    return False


def _is_inside_references(node: Tag) -> bool:
    current: Tag | None = node
    while isinstance(current, Tag):
        node_id = normalize_text(str(current.get("id") or "")).lower()
        if node_id == "html-references_list":
            return True
        heading = current.find(re.compile(r"^h[1-6]$"), recursive=False)
        if (
            isinstance(heading, Tag)
            and normalize_text(heading.get_text(" ", strip=True)).lower()
            == "references"
        ):
            return True
        current = current.parent if isinstance(current.parent, Tag) else None
    return False


def _display_insert_anchor(node: Tag) -> Tag:
    current = node
    while isinstance(current.parent, Tag) and current.parent.name in {"li", "ul", "ol"}:
        current = current.parent
    return current


def _iter_mdpi_reference_blocks(container: Tag) -> list[Tag]:
    blocks: list[Tag] = []
    seen: set[int] = set()
    for node in container.find_all(["p", "div", "li"]):
        if not isinstance(node, Tag):
            continue
        if id(node) in seen:
            continue
        if node.name == "div" and not _has_class(node, "html-p"):
            continue
        if (
            node.get(_MDPI_DISPLAY_BLOCK_ATTR)
            or _is_inside_mdpi_display_object(node)
            or _is_inside_references(node)
        ):
            continue
        text = normalize_text(node.get_text(" ", strip=True))
        if not text:
            continue
        anchor = _display_insert_anchor(node)
        if id(anchor) in seen:
            continue
        seen.add(id(anchor))
        blocks.append(anchor)
    return blocks


def _display_objects_for_block(
    block: Tag,
    display_objects: list[_MdpiDisplayObject],
    used_keys: set[str],
) -> list[_MdpiDisplayObject]:
    matched_keys: set[str] = set()
    for anchor in block.find_all("a", href=True):
        if not isinstance(anchor, Tag):
            continue
        fragment = _href_fragment(str(anchor.get("href") or ""))
        if not fragment:
            continue
        for item in display_objects:
            if item.key in used_keys:
                continue
            if fragment in item.ids:
                matched_keys.add(item.key)

    text = normalize_text(block.get_text(" ", strip=True))
    for item in display_objects:
        if item.key in used_keys or item.key in matched_keys:
            continue
        number = _mdpi_display_label_number(item.label)
        if not number:
            continue
        kind_pattern = "table" if item.kind == "table" else r"fig(?:ure)?"
        pattern = re.compile(
            _MDPI_DISPLAY_REF_TEMPLATE.format(
                kind=kind_pattern,
                number=re.escape(number),
            ),
            flags=re.IGNORECASE,
        )
        if pattern.search(text):
            matched_keys.add(item.key)
    return [
        item
        for item in display_objects
        if item.key in matched_keys and item.key not in used_keys
    ]


def _references_anchor(container: Tag) -> Tag | None:
    references = container.select_one("#html-references_list")
    if isinstance(references, Tag):
        return references
    for heading in container.find_all(re.compile(r"^h[1-6]$")):
        if (
            isinstance(heading, Tag)
            and normalize_text(heading.get_text(" ", strip=True)).lower()
            == "references"
        ):
            return heading.parent if isinstance(heading.parent, Tag) else heading
    return None


def _display_node_for_insert(node: Tag) -> Tag:
    return node.extract() if node.parent is not None else node


def _normalize_mdpi_display_objects(container: Tag) -> None:
    if normalize_text(container.name or "").lower() != "article":
        return
    display_objects = _collect_mdpi_display_objects(container)
    if not display_objects:
        return

    used_keys: set[str] = set()
    for block in _iter_mdpi_reference_blocks(container):
        matches = _display_objects_for_block(block, display_objects, used_keys)
        if not matches:
            continue
        cursor: Tag = block
        for item in matches:
            cursor.insert_after(_display_node_for_insert(item.node))
            cursor = item.node
            used_keys.add(item.key)

    unmatched = [item for item in display_objects if item.key not in used_keys]
    if unmatched:
        anchor = _references_anchor(container)
        if anchor is None:
            anchor = container
        for item in unmatched:
            if anchor is container:
                container.append(_display_node_for_insert(item.node))
                used_keys.add(item.key)
                continue
            anchor.insert_before(_display_node_for_insert(item.node))
            used_keys.add(item.key)

    for section in list(container.find_all(["section", "div"])):
        if not isinstance(section, Tag) or not _is_mdpi_display_section(section):
            continue
        if not normalize_text(section.get_text(" ", strip=True)) and not section.find(
            "img"
        ):
            section.decompose()


def _remove_mdpi_abstract_title_colon(container: Tag) -> None:
    for title_node in list(container.select("#html-abstract-title")):
        for sibling in list(title_node.next_siblings):
            if isinstance(sibling, NavigableString) and not normalize_text(
                str(sibling)
            ):
                continue
            if (
                isinstance(sibling, NavigableString)
                and normalize_text(str(sibling)) == ":"
            ):
                sibling.extract()
                continue
            if (
                isinstance(sibling, Tag)
                and normalize_text(sibling.get_text(" ", strip=True)) == ":"
            ):
                sibling.decompose()
                continue
            break


def _normalize_mdpi_section_heading_levels(container: Tag) -> None:
    for heading in list(container.find_all(re.compile(r"^h[1-6]$"))):
        if not isinstance(heading, Tag):
            continue
        nested = normalize_text(str(heading.get("data-nested") or ""))
        if not nested.isdigit():
            continue
        target_level = min(max(int(nested) + 1, 2), 6)
        heading.name = f"h{target_level}"


def _mdpi_image_url(image: Tag, source_url: str) -> str:
    for attr in _MDPI_INLINE_IMAGE_ATTRS:
        candidate = normalize_text(str(image.get(attr) or ""))
        if candidate:
            return urllib.parse.urljoin(source_url, candidate)
    return ""
