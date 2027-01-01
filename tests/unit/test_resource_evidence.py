"""Check off-page media controls against unmodified input and real representation URLs."""

import pytest

from paper_fetch.extraction.source_ledger import DocumentSources, Resource
from paper_fetch.models.objects import ObjectOrigin, ObjectRegistry
from paper_fetch.models.schema import ArticleModel, Metadata, Section
from paper_fetch.models.segments import ObjectEmbed, Paragraph, SourceRef
from tests.support.verification.fidelity import Checks
from tests.support.verification.source_coverage import (
    _inspect,
    check_entry_owners,
    check_resources,
)

URL = "https://example.org/paper"


def _controls(html, *, provider="ams", figure=None, rows=(), licenses=()):
    raw = Resource("primary", "html", html.encode(), URL)
    sources = DocumentSources()
    sources.add(raw)
    if provider == "pnas":
        sources.attachment_entries(provider)
    registry = ObjectRegistry("paper", provider, URL, "browser_html", True)
    if figure:
        anchor, target = figure
        registry.declare([{"kind": "figure", "source_anchor": anchor, "url": target}])
    if rows:
        registry.declare(list(rows))
    article = ArticleModel(
        doi=None,
        source=f"{provider}_html",
        metadata=Metadata(license_urls=list(licenses)),
        route_kind="browser_html",
        object_registry=registry,
    )
    if rows:
        refs = tuple(
            ObjectEmbed(obj.origins[0].source, obj.object_id, "formula")
            for obj in registry.objects.values()
            if obj.kind == "formula"
        )
        article.sections = [
            Section(
                "Method",
                2,
                "body",
                segments=(
                    Paragraph(
                        SourceRef("primary", "/html[1]/body[1]/p[1]", "paragraph"), refs
                    ),
                ),
            )
        ]
    checks = Checks()
    received = check_resources(checks, sources)
    nodes = {path: tag for path, _, tag in _inspect(sources.roots["primary"], "html")}
    check_entry_owners(checks, sources, raw, nodes, article, received)
    return checks


@pytest.mark.parametrize("outer", ["header", "footer", "figure", "div"])
def test_f01_article_media_remain_obligations_in_a_site_wrapper(outer):
    image = '<img src="/chart" alt="Primary measurements">'
    checks = _controls(f"<article><{outer}>{image}</{outer}></article>")
    assert checks.codes("G1") == ("source_unclaimed",)
    assert [item.target for item in checks.issues] == ["media"]


@pytest.mark.parametrize(
    "control",
    [
        """<div id="headerWrap"><div id="header" class="site-header"><a href="/">
        <img src="/fileasset/AMET-Journals-Logo-Mobile.png"></a></div></div>""",
        """<div id="footerWrap" class="c-Footer"><a href="https://www.chorusaccess.org/">
        <img src="/fileasset/footer-logo.png"></a></div>""",
    ],
)
def test_f01_ams_publication_logos_require_the_original_site_control(control):
    assert not _controls(control).issues
    for changed in (
        control.replace("/fileasset/", "/journal/"),
        control.replace("<img ", '<img alt="Station plot" '),
        f"<article>{control}</article>",
    ):
        assert _controls(changed).codes("G1") == ("source_unclaimed",)


def test_f01_ams_license_badge_requires_the_declared_license_and_the_actual_control():
    url = "https://creativecommons.org/licenses/by/4.0/"
    badge = f"""<div class="contributor-note"><contributor-notes><div>
    <p>Article license <a href="{url}"><img alt=""
    src="/view/journals/bams/107/5/full-creativecommons.gif"></a>.</p>
    </div></contributor-notes></div>"""
    assert not _controls(badge, licenses=[url]).issues
    assert _controls(badge).codes("G1") == ("source_unclaimed",)
    unlinked = badge.replace(f'<a href="{url}">', "").replace("</a>", "")
    declaration = f'<a rel="license" href="{url}">CC BY 4.0</a>'
    assert not _controls(declaration + unlinked, licenses=[url]).issues
    assert _controls(unlinked, licenses=[url]).codes("G1") == ("source_unclaimed",)
    for changed in (
        badge.replace("contributor-note", "author"),
        badge.replace("full-creativecommons", "full-Fig1"),
        badge.replace('alt=""', 'alt="Station plot"'),
        badge.replace("/by/", "/by-nc/"),
    ):
        assert _controls(changed, licenses=[url]).codes("G1") == ("source_unclaimed",)


