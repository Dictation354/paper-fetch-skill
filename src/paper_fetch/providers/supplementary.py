"""Publisher attachment inventories and downloads for both fetch targets."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from time import monotonic
from typing import Any, Literal

from bs4 import BeautifulSoup

from ..acquisition import AcquisitionProvenance
from ..arxiv_id import arxiv_id_from_query, canonical_arxiv_abs_url
from ..auth import require_ams_auth
from ..config import resolve_asset_download_concurrency
from ..extraction.html import decode_html
from ..extraction.html._metadata import parse_html_metadata
from ..extraction.html.assets import (
    SUPPLEMENTARY_KIND,
    AssetDownloadOptions,
    download_assets,
    html_asset_identity_key,
    split_body_and_supplementary_assets,
)
from ..extraction.html.assets.identity import merge_assets_by_identity
from ..extraction.html.assets.supplementary import extract_supplementary_assets
from ..extraction.html.landing import build_landing_html_result, fetch_landing_html
from ..extraction.html.parsing import choose_parser
from ..extraction.html.signals import (
    HtmlExtractionFailure,
    detect_html_block,
    summarize_html,
)
from ..failure import FailureDiagnostics
from ..http import DEFAULT_TIMEOUT_SECONDS, RequestFailure
from ..http.cache import redact_url_for_diagnostics
from ..http.headers import header_value
from ..models.schema import SupplementaryResult
from ..provider_catalog import (
    provider_supports_supplementary,
    provider_xml_path_templates,
)
from ..publisher_identity import validate_extracted_identity
from ..reason_codes import ERROR, IDENTITY_MISMATCH, NO_ACCESS, NO_RESULT, NOT_SUPPORTED
from ..runtime import RuntimeContext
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


def _semantic_scope(html_text: str) -> str:
    """Select explicit material sections when a provider has no scoped extractor."""
    soup = BeautifulSoup(html_text, "html.parser")
    from ..extraction.html.shared import source_selector

    for anchor in soup.select("a[href]"):
        anchor["data-paper-fetch-source"] = source_selector(anchor)
    roots = []
    tokens = (
        "supplement",
        "supporting",
        "source data",
        "source-data",
        "extended data",
        "extended-data",
        "multimedia",
    )
    for node in soup.find_all(True):
        identity = " ".join(
            [str(node.get("id") or ""), " ".join(node.get("class") or [])]
        ).lower()
        heading = (
            node.get_text(" ", strip=True).lower()
            if node.name in {"h2", "h3", "h4"}
            else ""
        )
        if any(token in identity for token in tokens):
            roots.append(str(node))
        elif heading and any(token in heading for token in tokens):
            parent = node.parent
            if parent and parent.name in {"section", "div", "li"}:
                roots.append(str(parent))
    # Explicit standalone attachment links are valid even on abstract/paywall pages.
    for anchor in soup.find_all("a", href=True):
        text = anchor.get_text(" ", strip=True).lower()
        href = str(anchor.get("href") or "").lower()
        if any(token in text for token in tokens) or "/article-supplement/" in href:
            roots.append(str(anchor))
    return "\n".join(roots)


def _html_assets(client, html_text, source_url, context):
    from ._springer_assets import extract_html_assets as springer_assets
    from .browser_workflow.client import BrowserWorkflowClient

    discovery_failures = []
    if client.name == "springer":
        _, assets = split_body_and_supplementary_assets(
            springer_assets(html_text, source_url, asset_profile="all")
        )
        if not assets:
            from ._springer_assets import _springer_asset_is_peer_review
            from .html_springer_nature import structured_article_roots

            roots = structured_article_roots(
                BeautifulSoup(html_text, choose_parser()), source_url
            )
            scope = str(roots[0]) if roots else html_text
            assets = [
                asset
                for asset in extract_supplementary_assets(
                    _semantic_scope(scope),
                    source_url,
                    noise_profile="springer_nature",
                )
                if not _springer_asset_is_peer_review(asset.get("heading", ""))
            ]
    elif client.name == "oxfordacademic":
        from ._oxfordacademic_html import _supplementary_assets

        assets = _supplementary_assets(
            BeautifulSoup(html_text, choose_parser()), source_url
        )
    elif client.supplementary_extractor is not None:
        assets = client.supplementary_extractor(html_text, source_url)
    elif client.name in {"acs", "royalsocietypublishing", "rsc"}:
        from ..extraction.html.assets.silverchair import supplementary_file_controls

        assets = extract_supplementary_assets(
            supplementary_file_controls(html_text), source_url
        )
    elif isinstance(client, BrowserWorkflowClient) and client.name != "elsevier":
        from .browser_workflow.assets import _cached_browser_workflow_assets

        try:
            assets = _cached_browser_workflow_assets(
                client,
                html_text,
                source_url,
                asset_profile="all",
                context=context,
            )
        except HtmlExtractionFailure as exc:
            assets = []
            if exc.reason != "article_container_not_found":
                discovery_failures.append(
                    {
                        "kind": "supplementary",
                        "source_url": source_url,
                        "reason": exc.reason,
                        "message": exc.message,
                        "details": dict(exc.details or {}),
                    }
                )
        # Some provider scopes require a body container. Explicit attachment sections
        # on abstract pages remain discoverable without accepting a body.
        assets.extend(
            extract_supplementary_assets(
                _semantic_scope(html_text),
                source_url,
                noise_profile=client.name,
                source_objects=client.name in {"science", "wiley"},
            )
        )
    else:
        assets = extract_supplementary_assets(
            _semantic_scope(html_text), source_url, noise_profile=client.name
        )
    _, supplements = split_body_and_supplementary_assets(assets)
    return (
        merge_assets_by_identity([dict(asset) for asset in supplements]),
        discovery_failures,
    )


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
    observed = parse_html_metadata(result.html, result.final_url)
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
    if client.name == "iop":
        from ._iop_html import extract_supplementary_index_urls

        urls = extract_supplementary_index_urls(html, url, doi=doi)
        raw.content.diagnostics["supplementary_index_urls"] = urls
        return client._resolve_supplementary_data_assets(
            doi, raw, urls, context=context
        )
    if client.name == "elsevier":
        from ._elsevier_html import extract_assets

        _, assets = split_body_and_supplementary_assets(
            extract_assets(html, url, asset_profile="all")
        )
        return assets, []
    return _html_assets(client, html, url, context)


def _xml_candidates(client, doi, metadata):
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
                doi, metadata, discover_landing=discover_landing
            ):
                if route.xml_url and route.xml_url not in seen:
                    seen.add(route.xml_url)
                    yield route.xml_url
    elif client.name == "elsevier":
        yield client._official_article_url(doi)


def _elsevier_materials(body, root):
    from ._elsevier_assets import extract_elsevier_asset_references

    return [
        {
            **ref,
            "kind": "supplementary",
            "section": "supplementary",
            "heading": ref.get("filename_hint")
            or ref.get("source_ref")
            or "Supplementary Material",
            "url": ref.get("source_url"),
            "download_url": ref.get("source_url"),
        }
        for ref in extract_elsevier_asset_references(body, xml_root=root)
        if ref.get("asset_type") == "supplementary"
    ]


def _xml_index(client, doi, metadata):
    try:
        for url in _xml_candidates(client, doi, metadata):
            try:
                index = _read_xml_index(client, doi, metadata, url)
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


def _read_xml_index(client, doi, metadata, url):
    from ._article_markdown_jats_blocks import _supplementary_entries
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
        assets = _elsevier_materials(body, root)
    else:
        observed = extract_jats_metadata(root, source_url=source_url)
        _verify_identity(metadata, observed["identity_evidence"])
        assets = _supplementary_entries(root, source_url)
    if client.name == "plos":
        from .plos import _normalize_plos_supplementary_assets

        assets = _normalize_plos_supplementary_assets(assets)
    diagnostics = {}
    if client.name == "frontiers":
        from ._frontiers_assets import (
            _normalize_frontiers_extracted_assets,
            discover_frontiers_supplementary,
        )

        assets, _ = _normalize_frontiers_extracted_assets(
            assets,
            doi=doi,
            landing_url=str(metadata.get("landing_page_url") or source_url),
        )
        assets, failures = discover_frontiers_supplementary(client, assets, doi)
        diagnostics["supplementary_discovery_failures"] = failures
    return RawFulltextPayload(
        provider=client.name,
        content=ProviderContent(
            route_kind="xml",
            source_url=source_url,
            content_type=content_type or "application/xml",
            diagnostics=diagnostics,
            body=body,
            merged_metadata=metadata,
            extracted_assets=assets,
        ),
    )


def _ieee_index(client, doi, metadata, context, attempt=None):
    from ._ieee_supplementary import fetch_ieee_multimedia_assets
    from ._ieee_url import _article_number_from_metadata, _article_number_from_url

    if attempt is None:
        attempt = client._fetch_landing_attempt(doi, metadata, context=context)
    observed = parse_html_metadata(attempt.html_text, attempt.response_url)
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
    assets, failures = _html_assets(
        client, attempt.html_text, attempt.response_url, context
    )
    multimedia_url = client._multimedia_url(attempt.article_number)
    try:
        assets.extend(
            fetch_ieee_multimedia_assets(
                client.transport,
                attempt,
                multimedia_url=multimedia_url,
                headers=client._multimedia_headers(attempt.response_url),
                runtime_context=context,
                strict=True,
            )
        )
    except (RequestFailure, ValueError, TypeError) as exc:
        failures.append(
            {
                "kind": "supplementary",
                "heading": "Multimedia index",
                "source_url": multimedia_url,
                "reason": "ieee_multimedia_discovery_failed",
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
            merged_metadata=attempt.merged_metadata,
            extracted_assets=assets,
            browser_context_seed=dict(attempt.browser_context_seed or {}),
            diagnostics={
                "supplementary_discovery_failures": failures,
                "supplementary_index_urls": [multimedia_url],
            },
        ),
    )


def _springer_attachment_scope(html_text: str, source_url: str):
    from ._springer_assets import _springer_asset_is_peer_review
    from ._springer_sections import article_asset_sections
    from .html_springer_nature import structured_article_roots

    roots = structured_article_roots(
        BeautifulSoup(html_text, choose_parser()), source_url
    )
    if roots is None:
        return None, False, False
    article, _ = roots
    supplementary, source_data = article_asset_sections([article])
    official_sections = [*supplementary, *source_data]
    labels = [
        asset["heading"]
        for section in official_sections
        for asset in extract_supplementary_assets(
            str(section), source_url, noise_profile="springer_nature"
        )
    ]
    labels.extend(
        str(link.get("data-track-label") or link.get_text(" ", strip=True))
        for section in official_sections
        for link in section.select(
            "a[data-test='supp-info-link'][href], .c-article-supplementary__title a[href]"
        )
    )
    peer_review_only = bool(labels) and all(
        _springer_asset_is_peer_review(label) for label in labels
    )
    return article, bool(official_sections), peer_review_only


def inspect_springer_landing(
    client, metadata, result, context, browser_seed=None, *, recovering_cookie=False
):
    from ._springer_attempt import springer_cookie_error

    cookie_error = springer_cookie_error(result.final_url)
    source_url = (
        redact_url_for_diagnostics(result.final_url)
        if cookie_error
        else result.final_url
    )
    verified = True
    try:
        _verify_landing(client, metadata, result)
    except ProviderFailure:
        if not cookie_error:
            raise
        verified = False

    article, has_section, peer_review_only = (
        _springer_attachment_scope(result.html_text, source_url)
        if verified
        else (None, False, False)
    )
    assets, failures = [], []
    if verified and (not cookie_error or article is not None):
        scope = str(article) if cookie_error else result.html_text
        assets, failures = _html_assets(client, scope, source_url, context)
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


def _springer_index(client, doi, metadata, context, url):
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
        return inspect_springer_landing(client, metadata, result, context, seed)

    result = build_landing_html_result(
        response,
        current_url=final_url,
    )
    raw = inspect_springer_landing(client, metadata, result, context)
    if not raw.content.diagnostics["supplementary_discovery_failures"]:
        return raw
    try:
        result, seed = browser_landing()
        recovered = inspect_springer_landing(
            client, metadata, result, context, seed, recovering_cookie=True
        )
    except (ProviderFailure, BrowserRuntimeFailure):
        return raw
    if not recovered.content.diagnostics["supplementary_identity_verified"]:
        return raw
    if raw.content.extracted_assets:
        recovered.content.extracted_assets = merge_assets_by_identity(
            [*raw.content.extracted_assets, *recovered.content.extracted_assets]
        )
        recovered.content.diagnostics["supplementary_identity_verified"] = True
        if not recovered.content.diagnostics["supplementary_discovery_failures"]:
            recovered.content.diagnostics["supplementary_discovery_status"] = "complete"
    return recovered


def _http_index(client, doi, metadata, context):
    if client.name == "ieee":
        return _ieee_index(client, doi, metadata, context)
    if client.name == "copernicus":
        url = client._resolve_landing_url(doi, metadata)
    else:
        url = str(metadata.get("landing_page_url") or f"https://doi.org/{doi}")
    if client.name == "springer":
        return _springer_index(client, doi, metadata, context, url)
    result = fetch_landing_html(
        url,
        transport=client.transport,
        headers={"User-Agent": client.user_agent, "Accept": "text/html"},
        retry_on_transient=True,
    )

    _verify_landing(client, metadata, result)
    assets, discovery_failures = _html_assets(
        client, result.html_text, result.final_url, context
    )
    return RawFulltextPayload(
        provider=client.name,
        content=ProviderContent(
            route_kind="html",
            source_url=result.final_url,
            content_type="text/html",
            body=result.html_text.encode(),
            merged_metadata=metadata,
            extracted_assets=assets,
            diagnostics={"supplementary_discovery_failures": discovery_failures},
        ),
    )


def _verify_landing(client, metadata, result):
    blocked = detect_html_block(
        "",
        summarize_html(result.html_text),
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
    assets = merge_assets_by_identity(
        [
            {
                **asset,
                "source_page_url": asset.get("source_page_url")
                or raw.content.source_url,
            }
            for asset in raw.content.extracted_assets
        ]
    )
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
    return result


def _unresolved_frontiers_asset(result, asset):
    return any(
        failure.get("reason") == "supplementary_url_unresolved"
        and failure.get("source_href") == asset.get("source_href")
        for failure in result.discovery_failures
    )


def finalize_supplementary_archive(result, downloaded, *, reused=()):
    local: dict[Any, list[dict[str, Any]]] = {}
    for item in [*reused, *downloaded.get("assets", [])]:
        local.setdefault(html_asset_identity_key(item), []).append(item)
    for asset in result.assets:
        choices = local.get(html_asset_identity_key(asset), [])
        if not choices:
            continue
        anchor = asset.get("anchor_key") or asset.get("key")
        match = next(
            (
                a
                for a in choices
                if anchor and (a.get("anchor_key") or a.get("key")) == anchor
            ),
            None,
        )
        if (
            match is None
            and len(choices) == 1
            and (
                not anchor
                or not (choices[0].get("anchor_key") or choices[0].get("key"))
            )
        ):
            match = choices[0]
        if match is not None:
            identity = {
                k: v
                for k, v in asset.items()
                if k
                in {
                    "kind",
                    "asset_id",
                    "anchor_key",
                    "source_href",
                    "key",
                    "heading",
                    "caption",
                    "section",
                    "asset_order",
                    "source_page_url",
                    "title",
                    "parent_anchor",
                    "parent_role",
                    "source_order",
                    "dom_id",
                    "image_id",
                    "source_url_sha256",
                }
            }
            asset.update(match)
            asset.update(identity)
    for asset in result.assets:
        if not asset.get("path"):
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
    elif "html" in content.content_type.lower():
        html = decode_html(content.body, content_type=content.content_type)
        observed = parse_html_metadata(html, url)
        _verify_identity(metadata, observed, verified=verified)
        verified = True
        assets, failures = _page_materials(client, doi, raw, html, context)
    else:
        _, assets = split_body_and_supplementary_assets(content.extracted_assets)
        if client.name == "elsevier":
            from ._elsevier_xml import elsevier_xml_root_from_payload

            root = elsevier_xml_root_from_payload(
                content.body, context=context, source_url=url
            )
            assets = _elsevier_materials(content.body, root)
        elif client.name == "plos":
            from .plos import _normalize_plos_supplementary_assets

            assets = _normalize_plos_supplementary_assets(assets)
        elif client.name == "frontiers" and verified:
            from ._frontiers_assets import discover_frontiers_supplementary

            assets, failures = discover_frontiers_supplementary(
                client,
                assets,
                doi,
                inputs=content.source_inputs
                if context.retain_source_snapshot
                else None,
            )
    if not verified and not failures:
        failures = [{"kind": "supplementary", "reason": "identity_unverified"}]
    return RawFulltextPayload(
        provider=client.name,
        content=replace(
            content,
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
        failed_urls = {html_asset_identity_key(f) for f in result.asset_failures}
        for asset in result.assets:
            if (
                not asset.get("path")
                and not _unresolved_frontiers_asset(result, asset)
                and html_asset_identity_key(asset) not in failed_urls
            ):
                result.asset_failures.append(
                    {
                        "kind": "supplementary",
                        "reason": "asset_not_archived",
                        "source_url": html_asset_identity_key(asset),
                    }
                )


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
        arxiv_id, discovery = discover_arxiv_ancillary_assets(
            client.browser(context, arxiv_id),
            arxiv_id,
            user_agent=client.user_agent,
            context=context,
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
                raw = _xml_index(client, doi, metadata)
            if raw is None:
                raw = _http_index(client, doi, metadata, context)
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
        return result, acquisition
    result.operation = "download"
    if not assets:
        return result, acquisition
    context.raise_if_cancelled()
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
    finalize_supplementary_archive(result, downloaded, reused=reused)
    if client.name == "iop":
        from .iop import _redact_iop_supplementary_urls

        result.assets = _redact_iop_supplementary_urls(result.assets)
        result.asset_failures = _redact_iop_supplementary_urls(result.asset_failures)
    return result, acquisition
