from __future__ import annotations

import unittest
import urllib.parse
from dataclasses import fields, replace

from paper_fetch.provider_catalog import PROVIDER_CATALOG
from paper_fetch.providers import (
    _ams_assets,
    _ams_dom,
    _ams_markdown,
    _pnas_html,
    _science_html,
)
from paper_fetch.providers._atypon_browser_workflow_profiles import (
    ATYPON_BROWSER_WORKFLOW_PROVIDER_NAMES,
    publisher_profile,
)
from paper_fetch.providers._pdf_candidates import (
    extract_pdf_candidate_urls_from_html,
    extract_pdf_url_from_crossref,
)
from paper_fetch.providers._registry import provider_bundle
from paper_fetch.providers.acs import AcsClient
from paper_fetch.providers.aip import AipClient
from paper_fetch.providers.ams import AmsClient
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.browser_workflow.client import BrowserWorkflowClient
from paper_fetch.providers.browser_workflow.profile import ProviderBrowserProfile
from paper_fetch.providers.browser_workflow.shared import (
    build_browser_workflow_html_candidates,
    build_browser_workflow_pdf_candidates,
    preferred_html_candidate_from_landing_page,
)
from paper_fetch.providers.mdpi import MdpiClient
from paper_fetch.providers.pnas import PnasClient
from paper_fetch.providers.science import ScienceClient
from paper_fetch.providers.wiley import WileyClient
from paper_fetch.quality.html_profiles import site_rule_for_publisher
from paper_fetch.tracing import trace_event
from tests.provider_benchmark_samples import provider_benchmark_sample

SCIENCE_SAMPLE = provider_benchmark_sample("science")
WILEY_SAMPLE = provider_benchmark_sample("wiley")
PNAS_SAMPLE = provider_benchmark_sample("pnas")
ACS_SAMPLE = provider_benchmark_sample("acs")
AIP_SAMPLE = provider_benchmark_sample("aip")


