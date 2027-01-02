"""LaTeXML 列表中的运算符标记与内容标签。"""

from dataclasses import replace

import pytest
from bs4 import BeautifulSoup

from tests.support.arxiv_graphic_replay import arxiv_html_payload, graphic_article
from tests.support.verification.inline_fidelity import source_events
from tests.support.verification.source_audit import audit_source


@pytest.mark.parametrize(
    ("container", "operator", "tex", "expected"),
    [
        ("ul", "∙", r"\bullet", None),
        ("ul", "∘", r"\circ", None),
        ("ol", "∘", r"\circ", "∘"),
        ("ul", "⊕", r"\oplus", "⊕"),
    ],
)
def test_math_marker_has_one_visible_representation(container, operator, tex, expected):
    markup = f"""<article class="ltx_document"><section class="ltx_section">
    <{container}><li class="ltx_item"><span class="ltx_tag_item">
    <math class="ltx_Math" alttext="{tex}"><semantics><mo>{operator}</mo>
    <annotation encoding="application/x-tex">{tex}</annotation></semantics></math>
    </span><p>Result.</p></li></{container}></section></article>"""
    version = "2401.00001v1"
    url = "https://arxiv.org/html/" + version
    client, content, payload = arxiv_html_payload(version, url, markup.encode())
    article, markdown = graphic_article(client, content, payload)
    [section] = article.sections
    [block] = section.segments
    assert block.ordered == (container == "ol")
    assert block.explicit_markers == (expected,)
    assert markdown.rstrip().endswith(
        "- " + (expected + " " if expected else "") + "Result."
    )
    source = BeautifulSoup(markup, "lxml").find(container)
    assert [value for name, value in source_events(source, url) if name == "li"] == [
        expected or ""
    ]
    assert not audit_source(content, article)["checks"]["issues"]

    section.segments = (replace(block, explicit_markers=(operator + tex,)),)
    issues = audit_source(content, article)["checks"]["issues"]
    assert any(issue["code"] == "block_boundary_lost" for issue in issues)
