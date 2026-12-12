"""Provider-owned HTML extraction, cleanup, and availability rule registry."""

from __future__ import annotations

import copy
import functools
import warnings
from collections.abc import Iterator, Mapping
from collections.abc import Mapping as MappingABC
from collections.abc import Set as SetABC
from dataclasses import dataclass, field, replace
from typing import Any

from ...common_patterns import EXTENDED_DATA_LABEL
from ...utils import normalize_text
from .availability_policy import AvailabilityContainerRules, AvailabilityPolicy
from .cleanup_policy import (
    AVAILABILITY_DROP_TAGS,
    BROWSER_WORKFLOW_DROP_TAGS,
    BROWSER_WORKFLOW_SHORT_TEXT_PATTERNS,
    HTML_NOISE_ATTR_TOKENS,
    CleanupPolicy,
    classify_dom_cleanup_node,
)
from .html_tags import HTML_DROP_TAGS
from .provider_keys import normalize_provider_key
from .signals import COMMON_ACCESS_BLOCK_TOKENS as SHARED_COMMON_ACCESS_BLOCK_TOKENS
from .ui_tokens import (
    COMMON_NOISE_TOKENS,
    SPRINGER_NATURE_SOURCE_DATA_LABEL,
)

DEFAULT_NOISE_PROFILE = "generic"
COMMON_MARKDOWN_PROMO_TOKENS = ("learn more",)
COMMON_FRONT_MATTER_FOOTER_PREFIXES = ("all content on this site", "copyright")
GENERIC_FRONT_MATTER_EXACT_TEXTS = (
    "authors",
    "author information",
    "affiliations",
)

DEFAULT_SITE_RULE: dict[str, Any] = {
    "candidate_selectors": [
        "article",
        "main article",
        "[role='main'] article",
        "[itemprop='articleBody']",
        "[property='articleBody']",
        "[itemprop='mainEntity']",
        ".article",
        ".article__body",
        ".article__content",
        ".article-body",
        ".main-content",
        "#main-content",
        "main",
        "[role='main']",
        "body",
    ],
    "remove_selectors": [
        *(tag for tag in HTML_DROP_TAGS if tag != "template"),
        "iframe",
        ".social-share",
        ".article-tools",
        ".article-metrics",
        ".metrics-widget",
        ".recommended-articles",
        ".related-content",
        ".breadcrumbs",
        ".toc",
        ".tab__nav",
        ".accessDenialWidget",
        ".cookie-banner",
        ".cookie-consent",
    ],
    "drop_keywords": {
        *COMMON_NOISE_TOKENS,
        "download",
        "citation-tool",
        "nav",
        "access-widget",
    },
    "drop_text": {"Check for updates", "View Metrics", "Share", "Cite"},
}

SCIENCE_SITE_RULE_OVERRIDES: dict[str, Any] = {
    "candidate_selectors": [
        "article[typeof='ScholarlyArticle'] section#bodymatter[data-extent='bodymatter'][property='articleBody']",
        "article[typeof='ScholarlyArticle'] [data-extent='bodymatter']",
        "[data-extent='bodymatter']",
        "[property='articleBody']",
        "#bodymatter",
        ".article__fulltext",
        ".article-view",
    ],
    "remove_selectors": [
        "header .social-share",
        ".jump-to-nav",
        ".article-access-info",
        ".references-tab",
        ".permissions",
        ".issue-item__citation",
        ".article-header__access",
        "#article_collateral_menu",
        "#core-collateral-fulltext-options",
        "#core-collateral-metrics",
        "#core-collateral-share",
        "#core-collateral-media",
        "#core-collateral-figures",
        "#core-collateral-tables",
    ],
    "drop_keywords": {"advert", "tab-nav", "jump-to"},
    "drop_text": {"Permissions"},
}

