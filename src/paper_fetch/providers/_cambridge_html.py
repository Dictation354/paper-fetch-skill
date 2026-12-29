"""Cambridge Core journal article markup and attached material."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import parse_qs, unquote, urldefrag, urljoin, urlsplit

from bs4 import BeautifulSoup

from ..extraction.html._metadata import parse_html_metadata, raw_html_meta_values
from ..extraction.html.object_links import prepare_retained_object_links
from ..extraction.html.parsing import choose_parser
from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.markdown_render.sections import (
    mark_source_selectors,
    render_retained_text_from_html,
    render_source_sections,
    source_section_payload,
    source_selector,
)
from ..formula.convert import normalize_latex
from ..formula.validation import formula_document, select_formula_latex
from ..markdown.images import render_markdown_image
from ..markdown.math import render_inline_latex_markdown
from ..models.schema import AssetProfile, Section
from ..publisher_identity import DOI_PATTERN, SICI_DOI_PATTERN, normalize_doi
from ..quality.html_availability import (
    assess_html_fulltext_availability,
    require_source_html_fulltext,
)
from ..reason_codes import IDENTITY_MISMATCH
from ._definitions import PROVIDER_DEFINITIONS
from ._html_references import _reference_doi, _reference_year

_HOSTS = PROVIDER_DEFINITIONS["cambridge"].catalog.domains
_ARTICLE = "#content-container .article:is(.NLM, .JATS)"
BODY = f"{_ARTICLE} > .body"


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


def extract_supplementary(html_text: str, source_url: str) -> list[dict[str, Any]]:
    return _supplements(BeautifulSoup(html_text, choose_parser()), source_url)


def _supplements(soup: BeautifulSoup, source_url: str) -> list[dict[str, Any]]:
    if not _article_id(source_url):
        return []
    assets = []
    for row in soup.select("#supplementary-materials-tab .materials-table__item"):
        link = row.select_one("a.materials-table__row__download-button[href]")
        if link is None:
            continue
        url = urljoin(source_url, str(link["href"]))
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or parts.netloc != "static.cambridge.org"
            or not re.fullmatch(
                r"/content/id/urn:cambridge.org:id:article:([^/]+)/resource/name/\1sup[^/]+",
                unquote(parts.path),
            )
        ):
            continue
        title = row.select_one(".materials-table__row__title")
        description = row.select_one(".materials-table__row__description")
        assets.append(
            dict(
                kind="supplementary",
                heading=title.get_text(" ", strip=True) if title else "",
                caption=description.get_text(" ", strip=True) if description else "",
                url=url,
                source_href=str(link["href"]),
                source_page_url=source_url,
                section="supplementary",
                anchor_key=source_selector(link),
            )
        )
    return assets


@formula_document
def extract_assets(
    html_text: str, source_url: str, *, asset_profile: AssetProfile
) -> list[dict[str, Any]]:
    soup = _prepare_article(html_text, source_url)
    assets = _images(soup, source_url)
    if asset_profile == "all":
        assets.extend(_supplements(soup, source_url))
    return assets


@formula_document(new_document=True)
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
    soup = _prepare_article(html_text, final_url)
    return _render_article(soup, html_text, final_url, parsed, metadata)


def restore_tex(
    html: str, *, response: Any, page: Any, source_url: str, doi: str, deadline: float
) -> str:
    """Hydration can discard the TeX beside each alternative graphic."""
    from playwright.sync_api import Error as PlaywrightError

    from .browser_runtime.navigation import call_browser_operation

    if (
        "mathjax-alternative" not in html
        or not _article_id(source_url)
        or urldefrag(getattr(response, "url", ""))[0] != urldefrag(source_url)[0]
        or response.request.frame is not page.main_frame
        or not response.request.is_navigation_request()
        or not _matches(parse_html_metadata(html, source_url), doi)
    ):
        return html
    try:
        document = call_browser_operation(response, "body", deadline=deadline).decode(
            "utf-8"
        )
    except (PlaywrightError, TimeoutError, UnicodeDecodeError):
        return html
    from ..source_snapshot import browser_inputs

    if inputs := browser_inputs.get():
        if _matches(parse_html_metadata(document, source_url), doi):
            inputs.primary = html.encode()
            inputs.resources["main-document.html"] = document.encode()
    return apply_document_tex(html, document, source_url, doi)


def apply_document_tex(html: str, document: str, source_url: str, doi: str) -> str:
    if not _matches(parse_html_metadata(document, source_url), doi):
        return html

    def alternatives(soup):
        for image in soup.select(".alternatives > img.mathjax-alternative"):
            key = (
                image.get("data-original-image")
                or image.get("data-src")
                or image.get("src")
            )
            if key:
                yield key, image.parent

    original = BeautifulSoup(document, choose_parser())
    formulas = {
        key: tex.get_text()
        for key, group in alternatives(original)
        if (tex := group.select_one(".tex-math"))
    }
    rendered = BeautifulSoup(html, choose_parser())
    for key, group in alternatives(rendered):
        if key in formulas and not group.select_one(".tex-math"):
            tex = rendered.new_tag("span", attrs={"class": "tex-math"})
            tex.string = formulas[key]
            group.append(tex)
    return str(rendered)


def _prepare_formulas(soup: BeautifulSoup) -> None:
    for node in soup.select(
        "span.inline-formula, span.inlineFormula, div.disp-formula"
    ):
        tex = node.select_one(".tex-math")
        if tex is None:
            continue
        latex = normalize_latex(tex.get_text())
        if not latex:
            continue
        display = node.name == "div"
        if display:
            # Cambridge wraps TeX in a standalone environment. Markdown already
            # supplies display delimiters, so retain only the inner math layout.
            match = re.fullmatch(
                r"\\begin\{(equation|align|gather)\}(.*)\\end\{\1\}", latex, re.S
            )
            if match:
                latex = match[2].strip()
                if match[1] != "equation":
                    env = {"align": "aligned", "gather": "gathered"}[match[1]]
                    latex = rf"\begin{{{env}}}{latex}\end{{{env}}}"
            label = node.select_one(":scope > .label")
            if label:
                number = label.get_text(strip=True).removeprefix("(").removesuffix(")")
                latex += rf" \tag{{{number}}}"
        expression = select_formula_latex(
            latex, None, display_mode=display, node_id=str(node.get("id") or "")
        ).final_latex
        node["data-paper-fetch-markdown"] = "true"
        node.string = (
            f"$$\n{expression}\n$$"
            if display
            else render_inline_latex_markdown(expression)
        )


def _images(soup: BeautifulSoup, source_url: str) -> list[dict[str, Any]]:
    assets = []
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
        heading = (
            label.get_text(" ", strip=True)
            if label
            else ("Graphical abstract" if abstract else kind.title())
        )
        caption = "\n\n".join(
            render_retained_text_from_html(p, source_url=source_url)
            for p in owner.select(":scope > .caption > p")
        )
        assets.append(
            dict(
                kind=kind,
                heading=heading,
                caption=caption,
                url=url,
                section="abstract" if abstract else "body",
                anchor_key=source_selector(image),
                render_state="inline",
            )
        )
        owner["data-paper-fetch-nonprose"] = "1"
        replacement = soup.new_tag(
            "span" if abstract else "div", attrs={"data-paper-fetch-markdown": "true"}
        )
        replacement.string = render_markdown_image(kind, heading, url)
        image.replace_with(replacement)
    return assets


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
        doi = doi or _reference_doi(entry)
        for link in entry.select("a.ref-link[aria-label]"):
            link.decompose()
        raw = render_retained_text_from_html(entry, source_url=source_url)
        if raw:
            title = entry.select_one(".article-title")
            records.append(
                dict(
                    raw=raw,
                    doi=doi,
                    year=_reference_year(entry, raw),
                    title=render_retained_text_from_html(title, source_url=source_url)
                    if title
                    else None,
                )
            )
    return records


def _author_details(soup: BeautifulSoup, source_url: str) -> list[Section]:
    orcids = {
        link["data-test-orcid"]: link["href"]
        for link in soup.select(".contributors-details a[data-test-orcid][href]")
    }
    sections = []
    for row in soup.select("#authors-details > .row"):
        title = row.select_one("dt")
        name = title.get_text(" ", strip=True) if title else ""
        orcid = orcids.get(row.get("data-test-author"))
        if orcid:
            name += f" [ORCID]({orcid})"
        for affiliation in row.select("dd > .flex-column > span + span"):
            affiliation.insert_before("; ")
        description = render_retained_text_from_html(
            row.select_one("dd"), source_url=source_url
        )
        if description:
            sections.append(
                Section(
                    "",
                    2,
                    "front_matter",
                    f"{name} {description}".strip(),
                    source_selector(row),
                )
            )
    return sections


def _prepare_article(html_text: str, source_url: str) -> BeautifulSoup:
    soup = BeautifulSoup(html_text, choose_parser())
    prepare_retained_object_links(soup, source_url)
    for control in soup.select(
        "a.xref.bibr > .show-for-sr, .article-abstract .no-content, "
        ".figure-thumb > button.enlarge-image-icon, .abstract-graphical__content button.enlarge-image-icon"
    ):
        control.decompose()
    _prepare_formulas(soup)
    return soup


def _render_article(soup, html_text, source_url, parsed, metadata):
    assets = _images(soup, source_url)
    assets.extend(_supplements(soup, source_url))
    sections = _author_details(soup, source_url)
    evidence: list[Section] = []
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
            section["data-paper-fetch-section-kind"] = (
                "supplementary"
                if section.css.match(".supplementary-material")
                else role
            )
        mark_source_selectors(region)
        sections.extend(
            render_source_sections(
                region, kind=role, source_url=source_url, evidence=evidence
            )
        )
    title = str(parsed.get("title") or metadata.get("title") or "")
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
        extracted_authors=parsed.get("authors") or [],
        keywords=[
            keyword.strip()
            for value in parsed.get("keywords") or []
            for keyword in value.split(";")
            if keyword.strip()
        ],
        references=_references(soup, source_url),
        extracted_assets=assets,
        availability_diagnostics=diagnostics.to_dict(),
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload
