"""Source-ordered sections for Nature and SpringerLink articles."""

from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import replace
from itertools import groupby, takewhile
from urllib.parse import urljoin

from bs4 import BeautifulSoup, NavigableString, Tag

from ..extraction.html.language import html_node_language_hint
from ..extraction.html.parsing import choose_parser
from ..extraction.markdown_render.sections import (
    BodyEvidence,
    prepend_generated_heading,
    source_section_payload,
)
from ..extraction.rich_text import read_container, read_heading
from ..extraction.source_ledger import current_sources
from ..extraction.source_objects import mark_component
from ..models.schema import Section
from ..models.segments import Inline, Segment
from ._springer_dom import (
    SPRINGER_EXTENDED_DATA_SECTION_TITLES,
    _springer_collect_asset_sections,
    _springer_figure_page_url,
    _springer_figure_targets,
    strip_figure_controls,
)
from .html_springer_nature import (
    NATURE_NEWS_BODY,
    _normalize_springer_nature_inline_mathjax,
    is_nature_url,
    prepare_nature_news_content,
    strip_supplement_download_controls,
)


def _source_selector(node: Tag) -> str:
    if source := node.get("data-paper-fetch-source"):
        return str(source)
    if node.get("id"):
        return "#" + node.css.escape(str(node["id"]))
    if node.name in {"article", "html"}:
        return node.name
    index = 1 + sum(1 for _ in node.find_previous_siblings(node.name))
    return f"{_source_selector(node.parent)} > {node.name}:nth-of-type({index})"


def mark_article_sources(article: Tag) -> None:
    layout = article.find_parent(class_="c-article-main") or article.find_parent(
        id="content"
    )
    if layout:
        # Nature's editorial summary is a companion of this article column.
        for summary in layout.select(
            ":scope > :is(.c-article-sidebar, aside.c-article-extras) "
            "#editorial-summary.c-article-editorial-summary__container"
        ):
            summary["data-paper-fetch-section-kind"] = "back_matter"
            article.append(summary.extract())
    for relation in article.select(
        ".c-article-header .c-status-message > p:has(> a.relation-link[data-track-action='view linked article'], "
        "> a[href='#change-history']), .c-article-header .c-status-message--warning > p"
    ):
        relation["data-paper-fetch-section-kind"] = "front_matter"
    # Some retained pages lost data-title and aria-labelledby. Match the
    # publisher's paired heading and content IDs outside the article body.
    for heading in article.select(
        ".c-article-body section:not([data-title]) > .c-article-section > h2.c-article-section__title[id]"
    ):
        content = heading.find_next_sibling()
        if (
            content
            and content.get("id") == str(heading["id"]) + "-content"
            and "c-article-section__content" in content.get("class", ())
            and not heading.find_parent(class_="main-content")
        ):
            heading.parent.parent["data-title"] = heading.get_text(" ", strip=True)
    # Keep addresses from the original tree when table pages are hydrated,
    # elements are cloned or the retained regions are traversed separately.
    for node in article.select(
        "[data-test=supplementary-info], #data-availability, #code-availability, "
        "h1,h2,h3,h4,h5,h6,section,.main-content,.c-article-section__content--standfirst,"
        ".c-article-table,[data-test='inline-table'],figure:has(> figcaption.c-article-table__figcaption), p:not(.main-content p), .c-article-corrections__container"
    ):
        node["data-paper-fetch-source"] = _source_selector(node)
    scope = article.select_one(".c-article-body, [data-test=article-body]") or article
    for root in article_content_roots(article, scope):
        root["data-paper-fetch-source"] = _source_selector(root)


