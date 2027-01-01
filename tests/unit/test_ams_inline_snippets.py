"""Caption paragraphs copied from the four original AMS replays; no full article."""

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.rich_text import read_blocks, source_ref
from paper_fetch.extraction.source_ledger import html_document, mark_paths
from paper_fetch.models.segments import segment_text
from paper_fetch.providers._ams_dom import _normalize_ams_dom
from tests.golden_criteria import golden_criteria_scenario_asset


@pytest.mark.parametrize(
    "scenario,forbidden,expected",
    [
        (
            "ams_caption_aies-d-23-0093_1",
            ("σ 2",),
            ("Gaussian (*μ*, *σ*<sup>2</sup>)",),
        ),
        (
            "ams_caption_jpo-d-23-0234_1",
            ("γ 1", "A N", "ϕ ON", "ϕ 2", "</sub>(blue)"),
            (
                "*γ*<sub>1</sub>",
                "*A<sub>N</sub>*",
                "<strong>*ϕ*</strong><sub>ON</sub>",
                (
                    "$\\overset{\\cdot}{q}(q, \\phi_{2})$ (blue)",
                    "$\\overset{\\cdot}{q}(q,\\phi_{2})$ (blue)",
                    "$\\overset{˙}{q}{({q,\\phi_{2}})}$ (blue)",
                ),
                "<strong>*ϕ*</strong><sub>OFF</sub> (blue)",
            ),
        ),
        (
            "ams_caption_waf-d-24-0019_1",
            ("α 3 and β 3",),
            ("*α*<sub>3</sub> and *β*<sub>3</sub>",),
        ),
        (
            "ams_caption_jtech-d-24-0028_1",
            ("m s −1", "m s -1"),
            ("m s<sup>−1</sup>", "W m<sup>−2</sup>"),
        ),
    ],
)
def test_caption_inline_markup_from_source_paragraphs(scenario, forbidden, expected):
    html = golden_criteria_scenario_asset(scenario, "original.html").read_text()
    soup = BeautifulSoup(html, "lxml")
    with html_document("ams", html, "") as sources:
        mark_paths(soup)
        _normalize_ams_dom(soup)
        text = "\n".join(
            segment_text(block, sources.registry.resolve)
            for p in soup.find_all("p")
            for block in read_blocks(p, source_ref(p, "paragraph"))
        )
    for value in forbidden:
        assert value not in text
    for value in expected:
        assert (
            any(item in text for item in value)
            if isinstance(value, tuple)
            else value in text
        )
