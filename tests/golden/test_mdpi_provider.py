from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from urllib.parse import urljoin

import pytest

from paper_fetch.models.builders import article_from_markdown
from paper_fetch.models.markdown import iter_markdown_images
from paper_fetch.providers import _mdpi_markdown
from paper_fetch.providers.mdpi import MdpiClient
from paper_fetch.runtime import RuntimeContext
from paper_fetch.targeted_assets import context_from_manifest, fetch_selected_assets
from paper_fetch.tracing import trace_event
from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.golden_criteria import golden_criteria_asset, golden_criteria_sample_for_doi
from tests.support._atypon_browser_workflow_provider_support import (
    AssetTransport,
    AtyponBrowserWorkflowProviderTestCase,
    _typed_raw_payload,
)
from tests.support._paper_fetch_support import http_response
from tests.support.canonical_content import (
    mdpi_external_table_sources,
    source_caption_runs,
    source_soup,
)
from tests.support.object_content import rendered_tables
from tests.support.scientific_content import scientific_text_key
from tests.support.test_evidence import evidence_cache as cache
from tests.support.wiley_page_assets import png_bytes

MDPI_STRUCTURE_DOI = "10.3390/membranes15030093"
MDPI_TABLE_DOI = "10.3390/su12072826"
MDPI_FORMULA_DOI = "10.3390/math11030657"
MDPI_FIGURE_DOI = "10.3390/rs16010010"
MDPI_SUPPLEMENTARY_DOI = "10.3390/s23010001"
MDPI_REFERENCES_DOI = "10.3390/w15040758"
MDPI_PDF_FALLBACK_DOI = "10.3390/en16186655"
MDPI_EXTRA_STRUCTURE_DOIS = (
    "10.3390/foods10081757",
    "10.3390/ijerph18094484",
)
MDPI_HTML_DOIS = (
    MDPI_STRUCTURE_DOI,
    MDPI_TABLE_DOI,
    MDPI_FORMULA_DOI,
    MDPI_FIGURE_DOI,
    MDPI_SUPPLEMENTARY_DOI,
    MDPI_REFERENCES_DOI,
    *MDPI_EXTRA_STRUCTURE_DOIS,
)


def _fixture_metadata(doi: str) -> dict[str, object]:
    sample = golden_criteria_sample_for_doi(doi)
    return {
        "doi": doi,
        "title": sample.get("title"),
        "landing_page_url": sample.get("source_url") or sample.get("landing_url"),
    }


def _fixture_source_url(doi: str) -> str:
    sample = golden_criteria_sample_for_doi(doi)
    return str(sample.get("source_url") or sample.get("landing_url") or "")


def _fixture_html(doi: str) -> str:
    return golden_criteria_asset(doi, "original.html").read_text(
        encoding="utf-8",
        errors="ignore",
    )


def _fixture_html_payload(doi: str):
    html = _fixture_html(doi)
    source_url = _fixture_source_url(doi)
    return _typed_raw_payload(
        provider="mdpi",
        source_url=source_url,
        content_type="text/html",
        body=html.encode("utf-8"),
        route="html",
        events=[trace_event("fulltext", "mdpi_html", "ok")],
    )


def _markdown_image_alts(markdown: str) -> list[str]:
    return [image.alt for image in iter_markdown_images(markdown)]


@cache
def _extract_fixture_markdown(doi: str) -> tuple[str, dict[str, object]]:
    return _mdpi_markdown.extract_markdown(
        _fixture_html(doi),
        _fixture_source_url(doi),
        metadata=_fixture_metadata(doi),
    )


@pytest.mark.parametrize(
    "doi, historical", [(MDPI_STRUCTURE_DOI, True), (MDPI_FIGURE_DOI, False)]
)
def test_mdpi_manifest_indexes_body_figures_before_download(
    doi, historical, tmp_path, monkeypatch
):
    fixture = golden_corpus_fixture_for_doi(doi, historical=historical)
    # Exclude copies in the separate media gallery in both archived templates.
    expected = [
        (
            "#" + image.find_parent(class_="html-fig-wrap")["id"],
            urljoin(fixture.source_url, image["data-original"]),
        )
        for image in source_soup(fixture).select(
            ".html-fig-wrap[id]:not([id^=media_]) img[data-original]"
        )
    ]
    raw = _typed_raw_payload(
        provider="mdpi",
        source_url=fixture.source_url,
        content_type="text/html",
        body=fixture.raw_path.read_bytes(),
        route="html",
    )
    client = MdpiClient(None, {})
    monkeypatch.setattr(client, "fetch_raw_fulltext", lambda *args, **kwargs: raw)
    article = client.fetch_result(doi, _fixture_metadata(doi), None).article
    from tests.support.fetch_fixtures import published_reading

    record, manifest = published_reading(
        tmp_path, article, profile="none", content=raw.content
    )
    assert not record.acceptance.fidelity.delivery_issue_codes
    state = context_from_manifest(manifest)
    assert state.discovery_complete
    figures = [
        a for a in state.assets if a["kind"] == "figure" and not a.get("parent_role")
    ]
    assert [(asset["anchor_key"], asset["url"]) for asset in figures] == expected
    tables = [a for a in state.assets if a["kind"] == "table"]
    source = source_soup(fixture)
    assert len(tables) == len(source.select(".html-table-wrap[id]:not([id^=media_])"))
    assert all(a["no_binary_required"] for a in tables)
    for entry in tables:
        obj = article.object_registry.objects[entry["asset_id"]]
        assert obj.parts and obj.table_body_status in {"exact", "normalized"}
    lines = (manifest.parent / "body.md").read_text().splitlines()
    for asset in figures:
        (pos,) = asset["body_positions"]
        line = lines[pos["line"] - 1][pos["column"] - 1 :]
        assert next(iter_markdown_images(line)).url == asset["url"]

    second = figures[1]
    target = second.get("download_url") or second["url"]
    # The source page supplies the identity and URL. Supply a complete controlled
    # response so the same file verification runs as on a targeted transfer.
    image = png_bytes(640, 480)
    transport = AssetTransport(
        {("GET", target): http_response(target, image, "image/png")}
    )
    with RuntimeContext(
        env={}, transport=transport, clients={"mdpi": MdpiClient(transport, {})}
    ) as runtime:
        result = fetch_selected_assets(
            state,
            asset_ids=[second["asset_id"]],
            output_dir=str(tmp_path / "selected"),
            runtime=runtime,
        )
    (selected,) = result["results"]
    assert selected["asset_id"] == second["asset_id"] and selected["status"] == "ok"
    assert selected["body_positions"] == second["body_positions"]
    assert selected["sha256"] == sha256(image).hexdigest()
    assert Path(selected["path"]).read_bytes() == image
    assert [call["url"] for call in transport.calls] == [target]


