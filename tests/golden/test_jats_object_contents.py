"""Round-trip original PLOS object citations and same-article JATS object variants."""

import xml.etree.ElementTree as ET
from dataclasses import replace

import pytest
from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from paper_fetch.models.codec import article_from_payload
from paper_fetch.xml_security import parse_xml
from tests.golden_corpus import (
    build_article_from_fixture,
    golden_corpus_fixture_for_doi,
)


@pytest.mark.parametrize(
    ("doi", "journal", "count"),
    [
        ("10.1371/journal.pcbi.1003118", "ploscompbiol", 1),
        ("10.1371/journal.pbio.0040298", "plosbiology", 1),
        ("10.1371/journal.pone.0304873", "plosone", 34),
    ],
)
def test_original_plos_object_citations_keep_their_source_targets(doi, journal, count):
    fixture = golden_corpus_fixture_for_doi(doi)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "xml")
    expected = []
    base = f"https://journals.plos.org/{journal}/article?id={doi}#"
    for node in source.select(
        'fig xref[ref-type="bibr"], table-wrap xref[ref-type="bibr"]'
    ):
        rid = node["rid"]
        assert source.find("ref", id=rid) is not None
        expected.append((base + rid, node.get_text(strip=True)))
    assert len(expected) == count
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    parser = MarkdownIt("commonmark", {"html": True}).enable("table")
    for refs in ("none", "top1", "all"):
        markdown = article.to_ai_markdown(
            include_refs=refs, asset_profile="body", max_tokens="full_text"
        )
        doc = BeautifulSoup(parser.render(markdown), "lxml")
        actual = [
            (a["href"], a.get_text(strip=True))
            for a in doc.select("a[href]")
            if a["href"].startswith(base)
        ]
        assert actual == expected


@pytest.mark.parametrize(
    "doi",
    [
        "10.5194/hess-28-1-2024",
        "10.1371/journal.pcbi.1003118",
        "10.3389/fmars.2023.1101972",
    ],
)
def test_jats_same_article_objects_interleave_owned_text_and_panels(doi, tmp_path):
    fixture = golden_corpus_fixture_for_doi(doi)
    root = parse_xml(
        fixture.raw_path.read_bytes(), source=doi, allow_external_doctype=True
    )
    fig = root.find(".//body//fig")
    table = root.find(".//body//table-wrap")
    image_base = "https://example.org"
    extension = "png"
    if fixture.provider == "frontiers":
        image_base = "https://www.frontiersin.org/files/Articles/1101972/xml-images"
        extension = "webp"
    equation_url = f"{image_base}/equation.{extension}"
    panel_url = f"{image_base}/panel-two.{extension}"
    for owner in (fig, table):
        caption = owner.find("caption")
        caption_index = list(owner).index(caption)
        secondary = ET.fromstring(
            '<caption xml:lang="fr"><p>Légende traduite.</p></caption>'
        )
        owner.insert(caption_index + 1, secondary)
        prefix = ET.fromstring(
            f'<p>Object annotation <inline-formula><inline-graphic href="{equation_url}"/></inline-formula> at this position.</p>'
        )
        owner.insert(caption_index + 2, prefix)
        ET.SubElement(owner, "long-desc").text = "Object description."
        ET.SubElement(owner, "attrib").text = "Source attribution."
    fig.insert(
        list(fig).index(fig.find("long-desc")),
        ET.fromstring(
            f'<alternatives><graphic id="second-panel" href="{panel_url}"/>'
            '<graphic href="https://example.org/panel-two.tiff"/></alternatives>'
        ),
    )
    table.insert(
        list(table).index(table.find("long-desc")),
        ET.fromstring("<table><tr><td>Second grid value</td></tr></table>"),
    )
    path = tmp_path / "variant.xml"
    path.write_bytes(ET.tostring(root))
    binding = dict(
        fixture.baseline_input,
        path=str(path),
        source_url=fixture.source_url,
        route_kind="xml",
    )
    variant = replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
    article = article_from_payload(build_article_from_fixture(variant).to_dict())
    panels = [
        a
        for a in article.assets
        if a.kind == "figure" and a.anchor_key in {fig.get("id"), "second-panel"}
    ]
    assert len(panels) == 2 and panels[0].anchor_key != panels[1].anchor_key
    assert (panels[0].url or panels[0].original_url) != equation_url
    assert (panels[1].url or panels[1].original_url) == panel_url
    assert any(
        a.kind == "formula" and (a.url or a.original_url) == equation_url
        for a in article.assets
    )
    for assets in ("body", "all"):
        markdown = article.to_ai_markdown(
            asset_profile=assets, include_refs="none", max_tokens="full_text"
        )
        for owner, content in (
            (fig, panel_url),
            (table, "Second grid value"),
        ):
            label = " ".join(owner.findtext("label").split())
            expected = [
                label,
                "Légende traduite.",
                "Object annotation",
                equation_url,
                "at this position.",
                content,
                "Object description.",
                "Source attribution.",
            ]
            start = markdown.rindex("Légende traduite.", 0, markdown.index(content))
            section = next(s for s in article.sections if content in s.text)
            assert section.kind == "body"
            cursor = markdown.rindex(label, 0, start)
            for item in expected:
                cursor = markdown.index(item, cursor) + len(item)
        assert all(
            markdown.count(text) == 2
            for text in (
                "Légende traduite.",
                "Object annotation",
                "Source attribution.",
            )
        )
        assert markdown.count(panel_url) == 1
        assert "https://example.org/panel-two.tiff" not in markdown
