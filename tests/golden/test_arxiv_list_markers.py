"""按原始 LaTeXML 项目列表核对模型及最终的可见文本。"""

import pytest
from bs4 import BeautifulSoup

from tests.paths import FIXTURE_DIR
from tests.support.arxiv_graphic_replay import arxiv_html_payload, graphic_article
from tests.support.markdown_presentation import markdown_soup
from tests.support.replay import freeze_reading_artifacts
from tests.support.verification.source_audit import audit_source


@pytest.mark.parametrize(
    ("version", "glyph", "tex", "count"),
    [("2503.06823v1", "∙", r"\bullet", 3), ("2512.13961v2", "∘", r"\circ", 2)],
)
def test_list_labels_do_not_enter_the_prose(tmp_path, version, glyph, tex, count):
    path = (
        FIXTURE_DIR / "golden_criteria/_scenarios/revision59/arxiv" / f"{version}.html"
    )
    raw = path.read_bytes()
    source = BeautifulSoup(raw.decode(), "lxml")
    items = source.ul.find_all("li", recursive=False)
    assert len(items) == count
    assert [(item.mo.string, item.annotation.string) for item in items] == [
        (glyph, tex)
    ] * count
    expected = [item.p.get_text().strip() for item in items]
    html = (
        b'<article class="ltx_document"><section class="ltx_section">'
        + raw
        + b"</section></article>"
    )
    client, content, payload = arxiv_html_payload(
        version, f"https://arxiv.org/html/{version}", html
    )
    article, _ = graphic_article(client, content, payload)
    [section] = article.sections
    [block] = section.segments
    assert not block.ordered and not any(block.explicit_markers)
    assert [paragraph.content[0].value for (paragraph,) in block.items] == expected
    assert not audit_source(content, article)["checks"]["issues"]
    saved, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "none", root=tmp_path
    )
    assert not checks.issues and not checks.publication.issues
    [listing] = markdown_soup(saved["body.md"].decode()).select("ul")
    assert [item.get_text() for item in listing.select("li")] == expected