ATYPON_FRONT_MATTER_EXACT_TEXTS = (
    # These article-type labels are front-matter chrome for Atypon renderers.
    # html_availability.NARRATIVE_ARTICLE_TYPES is a separate quality heuristic
    # for short narrative papers and intentionally does not drive cleanup.
    "full access",
    "open access",
    "free access",
    "research article",
    "perspective",
    "review",
    "editorial",
    "commentary",
)
SCIENCE_MASTHEAD_TEXTS = ("science",)
SCIENCE_FRONT_MATTER_PUBLICATION_KEYWORDS = SCIENCE_MASTHEAD_TEXTS
SCIENCE_FRONT_MATTER_EXACT_TEXTS = (
    *ATYPON_FRONT_MATTER_EXACT_TEXTS,
    *SCIENCE_MASTHEAD_TEXTS,
)
WILEY_FRONT_MATTER_EXACT_TEXTS = ATYPON_FRONT_MATTER_EXACT_TEXTS
PNAS_SITE_RULE_OVERRIDES: dict[str, Any] = {
    "candidate_selectors": [
        ".article__fulltext",
        ".core-container",
        ".article-content",
    ],
    "remove_selectors": [
        ".article__access",
        ".article__footer",
        ".article__reference-links",
        ".core-collateral",
        ".card",
        ".signup-alert-ad",
    ],
    "drop_keywords": {"tab-nav"},
}

# SITE_UI_COPY_REGRESSION_MARKER: site-owned UI copy; rerun extraction rules
# when publisher text changes.
SPRINGER_NATURE_MARKDOWN_PROMO_TOKENS = (
    "sign up for alerts",
    "download citation",
    "reprints and permissions",
    "similar content being viewed by others",
)
SPRINGER_NATURE_FORMULA_CONTAINER_TOKENS = (
    "c-article-equation",
    "c-article-equation__content",
)
SPRINGER_NATURE_DISPLAY_FORMULA_SELECTORS = tuple(
    f".{token}" for token in SPRINGER_NATURE_FORMULA_CONTAINER_TOKENS
)
SPRINGER_NATURE_SUPPLEMENTARY_TEXT_TOKENS = (
    EXTENDED_DATA_LABEL,
    SPRINGER_NATURE_SOURCE_DATA_LABEL,
    "peer review",
)
WILEY_FORMULA_CONTAINER_TOKENS = ("fallback__mathequation",)

WILEY_SITE_RULE_OVERRIDES: dict[str, Any] = {
    "candidate_selectors": [
        ".article-section__content",
        ".issue-item__body",
        ".epub-section",
        ".doi-access",
    ],
    "remove_selectors": [
        ".citation-tools",
        ".epub-reference",
        ".article-section__tableofcontents",
        ".publicationHistory",
    ],
    "drop_text": {"Recommended articles"},
}

AMS_SITE_RULE_OVERRIDES: dict[str, Any] = {
    "candidate_selectors": [
        "#articleBody",
        "#contentRoot",
        ".component-content-item.component-container.container-fulltext-display",
        ".component-content-item.component-content-html",
        ".article__fulltext",
        ".articleFullText",
        ".NLM_article",
        ".NLM_body",
        "#bodymatter",
    ],
    "remove_selectors": [".article__toolbar", ".article__metrics", ".core-collateral"],
    # Defaults already cover download/metrics/related/toolbar; AMS adds the
    # broader citation token because its Atypon theme uses several variants.
    "drop_keywords": {"citation"},
}
COMMON_ACCESS_BLOCK_TOKENS = SHARED_COMMON_ACCESS_BLOCK_TOKENS
IEEE_ACCESS_BLOCK_TEXT_TOKENS = (
    *COMMON_ACCESS_BLOCK_TOKENS,
    "institutional sign in",
    "purchase access",
)
# Generic script/style/noscript/iframe/button/input cleanup stays in
# DEFAULT_SITE_RULE and the browser workflow. These are IEEE REST fragment or
# Xplore-specific chrome selectors layered on top of those defaults.
IEEE_EXTRACTION_CLEANUP_SELECTORS = (
    "accesstype",
    "select",
    "textarea",
    ".zoom-container",
    ".document-actions",
    ".article-toolbar",
    ".stats-document-abstract-view",
    "button[data-docId]",
    "a[data-docId][href^='javascript:']",
    "[href^='javascript:']",
)
IEEE_AVAILABILITY_DROP_KEYWORDS = (
    "access-type",
    "document-actions",
    "references-modal",
    "show-all",
    "zoom",
)
IEEE_AVAILABILITY_DROP_TEXT = ("Show All", "View References", "Download PDF")
IEEE_SITE_RULE_OVERRIDES: dict[str, Any] = {
    "candidate_selectors": ["#article", "#BodyWrapper", ".ArticlePage"],
    "remove_selectors": list(IEEE_EXTRACTION_CLEANUP_SELECTORS),
    "drop_keywords": set(IEEE_AVAILABILITY_DROP_KEYWORDS),
    "drop_text": set(IEEE_AVAILABILITY_DROP_TEXT),
}


