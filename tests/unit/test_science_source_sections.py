"""Small AAAS article-column source/anti-source pairs."""

import pytest

from paper_fetch.extraction.html.signals import HtmlExtractionFailure
from paper_fetch.http import HttpTransport
from paper_fetch.models.codec import article_from_payload, model_to_payload
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.science import ScienceClient


def _article_html(body, back="", *, front=""):
    return f"""<article><h1>Source test</h1><div data-core-wrapper="content">
      <div id="abstracts">{front}<section id="abstract" role="doc-abstract" lang="en"><h2>Abstract</h2><p>First abstract.</p></section>
      <section role="doc-abstract" lang="es"><h2>Resumen</h2><p>Otro resumen.</p></section></div>
      <section id="bodymatter" property="articleBody"><div class="core-container">{body}</div></section>
      <section id="backmatter"><div class="core-container">{back}</div></section></div></article>"""


def _article(body, back="", *, front=""):
    doi = "10.1126/science.example"
    url = "https://www.science.org/doi/" + doi
    html = _article_html(body, back, front=front)
    client = ScienceClient(HttpTransport(), {})
    meta = {"doi": doi, "title": "Source test"}
    md, extraction = client.extract_markdown(html, url, metadata=meta)
    return client.to_article_model(
        meta,
        RawFulltextPayload(
            provider="science",
            content=ProviderContent(
                route_kind="html",
                source_url=url,
                body=html.encode(),
                content_type="text/html",
                markdown_text=md,
                body_sections=extraction.pop("body_sections"),
                diagnostics={
                    "extraction": extraction,
                    "availability_diagnostics": extraction["availability_diagnostics"],
                },
            ),
        ),
    )


def test_mixed_controls_repeated_sections_notes_and_asset_identity():
    prose = "This independent observation describes how references, permissions and open access affect research measurements in two study populations."
    body = f"""<section id="parent"><h2>Metrics</h2><p>{prose}</p>
    <div class="alert-signup__dropzone"><form class="news-article__newsletter"><h4>Subscribe action</h4></form></div>
    <div id="download-metrics-model"><section id="child"><h3>Metrics</h3><blockquote>Download</blockquote></section></div>
    <section id="data-availability"><h3>Archived measurements</h3><p>Repository text.</p></section><p>{prose}</p>
    <div class="figure-wrap"><button class="figure-pop-btn" data-open="viewer">Open in viewer</button>
    <figure class="graphic" id="F1"><img src="/shared.png"/><figcaption>First caption.</figcaption></figure></div>
    <figure class="graphic" id="F2"><img src="/shared.png"/><figcaption>Second caption.</figcaption></figure></section>"""
    back = """<section id="bibliography" role="doc-bibliography"><h2>References and Notes</h2><div role="list">
    <div role="listitem" data-has="label"><div class="label">1</div><div class="citations" id="R1"><div class="citation-content"><a href="/research">Download permissions</a> (2020).</div>
    <div class="external-links"><a href="https://doi.org/10.1234/record">Crossref</a></div></div><p>Entry note.</p></div></div>
    <p>A paper note beside the bibliography.</p><div class="truncation-wrapper"><button aria-controls="bibliography-collapsible-text">Show all references</button></div></section>"""
    art = _article(body, back)
    art.quality.extraction_revision -= 1
    restored = article_from_payload(model_to_payload(art))
    assert restored.quality == art.quality
    assert restored.to_ai_markdown() == art.to_ai_markdown()
    assert restored and restored.sections == art.sections
    assert [(s.heading, s.language) for s in art.sections if s.kind == "abstract"] == [
        ("Abstract", "en"),
        ("Resumen", "es"),
    ]
    assert [
        (s.heading, s.kind, s.source_selector)
        for s in art.sections
        if s.heading in {"Metrics", "Archived measurements"}
    ] == [
        ("Metrics", "body", "#parent > h2:nth-of-type(1)"),
        ("Metrics", "body", "#child > h3:nth-of-type(1)"),
        (
            "Archived measurements",
            "data_availability",
            "#data-availability > h3:nth-of-type(1)",
        ),
    ]
    assert [s.kind for s in art.sections if prose in s.text] == ["body", "body"]
    assert art.references[0].doi == "10.1234/record"
    assert "https://www.science.org/research" in art.references[0].raw
    md = restored.to_ai_markdown(
        max_tokens="full_text", include_refs="all", asset_profile="all"
    )
    assert md.count(prose) == md.count("/shared.png)") == 2
    names = [
        prose,
        "> Download",
        "Repository text.",
        prose,
        "First caption.",
        "Second caption.",
        "Entry note.",
        "A paper note beside the bibliography.",
    ]
    position = 0
    for value in names:
        position = md.index(value, position) + len(value)
    for control in [
        "Subscribe action",
        "Open in viewer",
        "Crossref",
        "Show all references",
    ]:
        assert control not in md


def test_end_matter_cannot_satisfy_missing_primary_body():
    with pytest.raises(HtmlExtractionFailure) as caught:
        _article(
            "",
            '<section class="core-supplementary-materials"><h2>Supplementary Materials</h2><p>'
            + "Substantial deposited materials. " * 150
            + "</p></section>",
        )
    assert caught.value.reason == "abstract_only"
    _, payload = caught.value.partial_extraction
    assert [s.language for s in payload["abstract_sections"]] == ["en", "es"]
    assert [s.kind for s in payload["body_sections"]] == ["supplementary"]


def test_eletters_keep_same_title_replies_apart_and_cannot_supply_article_text():
    replies = "".join(
        f"""<div class="eletters-comment">
        <h6 class="eletters-comment__title">Authors' response</h6>
        <div class="eletters-comment__description"><p>We thank {name}.</p>
        <p><a href="/evidence" data-xml-rid="R99">Evidence</a></p></div>
        <button>view more</button></div>"""
        for name in ("Peng and Zhou", "Han and colleagues")
    )
    forum = f'<div id="elettersSection"><h2>(0) eLetters</h2>{replies}</div>'
    with pytest.raises(HtmlExtractionFailure) as caught:
        _article("", forum)
    assert caught.value.reason == "abstract_only"
    markdown, payload = caught.value.partial_extraction
    assert "We thank" not in markdown
    assert not payload["body_sections"] and not payload.get("missing_reference_targets")
    letters = payload["eletters_markdown"]
    assert letters.count("## Authors' response") == 2
    assert letters.index("Peng and Zhou") < letters.index("Han and colleagues")
    assert letters.count("https://www.science.org/evidence") == 2
    assert "view more" not in letters and "(0)" not in letters


def test_pdf_failure_returns_only_the_public_article_regions(monkeypatch, tmp_path):
    from dataclasses import replace
    from unittest.mock import Mock

    from paper_fetch.providers._pdf_common import PdfFetchFailure
    from paper_fetch.providers.browser_runtime.types import BrowserFetchedHtml
    from paper_fetch.providers.browser_workflow.shared import (
        default_browser_workflow_deps,
    )

    doi = "10.1126/science.partial"
    url = "https://www.science.org/doi/" + doi
    html = """<article><h1>Public excerpt</h1><div data-core-wrapper="content">
    <section id="abstract" role="doc-abstract" lang="es"><h2>Resumen</h2><p>Resumen del estudio.</p></section>
    <section id="bodymatter"></section><section id="backmatter"><section id="ppv-message">
    <div role="paragraph"><b>Correction (2024):</b> Updated attribution.</div></section></section>
    </div></article>"""
    pdf = Mock(side_effect=PdfFetchFailure("not_found", "PDF was unavailable"))
    monkeypatch.setattr(
        "paper_fetch.providers.browser_workflow.pdf_fallback.fetch_seeded_browser_pdf_payload",
        pdf,
    )
    deps = replace(
        default_browser_workflow_deps(),
        ensure_runtime_ready=Mock(),
        fetch_html_with_browser=Mock(
            return_value=BrowserFetchedHtml(
                url,
                url,
                html,
                200,
                {"content-type": "text/html"},
                "Public excerpt",
                "",
                {},
            )
        ),
    )
    client = ScienceClient(HttpTransport(), {"XDG_DATA_HOME": str(tmp_path)}, deps=deps)
    meta = {"doi": doi, "title": "Public excerpt", "landing_page_url": url}
    payload = client.fetch_raw_fulltext(doi, meta)
    article = client.to_article_model(meta, payload)
    pdf.assert_called_once()
    assert not article.quality.has_fulltext
    assert article.quality.content_kind == "abstract_only"
    assert [(s.kind, s.language) for s in article.sections] == [
        ("abstract", "es"),
        ("back_matter", None),
    ]
    md = article.to_ai_markdown(max_tokens="full_text")
    assert "Resumen del estudio." in md and "Updated attribution." in md


