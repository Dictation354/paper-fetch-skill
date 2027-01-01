from __future__ import annotations

import pytest

from paper_fetch.models.render import render_provider_preview
from paper_fetch.providers._article_markdown_jats import parse_jats_xml
from paper_fetch.providers._jats_body import assess_jats_body_availability
from paper_fetch.reason_codes import (
    STRUCTURED_ARTICLE_NOT_FULLTEXT,
    STRUCTURED_MISSING_BODY_SECTIONS,
)


def _jats(*, article_type: str = "research-article", body: str = "") -> bytes:
    return f"""
<article article-type="{article_type}">
  <front>
    <journal-meta><journal-title>Example Journal</journal-title></journal-meta>
    <article-meta>
      <article-id pub-id-type="doi">10.1234/example</article-id>
      <title-group><article-title>Example article</article-title></title-group>
      <abstract><p>This abstract must not count as body prose.</p></abstract>
    </article-meta>
  </front>
  {body}
  <back>
    <ref-list>
      <ref><mixed-citation>A reference that must not count as body prose.</mixed-citation></ref>
    </ref-list>
  </back>
</article>
""".encode()


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ("", STRUCTURED_MISSING_BODY_SECTIONS),
        ("<body/>", STRUCTURED_MISSING_BODY_SECTIONS),
        (
            "<body><sec><title>References</title></sec></body>",
            STRUCTURED_MISSING_BODY_SECTIONS,
        ),
        (
            "<body><sec><p>Too short for a research article.</p></sec></body>",
            STRUCTURED_ARTICLE_NOT_FULLTEXT,
        ),
    ],
)
def test_jats_abstract_references_and_empty_body_do_not_satisfy_fulltext(
    body: str,
    reason: str,
) -> None:
    extraction = parse_jats_xml(_jats(body=body))
    assert extraction is not None

    availability = assess_jats_body_availability(
        extraction,
        min_body_chars=1200,
    )

    assert availability.accepted is False
    assert availability.reason == reason
    assert availability.body_char_count < 1200


def test_jats_normal_body_meets_provider_threshold() -> None:
    body_text = " ".join(["Substantive methods results and discussion prose."] * 35)
    extraction = parse_jats_xml(
        _jats(body=f"<body><sec><title>Results</title><p>{body_text}</p></sec></body>")
    )
    assert extraction is not None

    availability = assess_jats_body_availability(
        extraction,
        min_body_chars=1200,
    )

    assert availability.accepted is True
    assert availability.short_article_policy is False
    assert availability.reason == "structured_body_sections"


def test_jats_explicit_editorial_uses_short_body_policy() -> None:
    body_text = " ".join(["Editorial body prose."] * 10)
    extraction = parse_jats_xml(
        _jats(
            article_type="editorial",
            body=f"<body><p>{body_text}</p></body>",
        )
    )
    assert extraction is not None

    availability = assess_jats_body_availability(
        extraction,
        min_body_chars=1200,
    )

    assert availability.accepted is True
    assert availability.short_article_policy is True
    assert availability.min_body_chars == 120
    assert availability.reason == "structured_short_article_body"


def test_jats_xml_formatting_newlines_are_spaces_but_explicit_break_is_preserved() -> (
    None
):
    extraction = parse_jats_xml(
        _jats(
            body="""
<body><sec><title>Results</title>
  <p>Rate <italic>r</italic>
  = 1 and <italic>T<sub>leaf</sub> &lt;
  T<sub>air</sub></italic>.</p>
  <p>First<br/>— second.</p>
</sec></body>
"""
        )
    )

    assert extraction is not None
    markdown = render_provider_preview(extraction.body_sections)
    assert "Rate *r* = 1 and *T<sub>leaf</sub> < T<sub>air</sub>*." in (markdown)
    assert "First<br>— second." in markdown


def test_jats_embedded_blocks_do_not_leak_xml_tail_newlines() -> None:
    extraction = parse_jats_xml(
        _jats(
            body="""
<body><sec><title>Results</title>
  <p>Before <italic>value</italic>
    <list><list-item><p>Item</p></list-item></list>
  After <bold>block</bold>
  = done.</p>
</sec></body>
"""
        )
    )

    assert extraction is not None
    markdown = render_provider_preview(extraction.body_sections)
    assert "Before *value*" in markdown
    assert "- Item" in markdown
    assert "After **block** = done." in markdown