@dataclass(frozen=True)
class ProviderCleanupRules:
    markdown_promo_tokens: tuple[str, ...] = ()
    extraction_cleanup_selectors: tuple[str, ...] = ()
    extraction_drop_keywords: tuple[str, ...] = ()
    access_block_text_tokens: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProviderFrontMatterRules:
    exact_texts: tuple[str, ...] = GENERIC_FRONT_MATTER_EXACT_TEXTS
    publication_keywords: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProviderFormulaRules:
    container_tokens: tuple[str, ...] = ()
    display_selectors: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProviderAssetRules:
    supplementary_text_tokens: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProviderHeadingRules:
    normalizations: Mapping[str, str] = field(default_factory=dict)


def _empty_availability_policy() -> AvailabilityPolicy:
    return AvailabilityPolicy(name="")


def _merged_site_rule_from_overrides(
    site_rule_overrides: Mapping[str, Any],
) -> dict[str, Any]:
    merged = copy.deepcopy(DEFAULT_SITE_RULE)
    for key, value in site_rule_overrides.items():
        default_value = merged.get(key)
        if isinstance(default_value, list):
            merged[key] = [
                *default_value,
                *[item for item in value if item not in default_value],
            ]
            continue
        if isinstance(default_value, set):
            merged[key] = set(default_value) | set(value)
            continue
        merged[key] = copy.deepcopy(value)
    return merged


def _availability_container_rules_from_site_rule_overrides(
    site_rule_overrides: Mapping[str, Any],
) -> AvailabilityContainerRules:
    site_rule = _merged_site_rule_from_overrides(site_rule_overrides)
    return AvailabilityContainerRules(
        remove_selectors=tuple(site_rule.get("remove_selectors") or ()),
        drop_keywords=tuple(site_rule.get("drop_keywords") or ()),
        drop_texts=tuple(site_rule.get("drop_text") or ()),
        drop_tags=AVAILABILITY_DROP_TAGS,
        browser_workflow_drop_tags=BROWSER_WORKFLOW_DROP_TAGS,
        browser_workflow_short_text_patterns=BROWSER_WORKFLOW_SHORT_TEXT_PATTERNS,
    )


def _availability_policy_with_defaults(
    provider_name: str,
    cleanup: ProviderCleanupRules,
    availability: AvailabilityPolicy,
) -> AvailabilityPolicy:
    empty_container_rules = AvailabilityContainerRules()
    container_rules = availability.container_rules
    if container_rules == empty_container_rules:
        container_rules = _availability_container_rules_from_site_rule_overrides(
            availability.site_rule_overrides
        )
    return replace(
        availability,
        name=availability.name or provider_name,
        container_rules=container_rules,
        site_rule_overrides=availability.site_rule_overrides,
        datalayer_signal_set=availability.datalayer_signal_set,
        text_marker_signal_set=availability.text_marker_signal_set,
        overrides=availability.overrides,
        access_block_text_tokens=(
            availability.access_block_text_tokens or cleanup.access_block_text_tokens
        ),
    )


@dataclass(frozen=True)
class ProviderHtmlRules:
    name: str
    aliases: tuple[str, ...] = ()
    noise_profile: str = DEFAULT_NOISE_PROFILE
    cleanup: ProviderCleanupRules = field(default_factory=ProviderCleanupRules)
    front_matter: ProviderFrontMatterRules = field(
        default_factory=ProviderFrontMatterRules
    )
    formula: ProviderFormulaRules = field(default_factory=ProviderFormulaRules)
    assets: ProviderAssetRules = field(default_factory=ProviderAssetRules)
    heading: ProviderHeadingRules = field(default_factory=ProviderHeadingRules)
    availability: AvailabilityPolicy = field(default_factory=_empty_availability_policy)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "availability",
            _availability_policy_with_defaults(
                self.name,
                self.cleanup,
                self.availability,
            ),
        )


GENERIC_HTML_RULES = ProviderHtmlRules(name=DEFAULT_NOISE_PROFILE)


def provider_html_rules(name: str | None) -> ProviderHtmlRules:
    normalized = normalize_provider_key(name)
    if not normalized or normalized == DEFAULT_NOISE_PROFILE:
        return GENERIC_HTML_RULES
    rules = _rules_for_key(normalized)
    if rules is None:
        warnings.warn(
            f"Unknown provider HTML rules provider {name!r}; falling back to generic.",
            RuntimeWarning,
            stacklevel=2,
        )
        return GENERIC_HTML_RULES
    return rules


