from __future__ import annotations

import unittest
from unittest.mock import call, patch

from bs4 import BeautifulSoup

from paper_fetch.extraction.html.availability_policy import AvailabilityPolicy
from paper_fetch.quality import html_signals
from paper_fetch.quality.html_signals import (
    TextMarkerRule,
    TextMarkerSignalSet,
    evaluate_page_signals,
    evaluate_text_marker_blocking_signals,
)


class TextMarkerSignalSetTests(unittest.TestCase):
    def test_blocking_rule_triggers_from_substring(self) -> None:
        signal_set = TextMarkerSignalSet(
            blocking_rules=(TextMarkerRule("purchase access", "purchase_wall"),)
        )

        self.assertEqual(
            evaluate_text_marker_blocking_signals(
                "<html>Purchase access to continue.</html>",
                signal_set,
            ),
            ["purchase_wall"],
        )

    def test_rule_groups_share_one_normalized_page(self) -> None:
        signal_set = TextMarkerSignalSet(
            strong_rules=(TextMarkerRule("article body", "body"),),
            soft_rules=(TextMarkerRule("abstract only", "not_abstract", negate=True),),
            blocking_rules=(TextMarkerRule("purchase", "purchase_wall"),),
        )

        html = "<article>Full ARTICLE   body. Purchase access.</article>"
        with patch.object(
            html_signals, "normalize_text", wraps=html_signals.normalize_text
        ) as normalize:
            signals = evaluate_page_signals(
                html,
                BeautifulSoup(html, "html.parser"),
                AvailabilityPolicy(text_marker_signal_set=signal_set),
                doi="",
                access_text="",
            )
        self.assertEqual(normalize.call_args_list.count(call(html)), 1)
        self.assertEqual(
            signals,
            (["body"], ["article_tag_present", "not_abstract"], [], ["purchase_wall"]),
        )

    def test_contains_context_must_also_match(self) -> None:
        signal_set = TextMarkerSignalSet(
            blocking_rules=(
                TextMarkerRule(
                    "access",
                    "institutional_access_wall",
                    contains=("institutional", "sign in"),
                ),
            )
        )

        self.assertEqual(
            evaluate_text_marker_blocking_signals(
                "Institutional sign in is required for access.",
                signal_set,
            ),
            ["institutional_access_wall"],
        )
        self.assertEqual(
            evaluate_text_marker_blocking_signals("Open access article.", signal_set),
            [],
        )

    def test_access_gate_context_requires_registered_gate_phrase(self) -> None:
        signal_set = TextMarkerSignalSet(
            blocking_rules=(
                TextMarkerRule(
                    "check access",
                    "registered_gate",
                    access_gate_context=True,
                ),
                TextMarkerRule(
                    "made up gate",
                    "unregistered_gate",
                    access_gate_context=True,
                ),
            )
        )

        self.assertEqual(
            evaluate_text_marker_blocking_signals(
                "Check access before continuing. Made up gate.",
                signal_set,
            ),
            ["registered_gate"],
        )


if __name__ == "__main__":
    unittest.main()
