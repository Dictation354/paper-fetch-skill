"""The Innovation's DOI landing page and same-origin full-text HTML response."""

import re
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any
from urllib.parse import quote, urljoin

from bs4 import BeautifulSoup

from ..config import build_publisher_user_agent, resolve_asset_download_concurrency
from ..extraction.attachment_ledger import material_section_role
from ..extraction.html import decode_html, merge_html_metadata, parse_html_metadata
from ..extraction.html._metadata import include_licenses
from ..extraction.html.assets import (
    FIGURE_KIND,
    SUPPLEMENTARY_KIND,
    AssetDownloadOptions,
    download_assets,
    split_body_and_supplementary_assets,
)
from ..extraction.html.assets.supplementary import attachment_assets
from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.object_links import prepare_retained_object_links
from ..extraction.html.parsing import choose_parser
from ..extraction.html.provider_rules import ProviderHtmlRules
from ..extraction.html.shared import source_selector
from ..extraction.markdown_render.sections import (
    BodyEvidence,
    render_source_sections,
)
from ..extraction.references import reference_entry
from ..extraction.rich_text import read_blocks, read_inline, source_ref
from ..extraction.source_ledger import Resource, editable_html, mark_paths
from ..extraction.source_objects import prepare_table
from ..formula.validation import capture_formula_diagnostics
from ..http import HttpRequestPolicy, HttpTransport, RequestFailure
from ..http.json_payload import decode_json_object_response
from ..http.provider_policy import provider_request_policy
from ..models.attribution import AffiliationRecord, AuthorNoteRecord, AuthorRecord
from ..models.builders import article_from_markdown
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..models.render import render_provider_preview
from ..models.schema import Section, SemanticLosses
from ..models.segments import Paragraph, Text, inline_text
from ..publisher_identity import normalize_doi
from ..quality.access_boundary import (
    CONFIRMED_PAYWALL,
    paywall_failure,
    raise_for_paywall,
)
from ..quality.html_availability import assess_html_fulltext_availability
from ..reason_codes import IDENTITY_MISMATCH, NO_RESULT, OK, READY
from ..tracing import fulltext_event
from ..utils import combine_asset_results
from ._attribution import byline_payload
from ._definitions import PROVIDER_DEFINITIONS
from ._payloads import build_provider_payload
from ._reference_doi import reference_doi
from ._registry import ProviderBundle
from .base import (
    ProviderClient,
    ProviderFailure,
    ProviderStatusResult,
    build_provider_status_check,
    map_request_failure,
)

_DEFINITION = PROVIDER_DEFINITIONS["innovation"]
_HOST = "www.the-innovation.org"


def _byline(page):
    affiliations = []
    addresses = {}
    for row in page.select("ul.addresswrap > li.article-author-address"):
        label = row.span.get_text(strip=True)
        key = source_selector(row)
        addresses[label.rstrip(".")] = key
        affiliations.append(
            AffiliationRecord(key, label, row.p.get_text(" ", strip=True), key)
        )

    authors: list[AuthorRecord] = []
    contacts = {}
    note_markers: dict[str, list[AuthorRecord]] = {}
    for name in page.select('ul.article-author > li > a[type="authors.authorNameEn"]'):
        card = name.parent
        key = source_selector(card)
        author = AuthorRecord(
            key, name.get_text(" ", strip=True), len(authors), source_selector=key
        )
        for marker in card.select("sup.authorTag .com-num[data-tagval]"):
            for ref in marker["data-tagval"].split(","):
                ref = ref.strip()
                if ref in addresses:
                    author.affiliation_ids.append(addresses[ref])
                elif ref:
                    note_markers.setdefault(ref, []).append(author)
        authors.append(author)
        if email := card.select_one("sup.authorTag a.com-mail[href]"):
            author.corresponding = True
            contacts[key] = email["href"]

    notes = []
    for row in page.select("ul.about-author1 > li:has(> p, a[href^='mailto:'])"):
        key = source_selector(row)
        links = [anchor["href"] for anchor in row.select("a[href]")]
        text = row.get_text(" ", strip=True)
        if row.select_one("a[href^='mailto:']"):
            # The mail links, unlike the parenthetical initials, are explicit.
            role = "correspondence"
            owners = [a for a in authors if contacts.get(a.author_id) in links]
        else:
            role = "author_note"
            marker = row.select_one(":scope > p > sup:first-child")
            label = marker.get_text(strip=True) if marker else ""
            owners = note_markers.get(label, [])
            if len(owners) > 1 and text == f"{label} These authors contributed equally":
                for owner in owners:
                    owner.equal_contribution = True
        for owner in owners:
            owner.note_ids.append(key)
        notes.append(
            AuthorNoteRecord(key, role, [a.author_id for a in owners], text, links, key)
        )
    return byline_payload(authors, affiliations, notes)


