"""Cambridge Core journal article markup and attached material."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Mapping
from copy import deepcopy
from typing import Any
from urllib.parse import parse_qs, unquote, urldefrag, urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from ..extraction.attachment_ledger import AttachmentEntry, document_aliases
from ..extraction.html._metadata import parse_html_metadata, raw_html_meta_values
from ..extraction.html.assets.supplementary import attachment_assets
from ..extraction.html.object_links import prepare_retained_object_links
from ..extraction.html.parsing import choose_parser
from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.markdown_render.sections import (
    BodyEvidence,
    mark_source_selectors,
    render_source_sections,
    source_section_payload,
    source_selector,
)
from ..extraction.references import reference_entry
from ..extraction.rich_text import read_blocks, read_inline, source_ref
from ..extraction.source_ledger import current_sources, editable_html, html_document
from ..extraction.source_objects import (
    mark_component,
    prepare_table,
    read_figure_caption,
)
from ..formula.convert import normalize_latex
from ..models.attribution import AffiliationRecord, AuthorNoteRecord, AuthorRecord
from ..models.objects import ObjectOrigin
from ..models.schema import Section
from ..models.segments import Inline, Link, Paragraph, Text
from ..publisher_identity import DOI_PATTERN, SICI_DOI_PATTERN, normalize_doi
from ..quality.html_availability import (
    assess_html_fulltext_availability,
    require_source_html_fulltext,
)
from ..reason_codes import IDENTITY_MISMATCH
from ..source_snapshot import SourceInputs
from ..utils import extend_unique, normalize_text
from ._article_markdown_common import orcid_identity
from ._attribution import byline_payload
from ._definitions import PROVIDER_DEFINITIONS
from ._html_references import _reference_doi, _reference_year

_HOSTS = PROVIDER_DEFINITIONS["cambridge"].catalog.domains
_ARTICLE = "#content-container .article:is(.NLM, .JATS)"
BODY = f"{_ARTICLE} > .body"


def include_details(metadata: dict, root: Tag) -> None:
    """Only Cambridge's plural field groups multiple terms with semicolons."""
    groups = [
        normalize_text(str(node["content"]))
        for node in root.select('meta[name="citation_keywords" i][content]')
        if ";" in node["content"]
    ]
    if not groups:
        return
    single = {
        normalize_text(str(node["content"]))
        for node in root.select('meta[name="citation_keyword" i][content]')
    }
    combined = set(groups) - single
    terms = [term for term in metadata.get("keywords") or () if term not in combined]
    extend_unique(terms, [term for group in groups for term in group.split(";")])
    metadata["keywords"] = terms


def attachment_role(link: Tag, source_url: str) -> tuple[str, str] | None:
    url = urlsplit(urljoin(source_url, str(link.get("href") or "").strip()))
    if (
        link.find_parent(id="supplementary-materials-tab")
        and "materials-table__row__download-button" in link.get("class", [])
        and url.scheme == "https"
        and url.netloc == "static.cambridge.org"
        and re.fullmatch(
            r"/content/id/urn:cambridge.org:id:article:([^/]+)/resource/name/\1sup[^/]+",
            unquote(url.path),
        )
    ):
        return "attachment", "cambridge.materials"
    return None


def material_fields(entry: AttachmentEntry, asset: dict[str, Any]) -> None:
    anchor = entry.control
    assert isinstance(anchor, Tag)
    if owner := anchor.find_parent(class_="materials-table__item"):
        for key, field in (("heading", "title"), ("caption", "description")):
            if child := owner.select_one(".materials-table__row__" + field):
                asset[key] = child.get_text(" ", strip=True)


def _material_key(entry: AttachmentEntry):
    fields: dict[str, Any] = {}
    material_fields(entry, fields)
    return entry.targets, fields.get("heading"), fields.get("caption")