@pytest.mark.parametrize(
    "doi, figures, tables",
    [
        (MDPI_PDF_FALLBACK_DOI, 33, 12),
        (MDPI_STRUCTURE_DOI, 13, 4),
        (MDPI_TABLE_DOI, 5, 3),
        (MDPI_FORMULA_DOI, 5, 10),
        (MDPI_FIGURE_DOI, 11, 0),
        (MDPI_EXTRA_STRUCTURE_DOIS[0], 6, 0),
        (MDPI_REFERENCES_DOI, 15, 1),
        (MDPI_EXTRA_STRUCTURE_DOIS[1], 5, 0),
        (MDPI_SUPPLEMENTARY_DOI, 9, 8),
    ],
)
def test_mdpi_new_template_replays_inline_images_and_relocated_tables(
    doi, figures, tables
):
    fixture = golden_corpus_fixture_for_doi(doi)
    soup = source_soup(fixture)
    markdown, _ = _mdpi_markdown.extract_markdown(
        fixture.raw_path.read_text(), fixture.source_url, metadata={"doi": doi}
    )
    images = {
        image.find_parent(class_="html-fig-wrap")["id"]: image
        for image in soup.select(
            "#article-contents .html-fig-wrap button.html-media-button img"
        )
    }
    assert len(images) == figures
    rendered_images = [image.url for image in iter_markdown_images(markdown)]
    rendered_text = scientific_text_key(markdown)
    for image in images.values():
        assert urljoin(fixture.source_url, image["data-original"]) in rendered_images
        caption = image.find_parent(class_="html-fig-wrap").select_one(
            ".html-fig_description"
        )
        assert all(
            scientific_text_key(run) in rendered_text
            for run in source_caption_runs(caption)
        )

    popups = mdpi_external_table_sources(soup)
    assert len(popups) == tables
    article = soup.select_one("#article-contents")
    groups = rendered_tables(markdown)
    for popup in popups:
        caption = popup.select_one(".html-caption")
        label = caption.find("b").get_text(strip=True).rstrip(".")
        start = markdown.index(f"**{label}.**")
        owner = popup["id"].removeprefix("table_body_display_")
        if article.select_one(f'.html-p a[href="#{owner}"]'):
            callout = urljoin(fixture.source_url, f"#{owner}")
            assert f"]({callout})" in markdown[:start]
        group = next(group for group in groups if group.start > start)
        following = next((g.start for g in groups if g.start > group.start), None)
        assert all(
            scientific_text_key(run)
            in scientific_text_key(markdown[start : group.start])
            for run in source_caption_runs(caption)
        )
        assert all(
            scientific_text_key(run)
            in scientific_text_key(markdown[group.end : following])
            for note in popup.select(".html-table_foot")
            for run in source_caption_runs(note)
        )
        from tests.support.verification.markdown_evidence import MarkdownEvidence

        table_images = MarkdownEvidence(markdown[group.start : group.end].encode())
        rendered_table_urls = set(table_images.images.values())
        for image in popup.select("table img"):
            source = image.get("data-original") or image["src"]
            assert urljoin(fixture.source_url, source) in rendered_table_urls


