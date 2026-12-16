"""arXiv source-first figure download orchestration."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config import resolve_asset_download_concurrency
from ..extraction.html import assets as html_assets
from ..extraction.html.assets.streaming import (
    browser_asset_request,
    request_asset_candidate,
)
from ..http import HttpTransport, RequestFailure
from ..http.headers import header_value
from ..models.schema import AssetProfile
from ..reason_codes import (
    OFFICIAL_FULL_SIZE_ACCESS_RESTRICTED,
    OFFICIAL_FULL_SIZE_NOT_EXPOSED,
)
from ..runtime import RuntimeContext
from ..utils import empty_asset_results, normalize_text
from ._arxiv_browser import ArxivBrowser
from ._arxiv_figures import (
    ARXIV_ASSET_RETRY_POLICY,
    _arxiv_asset_matches_failure,
    _asset_has_download_candidate,
)
from ._arxiv_graphics import save_arxiv_inline_svgs
from ._arxiv_source_assets import download_arxiv_source_figure_assets
from ._asset_retry import (
    assets_for_network_retry,
    merge_asset_failures,
    merge_asset_retry_results,
)


@dataclass(frozen=True)
class ArxivHtmlAssetDownloadPlan:
    arxiv_id: str
    article_id: str
    article_html: str
    source_url: str
    extracted_assets: Sequence[Mapping[str, Any]]
    output_dir: Path
    user_agent: str
    asset_profile: AssetProfile
    runtime_context: RuntimeContext
    image_headers: Mapping[str, str]
    browser: ArxivBrowser


def _download_arxiv_source_assets(
    transport: HttpTransport,
    plan: ArxivHtmlAssetDownloadPlan,
    *,
    placeholders: Sequence[Mapping[str, Any]] | None = None,
    admit_placeholders: bool = True,
) -> dict[str, list[dict[str, Any]]]:
    return download_arxiv_source_figure_assets(
        transport,
        arxiv_id=plan.arxiv_id,
        article_id=plan.article_id,
        article_html=plan.article_html,
        source_url=plan.source_url,
        output_dir=plan.output_dir,
        user_agent=plan.user_agent,
        runtime_context=plan.runtime_context,
        placeholders=placeholders,
        admit_placeholders=admit_placeholders,
        browser=plan.browser,
    )


def _preview_fallback_assets(
    extracted_assets: Sequence[Mapping[str, Any]],
    source_failures: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    fallback_assets: list[dict[str, Any]] = []
    for extracted in extracted_assets:
        matching_failure = next(
            (
                failure
                for failure in source_failures
                if _arxiv_asset_matches_failure(extracted, failure)
            ),
            None,
        )
        if matching_failure is None:
            continue
        reason = normalize_text(str(matching_failure.get("reason") or ""))
        quality_reason = (
            OFFICIAL_FULL_SIZE_ACCESS_RESTRICTED
            if reason
            in {
                "arxiv_source_fetch_failed",
                "timeout",
                "publisher_access_denied",
            }
            or reason.startswith("asset_bytes_")
            else OFFICIAL_FULL_SIZE_NOT_EXPOSED
        )
        fallback = dict(extracted)
        fallback["provenance"] = list(
            dict.fromkeys(
                [
                    *list(fallback.get("provenance") or []),
                    quality_reason,
                ]
            )
        )
        fallback_assets.append(fallback)
    return fallback_assets


class _ArxivBrowserImageFetcher:
    def __init__(self, browser: ArxivBrowser):
        self.browser = browser
        self.browser_backend = browser.config.backend
        self.failures: dict[str, dict[str, Any]] = {}

    def __call__(self, url, _asset):
        request = browser_asset_request.get()
        assert request is not None
        self.failures.pop(url, None)
        try:
            return request_asset_candidate(
                html_assets.FIGURE_KIND, self.browser, url, request_context=request
            )
        except RequestFailure as exc:
            self.failures[url] = {
                "reason": str(exc),
                "status": exc.status_code,
                "content_type": header_value(exc.headers, "content-type"),
                "browser_backend": self.browser_backend,
            }
            return None

    def failure_for(self, url):
        return self.failures.get(url)


def download_arxiv_html_figure_assets(
    transport: HttpTransport,
    plan: ArxivHtmlAssetDownloadPlan,
) -> dict[str, list[dict[str, Any]]]:
    """Prefer official source figures, then retain an audited HTML preview fallback."""

    options = html_assets.AssetDownloadOptions(
        headers=plan.image_headers,
        image_document_fetcher=_ArxivBrowserImageFetcher(plan.browser),
        fetch_policy="direct_then_browser",
        batch_browser_recovery=True,
        asset_download_concurrency=resolve_asset_download_concurrency(
            plan.runtime_context.env
        ),
        provider_name="arxiv",
        route_name="source_assets",
        runtime_context=plan.runtime_context,
    )

    def download(images):
        return html_assets.download_assets(
            html_assets.FIGURE_KIND,
            transport,
            article_id=plan.article_id,
            assets=images,
            output_dir=plan.output_dir,
            user_agent=plan.user_agent,
            asset_profile=plan.asset_profile,
            options=options,
        )

    inline, objects, ordinary = [], [], []
    for asset in plan.extracted_assets:
        if asset.get("source_kind") == "arxiv_inline_svg":
            inline.append(asset)
        elif asset.get("source_kind") == "arxiv_html_object":
            objects.append(dict(asset))
        elif _asset_has_download_candidate(asset):
            ordinary.append(asset)

    if not (inline or objects or ordinary):
        return _download_arxiv_source_assets(transport, plan)

    result = empty_asset_results()
    if inline:
        result = save_arxiv_inline_svgs(
            inline,
            output_dir=plan.output_dir,
            article_id=plan.article_id,
            source_url=plan.source_url,
            context=plan.runtime_context,
        )

    fallback = []
    source_failures = []
    if ordinary:
        source = _download_arxiv_source_assets(
            transport,
            plan,
            placeholders=ordinary,
            admit_placeholders=False,
        )
        result["assets"].extend(source["assets"])
        source_failures = source["asset_failures"]
        fallback = _preview_fallback_assets(ordinary, source_failures)
        result["asset_failures"].extend(
            failure
            for failure in source_failures
            if not any(
                _arxiv_asset_matches_failure(asset, failure) for asset in fallback
            )
        )

    def position(outcome):
        return next(
            (
                index
                for index, asset in enumerate(plan.extracted_assets)
                if _arxiv_asset_matches_failure(asset, outcome)
            ),
            len(plan.extracted_assets),
        )

    remote = sorted([*objects, *fallback], key=position)
    if remote:
        downloaded = download(remote)
        retry = assets_for_network_retry(
            fallback,
            downloaded["asset_failures"],
            policy=ARXIV_ASSET_RETRY_POLICY,
        )
        if retry:
            retried = download(retry)
            downloaded = {
                "assets": merge_asset_retry_results(
                    downloaded["assets"],
                    retried["assets"],
                    policy=ARXIV_ASSET_RETRY_POLICY,
                ),
                "asset_failures": merge_asset_failures(
                    downloaded["asset_failures"],
                    retried["asset_failures"],
                    policy=ARXIV_ASSET_RETRY_POLICY,
                    retried_assets=retry,
                ),
            }
        for key, records in downloaded.items():
            for record in records:
                original = next(
                    (
                        failure
                        for failure in source_failures
                        if _arxiv_asset_matches_failure(record, failure)
                    ),
                    None,
                )
                if original is None:
                    continue
                record["recovery_attempts"] = [
                    *original.get("recovery_attempts", []),
                    {
                        "stage": "arxiv_source",
                        "reason": original["reason"],
                        "source_url": original["source_url"],
                    },
                    *record.get("recovery_attempts", []),
                ]
                if timing := record.get("asset_timing"):
                    for phase, elapsed in (original.get("asset_timing") or {}).items():
                        if phase.endswith("_ms"):
                            timing[phase] = round(timing.get(phase, 0) + elapsed, 3)
            result[key].extend(records)
    for outcomes in result.values():
        outcomes.sort(key=position)
    return result
