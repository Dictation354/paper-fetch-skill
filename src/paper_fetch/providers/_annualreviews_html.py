"""Annual Reviews provider-owned HTML extraction helpers."""

from __future__ import annotations

import re
from collections.abc import Mapping
from copy import deepcopy
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from ..extraction.attachment_ledger import AttachmentEntry
from ..extraction.html._metadata import (
    EXPLICIT_ABSTRACT_META_KEYS,
    merge_html_metadata,
    meta_key,
    parse_html_metadata,
)
from ..extraction.html.asset_fields import best_url_from_srcset
from ..extraction.html.shared import short_text
from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.markdown_render.figures import INLINE_FIGURE_SRC_ATTR
from ..extraction.markdown_render.sections import (
    BodyEvidence,
    mark_source_selectors,
    render_source_sections,
    source_section_payload,
    source_selector,
)
from ..extraction.rich_text import read_inline, source_ref
from ..extraction.source_ledger import (
    current_sources,
    editable_html,
    html_document,
)
from ..extraction.source_objects import declare_box, prepare_table
from ..models.attribution import AffiliationRecord, AuthorRecord, ContributionRecord
from ..models.schema import Section
from ..models.segments import Paragraph, Text, inline_text
from ..publisher_identity import extract_doi, normalize_doi
from ..quality.html_availability import (
    assess_html_fulltext_availability,
    require_source_html_fulltext,
)
from ..redaction import redact_prose
from ..utils import normalize_text
from ._attribution import append_statement, byline_payload
from ._silverchair_references import citation_entry, citation_identifier

# Article controls are identified in their source components.
_UI = (
    ".sectionDivider > .menuButton, .articleSection > .dropDownMenu, "
    "form#pptDwnld.pptForm, .showPPT[data-showppt], "
    "#html_fulltext > .itemFullTextLoading, "
    ".table-caption-container > a.toggle-table, .table-caption-container > a.open-table-fullscreen, "
    "#viewGlossaryPopup .modal-header > button[data-dismiss=modal], "
    "#viewFootnotePopup .modal-header > button[data-dismiss=modal], "
    "#viewGlossaryPopup .modal-footer > button[data-dismiss=modal], "
    "#viewFootnotePopup .modal-footer > button[data-dismiss=modal]"
)
_REFERENCE_TOOLS = (
    ":scope > .js-references, :scope > a.externallink, :scope > a.js-externallink"
)


def attachment_role(link: Tag, source_url: str) -> tuple[str, str] | None:
    if not link.find_parent(id="supplementary_data_contents"):
        return None
    url = urlsplit(urljoin(source_url, str(link.get("href") or "").strip()))
    if url.hostname not in {
        "annualreviews.org",
        "www.annualreviews.org",
    } or not unquote(url.path).startswith("/deliver/fulltext/"):
        return None
    values = parse_qs(url.query, keep_blank_values=True).get("itemId", ())
    if len(values) != 1:
        return None
    parent = re.fullmatch(r"/content/suppdata/(10\.1146/.+)/[0-9]+", values[0])
    if parent and normalize_doi(parent[1]) == normalize_doi(extract_doi(source_url)):
        return "attachment", "annualreviews.supplementary"
    return None


def material_fields(entry: AttachmentEntry, asset: dict[str, Any]) -> None:
    """The download and its description share a paragraph in the loaded tab."""
    anchor = entry.control
    assert isinstance(anchor, Tag)
    if paragraph := anchor.find_parent("p"):
        label = paragraph.find(["b", "strong"]) or anchor
        asset["heading"] = normalize_text(label.get_text(" ", strip=True))
        asset["caption"] = normalize_text(paragraph.get_text(" ", strip=True))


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


def _article_root(soup: BeautifulSoup) -> Tag | None:
    # Before the asynchronous response arrives the slot contains only the
    # retrieval URL. A populated slot can retain the same classes.
    slot = soup.select_one(
        "#html_fulltext > #itemFullTextId.retrieveFullTextHtml.hidden-js-div"
    )
    if slot and not slot.find() and short_text(slot).startswith("/deliver/fulltext/"):
        slot.decompose()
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


def _normalize_section_headings(container: Tag) -> None:
    for divider in container.select(".sectionDivider"):
        title = divider.select_one(":scope > .tl-main-part.title")
        if title and not title.select_one(":scope > :is(h2,h3).section-title"):
            title.name = "h2"
            if not title.contents:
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
            if not label.get_text()[-1:].isspace():
                heading.insert(0, " ")
            heading.insert(0, label.extract())
        if heading.name in {"span", "p"}:
            heading.name = (
                "h4" if "tl-third-level-section" in heading["class"] else "h3"
            )
        parent = heading.parent
        if parent.name == "div":
            parent.name = "section"
    for heading in container.select(
        "#viewGlossaryPopup .modal-title, #viewFootnotePopup .modal-title"
    ):
        heading.name = "h2"
    for section in container.select(".articleSection"):
        section.name = "section"


def _remove_reference_labels(article: Tag, source_url: str) -> None:
    # The menu repeats the bibliography label at the same fragment. A heading
    # with other text or an unconnected heading is part of the article.
    for listing in article.select(
        "#article-level-0-back > .articleSection > .references"
    ):
        if not listing.select_one(":scope > ol#articlereference > li.refbody"):
            continue
        menu = listing.find_previous_sibling()
        if not menu or not menu.css.match(".articleSection"):
            continue
        divider = menu.select_one(":scope > .sectionDivider")
        link = menu.select_one(":scope > .dropDownMenu a.menuLink.ref-section-link")
        if not divider or not link or divider.select_one("p, figure, table"):
            continue
        title = divider.select_one(":scope > .tl-main-part.title")
        button = divider.select_one(":scope > .menuButton")
        if not title or not button:
            continue
        label = title.select_one(
            ":scope > a[id], :scope > :is(h2,h3).section-title > a[id]"
        )
        if (
            label
            and link.get("href") == urljoin(source_url, "#" + label["id"])
            and short_text(label) == short_text(link) == short_text(title)
            and short_text(divider) == short_text(label) + " " + short_text(button)
        ):
            label.decompose()


def _normalize_figures(container: Tag, source_url: str) -> None:
    for figure in list(
        container.select(".html-fulltext-responsive-figure, div.figure, figure")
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

        # Captions can precede the figure and contain inline equation images.
        image = figure.select_one(
            ".image img:not(figcaption img)"
        ) or figure.select_one("img:not(figcaption img)")
        if not isinstance(image, Tag):
            continue
        media_link = image.find_parent("a", class_="media-link")
        if not isinstance(media_link, Tag):
            media_link = image.find_parent("a", href=True)
        full_size = (
            urljoin(source_url, normalize_text(str(media_link.get("href") or "")))
            if isinstance(media_link, Tag)
            else best_url_from_srcset(str(image.get("srcset") or ""))
        )
        preview = urljoin(source_url, normalize_text(str(image.get("src") or "")))
        figure_url = full_size or preview
        if full_size:
            image["data-paper-fetch-full-size-url"] = urljoin(source_url, full_size)
            image["data-paper-fetch-preview-url"] = preview
        if figure_url:
            image[INLINE_FIGURE_SRC_ATTR] = figure_url


def _prepare_tables(article: Tag, source_url: str) -> None:
    for table in article.select("table.html-fulltext-inline-table"):
        container = table.find_parent(class_="table-container") or table
        previous = container.find_previous_sibling()
        heading = (
            previous
            if previous and previous.css.match(".table-caption-container")
            else None
        )
        following = container.find_next_sibling()
        notes = container.select(".tabFoot")
        if (
            following
            and following.css.match(".table-container:has(.tabFoot)")
            and not following.find("table")
        ):
            notes.extend(following.select(".tabFoot"))
        prepare_table(
            container,
            source_url,
            label=heading.select_one(".table-label") if heading else None,
            captions=heading.select(":scope > p") if heading else [],
            notes=notes,
        )


def _same_abstract_preview(preview: Tag, embedded: Tag) -> bool:
    if preview.get("lang") != embedded.get("lang"):
        return False
    copy = deepcopy(preview)
    original = deepcopy(embedded)
    for block in (copy, original):
        for item in block.select("[data-paper-fetch-path]"):
            del item["data-paper-fetch-path"]
    for wrapper in copy.select("div"):
        wrapper.unwrap()
    label = copy.find("h2", recursive=False)
    embedded_label = original.select_one(".sectionDivider > .title")
    if label and embedded_label:
        if short_text(label).casefold() == short_text(embedded_label).casefold():
            label.decompose()
        elif (
            (subtitle := copy.select_one(":scope > h2 + span.tl-main-part"))
            and (title := embedded_label.select_one(":scope > a:not([href])"))
            and short_text(label)
            == short_text(subtitle.select_one(":scope > .jp-bold"))
            and short_text(subtitle) == short_text(title)
            and subtitle.find_all(recursive=False) == title.find_all(recursive=False)
        ):
            # Older previews repeat the printed title under the tab's H2.
            subtitle.decompose()
            label.decompose()
    content = [
        child for child in copy.contents if isinstance(child, Tag) or child.strip()
    ]
    return bool(content) and content == original.select(":scope > p")


def _article_dom(
    soup: BeautifulSoup, source_url: str, names: list[str], meta: Tag | None
) -> tuple[Tag, list[dict[str, str]]]:
    from ..extraction.html.object_links import prepare_retained_object_links

    article = soup.new_tag("article")
    root = _article_root(soup)
    previews = soup.select("#abstract_content .articleabstract")
    embedded = root.select(".article-abstract") if root is not None else []
    for abstract in [*embedded, *previews]:
        owner = abstract if abstract.get("lang") else abstract.find_parent(lang=True)
        if owner:
            abstract["lang"] = owner["lang"]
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
    prepare_retained_object_links(soup, source_url)
    roots = []
    for preview in previews:
        if not any(_same_abstract_preview(preview, node) for node in embedded):
            preview["data-paper-fetch-section-kind"] = "abstract"
            roots.append(preview)
    # The abstract tab can link to a journal notice or a separate media record.
    relations = []
    for item in soup.select(
        "#abstract_content > .metaDataBlock > .metaDataBlock__Item"
    ):
        link = item.select_one(":scope > .consanguinityBlurbContainer + a[href]")
        if not link:
            continue
        target = urlsplit(link["href"])
        if target.path.startswith("/content/multimedia/"):
            item["data-paper-fetch-section-kind"] = "supplementary"
        elif (
            target.hostname == urlsplit(source_url).hostname
            and target.path.startswith("/content/journals/")
            and (title := item.select_one(":scope > h3.metaDataBlock__title"))
            and (doi := extract_doi(target.path))
        ):
            item["data-paper-fetch-section-kind"] = "front_matter"
            relations.append(
                {
                    "kind": short_text(title).casefold(),
                    "doi": doi,
                    "source": source_selector(link),
                }
            )
        else:
            continue
        roots.append(item)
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
    # Extracting one sibling would renumber the others' original CSS paths.
    for zone in roots:
        article.append(zone.extract())
    _remove_reference_labels(article, source_url)
    for node in article.select(_UI):
        node.decompose()
    for authors in article.select(".article-title-and-authors > .authors"):
        visible = [name.strip() for name in authors.get_text().split(";")]
        if not any(visible) or visible == names:
            authors.decompose()
        else:
            authors.name = "p"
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
    # Older reviews place the final acknowledgments, sometimes preceded by a
    # disclosure, in the main column immediately before the bibliography.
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
            short_text(
                n.select_one(":scope > .articleSection .sectionDivider > .title")
            ).casefold()
            for n in tail
        ]
        if headings and headings[-1] == "acknowledgments":
            tail[-1]["data-paper-fetch-section-kind"] = "back_matter"
            if headings[0] == "disclosure statement":
                tail[0]["data-paper-fetch-section-kind"] = "back_matter"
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
                "data-paper-fetch-independent": "",
            },
        )
        keywords.wrap(group)
        if (
            label is not None
            and "tl-lowest-section" in label.get("class", ())
            and short_text(label).casefold() in {"keywords", "key words"}
        ):
            group.insert(0, label.extract())
    for popup in article.select(".sup.xref-fn > a.js-viewFootnotePopup:has(> sup)"):
        popup.parent["class"].remove("sup")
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
    # The CC BY notice repeats its licence as a badge in an equation wrapper.
    for badge in article.select(
        ".article-title-and-authors > .author-footnote > p + p > "
        ".capture-id:only-child > img.inline-formula:only-child[src]"
    ):
        paragraph = badge.parent.parent
        address = urlsplit(urljoin(source_url, str(badge["src"])))
        if (
            address.hostname == urlsplit(source_url).hostname
            and address.path.rsplit("/", 1)[-1] == "combined_OA_CC_logo_XML.png"
            and not paragraph.get_text(strip=True)
            and paragraph.find_previous_sibling("p").select_one(
                'a[href="http://creativecommons.org/licenses/by/4.0/"], '
                'a[href="https://creativecommons.org/licenses/by/4.0/"]'
            )
        ):
            badge.decompose()
    for image in article.select(".disp-formula img[src], img.inline-formula[src]"):
        image["src"] = urljoin(source_url, str(image["src"]))
        if "inline-formula" in image.get("class", ()):
            image["class"] = [*image["class"], "inline-equation"]
    for formula in article.select(".disp-formula"):
        formula["data-paper-fetch-nonprose"] = "1"
    _normalize_section_headings(article)
    for label in article.select(
        ".article-abstract h2.tl-main-part.title > a:not([href])"
    ):
        if not label.find() and short_text(label).casefold() == "abstract":
            label.string = "Abstract"
    for player in article.select("#supplementary_data_contents iframe[src]"):
        target = urlsplit(player["src"])
        if target.hostname in {
            "www.youtube-nocookie.com",
            "www.youtube.com",
        } and target.path.startswith("/embed/"):
            player.name = "a"
            player["href"] = player["src"]
            player.string = player.get("title") or "Supplemental video"
    _normalize_figures(article, source_url)
    return article, relations


def _extract_page_title_from_soup(
    soup: BeautifulSoup,
    *,
    metadata: Mapping[str, Any] | None = None,
) -> str:
    metadata = metadata or {}
    title = normalize_text(str(metadata.get("title") or ""))
    if title:
        return title
    heading = soup.find("h1")
    return inline_text(read_inline(heading)) if heading else ""


def _take_references(root: Tag, source_url: str) -> list[dict[str, Any]]:
    references: list[dict[str, Any]] = []
    for node in root.select("ol > li.refbody, ul > li.refbody"):
        if not isinstance(node, Tag):
            continue
        parent = node.parent
        parent["data-paper-fetch-bibliography"] = "1"
        ref = node.extract()
        raw_id = citation_identifier(ref)
        for tool in ref.select(_REFERENCE_TOOLS):
            if tool.name != "a" or (
                short_text(tool).casefold() == "[crossref]"
                and extract_doi(str(tool.get("href") or ""))
            ):
                tool.decompose()
        for link in ref.select("a[href]"):
            link["href"] = urljoin(source_url, link["href"])
        label = short_text(ref.select_one(".citation-label")) or str(
            len(references) + 1
        )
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
        if entry := citation_entry(ref, source_url, raw_id=raw_id, label=label):
            entry["title"] = short_text(
                ref.select_one(".reference-article-title")
            ) or entry.get("title")
            entry["year"] = short_text(ref.select_one(".reference-year")) or entry.get(
                "year"
            )
            references.append(entry)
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


