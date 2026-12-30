"""Small AAAS article-column source/anti-source pairs."""

import pytest

from paper_fetch.extraction.html.signals import HtmlExtractionFailure
from paper_fetch.http import HttpTransport
from paper_fetch.models.codec import article_from_payload, model_to_payload
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.science import ScienceClient


def _article(body, back=""):
    doi = "10.1126/science.example"
    url = "https://www.science.org/doi/" + doi
    html = f"""<article><h1>Source test</h1><div data-core-wrapper="content">
      <div id="abstracts"><section id="abstract" role="doc-abstract" lang="en"><h2>Abstract</h2><p>First abstract.</p></section>
      <section role="doc-abstract" lang="es"><h2>Resumen</h2><p>Otro resumen.</p></section></div>
      <section id="bodymatter" property="articleBody"><div class="core-container">{body}</div></section>
      <section id="backmatter"><div class="core-container">{back}</div></section></div></article>"""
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
    assert [s["language"] for s in payload["abstract_sections"]] == ["en", "es"]
    assert [s["kind"] for s in payload["body_sections"]] == ["supplementary"]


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
