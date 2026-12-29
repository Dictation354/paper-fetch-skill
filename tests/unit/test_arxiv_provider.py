from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from paper_fetch import service as paper_fetch
from paper_fetch.arxiv_id import (
    canonical_arxiv_abs_url,
    canonical_arxiv_html_url,
    canonical_arxiv_pdf_url,
)
from paper_fetch.extraction.html.assets.dom import preview_dimensions_are_acceptable
from paper_fetch.providers import (
    _arxiv_ancillary,
    _arxiv_authors,
    _arxiv_html,
    _arxiv_source_assets,
)
from paper_fetch.providers.base import ProviderFailure
from paper_fetch.quality.assets import preview_asset_is_accepted
from paper_fetch.resolve.query import resolve_query
from paper_fetch.runtime import RuntimeContext
from tests.golden_criteria import (
    golden_criteria_asset,
)
from tests.support._paper_fetch_support import (
    RecordingTransport,
    http_response,
)
from tests.support.arxiv_browser_replay import abstract_html, replay_client
from tests.support.fetch_fixtures import source_tar

PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xff\xff?"
    b"\x00\x05\xfe\x02\xfeA\xe2%\xb8\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _doi(arxiv_id: str) -> str:
    return f"10.48550/arxiv.{arxiv_id}"


# Official arXiv page fragments retrieved 2026-09-08; retained DOM and full
# ancillary lists (not the source archives or the 103 binary attachments).
ARXIV_ANCILLARY_PAGES = {
    arxiv_id: tuple(
        golden_criteria_asset(_doi(arxiv_id), name).read_text(encoding="utf-8")
        for name in ("abstract-excerpt.html", "ancillary-excerpt.html")
    )
    for arxiv_id in ("0811.2625v2",)
}


