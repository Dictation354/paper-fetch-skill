"""Provider bundle types and fixed-catalog validation."""

from __future__ import annotations

import importlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from threading import RLock
from typing import TYPE_CHECKING, Any, Literal, Protocol

from ..provider_contracts import (
    MetadataProbeShortCircuit,
    ProviderSpec,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from xml.etree.ElementTree import Element

    from bs4 import Tag

    from ..extraction.attachment_ledger import AttachmentEntry
    from ..extraction.html.provider_rules import ProviderHtmlRules
    from ..extraction.html.signals import HtmlExtractionFailure
    from ..http import HttpTransport
    from ..models.segments import Paragraph
    from ..source_snapshot import SourceInputs
    from .base import ProviderClient, ProviderFailure


class ProviderClientFactory(Protocol):
    def __call__(
        self,
        transport: HttpTransport,
        env: Mapping[str, str],
    ) -> ProviderClient: ...


@dataclass(frozen=True)
class BrowserPagePolicy:
    body_selectors: tuple[str, ...] = ()
    body_probe: str = ""
    snapshot: Literal["main", "default"] = "default"
    capture_document: Callable[..., None] | None = None
    finish_http_review: Callable[..., tuple[Any, list[str]]] | None = None
    document_hosts: tuple[str, ...] = ()
    prepare_browser_page: Callable[..., Mapping[str, Any] | None] | None = None
    extract_source_markdown: Callable[..., tuple[str, dict[str, Any]]] | None = None
    prepare_article_links: Callable[[Tag, str], None] | None = None
    include_article_details: Callable[[dict[str, Any], Tag], None] | None = None
    register_article_inputs: Callable[[SourceInputs], None] | None = None
    public_article_fields: Callable[[Tag, str], dict[str, Any]] | None = None
    replay_article_html: Callable[[SourceInputs, str], str] | None = None

    def summarize(self, html: str, /) -> str:
        from ..extraction.html.signals import summarize_html

        return summarize_html(html)

    def missing_title(self, html: str) -> str:
        from bs4 import BeautifulSoup

        from ..quality.html_availability import choose_parser, extract_page_title

        return extract_page_title(BeautifulSoup(html, choose_parser())) or ""

    def accepts_document(self, url: str, html: str, doi: str, /) -> bool:
        from ..publisher_identity import extract_doi_from_url, normalize_doi

        return normalize_doi(extract_doi_from_url(url)) == doi

    def route_blocker(self, trace: dict[str, Any]) -> Callable[[str], bool] | None:
        return None

    def readiness_deadline(
        self, current: float | None, budget: float | None
    ) -> float | None:
        import time

        if current is None and budget is not None:
            return time.monotonic() + max(0.0, budget)
        return current

    def readiness_probe(
        self, args: dict[str, Any], doi: str | None, response_url: str | None
    ) -> Callable[[Any], bool] | None:
        return None

    def finish_body(
        self,
        page: Any,
        *,
        deadline: float,
        cancel_check: Callable[[], None] | None = None,
    ) -> str | None:
        return None

    def review_status(
        self,
        detect: Callable[..., HtmlExtractionFailure | None],
        diagnostics: dict[str, Any],
        *,
        status: int | None,
        **evidence: Any,
    ) -> HtmlExtractionFailure | None:
        return detect(status)

    def record_failure(self, details: dict[str, Any], trace: dict[str, Any]) -> None:
        pass


class PreviewAssetAnnotator(Protocol):
    def __call__(
        self,
        outcome: dict[str, Any],
        original: Mapping[str, Any] | None,
        *,
        recovered: bool,
        browser_attempted: bool,
    ) -> None: ...


@dataclass(frozen=True)
class BrowserAssetPolicy:
    """Provider-declared capabilities consumed by shared browser execution."""

    click_supplements: Literal["serial", "during_body"] | None = None
    supplement_link: Callable[..., tuple[Any, bool]] | None = None
    prepare_control: Callable[..., Any] | None = None
    supplement_activate: Callable[..., None] | None = None
    download_filename: Callable[[str, str], str] | None = None
    supplement_budget_ms: int | None = None
    viewer_targets: Callable[[Tag], list[Tag]] | None = None
    viewer_match: (
        Callable[[str, str, Tag, Mapping[str, Any], list[str]], bool | None] | None
    ) = None
    promote_viewer_image: Callable[[str | None], str | None] | None = None
    figure_page_discovery: bool = True
    preview_fallback: bool = True
    degrade_figure_preview_fallback: bool = False
    # A selector requests direct-original priority and owner-thread preloading.
    preload_figure_selector: str | None = None
    annotate_preview: PreviewAssetAnnotator | None = None
    small_formula_images: bool = False
    target_match_kinds: tuple[str, ...] = ()
    image_navigation: Literal["commit", "wait_target", "domcontentloaded"] = (
        "domcontentloaded"
    )

    click_failure_prefix = "supplement_click"
    retry_supplements = True

    time_figure_transfers = False
    missing_rendition_reason = "no_eligible_rendition"

    def record_candidate_failure(self, asset, failed_attempt, previous) -> None:
        """Retain provider-specific details for a rejected candidate."""

    def review_figure_response(self, response, content_type, body, block_reason):
        return block_reason

    recovered_source: str | None = None

    def source_binding(self, asset, article: str) -> str | None:
        return None

    def file_issue(self, asset, digest: str, article: str = "") -> str | None:
        return None

    def image_locator(
        self, host: str, path: str, query: str, rendition: bool
    ) -> tuple[str, str, set[str]]:
        return host, path, set()

    def viewer_conflict(self, page: str, url: str) -> bool:
        return False

    def media_article(self, url: str, path: str) -> str:
        return ""

    def original_image_match(self, asset: Mapping[str, Any], url: str) -> bool | None:
        """Match a publisher original to its displayed renditions, if applicable."""
        return None

    def matches_media_redirect(self, requested: str, final: str) -> bool:
        return False

    def rendition_parameters(self, host: str) -> set[str]:
        return set()

    def reusable_image(self, asset, url) -> bool:
        return True

    def accepts_control_alias(self, url: str, targets: list[str]) -> bool:
        return False

    def accepts_request_alias(self, url: str, target: str) -> bool:
        return False

    def image_payload(
        self, article: Callable, fetch: Callable, request: Callable
    ) -> Any:
        return article() or fetch() or request()


def image_source_policy(kind: str | None) -> BrowserAssetPolicy | None:
    if kind:
        from ._definitions import BUILTIN_PROVIDER_DEFINITIONS

        for definition in BUILTIN_PROVIDER_DEFINITIONS:
            if kind in definition.image_sources:
                return browser_asset_policy(definition.catalog.name)
    return None


def image_url_policy(url: str) -> BrowserAssetPolicy:
    from urllib.parse import urlsplit

    from ..publisher_identity import infer_provider_from_url
    from ._definitions import BUILTIN_PROVIDER_DEFINITIONS

    host = urlsplit(url).hostname
    for definition in BUILTIN_PROVIDER_DEFINITIONS:
        if host in definition.image_hosts:
            return browser_asset_policy(definition.catalog.name)
    return browser_asset_policy(infer_provider_from_url(url))


def browser_page_policy(provider: str) -> BrowserPagePolicy:
    bundle = optional_provider_bundle(provider)
    return bundle.browser_page_policy if bundle else BrowserPagePolicy()


def browser_asset_policy(provider: str | None) -> BrowserAssetPolicy:
    bundle = optional_provider_bundle(provider)
    return bundle.browser_asset_policy if bundle else BrowserAssetPolicy()


@dataclass(frozen=True)
class ProviderBundle:
    catalog: ProviderSpec
    # Browser page behavior stays with the declaring provider.
    client_factory: ProviderClientFactory
    snapshot_parameters: tuple[str, ...] = ()
    snapshot_response: str | None = None
    plain_text_source: bool = False
    optional_page_prefix: str | None = None
    required_resources: Callable[[dict[str, Any], bool], list[str]] | None = None
    metadata_probe_short_circuit: MetadataProbeShortCircuit | None = None
    html_rules: ProviderHtmlRules | None = None
    browser_page_policy: BrowserPagePolicy = BrowserPagePolicy()
    browser_asset_policy: BrowserAssetPolicy = BrowserAssetPolicy()
    browser_pdf_mode: Literal["auto", "browser", "seeded_browser"] = "auto"
    navigate_pdf: Callable[..., Any] | None = None
    download_pdf: Callable[..., Mapping[str, Any]] | None = None
    pdf_failure_details: Callable[..., dict[str, Any]] | None = None
    propagate_failure: Callable[[ProviderFailure], bool] | None = None
    terminal_error_category: str | None = None
    attachment_role: Callable[[Tag, str], tuple[str, str] | None] | None = None
    unavailable_material: Callable[[Tag, str], bool] | None = None
    attachment_target: Callable[[Tag, str, str], str | None] | None = None
    attachment_alias: Callable[[Tag, str, str], tuple[str, bool] | None] | None = None
    # Repeated file controls share both a publisher ID and a public target.
    attachment_identity: Callable[[Tag, str, str], tuple[str, str] | None] | None = None
    material_fields: Callable[[AttachmentEntry, dict[str, Any]], None] | None = None
    reconcile_mathml: Callable[..., tuple[str, dict]] | None = None
    native_mathml_latex: Callable[[Element, str, str], str] | None = None
    html_equation: Callable[[Tag, str], Paragraph | None] | None = None
    allow_missing_trailing_cell: bool = False
    owns_attachment_inventory: bool = False
    xml_attachments: Callable[[Element, str, str], Iterator[AttachmentEntry]] | None = (
        None
    )
    json_attachments: (
        Callable[[Mapping[str, Any], str, str], Iterator[AttachmentEntry]] | None
    ) = None
    jats_publication_year: Callable[[Element, str], str | None] | None = None
    jats_mixed_citation_label: Callable[[str], str] | None = None
    xml_cross_ref_prefix: str = ""

    def __post_init__(self) -> None:
        if not self.catalog.name:
            raise ValueError("Provider bundle catalog name is required.")
        if not callable(self.client_factory):
            raise TypeError("Provider bundle client_factory must be callable.")
        if self.metadata_probe_short_circuit is not None and not callable(
            self.metadata_probe_short_circuit
        ):
            raise TypeError(
                "Provider bundle metadata_probe_short_circuit must be callable."
            )
        if self.html_rules is not None and self.html_rules.name != self.catalog.name:
            if self.catalog.name not in (
                self.html_rules.name,
                *self.html_rules.aliases,
            ):
                raise ValueError(
                    "Provider bundle HTML rules must match the catalog provider name."
                )


def _identity_token(value: str | None) -> str:
    return str(value or "").strip().lower().rstrip(".")


def _prefix_overlaps(left: str, right: str) -> bool:
    return left == right or left.startswith(right) or right.startswith(left)


def _domain_within_suffix(domain: str, suffix: str) -> bool:
    return domain == suffix or domain.endswith(f".{suffix}")


def _provider_identity_conflicts(
    left: ProviderSpec,
    right: ProviderSpec,
) -> tuple[str, ...]:
    conflicts: set[str] = set()
    aliases = left.normalized_publisher_aliases & right.normalized_publisher_aliases
    conflicts.update(f"alias:{alias}" for alias in aliases)

    left_prefixes = tuple(
        token for value in left.doi_prefixes if (token := _identity_token(value))
    )
    right_prefixes = tuple(
        token for value in right.doi_prefixes if (token := _identity_token(value))
    )
    conflicts.update(
        f"doi_prefix:{left_prefix}|{right_prefix}"
        for left_prefix in left_prefixes
        for right_prefix in right_prefixes
        if _prefix_overlaps(left_prefix, right_prefix)
    )

    # ESS preprints have a more specific namespace within Wiley's legacy registrant.
    if {left.name, right.name} == {"essoar", "wiley"}:
        conflicts.discard("doi_prefix:10.1002/essoar|10.1002/")
        conflicts.discard("doi_prefix:10.1002/|10.1002/essoar")

    left_exact = tuple(
        token for value in left.domains if (token := _identity_token(value))
    )
    right_exact = tuple(
        token for value in right.domains if (token := _identity_token(value))
    )
    left_suffix = tuple(
        token for value in left.domain_suffixes if (token := _identity_token(value))
    )
    right_suffix = tuple(
        token for value in right.domain_suffixes if (token := _identity_token(value))
    )
    conflicts.update(
        f"domain_exact:{domain}" for domain in set(left_exact) & set(right_exact)
    )
    conflicts.update(
        f"domain_exact_suffix:{domain}|{suffix}"
        for domain in left_exact
        for suffix in right_suffix
        if _domain_within_suffix(domain, suffix)
    )
    conflicts.update(
        f"domain_exact_suffix:{domain}|{suffix}"
        for domain in right_exact
        for suffix in left_suffix
        if _domain_within_suffix(domain, suffix)
    )
    conflicts.update(
        f"domain_suffix:{left_domain}|{right_domain}"
        for left_domain in left_suffix
        for right_domain in right_suffix
        if _domain_within_suffix(left_domain, right_domain)
        or _domain_within_suffix(right_domain, left_domain)
    )
    return tuple(sorted(conflicts))


def validate_provider_identity_conflicts(
    left: ProviderSpec,
    right: ProviderSpec,
) -> None:
    """Reject ambiguous identities in the fixed built-in provider catalog."""

    conflicts = _provider_identity_conflicts(left, right)
    if not conflicts:
        return
    details = ", ".join(conflicts)
    conflict_label = (
        "domain conflict"
        if all(conflict.startswith("domain_") for conflict in conflicts)
        else "identity conflict"
    )
    raise ValueError(
        f"Provider {conflict_label}: {left.name} vs {right.name}: {details}."
    )


_BUNDLE_CACHE: dict[str, ProviderBundle] = {}


# Serializes concurrent first imports, including the validation/cache publication.
_BUNDLE_LOCK = RLock()


def optional_provider_bundle(name: str | None) -> ProviderBundle | None:
    if not name:
        return None
    try:
        return provider_bundle(name)
    except KeyError:
        return None


def provider_bundle(name: str) -> ProviderBundle:
    from ._definitions import PROVIDER_DEFINITIONS

    normalized = str(name or "").strip().lower()
    try:
        definition = PROVIDER_DEFINITIONS[normalized]
    except KeyError as exc:
        raise KeyError(f"Unknown provider bundle: {name!r}") from exc
    with _BUNDLE_LOCK:
        if normalized not in _BUNDLE_CACHE:
            bundle = importlib.import_module(
                f".{normalized}", __package__
            ).PROVIDER_BUNDLE
            if bundle.catalog is not definition.catalog:
                raise ValueError(
                    f"Provider implementation disagrees with definition: {normalized}"
                )
            rules = bundle.html_rules
            if (rules is None) != (not definition.rules_name) or (
                rules is not None
                and (rules.name, rules.aliases, rules.noise_profile)
                != (
                    definition.rules_name,
                    definition.rules_aliases,
                    definition.noise_profile,
                )
            ):
                raise ValueError(
                    f"Provider HTML rules disagree with definition: {normalized}"
                )
            _BUNDLE_CACHE[normalized] = bundle
        return _BUNDLE_CACHE[normalized]
