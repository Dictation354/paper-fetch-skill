"""Annual Reviews provider-owned HTML extraction helpers."""

from __future__ import annotations

import re
from collections.abc import Mapping
from copy import deepcopy
from typing import Any
from urllib.parse import parse_qs, quote, urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from ..extraction.html._metadata import (
    EXPLICIT_ABSTRACT_META_KEYS,
    merge_html_metadata,
    parse_html_metadata,
)
from ..extraction.html.assets.figures import _figure_assets_from_soup_node
from ..extraction.html.assets.formulas import extract_formula_assets
from ..extraction.html.assets.silverchair import promote_silverchair_srcset_originals
from ..extraction.html.inline import render_html_inline_node
from ..extraction.html.parsing import choose_parser
from ..extraction.html.shared import short_text
from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.html.tables import render_table_markdown
from ..extraction.markdown_render.figures import (
    INLINE_FIGURE_ALT_ATTR,
    INLINE_FIGURE_SRC_ATTR,
)
from ..extraction.markdown_render.tables import normalize_table_cell_text
from ..models import AssetProfile, Section
from ..publisher_identity import extract_doi, normalize_doi
from ..quality.html_availability import (
    HtmlQualityAssessor,
    require_source_html_fulltext,
)
from ..utils import normalize_text
from ._html_section_markdown import (
    mark_source_selectors,
    render_clean_text_from_html,
    render_source_sections,
    source_section_payload,
    source_selector,
)

# Article controls are identified in their source components.
_UI = (
    ".sectionDivider > .menuButton, .articleSection > .dropDownMenu, "
    "form#pptDwnld.pptForm, .showPPT[data-showppt], .itemFullTextLoading, "
    ".table-caption-container > a.toggle-table, .table-caption-container > a.open-table-fullscreen, "
    "#viewGlossaryPopup .modal-header > button[data-dismiss=modal], "
    "#viewFootnotePopup .modal-header > button[data-dismiss=modal], "
    "#viewGlossaryPopup .modal-footer > button[data-dismiss=modal], "
    "#viewFootnotePopup .modal-footer > button[data-dismiss=modal]"
)
_REFERENCE_TOOLS = (
    ":scope > .js-references, :scope > a.externallink, :scope > a.js-externallink"
)
_PUNCT_SPACE_RE = re.compile(r"\s+([,.;:])")


def direct_article_url(doi: str) -> str:
    normalized_doi = normalize_doi(doi)
    return f"https://www.annualreviews.org/content/journals/{quote(normalized_doi, safe='/')}"


def direct_pdf_url(doi: str) -> str:
    normalized_doi = normalize_doi(doi)
    return f"https://www.annualreviews.org/doi/pdf/{quote(normalized_doi, safe='/')}"


def _merge_metadata_with_parsed_html(
    base_metadata: Mapping[str, Any] | None,
    html_metadata: Mapping[str, Any],
    *,
    doi: str | None = None,
) -> dict[str, Any]:
    merged = merge_html_metadata(base_metadata, html_metadata)
    doi_value = normalize_doi(str(doi or merged.get("doi") or ""))
    if doi_value and not merged.get("doi"):
        merged["doi"] = doi_value
    html_title = normalize_text(str(html_metadata.get("title") or ""))
    if html_title and (
        not normalize_text(str(merged.get("title") or ""))
        or normalize_doi(str(merged.get("title") or "")) == doi_value
    ):
        merged["title"] = html_title
    return dict(merged)


def extract_authors(html_text: str) -> list[str]:
    return list(parse_html_metadata(html_text, "").get("authors") or [])


def _node_text(node: Tag | None) -> str:
    if not isinstance(node, Tag):
        return ""
    return normalize_text(node.get_text(" ", strip=True))


def _article_root(soup: BeautifulSoup) -> Tag | None:
    for selector in (
        "#itemFullTextId",
        "#html-body",
        "#html_fulltext",
        "article:has(.articleSection)",
        "article[itemprop=articleBody]",
    ):
        if (node := soup.select_one(selector)) is not None:
            return node
    return None


