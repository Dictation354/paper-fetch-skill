"""Small source and model controls for Silverchair objects and HTML equations."""

from dataclasses import replace

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.source_ledger import Resource
from paper_fetch.models.codec import article_from_payload
from paper_fetch.models.segments import MathInline, Styled, Text
from paper_fetch.providers.rsc import RscClient
from tests.support.oxford_html import build_oxford_html_article
from tests.support.silverchair import build_html_payload
from tests.support.verification.fidelity import Checks
from tests.support.verification.inline_fidelity import (
    normalized,
    source_events,
    xml_targets,
)
from tests.support.verification.object_fields import check_object_fields
from tests.support.verification.observations import _same_grid
from tests.support.verification.publisher_regions import check_publisher_fields
from tests.support.verification.source_coverage import _inspect

RSC_URL = "https://pubs.rsc.org/sc/article/1/2/3/4/article"
OXFORD_URL = "https://academic.oup.com/bioinformatics/article/1/2/3/4"


def _raw(html, url):
    resource = Resource("primary", "html", html.encode(), url)
    nodes = {path: n for path, _, n in _inspect(resource.parse(), "html")}
    return resource, nodes, xml_targets(nodes)


@pytest.mark.parametrize(
    "markup,display_id,label",
    [
        (
            '<div class="formula-wrap"><div class="disp-formula" id="E">'
            '<math><mi>x</mi></math></div><span class="label title-label">4.6</span></div>',
            "E",
            "4.6",
        ),
        (
            '<div class="html-disp-formula-info"><div class="f">'
            '<math><mi>x</mi></math></div><div class="l">(2)</div></div>',
            "",
            "(2)",
        ),
        (
            '<div class="html-disp-formula-info"><div class="f">'
            '<mjx-container><mjx-lazy></mjx-lazy></mjx-container></div><div class="l">(3)</div></div>',
            "",
            "(3)",
        ),
        (
            '<div class="p"><div class="formula" id="UE27">'
            '<script type="math/mml"><math><mi>x</mi></math></script></div></div>',
            "UE27",
            "",
        ),
    ],
)
def test_one_display_per_source_expression_keeps_its_following_label(
    markup, display_id, label
):
    # An adjacent plain formula div is inline. Only the publisher's display
    # structure separates the expression and the following printed label.
    body = BeautifulSoup(
        "<body>First."
        + markup
        + 'Last.<div class="formula"><math><mi>y</mi></math></div></body>',
        "lxml",
    ).body
    assert normalized(source_events(body, "")) == (
        ("text", "First."),
        ("display", display_id),
        *((("p", ""), ("text", label), ("/p", "")) if label else ()),
        ("text", "Last."),
        ("math", body.select_one("div.formula:last-child > math")),
    )


def test_html_display_equation_preserves_script_direction_line_break_and_number():
    doi = "10.1039/d5gc03562g"
    html = f"""<meta name="citation_doi" content="{doi}"><meta name="citation_title" content="Sample"><div class="article-body"><div class="widget-ArticleFulltext">
    <div class="article-section-wrapper"><h2 class="section-title">Results</h2>
    <p>{"The response was measured at a range of frequencies. " * 20}</p>
    <div class="formula-wrap" content-id="eqn1"><div class="disp-formula" id="jumplink-eqn1"><em>p</em><sub>0</sub> = 10<sup>2</sup><br/>+ 8</div>
    <span class="label title-label">(1)</span></div></div></div></div>"""
    client = RscClient(None, {})
    payload = build_html_payload(client, html, RSC_URL, {"doi": doi})
    article = article_from_payload(
        client.to_article_model({"doi": doi}, payload).to_dict()
    )
    raw, nodes, targets = _raw(html, RSC_URL)

    def inspect():
        checks = Checks()
        check_publisher_fields(checks, "rsc", nodes, article, raw, targets)
        return [issue.code for issue in checks.issues]

    assert not inspect()
    markdown = article.to_ai_markdown(max_tokens="full_text")
    assert "*p*<sub>0</sub> = 10<sup>2</sup><br>+ 8\n\n(1)" in markdown
    ((section, index),) = (
        (s, i)
        for s in article.sections
        for i, block in enumerate(s.segments)
        if block.source.role == "formula"
    )
    segments = section.segments
    block = segments[index]
    changed = tuple(
        replace(item, style="sub")
        if isinstance(item, Styled) and item.style == "sup"
        else item
        for item in block.content
    )
    section.segments = (
        *segments[:index],
        replace(block, content=changed),
        *segments[index + 1 :],
    )
    assert "inline_semantics_lost" in inspect()
    section.segments = (*segments[: index + 1], *segments[index + 2 :])
    assert "formula_label_mismatch" in inspect()


def test_multiple_caption_and_note_positions_survive_paired_tables():
    html = """<article><div class="table-wrap" id="t">
      <div class="table-wrap-title"><span class="label">Table 1</span><span class="caption">First <sup>2</sup></span></div>
      <div class="table-overflow"><table><tr><td>10</td></tr></table></div>
      <div class="table-wrap-foot"><p>First note</p><p>Its continuation</p></div>
      <div class="table-wrap-title"><span class="caption">Second</span></div>
      <div class="table-overflow"><table><tr><td>20</td></tr></table></div>
      <div class="table-wrap-foot"><p>Last note</p></div>
    </div></article>"""
    built = build_oxford_html_article(
        html, OXFORD_URL, "10.1093/bioinformatics/btaa161"
    )
    article = article_from_payload(built.to_dict())
    registry = article.object_registry
    (table,) = (o for o in registry.objects.values() if o.kind == "table")
    raw, nodes, targets = _raw(html, OXFORD_URL)

    def inspect():
        checks = Checks()
        check_object_fields(checks, raw, nodes, registry, targets)
        return [issue.code for issue in checks.issues]

    assert not inspect()
    output = article.to_ai_markdown(max_tokens="full_text")
    cursor = 0
    for value in (
        "Table 1",
        "First <sup>2</sup>",
        ">10<",
        "First note",
        "Its continuation",
        "Second",
        ">20<",
        "Last note",
    ):
        assert output.count(value) == 1
        cursor = output.index(value, cursor) + len(value)
    table.label = "Table 2"
    assert "table_label_mismatch" in inspect()
    table.label = "Table 1"
    para = table.rich_caption[0]
    table.rich_caption = (
        replace(para, content=(Text(para.source, "First 2"),)),
        *table.rich_caption[1:],
    )
    assert "inline_semantics_lost" in inspect()
    table.rich_caption = (para, *table.rich_caption[1:])
    table.notes = table.notes[:-1]
    assert "inline_semantics_lost" in inspect()


