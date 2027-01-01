from __future__ import annotations

import json
import unittest
from urllib.parse import urljoin

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.rich_text import read_blocks, source_ref
from paper_fetch.extraction.table_grid import table_parts
from paper_fetch.extraction.table_parts import table_fragment
from paper_fetch.providers import _springer_markdown
from paper_fetch.providers import springer as springer_provider
from paper_fetch.runtime import RuntimeContext
from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.golden_criteria import golden_criteria_asset
from tests.support._paper_fetch_support import http_response
from tests.support.markdown_presentation import visible_markdown
from tests.support.replay import freeze_reading_artifacts
from tests.support.springer_table_pages import TablePageTransport, captured_table_pages
from tests.support.verification.fidelity import Checks
from tests.support.verification.table_fidelity import (
    check_rendered_table,
    check_table_part,
    observe_table,
)
from tests.support.wiley_page_assets import png_bytes

SPRINGER_CLASSIC_DOI = "10.1007/s10584-011-0143-4"
SPRINGER_CLASSIC_TITLE = "Hydrological response to climate change in a glacierized catchment in the Himalayas"
SPRINGER_CLASSIC_LANDING_URL = (
    f"https://link.springer.com/article/{SPRINGER_CLASSIC_DOI}"
)
SPRINGER_CLASSIC_TABLE_URL = f"{SPRINGER_CLASSIC_LANDING_URL}/tables/1"
SPRINGER_CLASSIC_ARTICLE_FIXTURE = golden_criteria_asset(
    SPRINGER_CLASSIC_DOI, "article.html"
)
SPRINGER_CLASSIC_TABLE_FIXTURE = golden_criteria_asset(
    SPRINGER_CLASSIC_DOI, "table1.html"
)

SPRINGER_NATURE_DOI = "10.1038/s43247-024-01295-w"
SPRINGER_NATURE_TITLE = "Hydrological drought forecasts using precipitation data depend on catchment properties and human activities"
SPRINGER_NATURE_LANDING_URL = f"https://www.nature.com/articles/{SPRINGER_NATURE_DOI}"
SPRINGER_NATURE_TABLE_URL = (
    "https://www.nature.com/articles/s43247-024-01295-w/tables/1"
)
SPRINGER_NATURE_ARTICLE_FIXTURE = golden_criteria_asset(
    SPRINGER_NATURE_DOI, "original.html"
)
SPRINGER_NATURE_TABLE_FIXTURE = golden_criteria_asset(
    SPRINGER_NATURE_DOI, "table1.html"
)
OLD_NATURE_DOI = "10.1038/nature13376"
OLD_NATURE_TITLE = "Contribution of semi-arid ecosystems to interannual variability of the global carbon cycle"
OLD_NATURE_LANDING_URL = "https://www.nature.com/articles/nature13376"
OLD_NATURE_ARTICLE_FIXTURE = golden_criteria_asset(OLD_NATURE_DOI, "original.html")


@pytest.mark.parametrize(
    "dotted", [False, True], ids=["original", "punctuation-variant"]
)
def test_extended_table_title_keeps_one_label_across_article_and_viewer(
    tmp_path, dotted
):
    fixture = golden_corpus_fixture_for_doi(OLD_NATURE_DOI)
    primary = fixture.raw_path.read_bytes()
    node = BeautifulSoup(primary, "lxml").select_one("#table-1")
    url = urljoin(
        fixture.source_url, node.select_one("a[data-test=table-link]")["href"]
    )
    pages = captured_table_pages(fixture)
    pages[fixture.source_url] = http_response(fixture.source_url, primary, "text/html")
    expected = node.select_one("figcaption > b#Tab1").get_text(strip=True)
    assert BeautifulSoup(pages[url]["body"], "lxml").h1.get_text(strip=True) == expected
    label = "Extended Data Table 1"
    assert expected.startswith(label + " ")
    if dotted:
        # A controlled spelling from the Desk article, limited to the two title nodes.
        original = f">{expected}<".encode()
        variant = original.replace(b"Table 1 ", b"Table. 1 ")
        for page in (pages[fixture.source_url], pages[url]):
            assert page["body"].count(original) == 1
            page["body"] = page["body"].replace(original, variant)
    transport = TablePageTransport(pages)
    client = springer_provider.SpringerClient(transport, {})
    metadata = {"doi": fixture.doi, "landing_page_url": fixture.source_url}
    with RuntimeContext(
        env={}, transport=transport, asset_profile="all", artifact_mode="none"
    ) as context:
        raw = client.fetch_raw_fulltext(fixture.doi, metadata, context=context)
        article = client.to_article_model(metadata, raw, context=context)
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "all", root=tmp_path, operation="index"
    )
    assert not checks.issues
    objects = json.loads(files["objects.json"])["objects"]
    (entry,) = [o for o in objects if o["source_anchor"] == "#table-1"]
    table = article.object_registry.objects[entry["object_id"]]
    assert entry["region"] == table.region == "supplementary"
    assert entry["label"] == table.label == label
    assert entry["title"] == table.title == expected.removeprefix(label + " ")
    assert not table.rich_caption
    (caption,) = [r for r in entry["occurrences"] if r["role"] == "caption"]
    assert caption["artifact"] == "body.md"
    assert caption["section_id"] == entry["section_id"]
    data = files["body.md"][caption["start_byte"] : caption["end_byte"]]
    assert visible_markdown(data.decode()) == expected


