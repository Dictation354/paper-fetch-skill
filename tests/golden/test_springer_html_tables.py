from __future__ import annotations

import re
import unittest

from bs4 import BeautifulSoup

from paper_fetch.extraction.html.tables import render_table_markdown
from paper_fetch.providers import _springer_markdown
from paper_fetch.providers import springer as springer_provider
from tests.golden_criteria import golden_criteria_asset
from tests.support.springer_table_pages import TablePageTransport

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

        markdown = render_table_markdown(
            table, label="Table 1.", caption="Model parameters"
        )

        self.assertIn("**Table 1.** Model parameters", markdown)
        self.assertRegex(
            markdown,
            r"\|\s*Parameter\s*\|\s*Description\s*\|\s*Value\s*\|\s*Units\s*\|",
        )
        self.assertIn("Equilibrium shear stress", markdown)
        self.assertIn("τ<sub>0</sub>", markdown)
        self.assertIn("N m<sup>-2</sup>", markdown)

    def test_springer_html_injects_real_nature_inline_table_page_with_flattened_headers(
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
        self.assertIn("**Table 1.**", markdown)
        self.assertIn(
            "**Table 1.** The mean correlation values of SPI-x and SSI-1, and SPI-x and SGI-1 for each European region",
            markdown,
        )
        self.assertRegex(
            markdown,
            r"\|\s*Region in Europe\s*\|\s*SSI-1 / SPI-1\s*\|\s*SSI-1 / SPI-3\s*\|\s*SSI-1 / SPI-6\s*\|",
        )
        self.assertIn("SGI-1 / SPI-12", markdown)
        self.assertIn("**0.539**", markdown)
        self.assertIn("**0.579**", markdown)
        note = "Values in bold indicate the highest correlation for each region."
        self.assertIn(note, markdown)
        self.assertNotIn("View all journals", markdown)
        self.assertLess(
            markdown.index("catchment properties and human activities"),
            markdown.index("**Table 1.**"),
        )
        self.assertLess(markdown.index("**0.579**"), markdown.index(note))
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
        caption = "**Table 1.** Model parameters"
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
            f"**Table 1.** Model parameters [Full table]({SPRINGER_CLASSIC_TABLE_URL}) "
            "[Table body unavailable: Springer inline table supplement for Table 1. did not include a table element.]",
            markdown,
        )
        self.assertFalse(
            any(asset.get("kind") == "table" for asset in extracted_assets)
        )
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
                "body": b"\x89PNG\r\n\x1a\ntable-one-image",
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

        for number in range(1, 5):
            label = f"Extended Data Table {number}"
            has_markdown_table = f"**{label}." in markdown and re.search(
                r"\|\s*Model\s*\|\s*Scenario\s*\|",
                markdown,
            )
            has_image_asset = any(
                asset.get("kind") == "table"
                and label in str(asset.get("heading") or "")
                and (asset.get("url") or asset.get("path"))
                for asset in extracted_assets
            )
            has_degraded_placeholder = any(
                line.startswith(f"**{label}.** ") and "[Table body unavailable:" in line
                for line in markdown.splitlines()
            )
            self.assertTrue(
                has_markdown_table or has_image_asset or has_degraded_placeholder,
                f"{label} was not rendered as a table, image asset, or degraded placeholder",
            )
        self.assertIn(f"![Extended Data Table 1]({table_1_image_url})", markdown)
        self.assertIn(
            "**Extended Data Table 1.** Global summary of annual NEE", markdown
        )
        self.assertIn(f"![Extended Data Table 2]({table_2_image_url})", markdown)
        self.assertIn(
            f"**Extended Data Table 3.** Total carbon emissions from wildfire for each TransCom region [Full table]({table_3_url}) "
            "[Table body unavailable: Springer inline table supplement for Extended Data Table 3. did not include a table element.]",
            markdown,
        )
        self.assertIn("**Extended Data Table 4.** CMIP5 model summary", markdown)
        self.assertIn(
            table_1_image_url, [asset.get("url") for asset in extracted_assets]
        )


if __name__ == "__main__":
    unittest.main()
