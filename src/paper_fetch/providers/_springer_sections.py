"""Source-ordered sections for Nature and SpringerLink articles."""

from __future__ import annotations

import re
from dataclasses import asdict, replace
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from ..extraction.html.language import html_node_language_hint
from ..extraction.html.object_links import prepare_retained_object_links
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
    if node.name == "article":
        return "article"
    index = 1 + sum(1 for _ in node.find_previous_siblings(node.name))
    return f"{_source_selector(node.parent)} > {node.name}:nth-of-type({index})"


def mark_article_sources(article: Tag) -> None:
    # Keep addresses from the original tree when table pages are hydrated,
    # elements are cloned or the retained regions are traversed separately.
    for node in article.select(
        "h1,h2,h3,h4,h5,h6,section,.main-content,.c-article-section__content--standfirst,"
        ".c-article-table,[data-test='inline-table']"
    ):
        node["data-paper-fetch-source"] = _source_selector(node)


def _prepare_objects(article: Tag, soup: BeautifulSoup, source_url: str) -> None:
    strip_supplement_download_controls(article)
    for anchor in article.select("a[href]"):
        anchor["href"] = urljoin(source_url, anchor["href"])
    for image in article.select("img[src]"):
        image["src"] = urljoin(source_url, image["src"])
    _normalize_springer_nature_inline_mathjax(article)
    for control in article.select(
        "section.c-article-recommendations[data-track-component='inline-recommendations'] > .c-article-recommendations-title, "
        "section.c-article-recommendations[data-track-component='inline-recommendations'] .c-article-recommendations-card, "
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


def _sections(root: Tag, kind: str, selector: str, *, nature: bool) -> list[Section]:
    sections: list[Section] = []
    by_owner: dict[str, Section] = {}
    current = Section("", 2, kind, "", selector)

    def boundary(heading: Tag | None, lines: list[str]) -> None:
        nonlocal current
        current.text = "\n".join(lines).strip()
        if current.heading or current.text:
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
            if owner and re.fullmatch(r"Abs\d+", owner.get("aria-labelledby", "")):
                current.kind = "abstract"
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
    )
    boundary(None, lines)
    return sections


def extract_structured_sections(
    soup: BeautifulSoup, source_url: str, article: Tag, main: Tag | None
) -> dict:
    nature = is_nature_url(source_url)
    mark_article_sources(article)
    prepare_retained_object_links(article, source_url)
    for caption in article.select("figcaption.c-article-table__figcaption"):
        figure = caption.parent
        link = figure.select_one("a[data-test='table-link'][href]")
        if figure.name == "figure" and link and not figure.select_one("img, table"):
            link.clear()
            for child in list(caption.contents):
                link.append(child.extract())
            caption.replace_with(link.extract())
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

    news_column = (
        main.parent if main is not None and main.css.match(NATURE_NEWS_BODY) else None
    )
    teaser = None
    if news_column is not None:
        prepare_nature_news_content(article)
        teaser = news_column.select_one(
            ":scope > .c-article-header header .c-article-teaser-text"
        )
        candidates = news_column.select(
            ":scope > div.c-article-body.main-content, :scope > .c-article-corrections__container"
        )
    elif not nature:
        # The masthead, access offer, preview gallery and reading companion are
        # siblings of the published article sections. References sit in a suffix.
        candidates = article.select(
            "div.c-article-body > .main-content, "
            "div.c-article-body > section:has(> .c-article-section), "
            "#MagazineFulltextArticleBodySuffix > section:has(> .c-article-section)"
        )
    else:
        candidates = article.select(
            ".main-content, section[data-title], [data-paper-fetch-extended-table], .c-article-section__content--standfirst"
        )
    regions = []
    for region in candidates:
        if region.parent is None:
            continue
        source = _source_selector(region)
        if region is main:
            kind = "body"
        elif news_column is not None:
            kind = "back_matter"
        elif any(
            parent is main
            or (parent.name == "section" and parent.has_attr("data-title"))
            for parent in region.parents
        ):
            continue
        elif region.has_attr("data-paper-fetch-extended-table"):
            kind = "supplementary"
        elif "c-article-section__content--standfirst" in region.get("class", []):
            kind = "body"
        elif re.fullmatch(r"Abs\d+", region.get("aria-labelledby", "")) or (
            region.get("data-title", "").casefold() == "abstract"
            and region.select_one(".c-article-section__content")
        ):
            kind = "abstract"
        elif components := region.select(
            ":scope > #rightslink-section:has(> #rightslink-content), "
            ":scope > #article-info-section:has(> #article-info-content), "
            ":scope > .c-article-section > .c-article-section__content > [data-container-section=references]"
        ):
            for component in components:
                if component.get("data-container-section") == "references":
                    heading = region.find(id=region.get("aria-labelledby", ""))
                    if heading:
                        heading.decompose()
                component.decompose()
            kind = "back_matter"
        elif region.get("aria-labelledby") == "author-information":
            retained = soup.new_tag("div")
            for block in region.select(
                "#author-information-content > ol.c-article-author-information__list, #contributions"
            ):
                if block.name == "ol":
                    if heading := region.select_one("h2#author-information"):
                        retained.insert(0, heading.extract())
                    retained.append(block.extract())
                else:
                    siblings = list(block.next_siblings)
                    retained.append(block.extract())
                    for sibling in siblings:
                        if isinstance(sibling, Tag) and sibling.name in {"h2", "h3"}:
                            break
                        retained.append(sibling.extract())
            if not retained.contents:
                continue
            region.append(retained)
            region = retained
            kind = "back_matter"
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
        elif region.select_one("[data-test='supplementary-info']"):
            kind = "supplementary"
        elif region.select_one("#data-availability, #code-availability"):
            kind = region.select_one("#data-availability, #code-availability")[
                "id"
            ].replace("-", "_")
        elif region.select_one(".c-article-section__content") or region.find_parent(
            class_="c-article-body"
        ):
            kind = "back_matter"
        else:
            continue
        regions.append((region, kind, source))

    _prepare_objects(article, soup, source_url)
    ordered_sections: list[Section] = []
    abstracts: list[dict[str, Any]] = []
    body_sections = []
    main_sections = []
    for region, kind, source in regions:
        blocks = _sections(region, kind, source, nature=nature)
        if main is not None and region is main:
            main_sections = blocks
            if teaser is not None:
                # The header and opening paragraphs belong to the same news
                # column. Keep the original main blocks for access assessment.
                lead = render_clean_text_from_html(
                    teaser, collapse_prose_line_breaks=True
                )
                if blocks and not blocks[0].heading:
                    blocks = [
                        replace(
                            blocks[0],
                            text=f"{lead}\n\n{blocks[0].text}".strip(),
                            source_selector=_source_selector(main.parent),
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
        "body_sections": body_sections,
        "abstract_sections": abstracts,
        "body_html": f'<article><div class="c-article-body">{main if main is not None else ""}</div></article>',
        "markdown_text": "\n\n".join(
            render_section(section) for section in ordered_sections
        ),
        "body_markdown": "\n\n".join(
            render_section(section)
            for section in main_sections
            if section.kind == "body"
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