def test_f01_tandf_formula_pair_requires_its_own_official_image():
    def pair(src):
        return f"""<span class="NLM_disp-formula-image">
        <img class="mml-formula" src="//:0"
        data-formula-source='{{"type":"image","src":"/cms/asset/{src}"}}'></span>
        <span class="NLM_disp-formula"><img src="//:0" data-formula-source='{{"type":"mathjax"}}'>
        <mjx-container class="MathJax" jax="CHTML"><mjx-math></mjx-math></mjx-container></span>"""

    def formula(position, src):
        native = SourceRef(
            "primary", f"/html[1]/body[1]/p[1]/span[{position}]", "image"
        )
        return {
            "kind": "formula",
            "source_anchor": native.node_path,
            "url": f"https://example.org/cms/asset/{src}",
            "origins": [ObjectOrigin(native, "body", None, "image")],
        }

    page = f"<p>{pair('x.gif')} and {pair('y.gif')}</p>"
    rows = [formula(2, "x.gif"), formula(4, "y.gif")]
    assert not _controls(page, provider="tandf", rows=rows).issues
    swapped = [formula(2, "y.gif"), formula(4, "x.gif")]
    issues = _controls(page, provider="tandf", rows=swapped).issues
    assert [i.source.split("/")[-2] for i in issues if i.gate == "G1"] == [
        "span[1]",
        "span[3]",
    ]
    assert [i.source.split("/")[-1] for i in issues if i.gate == "G4"] == [
        "span[2]",
        "span[4]",
    ]
    for changed in (
        page.replace('"mathjax"', '"image"', 1),
        page.replace("CHTML", "SVG", 1),
        page.replace("x.gif", "z.gif"),
    ):
        assert _controls(changed, provider="tandf", rows=rows).codes("G1") == (
            "source_unclaimed",
        )


def test_f01_ams_gallery_follows_the_native_figure_and_each_rendition():
    page = """<div id="articleBody"><div class="figure" id="fig1">
    <figure><figcaption>Fig. 1.</figcaption></figure></div></div>
    <div class="content-figures-figure" id="fig1-thumb">
    <figure><a class="figure-link"><img class="lazy-load" src="/skin/site/img/Blank.svg"></a>
    <figcaption>Fig. 1.</figcaption><a class="gallery-link" href="/full.jpg"></a>
    </figure></div><div class="gallery-overlay"><div class="full-slider-splide">
    <div class="figure splide__slide"><ul class="actions"><li>
    <a class="ico-image-file" href="/full.jpg"></a></li></ul><b>Fig. 1.</b></div></div>
    <div class="thumb-slider-splide"><div class="splide__slide">
    <img src="/preview.jpg"></div></div></div>"""
    figure = SourceRef("primary", "/html[1]/body[1]/div[1]/div[1]/figure[1]", "figure")
    row = {
        "kind": "figure",
        "source_anchor": "#fig1",
        "url": "https://example.org/full.jpg",
        "full_size_url": "https://example.org/full.jpg",
        "preview_url": "https://example.org/preview.jpg",
        "origins": [ObjectOrigin(figure, "body", None, "definition")],
    }
    assert not _controls(page, rows=[row]).issues
    for changed in (
        page.replace("fig1-thumb", "fig2-thumb"),
        page.replace('src="/preview.jpg"', 'src="/other.jpg"'),
        page.replace("full.jpg", "other.jpg", 1),
        page.replace("<b>Fig. 1.</b>", "<b>Fig. 2.</b>"),
        page.replace('class="lazy-load"', 'class="lazy-load" alt="Measurements"'),
    ):
        assert "source_unclaimed" in _controls(changed, rows=[row]).codes("G1")


