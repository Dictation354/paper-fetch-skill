from __future__ import annotations

import threading
import unittest
from unittest import mock

from paper_fetch.resolve.query import ResolvedQuery
from paper_fetch.runtime import RuntimeContext
from paper_fetch.tracing import trace_event
from paper_fetch.workflow import resolution, routing
from paper_fetch.workflow.batch_routing import (
    GENERIC_BATCH_LANE,
    CliBatchItem,
    deduplicate_batch_items,
    expected_doi_from_query,
    fanout_batch_items,
    resolve_batch_item_routing,
)
from paper_fetch.workflow.batch_session import BatchExecutionSession
from paper_fetch.workflow.session_cache import LANDING_PDF_PROBE_KEY
from tests.support._paper_fetch_support import RecordingTransport
from tests.support.trace import trace_facts


class WorkflowRoutingTests(unittest.TestCase):
    def test_route_signal_events_preserve_signal_order_and_deduplicate(self) -> None:
        markers = routing.route_signal_events(
            landing_urls=[
                "https://linkinghub.elsevier.com/retrieve/pii/S0021863496900852",
                "https://www.sciencedirect.com/science/article/pii/S0021863496900852",
            ],
            publishers=["Elsevier BV", "Springer Nature"],
            doi="10.1111/example",
        )

        self.assertEqual(
            trace_facts(markers),
            trace_facts(
                [
                    trace_event("route", "signal_domain_elsevier", "info"),
                    trace_event("route", "signal_publisher_elsevier", "info"),
                    trace_event("route", "signal_publisher_springer", "info"),
                    trace_event("route", "signal_doi_wiley", "info"),
                ]
            ),
        )

    def test_batch_identity_resolution_deduplication_and_fanout_are_shared(
        self,
    ) -> None:
        item = CliBatchItem(1, "A paper title", GENERIC_BATCH_LANE)
        context = RuntimeContext(env={})

        resolved = ResolvedQuery(
            item.query, "title", provider_hint="provider-a", doi="10.1000/Example"
        )
        with mock.patch.object(
            resolution, "resolve_paper", return_value=resolved
        ) as resolve:
            routed = resolve_batch_item_routing(item, context=context)
            self.assertEqual(
                resolution.resolve_query_with_session_cache(
                    item.query, context=context
                ),
                resolved,
            )
            resolve.assert_called_once_with(item.query, context=context)
        duplicate = CliBatchItem(
            2,
            "https://doi.org/10.1000/example",
            "provider-a",
            canonical_doi=expected_doi_from_query("https://doi.org/10.1000/example"),
        )
        without_doi = CliBatchItem(3, "Another title", GENERIC_BATCH_LANE)

        representatives, duplicates = deduplicate_batch_items(
            [routed, duplicate, without_doi]
        )

        self.assertEqual(routed.lane_key, "provider-a")
        self.assertEqual(routed.canonical_doi, "10.1000/example")
        self.assertEqual([value.index for value in representatives], [1, 3])
        self.assertEqual(
            [value.index for value in fanout_batch_items(routed, duplicates)],
            [1, 2],
        )

    def test_batch_keeps_only_owner_contexts_and_shares_each_outcome(self):
        doi = "10.1111/test"
        other = "10.1111/other"
        items = [
            CliBatchItem(1, "First title", GENERIC_BATCH_LANE),
            CliBatchItem(2, "Same paper", GENERIC_BATCH_LANE),
            CliBatchItem(3, doi, "wiley", canonical_doi=doi),
            CliBatchItem(4, other, "wiley", canonical_doi=other),
            CliBatchItem(5, other.upper(), "wiley", canonical_doi=other),
        ]
        resolutions = []
        fetched = []
        completed = []

        def resolve(query, *, context):
            resolutions.append(context)
            return ResolvedQuery(query, "title", provider_hint="wiley", doi=doi)

        def fetch(item, context):
            fetched.append(item.index)
            if item.index == 1:
                self.assertIs(context, resolutions[0])
                self.assertTrue(resolutions[1]._closed)
                cached = resolution.resolve_query_with_session_cache(
                    item.query, context=context
                )
                self.assertEqual(cached.doi, doi)
            return object()

        with (
            RuntimeContext(env={}) as root,
            mock.patch.object(
                root, "new_request_context", wraps=root.new_request_context
            ) as create,
            mock.patch.object(resolution, "resolve_paper", side_effect=resolve),
        ):
            session = BatchExecutionSession(root)
            try:
                session.execute(
                    items,
                    fetch=fetch,
                    classify=lambda _: None,
                    complete=completed.append,
                    max_workers=1,
                    cancel_event=threading.Event(),
                    pause_event=threading.Event(),
                    controlled=False,
                )
            finally:
                session.close()
            self.assertEqual(create.call_count, 3)
        self.assertEqual(len(resolutions), 2)
        self.assertEqual(fetched, [1, 4])
        self.assertEqual([r.item.index for r in completed], [1, 2, 3, 4, 5])
        self.assertTrue(all(r.error is None for r in completed))
        self.assertIs(completed[0].value, completed[1].value)
        self.assertIs(completed[0].value, completed[2].value)
        self.assertIs(completed[3].value, completed[4].value)
        self.assertIsNot(completed[0].value, completed[3].value)

    def test_batch_routing_skips_known_lane_and_leaves_resolution_errors_to_fetch(self):
        known = CliBatchItem(1, "10.1111/test", "wiley", canonical_doi="10.1111/test")
        title = CliBatchItem(2, "A paper title", GENERIC_BATCH_LANE)
        with (
            RuntimeContext(env={}) as context,
            mock.patch.object(
                resolution, "resolve_paper", side_effect=ValueError("unresolved")
            ) as resolve,
        ):
            self.assertIs(resolve_batch_item_routing(known, context=context), known)
            resolve.assert_not_called()
            self.assertIs(resolve_batch_item_routing(title, context=context), title)
            with self.assertRaisesRegex(ValueError, "unresolved"):
                resolution.resolve_query_with_session_cache(
                    title.query, context=context
                )
            self.assertEqual(resolve.call_count, 2)

    def test_cached_landing_pdf_probe_uses_typed_session_cache_key(self) -> None:
        context = RuntimeContext(env={})
        probe = routing.LandingPageCitationPdfProbeResult(
            has_citation_pdf_url=True,
            title="Cached Landing",
            citation_pdf_urls=["https://example.test/article.pdf"],
        )
        context.set_session_cache(
            LANDING_PDF_PROBE_KEY.materialize("https://example.test/article"), probe
        )

        self.assertEqual(
            routing.get_cached_landing_page_citation_pdf_probe(
                "https://example.test/article", context=context
            ),
            probe,
        )

    def test_landing_pdf_probe_uses_browser_user_agent_for_publisher_page(self) -> None:
        transport = RecordingTransport(
            {
                ("GET", "https://example.test/article"): {
                    "status_code": 200,
                    "headers": {"content-type": "text/html"},
                    "body": (
                        b"<html><head><title>Article</title>"
                        b'<meta name="citation_pdf_url" content="/article.pdf">'
                        b"</head></html>"
                    ),
                    "url": "https://example.test/article",
                }
            }
        )

        probe = routing._landing_page_citation_pdf_probe(
            "https://example.test/article",
            transport=transport,
            env={"PAPER_FETCH_SKILL_USER_AGENT": "paper-fetch-skill/999"},
        )

        self.assertTrue(probe.has_citation_pdf_url)
        self.assertEqual(probe.citation_pdf_urls, ["https://example.test/article.pdf"])
        self.assertIn("Chrome/", transport.calls[0]["headers"]["User-Agent"])
        self.assertNotIn("paper-fetch", transport.calls[0]["headers"]["User-Agent"])
        self.assertEqual(
            transport.calls[0]["headers"]["Accept-Language"], "en-US,en;q=0.9"
        )


if __name__ == "__main__":
    unittest.main()
