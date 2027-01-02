"""Wiley provider-owned browser-workflow rules."""

from __future__ import annotations

import re
import time
import urllib.parse
from collections import Counter
from collections.abc import Callable
from copy import deepcopy
from functools import partial
from typing import Any

from bs4 import BeautifulSoup, NavigableString, Tag

from ..common_patterns import HEADING_TAG_PATTERN
from ..extraction.attachment_ledger import (
    AttachmentEntry,
    attachment_scope,
    document_aliases,
)
from ..extraction.html.formula_rules import (
    FORMULA_IMAGE_ATTRS,
    looks_like_formula_image,
)
from ..extraction.html.parsing import choose_parser
from ..extraction.html.shared import source_selector
from ..models.segments import Paragraph, Styled
from ..utils import normalize_text
from ._html_authors import (
    ATYPON_AUTHOR_NOISE_TEXT,
    AuthorExtractionPipeline,
    AuthorStep,
    extract_jsonld_authors,
    extract_meta_authors,
    extract_selector_authors,
)
from ._reference_doi import reference_doi
from .atypon_browser_workflow.attachments import supporting_filename
from .browser_workflow.mathjax import restore_runtime_mathml

_DETAILS_PANE = '#pane-pcw-details[role="tabpanel"]'
_EMPTY_DETAILS = f"{_DETAILS_PANE}.empty:has(> div.contentTab:only-child:empty)"
_DETAILS_TAB = (
    'a.details-tab[role="tab"][href="#pane-pcw-details"]'
    '[aria-controls="pane-pcw-details"]:visible'
)


def complete_article(
    page: Any, *, deadline: float, cancel_check: Callable[[], None] | None = None
) -> str:
    """Load the article's lazy Information panel when its placeholder is present."""
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

    from .browser_runtime.navigation import call_browser_operation

    deadline = min(deadline, time.monotonic() + 3)
    operation = {"deadline": deadline, "cancel_check": cancel_check}
    try:
        if not call_browser_operation(
            page.locator(_EMPTY_DETAILS), "count", **operation
        ):
            return "no_placeholder"
        tab = page.locator(_DETAILS_TAB)
        if not call_browser_operation(tab, "count", **operation):
            return "no_visible_tab"
        remaining_ms = int((deadline - time.monotonic()) * 1000)
        if remaining_ms <= 0:
            return "timed_out"
        tab.first.click(timeout=remaining_ms)
        call_browser_operation(
            page.locator(f"{_DETAILS_PANE} > section.info-tab-wrapper"),
            "wait_for",
            state="attached",
            timeout=max(1, int((deadline - time.monotonic()) * 1000)),
            **operation,
        )
    except (TimeoutError, PlaywrightTimeoutError):
        if cancel_check is not None:
            cancel_check()
        return "timed_out"
    return "loaded"


def _article_scope(page, doi):
    from ..publisher_identity import normalize_doi

    tag = page.select_one('meta[name="citation_doi"][content]')
    if doi and tag and normalize_doi(tag["content"]) == normalize_doi(doi):
        return _content_scope(page)
    return None


def capture_document(
    html: str,
    *,
    inputs,
    response: Any,
    page: Any,
    source_url: str,
    doi: str,
    deadline: float,
) -> None:
    """Keep the original navigation only when its ready DOM still needs MathML."""
    from playwright.sync_api import Error as PlaywrightError

    from ..extraction.html.signals import detect_html_block
    from ..quality.access_boundary import confirmed_paywall, html_paywall_diagnostics
    from .browser_runtime.navigation import call_browser_operation

    if (
        "fallback__mathEquation" not in html
        or not doi
        or urllib.parse.urldefrag(getattr(response, "url", ""))[0]
        != urllib.parse.urldefrag(source_url)[0]
        or response.request.resource_type != "document"
        or response.request.frame is not page.main_frame
        or not response.request.is_navigation_request()
    ):
        return
    scope = _article_scope(inputs.sources.roots["primary"], doi)
    if not scope or not any(
        not math.get_text(strip=True)
        and not math.find_parent(attrs={"data-paper-fetch-mathml": True})
        for _, math, _ in _formula_pairs(scope, source_url)
    ):
        return
    try:
        body = call_browser_operation(response, "body", deadline=deadline)
        raw = body.decode("utf-8")
    except (PlaywrightError, TimeoutError, UnicodeDecodeError):
        return
    document = BeautifulSoup(raw, choose_parser())
    if (
        _article_scope(document, doi) is None
        or confirmed_paywall(
            html_paywall_diagnostics(
                raw, metadata={"doi": doi}, provider="wiley", source_url=source_url
            )
        )
        or detect_html_block(
            document.title.get_text() if document.title else "",
            document.get_text(" ", strip=True),
            200,
            include_paywall_text=False,
            html_text=raw,
        )
    ):
        return
    inputs.add_resource("main-document.html", body, source_url, "html", root=document)