def test_silverchair_modal_equivalence_requires_original_link_and_image():
    def grid(markup, tag="td"):
        return BeautifulSoup(
            f"<table><tr><{tag}>{markup}</{tag}></tr></table>", "lxml"
        ).table

    primary = grid('(<a href="javascript:;" ref-data-modal-source-id="ref17">17</a>)')
    mirror = (
        '<xref ref-type="bibr" rid="ref17" specific-use="ref-style=base-text">17</xref>'
    )
    assert _same_grid(primary, grid(mirror))
    assert not _same_grid(primary, grid(mirror.replace("ref17", "ref18")))
    assert not _same_grid(primary, grid(mirror.replace("17</", "16</")))
    primary = grid('<img path-from-xml="a.png" alt="p"/>')
    mirror = '<inline-graphic href="a.png"><alt-text>p</alt-text></inline-graphic>'
    assert _same_grid(primary, grid(mirror))
    assert not _same_grid(primary, grid(mirror.replace("a.png", "b.png")))
    assert not _same_grid(primary, grid(mirror.replace(">p<", ">q<")))
    assert _same_grid(grid("RS<br/>PS"), grid("RS<break/>PS"))
    primary = BeautifulSoup(
        '<div class="table-overflow"><table><tr><th>First Qu.'
        '<span aria-hidden="true" style="display: none;">.\xa0</span>'
        "</th></tr></table></div>",
        "lxml",
    ).table
    assert _same_grid(primary, grid("First Qu.", "th"))
    assert not _same_grid(primary, grid("First Qu", "th"))
    for first, second in (
        ("RS<br/>PS", "RSPS"),
        ("<p>10</p><p>20</p>", "1020"),
        ("<em>1</em>2", "1<em>2</em>"),
        ("<math><mi>x</mi></math>", "<math><mi>y</mi></math>"),
        ("<a href='one'>Data</a>", "<a href='two'>Data</a>"),
    ):
        assert not _same_grid(grid(first), grid(second))


def test_annual_menu_requires_the_real_article_or_reference_list_beside_it():
    from tests.support.verification.publisher_regions import annual_navigation

    def menu(owner, title, after):
        page = BeautifulSoup(
            f"""<div id="article-level-0-back"><div class="articleSection {owner}">
              <div class="articleSection"><div class="sectionDivider">
                <div class="title"><a id="heading">{title}</a></div>
                <div class="menuButton">Contents</div></div>
                <div class="dropDownMenu"><a class="menuLink" href="#heading">{title}</a></div>
              </div>{after}</div></div>""",
            "lxml",
        )
        return page.select_one(".articleSection > .articleSection")

    title = '<h1><span class="article-title">Study</span></h1>'
    front = menu("article-title-and-authors", "", title)
    assert annual_navigation(front)
    assert not annual_navigation(menu("article-title-and-authors", "Methods", title))
    assert not annual_navigation(menu("article-title-and-authors", "", "<p>Study</p>"))
    front.append("Confidence interval")
    assert not annual_navigation(front)
    references = '<span class="references"><ol id="articlereference"><li class="refbody">Study</li></ol></span>'
    assert annual_navigation(menu("", "Citations", references))
    assert not annual_navigation(menu("", "Citations", "<p>Samples</p>"))


@pytest.mark.parametrize("version", ["3.0", "4.0"])
def test_iop_license_link_and_statement_have_to_agree(version):
    from tests.support.verification.publisher_regions import publisher_owner

    def owner(href_version, suffix=""):
        page = BeautifulSoup(
            f"""<div class="wd-jnl-art-license"><div class="media-body"><p>
            Original content from this work may be used under the terms of the
            <a class="webref" href="http://creativecommons.org/licenses/by/{href_version}">Creative Commons Attribution {version} licence</a>.{suffix}</p></div></div>""",
            "lxml",
        )
        return publisher_owner(page.p, "iop")

    assert owner(version) == owner(version + "/") == "publisher_license"
    assert owner("4.0/" if version == "3.0" else "3.0/") == "prose"
    assert owner(version, " Permission was updated for Figure 2.") == "prose"


def test_iop_algorithm_title_italic_run_includes_a_superscript_and_reference():
    root = BeautifulSoup(
        '<p><strong><a class="proclaim-title" name="proc1"></a>Algorithm 1.</strong>'
        '<span class="proclaim italic">iRprop<sup>−</sup> [<a class="cite" href="#bib28">28</a>]</span></p>',
        "lxml",
    )
    events = list(source_events(root.p))
    assert [kind for kind, _ in events if kind != "text"] == [
        "strong",
        "/strong",
        "em",
        "sup",
        "/sup",
        "a",
        "/a",
        "/em",
    ]


def test_iop_publisher_panels_do_not_claim_neighboring_prose_or_equal_text():
    from tests.support.verification.publisher_regions import publisher_owner

    page = BeautifulSoup(
        """<div class="article-meta">
          <div class="wd-jnl-art-peer-review"><p><a id="wd-peer-method">Review</a></p><p>Method</p></div>
          <div class="wd-jnl-art-dates"><ol><li><span itemprop="datePublished">1977</span></li></ol></div>
          <p>Buy this article in print</p></div>
          <div class="hover-trigger"><div class="epub-label">
          <p id="epub-description"><a href="/reader">Read online</a></p><p>ePub</p></div></div>
          <div class="article-content"><a href="/data"><h2 id="supplDataLink" class="collapse-blocked">Data</h2></a>
          <h2 class="collapse-blocked">Data</h2></div>""",
        "lxml",
    )
    assert [publisher_owner(node, "iop") for node in page.select("p, li, h2")] == [
        "metadata",
        "prose",
        "metadata",
        "prose",
        "publisher_controls",
        "prose",
        "publisher_controls",
        "prose",
    ]


def test_royal_controls_require_the_matching_rail_or_consent_panel():
    from tests.support.verification.publisher_regions import publisher_owner

    badge = """<div class="article-scite-badge"><div class="widget-SciteBadge">
      <div class="scite-badge" data-doi="10.1098/test">
        <img alt="logo"><p>More information</p>
      </div></div></div>"""
    controls = """<div id="onetrust-pc-sdk" role="region">
       <section><h3>Preferences</h3><p>More information</p></section>
       <div class="ot-search-cntr"><svg><title>Search Icon</title></svg></div>
       <ul class="ot-fltr-opts"><li class="ot-fltr-opt">Filter</li></ul>
       <div class="ot-pc-logo"><img alt="logo"></div></div>"""
    page = BeautifulSoup(
        f"""<body><div class="right-rail">{badge}</div>
        <div id="onetrust-consent-sdk">{controls}</div>
        <article class="article-body">{badge}{controls}</article></body>""",
        "lxml",
    )
    kinds = [
        publisher_owner(n, "royalsocietypublishing")
        for n in page.select("img, p, h3, title, li")
    ]
    assert kinds == ["publisher_controls"] * 7 + ["prose"] * 7


