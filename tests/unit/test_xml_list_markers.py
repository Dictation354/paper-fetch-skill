"""List markers are independent of the text inside each XML paragraph."""

from xml.etree import ElementTree as ET

from paper_fetch.extraction.rich_text import read_blocks
from paper_fetch.models.schema import Section
from tests.support.markdown_presentation import markdown_soup
from tests.support.verification.fidelity import Checks
from tests.support.verification.markdown_evidence import check_blocks


def test_adjacent_nested_bullet_labels_have_one_marker_and_keep_literal_text():
    blocks = read_blocks(
        ET.fromstring("""
        <sec><list><list-item><label>•</label><p>Results</p>
          <list><list-item><label>•</label><p>Wind</p></list-item></list>
          <list><list-item><label>•</label><p>• denotes flux</p></list-item></list>
        </list-item></list></sec>
    """)
    )
    text = Section("Study", 2, "body", segments=blocks).text
    lists = markdown_soup(text).select("li > ul")
    assert [ul.get_text(strip=True) for ul in lists] == ["Wind", "• denotes flux"]
    checks = Checks()
    check_blocks(checks, blocks, text, target="body.md")
    assert not checks.issues
    for changed in (
        text.replace("Wind", "• Wind"),
        text.replace("• denotes", "denotes"),
    ):
        checks = Checks()
        check_blocks(checks, blocks, changed, target="body.md")
        assert "artifact_semantics_mismatch" in checks.codes("G5")


def test_mixed_xml_labels_keep_their_distinct_symbols():
    blocks = read_blocks(
        ET.fromstring("""
        <sec><list>
          <list-item><label>•</label><p>Wind</p></list-item>
          <list-item><label>○</label><p>Heat</p></list-item>
        </list></sec>
    """)
    )
    text = Section("Study", 2, "body", segments=blocks).text
    assert text == "- • Wind\n- ○ Heat"
