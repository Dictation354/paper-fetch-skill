from __future__ import annotations

import concurrent.futures
import gzip
import io
import json
import logging
import socket
import ssl
import threading
import unittest
import urllib.error
import urllib.parse
from http.client import BadStatusLine, IncompleteRead, RemoteDisconnected
from unittest import mock

import pytest
import urllib3

from paper_fetch import http as http_module
from paper_fetch.http import (
    HttpRequestPolicy,
    HttpTransport,
    RequestFailure,
    provider_request_policy,
)
from paper_fetch.http import cache as http_cache
from paper_fetch.http import transport as http_transport
from paper_fetch.http.body import (
    DEFAULT_MAX_RESPONSE_BYTES,
    FULLTEXT_MAX_RESPONSE_BYTES,
    STREAM_CHUNK_BYTES,
    read_bounded_response_body,
)
from paper_fetch.http.transport import request_cancel_check
from paper_fetch.providers import base as provider_base
from paper_fetch.xml_security import (
    EXTERNAL_XML_LIMITS,
    MATHML_FRAGMENT_LIMITS,
    XmlParseFailure,
    XmlParseLimits,
    parse_xml,
)
from tests.support._logging_support import RecordCaptureHandler
from tests.support.http_cache import FakeHTTPResponse
from tests.support.transport import fake_pool_result, mock_pool_request


def lower_header_map(headers: dict[str, str]) -> dict[str, str]:
    return {key.lower(): value for key, value in headers.items()}


