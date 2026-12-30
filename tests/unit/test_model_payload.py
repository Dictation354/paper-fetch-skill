from __future__ import annotations

import json
import unittest

from paper_fetch.models.codec import article_from_payload, envelope_from_payload
from paper_fetch.models.schema import Asset
from paper_fetch.tracing import trace_event
from tests.golden_criteria import golden_criteria_scenario_asset
from tests.support.fetch_fixtures import sample_envelope


class ModelPayloadTests(unittest.TestCase):
    def test_writer_has_one_top_level_trace_owner_and_preserves_retries(
        self,
    ) -> None:
        envelope = sample_envelope(
            modes={"article", "markdown"},
            doi="10.1000/trace",
        )
        envelope.trace = [
            trace_event(
                "fulltext",
                "springer_html",
                "fail",
                code="publisher_paywall",
                attempt=1,
                attempt_id="html-1",
            ),
            trace_event(
                "fulltext",
                "springer_html",
                "fail",
                code="publisher_paywall",
                attempt=2,
                attempt_id="html-2",
            ),
        ]

        payload = envelope.to_dict()
        round_trip = envelope_from_payload(payload)

        self.assertNotIn("schema_version", payload)
        self.assertEqual(len(payload["trace"]), 2)
        self.assertNotIn("trace", payload["quality"])
        self.assertNotIn("quality", payload["article"])
        self.assertEqual(
            [event.attempt_id for event in round_trip.trace],
            ["html-1", "html-2"],
        )

    def test_article_payload_preserves_asset_download_diagnostics(self) -> None:
        payload = json.loads(
            golden_criteria_scenario_asset(
                "asset_download_diagnostics", "article_payload.json"
            ).read_text(encoding="utf-8")
        )
        for index, section in enumerate(payload["sections"]):
            section.update(source_scope_id=f"s{index}", parent_id=None, region="body")
        payload["assets"][0]["provenance"] = [
            "conversion_degraded",
            "conversion_degraded",
        ]
        payload["assets"][0]["preview_accepted"] = False
        payload["assets"][0]["browser_backend"] = "scrapling"
        payload["assets"][0]["final_fetcher"] = "scrapling"
        payload["assets"][0]["recovery_attempts"] = [
            {"stage": "direct", "status": 403},
            {
                "stage": "browser",
                "browser_backend": "scrapling",
                "reason": "recovered",
            },
        ]
        article = article_from_payload(payload)

        self.assertIsNotNone(article)
        assert article is not None
        asset = article.assets[0]
        self.assertEqual(asset.render_state, "appendix")
        self.assertEqual(asset.anchor_key, "F1")
        self.assertEqual(asset.download_tier, "preview")
        self.assertEqual(asset.download_url, "https://example.test/figure-preview.png")
        self.assertEqual(asset.width, 640)
        self.assertEqual(asset.height, 480)
        self.assertEqual(asset.browser_backend, "scrapling")
        self.assertEqual(asset.final_fetcher, "scrapling")
        self.assertEqual(asset.recovery_attempts[0]["status"], 403)
        self.assertEqual(asset.provenance, ["conversion_degraded"])

    def test_fetch_envelope_payload_preserves_quality_asset_failures(self) -> None:
        envelope = sample_envelope(modes={"article"}, doi="10.1000/example")
        assert envelope.article is not None
        envelope.article.quality.asset_failures = [
            {
                "kind": "figure",
                "heading": "Figure 1",
                "source_url": "https://example.test/figure-1.png",
                "status": 403,
                "content_type": "text/html; charset=UTF-8",
                "title_snippet": "Just a moment...",
                "body_snippet": "Just a moment... Please enable JavaScript and Cookies.",
                "reason": "aws_waf_challenge",
                "challenge_provider": "aws_waf",
                "recovery_attempts": [
                    {
                        "status": "failed",
                        "url": "https://example.test/figure-page",
                        "reason": "aws_waf_challenge",
                    }
                ],
            }
        ]
        envelope.quality = envelope.article.quality
        envelope.article.assets = [
            Asset(
                kind="figure",
                heading="Figure 1",
                download_tier="full_size",
                browser_backend="scrapling",
                final_fetcher="scrapling",
                recovery_attempts=[
                    {"stage": "direct", "status": 403},
                    {"stage": "browser", "reason": "recovered"},
                ],
            )
        ]

        payload = envelope.to_dict()
        round_trip = envelope_from_payload(payload)

        self.assertEqual(payload["quality"]["asset_failures"][0]["status"], 403)
        self.assertEqual(
            payload["quality"]["asset_failures"][0]["reason"], "aws_waf_challenge"
        )
        self.assertIsNotNone(round_trip)
        assert round_trip is not None
        assert round_trip.article is not None
        self.assertEqual(
            round_trip.quality.asset_failures[0]["title_snippet"], "Just a moment..."
        )
        self.assertEqual(
            round_trip.quality.asset_failures[0]["recovery_attempts"][0]["status"],
            "failed",
        )
        self.assertEqual(
            round_trip.quality.asset_failures[0]["challenge_provider"], "aws_waf"
        )
        self.assertEqual(
            payload["article"]["assets"][0]["browser_backend"], "scrapling"
        )
        self.assertEqual(round_trip.article.assets[0].final_fetcher, "scrapling")
        self.assertEqual(
            round_trip.article.assets[0].recovery_attempts[0]["status"], 403
        )
