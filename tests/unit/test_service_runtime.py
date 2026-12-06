from __future__ import annotations

from unittest import mock

from paper_fetch.providers.base import ProviderContent
from paper_fetch.providers.protocols import FulltextProvider
from paper_fetch.tracing import trace_event
from tests.support._service_support import *
from tests.support.trace import trace_facts

# ruff: noqa: F403,F405


class ServiceRuntimeTests(unittest.TestCase):
    def test_probe_then_fetch_reuses_crossref_metadata_in_same_runtime_context(
        self,
    ) -> None:
        resolved = paper_fetch.ResolvedQuery(
            query="10.1126/science.cache",
            query_kind="doi",
            doi="10.1126/science.cache",
            landing_url="https://www.science.org/doi/full/10.1126/science.cache",
            provider_hint="science",
            confidence=1.0,
        )
        crossref = FixtureProvider(
            metadata={
                "provider": "crossref",
                "official_provider": False,
                "doi": resolved.doi,
                "title": "Cached Crossref Article",
                "publisher": "American Association for the Advancement of Science",
                "landing_page_url": resolved.landing_url,
                "license_urls": ["https://license.example/science-cache"],
                "fulltext_links": [],
                "references": [],
            }
        )
        crossref_calls = {"count": 0}
        original_fetch_metadata = crossref.fetch_metadata

        def counted_fetch_metadata(query):
            crossref_calls["count"] += 1
            return original_fetch_metadata(query)

        crossref.fetch_metadata = counted_fetch_metadata
        original_resolve = paper_fetch.resolve_paper
        try:
            paper_fetch.resolve_paper = lambda *args, **kwargs: resolved
            context = RuntimeContext(
                env={},
                transport=FixtureHtmlTransport(
                    {resolved.landing_url: {"body": b"<html><body /></html>"}}
                ),
                clients={
                    "crossref": crossref,
                    "science": FixtureProvider(
                        raw_payload=_typed_payload(
                            provider="science",
                            source_url=resolved.landing_url,
                            content_type="text/html",
                            body=b"<html></html>",
                            route_kind="html",
                            markdown_text="# Example Article\n\n## Results\n\n"
                            + ("Body text " * 80),
                            events=[trace_event("fulltext", "science_html", "ok")],
                        ),
                        article=sample_article(),
                    ),
                },
            )

            probe = _probe_has_fulltext(resolved.query, context=context)
            envelope = _fetch_paper(
                resolved.query,
                modes={"article"},
                strategy=paper_fetch.FetchStrategy(asset_profile="none"),
                context=context,
            )
        finally:
            paper_fetch.resolve_paper = original_resolve

        self.assertEqual(probe.evidence, ["crossref_license"])
        self.assertIsNotNone(envelope.article)
        self.assertEqual(crossref_calls["count"], 1)

    def test_landing_citation_pdf_probe_is_reused_by_fetch_metadata_links(self) -> None:
        landing_url = "https://example.test/article"
        resolved = paper_fetch.ResolvedQuery(
            query=landing_url,
            query_kind="url",
            doi="10.1126/science.landing",
            landing_url=landing_url,
            provider_hint="science",
            confidence=1.0,
        )
        captured_metadata: list[dict[str, object]] = []
        original_resolve = paper_fetch.resolve_paper
        try:
            paper_fetch.resolve_paper = lambda *args, **kwargs: resolved
            context = RuntimeContext(
                env={"PAPER_FETCH_SKILL_USER_AGENT": "unit-test"},
                transport=FixtureHtmlTransport(
                    {
                        landing_url: {
                            "body": (
                                b"<html><head>"
                                b"<meta name='citation_title' content='Landing Cache Article' />"
                                b"<meta name='citation_pdf_url' content='/article.pdf' />"
                                b"</head><body></body></html>"
                            )
                        }
                    }
                ),
                clients={
                    "science": FixtureProvider(
                        raw_payload=_typed_payload(
                            provider="science",
                            source_url=landing_url,
                            content_type="text/html",
                            body=b"<html></html>",
                            route_kind="html",
                            markdown_text="# Example Article\n\n## Results\n\n"
                            + ("Body text " * 80),
                            events=[trace_event("fulltext", "science_html", "ok")],
                        ),
                        article_factory=lambda metadata, raw_payload, **kwargs: (
                            captured_metadata.append(dict(metadata))
                            or sample_article(doi=resolved.doi)
                        ),
                    )
                },
            )

            probe = _probe_has_fulltext(landing_url, context=context)
            envelope = _fetch_paper(
                landing_url,
                modes={"article"},
                strategy=paper_fetch.FetchStrategy(asset_profile="none"),
                context=context,
            )
        finally:
            paper_fetch.resolve_paper = original_resolve

        self.assertEqual(probe.evidence, ["landing_page_citation_pdf_url"])
        self.assertIsNotNone(envelope.article)
        links = captured_metadata[0]["fulltext_links"]
        self.assertIn(
            {
                "url": "https://example.test/article.pdf",
                "content_type": "application/pdf",
                "content_version": None,
                "intended_application": "full_text",
            },
            links,
        )

    def test_session_cache_does_not_cross_runtime_contexts_or_contextless_calls(
        self,
    ) -> None:
        resolved = paper_fetch.ResolvedQuery(
            query="10.1126/science.cache-isolated",
            query_kind="doi",
            doi="10.1126/science.cache-isolated",
            landing_url="https://www.science.org/doi/full/10.1126/science.cache-isolated",
            provider_hint="science",
            confidence=1.0,
        )

        def counting_crossref(counter: dict[str, int]) -> FixtureProvider:
            provider = FixtureProvider(
                metadata={
                    "provider": "crossref",
                    "official_provider": False,
                    "doi": resolved.doi,
                    "title": "Isolated Crossref Article",
                    "publisher": "American Association for the Advancement of Science",
                    "landing_page_url": resolved.landing_url,
                    "license_urls": ["https://license.example/science-cache-isolated"],
                    "fulltext_links": [],
                    "references": [],
                }
            )
            original_fetch_metadata = provider.fetch_metadata

            def counted_fetch_metadata(query):
                counter["count"] += 1
                return original_fetch_metadata(query)

            provider.fetch_metadata = counted_fetch_metadata
            return provider

        original_resolve = paper_fetch.resolve_paper
        try:
            paper_fetch.resolve_paper = lambda *args, **kwargs: resolved
            different_context_counter = {"count": 0}
            first_context = RuntimeContext(
                env={},
                transport=FixtureHtmlTransport(
                    {resolved.landing_url: {"body": b"<html><body /></html>"}}
                ),
                clients={"crossref": counting_crossref(different_context_counter)},
            )
            second_context = RuntimeContext(
                env={},
                transport=FixtureHtmlTransport(
                    {resolved.landing_url: {"body": b"<html><body /></html>"}}
                ),
                clients={"crossref": counting_crossref(different_context_counter)},
            )

            _probe_has_fulltext(resolved.query, context=first_context)
            _probe_has_fulltext(resolved.query, context=second_context)

            contextless_counter = {"count": 0}
            _probe_has_fulltext(
                resolved.query,
                context=RuntimeContext(
                    transport=FixtureHtmlTransport(
                        {resolved.landing_url: {"body": b"<html><body /></html>"}}
                    ),
                    clients={"crossref": counting_crossref(contextless_counter)},
                ),
            )
            _probe_has_fulltext(
                resolved.query,
                context=RuntimeContext(
                    transport=FixtureHtmlTransport(
                        {resolved.landing_url: {"body": b"<html><body /></html>"}}
                    ),
                    clients={"crossref": counting_crossref(contextless_counter)},
                ),
            )
        finally:
            paper_fetch.resolve_paper = original_resolve

        self.assertEqual(different_context_counter["count"], 2)
        self.assertEqual(contextless_counter["count"], 2)

    def test_fetch_paper_uses_runtime_context_dependencies(
        self,
    ) -> None:
        resolved = paper_fetch.ResolvedQuery(
            query="10.1126/science.context",
            query_kind="doi",
            doi="10.1126/science.context",
            landing_url="https://www.science.org/doi/full/10.1126/science.context",
            provider_hint="science",
            confidence=1.0,
        )
        captured: dict[str, object] = {}
        asset_output_dirs: list[Path | None] = []
        runtime_transport = HttpTransport()
        runtime_env = {"CROSSREF_MAILTO": "runtime@example.test"}
        original_resolve = paper_fetch.resolve_paper
        try:
            paper_fetch.resolve_paper = lambda query, *, context=None: (
                captured.update({"transport": context.transport, "env": context.env})
                or resolved
            )
            with tempfile.TemporaryDirectory() as tmpdir:
                context = RuntimeContext(
                    env=runtime_env,
                    transport=runtime_transport,
                    clients={
                        "science": FixtureProvider(
                            raw_payload=_typed_payload(
                                provider="science",
                                source_url=resolved.landing_url,
                                content_type="text/html",
                                body=b"<html></html>",
                                route_kind="html",
                                markdown_text="# Example Article\n\n## Results\n\n"
                                + ("Body text " * 80),
                                events=[trace_event("fulltext", "science_html", "ok")],
                            ),
                            article=sample_article(doi=resolved.doi),
                            related_asset_factory=lambda _doi, _metadata, _payload, output_dir, **_kwargs: (
                                asset_output_dirs.append(output_dir)
                                or {"assets": [], "asset_failures": []}
                            ),
                        )
                    },
                    download_dir=Path(tmpdir),
                )

                envelope = _fetch_paper(
                    resolved.query,
                    modes={"article"},
                    strategy=paper_fetch.FetchStrategy(asset_profile="body"),
                    context=context,
                )
        finally:
            paper_fetch.resolve_paper = original_resolve

        self.assertIsNotNone(envelope.article)
        self.assertIs(captured["transport"], runtime_transport)
        self.assertEqual(captured["env"], runtime_env)
        self.assertEqual(asset_output_dirs, [context.download_dir])

    def test_provider_fetch_result_passes_artifact_store_to_fulltext_provider(
        self,
    ) -> None:
        provider = mock.Mock(spec=FulltextProvider)
        provider.name = "recording"
        provider.fetch_result.return_value = ProviderFetchResult(
            provider="recording", article=sample_article()
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            artifact_store = ArtifactStore.from_download_dir(Path(tmpdir))
            context = RuntimeContext(env={}, download_dir=Path(tmpdir))
            _provider_fetch_result(
                provider,
                doi="10.1000/recording",
                metadata={"title": "Recording"},
                artifact_store=artifact_store,
                asset_profile="body",
                context=context,
            )

        args, kwargs = provider.fetch_result.call_args
        self.assertEqual(args[2], artifact_store.download_dir)
        self.assertIs(kwargs["artifact_store"], artifact_store)
        self.assertIs(kwargs["context"], context)

    def test_artifact_store_uses_payload_merged_metadata_for_pdf_payload_filename(
        self,
    ) -> None:
        pdf_content = ProviderContent(
            route_kind="pdf_fallback",
            source_url="https://arxiv.org/pdf/2510.02576",
            content_type="application/pdf",
            body=fulltext_pdf_bytes(),
            merged_metadata={
                "doi": "10.48550/arxiv.2510.02576",
                "title": "Deep learning for flash drought forecasting and interpretation",
                "authors": [
                    "Qian Zhao",
                    "Xuwei Tan",
                    "Xueru Zhang",
                    "Pierre Gentine",
                    "Yanlan Liu",
                ],
                "publication_dates": [
                    {"kind": "unspecified", "value": "2025-10-02", "source": "test"}
                ],
            },
            needs_local_copy=True,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            store = ArtifactStore.from_download_dir(
                Path(tmpdir), artifact_mode="markdown-assets"
            )
            saved_warnings, saved_trail = store.save_provider_payload(
                "arxiv",
                content=pdf_content,
                doi="10.48550/arxiv.2510.02576",
                metadata={
                    "doi": "10.48550/arxiv.2510.02576",
                    "journal_title": "arXiv",
                },
            )
            saved_paths = list(Path(tmpdir).iterdir())

        self.assertEqual(
            trace_facts(saved_trail),
            trace_facts([trace_event("download", "arxiv", "saved")]),
        )
        self.assertTrue(
            any(
                "arXiv official full text was downloaded as PDF/binary to" in item
                for item in saved_warnings
            )
        )
        self.assertEqual(
            [path.name for path in saved_paths],
            [
                "Zhao_et_al_2025_Deep_learning_for_flash_drought_forecasting_and_interpretation.pdf"
            ],
        )

    def test_artifact_store_none_skips_provider_payload_and_assets(self) -> None:
        pdf_content = ProviderContent(
            route_kind="pdf_fallback",
            source_url="https://example.test/article.pdf",
            content_type="application/pdf",
            body=fulltext_pdf_bytes(),
            needs_local_copy=True,
        )
        warnings: list[str] = []
        events: list[str] = []

        with tempfile.TemporaryDirectory() as tmpdir:
            store = ArtifactStore.from_download_dir(Path(tmpdir), artifact_mode="none")
            saved_warnings, saved_trail = store.save_provider_payload(
                "wiley",
                content=pdf_content,
                doi="10.1111/example",
                metadata={"title": "Example Article"},
            )
            store.apply_provider_artifacts(
                provider_name="wiley",
                artifacts=ProviderArtifacts(
                    assets=[
                        {
                            "path": str(Path(tmpdir) / "asset.png"),
                            "download_tier": "full_size",
                        }
                    ]
                ),
                asset_profile="body",
                warnings=warnings,
                events=events,
            )
            saved_paths = list(Path(tmpdir).glob("*"))

        self.assertEqual(saved_warnings, [])
        self.assertEqual(saved_trail, [])
        self.assertEqual(warnings, [])
        self.assertEqual(events, [])
        self.assertEqual(saved_paths, [])
