from __future__ import annotations

import json
from dataclasses import asdict, replace
from unittest import mock

from paper_fetch import provider_catalog as runtime_catalog
from paper_fetch.catalog_payload import (
    PROVIDER_CATALOG_ID,
    PROVIDER_CATALOG_SCHEMA_VERSION,
    provider_catalog_payload,
)
from paper_fetch.provider_catalog import provider_supports_supplementary
from paper_fetch.provider_contracts import ProviderSpec
from paper_fetch.version import __version__


def _expected_routes(
    spec: ProviderSpec,
) -> list[dict[str, object]]:
    expected: list[dict[str, object]] = []
    for index, route in enumerate(spec.routes):
        route_payload = json.loads(json.dumps(dict(asdict(route), order=index)))
        route_payload["execution_policy"] = json.loads(
            json.dumps(
                asdict(
                    runtime_catalog.compile_route_execution_policy(
                        spec.name, route.name
                    )
                )
            )
        )
        for entry in (route_payload, route_payload["execution_policy"]):
            entry.update(
                rate_limit_wait_budget_seconds=5.0,
                rate_limit_retries=2,
                transient_retry_categories=[
                    "timeout",
                    "connection_reset",
                    "connection_closed",
                    "dns_error",
                ],
            )
        expected.append(route_payload)
    return expected


def test_provider_catalog_payload_exactly_reflects_runtime_catalog() -> None:
    payload = provider_catalog_payload()
    specs = runtime_catalog.ordered_provider_specs()

    assert "client_factory" not in json.dumps(payload)

    assert payload["schema_version"] == PROVIDER_CATALOG_SCHEMA_VERSION
    assert payload["tool_version"] == payload["runtime"]["tool_version"] == __version__
    assert payload["catalog_id"] == PROVIDER_CATALOG_ID
    assert payload["provider_count"] == len(specs)
    assert payload["source_count"] == len(runtime_catalog.SOURCE_PROVIDER_MAP)
    assert payload["source_provider_map"] == dict(
        sorted(runtime_catalog.SOURCE_PROVIDER_MAP.items())
    )
    assert [item["provider"] for item in payload["providers"]] == [
        spec.name for spec in specs
    ]

    sources_by_provider = runtime_catalog.sources_by_provider()
    for item, spec in zip(payload["providers"], specs, strict=True):
        assert item == {
            "provider": spec.name,
            "display_name": spec.display_name,
            "official": spec.official,
            "sources": sorted(sources_by_provider.get(spec.name, ())),
            "asset_default": spec.asset_default,
            "routes": _expected_routes(spec),
            "capabilities": {
                "html": spec.html_capable,
                "targets": ["paper"]
                + (
                    ["supplementary"]
                    if provider_supports_supplementary(spec.name)
                    else []
                ),
                "metadata_probe": spec.probe_capability or None,
                "provider_managed_abstract_only": (spec.provider_managed_abstract_only),
                "runtime_kind": (
                    "browser"
                    if runtime_catalog.provider_requires_browser(spec.name)
                    else (
                        "hybrid"
                        if runtime_catalog.provider_has_browser_route(spec.name)
                        else "direct"
                    )
                ),
                "browser_available": runtime_catalog.provider_has_browser_route(
                    spec.name
                ),
                "browser_required": runtime_catalog.provider_requires_browser(
                    spec.name
                ),
                "browser_optional": (
                    runtime_catalog.provider_has_optional_browser_route(spec.name)
                ),
                "requires_playwright": runtime_catalog.provider_requires_playwright(
                    spec.name
                ),
                "supports_static_status": True,
                "supports_browser_preflight": (
                    runtime_catalog.provider_supports_browser_preflight(spec.name)
                ),
                "auth_supported": runtime_catalog.provider_supports_auth(spec.name),
                "pdf_conversion": runtime_catalog.provider_requires_pdf_conversion(
                    spec.name
                ),
            },
        }


def test_provider_catalog_payload_automatically_includes_discovered_changes() -> None:
    existing_specs = dict(runtime_catalog.PROVIDER_CATALOG)
    synthetic = replace(
        next(iter(existing_specs.values())),
        name="synthetic",
        sources=("synthetic_html",),
        display_name="Synthetic Provider",
        official=True,
        status_order=max(spec.status_order for spec in existing_specs.values()) + 1,
        asset_default="all",
        probe_capability="metadata_api",
        routes=(
            runtime_catalog.ProviderRouteSpec(
                name="browser_html",
                kind="html",
                browser_required=True,
                browser_preflight=True,
                requires_playwright=True,
            ),
            runtime_catalog.ProviderRouteSpec(
                name="assets",
                kind="assets",
                timeout_seconds=20,
                concurrency=2,
            ),
        ),
    )
    updated_specs = {**existing_specs, synthetic.name: synthetic}
    updated_sources = {
        **dict(runtime_catalog.SOURCE_PROVIDER_MAP),
        "synthetic_html": synthetic.name,
    }

    with (
        mock.patch.object(runtime_catalog, "PROVIDER_CATALOG", updated_specs),
        mock.patch.object(runtime_catalog, "SOURCE_PROVIDER_MAP", updated_sources),
    ):
        payload = provider_catalog_payload()

    synthetic_payload = payload["providers"][-1]
    assert synthetic_payload["provider"] == synthetic.name
    assert synthetic_payload["sources"] == ["synthetic_html"]
    assert synthetic_payload["asset_default"] == "all"
    assert any(route["kind"] == "assets" for route in synthetic_payload["routes"])
    assert synthetic_payload["capabilities"]["supports_browser_preflight"] is True
    assert payload["source_provider_map"]["synthetic_html"] == synthetic.name
    assert payload["provider_count"] == len(existing_specs) + 1
    assert payload["source_count"] == len(updated_sources)


def test_catalog_runtime_facts_are_read_only_and_derived_from_runtime_owners(
    monkeypatch,
):
    from paper_fetch.browser_runtime_policy import engine_name, package_versions
    from paper_fetch.providers.browser_runtime import preparation

    def forbidden(*args, **kwargs):
        raise AssertionError("catalog must not prepare or download components")

    monkeypatch.setattr(preparation, "prepare_chromium", forbidden)
    facts = provider_catalog_payload()["browser_runtime"]
    assert facts["backend"] == "scrapling"
    assert facts["required_versions"] == preparation.BROWSER_PACKAGE_PINS
    assert facts["package_versions"] == package_versions()
    assert facts["platform_engine"] == engine_name()
    assert facts["preparation"] == "on_demand"
    assert facts["preparation_reuse_scope"] == "request_or_batch"