class HttpTransportCacheTests(unittest.TestCase):
    def test_explicit_overrides_and_independent_retry_budgets(self):
        transport = http_transport.HttpTransport()
        policy = http_transport.HttpRequestPolicy(
            timeout_seconds=1.25,
            retry_on_rate_limit=True,
            rate_limit_retries=2,
            retry_on_transient=True,
            transient_retries=3,
        )
        for overrides, expected in [
            ({}, (1.25, 2, 3)),
            (dict(timeout=0.125, retry_on_rate_limit=False), (0.125, 0, 3)),
            (dict(rate_limit_retries=0, retry_on_transient=False), (1.25, 0, 0)),
            (dict(transient_retries=0), (1.25, 2, 0)),
        ]:
            config = transport._normalize_request_config(
                method="get",
                url="https://example.test",
                headers=None,
                request_policy=policy,
                **overrides,
            )
            state = config.retry_state
            self.assertEqual(
                (config.timeout, state.rate_limit_remaining, state.transient_remaining),
                expected,
            )

    def test_midstream_incomplete_read_retries_and_reports_exhaustion(self):
        transport = http_module.HttpTransport()
        self.addCleanup(transport.close)
        url = "https://example.test/incomplete"

        def incomplete():
            result = fake_pool_result(b"", url)
            result.response.read = mock.Mock(side_effect=IncompleteRead(b"partial", 20))
            return result

        broken = incomplete()
        with mock_pool_request(
            transport,
            side_effect=[broken, fake_pool_result(b"complete", url)],
        ) as dispatch:
            response = transport.request(
                "GET",
                url,
                retry_on_transient=True,
                request_policy=http_module.HttpRequestPolicy(
                    transient_backoff_base_seconds=0
                ),
            )
        self.assertEqual(response["body"], b"complete")
        self.assertTrue(broken.response.closed and broken.response.released)
        self.assertEqual(dispatch.call_count, 2)

        with (
            mock_pool_request(
                transport,
                side_effect=lambda *a, **kw: incomplete(),
            ) as dispatch,
            self.assertRaises(http_module.RequestFailure) as caught,
        ):
            transport.request(
                "GET",
                url + "-exhausted",
                retry_on_transient=True,
                transient_retries=1,
                request_policy=http_module.HttpRequestPolicy(
                    transient_backoff_base_seconds=0
                ),
            )
        self.assertEqual(dispatch.call_count, 2)
        self.assertEqual(caught.exception.error_category, "connection_closed")
        self.assertIs(caught.exception.retryable, True)

    def test_incomplete_read_classification(self):
        for error in (
            IncompleteRead(b"data"),
            urllib3.exceptions.IncompleteRead(4, 20),
            RemoteDisconnected("Remote end closed the connection"),
            urllib3.exceptions.ProtocolError("Response ended prematurely"),
            urllib3.exceptions.ProtocolError("Read aborted", EOFError()),
            urllib3.exceptions.ProtocolError(
                "Connection broken", IncompleteRead(b"data")
            ),
        ):
            with self.subTest(error=error):
                self.assertEqual(
                    http_module.classify_network_error(error), "connection_closed"
                )
                self.assertTrue(http_module.is_retryable_network_error(error))

    def test_protocol_error_only_retries_confirmed_transient_failures(self):
        transport = http_module.HttpTransport()
        self.addCleanup(transport.close)
        for error, category, retryable in (
            (
                urllib3.exceptions.ProtocolError(
                    "Connection broken: ConnectionResetError(104)"
                ),
                "connection_reset",
                True,
            ),
            (urllib3.exceptions.ProtocolError("aborted"), "unknown", False),
            (BadStatusLine("NOT_HTTP"), "unknown", False),
            (
                urllib3.exceptions.ProtocolError(
                    "Connection aborted.", BadStatusLine("NOT_HTTP")
                ),
                "unknown",
                False,
            ),
            (
                urllib3.exceptions.ProtocolError(
                    urllib3.exceptions.LocationParseError("garbage")
                ),
                "unknown",
                False,
            ),
        ):
            with self.subTest(error=error):
                self.assertEqual(http_module.classify_network_error(error), category)
                self.assertEqual(
                    http_module.is_retryable_network_error(error), retryable
                )
                with (
                    mock_pool_request(transport, side_effect=error) as send,
                    self.assertRaises(http_module.RequestFailure) as caught,
                ):
                    transport.request(
                        "GET",
                        "https://example.test/malformed",
                        retry_on_transient=True,
                        transient_retries=1,
                        request_policy=http_module.HttpRequestPolicy(
                            transient_backoff_base_seconds=0
                        ),
                    )
                self.assertEqual(send.call_count, 2 if retryable else 1)
                self.assertEqual(caught.exception.error_category, category)
                self.assertIs(caught.exception.retryable, retryable)

    def test_truncated_error_body_keeps_status_retry_after_and_method_policy(self):
        transport = http_module.HttpTransport()
        self.addCleanup(transport.close)
        url = "https://example.test/truncated"
        for method, status, expected_attempts, retryable in (
            ("GET", 401, 1, False),
            ("GET", 403, 1, False),
            ("GET", 404, 1, False),
            ("GET", 429, 2, True),
            ("GET", 503, 2, True),
            ("POST", 503, 1, False),
            ("POST", 200, 1, False),
        ):
            with self.subTest(method=method, status=status):

                def incomplete(*args, status=status, **kwargs):
                    result = fake_pool_result(
                        b"", url, status=status, headers={"Retry-After": "0"}
                    )
                    result.response.read = mock.Mock(
                        side_effect=urllib3.exceptions.ProtocolError(
                            "Connection broken", IncompleteRead(b"partial")
                        )
                    )
                    return result

                with (
                    mock_pool_request(transport, side_effect=incomplete) as send,
                    self.assertRaises(http_module.RequestFailure) as caught,
                ):
                    transport.request(
                        method,
                        url,
                        retry_on_rate_limit=True,
                        rate_limit_retries=1,
                        retry_on_transient=True,
                        transient_retries=1,
                        request_policy=http_module.HttpRequestPolicy(
                            transient_backoff_base_seconds=0
                        ),
                    )
                self.assertEqual(send.call_count, expected_attempts)
                self.assertEqual(
                    caught.exception.status_code, status if status >= 400 else None
                )
                self.assertEqual(
                    caught.exception.retry_after_seconds, 0 if status >= 400 else None
                )
                self.assertIs(caught.exception.retryable, retryable)

    def test_discarded_response_is_closed_and_returned_to_the_pool(self) -> None:
        transport = http_module.HttpTransport()
        response = FakeHTTPResponse(b"redirect", "https://example.test/redirect")

        transport._close_response(response)

        self.assertTrue(response.closed)
        self.assertTrue(response.released)

    def test_vendor_json_and_xml_content_types_are_cacheable_textual_payloads(
        self,
    ) -> None:
        self.assertTrue(
            http_module.is_textual_content_type(
                "application/vnd.crossref-api-message+json"
            )
        )
        self.assertTrue(
            http_module.is_textual_content_type("application/vnd.crossref.unixsd+xml")
        )

    def test_get_requests_hit_in_memory_cache_for_same_url_and_headers(self) -> None:
        transport = http_module.HttpTransport(cache_ttl=30, cache_capacity=128)
        call_count = 0

        def fake_urlopen(request, timeout=20):
            nonlocal call_count
            call_count += 1
            return fake_pool_result(b"ok", request.full_url)

        with mock_pool_request(transport, side_effect=fake_urlopen):
            first = transport.request(
                "GET", "https://example.test/article", headers={"Accept": "text/plain"}
            )
            second = transport.request(
                "GET", "https://example.test/article", headers={"Accept": "text/plain"}
            )

        self.assertEqual(call_count, 1)
        self.assertEqual(first["body"], b"ok")
        self.assertEqual(second["body"], b"ok")

    def test_cached_get_expires_after_ttl(self) -> None:
        now = 100.0
        call_count = 0

        def fake_monotonic() -> float:
            return now

        def fake_urlopen(request, timeout=20):
            nonlocal call_count
            call_count += 1
            return fake_pool_result(f"ok-{call_count}".encode(), request.full_url)

        with mock.patch.object(
            http_cache.time, "monotonic", side_effect=fake_monotonic
        ):
            transport = http_module.HttpTransport(cache_ttl=1, cache_capacity=128)
            with mock_pool_request(transport, side_effect=fake_urlopen):
                first = transport.request(
                    "GET",
                    "https://example.test/article",
                    headers={"Accept": "text/plain"},
                )
                now = 100.5
                second = transport.request(
                    "GET",
                    "https://example.test/article",
                    headers={"Accept": "text/plain"},
                )
                now = 101.1
                third = transport.request(
                    "GET",
                    "https://example.test/article",
                    headers={"Accept": "text/plain"},
                )

        self.assertEqual(first["body"], b"ok-1")
        self.assertEqual(second["body"], b"ok-1")
        self.assertEqual(third["body"], b"ok-2")
        self.assertEqual(call_count, 2)

    def test_cache_capacity_evicts_least_recently_used_entry(self) -> None:
        transport = http_module.HttpTransport(
            cache_ttl=30, cache_capacity=2, max_total_cache_bytes=0
        )
        call_count = 0

        def fake_urlopen(request, timeout=20):
            nonlocal call_count
            call_count += 1
            return fake_pool_result(request.full_url.encode("utf-8"), request.full_url)

        with mock_pool_request(transport, side_effect=fake_urlopen):
            transport.request(
                "GET", "https://example.test/one", headers={"Accept": "text/plain"}
            )
            transport.request(
                "GET", "https://example.test/two", headers={"Accept": "text/plain"}
            )
            transport.request(
                "GET", "https://example.test/three", headers={"Accept": "text/plain"}
            )
            transport.request(
                "GET", "https://example.test/one", headers={"Accept": "text/plain"}
            )

        self.assertEqual(call_count, 4)
        self.assertEqual(len(transport._response_cache.entries), 2)

    def test_cache_key_redacts_sensitive_query_params_and_digests_sensitive_header_values(
        self,
    ) -> None:
        transport = http_module.HttpTransport(cache_ttl=30, cache_capacity=128)
        call_count = 0

        def fake_urlopen(request, timeout=20):
            nonlocal call_count
            call_count += 1
            return fake_pool_result(
                f'{{"call":{call_count}}}'.encode(),
                request.full_url,
                headers={"content-type": "application/json"},
            )

        with mock_pool_request(transport, side_effect=fake_urlopen):
            first = transport.request(
                "GET",
                "https://example.test/article",
                headers={
                    "Accept": "application/json",
                    "User-Agent": "UnitTest/1.0",
                    "Accept-Language": "en-US",
                    "X-ELS-APIKey": "top-secret",
                    "X-ELS-ReqId": "req-1",
                },
                query={"api_key": "springer-secret", "mailto": "alice@example.com"},
            )
            second = transport.request(
                "GET",
                "https://example.test/article",
                headers={
                    "Accept": "application/json",
                    "User-Agent": "AnotherUserAgent/9.9",
                    "Accept-Language": "en-US",
                    "X-ELS-APIKey": "different-secret",
                    "X-ELS-ReqId": "req-2",
                },
                query={"api_key": "different-secret", "mailto": "bob@example.com"},
            )

        self.assertEqual(call_count, 2)
        self.assertEqual(first["body"], b'{"call":1}')
        self.assertEqual(second["body"], b'{"call":2}')
        self.assertEqual(len(transport._response_cache.entries), 2)

        seen_header_values: set[str] = set()
        for cache_key in transport._response_cache.entries:
            _, cached_url, cached_headers = cache_key
            self.assertNotIn("springer-secret", cached_url)
            self.assertNotIn("alice@example.com", cached_url)
            self.assertIn("api_key=sha256%3A", cached_url)
            self.assertIn("mailto=sha256%3A", cached_url)
            self.assertIn(("accept", "application/json"), cached_headers)
            self.assertIn(("accept-language", "en-US"), cached_headers)
            self.assertTrue(any(key == "user-agent" for key, _ in cached_headers))
            self.assertFalse(any(key == "x-els-reqid" for key, _ in cached_headers))
            seen_header_values.update(
                value for key, value in cached_headers if key == "x-els-apikey"
            )

        self.assertEqual(len(seen_header_values), 2)
        self.assertTrue(
            all(
                value.startswith(http_module.REDACTED_CACHE_HEADER_DIGEST_PREFIX)
                for value in seen_header_values
            )
        )
        self.assertFalse(
            any(
                secret in value
                for value in seen_header_values
                for secret in ["top-secret", "different-secret"]
            )
        )

    def test_sensitive_authorization_values_do_not_share_memory_cache(self) -> None:
        transport = http_module.HttpTransport(cache_ttl=30, cache_capacity=128)
        call_count = 0

        def fake_urlopen(request, timeout=20):
            nonlocal call_count
            call_count += 1
            return fake_pool_result(
                f"body-{call_count}".encode(),
                request.full_url,
                headers={"content-type": "text/plain"},
            )

        with mock_pool_request(transport, side_effect=fake_urlopen):
            first = transport.request(
                "GET",
                "https://example.test/article",
                headers={"Accept": "text/plain", "Authorization": "Bearer first-token"},
            )
            second = transport.request(
                "GET",
                "https://example.test/article",
                headers={
                    "Accept": "text/plain",
                    "Authorization": "Bearer second-token",
                },
            )
            first_again = transport.request(
                "GET",
                "https://example.test/article",
                headers={"Accept": "text/plain", "Authorization": "Bearer first-token"},
            )

        self.assertEqual(call_count, 2)
        self.assertEqual(first["body"], b"body-1")
        self.assertEqual(second["body"], b"body-2")
        self.assertEqual(first_again["body"], b"body-1")

        rendered_keys = json.dumps(
            list(transport._response_cache.entries), sort_keys=True
        )
        self.assertNotIn("first-token", rendered_keys)
        self.assertNotIn("second-token", rendered_keys)
        self.assertNotIn("Bearer", rendered_keys)

    def test_sensitive_headers_do_not_leak_to_structured_http_logs(self) -> None:
        transport = http_module.HttpTransport(cache_ttl=30, cache_capacity=128)
        request_url = (
            "https://example.test/article;jsessionid=FAKE_MATRIX;lang=en/2.0.CO;2"
        )
        http_logger = logging.getLogger("paper_fetch.http")
        original_level = http_logger.level
        handler = RecordCaptureHandler()
        http_logger.addHandler(handler)
        http_logger.setLevel(logging.DEBUG)

        try:
            with mock_pool_request(
                transport,
                return_value=fake_pool_result(
                    b"ok",
                    request_url,
                    headers={"content-type": "text/plain"},
                ),
            ):
                response = transport.request(
                    "GET",
                    request_url,
                    headers={
                        "Accept": "text/plain",
                        "Authorization": "Bearer log-secret-token",
                    },
                )
        finally:
            http_logger.removeHandler(handler)
            http_logger.setLevel(original_level)

        rendered_logs = "\n".join(record.getMessage() for record in handler.records)
        rendered_payloads = json.dumps(
            [
                record.structured_data
                for record in handler.records
                if isinstance(getattr(record, "structured_data", None), dict)
            ],
            sort_keys=True,
        )
        self.assertNotIn("log-secret-token", rendered_logs)
        self.assertNotIn("Bearer", rendered_logs)
        self.assertNotIn("log-secret-token", rendered_payloads)
        self.assertNotIn("Bearer", rendered_payloads)
        self.assertEqual(response["url"], request_url)
        self.assertNotIn("FAKE_MATRIX", rendered_logs + rendered_payloads)
        self.assertIn("article;lang=en/2.0.CO;2", rendered_payloads)

    def test_url_redaction_covers_aws_signed_query_parameters(self) -> None:
        signed_url = (
            "https://assets.example.test/supplement.docx"
            "?X-Amz-Credential=test-credential"
            "&X-Amz-Signature=test-signature"
            "&response-content-type=application%2Foctet-stream"
        )

        redacted = http_module.redact_url_for_cache(signed_url)

        self.assertNotIn("test-credential", redacted)
        self.assertNotIn("test-signature", redacted)
        self.assertIn("X-Amz-Credential=%2A%2A%2A", redacted)
        self.assertIn("X-Amz-Signature=%2A%2A%2A", redacted)
        self.assertIn("response-content-type=application%2Foctet-stream", redacted)

    def test_url_redaction_covers_google_signed_query_parameters(self) -> None:
        signed_url = (
            "https://storage.googleapis.com/plos-corpus-prod/article.xml"
            "?X-Goog-Algorithm=GOOG4-RSA-SHA256"
            "&X-Goog-Credential=test-credential"
            "&X-Goog-Signature=test-signature"
            "&generation=123"
        )

        redacted = http_module.redact_url_for_cache(signed_url)

        self.assertNotIn("test-credential", redacted)
        self.assertNotIn("test-signature", redacted)
        self.assertIn("X-Goog-Algorithm=%2A%2A%2A", redacted)
        self.assertIn("X-Goog-Credential=%2A%2A%2A", redacted)
        self.assertIn("X-Goog-Signature=%2A%2A%2A", redacted)
        self.assertIn("generation=123", redacted)

    def test_signed_redirect_location_is_not_cached(self) -> None:
        signed_location = (
            "https://storage.googleapis.com/plos-corpus-prod/article.xml"
            "?X-Goog-Credential=test-credential"
            "&X-Goog-Signature=test-signature"
        )
        transport = http_module.HttpTransport(cache_ttl=30, cache_capacity=128)
        with mock_pool_request(
            transport,
            return_value=fake_pool_result(
                b"",
                "https://journals.plos.org/plosone/article/file?id=test",
                status=302,
                headers={
                    "content-type": "text/html",
                    "location": signed_location,
                },
            ),
        ):
            response = transport.request(
                "GET",
                "https://journals.plos.org/plosone/article/file?id=test",
            )

        self.assertEqual(response["headers"]["location"], signed_location)
        self.assertEqual(len(transport._response_cache.entries), 0)

    def test_cache_key_redacts_sensitive_query_params(self) -> None:
        transport = http_module.HttpTransport(cache_ttl=30, cache_capacity=128)

        def fake_urlopen(request, timeout=20):
            return fake_pool_result(
                b'{"ok":true}',
                request.full_url,
                headers={"content-type": "application/json"},
            )

        with mock_pool_request(transport, side_effect=fake_urlopen):
            transport.request(
                "GET",
                "https://example.test/article",
                headers={"Accept": "application/json"},
                query={"api_key": "springer-secret", "mailto": "alice@example.com"},
            )

        cache_key = next(iter(transport._response_cache.entries))
        _, cached_url, _ = cache_key
        self.assertNotIn("springer-secret", cached_url)
        self.assertNotIn("alice@example.com", cached_url)
        self.assertIn("api_key=sha256%3A", cached_url)
        self.assertIn("mailto=sha256%3A", cached_url)

    def test_same_sensitive_query_scope_hits_memory_without_leaking_secret(
        self,
    ) -> None:
        transport = http_module.HttpTransport(cache_ttl=30, cache_capacity=128)
        with mock_pool_request(
            transport,
            return_value=fake_pool_result(
                b"scoped",
                "https://example.test/article?token=alice",
                headers={"content-type": "text/plain"},
            ),
        ) as request:
            first = transport.request(
                "GET", "https://example.test/article", query={"token": "alice"}
            )
            second = transport.request(
                "GET", "https://example.test/article", query={"token": "alice"}
            )

        self.assertEqual(first["body"], b"scoped")
        self.assertEqual(second["body"], b"scoped")
        request.assert_called_once()
        self.assertNotIn("alice", repr(tuple(transport._response_cache.entries)))

    def test_private_no_store_and_set_cookie_responses_are_not_cached(self) -> None:
        for response_header in (
            {"cache-control": "no-store"},
            {"cache-control": "private, max-age=60"},
            {"set-cookie": "session=secret"},
            {"vary": "*"},
        ):
            transport = http_module.HttpTransport(cache_ttl=30, cache_capacity=128)
            headers = {"content-type": "text/plain", **response_header}
            with mock_pool_request(
                transport,
                side_effect=[
                    fake_pool_result(
                        b"first", "https://example.test/article", headers=headers
                    ),
                    fake_pool_result(
                        b"second", "https://example.test/article", headers=headers
                    ),
                ],
            ) as request:
                first = transport.request("GET", "https://example.test/article")
                second = transport.request("GET", "https://example.test/article")
            self.assertEqual((first["body"], second["body"]), (b"first", b"second"))
            self.assertEqual(request.call_count, 2)
            self.assertEqual(len(transport._response_cache.entries), 0)

    def test_multi_set_cookie_values_are_return_only_and_never_cached(self) -> None:
        transport = http_module.HttpTransport(cache_ttl=30, cache_capacity=128)
        responses = []
        for body in (b"first", b"second"):
            headers = urllib3._collections.HTTPHeaderDict()
            headers.add("content-type", "text/plain")
            headers.add("set-cookie", "one=secret-one; Path=/")
            headers.add("set-cookie", "two=secret-two; Path=/article")
            responses.append(
                fake_pool_result(
                    body,
                    "https://example.test/article",
                    headers=headers,
                )
            )
        with mock_pool_request(
            transport,
            side_effect=responses,
        ) as request:
            first = transport.request("GET", "https://example.test/article")
            second = transport.request("GET", "https://example.test/article")

        self.assertEqual(request.call_count, 2)
        self.assertEqual(len(transport._response_cache.entries), 0)
        self.assertEqual(
            first["_paper_fetch_header_values"]["set-cookie"],
            [
                "one=secret-one; Path=/",
                "two=secret-two; Path=/article",
            ],
        )
        self.assertEqual(second["body"], b"second")

    def test_cache_key_distinguishes_accept_language_and_authorization_presence(
        self,
    ) -> None:
        transport = http_module.HttpTransport(cache_ttl=30, cache_capacity=128)
        call_count = 0

        def fake_urlopen(request, timeout=20):
            nonlocal call_count
            call_count += 1
            return fake_pool_result(
                b'{"ok":true}',
                request.full_url,
                headers={"content-type": "application/json"},
            )

        with mock_pool_request(transport, side_effect=fake_urlopen):
            transport.request(
                "GET",
                "https://example.test/article",
                headers={"Accept": "application/json", "Accept-Language": "en-US"},
            )
            transport.request(
                "GET",
                "https://example.test/article",
                headers={"Accept": "application/json", "Accept-Language": "zh-CN"},
            )
            transport.request(
                "GET",
                "https://example.test/article",
                headers={
                    "Accept": "application/json",
                    "Accept-Language": "zh-CN",
                    "Authorization": "Bearer secret",
                },
            )

        self.assertEqual(call_count, 3)
        self.assertEqual(len(transport._response_cache.entries), 3)

    def test_default_request_headers_add_accept_encoding_gzip(self) -> None:
        transport = http_module.HttpTransport(cache_ttl=0, cache_capacity=0)
        captured_headers: list[dict[str, str]] = []

        def fake_urlopen(request, timeout=20):
            captured_headers.append(dict(request.headers))
            return fake_pool_result(b"ok", request.full_url)

        with mock_pool_request(transport, side_effect=fake_urlopen):
            transport.request(
                "GET", "https://example.test/article", headers={"Accept": "text/plain"}
            )

        self.assertEqual(
            lower_header_map(captured_headers[0])["accept-encoding"], "gzip"
        )

    def test_http_transport_emits_debug_logs_with_url_status_and_elapsed_time(
        self,
    ) -> None:
        transport = http_module.HttpTransport(cache_ttl=0, cache_capacity=0)
        http_logger = logging.getLogger("paper_fetch.http")
        original_level = http_logger.level
        handler = RecordCaptureHandler()
        http_logger.addHandler(handler)
        http_logger.setLevel(logging.DEBUG)

        def fake_urlopen(request, timeout=20):
            return fake_pool_result(b"ok", request.full_url)

        try:
            with mock_pool_request(transport, side_effect=fake_urlopen):
                transport.request(
                    "GET",
                    "https://example.test/article",
                    headers={"Accept": "text/plain"},
                )
        finally:
            http_logger.removeHandler(handler)
            http_logger.setLevel(original_level)

        rendered_logs = "\n".join(record.getMessage() for record in handler.records)
        self.assertIn("url=https://example.test/article", rendered_logs)
        self.assertIn("status=200", rendered_logs)
        self.assertIn("elapsed_ms=", rendered_logs)
        payloads = [
            record.structured_data
            for record in handler.records
            if isinstance(getattr(record, "structured_data", None), dict)
        ]
        self.assertIn(
            {
                "event": "http_request_start",
                "method": "GET",
                "url": "https://example.test/article",
                "status": "attempt",
                "elapsed_ms": 0.0,
                "rate_limit_wait_ms": next(
                    payload["rate_limit_wait_ms"]
                    for payload in payloads
                    if payload.get("event") == "http_request_start"
                ),
                "attempt": 1,
            },
            payloads,
        )
        self.assertIn(
            {
                "event": "http_request_success",
                "method": "GET",
                "url": "https://example.test/article",
                "status": 200,
                "attempt": 1,
                "elapsed_ms": next(
                    payload["elapsed_ms"]
                    for payload in payloads
                    if payload.get("event") == "http_request_success"
                ),
            },
            payloads,
        )

    def test_explicit_accept_encoding_is_respected(self) -> None:
        transport = http_module.HttpTransport(cache_ttl=0, cache_capacity=0)
        captured_headers: list[dict[str, str]] = []

        def fake_urlopen(request, timeout=20):
            captured_headers.append(dict(request.headers))
            return fake_pool_result(b"ok", request.full_url)

        with mock_pool_request(transport, side_effect=fake_urlopen):
            transport.request(
                "GET",
                "https://example.test/article",
                headers={"Accept": "text/plain", "Accept-Encoding": "identity"},
            )

        self.assertEqual(
            lower_header_map(captured_headers[0])["accept-encoding"], "identity"
        )

    def test_gzip_response_body_is_decompressed_before_returning(self) -> None:
        transport = http_module.HttpTransport(cache_ttl=30, cache_capacity=128)
        compressed = gzip.compress(b"decompressed body")

        def fake_urlopen(request, timeout=20):
            return fake_pool_result(
                compressed,
                request.full_url,
                headers={"content-type": "text/plain", "content-encoding": "gzip"},
            )

        with mock_pool_request(transport, side_effect=fake_urlopen):
            response = transport.request(
                "GET", "https://example.test/article", headers={"Accept": "text/plain"}
            )
            cached_response = transport.request(
                "GET", "https://example.test/article", headers={"Accept": "text/plain"}
            )

        self.assertEqual(response["body"], b"decompressed body")
        self.assertEqual(cached_response["body"], b"decompressed body")

    def test_gzip_decompressed_size_limit_is_enforced(self) -> None:
        transport = http_module.HttpTransport(
            cache_ttl=0, cache_capacity=0, max_response_bytes=4
        )
        compressed = gzip.compress(b"abcde")

        def fake_urlopen(request, timeout=20):
            return fake_pool_result(
                compressed,
                request.full_url,
                headers={"content-type": "text/plain", "content-encoding": "gzip"},
            )

        with mock_pool_request(transport, side_effect=fake_urlopen):
            with self.assertRaises(http_module.RequestFailure) as context:
                transport.request(
                    "GET",
                    "https://example.test/article",
                    headers={"Accept": "text/plain"},
                )

        self.assertIn("Response body exceeded 4 bytes", str(context.exception))

    def test_gzip_compressed_size_limit_is_enforced_before_decompression(self) -> None:
        transport = http_module.HttpTransport(
            cache_ttl=0, cache_capacity=0, max_response_bytes=8
        )
        compressed = gzip.compress(bytes(range(256)) * 2)
        self.assertGreater(
            len(compressed),
            transport.max_response_bytes
            * http_module.DEFAULT_MAX_COMPRESSED_BODY_MULTIPLIER,
        )

        def fake_urlopen(request, timeout=20):
            return fake_pool_result(
                compressed,
                request.full_url,
                headers={
                    "content-type": "application/octet-stream",
                    "content-encoding": "gzip",
                },
            )

        with mock_pool_request(transport, side_effect=fake_urlopen):
            with self.assertRaises(http_module.RequestFailure) as context:
                transport.request(
                    "GET", "https://example.test/article", headers={"Accept": "*/*"}
                )

        self.assertIn(
            "Compressed response body exceeded 64 bytes", str(context.exception)
        )

    def test_pdf_payloads_are_not_cached(self) -> None:
        transport = http_module.HttpTransport(cache_ttl=30, cache_capacity=128)
        call_count = 0
        pdf_body = b"%PDF-" + (b"x" * 4096)

        def fake_urlopen(request, timeout=20):
            nonlocal call_count
            call_count += 1
            return fake_pool_result(
                pdf_body, request.full_url, headers={"content-type": "application/pdf"}
            )

        with mock_pool_request(transport, side_effect=fake_urlopen):
            transport.request(
                "GET", "https://example.test/article.pdf", headers={"Accept": "*/*"}
            )
            transport.request(
                "GET", "https://example.test/article.pdf", headers={"Accept": "*/*"}
            )

        self.assertEqual(call_count, 2)
        self.assertEqual(len(transport._response_cache.entries), 0)

    def test_successful_pooled_response_releases_connection(self) -> None:
        transport = http_module.HttpTransport(cache_ttl=0, cache_capacity=0)
        result = fake_pool_result(b"ok", "https://example.test/article")

        with mock_pool_request(transport, return_value=result):
            payload = transport.request(
                "GET", "https://example.test/article", headers={"Accept": "text/plain"}
            )

        self.assertEqual(payload["body"], b"ok")
        self.assertTrue(result.response.released)
        self.assertFalse(result.response.closed)

    def test_oversized_pooled_response_is_closed_before_returning_pool_slot(
        self,
    ) -> None:
        transport = http_module.HttpTransport(
            cache_ttl=0, cache_capacity=0, max_response_bytes=4
        )
        result = fake_pool_result(b"abcde", "https://example.test/article")

        with mock_pool_request(transport, return_value=result):
            with self.assertRaises(http_module.RequestFailure):
                transport.request(
                    "GET",
                    "https://example.test/article",
                    headers={"Accept": "text/plain"},
                )

        self.assertTrue(result.response.closed)
        self.assertTrue(result.response.released)

    def test_http_error_response_releases_connection_after_request_failure(
        self,
    ) -> None:
        transport = http_module.HttpTransport(cache_ttl=0, cache_capacity=0)
        result = fake_pool_result(
            b"server error",
            "https://example.test/article",
            status=503,
            headers={"content-type": "text/plain"},
        )

        with mock_pool_request(transport, return_value=result):
            with self.assertRaises(http_module.RequestFailure):
                transport.request(
                    "GET",
                    "https://example.test/article",
                    headers={"Accept": "text/plain"},
                )

        self.assertTrue(result.response.released)
        self.assertFalse(result.response.closed)

    def test_total_cache_byte_cap_evicts_oldest_entries(self) -> None:
        transport = http_module.HttpTransport(
            cache_ttl=30,
            cache_capacity=8,
            max_cacheable_body_bytes=8,
            max_total_cache_bytes=4,
        )
        call_count = 0

        def fake_urlopen(request, timeout=20):
            nonlocal call_count
            call_count += 1
            payload = b"abc" if request.full_url.endswith("/one") else b"de"
            return fake_pool_result(
                payload, request.full_url, headers={"content-type": "text/plain"}
            )

        with mock_pool_request(transport, side_effect=fake_urlopen):
            first = transport.request(
                "GET", "https://example.test/one", headers={"Accept": "text/plain"}
            )
            second = transport.request(
                "GET", "https://example.test/two", headers={"Accept": "text/plain"}
            )
            cached_second = transport.request(
                "GET", "https://example.test/two", headers={"Accept": "text/plain"}
            )
            third_first = transport.request(
                "GET", "https://example.test/one", headers={"Accept": "text/plain"}
            )

        self.assertEqual(first["body"], b"abc")
        self.assertEqual(second["body"], b"de")
        self.assertEqual(cached_second["body"], b"de")
        self.assertEqual(third_first["body"], b"abc")
        self.assertEqual(call_count, 3)
        self.assertEqual(len(transport._response_cache.entries), 1)
        self.assertEqual(transport._response_cache.entries.currsize, 3)

    def test_oversized_response_body_raises_and_is_not_cached(self) -> None:
        transport = http_module.HttpTransport(
            cache_ttl=30, cache_capacity=128, max_response_bytes=4
        )
        call_count = 0

        def fake_urlopen(request, timeout=20):
            nonlocal call_count
            call_count += 1
            return fake_pool_result(b"abcde", request.full_url)

        with mock_pool_request(transport, side_effect=fake_urlopen):
            for _ in range(2):
                with self.assertRaises(http_module.RequestFailure) as context:
                    transport.request(
                        "GET",
                        "https://example.test/article",
                        headers={"Accept": "text/plain"},
                    )

        self.assertEqual(call_count, 2)
        self.assertEqual(len(transport._response_cache.entries), 0)
        self.assertIn("Response body exceeded 4 bytes", str(context.exception))

    def test_retry_after_is_respected_once_for_rate_limited_requests(self) -> None:
        transport = http_module.HttpTransport(cache_ttl=0, cache_capacity=0)
        call_count = 0
        rate_limited = fake_pool_result(
            b"rate limited",
            "https://example.test/article",
            status=429,
            headers={"Retry-After": "1"},
        )

        def fake_urlopen(request, timeout=20):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return rate_limited
            return fake_pool_result(b"ok", request.full_url)

        with mock_pool_request(transport, side_effect=fake_urlopen):
            with mock.patch.object(http_transport.time, "sleep") as mocked_sleep:
                response = transport.request(
                    "GET",
                    "https://example.test/article",
                    headers={"Accept": "text/plain"},
                    retry_on_rate_limit=True,
                )

        self.assertEqual(call_count, 2)
        self.assertEqual(response["body"], b"ok")
        mocked_sleep.assert_called_once()
        self.assertAlmostEqual(mocked_sleep.call_args.args[0], 1.0, places=3)
        self.assertTrue(rate_limited.response.released)

    def test_rate_limited_request_without_retry_after_uses_short_fallback_backoff(
        self,
    ) -> None:
        transport = http_module.HttpTransport(cache_ttl=0, cache_capacity=0)
        call_count = 0
        rate_limited = fake_pool_result(
            b"rate limited",
            "https://example.test/article",
            status=429,
            headers={},
        )

        def fake_urlopen(request, timeout=20):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return rate_limited
            return fake_pool_result(b"ok", request.full_url)

        with mock_pool_request(transport, side_effect=fake_urlopen):
            with mock.patch.object(http_transport.time, "sleep") as mocked_sleep:
                response = transport.request(
                    "GET",
                    "https://example.test/article",
                    headers={"Accept": "text/plain"},
                    retry_on_rate_limit=True,
                )

        self.assertEqual(call_count, 2)
        self.assertEqual(response["body"], b"ok")
        mocked_sleep.assert_called_once()
        self.assertAlmostEqual(
            mocked_sleep.call_args.args[0],
            http_module.DEFAULT_TRANSIENT_BACKOFF_BASE_SECONDS,
            places=3,
        )
        self.assertTrue(rate_limited.response.released)

    def test_rate_limit_is_independent_of_shared_http_and_network_retries(self):
        transport = http_module.HttpTransport()
        self.addCleanup(transport.close)
        url = "https://example.test/article"
        responses = [
            fake_pool_result(b"", url, status=503),
            fake_pool_result(b"", url, status=429, headers={"Retry-After": "2"}),
            urllib3.exceptions.ReadTimeoutError(None, url, "timed out"),
            fake_pool_result(b"", url, status=502),
        ]
        with (
            mock_pool_request(transport, side_effect=responses) as send,
            mock.patch.object(http_transport.time, "sleep") as sleep,
            self.assertRaises(http_module.RequestFailure) as caught,
        ):
            transport.request(
                "GET",
                url,
                retry_on_transient=True,
                transient_retries=2,
                retry_on_rate_limit=True,
                rate_limit_retries=1,
            )
        self.assertEqual(caught.exception.status_code, 502)
        self.assertEqual(send.call_count, 4)
        self.assertEqual(sleep.call_args_list[::2], [mock.call(0.5), mock.call(1.0)])
        self.assertAlmostEqual(sleep.call_args_list[1].args[0], 2.0, places=3)

    def test_transient_http_5xx_is_retried_with_exponential_backoff(self) -> None:
        transport = http_module.HttpTransport(cache_ttl=0, cache_capacity=0)
        call_count = 0

        def fake_urlopen(request, timeout=20):
            nonlocal call_count
            call_count += 1
            if call_count <= 2:
                return fake_pool_result(
                    b"transient",
                    "https://example.test/article",
                    status=503,
                )
            return fake_pool_result(b"ok", request.full_url)

        with mock_pool_request(transport, side_effect=fake_urlopen):
            with mock.patch.object(http_transport.time, "sleep") as mocked_sleep:
                response = transport.request(
                    "GET",
                    "https://example.test/article",
                    headers={"Accept": "text/plain"},
                    retry_on_transient=True,
                )

        self.assertEqual(call_count, 3)
        self.assertEqual(response["body"], b"ok")
        self.assertEqual(mocked_sleep.call_args_list, [mock.call(0.5), mock.call(1.0)])

    def test_urllib3_read_timeout_is_retried_with_exponential_backoff(self) -> None:
        transport = http_module.HttpTransport(cache_ttl=0, cache_capacity=0)
        call_count = 0

        def fake_urlopen(request, timeout=20):
            nonlocal call_count
            call_count += 1
            if call_count <= 2:
                raise urllib3.exceptions.ReadTimeoutError(
                    None, request.full_url, "timed out"
                )
            return fake_pool_result(b"ok", request.full_url)

        with mock_pool_request(transport, side_effect=fake_urlopen):
            with mock.patch.object(http_transport.time, "sleep") as mocked_sleep:
                response = transport.request(
                    "GET",
                    "https://example.test/article",
                    headers={"Accept": "text/plain"},
                    retry_on_transient=True,
                )

        self.assertEqual(call_count, 3)
        self.assertEqual(response["body"], b"ok")
        self.assertEqual(mocked_sleep.call_args_list, [mock.call(0.5), mock.call(1.0)])

    def test_timeout_reading_http_error_body_is_retried(self) -> None:
        transport = http_module.HttpTransport()
        url = "https://example.test/article"
        unavailable = fake_pool_result(b"", url, status=503)
        with (
            mock.patch.object(
                unavailable.response,
                "read",
                side_effect=urllib3.exceptions.ReadTimeoutError(None, url, "timed out"),
            ),
            mock_pool_request(
                transport,
                side_effect=[unavailable, fake_pool_result(b"ok", url)],
            ) as send,
            mock.patch.object(http_transport.time, "sleep") as sleep,
        ):
            response = transport.request(
                "GET", url, retry_on_transient=True, transient_retries=1
            )

        self.assertEqual(response["body"], b"ok")
        self.assertEqual(send.call_count, 2)
        self.assertTrue(unavailable.response.closed)
        self.assertTrue(unavailable.response.released)
        sleep.assert_called_once_with(0.5)

    def test_urllib3_protocol_timeout_is_retried_with_exponential_backoff(self) -> None:
        transport = http_module.HttpTransport(cache_ttl=0, cache_capacity=0)
        call_count = 0

        def fake_urlopen(request, timeout=20):
            nonlocal call_count
            call_count += 1
            if call_count <= 2:
                raise urllib3.exceptions.ProtocolError(
                    "conn broken", TimeoutError("timed out")
                )
            return fake_pool_result(b"ok", request.full_url)

        with mock_pool_request(transport, side_effect=fake_urlopen):
            with mock.patch.object(http_transport.time, "sleep") as mocked_sleep:
                response = transport.request(
                    "GET",
                    "https://example.test/article",
                    headers={"Accept": "text/plain"},
                    retry_on_transient=True,
                )

        self.assertEqual(call_count, 3)
        self.assertEqual(response["body"], b"ok")
        self.assertEqual(mocked_sleep.call_args_list, [mock.call(0.5), mock.call(1.0)])

    def test_timeout_urlerror_is_retried_with_exponential_backoff(self) -> None:
        transport = http_module.HttpTransport(cache_ttl=0, cache_capacity=0)
        call_count = 0

        def fake_urlopen(request, timeout=20):
            nonlocal call_count
            call_count += 1
            if call_count <= 2:
                raise urllib.error.URLError(TimeoutError("timed out"))
            return fake_pool_result(b"ok", request.full_url)

        with mock_pool_request(transport, side_effect=fake_urlopen):
            with mock.patch.object(http_transport.time, "sleep") as mocked_sleep:
                response = transport.request(
                    "GET",
                    "https://example.test/article",
                    headers={"Accept": "text/plain"},
                    retry_on_transient=True,
                )

        self.assertEqual(call_count, 3)
        self.assertEqual(response["body"], b"ok")
        self.assertEqual(mocked_sleep.call_args_list, [mock.call(0.5), mock.call(1.0)])

    def test_direct_socket_timeout_is_retried_with_exponential_backoff(self) -> None:
        transport = http_module.HttpTransport(cache_ttl=0, cache_capacity=0)
        call_count = 0

        def fake_urlopen(request, timeout=20):
            nonlocal call_count
            call_count += 1
            if call_count <= 2:
                raise TimeoutError("timed out")
            return fake_pool_result(b"ok", request.full_url)

        with mock_pool_request(transport, side_effect=fake_urlopen):
            with mock.patch.object(http_transport.time, "sleep") as mocked_sleep:
                response = transport.request(
                    "GET",
                    "https://example.test/article",
                    headers={"Accept": "text/plain"},
                    retry_on_transient=True,
                )

        self.assertEqual(call_count, 3)
        self.assertEqual(response["body"], b"ok")
        self.assertEqual(mocked_sleep.call_args_list, [mock.call(0.5), mock.call(1.0)])

    def test_connection_reset_urlerror_is_retried(self) -> None:
        transport = http_module.HttpTransport(cache_ttl=0, cache_capacity=0)
        call_count = 0

        def fake_urlopen(request, timeout=20):
            nonlocal call_count
            call_count += 1
            raise urllib.error.URLError(OSError("connection reset"))

        with mock_pool_request(transport, side_effect=fake_urlopen):
            with mock.patch.object(http_transport.time, "sleep") as mocked_sleep:
                with self.assertRaises(http_module.RequestFailure):
                    transport.request(
                        "GET",
                        "https://example.test/article",
                        headers={"Accept": "text/plain"},
                        retry_on_transient=True,
                    )

        self.assertEqual(call_count, 3)
        self.assertEqual(mocked_sleep.call_args_list, [mock.call(0.5), mock.call(1.0)])

    def test_connection_reset_urllib3_error_is_retried(self) -> None:
        transport = http_module.HttpTransport(cache_ttl=0, cache_capacity=0)
        call_count = 0

        def fake_urlopen(request, timeout=20):
            nonlocal call_count
            call_count += 1
            raise urllib3.exceptions.ProtocolError(
                "conn broken", OSError("connection reset")
            )

        with mock_pool_request(transport, side_effect=fake_urlopen):
            with mock.patch.object(http_transport.time, "sleep") as mocked_sleep:
                with self.assertRaises(http_module.RequestFailure):
                    transport.request(
                        "GET",
                        "https://example.test/article",
                        headers={"Accept": "text/plain"},
                        retry_on_transient=True,
                    )

        self.assertEqual(call_count, 3)
        self.assertEqual(mocked_sleep.call_args_list, [mock.call(0.5), mock.call(1.0)])

    def test_temporary_dns_failure_is_retried_but_tls_failure_is_not(self) -> None:
        retrying_transport = http_module.HttpTransport(
            cache_ttl=0,
            cache_capacity=0,
        )
        dns_calls = 0

        def temporary_dns_failure(request, timeout=20):
            del request, timeout
            nonlocal dns_calls
            dns_calls += 1
            raise urllib.error.URLError(
                socket.gaierror(
                    socket.EAI_AGAIN, "temporary failure in name resolution"
                )
            )

        with mock_pool_request(
            retrying_transport,
            side_effect=temporary_dns_failure,
        ):
            with mock.patch.object(http_transport.time, "sleep") as mocked_sleep:
                with self.assertRaises(http_module.RequestFailure) as dns_failure:
                    retrying_transport.request(
                        "GET",
                        "https://example.test/article",
                        retry_on_transient=True,
                    )

        self.assertEqual(dns_calls, 3)
        self.assertEqual(
            dns_failure.exception.error_category,
            http_module.RequestErrorCategory.DNS_ERROR,
        )
        self.assertEqual(
            mocked_sleep.call_args_list,
            [mock.call(0.5), mock.call(1.0)],
        )

        tls_transport = http_module.HttpTransport(cache_ttl=0, cache_capacity=0)
        tls_calls = 0

        def tls_failure(request, timeout=20):
            del request, timeout
            nonlocal tls_calls
            tls_calls += 1
            raise urllib.error.URLError(ssl.SSLError("certificate verify failed"))

        with mock_pool_request(
            tls_transport,
            side_effect=tls_failure,
        ):
            with mock.patch.object(http_transport.time, "sleep") as tls_sleep:
                with self.assertRaises(http_module.RequestFailure) as tls_error:
                    tls_transport.request(
                        "GET",
                        "https://example.test/article",
                        retry_on_transient=True,
                    )

        self.assertEqual(tls_calls, 1)
        self.assertEqual(
            tls_error.exception.error_category,
            http_module.RequestErrorCategory.TLS_ERROR,
        )
        tls_sleep.assert_not_called()

    def test_transient_backoff_releases_same_host_concurrency_slot(self) -> None:
        transport = http_module.HttpTransport(
            cache_ttl=0,
            cache_capacity=0,
            per_host_concurrency=1,
        )
        backoff_started = threading.Event()
        second_completed = threading.Event()
        first_calls = 0

        def fake_request(request, timeout=20):
            del timeout
            nonlocal first_calls
            if request.full_url.endswith("/second"):
                second_completed.set()
                return fake_pool_result(b"second", request.full_url)
            first_calls += 1
            if first_calls == 1:
                return fake_pool_result(
                    b"retry",
                    request.full_url,
                    status=503,
                )
            return fake_pool_result(b"first", request.full_url)

        def observe_backoff(_seconds: float) -> None:
            backoff_started.set()
            self.assertTrue(
                second_completed.wait(timeout=1),
                "same-host request could not use the slot during retry backoff",
            )

        with (
            mock_pool_request(transport, side_effect=fake_request),
            mock.patch.object(
                transport._rate_gate, "_sleep", side_effect=observe_backoff
            ),
            concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor,
        ):
            first = executor.submit(
                transport.request,
                "GET",
                "https://example.test/first",
                retry_on_transient=True,
            )
            self.assertTrue(backoff_started.wait(timeout=1))
            second = executor.submit(
                transport.request,
                "GET",
                "https://example.test/second",
            )
            self.assertEqual(second.result(timeout=2)["body"], b"second")
            self.assertEqual(first.result(timeout=2)["body"], b"first")

        self.assertEqual(first_calls, 2)

    def test_http_error_response_is_released_when_request_failure_is_raised(
        self,
    ) -> None:
        transport = http_module.HttpTransport(cache_ttl=0, cache_capacity=0)
        server_error = fake_pool_result(
            b"server error",
            "https://example.test/article",
            status=500,
            headers={},
        )

        with mock_pool_request(transport, return_value=server_error):
            with self.assertRaises(http_module.RequestFailure):
                transport.request(
                    "GET",
                    "https://example.test/article",
                    headers={"Accept": "text/plain"},
                )

        self.assertTrue(server_error.response.released)

    def test_concurrent_get_requests_keep_cache_consistent(self) -> None:
        transport = http_module.HttpTransport(cache_ttl=30, cache_capacity=4)
        call_count = 0
        call_lock = threading.Lock()

        def fake_urlopen(request, timeout=20):
            nonlocal call_count
            with call_lock:
                call_count += 1
            return fake_pool_result(
                request.full_url.encode("utf-8"),
                request.full_url,
                headers={"content-type": "text/plain"},
            )

        urls = [f"https://example.test/article/{index % 6}" for index in range(48)]
        with mock_pool_request(transport, side_effect=fake_urlopen):
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
                responses = list(
                    executor.map(
                        lambda url: transport.request(
                            "GET", url, headers={"Accept": "text/plain"}
                        ),
                        urls,
                    )
                )

        self.assertEqual(
            [item["body"] for item in responses], [url.encode("utf-8") for url in urls]
        )
        self.assertLessEqual(len(transport._response_cache.entries), 4)
        self.assertTrue(call_count >= len({*urls}))

    def test_same_host_requests_obey_configured_concurrency_limit(self) -> None:
        transport = http_module.HttpTransport(
            cache_ttl=0, cache_capacity=0, per_host_concurrency=2
        )
        active_by_host: dict[str, int] = {}
        max_active_by_host: dict[str, int] = {}
        global_active = 0
        max_global_active = 0
        lock = threading.Lock()

        def fake_urlopen(request, timeout=20):
            nonlocal global_active, max_global_active
            host = urllib.parse.urlparse(request.full_url).hostname or ""
            with lock:
                active_by_host[host] = active_by_host.get(host, 0) + 1
                max_active_by_host[host] = max(
                    max_active_by_host.get(host, 0), active_by_host[host]
                )
                global_active += 1
                max_global_active = max(max_global_active, global_active)
            try:
                threading.Event().wait(0.05)
                return fake_pool_result(
                    request.full_url.encode("utf-8"),
                    request.full_url,
                    headers={"content-type": "text/plain"},
                )
            finally:
                with lock:
                    active_by_host[host] -= 1
                    global_active -= 1

        urls = [
            "https://same.test/one",
            "https://same.test/two",
            "https://same.test/three",
            "https://other.test/four",
        ]
        with mock_pool_request(transport, side_effect=fake_urlopen):
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
                list(
                    executor.map(
                        lambda url: transport.request(
                            "GET", url, headers={"Accept": "text/plain"}
                        ),
                        urls,
                    )
                )

        self.assertEqual(max_active_by_host["same.test"], 2)
        self.assertGreaterEqual(max_global_active, 2)

    def test_map_request_failure_returns_rate_limited_provider_failure(self) -> None:
        failure = http_module.RequestFailure(
            429,
            "HTTP 429 for https://example.test/article (Retry-After: 4s)",
            retry_after_seconds=4,
        )

        mapped = provider_base.map_request_failure(failure)

        self.assertEqual(mapped.code, "rate_limited")
        self.assertEqual(mapped.retry_after_seconds, 4)