def _new_tag_like(source: Tag, name: str, text: str) -> Tag:
    tag = BeautifulSoup("", choose_parser()).new_tag(name)
    attrs = getattr(source, "attrs", {}) or {}
    for key in ("id", "name"):
        value = attrs.get(key)
        if value:
            tag[key] = value
    tag.string = text
    return tag


def _normalize_section_headings(container: Tag) -> None:
    for divider in container.select(".sectionDivider"):
        title = divider.select_one(":scope > .tl-main-part.title")
        if title is not None:
            title.name = "h2"
            display = _node_text(title)
            if display.casefold() in {
                "summary points",
                "future issues",
                "disclosure statement",
                "acknowledgments",
            }:
                title.string = display.title()
            if not display:
                title.decompose()
        # In the full-text template this articleSection contains only the
        # divider and its navigation. Its heading introduces its parent's prose.
        wrapper = divider.parent
        if isinstance(wrapper, Tag) and "articleSection" in wrapper.get("class", ()):
            if wrapper.find_parent(class_="articleSection") is not None and all(
                child is divider or child.get("class") == ["clearer"]
                for child in wrapper.find_all(recursive=False)
            ):
                wrapper.unwrap()
    for heading in container.select(".tl-lowest-section, .tl-third-level-section"):
        label = heading.find_previous_sibling()
        if label is not None and "label" in label.get("class", ()):
            heading.insert(0, " ")
            heading.insert(0, label.extract())
        heading.name = "h4" if "tl-third-level-section" in heading["class"] else "h3"
        parent = heading.parent
        if parent.name == "div":
            parent.name = "section"
    for heading in container.select(
        "#viewGlossaryPopup .modal-title, #viewFootnotePopup .modal-title"
    ):
        heading.name = "h2"
    for section in container.select(".articleSection"):
        section.name = "section"


def _clean_figure_caption_text(text: str) -> str:
    normalized = normalize_text(text)
    normalized = normalized.replace("\u2002", " ")
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized.strip()


def _figure_caption(figure: Tag) -> str:
    caption = figure.find("figcaption")
    if isinstance(caption, Tag):
        return _clean_figure_caption_text(render_clean_text_from_html(caption))
    caption = figure.find(class_="caption")
    if isinstance(caption, Tag):
        return _clean_figure_caption_text(render_clean_text_from_html(caption))
    return ""


def _normalize_figures(container: Tag, source_url: str) -> None:
    for figure in list(
        container.select(".html-fulltext-responsive-figure, div.figure")
    ):
        if not isinstance(figure, Tag):
            continue
        figure.name = "figure"
        for menu in figure.select(
            ".image > .downloadAsPptContainer, :scope > .downloadAsPptContainer:has(> form.pptForm[name=pptFigForm])"
        ):
            menu.decompose()
        for link in figure.select(".image > a[href]"):
            target = urlsplit(link["href"])
            if target.path.lower().endswith(".ppt") and parse_qs(target.query).get(
                "mimeType"
            ) == ["application/vnd.ms-powerpoint"]:
                link.decompose()
        for paragraph in figure.select(".image > a.media-link > p"):
            marker = paragraph.select_one(":scope > .figure-duplicate-label")
            if marker is not None and any(
                node.strip().casefold() == "click to view"
                for node in paragraph.find_all(string=True, recursive=False)
            ):
                marker.decompose()
                for text in paragraph.find_all(string=True, recursive=False):
                    if text.strip().casefold() == "click to view":
                        text.extract()

        caption_node = figure.find(class_="caption")
        if isinstance(caption_node, Tag):
            caption_node.name = "figcaption"
        caption = _figure_caption(figure)

        # Captions can precede the figure and contain inline equation images.
        image = figure.select_one(".image img") or figure.find("img")
        if not isinstance(image, Tag):
            continue
        media_link = image.find_parent("a", class_="media-link")
        if not isinstance(media_link, Tag):
            media_link = image.find_parent("a", href=True)
        full_size = (
            urljoin(source_url, normalize_text(str(media_link.get("href") or "")))
            if isinstance(media_link, Tag)
            else ""
        )
        preview = urljoin(source_url, normalize_text(str(image.get("src") or "")))
        figure_url = full_size or preview
        if full_size:
            image["data-full-size"] = full_size
        if figure_url:
            image[INLINE_FIGURE_SRC_ATTR] = figure_url
        image[INLINE_FIGURE_ALT_ATTR] = (
            caption or normalize_text(str(image.get("alt") or "Figure")) or "Figure"
        )