def _prepare_objects(article: Tag, soup: BeautifulSoup, source_url: str) -> None:
    strip_supplement_download_controls(article)
    for anchor in article.select("a[href]"):
        anchor["href"] = urljoin(source_url, anchor["href"])
    _normalize_springer_nature_inline_mathjax(article)
    for control in article.select(
        ".c-article-metrics-bar__wrapper > ul.c-article-metrics-bar > li[data-test] > .c-article-metrics-bar__count, "
        ".c-article-metrics-bar__wrapper .c-article-metrics-bar__details a[data-track-action='view metrics'], "
        ".c-article-section__figure > span.u-visually-hidden[id^='ai-alt-disclaimer-illus-'], "
        "figure .c-article-section__figure-item span.u-visually-hidden[id^='ai-alt-disclaimer-figure-']"
    ):
        control.decompose()
    sources = current_sources.get()
    assert sources is not None
    controls = {e.source.node_path: e for e in sources.attachments["primary"]}
    figures = {
        row["origins"][0]["source"]["node_path"]: row
        for row in sources.objects
        if row["kind"] == "figure"
    }
    for link in article.select("a[data-paper-fetch-path]"):
        path = link["data-paper-fetch-path"]
        entry = controls.get(path)
        if entry is None:
            continue
        if entry.source.role == "peer_review":
            # Exclude the review file control only, preserving neighbouring material.
            parent = link.parent
            link.decompose()
            if parent.name == "h3" and not (
                parent.get_text(strip=True) or parent.find(True)
            ):
                parent.decompose()
        elif path in figures:
            figure = figures[path]
            image = soup.new_tag("div")
            mark_component(image, figure["anchor_key"], "figure")
            link.parent.insert_after(image)
            if item := link.find_parent(class_="c-article-supplementary__item"):
                item["data-paper-fetch-section-kind"] = "supplementary"
                for description in item.select(
                    ":scope > .c-article-supplementary__description, :scope > p"
                ):
                    owner = description["data-paper-fetch-path"]
                    positions = [
                        i
                        for i, block in enumerate(figure["rich_caption"])
                        if (ref := block.source.node_path) == owner
                        or ref.startswith(owner + "/")
                    ]
                    if positions:
                        mark_component(
                            description,
                            figure["anchor_key"],
                            f"caption:{positions[0]}:{positions[-1] + 1}",
                        )
    # Older SpringerLink pages place the labelled picture and its description
    # next to each other, with explicit ownership through aria-describedby.
    for item in article.select(".c-article-section__figure-item"):
        if item.find_parent("figure"):
            continue
        picture = item.select_one("picture img[aria-describedby]")
        caption = item.find_next_sibling()
        if not picture or not caption or not caption.get("id"):
            continue
        if caption["id"] not in str(picture["aria-describedby"]).split():
            continue
        if not caption.css.match(".c-article-section__figure-description"):
            continue
        item.name = "figure"
        item.append(caption.extract())
        if control := item.select_one(".c-article-section__figure-link a[aria-label]"):
            if label := re.fullmatch(
                r"Full size image (figure [0-9]+[a-z]?)", control["aria-label"], re.I
            ):
                item["data-paper-fetch-label"] = label[1].capitalize()
    from ._springer_assets import prepare_image_sources

    prepare_image_sources(article, source_url)
    for figure in article.select("figure"):
        # Render the identified image and caption with the ordinary inline
        # tools. Leave other paragraphs, links and formulas in the object.
        images = [
            img
            for img in figure.select("img")
            if img.find_parent("figure") is figure
            and not img.find_parent("figcaption")
            and not img.find_parent(class_="c-article-section__figure-description")
        ]
        picture = images[0] if len(images) == 1 else None
        figure["data-paper-fetch-reference-targets"] = " ".join(
            _springer_figure_targets(figure, picture)
        )
        if picture and (
            viewer := _springer_figure_page_url(
                figure, picture, source_url, single_image=True
            )
        ):
            figure["data-paper-fetch-viewer-url"] = viewer
            if control := figure.find("a", href=viewer):
                figure["data-paper-fetch-viewer-path"] = control.get(
                    "data-paper-fetch-path", ""
                )
        strip_figure_controls(figure)
        figure["data-paper-fetch-figure"] = "1"