def test_shared_transport_request_cancellation_is_context_local():
    transport = http_module.HttpTransport()
    entered = threading.Barrier(2)
    cancelled = threading.Event()

    def worker(should_cancel):
        token = request_cancel_check.set(
            cancelled.is_set if should_cancel else lambda: False
        )
        try:
            entered.wait(timeout=1)
            if should_cancel:
                cancelled.set()
                try:
                    transport.sleep_with_cancel(1)
                except http_module.RequestCancelledError:
                    return "cancelled"
                raise AssertionError("Cancellation was ignored")
            assert cancelled.wait(1)
            transport.sleep_with_cancel(0.01)
            return "finished"
        finally:
            request_cancel_check.reset(token)

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(worker, [True, False]))
        assert results == ["cancelled", "finished"]
        assert transport._cancel_check is None
        assert not transport.cancelled
    finally:
        transport.close()


URL = "https://publisher.example/paper"


def test_fulltext_policy_and_cache_obey_explicit_limits():
    assert provider_request_policy("crossref", "metadata").max_response_bytes is None
    for provider, route in [
        ("elsevier", "xml_api"),
        ("ieee", "rest_html"),
        ("oxfordacademic", "direct_html"),
    ]:
        assert (
            provider_request_policy(provider, route).max_response_bytes == 64 * 1024**2
        )
    small = provider_request_policy(
        "plos", "xml", base=HttpRequestPolicy(max_response_bytes=4)
    )
    transport = HttpTransport()
    with mock_pool_request(
        transport, return_value=fake_pool_result(b"hello", URL)
    ) as remote:
        assert transport.request("GET", URL)["body"] == b"hello"
        with pytest.raises(RequestFailure, match="exceeded 4 bytes"):
            transport.request("GET", URL, request_policy=small)
        assert remote.call_count == 1


