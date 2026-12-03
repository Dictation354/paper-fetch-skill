"""MDPI browser-workflow HTML callbacks."""

from __future__ import annotations

import copy
import json
import re
import urllib.parse
from collections import Counter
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
from ..extraction.html.object_links import prepare_retained_object_links
from ..extraction.html.parsing import choose_parser
from ..extraction.html.shared import append_text_block, short_text, soup_root
from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.html.tables import render_table_inline_text, render_table_markdown
from ..extraction.html.viewers import merge_viewer_children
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
from ._html_section_markdown import (
    mark_source_selectors,
    render_retained_text_from_html,
    source_selector,
)
from ._mdpi_references import take_keywords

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

_ARTICLE_CHROME = (
    "ul.html-nav, #table_of_contents, .article-menu, .article__menu, "
    ".article-sidebar, .article-metrics, .article-citation, .social-share, "
    ".profile-card-content, .sciprofiles-link, .js-browse-figures, "
    ".openpopupgallery, .UI_BrowseArticleFigures, #Article_Metrics, "
    "nav, #html-copyright"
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
    "#html-abstract",
    "[id='Abstract']",
    ".art-abstract",
)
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
_MDPI_DISPLAY_SECTION_IDS = {"figures", "figuresandtable", "figuresandtables"}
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
    node: Tag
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


def _mdpi_preview_images(wrapper: Tag) -> list[Tag]:
    surrounding_table = wrapper.find_parent("table")
    return [
        image
        for image in wrapper.select(".html-figpopup img, .html-tablepopup img")
        if image.find_parent("table") is surrounding_table
    ]


def _merge_gallery_copies(container: Tag) -> None:
    # The new page keeps an inline owner plus a media_<owner> presentation
    # in its gallery. Both controls open the same source dialog.
    owners = {
        str(n["id"]): n
        for n in container.select(".html-fig-wrap[id], .html-table-wrap[id]")
    }
    for viewer in container.select(
        "[type='display-objects'] .html-fig-wrap[id], [type='display-objects'] .html-table-wrap[id]"
    ):
        key = str(viewer["id"])
        if not key.startswith("media_"):
            continue
        owner = owners.get(key.removeprefix("media_"))
        if owner is None:
            continue
        control = ".html-figpopup[href], .html-tablepopup[href]"
        targets = {str(n["href"]) for n in owner.select(control)}
        if not targets or targets != {str(n["href"]) for n in viewer.select(control)}:
            continue
        caption = (
            ":scope > .html-fig_description, :scope > .html-table_wrap_discription"
        )
        primary = owner.select_one(caption)
        alternate = viewer.select_one(caption)
        if alternate is not None:
            if primary is None:
                owner.append(alternate.extract())
            else:
                merge_viewer_children(primary, alternate)
                alternate.decompose()
        # Both representations open the same object. Consume only images
        # already supplied by its inline media control, occurrence by occurrence.
        images = Counter(
            _mdpi_image_url(image, "") for image in _mdpi_preview_images(owner)
        )
        for image in _mdpi_preview_images(viewer):
            url = _mdpi_image_url(image, "")
            if url and images[url]:
                images[url] -= 1
                image.decompose()
        viewer.attrs.pop("class", None)
        viewer["data-paper-fetch-nonprose"] = "1"
        if _has_class(owner, "html-table-wrap"):
            viewer["data-paper-fetch-table-gallery"] = "1"
        owner.append(viewer.extract())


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


def _nuxt_article_field(soup: BeautifulSoup, field: str, *, guest: bool = False):
    payload = soup.select_one("script#__NUXT_DATA__")
    canonical = soup.select_one("link[rel=canonical][href]")
    if payload is None or canonical is None:
        return None
    article_key = (
        urllib.parse.urlsplit(canonical["href"]).path.strip("/").replace("/", "-")
    )
    if guest:
        article_key = f"article-{article_key}-guest"
    try:
        state = json.loads(payload.string or "")
        nuxt = state[state[0][1]]
        data = state[nuxt["data"]]
        records = state[data[1]]
        article_record = state[records[article_key]]
        value = state[article_record[field]]
        if field == "affiliations":
            return [
                (state[state[index]["identifier"]], state[state[index]["name"]])
                for index in value
            ]
        return value
    except (ValueError, IndexError, KeyError, TypeError):
        return None