class AtyponBrowserWorkflowCandidateTests(unittest.TestCase):
    def test_shared_doi_path_builder_quotes_reserved_suffix_characters(self) -> None:
        doi = "10.1000/path?query#fragment%escape"
        for provider in ("acs", "aip", "wiley", "science", "pnas"):
            with self.subTest(provider=provider):
                candidates = [
                    *build_browser_workflow_html_candidates(
                        PROVIDER_CATALOG[provider], doi, None
                    ),
                    *build_browser_workflow_pdf_candidates(
                        PROVIDER_CATALOG[provider], doi, None
                    ),
                ]
                self.assertTrue(candidates)
                for candidate in candidates:
                    parsed = urllib.parse.urlsplit(candidate)
                    self.assertIn(parsed.query, {"", "download=true"})
                    self.assertEqual(parsed.fragment, "")
                    self.assertNotIn("query", parsed.query)
                    self.assertNotIn("fragment", parsed.query)
                    self.assertNotIn("escape", parsed.query)
                    self.assertIn("%3F", parsed.path)
                    self.assertIn("%23", parsed.path)
                    self.assertIn("%25", parsed.path)

    def test_atypon_profile_scope_is_catalog_aligned(self) -> None:
        self.assertEqual(
            ATYPON_BROWSER_WORKFLOW_PROVIDER_NAMES,
            (
                "science",
                "pnas",
                "elsevier",
                "wiley",
                "ams",
                "acs",
                "iop",
                "aip",
                "tandf",
            ),
        )
        self.assertTrue(
            set(ATYPON_BROWSER_WORKFLOW_PROVIDER_NAMES) <= set(PROVIDER_CATALOG)
        )

    def test_all_browser_profiles_use_the_catalog_spec(self) -> None:
        for name in (
            *ATYPON_BROWSER_WORKFLOW_PROVIDER_NAMES,
            "mdpi",
            "annualreviews",
            "royalsocietypublishing",
            "rsc",
            "essoar",
        ):
            with self.subTest(provider=name):
                client = provider_bundle(name).client_factory(None, {})
                self.assertIs(client.require_profile().catalog, PROVIDER_CATALOG[name])

    def test_atypon_profiles_register_provider_owned_callbacks(self) -> None:
        for name in ATYPON_BROWSER_WORKFLOW_PROVIDER_NAMES:
            with self.subTest(provider=name):
                profile = publisher_profile(name)
                if name == "elsevier":
                    from paper_fetch.providers.browser_workflow import mathjax

                    self.assertIs(
                        profile.prepare_browser_page,
                        mathjax.prepare_browser_page,
                    )
                    continue
                self.assertIsNotNone(profile.extract_source_markdown)
                if name == "iop":
                    from paper_fetch.providers import _iop_html, iop

                    self.assertIs(
                        iop.IOP_BROWSER_PROFILE.scoped_asset_extractor,
                        _iop_html.extract_scoped_html_assets,
                    )
                else:
                    self.assertIsNotNone(profile.scoped_asset_extractor)

        self.assertIsNotNone(publisher_profile("science").extract_source_markdown)
        self.assertIsNone(publisher_profile("springer").scoped_asset_extractor)
        ams_profile = publisher_profile("ams")
        self.assertIs(
            ams_profile.refine_selected_container,
            _ams_dom.refine_selected_container,
        )
        self.assertIs(
            ams_profile.extract_source_markdown,
            _ams_markdown.extract_source_markdown,
        )
        self.assertIs(
            ams_profile.scoped_asset_extractor,
            _ams_assets.scoped_asset_extractor,
        )

    def test_pnas_and_science_profiles_keep_module_owned_asset_callbacks(self) -> None:
        pnas_profile = publisher_profile("pnas")
        science_profile = publisher_profile("science")

        self.assertIs(
            pnas_profile.extract_asset_html_scopes,
            _pnas_html.extract_asset_html_scopes,
        )
        self.assertIs(
            science_profile.extract_asset_html_scopes,
            _science_html.extract_asset_html_scopes,
        )
        self.assertIs(
            pnas_profile.scoped_asset_extractor,
            _pnas_html.scoped_asset_extractor,
        )
        self.assertIs(
            science_profile.scoped_asset_extractor,
            _science_html.scoped_asset_extractor,
        )
        self.assertIsNot(
            pnas_profile.extract_asset_html_scopes,
            science_profile.extract_asset_html_scopes,
        )
        self.assertIsNot(
            pnas_profile.scoped_asset_extractor,
            science_profile.scoped_asset_extractor,
        )

    def test_site_rule_merges_default_and_publisher_overrides(self) -> None:
        cases = {
            "science": {
                "candidate_selectors": {
                    ".article__fulltext",
                    "[itemprop='articleBody']",
                },
                "remove_selectors": {".article-header__access", ".cookie-banner"},
                "drop_keywords": {"advert", "rightslink"},
                "drop_text": {"Permissions", "Check for updates"},
            },
            "pnas": {
                "candidate_selectors": {".core-container", "[itemprop='articleBody']"},
                "remove_selectors": {".article__reference-links", ".cookie-banner"},
                "drop_keywords": {"tab-nav", "rightslink"},
                "drop_text": {"Check for updates"},
            },
            "wiley": {
                "candidate_selectors": {
                    ".article-section__content",
                    "[itemprop='articleBody']",
                },
                "remove_selectors": {".publicationHistory", ".cookie-banner"},
                "drop_keywords": {"access-widget", "rightslink"},
                "drop_text": {"Recommended articles", "Check for updates"},
            },
            "ams": {
                "candidate_selectors": {".NLM_body", "[itemprop='articleBody']"},
                "remove_selectors": {".article-tools", ".cookie-banner"},
                "drop_keywords": {"download", "rightslink"},
                "drop_text": {"Check for updates"},
            },
            "acs": {
                "candidate_selectors": {".article_content", "[itemprop='articleBody']"},
                "remove_selectors": {".articleMetrics", ".cookie-banner"},
                "drop_keywords": {"article-metrics", "rightslink"},
                "drop_text": {"Download Citation", "Check for updates"},
            },
            "aip": {
                "candidate_selectors": {
                    "#itemFullTextId",
                    ".widget-ArticleFulltext",
                    "[itemprop='articleBody']",
                },
                "remove_selectors": {
                    ".article-metrics",
                    ".rightsLink",
                    ".citationTools",
                    ".cookie-banner",
                },
                "drop_keywords": {"rightslink"},
                "drop_text": {"Check for updates"},
            },
        }

        for publisher, expectations in cases.items():
            with self.subTest(publisher=publisher):
                rule = site_rule_for_publisher(publisher)
                self.assertEqual(
                    len(rule["candidate_selectors"]),
                    len(set(rule["candidate_selectors"])),
                )
                self.assertEqual(
                    len(rule["remove_selectors"]),
                    len(set(rule["remove_selectors"])),
                )
                for key, values in expectations.items():
                    for value in values:
                        self.assertIn(value, rule[key])

    def test_candidate_builders_match_expected_priority(self) -> None:
        self.assertEqual(
            ScienceClient(None, {}).html_candidates(SCIENCE_SAMPLE.doi, {})[:2],
            [
                f"https://www.science.org/doi/full/{SCIENCE_SAMPLE.doi}",
                f"https://www.science.org/doi/{SCIENCE_SAMPLE.doi}",
            ],
        )
        self.assertEqual(
            ScienceClient(None, {}).pdf_candidates(SCIENCE_SAMPLE.doi, {})[:3],
            [
                f"https://www.science.org/doi/epdf/{SCIENCE_SAMPLE.doi}",
                f"https://www.science.org/doi/pdf/{SCIENCE_SAMPLE.doi}",
                f"https://www.science.org/doi/pdf/{SCIENCE_SAMPLE.doi}?download=true",
            ],
        )
        self.assertEqual(
            PnasClient(None, {}).html_candidates(PNAS_SAMPLE.doi, {})[:2],
            [
                f"https://www.pnas.org/doi/full/{PNAS_SAMPLE.doi}",
                f"https://www.pnas.org/doi/{PNAS_SAMPLE.doi}",
            ],
        )
        self.assertEqual(
            PnasClient(None, {}).pdf_candidates(PNAS_SAMPLE.doi, {})[:3],
            [
                f"https://www.pnas.org/doi/epdf/{PNAS_SAMPLE.doi}",
                f"https://www.pnas.org/doi/pdf/{PNAS_SAMPLE.doi}?download=true",
                f"https://www.pnas.org/doi/pdf/{PNAS_SAMPLE.doi}",
            ],
        )

    def test_pnas_and_mdpi_use_headless_fulltext_readiness_selectors(self) -> None:
        pnas_readiness = PnasClient(None, {}).require_profile().html_readiness
        self.assertIsNotNone(pnas_readiness)
        assert pnas_readiness is not None
        self.assertTrue(pnas_readiness.wait_for_article_body)
        self.assertIsNone(pnas_readiness.selector)
        mdpi_readiness = MdpiClient(None, {}).require_profile().html_readiness
        self.assertIsNotNone(mdpi_readiness)
        assert mdpi_readiness is not None
        self.assertTrue(mdpi_readiness.wait_for_article_body)
        self.assertIsNone(mdpi_readiness.selector)
        self.assertEqual(
            WileyClient(None, {}).pdf_candidates(WILEY_SAMPLE.doi, {})[:4],
            [
                f"https://onlinelibrary.wiley.com/doi/epdf/{WILEY_SAMPLE.doi}",
                f"https://onlinelibrary.wiley.com/doi/pdf/{WILEY_SAMPLE.doi}",
                f"https://onlinelibrary.wiley.com/doi/pdfdirect/{WILEY_SAMPLE.doi}",
                f"https://onlinelibrary.wiley.com/wol1/doi/{WILEY_SAMPLE.doi}/fullpdf",
            ],
        )
        ams_doi = "10.1175/jcli-d-23-0738.1"
        ams_landing = (
            "https://journals.ametsoc.org/view/journals/clim/37/24/JCLI-D-23-0738.1.xml"
        )
        self.assertEqual(
            AmsClient(None, {}).html_candidates(
                ams_doi, {"landing_page_url": ams_landing}
            ),
            [ams_landing],
        )
        self.assertEqual(AmsClient(None, {}).pdf_candidates(ams_doi, {}), [])
        self.assertEqual(
            AcsClient(None, {}).html_candidates(ACS_SAMPLE.doi, {})[:2],
            [
                f"https://pubs.acs.org/doi/full/{ACS_SAMPLE.doi}",
                f"https://pubs.acs.org/doi/{ACS_SAMPLE.doi}",
            ],
        )
        self.assertEqual(
            AcsClient(None, {}).pdf_candidates(ACS_SAMPLE.doi, {})[:3],
            [
                f"https://pubs.acs.org/doi/epdf/{ACS_SAMPLE.doi}",
                f"https://pubs.acs.org/doi/pdf/{ACS_SAMPLE.doi}",
                f"https://pubs.acs.org/doi/pdf/{ACS_SAMPLE.doi}?download=true",
            ],
        )
        self.assertEqual(
            AipClient(None, {}).html_candidates(AIP_SAMPLE.doi, {})[:2],
            [
                f"https://pubs.aip.org/doi/full/{AIP_SAMPLE.doi}",
                f"https://pubs.aip.org/doi/{AIP_SAMPLE.doi}",
            ],
        )
        self.assertEqual(
            AipClient(None, {}).pdf_candidates(AIP_SAMPLE.doi, {})[:2],
            [
                f"https://pubs.aip.org/doi/epdf/{AIP_SAMPLE.doi}",
                f"https://pubs.aip.org/doi/pdf/{AIP_SAMPLE.doi}",
            ],
        )

    def test_provider_profiles_match_candidate_builder_priority(self) -> None:
        crossref_pdf_url = (
            f"http://onlinelibrary.wiley.com/wol1/doi/{WILEY_SAMPLE.doi}/fullpdf"
        )
        cases = (
            ("science", ScienceClient(None, {}), SCIENCE_SAMPLE.doi, None),
            ("pnas", PnasClient(None, {}), PNAS_SAMPLE.doi, None),
            ("wiley", WileyClient(None, {}), WILEY_SAMPLE.doi, crossref_pdf_url),
            ("acs", AcsClient(None, {}), ACS_SAMPLE.doi, None),
            ("aip", AipClient(None, {}), AIP_SAMPLE.doi, None),
        )

        for provider, client, doi, pdf_url in cases:
            with self.subTest(provider=provider):
                metadata = {
                    "doi": doi,
                    "fulltext_links": (
                        [{"url": pdf_url, "content_type": "unspecified"}]
                        if pdf_url
                        else []
                    ),
                }
                self.assertEqual(client.profile.catalog.name, provider)
                catalog = PROVIDER_CATALOG[provider]
                expected_html_candidates = build_browser_workflow_html_candidates(
                    catalog, doi, None
                )
                if provider == "pnas":
                    expected_html_candidates = [
                        f"https://www.pnas.org/doi/full/{doi}",
                        f"https://www.pnas.org/doi/{doi}",
                        f"https://doi.org/{doi}",
                    ]
                self.assertEqual(
                    client.html_candidates(doi, metadata), expected_html_candidates
                )
                self.assertEqual(
                    client.pdf_candidates(doi, metadata),
                    build_browser_workflow_pdf_candidates(catalog, doi, pdf_url),
                )

    def test_ams_client_uses_explicit_pdf_candidates_without_atypon_default_pdf_paths(
        self,
    ) -> None:
        doi = "10.1175/jcli-d-23-0738.1"
        landing_url = (
            "https://journals.ametsoc.org/view/journals/clim/37/24/JCLI-D-23-0738.1.xml"
        )
        crossref_pdf_url = "https://journals.ametsoc.org/downloadpdf/journals/clim/37/24/JCLI-D-23-0738.1.xml"
        client = AmsClient(None, {})

        self.assertEqual(
            client.html_candidates(doi, {"doi": doi, "landing_page_url": landing_url}),
            [landing_url],
        )
        self.assertEqual(
            client.pdf_candidates(
                doi,
                {
                    "doi": doi,
                    "landing_page_url": landing_url,
                    "fulltext_links": [
                        {"url": crossref_pdf_url, "content_type": "text/html"}
                    ],
                },
            ),
            [
                crossref_pdf_url,
                "https://journals.ametsoc.org/downloadpdf/journals/clim/37/24/JCLI-D-23-0738.1.pdf",
                "https://journals.ametsoc.org/downloadpdf/view/journals/clim/37/24/JCLI-D-23-0738.1.xml",
                "https://journals.ametsoc.org/downloadpdf/view/journals/clim/37/24/JCLI-D-23-0738.1.pdf",
            ],
        )

    def test_extract_pdf_url_from_crossref_recognizes_wiley_fullpdf_links(self) -> None:
        crossref_pdf_url = extract_pdf_url_from_crossref(
            {
                "fulltext_links": [
                    {
                        "url": f"http://onlinelibrary.wiley.com/wol1/doi/{WILEY_SAMPLE.doi}/fullpdf",
                        "content_type": "unspecified",
                    }
                ]
            }
        )

        self.assertEqual(
            crossref_pdf_url,
            f"http://onlinelibrary.wiley.com/wol1/doi/{WILEY_SAMPLE.doi}/fullpdf",
        )
        self.assertEqual(
            WileyClient(None, {}).pdf_candidates(
                WILEY_SAMPLE.doi,
                {
                    "fulltext_links": [
                        {"url": crossref_pdf_url, "content_type": "unspecified"}
                    ]
                },
            )[:5],
            [
                f"https://onlinelibrary.wiley.com/doi/epdf/{WILEY_SAMPLE.doi}",
                f"http://onlinelibrary.wiley.com/wol1/doi/{WILEY_SAMPLE.doi}/fullpdf",
                f"https://onlinelibrary.wiley.com/doi/pdf/{WILEY_SAMPLE.doi}",
                f"https://onlinelibrary.wiley.com/doi/pdfdirect/{WILEY_SAMPLE.doi}",
                f"https://onlinelibrary.wiley.com/wol1/doi/{WILEY_SAMPLE.doi}/fullpdf",
            ],
        )

    def test_extract_pdf_url_from_crossref_recognizes_ams_downloadpdf_links(
        self,
    ) -> None:
        pdf_url = "https://journals.ametsoc.org/downloadpdf/journals/clim/37/24/JCLI-D-23-0738.1.xml"

        self.assertEqual(
            extract_pdf_url_from_crossref(
                {"fulltext_links": [{"url": pdf_url, "content_type": "text/html"}]}
            ),
            pdf_url,
        )

    def test_extract_pdf_candidates_recognizes_pdfjs_default_url(self) -> None:
        html = """
        <html><head><script>
        PDFViewerApplicationOptions.set('defaultUrl',
          "/downloadpdf/view/journals/bams/aop/BAMS-D-24-0270.1/BAMS-D-24-0270.1.pdf?pdfJsInlineViewToken=1&amp;inlineView=true");
        </script></head></html>
        """

        self.assertEqual(
            extract_pdf_candidate_urls_from_html(
                html,
                "https://journals.ametsoc.org/pdfviewer/full/journals/bams/aop/BAMS-D-24-0270.1/BAMS-D-24-0270.1.xml",
            ),
            [
                "https://journals.ametsoc.org/downloadpdf/view/journals/bams/aop/BAMS-D-24-0270.1/BAMS-D-24-0270.1.pdf?pdfJsInlineViewToken=1&inlineView=true"
            ],
        )

    def test_provider_clients_use_canonical_browser_workflow_runtime(self) -> None:
        clients = (
            ScienceClient(None, {}),
            PnasClient(None, {}),
            WileyClient(None, {}),
            AmsClient(None, {}),
            AcsClient(None, {}),
        )

        for client in clients:
            with self.subTest(provider=client.name):
                self.assertIsInstance(client, BrowserWorkflowClient)
                self.assertIsInstance(client.profile, ProviderBrowserProfile)

    def test_provider_catalog_article_source_label_and_profile_hooks(self) -> None:
        cases = (
            (ScienceClient(None, {}), "science", "Science", "science"),
            (PnasClient(None, {}), "pnas", "PNAS", "pnas"),
            (WileyClient(None, {}), "wiley_browser", "Wiley", "wiley"),
            (AmsClient(None, {}), "ams_html", "AMS", "ams"),
            (AcsClient(None, {}), "acs", "ACS", "acs"),
        )

        for client, article_source, label, markdown_publisher in cases:
            with self.subTest(provider=client.name):
                self.assertEqual(
                    client._article_source_for_route(route_kind="html"), article_source
                )
                self.assertEqual(client.provider_label(), label)
                self.assertEqual(client.profile.catalog.name, markdown_publisher)

        self.assertNotIn(
            "article_source_name",
            {field.name for field in fields(ProviderBrowserProfile)},
        )

    def test_article_source_uses_exact_route_and_kind_compatibility(self) -> None:
        cases = (
            (AipClient(None, {}), "browser_pdf", "aip_pdf"),
            (AipClient(None, {}), None, "aip_pdf"),
            (WileyClient(None, {}), "tdm_pdf", "wiley_browser"),
            (WileyClient(None, {}), None, "wiley_browser"),
        )
        for client, route_name, expected_source in cases:
            with self.subTest(provider=client.name, route_name=route_name):
                payload = RawFulltextPayload(
                    provider=client.name,
                    content=ProviderContent(
                        route_kind="pdf_fallback",
                        route_name=route_name,
                        source_url="https://example.test/article.pdf",
                        content_type="application/pdf",
                        body=b"%PDF-test",
                    ),
                )
                self.assertEqual(
                    client.article_source_for_payload(payload), expected_source
                )

    def test_shared_author_helpers_preserve_provider_strategies(self) -> None:
        science_html = """
        <html><script>AAASdataLayer={"page":{"pageInfo":{"author":"Ada Lovelace|Grace Hopper"}}};</script>
        <body><div class="contributors"><div property="author"><span property="name">DOM Science</span></div></div></body></html>
        """
        pnas_html = """
        <html><head>
          <meta name="citation_author" content="Edward Example" />
          <meta name="dc.creator" content="Dana Creator" />
        </head><body>
          <div class="contributors"><div property="author"><span property="name">PNAS DOM</span></div></div>
        </body></html>
        """
        pnas_meta_only_html = """
        <html><head>
          <meta name="citation_author" content="Edward Example" />
          <meta name="dc.creator" content="Dana Creator" />
        </head><body></body></html>
        """
        wiley_html = """
        <html><head>
          <meta name="citation_author" content="Meta Author" />
        </head><body>
          <a class="author-name"><span>DOM Author</span></a>
        </body></html>
        """

        science_extract_authors = ScienceClient(
            None, {}
        ).profile.fallback_author_extractor
        pnas_extract_authors = PnasClient(None, {}).profile.fallback_author_extractor
        wiley_extract_authors = WileyClient(None, {}).profile.fallback_author_extractor
        ams_extract_authors = AmsClient(None, {}).profile.fallback_author_extractor
        acs_extract_authors = AcsClient(None, {}).profile.fallback_author_extractor
        assert science_extract_authors is not None
        assert pnas_extract_authors is not None
        assert wiley_extract_authors is not None
        assert ams_extract_authors is not None
        assert acs_extract_authors is not None

        self.assertEqual(
            science_extract_authors(science_html), ["Ada Lovelace", "Grace Hopper"]
        )
        self.assertEqual(pnas_extract_authors(pnas_html), ["PNAS DOM"])
        self.assertEqual(
            pnas_extract_authors(pnas_meta_only_html),
            ["Edward Example", "Dana Creator"],
        )
        self.assertEqual(wiley_extract_authors(wiley_html), ["Meta Author"])
        self.assertEqual(ams_extract_authors(wiley_html), ["Meta Author"])
        self.assertEqual(acs_extract_authors(wiley_html), ["Meta Author"])

        wiley_dom_only_html = """
        <html><body>
          <div class="accordion-tabbed">
            <p class="author-name">Ada Author <a data-test="orcid-link" href="https://orcid.org/0000">ORCID</a></p>
            <p class="author-name">Department of Biology, University of Example, Oxford, United Kingdom</p>
            <p class="author-name">Grace Author <a data-test="author-search-link">Search for more papers by this author</a></p>
          </div>
        </body></html>
        """
        self.assertEqual(
            wiley_extract_authors(wiley_dom_only_html), ["Ada Author", "Grace Author"]
        )

    def test_science_author_extractor_reads_balanced_assignment(self) -> None:
        html = """
        <html><script>
          AAASdataLayer = {"page":{"pageInfo":{"author":"Ada Lovelace|Grace Hopper","note":"};if("}}};
          dataLayer.push({"event":"article","authors":["Ada Lovelace"]});
        </script></html>
        """

        science_extract_authors = ScienceClient(
            None, {}
        ).profile.fallback_author_extractor
        assert science_extract_authors is not None
        self.assertEqual(
            science_extract_authors(html), ["Ada Lovelace", "Grace Hopper"]
        )

    def test_profile_author_fallback_populates_article_metadata(self) -> None:
        client = ScienceClient(None, {})
        html = """
        <html><script>AAASdataLayer={"page":{"pageInfo":{"author":"Ada Lovelace|Grace Hopper"}}};</script></html>
        """
        raw_payload = RawFulltextPayload(
            provider="science",
            content=replace(
                ProviderContent(
                    route_kind="html",
                    source_url="https://www.science.org/doi/full/10.1126/example",
                    content_type="text/html",
                    body=html.encode("utf-8"),
                    markdown_text="# Example\n\n## Results\n\n" + "Body text " * 120,
                ),
                source_url="https://www.science.org/doi/full/10.1126/example",
                content_type="text/html",
                body=html.encode("utf-8"),
            ),
            trace=[trace_event("fulltext", "science_html", "ok")],
        )

        article = client.to_article_model(
            {"doi": "10.1126/example", "title": "Example"}, raw_payload
        )

        self.assertEqual(article.metadata.authors, ["Ada Lovelace", "Grace Hopper"])

    def test_html_candidates_prioritize_matching_landing_page_url(self) -> None:
        candidates = ScienceClient(None, {}).html_candidates(
            SCIENCE_SAMPLE.doi,
            {"landing_page_url": f"https://science.org/doi/{SCIENCE_SAMPLE.doi}"},
        )

        self.assertEqual(candidates[0], f"https://science.org/doi/{SCIENCE_SAMPLE.doi}")
        self.assertEqual(
            preferred_html_candidate_from_landing_page(
                SCIENCE_SAMPLE.doi,
                f"https://science.org/doi/{SCIENCE_SAMPLE.doi}",
                hosts=PROVIDER_CATALOG["science"].domains,
            ),
            f"https://science.org/doi/{SCIENCE_SAMPLE.doi}",
        )
        self.assertEqual(
            candidates[1:3],
            [
                f"https://science.org/doi/full/{SCIENCE_SAMPLE.doi}",
                f"https://www.science.org/doi/full/{SCIENCE_SAMPLE.doi}",
            ],
        )

    def test_html_candidates_ignore_non_matching_landing_page_url(self) -> None:
        candidates = PnasClient(None, {}).html_candidates(
            PNAS_SAMPLE.doi,
            {"landing_page_url": f"https://example.com/doi/{PNAS_SAMPLE.doi}"},
        )

        self.assertIsNone(
            preferred_html_candidate_from_landing_page(
                PNAS_SAMPLE.doi,
                f"https://example.com/doi/{PNAS_SAMPLE.doi}",
                hosts=PROVIDER_CATALOG["pnas"].domains,
            )
        )
        self.assertEqual(
            candidates[:2],
            [
                f"https://www.pnas.org/doi/full/{PNAS_SAMPLE.doi}",
                f"https://www.pnas.org/doi/{PNAS_SAMPLE.doi}",
            ],
        )


if __name__ == "__main__":
    unittest.main()
