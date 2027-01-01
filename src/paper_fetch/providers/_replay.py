"""Run extraction on verified source bytes without provider acquisition or recovery."""

from __future__ import annotations

import json
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any

from ..extraction.source_ledger import Resource
from ..runtime import RuntimeContext
from ..source_snapshot import SourceInputs, SourceSnapshotBundle
from ._payloads import build_provider_payload
from ._registry import browser_page_policy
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
            _pdf_payload(bundle, context) if info["representation"] == "pdf" else None
        )
        page = None
        metadata: dict[str, Any] | None
        if info["representation"] == "html" and (
            raw := bundle.resources.get("arxiv-abstract.html")
        ):
            from bs4 import BeautifulSoup

            from ._arxiv_metadata import metadata_from_abstract

            root = BeautifulSoup(raw.decode("utf-8"), "lxml")
            metadata = dict(
                metadata_from_abstract(root, info["parameters"]["arxiv_id"])
            )
            page = root, raw
        else:
            retained = bundle.resources.get("abstract.json")
            metadata = json.loads(retained) if retained else None
        if payload is None:
            payload = client._extract_html_payload(
                derived,
                bundle.primary,
                info["source_url"],
                info["content_type"],
                catalogue=metadata if page else None,
            )
        return client._payload_with_abstract_metadata(
            payload,
            derived_metadata=derived,
            abstract_metadata=metadata,
            metadata_warnings=[],
            abstract_page=page,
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
            bundle.resources.get("response.json"),
        )
    if client.name == "springer":
        from ._springer_html import replay_springer_html

        return replay_springer_html(client, bundle, context)
    body = bundle.primary
    inputs = SourceInputs(
        primary=body, parameters=info["parameters"], resources=bundle.resources
    )
    inputs.sources.add(Resource("primary", "html", body, info["source_url"]))
    policy = browser_page_policy(client.name)
    if policy.register_article_inputs:
        policy.register_article_inputs(inputs)
    if policy.replay_article_html:
        body = policy.replay_article_html(inputs, body.decode(info["charset"])).encode(
            info["charset"]
        )
    if document := bundle.resources.get("main-document.html"):
        if client.name not in {"wiley", "cambridge"}:
            raise ValueError("Unexpected formula evidence.")
        inputs.add_resource("main-document.html", document, info["source_url"], "html")
    from .browser_workflow.client import BrowserWorkflowClient

    markdown = None
    sections = None
    assets = []
    diagnostics = {}
    if isinstance(client, BrowserWorkflowClient) and info["representation"] == "html":
        from ..extraction.html.signals import HtmlExtractionFailure
        from ..quality.access_boundary import propagate_paywall

        try:
            with inputs.sources.extract(client.name, info["doi"], info["route_name"]):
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
        fields = dict(extraction)
        sections = fields.pop("body_sections", None)
        assets = fields.pop("extracted_assets", [])
        diagnostics = {
            "extraction": fields,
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
        body_sections=sections,
        extracted_assets=assets,
        source_inputs=inputs,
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
        from ._frontiers_assets import (
            _retained_original_graphics,
            apply_original_graphics,
            apply_supplementary_urls,
        )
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
        inputs = payload.content.source_inputs
        assert inputs is not None
        if landing := bundle.resources.get("landing.html"):
            inputs.add_resource(
                "landing.html", landing, parameters["landing_url"], "html"
            )
        if attachments := bundle.resources.get("supplemental-data.json"):
            from ._frontiers_assets import _landing_article_id, _pending_supplementary

            article_id = parameters.get("frontiers_article_id")
            if article_id is not None:
                if article_id != _landing_article_id(inputs, doi):
                    raise ValueError(
                        "Frontiers attachment number does not match the article page."
                    )
                inputs.parameters["frontiers_article_id"] = article_id
            assets, pending, url = _pending_supplementary(
                payload.content.extracted_assets, doi, article_id=article_id
            )
            entries = json.loads(attachments)
            inputs.add_resource(
                "supplemental-data.json", attachments, url, "json", root=entries
            )
            apply_supplementary_urls(pending, url, entries, inputs)
            payload.content = replace(payload.content, extracted_assets=assets)
        if landing:
            payload.content = apply_original_graphics(
                payload.content, _retained_original_graphics(inputs)
            )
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
        if landing is not None:
            payload.content.source_inputs.add_resource(
                "landing.html", landing, landing_url, "html"
            )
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
        inputs = SourceInputs()
        if evidence := bundle.resources.get("reference_completion.json"):
            retained = json.loads(evidence)
            for match in retained:
                name = match.get("source_name")
                if name and name in bundle.resources and name not in inputs.resources:
                    inputs.add_resource(
                        name, bundle.resources[name], match["source_url"], "json"
                    )
            inputs.add_resource(
                "reference_completion.json", evidence, url, "json", root=retained
            )
            diagnostics["reference_doi_completion"] = replay_reference_dois(
                doi, root, retained
            )
        payload = build_provider_payload(
            provider=client.name,
            route_kind=info["route_kind"],
            route_name=info["route_name"],
            source_url=url,
            content_type=mime,
            body=body,
            diagnostics=diagnostics,
            source_inputs=inputs,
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
    from ._ieee_supplementary import register_multimedia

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
        source_inputs=SourceInputs(
            parameters=dict(params),
            resources={
                name: body
                for name, body in bundle.resources.items()
                if name in {"landing.json", "references.json", "multimedia.json"}
            },
        ),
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
        source_bytes=bundle.primary,
        browser_diagnostics={} if info["route_name"] == "browser_html" else None,
    )
    if multimedia := bundle.resources.get("multimedia.json"):
        apply_multimedia(
            payload,
            register_multimedia(
                json.loads(multimedia),
                params["multimedia_url"],
                raw_body=multimedia,
                inputs=payload.content.source_inputs,
            ),
        )
    return payload