def require_provider_html_rules(name: str | None) -> ProviderHtmlRules:
    normalized = normalize_provider_key(name)
    if normalized == DEFAULT_NOISE_PROFILE:
        return GENERIC_HTML_RULES
    try:
        rules = _rules_for_key(normalized)
        if rules is None:
            raise KeyError(normalized)
        return rules
    except KeyError as exc:
        raise KeyError(f"Unknown provider HTML rules provider: {name!r}") from exc


def cleanup_policy_for_profile(noise_profile: str | None) -> CleanupPolicy:
    normalized = normalize_provider_key(noise_profile)
    if not normalized or normalized == DEFAULT_NOISE_PROFILE:
        return _cleanup_policy_from_rules(GENERIC_HTML_RULES)
    rules = _rules_for_key(normalized, noise=True)
    if rules is None:
        rules = _rules_for_key(normalized) or GENERIC_HTML_RULES
    return _cleanup_policy_from_rules(rules)


def merged_site_rule(rules: ProviderHtmlRules) -> dict[str, Any]:
    return _merged_site_rule_from_overrides(rules.availability.site_rule_overrides)


def availability_rules_for_provider(provider: str | None) -> AvailabilityPolicy:
    return provider_html_rules(provider).availability


def formula_rules_for_provider(provider: str | None) -> ProviderFormulaRules:
    return provider_html_rules(provider).formula


def asset_rules_for_provider(provider: str | None) -> ProviderAssetRules:
    return provider_html_rules(provider).assets


def provider_formula_container_tokens(noise_profile: str | None) -> tuple[str, ...]:
    return formula_rules_for_provider(noise_profile).container_tokens


def provider_display_formula_selectors(noise_profile: str | None) -> tuple[str, ...]:
    return formula_rules_for_provider(noise_profile).display_selectors


def provider_supplementary_text_tokens(noise_profile: str | None) -> tuple[str, ...]:
    return asset_rules_for_provider(noise_profile).supplementary_text_tokens


class _ProviderHtmlRulesMapping(MappingABC[str, ProviderHtmlRules]):
    def __getitem__(self, key: str) -> ProviderHtmlRules:
        if key not in self:
            raise KeyError(key)
        rules = _rules_for_key(key)
        assert rules is not None
        return rules

    def __iter__(self) -> Iterator[str]:
        from ...providers._definitions import BUILTIN_PROVIDER_DEFINITIONS

        return iter(
            definition.rules_name
            for definition in BUILTIN_PROVIDER_DEFINITIONS
            if definition.rules_name
        )

    def __len__(self) -> int:
        return sum(1 for _ in self)

    def __contains__(self, key: object) -> bool:
        return any(name == key for name in self)


PROVIDER_HTML_RULES: Mapping[str, ProviderHtmlRules] = _ProviderHtmlRulesMapping()


def _rules_for_key(key: str, *, noise: bool = False) -> ProviderHtmlRules | None:
    from ...providers._definitions import NOISE_PROVIDER_INDEX, RULE_PROVIDER_INDEX
    from ...providers._registry import provider_bundle

    provider = (NOISE_PROVIDER_INDEX if noise else RULE_PROVIDER_INDEX).get(key)
    return provider_bundle(provider).html_rules if provider else None


def _registered_noise_profiles() -> frozenset[str]:
    from ...providers._definitions import NOISE_PROVIDER_INDEX

    return frozenset({DEFAULT_NOISE_PROFILE, *NOISE_PROVIDER_INDEX})


class _RegisteredNoiseProfiles(SetABC[str]):
    def __contains__(self, value: object) -> bool:
        return normalize_provider_key(str(value)) in _registered_noise_profiles()

    def __iter__(self) -> Iterator[str]:
        return iter(_registered_noise_profiles())

    def __len__(self) -> int:
        return len(_registered_noise_profiles())

    def __repr__(self) -> str:
        return repr(_registered_noise_profiles())


REGISTERED_NOISE_PROFILES: SetABC[str] = _RegisteredNoiseProfiles()