def test_numbered_items_outside_bibliography_keep_their_prose():
    text = "This annotation records how sample identifiers were assigned to the control populations."
    article = _article(
        f'<section><h2>Sampling</h2><p>{text}</p><ul><li data-bib-id="R9">'
        f"<p>Independent numbered observation.</p></li></ul></section>"
    )
    assert not article.references
    assert any(
        "Independent numbered observation." in s.text
        for s in article.sections
        if s.kind == "body"
    )


def test_protocol_request_isolated_from_research_and_references():
    # Reduced backmatter structure observed in sciadv.ade8501.
    href = "https://en.bio-protocol.org/cjrap.aspx?eid=10.1126/science.example"
    control = f'<a href="{href}">View/request a protocol for this paper from <i>Bio-protocol</i>.</a>'
    prose = "The observations were repeated for each independent station. " * 10
    article = _article(
        f'<p>{prose}<a href="{href}">Cited protocol</a></p>',
        f"""<section id="supplementary-materials"><h2>Supplementary Materials</h2><p>Recorded data.</p></section>
        <div role="paragraph">{control}</div>
        <div role="paragraph">Independent comparison with <a href="{href}">Bio-protocol</a>.</div>
        <div role="paragraph"><a href="{href}2">Another article</a></div>
        <div role="paragraph"><a href="https://en.bio-protocol.org/research">Experimental procedure</a></div>
        <section id="bibliography"><h2>References</h2><p>Research note.</p></section>""",
    )
    restored = article_from_payload(model_to_payload(article))
    assert not any("View/request" in s.text for s in restored.sections)
    md = restored.to_ai_markdown(max_tokens="full_text", asset_profile="all")
    assert "View/request" not in md
    assert md.count(f"]({href})") == 2
    assert (
        md.index("Cited protocol")
        < md.index("Recorded data.")
        < md.index("Independent comparison")
        < md.index("Another article")
        < md.index("Experimental procedure")
        < md.index("Research note.")
    )


def test_labelled_acknowledgment_paragraphs_keep_original_text_and_links():
    prose = "The observations were repeated for each independent station. " * 10
    article = _article(f"""<p>{prose}</p>
        <section id="acknowledgments"><h2>Acknowledgments</h2>
        <div role="paragraph"><b>Funding:</b> Supported by grant ABC (Y.Y.).</div>
        <div role="paragraph"><b>Author contributions:</b> Y.Y. designed the research.</div>
        <div role="paragraph">We studied <b>Funding:</b> a survey.</div>
        <div role="paragraph"><b>Competing interests:</b> None.</div></section>""")
    restored = article_from_payload(model_to_payload(article))
    [funding] = restored.metadata.funding
    [contribution] = restored.metadata.contributions
    assert funding.source_text == "Funding: Supported by grant ABC (Y.Y.)."
    assert (
        contribution.source_text == "Author contributions: Y.Y. designed the research."
    )
    assert funding.recipient_ids == contribution.author_ids == []
    md = restored.to_ai_markdown()
    assert (
        md.count("Supported by grant ABC")
        == md.count("Y.Y. designed the research.")
        == 1
    )
    assert "a survey." in md and "Competing interests:" in md