def test_acs_award_and_two_figure_label_positions_use_their_own_source():
    from paper_fetch.providers.acs import AcsClient

    doi = "10.1021/acs.test"
    url = "https://pubs.acs.org/doi/" + doi
    html = f"""<div class="metadata-funding"><div class="funding-group"><ul><li>
    <div class="award-group"><strong>Award group</strong><ul>
    <li><div class="funding-source">Lab A</div></li>
    <li><div class="award-id">42</div></li></ul></div>
    </li></ul></div></div>
    <div class="article-body"><h2>Results</h2>
    <p>{"We tested the polarization of the surface. " * 30}</p>
    <div class="fig fig-section" data-id="f1">
    <div class="fig-label">Figure 1</div>
    <div class="graphic-wrap"><img src="/a.jpg"></div>
    <div class="graphic-bottom"><div class="label fig-label">Figure 1.</div>
    <div class="caption fig-caption"><p>Force at <em>t</em>.</p></div>
    </div></div></div>"""
    client = AcsClient(None, {})
    payload = build_html_payload(client, html, url, {"doi": doi})
    article = article_from_payload(
        client.to_article_model({"doi": doi}, payload).to_dict()
    )
    raw, nodes, targets = _raw(html, url)

    def inspect():
        checks = Checks()
        check_publisher_fields(checks, "acs", nodes, article, raw, targets)
        check_object_fields(checks, raw, nodes, article.object_registry, targets)
        return {issue.code for issue in checks.issues}

    assert not inspect()
    (grant,) = article.metadata.funding
    assert (grant.agency, grant.award_numbers) == ("Lab A", ["42"])
    (figure,) = article.object_registry.objects.values()
    assert figure.label == "Figure 1"
    text = article.to_ai_markdown(max_tokens="full_text")
    assert "**Figure 1.**" in text and "Force at *t*." in text
    assert text.count("Lab A") == 1
    grant.award_numbers = ["41"]
    assert "metadata_mismatch" in inspect()
    grant.award_numbers = ["42"]
    figure.label = "Figure 2"
    assert "figure_label_mismatch" in inspect()
    figure.label = "Figure 1"
    figure.rich_caption = figure.rich_caption[:-1]
    assert "inline_semantics_lost" in inspect()


def _article_with_fields(content):
    from paper_fetch.providers.wiley import WileyClient
    from tests.support.verification.source_audit import audit_source

    metadata = {"doi": "10.1234/unit", "title": "Study"}
    url = "https://onlinelibrary.wiley.com/doi/10.1234/unit"
    raw = f"""<article><div class="article__body article-section__content">
        <h2>Results</h2><p>{"The sample was first exposed to light. " * 36}</p>
        {content}<p>The end.</p></div></article>"""
    client = WileyClient(None, {})
    payload = build_html_payload(client, raw, url, metadata)
    article = article_from_payload(client.to_article_model(metadata, payload).to_dict())

    def issues():
        return {
            (i["gate"], i["code"])
            for i in audit_source(payload.content, article)["checks"]["issues"]
        }

    assert not issues()
    return article, issues


def test_interleaved_panel_captions_belong_to_their_preceding_images():
    article, issues = _article_with_fields("""
    <figure id="pair"><p><img id="p1" src="/a.png"></p><figcaption>Figure 1. First.</figcaption>
    <p><img id="p2" src="/b.png"></p><figcaption>Figure 2. Second.</figcaption></figure>""")
    first, second = article.object_registry.objects.values()
    assert second.parent_object_id == first.object_id
    text = article.to_ai_markdown(max_tokens="full_text", asset_profile="all")
    assert (
        text.index("/a.png")
        < text.index("First.")
        < text.index("/b.png")
        < text.index("Second.")
    )
    first.rich_caption, second.rich_caption = second.rich_caption, first.rich_caption
    assert ("G2", "inline_semantics_lost") in issues()


def test_image_and_formula_uses_in_a_caption_are_checked_individually():
    article, issues = _article_with_fields("""
    <figure><img src="/a.png"><figcaption>Figure 1. First
      <span class="inline-equation"><img src="/x.png"></span> and
      <span class="inline-equation"><img src="/y.png"></span>.</figcaption></figure>""")
    obj = next(x for x in article.object_registry.objects.values() if x.rich_caption)
    (caption,) = obj.rich_caption
    x, y = (i for i in caption.content if getattr(i, "role", "") == "formula")
    obj.rich_caption = (
        replace(
            caption,
            content=tuple(
                replace(i, object_id=y.object_id)
                if i is x
                else replace(i, object_id=x.object_id)
                if i is y
                else i
                for i in caption.content
            ),
        ),
    )
    assert ("G4", "object_binding_unresolved") in issues()


def test_native_table_caption_math_and_selected_cell_images_have_separate_evidence():
    article, issues = _article_with_fields("""
    <table><caption>Gain <math><mi>x</mi></math></caption>
    <tbody><tr><td>10<img src="/x.png"></td><td>20<img src="/y.png"></td></tr></tbody></table>""")
    table = next(
        obj for obj in article.object_registry.objects.values() if obj.kind == "table"
    )
    (caption,) = table.rich_caption
    table.rich_caption = (
        replace(
            caption,
            content=tuple(
                replace(i, latex="y") if isinstance(i, MathInline) else i
                for i in caption.content
            ),
        ),
    )
    assert ("G2", "inline_semantics_lost") in issues()
    table.rich_caption = (caption,)
    (part,) = table.parts
    (group,) = part.groups
    (row,) = group.rows
    left, right = row
    first, icon = left.content[0].content
    other = right.content[0].content[-1]
    moved = replace(icon, object_id=other.object_id)
    changed = replace(left, content=(replace(left.content[0], content=(first, moved)),))
    table.parts = (replace(part, groups=(replace(group, rows=((changed, right),)),)),)
    assert ("G4", "object_binding_unresolved") in issues()


def test_shared_and_nested_captions_keep_each_child_in_its_own_parent():
    article, issues = _article_with_fields("""
    <figure id="a"><img src="/left.png"><img src="/right.png">
      <figcaption>Figure 1. Together.</figcaption></figure>
    <figure id="b"><img src="/outer.png">
      <figcaption>Figure 2. Start.<figure id="c"><img src="/inner.png">
      <figcaption>Figure 3. Middle.</figcaption></figure>End.</figcaption></figure>""")
    text = article.to_ai_markdown(max_tokens="full_text", asset_profile="all")
    tokens = [
        "/left.png",
        "/right.png",
        "Together.",
        "/outer.png",
        "Start.",
        "/inner.png",
        "Middle.",
        "End.",
    ]
    assert all(text.count(t) == 1 for t in tokens)
    assert [text.index(t) for t in tokens] == sorted(text.index(t) for t in tokens)
    shared, outer, inner = [
        next(
            o
            for o in article.object_registry.objects.values()
            if target in o.reference_targets
        )
        for target in "abc"
    ]
    assert inner.parent_object_id == outer.object_id
    inner.parent_object_id = shared.object_id
    assert ("G4", "object_binding_unresolved") in issues()


def test_subtable_keeps_its_math_and_image_in_the_original_cell():
    article, issues = _article_with_fields("""
    <table id="outer"><caption>Gains</caption><tbody><tr><td>10
    <table id="inner"><tr><td><img src="/x.png"><math><mi>x</mi></math></td></tr></table>
    </td><td>20</td></tr></tbody></table>""")
    outer, inner = [
        o for o in article.object_registry.objects.values() if o.kind == "table"
    ]
    assert inner.parent_object_id == outer.object_id
    text = article.to_ai_markdown(max_tokens="full_text", asset_profile="all")
    assert text.index("10") < text.index("/x.png") < text.rindex("20")
    (part,) = inner.parts
    (cell,) = part.groups[0].rows[0]
    (block,) = cell.content
    (math,) = (i for i in block.content if isinstance(i, MathInline))
    object.__setattr__(math, "latex", "y")
    assert ("G4", "table_column_mapping_unresolved") in issues()