def _cleanup_policy_from_rules(rules: ProviderHtmlRules) -> CleanupPolicy:
    cleanup = rules.cleanup
    return CleanupPolicy(
        name=rules.noise_profile,
        dom_attr_tokens=(*HTML_NOISE_ATTR_TOKENS, *cleanup.extraction_drop_keywords),
        extraction_cleanup_selectors=cleanup.extraction_cleanup_selectors,
        markdown_contains_tokens=(
            *COMMON_MARKDOWN_PROMO_TOKENS,
            *cleanup.markdown_promo_tokens,
        ),
    )


def front_matter_rules_for_profile(
    noise_profile: str | None,
) -> ProviderFrontMatterRules:
    return provider_html_rules(noise_profile).front_matter


def normalize_noise_profile(noise_profile: str | None) -> str:
    return provider_html_rules(noise_profile).noise_profile


def front_matter_footer_prefixes() -> tuple[str, ...]:
    return COMMON_FRONT_MATTER_FOOTER_PREFIXES


def front_matter_exact_texts_for_profile(noise_profile: str | None) -> tuple[str, ...]:
    return front_matter_rules_for_profile(noise_profile).exact_texts


def front_matter_publication_keywords_for_profile(
    noise_profile: str | None,
) -> tuple[str, ...]:
    return front_matter_rules_for_profile(noise_profile).publication_keywords


def normalize_provider_heading(provider_name: str | None, heading: str | None) -> str:
    normalized = normalize_text(heading)
    if not normalized:
        return ""
    replacement = provider_html_rules(provider_name).heading.normalizations.get(
        normalized.lower()
    )
    return replacement or normalized


__all__ = [
    "AMS_SITE_RULE_OVERRIDES",
    "COMMON_ACCESS_BLOCK_TOKENS",
    "COMMON_FRONT_MATTER_FOOTER_PREFIXES",
    "COMMON_MARKDOWN_PROMO_TOKENS",
    "DEFAULT_NOISE_PROFILE",
    "DEFAULT_SITE_RULE",
    "GENERIC_HTML_RULES",
    "IEEE_ACCESS_BLOCK_TEXT_TOKENS",
    "IEEE_AVAILABILITY_DROP_KEYWORDS",
    "IEEE_AVAILABILITY_DROP_TEXT",
    "IEEE_EXTRACTION_CLEANUP_SELECTORS",
    "IEEE_SITE_RULE_OVERRIDES",
    "PNAS_SITE_RULE_OVERRIDES",
    "PROVIDER_HTML_RULES",
    "REGISTERED_NOISE_PROFILES",
    "SCIENCE_FRONT_MATTER_PUBLICATION_KEYWORDS",
    "SCIENCE_SITE_RULE_OVERRIDES",
    "SPRINGER_NATURE_DISPLAY_FORMULA_SELECTORS",
    "SPRINGER_NATURE_FORMULA_CONTAINER_TOKENS",
    "SPRINGER_NATURE_MARKDOWN_PROMO_TOKENS",
    "SPRINGER_NATURE_SUPPLEMENTARY_TEXT_TOKENS",
    "WILEY_FORMULA_CONTAINER_TOKENS",
    "WILEY_SITE_RULE_OVERRIDES",
    "ProviderAssetRules",
    "ProviderCleanupRules",
    "ProviderFormulaRules",
    "ProviderFrontMatterRules",
    "ProviderHeadingRules",
    "ProviderHtmlRules",
    "asset_rules_for_provider",
    "availability_rules_for_provider",
    "cleanup_policy_for_profile",
    "formula_rules_for_provider",
    "front_matter_exact_texts_for_profile",
    "front_matter_footer_prefixes",
    "front_matter_publication_keywords_for_profile",
    "front_matter_rules_for_profile",
    "merged_site_rule",
    "normalize_noise_profile",
    "normalize_provider_heading",
    "provider_display_formula_selectors",
    "provider_formula_container_tokens",
    "provider_html_rules",
    "provider_supplementary_text_tokens",
    "require_provider_html_rules",
]


@functools.lru_cache(maxsize=32)
def html_cleanup_rules(noise_profile: str | None = None) -> CleanupPolicy:
    return cleanup_policy_for_profile(normalize_noise_profile(noise_profile))


def should_drop_html_element(
    element: Any,
    *,
    noise_profile: str | None = None,
    rules: CleanupPolicy | None = None,
) -> bool:
    cleanup_rules = rules or html_cleanup_rules(noise_profile)
    return (
        classify_dom_cleanup_node(
            element,
            policy=cleanup_rules,
            stage="extraction",
        ).action
        == "drop"
    )