def _declared_section_kind(region: Tag) -> str | None:
    title = region.get("data-title", "").casefold()
    if (
        re.fullmatch(r"Abs\d+", region.get("aria-labelledby", ""))
        or title == "abstract"
    ):
        return "abstract"
    if region.get("aria-labelledby") == "appendices" or title in {
        "acknowledgements",
        "acknowledgments",
        "funding",
        "author information",
        "additional information",
        "ethics declarations",
        "change history",
        "peer review",
        "peer review information",
        "rights and permissions",
        "about this article",
    }:
        return "back_matter"
    if region.get("role") == "doc-bibliography" or region.has_attr(
        "data-paper-fetch-bibliography"
    ):
        return "back_matter"
    if region.get("id") in {"data-availability", "code-availability"}:
        return region["id"].replace("-", "_")
    if title in {"data availability", "code availability"}:
        return title.replace(" ", "_")
    # SpringerLink places declarations directly after the main body.
    # Nature groups them in a wrapper. Prefer an explicit title when the
    # publisher's type conflicts, and leave research sections untouched.
    declaration = region.get("data-section-type")
    if declaration in {"Code", "Data"} and region.css.match(
        ".c-article-body > .main-content ~ section, "
        ".c-article-body > .main-content ~ div > section"
    ):
        return declaration.lower() + "_availability"
    if region.name == "section" and region.css.match(
        ".c-article-body > .main-content ~ section"
    ):
        if region.select_one(
            ":scope > .c-article-section > #abbreviations-content > dl.c-abbreviation_list"
        ) or (
            title == "acknowledgement"
            and region.select_one(
                ":scope > .c-article-section > h2.c-article-section__title[id^=Ack]"
            )
        ):
            return "back_matter"
    return None


def _sections(
    root: Tag,
    kind: str,
    selector: str,
    *,
    offset: int,
    source_url: str,
    evidence: list[BodyEvidence] | None,
    headings: dict[str, tuple[Inline, ...]],
) -> list[Section]:
    sections: list[Section] = []
    current = Section(
        "", 2, kind, "", selector, source_scope_id=f"springer-scope-{offset}-root"
    )
    scope = current
    parents: list[tuple[Section, Section]] = []
    titles: dict[int, Section] = {}
    paragraphs: list[str] = []

    def record_paragraph(text: str) -> None:
        if current.kind == "body" and text:
            paragraphs.append(text)

    def flush(lines: list[Segment]) -> None:
        if evidence is not None and paragraphs:
            evidence.append(BodyEvidence(current.heading, tuple(paragraphs)))
            paragraphs.clear()
        current.segments = tuple(lines)
        if current.segments or (
            current.heading and current.source_selector != "#author-information"
        ):
            current.section_id = f"springer-{offset + len(sections) + 1}"
            if parents and current.parent_id is None:
                parent = parents[-1][1]
                current.parent_id = (
                    parent.continuation_of or parent.section_id or parent.parent_id
                )
            sections.append(current)
        lines.clear()

    def boundary(node: Tag, lines: list[Segment], event: str) -> None:
        nonlocal current, scope
        flush(lines)
        if event == "enter":
            parents.append((scope, current))
            scope = Section(
                "",
                current.level,
                node.get("data-paper-fetch-section-kind")
                or _declared_section_kind(node)
                or current.kind,
                "",
                _source_selector(node),
                source_scope_id=f"springer-scope-{offset}-{len(sections)}-{len(parents)}",
                parent_id=current.continuation_of
                or current.section_id
                or current.parent_id,
            )
            if scope.kind == "abstract":
                scope.language = html_node_language_hint(node) or current.language
            current = scope
        elif event == "leave":
            scope, previous = parents.pop()
            current = replace(
                previous,
                heading="",
                segments=(),
                rich_heading=(),
                section_id=None,
                source_heading_level=None,
                continuation_of=previous.continuation_of or previous.section_id,
            )
        else:
            heading = node
            owner = heading.find_parent("section")
            rich_heading = headings.get(
                heading.get("data-paper-fetch-path", "")
            ) or read_heading(heading, source_url=source_url)
            current = replace(
                scope,
                heading="",
                rich_heading=rich_heading,
                level=int(heading.name[1]),
                source_heading_level=int(heading.name[1]),
                source_selector=_source_selector(heading),
            )
            current.heading = current.rendered_heading
            if owner:
                if "c-article-section__title" in heading.get("class", []):
                    titles[id(owner)] = current
                elif id(owner) in titles:
                    current.parent_id = titles[id(owner)].section_id
            if heading.find_parent(class_="c-article-box__container"):
                current.region = "floating_box"
            if heading_kind := _declared_section_kind(heading):
                current.kind = heading_kind
            elif (
                current.kind == "back_matter"
                and heading.css.match(
                    ".c-article-section__content > h3.c-article__sub-heading"
                )
                and re.fullmatch(r"Ack\d+-content", heading.parent.get("id", ""))
                and current.heading.casefold() == "availability of data and materials"
            ):
                current.kind = "data_availability"
            if current.kind == "abstract":
                current.language = (
                    html_node_language_hint(heading)
                    or (html_node_language_hint(owner) if owner else None)
                    or scope.language
                )
            if (
                current.kind == "body"
                and heading.get("class")
                and "c-article__sub-heading" in heading["class"]
            ):
                declaration = current.heading.casefold()
                if declaration in {"code availability", "data availability"}:
                    current.kind = declaration.replace(" ", "_")

    if kind == "abstract":
        current.language = html_node_language_hint(root)
    lines: list[Segment] = []
    if root.name not in {"article", "section", "div", "main"}:
        # Render standalone paragraphs, boxes and lists with the same block
        # handling as their siblings inside the body.
        wrapper = Tag(name="div")
        root.wrap(wrapper)
        root = wrapper
    read_container(
        root,
        lines,
        source_url=source_url,
        section_boundary=boundary,
        record_paragraph=record_paragraph if evidence is not None else None,
    )
    flush(lines)
    return sections