def _table_cell_text(cell: Tag) -> str:
    return normalize_table_cell_text(
        render_clean_text_from_html(cell, collapse_prose_line_breaks=True)
    )


def _table_footnotes(table_container: Tag) -> list[str]:
    footnotes: list[str] = []
    for node in table_container.select(".tabFoot p"):
        if not isinstance(node, Tag):
            continue
        text = render_clean_text_from_html(node, collapse_prose_line_breaks=True)
        if text:
            footnotes.append(text)
    return footnotes


def _markdown_table_block(table: Tag, table_container: Tag) -> str:
    markdown = render_table_markdown(
        table,
        label="",
        caption="",
        render_inline_text=_table_cell_text,
    )
    if not markdown:
        return ""
    lines = [markdown]
    footnotes = _table_footnotes(table_container)
    if footnotes:
        lines.append("")
        lines.extend(footnotes)
    return "\n".join(lines)


def _replace_with_markdown_table(table_container: Tag, table: Tag) -> None:
    markdown = _markdown_table_block(table, table_container)
    if not markdown:
        return
    replacement = BeautifulSoup("", choose_parser()).new_tag(
        "div", attrs={"data-paper-fetch-markdown": "1"}
    )
    replacement.string = markdown
    table.replace_with(replacement)
    for note in table_container.select(".tabFoot p"):
        note.decompose()


def _normalize_tables(container: Tag) -> None:
    for caption in list(container.select(".table-caption-container")):
        if not isinstance(caption, Tag):
            continue
        for selector in (":scope > a.toggle-table", ":scope > a.open-table-fullscreen"):
            for node in list(caption.select(selector)):
                if isinstance(node, Tag):
                    node.decompose()
        for label in list(caption.select(".table-label")):
            text = _node_text(label)
            if text:
                replacement = _new_tag_like(label, "p", f"**{text}**")
                replacement["data-paper-fetch-markdown"] = "1"
                label.replace_with(replacement)

    for table_container in list(container.select(".table-container")):
        if not isinstance(table_container, Tag):
            continue
        table = table_container.select_one("table.html-fulltext-inline-table")
        if isinstance(table, Tag):
            _replace_with_markdown_table(table_container, table)

    for table in list(container.select("table.html-fulltext-inline-table")):
        if not isinstance(table, Tag):
            continue
        _replace_with_markdown_table(table, table)


def _same_abstract_preview(preview: Tag, embedded: Tag) -> bool:
    if preview.get("lang") != embedded.get("lang"):
        return False
    copy = deepcopy(preview)
    for wrapper in copy.select("div"):
        wrapper.unwrap()
    label = copy.find("h2", recursive=False)
    embedded_label = embedded.select_one(".sectionDivider > .title")
    if (
        label
        and embedded_label
        and _node_text(label).casefold() == _node_text(embedded_label).casefold()
    ):
        label.decompose()
    content = [
        child for child in copy.contents if isinstance(child, Tag) or child.strip()
    ]
    return bool(content) and content == embedded.select(":scope > p")