def test_sciencedirect_grids_share_one_title_but_keep_each_native_row():
    from paper_fetch.providers.elsevier import ElsevierClient
    from tests.support.browser_assets import browser_payload
    from tests.support.verification.source_audit import audit_source

    metadata = {"doi": "10.1016/example", "title": "Measurements"}
    source = f"""<h1>Measurements</h1><article><div id="body"><section>
    <h2>Results</h2><p>{"We repeated the experiments with an independent sample. " * 28}</p>
    <div class="tables" id="tbl1"><span class="captions"><span><p>
    <span class="label">Table 1</span>. A single heading.</p></span></span>
    <div class="groups"><table><tbody><tr><td>Alpha</td>
    <td><span class="screen-reader-only">Empty Cell</span></td></tr></tbody></table>
    <table><tbody><tr><td>Beta</td>
    <td>Observed <span class="screen-reader-only">Empty Cell</span></td></tr></tbody></table>
    </div><dl class="footnotes"><dt id="t1a">a</dt><dd><p>Shared note.</p></dd></dl></div>
    </section></div></article>"""
    client = ElsevierClient(None, {})
    payload = browser_payload(
        client,
        source,
        "https://www.sciencedirect.com/science/article/pii/S016819232400090X",
        metadata,
    )
    article = article_from_payload(client.to_article_model(metadata, payload).to_dict())
    assert not audit_source(payload.content, article)["checks"]["issues"]
    (obj,) = (o for o in article.object_registry.objects.values() if o.kind == "table")
    first, second = obj.parts
    assert first.source.node_path.endswith(
        "/table[1]"
    ) and second.source.node_path.endswith("/table[2]")
    text = article.to_ai_markdown(asset_profile="all", max_tokens="full_text")
    for word in ("Table 1", "A single heading.", "Empty Cell", "Shared note."):
        assert text.count(word) == 1
    assert (
        text.index("Alpha")
        < text.index("Beta")
        < text.index("Observed")
        < text.index("Shared note.")
    )
    obj.parts = (second, first)
    assert any(
        i["gate"] == "G4"
        for i in audit_source(payload.content, article)["checks"]["issues"]
    )


def test_sciencedirect_list_interleaves_prose_with_its_own_figures_and_table():
    from paper_fetch.models.segments import ListBlock, ObjectEmbed
    from paper_fetch.providers.elsevier import ElsevierClient
    from tests.support.browser_assets import browser_payload
    from tests.support.verification.source_audit import audit_source

    metadata = {"doi": "10.1016/example", "title": "Measurements"}
    source = f"""<h1>Measurements</h1><article><div id="body"><section>
    <h2>Results</h2><p>{"We measured the same independent sample over time. " * 26}</p>
    <ul><li><span class="list-label">(1)</span><span class="list-content">
    <div class="u-margin-s-bottom"><div id="p0100">Before the first reading.</div>
    <figure id="f0005"><span><img src="first.jpg"><ol><li>
    <a class="download-link" download href="large.jpg"><span class="download-link-title">Download high-res image</span></a>
    </li></ol></span><span class="captions"><p><span class="label">Fig. 1</span>. Early.</p></span></figure>
    <div id="p0101">Between the readings.</div>
    <div class="tables" id="tbl0001"><span class="captions"><p>
    <span class="label">Table 1</span>. The values.</p></span>
    <div class="groups"><table><tr><th>Gain</th></tr><tr><td>0.7</td></tr></table></div></div>
    <figure id="f0010"><span><img src="second.jpg"></span>
    <span class="captions"><p><span class="label">Fig. 2</span>. Late.</p></span></figure>
    <div id="p0102">After the last reading.</div></div></span></li></ul>
    </section></div></article>"""
    client = ElsevierClient(None, {})
    payload = browser_payload(
        client,
        source,
        "https://www.sciencedirect.com/science/article/pii/S1234",
        metadata,
    )
    article = article_from_payload(client.to_article_model(metadata, payload).to_dict())

    def issues():
        return audit_source(payload.content, article)["checks"]["issues"]

    assert not issues()
    text = article.to_ai_markdown(max_tokens="full_text", asset_profile="none")
    expected = (
        "Before the first",
        "Early.",
        "Between the",
        "The values.",
        "0.7",
        "Late.",
        "After the last",
    )
    positions = [text.index(phrase) for phrase in expected]
    assert positions == sorted(positions)
    assert "Download high-res image" not in text
    (listing,) = (
        b for s in article.sections for b in s.segments if isinstance(b, ListBlock)
    )
    (original,) = listing.items
    indices = [i for i, b in enumerate(original) if isinstance(b, ObjectEmbed)]
    assert [original[i].role for i in indices] == [
        "figure",
        "caption",
        "caption",
        "table_body",
        "figure",
        "caption",
    ]
    for index in indices:
        object.__setattr__(
            listing, "items", (original[:index] + original[index + 1 :],)
        )
        assert any(i["code"] == "block_order_changed" for i in issues())
    first, caption, _, _, last, _ = indices
    swapped = list(original)
    swapped[first], swapped[caption] = swapped[caption], swapped[first]
    object.__setattr__(listing, "items", (tuple(swapped),))
    assert any(i["code"] == "block_order_changed" for i in issues())
    crossed = list(original)
    crossed[first] = replace(original[first], object_id=original[last].object_id)
    object.__setattr__(listing, "items", (tuple(crossed),))
    assert any(i["code"] == "object_binding_unresolved" for i in issues())
    object.__setattr__(listing, "items", (original[1:],))
    assert any(i["code"] == "inline_semantics_lost" for i in issues())


def test_reference_order_visible_links_and_identifier_must_agree_with_each_record():
    from paper_fetch.models.segments import Link
    from tests.support.verification.source_audit import audit_source

    doi = "10.1039/d5gc03562g"
    identifier = "https://doi.org/10.1234/A(8)"
    html = f"""<meta name="citation_doi" content="{doi}"><meta name="citation_title" content="Study">
    <div class="article-body"><div class="widget-ArticleFulltext">
    <div class="article-section-wrapper"><h2 class="section-title">Results</h2>
    <p>{"The response was measured at a range of frequencies. " * 20}</p>
    <h2 class="backreferences-title jumplink-heading" id="bib">References</h2>
    <div class="ref-list js-splitview-ref-list">
      <div class="ref"><div class="ref-content"><span class="label">4.</span>
        <div class="ref-body"><p><em>Light</em> and ions<sup>2</sup>.</p><p>Supplemental results
        <span class="citation-links"><a href="/review">Review</a>
        <span class="crossref-doi"><a href="{identifier}">Crossref</a></span></span></p></div>
      </div></div>
      <div class="ref"><div class="ref-content"><span class="label">5.</span>
      <div class="ref-body">Another study.</div></div></div>
    </div></div></div></div>"""
    client = RscClient(None, {})
    payload = build_html_payload(client, html, RSC_URL, {"doi": doi})
    article = article_from_payload(
        client.to_article_model({"doi": doi}, payload).to_dict()
    )

    def issues():
        return {
            (i["gate"], i["code"])
            for i in audit_source(payload.content, article)["checks"]["issues"]
        }

    assert not issues()
    first, second = article.references
    assert (first.label, first.raw_identifier, first.canonical_doi) == (
        "4.",
        identifier,
        "10.1234/a(8)",
    )
    head, tail = first.segments
    assert [i.style for i in head.content if isinstance(i, Styled)] == ["em", "sup"]
    (link,) = (i for i in tail.content if isinstance(i, Link))
    assert link.destination == "https://pubs.rsc.org/review"
    article.references = [second]
    assert ("G2", "reference_target_mismatch") in issues()
    article.references = [second, first]
    assert ("G4", "reference_target_mismatch") in issues()
    article.references = [first, second]
    first.raw_identifier = identifier[:-1]
    assert ("G4", "reference_target_mismatch") in issues()
    first.raw_identifier = identifier
    first.segments = (replace(head, content=head.content[1:]), tail)
    assert ("G2", "reference_target_mismatch") in issues()
    first.segments = (
        head,
        replace(
            tail,
            content=tuple(
                replace(i, destination="https://pubs.rsc.org/other") if i is link else i
                for i in tail.content
            ),
        ),
    )
    assert ("G4", "reference_target_mismatch") in issues()
    first.segments = (head, tail)
    assert not issues()


