"""PNAS provider-owned browser-workflow rules."""

from __future__ import annotations

import re
from dataclasses import asdict
from functools import partial
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import Tag

from ..extraction.attachment_ledger import AttachmentEntry
from ..extraction.html.formula_rules import (
    FORMULA_IMAGE_ATTRS,
    FORMULA_IMAGE_SRCSET_ATTRS,
)
from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.markdown_render.sections import (
    BodyEvidence,
    contributor_card_fields,
    link_contributor_footnotes,
    mark_source_selectors,
    prepend_generated_heading,
    render_retained_text_from_html,
    render_source_sections,
    source_section_payload,
    source_selector,
)
from ..extraction.rich_text import source_ref
from ..extraction.source_objects import declare_box
from ..models.objects import ObjectOrigin
from ..publisher_identity import DOI_PATTERN, extract_doi
from ..quality.html_availability import (
    assess_html_fulltext_availability,
    require_source_html_fulltext,
)
from ..redaction import redact_prose
from ._html_authors import (
    ATYPON_AUTHOR_COLLAPSE_UI_TEXT,
    ATYPON_AUTHOR_COUNT_PATTERN,
    ATYPON_AUTHOR_NOISE_TEXT,
    AuthorExtractionPipeline,
    AuthorStep,
    extract_meta_authors,
    extract_property_authors,
)
from ._html_references import _reference_label, html_citation
from ._reference_doi import reference_doi_match
from .atypon_browser_workflow.article_objects import (
    contributor_attribution,
    prepare_tables,
    retain_collateral_statements,
)
from .atypon_browser_workflow.article_objects import figure_label as _figure_label

PNAS_AUTHOR_COUNT_PATTERN = ATYPON_AUTHOR_COUNT_PATTERN
PNAS_IGNORED_AUTHOR_TEXT = {
    *ATYPON_AUTHOR_NOISE_TEXT,
    *ATYPON_AUTHOR_COLLAPSE_UI_TEXT,
}


def _extract_dom_authors(html_text: str) -> list[str]:
    return extract_property_authors(
        html_text,
        selectors=".contributors [property='author'], #tab-contributors [property='author']",
        ignored_text=PNAS_IGNORED_AUTHOR_TEXT,
        count_pattern=PNAS_AUTHOR_COUNT_PATTERN,
        reject_email=True,
    )


_AUTHOR_PIPELINE = AuthorExtractionPipeline(
    AuthorStep("dom", _extract_dom_authors),
    AuthorStep(
        "meta",
        partial(extract_meta_authors, keys={"citation_author", "dc.creator"}),
    ),
)


def extract_authors(html_text: str) -> list[str]:
    return _AUTHOR_PIPELINE(html_text)


def _normalize_lists(container: Tag) -> None:
    def is_list(node: Tag) -> bool:
        return node.name in {"ol", "ul"} or node.get("role") == "list"

    for listing in container.select('[role="list"]'):
        items = [
            item
            for item in listing.select('[role="listitem"]')
            if item.find_parent(is_list) is listing
        ]
        labels = [item.find(class_="label", recursive=False) for item in items]
        ordered = bool(items) and all(
            label and re.fullmatch(r"\(?\d+[.)]?", label.get_text(strip=True))
            for label in labels
        )
        listing.name = "ol" if ordered else "ul"
        listing.attrs.pop("role", None)
        for item, label in zip(items, labels, strict=True):
            item.name = "li"
            item.attrs.pop("role", None)
            if label:
                marker = label.get_text(strip=True)
                if marker and marker != "•":
                    item["data-list-item-label"] = marker
                label.decompose()


BODY = (
    '#bodymatter, [property="articleBody"], .article__body, [data-extent="bodymatter"]'
)
SUPPLEMENTS = "#supplementary-materials, .core-supplementary-materials, .widget-ArticleDataSupplements"
_LIST_MATERIAL_LINK = (
    ".core-supplementary-material > .core-link > ul > li > a[download]"
)
_MATERIAL_LINK = (
    ".core-supplementary-material > .core-link > a[download], "
    ".core-supplementary-material > .core-details > .core-link > a[download], "
    + _LIST_MATERIAL_LINK
)
ARTICLE_INFORMATION = (
    "#tab-information .core-article-notes, #tab-information .core-classifications"
)
ZONES = {
    "abstract": '#abstracts, section[role="doc-abstract"], section.abstract, #abstract',
    "back_matter": f'#backmatter, #acknowledgments, #acknowledgements, [role="doc-acknowledgments"], #bibliography, [role="doc-bibliography"], #tab-contributors .core-authors-notes, #tab-contributors .core-conflict, #tab-contributors .author-notes, #tab-contributors .core-authors [property=author] .content > .affiliations, {ARTICLE_INFORMATION}, header .core-editor-notes, [data-type="appendix"]',
    "data_availability": "#data-availability, .core-data-availability, .data-availability",
    "code_availability": "#code-availability, .code-availability",
    "supplementary": SUPPLEMENTS,
}


UI = (
    "#abstracts > .core-container > .core-first-page-image, "
    ".signup-alert-ad, #bodymatter > .core-container > .denial-block, "
    "#bibliography .truncation-wrapper > button[aria-controls], "
    ".figure-wrap > button.figure-pop-btn[data-open=viewer], "
    ".collapsible-figure-btn__wrapper > button.collapsible-figure-btn[aria-expanded]"
)


def _download_label(link: Tag) -> Tag | None:
    label = link.select_one(":scope > .core-text")
    if label is None and link.css.match(_LIST_MATERIAL_LINK):
        label = link
    if (
        label
        and not label.find()
        and label.get_text(strip=True).casefold() == "download"
    ):
        return label
    return None


def material_fields(entry: AttachmentEntry, asset: dict[str, Any]) -> None:
    """PNAS pairs each download with a description in the same material card."""
    link = entry.control
    if (
        not isinstance(link, Tag)
        or not link.css.match(_MATERIAL_LINK)
        or not _download_label(link)
    ):
        return
    owner = link.find_parent(class_="core-link").parent
    descriptions = owner.find_all(class_="core-description", recursive=False)
    if target := link.get("aria-describedby"):
        descriptions = [d for d in descriptions if d.get("id") == target]
    elif (
        not link.css.match(_LIST_MATERIAL_LINK) or len(owner.select("a[download]")) != 1
    ):
        # The older list layout has no ID. Require one entry and one description.
        return
    if len(descriptions) != 1:
        return
    fields = descriptions[0].find_all("div", recursive=False)
    if not fields or (len(fields) > 1 and "heading" not in fields[0].get("class", ())):
        return
    for index, field in enumerate(fields):
        text = redact_prose(
            render_retained_text_from_html(field, source_url=asset["source_page_url"])
        )
        if index == 0:
            asset["heading"] = text
            role = "label"
        else:
            asset["caption"] = (asset["caption"] + "\n" + text).strip()
            asset["caption_bound"] = True
            role = "caption"
        ref = source_ref(field, role, entry.source.resource_id)
        asset["origins"].append(asdict(ObjectOrigin(ref, "supplementary", None, role)))


def _remove_controls(scope):
    # The player is embedded inside the paper object. Its caption, author
    # text and publisher download links live outside these generated widgets.
    for player in scope.select(".video-player.atypon-player"):
        for widget in player.select(
            ":scope > .video-playback, :scope > .transcript-panel, "
            ":scope > .mini-player, :scope > .video-player__mini-overlay, "
            ":scope > .video-player__status-live-region"
        ):
            widget.decompose()
    for node in scope.select(UI):
        if node.parent:
            node.decompose()


def _roots(container, selector):
    nodes = container.select(selector)
    if container.name != "[document]" and container.css.match(selector):
        return [container]
    ids = {id(n) for n in nodes}
    return [n for n in nodes if not any(id(p) in ids for p in n.parents)]


def _is_license_notice(node: Tag) -> bool:
    """Match the publisher's linked CC notice in its copyright panel."""
    link = node.select_one(":scope > a[href]:only-child")
    if link is None or link.find():
        return False
    return bool(
        re.fullmatch(
            r"https?://creativecommons\.org/licenses/(?:by|by-nc-nd)/4\.0/?",
            str(link["href"]),
        )
        and re.fullmatch(
            r"Copyright © \d{4} the Author\(s\)\. Published by PNAS\. This (?:open access )?article is distributed under "
            r"Creative Commons Attribution(?:-NonCommercial-NoDerivatives)? License 4\.0 \(CC BY(?:-NC-ND)?\) \.",
            " ".join(node.stripped_strings),
        )
    )


def _content_roots(article):
    roots = _roots(
        article, ", ".join([BODY, "[data-paper-fetch-section-kind]", *ZONES.values()])
    )
    return [
        r
        for r in roots
        if not r.find_parent(class_="core-collateral")
        or r.find_parent(id="tab-contributors")
        or r.css.match(ARTICLE_INFORMATION)
        or r.css.match(
            "#core-collateral-info #tab-information > :is(.core-data-availability,.core-acknowledgments,.core-copyright)"
        )
    ]


def _lookup_doi(citation: Tag, content: Tag) -> str | None:
    # PNAS linkout's doi identifies the citing article. The adjacent Scholar
    # control gives the cited DOI, scoped to this one citation only.
    if not citation.css.match(".citation") or reference_doi_match(
        content.get_text(" ", strip=True)
    ):
        return None
    values = [
        doi
        for link in citation.select(
            ":scope > .external-links > .core-xlink-google-scholar > "
            'a[href^="https://scholar.google.com/scholar_lookup?"]'
        )
        for doi in parse_qs(urlsplit(link["href"]).query).get("doi", [])
    ]
    if len(values) == 1 and DOI_PATTERN.fullmatch(values[0]):
        return values[0]
    return None


def _bibliography(article, source_url):
    refs: list[dict[str, str | None]] = []
    for bib in _roots(article, '#bibliography, [role="doc-bibliography"]'):
        for entry in _roots(
            bib,
            '.biblioentry, [role="listitem"][data-has="label"], .citations:has(.citation-content)',
        ):
            content = entry.select(".citation-content")
            for c in content:
                cite = c.find_parent(class_="citation") or entry
                reference = html_citation(
                    [c],
                    source_url=source_url,
                    identifiers=cite,
                    raw_identifier=_lookup_doi(cite, c),
                    label=_reference_label(entry, fallback_index=len(refs) + 1),
                )
                if reference:
                    refs.append(reference)
                c.decompose()
            if content:
                for label in entry.select(":scope > .label"):
                    label.decompose()
            for ctl in entry.select(".external-links, .to-citation__wrapper"):
                ctl.decompose()
        for lst in bib.select('[role="list"]'):
            del lst["role"]
        heading = bib.find(["h2", "h3"], recursive=False)
        if heading and bib.get_text(strip=True) == heading.get_text(strip=True):
            heading.decompose()
    return refs


def _table_bitmap(figure):
    """A labelled PNAS table rendered as one graphic inside a layout cell."""
    table = figure.select_one(":scope > .table-wrap > table:only-child")
    if not table or not _figure_label(figure) or table.get_text(strip=True):
        return None
    return table.select_one(
        ":scope > tbody:only-child > tr:only-child > td:only-child > "
        'div[role="paragraph"]:only-child > span.inline-graphic:only-child > img[src]:only-child'
    )


_BOX = '.figure-wrap > figure.boxed-text[data-type="boxed-text"]'


def _box_anchor(box):
    if str(box.get("id", "")).startswith("core-id-"):
        return source_selector(box.parent) + " > figure.boxed-text"
    return source_selector(box)