def test_f01_crossmark_requires_the_updates_widget_and_its_actual_icon():
    widget = """<div class="article-top-widget"><div class="wi-crossmark-button">
    <a class="stats-crossmark-updates" data-target="crossmark">
    <img alt="Crossmark: Check for Updates"
         src="https://crossmark-cdn.crossref.org/widget/v2.0/logos/CROSSMARK_Color_horizontal.svg">
    </a></div></div>"""
    for page in (
        widget,
        widget.replace(
            "stats-crossmark-updates", "stats-crossmark-updates js-crossmark-button"
        ),
    ):
        assert not _controls(page, provider="aip").issues
        assert "source_unclaimed" in _controls(
            page.replace("crossmark-cdn.crossref.org", "example.org"), provider="aip"
        ).codes("G1")


def test_f01_journal_title_decoration_requires_raw_citation_title_and_empty_alt():
    html = """<meta name="citation_title" content="Data">
    <h1 class="title"><img alt="" src="/mark">Data</h1>"""
    assert not _controls(html).issues
    for altered in (
        html.replace('alt=""', 'alt="Alpha"'),
        html.replace('content="Data"', 'content="Other"'),
        html.replace('alt=""', 'alt="" title="Formula"'),
    ):
        assert "source_unclaimed" in _controls(altered).codes("G1")


@pytest.mark.parametrize(
    "provider,wrapper",
    [
        (
            "ams",
            '<div class="thumb-slider-splide"><div class="splide__slide">'
            '<img src="/data"></div></div>',
        ),
        (
            "mdpi",
            '<div class="html-fig_show mfp-hide" id="fig_body_display_A">'
            '<div class="html-img"><img data-original="/data" src="/preview"></div></div>',
        ),
    ],
)
def test_f01_gallery_copies_must_point_to_the_registered_figure(provider, wrapper):
    original = ("#A", "https://example.org/data")
    assert not _controls(wrapper, provider=provider, figure=original).issues
    for absent in [None, ("#A", URL)]:
        checks = _controls(wrapper, provider=provider, figure=absent)
        assert "source_unclaimed" in checks.codes("G1")
    if provider == "mdpi":
        checks = _controls(wrapper, provider=provider, figure=("#B", original[1]))
        assert "source_unclaimed" in checks.codes("G1")
    ordinary = '<article><p><img src="/data"></p></article>'
    assert "source_unclaimed" in _controls(
        ordinary, provider=provider, figure=original
    ).codes("G1")


def test_f01_arxiv_resource_link_icons_require_a_non_scientific_layout():
    html = """<div class="ltx_para"><table class="ltx_tabular"><tr>
    <td><img class="ltx_graphics ltx_img_square" alt="[Uncaptioned image]" src="badge"></td>
    <td><span class="ltx_font_bold">Code</span></td>
    <td><a class="ltx_ref ltx_href" href="https://example.org/repo">Repository</a></td>
    </tr></table></div>"""
    assert not _controls(html, provider="arxiv").issues
    for altered in (
        html.replace("[Uncaptioned image]", "Flux map"),
        html.replace("Code", "<math><mi>x</mi></math>"),
        html.replace("<td>", '<td rowspan="2">', 1),
        f"<section>{html}</section>",
        html.replace('class="ltx_ref ltx_href"', ""),
    ):
        checks = _controls(altered, provider="arxiv")
        assert "source_unclaimed" in checks.codes("G1")


def test_f01_every_unregistered_rendition_remains_an_independent_candidate():
    html = '<article><figure><img data-full-src="/larger" src="/preview"></figure></article>'
    checks = _controls(html)
    assert len(checks.issues) == 2
    assert {issue.code for issue in checks.issues} == {"source_unclaimed"}


