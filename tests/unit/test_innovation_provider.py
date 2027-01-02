import json
from dataclasses import replace
from unittest.mock import Mock

import pytest

from paper_fetch.http import RequestFailure
from paper_fetch.provider_catalog import acquisition_for_provider_route
from paper_fetch.providers.base import ProviderFailure
from paper_fetch.providers.innovation import InnovationClient
from paper_fetch.publisher_identity import ordered_provider_candidate_evidence

DOI = "10.59717/j.xinn-geo.2024.100058"
URL = "https://www.the-innovation.org/article/doi/" + DOI
API = "https://www.the-innovation.org/data/article/html-content"


def landing(doi=DOI):
    return {
        "url": URL,
        "headers": {},
        "body": (
            f'<input id="articleDoi" value="{doi}"><input id="articleId" value="abc">'
            '<div id="Abstract"><div class="article-abstract">Publisher abstract.</div></div>'
            '<li class="articleListBox FullText-all phone-htmlContent" id="FullText">'
            '<img alt="加载中" src="/style/web/images/article/1.gif"></li>'
        ).encode(),
    }


def test_local_requirements():
    result = InnovationClient(Mock(), {}).probe_status()
    assert result.available and result.status == "ready"
    assert [check.to_dict()["name"] for check in result.checks] == [
        "local_requirements"
    ]


def test_official_routes_and_elsevier_journal():
    assert [
        (item.provider, item.signal)
        for item in ordered_provider_candidate_evidence(doi=DOI, landing_urls=[URL])
    ] == [("innovation", "domain")]
    legacy = "10.1016/j.xinn.2020.100001"
    assert [
        (item.provider, item.signal)
        for item in ordered_provider_candidate_evidence(
            doi=legacy, publishers=["The Innovation"]
        )
    ] == [("elsevier", "doi")]
    assert [
        (item.provider, item.signal)
        for item in ordered_provider_candidate_evidence(
            doi=legacy, landing_urls=[URL.replace(DOI, legacy)]
        )
    ] == [("elsevier", "domain")]
    route = acquisition_for_provider_route("innovation", "official_html")
    assert (route.transport, route.representation) == ("http", "html")


def test_mismatched_doi_stops_before_post():
    transport = Mock()
    transport.request.return_value = landing("10.59717/j.xinn-other.123")
    with pytest.raises(ProviderFailure) as failure:
        InnovationClient(transport, {}).fetch_result(DOI, {}, None)
    assert failure.value.code == "identity_mismatch"
    assert transport.request.call_count == 1


def test_explicit_denial_takes_precedence_over_html():
    transport = Mock()
    transport.request.side_effect = [
        landing(),
        {
            "body": json.dumps(
                {"access": False, "htmlContent": "<section>private</section>"}
            ).encode()
        },
    ]
    result = InnovationClient(transport, {}).fetch_result(DOI, {}, None)
    assert not result.article.quality.has_fulltext
    assert result.article.metadata.abstract == "Publisher abstract."
    assert (
        result.content.diagnostics["confirmed_article_paywall"]["basis"]
        == "access=false"
    )
    request = transport.request.call_args
    assert request.args == (
        "POST",
        "https://www.the-innovation.org/data/article/html-content",
    )
    assert request.kwargs["query"] == {"articleId": "abc"}
    assert transport.request.call_count == 2


def test_http_denial_uses_existing_failure_code():
    transport = Mock()
    transport.request.side_effect = [landing(), RequestFailure(403, "Forbidden")]
    with pytest.raises(ProviderFailure) as failure:
        InnovationClient(transport, {}).fetch_result(DOI, {}, None)
    assert failure.value.code == "no_access"