def _article_dom(soup: BeautifulSoup, source_url: str) -> Tag:
    from ..extraction.html.object_links import prepare_retained_object_links

    article = soup.new_tag("article")
    root = _article_root(soup)
    previews = soup.select("#abstract_content .articleabstract")
    embedded = root.select(".article-abstract") if root is not None else []
    for abstract in [*embedded, *previews]:
        owner = abstract if abstract.get("lang") else abstract.find_parent(lang=True)
        if owner:
            abstract["lang"] = owner["lang"]
    meta = next(
        (
            m
            for m in soup.select("meta[content]")
            if str(m.get("name") or m.get("property") or "").casefold()
            in EXPLICIT_ABSTRACT_META_KEYS
        ),
        None,
    )
    supplement = soup.select_one("#supplementary_data_contents")
    first_source = (
        root
        or next(iter(previews), None)
        or supplement
        or soup.select_one("#referenceContainer:has(li.refbody)")
        or meta
    )
    if first_source is None:
        raise HtmlExtractionFailure(
            "article_container_not_found", "Annual Reviews article was absent."
        )
    article["data-paper-fetch-source"] = source_selector(first_source)
    if meta is not None:
        article["data-paper-fetch-abstract-source"] = source_selector(meta)
    prepare_retained_object_links(soup, source_url)
    roots = []
    for preview in previews:
        if not any(_same_abstract_preview(preview, node) for node in embedded):
            preview["data-paper-fetch-section-kind"] = "abstract"
            roots.append(preview)
    if root is not None:
        roots.append(root)
    if supplement is not None and root not in supplement.parents:
        supplement["data-paper-fetch-section-kind"] = "supplementary"
        roots.append(supplement)
    for zone in roots:
        for node in [
            zone,
            *zone.select(
                ".articleSection, .sectionDivider > .title, .tl-lowest-section, .tl-third-level-section, .figure, figure, .disp-formula, img.inline-formula, .affiliations, .article-abstract > .keywords"
            ),
        ]:
            node["data-paper-fetch-source"] = source_selector(node)
        mark_source_selectors(zone)
        article.append(zone.extract())
    for node in article.select(_UI):
        node.decompose()
    for authors in article.select(".article-title-and-authors > .authors"):
        if any(label.get_text(strip=True) for label in authors.select(".au-label")):
            authors.name = "p"
        else:
            authors.decompose()
    for node in article.select(
        ".article-title-and-authors > h1, .article-header-metadata"
    ):
        node.decompose()
    for zone in article.select(
        ".article-title-and-authors, #article-level-0-back, #viewGlossaryPopup, #viewFootnotePopup, .article-abstract"
    ):
        zone["data-paper-fetch-section-kind"] = (
            "abstract" if "article-abstract" in zone.get("class", ()) else "back_matter"
        )
    for zone in article.select(".article-title-and-authors"):
        zone["data-paper-fetch-section-kind"] = "front_matter"
    for marker in article.select(".author-footnote > .au-label"):
        paragraph = marker.find_next_sibling("p")
        label = (
            paragraph.select_one(":scope > .fn-label > .au-label")
            if paragraph
            else None
        )
        if label is not None and label.get_text(strip=True) == marker.get_text(
            strip=True
        ):
            marker.decompose()
    # One captured template places this unnumbered pair at the end of the
    # numbered review, immediately before the dedicated bibliography region.
    for front in article.select("#article-level-0-front-and-body"):
        back = front.find_next_sibling()
        if (
            not back
            or back.get("id") != "article-level-0-back"
            or not back.select_one("ol.articlereference-vancouver")
        ):
            continue
        tail = front.select(":scope > .articleSection")[-2:]
        headings = [
            _node_text(
                n.select_one(":scope > .articleSection .sectionDivider > .title")
            ).casefold()
            for n in tail
        ]
        if headings == ["disclosure statement", "acknowledgments"]:
            for zone in tail:
                zone["data-paper-fetch-section-kind"] = "back_matter"
    for affiliates in article.select(".article-title-and-authors .affiliations"):
        if not affiliates.find("li"):
            affiliates.name = "div"
    for keywords in article.select(".article-abstract > .keywords"):
        label = keywords.find_previous_sibling()
        group = soup.new_tag(
            "section",
            attrs={
                "data-paper-fetch-section-kind": "front_matter",
                "data-paper-fetch-source": source_selector(keywords),
            },
        )
        keywords.wrap(group)
        if (
            label is not None
            and "tl-lowest-section" in label.get("class", ())
            and _node_text(label).casefold() == "keywords"
        ):
            group.insert(0, label.extract())
    for styled in article.select(".jp-sub, .jp-sup, .jp-italic, .jp-bold"):
        styles = styled["class"]
        styled.name = next(
            tag
            for token, tag in (
                ("jp-sub", "sub"),
                ("jp-sup", "sup"),
                ("jp-italic", "em"),
                ("jp-bold", "strong"),
            )
            if token in styles
        )
    for image in article.select(".disp-formula img[src], img.inline-formula[src]"):
        image["src"] = urljoin(source_url, str(image["src"]))
        if "inline-formula" in image.get("class", ()):
            image["class"] = [*image["class"], "inline-equation"]
            image["alt"] = "Formula"
    for formula in article.select(".disp-formula"):
        label = formula.find(class_="label", recursive=False)
        if isinstance(label, Tag):
            formula.insert_before(_new_tag_like(label, "p", _node_text(label)))
            label.decompose()
        formula["data-paper-fetch-nonprose"] = "1"
    _normalize_section_headings(article)
    for heading in article.select(".article-abstract h2"):
        if _node_text(heading).casefold() == "abstract":
            heading.string = "Abstract"
    for link in article.select("#supplementary_data_contents p a[href]"):
        target = urlsplit(link["href"])
        if (
            target.path.startswith("/deliver/fulltext/")
            and _node_text(link).casefold() == "download video file"
        ):
            link.string = target.path.rsplit("/", 1)[-1]
    for player in article.select("#supplementary_data_contents iframe[src]"):
        target = urlsplit(player["src"])
        if target.hostname in {
            "www.youtube-nocookie.com",
            "www.youtube.com",
        } and target.path.startswith("/embed/"):
            link = soup.new_tag("a", href=player["src"])
            link.string = "Supplemental video"
            player.replace_with(link)
    _normalize_figures(article, source_url)
    _normalize_tables(article)
    return article