class MdpiProviderTests(AtyponBrowserWorkflowProviderTestCase):
    def test_mdpi_browser_dom_mathjax_formulas_are_not_duplicated(self) -> None:
        html = golden_criteria_asset(
            MDPI_SUPPLEMENTARY_DOI,
            "acquisition/assets-2026-09-15/mdpi-headless-002-browser_dom.html",
        ).read_text(encoding="utf-8")
        source_url = _fixture_source_url(MDPI_SUPPLEMENTARY_DOI)
        metadata = _fixture_metadata(MDPI_SUPPLEMENTARY_DOI)
        markdown, extraction = _mdpi_markdown.extract_markdown(
            html, source_url, metadata=metadata
        )
        self.assertEqual(markdown.count("$CO_{2}$"), 2)
        self.assertNotIn("[Formula unavailable]", markdown)
        self.assertIn("$CO_{2}$ emissions in comparison", markdown)
        self.assertIn("$CO_{2}$ emissions from the building category", markdown)
        self.assertEqual(extraction["semantic_losses"]["formula_missing_count"], 0)
        article = MdpiClient(transport=None, env={}).to_article_model(
            metadata,
            _typed_raw_payload(
                provider="mdpi",
                source_url=source_url,
                content_type="text/html",
                body=html.encode(),
                route="html",
            ),
        )
        self.assertEqual(article.quality.semantic_losses.formula_missing_count, 0)
        final_markdown = article.to_ai_markdown()
        self.assertEqual(final_markdown.count("$CO_{2}$"), 2)
        self.assertNotIn("[Formula unavailable]", final_markdown)

    def test_mdpi_structure_fixture_markdown(self) -> None:
        markdown, extraction = _extract_fixture_markdown(MDPI_STRUCTURE_DOI)

        self.assertIn("# Simulation of Carbon Dioxide Absorption", markdown)
        self.assertIn("## Abstract", markdown)
        self.assertIn("1. Introduction", markdown)
        self.assertRegex(markdown, r"(?m)^## 1\. Introduction")
        self.assertGreaterEqual(len(extraction["extracted_authors"]), 5)
        self.assertNotIn("Browse Figures", markdown)

    def test_mdpi_table_fixture_markdown(self) -> None:
        markdown, _ = _extract_fixture_markdown(MDPI_TABLE_DOI)

        self.assertIn("Table 1", markdown)
        self.assertIn("ANP-Fuzzy", markdown)
        self.assertRegex(
            markdown,
            r"(?m)^\|\s*Scale\s*\|\s*Meaning Description\s*\|$",
        )
        self.assertEqual(markdown.count("1–9 Scaling method in judgment matrix."), 1)
        self.assertNotIn("\n\nTable 1.\n\n1–9 Scaling method", markdown)
        self.assertNotIn("Google Scholar", markdown)

    def test_mdpi_formula_fixture_markdown(self) -> None:
        markdown, _ = _extract_fixture_markdown(MDPI_FORMULA_DOI)

        self.assertIn("Equation (1)", markdown)
        self.assertIn("$$", markdown)
        self.assertRegex(markdown, r"(?s)\$\$\n.*(?:\\sum|\\frac|_\{[^}]+\})")
        self.assertRegex(markdown, r"(?m)^\(1\)$")
        self.assertRegex(
            markdown,
            r"The random error term \$[^$\n]+\$ is mainly caused",
        )
        self.assertNotIn("Yi=fxi,βevi−ui", markdown)
        self.assertNotIn("lnYit=β0+∑βjlnxit+vit−uit", markdown)
        self.assertIn("Stochastic Frontier Production Model", markdown)
        self.assertNotIn("Download PDF", markdown)

    def test_mdpi_figure_fixture_markdown_and_assets(self) -> None:
        markdown, _ = _extract_fixture_markdown(MDPI_FIGURE_DOI)
        assets = _extract_fixture_markdown(MDPI_FIGURE_DOI)[1]["extracted_assets"]
        self.assertIn("Figure 1", markdown)
        self.assertRegex(
            markdown,
            r"!\[Figure 1\]\(https://www\.mdpi\.com/.+remotesensing-16-00010-g001\.png\)",
        )
        self.assertLess(markdown.index("![Figure 1]("), markdown.index("**Figure 1.**"))
        self.assertTrue(any(asset.get("kind") == "figure" for asset in assets))
        self.assertNotIn("Article Metrics", markdown)

    def test_mdpi_markdown_image_alts_are_short_and_balanced(self) -> None:
        short_alt_pattern = (
            r"^(?:Figure [A-Za-z]?\d+[A-Za-z]?(?:\.\d+[A-Za-z]?)*|"
            r"Table [A-Za-z]?\d+[A-Za-z]?(?:\.\d+[A-Za-z]?)*|Formula|Image)$"
        )
        for doi in MDPI_HTML_DOIS:
            with self.subTest(doi=doi):
                markdown, _ = _extract_fixture_markdown(doi)
                for alt in _markdown_image_alts(markdown):
                    self.assertRegex(alt, short_alt_pattern)
                    self.assertNotIn("[", alt)
                    self.assertNotIn("]", alt)
                self.assertNotIn("[AO10]", "\n".join(_markdown_image_alts(markdown)))

    def test_mdpi_display_objects_are_anchored_and_deduplicated(self) -> None:
        figure_markdown, _ = _extract_fixture_markdown(MDPI_FIGURE_DOI)
        first_figure_ref = figure_markdown.index(
            "illustrates the principle of satellite–earth TWSTT."
        )
        first_figure_image = figure_markdown.index("![Figure 1](")

        self.assertGreater(first_figure_image, first_figure_ref)
        self.assertLess(first_figure_image - first_figure_ref, 500)
        self.assertEqual(figure_markdown.count("The principle of TWSTT."), 1)
        self.assertNotIn("\n\nFigure 1.\n\nThe principle of TWSTT.", figure_markdown)

        table_markdown, _ = _extract_fixture_markdown(MDPI_TABLE_DOI)
        first_table_ref = table_markdown.index("Thus the judgment matrix")
        first_table_block = table_markdown.index("**Table 1.**")

        self.assertGreater(first_table_block, first_table_ref)
        self.assertLess(first_table_block - first_table_ref, 1200)
        self.assertLess(first_table_block, table_markdown.index("### 2.2."))
        self.assertEqual(
            table_markdown.count("1–9 Scaling method in judgment matrix."), 1
        )

    def test_mdpi_abstract_keywords_do_not_render_as_abstract_body(self) -> None:
        for doi in MDPI_HTML_DOIS:
            with self.subTest(doi=doi):
                markdown, extraction = _extract_fixture_markdown(doi)
                abstract_text = str(extraction["abstract_text"] or "")

                self.assertNotIn("Keywords:", abstract_text)
                self.assertNotIn("Keywords:", markdown)
                self.assertNotIn("\n## Keywords", markdown)
                self.assertGreater(len(extraction["keywords"]), 0)

        client = MdpiClient(transport=None, env={})
        article = client.to_article_model(
            _fixture_metadata(MDPI_REFERENCES_DOI),
            _fixture_html_payload(MDPI_REFERENCES_DOI),
        )

        self.assertIn("acid orange 10", article.metadata.keywords)
        self.assertNotIn("Keywords:", article.metadata.abstract or "")

    def test_mdpi_formula_fallbacks_do_not_fragment_or_emit_unavailable(self) -> None:
        for doi in (
            MDPI_REFERENCES_DOI,
            "10.3390/ijerph18094484",
            MDPI_SUPPLEMENTARY_DOI,
        ):
            with self.subTest(doi=doi):
                markdown, _ = _extract_fixture_markdown(doi)

                self.assertNotIn("[Formula unavailable]", markdown)

        water_markdown, _ = _extract_fixture_markdown(MDPI_REFERENCES_DOI)
        self.assertNotRegex(water_markdown, r"(?m)^IO$")
        self.assertNotRegex(water_markdown, r"(?m)^<sub>4</sub>$")
        self.assertNotRegex(water_markdown, r"(?m)^<sup>−</sup>$")

    def test_mdpi_supplementary_fixture_markdown_and_all_assets(self) -> None:
        markdown, _ = _extract_fixture_markdown(MDPI_SUPPLEMENTARY_DOI)
        from paper_fetch.extraction.html.assets import filter_assets_for_profile

        all_assets = _extract_fixture_markdown(MDPI_SUPPLEMENTARY_DOI)[1][
            "extracted_assets"
        ]
        body_assets = filter_assets_for_profile(all_assets, asset_profile="body")
        self.assertIn("Supplementary Spreadsheet", markdown)
        self.assertFalse(
            any(asset.get("kind") == "supplementary" for asset in body_assets)
        )
        self.assertTrue(
            any(asset.get("kind") == "supplementary" for asset in all_assets)
        )
        self.assertNotIn("Download Supplementary Material", markdown)

    def test_mdpi_references_fixture_markdown(self) -> None:
        markdown, extraction = _extract_fixture_markdown(MDPI_REFERENCES_DOI)
        references = extraction["references"]
        article = article_from_markdown(
            source="mdpi_html",
            metadata={
                **_fixture_metadata(MDPI_REFERENCES_DOI),
                "references": references,
            },
            doi=MDPI_REFERENCES_DOI,
            markdown_text=markdown,
        )
        rendered_markdown = article.to_ai_markdown(max_tokens="full_text")

        self.assertIn("Acid Orange 10", markdown)
        self.assertGreaterEqual(len(references), 20)
        self.assertTrue(
            str(references[0].get("raw") or "").startswith("1. Kumar, P.;"),
        )
        self.assertRegex(rendered_markdown, r"(?m)^1\. Kumar, P\.; Govindaraju")
        self.assertNotRegex(rendered_markdown, r"(?m)^- Kumar, P\.; Govindaraju")
        self.assertNotIn("CrossRef", rendered_markdown)

    def test_mdpi_reference_ui_tokens_are_removed_from_markdown_and_raw_references(
        self,
    ) -> None:
        noise_tokens = ("Google Scholar", "CrossRef", "PubMed", "Green Version")

        for doi in MDPI_HTML_DOIS:
            with self.subTest(doi=doi):
                markdown, extraction = _extract_fixture_markdown(doi)
                reference_text = "\n".join(
                    str(reference.get("raw") or "")
                    for reference in extraction["references"]
                )

                for token in noise_tokens:
                    self.assertNotIn(f"[ {token} ]", markdown)
                    self.assertNotIn(f"[ {token} ]", reference_text)
                    self.assertNotIn(token, reference_text)

    def test_mdpi_markdown_removes_abstract_colon_and_preserves_heading_levels(
        self,
    ) -> None:
        for doi in MDPI_HTML_DOIS:
            with self.subTest(doi=doi):
                markdown, _ = _extract_fixture_markdown(doi)

                self.assertNotIn("## Abstract\n\n:", markdown)
                self.assertNotRegex(markdown, r"(?m)^:\s*$")
                self.assertNotRegex(markdown, r"(?m)^#### \d+\.\d+\. ")

    def test_mdpi_extra_real_html_fixtures_extract_fulltext(self) -> None:
        for doi in MDPI_EXTRA_STRUCTURE_DOIS:
            with self.subTest(doi=doi):
                markdown, extraction = _extract_fixture_markdown(doi)

                self.assertIn("## Abstract", markdown)
                self.assertGreater(len(markdown), 5000)
                self.assertGreaterEqual(
                    sum(bool(s.heading) for s in extraction["body_sections"]), 5
                )
                self.assertNotIn("Submit to this Journal", markdown)

    def test_mdpi_html_fixtures_to_article_model_are_fulltext(self) -> None:
        client = MdpiClient(transport=None, env={})

        for doi in MDPI_HTML_DOIS:
            with self.subTest(doi=doi):
                article = client.to_article_model(
                    _fixture_metadata(doi),
                    _fixture_html_payload(doi),
                )

                self.assertEqual(article.source, "mdpi_html")
                self.assertEqual(article.quality.content_kind, "fulltext")
                self.assertTrue(article.quality.has_fulltext)
                self.assertGreater(len(article.sections), 3)
                self.assertGreater(article.quality.body_metrics.body_heading_count, 1)

    def test_mdpi_pdf_fallback_fixture_exists(self) -> None:
        pdf_path = golden_criteria_asset(MDPI_PDF_FALLBACK_DOI, "original.pdf")

        self.assertTrue(pdf_path.is_file())
        self.assertGreater(pdf_path.stat().st_size, 100_000)


