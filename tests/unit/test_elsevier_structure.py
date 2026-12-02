"""Small XML structural contracts, independent of article text or ids."""

from pathlib import Path

import pytest

from paper_fetch.models.markdown import normalize_markdown_text
from paper_fetch.providers._article_markdown_elsevier import render_elsevier_blocks
from paper_fetch.providers._article_markdown_elsevier_document import (
    build_article_structure,
)
from paper_fetch.providers._payloads import build_provider_payload
from paper_fetch.providers.elsevier import ElsevierClient
from paper_fetch.xml_security import parse_xml
from tests.support.markdown_lists import ancestor, inline_text, markdown_tree


def test_xml_section_labels_are_direct_and_never_inferred_or_repeated():
    root = parse_xml(b"""<sections><section><label>8.</label><section-title>Overview</section-title>
    <section><label>8.2.</label><section-title>Results</section-title><para>First.</para></section>
    <section><label>8.3.</label><section-title>8.3. Discussion</section-title><para>Second.</para></section>
    <section><section-title>Unnumbered</section-title><para>Third.</para></section>
    </section></sections>""")
    markdown = "\n".join(render_elsevier_blocks(root, heading_level=2))
    assert "## 8. Overview" in markdown
    assert "### 8.2. Results" in markdown
    assert "### 8.3. Discussion" in markdown
    assert "8.3. 8.3." not in markdown
    assert "### Unnumbered" in markdown


@pytest.mark.parametrize("label,marker", [("(1)", "- (1)"), ("99.", "99.")])
def test_xml_list_blocks_keep_parent_and_marker_width(label, marker):
    root = parse_xml(
        f"""<section><list><list-item><label>{label}</label><para>First step.</para>
    <para>Second paragraph.</para><formula><tex-math>x=1</tex-math></formula>
    <display><figure id="figure-new"/></display>
    <list><list-item><para>Nested step.</para></list-item></list>
    </list-item><list-item><label>{label}</label><para>Following step.</para></list-item></list></section>""".encode()
    )
    markdown = normalize_markdown_text(
        "\n".join(
            render_elsevier_blocks(
                root,
                heading_level=2,
                figure_lookup={
                    "figure-new": {
                        "key": "new",
                        "heading": "Figure 1",
                        "caption": "Original caption.",
                        "link": "figure.png",
                    }
                },
            )
        )
    )
    assert markdown.startswith(marker + " First step.")
    tree = markdown_tree(markdown)
    items = [n for n in tree.children[0].children if n.type == "list_item"]
    assert len(items) == 2
    assert "Following step." in inline_text(items[1])
    first = inline_text(items[0])
    assert "Second paragraph." in first and "x=1" in first
    assert "Original caption." in first and "Nested step." in first
    images = [n for n in tree.walk() if n.type == "image"]
    assert len(images) == 1 and ancestor(images[0], "list_item") is items[0]


def test_declarations_across_head_body_tail_preserve_order_without_duplicates():
    xml = b"""<article><head><data-availability id="changed"><section-title>Access statement</section-title><para>Head statement.</para></data-availability></head>
    <body><sections><section><section-title>Observations</section-title><para>Body observation.</para>
    <conflict-of-interest><section-title>Author disclosure</section-title><para>Body disclosure.</para></conflict-of-interest></section></sections></body>
    <tail><conflict-of-interest><section-title>Disclosure in tail</section-title><para>Tail disclosure.</para>
    <data-availability><section-title>Nested statement</section-title><para>Nested data.</para></data-availability></conflict-of-interest>
    <acknowledgment><section-title>Thanks</section-title><para>Final acknowledgment.</para></acknowledgment></tail></article>"""
    structure = build_article_structure(
        provider="elsevier",
        metadata={},
        xml_body=xml,
        xml_path=Path("article.xml"),
        assets=[],
    )
    markdown = "\n".join(section.text for section in structure.body_sections)
    paragraphs = [
        "Head statement.",
        "Body observation.",
        "Body disclosure.",
        "Tail disclosure.",
        "Nested data.",
        "Final acknowledgment.",
    ]
    assert [markdown.index(p) for p in paragraphs] == sorted(
        markdown.index(p) for p in paragraphs
    )
    assert all(markdown.count(p) == 1 for p in paragraphs)


def test_xml_keywords_and_graphical_abstract_reach_final_article():
    xml = b"""<article><head><keywords><section-title>Keywords</section-title><keyword><text>Canopy</text></keyword><keyword><text>Water flux</text></keyword></keywords>
    <abstract class="author"><abstract-sec><simple-para>Textual finding.</simple-para></abstract-sec></abstract>
    <abstract class="graphical"><section-title>Graphical abstract</section-title><abstract-sec><simple-para><display><figure id="changed-figure"><link locator="ga9"/></figure></display></simple-para></abstract-sec></abstract>
    </head><body><sections><section><section-title>Results</section-title><para>A measured result.</para></section></sections></body></article>"""
    raw = build_provider_payload(
        provider="elsevier",
        route_kind="official",
        source_url="https://api.elsevier.com/example",
        content_type="text/xml",
        body=xml,
    )
    client = ElsevierClient(None, {})
    article = client.to_article_model(
        {"doi": "10.1016/example", "keywords": ["Canopy", "Existing"]},
        raw,
        downloaded_assets=[
            {
                "source_ref": "ga9",
                "asset_type": "graphical_abstract",
                "url": "https://ars.els-cdn.com/ga9.jpg",
                "source_url": "https://ars.els-cdn.com/ga9.jpg",
            }
        ],
    )
    markdown = article.to_ai_markdown(max_tokens="full_text", asset_profile="all")
    assert article.metadata.keywords == ["Canopy", "Existing", "Water flux"]
    assert len(article.assets) == 1
    assert article.assets[0].section == "abstract"
    assert article.assets[0].render_state == "inline"
    assert markdown.count("https://ars.els-cdn.com/ga9.jpg") == 1
    assert markdown.index("ga9.jpg") < markdown.index("## Results")
    assert "Additional Figures" not in markdown
    assert all(
        "ga9.jpg" not in section.text
        for section in article.sections
        if section.kind == "body"
    )


def test_xml_source_roles_wrappers_repetitions_and_reference_notes_survive_codec():
    from dataclasses import asdict

    from paper_fetch.models.codec import article_from_payload

    source = b"""<article><head><abstract xml:lang="de"><abstract-sec><simple-para>Abstract.</simple-para></abstract-sec></abstract></head>
    <body><sections><section id="parent"><section-title>Supplementary data</section-title>
    <wrapper><para>Initial observation.</para><section id="nested"><section-title>Graphical abstract</section-title>
    <para>Repeated observation.</para></section><para>Repeated observation.</para></wrapper>
    <data-availability id="local"><section-title>Access</section-title><para>Local declaration.</para></data-availability>
    <para>Research continues.</para></section></sections></body>
    <tail><bibliography><section-title>References</section-title><bibliography-sec>
    <bib-reference><source-text>A source about metrics.</source-text></bib-reference>
    <para>Independent bibliography note.</para></bibliography-sec></bibliography></tail></article>"""
    raw = build_provider_payload(
        provider="elsevier",
        route_kind="xml",
        source_url="https://api.elsevier.com",
        content_type="text/xml",
        body=source,
    )
    article = ElsevierClient(None, {}).to_article_model(
        {"doi": "10.1016/test", "title": "A paper"}, raw
    )
    restored = article_from_payload(asdict(article))
    assert restored.sections == article.sections
    assert restored.sections[0].language == "de"
    assert [(s.heading, s.kind, s.source_selector) for s in restored.sections[1:6]] == [
        ("Supplementary data", "body", "#parent"),
        ("Graphical abstract", "body", "#nested"),
        ("", "body", "#parent"),
        ("Access", "data_availability", "#local"),
        ("", "body", "#parent"),
    ]
    assert restored.sections[-1].kind == "back_matter"
    markdown = restored.to_ai_markdown(
        max_tokens="full_text", include_refs="all", asset_profile="all"
    )
    offset = 0
    for text in (
        "## Supplementary data",
        "Initial observation.",
        "### Graphical abstract",
        "Repeated observation.",
        "Repeated observation.",
        "Local declaration.",
        "Research continues.",
        "Independent bibliography note.",
        "A source about metrics.",
    ):
        offset = markdown.index(text, offset) + len(text)
    assert markdown.count("Repeated observation.") == 2


def test_distinct_xml_figures_can_share_one_download_and_caption():
    xml = b"""<article><body><section><section-title>Figures</section-title>
    <para><display><figure id="first"><label>Figure 1</label><caption><simple-para>Same observation.</simple-para></caption><link locator="gr1"/></figure></display></para>
    <para>Between objects.</para>
    <para><display><figure id="second"><label>Figure 2</label><caption><simple-para>Same observation.</simple-para></caption><link locator="gr1"/></figure></display></para></section></body></article>"""
    structure = build_article_structure(
        provider="elsevier",
        metadata={},
        xml_body=xml,
        xml_path=Path("article.xml"),
        assets=[
            {
                "asset_type": "image",
                "source_ref": "gr1",
                "source_url": "https://example.test/fig.jpg",
            }
        ],
    )
    assert structure is not None
    text = "\n".join(section.text for section in structure.body_sections)
    assert (
        text.count("https://example.test/fig.jpg")
        == text.count("Same observation.")
        == 2
    )
    assert (
        text.index("![Figure 1]")
        < text.index("Between objects.")
        < text.index("![Figure 2]")
    )
    assert {entry["key"] for entry in structure.figure_entries} == {"first", "second"}
