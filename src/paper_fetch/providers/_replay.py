"""Run extraction on verified source bytes without provider acquisition or recovery."""

from __future__ import annotations

import tempfile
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
    assert bundle.primary is not None
    return client.replay_source(bundle, context)


def replay_document(
    client: Any, bundle: SourceSnapshotBundle, context: RuntimeContext
) -> RawFulltextPayload:
    info = bundle.info
    if info["representation"] == "pdf":
        return _pdf_payload(bundle, context)
    if info["representation"] == "xml":
        raise ValueError(f"Unsupported XML source for {client.name}.")
    assert bundle.primary is not None
    body = bundle.primary
    inputs = SourceInputs(
        primary=body, parameters=info["parameters"], resources=bundle.resources
    )
    inputs.sources.add(Resource("primary", "html", body, info["source_url"]))
    policy = browser_page_policy(client.name)
    if document := inputs.resources.get("main-document.html"):
        if not policy.capture_document:
            raise ValueError("Unexpected formula evidence.")
        inputs.add_resource("main-document.html", document, info["source_url"], "html")
    if policy.register_article_inputs:
        policy.register_article_inputs(inputs)
    if policy.replay_article_html:
        body = policy.replay_article_html(inputs, body.decode(info["charset"])).encode(
            info["charset"]
        )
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