def test_mathjax_source_text_and_currency_survive_rendering():
    text = r"Change in production ($ \overline{{\Delta NEP}_{(F-NF)}} $) costs $8.22 million."
    transport = Mock()
    transport.request.side_effect = [
        landing(),
        {
            "url": API,
            "body": json.dumps(
                {"htmlContent": f'<section class="section1"><p>{text}</p></section>'}
            ).encode(),
        },
    ]
    result = InnovationClient(transport, {}).fetch_raw_fulltext(DOI, {})
    section = next(s.text for s in result.content.body_sections if s.kind == "body")
    assert r"$\overline{{\Delta NEP}_{(F-NF)}}$" in section
    assert "8.22 million." in section


def test_numbered_equation_layout_and_data_grid_are_distinct():
    """Constructed from the two-cell display and the separate data-table wrapper."""
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import MathInline

    fragment = r"""<section class="section1">
    <p>Before $ x $.</p>
    <table class="formula noSec" id="E1"><tr>
    <td><p class="disp_formula">$ \frac{x}{y} $</p></td>
    <td class="order-number">(8)</td></tr></table>
    <p>After $ y $.</p>
    <div class="figure table_new"><div class="tableTitle">Values</div>
    <div class="article_table_fullText" ref="T1"><table>
    <tr><th>Term</th><th>Result</th></tr>
    <tr><td><p class="disp_formula">$ x $</p></td><td>3</td></tr>
    </table></div></div></section>"""
    transport = Mock()
    transport.request.side_effect = [
        landing(),
        {"url": API, "body": json.dumps({"htmlContent": fragment}).encode()},
    ]
    result = InnovationClient(transport, {}).fetch_result(DOI, {}, None)
    article = article_from_payload(json.loads(result.article.to_json()))
    section = next(s for s in article.sections if s.kind == "body")
    before, display, after = section.segments[:3]
    assert before.content[1].latex == "x" and not before.content[1].display
    assert after.content[1].latex == "y" and not after.content[1].display
    expression, number = display.content
    assert isinstance(expression, MathInline) and expression.display
    assert expression.latex == r"\frac{x}{y}"
    assert expression.source.node_path.endswith("/td[1]/p[1]")
    assert number.source.node_path.endswith("/td[2]")
    assert number.source.role == "formula_label" and number.value == "(8)"
    (table,) = article.object_registry.objects.values()
    assert table.kind == "table" and [len(row) for row in table.parts[0].grid] == [2, 2]
    assert r"\tag{8}" in section.text and "Values" in section.text


def test_unnumbered_display_and_nested_declaration_keep_their_source_paths():
    """Constructed variants of the one-cell display and div-wrapped declaration."""
    from paper_fetch.models.segments import ListBlock, MathInline
    from tests.support.verification.source_audit import audit_source

    fragment = r"""<section class="section1"><p>Measurement.</p>
    <table class="formula noSec" id="FE1"><tr>
    <td><p class="disp_formula">$ z=\frac{X-\mu}{\sigma} $</p></td></tr></table>
    </section><section id="ack1-a"><div>
    <h3>Data and code availability</h3><li><p>Deposited in a repository.</p></li>
    </div></section>"""
    transport = Mock()
    transport.request.side_effect = [
        landing(),
        {"url": API, "body": json.dumps({"htmlContent": fragment}).encode()},
    ]
    result = InnovationClient(transport, {}).fetch_result(DOI, {}, None)
    article = result.article
    body, declaration = article.sections[-2:]
    (equation,) = body.segments[-1].content
    assert isinstance(equation, MathInline) and equation.display
    assert equation.latex == r"z=\frac{X-\mu}{\sigma}"
    assert not article.object_registry.objects and r"\tag{" not in body.text
    assert (declaration.heading, declaration.level, declaration.kind) == (
        "Data and code availability",
        2,
        "back_matter",
    )
    (listing,) = declaration.segments
    assert isinstance(listing, ListBlock) and len(listing.items) == 1
    assert listing.source.node_path.endswith("/section[2]/div[1]")
    assert listing.items[0][0].source.node_path.endswith("/div[1]/li[1]/p[1]")
    assert not audit_source(result.content, article)["checks"]["issues"]
    body.segments = (
        *body.segments[:-1],
        replace(body.segments[-1], content=(replace(equation, display=False),)),
    )
    assert any(
        issue["code"] == "formula_label_mismatch"
        for issue in audit_source(result.content, article)["checks"]["issues"]
    )