def _extract_page_title_from_soup(
    soup: BeautifulSoup,
    *,
    metadata: Mapping[str, Any] | None = None,
) -> str:
    metadata = metadata or {}
    title = normalize_text(str(metadata.get("title") or ""))
    if title:
        return title
    return short_text(soup.find("h1")) or ""


def _take_references(root: Tag, source_url: str) -> list[dict[str, Any]]:
    references: list[dict[str, Any]] = []
    for node in root.select("ol > li.refbody, ul > li.refbody"):
        if not isinstance(node, Tag):
            continue
        parent = node.parent
        parent["data-paper-fetch-bibliography"] = "1"
        ref = node.extract()
        for tool in ref.select(_REFERENCE_TOOLS):
            if tool.name != "a" or (
                _node_text(tool).casefold() == "[crossref]"
                and extract_doi(str(tool.get("href") or ""))
            ):
                tool.decompose()
        for link in ref.select("a[href]"):
            link["href"] = urljoin(source_url, link["href"])
        for item in list(ref.select(".citation-label")):
            if isinstance(item, Tag):
                item.decompose()
        for tag, selector in (
            ("sub", ".jp-sub"),
            ("sup", ".jp-sup"),
            ("em", ".reference-italic, .jp-italic"),
            ("strong", ".jp-bold"),
        ):
            for styled in ref.select(selector):
                styled.name = tag
        for field in ref.select("[class^=reference-]"):
            previous = field.previous_sibling
            if (
                previous
                and str(previous.get_text() if isinstance(previous, Tag) else previous)[
                    -1:
                ].isalnum()
                and field.get_text()[:1].isalnum()
            ):
                field.insert_before(" ")
        raw = normalize_text(
            render_html_inline_node(
                ref,
                raw_markdown_from_node=lambda n: (
                    render_clean_text_from_html(n)
                    if n.name == "a" and n.get("href")
                    else None
                ),
            )
        )
        raw = _PUNCT_SPACE_RE.sub(r"\1", raw)
        if not raw:
            continue
        doi: str | None = normalize_doi(str(ref.get("data-doi") or ""))
        if not doi:
            doi = next(
                (
                    value
                    for link in ref.select("a[href]")
                    if urlsplit(link["href"]).hostname in {"doi.org", "dx.doi.org"}
                    and (value := extract_doi(link["href"]))
                ),
                None,
            ) or extract_doi(_node_text(ref))
        title = _node_text(ref.select_one(".reference-article-title")) or None
        year = _node_text(ref.select_one(".reference-year")) or None
        references.append(
            {
                "raw": f"{len(references) + 1}. {raw}",
                "title": title,
                "year": year,
                "doi": doi,
            }
        )
    for listing in root.select("[data-paper-fetch-bibliography]"):
        listing.name = "div"
    return references