def _landing_metadata(html, page, url, doi, metadata):
    fields = parse_html_metadata(html, url, original=page)
    fields["authors"] = fields["raw_meta"].get("dc.creator") or fields["authors"]
    abstract = page.select_one("#Abstract .article-abstract")
    if abstract:
        fields["abstract"] = abstract.get_text(" ", strip=True)
    terms = [
        term.get_text(" ", strip=True)
        for term in page.select(
            '#Abstract > ul.article-keyword > li > a[type="keywords.keywordEn"]'
        )
    ]
    # Both citation_keywords (one string) and keywords (individual terms)
    # can duplicate the same ordered list shown beside the abstract.
    if terms and fields["keywords"] == [", ".join(terms), *dict.fromkeys(terms)]:
        fields["keywords"] = fields["keywords"][1:]
    merged: dict[str, Any] = dict(merge_html_metadata(metadata, fields))
    merged["doi"] = doi
    merged["title"] = fields["title"] or merged["title"]
    merged["authors"] = fields["authors"] or merged["authors"]
    merged.update(_byline(page))
    include_licenses(merged, page, fields["raw_meta"], "innovation")
    merged["landing_page_url"] = url
    return merged


def _read_landing(page, url, merged):
    mark_paths(page)
    references = []
    for entry in page.select("#References .reference-tab tr.document-box td.td2"):
        crossref = entry.select_one(".ref-btn a[href^='https://doi.org/']")
        raw_doi = str(crossref["href"]) if crossref else None
        for controls in entry.select(".ref-btn"):
            controls.decompose()
        label = entry.find_previous_sibling("td", class_="td1")
        location = source_ref(entry, "reference", "landing.html")
        references.append(
            reference_entry(
                read_blocks(entry, location, source_url=url),
                source=location,
                label=label.get_text(strip=True) if label else "",
                raw_identifier=raw_doi,
                doi=reference_doi(raw_doi or entry.get_text()),
            )
        )
    merged["references"] = references
    front: list[Section] = []
    for panel in page.select("#graphicalAbstractInfoEn, #summaryInfo, #Abstract"):
        kind = "front_matter"
        if panel["id"] == "Abstract":
            kind = "abstract"
            content = panel.select_one(".article-abstract")
        elif panel["id"] == "summaryInfo":
            # The single outer li holds a bullet list with one paragraph per item.
            content = panel.select_one("ol > li:has(> list[list-type=bullet])")
        else:
            content = panel.select_one(
                ".graphicalAbstractBorder:has(> img.figure_img[src])"
            )
            if content and (buttons := content.select_one(":scope > .figure_button")):
                buttons.decompose()
        if not content:
            continue
        title = panel.select_one(":scope > h3.navTitle")
        heading = (
            read_inline(
                title, source_ref(title, "heading", "landing.html"), source_url=url
            )
            if title
            else ()
        )
        ref = source_ref(content, kind, "landing.html")
        section = Section(
            inline_text(heading)
            if title
            else ("Abstract" if kind == "abstract" else ""),
            2,
            kind,
            rich_heading=heading,
            source_selector=f"#{panel['id']}",
            segments=read_blocks(content, ref, source_url=url),
        )
        if kind == "abstract":
            merged["abstract"] = section.text
        front.append(section)
    return front


# MathJax on these pages uses paired dollar delimiters inside a single prose node.
_TEX = re.compile(r"(?<![\\$])\$(?!\$)([^$\n]+?)(?<!\\)\$(?![\w$])")