def _material_key(entry: AttachmentEntry):
    link = entry.control
    assert isinstance(link, Tag)
    row = link.find_parent("tr") or link
    return entry.targets, tuple(row.stripped_strings)


def _restore_equations(scope, source_url, sources):
    from ..extraction.rich_text import source_ref

    document = sources.roots.get("subresources/main-document.html")
    if document is None:
        return
    doi = sources.registry.article_id
    original = _article_scope(document, doi)
    if not original or not _article_scope(sources.roots["primary"], doi):
        return
    natives = [(url, math) for _, math, url in _formula_pairs(original, source_url)]
    counts = Counter(url for url, _ in natives)
    originals = dict(natives)
    targets = scope.select("math[data-paper-fetch-alternate-path]")
    positions = Counter(node["data-altimg"] for node in targets)
    for target in targets:
        url = target["data-altimg"]
        if (
            not target.get_text(strip=True)
            and counts[url] == positions[url] == 1
            and originals[url].get_text(strip=True)
        ):
            native = deepcopy(originals[url])
            native["data-paper-fetch-expression-path"] = source_ref(
                originals[url], "expression"
            ).node_path
            for name in (
                "data-paper-fetch-path",
                "data-paper-fetch-alternate-path",
                "data-paper-fetch-source",
                "data-altimg",
            ):
                if name in target.attrs:
                    native[name] = target[name]
            target.replace_with(native)


def _formula_pairs(container, source_url):
    for fallback in container.select(".fallback__mathEquation[data-altimg]"):
        value = str(fallback.get("data-altimg") or "")
        # The fallback precedes native MathML or its rendered MathJax wrapper.
        # Bind only this adjacent pair; a paragraph may contain many formulas.
        sibling = fallback.next_sibling
        while isinstance(sibling, NavigableString) and not sibling.strip():
            sibling = sibling.next_sibling
        if not isinstance(sibling, Tag):
            continue
        if sibling.name == "math":
            math_nodes = [sibling]
        elif sibling.name == "mjx-container":
            math_nodes = sibling.find_all("math")
        else:
            continue
        if len(math_nodes) != 1 or not value:
            continue
        math = math_nodes[0]
        if (bound := math.get("data-altimg")) and urllib.parse.urljoin(
            source_url, bound
        ) != urllib.parse.urljoin(source_url, value):
            continue
        location = str(math.get("location") or "")
        if location:
            location_name = urllib.parse.urlsplit(location).path.rsplit("/", 1)[-1]
            image_name = urllib.parse.urlsplit(value).path.rsplit("/", 1)[-1]
            if location_name != image_name:
                continue
        yield fallback, math, urllib.parse.urljoin(source_url, value)


def prepare_source_images(container: Any, source_url: str) -> None:
    """Bind official Wiley images before formula rendering or asset discovery."""
    for image in container.select("figure a[href] img.figure__image[src]"):
        anchor = image.find_parent("a", href=True)
        href = urllib.parse.urljoin(source_url, anchor["href"])
        target = urllib.parse.urlsplit(href)
        if target.hostname == urllib.parse.urlsplit(
            source_url
        ).hostname and target.path.startswith("/cms/asset/"):
            image["data-paper-fetch-full-size-url"] = href
            image["data-paper-fetch-preview-url"] = urllib.parse.urljoin(
                source_url, image["src"]
            )
    for fallback, math, value in _formula_pairs(container, source_url):
        fallback["data-altimg"] = value
        math["data-altimg"] = value
        if path := fallback.get("data-paper-fetch-path"):
            math["data-paper-fetch-alternate-path"] = path
        math["data-paper-fetch-source"] = source_selector(fallback)
    # Legacy Wiley prose identifies bare equation images with an official
    # media URN. Require the same article and equation key in the asset name.
    for image in container.select('img[alt^="urn:x-wiley:"][src]'):
        identifier = re.fullmatch(
            r"urn:x-wiley:[^:]+:media:([^:]+):(\1-math-\d+)", image["alt"]
        )
        url = urllib.parse.urlsplit(urllib.parse.urljoin(source_url, image["src"]))
        if (
            identifier
            and url.hostname == urllib.parse.urlsplit(source_url).hostname
            and url.path.startswith("/cms/asset/")
            and url.path.rsplit("/", 1)[-1].rsplit(".", 1)[0] == identifier[2]
        ):
            image["class"] = [*image.get("class", []), "inline-formula"]
    for image in container.find_all("img"):
        if not looks_like_formula_image(image):
            continue
        if "inline-formula" not in image.get("class", ()):
            urn = image.get("alt", "").startswith("urn:x-wiley:")
            if urn:
                image["data-paper-fetch-formula-source"] = "unknown_image"
            if urn or image.find_parent("figcaption"):
                image["class"] = [*image.get("class", ()), "inline-formula"]
        for attr in FORMULA_IMAGE_ATTRS:
            value = str(image.get(attr) or "")
            if value.startswith("/cms/asset/"):
                image[attr] = urllib.parse.urljoin(source_url, value)


