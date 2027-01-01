from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from bs4 import BeautifulSoup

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
    def test_constructed_abstract_license_has_article_scope_and_keeps_native_url(self):
        version = "2605.06663v1"
        url = canonical_arxiv_abs_url(version)
        license_url = "http://creativecommons.org/licenses/by/4.0/"
        anchor = f'<a href="{license_url}">Rights to this article</a>'
        page = (
            abstract_html(version)
            + f"""
            <div id="abs-outer"><div class="full-text"><div class="abs-license">
            {anchor}{anchor}</div></div></div>
            <footer><div class="abs-license"><a href="https://example.org/rights">
            Site license</a></div></footer>""".encode()
        )
        pages = RecordingTransport(
            {("GET", url): http_response(url, page, "text/html")}
        )
        metadata = replay_client(pages, {}).fetch_metadata({"arxiv_id": version})
        self.assertEqual(metadata["license_urls"], [license_url])
        self.assertEqual([call["url"] for call in pages.calls], [url])

    def test_constructed_catalogue_requires_matching_version_controls_and_article_fields(
        self,
    ):
        from copy import deepcopy

        from tests.support.verification.latexml import (
            catalogue_icons,
            catalogue_table,
            title_matches,
            verified_abstract,
        )
        from tests.support.verification.source_audit import audit_source

        version = "2401.00001v1"
        url = canonical_arxiv_abs_url(version)
        article_url = canonical_arxiv_html_url(version)
        license_url = "http://creativecommons.org/licenses/by/4.0/"
        summary = f"""<html><head><meta name="citation_arxiv_id" content="2401.00001">
        <meta name="citation_title" content="A real break"></head><body>
        <div id="abs-outer"><div id="abs"><h1 class="title">A real break</h1>
        <div class="metatable"><table><tr><td class="tablecell label">ID</td>
        <td class="tablecell arxividv"><a href="{url}">{version}</a></td></tr></table></div></div>
        <div class="extra-services"><div class="full-text"><div class="abs-license">
        <a class="has_license" href="{license_url}"><img role="presentation"
        src="https://arxiv.org/icons/licenses/by-4.0.png"></a></div></div>
        <div class="bookmarks"><a class="abs-button" href="https://reddit.com/submit">
        <img src="/static/browse/0.3.4/images/icons/social/reddit.png"></a></div>
        </div></div></body></html>"""
        prose = (
            "This experiment measures the growth of plants under different conditions. "
            * 52
        )
        body = f"""<article class="ltx_document"><h1 class="ltx_title_document">A real<br class="ltx_break">break</h1>
        <section class="ltx_section"><h2>Results</h2><p>{prose}</p>
        <div class="metatable"><table><tr><th>Trial</th><th>Growth</th></tr>
        <tr><td>Test</td><td>5</td></tr></table></div></section></article>"""
        pages = RecordingTransport(
            {
                ("GET", url): http_response(url, summary.encode(), "text/html"),
                ("GET", article_url): http_response(
                    article_url, body.encode(), "text/html"
                ),
            }
        )
        client = replay_client(pages, {})
        meta = {"arxiv_id": version}
        with RuntimeContext(env={}, asset_profile="none") as context:
            raw = client.fetch_raw_fulltext(_doi(version), meta, context=context)
            article = client.to_article_model(meta, raw, context=context)
        sources = raw.content.source_inputs.sources
        page = verified_abstract(sources)
        self.assertIsNotNone(page)
        self.assertTrue(catalogue_table(page, page.table))
        self.assertFalse(catalogue_table(page, sources.roots["primary"].table))
        self.assertEqual(len(catalogue_icons(page, article)), 2)
        self.assertEqual(article.metadata.title, "A real break")
        self.assertFalse(
            title_matches(sources.roots["primary"].h1, article.metadata.title)
        )
        self.assertEqual(audit_source(raw.content, article)["checks"]["issues"], [])
        tampered = deepcopy(article)
        tampered.metadata.license_urls.clear()
        self.assertEqual(len(catalogue_icons(page, tampered)), 1)
        report = audit_source(raw.content, tampered)
        self.assertIn(
            "metadata_mismatch", {i["code"] for i in report["checks"]["issues"]}
        )
        bookmark = page.select_one(".bookmarks img")
        bookmark["src"] = "/html/example/plot.png"
        report = audit_source(raw.content, article)
        self.assertIn(
            "source_unclaimed", {i["code"] for i in report["checks"]["issues"]}
        )
        page.select_one(".arxividv a")["href"] = url.replace("v1", "v2")
        self.assertIsNone(verified_abstract(sources))

    def test_constructed_byline_footnotes_require_the_whole_versioned_row(self):
        import json
        from copy import deepcopy

        from paper_fetch.models.codec import article_from_payload
        from tests.support.verification.source_audit import audit_source

        def footnote(key, number, text):
            return f"""<span id="{key}" class="ltx_note ltx_role_footnote">
            <sup class="ltx_note_mark">{number}</sup><span class="ltx_note_outer">
            <span class="ltx_note_content"><sup class="ltx_note_mark">{number}</sup>
            <span class="ltx_tag ltx_tag_note">{number}</span> {text}</span></span></span>"""

        version = "2401.00001v1"
        url, full = canonical_arxiv_abs_url(version), canonical_arxiv_html_url(version)
        authors = ["Amy West", "Leo Rao", "Joy North", "Ari Gray", "Bo Wang"]
        funding = "This work was partially supported by Grant 3."
        prose = (
            "This observation was partially supported by the first experiment. " * 60
        )
        body = f"""<article class="ltx_document"><h1 class="ltx_title_document">Growth</h1>
        <div class="ltx_authors">
        <span class="ltx_creator ltx_role_author"><span class="ltx_personname">Amy West{footnote("a", 1, "Equal contributions.")}</span></span>
        <span class="ltx_creator ltx_role_author"><span class="ltx_personname">Leo Rao<span
        class="ltx_note ltx_role_footnotemark"><sup class="ltx_note_mark">2</sup>
        <span class="ltx_note_outer"><span class="ltx_note_content">
        <sup class="ltx_note_mark">2</sup><span class="ltx_note_type">Footnote:</span>
        <span class="ltx_tag ltx_tag_note">2</span></span></span></span></span>
        <span class="ltx_author_notes"><span class="ltx_contact ltx_role_affiliation" id="row">
        <span class="ltx_contact_name">Affiliation: </span><span class="ltx_text ltx_font_bold">Joy North, Ari Gray{footnote("b", 2, "Corresponding authors.")}, Bo Wang</span></span>
        <span class="ltx_contact ltx_role_affiliation">Botany Laboratory</span></span></span></div>
        <section class="ltx_section"><h2 class="ltx_title">Results</h2><p>{prose}</p></section>
        <section class="ltx_section"><h2 class="ltx_title">Acknowledgments</h2>
        <div class="ltx_para"><p class="ltx_p">{funding}</p></div></section>
        <section class="ltx_bibliography"><h2 class="ltx_title">References</h2></section></article>"""

        def replay(names):
            abstract = abstract_html(version, title="Growth", authors=names)
            pages = RecordingTransport(
                {
                    ("GET", url): http_response(url, abstract, "text/html"),
                    ("GET", full): http_response(full, body.encode(), "text/html"),
                }
            )
            client = replay_client(pages, {})
            meta = {"arxiv_id": version}
            with RuntimeContext(env={}, asset_profile="none") as context:
                raw = client.fetch_raw_fulltext(_doi(version), meta, context=context)
                article = client.to_article_model(meta, raw, context=context)
            self.assertEqual([call["url"] for call in pages.calls], [url, full])
            return raw.content, article_from_payload(json.loads(article.to_json()))

        content, article = replay(authors)
        data = article.metadata
        self.assertEqual(data.authors, authors)
        self.assertEqual([u.text for u in data.affiliations], ["Botany Laboratory"])
        self.assertEqual(
            [(n.role, n.author_ids) for n in data.author_notes],
            [("correspondence", ["author-4"])],
        )
        self.assertEqual(data.contributions[0].author_ids, ["author-1"])
        self.assertTrue(data.author_records[0].equal_contribution)
        self.assertEqual(
            [a.display_name for a in data.author_records if a.corresponding],
            ["Ari Gray"],
        )
        self.assertEqual(
            [(f.source_text, f.recipient_ids) for f in data.funding], [(funding, [])]
        )
        text = article.to_ai_markdown(max_tokens="full_text")
        self.assertIn("Leo Rao<sup>2</sup>", text)
        self.assertNotIn("Footnote:", text)
        self.assertIn("**Joy North, Ari Gray<sup>2</sup>, Bo Wang**", text)
        self.assertEqual(text.count("Equal contributions."), 1)
        self.assertEqual(text.count("Corresponding authors."), 1)
        self.assertLess(text.index("Acknowledgments"), text.index(funding))
        self.assertEqual(audit_source(content, article)["checks"]["issues"], [])
        wrong = deepcopy(article)
        wrong.metadata.author_notes[0].author_ids = ["author-2"]
        issues = audit_source(content, wrong)["checks"]["issues"]
        self.assertIn("attribution_mismatch", {i["code"] for i in issues})

        for alternate in (authors[:-1] + ["Ed Young"], ["Ed Young"] + authors[1:]):
            with self.subTest(alternate=alternate):
                _, alternate_article = replay(alternate)
                self.assertEqual(alternate_article.metadata.authors, authors[:2])
                self.assertFalse(alternate_article.metadata.author_notes[0].author_ids)
                self.assertEqual(
                    alternate_article.metadata.affiliations[0].text,
                    ", ".join(authors[2:]),
                )
                self.assertIn(
                    "Corresponding authors.",
                    alternate_article.to_ai_markdown(max_tokens="full_text"),
                )

    def test_constructed_catalogue_dash_requires_both_original_titles(self):
        from tests.support.verification.latexml import title_matches

        heading = BeautifulSoup(
            "<head><title>A - B</title></head><body><h1>A - B</h1></body>", "lxml"
        )
        page = BeautifulSoup(
            """<meta name="citation_title" content="A -- B"><div id="abs">
            <h1 class="title"><span class="descriptor">Title:</span>A -- B</h1></div>""",
            "lxml",
        )
        self.assertTrue(title_matches(heading.h1, "A -- B", page))
        self.assertFalse(title_matches(heading.h1, "A -- B"))
        self.assertFalse(title_matches(heading.h1, "A -- C", page))
        page.h1.string = "A - B"
        self.assertFalse(title_matches(heading.h1, "A -- B", page))
        page.h1.string = "A -- B"
        heading.title.string = "Unrelated"
        self.assertFalse(title_matches(heading.h1, "A -- B", page))

    def test_constructed_contribution_keeps_the_following_code_link(self):
        html = """<article class="ltx_document"><div class="ltx_authors">
        <span class="ltx_creator ltx_role_author"><span class="ltx_personname">Ari Gray</span>
        <span class="ltx_note ltx_thanks_contribution ltx_role_thanks" id="note">
        <span class="ltx_note_outer"><span class="ltx_note_content">
        <sup class="ltx_note_mark">*</sup>Equal contributions.<br class="ltx_break">
        Code: <a href="https://example.org/code">archive</a></span></span></span></span></div>
        <section><p>Study details.</p></section></article>"""

        def extract(body):
            return _arxiv_html._extract_arxiv_html_markdown(
                body, "https://arxiv.org/html/2401.00001v1", metadata={}
            )

        result = extract(html)
        (statement,) = result.merged_metadata["contributions"]
        self.assertEqual(statement["author_ids"], ["author-1"])
        self.assertEqual(statement["role"], "equal_contribution")
        self.assertEqual(
            statement["source_text"], "Equal contributions.\nCode: archive"
        )
        self.assertEqual(statement["links"], ["https://example.org/code"])
        self.assertEqual(
            result.markdown_text.count("[archive](https://example.org/code)"), 1
        )
        other = extract(html.replace("Equal contributions.", "Contributed code."))
        self.assertFalse(other.merged_metadata.get("contributions"))
        self.assertIn("Contributed code.", other.markdown_text)

    def test_constructed_keywords_do_not_own_a_later_appendix_overview(self):
        markup = """<article class="ltx_document"><div class="ltx_keywords">
        <h6 class="ltx_title ltx_title_keywords">Keywords:</h6>Biology, Models</div>
        <section class="ltx_section"><h2 class="ltx_title">Results</h2>
        <div class="ltx_keywords"><h6 class="ltx_title_keywords">Keywords:</h6>Literal phrase</div>
        <p>Body text.</p></section><section class="ltx_bibliography" id="bib"></section>
        <div class="ltx_para" id="overview"><p class="ltx_p">More information
        <a class="ltx_ref" href="#A1">A</a>.</p></div>
        <section id="A1" class="ltx_appendix"><h2 class="ltx_title">Appendix A</h2>
        <p>Details.</p></section></article>"""
        link = '<a class="ltx_ref" href="#A1">A</a>'
        for variant, expected in (
            (link, "back_matter"),
            ("A", "body"),
            (link.replace("#A1", "https://example.org/#A1"), "body"),
        ):
            with self.subTest(variant=variant):
                extraction = _arxiv_html._extract_arxiv_html_markdown(
                    markup.replace(link, variant),
                    "https://arxiv.org/html/2401.00001v1",
                    metadata={},
                )
                self.assertEqual(
                    extraction.merged_metadata["keywords"], ["Biology", "Models"]
                )
                self.assertIn("Literal phrase", extraction.markdown_text)
                sections = extraction.body_sections
                self.assertEqual(sections[0].kind, "front_matter")
                intro = next(s for s in sections if "More information" in s.text)
                self.assertEqual(intro.kind, expected)
                self.assertIsNone(intro.continuation_of)
                self.assertIsNone(intro.parent_id)
                self.assertEqual(
                    sections[sections.index(intro) + 1].heading, "Appendix A"
                )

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
        soup = BeautifulSoup(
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
        soup = BeautifulSoup(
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

        from paper_fetch.extraction.rich_text import read_inline
        from paper_fetch.models.segments import inline_text

        markdown = inline_text(read_inline(soup.math))

        self.assertEqual(
            markdown,
            r"$$P(A(1,x,y)\text{ is a quota violation for $x>x_{\tau}$})$$",
        )

    def test_arxiv_ragged_table_retains_actual_rows_and_reports_missing_slot(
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
        (table,) = extraction.sources.registry.objects.values()
        self.assertEqual(table.parts[0].format, "semantic_html")
        self.assertEqual(table.parts[0].status, "unresolved")
        self.assertIn("**Table 9.** Grouped scores.", markdown)
        original = BeautifulSoup(markdown, "html.parser")
        self.assertEqual(
            [
                [c.get_text(strip=True) for c in row.select("th,td")]
                for row in original.select("tr")
            ],
            [["Group", "Metric", "Score"], ["A", "Loss", "0.1"], ["B", "Accuracy"]],
        )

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
        <article class="ltx_document">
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
                placeholders=_arxiv_html._extract_arxiv_html_markdown(
                    article_html.decode(), article_url, metadata={"arxiv_id": arxiv_id}
                ).extracted_assets,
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
    def test_constructed_abstract_file_requires_matching_path_version_name_and_order(
        self,
    ):
        from paper_fetch.workflow.acceptance.source_audit import audit_supplementary

        version = "0811.2625v2"
        url = canonical_arxiv_abs_url(version)
        details = f"https://arxiv.org/src/{version}/anc"

        def link(path, name):
            return f'<a class="anc-file-name" href="{details}/{path}">{name}</a>'

        first, second = (
            link("a/data.csv", "a/data.csv"),
            link("b/data.csv", "b/data.csv"),
        )
        index = f"""<div id="content"><h2>Ancillary files for <a href="{url}">{version}</a></h2>
        There are 2 ancillary files {first}{second}</div>"""
        for variants in (
            (first.replace("v2/anc", "v1/anc") + second),
            link("a/data.csv", "b/data.csv") + second,
            link("other/data.csv", "other/data.csv") + second,
            second + first,
        ):
            with self.subTest(controls=variants):
                page = (
                    abstract_html(version)
                    + f"""
                    <div id="content"><div class="ancillary">
                    <a href="{details}">All files</a>{variants}</div></div>""".encode()
                )
                pages = RecordingTransport(
                    {
                        ("GET", url): http_response(url, page, "text/html"),
                        ("GET", details): http_response(
                            details, index.encode(), "text/html"
                        ),
                    }
                )
                client = replay_client(pages, {})
                with RuntimeContext(env={}) as context:
                    result, _ = client.fetch_supplementary(
                        _doi(version), {"arxiv_id": version}, None, context=context
                    )
                report = audit_supplementary(result, "arxiv")
                codes = {issue["code"] for issue in report["checks"]["issues"]}
                self.assertIn("source_entry_missing", codes)
                self.assertFalse(result.discovery_complete)
                self.assertEqual(
                    [a["source_path"] for a in result.assets],
                    ["a/data.csv", "b/data.csv"],
                )
                self.assertEqual([call["url"] for call in pages.calls], [url, details])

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
                    soup = BeautifulSoup(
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
    soup = BeautifulSoup(html, "lxml")
    assert _arxiv_authors.arxiv_byline(soup.article, "")["authors"] == [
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
    from paper_fetch.extraction.rich_text import read_inline
    from paper_fetch.models.segments import inline_text

    assert "$x^2$" in inline_text(read_inline(caption))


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
    <section><h3>References</h3><p>The report reads: An error in the conversion from LaTeX to XML has occurred.</p><pre>literal $$code$$</pre></section>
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
    assert payload.content.diagnostics["extraction"]["formula_block_count"] == 1
    assert "literal $$code$$" in md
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


def test_constructed_byline_after_keywords_requires_complete_names_and_unit_labels():
    from copy import deepcopy

    from tests.support.verification.source_audit import audit_source

    version = "2401.00001v1"
    title = "Plant trial"
    names = ["Bo Yu", "Amy Smith"]
    badge = '<img class="ltx_graphics ltx_img_square" id="g" alt="[Uncaptioned image]" src="badge.png">'
    original = f"""<article class="ltx_document"><h1 class="ltx_title_document">{badge}{title}</h1>
    <div class="ltx_authors"><span class="ltx_creator ltx_role_author">
    <span class="ltx_author_notes"><span class="ltx_author_notes_content">
    <span class="ltx_contact ltx_role_email"><span class="ltx_contact_name">Correspondence to:</span>
    <a href="mailto:group@example.invalid">group@example.invalid</a></span></span></span></span></div>
    <div class="ltx_abstract"><h6 class="ltx_title ltx_title_abstract">Abstract</h6><p class="ltx_p">A plant trial.</p></div>
    <div class="ltx_keywords"><h6 class="ltx_title ltx_title_keywords">Keywords:</h6>Plants</div>
    <div class="ltx_para" id="printed"><p class="ltx_p">
    <span class="ltx_text ltx_font_bold" id="n1">Bo Yu<sup class="ltx_sup">♠</sup></span> 
    <span class="ltx_text ltx_font_bold" id="n2">Amy Smith<sup class="ltx_sup">♠</sup><sup class="ltx_sup"><span class="ltx_font_italic">†</span></sup></span>
    <br class="ltx_break"><sup class="ltx_sup" id="u1">♠</sup>Botany School <sup class="ltx_sup" id="u2"><span class="ltx_font_italic">†</span></sup>Field Centre
    <br class="ltx_break"><span class="ltx_text ltx_font_typewriter">group@example.invalid</span>
    <br class="ltx_break"><a class="ltx_ref ltx_url" href="https://example.org/work">Project</a></p></div>
    <section class="ltx_section" id="main"><h2 class="ltx_title">Study</h2>
    <p>{"The trial measured plant growth in the field. " * 95}</p></section></article>"""
    catalog = abstract_html(version, title=title, authors=names)
    catalog += f'<meta name="citation_title" content="{title}">'.encode()
    landing, full = canonical_arxiv_abs_url(version), canonical_arxiv_html_url(version)
    pages = RecordingTransport(
        {
            ("GET", landing): http_response(landing, catalog, "text/html"),
            ("GET", full): http_response(full, original.encode(), "text/html"),
        }
    )
    client = replay_client(pages, {})
    meta = {"doi": _doi(version), "arxiv_id": version}
    with RuntimeContext(env={}, asset_profile="none") as context:
        raw = client.fetch_raw_fulltext(meta["doi"], meta, context=context)
        article = client.to_article_model(meta, raw, context=context)
    assert [call["url"] for call in pages.calls] == [landing, full]
    assert not article.assets
    data = article.metadata
    assert data.authors == names and [
        c.source_selector for c in data.author_records
    ] == ["#n1", "#n2"]
    one, two = data.affiliations
    assert (one.source_selector, one.source_label, one.text) == (
        "#u1",
        "♠",
        "Botany School",
    )
    assert (two.source_selector, two.source_label, two.text) == (
        "#u2",
        "†",
        "Field Centre",
    )
    assert [c.affiliation_ids for c in data.author_records] == [
        [one.affiliation_id],
        [one.affiliation_id, two.affiliation_id],
    ]
    (note,) = data.author_notes
    assert note.role == "email" and not note.author_ids
    assert note.links == ["mailto:group@example.invalid"]
    (printed,) = [s for s in article.sections if s.source_selector == "#printed"]
    assert printed.kind == "front_matter" and not printed.parent_id
    assert (
        "group@example.invalid" in printed.text
        and "[Project](https://example.org/work)" in printed.text
    )
    assert "†" in printed.text and printed.text.count("♠") == 3
    assert not audit_source(raw.content, article)["checks"]["issues"]
    wrong = deepcopy(article)
    wrong.metadata.author_records[1].affiliation_ids.clear()
    assert "attribution_mismatch" in {
        i["code"] for i in audit_source(raw.content, wrong)["checks"]["issues"]
    }
    summary = {"arxiv_id": version, "authors": names, "title": title}
    for page, source in (
        (None, original),
        ({**summary, "authors": names[::-1]}, original),
        ({**summary, "arxiv_id": "2401.00001v2"}, original),
        (summary, original.replace('id="u1">♠', 'id="u1">♣')),
        (summary, original.replace("ltx_keywords", "other")),
    ):
        retained = client._extract_html_payload(
            meta, source.encode(), full, "text/html", catalogue=page
        )
        other = client.to_article_model(meta, retained)
        assert not other.metadata.author_records and not other.metadata.affiliations
        assert any(
            s.kind == "body" and "Field Centre" in s.text for s in other.sections
        )


def test_constructed_trailing_acknowledgment_and_impact_keep_separate_origins():
    from copy import deepcopy

    from tests.support.arxiv_graphic_replay import arxiv_html_payload
    from tests.support.verification.source_audit import audit_source

    chapter = """<section class="ltx_section" id="S">
    <h2 class="ltx_title"><span class="ltx_tag ltx_tag_section">1</span> Results</h2>
    <p>Study results.</p></section>"""
    thanks = """<section class="ltx_section" id="thanks">
    <h2 class="ltx_title ltx_title_section">Acknowledgment</h2>
    <div class="ltx_para"><p class="ltx_p">We thank the team.</p></div></section>"""
    impact = """<section class="ltx_section" id="impact">
    <h2 class="ltx_title ltx_title_section">Impact Statement</h2>
    <div class="ltx_para"><p class="ltx_p">The method reduces power usage.</p></div></section>"""
    bibliography = """<section id="bib" class="ltx_bibliography">
    <h2 class="ltx_title ltx_title_bibliography">References</h2></section>"""

    def read(text):
        raw = '<article class="ltx_document"><h1>Energy</h1>' + text + "</article>"
        client, content, payload = arxiv_html_payload(
            "2401.00001v1", "https://arxiv.org/html/2401.00001v1", raw.encode()
        )
        return content, client.to_article_model(content.merged_metadata, payload)

    for tail in (
        thanks + impact,
        impact + thanks.replace("Acknowledgment", "Acknowledgments"),
    ):
        content, article = read(chapter + tail + bibliography)
        end = [
            s
            for s in article.sections
            if s.heading.startswith(("Impact", "Acknowledg"))
        ]
        assert len(end) == 2
        assert all(s.kind == s.region == "back_matter" and not s.parent_id for s in end)
        markdown = article.to_ai_markdown(max_tokens="full_text")
        for s in end:
            assert markdown.count(s.text) == 1
            assert s.source_selector.startswith(
                "#impact" if s.heading.startswith("Impact") else "#thanks"
            )
        assert markdown.index(end[0].text) < markdown.index(end[1].text)
        assert not audit_source(content, article)["checks"]["issues"]
        for item in end:
            damaged = deepcopy(article)
            next(
                s for s in damaged.sections if s.section_id == item.section_id
            ).kind = "body"
            assert "section_owner_mismatch" in {
                i["code"] for i in audit_source(content, damaged)["checks"]["issues"]
            }

    numbered = impact.replace(
        "Impact Statement",
        '<span class="ltx_tag ltx_tag_section">2</span> Impact Statement',
    )
    for raw in (
        chapter + numbered + bibliography,
        chapter.replace("</section>", impact + "</section>") + bibliography,
        impact + chapter + bibliography,
        chapter + impact,
    ):
        _, article = read(raw)
        (ordinary,) = [s for s in article.sections if "Impact Statement" in s.heading]
        assert ordinary.kind == ordinary.region == "body"
        assert ordinary.text == "The method reduces power usage."

    grouped_thanks = """<section class="ltx_section" id="Sx1">
    <h2 class="ltx_title ltx_title_section">Acknowledgements</h2>
    <div class="ltx_para"><p class="ltx_p">We thank several contributors:</p>
    <ul class="ltx_itemize"><li class="ltx_item"><span class="ltx_tag ltx_tag_item">•</span>
    <div class="ltx_para"><p class="ltx_p">First reviewer.</p></div></li></ul></div></section>"""
    grouped_impact = """<section class="ltx_section" id="Sx2">
    <h2 class="ltx_title ltx_title_section">Impact Statement</h2>
    <div class="ltx_para"><p class="ltx_p">Broader implications.</p></div>
    <section class="ltx_subsection" id="Sx2.SSx1">
    <h3 class="ltx_title ltx_title_subsection">Societal Implications</h3>
    <div class="ltx_para"><ul class="ltx_itemize"><li class="ltx_item">
    <span class="ltx_tag ltx_tag_item">•</span>
    <div class="ltx_para"><p class="ltx_p">Wider access.</p></div></li></ul></div></section>
    <section class="ltx_subsection" id="Sx2.SSx2">
    <h3 class="ltx_title ltx_title_subsection">Ethical Considerations</h3>
    <div class="ltx_para"><ul class="ltx_itemize"><li class="ltx_item">
    <span class="ltx_tag ltx_tag_item">•</span>
    <div class="ltx_para"><p class="ltx_p">Fairness review.</p></div></li></ul></div></section></section>"""
    content, article = read(chapter + grouped_thanks + grouped_impact + bibliography)
    declared = [s for s in article.sections if s.heading not in {"Energy", "1 Results"}]
    assert [(s.heading, s.kind, s.region) for s in declared] == [
        ("Acknowledgements", "back_matter", "back_matter"),
        ("Impact Statement", "back_matter", "back_matter"),
        ("Societal Implications", "back_matter", "back_matter"),
        ("Ethical Considerations", "back_matter", "back_matter"),
    ]
    assert declared[0].parent_id is None and declared[1].parent_id is None
    assert declared[2].parent_id == declared[3].parent_id == declared[1].section_id
    assert not audit_source(content, article)["checks"]["issues"]
    for item in declared:
        damaged = deepcopy(article)
        next(
            s for s in damaged.sections if s.section_id == item.section_id
        ).kind = "body"
        assert "section_owner_mismatch" in {
            i["code"] for i in audit_source(content, damaged)["checks"]["issues"]
        }
    numbered_sub = grouped_impact.replace(
        "Societal Implications",
        '<span class="ltx_tag ltx_tag_subsection">2.1</span> Societal Implications',
    )
    table_sub = grouped_impact.replace(
        "</ul></div></section>",
        '</ul></div><figure class="ltx_table"><table class="ltx_tabular"><tr><td>1</td></tr></table></figure></section>',
        1,
    )
    for variant in (numbered_sub, table_sub):
        _, other = read(chapter + variant + bibliography)
        impact_sec = next(s for s in other.sections if "Impact Statement" in s.heading)
        assert impact_sec.kind == impact_sec.region == "body"


def test_constructed_keyword_affiliation_notice_keeps_one_marker_without_author_guessing():
    from copy import deepcopy

    from tests.support.arxiv_graphic_replay import arxiv_html_payload
    from tests.support.verification.source_audit import audit_source

    version = "2401.00001v1"
    url = "https://arxiv.org/html/" + version
    raw = f"""<article class="ltx_document">
    <h1 class="ltx_title ltx_title_document">Inference Framework</h1>
    <div class="ltx_authors">
    <span class="ltx_creator ltx_role_author"><span class="ltx_personname">Alex Li</span>
    <span class="ltx_author_notes"><span class="ltx_author_notes_content">
    <span class="ltx_contact ltx_role_affiliation"><span class="ltx_contact_name">Affiliation:</span>Lab One</span>
    </span></span></span>
    <span class="ltx_creator ltx_role_author"><span class="ltx_personname">Sam Xu</span>
    <span class="ltx_author_notes"><span class="ltx_author_notes_content">
    <span class="ltx_contact ltx_role_affiliation"><span class="ltx_contact_name">Affiliation:</span>Lab Two</span>
    </span></span></span></div>
    <div class="ltx_abstract" id="abstract1"><h6 class="ltx_title ltx_title_abstract">Abstract</h6>
    <p class="ltx_p">Method overview.</p></div>
    <div class="ltx_keywords"><h6 class="ltx_title ltx_title_keywords">Keywords: </h6>Machine Learning, ICML</div>
    <span class="ltx_note ltx_role_affiliationnotice" id="id3"><sup class="ltx_note_mark">†</sup>
    <span class="ltx_note_outer"><span class="ltx_note_content"><sup class="ltx_note_mark">†</sup><span class="ltx_note_type">affiliationnotice: </span>Equal contribution</span></span></span>
    <section class="ltx_section" id="S1"><h2 class="ltx_title ltx_title_section">
    <span class="ltx_tag ltx_tag_section">1 </span>Introduction</h2>
    <div class="ltx_para"><p class="ltx_p">{"Study body paragraph with concrete measurements. " * 60}</p></div></section>
    </article>"""
    catalogue = {
        "arxiv_id": version,
        "title": "Inference Framework",
        "authors": ["Alex Li", "Sam Xu"],
    }
    for page in (catalogue, None):
        client, content, _ = arxiv_html_payload(version, url, raw.encode())
        payload = client._extract_html_payload(
            {"doi": _doi(version), "arxiv_id": version},
            raw.encode(),
            url,
            "text/html",
            catalogue=page,
        )
        article = client.to_article_model(
            {"doi": _doi(version), "arxiv_id": version}, payload
        )
        markdown = article.to_ai_markdown(max_tokens="full_text")
        assert "affiliationnotice" not in markdown
        assert "<sup>†</sup><sup>†</sup>" not in markdown
        assert markdown.count("<sup>†</sup> Equal contribution") == 1
        assert (
            markdown.index("Keywords:")
            < markdown.index("<sup>†</sup> Equal contribution")
            < markdown.index("1 Introduction")
        )
        assert not article.metadata.contributions
        assert not any(a.equal_contribution for a in article.metadata.author_records)
        (notice,) = [s for s in article.sections if s.source_selector == "#id3"]
        assert (notice.kind, notice.region, notice.heading, notice.parent_id) == (
            "back_matter",
            "back_matter",
            "Notes",
            None,
        )
        assert not audit_source(payload.content, article)["checks"]["issues"]
        misplaced = deepcopy(article)
        next(s for s in misplaced.sections if s.source_selector == "#id3").kind = "body"
        assert "section_owner_mismatch" in {
            i["code"]
            for i in audit_source(payload.content, misplaced)["checks"]["issues"]
        }
        dropped = deepcopy(article)
        dropped.sections = [s for s in dropped.sections if s.source_selector != "#id3"]
        assert "block_missing" in {
            i["code"]
            for i in audit_source(payload.content, dropped)["checks"]["issues"]
        }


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
            source_url=landing,
            extracted_assets=[
                {
                    "url": url,
                    "kind": "figure",
                    "heading": "Figure 1",
                    "anchor_key": "F1",
                    "object_id": "obj_F1",
                    "representation_id": "rep_F1",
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
        assert (asset["object_id"], asset["representation_id"]) == ("obj_F1", "rep_F1")
        assert Path(asset["path"]).read_bytes() == body
        assert any(
            a["reason"] == "arxiv_source_archive_too_large"
            for a in asset["recovery_attempts"]
        )
        assert not context.asset_budget.cancelled
        assert context.asset_budget.snapshot()["reserved_bytes"] == 0
        assert not list(tmp_path.rglob("*.part"))


def test_constructed_unlabelled_title_page_needs_matching_version_byline_and_abstract():
    from copy import deepcopy

    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.source_snapshot import SourceSnapshotBundle
    from tests.support.verification.source_audit import audit_source

    version = "2401.00001v1"
    doi = _doi(version)
    meta = {"doi": doi, "arxiv_id": version}
    url, full = canonical_arxiv_abs_url(version), canonical_arxiv_html_url(version)
    title = "Plant Growth"
    authors = ["Amy West", "Bo Chen"]
    summary = r"An observation of $\mathbb Q/ \mathbb Z$."
    catalogue = abstract_html(version, title=title, authors=authors, summary=summary)
    prose = (
        "An observation under changing temperatures confirms the reported measurements. "
        * 58
    )
    body = rf"""<article class="ltx_document">
    <div class="ltx_logical-block" id="cover"><div class="ltx_para">
    <p class="ltx_p ltx_align_center"><span class="ltx_text">Plant<br class="ltx_break">Growth</span></p>
    <p class="ltx_p ltx_align_center"><span class="ltx_text">Amy West<sup class="ltx_sup">1</sup>, Bo Chen<sup class="ltx_sup">1</sup></span></p>
    <p class="ltx_p ltx_align_center"><sup class="ltx_sup">1</sup><span class="ltx_text ltx_font_italic">Botany lab</span></p>
    </div></div>
    <div class="ltx_para ltx_noindent" id="opening"><p class="ltx_p">An observation of <math class="ltx_Math" alttext="\mathbb{{Q}}/\mathbb{{Z}}"><semantics><mrow><mi>ℚ</mi><mo>/</mo><mi>ℤ</mi></mrow><annotation encoding="application/x-tex">\mathbb{{Q}}/\mathbb{{Z}}</annotation></semantics></math>.</p></div>
    <div class="ltx_pagination"></div><nav class="ltx_TOC">Navigation</nav>
    <section class="ltx_section"><h2>Results</h2><p>Plant Growth</p><p>{prose}</p></section></article>"""
    pages = RecordingTransport(
        {
            ("GET", url): http_response(url, catalogue, "text/html"),
            ("GET", full): http_response(full, body.encode(), "text/html"),
        }
    )
    client = replay_client(pages, {})
    with RuntimeContext(env={}, asset_profile="none") as context:
        raw = client.fetch_raw_fulltext(doi, meta, context=context)
        article = client.to_article_model(meta, raw, context=context)
        snapshot = SourceSnapshotBundle.capture("arxiv", doi, meta, raw.content)
        replayed = extract_source_payload(client, snapshot, context)
        restored = client.to_article_model(meta, replayed, context=context)
    assert [call["url"] for call in pages.calls] == [url, full]
    assert [(s.kind, s.source_selector) for s in article.sections[:2]] == [
        ("front_matter", "#cover"),
        ("abstract", "#opening"),
    ]
    opts = dict(max_tokens="full_text", asset_profile="none", include_refs="all")
    markdown = article.to_ai_markdown(**opts)
    assert restored.to_ai_markdown(**opts) == markdown
    front, separator, text = markdown.partition("\n---\n")
    assert separator and front.count(f'title: "{title}"') == 1
    assert text.count(title) == 2 and text.index(title) < text.index(
        "Botany lab"
    ) < text.rindex(title)
    assert (
        markdown.count("An observation of") == 1 and markdown.count("<sup>1</sup>") == 3
    )
    assert r"$\mathbb{Q}/\mathbb{Z}$" in markdown
    assert not audit_source(raw.content, article)["checks"]["issues"]
    broken = deepcopy(article)
    broken.sections[1].kind = "body"
    assert "section_owner_mismatch" in {
        i["code"] for i in audit_source(raw.content, broken)["checks"]["issues"]
    }

    proof = dict(meta, title=title, authors=authors, abstract=summary)
    for other, data in (
        (None, body),
        ({**proof, "arxiv_id": "2401.00001v2"}, body),
        ({**proof, "authors": authors[::-1]}, body),
        ({**proof, "title": "Other"}, body),
        ({**proof, "abstract": summary.replace(" Q", " R")}, body),
        (proof, body.replace("ltx_TOC", "other")),
        (
            proof,
            body.replace(
                'class="ltx_text">Plant',
                'class="ltx_text"><a href="details">More</a>Plant',
            ),
        ),
    ):
        kept = client._extract_html_payload(
            meta, data.encode(), full, "text/html", catalogue=other
        ).content
        assert not any(s.kind == "abstract" for s in kept.body_sections)
        assert (
            kept.markdown_text.index("Plant")
            < kept.markdown_text.index("Botany lab")
            < kept.markdown_text.index("An observation of")
        )