@pytest.mark.parametrize("historical", [False, True])
def test_mdpi_labeled_data_list_has_three_nested_decisions_in_source_order(historical):
    from bs4 import BeautifulSoup
    from markdown_it import MarkdownIt

    from paper_fetch.models.codec import article_from_payload

    fixture = golden_corpus_fixture_for_doi(
        MDPI_SUPPLEMENTARY_DOI, historical=historical
    )
    raw = fixture.raw_path.read_bytes()
    soup = BeautifulSoup(raw, "lxml")
    outer = soup.select_one("#sec4dot4dot8-sensors-23-00001 ul.html-bullet")
    owner = outer.select_one(":scope > li:has(> dl.html-simple)")
    items = owner.select(":scope > dl.html-simple > dd > .html-p")
    assert len(items) == 3
    article = MdpiClient(transport=None, env={}).to_article_model(
        _fixture_metadata(fixture.doi),
        _typed_raw_payload(
            provider="mdpi",
            source_url=fixture.source_url,
            content_type="text/html",
            body=raw,
            route="html",
        ),
    )
    restored = article_from_payload(article.to_dict())
    final = restored.to_ai_markdown(max_tokens="full_text", include_refs="all")
    rendered = BeautifulSoup(MarkdownIt().render(final), "lxml")
    parent = next(
        li
        for li in rendered.select("li:has(> ul)")
        if li.get_text(" ", strip=True).startswith("For labeled data")
    )
    actual = parent.select(":scope > ul > li")
    assert len(actual) == 3
    for source, output in zip(items, actual, strict=True):
        for run in source.stripped_strings:
            assert scientific_text_key(run) in scientific_text_key(
                output.get_text(" ", strip=True)
            )

    # The explicit publication address and its browser controls share the
    # affiliation panel. Only the address and author markers belong to the article.
    for data in soup.select(
        "[data-testid='article-affiliation'] .m-rich-text, .art-affiliations .affiliation-name"
    ):
        assert scientific_text_key(
            data.get_text(" ", strip=True)
        ) in scientific_text_key(final)
    assert "Click here to enlarge" not in final


def _check_sensors_material(fixture, root, paths, article, files):
    import json

    from paper_fetch.providers.supplementary import _html_assets, _material_inputs

    paragraph = root.select_one("#app1-sensors-23-00001 > .html-p")
    control = paragraph.a
    modal = root.select_one("#supplementaryModal li > p > a[href]")
    href = control["href"]
    assert href == f"https://www.mdpi.com/article/{fixture.doi}/s1"
    expected = [("definition", paths[id(control)]), ("caption", paths[id(paragraph)])]
    if modal:
        assert modal.find_parent("li").find("a", attrs={"name": "supplementary_file1"})
        expected.append(("reference", paths[id(modal)]))
    (attachment,) = [
        o for o in article.object_registry.objects.values() if o.kind == "attachment"
    ]
    (section,) = [s for s in article.sections if s.kind == "supplementary"]
    assert attachment.section_id == section.section_id
    assert [(o.role, o.source.node_path) for o in attachment.origins] == expected
    assert attachment.caption == paragraph.get_text(" ", strip=True)
    rows, unsupported = _html_assets(
        _material_inputs(fixture.raw_path.read_text(), fixture.source_url), "mdpi"
    )
    assert not unsupported
    (standalone,) = rows
    (embedded,) = [
        a for a in article.object_registry.asset_rows() if a["kind"] == "supplementary"
    ]
    for row in (standalone, embedded):
        assert row["url"] == href
        assert row["source_href"] == (modal["href"] if modal else href)
        assert row["caption"] == attachment.caption
        assert [
            (o["role"], o["source"]["node_path"]) for o in row["origins"]
        ] == expected
    (record,) = [
        o
        for o in json.loads(files["objects.json"])["objects"]
        if o["kind"] == "attachment"
    ]
    assert record["object_id"] == attachment.object_id
    (occurrence,) = record["occurrences"]
    assert occurrence["section_id"] == section.section_id
    markdown = f"[{control.get_text(strip=True)}]({href})".encode()
    assert (
        files["body.md"][occurrence["start_byte"] : occurrence["end_byte"]] == markdown
    )
    assert files["body.md"].count(markdown) == 1
    assert markdown + paragraph.a.next_sibling.strip().encode() in files["body.md"]