_CC_IMAGES_NOTICE = (
    "The images or other third party material in this article are included in the article’s Creative Commons license, "
    "unless indicated otherwise in a credit line to the material. If material is not included in the article’s Creative "
    "Commons license and your intended use is not permitted by statutory regulation or exceeds the permitted use, "
    "you will need to obtain permission directly from the copyright holder. To view a copy of this license, visit"
)
_OPEN_ACCESS_NOTICES = {
    "This article is licensed under the Creative Commons license. To view a copy visit",
    "This is an open access article distributed under the terms of the Creative Commons Attribution Noncommercial License (",
    "This article is licensed under a Creative Commons Attribution 4.0 International License, which permits use, sharing, "
    "adaptation, distribution and reproduction in any medium or format, as long as you give appropriate credit to the "
    "original author(s) and the source, provide a link to the Creative Commons license, and indicate if changes were made. "
    + _CC_IMAGES_NOTICE,
    "This article is licensed under a Creative Commons Attribution-NonCommercial-NoDerivatives 4.0 International License, "
    "which permits any non-commercial use, sharing, distribution and reproduction in any medium or format, as long as you "
    "give appropriate credit to the original author(s) and the source, provide a link to the Creative Commons license, "
    "and indicate if you modified the licensed material. You do not have permission under this license to share adapted "
    "material derived from this article or parts of it. " + _CC_IMAGES_NOTICE,
}


def _remove_bibliographic_fields(article: Tag) -> None:
    # Remove the transferred fields and the share widget's own controls.
    # Their lists and wrappers can also contain independent article notes.
    for panel in article.select("#article-info-section > #article-info-content"):
        # A retained page may lack the data-test marker. The Crossmark icon
        # still has its canonical dialog URL and no article text.
        for control in panel.select(
            '.c-bibliographic-information__column > a[href="https://crossmark.crossref.org/dialog/"]'
            ':has(> img[src^="data:image/svg+xml;base64,"]:only-child)'
        ):
            if not control.get_text(strip=True):
                control.decompose()
        doi = panel.select_one(
            "[data-test=publication-history] abbr[title='Digital Object Identifier'] ~ .c-bibliographic-information__value"
        )
        doi_url = doi.get_text(strip=True) if doi else ""
        for citation in panel.select(
            ".c-bibliographic-information__column > p.c-bibliographic-information__citation"
        ):
            if (
                doi_url
                and citation.get_text(strip=True).endswith(doi_url)
                and not citation.select_one(":not(i, b)")
            ):
                citation.decompose()
        for heading in panel.select(
            "h3.c-article__sub-heading:has(+ ul.c-article-subject-list)"
        ):
            if heading.string == "Keywords" and heading.find_next_sibling(
                "ul"
            ).select_one("a[data-track-action='view keyword']"):
                heading.decompose()
        for field in panel.select(
            ".c-bibliographic-information__column > :is(a[data-test=crossmark], h3#citeas), "
            ".c-bibliographic-information__download-citation a[data-test=citation-link], "
            "ul.c-article-subject-list > li.c-article-subject-list__subject a[data-track-action='view keyword'], "
            "[data-component=share-box] .c-article-share-box :is("
            "h3:has(+ p.c-article-share-box__description), .c-article-share-box__description, "
            "button[data-track-action], .c-article-share-box__no-sharelink-info, "
            ".c-article-share-box__only-read-input, .c-article-share-box__additional-info)"
        ):
            field.decompose()
        for value in panel.select(
            "ul[data-test=publication-history] > li.c-bibliographic-information__list-item > p > "
            "span.u-hide + span.c-bibliographic-information__value"
        ):
            # A date/DOI field consists of a label, a hidden colon and its
            # value. Preserve any continuation after the published value.
            separator = value.find_previous_sibling("span")
            label = separator.previous_sibling
            field = None
            if isinstance(label, NavigableString) and label.strip() in {
                "Received",
                "Revised",
                "Accepted",
                "Published",
                "Version of record",
                "Issue date",
            }:
                field = value.find("time", datetime=True, recursive=False)
            elif (
                isinstance(label, Tag)
                and label.name == "abbr"
                and label.get("title") == "Digital Object Identifier"
                and value.string
                and re.fullmatch(r"https?://doi\.org/10\.\S+", value.string.strip())
            ):
                field = value.string
            if field is not None:
                label.extract()
                separator.decompose()
                field.extract()
        owner = panel.parent
        heading = owner.select_one(":scope > h2#article-info")
        if (
            heading
            and owner.get_text(strip=True) == heading.get_text(strip=True)
            and not owner.select_one("img, table, figure, math, a[href]")
        ):
            heading.decompose()


