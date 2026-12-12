"""Static provider identity, routing, and capability catalog."""

from __future__ import annotations

import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Iterator, Sequence
from collections.abc import Mapping as MappingABC
from types import MappingProxyType
from typing import Any, overload

from .acquisition import AcquisitionProvenance
from .provider_contracts import (
    ATYPON_DEFAULT_PDF_PATH_TEMPLATES as ATYPON_DEFAULT_PDF_PATH_TEMPLATES,
)
from .provider_contracts import (
    DEFAULT_BODY_TEXT_THRESHOLDS as DEFAULT_BODY_TEXT_THRESHOLDS,
)
from .provider_contracts import (
    AssetDefault as AssetDefault,
)
from .provider_contracts import (
    BodyTextThresholds as BodyTextThresholds,
)
from .provider_contracts import (
    MetadataProbeShortCircuit as MetadataProbeShortCircuit,
)
from .provider_contracts import (
    PdfSourcePathTemplate as PdfSourcePathTemplate,
)
from .provider_contracts import (
    ProviderRouteKind as ProviderRouteKind,
)
from .provider_contracts import (
    ProviderRouteSpec as ProviderRouteSpec,
)
from .provider_contracts import (
    ProviderRouteTransport as ProviderRouteTransport,
)
from .provider_contracts import (
    ProviderSpec as ProviderSpec,
)
from .provider_contracts import (
    RouteExecutionPolicy as RouteExecutionPolicy,
)
from .provider_contracts import (
    _default_route_acceptance as _default_route_acceptance,
)
from .provider_contracts import (
    _default_route_timeout as _default_route_timeout,
)
from .providers._definitions import BUILTIN_PROVIDER_DEFINITIONS, PROVIDER_DEFINITIONS
from .providers._registry import ProviderBundle, provider_bundle


def _normalize_catalog_token(value: str | None) -> str:
    return str(value or "").strip().lower().rstrip(".")


def _normalize_hostname(value: str | None) -> str:
    normalized = _normalize_catalog_token(value)
    if not normalized:
        return ""
    if "://" in normalized:
        return _normalize_catalog_token(urllib.parse.urlparse(normalized).hostname)
    if "/" in normalized:
        normalized = normalized.split("/", 1)[0]
    if "@" in normalized:
        normalized = normalized.rsplit("@", 1)[-1]
    if normalized.startswith("["):
        return normalized.strip("[]")
    if ":" in normalized:
        normalized = normalized.split(":", 1)[0]
    return normalized


def host_matches_domain(hostname: str | None, domain: str | None) -> bool:
    host = _normalize_hostname(hostname)
    normalized_domain = _normalize_catalog_token(domain)
    return bool(
        host
        and normalized_domain
        and (host == normalized_domain or host.endswith(f".{normalized_domain}"))
    )


def _provider_spec(provider_name: str | None) -> ProviderSpec | None:
    return PROVIDER_CATALOG.get(_normalize_catalog_token(provider_name))


def provider_domains(provider_name: str | None) -> tuple[str, ...]:
    return (
        spec.domains + spec.domain_suffixes
        if (spec := _provider_spec(provider_name)) is not None
        else ()
    )


def provider_base_domains(provider_name: str | None) -> tuple[str, ...]:
    return (
        spec.base_domains or spec.domains
        if (spec := _provider_spec(provider_name)) is not None
        else ()
    )


def provider_batch_concurrency(provider_name: str | None) -> int:
    """Return the production batch limit for one resolved provider lane."""

    spec = _provider_spec(provider_name)
    if spec is None or spec.batch_concurrency is None:
        return 1
    return spec.batch_concurrency


def provider_routes(provider_name: str | None) -> tuple[ProviderRouteSpec, ...]:
    spec = _provider_spec(provider_name)
    return spec.routes if spec is not None else ()


def provider_route(
    provider_name: str | None, route_name: str | None
) -> ProviderRouteSpec | None:
    normalized_route = _normalize_catalog_token(route_name)
    return next(
        (
            route
            for route in provider_routes(provider_name)
            if route.name == normalized_route
        ),
        None,
    )


def _template_hostname(template: str | None) -> str:
    value = str(template or "").strip()
    if "://" not in value:
        return ""
    return _normalize_hostname(urllib.parse.urlsplit(value).hostname)


def _compiled_provider_hosts(
    spec: ProviderSpec,
    route: ProviderRouteSpec,
) -> tuple[str, ...]:
    """Return every catalog-declared network identity for a route.

    These values remain useful for routing, governance, and explicit caller
    policy construction, but compiling a provider route does not automatically
    authorize them for HTTP requests.
    """

    candidates = [
        *route.hosts,
        *spec.domains,
        *spec.domain_suffixes,
        *spec.base_domains,
        *spec.api_hosts,
        *(source.domain for source in spec.pdf_source_path_templates),
        *(_template_hostname(template) for _name, template in spec.api_url_templates),
        *(
            _template_hostname(template)
            for template in (
                *spec.html_path_templates,
                *spec.xml_path_templates,
                *spec.landing_path_templates,
                *spec.pdf_path_templates,
            )
        ),
    ]
    return tuple(
        dict.fromkeys(
            host for value in candidates if (host := _normalize_hostname(value))
        )
    )


def compile_route_execution_policy(
    provider_name: str,
    route_name: str,
) -> RouteExecutionPolicy:
    """Compile the sole catalog-to-runtime policy for an exact provider route."""

    normalized_provider = _normalize_catalog_token(provider_name)
    spec = _provider_spec(normalized_provider)
    if spec is None:
        raise ValueError(f"Unknown provider route policy: {provider_name!r}")
    route = provider_route(normalized_provider, route_name)
    if route is None:
        raise ValueError(
            f"Unknown provider route policy: {normalized_provider}:{route_name}"
        )
    timeout_seconds = int(route.timeout_seconds or _default_route_timeout(route))
    concurrency = int(route.concurrency or 1)
    qps_values = (float(route.qps),) if route.qps is not None else ()
    qps = min(qps_values) if qps_values else None
    transient_categories = tuple(
        dict.fromkeys(
            category
            for raw_category in route.transient_retry_categories
            if (category := _normalize_catalog_token(raw_category))
        )
    )
    wait_budget = float(route.rate_limit_wait_budget_seconds or 0.0)
    transient_retries = int(route.transient_retries or 0)
    rate_limit_retries = int(route.rate_limit_retries or 0)
    sensitive_headers = tuple(
        dict.fromkeys(
            header
            for raw_header in spec.sensitive_headers
            if (header := _normalize_catalog_token(raw_header))
        )
    )
    return RouteExecutionPolicy(
        provider=normalized_provider,
        route=route.name,
        kind=route.kind,
        hosts=_compiled_provider_hosts(spec, route),
        sensitive_headers=sensitive_headers,
        timeout_seconds=timeout_seconds,
        concurrency=concurrency,
        qps=qps,
        minimum_interval_seconds=(1.0 / qps if qps is not None else 0.0),
        rate_limit_wait_budget_seconds=wait_budget,
        transient_retry_categories=transient_categories,
        transient_retries=transient_retries,
        rate_limit_retries=rate_limit_retries,
        acceptance_policy=route.acceptance_policy,
        asset_scope=route.asset_scope or spec.asset_default,
    )


def compile_route_execution_policy_for_kind(
    provider_name: str,
    kind: ProviderRouteKind,
    *,
    prefer_transport: ProviderRouteTransport | None = None,
) -> RouteExecutionPolicy:
    """Compile the first catalog route for a runtime representation kind."""

    candidates = [
        route
        for route in provider_routes(provider_name)
        if route.kind == kind
        and (prefer_transport is None or route.transport == prefer_transport)
    ]
    if not candidates and prefer_transport is not None:
        candidates = [
            route for route in provider_routes(provider_name) if route.kind == kind
        ]
    if not candidates:
        raise ValueError(f"No {kind!r} route declared for provider: {provider_name!r}")
    selected = min(candidates, key=lambda route: int(route.order or 0))
    return compile_route_execution_policy(provider_name, selected.name)


def effective_route_asset_scope(
    requested: AssetDefault | None,
    *,
    provider_name: str | None,
    route_name: str | None = None,
) -> AssetDefault:
    """Merge the public asset profile with the compiled route default.

    An explicit ``none|body|all`` remains a user override for compatibility.
    When the caller leaves the profile unset, the exact route's compiled
    ``asset_scope`` selects execution; unknown providers fail closed.
    """

    if requested is not None:
        return requested
    normalized_provider = _normalize_catalog_token(provider_name)
    if not normalized_provider:
        return "none"
    try:
        compiled = (
            compile_route_execution_policy(normalized_provider, route_name)
            if route_name
            else compile_route_execution_policy_for_kind(normalized_provider, "assets")
        )
    except ValueError:
        return "none"
    return compiled.asset_scope


def acquisition_for_provider_route(
    provider_name: str | None,
    route_name: str | None,
    *,
    fallback_used: bool = False,
) -> AcquisitionProvenance | None:
    """Build exact public acquisition provenance from the route catalog."""

    normalized_provider = _normalize_catalog_token(provider_name)
    route = provider_route(normalized_provider, route_name)
    if (
        not normalized_provider
        or route is None
        or route.kind == "assets"
        or route.transport is None
    ):
        return None
    return AcquisitionProvenance(
        provider=normalized_provider,
        route=route.name,
        representation=route.kind,
        transport=route.transport,
        fallback_used=fallback_used,
    )


def acquisition_matches_provider_route(
    acquisition: AcquisitionProvenance | None,
) -> bool:
    """Validate an acquisition object against the authoritative route catalog."""

    if acquisition is None:
        return False
    route = provider_route(acquisition.provider, acquisition.route)
    return bool(
        route is not None
        and route.kind != "assets"
        and route.kind == acquisition.representation
        and route.transport == acquisition.transport
    )


def provider_has_browser_route(provider_name: str | None) -> bool:
    return any(
        route.browser_required or route.browser_optional
        for route in provider_routes(provider_name)
    )


def provider_requires_browser(provider_name: str | None) -> bool:
    return any(route.browser_required for route in provider_routes(provider_name))


def provider_has_optional_browser_route(provider_name: str | None) -> bool:
    return any(route.browser_optional for route in provider_routes(provider_name))


def provider_requires_playwright(provider_name: str | None) -> bool:
    return any(route.requires_playwright for route in provider_routes(provider_name))


def provider_supports_browser_preflight(provider_name: str | None) -> bool:
    return any(route.browser_preflight for route in provider_routes(provider_name))


def provider_supports_auth(provider_name: str | None) -> bool:
    return any(route.auth_supported for route in provider_routes(provider_name))


def provider_requires_pdf_conversion(provider_name: str | None) -> bool:
    return any(
        route.requires_pdf_conversion for route in provider_routes(provider_name)
    )


def provider_html_path_templates(provider_name: str | None) -> tuple[str, ...]:
    return (
        spec.html_path_templates
        if (spec := _provider_spec(provider_name)) is not None
        else ()
    )


def provider_xml_path_templates(provider_name: str | None) -> tuple[str, ...]:
    return (
        spec.xml_path_templates
        if (spec := _provider_spec(provider_name)) is not None
        else ()
    )


def provider_landing_path_templates(provider_name: str | None) -> tuple[str, ...]:
    return (
        spec.landing_path_templates
        if (spec := _provider_spec(provider_name)) is not None
        else ()
    )


def provider_pdf_path_templates(provider_name: str | None) -> tuple[str, ...]:
    return (
        spec.pdf_path_templates
        if (spec := _provider_spec(provider_name)) is not None
        else ()
    )


def provider_pdf_source_path_templates(
    provider_name: str | None,
) -> tuple[PdfSourcePathTemplate, ...]:
    return (
        spec.pdf_source_path_templates
        if (spec := _provider_spec(provider_name)) is not None
        else ()
    )


def provider_crossref_pdf_position(provider_name: str | None) -> int:
    return (
        int(spec.crossref_pdf_position)
        if (spec := _provider_spec(provider_name)) is not None
        else 0
    )


def matching_provider_domain(
    provider_name: str | None, hostname: str | None
) -> str | None:
    for domain in provider_domains(provider_name):
        if host_matches_domain(hostname, domain):
            return domain
    return None


def provider_domain_matches(provider_name: str | None, hostname: str | None) -> bool:
    return matching_provider_domain(provider_name, hostname) is not None


def api_like_hosts() -> frozenset[str]:
    return frozenset(
        _normalize_hostname(host)
        for spec in PROVIDER_CATALOG.values()
        for host in spec.api_hosts
        if _normalize_hostname(host)
    )


def is_declared_api_host(hostname: str | None) -> bool:
    return _normalize_hostname(hostname) in api_like_hosts()


def provider_api_url_template(
    provider_name: str | None, template_name: str
) -> str | None:
    spec = _provider_spec(provider_name)
    if spec is None:
        return None
    for name, template in spec.api_url_templates:
        if name == template_name:
            return template
    return None


def provider_sensitive_header_names() -> frozenset[str]:
    return frozenset(
        _normalize_catalog_token(header)
        for spec in PROVIDER_CATALOG.values()
        for header in spec.sensitive_headers
        if _normalize_catalog_token(header)
    )


def provider_metadata_probe_short_circuit(
    provider_name: str | None,
) -> MetadataProbeShortCircuit | None:
    normalized = _normalize_catalog_token(provider_name)
    if not normalized:
        return None
    bundle = PROVIDER_BUNDLE_MAP.get(normalized)
    return bundle.metadata_probe_short_circuit if bundle is not None else None


def provider_persists_provider_html(provider_name: str | None) -> bool:
    spec = _provider_spec(provider_name)
    return bool(spec and spec.persist_provider_html)


def _xml_identity_hints(
    xml_root: ET.Element | None,
) -> tuple[str, list[str]]:
    if xml_root is None:
        return "", []
    doi = ""
    publisher_values: list[str] = []
    for node in xml_root.iter():
        if not isinstance(node.tag, str):
            continue
        local_name = node.tag.rsplit("}", 1)[-1].lower()
        text = " ".join("".join(node.itertext()).split())
        if (
            not doi
            and local_name == "article-id"
            and _normalize_catalog_token(node.get("pub-id-type")) == "doi"
        ):
            doi = _normalize_catalog_token(text)
        elif local_name in {"publisher-name", "journal-title"} and text:
            publisher_values.append(_normalize_catalog_token(text))
    return doi, publisher_values


def _provider_candidates_for_publisher_values(
    values: list[str],
) -> set[str]:
    candidates: set[str] = set()
    for spec in ordered_provider_specs():
        aliases = {
            _normalize_catalog_token(spec.display_name),
            *(_normalize_catalog_token(alias) for alias in spec.publisher_aliases),
        }
        if any(
            value
            and any(
                value == alias or alias in value or value in alias
                for alias in aliases
                if alias
            )
            for value in values
        ):
            candidates.add(spec.name)
    return candidates


def provider_for_xml_source(
    root_tag: str | None,
    xml_path: str | None,
    *,
    xml_root: ET.Element | None = None,
    doi: str | None = None,
    publisher: str | None = None,
    journal: str | None = None,
) -> str:
    root_name = _normalize_catalog_token(root_tag)
    lower_path = str(xml_path or "").lower()
    specs = ordered_provider_specs()
    path_candidates = {
        spec.name
        for spec in specs
        if any(token and token.lower() in lower_path for token in spec.xml_file_tokens)
    }
    root_candidates = {
        spec.name
        for spec in specs
        if root_name
        and root_name in {_normalize_catalog_token(tag) for tag in spec.xml_root_tags}
    }
    extracted_doi, publisher_values = _xml_identity_hints(xml_root)
    normalized_doi = _normalize_catalog_token(doi) or extracted_doi
    doi_candidates = {
        spec.name
        for spec in specs
        if normalized_doi
        and any(
            normalized_doi.startswith(_normalize_catalog_token(prefix))
            for prefix in spec.doi_prefixes
        )
    }
    publisher_values.extend(
        value
        for value in (
            _normalize_catalog_token(publisher),
            _normalize_catalog_token(journal),
        )
        if value
    )
    publisher_candidates = _provider_candidates_for_publisher_values(publisher_values)

    strong_sets = [
        candidates
        for candidates in (doi_candidates, publisher_candidates)
        if candidates
    ]
    if strong_sets:
        compatible = set.intersection(*strong_sets)
        if len(compatible) != 1:
            return "unknown"
        selected = next(iter(compatible))
        if len(path_candidates) == 1 and selected not in path_candidates:
            return "unknown"
        if root_candidates and selected not in root_candidates:
            return "unknown"
        return selected
    if len(path_candidates) == 1:
        return next(iter(path_candidates))
    if len(root_candidates) == 1:
        return next(iter(root_candidates))
    return "unknown"


def provider_emits_html_managed_marker(provider_name: str | None) -> bool:
    spec = _provider_spec(provider_name)
    return bool(spec and spec.official and spec.emits_html_managed_marker)


def provider_body_text_thresholds(provider_name: str | None) -> BodyTextThresholds:
    spec = _provider_spec(provider_name)
    return (
        spec.body_text_thresholds if spec is not None else DEFAULT_BODY_TEXT_THRESHOLDS
    )


def sources_by_provider() -> dict[str, frozenset[str]]:
    grouped: dict[str, set[str]] = {}
    for source, provider in SOURCE_PROVIDER_MAP.items():
        grouped.setdefault(provider, set()).add(source)
    return {provider: frozenset(sources) for provider, sources in grouped.items()}


def ordered_provider_specs() -> tuple[ProviderSpec, ...]:
    return tuple(sorted(PROVIDER_CATALOG.values(), key=lambda spec: spec.status_order))


def identity_ordered_provider_specs() -> tuple[ProviderSpec, ...]:
    """Return deterministic identity precedence for the conflict-free catalog."""

    return tuple(
        sorted(
            PROVIDER_CATALOG.values(),
            key=lambda spec: (
                spec.status_order,
                spec.name,
            ),
        )
    )


def provider_names() -> tuple[str, ...]:
    return tuple(spec.name for spec in ordered_provider_specs())


def official_provider_names() -> tuple[str, ...]:
    return tuple(spec.name for spec in ordered_provider_specs() if spec.official)


def browser_preflight_provider_names() -> tuple[str, ...]:
    return tuple(
        spec.name
        for spec in ordered_provider_specs()
        if provider_supports_browser_preflight(spec.name)
    )


def provider_status_order() -> tuple[str, ...]:
    return provider_names()


def is_official_provider(provider_name: str | None) -> bool:
    spec = _provider_spec(provider_name)
    return bool(spec and spec.official)


def provider_managed_abstract_only_names() -> frozenset[str]:
    return frozenset(
        spec.name
        for spec in PROVIDER_CATALOG.values()
        if spec.provider_managed_abstract_only
    )


def provider_display_names() -> dict[str, str]:
    return {spec.name: spec.display_name for spec in PROVIDER_CATALOG.values()}


def default_asset_profile_for_provider(provider_name: str | None) -> AssetDefault:
    spec = _provider_spec(provider_name)
    return spec.asset_default if spec is not None else "none"


def provider_for_source(source_name: str | None) -> str | None:
    normalized = str(source_name or "").strip().lower()
    return SOURCE_PROVIDER_MAP.get(normalized)


def accepts_attached_supplementary(source: str | None) -> bool:
    definition = PROVIDER_DEFINITIONS.get(provider_for_source(source) or "")
    return bool(definition and definition.attached_supplementary)


def has_dedicated_landing_probe(provider: str | None) -> bool:
    definition = PROVIDER_DEFINITIONS.get(provider or "")
    return bool(definition and definition.dedicated_landing_probe)


def matches_article_api(provider: str, url: urllib.parse.SplitResult) -> bool:
    definition = PROVIDER_DEFINITIONS.get(provider)
    scope = definition.article_api if definition else None
    return bool(scope and url.hostname == scope[0] and url.path.startswith(scope[1]))


def provider_render_policy_for_source(source_name: str | None) -> Any | None:
    provider_name = provider_for_source(source_name)
    if not provider_name:
        return None
    from .providers._registry import provider_bundle

    try:
        return provider_bundle(provider_name).render_policy
    except KeyError:
        return None


def known_article_source_names() -> frozenset[str]:
    return frozenset(SOURCE_PROVIDER_MAP)


def default_asset_profile_for_source(source_name: str | None) -> AssetDefault:
    provider_name = provider_for_source(source_name)
    return default_asset_profile_for_provider(provider_name)


def provider_probe_capability(provider_name: str | None) -> str:
    spec = _provider_spec(provider_name)
    return spec.probe_capability if spec is not None else ""


def provider_supports_metadata_api_probe(provider_name: str | None) -> bool:
    return provider_probe_capability(provider_name) in {
        "metadata_api",
        "browser_metadata",
    }


PROVIDER_CATALOG: MappingABC[str, ProviderSpec] = MappingProxyType(
    {
        definition.catalog.name: definition.catalog
        for definition in BUILTIN_PROVIDER_DEFINITIONS
    }
)
SOURCE_PROVIDER_MAP: MappingABC[str, str] = MappingProxyType(
    {
        source: definition.catalog.name
        for definition in BUILTIN_PROVIDER_DEFINITIONS
        for source in definition.sources
    }
)


class _ProviderBundleMap(MappingABC[str, ProviderBundle]):
    def __getitem__(self, name: str) -> ProviderBundle:
        if name not in PROVIDER_CATALOG:
            raise KeyError(name)
        return provider_bundle(name)

    def __iter__(self) -> Iterator[str]:
        return iter(PROVIDER_CATALOG)

    def __len__(self) -> int:
        return len(PROVIDER_CATALOG)


class _ProviderBundles(Sequence[ProviderBundle]):
    def __len__(self) -> int:
        return len(PROVIDER_CATALOG)

    @overload
    def __getitem__(self, index: int) -> ProviderBundle: ...

    @overload
    def __getitem__(self, index: slice) -> tuple[ProviderBundle, ...]: ...

    def __getitem__(
        self, index: int | slice
    ) -> ProviderBundle | tuple[ProviderBundle, ...]:
        names = tuple(PROVIDER_CATALOG)
        if isinstance(index, slice):
            return tuple(provider_bundle(name) for name in names[index])
        return provider_bundle(names[index])


PROVIDER_BUNDLE_MAP = _ProviderBundleMap()
PROVIDER_BUNDLES = _ProviderBundles()


def provider_supports_supplementary(provider: str) -> bool:
    from .providers._definitions import PROVIDER_DEFINITIONS

    definition = PROVIDER_DEFINITIONS.get(_normalize_catalog_token(provider))
    return definition is not None and "supplementary" in definition.targets