def test_iop_reference_slot_keeps_embedded_semicolon_and_target_of_link_control():
    from paper_fetch.providers.iop import IopClient
    from tests.support.verification.source_audit import audit_source

    metadata = {"doi": "10.1088/1234/unit", "title": "Study"}
    url = "https://iopscience.iop.org/article/10.1088/1234/unit"

    def extract(head, refs):
        html = f"""{head}<article id="article"><section itemprop="articleBody"><h2>Results</h2>
        <p>{"Each sample shows light scattering. " * 34}<a href="#study-bib2">2</a></p>
        {refs}</section></article>"""
        client = IopClient(None, {})
        payload = build_html_payload(client, html, url, metadata)
        article = article_from_payload(
            client.to_article_model(metadata, payload).to_dict()
        )

        def issues():
            return {
                (i["gate"], i["code"])
                for i in audit_source(payload.content, article)["checks"]["issues"]
            }

        assert not issues()
        (ref,) = article.references
        return ref, issues

    value = "10.1234/Word(2)03<01:note>2.0.CO;2"
    ref, issues = extract(
        f'<meta name="citation_reference" content=""><meta name="citation_reference" '
        f'content="citation_title=Study; citation_doi={value}; citation_volume=37;">',
        "",
    )
    assert (ref.label, ref.raw_identifier, ref.canonical_doi) == (
        "2",
        value,
        value.casefold(),
    )
    ref.label = "1"
    assert ("G4", "reference_target_mismatch") in issues()
    ref.label = "2"
    ref.raw_identifier = value[:-2]
    assert ("G4", "reference_target_mismatch") in issues()

    ref, issues = extract(
        '<meta name="citation_reference" content=""><meta name="citation_reference" '
        'content="citation_title=Climate models*; citation_publication_date=2021;">',
        "",
    )
    assert ref.title == "Climate models*"
    assert r"Climate models\*" in ref.raw
    original = ref.raw
    ref.raw = original.replace(r"models\*", "models")
    assert ("G2", "inline_semantics_lost") in issues()
    ref.raw = original
    (block,) = ref.segments
    text = block.content[-1]
    assert "Climate models*" in text.value
    ref.segments = (
        replace(
            block,
            content=(
                *block.content[:-1],
                replace(text, value=text.value.replace("models*", "models")),
            ),
        ),
    )
    assert ("G2", "inline_semantics_lost") in issues()

    href = "https://doi.org/10.1234/Word(5)"
    ref, issues = extract(
        "",
        f"""<div id="references-wrapper"><ol>
        <li id="study-bib2" value="2">A. Smith <i>Water</i>.
        <span class="reference-links"><a href="{href}">Crossref</a></span></li>
    </ol></div>""",
    )
    assert (ref.label, ref.raw_identifier, ref.canonical_doi) == (
        "2",
        href,
        "10.1234/word(5)",
    )
    ref.canonical_doi = "10.1234/word(5"
    assert ("G4", "reference_target_mismatch") in issues()


@pytest.mark.parametrize(
    "provider", ["royalsocietypublishing", "aip", "oxfordacademic"]
)
def test_metadata_reference_preserves_original_identifier_and_printed_fields(provider):
    from paper_fetch.providers.aip import AipClient
    from paper_fetch.providers.oxfordacademic import OxfordAcademicClient
    from paper_fetch.providers.royalsocietypublishing import (
        RoyalsocietypublishingClient,
    )
    from tests.support.oxford_html import build_oxford_html_payload
    from tests.support.verification.source_audit import audit_source

    controls = ""
    if provider == "royalsocietypublishing":
        client = RoyalsocietypublishingClient(None, {})
        doi, url = (
            "10.1098/rsos.000001",
            "https://royalsocietypublishing.org/rsos/article/1/7/1/19/test",
        )
        controls = """<h2 class="backreferences-title">References</h2>
        <div class="ref-list"><div class="ref"><div class="ref-content">
        <div class="citation-links">Google Scholar Crossref Search ADS</div></div></div></div>"""
    elif provider == "aip":
        client = AipClient(None, {})
        doi, url = (
            "10.1063/5.0129134",
            "https://pubs.aip.org/aip/jap/article/1/7/1/19/test",
        )
    else:
        client = OxfordAcademicClient(None, {})
        doi, url = "10.1093/bioinformatics/btaa161", OXFORD_URL
    metadata = {"doi": doi, "title": "Sample"}
    html = f"""<html><head><meta name="citation_title" content="Sample">
    <meta name="citation_doi" content="{doi}">
    <meta name="citation_reference" content="citation_title=Study; citation_year=2016; citation_author=Smith A.; citation_doi=10.1234/Note(7);">
    </head><body><article><div class="article-body" property="articleBody">
    <h2 class="section-title">Results</h2><p>{"This is the original text. " * 34}</p>{controls}
    </div></article></body></html>"""
    payload = (
        build_oxford_html_payload(html, url, doi)
        if provider == "oxfordacademic"
        else build_html_payload(client, html, url, metadata)
    )
    article = article_from_payload(client.to_article_model(metadata, payload).to_dict())

    def issues():
        return {
            (i["gate"], i["code"])
            for i in audit_source(payload.content, article)["checks"]["issues"]
        }

    assert not issues()
    (ref,) = article.references
    assert (ref.raw_identifier, ref.canonical_doi) == (
        "10.1234/Note(7)",
        "10.1234/note(7)",
    )
    assert "Smith A.." not in ref.raw
    ref.raw_identifier = ref.canonical_doi
    assert ("G4", "reference_target_mismatch") in issues()
    ref.raw_identifier = "10.1234/Note(7)"
    (first,) = ref.segments
    ref.segments = (
        replace(
            first,
            content=tuple(
                replace(i, value=i.value.replace("2016", "2017")) for i in first.content
            ),
        ),
    )
    assert ("G2", "inline_semantics_lost") in issues()


def test_viewer_note_has_one_native_location_and_conflicting_header_is_not_a_mirror():
    from tests.support.verification.observations import observe

    grid = '<table><tr><th scope="col">Unit</th><td>A</td></tr></table>'
    titled = grid.replace("<table>", "<table><caption><em>Observations</em></caption>")
    raw = f"""<article><div class="table-wrap" id="measurements">
      <div class="table-wrap-title"><span class="label">Table 3</span><span class="caption">Observations</span></div>
      <div class="table-overflow">{grid}</div>
      <div class="table-modal">{titled}<div class="table-note">One comment.</div>
      {grid.replace('scope="col"', 'scope="row"')}</div>
    </div></article>"""
    resource, nodes, targets = _raw(raw, OXFORD_URL)
    observation = observe(resource)
    (note,) = (f for f in observation.facts if f.source.role == "note")
    assert note.owner == "measurements"
    assert nodes[note.source.node_path].get_text() == "One comment."
    (expected,) = observation.objects
    assert expected.parts == ("part-1", "part-2")
    article = article_from_payload(
        build_oxford_html_article(
            raw, OXFORD_URL, "10.1093/bioinformatics/btaa161"
        ).to_dict()
    )
    registry = article.object_registry
    (table,) = (o for o in registry.objects.values() if o.kind == "table")
    (comment,) = table.notes
    assert comment.source.node_path == note.source.node_path
    assert [part.groups[0].rows[0][0].scope for part in table.parts] == ["col", "row"]
    checks = Checks()
    check_object_fields(checks, resource, nodes, registry, targets)
    assert not checks.issues
    original, viewer = table.rich_caption
    assert nodes[viewer.source.node_path].get_text() == "Observations"
    table.rich_caption = (original,)
    check_object_fields(checks, resource, nodes, registry, targets)
    assert "inline_semantics_lost" in checks.codes("G2")
    table.rich_caption = (original, viewer)
    checks = Checks()
    table.notes = ()
    check_object_fields(checks, resource, nodes, registry, targets)
    assert "inline_semantics_lost" in checks.codes("G2")


@pytest.mark.parametrize("description", ["p", "q"])
def test_viewer_grid_with_distinct_image_description_retains_both_fields(description):
    raw = f"""<article><div class="table-wrap" id="grid">
      <div class="table-overflow"><table><tr><td>
        <img src="a.png" path-from-xml="a.png" alt="p"></td></tr></table></div>
      <div class="table-modal"><table><tr><td>
        <inline-graphic href="a.png"><alt-text>{description}</alt-text></inline-graphic>
      </td></tr></table></div></div></article>"""
    article = article_from_payload(
        build_oxford_html_article(
            raw, OXFORD_URL, "10.1093/bioinformatics/btaa161"
        ).to_dict()
    )
    (table,) = (
        o for o in article.object_registry.objects.values() if o.kind == "table"
    )
    assert len(table.parts) == (1 if description == "p" else 2)
    document = BeautifulSoup(article.to_ai_markdown(max_tokens="full_text"), "lxml")
    assert [i["alt"] for i in document.select("table td img")] == (
        ["p"] if description == "p" else ["p", "q"]
    )


@pytest.mark.parametrize("layout", ["aip", "iop-link", "iop-heading"])
def test_supplementary_links_belong_to_real_publisher_nodes(layout):
    from paper_fetch.providers.aip import AipClient
    from paper_fetch.providers.iop import IopClient

    text = "The response was measured at a range of frequencies. " * 20
    if layout == "aip":
        client = AipClient(None, {})
        doi = "10.1063/5.0188905"
        url = "https://pubs.aip.org/jap/article/1/1/1/"
        link = "https://figshare.com/articles/1"
        html = f"""<article class="article-body">
        <section class="abstract"><p>The measured response.</p></section>
        <h2>Results</h2><p>{text}</p>
        <div id="articlefulltext_figshare"><figshare-widget>
        <header><p class="frontend-filesViewer-inlineMode-header-module__title--WcAab">Supporting information</p></header>
        <nav aria-label="Figshare"><a aria-label="Open in figshare" href="{link}"></a>
        <a aria-label="Download" href="https://figshare.com/files/2">Download</a></nav>
        </figshare-widget></div></article>"""
    else:
        client = IopClient(None, {})
        doi = "10.1088/1748-9326/ab7d02"
        url = "https://iopscience.iop.org/article/" + doi
        link = url + "/data"
        button = (
            f'<a href="{link}" id="supplDataLink">Supplementary data</a>'
            if layout == "iop-link"
            else f'<a href="{link}"><h2 id="supplDataLink">Supplementary data</h2></a>'
        )
        html = f"""<article id="article"><div class="rowsep">{button}</div>
        <section property="articleBody"><h2>Results</h2><p>{text}</p></section></article>"""

    payload = build_html_payload(client, html, url, {"doi": doi})
    article = article_from_payload(
        client.to_article_model({"doi": doi}, payload).to_dict()
    )
    raw, nodes, targets = _raw(html, url)
    if layout == "aip":
        text = next(s for s in article.sections if s.kind == "abstract").rich_heading[0]
        assert text.source.role == "generated_heading"
        assert nodes[text.source.node_path].name == "section"
        assert "[Download](https://figshare.com/files/2)" in article.to_ai_markdown(
            max_tokens="full_text", asset_profile="all"
        )
    section = next(s for s in article.sections if s.kind == "supplementary")
    block = section.segments[0]
    assert nodes[block.source.node_path].name == (
        "figshare-widget" if layout == "aip" else "a"
    )
    (anchor,) = block.content
    assert nodes[anchor.source.node_path]["href"] == anchor.destination == link

    def inspect(changed):
        section.segments = (changed, *section.segments[1:])
        checks = Checks()
        check_publisher_fields(checks, client.name, nodes, article, raw, targets)
        return {i.code for i in checks.issues}

    assert not inspect(block)
    assert "block_missing" in inspect(
        replace(block, source=replace(block.source, node_path="/section[1]"))
    )
    assert "reference_target_mismatch" in inspect(
        replace(block, content=(replace(anchor, destination=url),))
    )
    assert "inline_semantics_lost" in inspect(
        replace(block, content=(replace(anchor, children=()),))
    )


