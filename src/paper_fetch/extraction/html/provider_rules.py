"""Provider-owned HTML extraction, cleanup, and availability rule registry."""

from __future__ import annotations

import functools
import warnings
from dataclasses import dataclass, field

from ...providers._definitions import RULE_PROVIDER_INDEX, normalize_rule_key
from .availability_policy import AvailabilityPolicy
from .cleanup_policy import (
    CleanupPolicy,
)
from .signals import COMMON_ACCESS_BLOCK_TOKENS as SHARED_COMMON_ACCESS_BLOCK_TOKENS

DEFAULT_NOISE_PROFILE = "generic"
COMMON_MARKDOWN_PROMO_TOKENS = ("learn more",)
COMMON_FRONT_MATTER_FOOTER_PREFIXES = ("all content on this site", "copyright")
GENERIC_FRONT_MATTER_EXACT_TEXTS = (
    "authors",
    "author information",
    "affiliations",
)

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

COMMON_ACCESS_BLOCK_TOKENS = SHARED_COMMON_ACCESS_BLOCK_TOKENS


@dataclass(frozen=True)
class ProviderCleanupRules:
    markdown_promo_tokens: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProviderFrontMatterRules:
    exact_texts: tuple[str, ...] = GENERIC_FRONT_MATTER_EXACT_TEXTS
    publication_keywords: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProviderFormulaRules:
    container_tokens: tuple[str, ...] = ()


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
    availability: AvailabilityPolicy = field(default_factory=AvailabilityPolicy)
    inline_styles: dict[str, str] = field(default_factory=dict)
    figure_captions: str = "figcaption"
    license_scope: str = ""
    prefer_stated_license: bool = False


GENERIC_HTML_RULES = ProviderHtmlRules(name=DEFAULT_NOISE_PROFILE)


def provider_html_rules(name: str | None) -> ProviderHtmlRules:
    normalized = normalize_rule_key(name)
    if not normalized or normalized == DEFAULT_NOISE_PROFILE:
        return GENERIC_HTML_RULES
    provider = RULE_PROVIDER_INDEX.get(normalized)
    if provider is None:
        warnings.warn(
            f"Unknown provider HTML rules provider {name!r}; falling back to generic.",
            RuntimeWarning,
            stacklevel=2,
        )
        return GENERIC_HTML_RULES
    from ...providers._registry import provider_bundle

    rules = provider_bundle(provider).html_rules
    assert rules is not None
    return rules


def availability_rules_for_provider(provider: str | None) -> AvailabilityPolicy:
    return provider_html_rules(provider).availability


@functools.lru_cache(maxsize=32)
def cleanup_policy_for_profile(noise_profile: str | None = None) -> CleanupPolicy:
    rules = provider_html_rules(noise_profile)
    cleanup = rules.cleanup
    return CleanupPolicy(
        name=rules.noise_profile,
        markdown_contains_tokens=(
            *COMMON_MARKDOWN_PROMO_TOKENS,
            *cleanup.markdown_promo_tokens,
        ),
    )


def normalize_noise_profile(noise_profile: str | None) -> str:
    return provider_html_rules(noise_profile).noise_profile


__all__ = [
    "COMMON_ACCESS_BLOCK_TOKENS",
    "COMMON_FRONT_MATTER_FOOTER_PREFIXES",
    "COMMON_MARKDOWN_PROMO_TOKENS",
    "DEFAULT_NOISE_PROFILE",
    "GENERIC_HTML_RULES",
    "ProviderCleanupRules",
    "ProviderFormulaRules",
    "ProviderFrontMatterRules",
    "ProviderHtmlRules",
    "availability_rules_for_provider",
    "cleanup_policy_for_profile",
    "normalize_noise_profile",
    "provider_html_rules",
]
