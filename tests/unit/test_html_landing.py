from __future__ import annotations

import unittest
from collections.abc import Mapping
from typing import Any

from paper_fetch.extraction.html.landing import fetch_landing_html
from tests.support.transport import RecordedStreamTransport


class FakeLandingTransport(RecordedStreamTransport):
    def __init__(self, responses: Mapping[str, Mapping[str, Any]]) -> None:
        self.responses = dict(responses)
        self.urls: list[str] = []

    def request(self, method: str, url: str, **_kwargs: Any) -> Mapping[str, Any]:
        self.urls.append(url)
        self.assert_method = method
        return self.responses[url]


class LandingHtmlFetchTests(unittest.TestCase):
    def test_relative_redirects_resolve_against_requested_url(self) -> None:
        transport = FakeLandingTransport(
            {
                "https://doi.org/10.1234/example": {
                    "status_code": 302,
                    "url": "https://resolver.example/ignored/base",
                    "headers": {"location": "../article"},
                    "body": b"",
                },
                "https://doi.org/article": {
                    "status_code": 200,
                    "url": "https://publisher.example/article",
                    "headers": {"content-type": "text/html"},
                    "body": b"<html><title>Article</title></html>",
                },
            }
        )

        result = fetch_landing_html(
            "https://doi.org/10.1234/example",
            transport=transport,  # type: ignore[arg-type]
            max_redirects=1,
        )

        self.assertEqual(
            transport.urls,
            [
                "https://doi.org/10.1234/example",
                "https://doi.org/article",
            ],
        )
        self.assertEqual(result.final_url, "https://publisher.example/article")
        self.assertEqual(result.html_text, "<html><title>Article</title></html>")
        self.assertEqual(result.metadata["landing_page_url"], result.final_url)


if __name__ == "__main__":
    unittest.main()