def prepare_article_scope(article: Tag) -> Tag:
    """Remove identified publisher components while the original DOM addresses exist."""
    scope = article.select_one(".c-article-body, [data-test='article-body']") or article
    # Nature appends dated reader submissions to the article column. Only
    # remove the posted items and their UI, leaving adjoining notes intact.
    for panel in scope.select(
        ":scope > .main-content ~ section > #article-comments-section"
    ):
        submitted = [
            item
            for item in panel.select(
                ":scope > #article-comments-content > ol.c-article-comments-list "
                "> li.c-article-comments-list__item"
            )
            if item.select_one(
                ":scope > p.c-article-comments-list__submitted > time[datetime]"
            )
        ]
        if submitted:
            for item in submitted:
                item.decompose()
            for control in panel.select(
                ":scope > h2#article-comments, "
                ":scope > #article-comments-content > p.c-article-section__content-banner"
            ):
                control.decompose()
    for statement in article.select(
        "#rightslink-content > p:has(+ p.c-article-rights)"
    ):
        boilerplate = (
            "Springer Nature or its licensor (e.g. a society or other partner) holds exclusive rights "
            "to this article under a publishing agreement with the author(s) or other rightsholder(s); "
            "author self-archiving of the accepted manuscript version of this article is solely governed "
            "by the terms of such publishing agreement and applicable law."
        )
        first = statement.contents[0] if statement.contents else None
        if isinstance(first, NavigableString) and first.startswith(boilerplate):
            first.replace_with(first.removeprefix(boilerplate))
    for link in article.select("#rightslink-content > p > a[rel~=license]"):
        # The open-access template has a bold label, a single notice, the
        # licence link and its closing sentence. Keep an unrecognized or
        # mixed paragraph, including any neighbouring author material.
        before = link.previous_sibling
        label = before.previous_sibling if isinstance(before, NavigableString) else None
        after = link.next_sibling
        if (
            isinstance(label, Tag)
            and label.name in {"strong", "b"}
            and label.get_text(strip=True) == "Open Access"
            and label.previous_sibling is None
            and str(before).strip().replace("licence", "license")
            in _OPEN_ACCESS_NOTICES
            and re.fullmatch(
                r"https?://creativecommons\.org/licenses/(?:by|by-nc|by-nc-nd)/(?:2\.0|4\.0)/?",
                link.get("href", ""),
            )
            and link.string in {link.get("href"), "CC BY"}
            and isinstance(after, NavigableString)
            and str(after).strip()
            in {
                ".",
                "), which permits any noncommercial use, distribution, and reproduction in any medium, "
                "provided the original author(s) and source are credited.",
            }
            and after.next_sibling is None
        ):
            link.parent.decompose()
    for node in article.select(
        "[data-test='entitlement-box-main'] [data-test='access-message'], "
        "[data-test='entitlement-box-main'] [data-test='pdf-link'], "
        "[data-test='entitlement-box-main'] a[data-track-action], "
        ".c-notes[data-test='c-notes'] > p.c-notes__text:has(a.c-preview-message__link), "
        ".app-article-access[data-test='access-article'] > .app-article-access__heading, "
        ".app-article-access[data-test='access-article'] a[data-track-action='institution access'], "
        ".app-article-access[data-test='access-article'] > .c-article-buy-box, "
        ".u-display-none > .js-c-reading-companion-figures-item, "
        "p[data-test='institution-access-preview'], .c-pdf-preview, [data-test='pdf-preview'], "
        "section.c-article-recommendations > .c-article-recommendations-title, section.c-article-recommendations .c-article-recommendations-card, "
        ".app-explore-related-subjects, .app-nls-widget, [data-test='article-figures'], "
        "[data-component='article-subject-links'], #researcher-profile-container, "
        ".app-peer-review__link, .LiveAreaSection .BuyBoxSection, nav.c-access-options, "
        "nav > :is(ul, ol):has(a[href]), "
        "h2#access-options.c-article-section__title, "
        "#rightslink-section > #rightslink, "
        "#rightslink-content p.c-article-rights > a[data-track-action='view rights and permissions'], "
        "#editorial-summary button.c-article-editorial-summary__button, "
        "#author-information-content #author-notes.u-visually-hidden, "
        "#author-information-content [data-test='author-info'] > .c-article__sub-heading, "
        "#author-information-content .c-article-authors-search"
    ):
        node.decompose()
    _remove_bibliographic_fields(article)
    if scope is article:
        for node in article.select(":scope > header > h1, :scope > h1"):
            node.decompose()
    # Some captions put notes after an inline title without a separate title
    # element. Only the leading inline run belongs to the viewer replacement.
    for caption in article.select(
        ".c-article-table figcaption:has(p):not(:has([data-test='table-caption'], [data-paper-fetch-table-caption]))"
    ):
        title_nodes = list(
            takewhile(
                lambda n: (
                    not isinstance(n, Tag) or n.name not in {"p", "div", "ul", "ol"}
                ),
                caption.contents,
            )
        )
        if not any(str(n).strip() for n in title_nodes):
            continue
        label = Tag(name="span", attrs={"data-paper-fetch-table-caption": "1"})
        title_nodes[0].insert_before(label)
        for node in title_nodes:
            label.append(node.extract())
    return scope


