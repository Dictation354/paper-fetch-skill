from unittest.mock import call, patch

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.html.availability_policy import AvailabilityPolicy
from paper_fetch.quality import html_signals
from paper_fetch.quality.html_signals import (
    TextMarkerRule,
    TextMarkerSignalSet,
    evaluate_page_signals,
)


def test_rule_groups_share_one_normalized_page():
    signals = TextMarkerSignalSet(
        strong_rules=(TextMarkerRule("article body", "body"),),
        soft_rules=(TextMarkerRule("full article", "full_article"),),
        blocking_rules=(TextMarkerRule("purchase access", "purchase_wall"),),
    )
    html = "<article>Full ARTICLE   body. Purchase access to continue.</article>"
    with patch.object(
        html_signals, "normalize_text", wraps=html_signals.normalize_text
    ) as normalize:
        result = evaluate_page_signals(
            html,
            BeautifulSoup(html, "html.parser"),
            AvailabilityPolicy(text_marker_signal_set=signals),
            doi="",
            access_text="",
        )
    assert normalize.call_args_list.count(call(html)) == 1
    assert result == (
        ["body"],
        ["article_tag_present", "full_article"],
        [],
        ["purchase_wall"],
    )


ACCESS = (
    TextMarkerRule("access", "institutional_access_wall", absent=("open access",)),
)
GATES = (
    TextMarkerRule("check access", "registered_gate", access_gate_context=True),
    TextMarkerRule("made up gate", "unregistered_gate", access_gate_context=True),
)
GATE_TEXT = "Check access before continuing. Made up gate."


@pytest.mark.parametrize(
    "rules,html,access_text,expected",
    [
        (
            ACCESS,
            "Institutional sign in is required for access.",
            "",
            ["institutional_access_wall"],
        ),
        (ACCESS, "Open access article.", "", []),
        (GATES, GATE_TEXT, "", []),
        (GATES, GATE_TEXT, GATE_TEXT.lower(), ["registered_gate"]),
    ],
)
def test_blocking_rules_use_absent_phrases_and_access_evidence(
    rules, html, access_text, expected
):
    signals = TextMarkerSignalSet(blocking_rules=rules)
    *_, blocking = evaluate_page_signals(
        html,
        BeautifulSoup(html, "html.parser"),
        AvailabilityPolicy(text_marker_signal_set=signals),
        doi="",
        access_text=access_text,
    )
    assert blocking == expected
