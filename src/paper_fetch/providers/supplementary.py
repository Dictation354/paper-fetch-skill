"""Publisher attachment inventories and downloads for both fetch targets."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from time import monotonic
from typing import Any, Literal

from bs4 import Tag

from ..acquisition import AcquisitionProvenance
from ..arxiv_id import arxiv_id_from_query, canonical_arxiv_abs_url
from ..auth import require_ams_auth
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
from ..extraction.html.landing import build_landing_html_result, fetch_landing_html
from ..extraction.html.signals import (
    HtmlExtractionFailure,
    detect_html_block,
    summarize_html,
)
from ..extraction.source_ledger import Resource
from ..failure import FailureDiagnostics
from ..http import DEFAULT_TIMEOUT_SECONDS, RequestFailure
from ..http.cache import redact_url_for_diagnostics
from ..http.headers import header_value
from ..models.objects import ObjectRegistry
from ..models.schema import SupplementaryResult
from ..provider_catalog import (
    provider_supports_supplementary,
    provider_xml_path_templates,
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
    return [
        {
            "kind": "supplementary",
            "source_url": url,
            "reason": "unsupported_media",
            "source_anchor": entry.source.node_path,
        }
        for entry in entries
        if not entry.targets
    ]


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
    if client.name == "iop":
        from ._iop_html import extract_supplementary_index_urls

        urls = extract_supplementary_index_urls(
            html, url, doi=doi, sources=inputs.sources
        )
        raw.content.diagnostics["supplementary_index_urls"] = urls
        return client._resolve_supplementary_data_assets(
            doi, raw, urls, context=context
        )
    return _html_assets(inputs, client.name)


def _xml_candidates(client, doi, metadata, *, context=None):
    if client.name == "plos":
        from .plos import _candidate_url

        journal_path, _ = client._resolve_journal_path(doi, metadata)
        yield _candidate_url(
            doi,
            templates=provider_xml_path_templates("plos"),
            journal_path=journal_path,
        )
    elif client.name == "frontiers":
        seen = set()
        for discover_landing in (False, True):
            for route in client.route_candidates(
                doi, metadata, discover_landing=discover_landing, context=context
            ):
                if route.xml_url and route.xml_url not in seen:
                    seen.add(route.xml_url)
                    yield route.xml_url
    elif client.name == "elsevier":
        yield client._official_article_url(doi)


def _xml_index(client, doi, metadata, *, context=None):
    try:
        for url in _xml_candidates(client, doi, metadata, context=context):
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


def _read_xml_index(client, doi, metadata, url, *, context=None):
    from ._jats_metadata import extract_jats_metadata

    headers = (
        client._base_headers("text/xml")
        if client.name == "elsevier"
        else client._xml_headers()
    )
    if client.name == "plos":
        from .plos import _fetch_plos_redirected_response

        response = _fetch_plos_redirected_response(
            client.transport, url, headers=headers
        )
    else:
        response = client.transport.request(
            "GET",
            url,
            headers=headers,
            timeout=60,
            retry_on_transient=True,
            **({"query": {"view": "FULL"}} if client.name == "elsevier" else {}),
        )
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
    if client.name == "elsevier":
        from ._elsevier_xml import (
            extract_elsevier_xml_identity,
            first_xml_child_text,
        )

        identity = extract_elsevier_xml_identity(body, xml_root=root)
        evidence = identity.get("identity_evidence", {})
        _verify_identity(
            metadata,
            {
                **evidence,
                "doi": evidence.get("doi") or first_xml_child_text(root, "doi"),
            },
        )
        from ._elsevier_assets import elsevier_materials

        assets = elsevier_materials(inputs)
    else:
        observed = extract_jats_metadata(root, source_url=source_url)
        _verify_identity(metadata, observed["identity_evidence"])
        from ._jats_blocks import xml_materials

        with inputs.sources.extract(client.name, doi, "supplementary"):
            assets = xml_materials(inputs.sources, client.name)
    if client.name == "plos":
        from .plos import _normalize_plos_supplementary_assets

        assets = _normalize_plos_supplementary_assets(assets)
    diagnostics = {}
    if client.name == "frontiers":
        from ._frontiers_assets import (
            _normalize_frontiers_extracted_assets,
            discover_frontiers_supplementary,
        )

        assets = _normalize_frontiers_extracted_assets(
            assets,
            doi=doi,
            landing_url=str(metadata.get("landing_page_url") or source_url),
        )
        assets, failures = discover_frontiers_supplementary(
            client, assets, doi, inputs=inputs, context=context
        )
        diagnostics["supplementary_discovery_failures"] = failures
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


def _ieee_index(client, doi, metadata, context, attempt=None, *, download=False):
    from ._ieee_metadata import index_landing_responses, landing_input
    from ._ieee_supplementary import fetch_ieee_multimedia_assets
    from ._ieee_url import _article_number_from_metadata, _article_number_from_url

    if attempt is None:
        attempt = client._fetch_landing_attempt(doi, metadata, context=context)
    observed = (
        {}
        if attempt.landing_metadata.get("doi") and attempt.landing_metadata.get("title")
        else parse_html_metadata(attempt.html_text, attempt.response_url)
    )
    _verify_identity(
        metadata,
        {
            "doi": attempt.landing_metadata.get("doi") or observed.get("doi"),
            "title": attempt.landing_metadata.get("title") or observed.get("title"),
        },
    )
    observed_numbers = {
        number
        for number in (
            _article_number_from_metadata(attempt.landing_metadata),
            _article_number_from_url(attempt.response_url),
        )
        if number
    }
    expected_numbers = {
        number
        for number in (
            _article_number_from_metadata(metadata),
            _article_number_from_url(attempt.landing_url),
        )
        if number
    }
    if (
        observed_numbers != {attempt.article_number}
        or expected_numbers - observed_numbers
    ):
        raise ProviderFailure(
            IDENTITY_MISMATCH, "IEEE landing article number mismatch."
        )
    inputs = attempt.source_inputs or _material_inputs(
        attempt.html_text, attempt.response_url
    )
    if not attempt.source_inputs:
        attempt = replace(attempt, source_inputs=inputs)
    if "primary" not in inputs.sources.resources:
        inputs.sources.add(
            Resource(
                "primary", "html", attempt.html_text.encode(), attempt.response_url
            )
        )
    if "landing.json" not in inputs.resources:
        inputs.add_json("landing.json", landing_input(attempt.landing_metadata))
    index_landing_responses(inputs, attempt.response_url)
    assets, failures = _html_assets(inputs, client.name)
    multimedia_url = client._multimedia_url(attempt.article_number)
    diagnostic: dict[str, Any] = {}

    def recover():
        from ._ieee_asset_recovery import recover_multimedia_response
        from .browser_runtime import api as browser_api

        config = browser_api.load_runtime_config(
            context.env if context.env is not None else client.env,
            provider=client.name,
            doi=attempt.normalized_doi,
        )
        return recover_multimedia_response(
            attempt, multimedia_url, context, config, diagnostic
        )

    try:
        assets.extend(
            fetch_ieee_multimedia_assets(
                client.transport,
                attempt,
                multimedia_url=multimedia_url,
                headers=client._multimedia_headers(attempt.response_url),
                recover=recover if download else None,
                runtime_context=context,
                strict=True,
            )
        )
    except (ProviderFailure, RequestFailure, ValueError, TypeError) as exc:
        failures.append(
            {
                "kind": "supplementary",
                "heading": "Multimedia index",
                "source_url": multimedia_url,
                "reason": "ieee_multimedia_discovery_failed",
                **({"diagnostic": diagnostic} if diagnostic else {}),
                "message": str(exc),
            }
        )
    return RawFulltextPayload(
        provider=client.name,
        content=ProviderContent(
            route_kind="html",
            source_url=attempt.response_url,
            content_type="text/html",
            body=attempt.html_text.encode(),
            source_inputs=inputs,
            merged_metadata=attempt.merged_metadata,
            extracted_assets=assets,
            browser_context_seed=dict(attempt.browser_context_seed or {}),
            diagnostics={
                "supplementary_discovery_failures": failures,
                "supplementary_index_urls": [multimedia_url],
            },
        ),
    )


def _material_inputs(html: str, url: str) -> SourceInputs:
    inputs = SourceInputs()
    inputs.record_html(html, url)
    return inputs


def inspect_springer_landing(
    client,
    metadata,
    result,
    context,
    browser_seed=None,
    *,
    recovering_cookie=False,
    inputs=None,
    materials=None,
    download_tables=False,
):
    from ._springer_attempt import springer_cookie_error

    cookie_error = springer_cookie_error(result.final_url)
    source_url = (
        redact_url_for_diagnostics(result.final_url)
        if cookie_error
        else result.final_url
    )
    inputs = inputs or _material_inputs(result.html_text, source_url)
    verified = True
    try:
        _verify_landing(client, metadata, result, inputs)
    except ProviderFailure:
        if not cookie_error:
            raise
        verified = False

    from ._springer_assets import springer_material_assets
    from ._springer_sections import article_asset_sections
    from .html_springer_nature import structured_article_roots

    roots = structured_article_roots(inputs.sources.roots["primary"], source_url)
    has_section = bool(roots and any(article_asset_sections([roots[0]])))
    entries = inputs.sources.attachment_entries(client.name)
    peer_review_only = bool(entries) and all(
        e.source.role == "peer_review" for e in entries
    )
    assets = []
    failures: list[dict[str, Any]] = []
    if verified and (not cookie_error or roots is not None):
        if materials is None:
            tables = []
            with inputs.sources.extract(client.name, metadata["doi"], "supplementary"):
                if any(e.source.role == "table" for e in entries):
                    _, _, tables = client._prepare_html_with_inline_tables(
                        result.html_text,
                        source_url,
                        context=context,
                        asset_profile="all" if download_tables else "none",
                        inputs=inputs,
                        supplementary_only=True,
                    )
                materials = springer_material_assets(
                    entries, source_url, tables=tables, headings={}
                )
        assets = materials
        if cookie_error and not has_section and roots:
            # Cookie error pages can retain loose controls outside the article.
            # Keep them on the original ledger, never claim verified ownership.
            paths = {
                e.source.node_path
                for e in entries
                if isinstance(e.control, Tag)
                and any(parent is roots[0] for parent in e.control.parents)
            }
            assets = [
                a
                for a in assets
                if any(o["source"]["node_path"] in paths for o in a.get("origins", ()))
            ]
        failures.extend(_unsupported_materials(entries, source_url))
    if (cookie_error or recovering_cookie) and not has_section:
        failures.append(
            {
                "kind": "supplementary",
                "reason": "cookies_not_supported",
                "message": "Springer attachment discovery could not verify the article's supplementary section after the cookie retry.",
            }
        )
    status = (
        "incomplete"
        if failures
        else "complete"
        if assets
        else "peer_review_only"
        if peer_review_only
        else "empty"
    )
    return RawFulltextPayload(
        provider=client.name,
        content=ProviderContent(
            route_kind="html",
            source_url=source_url,
            content_type="text/html",
            body=result.html_text.encode(),
            source_inputs=inputs,
            merged_metadata=metadata,
            extracted_assets=assets,
            diagnostics={
                "supplementary_discovery_failures": failures,
                "supplementary_discovery_status": status,
                "supplementary_identity_verified": verified,
                "supplementary_browser_used": browser_seed is not None,
            },
            browser_context_seed=browser_seed or {},
        ),
    )


def _springer_index(client, doi, metadata, context, url, *, download):
    from .browser_runtime.types import BrowserRuntimeFailure

    def browser_landing():
        result = _fetch_browser_index(client, doi, metadata, context, [url])
        return build_landing_html_result(
            {
                "url": result.final_url,
                "body": result.html.encode(),
                "status_code": result.response_status,
                "headers": result.response_headers,
            },
            current_url=url,
        ), dict(result.browser_context_seed or {})

    try:
        response, final_url = client._fetch_html_response(
            url,
            context=context,
            discovery_deadline=monotonic() + DEFAULT_TIMEOUT_SECONDS,
        )
    except RequestFailure as exc:
        if exc.status_code not in {401, 403, 429}:
            raise
        result, seed = browser_landing()
        return inspect_springer_landing(
            client, metadata, result, context, seed, download_tables=download
        )

    result = build_landing_html_result(
        response,
        current_url=final_url,
    )
    raw = inspect_springer_landing(
        client, metadata, result, context, download_tables=download
    )
    if not raw.content.diagnostics["supplementary_discovery_failures"]:
        return raw
    try:
        result, seed = browser_landing()
        recovered = inspect_springer_landing(
            client,
            metadata,
            result,
            context,
            seed,
            recovering_cookie=True,
            download_tables=download,
        )
    except (ProviderFailure, BrowserRuntimeFailure):
        return raw
    if not recovered.content.diagnostics["supplementary_identity_verified"]:
        return raw

    # A recovered page can supersede an incomplete response. Do not merge
    # nodes from two different DOMs into the accepted page's source paths.
    def controls(response):
        paths = {
            origin["source"]["node_path"]
            for row in response.content.extracted_assets
            for origin in row["origins"]
            if origin["source"]["resource_id"] == "primary"
        }
        paths.update(
            failure["source_anchor"]
            for failure in response.content.diagnostics[
                "supplementary_discovery_failures"
            ]
            if failure["reason"] == "unsupported_media"
        )
        inputs = response.content.source_inputs
        for entry in inputs.sources.attachments["primary"]:
            if entry.source.node_path in paths and isinstance(entry.control, Tag):
                # A native download suffix can be hidden in the official
                # inventory but visible when the same control stands alone.
                key = (
                    entry.source.role,
                    str(entry.control.get("href") or ""),
                    entry.control.get_text(" ", strip=True),
                )
                yield key, entry.source.node_path

    first, other = (
        Counter(key for key, _ in controls(page)) for page in (raw, recovered)
    )
    if not first <= other:
        failures = raw.content.diagnostics["supplementary_discovery_failures"]
        for response, pending in ((raw, first - other), (recovered, other - first)):
            for key, path in controls(response):
                if not pending[key]:
                    continue
                pending[key] -= 1
                role, href, label = key
                failures.append(
                    {
                        "reason": "supplementary_response_conflict",
                        "kind": role,
                        "source_url": response.content.source_url,
                        "source": path,
                        "source_href": href,
                        "heading": label,
                        "transport": "http" if response is raw else "browser",
                    }
                )
        return raw
    return recovered


def _http_index(client, doi, metadata, context, *, download):
    if client.name == "ieee":
        return _ieee_index(client, doi, metadata, context, download=download)
    if client.name == "copernicus":
        url = client._resolve_landing_url(doi, metadata)
    else:
        url = str(metadata.get("landing_page_url") or f"https://doi.org/{doi}")
    if client.name == "springer":
        return _springer_index(client, doi, metadata, context, url, download=download)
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
    raw: RawFulltextPayload, *, attached: bool = False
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
    separate_discovery = attached or raw.provider in {"springer", "frontiers"}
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


def _unresolved_frontiers_asset(result, asset):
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
            if not _unresolved_frontiers_asset(result, asset):
                asset["not_archived_reason"] = (
                    "No local file was delivered for this material."
                )
        else:
            asset.pop("archive_state", None)
            asset.pop("not_archived_reason", None)
    result.asset_failures.extend(downloaded.get("asset_failures", []))


def _attached_index(client, doi, metadata, raw, context):
    content = raw.content
    url = content.source_url
    failures = []
    verified = content.diagnostics.get("identity", {}).get("status") == "match"
    if client.name == "arxiv":
        discovery = content.diagnostics["arxiv_ancillary"]
        assets = discovery["assets"]
        failures = discovery["asset_failures"]
        verified = not failures
        url = canonical_arxiv_abs_url(
            arxiv_id_from_query(
                str((content.merged_metadata or {}).get("arxiv_id") or doi)
            )
        )
        if assets and "pdf" in content.content_type.lower():
            # The ancillary files are declared on the abstract and listing pages.
            index = ObjectRegistry(doi, client.name, url, "html", verified)
            index.declare(assets)
    elif "html" in content.content_type.lower():
        html = decode_html(content.body, content_type=content.content_type)
        sources = content.source_inputs.sources if content.source_inputs else None
        original = sources.roots.get("primary") if sources else None
        observed = parse_html_metadata(html, url, original=original)
        _verify_identity(metadata, observed, verified=verified)
        verified = True
        if client.name == "iop":
            assets, failures = _page_materials(client, doi, raw, html, context)
            if assets and sources and sources.registry:
                _declare_materials(client.name, sources.registry, assets, sources)
                raw.content = replace(
                    content, extracted_assets=[*content.extracted_assets, *assets]
                )
        else:
            _, assets = split_body_and_supplementary_assets(content.extracted_assets)
            if sources:
                failures = _unsupported_materials(
                    sources.attachment_entries(client.name), url
                )
    else:
        _, assets = split_body_and_supplementary_assets(content.extracted_assets)
        if client.name == "elsevier":
            # AAM files belong only to the all-assets archive.
            assets = [
                row for row in assets if row.get("source_kind") != "accepted_manuscript"
            ]
        elif client.name == "plos":
            from .plos import _normalize_plos_supplementary_assets

            assets = _normalize_plos_supplementary_assets(assets)
        elif client.name == "frontiers" and verified:
            from ._frontiers_assets import (
                _retained_original_graphics,
                apply_original_graphics,
                discover_frontiers_supplementary,
            )

            assets, failures = discover_frontiers_supplementary(
                client,
                assets,
                doi,
                inputs=content.source_inputs,
                context=context,
            )
            # Only the article registry binds the captured response to the
            # original controls. With detached XML, a resolved file belongs
            # to this inventory alone and must not replace the XML input.
            inputs = content.source_inputs
            if assets and inputs and inputs.sources.registry:
                resolved = {item["object_id"]: item for item in assets}
                raw.content = replace(
                    content,
                    extracted_assets=[
                        resolved.get(row["object_id"], row)
                        for row in content.extracted_assets
                    ],
                )
                if "landing.html" in inputs.resources:
                    raw.content = apply_original_graphics(
                        raw.content, _retained_original_graphics(inputs)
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
    index = None
    if client.name == "ieee":
        index = context.get_session_cache(("ieee-supplementary", doi), copy_value=False)
    try:
        if (
            "pdf" in raw.content.content_type.lower() and client.name != "arxiv"
        ) or client.name == "springer":
            result, _ = fetch_provider_supplementary(
                client, doi, metadata, output_dir, context=context, index=index
            )
            # Only the independent supplementary target serializes an index registry.
            result.object_registry = None
            return result
        if index is None:
            index = _attached_index(client, doi, metadata, raw, context)
        result = supplementary_result_from_index(index, attached=True)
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
    if client.name == "iop":
        from .iop import _redact_iop_supplementary_urls

        result.assets = _redact_iop_supplementary_urls(result.assets)
        result.discovery_failures = _redact_iop_supplementary_urls(
            result.discovery_failures
        )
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
                and not _unresolved_frontiers_asset(result, asset)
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


def _declare_materials(provider, registry, assets, sources):
    """Bind an independently acquired material index to its declared files."""
    for position, asset in enumerate(assets):
        asset["source_order"] = position
        asset.setdefault("section", "supplementary")
    declarations = assets
    if provider == "iop":
        from .iop import _redact_iop_supplementary_urls

        # Preserve live signed URLs only for the transfer itself.
        declarations = _redact_iop_supplementary_urls(assets)
    elif provider == "springer" and sources:
        # The transport rows omit rich fields. Bind the actual viewer bodies
        # to the same declarations used by the full-article path.
        tables = {r["anchor_key"]: r for r in sources.objects if r["kind"] == "table"}
        declarations = [tables.get(a.get("anchor_key"), a) for a in assets]
    registry.declare(declarations)
    for asset, source in zip(assets, declarations, strict=True):
        if asset is not source:
            for key in ("object_id", "source_anchor", "asset_id", "representation_id"):
                if key in source:
                    asset[key] = source[key]
    embedded: list[dict[str, Any]] = []
    if provider == "springer":
        from ._springer_assets import project_material_fields

        rows = (
            sources.ordered_asset_rows()
            if sources and sources.registry is registry
            else registry.asset_rows()
        )
        project_material_fields(assets, rows)
        owners = {r["object_id"] for r in assets}
        embedded = [
            row
            for row in rows
            if row.get("parent_object_id") in owners
            and not row.get("no_binary_required")
        ]
    return embedded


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
    from .browser_workflow.client import BrowserWorkflowClient

    if client.name == "ams":
        require_ams_auth(client.env, provider=client.name)

    # Elsevier's independent material index keeps its API/XML contract.
    browser_index_client = (
        isinstance(client, BrowserWorkflowClient) and client.name != "elsevier"
    )
    if not provider_supports_supplementary(client.name):
        raise ProviderFailure(
            NOT_SUPPORTED, f"{client.name} does not support supplementary retrieval."
        )
    context.raise_if_cancelled()
    if client.name == "arxiv":
        from ._arxiv_ancillary import discover_arxiv_ancillary_assets

        arxiv_id = arxiv_id_from_query(str(metadata.get("arxiv_id") or doi))
        inputs = SourceInputs()
        arxiv_id, discovery = discover_arxiv_ancillary_assets(
            client.browser(context, arxiv_id),
            arxiv_id,
            user_agent=client.user_agent,
            context=context,
            inputs=inputs,
        )
        source_url = canonical_arxiv_abs_url(arxiv_id)
        assets = discovery["assets"]
        result = SupplementaryResult(
            assets=assets,
            asset_failures=discovery["asset_failures"],
            discovery_complete=not discovery["asset_failures"],
            discovery_status=_inventory_status(assets, discovery["asset_failures"]),
            identity_verified=not discovery["asset_failures"],
            source_urls=[
                source_url,
                *([f"https://arxiv.org/src/{arxiv_id}/anc"] if assets else []),
            ],
        )
        result.__dict__["_sources"] = inputs.sources
        raw = None
        acquisition = AcquisitionProvenance(
            provider=client.name,
            route="source_assets",
            representation="html",
            transport="browser",
        )
    else:
        discovery_started = monotonic()
        try:
            if client.name == "springer":
                context.report_progress("stage", stage="supplementary_discovery")
            raw = index or (
                _browser_index(
                    client,
                    doi,
                    metadata,
                    context,
                    download=output_dir is not None and context.asset_profile != "none",
                )
                if browser_index_client
                else None
            )
            if raw is None and client.name in {"plos", "frontiers", "elsevier"}:
                raw = _xml_index(client, doi, metadata, context=context)
            if raw is None:
                raw = _http_index(
                    client,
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
        result = supplementary_result_from_index(raw)
        if client.name == "springer":
            result.discovery_ms = round((monotonic() - discovery_started) * 1000, 3)
        assets = result.assets
        springer_browser_used = raw.content.diagnostics.get(
            "supplementary_browser_used", False
        )
        acquisition = AcquisitionProvenance(
            provider=client.name,
            route="supplementary",
            representation="xml" if raw.content.route_kind == "xml" else "html",
            transport="browser"
            if browser_index_client
            or springer_browser_used
            or raw.content.browser_context_seed
            else "http",
            fallback_used=springer_browser_used,
        )
    sources = result.__dict__.get("_sources")
    registry = sources.registry if client.name == "springer" and sources else None
    if registry is None:
        registry = ObjectRegistry(
            doi or result.source_urls[0],
            client.name,
            result.source_urls[0],
            acquisition.representation,
            result.discovery_complete,
        )
    registry.discovery_complete = result.discovery_complete
    embedded = _declare_materials(client.name, registry, assets, sources)
    result.object_registry = registry
    if output_dir is None or context.asset_profile == "none":
        result.operation = "index"
        result.assets = [
            {
                **asset,
                "archive_state": "not_archived",
                "not_archived_reason": asset["not_archived_reason"]
                if _unresolved_frontiers_asset(result, asset)
                else "Downloads were not requested or artifact storage is disabled.",
            }
            for asset in assets
        ]
        if client.name == "iop":
            from .iop import _redact_iop_supplementary_urls

            result.assets = _redact_iop_supplementary_urls(result.assets)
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
    elif browser_index_client:
        assert raw is not None
        browser_assets: list[Mapping[str, Any]] = list(assets)
        downloaded = client._download_browser_backed_related_assets(
            doi,
            metadata,
            raw,
            output_dir,
            asset_profile="all",
            assets=browser_assets,
            context=context,
        )
    elif client.name == "arxiv":
        downloaded = client.download_ancillary_files(
            arxiv_id, assets, output_dir, context=context
        )
    elif client.name == "springer":
        from ._springer_assets import download_assets_for_springer

        downloaded = download_assets_for_springer(
            client.transport,
            article_id=doi,
            assets=assets,
            output_dir=output_dir,
            user_agent=client.user_agent,
            runtime_context=context,
            transfer_diagnostics=result.transfers,
        )
    elif client.name == "frontiers":
        from ._frontiers_assets import archive_frontiers_supplementary

        downloaded = archive_frontiers_supplementary(
            client, doi, assets, output_dir, context=context
        )
    elif client.name in {"plos", "ieee", "oxfordacademic"}:
        assert raw is not None
        raw.content = replace(raw.content, extracted_assets=assets)
        downloaded = client.download_related_assets(
            doi, metadata, raw, output_dir, asset_profile="all", context=context
        )
    else:
        download_headers = None
        candidate_headers_filter = None
        sensitive_headers: tuple[str, ...] = ()
        if client.name == "elsevier":
            from ._elsevier_assets import _object_request_headers

            download_headers = client._base_headers("*/*")
            candidate_headers_filter = _object_request_headers
            sensitive_headers = ("x-els-apikey",)
        downloaded = download_assets(
            SUPPLEMENTARY_KIND,
            client.transport,
            article_id=doi,
            assets=assets,
            output_dir=output_dir,
            user_agent=client.user_agent,
            asset_profile="all",
            options=AssetDownloadOptions(
                headers=download_headers,
                candidate_headers_filter=candidate_headers_filter,
                sensitive_headers=sensitive_headers,
                runtime_context=context,
                artifact_store=context.artifact_store,
                asset_budget=context.asset_budget,
                provider_name=client.name,
                asset_download_concurrency=resolve_asset_download_concurrency(
                    context.env
                ),
            ),
        )
    finalize_supplementary_archive(result, downloaded, reused=reused, embedded=embedded)
    if client.name == "iop":
        from .iop import _redact_iop_supplementary_urls

        result.assets = _redact_iop_supplementary_urls(result.assets)
        result.asset_failures = _redact_iop_supplementary_urls(result.asset_failures)
    result.object_registry = registry.for_article(
        [], [*result.assets, *embedded], result.asset_failures, "all"
    )
    result.strip_transfer_credentials()
    return result, acquisition