def _core_path(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme in {"http", "https"} and parts.netloc.lower() in _HOSTS:
        return parts.path
    return ""


def _article_id(url: str) -> str | None:
    match = re.fullmatch(
        r"/core/journals/[^/]+/article/(?:abs/)?(?:[^/]+/)?([0-9A-Fa-f]{32})/?",
        _core_path(url),
    )
    return match[1] if match else None


def is_journal_landing(url: str) -> bool:
    return bool(
        _article_id(url)
        or re.fullmatch(
            r"/core/product/identifier/[^/]+/type/journal_article", _core_path(url)
        )
    )


def _matches(metadata: Mapping[str, Any], doi: str) -> bool:
    return bool(doi) and {
        normalize_doi(value) for value in raw_html_meta_values(metadata, "citation_doi")
    } == {normalize_doi(doi)}


def pdf_candidates_from_html(html_text: str, source_url: str, *, doi: str) -> list[str]:
    identifier = _article_id(source_url)
    metadata = parse_html_metadata(html_text, source_url)
    if not identifier or not _matches(metadata, doi):
        return []
    soup = BeautifulSoup(html_text, choose_parser())
    links = [
        a["href"] for a in soup.select("#article-tab .action-bar .pdf-buttons a[href]")
    ]
    links.extend(raw_html_meta_values(metadata, "citation_pdf_url"))
    candidates = []
    for href in links:
        url = urljoin(source_url, str(href))
        if re.fullmatch(
            rf"/core/services/aop-cambridge-core/content/view/{identifier}/[A-Za-z0-9]+a(?:_hi)?\.pdf/[^/]+\.pdf",
            _core_path(url),
        ):
            candidates.append(url)
    return list(dict.fromkeys(candidates))


def extract_markdown(
    html_text: str, final_url: str, *, metadata: Mapping[str, Any]
) -> tuple[str, dict[str, Any]]:
    parsed = parse_html_metadata(html_text, final_url)
    if not _article_id(final_url) or not _matches(
        parsed, str(metadata.get("doi") or parsed.get("doi") or "")
    ):
        raise HtmlExtractionFailure(
            IDENTITY_MISMATCH,
            "Cambridge Core journal page does not match the requested DOI.",
        )
    with html_document(
        "cambridge",
        html_text,
        final_url,
        article_id=str(parsed.get("doi") or metadata.get("doi") or ""),
    ):
        soup = _prepare_article(html_text, final_url)
        return _render_article(soup, html_text, final_url, parsed, metadata)


def _page_doi_matches(page: BeautifulSoup, doi: str) -> bool:
    return bool(doi) and {
        normalize_doi(t["content"])
        for t in page.select('meta[name="citation_doi" i][content]')
    } == {normalize_doi(doi)}


def capture_document(
    html: str,
    *,
    response: Any,
    page: Any,
    source_url: str,
    doi: str,
    deadline: float,
    inputs: SourceInputs,
) -> None:
    """Hydration can discard the TeX beside each alternative graphic."""
    from playwright.sync_api import Error as PlaywrightError

    from .browser_runtime.navigation import call_browser_operation

    if (
        "mathjax-alternative" not in html
        or not _article_id(source_url)
        or urldefrag(getattr(response, "url", ""))[0] != urldefrag(source_url)[0]
        or response.request.frame is not page.main_frame
        or not response.request.is_navigation_request()
        or not _page_doi_matches(inputs.sources.roots["primary"], doi)
    ):
        return
    try:
        raw = call_browser_operation(response, "body", deadline=deadline)
        original = BeautifulSoup(raw.decode("utf-8"), choose_parser())
    except (PlaywrightError, TimeoutError, UnicodeDecodeError):
        return
    if _page_doi_matches(original, doi):
        inputs.add_resource(
            "main-document.html", raw, source_url, "html", root=original
        )


def _alternative_graphics(soup):
    for image in soup.select(".alternatives > img.mathjax-alternative"):
        key = (
            image.get("data-original-image")
            or image.get("data-src")
            or image.get("src")
        )
        if key and key != "undefined" and not key.startswith("data:"):
            yield key, image


def _apply_document_tex(rendered: BeautifulSoup, original: BeautifulSoup) -> None:
    formulas = defaultdict(list)
    for key, image in _alternative_graphics(original):
        formulas[key].append(image.parent.select(".tex-math"))
    targets = list(_alternative_graphics(rendered))
    counts = Counter(key for key, _ in targets)
    for key, image in targets:
        # Hydration can reuse a placeholder. Only a unique graphic in both
        # representations proves which typeset expression belongs here.
        if counts[key] != 1 or len(formulas[key]) != 1:
            continue
        group = image.parent
        witnesses = formulas[key][0]
        if (
            len(witnesses) == 1
            and witnesses[0].get_text(strip=True)
            and not group.select_one(".tex-math")
        ):
            group.parent["data-paper-fetch-expression-path"] = source_ref(
                witnesses[0], "expression"
            ).node_path
            group.append(deepcopy(witnesses[0]))


def _prepare_formulas(soup: BeautifulSoup) -> None:
    for node in soup.select("span.inlineFormula"):
        node["class"] = [*node.get("class", ()), "inline-formula"]
    for tex in soup.select(".inline-formula .tex-math, .disp-formula .tex-math"):
        tex.name = "tex-math"
    for box in soup.select("div.disp-formula"):
        label = box.select_one(":scope > .label, :scope > .disp-formula-label")
        tex = box.find("tex-math")
        if (
            label is None
            or tex is None
            or not (expression := normalize_latex(tex.get_text()))
        ):
            continue
        # The shared renderer supplies the display delimiters. Keep every
        # inner row and alignment point, and bind the publisher's number once.
        envelope = re.fullmatch(
            r"\\begin\{(equation|align|gather)\}(.*)\\end\{\1\}", expression, re.S
        )
        if envelope:
            expression = envelope[2].strip()
            if envelope[1] != "equation":
                environment = {"align": "aligned", "gather": "gathered"}[envelope[1]]
                expression = (
                    rf"\begin{{{environment}}}{expression}\end{{{environment}}}"
                )
        number = label.get_text(strip=True).removeprefix("(").removesuffix(")")
        tex.string = rf"{expression} \tag{{{number}}}"
        label.decompose()
    for key, image in _alternative_graphics(soup):
        group = image.parent
        if not group.select_one(
            ":scope > tex-math, :scope > .mathjax-tex-wrapper > tex-math"
        ):
            continue
        wrapper = group.parent
        if not {"inline-formula", "disp-formula"}.intersection(
            wrapper.get("class", ())
        ):
            continue
        target = image.get("data-src") or key
        if target.startswith("${staticDomain}"):
            wrapper["data-paper-fetch-source-href"] = target
        else:
            wrapper["data-altimg"] = target
        wrapper["data-paper-fetch-alternate-path"] = image["data-paper-fetch-path"]


def _prepare_images(soup: BeautifulSoup, source_url: str) -> None:
    sources = current_sources.get()
    assert sources is not None
    for image in soup.select(
        ".article-abstract .abstract-graphical__content img.graphic, "
        f"{_ARTICLE} .figure-thumb > img.aop-lazy-load-image"
    ):
        url = urljoin(source_url, str(image.get("data-src") or image.get("src") or ""))
        parts = urlsplit(url)
        if parts.netloc != "static.cambridge.org" or parts.scheme != "https":
            continue
        owner = image.find_parent(
            class_=["fig-ada", "table-wrap-ada", "array", "abstract-graphical__content"]
        )
        if owner is None:
            continue
        abstract = owner.css.match(".abstract-graphical__content")
        kind = "table" if owner.css.match(".table-wrap-ada, .array") else "figure"
        label = owner.select_one(":scope > .caption > .label")
        key = source_selector(image)
        asset = dict(
            url=url,
            anchor_key=key,
            source_href=image.get("data-src") or image.get("src"),
        )
        if kind == "table":
            prepare_table(
                owner,
                source_url,
                label=label,
                captions=owner.select(":scope > .caption > p"),
                notes=owner.select(":scope > .table-wrap-foot"),
                image=image,
                asset=asset,
            )
            continue
        region = "abstract" if abstract else "body"
        ref = source_ref(owner, "definition")
        origins = [
            ObjectOrigin(ref, region, None, "definition"),
            ObjectOrigin(source_ref(image, "image"), region, None, "image"),
        ]
        asset.update(
            kind="figure",
            origins=origins,
            section=region,
            binding_status="bound",
            reference_targets=[owner["id"]] if owner.get("id") else [],
        )
        if caption := owner.select_one(":scope > .caption"):
            location = source_ref(caption, "caption")
            heading, content = read_figure_caption(caption, location, source_url)
            asset.update(heading=heading, rich_caption=content, caption_bound=True)
            origins.append(ObjectOrigin(location, region, None, "caption"))
            mark_component(caption, key, "caption")
        elif abstract:
            asset["heading"] = "Graphical abstract"
        mark_component(image, key, "figure")
        owner["data-paper-fetch-nonprose"] = "1"
        sources.objects.append(asset)


def _references(soup: BeautifulSoup, source_url: str) -> list[dict[str, Any]]:
    records = []
    for entry in soup.select("#references-list .circle-list__item__grouped__content"):
        # Cambridge's CrossRef href can end inside a SICI DOI. Its adjacent
        # lookup control carries the complete, URL-encoded DOI for this entry.
        lookup = entry.select_one(
            'a.ref-link[href^="https://scholar.google.com/scholar_lookup?"]'
        )
        doi = None
        if lookup:
            query = parse_qs(urlsplit(lookup["href"]).query)
            if len(values := query.get("doi", [])) == 1:
                if DOI_PATTERN.fullmatch(values[0]) or SICI_DOI_PATTERN.fullmatch(
                    values[0]
                ):
                    doi = values[0]
        original = doi or next(
            (
                str(a["href"])
                for a in entry.select("a[href]")
                if urlsplit(a["href"]).hostname in {"doi.org", "dx.doi.org"}
            ),
            None,
        )
        doi = doi or _reference_doi(entry)
        for link in entry.select("a.ref-link[aria-label]"):
            link.decompose()
        location = source_ref(entry, "reference")
        blocks = read_blocks(entry, location, source_url=source_url)
        if blocks:
            title = entry.select_one(".article-title")
            records.append(
                reference_entry(
                    blocks,
                    source=location,
                    doi=normalize_doi(doi) if doi else None,
                    raw_identifier=original or doi,
                    year=_reference_year(entry, entry.get_text()),
                    title=title.get_text(" ", strip=True) if title else None,
                )
            )
    return records


def _collapsed_orcids(
    soup: BeautifulSoup, cards: list[Tag]
) -> dict[int, tuple[Tag, str]]:
    """A collapsed byline omits the final badges but retains all author details."""
    if not cards or not soup.select_one(
        '.contributors-details .contributor-type > a.reverse[href="#"] > img.arrow-down'
    ):
        return {}
    names = [
        row["data-test-author"]
        for row in soup.select("#authors-details > .row[data-test-author]")
    ]
    authors = soup.select('meta[name="citation_author"][content]')
    preview = [
        link.get_text(strip=True)
        for card in cards
        if (link := card.select_one(":scope > a.app-link__text"))
    ]
    if [node["content"] for node in authors] != names or preview != names[: len(cards)]:
        return {}
    records = {}
    for index in range(len(cards), len(authors)):
        declaration = authors[index].find_next_sibling()
        if (
            names.count(names[index]) == 1
            and declaration
            and declaration.css.match('meta[name="citation_author_orcid"][content]')
            and (identity := orcid_identity(str(declaration["content"])))
        ):
            records[index] = declaration, identity[0]
    return records


def _author_details(soup: BeautifulSoup, source_url: str):
    # ORCID badges belong to ordered byline cards. Only the details panel
    # gives the affiliation list and the marker shared with a contact note.
    cards = soup.select(".contributors-details .contributor-type__contributor")
    collapsed = _collapsed_orcids(soup, cards)
    authors: list[AuthorRecord] = []
    affiliations = []
    notes = []
    markers: dict[str, list[AuthorRecord]] = defaultdict(list)
    sections = []
    for row in soup.select("#authors-details > .row"):
        title = row.select_one("dt")
        key = source_selector(row)
        label = title.get_text(" ", strip=True) if title else ""
        orcid = None
        if name := row.get("data-test-author"):
            index = len(authors)
            person = AuthorRecord(key, name, index, source_selector=key)
            authors.append(person)
            if index < len(cards):
                badge = cards[index].select_one("a[data-test-orcid][href]")
                if badge and badge["data-test-orcid"] == name:
                    orcid = badge, str(badge["href"])
            else:
                orcid = collapsed.get(index)
            if orcid:
                person.identifiers.append(orcid[1])
            if label.startswith(name) and (marker := label[len(name) :].strip()):
                markers[marker].append(person)
            for address in row.select("dd > .flex-column > span"):
                selector = source_selector(address)
                affiliations.append(
                    AffiliationRecord(
                        selector, None, address.get_text(" ", strip=True), selector
                    )
                )
                person.affiliation_ids.append(selector)
        elif row.select_one("dd .corresp"):
            owners = markers.get(label, [])
            for owner in owners:
                owner.corresponding = True
                owner.note_ids.append(key)
            notes.append(
                AuthorNoteRecord(
                    key,
                    "correspondence",
                    [owner.author_id for owner in owners],
                    row.get_text(" ", strip=True),
                    [
                        urljoin(source_url, link["href"])
                        for link in row.select("dd a[href]")
                    ],
                    key,
                )
            )
        author: list[Inline] = (
            list(read_inline(title, source_url=source_url)) if title else []
        )
        if orcid:
            target = source_ref(orcid[0], "orcid")
            author.extend(
                (
                    Text(target, " "),
                    Link(target, orcid[1], (Text(target, "ORCID"),)),
                )
            )
        for affiliation in row.select("dd > .flex-column > span + span"):
            affiliation.insert_before("; ")
        if details := row.select_one("dd"):
            segments = read_blocks(
                details, source_ref(details, "affiliation"), source_url=source_url
            )
            if author:
                segments = (
                    Paragraph(source_ref(title, "author"), tuple(author)),
                    *segments,
                )
            sections.append(
                Section(
                    "",
                    2,
                    "front_matter",
                    segments=segments,
                    source_selector=key,
                )
            )
    return sections, byline_payload(authors, affiliations, notes)


def _prepare_article(html_text: str, source_url: str) -> BeautifulSoup:
    soup = editable_html(html_text)
    sources = current_sources.get()
    assert sources and sources.registry
    entries = list(sources.attachment_entries("cambridge"))
    if original := sources.roots.get("subresources/main-document.html"):
        if _page_doi_matches(original, sources.registry.article_id):
            _apply_document_tex(soup, original)
            entries.extend(
                document_aliases(
                    sources, entries, "cambridge", "cambridge.materials", _material_key
                )
            )
    sources.registry.declare(attachment_assets(entries, source_url))
    prepare_retained_object_links(soup, source_url)
    for hint in soup.select("a.xref.bibr > span.show-for-sr"):
        if any(sibling.get_text(strip=True) for sibling in hint.next_siblings):
            hint.decompose()
    for control in soup.select(
        ".article-abstract .no-content, "
        ".figure-thumb > button.enlarge-image-icon, .abstract-graphical__content button.enlarge-image-icon"
    ):
        control.decompose()
    _prepare_formulas(soup)
    return soup


def _render_article(soup, html_text, source_url, parsed, metadata):
    sources = current_sources.get()
    assert sources and sources.registry
    _prepare_images(soup, source_url)
    sections, attribution = _author_details(soup, source_url)
    evidence: list[BodyEvidence] = []
    for abstract in soup.select(".article-abstract"):
        sections.extend(
            render_source_sections(abstract, kind="abstract", source_url=source_url)
        )
    for region in soup.select(f"{BODY}, {_ARTICLE} > .back"):
        role = "body" if "body" in region.get("class", []) else "back_matter"
        for label in region.select(
            "ol.nomark > li.list-item > p:first-child > .label:first-child"
        ):
            label.parent.parent.insert(0, label.extract())
        for wrapper in region.select("section > .fig-ada, section > .table-wrap-ada"):
            wrapper.parent.name = "div"
            wrapper["data-paper-fetch-nonprose"] = "1"
        for section in region.select("div.sec, div.app, div.notes, div.ack"):
            kind = role
            if section.css.match(".supplementary-material"):
                kind = "supplementary"
            elif section.css.match(".back > .sec.data-availability"):
                kind = "data_availability"
            elif (
                section.css.match(".back > .sec.other")
                and sources.attachment_entries("cambridge")
                and (heading := section.select_one(":scope > h2"))
                and heading.get_text(strip=True) == "Supplementary material"
                and (link := section.select_one(":scope > p > a.uri[href]"))
                and normalize_doi(link["href"]) == normalize_doi(parsed["doi"])
            ):
                kind = "supplementary"
            section["data-paper-fetch-section-kind"] = kind
        mark_source_selectors(region)
        sections.extend(
            render_source_sections(
                region, kind=role, source_url=source_url, evidence=evidence
            )
        )
    title = str(parsed.get("title") or metadata.get("title") or "")
    # A bibliography title can itself contain TeX. Include it before the
    # section payload takes the document's formula diagnostics.
    references = _references(soup, source_url)
    markdown, payload = source_section_payload(sections, title=title)
    diagnostics = assess_html_fulltext_availability(
        markdown,
        {
            **metadata,
            "title": title,
            "abstract": payload["abstract_text"] or metadata.get("abstract"),
        },
        provider="cambridge",
        html_text=html_text,
        title=title,
        final_url=source_url,
        confirmed_body_sections=evidence,
    )
    payload.update(
        attribution=attribution,
        metadata=parsed,
        extracted_authors=parsed.get("authors") or [],
        references=references,
        extracted_assets=sources.ordered_asset_rows(),
        availability_diagnostics=diagnostics.to_dict(),
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload
