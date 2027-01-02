"""Publisher attachment inventories and downloads for both fetch targets."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from time import monotonic
from typing import Any, Literal

from ..acquisition import AcquisitionProvenance
from ..config import resolve_asset_download_concurrency
from ..extraction.html import decode_html
from ..extraction.html._metadata import parse_html_metadata
from ..extraction.html.asset_fields import SOURCE_BINDING_FIELDS, asset_key
from ..extraction.html.assets import (
    SUPPLEMENTARY_KIND,
    AssetDownloadOptions,
    download_assets,
    html_asset_identity_key,
    split_body_and_supplementary_assets,
)
from ..extraction.html.assets.supplementary import attachment_assets
from ..extraction.html.landing import fetch_landing_html
from ..extraction.html.signals import (
    HtmlExtractionFailure,
    detect_html_block,
    summarize_html,
)
from ..extraction.source_ledger import Resource
from ..failure import FailureDiagnostics
from ..http import RequestFailure
from ..http.headers import header_value
from ..models.objects import ObjectRegistry
from ..models.schema import SupplementaryResult
from ..provider_catalog import (
    provider_supports_supplementary,
)
from ..publisher_identity import validate_extracted_identity
from ..reason_codes import ERROR, IDENTITY_MISMATCH, NO_ACCESS, NO_RESULT, NOT_SUPPORTED
from ..runtime import RuntimeContext
from ..source_snapshot import SourceInputs
from ..xml_security import XmlParseFailure, parse_xml
from ._errors import (
    ProviderContent,
    ProviderFailure,
    RawFulltextPayload,
    map_request_failure,
)


def _verify_identity(metadata, observed, *, verified=False):
    validation = validate_extracted_identity(metadata, {}, observed)
    if validation.mismatch or (not verified and validation.status != "match"):
        raise ProviderFailure(
            IDENTITY_MISMATCH if validation.status == "mismatch" else ERROR,
            validation.reason or "Supplementary index identity could not be verified.",
            diagnostics=FailureDiagnostics(
                error_category="identity_"
                + ("mismatch" if validation.status == "mismatch" else "unverified")
            ),
        )


def _html_assets(inputs: SourceInputs, provider: str):
    sources = inputs.sources
    url = sources.resources["primary"].url
    entries = sources.attachment_entries(provider)
    return attachment_assets(entries, url), _unsupported_materials(entries, url)


def _unsupported_materials(entries, url):
    failures = []
    for entry in entries:
        if entry.targets:
            continue
        failure = {
            "kind": "supplementary",
            "source_url": url,
            "reason": "unsupported_media",
            "source_anchor": entry.source.node_path,
        }
        if entry.rule == "unavailable_material" and entry.material_fields:
            failure["source_page_url"] = url
            entry.material_fields(entry, failure)
        failures.append(failure)
    return failures


def _fetch_browser_index(
    client, doi, metadata, context, candidates=None, *, download=False
):
    from .browser_runtime import api as browser_api
    from .browser_runtime.types import (
        BrowserHtmlFetchOptions,
        BrowserHtmlReadiness,
        BrowserRuntimeFailure,
    )
    from .browser_workflow.client import BrowserWorkflowClient

    if isinstance(client, BrowserWorkflowClient):
        deps: Any = client.deps
        profile = client.require_profile()
        runtime = deps.load_runtime_config(client.env, provider=client.name, doi=doi)
        candidates = client.html_candidates(doi, metadata)
        options = BrowserHtmlFetchOptions(
            supplementary_index=True,
            retain_article_page=download,
            blocked_resource_types=profile.blocked_resource_types or None,
            readiness_budget_seconds=profile.supplementary_index_wait_seconds,
        )
    else:
        deps = browser_api
        runtime = deps.load_runtime_config(client.env, provider=client.name, doi=doi)
        options = BrowserHtmlFetchOptions(supplementary_index=True)
    try:
        deps.ensure_runtime_ready(runtime)
        return deps.fetch_html_with_browser(
            candidates,
            publisher=client.name,
            config=runtime,
            runtime_context=context,
            readiness=BrowserHtmlReadiness(wait_for_article_body=False),
            options=options,
        )
    except BrowserRuntimeFailure as exc:
        raise ProviderFailure(
            exc.kind,
            exc.message,
            diagnostics=FailureDiagnostics(
                provider=client.name,
                route="supplementary",
                stage="discovery",
                error_category=exc.kind,
                details=dict(exc.details),
            ),
        ) from exc


def _browser_index(client, doi, metadata, context, *, download=False):
    from .browser_workflow.fetchers.context import runtime_article_page_session

    result = _fetch_browser_index(client, doi, metadata, context, download=download)
    inputs = _material_inputs(result.html, result.final_url)
    observed = parse_html_metadata(
        result.html, result.final_url, original=inputs.sources.roots["primary"]
    )
    _verify_identity(metadata, observed)
    article_session = runtime_article_page_session(context, client.name)
    if article_session is not None:
        article_session.confirm_article(result.final_url)
    else:
        from .browser_runtime.service_client import confirm_article

        confirm_article(context, client.name, result.final_url)
    raw = RawFulltextPayload(
        provider=client.name,
        content=ProviderContent(
            route_kind="html",
            source_url=result.final_url,
            content_type="text/html",
            body=result.html.encode(),
            source_inputs=inputs,
            merged_metadata=metadata,
            browser_context_seed=dict(result.browser_context_seed or {}),
        ),
    )
    assets, failures = _page_materials(client, doi, raw, result.html, context)
    raw.content.extracted_assets.extend(assets)
    raw.content.diagnostics["supplementary_discovery_failures"] = failures
    return raw


def _page_materials(client, doi, raw, html, context):
    url = raw.content.source_url
    if raw.content.source_inputs is None:
        raw.content = replace(raw.content, source_inputs=_material_inputs(html, url))
    inputs = raw.content.source_inputs
    if "primary" not in inputs.sources.resources:
        inputs.sources.add(Resource("primary", "html", html.encode(), url))
    return client.material_page_links(doi, raw, html, context)


def _xml_index(client, doi, metadata, *, context=None):
    try:
        for url in client.supplementary_xml_urls(doi, metadata, context):
            try:
                index = _read_xml_index(client, doi, metadata, url, context=context)
            except (RequestFailure, XmlParseFailure):
                continue
            if index is not None:
                return index
    except ProviderFailure as exc:
        if (
            exc.code not in {NO_RESULT, NO_ACCESS}
            and exc.diagnostics.error_category != "identity_unverified"
        ):
            raise
    return None


def jats_materials(client, doi, metadata, inputs):
    from ._jats_blocks import xml_materials
    from ._jats_metadata import extract_jats_metadata

    observed = extract_jats_metadata(
        inputs.sources.roots["primary"],
        source_url=inputs.sources.resources["primary"].url,
    )
    _verify_identity(metadata, observed["identity_evidence"])
    with inputs.sources.extract(client.name, doi, "supplementary"):
        return xml_materials(inputs.sources, client.name)


def _read_xml_index(client, doi, metadata, url, *, context=None):

    response = client.supplementary_xml_response(url)
    if not response:
        return None
    body = bytes(response.get("body") or b"")
    content_type = header_value(response.get("headers"), "content-type")
    if b"<html" in body[:500].lower() or "html" in content_type:
        return None
    root = parse_xml(body, source="supplementary index", allow_external_doctype=True)
    source_url = str(response.get("url") or url)
    inputs = SourceInputs(primary=body)
    inputs.sources.add(Resource("primary", "xml", body, source_url), root=root)
    assets, diagnostics = client.supplementary_xml_assets(
        doi, metadata, inputs, context
    )
    return RawFulltextPayload(
        provider=client.name,
        content=ProviderContent(
            route_kind="xml",
            source_url=source_url,
            content_type=content_type or "application/xml",
            diagnostics=diagnostics,
            body=body,
            source_inputs=inputs,
            merged_metadata=metadata,
            extracted_assets=assets,
        ),
    )


def _material_inputs(html: str, url: str) -> SourceInputs:
    inputs = SourceInputs()
    inputs.record_html(html, url)
    return inputs


def _http_index(client, doi, metadata, context, *, download):
    url = client.supplementary_landing_url(doi, metadata)
    result = fetch_landing_html(
        url,
        transport=client.transport,
        headers={"User-Agent": client.user_agent, "Accept": "text/html"},
        retry_on_transient=True,
    )

    inputs = _material_inputs(result.html_text, result.final_url)
    _verify_landing(client, metadata, result, inputs)
    assets, discovery_failures = _html_assets(inputs, client.name)
    return RawFulltextPayload(
        provider=client.name,
        content=ProviderContent(
            route_kind="html",
            source_url=result.final_url,
            content_type="text/html",
            body=result.html_text.encode(),
            source_inputs=inputs,
            merged_metadata=metadata,
            extracted_assets=assets,
            diagnostics={"supplementary_discovery_failures": discovery_failures},
        ),
    )


def _verify_landing(client, metadata, result, inputs):
    blocked = detect_html_block(
        "",
        summarize_html(inputs.sources.roots["primary"]),
        result.status_code,
        html_text=result.html_text,
        response_headers=result.headers,
        include_paywall_text=False,
    )
    if blocked is not None:
        raise ProviderFailure(
            NO_ACCESS if blocked.reason != "publisher_not_found" else ERROR,
            blocked.message,
            diagnostics=FailureDiagnostics(
                provider=client.name,
                route="supplementary",
                stage="discovery",
                error_category=blocked.reason,
            ),
        )
    _verify_identity(metadata, result.metadata)


def _inventory_status(assets, failures):
    return "incomplete" if failures else "complete" if assets else "empty"


def supplementary_result_from_index(
    raw: RawFulltextPayload, *, separate_discovery: bool
) -> SupplementaryResult:
    assets = [
        {
            **asset,
            "source_page_url": asset.get("source_page_url") or raw.content.source_url,
        }
        for asset in raw.content.extracted_assets
    ]
    discovery_failures = raw.content.diagnostics.get(
        "supplementary_discovery_failures", []
    )
    result = SupplementaryResult(
        assets=assets,
        asset_failures=[] if separate_discovery else discovery_failures,
        discovery_failures=discovery_failures if separate_discovery else [],
        discovery_complete=not discovery_failures,
        discovery_status=raw.content.diagnostics.get(
            "supplementary_discovery_status",
            _inventory_status(assets, discovery_failures),
        ),
        identity_verified=raw.content.diagnostics.get(
            "supplementary_identity_verified", True
        ),
        source_urls=[
            raw.content.source_url,
            *raw.content.diagnostics.get("supplementary_index_urls", []),
        ],
    )
    if raw.content.source_inputs:
        sources = raw.content.source_inputs.sources
        result.__dict__["_sources"] = sources
    return result


def _unresolved_material(result, asset):
    return any(
        failure.get("reason") == "supplementary_url_unresolved"
        and failure.get("source_href") == asset.get("source_href")
        for failure in result.discovery_failures
    )


def finalize_supplementary_archive(result, downloaded, *, reused=(), embedded=()):
    local = {}
    for item in [*reused, *downloaded.get("assets", [])]:
        if key := asset_key(item):
            local[key] = item
    for asset in [*result.assets, *embedded]:
        if (key := asset_key(asset)) and (match := local.get(key)):
            identity = {
                k: v
                for k, v in asset.items()
                if k
                in {
                    "kind",
                    *SOURCE_BINDING_FIELDS,
                    "origins",
                    "source_href",
                    "key",
                    "heading",
                    "caption",
                    "section",
                    "asset_order",
                    "source_page_url",
                    "title",
                    "source_order",
                    "dom_id",
                    "image_id",
                    "source_url_sha256",
                }
            }
            asset.update(match)
            asset.update(identity)
    for asset in result.assets:
        if (
            asset.get("kind") == "table"
            and asset.get("no_binary_required")
            and not asset.get("url")
        ):
            asset["archive_state"] = "structured"
        elif not asset.get("path"):
            asset["archive_state"] = "not_archived"
            if not _unresolved_material(result, asset):
                asset["not_archived_reason"] = (
                    "No local file was delivered for this material."
                )
        else:
            asset.pop("archive_state", None)
            asset.pop("not_archived_reason", None)
    result.asset_failures.extend(downloaded.get("asset_failures", []))


def verified_material_html(content, metadata, verified):
    html = decode_html(content.body, content_type=content.content_type)
    sources = content.source_inputs.sources if content.source_inputs else None
    original = sources.roots.get("primary") if sources else None
    observed = parse_html_metadata(html, content.source_url, original=original)
    _verify_identity(metadata, observed, verified=verified)
    return html, sources


def article_materials(client, doi, metadata, raw, context, verified):
    content = raw.content
    url = content.source_url
    _, assets = split_body_and_supplementary_assets(content.extracted_assets)
    failures = []
    if "html" in content.content_type.lower():
        _, sources = verified_material_html(content, metadata, verified)
        verified = True
        if sources:
            failures = _unsupported_materials(
                sources.attachment_entries(client.name), url
            )
    return assets, failures, verified, url


def _attached_index(client, doi, metadata, raw, context):
    content = raw.content
    verified = content.diagnostics.get("identity", {}).get("status") == "match"
    assets, failures, verified, url = client.attached_materials(
        doi, metadata, raw, context, verified
    )
    if not verified and not failures:
        failures = [{"kind": "supplementary", "reason": "identity_unverified"}]
    return RawFulltextPayload(
        provider=client.name,
        content=replace(
            raw.content,
            source_url=url,
            extracted_assets=assets,
            diagnostics={
                "supplementary_identity_verified": verified,
                "supplementary_discovery_failures": failures,
                "supplementary_index_urls": content.diagnostics.get(
                    "supplementary_index_urls", []
                ),
            },
        ),
    )


def attached_supplementary(client, doi, metadata, raw, output_dir, context):
    """Use the verified article and its provider-owned index before scheduling files."""
    metadata = {**metadata, "doi": doi}
    operation: Literal["download", "index"] = (
        "download" if output_dir is not None else "index"
    )
    index = client.cached_material_index(doi, context)
    try:
        if client.separate_material_index(raw):
            result, _ = fetch_provider_supplementary(
                client, doi, metadata, output_dir, context=context, index=index
            )
            # Only the independent supplementary target serializes an index registry.
            result.object_registry = None
            return result
        if index is None:
            index = _attached_index(client, doi, metadata, raw, context)
        result = supplementary_result_from_index(index, separate_discovery=True)
        result.operation = operation
        return result
    except (
        ProviderFailure,
        RequestFailure,
        HtmlExtractionFailure,
        XmlParseFailure,
    ) as exc:
        return SupplementaryResult(
            operation=operation,
            discovery_status="incomplete",
            discovery_failures=[
                {
                    "kind": "supplementary",
                    "reason": getattr(exc, "code", None)
                    or getattr(exc, "reason", None)
                    or "supplementary_discovery_failed",
                    "message": str(exc),
                }
            ],
            source_urls=[raw.content.source_url],
        )


def finish_attached_supplementary(client, result, downloaded_assets, failures):
    result.assets = client.public_materials(result.assets)
    result.discovery_failures = client.public_materials(result.discovery_failures)
    if result.operation == "download":
        _, downloaded = split_body_and_supplementary_assets(downloaded_assets)
        _, failed = split_body_and_supplementary_assets(failures)
        finalize_supplementary_archive(
            result,
            {
                "assets": downloaded,
                "asset_failures": [
                    f for f in failed if f not in result.discovery_failures
                ],
            },
        )
        failed_keys = {key for f in result.asset_failures if (key := asset_key(f))}
        for asset in result.assets:
            if (
                not asset.get("path")
                and asset.get("archive_state") != "structured"
                and not _unresolved_material(result, asset)
                and asset_key(asset) not in failed_keys
            ):
                result.asset_failures.append(
                    {
                        "kind": "supplementary",
                        **{k: asset[k] for k in SOURCE_BINDING_FIELDS if k in asset},
                        "reason": "asset_not_archived",
                        "source_url": html_asset_identity_key(asset),
                    }
                )


def _declare_materials(client, registry, assets, sources):
    """Bind an independently acquired material index to its declared files."""
    for position, asset in enumerate(assets):
        asset["source_order"] = position
        asset.setdefault("section", "supplementary")
    declarations = client.material_declarations(assets, sources)
    registry.declare(declarations)
    for asset, source in zip(assets, declarations, strict=True):
        if asset is not source:
            for key in ("object_id", "source_anchor", "asset_id", "representation_id"):
                if key in source:
                    asset[key] = source[key]
    return client.project_materials(registry, assets, sources)


def fetch_provider_supplementary(
    client: Any,
    doi: str,
    metadata: Mapping[str, Any],
    output_dir: Path | None,
    *,
    context: RuntimeContext,
    index: RawFulltextPayload | None = None,
):
    """Return materials and index provenance; never construct an ArticleModel."""
    if not provider_supports_supplementary(client.name):
        raise ProviderFailure(
            NOT_SUPPORTED, f"{client.name} does not support supplementary retrieval."
        )
    context.raise_if_cancelled()
    discovery_started = monotonic()
    try:
        raw = index or client.supplementary_index(
            doi,
            metadata,
            context,
            download=output_dir is not None and context.asset_profile != "none",
        )
    except RequestFailure as exc:
        failure = map_request_failure(exc)
        if failure.code == NO_RESULT:
            failure = failure.with_updates(code=ERROR)
        raise failure from exc
    result = supplementary_result_from_index(
        raw, separate_discovery=client.separate_discovery_failures
    )
    if client.time_material_discovery:
        result.discovery_ms = round((monotonic() - discovery_started) * 1000, 3)
    assets = result.assets
    browser_used = raw.content.diagnostics.get("supplementary_browser_used", False)
    acquisition = AcquisitionProvenance(
        provider=client.name,
        route=raw.content.route_name or "supplementary",
        representation="xml" if raw.content.route_kind == "xml" else "html",
        transport="browser"
        if client.browser_material_index
        or browser_used
        or raw.content.browser_context_seed
        else "http",
        fallback_used=browser_used,
    )
    sources = result.__dict__.get("_sources")
    registry = sources.registry if sources and client.reuse_material_registry else None
    if registry is None:
        registry = ObjectRegistry(
            doi or result.source_urls[0],
            client.name,
            result.source_urls[0],
            acquisition.representation,
            result.discovery_complete,
        )
    registry.discovery_complete = result.discovery_complete
    embedded = _declare_materials(client, registry, assets, sources)
    result.object_registry = registry
    if output_dir is None or context.asset_profile == "none":
        result.operation = "index"
        result.assets = [
            {
                **asset,
                "archive_state": "not_archived",
                "not_archived_reason": asset["not_archived_reason"]
                if _unresolved_material(result, asset)
                else "Downloads were not requested or artifact storage is disabled.",
            }
            for asset in assets
        ]
        result.assets = client.public_materials(result.assets)
        result.object_registry = registry.for_article([], assets, [], "none")
        result.strip_transfer_credentials()
        return result, acquisition
    result.operation = "download"
    if not assets:
        result.strip_transfer_credentials()
        return result, acquisition
    context.raise_if_cancelled()
    # Images inside a material belong in its IR and on disk. They are not
    # additional publisher controls in the user's supplementary index.
    if embedded:
        assets = [*assets, *embedded]
    reused = []
    archive = context.get_session_cache(
        ("supplementary-reuse", doi.lower()), copy_value=False
    )
    if archive is not None:
        assets, reused = archive.select(assets, output_dir, context.artifact_store)
    if not assets:
        downloaded: Mapping[str, Any] = {"assets": [], "asset_failures": []}
    else:
        downloaded = client.download_materials(
            doi, metadata, raw, assets, output_dir, result, context
        )
    finalize_supplementary_archive(result, downloaded, reused=reused, embedded=embedded)
    result.assets = client.public_materials(result.assets)
    result.asset_failures = client.public_materials(result.asset_failures)
    result.object_registry = registry.for_article(
        [], [*result.assets, *embedded], result.asset_failures, "all"
    )
    result.strip_transfer_credentials()
    return result, acquisition


def download_material_files(
    client,
    doi,
    assets,
    output_dir,
    context,
    *,
    headers=None,
    candidate_headers_filter=None,
    sensitive_headers=(),
):
    return download_assets(
        SUPPLEMENTARY_KIND,
        client.transport,
        article_id=doi,
        assets=assets,
        output_dir=output_dir,
        user_agent=client.user_agent,
        asset_profile="all",
        options=AssetDownloadOptions(
            headers=headers,
            candidate_headers_filter=candidate_headers_filter,
            sensitive_headers=sensitive_headers,
            runtime_context=context,
            artifact_store=context.artifact_store,
            asset_budget=context.asset_budget,
            provider_name=client.name,
            asset_download_concurrency=resolve_asset_download_concurrency(context.env),
        ),
    )
