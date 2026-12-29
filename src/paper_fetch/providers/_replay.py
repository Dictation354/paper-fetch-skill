"""Run extraction on verified source bytes without provider acquisition or recovery."""

from __future__ import annotations

import json
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any

from ..runtime import RuntimeContext
from ..source_snapshot import SourceSnapshotBundle
from ._payloads import build_provider_payload
from .base import RawFulltextPayload


def _pdf_payload(
    bundle: SourceSnapshotBundle, context: RuntimeContext
) -> RawFulltextPayload:
    from ._pdf_common import (
        pdf_asset_output_dir,
        pdf_asset_profile_from_context,
        render_pdf_markdown_result,
    )

    info = bundle.info
    assert bundle.primary is not None
    with tempfile.TemporaryDirectory(prefix="paper-fetch-reextract-") as directory:
        path = Path(directory) / "article.pdf"
        path.write_bytes(bundle.primary)
        rendered = render_pdf_markdown_result(
            path,
            asset_profile=pdf_asset_profile_from_context(context),
            asset_output_dir=pdf_asset_output_dir(context, doi=info["doi"]),
            source_url=info["source_url"],
        )
    diagnostics = {}
    if failure := info["parameters"].get("html_failure"):
        diagnostics["html_failure"] = failure
    return build_provider_payload(
        provider=info["provider"],
        route_kind=info["route_kind"],
        route_name=info["route_name"],
        source_url=info["source_url"],
        content_type=info["content_type"],
        body=bundle.primary,
        markdown_text=rendered.markdown_text,
        extracted_assets=rendered.assets,
        merged_metadata=bundle.metadata,
        diagnostics=diagnostics,
    )


def extract_source_payload(
    client: Any, bundle: SourceSnapshotBundle, context: RuntimeContext
) -> RawFulltextPayload:
    info = bundle.info
    assert bundle.primary is not None
    if client.name == "arxiv":
        from ._arxiv_metadata import _minimal_arxiv_metadata

        derived = _minimal_arxiv_metadata(
            info["parameters"]["arxiv_id"], doi=info["doi"], metadata=bundle.metadata
        )
        payload = (
            _pdf_payload(bundle, context)
            if info["representation"] == "pdf"
            else client._extract_html_payload(
                derived, bundle.primary, info["source_url"], info["content_type"]
            )
        )
        abstract = bundle.resources.get("abstract.json")
        return client._payload_with_abstract_metadata(
            payload,
            derived_metadata=derived,
            abstract_metadata=json.loads(abstract) if abstract else None,
            metadata_warnings=[],
        )
    if info["representation"] == "pdf":
        return _pdf_payload(bundle, context)
    if info["representation"] == "xml":
        return _xml_payload(client, bundle, context)
    if client.name == "ieee":
        return _ieee_html(bundle, context)
    if client.name == "innovation":
        from bs4 import BeautifulSoup

        from ..extraction.html.parsing import choose_parser
        from .innovation import _landing_metadata

        html = bundle.resources["landing.html"].decode()
        url = info["source_url"]
        page = BeautifulSoup(html, choose_parser())
        metadata = _landing_metadata(html, page, url, info["doi"], bundle.metadata)
        return client._extract_html_payload(
            info["doi"],
            url,
            html,
            bundle.primary.decode(),
            page,
            metadata,
            info["parameters"]["body_url"],
        )
    if client.name == "springer":
        from ._springer_html import replay_springer_html

        return replay_springer_html(client, bundle, context)
    body = bundle.primary
    if client.name == "tandf":
        from ._tandf_tables import replay_table_inputs

        body = replay_table_inputs(
            body.decode(info["charset"]),
            info["parameters"].get("table_csv", {}),
            bundle.resources,
        ).encode(info["charset"])
    if document := bundle.resources.get("main-document.html"):
        if client.name == "wiley":
            from ._wiley_html import apply_document_mathml as restore
        elif client.name == "cambridge":
            from ._cambridge_html import apply_document_tex as restore
        else:
            raise ValueError("Unexpected formula evidence.")
        body = restore(
            body.decode(), document.decode(), info["source_url"], info["doi"]
        ).encode()
    from .browser_workflow.client import BrowserWorkflowClient

    markdown = None
    diagnostics = {}
    if isinstance(client, BrowserWorkflowClient) and info["representation"] == "html":
        from ..extraction.html.signals import HtmlExtractionFailure
        from ..quality.access_boundary import propagate_paywall

        try:
            markdown, extraction = client.html_to_markdown(
                body.decode(info["charset"]),
                info["source_url"],
                metadata=bundle.metadata,
                context=context,
            )
        except HtmlExtractionFailure as exc:
            propagate_paywall(exc)
            if exc.partial_extraction is None:
                raise
            markdown, extraction = exc.partial_extraction
        diagnostics = {
            "extraction": dict(extraction),
            "availability_diagnostics": extraction.get("availability_diagnostics"),
        }
    return build_provider_payload(
        provider=client.name,
        route_kind=info["route_kind"],
        route_name=info["route_name"],
        source_url=info["source_url"],
        content_type=info["content_type"] + "; charset=" + info["charset"],
        body=body,
        markdown_text=markdown,
        diagnostics=diagnostics,
    )


def _xml_payload(
    client: Any, bundle: SourceSnapshotBundle, context: RuntimeContext
) -> RawFulltextPayload:
    info = bundle.info
    doi, url, mime = info["doi"], info["source_url"], info["content_type"]
    parameters = info["parameters"]
    body = bundle.primary
    assert body is not None
    if client.name == "plos":
        return client._extract_xml_payload(
            doi,
            bundle.metadata,
            body,
            url,
            mime,
            parameters["journal_path"],
            parameters["discovery_reason"],
        )
    if client.name == "frontiers":
        from ._frontiers_assets import apply_original_graphics, apply_supplementary_urls
        from ._frontiers_routes import _frontiers_original_graphics_from_landing
        from ._frontiers_xml import extract_xml_payload

        payload = extract_xml_payload(
            client,
            doi,
            bundle.metadata,
            body,
            url,
            mime,
            parameters["landing_url"],
            parameters["discovery_reason"],
        )
        if landing := bundle.resources.get("landing.html"):
            originals = _frontiers_original_graphics_from_landing(landing.decode())
            payload.content = apply_original_graphics(payload.content, originals)
        if attachments := bundle.resources.get("supplemental-data.json"):
            assets = apply_supplementary_urls(
                payload.content.extracted_assets, doi, json.loads(attachments)
            )
            payload.content = replace(payload.content, extracted_assets=assets)
        return payload
    if client.name == "copernicus":
        from ..extraction.html._metadata import merge_html_metadata, parse_html_metadata
        from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS

        metadata = dict(bundle.metadata)
        landing_url = parameters["landing_url"]
        if landing := bundle.resources.get("landing.html"):
            metadata = dict(
                merge_html_metadata(
                    metadata, parse_html_metadata(landing.decode(), landing_url)
                )
            )
        metadata.setdefault("doi", doi)
        metadata.setdefault("landing_page_url", landing_url)
        payload, rejection = client._extract_xml_payload(doi, metadata, body, url, mime)
        if rejection:
            payload.content.diagnostics["extraction"]["quality_flags"] = [
                QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
            ]
        return payload
    if client.name == "elsevier":
        from ._elsevier_reference_completion import replay_reference_dois
        from ._elsevier_xml import (
            elsevier_xml_root_from_payload,
            extract_elsevier_xml_identity,
        )
        from .base import PreparedFetchResultPayload

        root = elsevier_xml_root_from_payload(body, context=context, source_url=url)
        diagnostics = extract_elsevier_xml_identity(
            body, xml_root=root, context=context, source_url=url
        )
        if evidence := bundle.resources.get("reference_completion.json"):
            diagnostics["reference_doi_completion"] = replay_reference_dois(
                doi, root, json.loads(evidence)
            )
        payload = build_provider_payload(
            provider=client.name,
            route_kind=info["route_kind"],
            route_name=info["route_name"],
            source_url=url,
            content_type=mime,
            body=body,
            diagnostics=diagnostics,
        )
        client._official_payload_is_usable(
            bundle.metadata,
            PreparedFetchResultPayload(raw_payload=payload),
            context=context,
        )
        return payload
    raise ValueError(f"Unsupported XML source for {client.name}.")


def _ieee_html(
    bundle: SourceSnapshotBundle, context: RuntimeContext
) -> RawFulltextPayload:
    from ._ieee_html_payload import apply_multimedia, build_ieee_html_payload
    from ._ieee_metadata import (
        IeeeLandingAttempt,
        _merge_ieee_metadata,
        replay_references,
    )
    from ._ieee_supplementary import _supplementary_assets_from_ieee_multimedia_payload

    info = bundle.info
    assert bundle.primary is not None
    params = info["parameters"]
    landing = json.loads(bundle.resources["landing.json"])
    url = params["landing_url"]
    metadata = _merge_ieee_metadata(bundle.metadata, landing, url)
    metadata["doi"] = metadata.get("doi") or info["doi"]
    metadata["article_number"] = metadata["articleNumber"] = params["article_number"]
    if pages := bundle.resources.get("references.json"):
        if references := replay_references(
            json.loads(pages), params["reference_count"]
        ):
            metadata["references"] = references
    attempt = IeeeLandingAttempt(
        normalized_doi=info["doi"],
        landing_url=url,
        response_url=url,
        html_text="",
        merged_metadata=metadata,
        article_number=params["article_number"],
        landing_metadata=landing,
    )
    payload = build_ieee_html_payload(
        provider_name="ieee",
        landing_attempt=attempt,
        context=context,
        html_text=bundle.primary.decode(info["charset"]),
        source_url=info["source_url"],
        requested_url=params["requested_url"],
        response_status=200,
        response_headers={},
        browser_context_seed={},
        reason="Re-extracted IEEE source.",
        browser_diagnostics={} if info["route_name"] == "browser_html" else None,
    )
    if multimedia := bundle.resources.get("multimedia.json"):
        apply_multimedia(
            payload,
            _supplementary_assets_from_ieee_multimedia_payload(
                json.loads(multimedia), params["multimedia_url"]
            ),
        )
    return payload