WILEY_AUTHOR_NOISE_TEXT = {
    *ATYPON_AUTHOR_NOISE_TEXT,
    "orcid",
    "search for more papers by this author",
}
WILEY_AUTHOR_SELECTOR_CANDIDATES = (
    ".loa-authors-trunc a.author-name",
    ".loa-authors-trunc p.author-name",
    ".accordion-tabbed a.author-name",
    ".accordion-tabbed p.author-name",
)
WILEY_JSONLD_ARTICLE_TYPES = frozenset({"article", "scholarlyarticle", "newsarticle"})
_SUPPORTING_SCOPE = (
    ".article-section__supporting, [data-suppl], "
    "[aria-labelledby=support-information-section]"
)


def _file_control(control: Tag) -> bool:
    cell = control.find_parent("td", headers="article-filename")
    return bool(
        (cell and cell.find_parent("table", class_="support-info__table"))
        or control.get("data-test") == "supp-info-link"
        or str(control.get("data-track-action") or "").casefold()
        == "view supplementary info"
        or control.get("ref-type") == "supplementary-material"
        or (
            control.has_attr("download")
            and control.css.match(f":is({_SUPPORTING_SCOPE}) *")
        )
    )


def unavailable_material(control: Tag, source_url: str) -> bool:
    """Recognize a file slot even when Wiley omits its download address."""
    if control.name == "td":
        return bool(
            "article-filename" in control.get("headers", ())
            and control.find_parent("table", class_="support-info__table")
            and not control.find(["a", "button"])
            and control.get_text(strip=True)
        )
    if control.name not in {"a", "button"}:
        return False
    if not _file_control(control):
        return False
    href = str(control.get("href") or "").strip()
    target = urllib.parse.urlsplit(urllib.parse.urljoin(source_url, href))
    return (
        not href
        or target.scheme not in {"http", "https"}
        or not target.hostname
        or target._replace(fragment="")
        == urllib.parse.urlsplit(source_url)._replace(fragment="")
    )


def attachment_role(link: Tag, source_url: str) -> tuple[str, str] | None:
    href = str(link.get("href") or "").strip()
    if not href:
        return None
    if _file_control(link):
        return "attachment", "wiley.supporting"
    url = urllib.parse.urlsplit(urllib.parse.urljoin(source_url, href))
    path = urllib.parse.unquote(url.path).casefold()
    if (
        path == "/action/downloadsupplement"
        or re.search(r"(?:^|[-/])sup-[^/]+\.[a-z0-9]+$", path)
    ) and (
        link.css.match(f":is({_SUPPORTING_SCOPE}, table.support-info__table) a")
        or attachment_scope(link)
    ):
        return "attachment", "wiley.supporting"
    return None


def material_fields(entry: AttachmentEntry, asset: dict[str, Any]) -> None:
    """Pair the filename and description columns within the same supporting row."""
    from ..extraction.rich_text import read_blocks
    from ..models.segments import segment_text

    if name := supporting_filename(asset.get("url", "")):
        asset["filename_hint"] = name
    link = entry.control
    assert isinstance(link, Tag)
    cell = (
        link
        if link.name == "td"
        else link.find_parent("td", headers="article-filename")
    )
    if not entry.targets:
        asset["filename_hint"] = normalize_text(
            str(link.get("download") or (cell or link).get_text(" ", strip=True))
        )
    if cell and cell.find_parent("table", class_="support-info__table"):
        if description := cell.find_next_sibling("td", headers="article-description"):
            blocks = read_blocks(description, source_url=asset["source_page_url"])
            asset["caption"] = "\n".join(segment_text(block) for block in blocks)


def _node_author_text(node: Any) -> str:
    clone = deepcopy(node)
    for link in clone.find_all("a"):
        if link.get("data-test") in {"orcid-link", "author-search-link"} or (
            urllib.parse.urlsplit(str(link.get("href", ""))).hostname == "orcid.org"
            or (
                "moreInfoLink" in link.get("class", [])
                and normalize_text(link.get_text(" ", strip=True)).casefold()
                in WILEY_AUTHOR_NOISE_TEXT
            )
        ):
            link.decompose()
    return normalize_text(clone.get_text(" ", strip=True))