@pytest.mark.parametrize(
    "doi, legacy",
    [
        ("10.3390/ijerph18094484", False),
        (MDPI_FIGURE_DOI, False),
        (MDPI_SUPPLEMENTARY_DOI, False),
        (MDPI_SUPPLEMENTARY_DOI, True),
        (MDPI_REFERENCES_DOI, False),
        ("10.3390/foods10081757", False),
    ],
)
def test_mdpi_snapshot_keeps_original_controls_in_model_and_reading_bytes(
    doi, legacy, tmp_path
):
    import json
    import os
    from dataclasses import replace

    from bs4 import BeautifulSoup

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import MathInline, walk_content
    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.source_snapshot import SourceSnapshotBundle
    from paper_fetch.workflow.acceptance.source_audit import audit_source as acceptance
    from tests.support.acquired_publisher_inputs import CapturedSourceFixture, _record
    from tests.support.replay import freeze_reading_artifacts, replay_with_content
    from tests.support.verification.source_audit import audit_source
    from tests.support.verification.source_coverage import source_elements

    fixture = golden_corpus_fixture_for_doi(doi)
    if legacy:
        capture = "acquisition/assets-2026-09-15/mdpi-headless-002-browser_dom.html"
        record, original = _record(doi, capture)
        sample = golden_criteria_sample_for_doi(doi)
        fixture = CapturedSourceFixture(
            sample["sample_id"],
            dict(sample, captured_source_path=sample["assets"][capture]),
        )
        assert fixture.source_url == record["final_url"]
        assert fixture.raw_path.read_bytes() == original
    root = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    paths = {id(node): path for path, node in source_elements(root)}
    content, captured = replay_with_content(fixture, asset_profile="none")
    assert content.source_inputs.primary == fixture.raw_path.read_bytes()
    original = article_from_payload(json.loads(captured.to_json()))
    snapshot = SourceSnapshotBundle.capture("mdpi", doi, {"doi": doi}, content)
    assert snapshot.primary and b"__NUXT_DATA__" not in snapshot.primary
    fields = json.loads(snapshot.resources.get("article-fields.json", b"{}"))
    if fields:
        assert fields["doi"] == doi and "contents" not in fields
    tools = ("PAPER_FETCH_FORMULA_TOOLS_DIR", "MATHML_TO_LATEX_NODE_BIN")
    env = {k: os.environ[k] for k in tools if k in os.environ}
    client = MdpiClient(None, env)

    def replay(bundle):
        with RuntimeContext(env=env, asset_profile="none") as context:
            payload = extract_source_payload(client, bundle, context)
            result = client.to_article_model(bundle.metadata, payload, context=context)
            return payload.content, article_from_payload(json.loads(result.to_json()))

    offline, restored = replay(snapshot)
    rendered = []
    for index, (source, article) in enumerate(
        ((content, original), (offline, restored))
    ):
        assert not acceptance(source, article)["checks"]["issues"]
        assert not audit_source(source, article)["checks"]["issues"]
        files, checks = freeze_reading_artifacts(
            article, tmp_path / str(index), "all", root=tmp_path, operation="index"
        )
        assert not checks.issues and not checks.publication.issues
        rendered.append(files["body.md"])
        if doi == MDPI_SUPPLEMENTARY_DOI:
            _check_sensors_material(fixture, root, paths, article, files)
        if legacy:
            assert set(fields["frames"]) == {
                "MathJax-Element-1-Frame",
                "MathJax-Element-2-Frame",
                "MathJax-Element-7-Frame",
            }
            formula = root.select_one("#FD1-sensors-23-00001 .MathJax_Preview math")
            assert any(
                block.source.node_path == paths[id(formula)]
                for s in article.sections
                for block in s.segments
            )
        if slots := root.select("#article-contents mjx-container > mjx-math"):
            expected = (
                [
                    r"\mathcal{R}",
                    r"\mathcal{R}_{\mathrm{eff}}",
                    "X(t)",
                    r"\mathcal{R}(t)",
                    r"\mathcal{R}_{\mathrm{eff}}(t)",
                    "S(t)",
                ]
                if doi == "10.3390/ijerph18094484"
                else [r"CO_{2}", r"CO_{2}"]
            )
            section = next(
                s for s in article.sections if s.heading == "1. Introduction"
            )
            formulae = [
                v for v in walk_content(section.segments) if isinstance(v, MathInline)
            ]
            assert [(t.source.node_path, t.latex) for t in formulae[: len(slots)]] == [
                (paths[id(slot.parent)], value)
                for slot, value in zip(slots, expected, strict=True)
            ]
            assert all(not v.display and not v.degraded for v in formulae[: len(slots)])
            cursor = 0
            for formula in expected:
                expression = f"${formula}$".encode()
                cursor = files["body.md"].index(expression, cursor) + len(expression)
    assert rendered[0] == rendered[1]
    if doi == MDPI_REFERENCES_DOI:
        assert [row[0] for row in fields["affiliations"]] == [
            *map(str, range(1, 10)),
            "*",
        ]
        assert len(restored.metadata.affiliations) == 9
        assert len(restored.metadata.author_notes) == 1
        button = root.select_one("[data-testid=article-affiliations-section] > button")
        assert [
            b.source.node_path
            for s in restored.sections
            for b in s.segments
            if "#/" in b.source.node_path
        ] == [
            f"{paths[id(button)]}#/{number}/{field}"
            for _, _, number in fields["affiliations"][4:]
            for field in ("identifier", "name")
        ]
    if not fields:
        assert doi == "10.3390/foods10081757" and not snapshot.resources
    elif not legacy:
        # A constructed older archive has no companion file. Empty controls
        # still identify a concrete loss even when the article body is readable.
        missing, partial = replay(replace(snapshot, resources={}))
        issues = acceptance(missing, partial)["checks"]["issues"]
        if doi == MDPI_REFERENCES_DOI:
            assert len(partial.metadata.affiliations) == 4
            assert [i["code"] for i in issues] == ["attribution_mismatch"]
            assert issues[0]["source"] == "primary" + paths[id(button)]
        else:
            assert partial.quality.semantic_losses.formula_missing_count == len(
                root.select("mjx-lazy")
            )
            assert [i["code"] for i in issues] == ["formula_degraded"]
            if doi in {"10.3390/ijerph18094484", MDPI_FIGURE_DOI}:
                from collections import Counter

                problems = audit_source(missing, partial)["checks"]["issues"]
                slots = len(root.select("mjx-lazy"))
                assert Counter(item["code"] for item in problems) == {
                    "formula_degraded": slots
                }
                files, checks = freeze_reading_artifacts(
                    partial,
                    tmp_path / "without-fields",
                    "all",
                    root=tmp_path,
                    operation="index",
                )
                assert not checks.issues and not checks.publication.issues
                assert files["body.md"].count(b"[Formula unavailable]") == slots