def _extract_keywords_from_soup(
    soup: BeautifulSoup,
    *,
    metadata: Mapping[str, Any] | None = None,
) -> list[str]:
    keywords: list[str] = []
    for node in soup.select(".keywords li"):
        if not isinstance(node, Tag):
            continue
        value = normalize_text(node.get_text(" ", strip=True)).strip(" ,;")
        if value and value not in keywords:
            keywords.append(value)
    for value in (metadata or {}).get("keywords") or []:
        keyword = normalize_text(str(value))
        if keyword and keyword not in keywords:
            keywords.append(keyword)
    return keywords


def extract_asset_html_scopes(html_text: str, source_url: str) -> tuple[str, str]:
    soup = BeautifulSoup(html_text, choose_parser())
    supplementary = str(soup.select_one("#supplementary_data") or "")
    article = _article_dom(soup, source_url)
    for node in article.select("#supplementary_data_contents, li.refbody"):
        node.decompose()
    return str(article), supplementary


def extract_scoped_html_assets(
    html_text: str,
    source_url: str,
    *,
    asset_profile: AssetProfile,
) -> list[dict[str, str]]:
    body_html, supplementary_html = extract_asset_html_scopes(html_text, source_url)
    return _extract_assets_from_scopes(
        body_html,
        supplementary_html,
        html_text,
        source_url,
        asset_profile=asset_profile,
    )


def _extract_assets_from_scopes(
    body_html: str,
    supplementary_html: str,
    html_text: str,
    source_url: str,
    *,
    asset_profile: AssetProfile,
) -> list[dict[str, str]]:
    body_html = promote_silverchair_srcset_originals(body_html)
    soup = BeautifulSoup(body_html, choose_parser())
    assets = []
    for figure in soup.select("figure"):
        for index, asset in enumerate(
            _figure_assets_from_soup_node(figure, soup, source_url), 1
        ):
            asset["anchor_key"] = f"{source_selector(figure)}:image-{index}"
            asset["render_state"] = "inline"
            assets.append(asset)
    # The generic formula extractor supplies rendition fields. Match those
    # fields to each original image independently, even when two URLs coincide.
    formula_assets = extract_formula_assets(
        body_html, source_url, noise_profile="annualreviews"
    )
    renditions = {asset["url"]: asset for asset in formula_assets if asset.get("url")}
    for image in soup.select(
        ".disp-formula img[src], img.inline-formula[src], img.inline-equation[src]"
    ):
        url = urljoin(source_url, str(image["src"]))
        details = renditions.get(
            url,
            {"kind": "formula", "heading": "Formula", "section": "body", "url": url},
        )
        assets.append(
            dict(details, anchor_key=source_selector(image), render_state="inline")
        )
    if asset_profile == "all" and supplementary_html:
        assets.extend(_supplementary_assets(supplementary_html, source_url, html_text))
    return assets


def extract_supplementary_index(html_text: str, source_url: str):
    soup = BeautifulSoup(html_text, choose_parser())
    return _supplementary_assets(
        str(soup.select_one("#supplementary_data") or ""), source_url, html_text
    )


