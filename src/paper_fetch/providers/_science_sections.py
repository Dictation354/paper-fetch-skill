"""AAAS article-column sections and their source-local controls."""

from __future__ import annotations

import re
from collections import Counter
from copy import copy
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

from bs4 import NavigableString, Tag

from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.markdown_render.sections import (
    BodyEvidence,
    prepend_generated_heading,
    source_selector,
)
from ..extraction.source_objects import declare_box, mark_figure_title
from ..models.segments import Paragraph
from ..publisher_identity import extract_doi_from_url, normalize_doi
from ..quality.html_availability import (
    assess_html_fulltext_availability,
    require_source_html_fulltext,
)
from .atypon_browser_workflow.article_objects import (
    contributor_attribution,
    figure_label,
    prepare_tables,
    retain_collateral_statements,
)

# In the Science template these are heading boundaries inside an acknowledgement.
_STATEMENTS = {
    "funding:": "funding",
    "author contributions:": "contribution",
    "competing interests:": None,
    "data and materials availability:": None,
    "license information:": None,
}


def _inline_statements(paragraph):
    labels = {
        i: _STATEMENTS[text]
        for i, node in enumerate(paragraph.contents)
        if isinstance(node, Tag)
        and node.name in {"strong", "b"}
        and (text := node.get_text(strip=True).casefold()) in _STATEMENTS
    }
    if not labels or any(
        str(n).strip() for n in paragraph.contents[: next(iter(labels))]
    ):
        return
    starts = list(labels)
    for start, end in zip(starts, [*starts[1:], len(paragraph.contents)], strict=True):
        if role := labels[start]:
            if len(labels) == 1:
                yield role, paragraph, paragraph
            else:
                # Use the label as the source when several fields share a paragraph.
                content = Tag(name="div")
                content.extend(copy(n) for n in paragraph.contents[start:end])
                yield role, paragraph.contents[start], content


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


def _is_license_notice(node: Tag) -> bool:
    """Only the stand-alone AAAS notices in the copyright panel are controls."""
    text = " ".join(node.stripped_strings)
    if not node.find():
        return (
            re.fullmatch(
                r"Copyright © \d{4} The Authors, some rights reserved; exclusive licensee American Association "
                r"for the Advancement of Science\. No claim to original U\.S\. Government Works\.",
                text,
            )
            is not None
        )
    link = node.select_one(":scope > a[href]:only-child")
    if link is None or link.find():
        return False
    href = str(link["href"])
    return bool(
        re.fullmatch(
            r"https?://www\.science(?:mag)?\.org/(?:about|content/page)/science-licenses-journal-article-reuse",
            href,
        )
        and text
        in {
            href,
            "This is an article distributed under the terms of the Science Journals Default License .",
        }
    )


def _table_label(owner: Tag) -> Tag | None:
    label = figure_label(owner) or owner.select_one(
        ":scope > figcaption > .heading, :scope > figcaption > .caption > .heading"
    )
    if label and label.find_parent("figcaption"):
        # AAAS puts the label's stop at the beginning of the caption text.
        tail = label.next_sibling
        if isinstance(tail, NavigableString) and tail.startswith(". "):
            label.append(".")
            label.smooth()
            tail.replace_with(tail[2:])
    return label


def _prepare_license(scope: Tag) -> list[str]:
    urls = []
    for paragraph in scope.select(
        '#acknowledgments p, #acknowledgments div[role="paragraph"]'
    ):
        heading = paragraph.find(["b", "strong"], recursive=False)
        license_owner = paragraph.find_parent("section", attrs={"data-type": "license"})
        if (
            heading
            and heading.get_text(strip=True).casefold() != "license information:"
        ):
            heading = None
        if not license_owner and not heading:
            continue
        for anchor in paragraph.find_all("a", href=True, recursive=False):
            url = urlsplit(anchor["href"])
            if url.hostname not in {
                "science.org",
                "www.science.org",
                "www.sciencemag.org",
            } or url.path not in {
                "/content/page/science-licenses-journal-article-reuse",
                "/about/science-licenses-journal-article-reuse",
            }:
                continue
            urls.append(str(anchor["href"]))
            previous = anchor.previous_sibling
            if not isinstance(previous, NavigableString) or not COPYRIGHT.fullmatch(
                str(previous)
            ):
                continue
            if any(str(n).strip(" .\r\n\t") for n in anchor.next_siblings) or any(
                n is not heading and str(n).strip() for n in previous.previous_siblings
            ):
                # Some license paragraphs also contain funding statements.
                # Keep the complete original paragraph, including its link.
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
    return urls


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