def _extract_jsonld_authors(html_text: str) -> list[str]:
    return extract_jsonld_authors(html_text, article_types=WILEY_JSONLD_ARTICLE_TYPES)


def _extract_dom_authors(html_text: str) -> list[str]:
    return extract_selector_authors(
        html_text,
        selectors=WILEY_AUTHOR_SELECTOR_CANDIDATES,
        ignored_text=WILEY_AUTHOR_NOISE_TEXT,
        node_text=_node_author_text,
        reject_email=True,
        reject_affiliation=True,
    )


_AUTHOR_PIPELINE = AuthorExtractionPipeline(
    AuthorStep("meta", partial(extract_meta_authors, keys={"citation_author"})),
    AuthorStep("jsonld", _extract_jsonld_authors),
    AuthorStep("dom", _extract_dom_authors),
)


def extract_authors(html_text: str) -> list[str]:
    return _AUTHOR_PIPELINE(html_text)


def wiley_before_block_normalization(container: Any) -> None:
    restore_runtime_mathml(container)

    for paragraph in container.select("div.paragraph-element"):
        paragraph["role"] = "paragraph"
    # Wiley calls numbered display layouts "inline-equation". Map that
    # publisher convention before the shared nearest-container classifier.
    for node in container.select("div.inline-equation"):
        if node.select_one(".inline-equation__label") is not None:
            node["class"] = [
                token for token in node.get("class", []) if token != "inline-equation"
            ] + ["display-equation"]


def _content_scope(soup):
    full = soup.select_one(".article-section__full, article [property~=articleBody]")
    if full is not None:
        return full.find_parent("article") or full
    return soup.select_one(".article__body, article > .article-section__content")


def _take_references(scope, source_url):
    from ..extraction.references import reference_entry
    from ..extraction.rich_text import read_blocks, source_ref
    from ._html_references import _reference_doi, _reference_year

    references = []
    for node in scope.select(".article-section__references li[data-bib-id]"):
        target = node.select_one(".extra-links .data-doi")
        widget_doi = target.get_text(strip=True) if target else None
        bullet = node.select_one(":scope > .bullet")
        label = bullet.get_text(strip=True) if bullet else ""
        for control in node.select(":scope > .bullet, :scope > .extra-links"):
            control.decompose()
        # The GetFTR widget can replace hyphens in a DOI with literal question marks.
        # Prefer the publisher's citation link and retain its exact spelling.
        identifier = next(
            (
                link["href"]
                for link in node.select("a[href]")
                if urllib.parse.urlsplit(link["href"]).hostname
                in {"doi.org", "dx.doi.org"}
            ),
            widget_doi,
        )
        doi = (
            reference_doi(identifier, structured=True)
            if identifier
            else _reference_doi(node)
        )
        # A chapter and its containing book are separate fields. Some older
        # entries have several unqualified otherTitle fields with no clear owner.
        titles = node.select(":scope > .articleTitle, :scope > .chapterTitle")
        if not titles:
            titles = node.select(":scope > .bookTitle, :scope > .otherTitle")
        year = node.select_one(":scope > .pubYear")
        if blocks := read_blocks(node, source_url=source_url):
            references.append(
                reference_entry(
                    blocks,
                    source=source_ref(node, "reference"),
                    label=label,
                    raw_identifier=identifier,
                    doi=doi,
                    title=normalize_text(titles[0].get_text())
                    if len(titles) == 1
                    else None,
                    year=year.get_text(strip=True)
                    if year
                    else _reference_year(node, node.get_text(" ", strip=True)),
                )
            )
            node.decompose()
    return references