def _supplementary_assets(supplementary_html: str, source_url: str, html_text: str):
    soup = BeautifulSoup(supplementary_html, choose_parser())
    assets = []
    doi = normalize_doi(parse_html_metadata(html_text, source_url).get("doi"))
    if not doi:
        doi = normalize_doi(extract_doi(source_url))
    for anchor in soup.select("#supplementary_data_contents a[href]"):
        url = urljoin(source_url, str(anchor.get("href") or ""))
        parsed = urlsplit(url)
        if (
            parsed.scheme not in {"http", "https"}
            or parsed.hostname not in {"annualreviews.org", "www.annualreviews.org"}
            or not parsed.path.startswith("/deliver/fulltext/")
            or not parsed.path.lower().endswith((".pdf", ".mpg"))
        ):
            continue
        item_ids = parse_qs(parsed.query).get("itemId", [])
        if len(item_ids) != 1:
            continue
        parent = re.fullmatch(r"/content/suppdata/(10\.1146/.+)/[0-9]+", item_ids[0])
        if not parent or not doi or normalize_doi(parent[1]) != doi:
            continue
        paragraph = anchor.find_parent("p")
        label = paragraph.find(["b", "strong"]) if paragraph is not None else None
        assets.append(
            {
                "kind": "supplementary",
                "heading": normalize_text((label or anchor).get_text(" ", strip=True)),
                "caption": normalize_text(paragraph.get_text(" ", strip=True))
                if paragraph is not None
                else "",
                "section": "supplementary",
                "url": url,
                "source_href": str(anchor.get("href") or ""),
                "source_page_url": source_url,
                "anchor_key": source_selector(anchor),
            }
        )
    return assets


def extract_markdown(
    html_text: str,
    source_url: str,
    *,
    metadata: Mapping[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    soup = BeautifulSoup(html_text, choose_parser())
    html_metadata = parse_html_metadata(html_text, source_url)
    merged_metadata = _merge_metadata_with_parsed_html(
        metadata,
        html_metadata,
        doi=str((metadata or {}).get("doi") or html_metadata.get("doi") or "") or None,
    )
    title = _extract_page_title_from_soup(soup, metadata=merged_metadata)
    supplementary = str(soup.select_one("#supplementary_data") or "")
    keywords = _extract_keywords_from_soup(soup, metadata=html_metadata)
    article = _article_dom(soup, source_url)
    references = _take_references(article, source_url)
    if (
        not references
        and (ref_tab := soup.select_one("#referenceContainer")) is not None
    ):
        references = _take_references(ref_tab, source_url)
    # Only the published bibliography entries have a separate rendering path.
    for wrapper in article.select("span.references"):
        wrapper.name = "div"
    for zone in article.select("#article-level-0-back .articleSection"):
        if zone.select_one("[data-paper-fetch-bibliography]"):
            for heading in zone.select(":scope > .sectionDivider > h2"):
                heading.decompose()
    evidence: list[Section] = []
    sections = render_source_sections(article, source_url=source_url, evidence=evidence)
    if not any(
        section.kind == "abstract" for section in sections
    ) and html_metadata.get("abstract"):
        sections.insert(
            0,
            Section(
                "Abstract",
                2,
                "abstract",
                str(html_metadata["abstract"]),
                str(article["data-paper-fetch-abstract-source"]),
            ),
        )
    markdown, payload = source_section_payload(sections, title=title)
    if references:
        markdown += "\n\n## References\n\n" + "\n\n".join(
            ref["raw"] for ref in references
        )
    for zone in article.select("#supplementary_data_contents"):
        zone.decompose()
    extracted_assets = _extract_assets_from_scopes(
        str(article), supplementary, html_text, source_url, asset_profile="all"
    )
    length = len(_node_text(article))
    diagnostics = HtmlQualityAssessor("annualreviews").assess(
        markdown,
        {
            "doi": merged_metadata.get("doi"),
            "title": title,
            "abstract": payload["abstract_text"],
        },
        html_text=html_text,
        structure_dom=article,
        title=title,
        final_url=source_url,
        container_tag="article",
        container_text_length=length,
        confirmed_body_sections=evidence,
    )
    payload.update(
        container_tag="article",
        container_selector=source_selector(article),
        container_scope="article",
        container_synthetic=False,
        container_text_length=length,
        availability_diagnostics=diagnostics.to_dict(),
        extracted_authors=html_metadata.get("authors") or [],
        keywords=keywords,
        references=references,
        extracted_assets=extracted_assets,
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload
