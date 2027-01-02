"""Oxford Academic HTML extraction helpers."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlparse, urlsplit

from bs4 import BeautifulSoup, NavigableString, Tag

from ..extraction.html._metadata import merge_html_metadata, parse_html_metadata
from ..extraction.markdown_render.sections import (
    BodyEvidence,
    mark_source_selectors,
    render_source_sections,
    source_section_payload,
    source_selector,
)
from ..extraction.rich_text import source_ref
from ..extraction.source_ledger import (
    DocumentSources,
    current_sources,
    editable_html,
    html_document,
)
from ..metadata.types import ReferenceMetadata
from ..models.objects import ObjectOrigin
from ..models.schema import AssetProfile, Section
from ..provider_catalog import host_matches_domain
from ..publisher_identity import normalize_doi
from ..utils import canonical_author_key, extend_unique, normalize_text
from . import _silverchair_attachments
from ._html_references import (
    _reference_label,
    citation_meta_fields,
)
from ._pdf_candidates import (
    extract_pdf_candidate_urls_from_html,
    extract_pdf_url_from_metadata_links,
)
from ._silverchair_authors import author_card_sections
from ._silverchair_figures import prepare_figures, reconcile_figure_viewers
from ._silverchair_references import citation_entry, citation_identifier, meta_reference
from ._silverchair_tables import (
    _field_signature,
    prepare_silverchair_tables,
    reconcile_table_viewers,
)

OXFORDACADEMIC_EXTRACTION_CLEANUP_SELECTORS = (
    "ul#Toolbar",
    ".toolbar-outer-wrap > .toolbar-search",
    "#getCitation",
    ".js-citation-modal",
    "#ShareDrop",
    ".article-view-links",
    ".ref-list .citation-links",
    ".fig .fig-view-orig, figure .fig-view-orig, .table-wrap .fig-view-orig",
    ".info-card-author",
    ".info-card-search",
    ".js-article-page-toolbar",
    ".al-author-info-wrap",
    ".ref-list .refLink-parent",
    ".recommendedArticles",
    ".relatedContent",
    ".social-share",
    ".graphic-wrap > .figure-button-wrap",
    ".original-slide.ajax-articleAbstract-exclude-regex",
    ".table-open-button-wrap > .js-view-large",
    ".widget-ArticleDataSupplements .section-jump-link",
    ".widget-SolrResourceMetadata",
    ".widget-RelatedTags",
    ".downloadImagesppt",
    "#ContentTab > .comments",
    ".widget-items > .copyright-statement",
    ".widget-items > .license",
    "nav",
    ".widget-ArticleTools",
)
OXFORDACADEMIC_SITE_RULE_OVERRIDES: dict[str, Any] = {
    "candidate_selectors": [
        ".article-body",
        ".widget-ArticleFulltext",
        "article",
        "[role='main']",
    ],
    "remove_selectors": list(OXFORDACADEMIC_EXTRACTION_CLEANUP_SELECTORS),
}


@dataclass(frozen=True)
class OxfordAcademicExtraction:
    markdown_text: str
    metadata: dict[str, Any]
    structure_dom: Tag
    abstract_sections: list[Any]
    body_sections: list[Section]
    confirmed_body_sections: list[BodyEvidence]
    extracted_assets: list[dict[str, Any]]
    sources: DocumentSources
    semantic_losses: dict[str, Any]
    source_mathml_error_count: int = 0


def source_mathml_warnings(count: int) -> list[str]:
    return (
        [
            f"Source MathML contains {count} merror node(s); readable children were preserved, not corrected."
        ]
        if count
        else []
    )


def attachment_role(link: Tag, source_url: str) -> tuple[str, str] | None:
    url = urlsplit(urljoin(source_url, str(link.get("href") or "").strip()))
    if url.hostname == "oup.silverchair-cdn.com" and unquote(url.path).startswith(
        "/oup/backfile/"
    ):
        return "attachment", "oxford.backfile"
    return _silverchair_attachments.attachment_role(
        link, source_url, standalone_control=True
    )


def attachment_alias(link: Tag, absolute: str, rule: str) -> tuple[str, bool] | None:
    if rule != "oxford.backfile":
        return _silverchair_attachments.attachment_alias(link, absolute, rule)
    # Only the temporary authorization fields can differ between a citation
    # and its file widget. Preserve part numbers and repeated query fields.
    url = urlsplit(absolute)
    public = [
        (name, value)
        for name, value in parse_qsl(url.query, keep_blank_values=True)
        if name.casefold() not in {"expires", "signature", "key-pair-id", "policy"}
    ]
    reference = not link.find_parent(class_="dataSuppLink") or bool(
        {"inline-supplement", "supplementary-material-link"}.intersection(
            link.get("class", [])
        )
    )
    return url._replace(query=urlencode(public)).geturl(), reference


def is_oxfordacademic_url(value: str | None) -> bool:
    hostname = urlparse(normalize_text(value)).hostname
    return host_matches_domain(hostname, "academic.oup.com")


def _first_citation_field(fields: Mapping[str, list[str]], key: str) -> str:
    values = fields.get(key) or []
    return normalize_text(values[0]) if values else ""


def _append_reference_part(parts: list[str], value: str) -> None:
    normalized = normalize_text(value).rstrip(" ,;.")
    if normalized:
        parts.append(normalized)


def _clean_reference_sentence(value: str) -> str:
    normalized = normalize_text(value)
    normalized = re.sub(r"\s+([,.;:])", r"\1", normalized)
    normalized = re.sub(r"([(\[])\s+", r"\1", normalized)
    normalized = re.sub(r"\s+([)\]])", r"\1", normalized)
    normalized = re.sub(r"\s+([–-])\s+", r"\1", normalized)
    normalized = re.sub(r"\s*;\s*", "; ", normalized)
    return normalize_text(normalized)


def _clean_citation_reference_metadata(raw: str) -> ReferenceMetadata:
    fields: dict[str, list[str]] = {}
    for key, value in citation_meta_fields(raw):
        fields.setdefault(key, []).append(value)
    if not fields:
        cleaned_raw = _clean_reference_sentence(raw)
        return (
            {"raw": cleaned_raw, "doi": None, "title": None, "year": None}
            if cleaned_raw
            else {}
        )

    authors = fields.get("author") or []
    author_text = ", ".join(
        normalize_text(author).rstrip(" ,;")
        for author in authors
        if normalize_text(author)
    )
    year = _first_citation_field(fields, "year")
    title = _first_citation_field(fields, "title")
    journal = _first_citation_field(fields, "journal_title")
    publisher = _first_citation_field(fields, "publisher")
    volume = _first_citation_field(fields, "volume")
    pages = _first_citation_field(fields, "pages")
    doi = _first_citation_field(fields, "doi") or None

    parts: list[str] = []
    lead = author_text
    if year:
        lead = f"{lead} ({year})" if lead else f"({year})"
    if title:
        lead = f"{lead}. {title}" if lead else title
    _append_reference_part(parts, lead)

    publication_parts = [item for item in (journal, volume, pages) if item]
    _append_reference_part(parts, ", ".join(publication_parts))
    _append_reference_part(parts, publisher)
    cleaned_raw = _clean_reference_sentence(". ".join(parts) or raw)
    return {
        "raw": cleaned_raw,
        "doi": doi,
        "title": title or None,
        "year": year or None,
    }


def merge_metadata_with_html(
    metadata: Mapping[str, Any],
    html_text: str,
    source_url: str,
    *,
    doi: str | None = None,
) -> dict[str, Any]:
    merged: dict[str, Any] = dict(
        merge_html_metadata(
            dict(metadata or {}),
            parse_html_metadata(html_text, source_url),
        )
    )
    normalized_doi = normalize_doi(str(merged.get("doi") or doi or ""))
    if normalized_doi and not merged.get("doi"):
        merged["doi"] = normalized_doi
    return merged


def _bibliography(soup: BeautifulSoup, source_url: str) -> list[dict[str, Any]]:
    references = []
    for index, ref in enumerate(soup.select(".ref-list .ref"), 1):
        content = (
            ref.select_one(".mixed-citation, .citation")
            or ref.select_one(".ref-content")
            or ref
        )
        raw_id = citation_identifier(content)
        for tool in content.select(
            ".citation-links, .refLink-parent, script, noscript, style"
        ):
            tool.decompose()
        for link in content.select("a[href]"):
            href = urljoin(source_url, str(link["href"]))
            doi_link = re.fullmatch(
                r"https?://(?:dx\.)?doi\.org/(10\..+)", unquote(href), re.I
            )
            label = link.get_text(strip=True)
            if doi_link and unquote(label).casefold() == doi_link[1].casefold():
                # OUP sometimes appends a pub-id mirror immediately after a
                # printed DOI (including a line-wrap space inside its prefix).
                wrapper = (
                    link.parent if "pub-id" in link.parent.get("class", []) else link
                )
                previous = wrapper.previous_sibling
                if isinstance(previous, NavigableString):
                    pattern = re.compile(
                        r"(?<![\w/])"
                        + r"\s*".join(map(re.escape, doi_link[1]))
                        + r"([.,;]?\s*)$",
                        re.I,
                    )
                    if match := pattern.search(str(previous)):
                        previous.replace_with(
                            str(previous)[: match.start()] + doi_link[1] + match[1]
                        )
                        link.decompose()
            elif href.startswith(("http://", "https://")) and label and label != href:
                link["href"] = href
        entry = citation_entry(
            content,
            source_url,
            raw_id=raw_id,
            label=_reference_label(ref, fallback_index=index),
        )
        if entry:
            # Some Crossref widgets link a journal's ISSN DOI.
            if "(issn)" in (entry.get("doi") or "").casefold():
                entry.update(
                    doi=None,
                    canonical_doi=None,
                    raw_identifier=None,
                    rendered_target=None,
                )
            references.append(entry)
    if not references:
        for meta in soup.select('meta[name="citation_reference" i]'):
            if fields := _clean_citation_reference_metadata(
                str(meta.get("content", ""))
            ):
                references.append(meta_reference(meta, dict(fields)))
    return references


def _normalize_oxford_body_for_rendering(body: Tag) -> None:
    # Unnumbered displays can all carry the same empty jump-link prefix.
    # Let the original source position identify each formula in that case.
    displays = body.select(
        '.formula-wrap > .disp-formula[id="jumplink-"]:has(.jumplink-placeholder)'
    )
    if len(displays) > 1:
        for display in displays:
            del display["id"]
    for label in body.select("figcaption .fig-label"):
        # prepare_figures already makes the whole printed label strong.
        if len(label.contents) == 1 and (bold := label.find("strong", recursive=False)):
            bold.unwrap()
    for node in body.select("div.block-child-p"):
        node.name = "p"
    for node in body.select(".inline-formula, .tex-math"):
        # These are text-bearing OUP TeX nodes. MathML and bitmap formulas
        # continue through their existing renderers.
        text = node.get_text("", strip=True).strip("\u2060\u200b\ufeff").strip()
        # The older inline wrapper carries word joiners outside its TeX.
        # Let the single expression supply its own delimiters and text.
        if (
            expression := node.select_one(":scope > .tex-math.display-math:only-child")
        ) and text == expression.get_text(strip=True):
            continue
        # OUP encloses inline TeX in pipes, including in captions and table cells.
        if not node.find(True) and text.startswith("|$") and text.endswith("$|"):
            text = text[1:-1]
            node.string = text
        if not node.find(["math", "img"]) and (
            text.startswith(("|$", "$", r"\(", r"\["))
            or node.css.match(".disp-formula > .tex-math.display-math")
        ):
            node["class"] = [*(node.get("class") or []), "mathjax-tex"]


def _author_statements(page: Tag):
    # A later chapter-para can be a separate declaration (e.g. conflicts of
    # interest after funding). The title identifies its adjacent paragraph.
    roles = {
        "funding": "funding",
        "author contributions": "contribution",
        "authors' contributions": "contribution",
        "authors’ roles": "contribution",
    }
    for heading in page.select(
        ".widget-ArticleFulltext :is(h2,h3)[id]:is(.section-title,.backsection-title)"
    ):
        if role := roles.get(heading.get_text(" ", strip=True).casefold()):
            paragraph = heading.find_next_sibling()
            if paragraph and paragraph.css.match("p.chapter-para"):
                yield role, paragraph, []
    # The header flyout mirrors these notes. Only the full-text occurrences
    # own the statements, including those following a separate contact note.
    for note in page.select(
        "#ContentTab #authorNotesSectionTitle ~ .footnote .footnote-content > p"
    ):
        text = note.get_text(" ", strip=True).casefold()
        if (
            text.endswith(("contributed equally to this work.", "joint first authors."))
            or text == "equally contributed to this work."
        ):
            yield "contribution", note, []

    # A second template puts a numbered note in the full text and repeats
    # the declaration on the individual author cards (without an opener).
    cards: dict[str, list[Tag]] = defaultdict(list)
    for field in page.select(
        ".widget-ArticleTopInfo .info-card-author > .info-card-note > p"
    ):
        text = field.get_text(" ", strip=True)
        if text.casefold() != "these authors contributed equally to this work.":
            continue
        card = field.find_parent(class_="info-card-author")
        if name := card.select_one(":scope > .name-role-wrap > .info-card-name"):
            cards[text].append(name)
    for text, names in cards.items():
        copies = [
            p
            for p in page.select(
                "#ContentTab .widget-ArticleFulltext .footnote[content-id] .footnote-content > p.footnote-compatibility"
            )
            if p.get_text(" ", strip=True) == text
            and not p.find_parent(class_="footnote").find_previous_sibling(
                id="authorNotesSectionTitle"
            )
        ]
        if len(copies) == 1:
            yield "contribution", copies[0], names


def _retain_author_footnotes(soup: BeautifulSoup, body: Tag) -> None:
    names_by_target: dict[str, list[str]] = defaultdict(list)
    for name_node in soup.select(
        ".info-card-name, .al-author-name:not(:has(.info-card-name))"
    ):
        name_copy = deepcopy(name_node.select_one(":scope > .linked-name") or name_node)
        for marker in name_copy.select(
            ".info-card-footnote, sup, .xrefLink, .link-ref"
        ):
            marker.decompose()
        name = " ".join(name_copy.get_text().split())
        if not name:
            continue
        for anchor in name_node.select("a"):
            href = str(anchor.get("href") or "")
            target = str(
                anchor.get("data-open")
                or anchor.get("reveal-id")
                or (href[1:] if href.startswith("#") else "")
            )
            if target and name not in names_by_target[target]:
                names_by_target[target].append(name)
    cleanup_ids = {
        id(node)
        for node in soup.select(", ".join(OXFORDACADEMIC_EXTRACTION_CLEANUP_SELECTORS))
    }
    for target, names in names_by_target.items():
        seen: set[int] = set()
        retained = False
        hidden_note = None
        for note in soup.find_all(attrs={"content-id": target}) + soup.find_all(
            id=target
        ):
            if id(note) in seen:
                continue
            seen.add(id(note))
            content = note.select_one(".footnote-content")
            if content is None:
                continue
            first = content.find("p") or content
            first.insert(0, f"{', '.join(names)}: ")
            parents = list(note.parents)
            if not any(parent is body for parent in parents) or any(
                id(parent) in cleanup_ids for parent in parents
            ):
                hidden_note = note
                continue
            retained = True
        if hidden_note is not None and not retained:
            body.append(hidden_note.extract())


def _mark_article_regions(
    body: Tag, soup: BeautifulSoup, merged_metadata: dict[str, Any]
) -> None:
    for editors in body.select(".widget-EditorInformation"):
        editors["data-paper-fetch-section-kind"] = "back_matter"
        for label in editors.select(".editor-tag-label"):
            for br in label.select(":scope > br:last-child"):
                br.decompose()
            for whitespace in label.find_all(string=True, recursive=False):
                if not whitespace.strip():
                    whitespace.extract()
            for author in label.select(":scope > .al-author-name"):
                for whitespace in author.find_all(string=True, recursive=False):
                    if not whitespace.strip():
                        whitespace.extract()
            if role := label.select_one(".editor-role-name"):
                role.insert_after(" ")
    for item in body.select(".ref-list .ref"):
        citation = item.select_one(".mixed-citation, .citation") or item.select_one(
            ".ref-content"
        )
        if citation:
            citation.decompose()
            for label in item.select(":scope > .label, :scope > .ref-content > .label"):
                label.decompose()
        else:
            # Older lists place the bibliographic text directly inside .ref.
            item.decompose()
    for heading in body.select(".backreferences-title"):
        if heading.find_next_sibling() and heading.find_next_sibling().css.match(
            ".ref-list"
        ):
            heading.decompose()
    for n in body.select(".ref-list, .footnote"):
        n["data-paper-fetch-nonprose"] = "1"
        if n.find_parent(class_="table-wrap"):
            continue
        heading = n.find_previous_sibling(["h2", "h3", "h4", "h5", "h6"])
        if not (
            "footnote" in n.get("class", [])
            and heading
            and heading.css.match(
                ".authorNotes-section-title, .backfootnotegroup-title"
            )
        ):
            n["data-paper-fetch-section-kind"] = "back_matter"
    for heading in body.select(".figure-title"):
        if not heading.get_text(strip=True):
            heading.decompose()
    for group in body.select(".kwd-group"):
        terms = [term.get_text(" ", strip=True) for term in group.select(".kwd-part")]
        if terms:
            merged_metadata["keywords"] = list(
                dict.fromkeys([*(merged_metadata.get("keywords") or []), *terms])
            )
            for term in group.select(".kwd-part"):
                term.decompose()
            if not group.get_text(strip=True).strip(",; "):
                group.decompose()
    for panel in body.select(
        ".widget-ArticleDataSupplements, .dataSuppLink, .widget-ArticleDataRepositories"
    ):
        panel["data-paper-fetch-section-kind"] = "supplementary"
    for heading in body.select(
        ".backsection-title, .backacknowledgements-title, .backfootnotegroup-title, "
        ".authorNotes-section-title, .dataavailabilitystatement-title"
    ):
        role = (
            "data_availability"
            if "dataavailabilitystatement-title" in heading.get("class", [])
            else "back_matter"
        )
        if "backsection-title" in heading.get("class", []):
            role = {
                "code availability": "code_availability",
                "data availability": "data_availability",
            }.get(normalize_text(heading.get_text(" ", strip=True)).casefold(), role)
        region = soup.new_tag("section")
        region["data-paper-fetch-section-kind"] = role
        region["data-paper-fetch-source"] = source_selector(heading)
        level = int(heading.name[1]) if re.fullmatch("h[1-6]", heading.name) else 2
        for sibling in list(heading.next_siblings):
            # An independent footnote starts its own back-matter region.
            # Notes under the publisher's explicit note headings stay there.
            if isinstance(sibling, Tag) and (
                sibling.css.match(
                    '.footnote[data-paper-fetch-section-kind="back_matter"]'
                )
                or re.fullmatch("h[1-6]", sibling.name)
                and int(sibling.name[1]) <= level
            ):
                break
            region.append(sibling.extract())
        heading.replace_with(region)
        region.insert(0, heading)


def _prepare_abstracts(body: Tag, soup: BeautifulSoup) -> None:
    # Establish the region before Silverchair registers the images. A graphical
    # abstract may have only the original figure label and no section title.
    for abstract in body.select("section.abstract, [role=doc-abstract]"):
        abstract["data-paper-fetch-section-kind"] = "abstract"
        # Earlier templates use div.title instead of h3.title for the same
        # explicitly delimited abstract subsections.
        for title in abstract.select(":scope > .sec > div.title"):
            title.name = "h3"
        heading = abstract.find_previous_sibling()
        if heading and "abstract-title" in heading.get("class", []):
            abstract.insert(0, heading.extract())
        elif "graphicalAbstract" not in abstract.get("class", []) and not abstract.find(
            ["h1", "h2", "h3"], recursive=False
        ):
            heading = soup.new_tag("h2")
            heading.string = str(abstract.get("data-title") or "Abstract")
            heading["data-paper-fetch-source"] = source_selector(abstract)
            abstract.insert(0, heading)


def _missing_figure(owner: Tag, image: Tag, row: dict[str, Any]) -> None:
    """Keep the matching viewer on the printed label, never as an image URL."""
    sources = current_sources.get()
    assert sources is not None
    sources.unresolved_media.append(source_ref(image, "image"))
    row["no_binary_required"] = True
    path = image.get("data-path-from-xml")
    label = owner.select_one("figcaption .fig-label")
    controls = [
        a
        for a in owner.select(".figure-button-wrap a.fig-view-orig[href]")
        if path
        and a.get("data-path-from-xml") == path
        and urlparse(str(a["href"])).hostname == "academic.oup.com"
        and urlparse(str(a["href"])).path.startswith("/view-large/figure/")
    ]
    if len(controls) == 1 and label:
        control = controls[0]
        row["figure_page_url"] = control["href"]
        row["origins"].append(
            ObjectOrigin(
                source_ref(control, "viewer_entry"),
                row["section"],
                None,
                "viewer_entry",
            )
        )
        control.clear()
        control["class"] = []
        label.wrap(control.extract())


def _prepare_tables(body: Tag, source_url: str) -> None:
    # Drop the viewer's copy only when the same table wrapper owns an inline rendering.
    paired = {}
    for wrapper in body.select(".table-wrap"):
        wrapper["data-paper-fetch-nonprose"] = "1"
        for punctuation in wrapper.select('th > span[aria-hidden="true"]'):
            if punctuation.get_text(strip=True) == "." and "display:none" in str(
                punctuation.get("style", "")
            ).replace(" ", ""):
                punctuation.decompose()
        # Both views now expose the same delimiters on explicit TeX nodes.
        for formula in wrapper.select(
            ":scope > .table-overflow > table span.inline-formula.mathjax-tex, "
            ":scope > .table-modal > table inline-formula > tex-math[notation=LaTeX]"
        ):
            if formula.find(True):
                continue
            value = formula.get_text()
            if value.startswith("$") and value.endswith("$"):
                formula["data-paper-fetch-table-tex"] = "1"
        for code in wrapper.select(
            ":scope > .table-overflow > table span.monospace, "
            ":scope > .table-modal > table monospace"
        ):
            code.name = "code"
        for link in wrapper.select(
            ':scope > .table-modal > table ext-link[ext-link-type="uri"][href]'
        ):
            link.name = "a"
        # Match OUP's XML filename and the same cell position. Compare
        # copies so that a different viewer grid retains its original markup.
        for viewer in wrapper.select(
            ":scope > .table-overflow + .table-modal > table:has(inline-graphic)"
        ):
            main = viewer.parent.find_previous_sibling().find("table", recursive=False)
            if not main:
                continue
            for cell, mirror in zip(
                main.select("th,td"), viewer.select("th,td"), strict=False
            ):
                if not mirror.find("inline-graphic"):
                    continue
                copy = deepcopy(mirror)
                graphic = copy.select_one(
                    ":scope > inline-formula > inline-graphic[href]:only-child, "
                    ":scope > inline-graphic[href]:only-child"
                )
                if not graphic or graphic.contents:
                    continue
                image = cell.select_one(
                    ':scope > img[data-path-from-xml][alt="graphic"][src]:only-child'
                    if graphic.parent is copy
                    else ':scope > .inline-formula > img[data-path-from-xml][alt="formula"][src]:only-child'
                )
                if (
                    image
                    and image["src"]
                    and graphic["href"]
                    and image["data-path-from-xml"] == graphic["href"]
                ):
                    graphic.replace_with(deepcopy(image))
                    paired[id(mirror)] = copy
    reconcile_table_viewers(
        body,
        source_url,
        viewer_cell_key=lambda cell, url: _field_signature(
            paired.get(id(cell), cell), url
        ),
    )


def extract_markdown(
    html_text: str,
    source_url: str,
    *,
    metadata: Mapping[str, Any],
    asset_profile: AssetProfile = "all",
    metadata_already_merged: bool = False,
) -> OxfordAcademicExtraction:
    with html_document(
        "oxfordacademic",
        html_text,
        source_url,
        article_id=str((metadata or {}).get("doi") or ""),
        route="direct_html",
    ):
        return _extract(
            html_text,
            source_url,
            metadata=metadata,
            asset_profile=asset_profile,
            metadata_already_merged=metadata_already_merged,
        )


def _extract(
    html_text: str,
    source_url: str,
    *,
    metadata: Mapping[str, Any],
    asset_profile: AssetProfile = "all",
    metadata_already_merged: bool = False,
) -> OxfordAcademicExtraction:
    merged_metadata = (
        dict(metadata)
        if metadata_already_merged
        else merge_metadata_with_html(
            metadata, html_text, source_url, doi=str(metadata.get("doi") or "")
        )
    )
    soup = editable_html(html_text)
    if references := _bibliography(soup, source_url):
        merged_metadata["references"] = references
    for anchor in soup.select("a[href]"):
        href = str(anchor["href"])
        if not href.startswith(("#", "javascript:", "mailto:")):
            anchor["href"] = urljoin(source_url, href)
    from ..extraction.html.object_links import prepare_retained_object_links

    aliases = {
        str(node["data-legacy-id"]): str(node["id"])
        for node in soup.select(".figure-title[id][data-legacy-id]")
    }
    for reference in soup.select(".ref-list .ref-content[id][data-id]"):
        aliases[str(reference["data-id"])] = str(reference["id"])
    for note in soup.select(".table-wrap-foot .footnote[content-id]"):
        anchor = note.find_previous_sibling()
        if anchor is not None and anchor.name == "span" and anchor.get("id"):
            aliases[str(note["content-id"])] = str(anchor["id"])
    prepare_retained_object_links(soup, source_url, aliases=aliases)
    for encoded in soup.select("[data-cfemail]"):
        try:
            data = bytes.fromhex(str(encoded["data-cfemail"]))
            email = bytes(value ^ data[0] for value in data[1:]).decode("utf-8")
        except (ValueError, UnicodeDecodeError, IndexError):
            continue
        encoded.string = email
        if encoded.name == "a":
            encoded["href"] = "mailto:" + email
    body = (
        soup.select_one(".article-body")
        or soup.select_one(".widget-ArticleFulltext")
        or soup.find("article")
    )
    if body is None:
        body = soup.new_tag("div")
        for abstract in soup.select("section.abstract, [role=doc-abstract]"):
            abstract["data-paper-fetch-source"] = source_selector(abstract)
            body.append(abstract.extract())
    # Older fragments carry article widgets beside the full-text container.
    for panel in soup.select(
        ".widget-EditorInformation, .widget-ArticleDataSupplements, .dataSuppLink"
    ):
        if (
            not any(parent is body for parent in panel.parents)
            and panel.find_parent(class_="widget-ArticleDataSupplements") is None
        ):
            panel["data-paper-fetch-source"] = source_selector(panel)
            body.append(panel.extract())
    mark_source_selectors(body)
    for region in body.select(
        ".ref-list, .footnote, .widget-EditorInformation, .widget-ArticleDataSupplements, .dataSuppLink, .widget-ArticleDataRepositories, [role=doc-abstract]"
    ):
        region["data-paper-fetch-source"] = source_selector(region)
    sections, attribution = author_card_sections(
        soup, source_url, statements=_author_statements
    )
    _retain_author_footnotes(soup, body)
    _prepare_abstracts(body, soup)
    reconcile_figure_viewers(body)
    for owner in body.select(".fig-section[data-id], .fig-section[id], figure[id]"):
        native = str(owner.get("data-id") or owner.get("id"))
        if native in aliases:
            owner["data-paper-fetch-reference-targets"] = f"{native} {aliases[native]}"
    for owner in body.select(".fig-section:not(:has(img))"):
        control = owner.select_one(
            'a[href*="/view-large/figure/"], a[href*="/article/figure/"]'
        )
        if control and urlparse(str(control["href"])).hostname == "academic.oup.com":
            label = owner.select_one(".fig-label, .label")
            owner["data-paper-fetch-viewer-url"] = control["href"]
            owner["data-paper-fetch-viewer-path"] = control["data-paper-fetch-path"]
            owner.name = "figure"
            if label:
                owner["data-paper-fetch-label"] = label.get_text(" ", strip=True)
                control.clear()
                control.append(label.extract())
            control["class"] = []
    _normalize_oxford_body_for_rendering(body)
    prepare_figures(
        body,
        source_url,
        caption_controls=":scope > .figure-button-wrap",
        missing_rendition=_missing_figure,
    )
    for node in body.select(", ".join(OXFORDACADEMIC_EXTRACTION_CLEANUP_SELECTORS)):
        node.decompose()
    # The rendition targets have been captured on their owning figures.
    for anchor in body.select(
        ".fig a[href], figure a[href], [data-paper-fetch-nonprose] a[href], .table-wrap a[href]"
    ):
        url = urlparse(str(anchor["href"]))
        if (
            is_oxfordacademic_url(url.geturl())
            and url.path.lower() == "/downloadfile/downloadimage.aspx"
        ):
            anchor.decompose()
    _prepare_tables(body, source_url)
    source_mathml_error_count = len(body.select("math merror"))
    for figure in body.select(".fig, figure"):
        figure["data-paper-fetch-nonprose"] = "1"
    prepare_silverchair_tables(body, source_url)
    _mark_article_regions(body, soup, merged_metadata)
    evidence: list[BodyEvidence] = []
    sections.extend(
        render_source_sections(
            body,
            source_url=source_url,
            evidence=evidence,
        )
    )
    markdown, payload = source_section_payload(sections, title=None)
    if payload["abstract_text"]:
        merged_metadata["abstract"] = payload["abstract_text"]
    sources = current_sources.get()
    assert sources and sources.registry
    # Older OUP pages mix abbreviated resolver names and the complete
    # citation byline. Use the cards only when both source lists agree.
    names = [a["display_name"] for a in attribution.get("author_records", [])]
    if names and len(merged_metadata.get("authors") or []) > len(names):
        citations = soup.select('meta[name="citation_author"][content]')
        if [canonical_author_key(str(n["content"])) for n in citations] == [
            canonical_author_key(name) for name in names
        ]:
            merged_metadata["authors"] = names
    merged_metadata.update(attribution)
    return OxfordAcademicExtraction(
        sources=sources,
        markdown_text=markdown,
        metadata=merged_metadata,
        structure_dom=body,
        abstract_sections=payload["abstract_sections"],
        body_sections=payload["body_sections"],
        semantic_losses=payload["semantic_losses"],
        confirmed_body_sections=evidence,
        extracted_assets=[
            a
            for a in sources.ordered_asset_rows()
            if asset_profile == "all" or a["kind"] != "supplementary"
        ],
        source_mathml_error_count=source_mathml_error_count,
    )


def pdf_candidate_urls(
    metadata: Mapping[str, Any],
    *,
    html_text: str | None = None,
    source_url: str | None = None,
    doi: str | None = None,
) -> list[str]:
    candidates: list[str] = []
    metadata_pdf_url = extract_pdf_url_from_metadata_links(metadata)
    if metadata_pdf_url:
        extend_unique(candidates, [metadata_pdf_url])
    for value in (
        source_url,
        str(metadata.get("source_url") or ""),
        str(metadata.get("landing_page_url") or ""),
    ):
        normalized = normalize_text(value)
        if normalized and (
            "/article-pdf/" in normalized.lower() or normalized.lower().endswith(".pdf")
        ):
            extend_unique(candidates, [normalized])
    if html_text and source_url:
        extend_unique(
            candidates, extract_pdf_candidate_urls_from_html(html_text, source_url)
        )
    normalized_doi = normalize_doi(str(doi or metadata.get("doi") or ""))
    if normalized_doi:
        extend_unique(
            candidates,
            [
                f"https://academic.oup.com/doi/pdf/{normalized_doi}",
                f"https://academic.oup.com/doi/epdf/{normalized_doi}",
            ],
        )
    return candidates


__all__ = [
    "OXFORDACADEMIC_EXTRACTION_CLEANUP_SELECTORS",
    "OXFORDACADEMIC_SITE_RULE_OVERRIDES",
    "OxfordAcademicExtraction",
    "extract_markdown",
    "is_oxfordacademic_url",
    "merge_metadata_with_html",
    "pdf_candidate_urls",
]