class SpringerHtmlTableTests(unittest.TestCase):
    def test_springer_classic_fixture_strips_chrome_and_spaces_numbered_headings(
        self,
    ) -> None:
        html = SPRINGER_CLASSIC_ARTICLE_FIXTURE.read_text(
            encoding="utf-8", errors="ignore"
        )

        markdown = _springer_markdown.extract_html_payload(
            html, SPRINGER_CLASSIC_LANDING_URL
        )["markdown_text"]

        for chrome in (
            "Save article",
            "View saved research",
            "Aims and scope",
            "Submit manuscript",
        ):
            self.assertNotIn(chrome, markdown)
        self.assertIn("## 1 Introduction", markdown)
        self.assertIn("## 2 Study area", markdown)
        self.assertIn("### 3.1 Glaciers", markdown)
        self.assertNotIn("## 1Introduction", markdown)
        self.assertNotIn(f"## {SPRINGER_CLASSIC_TITLE}", markdown)

    def test_render_table_markdown_handles_real_springer_classic_table_page(
        self,
    ) -> None:
        soup = BeautifulSoup(
            SPRINGER_CLASSIC_TABLE_FIXTURE.read_text(encoding="utf-8"), "html.parser"
        )
        table = soup.find("table")
        assert table is not None

        reference = source_ref(table, "table")
        [part] = table_parts(
            table, source=reference, read_cell=read_blocks, provider="springer"
        )
        markdown = table_fragment(part).text
        checks = Checks()
        [observed] = observe_table(table, source=reference, provider="springer")
        check_table_part(checks, observed, part)
        check_rendered_table(checks, part, markdown, target="body.md")
        assert not checks.issues
        assert soup.h1.get_text(" ", strip=True) == "Table 1 Model parameters"
        self.assertRegex(
            markdown,
            r"\|\s*Parameter\s*\|\s*Description\s*\|\s*Value\s*\|\s*Units\s*\|",
        )
        self.assertIn("Equilibrium shear stress", markdown)
        self.assertIn("τ<sub>0</sub>", markdown)
        self.assertIn("N m<sup>-2</sup>", markdown)

    def test_springer_html_injects_real_nature_inline_table_page_with_header_spans(
        self,
    ) -> None:
        metadata = {
            "doi": SPRINGER_NATURE_DOI,
            "title": SPRINGER_NATURE_TITLE,
            "landing_page_url": SPRINGER_NATURE_LANDING_URL,
            "fulltext_links": [],
        }
        responses = {
            SPRINGER_NATURE_LANDING_URL: {
                "headers": {"content-type": "text/html; charset=utf-8"},
                "body": SPRINGER_NATURE_ARTICLE_FIXTURE.read_bytes(),
                "url": SPRINGER_NATURE_LANDING_URL,
                "status_code": 200,
            },
            SPRINGER_NATURE_TABLE_URL: {
                "headers": {"content-type": "text/html; charset=utf-8"},
                "body": SPRINGER_NATURE_TABLE_FIXTURE.read_bytes(),
                "url": SPRINGER_NATURE_TABLE_URL,
                "status_code": 200,
            },
        }
        client = springer_provider.SpringerClient(
            transport=TablePageTransport(responses), env={}
        )

        raw_payload = client.fetch_raw_fulltext(SPRINGER_NATURE_DOI, metadata)
        article = client.to_article_model(metadata, raw_payload)
        assert raw_payload.content is not None
        markdown = raw_payload.content.markdown_text or ""

        self.assertEqual(raw_payload.content.route_kind, "html")
        self.assertEqual(article.source, "springer_html")
        self.assertNotIn("PAPER_FETCH_TABLE_PLACEHOLDER", markdown)
        self.assertIn("**Table 1**", markdown)
        self.assertIn(
            "**Table 1** The mean correlation values of SPI-x and SSI-1, and SPI-x and SGI-1 for each European region",
            markdown,
        )
        header = BeautifulSoup(markdown, "html.parser").table.thead
        first, second = header.select("tr")
        self.assertEqual(
            [(c.text, c.get("colspan")) for c in first.select("th")],
            [("Region in Europe", None), ("SSI-1", "4"), ("SGI-1", "4")],
        )
        self.assertEqual(
            [c.text for c in second.select("th")],
            ["", *(["SPI-1", "SPI-3", "SPI-6", "SPI-12"] * 2)],
        )
        self.assertIn("<strong>0.539</strong>", markdown)
        self.assertIn("<strong>0.579</strong>", markdown)
        note = "Values in bold indicate the highest correlation for each region."
        self.assertIn(note, markdown)
        self.assertNotIn("View all journals", markdown)
        self.assertLess(
            markdown.index("catchment properties and human activities"),
            markdown.index("**Table 1**"),
        )
        self.assertLess(markdown.index("<strong>0.579</strong>"), markdown.index(note))
        self.assertLess(markdown.index(note), markdown.index("## Discussion"))

    def test_springerlink_real_inline_table_keeps_its_position_in_the_article(self):
        transport = TablePageTransport(
            {
                url: {
                    "headers": {"content-type": "text/html; charset=utf-8"},
                    "body": fixture.read_bytes(),
                    "url": url,
                    "status_code": 200,
                }
                for url, fixture in (
                    (SPRINGER_CLASSIC_LANDING_URL, SPRINGER_CLASSIC_ARTICLE_FIXTURE),
                    (SPRINGER_CLASSIC_TABLE_URL, SPRINGER_CLASSIC_TABLE_FIXTURE),
                )
            }
        )
        client = springer_provider.SpringerClient(transport=transport, env={})
        metadata = {
            "doi": SPRINGER_CLASSIC_DOI,
            "title": SPRINGER_CLASSIC_TITLE,
            "landing_page_url": SPRINGER_CLASSIC_LANDING_URL,
            "fulltext_links": [],
        }
        raw = client.fetch_raw_fulltext(SPRINGER_CLASSIC_DOI, metadata)
        assert raw.content is not None
        article = client.to_article_model(metadata, raw)
        markdown = article.to_ai_markdown()
        caption = "**Table 1** Model parameters"
        self.assertIn("Equilibrium shear stress", markdown)
        self.assertLess(markdown.index("## 2 Study area"), markdown.index(caption))
        self.assertLess(
            markdown.index(caption), markdown.index("Results and discussion")
        )

    def test_springer_html_keeps_article_success_when_inline_table_page_has_no_table(
        self,
    ) -> None:
        metadata = {
            "doi": SPRINGER_CLASSIC_DOI,
            "title": SPRINGER_CLASSIC_TITLE,
            "landing_page_url": SPRINGER_CLASSIC_LANDING_URL,
            "fulltext_links": [],
        }
        responses = {
            SPRINGER_CLASSIC_LANDING_URL: {
                "headers": {"content-type": "text/html; charset=utf-8"},
                "body": SPRINGER_CLASSIC_ARTICLE_FIXTURE.read_bytes(),
                "url": SPRINGER_CLASSIC_LANDING_URL,
                "status_code": 200,
            },
            SPRINGER_CLASSIC_TABLE_URL: {
                "headers": {"content-type": "text/html; charset=utf-8"},
                "body": b"<html><head><title>Table 1</title></head><body><p>Unavailable</p></body></html>",
                "url": SPRINGER_CLASSIC_TABLE_URL,
                "status_code": 200,
            },
        }
        client = springer_provider.SpringerClient(
            transport=TablePageTransport(responses), env={}
        )

        raw_payload = client.fetch_raw_fulltext(SPRINGER_CLASSIC_DOI, metadata)
        article = client.to_article_model(metadata, raw_payload)
        assert raw_payload.content is not None
        markdown = raw_payload.content.markdown_text or ""
        extracted_assets = list(raw_payload.content.extracted_assets)

        self.assertEqual(article.source, "springer_html")
        self.assertNotIn("PAPER_FETCH_TABLE_PLACEHOLDER", markdown)
        self.assertNotRegex(markdown, r"\|\s*Parameter\s*\|\s*Description\s*\|")
        self.assertIn(
            f"**Table 1** Model parameters\n\nTable body unavailable.\n\n[View source table]({SPRINGER_CLASSIC_TABLE_URL})",
            markdown,
        )
        [missing] = [asset for asset in extracted_assets if asset["kind"] == "table"]
        self.assertEqual(missing["viewer_status"], "failed")
        self.assertEqual(missing["figure_page_url"], SPRINGER_CLASSIC_TABLE_URL)
        self.assertFalse(missing.get("url"))
        self.assertTrue(
            any(
                "did not include a table element" in warning
                for warning in article.quality.warnings
            ),
            article.quality.warnings,
        )

    def test_old_nature_extended_data_tables_render_table_image_or_degraded_placeholder(
        self,
    ) -> None:
        metadata = {
            "doi": OLD_NATURE_DOI,
            "title": OLD_NATURE_TITLE,
            "landing_page_url": OLD_NATURE_LANDING_URL,
            "fulltext_links": [],
        }
        table_1_url = f"{OLD_NATURE_LANDING_URL}/tables/1"
        table_2_url = f"{OLD_NATURE_LANDING_URL}/tables/2"
        table_3_url = f"{OLD_NATURE_LANDING_URL}/tables/3"
        table_4_url = f"{OLD_NATURE_LANDING_URL}/tables/4"
        table_1_image_url = "https://media.springernature.com/full/table-1.png"
        table_2_image_url = "https://media.springernature.com/full/table-2.png"
        responses = {
            OLD_NATURE_LANDING_URL: {
                "headers": {"content-type": "text/html; charset=utf-8"},
                "body": OLD_NATURE_ARTICLE_FIXTURE.read_bytes(),
                "url": OLD_NATURE_LANDING_URL,
                "status_code": 200,
            },
            table_1_url: {
                "headers": {"location": table_1_image_url},
                "body": b"<html><body>See Other</body></html>",
                "url": table_1_url,
                "status_code": 303,
            },
            table_1_image_url: {
                "headers": {"content-type": "image/png"},
                "body": png_bytes(441, 254),
                "url": table_1_image_url,
                "status_code": 200,
            },
            table_2_url: {
                "headers": {"content-type": "text/html; charset=utf-8"},
                "body": f"<html><body><img src='{table_2_image_url}'></body></html>".encode(),
                "url": table_2_url,
                "status_code": 200,
            },
            table_3_url: {
                "headers": {"content-type": "text/html; charset=utf-8"},
                "body": b"<html><body><p>Unavailable</p></body></html>",
                "url": table_3_url,
                "status_code": 200,
            },
            table_4_url: {
                "headers": {"content-type": "text/html; charset=utf-8"},
                "body": b"""
                <html><body><figure>
                  <figcaption>Extended Data Table 4 CMIP5 model summary</figcaption>
                  <table><thead><tr><th>Model</th><th>Scenario</th></tr></thead>
                  <tbody><tr><td>Model A</td><td>RCP8.5</td></tr></tbody></table>
                </figure></body></html>
                """,
                "url": table_4_url,
                "status_code": 200,
            },
        }
        client = springer_provider.SpringerClient(
            transport=TablePageTransport(responses), env={}
        )

        raw_payload = client.fetch_raw_fulltext(OLD_NATURE_DOI, metadata)
        assert raw_payload.content is not None
        markdown = raw_payload.content.markdown_text or ""
        extracted_assets = list(raw_payload.content.extracted_assets)

        controls = {
            asset["heading"]: asset
            for asset in extracted_assets
            if asset["kind"] == "table"
        }
        self.assertEqual(controls["Extended Data Table 1"]["url"], table_1_image_url)
        self.assertEqual(controls["Extended Data Table 2"]["url"], table_2_image_url)
        self.assertEqual(controls["Extended Data Table 3"]["viewer_status"], "failed")
        self.assertFalse(controls["Extended Data Table 3"].get("url"))
        self.assertRegex(markdown, r"\|\s*Model\s*\|\s*Scenario\s*\|")
        self.assertRegex(markdown, r"\|\s*Model A\s*\|\s*RCP8.5\s*\|")
        self.assertIn(f"![Extended Data Table 1]({table_1_image_url})", markdown)
        self.assertIn(
            "**Extended Data Table 1** Global summary of annual NEE", markdown
        )
        self.assertIn(f"![Extended Data Table 2]({table_2_image_url})", markdown)
        self.assertIn(
            f"**Extended Data Table 3** Total carbon emissions from wildfire for each TransCom region\n\nTable body unavailable.\n\n[View source table]({table_3_url})",
            markdown,
        )
        self.assertIn(
            "**Extended Data Table 4** CMIP5 Earth system models from PCMDI node 9",
            markdown,
        )
        self.assertLess(
            markdown.index("CMIP5 model summary"), markdown.index("Model A |")
        )
        self.assertIn(
            table_1_image_url, [asset.get("url") for asset in extracted_assets]
        )