def test_f01_pnas_side_player_belongs_to_the_same_download_and_movie():
    html = """<article>
    <figure id="film"><div class="video-player" id="original">
      <video src="blob:one"></video></div><figcaption>Change in temperature.</figcaption></figure>
    <div class="core-supplementary-material">
      <div class="video-player" id="original"><video src="blob:download"></video></div>
      <span id="description">Movie 1. Change in temperature.</span>
      <a href="/doi/suppl/10.1000/paper/suppl_file/paper.film.mp4"
         download aria-describedby="description">Download</a>
    </div>
    <div id="core-collateral-media"><div id="collateral-film">
      <video src="blob:one"></video><div class="figcaption">Change in temperature.</div>
    </div></div></article>"""
    assert not _controls(html, provider="pnas").issues
    for damaged in (
        html.replace("paper.film.mp4", "paper.other.mp4"),
        html.replace('id="original"', 'id="different"', 1),
        html.replace("blob:one", "blob:two", 1),
        html.replace("Movie 1. Change", "Movie 1. Difference"),
        html.replace('class="figcaption">Change', 'class="figcaption">Shift'),
    ):
        assert "source_unclaimed" in _controls(damaged, provider="pnas").codes("G1")


def test_f01_cambridge_gallery_requires_identical_caption_and_registered_media():
    from tests.support.verification.cambridge import check_gallery

    base = "https://static.cambridge.org/binary/version/id/urn:cambridge.org:id:"
    html = f"""<figure class="fig-ada">
      <div class="caption">Observed extent.</div>
      <div class="figure-thumb"><img src="{base}binary:S123_fig1.png"></div>
    </figure>
    <div id="figures-tab"><div class="figures__item">
      <div class="caption">Observed extent.</div>
      <div class="figures__item__image-box">
        <img class="graphic" data-src="{base}preview-S123_fig1.png"
             data-enlarged-image="{base}full-S123_fig1.png">
      </div>
    </div></div>"""
    for candidate, registered in (
        (html, True),
        (html, False),
        (html.replace("S123_fig1", "S321_fig1", 1), True),
        (html.replace("full-S123_fig1", "full-S123_fig2"), True),
        (html.replace("Observed", "Inferred", 1), True),
        (
            html.replace("Observed", '<img class="mathjax-alternative">Observed', 1),
            True,
        ),
    ):
        checks = Checks()
        page = Resource("primary", "html", candidate.encode(), URL).parse()
        owner = {id(page.select_one(".figure-thumb img"))} if registered else set()
        covered = check_gallery(checks, page, "primary", owner)
        if candidate == html and registered:
            assert covered == {id(page.select_one("img.graphic"))}
            assert not checks.issues
        else:
            assert not covered and checks.codes("G4") == ("object_binding_unresolved",)


@pytest.mark.parametrize(
    "control,source",
    [
        (
            '<article><div class="html-article-content"><div class="art-authors">'
            '<span class="inlineblock"><a href="https://orcid.org/0000-0001-9306-5441">'
            '<img title="ORCID" src="{}"></a></span></div></div></article>',
            "https://pub.mdpi-res.com/img/design/orcid.png",
        ),
        (
            '<div class="profile-card__title"><div class="sciprofiles-link">'
            '<div class="sciprofiles-link__link"><img class="sciprofiles-link__image" src="{}">'
            "</div></div></div>",
            "/bundles/mdpisciprofileslink/img/unknown-user.png",
        ),
        (
            '<div id="left-column"><div class="content__container">'
            '<a href="/journal/water"><img alt="water-logo" src="{}"></a></div></div>',
            "https://pub.mdpi-res.com/img/journals/water-logo.png",
        ),
        (
            '<section><header><div class="full-size-menu"><a href="/">'
            '<img class="full-size-menu__mdpi-logo" title="MDPI Open Access Journals" src="{}">'
            "</a></div></header></section>",
            "https://pub.mdpi-res.com/img/design/mdpi-pub-logo-black-small1.svg",
        ),
    ],
)
def test_f01_mdpi_profile_and_navigation_images_require_control_and_endpoint(
    control, source
):
    assert not _controls(control.format(source), provider="mdpi").issues
    for altered in (
        control.format("/measurements"),
        f'<article><figure><img src="{source}"></figure></article>',
    ):
        assert _controls(altered, provider="mdpi").codes("G1") == ("source_unclaimed",)
