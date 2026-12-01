"""Source-ordered sections for Nature and SpringerLink articles."""

from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import asdict, replace
from itertools import groupby, takewhile
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from ..extraction.html.language import html_node_language_hint
from ..extraction.markdown_render.figures import (
    FIGURE_LABEL_PATTERN,
    INLINE_FIGURE_ALT_ATTR,
    INLINE_FIGURE_SRC_ATTR,
)
from ..models.render import render_section
from ..models.schema import Section
from ._html_section_markdown import (
    render_clean_text_from_html,
    render_container_markdown,
    render_heading_text_from_html,
)
from ._springer_dom import (
    SPRINGER_EXTENDED_DATA_SECTION_TITLES,
    _springer_collect_asset_sections,
    promote_springer_media_url_to_full_size,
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
    # Keep addresses from the original tree when table pages are hydrated,
    # elements are cloned or the retained regions are traversed separately.
    for node in article.select(
        "h1,h2,h3,h4,h5,h6,section,.main-content,.c-article-section__content--standfirst,"
        ".c-article-table,[data-test='inline-table'], p:not(.main-content p), .c-article-corrections__container"
    ):
        node["data-paper-fetch-source"] = _source_selector(node)


def _prepare_objects(article: Tag, soup: BeautifulSoup, source_url: str) -> None:
    strip_supplement_download_controls(article)
    for anchor in article.select("a[href]"):
        anchor["href"] = urljoin(source_url, anchor["href"])
    _normalize_springer_nature_inline_mathjax(article)
    for control in article.select(
        "figure .c-article-section__figure-link a[data-track-action='view figure'], "
        ".c-article-metrics-bar__wrapper > ul.c-article-metrics-bar > li[data-test] > .c-article-metrics-bar__count, "
        ".c-article-metrics-bar__wrapper .c-article-metrics-bar__details a[data-track-action='view metrics'], "
        ".c-article-section__figure > span.u-visually-hidden[id^='ai-alt-disclaimer-illus-'], "
        "figure .c-article-section__figure-item span.u-visually-hidden[id^='ai-alt-disclaimer-figure-']"
    ):
        control.decompose()
    # Peer-review attachments are outside the supplementary asset contract.
    # Leave any independent description in their containing item.
    for link in article.select(
        "[data-test='supplementary-info'] h3.c-article-supplementary__title > "
        "a[data-test='supp-info-link'][data-track-action='view supplementary info'][href$='.pdf']"
    ):
        if link.get("data-track-label") in {
            "peer review file",
            "transparent peer review file",
        }:
            link.decompose()
    for link in article.select(
        ".c-article-supplementary__title a[data-supp-info-image]"
    ):
        if not link["data-supp-info-image"]:
            continue
        image = soup.new_tag(
            "img", src=urljoin(source_url, link["data-supp-info-image"])
        )
        image[INLINE_FIGURE_ALT_ATTR] = link.get_text(" ", strip=True)
        image[INLINE_FIGURE_SRC_ATTR] = image["src"]
        link.parent.insert_after(image)
    for box_image in article.select(".c-article-box__content > img[src]"):
        box_image["src"] = (
            promote_springer_media_url_to_full_size(box_image["src"])
            or box_image["src"]
        )
    for figure in article.select("figure"):
        # Render the identified image and caption with the ordinary inline
        # tools. Leave other paragraphs, links and formulas in the object.
        for link in figure.select(
            ".c-article-section__figure-description > p > a:only-child"
        ):
            if (
                link.get_text(strip=True) == "PowerPoint slide"
                and link.parent.get_text(strip=True) == "PowerPoint slide"
            ):
                link.decompose()
        caption = figure.find("figcaption", recursive=False)
        label = ""
        if caption is not None:
            text = render_clean_text_from_html(caption)
            bold = text.startswith("**") and text.endswith("**")
            if bold:
                text = text[2:-2]
            match = FIGURE_LABEL_PATTERN.fullmatch(text)
            if match:
                label = f"Figure {match[1]}."
                caption["data-paper-fetch-markdown"] = "1"
                remainder = f"**{match[2]}**" if bold and match[2] else match[2]
                caption.string = f"**{label}** {remainder}".strip()
            caption.name = "p"
        for image in figure.select("img[src]"):
            if image.find_parent(class_="c-article-section__figure-description") or (
                caption and caption in image.parents
            ):
                continue
            src = image["src"]
            image[INLINE_FIGURE_SRC_ATTR] = (
                promote_springer_media_url_to_full_size(src) or src
            )
            image[INLINE_FIGURE_ALT_ATTR] = label or image.get("alt", "Figure")
            if caption and image.find_parent("a") is None:
                caption.insert_before(image.extract())
        figure.name = "div"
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
    if title in {"data availability", "code availability"}:
        return title.replace(" ", "_")
    return None


def _sections(
    root: Tag, kind: str, selector: str, *, nature: bool, evidence: list[Section] | None
) -> list[Section]:
    sections: list[Section] = []
    by_owner: dict[str, Section] = {}
    current = Section("", 2, kind, "", selector)

    paragraphs: list[str] = []

    def record_paragraph(node: Tag) -> None:
        if current.kind == "body" and not node.css.match(
            "[data-paper-fetch-figure] p, .c-article-section__figure-description p, "
            "[data-test='supplementary-info'] p, .c-article-table p"
        ):
            plain = node.get_text(" ", strip=True)
            if plain:
                paragraphs.append(plain)

    def boundary(heading: Tag | None, lines: list[str]) -> None:
        nonlocal current
        if evidence is not None and paragraphs:
            evidence.append(replace(current, text="\n\n".join(paragraphs)))
            paragraphs.clear()
        current.text = "\n".join(lines).strip()
        if (current.heading or current.text) and not (
            current.source_selector == "#author-information" and not current.text
        ):
            sections.append(current)
        lines.clear()
        current = Section("", 2, kind, "", selector)
        if heading is not None and heading.name == "section":
            parent = heading.find_parent("section")
            if parent and (owner_section := by_owner.get(_source_selector(parent))):
                current = Section(
                    "",
                    owner_section.level,
                    owner_section.kind,
                    "",
                    owner_section.source_selector,
                )
            return
        if heading is not None:
            current.heading = render_heading_text_from_html(heading)
            owner = heading.find_parent("section")
            if owner is not None and (
                owner.has_attr("data-paper-fetch-extended-table")
                or (
                    owner.get("data-title", "").casefold()
                    in SPRINGER_EXTENDED_DATA_SECTION_TITLES
                    and owner.select_one(
                        ".c-article-supplementary__item, [data-paper-fetch-table-mention], [data-paper-fetch-supplementary], .c-article-table"
                    )
                )
            ):
                current.kind = "supplementary"
            if owner:
                current.kind = _declared_section_kind(owner) or current.kind
            current.level = int(heading.name[1])
            current.source_selector = heading["data-paper-fetch-source"]
            if owner:
                by_owner[_source_selector(owner)] = current
            if (
                nature
                and owner
                and "c-article-section__title" in heading.get("class", [])
                and owner.get("data-title", "").casefold() == "online methods"
            ):
                current.heading = "Methods"
            if (
                current.kind == "body"
                and heading.get("class")
                and "c-article__sub-heading" in heading["class"]
            ):
                declaration = current.heading.casefold()
                if declaration in {"code availability", "data availability"}:
                    current.kind = declaration.replace(" ", "_")

    lines: list[str] = []
    render_container_markdown(
        root,
        lines,
        level=2,
        retained=True,
        preserve_heading_levels=True,
        section_boundary=boundary,
        record_paragraph=record_paragraph if evidence is not None else None,
    )
    boundary(None, lines)
    return sections


def prepare_article_scope(article: Tag) -> Tag:
    """Remove identified publisher components while the original DOM addresses exist."""
    scope = article.select_one(".c-article-body, [data-test='article-body']") or article
    for statement in article.select(
        "#rightslink-content > p:has(+ p.c-article-rights)"
    ):
        if statement.get_text(" ", strip=True).startswith(
            "Springer Nature or its licensor (e.g. a society or other partner) holds exclusive rights"
        ):
            statement.decompose()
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
        "h2#access-options.c-article-section__title, "
        "#rightslink-section > #rightslink, #rightslink-content p.c-article-rights, "
        "#rightslink-content p:has(a[rel~=license]), "
        "#article-info-section > #article-info, #article-info-section > #article-info-content, "
        "#author-information-content #author-notes.u-visually-hidden, "
        "#author-information-content h3#affiliations, #author-information-content .c-article-author-affiliation__list, "
        "#author-information-content [data-test='author-info'] > .c-article__sub-heading, "
        "#author-information-content .c-article-authors-search, "
        "#author-information-content h3#corresponding-author, #author-information-content #corresponding-author-list"
    ):
        node.decompose()
    if scope is article:
        for node in article.select(":scope > header > h1, :scope > h1"):
            node.decompose()
    # Some captions put notes after an inline title without a separate title
    # element. Only the leading inline run belongs to the viewer replacement.
    for caption in scope.select(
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
    return [
        scope,
        *(
            n
            for n in article.select("section[data-title]")
            if scope is not n
            and scope not in n.parents
            and n.find_parent("section") is None
            and n.find_parent("article") is article
        ),
    ]


def article_asset_sections(roots: list[Tag]) -> tuple[list[Tag], list[Tag]]:
    sections = []
    for root in roots:
        if root.css.match("section[data-title]"):
            sections.append(root)
        sections.extend(root.select("section[data-title]"))
    return _springer_collect_asset_sections(sections, structured=True)


def _source_asset_scopes(
    body_regions: list[Tag], supplementary: list[Tag], source_data: list[Tag]
) -> tuple[str, str, str]:
    body = []
    for region in body_regions:
        node = deepcopy(region)
        nested, data = _springer_collect_asset_sections(
            node.select("section[data-title]"), structured=True
        )
        for section in [*nested, *data]:
            section.decompose()
        for box in node.select(".c-article-box__content > img"):
            box.wrap(Tag(name="figure"))
        body.append(str(node))
    return (
        "\n".join(body),
        "\n".join(map(str, supplementary)),
        "\n".join(map(str, [*supplementary, *source_data])),
    )


def _article_regions(soup, scope, main):
    """Split only at publisher region boundaries. Ordinary wrappers are transparent."""
    markers = ".main-content, section, .c-article-section__content--standfirst"

    def contains_region(node):
        return isinstance(node, Tag) and (
            node.css.match(markers) or node.select_one(markers) is not None
        )

    if (
        scope is main
        or scope.name == "section"
        or scope.css.match(".c-article-section__content--standfirst")
    ):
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
    soup: BeautifulSoup, source_url: str, article: Tag, main: Tag | None
) -> dict:
    nature = is_nature_url(source_url)
    for caption in article.select("figcaption.c-article-table__figcaption"):
        figure = caption.parent
        link = figure.select_one("a[data-test='table-link'][href]")
        if figure.name == "figure" and link and not figure.select_one("img, table"):
            link.clear()
            title = (
                caption.select_one(
                    "[data-test='table-caption'], [data-paper-fetch-table-caption]"
                )
                or caption
            )
            for child in list(title.contents):
                link.append(child.extract())
            title.replace_with(link.extract())
            figure.name = "div"
            if link.get_text(strip=True).startswith(
                "Extended Data Table"
            ) and not figure.find_parent(
                attrs={"data-paper-fetch-table-mention": True}
            ):
                figure["data-paper-fetch-table-mention"] = "true"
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
        heading = soup.new_tag("h2")
        heading["data-paper-fetch-source"] = _source_selector(mention)
        region["data-paper-fetch-source"] = _source_selector(mention)
        heading.string = "Extended Data"
        mention.wrap(region)
        region.insert(0, heading)

    scope = article.select_one(".c-article-body, [data-test='article-body']") or article
    roots = article_content_roots(article, scope)
    news_column = (
        main.find_parent(class_="c-article-main-column")
        if main is not None and main.css.match(NATURE_NEWS_BODY)
        else None
    )
    teaser = None
    if news_column is not None:
        prepare_nature_news_content(article)
        teaser = news_column.select_one(
            ".c-article-header header .c-article-teaser-text"
        )
        candidates = [
            n
            for n in news_column.select(
                ".main-content, .c-article-corrections__container"
            )
            if n is main or "c-article-corrections__container" in n.get("class", [])
        ]
    else:
        candidates = list(_article_regions(soup, scope, main))
        # Some templates place supplementary sections beside the article body.
        if scope is not article:
            candidates.extend(roots[1:])
            order = {id(n): i for i, n in enumerate(article.descendants)}
            candidates.sort(key=lambda n: order[id(n)])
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
        elif id(region) in supplementary_ids or region.select_one(
            "[data-test='supplementary-info']"
        ):
            kind = "supplementary"
        elif region.select_one("#data-availability, #code-availability"):
            kind = region.select_one("#data-availability, #code-availability")[
                "id"
            ].replace("-", "_")
        else:
            kind = "body"
        regions.append((region, kind, source))

    evidence: list[Section] = []
    body_html = "".join(str(n) for n, k, _ in regions if k == "body")
    asset_regions = [n for n, k, _ in regions if k != "supplementary"]
    asset_scopes = _source_asset_scopes(asset_regions, supplementary, source_data)
    _prepare_objects(article, soup, source_url)
    ordered_sections: list[Section] = []
    abstracts: list[dict[str, Any]] = []
    body_sections = []
    main_sections: list[Section] = []
    for region, kind, source in regions:
        blocks = _sections(
            region,
            "body" if kind == "lead" else kind,
            source,
            nature=nature,
            evidence=evidence if kind == "body" else None,
        )
        if kind == "body":
            main_sections.extend(b for b in blocks if b.kind == "body")
        if region is main and teaser is not None:
            # The header and opening paragraphs belong to the same news
            # column. Keep the original main blocks for access assessment.
            lead = render_clean_text_from_html(teaser, collapse_prose_line_breaks=True)
            if blocks and not blocks[0].heading:
                blocks = [
                    replace(
                        blocks[0],
                        text=f"{lead}\n\n{blocks[0].text}".strip(),
                        source_selector=_source_selector(news_column),
                    ),
                    *blocks[1:],
                ]
            elif lead:
                blocks = [
                    Section("", 2, "body", lead, _source_selector(teaser)),
                    *blocks,
                ]
        for block in blocks:
            if block.kind == "abstract":
                abstracts.append(
                    {
                        **asdict(block),
                        "heading": block.heading or "Abstract",
                        **(
                            {"language": html_node_language_hint(region)}
                            if not nature
                            else {}
                        ),
                        "order": len(ordered_sections),
                    }
                )
            else:
                body_sections.append(block)
            ordered_sections.append(block)
    return {
        "asset_scopes": asset_scopes,
        "body_sections": body_sections,
        "abstract_sections": abstracts,
        "body_html": f'<article><div class="c-article-body">{body_html}</div></article>',
        "confirmed_body_sections": evidence,
        "markdown_text": "\n\n".join(
            render_section(section) for section in ordered_sections
        ),
        "body_markdown": "\n\n".join(
            render_section(section) for section in main_sections
        ),
        "section_hints": [
            {
                "heading": s.heading,
                "level": s.level,
                "kind": s.kind,
                "source_selector": s.source_selector,
                "order": i,
            }
            for i, s in enumerate(body_sections)
            if s.heading
        ],
        "cleaned_html": str(article),
    }