def _prepare_text_math(body, soup):
    for text in body.find_all(string=_TEX):
        if text.find_parent(["code", "pre", "script", "math", "tex-math"]):
            continue
        path = source_ref(text.parent, "formula").node_path
        end = 0
        for match in _TEX.finditer(text):
            text.insert_before(text[end : match.start()])
            span = soup.new_tag(
                "span", attrs={"class": "inline-formula", "data-paper-fetch-path": path}
            )
            tex = soup.new_tag("tex-math", attrs={"data-paper-fetch-path": path})
            tex.string = match[1].strip()
            span.append(tex)
            text.insert_before(span)
            end = match.end()
        text.replace_with(text[end:])

    # A display occupies a single row, optionally followed by its number.
    # Leave a grid with other content to the ordinary table reader.
    for table in body.select("table.formula"):
        expression = table.select_one(
            ":scope > tr:only-child > td:first-child "
            "> p.disp_formula:only-child > span.inline-formula:only-child"
        )
        number = table.select_one(":scope > tr > td.order-number:last-child")
        if not expression:
            continue
        cells = [expression.get_text(strip=True)]
        if number:
            cells.append(number.get_text(strip=True))
        if (
            len(table.select("td, th")) == len(cells)
            and list(table.stripped_strings) == cells
        ):
            expression["class"] = ["disp-formula"]
            table["data-paper-fetch-layout"] = "equation"


def _equation(row, source_url):
    if row.name != "tr" or row.parent.get("data-paper-fetch-layout") != "equation":
        return None
    expression = row.select_one("p.disp_formula")
    number = row.select_one("td.order-number")
    content = read_inline(expression, source_url=source_url)
    if number:
        content += (
            Text(source_ref(number, "formula_label"), number.get_text(strip=True)),
        )
    return Paragraph(source_ref(row, "equation"), content)


def _extract_body(fragment, url, metadata, page):
    # The publisher inserts these sibling sections into #FullText in source order.
    soup = editable_html(fragment)
    body = soup.new_tag("article", id="FullText")
    region = soup.body or soup
    parent = subsection = None
    for index, section in enumerate(region.find_all("section", recursive=False), 1):
        classes = section.get("class", ())
        if "section2" in classes and parent and parent.get("id") in classes:
            # Both depths share the section2 class and the top-level section ID.
            if subsection and section.select_one(':scope > h5 > .sec-title[level="3"]'):
                subsection.append(section)
            else:
                parent.append(section)
                subsection = (
                    section
                    if section.select_one(':scope > h4 > .sec-title[level="2"]')
                    else None
                )
        else:
            body.append(section)
            parent = section if "section1" in classes else None
            subsection = None
        selector = f"#FullText > section:nth-of-type({index})"
        section["data-paper-fetch-source"] = selector
        container = section
        if section.get("id") == "ack1-a":
            section["data-paper-fetch-section-kind"] = "back_matter"
            # The API places a single list item directly after its section heading.
            if item := section.select_one(
                ":scope > h3 + li:only-of-type, :scope > div:only-child > h3 + li:only-of-type"
            ):
                container = item.parent
                if container is not section:
                    selector += " > div"
                listing = soup.new_tag("ul")
                listing["data-paper-fetch-path"] = container["data-paper-fetch-path"]
                item.wrap(listing)
        heading = container.find(["h3", "h4", "h5"], recursive=False)
        if heading:
            heading["data-paper-fetch-source"] = f"{selector} > {heading.name}"
            heading.name = f"h{int(heading.name[1]) - 1}"
        if not {"section1", "section2"}.intersection(section.get("class", [])):
            section["data-paper-fetch-nonprose"] = "1"

    _prepare_text_math(body, soup)
    targets = {
        str(node["id"]): str(node["id"])
        for node in page.select("#References tr.document-box[id]")
    }
    for table in body.select(".article_table_fullText[ref]"):
        targets[str(table["ref"])] = str(table["ref"])
        table.parent["data-paper-fetch-nonprose"] = "1"
    prepare_retained_object_links(body, url, aliases=targets)
    for controls in body.select(".figure > .figure_button"):
        controls.decompose()
    for table in body.select(".figure.table_new"):
        title = table.select_one(".tableTitle")
        label = title.select_one(".FigText") if title else None
        if label:
            title.insert_before(label.extract())
        if wrapper := table.select_one(".article_table_fullText[ref]"):
            table["id"] = wrapper["ref"]
        prepare_table(
            table, url, label=label, captions=[title] if title else [], notes=[]
        )
    for figure in body.select("div._figclass.figure"):
        figure.name = "figure"
        if marker := figure.select_one(".FigText[id]"):
            figure["data-paper-fetch-reference-targets"] = marker["id"]
        elif (
            len(
                images := figure.select(
                    ".figure_fulltext > a[img_ref] > img.figure_img[id]"
                )
            )
            == 1
            and (identity := images[0]["id"])
            and images[0].parent["img_ref"] == "#Fig-" + identity
            and len(body.find_all(id=identity, limit=2)) == 1
        ):
            # A captionless box can still be the explicit target of a figure link.
            figure["data-paper-fetch-reference-targets"] = identity
        caption = figure.select_one(".figure_caption")
        if caption:
            caption.name = "figcaption"
        for link in figure.select("a[img_ref]"):
            link.unwrap()
    evidence: list[BodyEvidence] = []
    sections = render_source_sections(
        body,
        source_url=url,
        evidence=evidence,
    )
    markdown = render_provider_preview(sections, title=metadata.get("title"))
    availability = assess_html_fulltext_availability(
        markdown,
        metadata,
        provider="innovation",
        confirmed_body_sections=evidence,
        container_tag="article",
        final_url=url,
    ).to_dict()
    return sections, markdown, availability