def _prepare_source_objects(scope, source_url):
    from ..extraction.html.assets.supplementary import attachment_assets
    from ..extraction.rich_text import read_blocks, read_inline, source_ref
    from ..extraction.source_ledger import current_sources
    from ..extraction.source_objects import read_table_fields
    from ..models.objects import ObjectOrigin

    sources = current_sources.get()
    assert sources is not None and sources.registry is not None

    entries = list(sources.attachment_entries("wiley"))
    document = sources.roots.get("subresources/main-document.html")
    doi = sources.registry.article_id
    if (
        document
        and _article_scope(document, doi)
        and _article_scope(sources.roots["primary"], doi)
    ):
        entries.extend(
            document_aliases(
                sources, entries, "wiley", "wiley.supporting", _material_key
            )
        )
    sources.registry.declare(attachment_assets(entries, source_url))
    wiley_before_block_normalization(scope)
    prepare_source_images(scope, source_url)
    _restore_equations(scope, source_url, sources)
    for glossary in scope.select(".list-paired__title + .list-paired"):
        title = glossary.find_previous_sibling()
        group = title.wrap(Tag(name="section"))
        group.append(glossary.extract())
    # Wiley lays out paired glossary items in a table with a row heading in
    # every row. Preserve the first definition as a peer of the following ones.
    for pairs in scope.select(".list-paired > table > tbody:only-of-type"):
        rows = pairs.find_all("tr", recursive=False)
        if not rows or not all(
            row.select_one(":scope > th:first-child > li:only-child")
            and row.select_one(":scope > td:nth-child(2):last-child > li:only-child")
            for row in rows
        ):
            continue
        # Retain a caption or explanation beside the paired rows.
        pairs.parent["data-paper-fetch-nonprose"] = "1"
        pairs.parent.name = "div"
        pairs.name = "ul"
        for row in rows:
            row.name = "li"
            for whitespace in row.find_all(string=True, recursive=False):
                if not whitespace.strip():
                    whitespace.extract()
            for cell in row.find_all(["th", "td"], recursive=False):
                for whitespace in cell.find_all(string=True, recursive=False):
                    if not whitespace.strip():
                        whitespace.extract()
                for item in cell.find_all("li", recursive=False):
                    item.unwrap()
                if cell.name == "th":
                    cell.name = "strong"
                    cell.insert_after(" ")
                else:
                    cell.name = "span"
    for node in scope.select("figure.figure"):
        if label := node.select_one("figcaption .figure__title"):
            node["data-paper-fetch-label"] = " ".join(label.get_text().split())
            caption = node.select_one("figcaption .figure__caption-text")
            header = label.parent
            if (
                caption
                and header.find_next_sibling() is caption
                and header.get_text(strip=True) == label.get_text(strip=True)
            ):
                caption.insert(0, " ")
                caption.insert(0, label.extract())
        if "article-section__inline-figure" in node.parent.get("class", ()):
            node.parent.name = "div"
    for table in scope.select(".article-table-content:has(table)"):
        ref = source_ref(table, "definition")
        key = source_selector(table)
        row = dict(
            kind="table",
            anchor_key=key,
            origins=(ObjectOrigin(ref, "body", None, "definition"),),
        )
        if table.get("id"):
            row["reference_targets"] = [table["id"]]
        if caption := table.select_one(":scope > header.article-table-caption"):
            if label := caption.select_one(".table-caption__label"):
                row["heading"] = " ".join(label.get_text().split())
                label.extract()
            row["rich_title"] = read_inline(caption, source_url=source_url)
            caption["data-paper-fetch-object-key"] = key
            caption["data-paper-fetch-object-role"] = "table"
        read_table_fields(table, ref, source_url, row=row)
        for grid, part in zip(
            table.find_all("table", recursive=True), row["parts"], strict=True
        ):
            grid["data-paper-fetch-object-key"] = key
            grid["data-paper-fetch-object-role"] = "table_body:" + part.part_id
        if notes := table.select_one(":scope > .article-section__table-footnotes"):
            row["notes"] = read_blocks(notes, source_url=source_url)
            notes["data-paper-fetch-object-key"] = key
            notes["data-paper-fetch-object-role"] = "note"
        sources.objects.append(row)
    for listing in scope.select(
        "[data-paper-fetch-section-kind=supplementary] table.support-info__table"
    ):
        # Keep the attachment rows under their own heading, out of data grids.
        listing.name = "div"
        for row_node in listing.select("tr"):
            row_node.name = "div"
            for cell in row_node.find_all(["td", "th"], recursive=False):
                cell.name = "div"


