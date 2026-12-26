"""Provider availability rule ownership for HTML full-text checks."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import InitVar, dataclass, field
from typing import TYPE_CHECKING, Any

from .html_tags import HTML_DROP_TAGS
from .ui_tokens import COMMON_NOISE_TOKENS

if TYPE_CHECKING:
    from ...quality.html_signals import (
        AvailabilityOverrides,
        DatalayerSignalSet,
        TextMarkerSignalSet,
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

AVAILABILITY_DROP_TAGS = ("script", "style", "noscript", "iframe", "svg")
BROWSER_WORKFLOW_DROP_TAGS = (
    "script",
    "style",
    "noscript",
    "svg",
    "iframe",
    "button",
    "input",
    "form",
)
BROWSER_WORKFLOW_SHORT_TEXT_PATTERNS = (
    "share this",
    "view metrics",
    "article metrics",
)


@dataclass(frozen=True)
class AvailabilityContainerRules:
    candidate_selectors: tuple[str, ...] = ()
    remove_selectors: tuple[str, ...] = ()
    drop_keywords: tuple[str, ...] = ()
    drop_texts: tuple[str, ...] = ()
    drop_tags: tuple[str, ...] = AVAILABILITY_DROP_TAGS
    browser_workflow_drop_tags: tuple[str, ...] = BROWSER_WORKFLOW_DROP_TAGS
    browser_workflow_short_text_patterns: tuple[str, ...] = (
        BROWSER_WORKFLOW_SHORT_TEXT_PATTERNS
    )

    @classmethod
    def from_overrides(cls, overrides: Mapping[str, Any]) -> AvailabilityContainerRules:
        def merged(key: str) -> tuple[str, ...]:
            return tuple(
                dict.fromkeys((*DEFAULT_SITE_RULE[key], *overrides.get(key, ())))
            )

        return cls(
            candidate_selectors=merged("candidate_selectors"),
            remove_selectors=merged("remove_selectors"),
            drop_keywords=merged("drop_keywords"),
            drop_texts=merged("drop_text"),
        )

    def drop_tags_for(self, *, browser_workflow: bool = False) -> tuple[str, ...]:
        return self.browser_workflow_drop_tags if browser_workflow else self.drop_tags

    def short_text_patterns_for(
        self, *, browser_workflow: bool = False
    ) -> tuple[str, ...]:
        return self.browser_workflow_short_text_patterns if browser_workflow else ()


@dataclass(frozen=True)
class LandingIdentity:
    metadata: Mapping[str, Any]
    article_number_matches: bool


@dataclass(frozen=True)
class AvailabilityPolicy:
    """Provider-owned availability rules kept separate from cleanup policy."""

    site_rule_overrides: InitVar[Mapping[str, Any] | None] = None
    container_rules: AvailabilityContainerRules = field(init=False)
    datalayer_signal_set: DatalayerSignalSet | None = None
    text_marker_signal_set: TextMarkerSignalSet | None = None
    overrides: AvailabilityOverrides | None = None
    paywall_remove_selectors: str = ""
    paywall_abstract_selector: str = ""
    paywall_gate_selectors: str = ""
    paywall_gate_pattern: str = ""
    paywall_gate_text: str = ""
    paywall_body_selector: str = ""
    paywall_paragraph_selector: str = "p"
    paywall_entitlement_signals: tuple[str, ...] = ()
    landing_identity: Callable[[str, str, str], LandingIdentity] | None = None
    trust_confirmed_sections: bool = False
    empty_body_root: Callable[[Any], bool] | None = None
    paywall_hosts: tuple[str, ...] = ()

    def __post_init__(self, site_rule_overrides: Mapping[str, Any] | None) -> None:
        object.__setattr__(
            self,
            "container_rules",
            AvailabilityContainerRules.from_overrides(site_rule_overrides or {}),
        )