def _prepare_objects(root, source_url):
    _bind_image_sources(root, source_url)
    for table in root.select("figure.table"):
        if image := _table_bitmap(table):
            table.select_one(":scope > .table-wrap > table").replace_with(
                image.extract()
            )
    prepare_tables(root, source_url)
    for box in root.select(_BOX):
        if label := _figure_label(box):
            text = " ".join(label.stripped_strings)
            match = re.fullmatch(r"(Box\s+\d+[A-Za-z]?)\.\s+(.+)", text)
            declare_box(
                box,
                label,
                _box_anchor(box),
                match[1] if match else text,
                match[2] if match else None,
            )
            label.name = "h4"
            box.insert(0, label.extract())
            box.name = "div"
    for figure in root.select("figure"):
        label = _figure_label(figure)
        caption = figure.find("figcaption", recursive=False)
        if label and caption and label.find_parent("figcaption") is None:
            figure["data-paper-fetch-label"] = label.get_text(" ", strip=True)
            label.name = "strong"
            caption.insert(0, " ")
            caption.insert(0, label.extract())
        figure["data-paper-fetch-nonprose"] = "1"


def _article_root(soup):
    return soup.select_one(
        'article:has(#bodymatter), article:has(.article__body), article:has([property="articleBody"])'
    ) or soup.select_one("article, main.article__fulltext")