def _author_card_sections(article: Tag, source_url: str, declarations):
    from ..extraction.rich_text import read_inline, source_ref
    from ..models.attribution import (
        AffiliationRecord,
        AuthorNoteRecord,
        AuthorRecord,
        ContributionRecord,
        FundingRecord,
    )
    from ..models.schema import Section
    from ._attribution import append_statement, byline_payload

    authors: list[AuthorRecord] = []
    affiliations: list[AffiliationRecord] = []
    notes: list[AuthorNoteRecord] = []
    contributions: list[ContributionRecord] = []
    sections: list[Section] = []
    # Only desktop/mobile panels with a matching author number and name are peers.
    paired: dict[tuple[str, str, bool], tuple[int, Counter[tuple]]] = {}
    for card in article.select(".article-citation .author-info"):
        author = card.select_one(":scope > .author-name")
        if not author:
            continue
        name = author.get_text(" ", strip=True)
        panel = re.fullmatch(r"a(m?)(\d+)", str(card.get("id", "")))
        peer = paired.pop((panel[2], name, not bool(panel[1])), None) if panel else None
        if peer:
            index, matched = peer
            section, person = sections[index], authors[index]
        else:
            index = len(authors)
            person = AuthorRecord(
                f"author-{index + 1}",
                name,
                index,
                source_selector=source_selector(card),
            )
            authors.append(person)
            ref = source_ref(author, "author_name")
            heading = Paragraph(
                ref,
                (Styled(ref, "strong", read_inline(author, source_url=source_url)),),
            )
            section = Section(
                "",
                2,
                "front_matter",
                source_selector=person.source_selector,
                segments=(heading,),
            )
            sections.append(section)
            matched = Counter()
        original: Counter[tuple] = Counter()
        contacts = {
            (str(a["href"]), a.get_text(" ", strip=True))
            for a in card.select(":scope > p a.corr-email[href]")
        }
        correspondence = False
        for field in card.select(
            ":scope > p:not(.author-name), :scope > ul a[href^='mailto:'], "
            ":scope > ul.sm-account a[href]:has(.icon-orcid), "
            ":scope > ul.sm-account a[href]:has(.icon-ic_mail_solid):has(.__cf_email__)"
        ):
            text = field.get_text(" ", strip=True)
            if field.name == "a":
                href = str(field["href"])
                if (href, text) in contacts:
                    continue
                role = "orcid" if field.select_one(".icon-orcid") else "email"
            elif "author-type" in field.get("class", []):
                role = "author_type"
            elif text.startswith("Contribution:"):
                role = "contribution"
            else:
                if text == "Correspondence" and field.find("b"):
                    correspondence = True
                role = (
                    "correspondence"
                    if correspondence or field.select_one("a.corr-email")
                    else "affiliation"
                )
            key = (
                role,
                text,
                tuple((n.name, n.get("href")) for n in [field, *field.find_all()]),
            )
            if matched[key]:
                matched[key] -= 1
                continue
            content = read_inline(field, source_url=source_url)
            if not content:
                continue
            original[key] += 1
            section.segments += (Paragraph(source_ref(field, "author_field"), content),)
            selector = source_selector(field)
            links = [
                str(a["href"])
                for a in ([field] if field.name == "a" else field.select("a[href]"))
            ]
            if role == "orcid":
                person.identifiers.extend(links)
            elif role == "affiliation":
                aid = f"affiliation-{len(affiliations) + 1}"
                affiliations.append(AffiliationRecord(aid, None, text, selector))
                person.affiliation_ids.append(aid)
            elif role == "contribution":
                cid = f"contribution-{len(contributions) + 1}"
                contributions.append(
                    ContributionRecord(
                        cid, role, [person.author_id], text, links, selector
                    )
                )
                person.contribution_ids.append(cid)
            else:
                nid = f"note-{len(notes) + 1}"
                notes.append(
                    AuthorNoteRecord(
                        nid, role, [person.author_id], text, links, selector
                    )
                )
                person.note_ids.append(nid)
                if role == "author_type" and text == "Corresponding Author":
                    person.corresponding = True
        if panel and not peer:
            paired[panel[2], name, bool(panel[1])] = index, original
    funding: list[FundingRecord] = []
    for role, declaration in declarations:
        if role == "panel_funding":
            # In the Information tab the agency is the leading text. The
            # separator between awards is inside the preceding fundingNumber.
            selector = source_selector(declaration)
            lead = declaration.find(string=True, recursive=False)
            agency = re.sub(r"\. Grant Numbers?:\s*$", "", lead or "")
            funding.append(
                FundingRecord(
                    selector,
                    agency.strip(),
                    [
                        number.get_text(strip=True).removesuffix(",")
                        for number in declaration.select(":scope > .fundingNumber")
                    ],
                    [],
                    declaration.get_text(" ", strip=True),
                    selector,
                )
            )
            continue
        append_statement(
            role,
            declaration,
            source_url=source_url,
            contributions=contributions,
            funding=funding,
        )
    return sections, byline_payload(
        authors, affiliations, notes, contributions, funding
    )


