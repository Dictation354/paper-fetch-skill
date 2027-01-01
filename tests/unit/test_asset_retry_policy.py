from __future__ import annotations

import pytest

from paper_fetch.providers import (
    _elsevier_assets,
)
from paper_fetch.providers._asset_retry import (
    assets_for_network_retry,
    is_retryable_asset_failure,
    merge_asset_failures,
    merge_asset_retry_results,
)
from paper_fetch.providers.browser_workflow import assets as browser_assets


@pytest.mark.parametrize(
    ("policy", "asset", "retry_asset", "failure", "retry_failure"),
    [
        (
            is_retryable_asset_failure,
            {
                "kind": "figure",
                "heading": "Figure 1",
                "caption": "Caption",
                "object_id": "obj_1",
                "representation_id": "rep_1",
                "url": "https://arxiv.test/fig1.png",
            },
            {
                "kind": "figure",
                "heading": "Figure 1",
                "caption": "Caption",
                "object_id": "obj_1",
                "representation_id": "rep_1",
                "download_url": "https://arxiv.test/fig1.png",
                "path": "/tmp/arxiv-fig1.png",
            },
            {
                "heading": "Figure 1",
                "caption": "Caption",
                "object_id": "obj_1",
                "representation_id": "rep_1",
                "source_url": "https://arxiv.test/fig1.png",
                "reason": "Network error: timed out",
            },
            {
                "heading": "Figure 1",
                "caption": "Caption",
                "object_id": "obj_1",
                "representation_id": "rep_1",
                "source_url": "https://arxiv.test/fig1.png",
                "reason": "connection reset",
            },
        ),
        (
            _elsevier_assets._elsevier_retryable_body_asset_failure,
            {
                "asset_type": "image",
                "source_ref": "fig0",
                "object_id": "object-0",
                "representation_id": "image-0",
                "source_url": "https://api.elsevier.com/content/object/eid/fig0",
            },
            {
                "asset_type": "image",
                "source_ref": "fig0",
                "object_id": "object-0",
                "representation_id": "image-0",
                "download_url": "https://api.elsevier.com/content/object/eid/fig0",
                "path": "/tmp/elsevier-fig0.png",
            },
            {
                "asset_type": "image",
                "section": "body",
                "source_ref": "fig0",
                "object_id": "object-0",
                "representation_id": "image-0",
                "source_url": "https://api.elsevier.com/content/object/eid/fig0",
                "error_category": "timeout",
                "reason": "Network error: timed out",
            },
            {
                "asset_type": "image",
                "section": "body",
                "source_ref": "fig0",
                "object_id": "object-0",
                "representation_id": "image-0",
                "source_url": "https://api.elsevier.com/content/object/eid/fig0",
                "error_category": "connection_reset",
                "reason": "connection reset",
            },
        ),
        (
            is_retryable_asset_failure,
            {
                "kind": "table",
                "heading": "Table I.",
                "object_id": "obj_1",
                "representation_id": "rep_1",
                "full_size_url": "https://ieee.test/table-large.gif",
                "preview_url": "https://ieee.test/table-small.gif",
            },
            {
                "kind": "table",
                "heading": "Table I.",
                "object_id": "obj_1",
                "representation_id": "rep_1",
                "download_url": "https://ieee.test/table-large.gif",
                "path": "/tmp/ieee-table.gif",
            },
            {
                "object_id": "obj_1",
                "representation_id": "rep_1",
                "source_url": "https://ieee.test/table-large.gif",
                "reason": "Network error: timed out",
            },
            {
                "object_id": "obj_1",
                "representation_id": "rep_1",
                "source_url": "https://ieee.test/table-large.gif",
                "reason": "connection reset",
            },
        ),
        (
            browser_assets._browser_workflow_retryable_asset_failure,
            {
                "kind": "figure",
                "heading": "Figure 1",
                "object_id": "obj_browser",
                "representation_id": "rep_browser",
                "url": "https://browser.test/fig1.png",
                "section": "body",
            },
            {
                "kind": "figure",
                "heading": "Figure 1",
                "object_id": "obj_browser",
                "representation_id": "rep_browser",
                "download_url": "https://browser.test/fig1.png",
                "section": "body",
                "path": "/tmp/browser-fig1.png",
            },
            {
                "kind": "figure",
                "heading": "Figure 1",
                "object_id": "obj_browser",
                "representation_id": "rep_browser",
                "source_url": "https://browser.test/fig1.png",
                "section": "body",
                "reason": "cloudflare_challenge",
            },
            {
                "kind": "figure",
                "heading": "Figure 1",
                "object_id": "obj_browser",
                "representation_id": "rep_browser",
                "source_url": "https://browser.test/fig1.png",
                "section": "body",
                "reason": "browser_context_refreshed_but_failed",
            },
        ),
    ],
)
def test_provider_asset_retry_policies_round_trip_merge_and_retry(
    policy,
    asset,
    retry_asset,
    failure,
    retry_failure,
) -> None:
    assert assets_for_network_retry([asset], [failure], retryable=policy) == [asset]

    merged_assets = merge_asset_retry_results([asset], [retry_asset])
    assert merged_assets == [{**asset, **retry_asset}]

    merged_failures = merge_asset_failures(
        [failure],
        [retry_failure],
        retryable=policy,
    )
    assert merged_failures == [retry_failure]


def test_merge_asset_failures_drops_retried_previous_failure() -> None:
    asset = {
        "kind": "figure",
        "heading": "Figure 1",
        "caption": "Caption",
        "object_id": "obj_1",
        "representation_id": "rep_1",
        "url": "https://arxiv.test/fig1.png",
    }
    retryable_failure = {
        "kind": "figure",
        "heading": "Figure 1",
        "caption": "Caption",
        "object_id": "obj_1",
        "representation_id": "rep_1",
        "source_url": "https://arxiv.test/fig1.png",
        "error_category": "timeout",
        "reason": "Network error: timed out",
    }
    retained_failure = {
        "kind": "figure",
        "heading": "Figure 2",
        "caption": "Caption",
        "object_id": "obj_2",
        "representation_id": "rep_2",
        "source_url": "https://arxiv.test/fig2.png",
        "status": 404,
        "reason": "HTTP 404",
    }

    assert merge_asset_failures(
        [retryable_failure, retained_failure],
        [],
        retried_assets=[asset],
    ) == [retained_failure]


def test_merge_asset_retry_results_dedupes_previous_by_policy_key() -> None:
    first = {
        "kind": "figure",
        "heading": "Figure 1",
        "caption": "Caption",
        "object_id": "obj_1",
        "representation_id": "rep_1",
        "url": "https://arxiv.test/fig1.png",
    }
    second = {
        "kind": "figure",
        "heading": "Figure 1",
        "caption": "Caption",
        "object_id": "obj_1",
        "representation_id": "rep_1",
        "url": "https://arxiv.test/fig1.png",
        "path": "/tmp/fig1.png",
    }

    assert merge_asset_retry_results(
        [first, second],
        [],
    ) == [{**first, **second}]


@pytest.mark.parametrize(
    "policy",
    [
        is_retryable_asset_failure,
        _elsevier_assets._elsevier_retryable_body_asset_failure,
        browser_assets._browser_workflow_retryable_asset_failure,
    ],
)
@pytest.mark.parametrize("second_id", ["obj_2", "obj_1"])
def test_retry_matches_only_the_failed_source_representation(policy, second_id):
    """A shared file and a common viewer do not identify a source representation."""
    first = {
        "kind": "figure",
        "asset_type": "image",
        "section": "body",
        "heading": "Plate",
        "url": "https://publisher.test/plate.png",
        "source_url": "https://publisher.test/plate.png",
        "anchor_key": "https://publisher.test/viewer",
        "object_id": "obj_1",
        "representation_id": "rep_a",
    }
    second = dict(first, object_id=second_id, representation_id="rep_b")
    failure = dict(
        second, reason="Network error: timed out", error_category="connection_reset"
    )
    assert assets_for_network_retry([first, second], [failure], retryable=policy) == [
        second
    ]
    saved = dict(first, path="plate.png")
    merged = browser_assets._merge_download_attempt_results(
        {"assets": [saved], "asset_failures": [failure]},
        {"assets": [], "asset_failures": []},
    )
    assert merged == {"assets": [saved], "asset_failures": [failure]}
    retried = dict(second, path="plate.png")
    assert browser_assets._merge_download_attempt_results(
        merged, {"assets": [retried]}
    ) == {"assets": [saved, retried], "asset_failures": []}


def test_browser_refresh_retries_in_source_order_with_one_shared_control(tmp_path):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from paper_fetch.providers.browser_workflow.asset_download import (
        BrowserAssetDownloadPlan,
        BrowserAssetRecoveryContext,
        download_browser_backed_related_assets,
    )
    from tests.support._browser_workflow_deps import browser_workflow_deps

    first, second = [
        dict(
            kind="figure",
            object_id=f"obj_{n}",
            representation_id=f"rep_{n}",
            anchor_key="https://example.test/viewer",
            url="https://example.test/plate.png",
        )
        for n in (1, 2)
    ]
    plan = BrowserAssetDownloadPlan(
        "10.5555/example", tmp_path, "body", [first, second], []
    )
    recovery = BrowserAssetRecoveryContext(
        SimpleNamespace(backend="scrapling", headless=True),
        object(),
        "pnas",
        "offline",
        {},
        [],
    )
    transfer = Mock(
        side_effect=[
            {
                "assets": [second],
                "asset_failures": [dict(first, reason="cloudflare_challenge")],
            },
            {"assets": [first], "asset_failures": []},
        ]
    )
    deps = browser_workflow_deps(
        download_assets=transfer,
        image_fetcher_factory=lambda **kw: Mock(),
        warm_browser_context=lambda *a, **kw: SimpleNamespace(
            accepted=True, changed=True, seed={}
        ),
    )
    result = download_browser_backed_related_assets(plan, recovery, deps=deps)
    assert [c.kwargs["assets"] for c in transfer.call_args_list] == [
        [first, second],
        [first],
    ]
    assert result == {"assets": [first, second], "asset_failures": []}


@pytest.mark.parametrize("missing", ["object_id", "representation_id"])
def test_unbound_failure_cannot_suppress_a_distinct_transfer(missing):
    source = {
        "object_id": "obj_1",
        "representation_id": "rep_1",
        "heading": "Figure 1",
        "anchor_key": "fig",
        "url": "https://browser.test/file.png",
    }
    failure = dict(source, reason="Network error: timed out")
    failure.pop(missing)
    assert not assets_for_network_retry([source], [failure])
    assert not assets_for_network_retry([failure], [failure])
    result = browser_assets._merge_download_attempt_results(
        {"assets": [source], "asset_failures": [failure]},
        {"assets": [], "asset_failures": []},
    )
    assert result == {"assets": [source], "asset_failures": [failure]}
    assert merge_asset_failures([failure], [failure]) == [failure, failure]


@pytest.mark.parametrize("status", [200, 404])
def test_shared_download_uses_declared_objects_despite_equal_provider_locators(
    tmp_path, status
):
    from paper_fetch.extraction.html.assets import FIGURE_KIND, download_assets
    from paper_fetch.models.objects import ObjectRegistry
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
    from tests.support.wiley_page_assets import png_bytes

    url = "https://publisher.test/plate.png"
    rows = [
        {
            "kind": "figure",
            "source_anchor": f"#Fig{i}",
            "heading": f"Figure {i}",
            "anchor_key": url,
            "url": url,
        }
        for i in (1, 2)
    ]
    registry = ObjectRegistry("10.5555/example", "science", url, "html", True)
    registry.declare(rows)
    transport = FixtureHtmlTransport(
        {url: http_response(url, png_bytes(500, 300), "image/png")}
        if status == 200
        else {}
    )
    result = download_assets(
        FIGURE_KIND,
        transport,
        article_id=registry.article_id,
        assets=rows,
        output_dir=tmp_path,
        user_agent="test",
    )
    assert len(transport.calls) == 1
    records = result["assets" if status == 200 else "asset_failures"]
    if status == 404:
        assert [r["status"] for r in records] == [404, 404]
    assert [r["source_anchor"] for r in records] == ["#Fig1", "#Fig2"]
    assert len({r["object_id"] for r in records}) == 2
    assert [r["representation_id"] for r in records] == [
        obj.representation("image").representation_id
        for obj in registry.objects.values()
    ]


def test_material_declaration_rejects_a_conflicting_file_representation():
    from paper_fetch.models.objects import ObjectRegistry

    url = "https://publisher.test/supplement.zip"
    row = {"kind": "supplementary", "anchor_key": "#S1", "url": url}
    registry = ObjectRegistry("10.5555/example", "science", url, "html", True)
    registry.declare([row])
    owner = registry.objects[row["object_id"]]
    assert (
        row["representation_id"]
        == owner.representation("attachment_file").representation_id
    )
    conflicting = dict(row, representation_id="rep_other")
    registry.declare([conflicting])
    assert conflicting["representation_id"] == "rep_other"
    assert owner.binding_issue == "object_binding_unresolved"
