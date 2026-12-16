"""Machine-readable view of the runtime provider catalog."""

from __future__ import annotations

import importlib.metadata
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from . import provider_catalog as runtime_catalog
from .browser_runtime_policy import (
    browser_package_pins,
    engine_name,
    package_versions,
    selected_backend,
)
from .config import DEFAULT_USER_AGENT
from .http.errors import TRANSIENT_RETRY_CATEGORIES
from .http.provider_policy import (
    ROUTE_RATE_LIMIT_RETRIES,
    ROUTE_RATE_LIMIT_WAIT_SECONDS,
)
from .provider_contracts import ProviderRouteSpec, RouteExecutionPolicy

PROVIDER_CATALOG_ID = "paper-fetch/provider-catalog"
PROVIDER_CATALOG_SCHEMA_VERSION = 1


def _route_payload(route: ProviderRouteSpec | RouteExecutionPolicy) -> dict[str, Any]:
    return {
        **asdict(route),
        "rate_limit_wait_budget_seconds": ROUTE_RATE_LIMIT_WAIT_SECONDS,
        "transient_retry_categories": TRANSIENT_RETRY_CATEGORIES,
        "rate_limit_retries": ROUTE_RATE_LIMIT_RETRIES,
    }


def _compiled_route_payload(provider: str, route: ProviderRouteSpec) -> dict[str, Any]:
    payload = _route_payload(route)
    payload["execution_policy"] = _route_payload(
        runtime_catalog.compile_route_execution_policy(provider, route.name)
    )
    return json.loads(json.dumps(payload))


def runtime_tool_version() -> str:
    prefix = "paper-fetch-skill/"
    return (
        DEFAULT_USER_AGENT.removeprefix(prefix)
        if DEFAULT_USER_AGENT.startswith(prefix)
        else DEFAULT_USER_AGENT
    )


def provider_catalog_payload() -> dict[str, Any]:
    """Build the resource directly from the discovered provider/source catalog."""

    grouped_sources = runtime_catalog.sources_by_provider()
    providers = [
        {
            "provider": spec.name,
            "display_name": spec.display_name,
            "official": spec.official,
            "sources": sorted(grouped_sources.get(spec.name, ())),
            "asset_default": spec.asset_default,
            "routes": [
                _compiled_route_payload(spec.name, route) for route in spec.routes
            ],
            "capabilities": {
                "html": spec.html_capable,
                "targets": ["paper"]
                + (
                    ["supplementary"]
                    if runtime_catalog.provider_supports_supplementary(spec.name)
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
                "requires_playwright": (
                    runtime_catalog.provider_requires_playwright(spec.name)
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
        for spec in runtime_catalog.ordered_provider_specs()
    ]
    source_provider_map = dict(sorted(runtime_catalog.SOURCE_PROVIDER_MAP.items()))
    return {
        "schema_version": PROVIDER_CATALOG_SCHEMA_VERSION,
        "tool_version": runtime_tool_version(),
        "runtime": runtime_identity(),
        "catalog_id": PROVIDER_CATALOG_ID,
        "provider_count": len(providers),
        "source_count": len(source_provider_map),
        "providers": providers,
        "source_provider_map": source_provider_map,
        "browser_runtime": {
            "backend": selected_backend(provider="pnas"),
            "provider_backends": {"ams": selected_backend(provider="ams")},
            "required_versions": browser_package_pins(),
            "package_versions": package_versions(),
            "platform_engine": engine_name(),
            "preparation": "on_demand",
            "preparation_reuse_scope": "request_or_batch",
        },
    }


__all__ = [
    "PROVIDER_CATALOG_ID",
    "PROVIDER_CATALOG_SCHEMA_VERSION",
    "provider_catalog_payload",
    "runtime_tool_version",
]


def runtime_identity() -> dict[str, Any]:
    module_path = str(Path(__file__).resolve())
    try:
        from .update import find_installation

        installation_root = str(find_installation().root)
    except (ValueError, OSError):
        installation_root = None
    try:
        direct_url = json.loads(
            importlib.metadata.distribution("paper-fetch-skill").read_text(
                "direct_url.json"
            )
            or "null"
        )
    except Exception:
        direct_url = None
    return {
        "tool_version": runtime_tool_version(),
        "executable": sys.executable,
        "python_version": sys.version.split()[0],
        "module_path": module_path,
        "installation_root": installation_root,
        "direct_url": direct_url,
    }


def canonical_provider_hint(value: str) -> str | None:
    """Only suggest a canonical ID when catalog identity/domain evidence is unique."""
    from .provider_catalog import provider_domains

    token = value.strip().lower()
    matches = {
        spec.name
        for spec in runtime_catalog.ordered_provider_specs()
        if token == spec.display_name.lower()
        or any(
            token in domain.lower().split(".") for domain in provider_domains(spec.name)
        )
    }
    return next(iter(matches)) if len(matches) == 1 else None