@pytest.mark.parametrize(
    "prefix,host,article",
    [
        (
            "1093",
            "academic.oup.com",
            '<div class="article-body"><div class="chapter-para">{}</div></div>',
        ),
        ("1088", "iopscience.iop.org", '<div class="article-text"><p>{}</p></div>'),
        (
            "1098",
            "royalsocietypublishing.org",
            '<div class="article-body"><div class="article-section-wrapper"><p>{}</p></div></div>',
        ),
        (
            "1146",
            "www.annualreviews.org",
            '<div class="articleSection"><p>{}</p></div>',
        ),
        (
            "1016",
            "www.sciencedirect.com",
            '<div id="body"><section><p>{}</p></section></div>',
        ),
    ],
)
@pytest.mark.parametrize("attribute", ["name", "http-equiv"])
def test_citation_attributes_decode_character_references_once(
    prefix, host, article, attribute, tmp_path
):
    import json

    from paper_fetch.extraction.html._metadata import parse_html_metadata
    from paper_fetch.providers.annualreviews import AnnualreviewsClient
    from paper_fetch.providers.elsevier import ElsevierClient
    from paper_fetch.providers.iop import IopClient
    from paper_fetch.providers.oxfordacademic import OxfordAcademicClient
    from paper_fetch.providers.royalsocietypublishing import (
        RoyalsocietypublishingClient,
    )
    from tests.support.browser_assets import browser_payload
    from tests.support.oxford_html import build_oxford_html_payload
    from tests.support.replay import freeze_reading_artifacts
    from tests.support.verification.source_audit import audit_source

    client = {
        "1093": OxfordAcademicClient,
        "1088": IopClient,
        "1098": RoyalsocietypublishingClient,
        "1146": AnnualreviewsClient,
        "1016": ElsevierClient,
    }[prefix](None, {})
    doi = f"10.{prefix}/test"
    url = f"https://{host}/article/{doi}"
    encoded = "A &amp;notin B &amp;notin; C &amp;#177; &notin; &#177;"
    expected = "A &notin B &notin; C &#177; ∉ ±"
    text = "We repeated this experiment using samples of the same mineral. " * 21
    html = "".join(
        f'<meta {attribute}="citation_{name}" content="{encoded}">'
        for name in ("title", "journal_title", "author", "keyword", "article_type")
    )
    html += '<meta name="DC.relation" content="https://doi.org/10.1126/Related">'
    html += f'<meta name="citation_doi" content="{doi}"><article>{article.format(text)}</article>'
    parsed = parse_html_metadata(html, url)
    assert parsed["title"] == parsed["journal_title"] == expected
    payload = (
        build_oxford_html_payload(html, url, doi, asset_profile="none")
        if isinstance(client, OxfordAcademicClient)
        else browser_payload(client, html, url, {"doi": doi})
    )
    model = client.to_article_model({"doi": doi}, payload)
    restored = article_from_payload(json.loads(model.to_json()))
    assert restored is not None
    data = restored.metadata
    assert data.title == data.journal == data.article_type == expected
    assert data.authors == data.keywords == [expected]
    assert data.relations == [
        {"doi": "10.1126/related", "kind": "unspecified", "source": "dc.relation"}
    ]
    assert not audit_source(payload.content, restored)["checks"]["issues"]
    files, checks = freeze_reading_artifacts(
        restored, tmp_path / "read", "none", root=tmp_path
    )
    assert not checks.issues
    body = files["body.md"].decode().splitlines()
    for key in ("title", "journal", "authors"):
        assert f'{key}: "{expected}"' in body
    assert "# A &notin B &amp;notin; C &amp;#177; ∉ ±" in body
    restored.metadata = replace(data, relations=[])
    assert any(
        issue["gate"] == "G2" and issue["target"] == "metadata.relations"
        for issue in audit_source(payload.content, restored)["checks"]["issues"]
    )
    for field in ("title", "journal", "authors", "article_type", "keywords"):
        broken = expected.replace("&notin;", "∉")
        restored.metadata = replace(
            data, **{field: [broken] if field in {"authors", "keywords"} else broken}
        )
        errors = audit_source(payload.content, restored)["checks"]["issues"]
        assert any(
            e["gate"] == "G2" and e["target"].startswith("metadata." + field)
            for e in errors
        ), (field, errors)


@pytest.mark.parametrize(
    "markup,expected",
    [
        ("<title>A &amp;notin; B &notin; C</title>", "A &notin; B ∉ C"),
        ("<h1>A &amp;notin; B CO<sub>2</sub></h1>", "A &notin; B CO<sub>2</sub>"),
    ],
)
def test_annual_reviews_fallback_title_distinguishes_literal_entities(markup, expected):
    from paper_fetch.providers.annualreviews import AnnualreviewsClient

    client = AnnualreviewsClient(None, {})
    doi = "10.1146/test"
    metadata = {"doi": doi, "raw_meta": {"citation_title": ["Other page"]}}
    html = (
        markup
        + f'<article><div class="articleSection"><p>{"We repeated the observations. " * 31}</p></div></article>'
    )
    payload = build_html_payload(
        client, html, "https://www.annualreviews.org/article/" + doi, metadata
    )
    article = client.to_article_model(metadata, payload)
    assert article.metadata.title == expected
    assert metadata["raw_meta"] == {"citation_title": ["Other page"]}


@pytest.mark.parametrize("resolver_type", [None, "journal-article"])
def test_page_publication_fields_keep_the_declared_source_and_precedence(resolver_type):
    from paper_fetch.providers.annualreviews import AnnualreviewsClient
    from tests.support.browser_assets import browser_payload
    from tests.support.verification.source_audit import audit_source

    client = AnnualreviewsClient(None, {})
    url = "https://www.annualreviews.org/article/10.1146/test"
    metadata = {"doi": "10.1146/test", "article_type": resolver_type}
    html = f"""<meta name="dc.Title" content="Controlled study">
        <meta name="prism.publicationName" content="Research">
        <meta name="DC.type" content="Review">
        <article><div class="articleSection">
        <p>{"The observations were repeated at each station. " * 24}</p></div></article>"""
    payload = browser_payload(client, html, url, metadata)
    article = article_from_payload(client.to_article_model(metadata, payload).to_dict())
    data = article.metadata
    assert (data.title, data.journal, data.article_type) == (
        "Controlled study",
        "Research",
        resolver_type or "Review",
    )
    if resolver_type:
        (conflict,) = data.field_conflicts
        assert conflict["alternative_source"] == "meta[dc.type]"
    assert not audit_source(payload.content, article)["checks"]["issues"]
    for field in ("title", "journal", "article_type"):
        article.metadata = replace(data, **{field: None})
        assert any(
            issue["gate"] == "G2" and issue["target"] == "metadata." + field
            for issue in audit_source(payload.content, article)["checks"]["issues"]
        )

    generic = html.replace('content="Review"', 'content="Text"')
    generic += '<meta property="article:section" content="Research">'
    payload = browser_payload(client, generic, url, metadata)
    article = client.to_article_model(metadata, payload)
    assert article.metadata.article_type == resolver_type
    assert not article.metadata.field_conflicts
    assert not audit_source(payload.content, article)["checks"]["issues"]


def test_tandf_heading_and_dc_title_confirm_emphasis_boundary():
    from paper_fetch.providers.tandf import TandfClient
    from tests.support.browser_assets import browser_payload
    from tests.support.verification.source_audit import audit_source

    client = TandfClient(None, {})
    metadata = {"doi": "10.1080/test", "title": "Species ( <i>genus</i> ) list"}
    url = "https://www.tandfonline.com/doi/full/10.1080/test"
    html = f"""<html><head><meta name="dc.Title" content="Species (genus) list"></head><body>
       <div class="literatumPublicationTitle"><h1><span class="NLM_article-title hlFld-title">Species (<i>genus</i>) list</span></h1></div>
       <article><div class="hlFld-Fulltext"><div class="NLM_sec"><h2>Results</h2>
       <p>{"The identifications were verified at each station. " * 24}</p>
       </div></div></article></body></html>"""
    raw = browser_payload(client, html, url, metadata)
    article = article_from_payload(client.to_article_model(metadata, raw).to_dict())
    assert article.metadata.title == "Species (*genus*) list"
    (conflict,) = article.metadata.field_conflicts
    assert conflict["alternative"] == metadata["title"]
    assert not audit_source(raw.content, article)["checks"]["issues"]
    article.metadata.field_conflicts.clear()
    assert any(
        issue["target"] == "metadata.field_conflicts"
        for issue in audit_source(raw.content, article)["checks"]["issues"]
    )