def _prepare_scopes(scope: Tag) -> list[str]:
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
    for ctl in scope.select('#ppv-message a[data-open][role="button"]'):
        if ctl.get("href") == "#":
            ctl.unwrap()
    license_urls = _prepare_license(scope)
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
        (
            '#abstract, #structured-abstract, section[role="doc-abstract"], section.abstract',
            "abstract",
        ),
        ("#editor-abstract", "back_matter"),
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
            prepend_generated_heading(node, label, "Correction")
    return license_urls


def extract_source_markdown(soup, source_url, *, title, metadata, html_text):
    from ..extraction.markdown_render.sections import (
        contributor_card_fields,
        link_contributor_footnotes,
        mark_source_selectors,
        render_source_sections,
        source_section_payload,
    )
    from ._science_html import (
        _REFERENCE_CONTROLS,
        _citation_contents,
        _reference_entries,
        extract_authors,
        reference_payload,
    )

    article = soup.select_one(
        'article:has([data-core-wrapper="content"]), article:has(#bodymatter), article:has(.article__body), article:has([property="articleBody"])'
    ) or soup.select_one("article, main")
    if article is None:
        raise HtmlExtractionFailure(
            "article_container_not_found", "Science article container is missing."
        )
    references = reference_payload(soup, source_url)
    attribution = contributor_attribution(
        article, source_url, inline_statements=_inline_statements
    )
    collateral = retain_collateral_statements(
        article, is_license_notice=_is_license_notice
    )
    scope = article.select_one('[data-core-wrapper="content"]') or article
    mark_source_selectors(scope)
    for node in scope.select(
        "#acknowledgments :is(b,strong), #acknowledgements :is(b,strong), "
        "#ppv-message [role=paragraph] > b:first-child, .related-item.has-correction, "
        "figure, "
        "#bodymatter > .core-container"
    ):
        node["data-paper-fetch-source"] = source_selector(node)
    metadata = dict(metadata or {})
    doi = normalize_doi(metadata.get("doi") or extract_doi_from_url(source_url))
    _remove_protocol_request(scope, doi)
    if licenses := _prepare_scopes(scope):
        attribution["license_urls"] = list(
            dict.fromkeys([*(metadata.get("license_urls") or []), *licenses])
        )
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
    roots = (
        [scope]
        if scope.has_attr("data-core-wrapper")
        else scope.select(
            f"{BODY}, {ABSTRACT}, {BACK}, {AVAILABILITY}, section#editor-abstract, section#structured-abstract"
        )
    )
    roots.extend(collateral)
    link_contributor_footnotes(article, source_url)
    card_fields = contributor_card_fields(
        article, ".core-credits, .content > .affiliations, .author-notes"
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
    body_evidence: list[BodyEvidence] = []
    sections = []
    for root in roots:
        prepare_tables(root, source_url, table_label=_table_label)
        for box in root.select(".figure-wrap > figure.boxed-text"):
            if label := box.select_one(":scope > figcaption > .heading"):
                box_title = label.find_next_sibling()
                declare_box(
                    box,
                    label,
                    source_selector(box),
                    label.get_text(" ", strip=True),
                    box_title.get_text(" ", strip=True) if box_title else None,
                )
                label.name = "h4"
                box.insert(0, label.extract())
                box.name = "section"
        for caption in root.select("figure figcaption > .caption"):
            mark_figure_title(caption, label=caption.select_one(":scope > .heading"))
        body_nodes = [root] if root.css.match(BODY) else root.select(BODY)
        for body in body_nodes:
            body_root = body.select_one(":scope > .core-container") or body
            first = body_root.find(recursive=False)
            if first and (first.get("role") == "paragraph" or first.name == "p"):
                prepend_generated_heading(body_root, body_root, "Main Text")
        sections.extend(
            render_source_sections(
                root,
                kind=root.get("data-paper-fetch-section-kind", "body"),
                source_url=source_url,
                evidence=body_evidence if body_nodes else None,
            )
        )
    # A single source paragraph can span several labelled statements.
    split_paths = {
        node["data-paper-fetch-path"]
        for node in scope.select("[data-paper-fetch-statement]")
    }
    ordinals: Counter[str] = Counter()
    for section in sections:
        parts = list(section.segments)
        for index, part in enumerate(parts):
            if (
                not isinstance(part, Paragraph)
                or part.source.node_path not in split_paths
            ):
                continue
            ref = part.source
            parts[index] = replace(
                part, source=replace(ref, ordinal=ordinals[ref.node_path])
            )
            ordinals[ref.node_path] += 1
        section.segments = tuple(parts)
    markdown, payload = source_section_payload(sections, title=title)
    payload["attribution"] = attribution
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
    payload.update(
        {
            **references,
            "extracted_authors": extract_authors(html_text),
            "container_tag": container_tag,
            "container_selector": scope.get("data-paper-fetch-source"),
            "container_scope": "article",
            "container_synthetic": False,
            "container_text_length": len(scope.get_text(" ", strip=True)),
            "availability_diagnostics": diagnostics.to_dict(),
        }
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload
