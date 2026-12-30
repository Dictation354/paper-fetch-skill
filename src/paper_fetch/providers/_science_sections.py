"""AAAS article-column sections and their source-local controls."""

from __future__ import annotations

import re
from dataclasses import asdict
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import BeautifulSoup, NavigableString, Tag

from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.markdown_render.sections import source_selector
from ..formula.validation import capture_formula_diagnostics
from ..markdown.images import render_markdown_image
from ..models.markdown import normalize_markdown_text
from ..models.schema import Section, SemanticLosses
from ..publisher_identity import extract_doi_from_url, normalize_doi
from ..quality.html_availability import (
    assess_html_fulltext_availability,
    require_source_html_fulltext,
)
from .atypon_browser_workflow.formulas import (
    _normalize_display_formula_blocks,
    _normalize_inline_formula_image_nodes,
    _normalize_inline_math_nodes,
)
from .atypon_browser_workflow.normalization import (
    _caption_label,
    _caption_text,
    _render_caption_text,
    _render_table_markdown,
    _strip_caption_label,
    _table_caption_text,
)

BODY = '#bodymatter, [property="articleBody"], .article__body'
ABSTRACT = 'section[role="doc-abstract"], section.abstract, section#abstract'
BACK = "#backmatter, #bibliography, .core-supplementary-materials"
AVAILABILITY = (
    "#data-availability, #code-availability, .data-availability, .code-availability"
)
UI = (
    ".alert-signup__dropzone:has(form.news-article__newsletter), "
    '.figure-wrap > button.figure-pop-btn[data-open="viewer"], '
    ".collapsible-figure-btn__wrapper > button.collapsible-figure-btn[aria-controls], "
    "#backmatter #elettersSection, #backmatter #eletterModal, #trendmd-suggestions, "
    "#bibliography .truncation-wrapper > button[aria-controls], "
    "#bodymatter > .core-container > .denial-block"
)
COPYRIGHT = re.compile(
    r"^\s*Copyright © \d{4} the authors, some rights reserved; exclusive licensee "
    r"American Association for the Advancement of Science\. No claim to original US "
    r"government works\.\s*$"
)


def _prepare_license(scope: Tag) -> None:
    for paragraph in scope.select(
        '#acknowledgments p, #acknowledgments div[role="paragraph"]'
    ):
        heading = paragraph.find(["b", "strong"], recursive=False)
        license_owner = paragraph.find_parent("section", attrs={"data-type": "license"})
        if not license_owner and not (
            heading
            and heading.get_text(strip=True).casefold() == "license information:"
        ):
            continue
        for anchor in paragraph.find_all("a", href=True, recursive=False):
            url = urlsplit(anchor["href"])
            if url.hostname not in {
                "science.org",
                "www.science.org",
            } or url.path not in {
                "/content/page/science-licenses-journal-article-reuse",
                "/about/science-licenses-journal-article-reuse",
            }:
                continue
            previous = anchor.previous_sibling
            if not isinstance(previous, NavigableString) or not COPYRIGHT.fullmatch(
                str(previous)
            ):
                continue
            previous.extract()
            following = anchor.next_sibling
            if isinstance(following, NavigableString):
                following.replace_with(re.sub(r"^\s*\.\s*", "", str(following)))
            anchor.decompose()
            if heading and paragraph.get_text(strip=True) == heading.get_text(
                strip=True
            ):
                paragraph.decompose()
            break