class ArxivProviderTests(unittest.TestCase):
    def test_metadata_preserves_authors_and_distinguishes_journal_doi(self):
        version = "2605.06663v1"
        url = canonical_arxiv_abs_url(version)
        page = abstract_html(
            version,
            authors=["First Author", "Second Author"],
            external_doi="10.1234/example",
        )
        client = replay_client(
            RecordingTransport({("GET", url): http_response(url, page, "text/html")}),
            {},
        )
        metadata = client.fetch_metadata({"arxiv_id": version})
        self.assertEqual(metadata["external_doi"], "10.1234/example")
        self.assertEqual(metadata["doi"], _doi(version))
        self.assertEqual(metadata["authors"], ["First Author", "Second Author"])

    def test_explicit_version_rejects_other_abstract_version(self):
        version = "2605.06663v1"
        url = canonical_arxiv_abs_url(version)
        page = abstract_html("2605.06663v2")
        client = replay_client(
            RecordingTransport({("GET", url): http_response(url, page, "text/html")}),
            {},
        )
        with self.assertRaises(ProviderFailure) as failure:
            client.fetch_raw_fulltext(_doi(version), {})
        self.assertEqual(failure.exception.code, "identity_mismatch")

    def test_resolve_query_recognizes_arxiv_urls_ids_and_dois_without_network(
        self,
    ) -> None:
        cases = {
            "https://arxiv.org/abs/2605.06663v1": ("url", "2605.06663v1"),
            "https://arxiv.org/html/2605.06663v1": ("url", "2605.06663v1"),
            "https://arxiv.org/pdf/2605.06663v1": ("url", "2605.06663v1"),
            "arXiv:2605.06663v1": ("arxiv_id", "2605.06663v1"),
            "2605.06663": ("arxiv_id", "2605.06663"),
            "10.48550/arXiv.2605.06663v1": ("doi", "2605.06663v1"),
        }

        for query, (kind, arxiv_id) in cases.items():
            with self.subTest(query=query):
                resolved = resolve_query(query, env={})
                self.assertEqual(resolved.query_kind, kind)
                self.assertEqual(resolved.doi, _doi(arxiv_id))
                self.assertEqual(
                    resolved.landing_url, f"https://arxiv.org/abs/{arxiv_id}"
                )
                self.assertEqual(resolved.provider_hint, "arxiv")
                self.assertEqual(resolved.confidence, 1.0)

    def test_arxiv_ar5iv_chrome_selectors_share_base_script_style_rules(self) -> None:
        self.assertEqual(_arxiv_html._ARXIV_BASE_CHROME_SELECTORS, ("script", "style"))
        for key in ("frontmatter_noise", "reference_noise", "article_chrome"):
            with self.subTest(key=key):
                selectors = _arxiv_html._ARXIV_AR5IV_SELECTORS[key]
                self.assertEqual(
                    selectors[:2], _arxiv_html._ARXIV_BASE_CHROME_SELECTORS
                )

    def test_author_boundary_splits_affiliations_without_rejecting_country_name_authors(
        self,
    ) -> None:
        soup = _arxiv_html.BeautifulSoup(
            """
            <article>
              <span class="ltx_personname">Anatole France</span>
              <span class="ltx_personname">Ada Lovelace<br><span>Department of Computing, Example University, Russia</span></span>
              <span class="ltx_personname">Grace Hopper<br><span>Centro de Matematica, Lisbon, Portugal</span></span>
            </article>
            """,
            "html.parser",
        )
        names = soup.select(".ltx_personname")

        self.assertTrue(_arxiv_authors._looks_like_arxiv_author_name("Anatole France"))
        candidate = _arxiv_authors._candidate_arxiv_author_text_from_person_node(
            names[1]
        )
        self.assertNotIn("Department", candidate)
        self.assertEqual(
            _arxiv_authors._split_arxiv_author_text(candidate), ["Ada Lovelace"]
        )
        data_file_candidate = (
            _arxiv_authors._candidate_arxiv_author_text_from_person_node(names[2])
        )
        self.assertNotIn("Portugal", data_file_candidate)
        self.assertEqual(
            _arxiv_authors._split_arxiv_author_text(data_file_candidate),
            ["Grace Hopper"],
        )
        self.assertEqual(
            _arxiv_authors._trim_arxiv_author_text_at_boundary(
                "Katherine Johnson, 10115 Berlin"
            ),
            "Katherine Johnson",
        )

    def test_author_boundary_resource_loading_fails_closed(self) -> None:
        self.assertIn(
            "Portugal",
            _arxiv_authors._load_arxiv_author_boundary_tokens(
                "country_boundary_patterns"
            ),
        )
        self.assertEqual(
            _arxiv_authors._load_arxiv_author_boundary_tokens(
                "country_boundary_patterns", resource_name="missing.json"
            ),
            (),
        )
        empty_country_pattern = (
            _arxiv_authors._compile_arxiv_author_country_boundary_pattern(())
        )
        self.assertIsNone(empty_country_pattern.search("Ada Lovelace, Portugal"))

    def test_html_route_preserves_nested_tex_dollars_in_latexml_annotations(
        self,
    ) -> None:
        soup = _arxiv_html.BeautifulSoup(
            r"""
<math class="ltx_Math" alttext="P(A(1,x,y)\text{ is a quota violation for $x&gt;x_{\tau}$})">
  <semantics>
    <mrow><mi>P</mi></mrow>
    <annotation encoding="application/x-tex">P(A(1,x,y)\text{ is a quota violation for $x&gt;x_{\tau}$})</annotation>
  </semantics>
</math>
""",
            "html.parser",
        )

        markdown = _arxiv_authors._arxiv_math_markdown(soup.math)

        self.assertEqual(
            markdown,
            r"$$P(A(1,x,y)\text{ is a quota violation for $x>x_{\tau}$})$$",
        )

    def test_arxiv_complex_table_falls_back_to_key_value_without_semantic_loss(
        self,
    ) -> None:
        extraction = _arxiv_html._extract_arxiv_html_markdown(
            """
            <article class="ltx_document"><figure class="ltx_table" id="S1.T9">
              <figcaption><span class="ltx_tag ltx_tag_table">Table 9. </span>Grouped scores.</figcaption>
              <table class="ltx_tabular">
                <tr><th>Group</th><th>Metric</th><th>Score</th></tr>
                <tr><td>A</td><td>Loss</td><td>0.1</td></tr>
                <tr><td>B</td><td>Accuracy</td></tr>
              </table>
            </figure></article>
            """,
            canonical_arxiv_html_url("2605.06667v1"),
            metadata={},
        )
        markdown = extraction.markdown_text
        self.assertEqual(
            extraction.diagnostics["extraction"]["table_block_rendered_count"], 1
        )
        self.assertEqual(
            extraction.diagnostics["extraction"]["table_key_value_fallback_count"], 1
        )
        self.assertIn("**Table 9.** Grouped scores.", markdown)
        self.assertIn("- Group: A; Metric: Loss; Score: 0.1", markdown)
        self.assertIn("- Group: B; Metric: Accuracy", markdown)

    def test_preview_dimension_threshold_accepts_wide_figures_but_rejects_small_icons(
        self,
    ) -> None:
        self.assertTrue(preview_dimensions_are_acceptable(997, 187))
        self.assertFalse(preview_dimensions_are_acceptable(40, 30))
        self.assertTrue(preview_asset_is_accepted({"width": 997, "height": 187}))
        self.assertFalse(preview_asset_is_accepted({"width": 40, "height": 30}))

    def test_source_archive_shared_member_is_published_once_and_fanned_out(
        self,
    ) -> None:
        arxiv_id = "2605.06556v1"
        source_url = f"https://arxiv.org/e-print/{arxiv_id}"
        article_url = canonical_arxiv_html_url(arxiv_id)
        article_html = b"""
        <article>
          <figure id="S1.F1" class="ltx_figure">
            <img src="" id="S1.F1.g1" class="ltx_graphics" />
            <figcaption>Figure 1. Shared first.</figcaption>
          </figure>
          <figure id="S1.F2" class="ltx_figure">
            <img src="" id="S1.F2.g1" class="ltx_graphics" />
            <figcaption>Figure 2. Shared second.</figcaption>
          </figure>
        </article>
        """
        archive = source_tar(
            {
                "main.tex": rb"""
                \documentclass{article}
                \begin{document}
                \begin{figure}
                  \includegraphics{shared.png}
                  \caption{Shared first.}
                \end{figure}
                \begin{figure}
                  \includegraphics{shared.png}
                  \caption{Shared second.}
                \end{figure}
                \end{document}
                """,
                "shared.png": PNG_1X1,
            }
        )
        transport = RecordingTransport(
            {
                ("GET", source_url): http_response(
                    source_url, archive, "application/gzip"
                )
            }
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            result = _arxiv_source_assets.download_arxiv_source_figure_assets(
                transport,
                arxiv_id=arxiv_id,
                article_id=arxiv_id,
                article_html=article_html.decode(),
                source_url=article_url,
                output_dir=Path(tmpdir),
                user_agent="test",
            )

            self.assertEqual(result["asset_failures"], [])
            self.assertEqual(len(result["assets"]), 2)
            paths = [Path(asset["path"]) for asset in result["assets"]]
            self.assertEqual(paths[0], paths[1])
            self.assertEqual(paths[0].read_bytes(), PNG_1X1)
            self.assertEqual(len(list(paths[0].parent.glob("shared*.png"))), 1)
            self.assertFalse(list(Path(tmpdir).rglob("*.part")))


class TestArxivAncillaryAssets(unittest.TestCase):
    def _responses(self, arxiv_id, *, fixture_id="0811.2625v2", requested_id=None):
        abstract, details = ARXIV_ANCILLARY_PAGES[fixture_id]
        abstract = abstract.replace(fixture_id, arxiv_id).replace(
            fixture_id.rsplit("v", 1)[0], arxiv_id.rsplit("v", 1)[0]
        )
        details = details.replace(fixture_id, arxiv_id)
        abs_url = f"https://arxiv.org/abs/{requested_id or arxiv_id}"
        details_url = f"https://arxiv.org/src/{arxiv_id}/anc"
        return {
            ("GET", abs_url): http_response(abs_url, abstract.encode(), "text/html"),
            ("GET", details_url): http_response(
                details_url, details.encode(), "text/html"
            ),
        }

    def _discover(self, arxiv_id, responses):
        transport = RecordingTransport(responses)
        with RuntimeContext(env={}) as context:
            fixed_id, result = _arxiv_ancillary.discover_arxiv_ancillary_assets(
                transport, arxiv_id, user_agent="test", context=context
            )
        return fixed_id, result, transport

    def test_dedupe_and_reject_untrusted_listing_links(self):
        arxiv_id = "0811.2625v2"
        responses = self._responses(arxiv_id)
        url = f"https://arxiv.org/src/{arxiv_id}/anc"
        invalid = [
            "/src/0811.2625v3/anc/other.pdf",
            "/src/0811.9999v2/anc/other.pdf",
            "/src/0811.2625v2",
            "https://example.org/src/0811.2625v2/anc/x.pdf",
            "/src/0811.2625v2/anc/../x.pdf",
            "/src/0811.2625v2/anc/a/../x.pdf",
            "/src/0811.2625v2/anc/%2e%2e/x.pdf",
            "/src/0811.2625v2/anc/%252e%252e/x.pdf",
            "/src/0811.2625v2/anc/a%5cb.pdf",
            "/src/0811.2625v2/anc/a%00b.pdf",
        ]
        duplicate = "/src/0811.2625v2/anc/solve-sparse-opt-check-small%2Enb#download"
        extra = "".join(
            f'<a class="anc-file-name" href="{href}">bad</a>'
            for href in [*invalid, duplicate]
        )
        responses[("GET", url)]["body"] = responses[("GET", url)]["body"].replace(
            b"</ul>", (extra + "</ul>").encode()
        )
        _, result, _ = self._discover(arxiv_id, responses)
        self.assertEqual(result["asset_failures"], [])
        self.assertEqual(len(result["assets"]), 2)

    def test_no_ancillary_section_is_empty_but_failed_discovery_is_not(self):
        arxiv_id = "0811.2625v2"
        abs_url = f"https://arxiv.org/abs/{arxiv_id}"
        details_url = f"https://arxiv.org/src/{arxiv_id}/anc"
        for failure in (
            "abs_http",
            "abs_identity",
            "abs_redirect",
            "details_http",
            "details_identity",
            "details_incomplete",
            "missing_entry",
            None,
        ):
            with self.subTest(failure=failure):
                responses = self._responses(arxiv_id)
                if failure == "abs_http":
                    responses[("GET", abs_url)]["status_code"] = 503
                elif failure == "abs_identity":
                    responses[("GET", abs_url)]["body"] = b"<html>Blocked</html>"
                elif failure == "abs_redirect":
                    responses[("GET", abs_url)]["url"] = abs_url.replace("v2", "v3")
                elif failure == "details_http":
                    responses[("GET", details_url)]["status_code"] = 403
                elif failure == "details_identity":
                    responses[("GET", details_url)]["body"] = responses[
                        ("GET", details_url)
                    ]["body"].replace(b"/abs/0811.2625v2", b"/abs/0811.2625v3")
                elif failure == "details_incomplete":
                    responses[("GET", details_url)]["body"] = responses[
                        ("GET", details_url)
                    ]["body"].replace(b"There are 2", b"There are 3")
                elif failure == "missing_entry":
                    responses[("GET", abs_url)]["body"] = responses[("GET", abs_url)][
                        "body"
                    ].replace(b'/anc"', b'/other"')
                else:
                    soup = _arxiv_html.BeautifulSoup(
                        responses[("GET", abs_url)]["body"], "html.parser"
                    )
                    soup.select_one(".ancillary").decompose()
                    responses[("GET", abs_url)]["body"] = str(soup).encode()
                _, result, transport = self._discover(arxiv_id, responses)
                self.assertEqual(result["assets"], [])
                if failure:
                    self.assertEqual(
                        result["asset_failures"][0]["reason"],
                        "arxiv_ancillary_discovery_failed",
                    )
                else:
                    self.assertEqual(result["asset_failures"], [])
                    self.assertEqual(len(transport.calls), 1)

    def test_explicit_version_rejects_latest_abstract(self):
        responses = self._responses("0811.2625v3", requested_id="0811.2625v2")
        fixed, result, transport = self._discover("0811.2625v2", responses)
        self.assertEqual(fixed, "0811.2625v2")
        self.assertEqual(len(result["asset_failures"]), 1)
        self.assertEqual(len(transport.calls), 1)

    def test_discovery_transport_failure_preserves_fixed_version(self):
        from paper_fetch.http import RequestFailure

        responses = self._responses("0811.2625v2", requested_id="0811.2625")
        url = "https://arxiv.org/src/0811.2625v2/anc"
        responses[("GET", url)] = RequestFailure(
            None, "Timed out", url=url, error_category="timeout"
        )
        fixed_id, result, _ = self._discover("0811.2625", responses)
        self.assertEqual(fixed_id, "0811.2625v2")
        self.assertEqual(result["asset_failures"][0]["source_url"], url)
        self.assertEqual(
            result["asset_failures"][0]["reason"], "arxiv_ancillary_discovery_failed"
        )


def test_compact_author_list_keeps_names_after_affiliation_superscripts():
    html = '<article><div class="ltx_authors"><span class="ltx_personname">A. Alpha<sup>a</sup>, B. Beta<sup>b</sup>, and C. Gamma<sup>a</sup></span></div></article>'
    soup = _arxiv_html.BeautifulSoup(html, "lxml")
    assert _arxiv_authors.extract_arxiv_authors(soup.article) == [
        "A. Alpha",
        "B. Beta",
        "C. Gamma",
    ]


def test_extended_data_text_panel_becomes_caption_without_losing_math():
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(
        '<article><figure class="ltx_figure"><img src="a.png"><p class="ltx_figure_panel"><b>Extended Data Figure 1.</b> Value <math class="ltx_Math" alttext="x^2"><mi>x</mi></math>.</p></figure></article>',
        "lxml",
    )
    _arxiv_authors._clean_official_html_latexml_noise(soup.article)
    caption = soup.find("figcaption")
    assert caption is not None
    assert "Extended Data Figure 1." in caption.get_text()
    assert "$x^2$" in caption.get_text()


def test_source_sections_preserve_scopes_repetition_and_bibliography_controls():
    from paper_fetch.models.codec import article_from_payload

    arxiv_id = "2605.06667v1"
    url = canonical_arxiv_html_url(arxiv_id)
    words = (
        "The measured difference remained visible throughout the complete observation period. "
        * 50
    )
    entry = """<li class="ltx_bibitem"><span class="ltx_bibblock">Cited by research on download metrics.</span>
    <span class="ltx_bibblock">Adjacent evidence. <span class="ltx_bib_links"><a href="/finder">Lookup</a></span></span>
    <span class="ltx_bibblock ltx_bib_cited">Jump to citations</span></li>"""
    html = f"""<article class="ltx_document"><h1 class="ltx_title_document">Study</h1>
    <div class="ltx_abstract" lang="en"><h6 class="ltx_title_abstract">Summary</h6><p>Same.</p></div>
    <div class="ltx_abstract" lang="de"><h6 class="ltx_title_abstract">Summary</h6><p>Same.</p></div>
    <section id="scope"><h2>Permissions</h2><div><p>{words}</p></div>
    <section><h3>References</h3><p>The report reads: An error in the conversion from LaTeX to XML has occurred.</p></section>
    <div><p>Same.</p><ol start="5"><li><p>First observation.</p><p>Continuation of the choice.</p>
    <math class="ltx_Math" display="block" alttext="x=y"><mi>x</mi></math></li></ol>
    <figure class="ltx_table"><figcaption>Table 1. Measurements.</figcaption>
    <table class="ltx_tabular"><tr><th>Value</th></tr><tr><td>28</td></tr></table><p>A nearby table note <a href="/detail">details</a>.</p></figure></div>
    <figure class="ltx_figure" id="F1"><img src="chart.png"><figcaption>Repeated caption.</figcaption></figure>
    <figure class="ltx_figure" id="F2"><img src="chart.png"><figcaption>Repeated caption.</figcaption></figure>
    </section><section class="ltx_bibliography"><h2 class="ltx_title_bibliography">References</h2>
    <p>An independent bibliography note.</p><ul class="ltx_biblist">{entry}{entry}</ul></section></article>"""
    transport = RecordingTransport(
        {("GET", url): http_response(url, html.encode(), "text/html")}
    )
    url_abs = canonical_arxiv_abs_url(arxiv_id)
    transport.responses[("GET", url_abs)] = http_response(
        url_abs, b"<html></html>", "text/html"
    )
    client = replay_client(transport, {})
    payload = client.fetch_raw_fulltext(_doi(arxiv_id), {"arxiv_id": arxiv_id})
    model = client.to_article_model({"arxiv_id": arxiv_id}, payload)
    restored = article_from_payload(model.to_dict())
    md = restored.to_ai_markdown(
        include_refs="all", max_tokens="full_text", asset_profile="all"
    )
    assert restored.quality.has_fulltext
    assert [
        (s.heading, s.language) for s in restored.sections if s.kind == "abstract"
    ] == [("Summary", "en"), ("Summary", "de")]
    assert md.count("Same.") == 3
    assert md.count("Repeated caption.") == 2 and md.count("/chart.png)") == 2
    assert md.count("[Lookup](https://arxiv.org/finder)") == 2
    assert "Jump to citations" not in md
    assert (
        md.count("Cited by research on download metrics.") == 2
        and md.count("Adjacent evidence.") == 2
    )
    assert (
        md.index("## Permissions")
        < md.index("### References")
        < md.index("5. First observation.")
        < md.index("   Continuation of the choice.")
        < md.index("x=y")
        < md.index("Measurements.")
        < md.index("A nearby table note [details](https://arxiv.org/detail).")
        < md.index("An independent bibliography note.")
    )
    assert [
        s.source_selector
        for s in restored.sections
        if s.heading == "Permissions" or s.text.startswith("Same.\n\n5.")
    ] == [s.source_selector for s in model.sections if s.heading == "Permissions"] * 2


def test_appendix_and_long_abstract_keep_partial_after_pdf_failure():
    arxiv_id = "2605.06667v1"
    url = canonical_arxiv_html_url(arxiv_id)
    pdf = canonical_arxiv_pdf_url(arxiv_id)
    words = (
        "Ancillary commentary provides supplementary details about the measurements. "
        * 100
    )
    html = f'<article class="ltx_document"><div class="ltx_abstract"><h2>Abstract</h2><p>Published summary.</p></div><section class="ltx_appendix"><h2>Appendix</h2><p>{words}</p></section></article>'
    from unittest.mock import patch

    transport = RecordingTransport(
        {("GET", url): http_response(url, html.encode(), "text/html")}
    )
    url_abs = canonical_arxiv_abs_url(arxiv_id)
    transport.responses[("GET", url_abs)] = http_response(
        url_abs, b"<html></html>", "text/html"
    )
    client = replay_client(transport, {})
    with patch.object(
        client,
        "_fetch_pdf_payload",
        side_effect=ProviderFailure("no_result", f"No PDF at {pdf}"),
    ) as fallback:
        result = client.fetch_raw_fulltext(_doi(arxiv_id), {"arxiv_id": arxiv_id})
    fallback.assert_called_once()
    article = client.to_article_model({"arxiv_id": arxiv_id}, result)
    assert (
        article.quality.content_kind == "abstract_only"
        and not article.quality.has_fulltext
    )
    assert [(s.heading, s.kind) for s in article.sections] == [
        ("Abstract", "abstract"),
        ("Appendix", "back_matter"),
    ]
    assert "Ancillary commentary" in article.to_ai_markdown(max_tokens="full_text")


def test_check_reuses_verified_abstract_without_direct_landing_probe():
    version = "2605.06663v1"
    url = canonical_arxiv_abs_url(version)
    pdf = canonical_arxiv_pdf_url(version)
    html = (
        abstract_html(version)
        + f'<meta name="citation_pdf_url" content="{pdf}">'.encode()
    )
    pages = RecordingTransport({("GET", url): http_response(url, html, "text/html")})
    client = replay_client(pages, {})
    with RuntimeContext(
        env={}, transport=client.transport, clients={"arxiv": client}
    ) as context:
        result = paper_fetch.probe_has_fulltext(version, context=context)
    assert (
        result.state == "likely_yes"
        and "landing_page_citation_pdf_url" in result.evidence
    )
    assert [call["url"] for call in pages.calls] == [url]
    client.transport.request.assert_not_called()


def test_default_fulltext_uses_body_without_ancillary_discovery():
    from unittest.mock import patch

    version = "2605.06663v1"
    url = canonical_arxiv_abs_url(version)
    html_url = canonical_arxiv_html_url(version)
    prose = "This study measures the effect of temperature on the reaction rate. " * 90
    html = f'<article class="ltx_document"><section class="ltx_section"><h2>Methods</h2><p>{prose}</p></section></article>'
    pages = RecordingTransport(
        {
            ("GET", url): http_response(url, abstract_html(version), "text/html"),
            ("GET", html_url): http_response(html_url, html.encode(), "text/html"),
        }
    )
    client = replay_client(pages, {})
    with (
        RuntimeContext(
            env={}, transport=client.transport, clients={"arxiv": client}
        ) as context,
        patch.object(client, "fetch_result", wraps=client.fetch_result) as fetch,
        patch(
            "paper_fetch.providers.arxiv.discover_arxiv_ancillary_assets",
            wraps=_arxiv_ancillary.discover_arxiv_ancillary_assets,
        ) as discover,
    ):
        paper_fetch.fetch_paper(version, context=context)
    assert fetch.call_args.kwargs["asset_profile"] == "body"
    discover.assert_not_called()


def test_oversized_source_archive_recovers_via_html_and_releases_budget(tmp_path):
    from paper_fetch.providers._arxiv_asset_strategy import (
        ArxivHtmlAssetDownloadPlan,
        download_arxiv_html_figure_assets,
    )
    from tests.support.wiley_page_assets import png_bytes

    version = "2605.06556v1"
    archive_url = f"https://arxiv.org/e-print/{version}"
    landing = canonical_arxiv_html_url(version)
    url = landing + "/fig.png"
    body = png_bytes()
    transport = RecordingTransport(
        {
            ("GET", archive_url): http_response(
                archive_url,
                source_tar({"unused.bin": b"z" * 40000}),
                "application/gzip",
            ),
            ("GET", url): http_response(url, body, "image/png"),
        }
    )
    client = replay_client(transport, {})
    with RuntimeContext(
        env={"PAPER_FETCH_ARXIV_SOURCE_MAX_EXPANDED_BYTES": "1024"}, transport=transport
    ) as context:
        plan = ArxivHtmlAssetDownloadPlan(
            arxiv_id=version,
            article_id=version,
            article_html="",
            source_url=landing,
            extracted_assets=[
                {
                    "url": url,
                    "kind": "figure",
                    "heading": "Figure 1",
                    "anchor_key": "F1",
                }
            ],
            output_dir=tmp_path,
            user_agent="test",
            asset_profile="body",
            runtime_context=context,
            image_headers={},
            browser=client.browser(context, version),
        )
        result = download_arxiv_html_figure_assets(transport, plan)
        assert not result["asset_failures"]
        (asset,) = result["assets"]
        assert Path(asset["path"]).read_bytes() == body
        assert any(
            a["reason"] == "arxiv_source_archive_too_large"
            for a in asset["recovery_attempts"]
        )
        assert not context.asset_budget.cancelled
        assert context.asset_budget.snapshot()["reserved_bytes"] == 0
        assert not list(tmp_path.rglob("*.part"))