def include_details(metadata: dict, root: Tag) -> None:
    """Preserve dated milestones and the typeset terms in Wiley's article panel."""
    from ..extraction.rich_text import read_inline
    from ..models.segments import Link, inline_text
    from ..publication_dates import normalize_publication_dates, publication_date

    info = root.select_one("#pane-pcw-details > .info-tab-wrapper")
    if not info:
        return
    dates = list(metadata.get("publication_dates") or ())
    for label in info.select("section.publication-history > ul > li > label"):
        key = label.get_text(strip=True).rstrip(":")
        value = " ".join(s.get_text(strip=True) for s in label.next_siblings).strip()
        dates.extend(
            publication_date(
                "_".join(key.lower().split()), value, "wiley.publication-history"
            )
        )
    metadata["publication_dates"] = normalize_publication_dates(dates)
    terms = {
        a.get_text(strip=True): inline_text(term.children)
        for a in info.select("section.keywords li > a.badge-type[href]")
        for term in read_inline(a)
        if isinstance(term, Link)
    }
    if terms:
        words = [terms.get(word, word) for word in metadata.get("keywords") or ()]
        metadata["keywords"] = list(dict.fromkeys([*words, *terms.values()]))


def prepare_article_links(soup: Tag, source_url: str) -> None:
    from .atypon_browser_workflow.markdown import (
        prepare_controlled_images,
        prepare_dynamic_links,
    )

    prepare_controlled_images(soup, source_url)
    prepare_dynamic_links(soup, source_url)


