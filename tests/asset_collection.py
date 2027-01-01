"""Offline discovery of the fixed asset collection using existing provider owners."""

import json
from pathlib import Path

import paper_fetch.providers.elsevier as elsevier
from paper_fetch.providers import _springer_markdown
from tests.golden_criteria import golden_criteria_sample_for_doi


def xml_payload(row, client):
    """The collection exercises the same publisher payload boundary as replay."""
    from paper_fetch.providers import _frontiers_xml, plos
    from paper_fetch.providers.base import (
        PreparedFetchResultPayload,
        ProviderContent,
        RawFulltextPayload,
    )

    doi = row["doi"]
    url = row["source_url"]
    meta = {"doi": doi}
    raw = Path(row["source_input"]).read_bytes()
    if row["provider"] == "frontiers":
        landing = golden_criteria_sample_for_doi(doi).get("landing_url", url)
        return _frontiers_xml.extract_xml_payload(
            client, doi, meta, raw, url, "text/xml", landing, "canonical"
        )
    if row["provider"] == "plos":
        return client._extract_xml_payload(
            doi,
            meta,
            raw,
            url,
            "text/xml",
            plos._plos_journal_path(doi),
            "versioned_mapping",
        )
    if row["provider"] == "copernicus":
        return client._extract_xml_payload(doi, meta, raw, url, "text/xml")[0]
    payload = RawFulltextPayload(
        provider="elsevier",
        content=ProviderContent(
            route_kind="official",
            route_name="xml_api",
            source_url=url,
            content_type="text/xml",
            body=raw,
            merged_metadata=meta,
        ),
    )
    client._official_payload_is_usable(
        meta, PreparedFetchResultPayload(raw_payload=payload)
    )
    return payload


def discover_assets(row):
    doi = row["doi"]
    raw = Path(row["source_input"]).read_bytes().decode("utf-8")
    source_url = row["source_url"]
    from paper_fetch.providers import (
        _ieee_html,
        _oxfordacademic_html,
        _royalsocietypublishing_html,
        copernicus,
        frontiers,
        plos,
    )
    from paper_fetch.providers.browser_workflow.asset_download import (
        plan_browser_asset_download,
    )
    from tests.support._paper_fetch_support import FixtureHtmlTransport
    from tests.support.acquired_article_assets import CLIENTS

    s = golden_criteria_sample_for_doi(doi)
    provider = row["provider"]
    if provider in {"plos", "copernicus", "frontiers", "elsevier"}:
        cls = {
            "frontiers": frontiers.FrontiersClient,
            "plos": plos.PlosClient,
            "copernicus": copernicus.CopernicusClient,
            "elsevier": elsevier.ElsevierClient,
        }[provider]
        client = cls(
            FixtureHtmlTransport({}), {"ELSEVIER_API_KEY": "offline-placeholder"}
        )
        payload = xml_payload(row, client)
        assets = payload.content.extracted_assets
        if provider == "plos":
            for asset in assets:
                if asset["kind"] == "supplementary" and (
                    identifier := plos._doi_asset_id(asset.get("original_url") or "")
                ):
                    asset["url"] = plos._plos_supplementary_file_url(identifier)
        return assets
    if provider == "springer":
        return _springer_markdown.extract_html_payload(raw, source_url)[
            "extracted_assets"
        ]
    if provider == "oxfordacademic":
        return _oxfordacademic_html.extract_markdown(
            raw, source_url, metadata={"doi": doi}, asset_profile="all"
        ).extracted_assets
    if provider == "royalsocietypublishing":
        return _royalsocietypublishing_html.extract_markdown(
            raw, source_url, asset_profile="all"
        ).extracted_assets
    if provider == "ieee":
        assets = _ieee_html._extract_ieee_html(
            raw, source_url, metadata={"doi": doi}
        ).extracted_assets
        if "multimedia.json" in s["assets"]:
            from paper_fetch.providers._ieee_supplementary import (
                _supplementary_assets_from_ieee_multimedia_payload,
            )

            assets += _supplementary_assets_from_ieee_multimedia_payload(
                json.loads(Path(s["assets"]["multimedia.json"]).read_text()),
                source_url=source_url,
            )
        return assets
    if not row["include_body"]:
        from paper_fetch.providers.supplementary import _html_assets, _material_inputs

        assets, failures = _html_assets(_material_inputs(raw, source_url), provider)
        assert not failures
        return assets
    transport = FixtureHtmlTransport({})
    client = CLIENTS[provider](transport, {})
    _, extraction = client.extract_markdown(raw, source_url, metadata={"doi": doi})
    plan = plan_browser_asset_download(
        article_id=doi,
        output_dir=Path("."),
        client=client,
        asset_profile="body" if provider == "iop" else "all",
        assets=extraction["extracted_assets"],
    )
    return plan.body_assets + plan.supplementary_assets


def collection_fixture(row):
    """Select the exact bytes used to record the downloads, including older HTML."""
    from dataclasses import replace

    from tests.golden_corpus import golden_corpus_fixture_for_doi

    fixture = golden_corpus_fixture_for_doi(row["doi"])
    sample = dict(fixture.sample)
    sample.pop("captured_source_path", None)
    route = "xml" if row["source_input"].endswith(".xml") else "html"
    sample["baseline_input"] = {
        "path": row["source_input"],
        "source_url": row["source_url"],
        "route_kind": route,
        "content_type": "text/" + route,
        "acquisition_route": "direct_html" if route == "html" else "xml",
    }
    return replace(fixture, sample=sample)
