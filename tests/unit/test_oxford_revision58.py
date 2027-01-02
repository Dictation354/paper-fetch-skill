"""Minimal variants of OUP's figure and paired table controls."""

import pytest
from bs4 import BeautifulSoup

from paper_fetch.providers.oxfordacademic import OxfordAcademicClient
from paper_fetch.workflow.acceptance.source_audit import verify_article_sources
from tests.support.oxford_html import (
    build_oxford_html_article,
    build_oxford_html_payload,
)
from tests.support.verification.observations import _same_grid

URL = "https://academic.oup.com/nar/article/1"


@pytest.mark.parametrize("root", ["article", 'div class="widget-ArticleFulltext"'])
@pytest.mark.parametrize(
    "source,filename", [("/f.jpeg", "f.tiff"), ("", "f.tiff"), ("", "other.tiff")]
)
def test_only_the_matching_viewer_replaces_a_missing_rendition(root, source, filename):
    html = f"""<{root}><h2>Results</h2><div class="fig-section" data-id="f1">
    <div class="graphic-wrap"><figure><img src="{source}" data-path-from-xml="f.tiff">
    <figcaption><div class="fig-label">Figure 1.</div><div class="fig-caption">
    <p>First <em>observation</em>.</p></div></figcaption></figure>
    <div class="figure-button-wrap"><a class="fig-view-orig" data-path-from-xml="{filename}"
    href="/view-large/figure//{filename}">Open in new tab</a></div></div></div>
    <p>Next.</p></{root.split()[0]}>"""
    payload = build_oxford_html_payload(html, URL, asset_profile="none")
    article = OxfordAcademicClient(None, {}).to_article_model({}, payload)
    verify_article_sources(payload.content, article)
    [figure] = article.object_registry.objects.values()
    assert figure.source_anchor == "f1:image-1"
    md = article.to_ai_markdown(max_tokens="full_text")
    assert md.count("Figure 1.") == 1
    assert md.count("First *observation*.") == 1
    assert md.index("Figure 1.") < md.index("First *observation*.") < md.index("Next.")
    assert ("view-large/figure/" in md) == (not source and filename == "f.tiff")
    assert ("![" in md) == bool(source)
    issues = article.source_evidence["checks"]["issues"]
    assert [i["code"] for i in issues] == ([] if source else ["unsupported_media"])


@pytest.mark.parametrize("destination", ["/link", "/different"])
def test_viewer_link_destination_decides_whether_the_second_grid_is_distinct(
    destination,
):
    html = f"""<article><h2>Results</h2><div class="table-wrap">
    <div class="table-overflow"><table><tr><td><a href="/link">Data</a></td></tr></table></div>
    <div class="table-modal"><table><tr><td><ext-link ext-link-type="uri" href="{destination}">Data</ext-link></td></tr></table>
    <div class="table-note"><p>Additional observation.</p></div></div></div></article>"""
    model = build_oxford_html_article(html, URL)
    [table] = model.object_registry.objects.values()
    md = model.to_ai_markdown(max_tokens="full_text")
    assert len(table.parts) == 1 + int(destination != "/link")
    assert md.count("Additional observation.") == 1
    assert md.count("https://academic.oup.com/link") == 1
    assert md.count("https://academic.oup.com/different") == int(destination != "/link")


@pytest.mark.parametrize(
    "filename,alt,parts",
    [("f.gif", "", 1), ("g.gif", "", 2), ("f.gif", "<alt-text>Extra</alt-text>", 2)],
)
@pytest.mark.parametrize("cell", ["th", "td"])
def test_viewer_formula_must_agree_with_the_physical_cell(filename, alt, parts, cell):
    html = f"""<article><h2>Results</h2><div class="table-wrap">
    <div class="table-overflow"><table><tr><{cell}><span class="inline-formula">
    <img src="/m_f.gif" alt="formula" data-path-from-xml="f.gif"></span> var</{cell}></tr></table></div>
    <div class="table-modal"><table><tr><{cell}><inline-formula>
    <inline-graphic href="{filename}">{alt}</inline-graphic></inline-formula> var</{cell}></tr></table></div>
    </div></article>"""
    model = build_oxford_html_article(html, URL)
    [table] = [o for o in model.object_registry.objects.values() if o.kind == "table"]
    assert len(table.parts) == parts


