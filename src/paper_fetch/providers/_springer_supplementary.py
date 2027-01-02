"""Springer supplementary controls, inline tables and cookie recovery."""

from __future__ import annotations

from collections import Counter
from time import monotonic
from typing import Any

from bs4 import Tag

from ..extraction.html.landing import build_landing_html_result
from ..http import DEFAULT_TIMEOUT_SECONDS, RequestFailure
from ..http.cache import redact_url_for_diagnostics
from ._errors import ProviderContent, ProviderFailure, RawFulltextPayload
from .supplementary import _material_inputs, _unsupported_materials, _verify_landing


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
    from .supplementary import _fetch_browser_index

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