def test_jats_cals_tgroups_render_as_independent_ordered_grids() -> None:
    extraction = parse_jats_xml(
        _jats(
            body="""
<body><sec><title>Results</title>
  <table-wrap id="t1">
    <label>Table 1</label>
    <caption><p>Grouped measurements.</p></caption>
    <table>
      <tgroup cols="2">
        <colspec colname="a1"/><colspec colname="a2"/>
        <thead>
          <row><entry namest="a1" nameend="a2">(a) WBGT</entry></row>
          <row><entry colname="a1">Day</entry><entry colname="a2">Risk</entry></row>
        </thead>
        <tbody><row><entry colname="a1">1</entry><entry colname="a2">Low</entry></row></tbody>
      </tgroup>
      <tgroup cols="3">
        <colspec colname="b1"/><colspec colname="b2"/><colspec colname="b3"/>
        <thead>
          <row><entry namest="b1" nameend="b3">(b) T</entry></row>
          <row><entry colname="b1">Day</entry><entry colname="b2">Min</entry><entry colname="b3">Max</entry></row>
        </thead>
        <tbody><row><entry colname="b1">2</entry><entry colname="b2">10</entry><entry colname="b3">20</entry></row></tbody>
      </tgroup>
    </table>
    <table-wrap-foot><p>Source note.</p></table-wrap-foot>
  </table-wrap>
</sec></body>
"""
        )
    )

    assert extraction is not None
    markdown = render_provider_preview(extraction.body_sections)
    assert markdown.count("Table 1") == 1
    assert markdown.count("Grouped measurements.") == 1
    assert markdown.count("Source note.") == 1
    from bs4 import BeautifulSoup

    first, second = BeautifulSoup(markdown, "html.parser").find_all("table")
    assert first.thead.th["colspan"] == "2" and second.thead.th["colspan"] == "3"
    assert [c.text for c in first.thead.find_all("th")] == ["(a) WBGT", "Day", "Risk"]
    assert [c.text for c in second.thead.find_all("th")] == [
        "(b) T",
        "Day",
        "Min",
        "Max",
    ]
    assert [c.text for c in first.tbody.find_all("td")] == ["1", "Low"]
    assert [c.text for c in second.tbody.find_all("td")] == ["2", "10", "20"]
    assert extraction.semantic_losses.table_fallback_count == 0
    assert extraction.semantic_losses.table_layout_degraded_count == 0


def test_jats_caption_and_table_notes_follow_owned_source_blocks():
    extraction = parse_jats_xml(
        _jats(
            body="""<body><sec><title>Results</title><fig>
        <label>Figure 1</label><caption>Before <italic>panel</italic>.
        <wrapper><p>Middle <inline-formula><inline-graphic href="eq.png"/></inline-formula>.</p></wrapper>
        <p>End.</p></caption><graphic href="panel.png"/></fig>
        <table-wrap><label>Table 1</label><table><tr><td>Observed</td></tr></table>
        <table-wrap-foot><p>First.</p><wrapper><fn><p>Repeated.</p></fn>
        <fn><p>Repeated.</p></fn></wrapper><p>Last.</p></table-wrap-foot>
        </table-wrap></sec></body>"""
        ),
        source_url="https://example.org/article.xml",
    )
    # The figure starts before the formula nested in its caption.
    figure, formula, table = extraction.assets
    assert (
        formula["kind"] == "formula"
        and formula["original_url"] == "https://example.org/eq.png"
    )
    assert figure["link"] == "https://example.org/panel.png"
    assert [item["url"] for item in figure["alternatives"]] == [figure["link"]]
    assert figure["caption"].splitlines() == [
        "Before *panel*.",
        "Middle ![Formula](https://example.org/eq.png).",
        "End.",
    ]
    assert table["footnotes"] == ["First.", "Repeated.", "Repeated.", "Last."]
    markdown = render_provider_preview(extraction.body_sections)
    assert "\n\n".join(table["footnotes"]) in markdown


def test_object_paragraphs_nested_inside_a_list_do_not_qualify_as_body():
    prose = "Object explanation. " * 90
    result = parse_jats_xml(
        _jats(
            body=f"""<body><sec><list><list-item>
        <fig><long-desc><p>{prose}</p></long-desc></fig>
        <table-wrap><caption><p>{prose}</p></caption></table-wrap>
        </list-item></list></sec></body>"""
        )
    )
    assert result.body_char_count == 0
    assert not assess_jats_body_availability(result, min_body_chars=1200).accepted
