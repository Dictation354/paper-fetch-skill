"""IOP Publishing provider client."""

from __future__ import annotations

import contextlib
from collections.abc import Mapping, Sequence
from typing import Any

from ..extraction.html import decode_html
from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import (
    ProviderFormulaRules,
    ProviderHtmlRules,
)
from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.source_ledger import Resource
from ..http import redact_url_for_cache
from ..http.headers import header_value
from ..models.schema import AssetProfile
from ..publisher_identity import normalize_doi
from ..runtime import RuntimeContext
from ..utils import empty_asset_results, extend_unique, normalize_text
from . import _iop_html
from ._definitions import PROVIDER_DEFINITIONS
from ._registry import BrowserAssetPolicy, BrowserPagePolicy, ProviderBundle
from .atypon_browser_workflow.markdown import prepare_dynamic_links
from .base import (
    ProviderFailure,
    RawFulltextPayload,
)
from .browser_runtime.types import BrowserRuntimeFailure
from .browser_workflow.client import BrowserWorkflowClient
from .browser_workflow.fetchers import BrowserDocumentFetcherOptions
from .browser_workflow.profile import ProviderBrowserProfile
from .browser_workflow.shared import normalize_browser_url

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["iop"]

_PROVIDER_SPEC = _PROVIDER_DEFINITION.catalog

IOP_BROWSER_PROFILE = ProviderBrowserProfile(
    catalog=_PROVIDER_SPEC,
    blocked_resource_types=("image", "font", "media"),
)


def _supplementary_index_failure(
    source_url: str,
    reason: str,
    *,
    message: str = "",
    details: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    failure: dict[str, Any] = {
        "kind": "supplementary",
        "heading": "Supplementary data",
        "caption": "",
        "source_url": source_url,
        "reason": reason,
        "section": "supplementary",
        "source_kind": "iop_supplementary_index",
    }
    if message:
        failure["error_message"] = message
    for key, value in (details or {}).items():
        if value in (None, "", [], {}):
            continue
        if key == "reason":
            failure["upstream_reason"] = value
        elif key not in failure:
            failure[key] = value
    return failure


def _redact_iop_supplementary_urls(
    items: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    redacted: list[dict[str, Any]] = []
    for raw_item in items:
        item = dict(raw_item)
        if normalize_text(str(item.get("kind") or "")).lower() == "supplementary":
            for key in (
                "url",
                "download_url",
                "source_url",
                "final_url",
                "original_url",
                "source_href",
            ):
                value = item.get(key)
                if isinstance(value, str):
                    item[key] = redact_url_for_cache(value)
        redacted.append(item)
    return redacted


def _register_data_page(inputs, url, body, *, name=None, request_url="", root=None):
    pages = inputs.parameters.setdefault("supplementary_pages", [])
    sources = inputs.sources
    name = name or next(
        (p["name"] for p in pages if p["url"] == url),
        f"iop-data-{len(pages) + 1:03d}.html",
    )
    key = "subresources/" + name
    if key not in sources.resources:
        controls = (
            tuple(
                e.source
                for e in sources.attachment_entries("iop")
                if e.source.role == "index"
                and e.targets
                and _canonical_iop_index_url(e.targets[0])
                == _canonical_iop_index_url(request_url or url)
            )
            if "primary" in sources.resources
            else ()
        )
        if not any(p["name"] == name for p in pages):
            pages.append(dict(url=url, name=name))
        inputs.resources[name] = body
        sources.add(
            Resource(
                key,
                "html",
                body,
                url,
                parent=controls[0] if controls else None,
                request_url=request_url,
                aliases=controls[1:],
            ),
            root=root,
        )
    return key


def _retain_data_page(inputs, url, html_text, *, name=None, request_url="", root=None):
    key = _register_data_page(
        inputs, url, html_text.encode(), name=name, request_url=request_url, root=root
    )
    return inputs.sources.attachment_entries("iop", key)


def replay_supplementary_pages(bundle, materials, *, inputs=None):
    """The separate data pages affect only the attached file inventory."""
    discovered = []
    for page in bundle.info["parameters"]["supplementary_pages"]:
        body = bundle.resources.get(page["name"])
        if body is None:
            materials.discovery_failures.append(
                _supplementary_index_failure(page["url"], "asset_verification_failed")
            )
            continue
        try:
            discovered.extend(
                _iop_html.extract_supplementary_data_assets(
                    body.decode(),
                    page["url"],
                    expected_doi=bundle.info["doi"],
                    inputs=inputs,
                    name=page["name"],
                    failures=materials.discovery_failures,
                )
            )
        except HtmlExtractionFailure as exc:
            materials.discovery_failures.append(
                _supplementary_index_failure(page["url"], exc.reason)
            )
    if materials.discovery_failures:
        materials.discovery_complete = False
        materials.discovery_status = "incomplete"
    if discovered:
        materials.assets = _redact_iop_supplementary_urls(
            IopClient._deduplicate_supplementary_assets(discovered)
        )


def _canonical_iop_index_url(value: str) -> str:
    """Normalize an index URL without retaining signed query values in keys."""

    normalized = normalize_browser_url(value)
    return redact_url_for_cache(normalized)


def _dedupe_iop_index_urls(values: Sequence[str]) -> list[tuple[str, str]]:
    deduplicated: list[tuple[str, str]] = []
    seen: set[str] = set()
    for value in values:
        raw = normalize_text(value)
        canonical = _canonical_iop_index_url(raw)
        if not raw or not canonical or canonical in seen:
            continue
        seen.add(canonical)
        deduplicated.append((raw, canonical))
    return deduplicated


class IopClient(BrowserWorkflowClient):
    name = _PROVIDER_SPEC.name

    def validate_raw_payload_identity(self, doi, metadata, raw_payload):
        # A /meta URL can return the article even when the suffix was
        # mistakenly included in the requested DOI.
        diagnostics = raw_payload.content.diagnostics
        if raw_payload.content.route_kind == "html":
            page = diagnostics.get("extraction", {}).get("metadata", {})
            if observed := page.get("doi"):
                diagnostics["response_doi"] = observed
        return super().validate_raw_payload_identity(doi, metadata, raw_payload)

    def replay_source(self, bundle, context):
        payload = super().replay_source(bundle, context)
        # Register the response against its original index control after the
        # article scope closes. File controls belong to material discovery.
        for page in bundle.info["parameters"].get("supplementary_pages", ()):
            name = page["name"]
            if body := bundle.resources.get(name):
                _register_data_page(
                    payload.content.source_inputs, page["url"], body, name=name
                )
        return payload

    def material_page_links(self, doi, raw, html, context):
        inputs = raw.content.source_inputs
        url = raw.content.source_url
        from ._iop_html import extract_supplementary_index_urls

        urls = extract_supplementary_index_urls(
            html, url, doi=doi, sources=inputs.sources
        )
        raw.content.diagnostics["supplementary_index_urls"] = urls
        return self._resolve_supplementary_data_assets(doi, raw, urls, context=context)

    def material_declarations(self, assets, sources):
        return _redact_iop_supplementary_urls(assets)

    def public_materials(self, rows):
        return _redact_iop_supplementary_urls(rows)

    def attached_materials(self, doi, metadata, raw, context, verified):
        from dataclasses import replace

        from .supplementary import (
            _declare_materials,
            _page_materials,
            verified_material_html,
        )

        content = raw.content
        url = content.source_url
        html, sources = verified_material_html(content, metadata, verified)
        assets, failures = _page_materials(self, doi, raw, html, context)
        if assets and sources and sources.registry:
            _declare_materials(self, sources.registry, assets, sources)
            raw.content = replace(
                content, extracted_assets=[*content.extracted_assets, *assets]
            )

        return assets, failures, True, url

    def restore_material_controls(self, bundle, inputs, result):
        if bundle.info["parameters"].get("supplementary_pages"):
            replay_supplementary_pages(bundle, result, inputs=inputs)
            if inputs.sources.registry:
                inputs.sources.registry.declare(result.assets)

    profile = IOP_BROWSER_PROFILE

    def html_candidates(self, doi: str, metadata: Mapping[str, Any]) -> list[str]:
        normalized_doi = normalize_doi(doi)
        candidates: list[str] = []
        landing = normalize_text(str(metadata.get("landing_page_url") or ""))
        if _iop_html.is_iop_url(landing):
            extend_unique(candidates, [landing])
        if normalized_doi:
            extend_unique(
                candidates,
                [
                    _iop_html.direct_article_url(normalized_doi),
                    f"https://doi.org/{normalized_doi}",
                ],
            )
        return candidates

    def pdf_candidates(self, doi: str, metadata: Mapping[str, Any]) -> list[str]:
        normalized_doi = normalize_doi(doi)
        source_url = normalize_text(str(metadata.get("landing_page_url") or ""))
        if not source_url and normalized_doi:
            source_url = _iop_html.direct_article_url(normalized_doi)
        return _iop_html.pdf_candidate_urls(
            metadata,
            source_url=source_url,
            doi=normalized_doi,
        )

    def _resolve_supplementary_data_assets(
        self,
        normalized_doi: str,
        raw_payload: RawFulltextPayload,
        index_urls: list[str],
        *,
        context: RuntimeContext,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        normalized_indexes = _dedupe_iop_index_urls(index_urls)
        resolved_assets: list[dict[str, Any]] = []
        failures: list[dict[str, Any]] = []
        content = raw_payload.content
        if (
            content.source_inputs
            and "primary" in content.source_inputs.sources.resources
        ):
            for entry in content.source_inputs.sources.attachment_entries("iop"):
                if entry.source.role == "index" and (
                    not entry.targets
                    or not _iop_html._iop_supplementary_index_url_matches(
                        entry.targets[0], normalized_doi
                    )
                ):
                    failures.append(
                        _supplementary_index_failure(
                            content.source_url,
                            "supplementary_url_unresolved",
                            details={"source_anchor": entry.source.node_path},
                        )
                    )
        pending_indexes: list[tuple[str, str]] = []
        for index_url, canonical_url in normalized_indexes:
            cache_key = (
                "iop",
                "supplementary_index",
                normalized_doi,
                canonical_url,
            )
            cached = context.get_session_cache(cache_key, copy_value=True)
            if not isinstance(cached, Mapping):
                pending_indexes.append((index_url, canonical_url))
                continue
            state = normalize_text(str(cached.get("state") or "")).lower()
            if state == "success":
                if content.source_inputs is not None:
                    if "page" not in cached:
                        pending_indexes.append((index_url, canonical_url))
                        continue
                    _retain_data_page(
                        content.source_inputs, *cached["page"], request_url=index_url
                    )
                resolved_assets.extend(
                    dict(asset)
                    for asset in list(cached.get("assets") or [])
                    if isinstance(asset, Mapping)
                )
                failures.extend(cached.get("failures", ()))
                continue
            if state == "deterministic_failure":
                failures.append(
                    _supplementary_index_failure(
                        index_url,
                        normalize_text(str(cached.get("reason") or ""))
                        or "iop_supplementary_index_fetch_failed",
                        message=normalize_text(str(cached.get("message") or "")),
                        details=(
                            cached.get("details")
                            if isinstance(cached.get("details"), Mapping)
                            else None
                        ),
                    )
                )
                continue
            pending_indexes.append((index_url, canonical_url))

        if not pending_indexes:
            return self._deduplicate_supplementary_assets(resolved_assets), failures
        try:
            runtime = self.deps.load_runtime_config(
                self.env,
                provider=self.name,
                doi=normalized_doi,
            )
            self.deps.ensure_runtime_ready(runtime)
        except (BrowserRuntimeFailure, ProviderFailure) as exc:
            failure_message = getattr(exc, "message", None) or str(exc)
            failure_reason = getattr(exc, "kind", None) or getattr(
                exc, "code", "browser_runtime_failed"
            )
            failure_details = dict(getattr(exc, "details", None) or {})
            runtime_failures = [
                _supplementary_index_failure(
                    index_url,
                    "iop_supplementary_index_runtime_failed",
                    message=failure_message,
                    details={
                        "runtime_reason": failure_reason,
                        **failure_details,
                    },
                )
                for index_url, _canonical_url in pending_indexes
            ]
            return self._deduplicate_supplementary_assets(resolved_assets), [
                *failures,
                *runtime_failures,
            ]

        browser_context_seed = dict(content.browser_context_seed)
        seed_urls = [
            url
            for url in (
                content.source_url,
                normalize_text(
                    str(browser_context_seed.get("browser_final_url") or "")
                ),
            )
            if url
        ]
        index_fetcher = self.deps.file_fetcher_factory(
            browser_context_seed_getter=lambda: browser_context_seed,
            seed_urls_getter=lambda: list(seed_urls),
            headless=bool(getattr(runtime, "headless", True)),
            runtime_context=context,
            browser_options=BrowserDocumentFetcherOptions(runtime_config=runtime),
        )
        try:
            for index_url, canonical_url in pending_indexes:
                cache_key = (
                    "iop",
                    "supplementary_index",
                    normalized_doi,
                    canonical_url,
                )
                try:
                    response = index_fetcher(
                        index_url,
                        {
                            "kind": "supplementary",
                            "section": "supplementary",
                            "referer_url": content.source_url,
                        },
                    )
                except BrowserRuntimeFailure as exc:
                    failures.append(
                        _supplementary_index_failure(
                            index_url,
                            "iop_supplementary_index_fetch_failed",
                            message=exc.message,
                            details={"upstream_reason": exc.kind, **exc.details},
                        )
                    )
                    continue
                if not isinstance(response, Mapping):
                    failure_for = getattr(index_fetcher, "failure_for", None)
                    diagnostic = (
                        failure_for(index_url) if callable(failure_for) else None
                    )
                    failures.append(
                        _supplementary_index_failure(
                            index_url,
                            "iop_supplementary_index_fetch_failed",
                            details=diagnostic
                            if isinstance(diagnostic, Mapping)
                            else None,
                        )
                    )
                    continue

                body = response.get("body")
                if not isinstance(body, (bytes, bytearray)) or not body:
                    failures.append(
                        _supplementary_index_failure(
                            index_url,
                            "iop_supplementary_index_fetch_failed",
                            details={
                                "upstream_reason": "empty_response_body",
                                "status": response.get("status_code"),
                            },
                        )
                    )
                    continue
                final_url = normalize_text(str(response.get("url") or "")) or index_url
                content_type = header_value(
                    response.get("headers"),
                    "content-type",
                )
                html_text = decode_html(bytes(body), content_type=content_type)
                page_failures: list[dict[str, Any]] = []
                try:
                    parsed_assets = _iop_html.extract_supplementary_data_assets(
                        html_text,
                        final_url,
                        expected_doi=normalized_doi,
                        inputs=content.source_inputs,
                        request_url=index_url,
                        failures=page_failures,
                    )
                except HtmlExtractionFailure as exc:
                    deterministic_details = {
                        "status": response.get("status_code"),
                        "content_type": content_type,
                        "final_url": final_url,
                    }
                    failures.append(
                        _supplementary_index_failure(
                            index_url,
                            exc.reason,
                            message=exc.message,
                            details=deterministic_details,
                        )
                    )
                    context.set_session_cache(
                        cache_key,
                        {
                            "state": "deterministic_failure",
                            "reason": exc.reason,
                            "message": exc.message,
                            "details": deterministic_details,
                        },
                        copy_value=True,
                    )
                else:
                    page = {}
                    if content.source_inputs:
                        page["page"] = (final_url, html_text)
                    resolved_assets.extend(parsed_assets)
                    failures.extend(page_failures)
                    context.set_session_cache(
                        cache_key,
                        {
                            "state": "success",
                            **page,
                            "assets": [dict(asset) for asset in parsed_assets],
                            "failures": page_failures,
                        },
                        copy_value=True,
                    )
        finally:
            close = getattr(index_fetcher, "close", None)
            if callable(close):
                with contextlib.suppress(Exception):
                    close()

        return self._deduplicate_supplementary_assets(resolved_assets), failures

    @staticmethod
    def _deduplicate_supplementary_assets(
        resolved_assets: Sequence[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        deduplicated_assets: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for asset in resolved_assets:
            key = (
                normalize_text(str(asset.get("source_ref") or "")).lower(),
                redact_url_for_cache(normalize_text(str(asset.get("url") or ""))),
            )
            if key in seen:
                continue
            seen.add(key)
            deduplicated_assets.append(dict(asset))
        return deduplicated_assets

    def download_related_assets(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        raw_payload: RawFulltextPayload,
        output_dir,
        *,
        asset_profile: AssetProfile = "all",
        context: RuntimeContext | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        context = self._runtime_context(context, output_dir=output_dir)
        if output_dir is None or asset_profile == "none":
            return empty_asset_results()
        content = raw_payload.content
        if normalize_text(content.route_kind).lower() != "html":
            return empty_asset_results()
        normalized_doi = normalize_doi(str(metadata.get("doi") or doi or ""))
        if not normalized_doi:
            return empty_asset_results()
        assets = [
            dict(asset)
            for asset in content.extracted_assets or ()
            if asset.get("kind") in {"figure", "formula"} and asset.get("url")
        ]
        index_failures: list[dict[str, Any]] = []
        if asset_profile == "all" and "attached_supplementary" in content.diagnostics:
            assets.extend(content.diagnostics["attached_supplementary"]["assets"])
        elif asset_profile == "all":
            index_urls = _iop_html.extract_supplementary_index_urls(
                content.body.decode("utf-8", errors="replace"),
                content.source_url,
                doi=normalized_doi,
                sources=content.source_inputs.sources
                if content.source_inputs
                else None,
            )
            supplementary_assets, index_failures = (
                self._resolve_supplementary_data_assets(
                    normalized_doi,
                    raw_payload,
                    index_urls,
                    context=context,
                )
            )
            assets.extend(supplementary_assets)
        if not assets:
            return {
                "assets": [],
                "asset_failures": _redact_iop_supplementary_urls(index_failures),
            }
        result = self._download_browser_backed_related_assets(
            doi,
            metadata,
            raw_payload,
            output_dir,
            asset_profile=asset_profile,
            context=context,
            assets=assets,
        )
        return {
            "assets": _redact_iop_supplementary_urls(list(result.get("assets") or [])),
            "asset_failures": _redact_iop_supplementary_urls(
                [
                    *index_failures,
                    *list(result.get("asset_failures") or []),
                ]
            ),
        }


__all__ = ["IopClient"]


def _activate_directory_attachment(page, link, remaining_ms):
    # The directory's cookie banner can cover an otherwise visible file link.
    reject = page.locator(
        '.cky-consent-container [data-cky-tag="reject-button"]:visible'
    ).first
    if reject.count():
        reject.click(timeout=remaining_ms())
    link.press("Enter", timeout=remaining_ms())


PROVIDER_BUNDLE = ProviderBundle(
    optional_page_prefix="iop-data-",
    snapshot_parameters=("supplementary_pages",),
    attachment_role=_iop_html.attachment_role,
    attachment_identity=_iop_html.attachment_identity,
    browser_page_policy=BrowserPagePolicy(
        prepare_article_links=prepare_dynamic_links,
        extract_source_markdown=_iop_html.extract_source_markdown,
        body_selectors=(
            "[itemprop='articleBody']",
            "[property='articleBody']",
            ".article-content",
            ".article-body",
            ".article-full-text",
            ".article-text",
        ),
    ),
    browser_asset_policy=BrowserAssetPolicy(
        click_supplements="serial",
        supplement_activate=_activate_directory_attachment,
    ),
    client_factory=IopClient,
    catalog=_PROVIDER_SPEC,
    html_rules=ProviderHtmlRules(
        license_scope=".article-content .media-body p",
        name=_PROVIDER_DEFINITION.rules_name,
        noise_profile=_PROVIDER_DEFINITION.noise_profile,
        formula=ProviderFormulaRules(
            container_tokens=_iop_html.IOP_FORMULA_CONTAINER_TOKENS,
        ),
        availability=AvailabilityPolicy(
            paywall_gate_selectors="#wd-jnl-art-turn-away-panel, .js-launch-price-overlay",
            paywall_remove_selectors=".overlay-text, .article-head, .author-affiliations",
            paywall_abstract_selector=".wd-jnl-art-abstract",
            paywall_body_selector=".wd-jnl-art-full-text, [property='articleBody'], [itemprop='articleBody']",
            site_rule_overrides=_iop_html.IOP_SITE_RULE_OVERRIDES,
            text_marker_signal_set=_iop_html.IOP_TEXT_MARKER_SIGNAL_SET,
        ),
    ),
)