@pytest.mark.parametrize("marker", ["", "\u2060"])
def test_nested_tex_in_captions_and_prose_uses_the_inner_delimiters(marker):
    formula = rf"""<span class="inline-formula">{marker}<div class="tex-math display-math"> \( s\gg R \) </div>{marker}</span>"""
    article = build_oxford_html_article(
        f"""<article><h2>Results</h2><p>A {formula} B.</p>
        <div class="fig-section" data-id="f1"><figure><img src="/fig.jpg">
        <figcaption><div class="fig-label">Figure 1.</div><div class="fig-caption">
        <p>C {formula} D.</p></div></figcaption></figure></div></article>""",
        URL,
    )
    md = article.to_ai_markdown(max_tokens="full_text")
    assert r"A $s\gg R$ B." in md
    assert r"C $s\gg R$ D." in md
    assert not article.quality.semantic_losses.degraded_formulas


def test_named_formula_ids_and_a_unique_unnumbered_id_stay_intact():
    formulas = "".join(
        f"""<div class="formula-wrap"><div class="disp-formula" id="jumplink-{name}">
        <div class="jumplink-placeholder"><img src="/{i}.gif" alt="formula"></div></div></div>"""
        for i, name in enumerate(("eq1", ""))
    )
    model = build_oxford_html_article(
        f"<article><h2>Results</h2>{formulas}</article>", URL
    )
    assert [o.source_anchor for o in model.object_registry.objects.values()] == [
        "#jumplink-eq1",
        "#jumplink-",
    ]


@pytest.mark.parametrize(
    "heading,independent",
    [
        ("backsection-title", True),
        ("backacknowledgements-title", True),
        ("authorNotes-section-title", False),
        ("backfootnotegroup-title", False),
    ],
)
def test_only_an_explicit_notes_heading_owns_the_sibling_footnote(heading, independent):
    article = build_oxford_html_article(
        f"""<article><h2 class="{heading}">Group</h2><p>First.</p>
        <div class="footnote" content-id="FN1"><div class="footnote-content">
        <p class="footnote-compatibility">Note.</p></div></div></article>""",
        URL,
    )
    assert [s.heading for s in article.sections] == (
        ["Group", ""] if independent else ["Group"]
    )
    assert all(
        s.parent_id is None and s.kind == "back_matter" for s in article.sections
    )
    md = article.to_ai_markdown(max_tokens="full_text")
    assert md.count("Note.") == 1
    assert md.index("First.") < md.index("Note.")


@pytest.mark.parametrize("target", ["B1 B2", "B2 B1"])
def test_independent_grid_check_requires_the_ordered_citation_range(target):
    page = BeautifulSoup(
        f"""<table><tr><td><a class="xref-bibr" data-open="B1 B2" reveal-id="B1 B2">1–2</a></td></tr></table>
        <table><tr><td><xref ref-type="bibr" rid="{target}">1–2</xref></td></tr></table>""",
        "lxml",
    )
    assert _same_grid(*page.select("table"), URL) == (target == "B1 B2")


@pytest.mark.parametrize("filename", ["table.jpeg", "different.jpeg"])
def test_graphic_table_keeps_the_published_image_without_a_guessed_duplicate(filename):
    html = f"""<article><h2>Results</h2><div class="table-wrap">
    <div class="table-overflow"><table><tr><td><img alt="graphic"
    src="/m_table.jpeg" data-path-from-xml="table.jpeg"></td></tr></table></div>
    <div class="table-modal"><table><tr><td><inline-graphic href="{filename}"></inline-graphic></td></tr></table></div>
    <div class="table-wrap-foot"><p>Notes.</p></div></div></article>"""
    model = build_oxford_html_article(html, URL)
    [table] = [o for o in model.object_registry.objects.values() if o.kind == "table"]
    matches = filename == "table.jpeg"
    assert len(table.parts) == (1 if matches else 2)
    md = model.to_ai_markdown(max_tokens="full_text")
    assert md.count("/m_table.jpeg") == 1
    assert md.count("Notes.") == 1
    assert _same_grid(*BeautifulSoup(html, "lxml").select("table"), URL) == matches
