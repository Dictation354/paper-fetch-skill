"""The Innovation's DOI landing page and same-origin full-text HTML response."""

import re
from collections.abc import Mapping
from urllib.parse import quote, urljoin

from bs4 import BeautifulSoup

from ..config import build_publisher_user_agent, resolve_asset_download_concurrency
from ..extraction.html import decode_html, merge_html_metadata, parse_html_metadata
from ..extraction.html.assets import (
    FIGURE_KIND,
    AssetDownloadOptions,
    download_assets,
    merge_extracted_and_downloaded_assets,
)
from ..extraction.html.assets.assembly import (
    extract_scoped_html_assets as assemble_assets,
)
from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.object_links import prepare_retained_object_links
from ..extraction.html.parsing import choose_parser
from ..extraction.html.provider_rules import ProviderHtmlRules
from ..extraction.html.shared import ordered_image_scope
from ..extraction.markdown_render.sections import (
    render_retained_text_from_html,
    render_source_sections,
    render_source_table_cell,
    source_section_markdown,
)
from ..http import HttpRequestPolicy, HttpTransport, RequestFailure
from ..http.json_payload import decode_json_object_response
from ..http.provider_policy import provider_request_policy
from ..markdown.math import render_inline_latex_markdown
from ..metadata.types import ReferenceMetadata
from ..models.builders import article_from_markdown
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..models.schema import Section
from ..publisher_identity import normalize_doi
from ..quality.access_boundary import (
    CONFIRMED_PAYWALL,
    paywall_failure,
    raise_for_paywall,
)
from ..quality.html_availability import assess_html_fulltext_availability
from ..reason_codes import IDENTITY_MISMATCH, NO_RESULT, OK, READY
from ..tracing import fulltext_event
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


def _landing_metadata(html, page, url, doi, metadata):
    fields = parse_html_metadata(html, url)
    fields["authors"] = fields["raw_meta"].get("dc.creator") or fields["authors"]
    abstract = page.select_one("#Abstract .article-abstract")
    if abstract:
        fields["abstract"] = render_retained_text_from_html(abstract, source_url=url)
    merged = merge_html_metadata(metadata, fields)
    merged["doi"] = doi
    merged["title"] = fields["title"] or merged["title"]
    merged["authors"] = fields["authors"] or merged["authors"]
    merged["landing_page_url"] = url
    references: list[ReferenceMetadata] = []
    for entry in page.select("#References .reference-tab tr.document-box td.td2"):
        crossref = entry.select_one(".ref-btn a[href^='https://doi.org/']")
        doi = reference_doi(str(crossref["href"])) if crossref else None
        for controls in entry.select(".ref-btn"):
            controls.decompose()
        raw = render_retained_text_from_html(entry, source_url=url)
        label = entry.find_previous_sibling("td", class_="td1")
        references.append(
            {
                "raw": f"{label.get_text(strip=True)} {raw}" if label else raw,
                "doi": doi or reference_doi(raw),
            }
        )
    merged["references"] = references
    return merged


# MathJax on these pages uses paired dollar delimiters inside a single prose node.
_TEX = re.compile(r"(?<![\\$])\$(?!\$)([^$\n]+?)(?<!\\)\$(?![\w$])")


def _prepare_text_math(body, soup):
    for text in body.find_all(string=_TEX):
        end = 0
        for match in _TEX.finditer(text):
            text.insert_before(text[end : match.start()])
            span = soup.new_tag("span", attrs={"data-paper-fetch-markdown": "1"})
            span.string = render_inline_latex_markdown(match[1].strip())
            text.insert_before(span)
            end = match.end()
        text.replace_with(text[end:])


def _extract_body(fragment, url, metadata, page):
    # The publisher inserts these sibling sections into #FullText in source order.
    soup = BeautifulSoup(fragment, choose_parser())
    body = soup.new_tag("article", id="FullText")
    region = soup.body or soup
    for index, section in enumerate(region.find_all("section", recursive=False), 1):
        body.append(section)
        selector = f"#FullText > section:nth-of-type({index})"
        section["data-paper-fetch-source"] = selector
        heading = section.find(["h3", "h4"], recursive=False)
        if heading:
            heading["data-paper-fetch-source"] = f"{selector} > {heading.name}"
            heading.name = f"h{int(heading.name[1]) - 1}"
        if not {"section1", "section2"}.intersection(section.get("class", [])):
            section["data-paper-fetch-nonprose"] = "1"
        if section.get("id") == "ack1-a":
            section["data-paper-fetch-section-kind"] = "back_matter"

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
    for figure in body.select("div._figclass.figure"):
        figure.name = "figure"
        caption = figure.select_one(".figure_caption")
        if caption:
            caption.name = "figcaption"
        for link in figure.select("a[img_ref]"):
            link.unwrap()
    for image in body.select("img[src]"):
        image["src"] = urljoin(url, str(image["src"]))
    assets = assemble_assets(
        ordered_image_scope(str(body)),
        url,
        asset_profile="body",
    )
    evidence: list[Section] = []
    sections = render_source_sections(
        body,
        source_url=url,
        evidence=evidence,
        render_table_cell=render_source_table_cell,
    )
    markdown = source_section_markdown(sections, title=metadata.get("title"))
    availability = assess_html_fulltext_availability(
        markdown,
        metadata,
        provider="innovation",
        confirmed_body_sections=evidence,
        container_tag="article",
        final_url=url,
    ).to_dict()
    return sections, markdown, availability, assets


class InnovationClient(ProviderClient):
    name = "innovation"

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
            doi, url, html, fragment, page, merged, response["url"]
        )

    def _extract_html_payload(self, doi, url, html, fragment, page, merged, body_url):
        from ..source_snapshot import SourceInputs

        sections, markdown, availability, assets = _extract_body(
            fragment, url, merged, page
        )
        return build_provider_payload(
            provider=self.name,
            route_kind="html",
            route_name="official_html",
            source_url=url,
            content_type="text/html",
            body=fragment.encode(),
            source_inputs=SourceInputs(
                resources={"landing.html": html.encode()},
                parameters={"body_url": body_url},
            ),
            markdown_text=markdown,
            body_sections=sections,
            extracted_assets=assets,
            merged_metadata=merged,
            diagnostics={
                "response_doi": doi,
                "body_response_url": body_url,
                "availability_diagnostics": availability,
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
            assets=merge_extracted_and_downloaded_assets(
                content.extracted_assets, downloaded_assets
            ),
            warnings=raw_payload.warnings,
            trace=raw_payload.trace,
            availability_diagnostics=availability,
            quality_flags=[]
            if availability["accepted"]
            else [QUALITY_FLAG_RETAINED_SOURCE_SECTIONS],
        )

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
        return download_assets(
            FIGURE_KIND,
            self.transport,
            article_id=doi,
            assets=raw_payload.content.extracted_assets,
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


PROVIDER_BUNDLE = ProviderBundle(
    catalog=_DEFINITION.catalog,
    client_factory=InnovationClient,
    html_rules=ProviderHtmlRules(
        name=_DEFINITION.rules_name,
        availability=AvailabilityPolicy(
            paywall_body_selector="#FullText",
        ),
    ),
)