def extract_source_markdown(soup, source_url, *, title, metadata, html_text):
    from ..extraction.html.signals import HtmlExtractionFailure
    from ..extraction.markdown_render.sections import (
        BodyEvidence,
        mark_source_selectors,
        render_source_sections,
        source_section_payload,
    )
    from ..quality.html_availability import (
        assess_html_fulltext_availability,
        html_container_evidence,
        require_source_html_fulltext,
    )

    scope = _content_scope(soup)
    if scope is None:
        abstract = soup.select_one(".article-section__abstract")
        scope = abstract.parent if abstract else None
    if scope is None:
        raise HtmlExtractionFailure(
            "article_container_not_found",
            "Wiley article content container was not present.",
        )
    container = html_container_evidence(scope)
    has_body = (
        scope.select_one(".article-section__full, [property~=articleBody]") is not None
        or "article-section__full" in scope.get("class", ())
        or "article-section__content" in scope.get("class", ())
    )
    availability_dom = BeautifulSoup("", choose_parser())
    availability_dom.append(deepcopy(scope))
    mark_source_selectors(scope)
    # In the flat article-section__content template the leading abstract
    # and the article body share a parent. Only its first heading starts it.
    if "article-section__content" in scope.get("class", ()):
        first = scope.find(recursive=False)
        if (
            first
            and first.name == "h2"
            and first.get_text(strip=True).casefold() == "abstract"
        ):
            block = Tag(
                name="section",
                attrs={
                    "data-paper-fetch-section-kind": "abstract",
                    "data-paper-fetch-source": first["data-paper-fetch-source"],
                },
            )
            first.insert_before(block)
            for sibling in list(block.next_siblings):
                if (
                    isinstance(sibling, Tag)
                    and sibling is not first
                    and sibling.name in {"h1", "h2"}
                ):
                    break
                block.append(sibling.extract())
    # The hanging list prints its own bullet before each abstract paragraph.
    for marker in scope.select(
        "section.article-section__abstract > .article-section__content "
        "> ul.rlist.hanging > li > span.number:first-child:has(+ p)"
    ):
        if not marker.find(True) and marker.get_text(strip=True) == "•":
            marker.decompose()
    for abstract in scope.select("section.article-section__abstract[lang]"):
        for code in abstract.select(":scope > h2 + a.lang[data-lang-of]:not([href])"):
            if (
                code.get_text(strip=True)
                == code["data-lang-of"]
                == code.get("hreflang")
                == abstract["lang"]
            ):
                code.decompose()
        for switch in abstract.select(
            ":scope > .lang-container > a.lang[data-lang-of][href]"
        ):
            location, target = urllib.parse.urldefrag(switch["href"])
            if not target or location not in {"", source_url}:
                continue
            peer = abstract.parent.find(
                "section",
                id=target,
                class_="article-section__abstract",
                recursive=False,
            )
            if (
                peer
                and peer.get("lang") == switch.get("hreflang") == switch["data-lang-of"]
            ):
                switch.decompose()
    for link in scope.select("a[href]"):
        if not link["href"].startswith("javascript:"):
            link["href"] = urllib.parse.urljoin(source_url, link["href"])
    document_title = scope.find("h1", recursive=False)
    if (
        scope.name == "article"
        and document_title
        and normalize_text(document_title.get_text(" ", strip=True)) == title
    ):
        document_title.decompose()
    references = _take_references(scope, source_url)
    for control in scope.select(
        "[data-pb-dropzone='citedBy-dropzone'], "
        "figcaption .figure-extra a.open-figure-link, figcaption .figure-extra a.ppt-figure-link, "
        f":is({_SUPPORTING_SCOPE}) .support-info__table-wrapper > .disclaimer_text, "
        ".article-section__references .accordion__control[data-references] > .section__title, "
        ".article-section__references .accordion__control[data-references] > i.icon-section_arrow_d"
    ):
        control.decompose()

    for region in scope.select(_SUPPORTING_SCOPE):
        if not region.find_parent(
            attrs={"data-paper-fetch-section-kind": "supplementary"}
        ):
            region["data-paper-fetch-section-kind"] = "supplementary"
    for selector, kind in (
        (".article-section__abstract, [role=doc-abstract]", "abstract"),
        (".article-section__references, .noteList-container", "back_matter"),
    ):
        for region in scope.select(selector):
            region["data-paper-fetch-section-kind"] = kind
    declarations: list[tuple[str, Tag]] = []
    for section in scope.select(
        ".article-section__content, .article-section__sub-content"
    ):
        title_node = section.find(HEADING_TAG_PATTERN, recursive=False)
        if re.fullmatch(r".+-app-\d+", section.get("id", "")):
            section["data-paper-fetch-section-kind"] = "back_matter"
        elif title_node and "article-section__title" in title_node.get("class", ()):
            heading = " ".join(title_node.stripped_strings).casefold()
            if heading in {"author contributions", "funding information"}:
                role = (
                    "contribution" if heading == "author contributions" else "funding"
                )
                declarations.extend(
                    (role, p) for p in section.find_all("p", recursive=False)
                )
            if heading in {
                "data availability",
                "data availability statement",
                "code availability",
            }:
                section["data-paper-fetch-section-kind"] = (
                    "code_availability"
                    if heading.startswith("code")
                    else "data_availability"
                )
            elif heading in {
                "acknowledgments",
                "acknowledgements",
                "author contributions",
                "funding information",
                "conflict of interest",
                "conflict of interest statement",
                "ethics statement",
            }:
                section["data-paper-fetch-section-kind"] = "back_matter"

    _prepare_source_objects(scope, source_url)
    owner = scope.find_parent("article") or scope
    info = owner.select_one("#pane-pcw-details > .info-tab-wrapper")
    panels = (
        info.select(":scope > section.details, :scope > section.research-funding")
        if info
        else []
    )
    for panel in panels:
        panel["data-paper-fetch-section-kind"] = "back_matter"
        if "research-funding" in panel.get("class", ()):
            declarations.extend(
                ("panel_funding", node) for node in panel.select(":scope > ul > li")
            )
        for widget in panel.select("ul.cross-mark [data-target=crossmark]"):
            widget.decompose()
        # CHORUS decorates the link to this article's author manuscript.
        # Preserve the link, without registering its badge as a paper figure.
        for link in panel.select(
            ":scope.details > ul.cross-mark > li > div.manuscript > "
            "img.manuscript-img[src^='/products/pericles/releasedAssets/images/chorus-badge-']"
            "[src$='.svg']:not([alt], [title], [aria-label], [aria-labelledby]) + a[href]"
        ):
            doi = (metadata or {}).get("doi")
            target = urllib.parse.urljoin(source_url, link["href"])
            if (
                doi
                and link.get_text(strip=True)
                and target.casefold()
                == urllib.parse.urljoin(source_url, f"/doi/am-pdf/{doi}").casefold()
            ):
                link.find_previous_sibling().decompose()
    evidence: list[BodyEvidence] = []
    sections = render_source_sections(scope, source_url=source_url, evidence=evidence)
    cards, byline = _author_card_sections(owner, source_url, declarations)
    sections[:0] = cards
    for panel in panels:
        if not any(parent is scope for parent in panel.parents):
            # The info tab is outside the article's last section. Its own
            # headings start at h3, independent of an appendix or references.
            for entry in render_source_sections(panel, source_url=source_url):
                entry.level = max(2, entry.level - 1)
                sections.append(entry)
    markdown, payload = source_section_payload(sections, title=title)
    quality_metadata = dict(metadata or {})
    if payload["abstract_text"]:
        quality_metadata["abstract"] = payload["abstract_text"]
    diagnostics = assess_html_fulltext_availability(
        markdown,
        quality_metadata,
        provider="wiley",
        html_text=html_text,
        structure_dom=availability_dom,
        final_url=source_url,
        title=title,
        container_evidence=container,
        container_tag=scope.name,
        confirmed_body_sections=evidence if has_body else [],
    )
    payload.update(
        container_tag=scope.name,
        container_selector=container.selector,
        container_scope=container.scope,
        container_synthetic=False,
        container_text_length=len(scope.get_text()),
        references=references,
        extracted_authors=extract_authors(html_text),
        attribution=byline,
        abstract_text=quality_metadata.get("abstract"),
        availability_diagnostics=diagnostics.to_dict(),
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload
