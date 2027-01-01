"""MDPI browser-workflow HTML callbacks."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from typing import Any

from bs4 import BeautifulSoup, Tag

from ..extraction.html.formula_rules import is_formula_script_node
from ..extraction.html.object_links import prepare_retained_object_links
from ..extraction.html.parsing import choose_parser
from ..extraction.html.shared import class_tokens, short_text
from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.html.viewers import merge_viewer_children
from ..extraction.markdown_render.sections import (
    mark_source_selectors,
    source_selector,
)
from ..extraction.rich_text import source_ref
from ..extraction.source_ledger import current_sources
from ..utils import normalize_text
from ._mdpi_display import (
    _MDPI_DISPLAY_BLOCK_ATTR,
    _href_fragment,
    _normalize_mdpi_display_objects,
    _popup_for_wrapper,
)
from ._mdpi_math import (
    _normalize_mdpi_formula_dom,
    _normalize_mdpi_mathjax_groups,
    _restore_mdpi_math,
)
from ._mdpi_nodes import (
    _has_class,
    _mdpi_image_url,
    _mdpi_preview_images,
    _nuxt_article_field,
    saved_fields,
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


def _prepare_display_links(
    soup: BeautifulSoup, container: Tag, source_url: str
) -> dict[int, Tag]:
    """Bind dialogs before rewriting same-page links, retaining the visible owner."""
    dialogs = {
        str(n["id"]): n for n in soup.select(".html-fig_show[id], .html-table_show[id]")
    }
    aliases = {
        str(n["id"]): str(n["id"]) for n in soup.select("#html-references_list li[id]")
    }
    viewers = {}
    for wrapper in container.select(".html-table-wrap, .html-fig-wrap"):
        owner = str(wrapper.get("id") or "")
        if owner:
            aliases[owner] = owner
        popup = _popup_for_wrapper(wrapper, dialogs)
        if popup is None:
            continue
        viewers[id(wrapper)] = popup
        if owner:
            key = str(popup["id"])
            aliases[key] = owner
            wrapper["data-paper-fetch-reference-targets"] = f"{owner} {key}"
    prepare_retained_object_links(soup, source_url, aliases=aliases)
    if not source_url:
        for link in container.select('a[href^="#"]'):
            if _href_fragment(str(link["href"])) in aliases.values():
                del link["href"]
    return viewers


def affiliation_control(panel: Tag) -> Tag | None:
    button = panel.select_one(":scope > button")
    if button and short_text(button) == "Show more":
        return button
    return None


def collapsed_affiliations(panel: Tag, affiliations):
    if not affiliations or not all(
        isinstance(marker, str) and isinstance(name, str) and isinstance(index, int)
        for marker, name, index in affiliations
    ):
        return []
    visible = [
        (
            short_text(node.select_one("sup")),
            short_text(node.select_one(".m-rich-text")),
        )
        for node in panel.select(':scope > [data-testid="article-affiliation"]')
    ]
    if not visible or visible != [
        tuple(pair[:2]) for pair in affiliations[: len(visible)]
    ]:
        return []
    return affiliations[len(visible) :]


def _complete_collapsed_affiliations(soup: BeautifulSoup, panel: Tag) -> None:
    button = affiliation_control(panel)
    if not button:
        return
    saved = saved_fields().get("affiliations")
    affiliations = saved or _nuxt_article_field(soup, "affiliations", guest=True)
    rows = collapsed_affiliations(panel, affiliations)
    if not rows:
        if sources := current_sources.get():
            sources.unresolved_affiliations.append(source_ref(button, "affiliation"))
        return
    state = button if saved else soup.select_one("script#__NUXT_DATA__")
    assert state is not None
    for marker, name, index in rows:
        path = f"{state['data-paper-fetch-path']}#/{index}"
        row = soup.new_tag(
            "div",
            attrs={
                "data-testid": "article-affiliation",
                "data-paper-fetch-source": source_selector(button)
                if saved
                else "script#__NUXT_DATA__",
                "data-paper-fetch-path": path + "/identifier",
            },
        )
        label = soup.new_tag("sup")
        label["data-paper-fetch-path"] = path + "/identifier"
        label.string = marker
        row.append(label)
        address = soup.new_tag("div", attrs={"class": "m-rich-text"})
        address["data-paper-fetch-path"] = path + "/name"
        fragment = BeautifulSoup(name, choose_parser())
        address.extend(list((fragment.body or fragment).contents))
        row.append(address)
        panel.append(row)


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
) -> tuple[Tag, list[dict[str, Any]], list[str], dict]:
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
    _restore_mdpi_math(soup, container)
    _merge_gallery_copies(container)
    keywords = take_keywords(container)
    viewers = _prepare_display_links(soup, container, source_url)
    _mark_article_regions(container)
    refs = extract_references(soup, source_url)
    for ref_list in container.select("#html-references_list"):
        heading = ref_list.find(["h2", "h3"], recursive=False)
        if heading and short_text(heading).casefold() in {"references", "bibliography"}:
            heading.decompose()

    # The legacy reading column contains article metadata and unrelated tools.
    # Its abstract panel and the wrapper shared by the body/back are paper.
    legacy_body = container.select_one(".html-body")
    article = soup.new_tag("article")
    article["data-paper-fetch-source"] = source_selector(container)
    affiliation = soup.select_one('[data-testid="article-affiliations-section"]')
    if affiliation:
        _complete_collapsed_affiliations(soup, affiliation)
    byline = append_author_details(
        article,
        soup,
        container,
        affiliation or container.select_one(".art-affiliations"),
        source_url,
    )
    if affiliation:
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
    for wrapper in article.select(".html-table-wrap, .html-fig-wrap"):
        popup = viewers.get(id(wrapper))
        if popup is not None and all(parent is not article for parent in popup.parents):
            article.append(popup.extract())
    staging = BeautifulSoup("", choose_parser())
    staging.append(article)
    _normalize_mdpi_dom(article, source_url, viewers)
    return article, refs, keywords, byline


def _normalize_mdpi_dom(
    container: Tag, source_url: str, viewers: Mapping[int, Tag]
) -> None:
    # In the back-matter glossary a two-cell layout pairs each term with its
    # definition. Tables with their own headers, spans or captions remain grids.
    for table in container.select("#html-glossary table.html-array_table"):
        body = table.find("tbody", recursive=False)
        if (
            body
            and table.find_all(recursive=False) == [body]
            and not table.select_one(
                "th, table, [scope], [headers], [rowspan], [colspan]"
            )
            and body.tr
            and all(
                row.name == "tr"
                and len(cells := row.find_all("td", recursive=False)) == 2
                and all(cell.get_text(strip=True) for cell in cells)
                for row in body.find_all(recursive=False)
            )
        ):
            table.name = "div"
            body["role"] = "list"
    for definition_list in list(
        container.select("dl.html-simple, dl.html-order, dl.html-disc")
    ):
        terms = definition_list.find_all("dt", recursive=False)
        definitions = definition_list.find_all("dd", recursive=False)
        labels = [short_text(term) for term in terms]
        ordered = bool(labels) and all(
            re.fullmatch(r"\(?\d+\)?[.)]?", label) for label in labels
        )
        bullets = bool(labels) and all(
            label in {"–", "-", "•", "○"} for label in labels
        )
        if len(terms) != len(definitions) or not (ordered or bullets):
            continue
        definition_list.name = "ol" if ordered else "ul"
    for node in list(container.select(".html-italic")):
        if isinstance(node, Tag) and normalize_text(node.name).lower() == "span":
            node.name = "em"

    for node in list(container.select(".html-bold")):
        if isinstance(node, Tag) and normalize_text(node.name).lower() == "span":
            node.name = "strong"

    for image in container.select("table img"):
        url = _mdpi_image_url(image, source_url)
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
        if not is_formula_script_node(node):
            node.decompose()

    _remove_mdpi_abstract_title_colon(container)
    _normalize_mdpi_section_heading_levels(container)
    _normalize_mdpi_formula_dom(container)
    _normalize_mdpi_display_objects(container, source_url, viewers)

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
    if class_tokens(node) & _MDPI_NON_INLINE_WRAPPER_CLASSES:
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


def _remove_mdpi_abstract_title_colon(container: Tag) -> None:
    for separator in container.select(
        "section#html-abstract > h2#html-abstract-title + b"
    ):
        following = separator.find_next_sibling()
        if (
            separator.find() is None
            and separator.get_text(strip=True) == ":"
            and following
            and "html-p" in following.get("class", ())
        ):
            separator.decompose()


def _normalize_mdpi_section_heading_levels(container: Tag) -> None:
    for heading in list(container.find_all(re.compile(r"^h[1-6]$"))):
        if not isinstance(heading, Tag):
            continue
        nested = normalize_text(str(heading.get("data-nested") or ""))
        if not nested.isdigit():
            continue
        target_level = min(max(int(nested) + 1, 2), 6)
        heading.name = f"h{target_level}"
