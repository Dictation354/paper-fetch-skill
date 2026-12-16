from __future__ import annotations

import re
from itertools import pairwise

from tests.golden_corpus import (
    build_article_from_fixture,
    golden_corpus_fixture_for_doi,
)

DOI = "10.3389/fmars.2023.1101972"
IMAGE_URL = "https://www.frontiersin.org/files/Articles/1101972/xml-images/fmars-10-1101972-g001.webp"
TARGET_DOI = "10.3389/fpls.2020.01216"


def test_real_fmars_figure_and_scoc_equation() -> None:
    # Read the registered original.xml, not the constructed _frontiers_xml().
    article = build_article_from_fixture(golden_corpus_fixture_for_doi(DOI))
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )
    figure = next(
        a for a in article.assets if a.kind == "figure" and a.download_url == IMAGE_URL
    )
    assert "Effects of temperature and pH on the survival rate" in figure.caption
    assert "6-week incubation period" in figure.caption
    image = f"![Figure 1]({IMAGE_URL})"
    assert markdown.count(image) == 1
    assert (
        markdown.index("**Figure 1**")
        < markdown.index("Effects of temperature and pH on the survival rate")
        < markdown.index(image)
    )
    # M1 consists of the product of two fractions, dC/dt and V/A.
    from tests.support.canonical_content import comparable_cell

    equation = re.search(r"\(1\)\s*\$\$(.*?)\$\$", markdown, re.S)
    assert equation and comparable_cell(
        r"\text{SCOC =}\frac{dC}{dt}\frac{V}{A}"
    ) == comparable_cell(equation[1])
    assert "V is the volume of the overlying water" in markdown
    assert "A is the sediment surface area" in markdown


def test_real_fmars_treatment_table_preserves_species_and_cells() -> None:
    article = build_article_from_fixture(golden_corpus_fixture_for_doi(DOI))
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )
    compact = re.sub(r"\s+", " ", markdown)
    assert (
        "| Treatment | Control | Acidification | Temperature | Climate Change |"
        in compact
    )
    lanice = (
        "| **Temperature (° C)** | 18.3 ± 0.8 | 19.4 ± 0.9 | 21.1 ± 0.9 | 21.9 ± 1.4 |"
    )
    abra = (
        "| **Temperature (° C)** | 19.3 ± 0.5 | 19.4 ± 0.4 | 22.1 ± 0.8 | 22.4 ± 0.7 |"
    )
    assert lanice in compact
    assert abra in compact
    assert (
        compact.index(lanice)
        < compact.index("Abra alba", compact.index(lanice))
        < compact.index(abra)
    )
    assert (
        "| **pCO<sub>2</sub> (μatm)** | 496.3 ± 65.0 | 1515.7 ± 420.5 | 488.4 ± 67.8 | 1297.2 ± 195.2 |"
        in compact
    )


def test_fpls_table_notes_keep_original_paragraph_boundaries():
    import xml.etree.ElementTree as ET

    fixture = golden_corpus_fixture_for_doi(TARGET_DOI)
    source = ET.parse(fixture.raw_path)
    tables = source.findall(".//table-wrap")
    markdown = build_article_from_fixture(fixture).to_ai_markdown(
        max_tokens="full_text"
    )
    for table, next_table in pairwise(tables):
        paragraphs = table.findall("./table-wrap-foot/p")
        assert len(paragraphs) == 2
        before = "".join(paragraphs[0].itertext()).strip().rsplit(". ", 1)[-1]
        marker = paragraphs[1].find("sup")
        content = markdown.split(f"\n{table.findtext('label')}\n")[1].split(
            f"\n{next_table.findtext('label')}\n"
        )[0]
        assert content.count(f"{before}\n\n<sup>{marker.text}</sup>{marker.tail}") == 1
    assert len(tables) == 3
