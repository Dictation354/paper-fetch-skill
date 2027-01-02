"""Small LaTeXML examples distinguish typography from conflicting code."""

import base64

import pytest

from paper_fetch.models.schema import FetchEnvelope
from paper_fetch.models.segments import CodeBlock
from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance
from paper_fetch.workflow.acceptance.source_audit import verify_article_sources
from tests.support.arxiv_graphic_replay import arxiv_html_payload, graphic_article
from tests.support.verification.source_audit import audit_source


def _listing(raw, lines, *, numbered=False):
    token = base64.b64encode(raw.encode()).decode()
    data = f'<div class="ltx_listing_data"><a download href="data:text/plain;base64,{token}">⬇</a></div>'
    rows = "".join(f'<div class="ltx_listingline">{line}</div>' for line in lines)
    gutter = "ltx_lst_numbers_left" if numbered else ""
    prose = "We compare the output from the following two algorithms. " * 60
    document = f"""<article class="ltx_document"><section class="ltx_section">
    <h2>Results</h2><div class="ltx_para"><p>{prose}</p>
    <div class="ltx_listing ltx_lstlisting {gutter}">{data}{rows}</div>
    <p>Next example.</p></div></section></article>"""
    client, content, payload = arxiv_html_payload(
        "2401.00001v1", "https://arxiv.org/html/2401.00001v1", document.encode()
    )
    article, markdown = graphic_article(client, content, payload)
    verify_article_sources(content, article)
    report = evaluate_fetch_acceptance(
        FetchEnvelope(
            doi=article.doi,
            source=article.source,
            article=article,
            markdown=markdown,
            quality=article.quality,
        ),
        asset_profile="none",
    )
    issues = audit_source(content, article)["checks"]["issues"]
    assert "data:text" not in markdown and "⬇" not in markdown
    return article, markdown, report, [i["code"] for i in issues]


def test_printed_gutter_does_not_consume_a_literal_digit_or_trailing_blank_rows():
    source = "1 + 2\n  ...\n---\nresult = ''\n\n"
    rows = [
        f'<span class="ltx_tag ltx_tag_listingline">{number}</span>{text}'
        for number, text in enumerate(["1 + 2", " …", "—", "result = ”"], 1)
    ]
    article, markdown, report, issues = _listing(source, rows, numbered=True)
    _, code, after = article.sections[0].segments
    assert code.text == source and markdown.count(source) == 1
    assert after.content[0].value == "Next example."
    assert not issues and "block_boundary_lost" not in report.fidelity.issue_codes


@pytest.mark.parametrize(
    ("source", "row", "numbered"),
    [
        ("# omitted", "# shown", False),
        ("# shown\nmissing", "# shown", False),
        ("# shown", '<span class="ltx_tag_listingline">2</span># shown', True),
        (
            r"~\diffadd{# shown}~",
            '<span class="ltx_inline-block">-# shown</span>',
            False,
        ),
    ],
)
def test_unverified_listing_keeps_visible_comment_and_reports_loss(
    source, row, numbered
):
    article, markdown, report, issues = _listing(source, [row], numbered=numbered)
    assert not any(isinstance(seg, CodeBlock) for seg in article.sections[0].segments)
    assert "# shown" in markdown and "\n# shown" not in markdown
    assert "omitted" not in markdown and "missing" not in markdown
    assert "block_boundary_lost" in issues
    assert "block_boundary_lost" in report.fidelity.source_issue_codes
    assert report.overall == report.fidelity.status == "degraded"