def test_mdpi_closed_affiliation_panel_preserves_all_published_addresses_and_correspondence():
    import json
    from dataclasses import replace

    from bs4 import BeautifulSoup

    from paper_fetch.models.codec import article_from_payload
    from tests.support.replay import replay_with_content
    from tests.support.verification.source_audit import audit_source

    fixture = golden_corpus_fixture_for_doi(MDPI_REFERENCES_DOI)
    soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    panel = soup.select_one('[data-testid="article-affiliations-section"]')
    assert len(panel.select('[data-testid="article-affiliation"]')) == 4
    assert panel.button.get_text(strip=True) == "Show more"
    state = json.loads(soup.select_one("#__NUXT_DATA__").string)
    guest = next(
        value
        for value in state
        if isinstance(value, dict) and "article-2073-4441-15-4-758-guest" in value
    )["article-2073-4441-15-4-758-guest"]
    record = state[guest]
    assert state[state[record["reference"]]["doi"]] == fixture.doi
    rows = [state[i] for i in state[record["affiliations"]]]
    assert [state[r["identifier"]] for r in rows] == [*map(str, range(1, 10)), "*"]
    content, article = replay_with_content(fixture, asset_profile="none")
    article = article_from_payload(article.to_dict())
    assert not audit_source(content, article)["checks"]["issues"]
    final = article.to_ai_markdown(max_tokens="full_text")
    addresses = [state[r["name"]] for r in rows]
    at = [final.index(address) for address in addresses]
    assert at == sorted(at) and at[-1] < final.index("## Abstract")
    assert addresses[-1] == "Author to whom correspondence should be addressed."
    assert "Show more" not in final
    declarations = {
        heading.get_text(strip=True): heading.find_next_sibling(class_="html-p")
        for heading in soup.select("section.html-notes > h2")
    }
    (credit,) = article.metadata.contributions
    (fund,) = article.metadata.funding
    assert credit.source_text == declarations["Author Contributions"].get_text(
        " ", strip=True
    )
    assert fund.source_text == declarations["Funding"].get_text(" ", strip=True)
    assert not credit.author_ids and not fund.recipient_ids
    fund.recipient_ids.append(article.metadata.author_records[0].author_id)
    assert any(
        item["code"] == "attribution_mismatch"
        for item in audit_source(content, article)["checks"]["issues"]
    )
    fund.recipient_ids.clear()
    indices = state[record["affiliations"]][4:]
    fields = [
        (s, i, b)
        for s in article.sections
        for i, b in enumerate(s.segments)
        if "#/" in b.source.node_path
    ]
    assert [b.source.node_path.split("#/")[1] for _, _, b in fields] == [
        f"{index}/{key}" for index in indices for key in ("identifier", "name")
    ]
    owner, at_name, block = fields[1]
    original = owner.segments
    shifted = fields[3][2].source
    for fault in (
        replace(
            block, source=shifted, content=(replace(block.content[0], source=shifted),)
        ),
        replace(block, content=(replace(block.content[0], value=addresses[5]),)),
    ):
        owner.segments = (*original[:at_name], fault, *original[at_name + 1 :])
        issues = audit_source(content, article)["checks"]["issues"]
        assert any(item["code"] == "attribution_mismatch" for item in issues)


@pytest.mark.parametrize("historical", [False, True], ids=["current", "legacy"])
def test_keyword_panel_retains_separate_subject_classification(historical):
    from dataclasses import replace

    from bs4 import BeautifulSoup

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.quality import filtered_body_sections
    from tests.golden_corpus import build_article_from_fixture

    fixture = golden_corpus_fixture_for_doi(MDPI_FORMULA_DOI)
    if historical:
        source = fixture.expected_path.parent / "original.html"
        binding = dict(fixture.baseline_input, path=str(source))
        fixture = replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
    doc = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    keywords, classification = doc.select("#html-keywords > .html-gwd-group")
    terms = [a.get_text(strip=True) for a in keywords.select("a")]
    statement = classification.get_text(" ", strip=True)
    assert terms == ["SOEs", "efficiency", "SFA"] and statement == "MSC: 91B38"

    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    assert article.metadata.keywords == terms
    [note] = [s for s in article.sections if s.source_selector == "#html-keywords"]
    assert (note.kind, note.text) == ("front_matter", statement)
    assert note not in filtered_body_sections(article.sections)
    rendered = article.to_ai_markdown(include_refs="none", max_tokens="full_text")
    assert rendered.count(statement) == 1
    assert (
        rendered.index("## Abstract")
        < rendered.index(statement)
        < rendered.index("## 1. Introduction")
    )


def test_gallery_copy_keeps_distinct_caption_and_adjacent_note(tmp_path):
    from dataclasses import replace

    from bs4 import BeautifulSoup

    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import build_article_from_fixture
    from tests.support.markdown_presentation import visible_markdown

    fixture = golden_corpus_fixture_for_doi(MDPI_TABLE_DOI)
    doc = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    cases = []
    for component, caption_class in (
        ("html-fig-wrap", "html-fig_description"),
        ("html-table-wrap", "html-table_wrap_discription"),
    ):
        viewer = doc.select_one(
            f"#article-contents [type=display-objects] .{component}"
        )
        owner = doc.find(id=viewer["id"].removeprefix("media_"))
        caption = viewer.select_one("." + caption_class)
        original = owner.select_one("." + caption_class).get_text(" ", strip=True)
        assert original == caption.get_text(" ", strip=True)
        label = caption.select_one("b").get_text(strip=True)
        extra = doc.new_tag("p")
        extra.string = f"Additional measurements for {label}"
        caption.append(extra)
        note = doc.new_tag("p")
        note.string = f"Uncertainty estimates for {label}"
        viewer.append(note)
        section_id = owner.find_parent("section")["id"]
        cases.append((original, extra.string, note.string, section_id))

    path = tmp_path / "article.html"
    path.write_text(str(doc))
    binding = dict(fixture.baseline_input, path=str(path))
    variant = replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
    article = article_from_payload(build_article_from_fixture(variant).to_dict())
    final = visible_markdown(
        article.to_ai_markdown(
            include_refs="none", asset_profile="all", max_tokens="full_text"
        )
    )
    for caption, extra, note, section_id in cases:
        [section] = [s for s in article.sections if note in s.text]
        assert section.source_selector.startswith("#" + section_id + " ")
        for text in (final, visible_markdown(section.text)):
            assert text.count(caption) == text.count(extra) == text.count(note) == 1
            assert text.index(caption) < text.index(extra) < text.index(note)


@pytest.mark.parametrize("historical", [False, True])
def test_paired_popup_keeps_distinct_paragraphs_with_its_figure_or_table(
    tmp_path, historical
):
    from dataclasses import replace

    from bs4 import BeautifulSoup

    from tests.golden_corpus import build_article_from_fixture
    from tests.support.markdown_presentation import visible_markdown

    fixture = golden_corpus_fixture_for_doi(
        "10.3390/foods10081757", historical=historical
    )
    doc = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    fields = []
    for kind in ("fig", "table"):
        owner = doc.select_one(f".html-{kind}-wrap")
        control = owner.select_one(f".html-{kind}popup[href]")
        popup = doc.select_one(control["href"])
        caption = popup.select_one(".html-caption")
        assert caption and popup.select_one(".html-img" if kind == "fig" else "table")
        published = caption.get_text(" ", strip=True).split(". ", 1)[1]
        for container, target, script in (
            (
                owner.select_one(".html-fig_description, .html-table_wrap_discription"),
                "source",
                "sub",
            ),
            (caption, "validation", "sup"),
        ):
            detail = doc.new_tag("p")
            reference = doc.new_tag("a", href=f"https://example.org/{kind}/{target}")
            reference.string = "Calibration"
            detail.append(reference)
            detail.append(" ")
            value = doc.new_tag(script)
            value.string = "2"
            detail.append(value)
            container.append(detail)
        note = doc.new_tag("p")
        note.string = (
            f"The recorded uncertainty for the {kind} was independently assessed."
        )
        popup.append(note)
        fields.append((kind, published, note.string))
    path = tmp_path / "original.html"
    path.write_text(str(doc))
    binding = dict(
        fixture.baseline_input,
        path=str(path),
        source_url=fixture.source_url,
        route_kind=fixture.route_kind,
    )
    article = build_article_from_fixture(
        replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
    )
    markdown = article.to_ai_markdown(max_tokens="full_text", asset_profile="all")
    output = visible_markdown(markdown)
    for kind, caption, note in fields:
        section = next(s for s in article.sections if note in s.text)
        for target, script in (("source", "sub"), ("validation", "sup")):
            url = f"https://example.org/{kind}/{target}"
            assert markdown.count(url) == 1
            assert f"[Calibration]({url}) <{script}>2</{script}>" in section.text
        assert output.count(caption) == output.count(note) == 1
        text = visible_markdown(section.text)
        assert text.index(caption) < text.index(note)


@pytest.mark.parametrize("doi", ["10.3390/foods10081757", "10.3390/su12072826"])
@pytest.mark.parametrize("historical", [True, False])
@pytest.mark.parametrize("inline_grid", [True, False], ids=["owner-grid", "popup-grid"])
def test_inline_table_grid_and_notes_follow_the_complete_object(
    doi, historical, inline_grid, tmp_path
):
    from copy import deepcopy
    from dataclasses import replace

    from bs4 import BeautifulSoup

    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import build_article_from_fixture
    from tests.support.markdown_presentation import visible_markdown

    fixture = golden_corpus_fixture_for_doi(doi, historical=historical)
    doc = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    owner = doc.select_one(".html-table-wrap")
    preview = owner.select_one(".html-tablepopup[href]")
    popup = doc.select_one(preview["href"])
    title = owner.select_one(".html-table_wrap_discription").get_text(" ", strip=True)
    popup.table.td.append(" (paired reading)")
    cell_image = "https://example.org/measurement-diagram.png"
    popup.table.td.append(doc.new_tag("img", src=cell_image, alt="Measurement diagram"))
    anchor = preview
    if inline_grid:
        # The source provides the same grid in the owner and its explicit popup.
        anchor = deepcopy(popup.table)
        preview.append(anchor)
    for position in ("before", "after"):
        paragraph = doc.new_tag("p")
        paragraph.string = f"Observations {position} the measured grid."
        getattr(anchor, "insert_" + position)(paragraph)
    note = doc.new_tag("div", attrs={"class": "html-table_foot"})
    note.string = "The owner reports an uncertainty interval."
    owner.append(note)
    # Both extra grids have the same visible cells. Only their link targets differ.
    extra = BeautifulSoup(
        '<table><tr><th>Survey</th></tr><tr><td><a href="https://example.org/owner">Protocol</a></td></tr></table>',
        "lxml",
    ).table
    owner.append(extra)
    extra = deepcopy(extra)
    extra.a["href"] = "https://example.org/popup"
    popup.append(extra)
    viewer = doc.find(id="media_" + owner["id"])
    if viewer:
        viewer.append(deepcopy(popup.table))
        viewer.append(deepcopy(note))
    path = tmp_path / "variant.html"
    path.write_text(str(doc))
    binding = dict(
        fixture.baseline_input,
        path=str(path),
        source_url=fixture.source_url,
        route_kind=fixture.route_kind,
    )
    article = article_from_payload(
        build_article_from_fixture(
            replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
        ).to_dict()
    )
    [section] = [s for s in article.sections if "(paired reading)" in s.text]
    assert section.kind == "body"
    for text in [
        section.text,
        *(
            article.to_ai_markdown(
                include_refs="none", asset_profile=a, max_tokens="full_text"
            )
            for a in ("body", "all")
        ),
    ]:
        ordered = [
            "Observations before",
            "(paired reading)",
            "Observations after",
            note.string,
            "https://example.org/owner",
        ]
        assert all(
            text.count(field) == 1
            for field in [*ordered, cell_image, "https://example.org/popup"]
        )
        assert [text.index(f) for f in ordered] == sorted(
            text.index(f) for f in ordered
        )
        visible = visible_markdown(text)
        # The source caption follows the newly inserted independent paragraph.
        assert visible.index("Observations after") < visible.index(title)


@pytest.mark.parametrize("historical", [False, True], ids=["current", "legacy"])
def test_keyword_links_preserve_formula_spelling_and_neighboring_text(
    tmp_path, historical
):
    from dataclasses import replace

    from bs4 import BeautifulSoup

    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import build_article_from_fixture
    from tests.support.markdown_presentation import visible_markdown

    fixture = golden_corpus_fixture_for_doi(MDPI_STRUCTURE_DOI)
    path = (
        fixture.expected_path.parent / "original.html"
        if historical
        else fixture.raw_path
    )
    source = BeautifulSoup(path.read_bytes(), "lxml")
    group = source.select_one("#html-keywords > .html-gwd-group")
    terms = [a.get_text().strip() for a in group.select(":scope > a")]
    assert terms[1] == "CO2 separation"
    note = source.new_tag("p")
    link = source.new_tag("a", href="https://example.org/measurement")
    link.string = "measurement protocol"
    note.extend(["This term follows the ", link, "."])
    group.select(":scope > a")[1].insert_after(note)
    path = tmp_path / "article.html"
    path.write_text(str(source))
    binding = dict(fixture.baseline_input, path=str(path))
    variant = replace(fixture, sample=dict(fixture.sample, baseline_input=binding))

    model = article_from_payload(build_article_from_fixture(variant).to_dict())
    assert model.metadata.keywords == terms
    [retained] = [s for s in model.sections if link["href"] in s.text]
    assert retained.kind == "front_matter"
    rendered = model.to_ai_markdown(max_tokens="full_text")
    assert rendered.count(link["href"]) == 1
    visible = visible_markdown(rendered)
    text = note.get_text()
    assert visible.count(text) == 1
    assert (
        visible.index("Abstract")
        < visible.index(text)
        < visible.index("1. Introduction")
    )


@pytest.mark.parametrize("historical", [False, True], ids=["current", "legacy"])
def test_byline_retains_author_affiliation_markers_and_contact_links(historical):
    from dataclasses import replace

    from bs4 import BeautifulSoup
    from markdown_it import MarkdownIt

    from tests.golden_corpus import build_article_from_fixture

    fixture = golden_corpus_fixture_for_doi("10.3390/s23010001")
    if historical:
        path = fixture.expected_path.parent / "original.html"
        binding = dict(fixture.baseline_input, path=str(path))
        fixture = replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    owners = source.select(
        ".art-authors > .inlineblock"
        if historical
        else "#article-layout [data-testid=article-author] [itemprop=author]"
    )
    assert len(owners) == 4
    article = build_article_from_fixture(fixture)
    final = article.to_ai_markdown(asset_profile="all", max_tokens="full_text")
    at = []
    for owner in owners:
        name = owner.select_one(
            ":scope > .profile-card-drop, :scope > [itemprop=name]"
        ).get_text(strip=True)
        marker = owner.find("sup", recursive=False).get_text(strip=True)
        (row,) = [
            s for s in article.sections if s.kind == "front_matter" and name in s.text
        ]
        assert source.select_one(row.source_selector) is owner
        rendered_row = BeautifulSoup(
            MarkdownIt("commonmark", {"html": True}).render(row.text), "lxml"
        )
        assert rendered_row.sup.get_text(strip=True) == marker
        for link in owner.select(":scope > a[href]"):
            target = f"]({link['href']})"
            assert row.text.count(target) == final.count(target) == 1
        assert final.count(row.text) == 1
        at.append(final.index(row.text))
    assert at == sorted(at)
    affiliation = source.select_one(
        ".art-affiliations .affiliation-name, [data-testid=article-affiliation] .m-rich-text"
    )
    assert (
        at[-1]
        < final.index(affiliation.get_text(strip=True))
        < final.index("## Abstract")
    )
    assert "SciProfiles" not in final


def test_popup_table_note_is_verified_as_a_table_field_after_codec():
    from dataclasses import replace

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import Text, segment_text
    from tests.support.replay import replay_with_content
    from tests.support.verification.source_audit import audit_source

    fixture = golden_corpus_fixture_for_doi("10.3390/foods10081757")
    (source_note,) = source_soup(fixture).select(
        ".html-table_show .html-table_foot.html-p > .html-p"
    )
    viewer = source_note.find_parent(class_="html-table_show")
    anchor = "#" + viewer["id"].removeprefix("table_body_display_")
    expected = scientific_text_key(source_note.get_text(" ", strip=True))

    content, article = replay_with_content(fixture, asset_profile="none")
    article = article_from_payload(article.to_dict())
    registry = article.object_registry
    (table,) = [obj for obj in registry.objects.values() if obj.source_anchor == anchor]
    (note,) = table.notes
    assert expected == scientific_text_key(segment_text(note, registry.resolve))
    assert scientific_text_key(article.to_ai_markdown()).count(expected) == 1
    assert not audit_source(content, article)["checks"]["issues"]

    # Alter only the note on the object, preserving its source and the table grid.
    table.notes = (replace(note, content=(Text(note.source, "Changed note."),)),)
    issues = audit_source(content, article)["checks"]["issues"]
    assert any(
        issue["gate"] == "G2"
        and issue["code"] == "inline_semantics_lost"
        and issue["target"] == table.object_id + ".notes"
        for issue in issues
    )


@pytest.mark.parametrize(
    "doi, targets",
    [
        (
            MDPI_STRUCTURE_DOI,
            (
                (".html-body a.html-fig", "membranes-15-00093-f001"),
                (".html-body a.html-table", "membranes-15-00093-t001"),
            ),
        ),
        (
            "10.3390/ijerph18094484",
            ((".html-fig_description a.html-fig", "ijerph-18-04484-f002"),),
        ),
        (MDPI_FIGURE_DOI, ((".html-body a.html-fig", "remotesensing-16-00010-f001"),)),
    ],
)
def test_browser_dialog_links_bind_to_visible_objects(doi, targets, tmp_path):
    from bs4 import BeautifulSoup

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import Link, MathInline, walk_content
    from tests.support.acquired_publisher_inputs import CapturedSourceFixture, _record
    from tests.support.replay import freeze_reading_artifacts, replay_with_content
    from tests.support.verification.source_audit import audit_source
    from tests.support.verification.source_coverage import source_elements

    capture = "acquisition/source-completion-2026-09-18/001-browser_rendered_dom.html"
    record, raw = _record(doi, capture)
    sample = golden_criteria_sample_for_doi(doi)
    fixture = CapturedSourceFixture(
        sample["sample_id"],
        dict(sample, captured_source_path=sample["assets"][capture]),
    )
    assert fixture.source_url == record["final_url"]
    page = BeautifulSoup(raw, "lxml")
    paths = {id(node): path for path, node in source_elements(page)}

    content, source_article = replay_with_content(fixture, asset_profile="none")
    assert content.source_inputs.sources.resources["primary"].body == raw
    article = article_from_payload(source_article.to_dict())
    assert not audit_source(content, article)["checks"]["issues"]
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "read", "none", root=tmp_path
    )
    assert not checks.issues
    objects = {o.source_anchor: o for o in article.object_registry.objects.values()}
    # Both the in-place figure and the unprocessed popup carry the same
    # MathML. The model must use each source occurrence exactly once.
    formulas = 0
    for wrapper in page.select(".html-fig-wrap[id]"):
        visible = wrapper.select(".html-fig_description math")
        opener = wrapper.select_one(".html-figpopup-link[href]")
        mirror = page.find(id=opener["href"][1:]).select(".html-caption math")
        assert visible == mirror
        obj = objects["#" + wrapper["id"]]
        assert [
            item.source.node_path
            for item in walk_content(obj.rich_caption)
            if isinstance(item, MathInline)
        ] == [paths[id(n)] for n in visible]
        formulas += len(visible)
    assert (
        formulas
        == {MDPI_STRUCTURE_DOI: 0, MDPI_FIGURE_DOI: 11, "10.3390/ijerph18094484": 37}[
            doi
        ]
    )
    fields = [s.segments for s in article.sections]
    fields.extend(items for o in objects.values() for _, items in o.content_fields())
    links = {
        t.source.node_path: t
        for field in fields
        for t in walk_content(field)
        if isinstance(t, Link)
    }
    for selector, key in targets:
        call = page.select_one(selector)
        owner = page.find(id=key)
        control = owner.select_one(
            ".html-figpopup-link[href], .html-tablepopup-link[href]"
        )
        assert control["href"] == call["href"]
        dialog = page.find(id=call["href"][1:])
        assert "mfp-hide" in dialog["class"]
        obj = objects["#" + key]
        if obj.kind == "figure":
            zoom = dialog.select_one(".html-img a.html-img-zoom")
            assert (
                zoom["href"]
                == zoom.img["data-original"]
                == control.img["data-original"]
            )
            assert obj.representation("image").source_locator["url"] == urljoin(
                fixture.source_url, zoom["href"]
            )
        link = links[paths[id(call)]]
        assert link.target_object_id == obj.object_id
        assert link.target_ids == (key,)
        assert link.destination == fixture.source_url + "#" + key
        assert (
            f"[{call.get_text(strip=True)}]({link.destination})".encode()
            in files["body.md"]
        )
        assert (fixture.source_url + call["href"]).encode() not in files["body.md"]

    if doi == MDPI_STRUCTURE_DOI:
        first, second = page.select(".html-fig-wrap[id]")[:2]
        original = objects["#" + first["id"]].representation("image")
        other = objects["#" + second["id"]].representation("image")
        popup = page.find(id=first.select_one(".html-figpopup-link")["href"][1:])
        expected = (
            "primary" + paths[id(popup.select_one(".html-img a.html-img-zoom > img"))]
        )
        locator = original.source_locator
        original.source_locator = {**other.source_locator, "source": locator["source"]}
        assert any(
            i["gate"] == "G1"
            and i["code"] == "source_unclaimed"
            and i["source"] == expected
            for i in audit_source(content, article)["checks"]["issues"]
        )
        original.source_locator = locator
    # Change only the last reading link. The opener in the source is unchanged.
    object.__setattr__(link, "destination", fixture.source_url + call["href"])
    assert any(
        i["gate"] == "G4" and i["code"] == "reference_target_mismatch"
        for i in audit_source(content, article)["checks"]["issues"]
    )