def extract_markdown(
    html_text: str,
    source_url: str,
    *,
    metadata: Mapping[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    with html_document(
        "annualreviews",
        html_text,
        source_url,
        article_id=str((metadata or {}).get("doi") or ""),
        route="browser_html",
    ):
        return _extract(html_text, source_url, metadata=metadata)


def _author_fields(soup: BeautifulSoup, source_url: str) -> dict:
    # The panel keeps explicit name and unit labels even when the header has
    # only punctuation. Contribution stars occur in either source.
    names = soup.select(".item-meta-data__author > .authors > a.nonDisambigAuthorLink")
    if not names:
        return {}
    affiliations = []
    for node in soup.select(
        ".item-meta-data__author-affiliations .affiliation-details > .affiliations"
    ):
        marker = node.find("sup", recursive=False)
        key = source_selector(node)
        affiliations.append(
            AffiliationRecord(
                key,
                marker.get_text(strip=True) if marker else None,
                node.get_text(" ", strip=True),
                key,
            )
        )
    authors = []
    starred = set()
    for index, name in enumerate(names):
        marker = name.find_next_sibling()
        units = []
        if marker and marker.name == "sup":
            for value in marker.get_text(strip=True).split(","):
                label = value.strip()
                if label == "*":
                    starred.add(index)
                    continue
                matches = [a for a in affiliations if a.source_label == label]
                if (
                    label == "1"
                    and len(affiliations) == 1
                    and not affiliations[0].source_label
                ):
                    matches = affiliations
                if len(matches) == 1:
                    units.append(matches[0].affiliation_id)
        authors.append(
            AuthorRecord(
                f"author-{index + 1}",
                name.get_text(" ", strip=True),
                index,
                affiliation_ids=units,
                source_selector=source_selector(name),
            )
        )
    contributions: list[ContributionRecord] = []
    header = soup.select_one(".article-title-and-authors")
    if header:
        labels = header.select(".flat.authors > .au-label")
        starred.update(
            author.source_order
            for author, tag in zip(authors, labels, strict=False)
            if str(tag.previous_sibling).split(";")[-1].strip() == author.display_name
            and str(tag.next_sibling).strip().split(";")[0] == "*"
        )
        # The article licence can occupy a separate footnote before the statement.
        for note in header.select(".author-footnote > p"):
            mark = note.select_one(".fn-label > .au-label, .fn-label + sup")
            if (
                mark
                and mark.get_text(strip=True) == "*"
                and re.search(
                    r"\* These authors contributed equally to this (?:work|article)\.?$",
                    note.get_text(" ", strip=True),
                )
            ):
                selected = [a for a in authors if a.source_order in starred]
                append_statement(
                    "equal_contribution",
                    note,
                    source_url=source_url,
                    owners=selected,
                    contributions=contributions,
                    funding=[],
                )
                for author in selected:
                    author.equal_contribution = True
    for zone in soup.select("#article-level-0-back > .articleSection"):
        heading = zone.select_one(":scope > .articleSection > .sectionDivider > .title")
        if short_text(heading).casefold() == "author contributions":
            for statement in zone.find_all("p", recursive=False):
                append_statement(
                    "contribution",
                    statement,
                    source_url=source_url,
                    contributions=contributions,
                    funding=[],
                )
    return byline_payload(authors, affiliations, contributions=contributions) | {
        "authors": [a.display_name for a in authors]
    }


def _extract(
    html_text: str,
    source_url: str,
    *,
    metadata: Mapping[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    soup = editable_html(html_text)
    html_metadata = parse_html_metadata(html_text, source_url)
    merged_metadata = _merge_metadata_with_parsed_html(
        metadata,
        html_metadata,
        doi=str((metadata or {}).get("doi") or html_metadata.get("doi") or "") or None,
    )
    title = _extract_page_title_from_soup(soup, metadata=merged_metadata)
    keywords = _extract_keywords_from_soup(soup, metadata=html_metadata)
    byline = _author_fields(soup, source_url)
    key = next(
        (k for k in EXPLICIT_ABSTRACT_META_KEYS if k in html_metadata["raw_meta"]), None
    )
    meta = next(
        (
            m
            for m in soup.find_all("meta", content=True)
            if meta_key(m.attrs) == key and m["content"].strip()
        ),
        None,
    )
    article, relations = _article_dom(soup, source_url, byline.get("authors", []), meta)
    if relations:
        byline["relations"] = [*(merged_metadata.get("relations") or ()), *relations]
    references = _take_references(article, source_url)
    if (
        not references
        and (ref_tab := soup.select_one("#referenceContainer")) is not None
    ):
        references = _take_references(ref_tab, source_url)
    # Only the published bibliography entries have a separate rendering path.
    for wrapper in article.select("span.references"):
        wrapper.name = "div"
    for box in article.select(".articleSection table.body"):
        if not (
            heading := box.select_one(".tl-lowest-section,.tl-third-level-section")
        ):
            continue
        declare_box(box, heading, source_selector(box), short_text(heading))
        for layout in box.select("tbody,tr,td"):
            if layout.find_parent("table") is box:
                layout.name = "div"
        box.name = "section"
    _prepare_tables(article, source_url)
    evidence: list[BodyEvidence] = []
    sections = render_source_sections(article, source_url=source_url, evidence=evidence)
    if meta is not None and not any(section.kind == "abstract" for section in sections):
        source = source_ref(meta, "abstract")
        field = Text(source, redact_prose(html_metadata["abstract"] or ""))
        sections.insert(
            0,
            Section(
                "Abstract",
                2,
                "abstract",
                source_selector=source_selector(meta),
                segments=(Paragraph(source, (field,)),),
            ),
        )
    markdown, payload = source_section_payload(sections, title=title)
    length = len(short_text(article))
    diagnostics = assess_html_fulltext_availability(
        markdown,
        {
            "doi": merged_metadata.get("doi"),
            "title": title,
            "abstract": payload["abstract_text"],
        },
        provider="annualreviews",
        html_text=html_text,
        structure_dom=article,
        title=title,
        final_url=source_url,
        container_tag="article",
        container_text_length=length,
        confirmed_body_sections=evidence,
    )
    sources = current_sources.get()
    assert sources and sources.registry
    payload.update(
        container_tag="article",
        container_selector=source_selector(article),
        container_scope="article",
        container_synthetic=False,
        container_text_length=length,
        availability_diagnostics=diagnostics.to_dict(),
        metadata=html_metadata,
        extracted_authors=html_metadata.get("authors") or [],
        attribution=byline,
        keywords=keywords,
        references=references,
        extracted_assets=sources.ordered_asset_rows(),
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload
