from __future__ import annotations

import tempfile
import unittest
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

from paper_fetch.artifacts import ArtifactStore
from paper_fetch.models.builders import article_from_markdown
from paper_fetch.providers._waterfall import (
    DEFAULT_WATERFALL_CONTINUE_CODES,
    WaterfallStep,
    run_provider_waterfall,
)
from paper_fetch.providers.base import (
    ProviderClient,
    ProviderContent,
    ProviderFailure,
    RawFulltextPayload,
    combine_provider_failures,
)
from paper_fetch.runtime import RuntimeContext
from paper_fetch.tracing import trace_event
from tests.support.trace import trace_facts


def _payload(
    *,
    source_url: str = "https://example.test/article",
    markers: list[str] | None = None,
) -> RawFulltextPayload:
    body = "# Template Article\n\n## Results\n\n" + "Body text " * 80
    return RawFulltextPayload(
        provider="template",
        content=ProviderContent(
            route_kind="plain_text",
            source_url=source_url,
            content_type="text/plain",
            body=body.encode(),
            markdown_text=body,
        ),
        trace=list(
            [trace_event("fulltext", "template_html", "ok")]
            if markers is None
            else markers
        ),
    )


class ProviderWaterfallRunnerTests(unittest.TestCase):
    def test_step_default_continue_codes_match_provider_fallback_contract(self) -> None:
        step = WaterfallStep(label="html", run=lambda _state: _payload())

        self.assertEqual(step.continue_codes, DEFAULT_WATERFALL_CONTINUE_CODES)

    def test_runner_accumulates_warnings_and_stops_after_success(self) -> None:
        calls: list[str] = []

        def first(_state):
            calls.append("first")
            raise ProviderFailure(
                "no_result",
                "HTML was abstract only.",
                warnings=["first warning", "trying pdf"],
            )

        def second(_state):
            calls.append("second")
            return _payload(markers=[trace_event("fulltext", "pdf_body", "ok")])

        def third(_state):
            calls.append("third")
            return _payload()

        payload = run_provider_waterfall(
            [
                WaterfallStep(
                    label="html",
                    run=first,
                    failure_event=trace_event("fulltext", "template_html", "fail"),
                    failure_warning="trying pdf",
                ),
                WaterfallStep(
                    label="pdf",
                    run=second,
                    success_events=(trace_event("fulltext", "template_pdf", "ok"),),
                    success_warning="pdf success",
                ),
                WaterfallStep(label="unused", run=third),
            ],
            initial_events=[trace_event("fulltext", "landing", "ok")],
        )

        self.assertEqual(calls, ["first", "second"])
        self.assertEqual(
            payload.warnings, ["first warning", "trying pdf", "pdf success"]
        )
        self.assertEqual(
            [(event.stage, event.component, event.outcome) for event in payload.trace],
            [
                ("fulltext", "landing", "ok"),
                ("fulltext", "html", "fail"),
                ("fulltext", "template_html", "fail"),
                ("fulltext", "template_pdf", "ok"),
                ("fulltext", "pdf_body", "ok"),
                ("fulltext", "pdf", "ok"),
            ],
        )

    def test_runner_combines_failures_when_all_steps_fail(self) -> None:
        with self.assertRaises(ProviderFailure) as raised:
            run_provider_waterfall(
                [
                    WaterfallStep(
                        label="html",
                        run=lambda _state: (_ for _ in ()).throw(
                            ProviderFailure(
                                "rate_limited",
                                "HTML failed.",
                                retry_after_seconds=12,
                                missing_env=["A"],
                                warnings=["retry"],
                            )
                        ),
                        failure_event=trace_event("fulltext", "template_html", "fail"),
                    ),
                    WaterfallStep(
                        label="pdf",
                        run=lambda _state: (_ for _ in ()).throw(
                            ProviderFailure(
                                "no_result",
                                "PDF failed.",
                                retry_after_seconds=4,
                                missing_env=["A", "B"],
                                warnings=["retry", "done"],
                            )
                        ),
                        failure_event=trace_event("fulltext", "template_pdf", "fail"),
                    ),
                ],
                initial_warnings=["start"],
            )

        self.assertEqual(raised.exception.retry_after_seconds, 12)
        self.assertEqual(raised.exception.missing_env, ["A", "B"])
        self.assertEqual(raised.exception.warnings, ["start", "retry", "done"])
        self.assertEqual(raised.exception.code, "no_result")
        self.assertIn("html: HTML failed.", raised.exception.message)
        self.assertIn("pdf: PDF failed.", raised.exception.message)
        self.assertTrue(
            all(
                event in trace_facts(raised.exception.trace)
                for event in trace_facts(
                    [
                        trace_event("fulltext", "template_html", "fail"),
                        trace_event("fulltext", "template_pdf", "fail"),
                    ]
                )
            )
        )

    def test_runner_combines_initial_trail_when_all_steps_fail(self) -> None:
        with self.assertRaises(ProviderFailure) as raised:
            run_provider_waterfall(
                [
                    WaterfallStep(
                        label="html",
                        run=lambda _state: (_ for _ in ()).throw(
                            ProviderFailure(
                                "no_result",
                                "HTML failed.",
                                trace=[
                                    trace_event("fulltext", "template_html", "fail")
                                ],
                            )
                        ),
                    )
                ],
                initial_events=[trace_event("fulltext", "template_landing", "ok")],
            )

        self.assertTrue(
            all(
                event in trace_facts(raised.exception.trace)
                for event in trace_facts(
                    [
                        trace_event("fulltext", "template_landing", "ok"),
                        trace_event("fulltext", "template_html", "fail"),
                    ]
                )
            )
        )

    def test_runner_short_circuit_failure_keeps_prior_state(self) -> None:
        with self.assertRaises(ProviderFailure) as raised:
            run_provider_waterfall(
                [
                    WaterfallStep(
                        label="html",
                        run=lambda _state: (_ for _ in ()).throw(
                            ProviderFailure(
                                "rate_limited",
                                "HTML was rate limited.",
                                retry_after_seconds=9,
                                warnings=["html warning"],
                            )
                        ),
                        failure_event=trace_event("fulltext", "template_html", "fail"),
                    ),
                    WaterfallStep(
                        label="pdf",
                        run=lambda _state: (_ for _ in ()).throw(
                            ProviderFailure("no_access", "PDF was blocked.")
                        ),
                        failure_event=trace_event("fulltext", "template_pdf", "fail"),
                        continue_codes=(),
                    ),
                ]
            )

        self.assertEqual(raised.exception.code, "no_access")
        self.assertEqual(raised.exception.retry_after_seconds, 9)
        self.assertEqual(raised.exception.warnings, ["html warning"])
        self.assertTrue(
            all(
                event in trace_facts(raised.exception.trace)
                for event in trace_facts(
                    [
                        trace_event("fulltext", "template_html", "fail"),
                        trace_event("fulltext", "template_pdf", "fail"),
                    ]
                )
            )
        )

    def test_runner_custom_final_failure_keeps_state_fields(self) -> None:
        def final_failure(_state):
            return ProviderFailure("error", "Custom final failure.")

        with self.assertRaises(ProviderFailure) as raised:
            run_provider_waterfall(
                [
                    WaterfallStep(
                        label="html",
                        run=lambda _state: (_ for _ in ()).throw(
                            ProviderFailure(
                                "rate_limited",
                                "HTML was rate limited.",
                                retry_after_seconds=11,
                                missing_env=["HTML_TOKEN"],
                                warnings=["html warning"],
                            )
                        ),
                        failure_event=trace_event("fulltext", "template_html", "fail"),
                    )
                ],
                final_failure_factory=final_failure,
            )

        self.assertEqual(raised.exception.code, "error")
        self.assertEqual(raised.exception.retry_after_seconds, 11)
        self.assertEqual(raised.exception.missing_env, ["HTML_TOKEN"])
        self.assertEqual(raised.exception.warnings, ["html warning"])
        self.assertTrue(
            all(
                event in trace_facts(raised.exception.trace)
                for event in trace_facts(
                    [trace_event("fulltext", "template_html", "fail")]
                )
            )
        )

    def test_combine_provider_failures_preserves_retry_after_and_dedupes_details(
        self,
    ) -> None:
        combined = combine_provider_failures(
            [
                (
                    "html",
                    ProviderFailure(
                        "no_result",
                        "HTML failed.",
                        warnings=["shared", "html warning"],
                        trace=[
                            trace_event("fulltext", "template_html", "fail"),
                            trace_event("fulltext", "shared", "info"),
                        ],
                    ),
                ),
                (
                    "pdf",
                    ProviderFailure(
                        "rate_limited",
                        "PDF was rate limited.",
                        retry_after_seconds=7,
                        warnings=["shared", "pdf warning"],
                        trace=[
                            trace_event("fulltext", "shared", "info"),
                            trace_event("fulltext", "template_pdf", "fail"),
                        ],
                    ),
                ),
            ]
        )

        self.assertEqual(combined.code, "no_result")
        self.assertEqual(combined.retry_after_seconds, 7)
        self.assertEqual(combined.warnings, ["shared", "html warning", "pdf warning"])
        self.assertTrue(
            all(
                event in trace_facts(combined.trace)
                for event in trace_facts(
                    [
                        trace_event("fulltext", "template_html", "fail"),
                        trace_event("fulltext", "shared", "info"),
                        trace_event("fulltext", "template_pdf", "fail"),
                    ]
                )
            )
        )

    def test_runner_skips_step_when_condition_is_false(self) -> None:
        calls: list[str] = []

        def first(_state):
            calls.append("first")
            raise ProviderFailure("no_result", "HTML failed.")

        def skipped(_state):
            calls.append("skipped")
            return _payload()

        def second(_state):
            calls.append("second")
            return _payload(markers=[trace_event("fulltext", "template_pdf", "ok")])

        payload = run_provider_waterfall(
            [
                WaterfallStep(
                    label="html",
                    run=first,
                    failure_event=trace_event("fulltext", "template_html", "fail"),
                ),
                WaterfallStep(
                    label="conditional",
                    run=skipped,
                    condition=lambda state: state.failure("html") is None,
                    failure_event=trace_event(
                        "fulltext", "template_conditional", "fail"
                    ),
                ),
                WaterfallStep(label="pdf", run=second),
            ]
        )

        self.assertEqual(calls, ["first", "second"])
        self.assertEqual(payload.content.source_url, "https://example.test/article")

    def test_runner_preserves_structured_failure_trace_on_fallback_success(
        self,
    ) -> None:
        payload = _payload()
        payload.trace = [
            trace_event(
                "fulltext",
                "template_html",
                "fail",
                code="browser_runtime_prepare_timeout",
                message="Chromium runtime preparation timed out.",
            )
        ]

        result = run_provider_waterfall(
            [
                WaterfallStep(
                    label="pdf",
                    run=lambda _state: payload,
                    success_events=(
                        trace_event("fulltext", "template_pdf_fallback", "ok"),
                    ),
                )
            ],
            initial_events=[trace_event("fulltext", "template_html", "fail")],
        )

        html_event = next(
            event
            for event in result.trace
            if event.code is not None
            and trace_event(event.stage, event.component, event.outcome)
            == trace_event("fulltext", "template_html", "fail")
        )
        self.assertEqual(html_event.code, "browser_runtime_prepare_timeout")
        self.assertEqual(html_event.message, "Chromium runtime preparation timed out.")


class _TemplateClient(ProviderClient):
    name = "template"

    def fetch_raw_fulltext(
        self, doi: str, metadata: Mapping[str, object], *, context=None
    ) -> RawFulltextPayload:
        del context
        return _payload()

    def to_article_model(
        self,
        metadata: Mapping[str, object],
        raw_payload: RawFulltextPayload,
        *,
        downloaded_assets=None,
        asset_failures=None,
        context=None,
    ):
        del context
        return article_from_markdown(
            source="template",
            metadata=metadata,
            doi=str(metadata.get("doi") or "") or None,
            markdown_text=raw_payload.content.markdown_text or "",
            warnings=list(raw_payload.warnings),
            trace=list(raw_payload.trace),
        )

    def download_related_assets(
        self,
        doi,
        metadata,
        raw_payload,
        output_dir,
        *,
        asset_profile="all",
        context=None,
    ):
        del context
        raise ProviderFailure("error", "asset backend failed")

    def asset_download_failure_warning(self, exc):
        message = exc.message if isinstance(exc, ProviderFailure) else str(exc)
        return f"custom asset warning: {message}"


class ProviderFetchResultTemplateTests(unittest.TestCase):
    def test_disallowed_assets_skip_image_archive(self) -> None:
        from unittest.mock import Mock

        from paper_fetch.providers.base import ProviderArtifacts

        client = _TemplateClient()
        client.describe_artifacts = Mock(
            return_value=ProviderArtifacts(allow_related_assets=False)
        )
        reuse = Mock()
        with tempfile.TemporaryDirectory() as tmpdir, RuntimeContext(env={}) as context:
            context.set_session_cache(("image-reuse",), reuse, copy_value=False)
            client.fetch_result(
                "10.5555/template",
                {"doi": "10.5555/template", "title": "Template Article"},
                Path(tmpdir),
                asset_profile="body",
                context=context,
            )
        reuse.prepare.assert_not_called()

    def test_base_fetch_result_returns_content_updated_by_asset_hook(self) -> None:
        final_markdown = "# Template Article\n\n## Results\n\nFinal body " * 80

        class UpdatingAssetClient(_TemplateClient):
            def download_related_assets(
                self,
                doi,
                metadata,
                raw_payload,
                output_dir,
                *,
                asset_profile="all",
                context=None,
            ):
                del doi, metadata, output_dir, asset_profile, context
                raw_payload.content = replace(
                    raw_payload.content,
                    markdown_text=final_markdown,
                    source_url="https://example.test/final",
                )
                return {"assets": [], "asset_failures": []}

        with tempfile.TemporaryDirectory() as tmpdir:
            result = UpdatingAssetClient().fetch_result(
                "10.5555/template",
                {"doi": "10.5555/template", "title": "Template Article"},
                Path(tmpdir),
                asset_profile="body",
            )

        self.assertEqual(result.content.source_url, "https://example.test/final")
        self.assertEqual(result.content.markdown_text, final_markdown)
        self.assertIn("Final body", result.article.to_ai_markdown())

    def test_base_fetch_result_reads_provider_html_with_payload_charset(self) -> None:
        from unittest.mock import Mock

        from paper_fetch.providers.oxfordacademic import OxfordAcademicClient

        for charset, sentence in (
            ("utf-8", "Automatic conversion works."),
            ("iso-8859-1", "Café conversion works."),
        ):
            with self.subTest(charset=charset):
                client = OxfordAcademicClient(None, {})
                paragraph = " ".join([sentence] * 80)
                body = (
                    '<html><body><article><h1>Auto HTML Article</h1><div class="article-body">'
                    f"<h2>Results</h2><p>{paragraph}</p></div></article></body></html>"
                ).encode(charset)
                raw = RawFulltextPayload(
                    provider=client.name,
                    content=ProviderContent(
                        route_kind="html",
                        route_name="direct_html",
                        source_url="https://academic.oup.com/article",
                        content_type=f"text/html; charset={charset}",
                        body=body,
                        markdown_text="Obsolete preview"
                        if charset == "utf-8"
                        else None,
                    ),
                )
                client.fetch_raw_fulltext = Mock(return_value=raw)
                result = client.fetch_result(
                    "10.1093/template",
                    {"doi": "10.1093/template", "title": "Auto HTML Article"},
                    None,
                )

                self.assertEqual(result.content.body, body)
                (section,) = result.content.body_sections
                self.assertEqual(
                    (section.heading, section.text), ("Results", paragraph)
                )
                self.assertEqual(
                    result.content.source_inputs.sources.roots["primary"].p.text,
                    paragraph,
                )
                self.assertTrue(section.segments)
                self.assertIn(paragraph, result.content.markdown_text)
                reading = result.article.to_ai_markdown()
                self.assertIn(paragraph, reading)
                self.assertNotIn("Obsolete preview", reading)

    def test_unimplemented_html_provider_keeps_only_the_original_source(self) -> None:
        client = ProviderClient()
        body = b"<article><p>Source text</p></article>"
        raw = RawFulltextPayload(
            provider=client.name,
            content=ProviderContent(
                route_kind="html",
                source_url="https://example.test/article",
                content_type="text/html",
                body=body,
                markdown_text="Obsolete preview",
                diagnostics={"extraction": {"references": ["old"]}},
            ),
        )
        with RuntimeContext() as context:
            for _ in range(2):
                client.ensure_html_markdown(raw, {}, context=context)
        self.assertEqual(raw.content.body, body)
        self.assertIsNone(raw.content.body_sections)
        self.assertIsNone(raw.content.markdown_text)
        self.assertNotIn("extraction", raw.content.diagnostics)
        self.assertEqual(len(raw.warnings), 1)
        self.assertIn("HTML extraction is not available", raw.warnings[0])

    def test_runtime_parse_cache_returns_copies_for_mutable_payloads(self) -> None:
        context = RuntimeContext(env={})
        key = context.build_parse_cache_key(
            provider="template",
            role="html_payload",
            source="https://example.test/article",
            body="<article>body</article>",
            parser="BeautifulSoup:html.parser",
        )
        cached = context.get_or_set_parse_cache(
            key,
            lambda: {"authors": ["Alice Example"]},
        )
        cached["authors"].append("Mutation")

        self.assertEqual(
            context.get_or_set_parse_cache(
                key,
                lambda: self.fail("cached parse factory should not run"),
            ),
            {"authors": ["Alice Example"]},
        )

    def test_base_fetch_result_uses_asset_failure_warning_hook(self) -> None:
        client = _TemplateClient()
        with tempfile.TemporaryDirectory() as tmpdir:
            result = client.fetch_result(
                "10.5555/template",
                {"doi": "10.5555/template", "title": "Template Article"},
                Path(tmpdir),
                asset_profile="all",
            )

        self.assertIn("custom asset warning: asset backend failed", result.warnings)
        self.assertIn(
            trace_facts(trace_event("download", "template_assets_failed", "info")),
            trace_facts(
                [
                    trace_event(event.stage, event.component, event.outcome)
                    for event in result.trace
                    if trace_event(event.stage, event.component, event.outcome)
                ]
            ),
        )

    def test_base_fetch_result_passes_same_runtime_context_to_all_provider_hooks(
        self,
    ) -> None:
        seen: list[object] = []

        class ContextRecordingClient(_TemplateClient):
            def fetch_raw_fulltext(self, doi, metadata, *, context=None):
                seen.append(context)
                return super().fetch_raw_fulltext(doi, metadata, context=context)

            def download_related_assets(
                self,
                doi,
                metadata,
                raw_payload,
                output_dir,
                *,
                asset_profile="all",
                context=None,
            ):
                seen.append(context)
                return {"assets": [], "asset_failures": []}

            def to_article_model(
                self,
                metadata,
                raw_payload,
                *,
                downloaded_assets=None,
                asset_failures=None,
                context=None,
            ):
                seen.append(context)
                return super().to_article_model(
                    metadata,
                    raw_payload,
                    downloaded_assets=downloaded_assets,
                    asset_failures=asset_failures,
                    context=context,
                )

        runtime_context = RuntimeContext(env={})
        with tempfile.TemporaryDirectory() as tmpdir:
            ContextRecordingClient().fetch_result(
                "10.5555/template",
                {"doi": "10.5555/template", "title": "Template Article"},
                Path(tmpdir),
                asset_profile="all",
                context=runtime_context,
            )

        self.assertEqual(seen, [runtime_context, runtime_context, runtime_context])

    def test_base_fetch_result_uses_artifact_store_download_dir_when_supplied(
        self,
    ) -> None:
        client = _TemplateClient()
        output_dirs: list[Path | None] = []

        def fake_download_related_assets(
            doi, metadata, raw_payload, output_dir, *, asset_profile="all", context=None
        ):
            del context
            output_dirs.append(output_dir)
            return {"assets": [], "asset_failures": []}

        client.download_related_assets = fake_download_related_assets
        with (
            tempfile.TemporaryDirectory() as legacy_tmpdir,
            tempfile.TemporaryDirectory() as artifact_tmpdir,
        ):
            artifact_dir = Path(artifact_tmpdir)
            result = client.fetch_result(
                "10.5555/template",
                {"doi": "10.5555/template", "title": "Template Article"},
                Path(legacy_tmpdir),
                asset_profile="all",
                artifact_store=ArtifactStore.from_download_dir(artifact_dir),
            )

        self.assertEqual(output_dirs, [artifact_dir])
        self.assertEqual(result.provider, "template")


def test_html_conversion_attempt_is_bound_to_content(monkeypatch):
    from unittest.mock import Mock

    from paper_fetch.providers.oxfordacademic import OxfordAcademicClient
    from paper_fetch.providers.wiley import WileyClient

    for client in (WileyClient(None, {}), OxfordAcademicClient(None, {})):
        convert = Mock(side_effect=[ValueError("invalid"), ("", {})])
        monkeypatch.setattr(client, "html_to_markdown", convert)
        raw = _payload()
        raw.content = replace(
            raw.content,
            markdown_text=None,
            route_kind="html",
            content_type="text/html; charset=iso-8859-1",
            body=b"Caf\xe9",
        )
        client.to_article_model({}, raw)
        client.ensure_html_markdown(raw, {}, context=RuntimeContext())
        assert convert.call_count == 1
        assert convert.call_args.args[0] == "Café"
        raw.content = replace(raw.content, body=b"new")
        client.to_article_model({}, raw)
        client.to_article_model({}, raw)
        assert convert.call_count == 2


def test_html_conversion_propagates_confirmed_paywall(monkeypatch):
    from unittest.mock import Mock

    import pytest

    from paper_fetch.providers.wiley import WileyClient
    from paper_fetch.quality.access_boundary import CONFIRMED_PAYWALL, paywall_failure

    client = WileyClient(None, {})
    failure = paywall_failure({CONFIRMED_PAYWALL: {"confirmed": True}})
    monkeypatch.setattr(client, "html_to_markdown", Mock(side_effect=failure))
    raw = _payload()
    raw.content = replace(
        raw.content,
        route_kind="html",
        content_type="text/html",
        body=b"<article>Paywall</article>",
        markdown_text=None,
    )
    with pytest.raises(ProviderFailure) as caught:
        client.to_article_model({}, raw)
    assert caught.value is failure