def article_content_roots(article: Tag, scope: Tag) -> list[Tag]:
    if scope is article:
        return [article]
    # A sibling in the article's text column can continue the paper on either
    # side of the body. Stop at the header, sidebar or publisher component.
    outside = (
        "article, header, nav, footer, aside, [role=navigation], [role=complementary], "
        ".c-article-header, .c-context-bar, .c-pdf-button__container, "
        ".js-context-bar-sticky-point-mobile, .c-article-latest-content__container, "
        ".c-article-related-articles, .c-article-subjects, #rights-link, "
        ".c-article-recommendations-card, .js-jobs-career-wrapper"
    )
    column = (
        scope.find_parent(class_="c-article-main-column")
        or scope.find_parent("main")
        or article
    )
    root_ids = {id(scope)}
    branch = scope
    content = (
        "p, section, figure, blockquote, ol, ul, table, .c-article-box, "
        ".c-article-corrections__container, .c-article-references__container"
    )
    while branch is not column and branch is not article:
        for siblings in (branch.find_previous_siblings(), branch.find_next_siblings()):
            for node in siblings:
                if node.css.match(outside):
                    break
                if node.name in {"script", "style", "template", "hr"}:
                    continue
                if not (
                    node.css.match(content)
                    or (
                        node.name == "div"
                        and node.select_one(content)
                        and not node.select_one(outside)
                    )
                ):
                    break
                root_ids.add(id(node))
        branch = branch.parent

    news = scope.css.match(NATURE_NEWS_BODY)
    explicit = (
        column.select(
            ".c-article-corrections__container, .c-article-references__container"
        )
        if news
        else article.select("section[data-title]")
    )
    root_ids.update(
        id(node)
        for node in article.select(
            ".c-article-header .c-status-message > p[data-paper-fetch-section-kind], "
            "#editorial-summary.c-article-editorial-summary__container"
        )
    )
    scope_ancestors = {id(p) for p in scope.parents}
    for node in explicit:
        if id(node) in scope_ancestors or (not news and node.find_parent("section")):
            continue
        lineage = takewhile(lambda p: p is not article, (node, *node.parents))
        if not any(p is scope or p.css.match(outside) for p in lineage):
            root_ids.add(id(node))
    return [
        node
        for node in article.descendants
        if id(node) in root_ids and not any(id(p) in root_ids for p in node.parents)
    ]


def article_asset_sections(roots: list[Tag]) -> tuple[list[Tag], list[Tag]]:
    sections = []
    for root in roots:
        if root.css.match("section[data-title]"):
            sections.append(root)
        sections.extend(root.select("section[data-title]"))
    supplementary, source_data = _springer_collect_asset_sections(
        sections, structured=True
    )
    owners = {id(n) for n in [*supplementary, *source_data]}
    for root in roots:
        components = root.select("[data-test=supplementary-info]")
        if root.get("data-test") == "supplementary-info":
            components.insert(0, root)
        for component in components:
            if id(component) not in owners and not any(
                id(p) in owners for p in component.parents
            ):
                # BMC labels its file-only sections in several ways. A mixed
                # section keeps its own text and only the file block is scoped.
                if component.css.match(
                    ".c-article-body > .main-content ~ section > .c-article-section:only-child "
                    "> h2.c-article-section__title:first-child + .c-article-section__content:last-child "
                    "> [data-test=supplementary-info]"
                ) and all(
                    n is component or isinstance(n, NavigableString) and not n.strip()
                    for n in component.parent.children
                ):
                    component = component.find_parent("section")
                supplementary.append(component)
                owners.add(id(component))
    return supplementary, source_data


def _article_regions(soup, scope, main):
    """Split only at publisher region boundaries. Ordinary wrappers are transparent."""
    markers = (
        ".main-content, section, .c-article-section__content--standfirst, "
        "[data-test=supplementary-info], div#data-availability, div#code-availability"
    )

    def contains_region(node):
        return isinstance(node, Tag) and (
            node.css.match(markers) or node.select_one(markers) is not None
        )

    if scope is main or scope.css.match(markers):
        yield scope
        return
    for boundary, children in groupby(list(scope.children), contains_region):
        run = list(children)
        if boundary:
            for child in run:
                yield from _article_regions(soup, child, main)
        elif any(isinstance(n, Tag) or str(n).strip() for n in run):
            # The renderer accepts a container. Group consecutive siblings so
            # a heading and the unwrapped prose after it keep one owner.
            first = next((n for n in run if isinstance(n, Tag)), scope)
            wrapper = soup.new_tag("div")
            wrapper["data-paper-fetch-source"] = _source_selector(first)
            run[0].insert_before(wrapper)
            for node in run:
                wrapper.append(node.extract())
            yield wrapper


def extract_structured_sections(
    soup: BeautifulSoup,
    source_url: str,
    article: Tag,
    main: Tag | None,
    *,
    headings: dict[str, tuple[Inline, ...]],
) -> dict:
    nature = is_nature_url(source_url)
    for number in article.select(
        "ol.u-list-style-none > li > span.u-custom-list-number"
    ):
        if number.parent and number.find_previous_sibling() is None:
            number.parent["data-list-item-label"] = number.get_text(strip=True)
            number.decompose()
    extended_tables = (
        article.select("[data-paper-fetch-table-mention]") if nature else []
    )
    for mention in extended_tables:
        owner = mention.find_parent("section", attrs={"data-title": True})
        if (
            owner
            and owner.get("data-title", "").casefold()
            in SPRINGER_EXTENDED_DATA_SECTION_TITLES
        ):
            continue
        region = soup.new_tag("section")
        region["data-paper-fetch-extended-table"] = "true"
        region["data-paper-fetch-source"] = _source_selector(mention)
        mention.wrap(region)
        prepend_generated_heading(region, mention, "Extended Data")

    scope = article.select_one(".c-article-body, [data-test='article-body']") or article
    roots = article_content_roots(article, scope)
    news_column = (
        main.find_parent(class_="c-article-main-column")
        if main is not None and main.css.match(NATURE_NEWS_BODY)
        else None
    )
    candidates = []
    news_doi_line = None
    if news_column is not None:
        prepare_nature_news_content(article)
        identifier = soup.select_one('meta[name="dc.identifier"][content^="doi:"]')
        if identifier:
            news_doi_line = "doi: https://doi.org/" + identifier[
                "content"
            ].removeprefix("doi:")
        for field in news_column.select(
            ".c-article-header header .c-article-teaser-text, "
            ".c-article-header header [data-test=author-info] "
            ".c-article-authors-listing__item:has(> .c-article-author-affiliation__list)"
        ):
            if "c-article-teaser-text" in field.get("class", ()):
                field["data-paper-fetch-section-kind"] = "lead"
            else:
                field["data-paper-fetch-source"] = _source_selector(field)
                field["data-paper-fetch-section-kind"] = "front_matter"
                field.name = "div"
                for search in field.select(".c-article-authors-search__list"):
                    search.decompose()
                name = field.select_one(":scope > .c-article-authors-search__title")
                if name:
                    name["data-paper-fetch-source"] = _source_selector(name)
                    name.name = "p"
            candidates.append(field)
    for root in roots:
        if root is scope:
            candidates.extend(_article_regions(soup, scope, main))
        else:
            candidates.append(root)
    supplementary, source_data = article_asset_sections(roots)
    supplementary_ids = {id(n) for n in [*supplementary, *source_data]}
    regions = []
    for region in candidates:
        source = _source_selector(region)
        if region is main:
            kind = "body"
        elif "c-article-corrections__container" in region.get("class", []):
            kind = "back_matter"
        elif region.has_attr("data-paper-fetch-extended-table"):
            kind = "supplementary"
        elif header_kind := region.get("data-paper-fetch-section-kind"):
            kind = header_kind
        elif "c-article-section__content--standfirst" in region.get("class", []):
            kind = "lead"
        elif declared := _declared_section_kind(region):
            kind = declared
        elif region.get("data-title") == "PowerPoint slides" and (
            slides := region.select(
                "[data-test='supplementary-info'] .c-article-supplementary__title > "
                "a[data-test='supp-info-link'][data-track-action='view supplementary info'][href$='.ppt']"
            )
        ):
            for slide in slides:
                slide.decompose()
            content = region.select_one(".c-article-section__content")
            if (
                content
                and not content.get_text(strip=True)
                and not content.select_one("img,table,math,figure,a[href]")
            ):
                continue
            kind = "supplementary"
        elif id(region) in supplementary_ids:
            kind = "supplementary"
        elif (
            news_doi_line
            and region.name == "p"
            and region.select_one(":scope > em:only-child")
            and region.get_text(strip=True) == news_doi_line
        ):
            kind = "back_matter"
        elif region.css.match(".c-article-references__container"):
            kind = "back_matter"
        else:
            kind = "body"
        regions.append((region, kind, source))

    for node in [
        *supplementary,
        *source_data,
        *article.select("[data-paper-fetch-extended-table]"),
    ]:
        node["data-paper-fetch-section-kind"] = "supplementary"
    for node in article.select(
        ".c-article-corrections__container, .c-article-references__container"
    ):
        node["data-paper-fetch-section-kind"] = "back_matter"
    for node in article.select("#data-availability, #code-availability"):
        if node.name in {"div", "section", "p"}:
            node["data-paper-fetch-section-kind"] = _declared_section_kind(node)
        elif node.name in {"h2", "h3", "h4", "h5", "h6"} and node.parent.name == "div":
            if not node.parent.has_attr("data-paper-fetch-section-kind"):
                node.parent["data-paper-fetch-section-kind"] = ""

    evidence: list[BodyEvidence] = []
    structure_dom = BeautifulSoup(
        '<article><div class="c-article-body"></div></article>', choose_parser()
    )
    for node, kind, _ in regions:
        if kind == "body":
            structure_dom.div.append(deepcopy(node))
    _prepare_objects(article, soup, source_url)
    for node in article.select(
        "[data-paper-fetch-figure], .c-article-section__figure-description, figcaption, .c-article-table"
    ):
        node["data-paper-fetch-nonprose"] = "1"
    ordered_sections: list[Section] = []
    for region, kind, source in regions:
        blocks = _sections(
            region,
            kind,
            source,
            source_url=source_url,
            evidence=evidence if kind == "body" else None,
            headings=headings,
            offset=len(ordered_sections),
        )
        ordered_sections.extend(blocks)
    markdown, fields = source_section_payload(ordered_sections, title=None)
    return {
        **fields,
        "structure_dom": structure_dom,
        "confirmed_body_sections": evidence,
        "markdown_text": markdown,
    }
