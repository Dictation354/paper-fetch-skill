from __future__ import annotations

from paper_fetch.models.render import render_provider_preview
from paper_fetch.providers._article_markdown_copernicus import parse_copernicus_xml
from paper_fetch.providers._article_markdown_jats import (
    parse_jats_xml,
)
from tests.golden_criteria import golden_criteria_asset


def test_shared_jats_renderer_normalizes_real_frontiers_and_copernicus_wrapping() -> (
    None
):
    frontiers = parse_jats_xml(
        golden_criteria_asset("10.3389/fmars.2023.1101972", "original.xml").read_bytes()
    )
    copernicus = parse_copernicus_xml(
        golden_criteria_asset("10.5194/acp-1-1-2001", "original.xml").read_bytes(),
        source_url="https://acp.copernicus.org/articles/1/1/2001/",
    )

    assert frontiers is not None
    assert copernicus is not None
    markdown = render_provider_preview(frontiers.body_sections)
    assert "; **Table 2**" in markdown
    assert ";\n**Table 2**" not in markdown
    assert copernicus.abstract_sections
    abstract = copernicus.abstract_sections[0].text
    assert "rate constant for OH + C<sub>3</sub>" in abstract
    assert "OH\n+ C<sub>3</sub>" not in abstract


def test_plos_nested_list_paragraphs_contribute_to_body_evidence():
    from xml.etree import ElementTree as ET

    from paper_fetch.providers.plos import parse_plos_xml

    doi = "10.1371/journal.pone.0126635"
    source = golden_criteria_asset(doi, "original.xml").read_bytes()
    url = f"https://journals.plos.org/plosone/article?id={doi}"
    root = ET.fromstring(source)
    parents = {child: parent for parent in root.iter() for child in parent}
    wrapped = root.findall("./body//p/list")
    expected = [p for listing in wrapped for p in listing.findall("list-item/p")]
    assert len(wrapped) == 4 and len(expected) == 16
    parsed = parse_plos_xml(source, source_url=url)
    # Compare the same article with just the embedded lists removed, then
    # with the exact same lists following their introducing paragraphs.
    for listing in wrapped:
        assert (
            not (listing.tail or "").strip() and list(parents[listing])[-1] is listing
        )
        parents[listing].remove(listing)
    without = parse_plos_xml(ET.tostring(root), source_url=url)
    assert parsed.body_paragraph_count - without.body_paragraph_count == len(expected)
    assert parsed.body_char_count > without.body_char_count
    for listing in wrapped:
        paragraph = parents[listing]
        owner = parents[paragraph]
        owner.insert(list(owner).index(paragraph) + 1, listing)
    sibling = parse_plos_xml(ET.tostring(root), source_url=url)
    assert parsed.body_paragraph_count == sibling.body_paragraph_count
    assert parsed.body_char_count == sibling.body_char_count