def _prepare_objects(scope, soup, source_url, losses):
    from ._science_html import render_table_with_missing_trailing_cells

    for image in scope.select("img[src]"):
        image["src"] = urljoin(source_url, image["src"])
    _normalize_display_formula_blocks(scope, losses)
    _normalize_inline_math_nodes(scope, losses)
    _normalize_inline_formula_image_nodes(scope, losses)
    captions = []
    for table in scope.select("table"):
        owner = table.find_parent("figure", class_="table") or table
        label = _caption_label(owner, kind="Table")
        cap = owner.find("figcaption", recursive=False) if owner is not table else None
        if cap is not None:
            title = cap.select_one(":scope > .caption") or cap
            caption = _strip_caption_label(_render_caption_text(title), label)
        else:
            caption = _table_caption_text(owner, label)
        markdown = render_table_with_missing_trailing_cells(
            owner, label=label, caption=caption
        )
        if markdown is None:
            markdown = _render_table_markdown(
                owner,
                label=label if caption or label != "Table" else "",
                caption=caption,
            )
        if not markdown:
            continue
        # Replace only the represented table, caption and notes. Other children
        # in a figure wrapper remain available to the normal section traversal.
        block = soup.new_tag("div", attrs={"data-paper-fetch-markdown": "1"})
        block.string = markdown
        table.replace_with(block)
        if owner is not table:
            if cap is not None:
                title.decompose()
                if title is not cap:
                    # Only the title was emitted with the rows. Leave every
                    # remaining caption child in place, including author notes.
                    cap.name = "div"
                    cap["data-paper-fetch-nonprose"] = "1"
            owner.name = "div"
    for figure in scope.select("figure"):
        caption = figure.find("figcaption")
        label = _caption_label(figure, kind="Figure")
        img = figure.select_one("img[src]")
        if img is not None and not img.get("alt"):
            img["alt"] = label.rstrip(".")
        if caption:
            text = _caption_text(figure)
            if "boxed-text" in figure.get("class", []):
                label_node = caption.select_one(":scope > .heading")
                if label_node and re.fullmatch(
                    r"Box\s+\d+[A-Za-z]?\.?", label_node.get_text(strip=True), re.I
                ):
                    label = label_node.get_text(strip=True)
            rendered = text
            if label != "Figure":
                rendered = f"**{label}** {_strip_caption_label(text, label)}".strip()
            title = caption.select_one(":scope > .caption")
            heading = caption.select_one(".heading, .label")
            captions.append(
                {
                    "anchor_key": source_selector(figure),
                    "heading": label.rstrip(".")
                    if heading and label != "Figure"
                    else None,
                    "title": _strip_caption_label(_render_caption_text(title), label)
                    if title and caption.select_one(":scope > .notes")
                    else None,
                    "caption": rendered,
                    "dom_id": figure.get("id", ""),
                    "url": img["src"] if img else "",
                }
            )
            caption.name = "div"
            caption["data-paper-fetch-markdown"] = "1"
            caption.string = rendered
        figure.name = "div"
        if "boxed-text" not in figure.get("class", []):
            figure["data-paper-fetch-nonprose"] = "1"
        for image in figure.select("img[src]"):
            block = soup.new_tag("div", attrs={"data-paper-fetch-markdown": "1"})
            block.string = render_markdown_image(
                "figure", image.get("alt") or label.rstrip("."), image["src"]
            )
            image.replace_with(block)
    return captions


def _remove_protocol_request(scope: Tag, doi: str) -> None:
    # The publisher inserts a standalone request control between materials
    # and references. Links embedded in author prose belong to the paper.
    for link in scope.select(
        '#backmatter > .core-container > #supplementary-materials + div[role="paragraph"] > a[href]:only-child'
    ):
        target = urlsplit(link["href"])
        if target.hostname != "en.bio-protocol.org" or target.path != "/cjrap.aspx":
            continue
        paragraph = link.parent
        if any(
            isinstance(n, NavigableString) and n.strip() for n in paragraph.children
        ):
            continue
        if doi and parse_qs(target.query).get("eid") == [doi]:
            paragraph.decompose()