def _complete_collapsed_affiliations(soup: BeautifulSoup, panel: Tag) -> None:
    if not panel.select_one(":scope > button"):
        return
    affiliations = _nuxt_article_field(soup, "affiliations", guest=True)
    if not affiliations:
        return
    visible = [
        (
            short_text(node.select_one("sup")),
            short_text(node.select_one(".m-rich-text")),
        )
        for node in panel.select(':scope > [data-testid="article-affiliation"]')
    ]
    if visible != affiliations[: len(visible)]:
        return
    for marker, name in affiliations[len(visible) :]:
        row = soup.new_tag("div")
        label = soup.new_tag("sup")
        label.string = marker
        row.append(label)
        address = soup.new_tag("div")
        fragment = BeautifulSoup(name, choose_parser())
        address.extend(list((fragment.body or fragment).contents))
        row.append(address)
        panel.append(row)


def _restore_mdpi_lazy_math(soup: BeautifulSoup, container: Tag) -> None:
    if container.find("mjx-lazy") is None:
        return
    contents = _nuxt_article_field(soup, "contents")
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


def _section_kind(section: Tag) -> str:
    heading = section.find(re.compile(r"^h[1-6]$"), recursive=False)
    label = short_text(heading).casefold() if heading else ""
    if label in {"data availability", "data availability statement"}:
        return "data_availability"
    if label in {"code availability", "code availability statement"}:
        return "code_availability"
    if label in {"supplementary materials", "supplementary material"}:
        return "supplementary"
    return "back_matter"


def _mark_article_regions(container: Tag) -> None:
    for section in container.select(
        ".html-back, .html-notes, .html-ack, #html-glossary, "
        "#html-references_list, .html-fn_group, [type='display-objects']"
    ):
        section["data-paper-fetch-section-kind"] = _section_kind(section)
    for section in container.select("section[id]"):
        if re.match(r"^app\d+(?:-|$)", str(section["id"]), re.I):
            section["data-paper-fetch-section-kind"] = _section_kind(section)
    for node in container.select(", ".join(_ABSTRACT_SELECTORS)):
        node["data-paper-fetch-section-kind"] = "abstract"
    for panel in container.select("#html-keywords"):
        panel["data-paper-fetch-section-kind"] = "front_matter"
        for label in panel.select(".html-gwd-group > #html-keywords-title"):
            label.name = "span"
    mark_source_selectors(container)


def article_dom(
    soup: BeautifulSoup, source_url: str
) -> tuple[Tag, list[dict[str, str | None]], list[str]]:
    from ._mdpi_authors import append_author_details
    from ._mdpi_references import extract_references

    container = _select_article_container(soup)
    if container is None or (
        container.name == "article"
        and container.get("id") != "article-contents"
        and not _has_class(container, "prose-article")
        and not container.select_one(".html-body, .html-abstract, .art-abstract")
    ):
        raise HtmlExtractionFailure(
            "article_container_not_found", "Could not identify the MDPI article."
        )
    _restore_mdpi_lazy_math(soup, container)
    _merge_gallery_copies(container)
    aliases = _mdpi_retained_link_targets(soup)
    # Popup controls retain their local href until their display objects have
    # been paired. Normal article callouts resolve against the visible owner.
    popup_ids = {
        str(node["id"])
        for node in soup.select(".html-fig_show[id], .html-table_show[id]")
    }
    controls = [
        (link, link["href"])
        for link in container.select(
            ".html-table-wrap a[href^='#'], .html-fig-wrap a[href^='#']"
        )
        if _href_fragment(str(link["href"])) in popup_ids
    ]
    keywords = take_keywords(container)
    prepare_retained_object_links(soup, source_url, aliases=aliases)
    if not source_url:
        for link in container.select('a[href^="#"]'):
            if _href_fragment(str(link["href"])) in aliases.values():
                del link["href"]
    for link, href in controls:
        link["href"] = href
    _mark_article_regions(container)
    refs = extract_references(soup)
    for ref_list in container.select("#html-references_list"):
        heading = ref_list.find(["h2", "h3"], recursive=False)
        if heading and short_text(heading).casefold() in {"references", "bibliography"}:
            heading.decompose()

    # The legacy reading column contains article metadata and unrelated tools.
    # Its abstract panel and the wrapper shared by the body/back are paper.
    legacy_body = container.select_one(".html-body")
    article = soup.new_tag("article")
    article["data-paper-fetch-source"] = source_selector(container)
    append_author_details(article, soup, container)
    affiliation = soup.select_one('[data-testid="article-affiliations-section"]')
    if affiliation:
        _complete_collapsed_affiliations(soup, affiliation)
        affiliation["data-paper-fetch-section-kind"] = "back_matter"
        mark_source_selectors(affiliation)
        article.append(affiliation.extract())
    if _has_class(container, "html-article-content") and (
        legacy_body or container.select_one(".art-abstract, .article-icons")
    ):
        for block in container.select(
            ".art-affiliations, .html-dynamic, .art-abstract, .hypothesis_container:has(> .html-body), .html-body, .html-back"
        ):
            if any(parent is article for parent in block.parents):
                continue
            if _has_class(block, "art-affiliations"):
                block["data-paper-fetch-section-kind"] = "back_matter"
                block["data-paper-fetch-source"] = source_selector(block)
            article.append(block.extract())
    else:
        for heading in container.select(":scope > h1"):
            heading.decompose()
        article.extend(list(container.contents))
    _append_mdpi_external_viewers(soup, container, article)
    staging = BeautifulSoup("", choose_parser())
    staging.append(article)
    _normalize_mdpi_dom(article)
    return article, refs, keywords