def test_same_section_class_keeps_two_heading_groups_and_returns_to_top_level():
    """Constructed siblings from the two levels sharing the section2 class."""
    groups = [
        ("Methods", "s1", 1),
        ("Simulation", "s1", 2),
        ("Boundaries", "s1", 3),
        ("Calibration", "s1", 3),
        ("Statistics", "s1", 2),
        ("Models", "s1", 3),
        ("Results", "s2", 1),
        ("Trend", "s2", 2),
    ]
    fragment = ""
    for title, owner, level in groups:
        classes = "section1" if level == 1 else f"section2 {owner}"
        tag = f"h{level + 2}"
        body = f"<p>{title} details.</p>" if level == 3 or title == "Trend" else ""
        fragment += (
            f'<section id="{owner}" class="{classes}"><{tag}>'
            f'<span class="sec-title" level="{level}">{title}</span>'
            f"</{tag}>{body}</section>"
        )
    transport = Mock()
    transport.request.side_effect = [
        landing(),
        {"url": API, "body": json.dumps({"htmlContent": fragment}).encode()},
    ]
    article = InnovationClient(transport, {}).fetch_result(DOI, {}, None).article
    sections = [s for s in article.sections if s.kind == "body"]
    assert [s.heading for s in sections] == [g[0] for g in groups]
    assert [s.level for s in sections] == [2, 3, 4, 4, 3, 4, 2, 3]
    positions = {s.section_id: i for i, s in enumerate(sections, 1)}
    assert [positions.get(s.parent_id) for s in sections] == [
        None,
        1,
        2,
        2,
        1,
        5,
        None,
        7,
    ]
    assert sections[2].source_selector == "#FullText > section:nth-of-type(3) > h5"
    assert sections[2].segments[0].source.node_path.endswith("/section[3]/p[1]")


@pytest.mark.parametrize(
    ("citation", "terms", "expected"),
    [
        ("Sea, Ice", ["Sea", "Ice"], ["Sea", "Ice"]),
        ("Cloud", ["Sea", "Ice"], ["Cloud", "Sea", "Ice"]),
        ("Ice, Sea", ["Sea", "Ice"], ["Ice, Sea", "Sea", "Ice"]),
        ("Sea, /, Sea, Ice", ["Sea", "/", "Sea", "Ice"], ["Sea", "/", "Ice"]),
    ],
)
def test_keyword_panel_only_disambiguates_matching_aggregate(citation, terms, expected):
    """Constructed visible keyword list with a matching or independent meta term."""
    front = landing()
    items = "".join(
        f'<li><a type="keywords.keywordEn">{term}</a> /</li>' for term in terms
    )
    front["body"] = front["body"].replace(
        b'<div id="Abstract">',
        f"""<meta name="citation_keywords" content="{citation}">
        <meta name="keywords" content="{", ".join(terms)}">
        <div id="Abstract"><ul class="article-keyword">{items}</ul>""".encode(),
    )
    article, _ = _landing_article(front)
    assert article.metadata.keywords == expected