class InnovationClient(ProviderClient):
    name = "innovation"

    def replay_source(self, bundle, context):
        info = bundle.info
        from bs4 import BeautifulSoup

        from ..extraction.html.parsing import choose_parser

        html = bundle.resources["landing.html"].decode()
        url = info["source_url"]
        page = BeautifulSoup(html, choose_parser())
        metadata = _landing_metadata(html, page, url, info["doi"], bundle.metadata)
        return self._extract_html_payload(
            info["doi"],
            url,
            html,
            bundle.primary.decode(),
            page,
            metadata,
            info["parameters"]["body_url"],
            bundle.resources.get("response.json"),
        )

    def __init__(self, transport: HttpTransport, env: Mapping[str, str]) -> None:
        self.transport = transport
        self.env = env
        self.user_agent = build_publisher_user_agent(env)

    def probe_status(self) -> ProviderStatusResult:
        return ProviderStatusResult(
            provider=self.name,
            status=READY,
            available=True,
            official_provider=_DEFINITION.catalog.official,
            checks=[
                build_provider_status_check(
                    "local_requirements",
                    OK,
                    f"{_DEFINITION.catalog.display_name} has no local provider requirements.",
                )
            ],
        )

    def fetch_raw_fulltext(self, doi, metadata, *, context=None):
        doi = normalize_doi(doi)
        if not doi.startswith(_DEFINITION.catalog.doi_prefixes):
            raise ProviderFailure(NO_RESULT, "No Innovation HTML route for this DOI.")
        url = f"https://{_HOST}/article/doi/{quote(doi, safe='/')}"
        policy = provider_request_policy(
            self.name,
            "official_html",
            base=HttpRequestPolicy(allowed_hosts=(_HOST,), follow_redirects=False),
        )
        headers = {"User-Agent": self.user_agent}
        try:
            landing = self.transport.request(
                "GET", url, headers=headers, request_policy=policy
            )
            html = decode_html(
                landing["body"], content_type=landing["headers"].get("content-type")
            )
            raise_for_paywall(
                html,
                provider=self.name,
                metadata={**metadata, "doi": doi},
                source_url=url,
                context=context,
            )
            page = BeautifulSoup(html, choose_parser())
            identity = page.select_one("#articleDoi[value]")
            if identity is None or normalize_doi(str(identity["value"])) != doi:
                raise ProviderFailure(
                    IDENTITY_MISMATCH,
                    "Innovation landing DOI differs from the requested DOI.",
                )
            article_id = page.select_one("#articleId[value]")
            if (
                not article_id
                or not article_id["value"]
                or page.select_one("#FullText") is None
            ):
                raise ProviderFailure(
                    NO_RESULT, "Innovation landing page has no full-text entry."
                )
            merged = _landing_metadata(html, page, url, doi, metadata)
            endpoint = urljoin(url, "/data/article/html-content")
            response = self.transport.request(
                "POST",
                endpoint,
                query={"articleId": str(article_id["value"])},
                headers={**headers, "Referer": url},
                request_policy=policy,
            )
            payload = decode_json_object_response(
                response, label="Innovation full text"
            )
        except RequestFailure as exc:
            raise map_request_failure(
                exc, provider=self.name, stage="fulltext"
            ) from exc
        if payload.get("access") is False:
            raise paywall_failure(
                {
                    CONFIRMED_PAYWALL: {
                        "confirmed": True,
                        "provider": self.name,
                        "source_url": url,
                        "doi": doi,
                        "basis": "access=false",
                        "identity": "articleDoi",
                    },
                    "accepted": False,
                    "reason": "publisher_paywall",
                    "content_kind": "abstract_only"
                    if merged.get("abstract")
                    else "metadata_only",
                    "blocking_fallback_signals": ["publisher_paywall"],
                    "received_metadata": merged,
                }
            )
        fragment = payload.get("htmlContent")
        if not isinstance(fragment, str):
            fragment = ""
        raise_for_paywall(
            fragment,
            provider=self.name,
            metadata=merged,
            source_url=url,
            context=context,
        )
        return self._extract_html_payload(
            doi, url, html, fragment, page, merged, response["url"], response["body"]
        )

    fetch_image_source = fetch_raw_fulltext

    def _extract_html_payload(
        self, doi, url, html, fragment, page, merged, body_url, original_response
    ):
        from ..source_snapshot import SourceInputs

        inputs = SourceInputs(
            primary=fragment.encode(),
            resources={"landing.html": html.encode()},
            parameters={"body_url": body_url},
        )
        sources = inputs.sources
        sources.add(Resource("primary", "html", fragment.encode(), url))
        sources.add(
            Resource(
                "landing.html",
                "html",
                html.encode(),
                url,
                sources.request("landing.html", url),
            ),
            root=page,
        )
        if original_response is not None:
            inputs.resources["response.json"] = original_response
            parent = None
            if trigger := page.select_one("#FullText"):
                parent = sources.request(
                    "response.json",
                    body_url,
                    origin="landing.html",
                    path=source_ref(trigger, "request").node_path,
                )
            sources.add(
                Resource("response.json", "json", original_response, body_url, parent)
            )
        with sources.extract(self.name, doi, "official_html") as registry:
            registry.declare(
                attachment_assets(sources.attachments["landing.html"], url)
            )
            front = _read_landing(deepcopy(page), url, merged)
            sections, markdown, availability = _extract_body(
                fragment, url, merged, page
            )
            losses = SemanticLosses()
            capture_formula_diagnostics(losses, count_fallbacks=True)
        return build_provider_payload(
            provider=self.name,
            route_kind="html",
            route_name="official_html",
            source_url=url,
            content_type="text/html",
            body=fragment.encode(),
            source_inputs=inputs,
            markdown_text=markdown,
            body_sections=[*front, *sections] if sections else [],
            extracted_assets=sources.ordered_asset_rows(front_matter="landing.html"),
            merged_metadata=merged,
            diagnostics={
                "response_doi": doi,
                "body_response_url": body_url,
                "availability_diagnostics": availability,
                "semantic_losses": asdict(losses),
            },
            trace_events=[
                fulltext_event(
                    self.name,
                    "ok" if availability["accepted"] else "fail",
                    route="html",
                )
            ],
        )

    def to_article_model(
        self,
        metadata,
        raw_payload,
        *,
        downloaded_assets=None,
        asset_failures=None,
        context=None,
    ):
        content = raw_payload.content
        merged = content.merged_metadata or metadata
        availability = content.diagnostics["availability_diagnostics"]
        return article_from_markdown(
            source="innovation_html",
            doi=merged["doi"],
            metadata=merged,
            markdown_text=content.markdown_text or "",
            body_sections=content.body_sections,
            semantic_losses=content.diagnostics["semantic_losses"],
            registry=content.source_inputs.sources.registry,
            asset_profile=context.download_profile if context else None,
            asset_failures=asset_failures,
            assets=[*content.extracted_assets, *(downloaded_assets or ())],
            warnings=raw_payload.warnings,
            trace=raw_payload.trace,
            availability_diagnostics=availability,
            quality_flags=[]
            if availability["accepted"]
            else [QUALITY_FLAG_RETAINED_SOURCE_SECTIONS],
        )

    def supplementary_landing_url(self, doi, metadata):
        return f"https://{_HOST}/article/doi/{quote(normalize_doi(doi), safe='/')}"

    def download_related_assets(
        self,
        doi,
        metadata,
        raw_payload,
        output_dir,
        *,
        asset_profile="all",
        context=None,
    ):
        body, materials = split_body_and_supplementary_assets(
            raw_payload.content.extracted_assets, asset_profile=asset_profile
        )
        figures = download_assets(
            FIGURE_KIND,
            self.transport,
            article_id=doi,
            assets=[row for row in body if not row.get("no_binary_required")],
            output_dir=output_dir,
            user_agent=self.user_agent,
            asset_profile=asset_profile,
            options=AssetDownloadOptions(
                provider_name=self.name,
                asset_download_concurrency=resolve_asset_download_concurrency(self.env),
                runtime_context=context,
                fetch_policy="direct_then_browser",
            ),
        )
        files = download_assets(
            replace(SUPPLEMENTARY_KIND, response_filename=_export_filename),
            self.transport,
            article_id=doi,
            assets=materials,
            output_dir=output_dir,
            user_agent=self.user_agent,
            asset_profile=asset_profile,
            options=AssetDownloadOptions(
                headers={"Referer": raw_payload.content.source_url},
                allowed_hosts=(_HOST,),
                provider_name=self.name,
                runtime_context=context,
                asset_download_concurrency=resolve_asset_download_concurrency(self.env),
            ),
        )
        return combine_asset_results(figures, files)


def _export_filename(url, content_type, disposition, path):
    from email.message import Message

    from ..extraction.image_payloads import payload_mime_type_from_path

    if (
        not url.startswith(f"https://{_HOST}/data/article/export-supplementary?id=")
        or content_type.split(";")[0] != "multipart/form-data"
    ):
        return None
    # The export endpoint declares a form, but sends a single raw file.
    # Use only the server's attachment name when its suffix matches the bytes.
    message = Message()
    message["Content-Disposition"] = disposition
    name = message.get_filename()
    if (
        message.get_content_disposition() == "attachment"
        and name
        and "/" not in name
        and "\\" not in name
        and {".pdf": "application/pdf", ".zip": "application/zip"}.get(
            Path(name).suffix.lower()
        )
        == payload_mime_type_from_path(path)
    ):
        return name
    return None


def _attachment_target(link, source_url, rule):
    # The publisher's click handler submits this control's data value as
    # the export id. Identical labels and even identical bytes can recur.
    if (
        rule == "innovation.supplementary"
        and source_url.startswith(f"https://{_HOST}/article/doi/")
        and link.get("href") in (None, "", "javascript:void(0);")
        and link.css.match(".right-sup > ul > li > a.download_supplementary")
        and re.fullmatch(r"[0-9]+", str(link["data"]))
    ):
        return f"https://{_HOST}/data/article/export-supplementary?id={link['data']}"
    return None


def _material_fields(entry, asset):
    if entry.rule == "innovation.supplementary" and entry.control.get("href") in (
        None,
        "",
        "javascript:void(0);",
    ):
        asset.update(
            url=entry.targets[0],
            source_href="",
            heading=entry.control.parent.select_one(".sup-mark").get_text(
                " ", strip=True
            ),
        )


def _attachment_role(link, source_url):
    row = link.find_parent("li")
    if (
        "download_supplementary" in link.get("class", ())
        and link.get("data")
        and row
        and row.select_one(".sup-mark")
    ):
        # Discovery and verified export controls have separate scopes.
        return "attachment", "innovation.supplementary"
    return material_section_role(link, source_url)


PROVIDER_BUNDLE = ProviderBundle(
    snapshot_response="response.json",
    snapshot_parameters=("body_url",),
    catalog=_DEFINITION.catalog,
    client_factory=InnovationClient,
    attachment_role=_attachment_role,
    attachment_target=_attachment_target,
    material_fields=_material_fields,
    html_equation=_equation,
    html_rules=ProviderHtmlRules(
        name=_DEFINITION.rules_name,
        license_scope=".articleEn > .articleType > .op-color",
        prefer_stated_license=True,
        availability=AvailabilityPolicy(
            paywall_body_selector="#FullText",
        ),
    ),
)