@pytest.mark.parametrize("loaded", [False, True])
def test_annual_hidden_retrieval_url_cannot_count_as_full_text(loaded):
    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.providers.annualreviews import AnnualreviewsClient
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.source_snapshot import SourceSnapshotBundle
    from tests.support.verification.source_audit import audit_source

    client = AnnualreviewsClient(None, {})
    url = "https://www.annualreviews.org/content/journals/10.1146/test"
    metadata = {"doi": "10.1146/test", "title": "Observations"}
    request = (
        "/deliver/fulltext/sample.html?itemId=/content/journals/10.1146/test&fmt=ahah"
    )
    body = (
        f'<div class="articleSection"><p>{"Sampling was repeated in the laboratory. " * 24}</p></div>'
        if loaded
        else request
    )
    html = f"""<main>
        <div id="abstract_content"><div class="articleabstract"><p>Study summary.</p></div></div>
        <div id="html_fulltext">
          <div class="itemFullTextLoading">
            <img src="/images/jp/spinner.gif" alt="Loading full text..."><p>Full text loading...</p>
          </div>
          <div id="itemFullTextId" class="itemFullTextHtml retrieveFullTextHtml hidden-js-div">{body}</div>
        </div>
        <div id="supplementary_data_contents"><ul><li><p><content>
          <p>First explanation.</p><hr><p>Second explanation.</p>
        </content></p></li></ul></div>
    </main>"""
    bundle = SourceSnapshotBundle(
        {
            "provider": client.name,
            "doi": metadata["doi"],
            "source_url": url,
            "content_type": "text/html",
            "charset": "utf-8",
            "representation": "html",
            "route_kind": "html",
            "route_name": "browser_html",
            "parameters": {},
        },
        metadata,
        html.encode(),
        {},
    )
    with RuntimeContext(env={}, asset_profile="none") as context:
        raw = extract_source_payload(client, bundle, context)
        article = article_from_payload(
            client.to_article_model(metadata, raw, context=context).to_dict()
        )
    assert article.quality.has_fulltext is loaded
    markdown = article.to_ai_markdown(max_tokens="full_text", asset_profile="none")
    assert ("Sampling was repeated" in markdown) is loaded
    assert "Full text loading" not in markdown and "/deliver/fulltext/" not in markdown
    assert any(
        s.kind == "abstract" and "Study summary." in s.text for s in article.sections
    )
    assert not audit_source(raw.content, article)["checks"]["issues"]


def test_ams_body_requires_original_order_and_linked_note_label():
    from paper_fetch.models.segments import Link
    from paper_fetch.providers.ams import AmsClient
    from tests.support.browser_assets import browser_payload
    from tests.support.verification.source_audit import audit_source

    client = AmsClient(None, {})
    url = "https://journals.ametsoc.org/view/journals/sample.xml"
    metadata = {"doi": "10.1175/study", "title": "Study"}
    html = f"""<div class="container-fulltext-display"><div class="component-content-html">
      <div class="content-box-body"><div class="bodyCssRoot" id="contentRoot"><div id="articleBody">
        <div class="section" id="s1"><h2>Measurements</h2>
          <p>Checked<sup><a href="#FN1" id="ref_FN1"><sup>1</sup></a></sup> twice.</p>
          <p>{"Two independent teams observed the same values. " * 24}</p>
          <div class="p">Before
            <div class="figure" id="fig1"><figure><img src="fig1.png" alt="Panel"/>
            <figcaption>Figure 1. Observed pattern.</figcaption></figure></div>
            after</div>
        </div>
        <div class="footnoteGroup">
          <div class="footnote" id="FN1"><span class="label"><a href="#ref_FN1">1</a></span>
          <p>Original note.</p></div>
        </div>
      </div></div></div></div></div>"""
    raw = browser_payload(client, html, url, metadata)
    article = article_from_payload(client.to_article_model(metadata, raw).to_dict())

    def failures():
        return {
            i["code"] for i in audit_source(raw.content, article)["checks"]["issues"]
        }

    assert not failures()
    body = next(s for s in article.sections if s.heading == "Measurements")
    notes = next(s for s in article.sections if s.heading == "Footnotes")
    (mark, *_) = notes.segments[0].content
    (backlink,) = mark.children
    assert isinstance(backlink, Link) and backlink.destination.endswith("#ref_FN1")
    target = backlink.destination
    object.__setattr__(backlink, "destination", "#unrelated")
    assert "reference_target_mismatch" in failures()
    object.__setattr__(backlink, "destination", target)
    original = body.segments
    body.segments = original[:2] + original[3:] + original[2:3]
    assert "inline_semantics_lost" in failures()


@pytest.mark.parametrize("prefix", ["", "Mean "])
def test_sciencedirect_equation_wrapper_requires_a_single_expression(prefix):
    raw = BeautifulSoup(
        f'<table><tr><td><span class="math">{prefix}<mjx-container '
        'data-paper-fetch-mathml="&lt;math&gt;&lt;mi&gt;x&lt;/mi&gt;&lt;/math&gt;">'
        "</mjx-container></span></td></tr></table>",
        "lxml",
    )
    events = list(source_events(raw.td))
    assert events[-1][0] == "math"
    assert events[-1][1] is (raw.find("mjx-container") if prefix else raw.span)
    assert events[:-1] == ([("text", prefix)] if prefix else [])


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("heading", "Study"),
        ("heading", "Changed"),
        ("preview", "/other.jpg"),
        ("anchor", "#Fig2"),
        ("full", "/other"),
        ("description", "<p>Additional scientific text.</p>"),
    ],
)
def test_reading_companion_is_only_a_mirror_when_record_matches(field, value):
    from tests.support.verification.observations import observe

    fields = dict(
        heading="Study",
        preview="/small.jpg",
        anchor="#Fig1",
        full="/full",
        description="",
    )
    matched = fields[field] == value
    fields[field] = value
    html = """
    <article><div class="c-article-section__figure"><figure>
      <figcaption><b id="Fig1" class="c-article-section__figure-caption">Study</b></figcaption>
      <picture><img src="/small.jpg" alt="Study"></picture>
      <div class="c-article-section__figure-link"><a href="/full">Full size image</a></div>
      <p>Scientific details.</p>
    </figure></div></article>
    <aside><ul><li class="c-reading-companion__figure-item"><figure>
      <figcaption><b class="c-reading-companion__figure-title" id="rc-Fig1">{heading}</b></figcaption>
      <picture><source data-srcset="/small.jpg?"><img data-src="{preview}" alt="Study" aria-describedby="rc-Fig1"></picture>
      <p><a href="{anchor}" data-track-action="figure anchor">View in article</a>
         <a class="c-reading-companion__figure-full-link" href="{full}">Full size image</a></p>
      {description}
    </figure></li></ul></aside>""".format(**fields)
    facts = observe(
        Resource("primary", "html", html.encode(), "https://www.nature.com/articles/x")
    )
    assert len(facts.objects) == (1 if matched else 2)
    if matched:
        (mirror,) = facts.equivalents
        assert "/aside[" in mirror[0].node_path and "/article[" in mirror[1].node_path
    else:
        assert facts.equivalents == ()