def _append_mdpi_external_viewers(
    soup: BeautifulSoup, source_container: Tag, article: Tag
) -> None:
    external = {
        str(popup["id"]): popup
        for popup in soup.select(".html-table_show[id], .html-fig_show[id]")
        if all(parent is not source_container for parent in popup.parents)
    }
    for wrapper in article.select(".html-table-wrap[id], .html-fig-wrap[id]"):
        popup = _popup_for_wrapper(wrapper, external)
        if popup is not None:
            article.append(popup.extract())
            del external[popup["id"]]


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
    for node in list(container.select(".html-italic")):
        if isinstance(node, Tag) and normalize_text(node.name).lower() == "span":
            node.name = "em"

    for node in list(container.select(".html-bold")):
        if isinstance(node, Tag) and normalize_text(node.name).lower() == "span":
            node.name = "strong"

    for table in list(container.select("#html-glossary table")):
        block = Tag(name="div", attrs={"data-paper-fetch-markdown": "1"})
        block.string = render_table_markdown(table, label="", caption="")
        table.replace_with(block)
    for image in container.select("table img"):
        url = _mdpi_image_url(image, "https://www.mdpi.com")
        if url:
            image["src"] = url
    _normalize_mdpi_mathjax_groups(container)
    for node in container.select(_ARTICLE_CHROME):
        node.decompose()

    # This unnumbered cell is MDPI's standard publisher disclaimer. Keep
    # separately authored notes and additional cells/paragraphs in the table.
    for paragraph in container.select(
        ".html-fn_group tr > td:nth-of-type(2) > .html-p"
    ):
        label = paragraph.find("b", recursive=False)
        marker = paragraph.parent.find_previous_sibling("td")
        if not label or marker is None or marker.get_text(strip=True):
            continue
        if short_text(paragraph) in {
            "Disclaimer/Publisher’s Note: The statements, opinions and data contained in all publications "
            "are solely those of the individual author(s) and contributor(s) and not of MDPI and/or the "
            "editor(s). MDPI and/or the editor(s) disclaim responsibility for any injury to people or "
            "property resulting from any ideas, methods, instructions or products referred to in the content.",
            "Publisher’s Note: MDPI stays neutral with regard to jurisdictional claims in published maps "
            "and institutional affiliations.",
        }:
            table = paragraph.find_parent("table")
            paragraph.decompose()
            if (
                table
                and not table.get_text(strip=True)
                and not table.select_one("img, math, a[href]")
            ):
                table.decompose()

    for button in container.select(
        ".html-fig-wrap button.html-media-button, .html-table-wrap button.html-media-button"
    ):
        for image in button.find_all("img"):
            button.insert_before(image.extract())

    for node in list(
        container.find_all(
            ["script", "style", "noscript", "template", "iframe", "form", "button"]
        )
    ):
        node.decompose()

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
    replacement.string = f"$$\n{latex}\n$$" + (f"\n\n{label}" if label else "")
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
    copied = copy.deepcopy(content_node)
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
                replacement.string = rendered.strip()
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
        node=wrapper,
        ids=tuple(item for item in (node_id,) if item),
    )


def _href_fragment(value: str | None) -> str:
    href = normalize_text(str(value or ""))
    if not href.startswith("#"):
        return ""
    return urllib.parse.unquote(href[1:])


def _popup_for_wrapper(wrapper: Tag, popup_by_id: Mapping[str, Tag]) -> Tag | None:
    for node in wrapper.select(".html-figpopup[href], .html-tablepopup[href]"):
        fragment = _href_fragment(str(node.get("href") or ""))
        popup = popup_by_id.get(fragment)
        if isinstance(popup, Tag):
            return popup
    return None