def extract_source_markdown(soup, source_url, *, title, metadata, html_text):
    from ._attribution import published_title

    article = _article_root(soup)
    if article is None:
        raise HtmlExtractionFailure(
            "article_container_not_found", "PNAS article container is missing."
        )
    attribution = contributor_attribution(article, source_url)
    attribution.update(
        published_title(
            soup,
            article.select_one('h1[property="name"]'),
            metadata or {},
            formatted=title,
        )
    )
    mark_source_selectors(article)
    retain_collateral_statements(article, is_license_notice=_is_license_notice)
    for figure in article.select("figure"):
        figure["data-paper-fetch-source"] = source_selector(figure)
    # The archived legacy preview has one unmarked direct article section.
    # Its heading identifies the abstract; it supplies no main-body evidence.
    direct_sections = article.find_all("section", recursive=False)
    if len(direct_sections) == 1 and not article.select_one(BODY):
        candidate = direct_sections[0]
        heading = candidate.find(["h2", "h3"], recursive=False)
        if heading and heading.get_text(" ", strip=True).casefold() == "abstract":
            candidate["data-paper-fetch-section-kind"] = "abstract"
    link_contributor_footnotes(article, source_url)
    contributor_card_fields(article, ".author-notes, .content > .affiliations")
    _remove_controls(article)
    refs = _bibliography(article, source_url)
    for link in article.select(_MATERIAL_LINK):
        if (label := _download_label(link)) and link["download"]:
            label.string = link["download"]
    for kind, selector in ZONES.items():
        for node in article.select(selector):
            node["data-paper-fetch-section-kind"] = kind
    for body in _roots(article, BODY):
        root = body.select_one(":scope > .core-container") or body
        first = root.find(recursive=False)
        if (
            article.select_one("#abstracts")
            and first
            and (first.name == "p" or first.get("role") == "paragraph")
        ):
            prepend_generated_heading(root, root, "Main Text")
    evidence: list[BodyEvidence] = []
    sections = []
    for root in _content_roots(article):
        _normalize_lists(root)
        _prepare_objects(root, source_url)
        sections.extend(
            render_source_sections(
                root,
                source_url=source_url,
                evidence=evidence if root.css.match(BODY) else None,
            )
        )
    for section in sections:
        if section.kind == "floating_box":
            section.source_heading_level = None
    markdown, payload = source_section_payload(sections, title=title)
    payload["attribution"] = attribution
    metadata = dict(metadata or {})
    if payload["abstract_text"]:
        metadata["abstract"] = payload["abstract_text"]
    container_tag = "main" if article.find_parent("main") else article.name
    diagnostics = assess_html_fulltext_availability(
        markdown,
        metadata,
        provider="pnas",
        title=title,
        final_url=source_url,
        html_text=html_text,
        container_tag=container_tag,
        confirmed_body_sections=evidence,
    )
    payload.update(
        references=refs,
        extracted_authors=extract_authors(html_text),
        keywords=[
            " ".join(n.get_text().split())
            for n in article.select(
                "#tab-information section[property=keywords] > ol > li"
            )
        ],
        container_tag=container_tag,
        container_selector=article.get("data-paper-fetch-source"),
        container_scope="article",
        container_synthetic=False,
        container_text_length=len(article.get_text(" ", strip=True)),
        availability_diagnostics=diagnostics.to_dict(),
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload


def _bind_image_sources(root: Tag, source_url: str) -> None:
    """Attach the explicit rendition to its image before declaring the object."""
    for owner in root.select("figure"):
        for image in owner.select("img[src]"):
            if image.find_parent("figure") is not owner:
                continue
            if original := image.get("data-original") or image.get("data-full-size"):
                image["data-paper-fetch-full-size-url"] = urljoin(source_url, original)
                image["data-paper-fetch-preview-url"] = urljoin(
                    source_url, image["src"]
                )
        for link in owner.select("a[href]"):
            if link.find_parent("figure") is not owner:
                continue
            target = urljoin(source_url, link["href"])
            label = link.get_text(" ", strip=True).casefold()
            if label == "open in viewer" or (
                label == "view figure"
                and link.parent is owner
                and link.find_next_sibling("img", src=True)
                and urlsplit(target).hostname == urlsplit(source_url).hostname
                and urlsplit(target).path.startswith("/figures/")
            ):
                owner["data-paper-fetch-viewer-url"] = target
                owner["data-paper-fetch-viewer-path"] = link["data-paper-fetch-path"]
    page = urlsplit(source_url)
    doi = extract_doi(page.path.rstrip("/"))
    hosts = {"pnas.org", "www.pnas.org"}
    if page.hostname not in hosts or not doi:
        return

    preview = ".preview, .thumbnail, .thumb, [data-preview], [data-thumbnail]"
    for owner in _roots(
        root,
        'figure.graphic, figure.table:has(> img), [role="math"], .display-formula, .inline-graphic',
    ):
        images = owner.select("img")
        if len(images) != 1 or not images[0].get("src"):
            continue
        image = images[0]
        table = image.find_parent("figure", class_="table")
        if table and _table_bitmap(table) is image:
            owner = table
        inline = owner.css.match(".inline-graphic, figure.table")
        if owner.get("data-paper-fetch-viewer-url") or image.get(
            "data-paper-fetch-full-size-url"
        ):
            continue
        url = urljoin(source_url, image["src"])
        parsed = urlsplit(url)
        if (
            parsed.scheme not in {"https", "http"}
            or parsed.hostname not in hosts
            or parsed.query
            or parsed.fragment
            or not re.fullmatch(
                rf"/cms/{re.escape(doi)}/asset/[^/]+/assets/(graphic|images/medium)/[^/]+",
                parsed.path,
                re.I,
            )
            or re.search(r"preview|thumb|small|low[-_]?res", url, re.I)
            or owner.css.match(preview)
            or owner.select_one(f"source, {preview}")
            or image.find_parent("a", href=True)
        ):
            continue
        if any(
            node.get(attr) and urljoin(source_url, node[attr]) != url
            for node in (owner, *owner.find_all(True))
            for attr in (*FORMULA_IMAGE_ATTRS, *FORMULA_IMAGE_SRCSET_ATTRS)
        ):
            continue
        if "/assets/images/medium/" in parsed.path:
            if not (inline or owner.css.match('[role="math"], .display-formula')):
                continue
            # This is the only published rendition of this inline object.
            # Keep preview_url so the downloader records its actual tier.
            image["data-paper-fetch-download-url"] = url
            image["data-paper-fetch-preview-url"] = url
            continue
        image["data-paper-fetch-full-size-url"] = url