def test_structured_abstract_keeps_its_children_and_the_separate_brief_abstract():
    from tests.support.browser_assets import browser_payload
    from tests.support.verification.source_audit import audit_source

    body = """<section id="conclusion"><h2>Results</h2>
    <p>This report independently measured the growth of three species in each habitat and
    followed the community through each sampling period to test the proposed association.</p></section>"""
    front = """<section id="editor-abstract" property="abstract" role="doc-abstract">
      <h2>Editor’s summary</h2><div role="paragraph">Publisher perspective.</div>
    </section><section id="structured-abstract" property="abstract" role="doc-abstract">
      <h2>Structured Abstract</h2>
      <section id="abs-sec-1"><h3>INTRODUCTION</h3><div role="paragraph">First abstract.</div></section>
      <section id="abs-sec-2"><h3>RATIONALE</h3><div role="paragraph">Context.</div></section>
    </section>"""
    client = ScienceClient(HttpTransport(), {})
    doi = "10.1126/science.example"
    meta = {"doi": doi, "title": "Source test"}
    page = _article_html(
        body,
        '<section id="acknowledgments"><h2>Acknowledgments</h2><p>We thank all participants.</p></section>',
        front=front,
    )
    raw = browser_payload(client, page, "https://www.science.org/doi/" + doi, meta)
    art = client.to_article_model(meta, raw)
    restored = article_from_payload(model_to_payload(art))
    assert restored and restored.to_ai_markdown() == art.to_ai_markdown()
    roles = [(s.heading, s.kind) for s in restored.sections]
    assert roles[:6] == [
        ("Editor’s summary", "back_matter"),
        ("Structured Abstract", "abstract"),
        ("INTRODUCTION", "abstract"),
        ("RATIONALE", "abstract"),
        ("Abstract", "abstract"),
        ("Resumen", "abstract"),
    ]
    parent = restored.sections[1]
    assert all(s.parent_id == parent.section_id for s in restored.sections[2:4])
    assert restored.to_ai_markdown(max_tokens="full_text").count("First abstract.") == 2
    assert (
        restored.metadata.abstract
        == "INTRODUCTION\n\nFirst abstract.\n\nRATIONALE\n\nContext."
    )
    assert not audit_source(raw.content, restored)["checks"]["issues"]
    for corrupted in (
        "First abstract.",
        "RATIONALE\n\nContext.\n\nINTRODUCTION\n\nFirst abstract.",
        "Publisher perspective.",
    ):
        restored.metadata.abstract = corrupted
        assert any(
            issue["code"] == "metadata_mismatch"
            and issue["target"] == "metadata.abstract"
            for issue in audit_source(raw.content, restored)["checks"]["issues"]
        )


@pytest.mark.parametrize(
    "prefix, extra",
    [
        ("", ""),
        ("", " Independent support was provided by our funders."),
        ("<i>Support was provided by our funders.</i> ", ""),
    ],
)
@pytest.mark.parametrize("inline_heading", [False, True])
@pytest.mark.parametrize("host", ["www.science.org", "www.sciencemag.org"])
def test_publisher_license_is_metadata_only_when_the_paragraph_has_no_author_statement(
    prefix, extra, inline_heading, host
):
    from tests.support.browser_assets import browser_payload
    from tests.support.verification.source_audit import audit_source

    doi = "10.1126/science.example"
    license_url = f"https://{host}/about/science-licenses-journal-article-reuse"
    text = (
        "Copyright © 2026 the authors, some rights reserved; exclusive licensee American Association "
        "for the Advancement of Science. No claim to original US government works."
    )
    prose = (
        "At each experimental site we recorded daily changes in the distribution. " * 6
    )
    html = f"""<article><h1>Measurements</h1><div data-core-wrapper="content">
      <section id="bodymatter" property="articleBody"><div class="core-container"><p>{prose}</p></div></section>
      <section id="backmatter"><div class="core-container"><section id="acknowledgments">
      <h2>Acknowledgments</h2><p>We thank all field workers.</p>
      <section data-type="license"><h3>License information:</h3>
      <div role="paragraph">{prefix}{text} <a href="{license_url}">License</a>.{extra}</div></section>
      </section></div></section></div></article>"""
    if inline_heading:
        html = html.replace(
            '<section data-type="license"><h3>License information:</h3>\n      <div role="paragraph">',
            '<div role="paragraph"><b>License information:</b> ',
        ).replace("</div></section>\n      </section>", "</div>\n      </section>")
    client = ScienceClient(HttpTransport(), {})
    meta = {"doi": doi, "title": "Measurements"}
    raw = browser_payload(client, html, "https://www.science.org/doi/" + doi, meta)
    article = client.to_article_model(meta, raw)
    restored = article_from_payload(model_to_payload(article))
    assert license_url in restored.metadata.license_urls
    markdown = restored.to_ai_markdown(max_tokens="full_text")
    assert "We thank all field workers." in markdown
    assert (text in markdown) == bool(extra or prefix)
    if prefix:
        assert "*Support was provided by our funders.*" in markdown
    if extra:
        assert extra in markdown and f"[License]({license_url})" in markdown
    checks = audit_source(raw.content, restored)["checks"]
    assert not checks["issues"]
    restored.metadata.license_urls.clear()
    assert any(
        issue["code"] == "metadata_mismatch"
        and issue["target"] == "metadata.license_urls"
        for issue in audit_source(raw.content, restored)["checks"]["issues"]
    )