def test_gzip_and_xml_64_mib_boundary():
    limit = FULLTEXT_MAX_RESPONSE_BYTES
    assert DEFAULT_MAX_RESPONSE_BYTES == limit // 2 == 32 * 1024**2
    assert EXTERNAL_XML_LIMITS == XmlParseLimits(limit, 250_000, 128)
    assert MATHML_FRAGMENT_LIMITS == XmlParseLimits(1024**2, 10_000, 64)
    body = b"<a>" + b"x" * (limit - 7) + b"</a>"
    wire = gzip.compress(body, compresslevel=1)

    class Response(io.BytesIO):
        def read(self, size):
            assert 0 < size <= STREAM_CHUNK_BYTES
            return super().read(size)

    def get(data, **options):
        return read_bounded_response_body(
            Response(data), status_code=200, url=URL, content_encoding="gzip", **options
        )

    assert get(wire, max_response_bytes=limit) == body
    assert len(parse_xml(body).text) == limit - 7
    with pytest.raises(XmlParseFailure, match="byte XML limit"):
        parse_xml(body + b" ")
    with pytest.raises(RequestFailure, match="Response body exceeded"):
        get(wire)
    with pytest.raises(RequestFailure, match="Response body exceeded"):
        get(wire + gzip.compress(b" "), max_response_bytes=limit)
    with pytest.raises(RequestFailure, match="Compressed response body exceeded"):
        get(wire, max_response_bytes=limit, max_compressed_response_bytes=len(wire) - 1)
