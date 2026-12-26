from __future__ import annotations

from dataclasses import replace

import pytest

from paper_fetch.extraction.html.provider_rules import (
    GENERIC_HTML_RULES,
    cleanup_policy_for_profile,
    provider_html_rules,
)
from paper_fetch.providers._definitions import (
    PROVIDER_DEFINITIONS,
    validate_provider_definitions,
)


def test_provider_html_rules_generic_returns_generic_rules() -> None:
    assert provider_html_rules("generic").name == GENERIC_HTML_RULES.name


@pytest.mark.parametrize("value", [None, "generic"])
def test_cleanup_policy_for_generic_profile_stays_provider_neutral(
    value: str | None,
) -> None:
    policy = cleanup_policy_for_profile(value)

    assert policy.name == "generic"
    assert "citation-tools" not in policy.dom_attr_tokens
    assert "sign up for alerts" not in policy.markdown_contains_tokens


def test_unknown_provider_html_rules_warns_and_falls_back_to_generic() -> None:
    with pytest.warns(RuntimeWarning, match="Unknown provider HTML rules provider"):
        assert provider_html_rules("missing-provider").name == GENERIC_HTML_RULES.name


def test_provider_html_rules_resolves_aliases() -> None:
    assert provider_html_rules("aaas").name == "science"


def test_provider_html_rules_rejects_alias_conflicts() -> None:
    first = replace(PROVIDER_DEFINITIONS["wiley"], rules_aliases=("shared",))
    second = replace(PROVIDER_DEFINITIONS["science"], rules_aliases=("shared",))
    with pytest.raises(ValueError, match="alias/profile conflict.*shared"):
        validate_provider_definitions((first, second))


def test_profile_and_rule_alias_share_normalization_and_conflict_checks():
    first = replace(PROVIDER_DEFINITIONS["wiley"], rules_aliases=("Shared-Name",))
    second = replace(PROVIDER_DEFINITIONS["science"], noise_profile="shared_name")
    with pytest.raises(ValueError, match="alias/profile conflict"):
        validate_provider_definitions((first, second))
    assert provider_html_rules(" Springer-Nature ") is provider_html_rules("nature")