def test_copyright_panel_excludes_only_standalone_aaas_notices():
    from tests.support.browser_assets import browser_payload

    doi = "10.1126/science.example"
    meta = {"doi": doi, "title": "Source test"}
    url = "https://www.science.org/content/page/science-licenses-journal-article-reuse"
    notice = (
        "Copyright © 2023 The Authors, some rights reserved; exclusive licensee American Association "
        "for the Advancement of Science. No claim to original U.S. Government Works."
    )
    link = f'<a href="{url}">Science Journals Default License</a>'
    terms = f"This is an article distributed under the terms of the {link}."
    panel = f"""<div id="core-collateral-info"><div id="tab-information">
        <section class="core-copyright"><h4>Copyright</h4>
        <div role="paragraph">{notice}</div>
        <div role="paragraph">{terms}</div>
        <div role="paragraph">{notice} Authors retain the accepted manuscript.</div>
        <div role="paragraph">{terms} Funding for publication was provided separately.</div>
        </section></div></div>"""
    page = _article_html(f"<p>{notice}</p><p>{terms}</p>").replace(
        "</article>", panel + "</article>"
    )
    client = ScienceClient(HttpTransport(), {})
    raw = browser_payload(client, page, "https://www.science.org/doi/" + doi, meta)
    article = article_from_payload(client.to_article_model(meta, raw).to_dict())
    [body] = [s for s in article.sections if s.kind == "body"]
    [rights] = [s for s in article.sections if s.heading == "Copyright"]
    assert rights.kind == "back_matter"
    for section in [body, rights]:
        assert section.text.count(notice) == section.text.count(url) == 1
    md = article.to_ai_markdown(max_tokens="full_text")
    assert md.count(notice) == md.count(url) == 2
    assert md.index("Authors retain the accepted manuscript.") < md.index(
        "Funding for publication was provided separately."
    )


@pytest.mark.parametrize("alternate_body", [False, True])
def test_row_group_observations_remain_in_distinct_physical_rows(alternate_body):
    from bs4 import BeautifulSoup

    from paper_fetch.extraction.table_grid import Covered
    from tests.support.browser_assets import browser_payload
    from tests.support.fidelity_sources import SCIENCE_GROUP

    doi = "10.1126/science.example"
    meta = {"doi": doi, "title": "Source test"}
    client = ScienceClient(HttpTransport(), {})
    caption = '<span class="heading">Table 1</span>. Observations.'
    if not alternate_body:
        caption = f'<div class="caption">{caption}</div>'
    table = f"""<figure id="T1" class="table"><div class="table-wrap">{SCIENCE_GROUP}</div>
        <figcaption>{caption}</figcaption></figure>"""
    html = _article_html(
        "<p>At each experimental site we measured the response of two independent "
        "populations to atmospheric conditions over two consecutive seasons.</p>"
        + table
    )
    if alternate_body:
        html = html.replace(' data-core-wrapper="content"', "").replace(
            'id="bodymatter" property="articleBody"', 'class="article__body"'
        )
    raw = browser_payload(client, html, "https://www.science.org/doi/" + doi, meta)
    art = article_from_payload(client.to_article_model(meta, raw).to_dict())
    (obj,) = [o for o in art.object_registry.objects.values() if o.kind == "table"]
    assert obj.label == "Table 1."
    markdown = art.to_ai_markdown(max_tokens="full_text")
    assert markdown.count("**Table 1.**\n\nObservations.") == 1
    (part,) = obj.parts
    first, second = part.groups[0].rows
    assert len(first) == 2 and len(second) == 1
    assert first[0].declared_rowspan == "2"
    assert part.grid[1][0] == Covered(first[0].cell_id)
    rendered = BeautifulSoup(markdown, "lxml")
    assert [
        [cell.get_text(strip=True) for cell in row.find_all("td")]
        for row in rendered.select("table tbody tr")
    ] == [["A", "10"], ["20"]]