def test_material_discovery_requires_a_control_in_an_explicit_scope():
    """Constructed positive control next to the publisher's in-page citations."""
    from bs4 import BeautifulSoup

    from paper_fetch.extraction.attachment_ledger import discover_attachments

    root = BeautifulSoup(
        f"""<section class="section1"><a href="/ordinary.pdf">Paper</a>
        <a ref-type="fig" href="#Suppl-FigureS1">Figure S1</a></section>
        <section class="rep-href"><h3>Supplementary information</h3>
        <li><a href="https://doi.org/{DOI}">Article</a>
        <a href="/data/archive.zip">Archive</a></li></section>
        <div class="metrics right-sup"><ul>
        <li><span class="sup-mark">SI-Extended</span>
        <a class="download_supplementary" data="4283">Download</a></li>
        </ul></div>
        <li><a class="download_supplementary" data="4292">Unrelated</a></li>""",
        "lxml",
    )
    material, control = discover_attachments(
        root, provider="innovation", source_url=URL
    )
    assert control.rule == "innovation.supplementary"
    assert control.targets == (
        "https://www.the-innovation.org/data/article/export-supplementary?id=4283",
    )
    assert material.targets[0] == "https://www.the-innovation.org/data/archive.zip"
    assert material.rule == "publisher.material_section"


@pytest.mark.parametrize(
    ("viewer", "duplicate", "bound"),
    [
        ("#Fig-Box", "", True),
        ("#Fig-Other", "", False),
        ("#Fig-Box", 'id="Box"', False),
    ],
)
def test_uncaptioned_image_needs_a_matching_viewer_and_unique_id(
    viewer, duplicate, bound
):
    """Constructed variants of the captionless box image in the review."""
    from paper_fetch.models.segments import Link, walk_content

    fragment = f"""<section class="section1">
    <p {duplicate}>See <a ref-type="fig" href="#Box">Box 1</a>.</p>
    <div class="_figclass figure"><div class="figure_fulltext">
      <a img_ref="{viewer}"><img class="figure_img" id="Box" src="/box.jpg"></a>
      <div class="figure_caption"></div></div></div></section>"""
    transport = Mock()
    transport.request.side_effect = [
        landing(),
        {"url": API, "body": json.dumps({"htmlContent": fragment}).encode()},
    ]
    article = InnovationClient(transport, {}).fetch_result(DOI, {}, None).article
    (image,) = article.object_registry.objects.values()
    (link,) = (
        token
        for section in article.sections
        for token in walk_content(section.segments)
        if isinstance(token, Link)
    )
    assert link.destination == URL + "#Box"
    assert link.target_object_id == (image.object_id if bound else None)
    assert not image.title and not image.caption


@pytest.mark.parametrize(
    ("target", "preview", "tile", "unclaimed"),
    [
        ("Figure1", "1", "1", 0),
        ("Figure2", "1", "1", 2),
        ("Figure1", "2", "1", 2),
        ("Figure1", "1", "2", 1),
    ],
)
def test_gallery_preview_needs_the_same_figure_and_destination(
    target, preview, tile, unclaimed
):
    """Constructed variants of the gallery, its sidebar tile and the body image."""
    from tests.support.verification.source_audit import audit_source

    front = landing()
    front["body"] += f"""<div class="article-right-pic"><ul class="article-imgs">
    <li class="atlas"><a><img src="/{tile}_online.jpg"></a></li></ul></div>
    <div id="miniImgs-wrapper"><ul id="miniImgs">
    <li data-img="downloadImg('{target}','item')"><a href="/{preview}_online.jpg">
    <img src="/1_online.jpg"></a></li></ul></div>""".encode()
    fragment = """<section class="section1"><p>Measurements at sea.</p>
    <div class="_figclass figure"><div class="figure_fulltext">
    <a img_ref="#Fig-Figure1"><img class="figure_img" id="Figure1" src="/1.jpg"></a>
    <div class="figure_caption"></div></div></div></section>"""
    transport = Mock()
    transport.request.side_effect = [
        front,
        {"url": API, "body": json.dumps({"htmlContent": fragment}).encode()},
    ]
    result = InnovationClient(transport, {}).fetch_result(DOI, {}, None)
    issues = audit_source(result.content, result.article)["checks"]["issues"]
    assert [(i["code"], i["target"]) for i in issues] == [
        ("source_unclaimed", "media")
    ] * unclaimed


def _landing_article(front):
    from paper_fetch.models.codec import article_from_payload
    from tests.support.verification.source_audit import audit_source

    transport = Mock()
    transport.request.side_effect = [
        front,
        {
            "url": API,
            "body": json.dumps(
                {
                    "htmlContent": '<section class="section1"><p>Measurements at sea.</p></section>'
                }
            ).encode(),
        },
    ]
    client = InnovationClient(transport, {})
    payload = client.fetch_raw_fulltext(DOI, {})
    article = article_from_payload(
        client.to_article_model({"doi": DOI}, payload).to_dict()
    )

    def issues():
        return {
            (i["gate"], i["code"])
            for i in audit_source(payload.content, article)["checks"]["issues"]
        }

    assert not issues()
    return article, issues


def test_landing_references_are_checked_against_the_original_page():
    front = landing()
    front[
        "body"
    ] += b"""<div id="References" class="References-wrap"><table class="reference-tab">
    <tr class="document-box"><td class="td1">[3]</td><td class="td2">
    <i>Ocean light</i>. <a href="/paper">Full text</a>
    <div class="ref-btn"><a href="https://doi.org/10.1234/Water(7)">Crossref</a></div>
    </td></tr></table></div>"""
    article, issues = _landing_article(front)
    (ref,) = article.references
    assert ref.segments[0].source.resource_id == "landing.html"
    assert (ref.label, ref.canonical_doi) == ("[3]", "10.1234/water(7)")
    ref.rendered_target = "https://doi.org/10.1234/water(7"
    assert ("G4", "reference_target_mismatch") in issues()
    article.references = []
    assert ("G2", "reference_target_mismatch") in issues()


def test_landing_image_and_ordered_public_summary_are_owned_by_their_panels():
    front = landing()
    panels = b"""<div id="graphicalAbstractInfoEn"><h3 class="navTitle">Graphical abstract</h3>
    <div class="graphicalAbstractBorder">
      <img class="figure_img" src="/article/abstract.jpg">
      <div class="figure_button"><a href="/ppt">PowerPoint</a></div>
    </div></div>
    <div id="summaryInfo"><h3 class="navTitle">Public summary</h3>
    <ol><li><list list-type="bullet"><p>Warm water</p><p>Cold air</p></list></li></ol></div>"""
    start = b'<div id="Abstract">'
    front["body"] = front["body"].replace(start, panels + start)
    article, issues = _landing_article(front)
    image, summary, abstract, _ = article.sections
    assert [image.kind, summary.kind, abstract.kind] == [
        "front_matter",
        "front_matter",
        "abstract",
    ]
    assert URL.split("/article/")[0] + "/article/abstract.jpg" in image.text
    assert "PowerPoint" not in image.text
    (listing,) = summary.segments
    summary.segments = (replace(listing, items=listing.items[::-1]),)
    assert ("G2", "inline_semantics_lost") in issues()
    summary.segments = (listing,)
    image.segments = ()
    assert ("G4", "object_binding_unresolved") in issues()
    article.sections.remove(summary)
    assert ("G2", "block_missing") in issues()


@pytest.mark.parametrize("filename", ["SI.pdf", "../SI.pdf", "SI.zip", "SI.bin"])
def test_export_name_requires_matching_attachment(tmp_path, filename):
    from paper_fetch.providers.innovation import _export_filename

    file = tmp_path / "raw"
    file.write_bytes(b"%PDF-1.7\n")
    target = "https://www.the-innovation.org/data/article/export-supplementary?id=4283"
    disposition = f'attachment; filename="{filename}"'
    actual = _export_filename(
        target, "multipart/form-data;charset=utf-8", disposition, file
    )
    assert actual == ("SI.pdf" if filename == "SI.pdf" else None)
    assert _export_filename(URL, "multipart/form-data", disposition, file) is None
    file.write_bytes(b"<html>Log in</html>")
    assert _export_filename(target, "multipart/form-data", disposition, file) is None