def _table_caption_node(wrapper: Tag) -> Tag | None:
    return (
        wrapper.select_one(".html-table_wrap_discription")
        or wrapper.select_one(".html-caption")
        or wrapper.find("caption")
    )


def _paired_table_block_key(node: Tag) -> tuple:
    if node.name != "table":
        role = "foot" if _has_class(node, "html-table_foot") else "paragraph"
        return role, render_retained_text_from_html(node)
    # Compare source rows and cells, before normalizing spans for display.
    rows = tuple(
        (
            row.parent.name,
            tuple(
                (
                    cell.name,
                    cell.get("rowspan", "1"),
                    cell.get("colspan", "1"),
                    render_table_inline_text(cell),
                )
                for cell in row.find_all(["th", "td"], recursive=False)
            ),
        )
        for row in node.find_all("tr")
    )
    return (
        "table",
        render_retained_text_from_html(node.find("caption", recursive=False)),
        rows,
    )


def _discard_paired_table_blocks(owner: Tag, viewer: Tag) -> None:
    selector = "table, .html-table_foot, :scope > p, :scope > .html-p"
    copies = viewer.select(selector)
    originals = owner.select(selector) if copies else []
    if originals:
        counts = Counter(_paired_table_block_key(node) for node in originals)
        for node in copies:
            # Dropping a matched outer table can also consume a nested block.
            if node.parent is None:
                continue
            key = _paired_table_block_key(node)
            if counts[key]:
                node.decompose()
                counts[key] -= 1


def _next_mdpi_table_part(node: Tag, wrapper: Tag):
    # The preview is often the last child of an otherwise empty layout div.
    while node is not wrapper:
        for sibling in node.next_siblings:
            if isinstance(sibling, Tag) or str(sibling).strip():
                return sibling
        node = node.parent
    return None


def _mdpi_table_markdown(node: Tag, text: str) -> None:
    node.name = "div"
    node[_MDPI_DISPLAY_BLOCK_ATTR] = "table"
    node["data-paper-fetch-markdown"] = "1"
    node.string = text


def _table_display_object(
    wrapper: Tag,
    popup: Tag | None,
    index: int,
) -> _MdpiDisplayObject:
    node_id = normalize_text(str(wrapper.get("id") or ""))
    title = _table_caption_node(wrapper)
    if title is not None:
        marker = title.find(["b", "strong"], recursive=False)
        if marker and not any(
            isinstance(sibling, Tag) or str(sibling).strip()
            for sibling in marker.previous_siblings
        ):
            label, rest = _split_mdpi_display_label_caption(
                "table", marker.get_text(strip=True)
            )
            if label and not rest:
                marker.unwrap()
    label, caption = _split_mdpi_display_label_caption(
        "table", render_retained_text_from_html(title)
    )
    label = label or _mdpi_display_label_from_id("table", node_id) or "Table"
    heading = f"**{label}** {caption}".strip()
    wrapper["data-paper-fetch-nonprose"] = "1"
    wrapper[_MDPI_DISPLAY_BLOCK_ATTR] = "table"

    gallery = wrapper.select_one(":scope > [data-paper-fetch-table-gallery]")
    if gallery:
        gallery.extract()

    preview = wrapper.select_one(".html-tablepopup[href]")
    if popup is not None:
        primary_grid = popup.find("table")
        _discard_paired_table_blocks(wrapper, popup)
        alternate = popup.select_one(":scope > .html-caption")
        popup.attrs.pop("class", None)
        if preview and primary_grid is not None and primary_grid.parent is not None:
            # The preview and its immediately following title represent this
            # dialog. Keep an intervening source paragraph on its original side.
            if alternate and title and _next_mdpi_table_part(preview, wrapper) is title:
                alternate.replace_with(title.extract())
            elif alternate:
                alternate.decompose()
            preview.insert_before(popup)
        else:
            if alternate:
                alternate.decompose()
            wrapper.append(popup)
    if gallery:
        _discard_paired_table_blocks(wrapper, gallery)
        wrapper.append(gallery)
    if title is None:
        title = Tag(name="div")
        wrapper.insert(0, title)
    if title.name == "caption":
        title.parent.insert_before(title.extract())
    _mdpi_table_markdown(title, heading)
    grids = wrapper.find_all("table")
    for image in _mdpi_preview_images(wrapper):
        if grids:
            image.decompose()
        elif url := _mdpi_image_url(image, ""):
            _mdpi_table_markdown(image, render_markdown_image("table", label, url))
    for table in grids:
        # Some chemical-property tables put key/value pairs in thead.
        head = table.find("thead", recursive=False)
        if head and head.select_one("th + th img") and len(head.select("tr")) > 1:
            head.name = "tbody"
            for th in head.select("th"):
                th.name = "td"
        inner = table.find("caption", recursive=False)
        if inner:
            inner.name = "div"
            table.insert_before(inner.extract())
        adjacent_title = (
            title.parent is not None and _next_mdpi_table_part(title, wrapper) is table
        )
        if adjacent_title:
            title.decompose()
        _mdpi_table_markdown(
            table,
            normalize_text(
                render_table_markdown(
                    table,
                    label=label if adjacent_title else "",
                    caption=caption if adjacent_title else "",
                )
            ),
        )
    for note in wrapper.select(".html-table_foot"):
        _mdpi_table_markdown(note, render_retained_text_from_html(note))
    return _MdpiDisplayObject(
        kind="table",
        key=_mdpi_display_key("table", label, node_id, index),
        label=label,
        node=wrapper,
        ids=(node_id,) if node_id else (),
    )


def _is_mdpi_display_section(node: Tag) -> bool:
    section_type = normalize_text(str(node.get("type") or "")).lower()
    node_id = normalize_text(str(node.get("id") or "")).lower()
    return (
        section_type in _MDPI_DISPLAY_SECTION_TYPES
        or node_id in _MDPI_DISPLAY_SECTION_IDS
    )


def _merge_mdpi_popup_caption(node: Tag, popup: Tag) -> None:
    alternate = popup.select_one(":scope > .html-caption")
    if alternate is None:
        return
    primary = (
        _figure_caption_node(node)
        if _has_class(node, "html-fig-wrap")
        else _table_caption_node(node)
    )
    if primary is None:
        alternate["class"] = [
            "html-fig_description"
            if _has_class(node, "html-fig-wrap")
            else "html-table_wrap_discription"
        ]
        node.append(alternate.extract())
    elif render_retained_text_from_html(primary) != render_retained_text_from_html(
        alternate
    ):
        merge_viewer_children(
            primary, alternate, comparison_key=render_retained_text_from_html
        )


def _retain_mdpi_figure_popup(node: Tag, popup: Tag) -> None:
    alternate = popup.select_one(":scope > .html-caption")
    if alternate:
        alternate.decompose()
    urls = Counter(
        _mdpi_image_url(img, "") for img in node.select(".html-figpopup img")
    )
    for image in popup.select(":scope > .html-img img"):
        url = _mdpi_image_url(image, "")
        if url and urls[url]:
            urls[url] -= 1
            image.decompose()
    for media in popup.select(":scope > .html-img"):
        if not media.find() and not media.get_text(strip=True):
            media.decompose()
    remaining = [
        part
        for part in list(popup.children)
        if isinstance(part, Tag) or str(part).strip()
    ]
    if remaining:
        node.extend(part.extract() for part in remaining)


def _collect_mdpi_display_objects(container: Tag) -> list[_MdpiDisplayObject]:
    popup_by_id = {
        normalize_text(str(node.get("id") or "")): node
        for node in container.select(".html-fig_show, .html-table_show")
        if isinstance(node, Tag) and normalize_text(str(node.get("id") or ""))
    }
    paired_popups: set[str] = set()
    display_objects: list[_MdpiDisplayObject] = []
    for index, node in enumerate(
        list(container.select(".html-fig-wrap, .html-table-wrap"))
    ):
        if not isinstance(node, Tag):
            continue
        appendix = node.find_parent("section", id=re.compile(r"^app"))
        popup = _popup_for_wrapper(node, popup_by_id)
        if popup is not None:
            popup = copy.deepcopy(popup)
            _merge_mdpi_popup_caption(node, popup)
        if _has_class(node, "html-fig-wrap"):
            item = _figure_display_object(node, index)
        else:
            item = _table_display_object(node, popup, index)
        if item is None:
            continue
        if popup is not None:
            paired_popups.add(str(popup["id"]))
            if item.kind == "figure":
                _retain_mdpi_figure_popup(node, popup)
        if appendix is not None or not any(
            _is_mdpi_display_section(parent)
            for parent in node.parents
            if isinstance(parent, Tag)
        ):
            # Inline objects already belong to their source section.
            continue
        display_objects.append(item)
    for node in container.select(".html-fig_show[id], .html-table_show[id]"):
        if node["id"] in paired_popups:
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
    labels: Counter[tuple[str, str]],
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
        if not number or labels[item.kind, item.label] != 1:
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
    labels = Counter((item.kind, item.label) for item in display_objects)
    for block in _iter_mdpi_reference_blocks(container):
        matches = _display_objects_for_block(block, display_objects, used_keys, labels)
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
