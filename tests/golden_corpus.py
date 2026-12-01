"""Helpers for the offline golden fulltext corpus."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from paper_fetch.extraction.html._metadata import (
    merge_html_metadata,
    parse_html_metadata,
)
from paper_fetch.extraction.html.assets import merge_extracted_and_downloaded_assets
from paper_fetch.extraction.html.parsing import choose_parser
from paper_fetch.extraction.html.semantics import collect_html_section_hints
from paper_fetch.http import HttpTransport
from paper_fetch.models import article_from_markdown
from paper_fetch.providers import (
    _acs_html,
    _aip_html,
    _ams_authors,
    _ams_references,
    _annualreviews_html,
    _arxiv_html,
    _ieee_html,
    _ieee_metadata,
    _iop_html,
    _mdpi_authors,
    _mdpi_dom,
    _oxfordacademic_html,
    _pnas_html,
    _royalsocietypublishing_html,
    _science_html,
    _springer_dom,
    _springer_markdown,
    _tandf_html,
    _wiley_html,
)
from paper_fetch.providers import (
    _atypon_browser_workflow_profiles as atypon_browser_workflow_profiles,
)
from paper_fetch.providers import (
    acs as acs_provider,
)
from paper_fetch.providers import (
    aip as aip_provider,
)
from paper_fetch.providers import (
    ams as ams_provider,
)
from paper_fetch.providers import (
    annualreviews as annualreviews_provider,
)
from paper_fetch.providers import (
    arxiv as arxiv_provider,
)
from paper_fetch.providers import (
    copernicus as copernicus_provider,
)
from paper_fetch.providers import (
    elsevier as elsevier_provider,
)
from paper_fetch.providers import (
    frontiers as frontiers_provider,
)
from paper_fetch.providers import (
    iop as iop_provider,
)
from paper_fetch.providers import (
    mdpi as mdpi_provider,
)
from paper_fetch.providers import (
    plos as plos_provider,
)
from paper_fetch.providers import (
    pnas as pnas_provider,
)
from paper_fetch.providers import (
    royalsocietypublishing as royalsocietypublishing_provider,
)
from paper_fetch.providers import (
    rsc as rsc_provider,
)
from paper_fetch.providers import (
    science as science_provider,
)
from paper_fetch.providers import (
    springer as springer_provider,
)
from paper_fetch.providers import (
    tandf as tandf_provider,
)
from paper_fetch.providers import (
    wiley as wiley_provider,
)
from paper_fetch.providers._article_markdown_jats import parse_jats_xml
from paper_fetch.providers._pdf_common import pdf_fetch_result_from_bytes
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.browser_workflow.asset_download import (
    plan_browser_asset_download,
)
from paper_fetch.providers.ieee import IeeeClient
from paper_fetch.publisher_identity import normalize_doi, validate_extracted_identity
from paper_fetch.quality.html_availability import assess_html_fulltext_availability
from paper_fetch.runtime import RuntimeContext
from paper_fetch.tracing import trace_event
from paper_fetch.utils import normalize_text
from tests.golden_corpus_adapters import (
    GoldenCorpusAdapter,
    ProviderGoldenContract,
    golden_corpus_adapter,
    register_golden_corpus_adapter,
)
from tests.golden_criteria import (
    golden_criteria_asset,
    golden_criteria_dir_for_doi,
    golden_criteria_repo_path,
    golden_criteria_sample_for_doi,
    iter_manifest_samples,
)


@dataclass(frozen=True)
class GoldenCorpusFixture:
    sample_id: str
    sample: dict[str, Any]

    @property
    def provider(self) -> str:
        return str(self.sample["publisher"])

    @property
    def doi(self) -> str:
        return str(self.sample["doi"])

    @property
    def baseline_input(self) -> dict[str, Any]:
        if self.sample.get("captured_source_path"):
            return {}
        return self.sample.get("baseline_input") or {}

    @property
    def title(self) -> str:
        return str(
            self.baseline_input.get("title") or self.sample.get("title") or self.doi
        )

    @property
    def source_url(self) -> str:
        if binding := self.baseline_input:
            return str(binding["source_url"])
        return str(
            self.sample.get("source_url") or self.sample.get("landing_url") or ""
        )

    @property
    def landing_url(self) -> str:
        return str(self.sample.get("landing_url") or self.source_url)

    @property
    def route_kind(self) -> str:
        if binding := self.baseline_input:
            return str(binding["route_kind"])
        return str(self.sample.get("route_kind") or "")

    @property
    def content_type(self) -> str:
        return str(
            self.baseline_input.get("content_type")
            or self.sample.get("content_type")
            or ""
        )

    @property
    def raw_path(self) -> Path:
        if binding := self.baseline_input:
            from tests.paths import REPO_ROOT

            return REPO_ROOT / binding["path"]
        pdf_path = golden_criteria_asset(self.doi, "original.pdf")
        if self.route_kind == "pdf_fallback" and pdf_path.exists():
            return pdf_path
        html_path = golden_criteria_asset(self.doi, "original.html")
        if html_path.exists():
            return html_path
        xml_path = golden_criteria_asset(self.doi, "original.xml")
        if xml_path.exists():
            return xml_path
        article_path = golden_criteria_asset(self.doi, "article.html")
        if article_path.exists():
            return article_path
        if pdf_path.exists():
            return pdf_path
        raise FileNotFoundError(
            f"Golden fixture is missing canonical original.html/original.xml/original.pdf/article.html: {self.doi}"
        )

    @property
    def expected_path(self) -> Path:
        return golden_criteria_asset(self.doi, "expected.json")

    def load_expected(self) -> dict[str, Any]:
        return json.loads(self.expected_path.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class GoldenCorpusReplayRecord:
    """Classify one manifest claim without promoting declarations to replay."""

    sample_id: str
    provider: str
    route_kind: str
    category: str
    reason: str
    fixture: GoldenCorpusFixture | None = None


@dataclass(frozen=True)
class GoldenCorpusReplayInventory:
    records: tuple[GoldenCorpusReplayRecord, ...]

    @property
    def replay_fixtures(self) -> tuple[GoldenCorpusFixture, ...]:
        return tuple(
            record.fixture
            for record in self.records
            if record.category == "real_replay" and record.fixture is not None
        )

    def count(self, category: str) -> int:
        return sum(record.category == category for record in self.records)


def iter_golden_corpus_fixtures() -> tuple[GoldenCorpusFixture, ...]:
    """Return only real, canonical, contracted and locally executable replays."""

    return golden_corpus_replay_inventory().replay_fixtures


def _has_replay_asset(sample: dict[str, Any]) -> bool:
    assets = sample.get("assets") if isinstance(sample.get("assets"), dict) else {}
    if binding := sample.get("baseline_input"):
        return binding["path"] in assets.values()
    return any(
        name in assets
        for name in ("original.html", "original.xml", "original.pdf", "article.html")
    )


def _expected_contract_is_valid(expected: object) -> bool:
    if not isinstance(expected, dict):
        return False
    return (
        isinstance(expected.get("has"), dict)
        and isinstance(expected.get("counts"), dict)
        and expected.get("expected_content_kind") == "fulltext"
    )


def golden_corpus_fixture_for_doi(
    doi: str, *, historical: bool = False
) -> GoldenCorpusFixture:
    sample = golden_criteria_sample_for_doi(doi)
    if historical:
        sample.pop("baseline_input", None)
        if binding := sample.get("historical_baseline_input"):
            sample["baseline_input"] = binding
    if "expected.json" not in sample.get("assets", {}) or not _has_replay_asset(sample):
        raise FileNotFoundError(
            f"Golden corpus fixture is missing expected.json: {doi}"
        )
    return GoldenCorpusFixture(sample_id=str(sample["sample_id"]), sample=sample)


def _base_metadata(fixture: GoldenCorpusFixture) -> dict[str, Any]:
    metadata = {
        "doi": fixture.doi,
        "landing_page_url": fixture.landing_url,
        "authors": [],
        "fulltext_links": [],
        "references": [],
    }
    if fixture.route_kind == "pdf_fallback":
        # Keep PDF replay metadata outside this HTML/XML source-title repair.
        metadata["title"] = fixture.title
        return metadata
    # fixture.title has a DOI display fallback, not bibliographic evidence.
    title = normalize_text(fixture.title)
    if title and normalize_doi(title) != normalize_doi(fixture.doi):
        metadata["title"] = title
    return metadata


def _merge_replay_source_metadata(
    metadata: dict[str, Any], source_metadata: dict[str, Any]
) -> dict[str, Any]:
    identity = validate_extracted_identity(metadata, {}, source_metadata)
    if identity.mismatch:
        raise ValueError(identity.reason)
    return dict(merge_html_metadata(metadata, source_metadata))


def _build_pdf_article(fixture: GoldenCorpusFixture, client_type):
    """Convert captured original bytes through the provider's existing PDF route."""
    metadata = _base_metadata(fixture)
    landing_path = golden_criteria_asset(fixture.doi, "landing.html")
    landing_origin = fixture.sample.get("asset_origins", {}).get(
        "landing.html", fixture.sample.get("origin_kind")
    )
    if landing_path.is_file() and landing_origin != "synthetic":
        metadata = _merge_replay_source_metadata(
            metadata,
            parse_html_metadata(landing_path.read_text(), fixture.landing_url),
        )
    converted = pdf_fetch_result_from_bytes(
        artifact_dir=None,
        source_url=fixture.source_url,
        final_url=fixture.source_url,
        pdf_bytes=fixture.raw_path.read_bytes(),
        expected_identity={"doi": fixture.doi, "title": fixture.title},
    )
    payload = RawFulltextPayload(
        provider=fixture.provider,
        content=ProviderContent(
            route_kind="pdf_fallback",
            source_url=fixture.source_url,
            content_type="application/pdf",
            body=fixture.raw_path.read_bytes(),
            markdown_text=converted.markdown_text,
            merged_metadata=metadata,
            diagnostics={"pdf_fallback": converted.diagnostics},
        ),
        trace=[
            trace_event("fulltext", f"{fixture.provider}_html", "fail"),
            trace_event("fulltext", f"{fixture.provider}_pdf_fallback", "ok"),
        ],
        warnings=[
            f"Full text was extracted from {fixture.provider} PDF fallback after the HTML route was not usable."
        ],
    )
    return client_type(HttpTransport(), {}).to_article_model(metadata, payload)


def _build_elsevier_article(fixture: GoldenCorpusFixture):
    metadata = _base_metadata(fixture)
    body = fixture.raw_path.read_bytes()
    identity = elsevier_provider.extract_elsevier_xml_identity(body)
    metadata = _merge_replay_source_metadata(
        metadata, dict(identity.get("identity_evidence") or {})
    )
    raw_payload = RawFulltextPayload(
        provider="elsevier",
        content=ProviderContent(
            route_kind="xml",
            source_url=fixture.source_url,
            content_type=fixture.content_type or "text/xml",
            body=body,
            merged_metadata=metadata,
        ),
        trace=[trace_event("fulltext", "elsevier_xml", "ok")],
    )
    client = elsevier_provider.ElsevierClient(HttpTransport(), {})
    return client.to_article_model(metadata, raw_payload)


def _build_springer_inline_article(fixture: GoldenCorpusFixture):
    metadata = _base_metadata(fixture)
    html_text = fixture.raw_path.read_text(encoding="utf-8", errors="ignore")
    html_metadata = _springer_dom.parse_html_metadata(html_text, fixture.source_url)
    merged_metadata = _merge_replay_source_metadata(metadata, dict(html_metadata))
    if not merged_metadata.get("doi"):
        merged_metadata["doi"] = fixture.doi
    extraction_payload = _springer_markdown.extract_html_payload(
        html_text,
        title=str(merged_metadata.get("title") or fixture.title),
        source_url=fixture.source_url,
    )
    abstract_sections = list(extraction_payload["abstract_sections"])
    section_hints = list(extraction_payload["section_hints"])
    diagnostics = assess_html_fulltext_availability(
        extraction_payload["markdown_text"],
        merged_metadata,
        provider="springer",
        html_text=html_text,
        title=str(merged_metadata.get("title") or fixture.title),
        final_url=fixture.source_url,
        section_hints=section_hints,
    )
    raw_payload = RawFulltextPayload(
        provider="springer",
        content=ProviderContent(
            route_kind="html",
            source_url=fixture.source_url,
            content_type="text/html",
            body=html_text.encode("utf-8"),
            markdown_text=extraction_payload["markdown_text"],
            body_sections=extraction_payload.get("body_sections"),
            merged_metadata=merged_metadata,
            diagnostics={
                "availability_diagnostics": diagnostics.to_dict(),
                "extraction": {
                    "abstract_text": normalize_text(abstract_sections[0]["text"])
                    if abstract_sections
                    else None,
                    "abstract_sections": abstract_sections,
                    "section_hints": section_hints,
                    "extracted_authors": list(
                        extraction_payload.get("extracted_authors") or []
                    ),
                    "references": list(extraction_payload.get("references") or []),
                },
            },
        ),
        trace=[trace_event("fulltext", "springer_html", "ok")],
    )
    client = springer_provider.SpringerClient(HttpTransport(), {})
    return client.to_article_model(merged_metadata, raw_payload)


def _build_springer_article(fixture: GoldenCorpusFixture):
    if fixture.route_kind == "pdf_fallback":
        if fixture.sample.get("fallback_replay"):
            return replay_springer_pdf_fallback(fixture)[0]
        return _build_pdf_article(fixture, springer_provider.SpringerClient)
    from tests.support.springer_table_pages import captured_table_pages

    captured = captured_table_pages(fixture)
    if (
        fixture.baseline_input.get("acquisition_route") != "direct_html"
        and not list(golden_criteria_dir_for_doi(fixture.doi).glob("table*.html"))
        and not captured
    ):
        return _build_springer_inline_article(fixture)
    return replay_springer_direct_html(fixture, captured)[0]


def replay_springer_direct_html(fixture, captured=None):
    """Run the Springer client with the recorded main entity and table pages."""
    import re
    from urllib.parse import urljoin

    from tests.support._paper_fetch_support import FixtureHtmlTransport

    metadata = _base_metadata(fixture)
    body = fixture.raw_path.read_bytes()
    responses = {
        fixture.source_url: {"body": body, "headers": {"content-type": "text/html"}}
    }
    if captured is None:
        from tests.support.springer_table_pages import captured_table_pages

        captured = captured_table_pages(fixture)
    responses.update(captured)
    landing = springer_provider.choose_public_landing_page_url(
        fixture.landing_url, fixture.source_url
    )
    responses[landing] = {**responses[fixture.source_url], "url": fixture.source_url}
    soup = BeautifulSoup(body, "lxml")
    for anchor in soup.select("a[href]"):
        target = urljoin(fixture.source_url, str(anchor["href"]))
        match = re.search(r"/tables/(\d+)(?:$|[?#])", target)
        if match:
            capture = golden_criteria_dir_for_doi(fixture.doi) / f"table{match[1]}.html"
            if capture.exists():
                responses[target] = {
                    "body": capture.read_bytes(),
                    "headers": {"content-type": "text/html"},
                }
    client = springer_provider.SpringerClient(FixtureHtmlTransport(responses), {})
    with RuntimeContext(asset_profile="all") as context:
        raw_payload = client.fetch_raw_fulltext(fixture.doi, metadata, context=context)
        assets = _captured_body_assets(fixture, raw_payload.content.extracted_assets)
        article = client.to_article_model(
            metadata, raw_payload, downloaded_assets=assets, context=context
        )
    return article, raw_payload


def replay_springer_pdf_fallback(fixture):
    """Replay the captured landing page and the exact official PDF download boundary."""
    from unittest.mock import patch

    from tests.support._paper_fetch_support import FixtureHtmlTransport

    landing = golden_criteria_asset(fixture.doi, "landing.html")
    transport = FixtureHtmlTransport(
        {
            fixture.landing_url: {
                "body": landing.read_bytes(),
                "url": fixture.landing_url,
                "headers": {"content-type": "text/html"},
            }
        }
    )
    calls = []

    def download(_transport, urls, **kwargs):
        assert fixture.source_url in urls
        calls.append(list(urls))
        return pdf_fetch_result_from_bytes(
            artifact_dir=None,
            source_url=fixture.source_url,
            final_url=fixture.source_url,
            pdf_bytes=fixture.raw_path.read_bytes(),
            expected_identity=kwargs["request"].expected_identity,
        )

    client = springer_provider.SpringerClient(transport, {})
    with RuntimeContext(asset_profile="none") as context:
        with patch.object(
            springer_provider, "fetch_pdf_over_http", side_effect=download
        ):
            payload = client.fetch_raw_fulltext(
                fixture.doi, _base_metadata(fixture), context=context
            )
        article = client.to_article_model(
            _base_metadata(fixture), payload, context=context
        )
    return article, payload, calls


def _build_browser_workflow_article(fixture: GoldenCorpusFixture):
    metadata = _base_metadata(fixture)
    client_map = {
        "acs": acs_provider.AcsClient,
        "aip": aip_provider.AipClient,
        "tandf": tandf_provider.TandfClient,
        "ams": ams_provider.AmsClient,
        "annualreviews": annualreviews_provider.AnnualreviewsClient,
        "iop": iop_provider.IopClient,
        "mdpi": mdpi_provider.MdpiClient,
        "science": science_provider.ScienceClient,
        "pnas": pnas_provider.PnasClient,
        "rsc": rsc_provider.RscClient,
        "wiley": wiley_provider.WileyClient,
    }
    client = client_map[fixture.provider](HttpTransport(), {})
    if fixture.route_kind == "pdf_fallback" and fixture.provider == "pnas":
        return _build_pdf_article(fixture, pnas_provider.PnasClient)
    if fixture.route_kind == "pdf_fallback":
        body = fixture.raw_path.read_bytes()
        landing_path = golden_criteria_asset(fixture.doi, "landing.html")
        if landing_path.exists():
            landing_metadata = parse_html_metadata(
                landing_path.read_text(encoding="utf-8", errors="ignore"),
                fixture.landing_url,
            )
            metadata = merge_html_metadata(metadata, landing_metadata)
        if not metadata.get("doi"):
            metadata["doi"] = fixture.doi
        pdf_result = pdf_fetch_result_from_bytes(
            artifact_dir=None,
            source_url=fixture.source_url,
            final_url=fixture.source_url,
            pdf_bytes=body,
        )
        raw_payload = RawFulltextPayload(
            provider=fixture.provider,
            content=ProviderContent(
                route_kind="pdf_fallback",
                source_url=fixture.source_url,
                content_type=fixture.content_type or "application/pdf",
                body=body,
                markdown_text=pdf_result.markdown_text,
                merged_metadata=metadata,
                diagnostics={
                    "pdf_fallback": {
                        "fixture": "golden_corpus",
                        **pdf_result.diagnostics,
                    }
                },
                reason=f"Loaded {fixture.provider} PDF fallback golden fixture.",
            ),
            trace=[
                trace_event("fulltext", f"{fixture.provider}_html", "fail"),
                trace_event("fulltext", f"{fixture.provider}_pdf_fallback", "ok"),
            ],
            warnings=[
                f"Full text was extracted from {fixture.provider} PDF fallback after the HTML path was not usable.",
            ],
        )
        return client.to_article_model(metadata, raw_payload)

    html_text = fixture.raw_path.read_text(encoding="utf-8", errors="ignore")
    from paper_fetch.extraction.html.signals import HtmlExtractionFailure

    try:
        markdown_text, extraction = client.extract_markdown(
            html_text, fixture.source_url, metadata=metadata
        )
    except HtmlExtractionFailure as exc:
        if (
            exc.reason != "abstract_only"
            or fixture.provider != "aip"
            or fixture.sample.get("route_kind") != "pdf_fallback"
        ):
            raise
        return _build_pdf_article(
            golden_corpus_fixture_for_doi(fixture.doi, historical=True), type(client)
        )
    extracted_assets = list(extraction.get("extracted_assets") or [])
    if fixture.provider == "tandf":
        from paper_fetch.providers.atypon_browser_workflow.asset_scopes import (
            extract_browser_workflow_asset_html_scopes,
        )

        body_html, supplementary_html = extract_browser_workflow_asset_html_scopes(
            html_text, fixture.source_url, "tandf"
        )
        extracted_assets = _tandf_html.scoped_asset_extractor(
            body_html,
            fixture.source_url,
            asset_profile="body",
            supplementary_html_text=supplementary_html,
        )
    downloaded_assets = _captured_body_assets(fixture, extracted_assets)
    if fixture.provider == "tandf":
        downloaded_assets = [asset for asset in downloaded_assets if asset.get("path")]
    if fixture.provider in {"acs", "aip"}:
        with RuntimeContext(env={}) as context:
            plan = plan_browser_asset_download(
                article_id=fixture.doi,
                output_dir=fixture.raw_path.parent,
                html_text=html_text,
                source_url=fixture.source_url,
                profile={"client": client, "context": context, "asset_profile": "body"},
                deps=client.deps,
            )
        downloaded_assets = _captured_body_assets(fixture, plan.body_assets)
    raw_payload = RawFulltextPayload(
        provider=fixture.provider,
        content=ProviderContent(
            route_kind="html",
            route_name="browser_html" if fixture.provider == "rsc" else None,
            source_url=fixture.source_url,
            content_type="text/html",
            body=html_text.encode("utf-8"),
            markdown_text=markdown_text,
            diagnostics={
                "extraction": extraction,
                "availability_diagnostics": extraction.get("availability_diagnostics"),
            },
            merged_metadata=metadata,
            extracted_assets=list(extraction.get("extracted_assets") or []),
        ),
        trace=[trace_event("fulltext", f"{fixture.provider}_html", "ok")],
    )
    return client.to_article_model(
        metadata, raw_payload, downloaded_assets=downloaded_assets
    )


def _captured_body_assets(
    fixture: GoldenCorpusFixture,
    extracted_assets: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Keep source links and attach only captured original image responses."""
    import hashlib

    from tests.support.acquired_publisher_inputs import capture_url_identity

    fixture_dir = (
        golden_criteria_dir_for_doi(fixture.doi)
        if fixture.sample.get("baseline_completion") or fixture.baseline_input
        else fixture.raw_path.parent
    )
    provenance_path = fixture_dir / "acquisition/provenance.json"
    if not provenance_path.exists():
        return [dict(item) for item in extracted_assets]

    def identity(url):
        return capture_url_identity(str(url or ""), provider=fixture.provider)

    responses = {}
    records = json.loads(provenance_path.read_text()).get("records", [])
    by_file = {
        name: record
        for record in records
        for name in (record["body_file"], record.get("original_body_file"))
        if name
    }
    # Some historical bytes have no HTTP envelope. The manifest separately
    # records their validated same-paper URL binding; retain that evidence.
    for target in (fixture.sample.get("asset_collection") or {}).get("targets", []):
        validation = target.get("validation") or {}
        record = by_file.get(target.get("record"))
        media_type = str(validation.get("format") or "")
        if (
            not record
            or not validation.get("valid")
            or not media_type.startswith("image/")
        ):
            continue
        path = fixture_dir / record["body_file"]
        if path.is_file():
            urls = [target.get("download_url")]
            urls += [
                (target.get("asset") or {}).get(key)
                for key in ("url", "preview_url", "full_size_url")
            ]
            for url in urls:
                if url:
                    responses[identity(url)] = (path, record, media_type)
    for record in records:
        media_type = (record.get("response_headers") or {}).get("content-type", "")
        path = fixture_dir / record["body_file"]
        if (
            fixture.provider == "arxiv"
            and record.get("capture_kind") == "archive_member"
            and record.get("requested_url")
            == "https://arxiv.org/src/" + fixture.sample.get("arxiv_id", "")
            and path.is_file()
        ):
            from paper_fetch.extraction.image_payloads import image_mime_type_from_bytes

            media_type = image_mime_type_from_bytes(path.read_bytes()) or ""
            if media_type.startswith("image/"):
                member = record["archive_member"]
                url = fixture.source_url.rstrip("/") + "/" + member
                responses[identity(url)] = (path, record, media_type)
        if not media_type.startswith("image/") or not path.is_file():
            continue
        for url in (record.get("requested_url"), record.get("final_url")):
            if url:
                responses[identity(url)] = (path, record, media_type)
    viewer_urls = {asset.get("figure_page_url") for asset in extracted_assets}
    originals = {}
    if fixture.provider in {"oxfordacademic", "royalsocietypublishing"}:
        from paper_fetch.extraction.html.assets.figures import (
            extract_full_size_figure_image_url,
        )

        for record in records:
            url = record.get("final_url")
            if not url or url not in viewer_urls:
                continue
            path = fixture_dir / record["body_file"]
            if path.suffix == ".html" and path.is_file():
                assert hashlib.sha256(path.read_bytes()).hexdigest() == record["sha256"]
                candidate = extract_full_size_figure_image_url(path.read_text(), url)
                if candidate and identity(candidate) in responses:
                    originals[url] = candidate
    downloaded = []
    for item in extracted_assets:
        if original := originals.get(item.get("figure_page_url")):
            item = {**item, "full_size_url": original}

        if item.get("kind") not in {"figure", "table", "formula"}:
            continue
        for key in ("full_size_url", "url", "preview_url"):
            url = item.get(key)
            response = responses.get(identity(url)) if url else None
            if response is None:
                continue
            path, record, media_type = response
            data = path.read_bytes()
            assert len(data) == record["size"]
            assert hashlib.sha256(data).hexdigest() == record["sha256"]
            downloaded.append(
                dict(
                    item,
                    path=golden_criteria_repo_path(path),
                    download_url=url,
                    source_url=url,
                    content_type=media_type,
                    downloaded_bytes=len(data),
                    download_tier="preview" if key == "preview_url" else "full_size",
                )
            )
            break
    return merge_extracted_and_downloaded_assets(extracted_assets, downloaded)


def _ieee_fixture_metadata(fixture: GoldenCorpusFixture) -> dict[str, Any]:
    article_number = str(fixture.sample.get("article_number") or "")
    landing_metadata = _ieee_metadata._parse_landing_metadata(
        golden_criteria_asset(fixture.doi, "landing.html").read_text(
            encoding="utf-8", errors="ignore"
        )
    )
    metadata = _ieee_metadata._merge_ieee_metadata(
        _base_metadata(fixture),
        landing_metadata,
        fixture.landing_url,
    )
    references_path = golden_criteria_asset(fixture.doi, "references.json")
    if references_path.exists():
        references_payload = json.loads(references_path.read_text(encoding="utf-8"))
        references = _ieee_metadata._references_from_ieee_reference_payload(
            references_payload
        )
        if references:
            metadata["references"] = references
    if not metadata.get("doi"):
        metadata["doi"] = fixture.doi
    if article_number:
        metadata["article_number"] = article_number
        metadata["articleNumber"] = article_number
    return metadata


def _build_ieee_article(fixture: GoldenCorpusFixture):
    if fixture.route_kind == "pdf_fallback":
        return _build_pdf_article(fixture, IeeeClient)
    metadata = _ieee_fixture_metadata(fixture)
    html_text = fixture.raw_path.read_text(encoding="utf-8", errors="ignore")
    extraction = _ieee_html._extract_ieee_html(
        html_text,
        fixture.source_url,
        metadata=metadata,
    )
    body = extraction.html_text.encode("utf-8")
    raw_payload = RawFulltextPayload(
        provider="ieee",
        content=ProviderContent(
            route_kind="html",
            source_url=fixture.source_url,
            content_type=fixture.content_type or "text/html",
            body=body,
            markdown_text=extraction.markdown_text,
            merged_metadata=metadata,
            diagnostics={
                "extraction": {
                    "abstract_sections": extraction.abstract_sections,
                    "section_hints": extraction.section_hints,
                    "marker_counts": extraction.marker_counts,
                }
            },
            reason="Loaded IEEE real HTML fixture.",
            extracted_assets=extraction.extracted_assets,
        ),
        trace=[trace_event("fulltext", "ieee_html", "ok")],
    )
    client = IeeeClient(HttpTransport(), {})
    return client.to_article_model(
        {"doi": fixture.doi},
        raw_payload,
        downloaded_assets=_captured_body_assets(fixture, extraction.extracted_assets),
    )


def _build_oxfordacademic_article(fixture: GoldenCorpusFixture):
    base_metadata = _base_metadata(fixture)
    if normalize_text(str(base_metadata.get("title") or "")) == fixture.doi:
        base_metadata.pop("title", None)
    if fixture.route_kind == "pdf_fallback":
        body = fixture.raw_path.read_bytes()
        if not base_metadata.get("doi"):
            base_metadata["doi"] = fixture.doi
        pdf_result = pdf_fetch_result_from_bytes(
            artifact_dir=None,
            source_url=fixture.source_url,
            final_url=fixture.source_url,
            pdf_bytes=body,
        )
        return article_from_markdown(
            source="oxfordacademic_pdf",
            metadata=base_metadata,
            doi=fixture.doi,
            markdown_text=pdf_result.markdown_text,
            trace=[
                trace_event("fulltext", "oxfordacademic_html", "fail"),
                trace_event("fulltext", "oxfordacademic_pdf_fallback", "ok"),
            ],
            warnings=[
                "Full text was extracted from Oxford Academic PDF fallback after the HTML route was not usable.",
            ],
        )

    html_text = fixture.raw_path.read_text(encoding="utf-8", errors="ignore")
    metadata = _oxfordacademic_html.merge_metadata_with_html(
        base_metadata,
        html_text,
        fixture.source_url,
        doi=fixture.doi,
    )
    extraction = _oxfordacademic_html.extract_markdown(
        html_text,
        fixture.source_url,
        metadata=metadata,
    )
    from paper_fetch.providers.oxfordacademic import OxfordAcademicClient

    payload = RawFulltextPayload(
        provider="oxfordacademic",
        content=ProviderContent(
            route_kind="html",
            source_url=fixture.source_url,
            content_type="text/html",
            body=html_text.encode(),
            markdown_text=extraction.markdown_text,
            merged_metadata=extraction.metadata,
            extracted_assets=extraction.extracted_assets,
            diagnostics={
                "extraction": {
                    "abstract_sections": extraction.abstract_sections,
                    "section_hints": extraction.section_hints,
                    "source_mathml_error_count": extraction.source_mathml_error_count,
                }
            },
        ),
        trace=[trace_event("fulltext", "oxfordacademic_html", "ok")],
    )
    return OxfordAcademicClient(HttpTransport(), {}).to_article_model(
        metadata,
        payload,
        downloaded_assets=_captured_body_assets(fixture, extraction.extracted_assets),
    )


def _build_copernicus_article(fixture: GoldenCorpusFixture):
    metadata = _base_metadata(fixture)
    body = fixture.raw_path.read_bytes()
    landing_path = golden_criteria_asset(fixture.doi, "landing.html")
    if landing_path.exists():
        landing_metadata = parse_html_metadata(
            landing_path.read_text(encoding="utf-8", errors="ignore"),
            fixture.landing_url,
        )
        metadata = merge_html_metadata(metadata, landing_metadata)
        if not metadata.get("doi"):
            metadata["doi"] = fixture.doi
        if not metadata.get("landing_page_url"):
            metadata["landing_page_url"] = fixture.landing_url
    if fixture.route_kind == "pdf_fallback":
        pdf_result = pdf_fetch_result_from_bytes(
            artifact_dir=None,
            source_url=fixture.source_url,
            final_url=fixture.source_url,
            pdf_bytes=body,
        )
        raw_payload = RawFulltextPayload(
            provider="copernicus",
            content=ProviderContent(
                route_kind="pdf_fallback",
                source_url=fixture.source_url,
                content_type=fixture.content_type or "application/pdf",
                body=body,
                markdown_text=pdf_result.markdown_text,
                merged_metadata=metadata,
                diagnostics={
                    "pdf_fallback": {
                        "fixture": "golden_corpus",
                        **pdf_result.diagnostics,
                    }
                },
                reason="Loaded Copernicus PDF fallback golden fixture.",
            ),
            trace=[
                trace_event("fulltext", "copernicus_xml", "fail"),
                trace_event("fulltext", "copernicus_pdf_fallback", "ok"),
            ],
            warnings=[
                "Full text was extracted from Copernicus PDF fallback after the XML route was not usable.",
            ],
        )
        client = copernicus_provider.CopernicusClient(HttpTransport(), {})
        return client.to_article_model(metadata, raw_payload)
    extraction = copernicus_provider.parse_copernicus_xml(
        body,
        source_url=fixture.source_url,
        base_metadata=metadata,
    )
    metadata = dict(extraction.metadata)
    raw_payload = RawFulltextPayload(
        provider="copernicus",
        content=ProviderContent(
            route_kind="xml",
            source_url=fixture.source_url,
            content_type=fixture.content_type or "application/xml",
            body=body,
            markdown_text=extraction.markdown_text,
            merged_metadata=metadata,
            diagnostics={
                "extraction": {
                    "fixture": "golden_corpus",
                    "abstract_sections": extraction.abstract_sections,
                    "references": extraction.references,
                    "semantic_losses": extraction.semantic_losses,
                }
            },
            extracted_assets=extraction.assets,
        ),
        trace=[trace_event("fulltext", "copernicus_xml", "ok")],
    )
    client = copernicus_provider.CopernicusClient(HttpTransport(), {})
    return client.to_article_model(metadata, raw_payload)


def _build_royalsocietypublishing_article(fixture: GoldenCorpusFixture):
    metadata = _base_metadata(fixture)
    client = royalsocietypublishing_provider.RoyalsocietypublishingClient(
        HttpTransport(), {}
    )
    if fixture.route_kind == "pdf_fallback":
        body = fixture.raw_path.read_bytes()
        if not metadata.get("doi"):
            metadata["doi"] = fixture.doi
        pdf_result = pdf_fetch_result_from_bytes(
            artifact_dir=None,
            source_url=fixture.source_url,
            final_url=fixture.source_url,
            pdf_bytes=body,
        )
        raw_payload = RawFulltextPayload(
            provider="royalsocietypublishing",
            content=ProviderContent(
                route_kind="pdf_fallback",
                source_url=fixture.source_url,
                content_type=fixture.content_type or "application/pdf",
                body=body,
                markdown_text=pdf_result.markdown_text,
                merged_metadata=metadata,
                diagnostics={
                    "pdf_fallback": {
                        "fixture": "golden_corpus",
                        **pdf_result.diagnostics,
                    }
                },
                reason="Loaded Royal Society Publishing PDF fallback golden fixture.",
            ),
            trace=[
                trace_event("fulltext", "royalsocietypublishing_html", "fail"),
                trace_event("fulltext", "royalsocietypublishing_pdf_fallback", "ok"),
            ],
            warnings=[
                "Full text was extracted from Royal Society Publishing PDF fallback after the HTML route was not usable.",
            ],
        )
        return client.to_article_model(metadata, raw_payload)

    html_text = fixture.raw_path.read_text(encoding="utf-8", errors="ignore")
    extraction = _royalsocietypublishing_html.extract_markdown(
        html_text,
        fixture.source_url,
        metadata=metadata,
        asset_profile="all",
    )
    raw_payload = RawFulltextPayload(
        provider="royalsocietypublishing",
        content=ProviderContent(
            route_kind="html",
            source_url=fixture.source_url,
            content_type=fixture.content_type or "text/html",
            body=extraction.html_text.encode("utf-8"),
            markdown_text=extraction.markdown_text,
            merged_metadata=extraction.metadata,
            diagnostics={
                "extraction": {
                    "metadata": extraction.metadata,
                    "semantic_losses": asdict(extraction.semantic_losses),
                    "abstract_sections": extraction.abstract_sections,
                    "section_hints": extraction.section_hints,
                    "references": extraction.metadata.get("references", []),
                    "extracted_assets": extraction.extracted_assets,
                }
            },
            reason="Loaded Royal Society Publishing real HTML fixture.",
            extracted_assets=extraction.extracted_assets,
        ),
        trace=[trace_event("fulltext", "royalsocietypublishing_html", "ok")],
    )
    return client.to_article_model(
        extraction.metadata,
        raw_payload,
        downloaded_assets=_captured_body_assets(fixture, extraction.extracted_assets),
    )


def _build_plos_article(fixture: GoldenCorpusFixture):
    metadata = _base_metadata(fixture)
    body = fixture.raw_path.read_bytes()
    if fixture.route_kind == "pdf_fallback":
        pdf_result = pdf_fetch_result_from_bytes(
            artifact_dir=None,
            source_url=fixture.source_url,
            final_url=fixture.source_url,
            pdf_bytes=body,
        )
        return article_from_markdown(
            source="plos_pdf",
            metadata=metadata,
            doi=fixture.doi,
            markdown_text=pdf_result.markdown_text,
            trace=[
                trace_event("fulltext", "plos_xml", "fail"),
                trace_event("fulltext", "plos_pdf_fallback", "ok"),
            ],
            warnings=[
                "Full text was extracted from PLOS PDF fallback after the XML route was not used.",
            ],
        )

    extraction = plos_provider.parse_plos_xml(
        body,
        source_url=fixture.source_url,
        base_metadata=metadata,
    )
    if extraction is None:
        raise ValueError(f"PLOS fixture is not parseable JATS XML: {fixture.doi}")
    article_metadata = dict(extraction.metadata)
    if extraction.references:
        article_metadata["references"] = list(extraction.references)
    downloaded_assets = _downloaded_plos_body_assets(fixture, list(extraction.assets))
    assets = (
        merge_extracted_and_downloaded_assets(extraction.assets, downloaded_assets)
        if downloaded_assets
        else extraction.assets
    )
    return article_from_markdown(
        source="plos_xml",
        metadata=article_metadata,
        doi=normalize_doi(str(article_metadata.get("doi") or fixture.doi)),
        markdown_text=extraction.markdown_text,
        abstract_sections=extraction.abstract_sections,
        assets=assets,
        trace=[trace_event("fulltext", "plos_xml", "ok")],
        semantic_losses=extraction.semantic_losses,
    )


def _build_frontiers_article(fixture: GoldenCorpusFixture):
    metadata = _base_metadata(fixture)
    body = fixture.raw_path.read_bytes()
    if fixture.route_kind == "pdf_fallback":
        pdf_result = pdf_fetch_result_from_bytes(
            artifact_dir=None,
            source_url=fixture.source_url,
            final_url=fixture.source_url,
            pdf_bytes=body,
        )
        return article_from_markdown(
            source="frontiers_pdf",
            metadata=metadata,
            doi=fixture.doi,
            markdown_text=pdf_result.markdown_text,
            trace=[
                trace_event("fulltext", "frontiers_xml", "fail"),
                trace_event("fulltext", "frontiers_pdf_fallback", "ok"),
            ],
            warnings=[
                "Full text was extracted from Frontiers PDF fallback after the XML route was not used.",
            ],
        )

    extraction = parse_jats_xml(
        body,
        source_url=fixture.source_url,
        base_metadata=metadata,
    )
    if extraction is None:
        raise ValueError(f"Frontiers fixture is not parseable JATS XML: {fixture.doi}")
    article_metadata = dict(extraction.metadata)
    article_metadata.setdefault("landing_page_url", fixture.landing_url)
    normalized_assets, replacements = (
        frontiers_provider._normalize_frontiers_extracted_assets(
            extraction.assets,
            doi=fixture.doi,
            landing_url=fixture.landing_url,
        )
    )
    landing_capture = golden_criteria_asset(
        fixture.doi, "acquisition/regression-2026-09-16/landing-response.bin"
    )
    if landing_capture.exists():
        original_graphics = (
            frontiers_provider._frontiers_original_graphics_from_landing(
                landing_capture.read_text()
            )
        )
        normalized_assets, promoted = (
            frontiers_provider._promote_frontiers_original_graphics(
                normalized_assets, original_graphics=original_graphics
            )
        )
        replacements.update(promoted)
    from tests.support._paper_fetch_support import FixtureHtmlTransport
    from tests.support.acquired_publisher_inputs import _record, _response

    transport = FixtureHtmlTransport({})
    api_capture = golden_criteria_asset(
        fixture.doi, "acquisition/supplemental-data.json"
    )
    if api_capture.exists():
        record, data = _record(fixture.doi, "acquisition/supplemental-data.json")
        transport.responses[record["requested_url"]] = _response(record, data)
        normalized_assets = frontiers_provider.FrontiersClient(
            transport, {}
        )._resolve_supplementary_urls(normalized_assets, fixture.doi)
    raw_payload = RawFulltextPayload(
        provider="frontiers",
        content=ProviderContent(
            route_kind="xml",
            source_url=fixture.source_url,
            content_type=fixture.content_type or "text/xml",
            body=body,
            markdown_text=frontiers_provider._replace_markdown_urls(
                extraction.markdown_text,
                replacements,
            ),
            merged_metadata=article_metadata,
            diagnostics={
                "extraction": {
                    "abstract_sections": extraction.abstract_sections,
                    "references": extraction.references,
                    "semantic_losses": asdict(extraction.semantic_losses),
                }
            },
            extracted_assets=normalized_assets,
        ),
        trace=[trace_event("fulltext", "frontiers_xml", "ok")],
    )
    return frontiers_provider.FrontiersClient(HttpTransport(), {}).to_article_model(
        article_metadata,
        raw_payload,
    )


def _downloaded_plos_body_assets(
    fixture: GoldenCorpusFixture,
    extracted_assets: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    downloaded: list[dict[str, Any]] = []
    assets_dir = golden_criteria_asset(fixture.doi, "body_assets")
    if not assets_dir.is_dir():
        return downloaded
    local_asset_paths = sorted(assets_dir.glob("*.png"))
    if not local_asset_paths:
        return downloaded
    local_assets_by_stem = {path.stem.lower(): path for path in local_asset_paths}
    for item in extracted_assets:
        kind = str(item.get("kind") or "").lower()
        if kind not in {"figure", "formula"}:
            continue
        if str(item.get("section") or "body").lower() not in {"", "body"}:
            continue
        asset_id = plos_provider._doi_asset_id(
            str(item.get("link") or item.get("original_url") or item.get("url") or "")
        )
        if not asset_id:
            continue
        asset_stem = asset_id.split("journal.", 1)[-1].lower()
        asset_path = local_assets_by_stem.get(asset_stem)
        if asset_path is None:
            continue
        downloaded_asset = dict(item)
        image_url = (
            plos_provider._plos_formula_image_url(asset_id)
            if kind == "formula"
            else plos_provider._plos_figure_image_url(asset_id)
        )
        downloaded_asset.update(
            {
                "path": golden_criteria_repo_path(asset_path),
                "download_url": image_url,
                "source_url": image_url,
                "content_type": "image/png",
                "download_tier": "full_size",
                "downloaded_bytes": asset_path.stat().st_size,
            }
        )
        downloaded.append(downloaded_asset)
    return downloaded


def _load_arxiv_fixture_metadata(fixture: GoldenCorpusFixture) -> dict[str, Any]:
    api_path = golden_criteria_asset(fixture.doi, "api.json")
    if not api_path.is_file():
        return _base_metadata(fixture)
    payload = json.loads(api_path.read_text(encoding="utf-8"))
    metadata = payload.get("provider_metadata") if isinstance(payload, dict) else None
    if not isinstance(metadata, dict):
        return _base_metadata(fixture)
    return dict(metadata)


def _build_arxiv_article(fixture: GoldenCorpusFixture):
    metadata = _load_arxiv_fixture_metadata(fixture)
    client = arxiv_provider.ArxivClient(HttpTransport(), {})
    if fixture.route_kind == "pdf_fallback":
        body = fixture.raw_path.read_bytes()
        pdf_result = pdf_fetch_result_from_bytes(
            artifact_dir=None,
            source_url=fixture.source_url,
            final_url=fixture.source_url,
            pdf_bytes=body,
        )
        raw_payload = RawFulltextPayload(
            provider="arxiv",
            content=ProviderContent(
                route_kind="pdf_fallback",
                source_url=fixture.source_url,
                content_type=fixture.content_type or "application/pdf",
                body=body,
                markdown_text=pdf_result.markdown_text,
                merged_metadata=metadata,
                diagnostics={
                    "pdf_fallback": {
                        "fixture": "golden_corpus",
                        **pdf_result.diagnostics,
                    }
                },
                reason="Loaded arXiv PDF fallback golden fixture.",
            ),
            trace=[
                trace_event("fulltext", "arxiv_html", "fail"),
                trace_event("fulltext", "arxiv_pdf_fallback", "ok"),
            ],
            warnings=[
                "Full text was extracted from arXiv PDF fallback after the HTML route was not usable.",
            ],
        )
        return client.to_article_model(metadata, raw_payload)

    html_text = fixture.raw_path.read_text(encoding="utf-8", errors="ignore")
    extraction = _arxiv_html._extract_arxiv_html_markdown(
        html_text,
        fixture.source_url,
        metadata=metadata,
    )
    raw_payload = RawFulltextPayload(
        provider="arxiv",
        content=ProviderContent(
            route_kind="html",
            source_url=fixture.source_url,
            content_type=fixture.content_type or "text/html",
            body=html_text.encode("utf-8"),
            markdown_text=extraction.markdown_text,
            merged_metadata=extraction.merged_metadata,
            diagnostics={
                "availability_diagnostics": extraction.diagnostics,
                "extraction": extraction.diagnostics.get("extraction"),
                "semantic_losses": extraction.diagnostics.get("semantic_losses"),
            },
            reason="Loaded arXiv official HTML golden fixture.",
            extracted_assets=extraction.extracted_assets,
        ),
        trace=[trace_event("fulltext", "arxiv_html", "ok")],
        warnings=extraction.warnings,
    )
    return client.to_article_model(
        extraction.merged_metadata,
        raw_payload,
        downloaded_assets=_captured_body_assets(fixture, extraction.extracted_assets),
    )


def _lightweight_arxiv_summary(fixture: GoldenCorpusFixture) -> dict[str, Any]:
    return _article_model_positive_summary(_build_arxiv_article(fixture), fixture)


def _article_model_positive_summary(
    article, fixture: GoldenCorpusFixture
) -> dict[str, Any]:
    abstract_sections = [
        section for section in article.sections if section.kind == "abstract"
    ]
    body_sections = [section for section in article.sections if section.kind == "body"]
    return {
        "doi": normalize_doi(str(article.doi or fixture.doi)),
        "has": {
            "title": bool(normalize_text(article.metadata.title)),
            "authors": bool(article.metadata.authors),
            "abstract": bool(normalize_text(article.metadata.abstract))
            or bool(abstract_sections),
            "body": bool(body_sections),
        },
        "validated_fields": ("title", "authors", "abstract", "body"),
        "blocking_fallback_signals": (),
        "source_candidate_hit": True,
    }


def build_article_from_fixture(fixture: GoldenCorpusFixture):
    from tests.support.layer_policy import reject

    reject("full-paper replay builder")
    return golden_corpus_adapter(fixture.provider).build_article(fixture)


def _lightweight_elsevier_summary(fixture: GoldenCorpusFixture) -> dict[str, Any]:
    return _article_model_positive_summary(_build_elsevier_article(fixture), fixture)


def _lightweight_springer_summary(fixture: GoldenCorpusFixture) -> dict[str, Any]:
    html_text = fixture.raw_path.read_text(encoding="utf-8", errors="ignore")
    metadata = _springer_dom.parse_html_metadata(html_text, fixture.source_url)
    extraction_payload = _springer_markdown.extract_html_payload(
        html_text,
        fixture.source_url,
        title=str(metadata.get("title") or fixture.title),
    )
    return {
        "doi": normalize_doi(str(metadata.get("doi") or fixture.doi)),
        "has": {
            "title": bool(normalize_text(metadata.get("title"))),
            "authors": bool(extraction_payload["extracted_authors"]),
            "abstract": bool(normalize_text(metadata.get("abstract")))
            or bool(extraction_payload["abstract_sections"]),
            "body": bool(extraction_payload["section_hints"]),
        },
        "validated_fields": ("title", "authors", "abstract", "body"),
        "blocking_fallback_signals": (),
        "source_candidate_hit": True,
    }


def _lightweight_atypon_browser_workflow_summary(
    fixture: GoldenCorpusFixture,
) -> dict[str, Any]:
    if fixture.route_kind == "pdf_fallback":
        return _article_model_positive_summary(
            _build_browser_workflow_article(fixture), fixture
        )
    html_text = fixture.raw_path.read_text(encoding="utf-8", errors="ignore")
    metadata = parse_html_metadata(html_text, fixture.source_url)
    browser_helpers = {
        "ams": (
            _ams_authors.extract_authors,
            _ams_references.blocking_fallback_signals,
        ),
        "acs": (
            _acs_html.extract_authors,
            lambda _html_text: (),
        ),
        "aip": (
            _aip_html.extract_authors,
            lambda _html_text: (),
        ),
        "tandf": (
            _tandf_html.extract_authors,
            lambda _html_text: (),
        ),
        "science": (
            _science_html.extract_authors,
            _science_html.blocking_fallback_signals,
        ),
        "pnas": (
            _pnas_html.extract_authors,
            _pnas_html.blocking_fallback_signals,
        ),
        "wiley": (
            _wiley_html.extract_authors,
            _wiley_html.blocking_fallback_signals,
        ),
        "iop": (
            _iop_html.extract_authors,
            lambda _html_text: (),
        ),
    }
    extract_authors, blocking_fallback_signals = browser_helpers[fixture.provider]
    candidate_urls = atypon_browser_workflow_profiles.build_html_candidates(
        fixture.provider,
        fixture.doi,
        fixture.landing_url,
    )
    return {
        "doi": normalize_doi(str(metadata.get("doi") or fixture.doi)),
        "has": {
            "title": bool(normalize_text(metadata.get("title"))),
            "authors": bool(extract_authors(html_text)),
        },
        "validated_fields": ("title", "authors"),
        "blocking_fallback_signals": tuple(blocking_fallback_signals(html_text)),
        "source_candidate_hit": fixture.source_url in candidate_urls
        or fixture.landing_url in candidate_urls,
    }


def _lightweight_mdpi_summary(fixture: GoldenCorpusFixture) -> dict[str, Any]:
    if fixture.route_kind == "pdf_fallback":
        return _article_model_positive_summary(
            _build_browser_workflow_article(fixture), fixture
        )
    html_text = fixture.raw_path.read_text(encoding="utf-8", errors="ignore")
    metadata = parse_html_metadata(html_text, fixture.source_url)
    article_html, title, abstract_text, _container_text_length = (
        _mdpi_dom._article_container_html(
            html_text,
            metadata,
        )
    )
    article_soup = BeautifulSoup(article_html, choose_parser())
    article = article_soup.find("article")
    section_hints = (
        collect_html_section_hints(article, title=title) if article is not None else []
    )
    client = mdpi_provider.MdpiClient(HttpTransport(), {})
    candidate_urls = client.html_candidates(
        fixture.doi,
        {"landing_page_url": fixture.landing_url},
    )
    return {
        "doi": normalize_doi(str(metadata.get("doi") or fixture.doi)),
        "has": {
            "title": bool(normalize_text(title or metadata.get("title"))),
            "authors": bool(_mdpi_authors.extract_authors(html_text)),
            "abstract": bool(normalize_text(abstract_text)),
            "body": bool(section_hints),
        },
        "validated_fields": ("title", "authors", "abstract", "body"),
        "blocking_fallback_signals": (),
        "source_candidate_hit": fixture.source_url in candidate_urls
        or fixture.landing_url in candidate_urls,
    }


def _lightweight_annualreviews_summary(fixture: GoldenCorpusFixture) -> dict[str, Any]:
    if fixture.route_kind == "pdf_fallback":
        return _article_model_positive_summary(
            _build_browser_workflow_article(fixture), fixture
        )
    html_text = fixture.raw_path.read_text(encoding="utf-8", errors="ignore")
    metadata = parse_html_metadata(html_text, fixture.source_url)
    (
        article_html,
        title,
        _container_text_length,
        section_hints,
        abstract_sections,
        _container_evidence,
    ) = _annualreviews_html._cleaned_article_html(html_text, fixture.source_url)
    client = annualreviews_provider.AnnualreviewsClient(HttpTransport(), {})
    candidate_urls = client.html_candidates(
        fixture.doi,
        {"landing_page_url": fixture.landing_url},
    )
    return {
        "doi": normalize_doi(str(metadata.get("doi") or fixture.doi)),
        "has": {
            "title": bool(normalize_text(title or metadata.get("title"))),
            "authors": bool(_annualreviews_html.extract_authors(html_text)),
            "abstract": bool(abstract_sections),
            "body": bool(section_hints) or bool(normalize_text(article_html)),
        },
        "validated_fields": ("title", "authors", "abstract", "body"),
        "blocking_fallback_signals": tuple(
            _annualreviews_html.blocking_fallback_signals(html_text)
        ),
        "source_candidate_hit": fixture.source_url in candidate_urls
        or fixture.landing_url in candidate_urls,
    }


def _lightweight_ieee_summary(fixture: GoldenCorpusFixture) -> dict[str, Any]:
    if fixture.route_kind == "pdf_fallback":
        return _article_model_positive_summary(_build_ieee_article(fixture), fixture)
    metadata = _ieee_fixture_metadata(fixture)
    html_text = fixture.raw_path.read_text(encoding="utf-8", errors="ignore")
    extraction = _ieee_html._extract_ieee_html(
        html_text,
        fixture.source_url,
        metadata=metadata,
    )
    return {
        "doi": fixture.doi,
        "has": {
            "title": bool(normalize_text(metadata.get("title"))),
            "authors": bool(metadata.get("authors")),
            "abstract": bool(normalize_text(metadata.get("abstract")))
            or bool(extraction.abstract_sections),
            "body": bool(extraction.section_hints)
            or bool(normalize_text(extraction.markdown_text)),
        },
        "validated_fields": ("title", "authors", "abstract", "body"),
        "blocking_fallback_signals": (),
        "source_candidate_hit": True,
    }


def _lightweight_copernicus_summary(fixture: GoldenCorpusFixture) -> dict[str, Any]:
    return _article_model_positive_summary(_build_copernicus_article(fixture), fixture)


def _lightweight_royalsocietypublishing_summary(
    fixture: GoldenCorpusFixture,
) -> dict[str, Any]:
    return _article_model_positive_summary(
        _build_royalsocietypublishing_article(fixture), fixture
    )


def _lightweight_plos_summary(fixture: GoldenCorpusFixture) -> dict[str, Any]:
    return _article_model_positive_summary(_build_plos_article(fixture), fixture)


def _lightweight_frontiers_summary(fixture: GoldenCorpusFixture) -> dict[str, Any]:
    return _article_model_positive_summary(_build_frontiers_article(fixture), fixture)


def _lightweight_oxfordacademic_summary(fixture: GoldenCorpusFixture) -> dict[str, Any]:
    return _article_model_positive_summary(
        _build_oxfordacademic_article(fixture), fixture
    )


def golden_contract_for_fixture(fixture: GoldenCorpusFixture) -> ProviderGoldenContract:
    return golden_corpus_adapter(fixture.provider).contract_for_fixture(fixture)


def _golden_replay_record(sample: dict[str, Any]) -> GoldenCorpusReplayRecord:
    sample_id = str(sample["sample_id"])
    provider = str(sample.get("publisher") or "")
    route_kind = str(sample.get("route_kind") or "")
    origin_kind = str(sample.get("origin_kind") or "real_replay")
    usage_kind = str(sample.get("usage_kind") or "content")
    base = {
        "sample_id": sample_id,
        "provider": provider,
        "route_kind": route_kind,
    }
    if origin_kind == "synthetic":
        return GoldenCorpusReplayRecord(
            **base,
            category="synthetic",
            reason="manifest origin_kind is synthetic",
        )
    if usage_kind != "content" or origin_kind in {"contract_scenario", "real_excerpt"}:
        return GoldenCorpusReplayRecord(
            **base,
            category="unit_only",
            reason=f"origin={origin_kind}, usage={usage_kind}",
        )
    assets = sample.get("assets") if isinstance(sample.get("assets"), dict) else {}
    if origin_kind != "real_replay" or "expected.json" not in assets:
        return GoldenCorpusReplayRecord(
            **base,
            category="manifest_only",
            reason="real replay declaration has no expected.json contract",
        )
    if not _has_replay_asset(sample):
        return GoldenCorpusReplayRecord(
            **base,
            category="manifest_only",
            reason="real replay declaration has no canonical raw asset",
        )
    fixture = GoldenCorpusFixture(sample_id=sample_id, sample=sample)
    try:
        if not fixture.raw_path.is_file() or not fixture.expected_path.is_file():
            raise FileNotFoundError("declared canonical replay assets are absent")
        if not _expected_contract_is_valid(fixture.load_expected()):
            raise ValueError(
                "expected.json does not contain the exact summary contract"
            )
        contract = golden_contract_for_fixture(fixture)
        if fixture.route_kind != contract.route_kind:
            raise ValueError("provider adapter route contract does not match fixture")
        if not fixture.content_type.startswith(contract.content_prefix):
            raise ValueError("provider adapter content contract does not match fixture")
        if not callable(golden_corpus_adapter(provider).build_article):
            raise TypeError("provider adapter is not executable")
    except (FileNotFoundError, KeyError, TypeError, ValueError) as exc:
        return GoldenCorpusReplayRecord(
            **base,
            category="unexecutable",
            reason=str(exc),
        )
    return GoldenCorpusReplayRecord(
        **base,
        category="real_replay",
        reason="canonical raw asset, exact contract, and provider adapter are executable",
        fixture=fixture,
    )


def golden_corpus_replay_inventory() -> GoldenCorpusReplayInventory:
    records = tuple(
        _golden_replay_record(sample)
        for sample in iter_manifest_samples(fixture_family="golden")
    )
    return GoldenCorpusReplayInventory(
        records=tuple(sorted(records, key=lambda item: (item.provider, item.sample_id)))
    )


def _register_golden_corpus_adapters() -> None:
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="rsc",
            build_article=_build_browser_workflow_article,
            lightweight_summary=lambda fixture: _article_model_positive_summary(
                _build_browser_workflow_article(fixture), fixture
            ),
            primary_contract=ProviderGoldenContract(
                route_kind="html",
                content_prefix="text/html",
                source="rsc_html",
                primary_marker=trace_event("fulltext", "rsc_html", "ok"),
            ),
        )
    )
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="acs",
            build_article=_build_browser_workflow_article,
            lightweight_summary=_lightweight_atypon_browser_workflow_summary,
            primary_contract=ProviderGoldenContract(
                route_kind="html",
                content_prefix="text/html",
                source="acs",
                primary_marker=trace_event("fulltext", "acs_html", "ok"),
            ),
            fallback_contracts={
                "pdf_fallback": ProviderGoldenContract(
                    route_kind="pdf_fallback",
                    content_prefix="application/pdf",
                    source="acs",
                    primary_marker=trace_event("fulltext", "acs_pdf_fallback", "ok"),
                ),
            },
        )
    )
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="ams",
            build_article=_build_browser_workflow_article,
            lightweight_summary=_lightweight_atypon_browser_workflow_summary,
            primary_contract=ProviderGoldenContract(
                route_kind="html",
                content_prefix="text/html",
                source="ams_html",
                primary_marker=trace_event("fulltext", "ams_html", "ok"),
            ),
            fallback_contracts={
                "pdf_fallback": ProviderGoldenContract(
                    route_kind="pdf_fallback",
                    content_prefix="application/pdf",
                    source="ams_pdf",
                    primary_marker=trace_event("fulltext", "ams_pdf_fallback", "ok"),
                ),
            },
        )
    )
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="aip",
            build_article=_build_browser_workflow_article,
            lightweight_summary=_lightweight_atypon_browser_workflow_summary,
            primary_contract=ProviderGoldenContract(
                route_kind="html",
                content_prefix="text/html",
                source="aip_html",
                primary_marker=trace_event("fulltext", "aip_html", "ok"),
            ),
            fallback_contracts={
                "pdf_fallback": ProviderGoldenContract(
                    route_kind="pdf_fallback",
                    content_prefix="application/pdf",
                    source="aip_pdf",
                    primary_marker=trace_event("fulltext", "aip_pdf_fallback", "ok"),
                ),
            },
        )
    )
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="annualreviews",
            build_article=_build_browser_workflow_article,
            lightweight_summary=_lightweight_annualreviews_summary,
            primary_contract=ProviderGoldenContract(
                route_kind="html",
                content_prefix="text/html",
                source="annualreviews_html",
                primary_marker=trace_event("fulltext", "annualreviews_html", "ok"),
            ),
            fallback_contracts={
                "pdf_fallback": ProviderGoldenContract(
                    route_kind="pdf_fallback",
                    content_prefix="application/pdf",
                    source="annualreviews_pdf",
                    primary_marker=trace_event(
                        "fulltext", "annualreviews_pdf_fallback", "ok"
                    ),
                ),
            },
        )
    )
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="tandf",
            build_article=_build_browser_workflow_article,
            lightweight_summary=_lightweight_atypon_browser_workflow_summary,
            primary_contract=ProviderGoldenContract(
                route_kind="html",
                content_prefix="text/html",
                source="tandf_html",
                primary_marker=trace_event("fulltext", "tandf_html", "ok"),
            ),
            fallback_contracts={
                "pdf_fallback": ProviderGoldenContract(
                    route_kind="pdf_fallback",
                    content_prefix="application/pdf",
                    source="tandf_pdf",
                    primary_marker=trace_event("fulltext", "tandf_pdf_fallback", "ok"),
                ),
            },
        )
    )
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="elsevier",
            build_article=_build_elsevier_article,
            lightweight_summary=_lightweight_elsevier_summary,
            primary_contract=ProviderGoldenContract(
                route_kind="official",
                content_prefix="text/xml",
                source="elsevier_xml",
                primary_marker=trace_event("fulltext", "elsevier_xml", "ok"),
            ),
        )
    )
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="springer",
            build_article=_build_springer_article,
            lightweight_summary=_lightweight_springer_summary,
            primary_contract=ProviderGoldenContract(
                route_kind="html",
                content_prefix="text/html",
                source="springer_html",
                primary_marker=trace_event("fulltext", "springer_html", "ok"),
            ),
            fallback_contracts={
                "pdf_fallback": ProviderGoldenContract(
                    route_kind="pdf_fallback",
                    content_prefix="application/pdf",
                    source="springer_pdf",
                    primary_marker=trace_event(
                        "fulltext", "springer_pdf_fallback", "ok"
                    ),
                ),
            },
        )
    )
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="science",
            build_article=_build_browser_workflow_article,
            lightweight_summary=_lightweight_atypon_browser_workflow_summary,
            primary_contract=ProviderGoldenContract(
                route_kind="html",
                content_prefix="text/html",
                source="science",
                primary_marker=trace_event("fulltext", "science_html", "ok"),
            ),
        )
    )
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="wiley",
            build_article=_build_browser_workflow_article,
            lightweight_summary=_lightweight_atypon_browser_workflow_summary,
            primary_contract=ProviderGoldenContract(
                route_kind="html",
                content_prefix="text/html",
                source="wiley_browser",
                primary_marker=trace_event("fulltext", "wiley_html", "ok"),
            ),
        )
    )
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="pnas",
            build_article=_build_browser_workflow_article,
            lightweight_summary=_lightweight_atypon_browser_workflow_summary,
            primary_contract=ProviderGoldenContract(
                route_kind="html",
                content_prefix="text/html",
                source="pnas",
                primary_marker=trace_event("fulltext", "pnas_html", "ok"),
            ),
            fallback_contracts={
                "pdf_fallback": ProviderGoldenContract(
                    route_kind="pdf_fallback",
                    content_prefix="application/pdf",
                    source="pnas",
                    primary_marker=trace_event("fulltext", "pnas_pdf_fallback", "ok"),
                ),
            },
        )
    )
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="ieee",
            build_article=_build_ieee_article,
            lightweight_summary=_lightweight_ieee_summary,
            primary_contract=ProviderGoldenContract(
                route_kind="html",
                content_prefix="text/html",
                source="ieee_html",
                primary_marker=trace_event("fulltext", "ieee_html", "ok"),
            ),
            fallback_contracts={
                "pdf_fallback": ProviderGoldenContract(
                    route_kind="pdf_fallback",
                    content_prefix="application/pdf",
                    source="ieee_pdf",
                    primary_marker=trace_event("fulltext", "ieee_pdf_fallback", "ok"),
                ),
            },
        )
    )
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="iop",
            build_article=_build_browser_workflow_article,
            lightweight_summary=_lightweight_atypon_browser_workflow_summary,
            primary_contract=ProviderGoldenContract(
                route_kind="html",
                content_prefix="text/html",
                source="iop_html",
                primary_marker=trace_event("fulltext", "iop_html", "ok"),
            ),
            fallback_contracts={
                "pdf_fallback": ProviderGoldenContract(
                    route_kind="pdf_fallback",
                    content_prefix="application/pdf",
                    source="iop_pdf",
                    primary_marker=trace_event("fulltext", "iop_pdf_fallback", "ok"),
                ),
            },
        )
    )
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="copernicus",
            build_article=_build_copernicus_article,
            lightweight_summary=_lightweight_copernicus_summary,
            primary_contract=ProviderGoldenContract(
                route_kind="xml",
                content_prefix="application/xml",
                source="copernicus_xml",
                primary_marker=trace_event("fulltext", "copernicus_xml", "ok"),
            ),
            fallback_contracts={
                "pdf_fallback": ProviderGoldenContract(
                    route_kind="pdf_fallback",
                    content_prefix="application/pdf",
                    source="copernicus_pdf",
                    primary_marker=trace_event(
                        "fulltext", "copernicus_pdf_fallback", "ok"
                    ),
                ),
            },
        )
    )
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="mdpi",
            build_article=_build_browser_workflow_article,
            lightweight_summary=_lightweight_mdpi_summary,
            primary_contract=ProviderGoldenContract(
                route_kind="html",
                content_prefix="text/html",
                source="mdpi_html",
                primary_marker=trace_event("fulltext", "mdpi_html", "ok"),
            ),
            fallback_contracts={
                "pdf_fallback": ProviderGoldenContract(
                    route_kind="pdf_fallback",
                    content_prefix="application/pdf",
                    source="mdpi_pdf",
                    primary_marker=trace_event("fulltext", "mdpi_pdf_fallback", "ok"),
                ),
            },
        )
    )
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="arxiv",
            build_article=_build_arxiv_article,
            lightweight_summary=_lightweight_arxiv_summary,
            primary_contract=ProviderGoldenContract(
                route_kind="html",
                content_prefix="text/html",
                source="arxiv_html",
                primary_marker=trace_event("fulltext", "arxiv_html", "ok"),
            ),
            fallback_contracts={
                "pdf_fallback": ProviderGoldenContract(
                    route_kind="pdf_fallback",
                    content_prefix="application/pdf",
                    source="arxiv_pdf",
                    primary_marker=trace_event("fulltext", "arxiv_pdf_fallback", "ok"),
                ),
            },
        )
    )
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="royalsocietypublishing",
            build_article=_build_royalsocietypublishing_article,
            lightweight_summary=_lightweight_royalsocietypublishing_summary,
            primary_contract=ProviderGoldenContract(
                route_kind="html",
                content_prefix="text/html",
                source="royalsocietypublishing_html",
                primary_marker=trace_event(
                    "fulltext", "royalsocietypublishing_html", "ok"
                ),
            ),
            fallback_contracts={
                "pdf_fallback": ProviderGoldenContract(
                    route_kind="pdf_fallback",
                    content_prefix="application/pdf",
                    source="royalsocietypublishing_pdf",
                    primary_marker=trace_event(
                        "fulltext", "royalsocietypublishing_pdf_fallback", "ok"
                    ),
                ),
            },
        )
    )
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="oxfordacademic",
            build_article=_build_oxfordacademic_article,
            lightweight_summary=_lightweight_oxfordacademic_summary,
            primary_contract=ProviderGoldenContract(
                route_kind="html",
                content_prefix="text/html",
                source="oxfordacademic_html",
                primary_marker=trace_event("fulltext", "oxfordacademic_html", "ok"),
            ),
            fallback_contracts={
                "pdf_fallback": ProviderGoldenContract(
                    route_kind="pdf_fallback",
                    content_prefix="application/pdf",
                    source="oxfordacademic_pdf",
                    primary_marker=trace_event(
                        "fulltext", "oxfordacademic_pdf_fallback", "ok"
                    ),
                ),
            },
        )
    )
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="plos",
            build_article=_build_plos_article,
            lightweight_summary=_lightweight_plos_summary,
            primary_contract=ProviderGoldenContract(
                route_kind="xml",
                content_prefix=("application/xml", "text/xml"),
                source="plos_xml",
                primary_marker=trace_event("fulltext", "plos_xml", "ok"),
            ),
            fallback_contracts={
                "pdf_fallback": ProviderGoldenContract(
                    route_kind="pdf_fallback",
                    content_prefix="application/pdf",
                    source="plos_pdf",
                    primary_marker=trace_event("fulltext", "plos_pdf_fallback", "ok"),
                ),
            },
        )
    )
    register_golden_corpus_adapter(
        GoldenCorpusAdapter(
            provider="frontiers",
            build_article=_build_frontiers_article,
            lightweight_summary=_lightweight_frontiers_summary,
            primary_contract=ProviderGoldenContract(
                route_kind="xml",
                content_prefix=("application/xml", "text/xml"),
                source="frontiers_xml",
                primary_marker=trace_event("fulltext", "frontiers_xml", "ok"),
            ),
            fallback_contracts={
                "pdf_fallback": ProviderGoldenContract(
                    route_kind="pdf_fallback",
                    content_prefix="application/pdf",
                    source="frontiers_pdf",
                    primary_marker=trace_event(
                        "fulltext", "frontiers_pdf_fallback", "ok"
                    ),
                ),
            },
        )
    )


_register_golden_corpus_adapters()


def expected_summary_from_article(article) -> dict[str, Any]:
    abstract_sections = [
        section for section in article.sections if section.kind == "abstract"
    ]
    body_sections = [section for section in article.sections if section.kind == "body"]
    data_sections = [
        section for section in article.sections if section.kind == "data_availability"
    ]
    code_sections = [
        section for section in article.sections if section.kind == "code_availability"
    ]
    figure_assets = [
        asset for asset in article.assets if getattr(asset, "kind", "") == "figure"
    ]
    table_assets = [
        asset for asset in article.assets if getattr(asset, "kind", "") == "table"
    ]
    return {
        "has": {
            "title": bool(normalize_text(article.metadata.title)),
            "authors": bool(article.metadata.authors),
            "abstract": bool(normalize_text(article.metadata.abstract))
            or bool(abstract_sections),
            "body": bool(body_sections),
            "figures": bool(figure_assets),
            "references": bool(article.references),
            "data_availability": bool(data_sections),
            "code_availability": bool(code_sections),
        },
        "counts": {
            "sections": len(article.sections),
            "abstract_sections": len(abstract_sections),
            "body_sections": len(body_sections),
            "figures": len(figure_assets),
            "tables": len(table_assets),
            "references": len(article.references),
        },
        "expected_content_kind": article.quality.content_kind,
    }
