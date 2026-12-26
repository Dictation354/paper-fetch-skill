from paper_fetch.extraction.html.availability_policy import AvailabilityPolicy
from paper_fetch.extraction.html.provider_rules import (
    ProviderHtmlRules,
    availability_rules_for_provider,
)


def test_alias_reuses_the_same_ordered_selector_tuple():
    selectors = availability_rules_for_provider(
        "science"
    ).container_rules.candidate_selectors
    assert (
        availability_rules_for_provider(" AAAS ").container_rules.candidate_selectors
        is selectors
    )
    assert selectors.index("article") < selectors.index("#bodymatter")
    assert selectors.count("[property='articleBody']") == 1


def test_container_rules_snapshot_overrides_once():
    selectors = ["article", ".custom-article"]
    keywords = {"custom-chrome"}
    rules = ProviderHtmlRules(
        name="custom",
        availability=AvailabilityPolicy(
            site_rule_overrides={
                "candidate_selectors": selectors,
                "drop_keywords": keywords,
            },
        ),
    ).availability.container_rules
    selectors.clear()
    keywords.clear()
    assert rules.candidate_selectors[-1] == ".custom-article"
    assert rules.candidate_selectors.count("article") == 1
    assert "custom-chrome" in rules.drop_keywords