def _prepare_scopes(scope: Tag, soup: BeautifulSoup) -> None:
    from ._science_html import science_before_block_normalization

    for node in scope.select(UI):
        if node.parent:
            node.decompose()
    for related in scope.select('[data-core-wrapper="content"] > .related'):
        related["data-paper-fetch-section-kind"] = "back_matter"
        related.attrs.pop("role", None)
        for listing in related.select(":scope > div[role=list]"):
            listing.attrs.pop("role", None)
        for item in related.select(".related-item.has-correction"):
            item["data-paper-fetch-section-kind"] = "back_matter"
        for control in related.select(
            ".related-item.has-eletter > .related-item__heading:has(a[href$='#elettersSection']), "
            ".card[role=listitem] > .card-related, "
            ".card > .card-related__wrapper[role=list] > .card-related[role=listitem]"
        ):
            control.decompose()
    for item in scope.select(".core-supplementary-material .core-link a[download]"):
        label = item.select_one(":scope > .core-text") or item
        if label.get_text(strip=True).casefold() == "download" and item["download"]:
            label.string = item["download"]
    for ctl in scope.select('#ppv-message a[data-open][role="button"]'):
        if ctl.get("href") == "#":
            ctl.unwrap()
    _prepare_license(scope)
    for owner in scope.select('section[data-type="license"]'):
        heading = owner.find(["h2", "h3", "h4"], recursive=False)
        if (
            heading
            and not owner.select_one("a[href],img,math,table,figure")
            and owner.get_text(strip=True) == heading.get_text(strip=True)
        ):
            heading.decompose()
    science_before_block_normalization(scope)
    for selector, kind in [
        ('#abstract, section[role="doc-abstract"], section.abstract', "abstract"),
        ("#editor-abstract, #structured-abstract", "back_matter"),
        (
            "#backmatter, #acknowledgments, #acknowledgements, #bibliography",
            "back_matter",
        ),
        (".core-supplementary-materials, #supplementary-materials", "supplementary"),
        ("#ppv-message", "back_matter"),
        ('[data-type="appendix"]', "back_matter"),
        (
            '[data-type="data-availability"], #data-availability, .data-availability',
            "data_availability",
        ),
        (
            '[data-type="code-availability"], #code-availability, .code-availability',
            "code_availability",
        ),
    ]:
        for node in scope.select(selector):
            node["data-paper-fetch-section-kind"] = kind
    for node in scope.select(
        "#bodymatter > .core-container > :is(#acknowledgments, #acknowledgements)"
    ):
        node["data-paper-fetch-independent"] = ""
    for node in scope.select("#ppv-message"):
        label = node.select_one('[role="paragraph"] > b:first-child')
        if (
            label
            and label.get_text(strip=True).casefold().startswith("correction")
            and node.find(["h2", "h3"]) is None
        ):
            heading = soup.new_tag("h2")
            heading["data-paper-fetch-source"] = source_selector(label)
            heading.string = "Correction"
            node.insert(0, heading)
    for owner in scope.select(
        '#abstracts figure, section.abstract figure, section[role="doc-abstract"] figure'
    ):
        wrapper = soup.new_tag(
            "section",
            attrs={
                "data-paper-fetch-section-kind": "back_matter",
                "data-paper-fetch-nonprose": "1",
                "data-paper-fetch-source": source_selector(owner),
            },
        )
        owner.wrap(wrapper)
        h = soup.new_tag("h2")
        h["data-paper-fetch-source"] = source_selector(owner)
        h.string = "Graphical summary"
        wrapper.insert(0, h)


def extract_source_markdown(soup, source_url, *, title, metadata, html_text):
    from ..extraction.markdown_render.sections import (
        contributor_card_fields,
        link_contributor_footnotes,
        mark_source_selectors,
        render_source_sections,
        source_section_payload,
    )
    from ._attribution import html_attribution
    from ._science_html import (
        _REFERENCE_CONTROLS,
        _citation_contents,
        _reference_entries,
        extract_authors,
        finalize_extraction,
    )

    article = soup.select_one(
        'article:has([data-core-wrapper="content"]), article:has(#bodymatter), article:has(.article__body), article:has([property="articleBody"])'
    ) or soup.select_one("article, main")
    if article is None:
        raise HtmlExtractionFailure(
            "article_container_not_found", "Science article container is missing."
        )
    # Science Advances also publishes one labelled paragraph per statement.
    for paragraph in article.select("#acknowledgments > div[role=paragraph]"):
        labels = paragraph.find_all(["b", "strong"], recursive=False)
        if len(labels) != 1 or paragraph.find(recursive=False) is not labels[0]:
            continue
        if any(str(n).strip() for n in labels[0].previous_siblings):
            continue
        role = labels[0].get_text(strip=True).casefold()
        if role in {"funding:", "author contributions:"}:
            paragraph["data-paper-fetch-statement"] = role[:-1]
    attribution = html_attribution(article, source_url)
    scope = article.select_one('[data-core-wrapper="content"]') or article
    mark_source_selectors(scope)
    for node in scope.select(
        "#acknowledgments :is(b,strong), #acknowledgements :is(b,strong), "
        "#ppv-message [role=paragraph] > b:first-child, .related-item.has-correction, "
        "figure, "
        "#bodymatter > .core-container"
    ):
        node["data-paper-fetch-source"] = source_selector(node)
    doi = normalize_doi((metadata or {}).get("doi") or extract_doi_from_url(source_url))
    _remove_protocol_request(scope, doi)
    _prepare_scopes(scope, soup)
    for entry in _reference_entries(scope):
        for component in [
            *_citation_contents(entry),
            *entry.select(
                f"{_REFERENCE_CONTROLS}, :scope > .label, :scope > .ref-label"
            ),
        ]:
            if component.parent:
                component.decompose()
    for bib in scope.select('#bibliography, [role="doc-bibliography"]'):
        for lst in bib.select('[role="list"]'):
            # A bibliography may contain an independent note beside its entries.
            del lst["role"]
        heading = bib.find(["h2", "h3"], recursive=False)
        if heading and bib.get_text(strip=True) == heading.get_text(strip=True):
            heading.decompose()
    losses = SemanticLosses()
    roots = (
        [scope]
        if scope.has_attr("data-core-wrapper")
        else scope.select(
            f"{BODY}, {ABSTRACT}, {BACK}, {AVAILABILITY}, section#editor-abstract, section#structured-abstract"
        )
    )
    link_contributor_footnotes(article, source_url)
    card_fields = contributor_card_fields(
        article, ".core-credits, .content > .affiliations"
    )
    for node in [
        *article.select(
            "header .core-lede, #tab-contributors .core-authors-notes, #tab-contributors .core-funding"
        ),
        *card_fields,
    ]:
        mark_source_selectors(node)
        node["data-paper-fetch-section-kind"] = (
            "lead" if "core-lede" in node.get("class", []) else "back_matter"
        )
        roots.append(node)
    root_ids = {id(node) for node in roots}
    roots = [
        node
        for node in [article, *article.find_all(True)]
        if id(node) in root_ids and not any(id(p) in root_ids for p in node.parents)
    ]
    body_evidence: list[Section] = []
    sections = []
    captions = []
    for root in roots:
        captions.extend(_prepare_objects(root, soup, source_url, losses))
        body_nodes = [root] if root.css.match(BODY) else root.select(BODY)
        for body in body_nodes:
            body_root = body.select_one(":scope > .core-container") or body
            first = body_root.find(recursive=False)
            if first and (first.get("role") == "paragraph" or first.name == "p"):
                heading = soup.new_tag("h2")
                heading["data-paper-fetch-source"] = source_selector(body_root)
                heading.string = "Main Text"
                body_root.insert(0, heading)
            render_source_sections(body, source_url=source_url, evidence=body_evidence)
        sections.extend(
            render_source_sections(
                root,
                kind=root.get("data-paper-fetch-section-kind", "body"),
                source_url=source_url,
            )
        )
    for section in sections:
        section.text = normalize_markdown_text(section.text)
    markdown, payload = source_section_payload(sections, title=title)
    payload["attribution"] = attribution
    metadata = dict(metadata or {})
    if payload["abstract_text"]:
        metadata["abstract"] = payload["abstract_text"]
    container_tag = "main" if article.find_parent("main") else article.name
    diagnostics = assess_html_fulltext_availability(
        markdown,
        metadata,
        provider="science",
        title=title,
        final_url=source_url,
        html_text=html_text,
        confirmed_body_sections=body_evidence,
        container_tag=container_tag,
    )
    capture_formula_diagnostics(losses, count_fallbacks=True)
    markdown, payload = finalize_extraction(
        html_text,
        source_url,
        markdown,
        {
            **payload,
            "extracted_authors": extract_authors(html_text),
            "container_tag": container_tag,
            "container_selector": scope.get("data-paper-fetch-source"),
            "container_scope": "article",
            "container_synthetic": False,
            "container_text_length": len(scope.get_text(" ", strip=True)),
            "availability_diagnostics": diagnostics.to_dict(),
            "semantic_losses": asdict(losses),
            "rendered_figure_captions": captions,
        },
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload
