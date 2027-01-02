from time import monotonic
from unittest.mock import Mock

import pytest

from paper_fetch.auth import browser_auth_provider_names
from paper_fetch.browser_runtime_policy import selected_backend
from paper_fetch.extraction.html.signals import HtmlExtractionFailure
from paper_fetch.provider_catalog import PROVIDER_CATALOG, provider_routes
from paper_fetch.providers._pdf_common import PdfFetchFailure, PdfFetchResult
from paper_fetch.providers._registry import provider_bundle
from paper_fetch.providers.base import ProviderFailure
from paper_fetch.providers.browser_runtime.types import (
    BrowserFetchedHtml,
    BrowserRuntimeConfig,
    BrowserRuntimeFailure,
)
from paper_fetch.providers.cambridge import CambridgeClient
from paper_fetch.publisher_identity import (
    infer_provider_from_doi,
    infer_provider_from_publisher,
    infer_provider_from_url,
)
from paper_fetch.quality.access_boundary import CONFIRMED_PAYWALL
from tests.support._browser_workflow_deps import browser_workflow_deps

DOI = "10.1017/jfm.2024.1175"
ID = "EF5D7BF32476D89A6582B8C3033252F9"
ARTICLE = f"https://www.cambridge.org/core/journals/journal-of-fluid-mechanics/article/regimes-of-nearinertial-wave-dynamics/{ID}"
PRODUCT = "https://www.cambridge.org/core/product/identifier/S0022112024011753/type/journal_article"
PDF = f"https://www.cambridge.org/core/services/aop-cambridge-core/content/view/{ID}/S0022112024011753a.pdf/article.pdf"
SUPPLEMENT = "https://static.cambridge.org/content/id/urn%3Acambridge.org%3Aid%3Aarticle%3AS0022112024011753/resource/name/S0022112024011753sup001.pdf"
TITLE = "Regimes of near-inertial wave dynamics"
META = f'<meta name="citation_doi" content="{DOI}"><meta name="citation_title" content="{TITLE}">'
ABSTRACT = "A study of the interaction between waves and ocean currents."
PREVIEW = (
    META
    + f"""
<meta name="citation_pdf_url" content="{PDF}">
<div class="article-abstract"><h2>Abstract</h2>
<div class="abstract" data-abstract-type="normal"><p>{ABSTRACT}</p></div></div>
"""
)


def _client(tmp_path, html):
    fetch = Mock(
        return_value=BrowserFetchedHtml(
            source_url=PRODUCT,
            final_url=ARTICLE,
            html=html,
            response_status=200,
            response_headers={},
            title=TITLE,
            summary="",
            browser_context_seed={"browser_final_url": ARTICLE},
        )
    )
    return CambridgeClient(
        None,
        {},
        browser_workflow_deps(
            load_runtime_config=Mock(
                return_value=BrowserRuntimeConfig(
                    "cambridge", DOI, tmp_path, True, None
                )
            ),
            ensure_runtime_ready=Mock(),
            fetch_html_with_browser=fetch,
            fetch_pdf_with_browser=Mock(
                side_effect=PdfFetchFailure("downloaded_file_not_pdf", "HTML wrapper")
            ),
            warm_browser_context=Mock(),
        ),
    )


def test_catalog_routes_and_journal_candidates():
    bundle = provider_bundle("cambridge")
    assert bundle.client_factory is CambridgeClient
    assert bundle.catalog is PROVIDER_CATALOG["cambridge"]
    assert [r.name for r in provider_routes("cambridge")] == [
        "metadata",
        "browser_html",
        "browser_pdf",
        "assets",
    ]
    assert bundle.browser_pdf_mode == "browser"
    assert selected_backend(provider="cambridge") == "solverr"
    assert "cambridge" in browser_auth_provider_names()
    assert (
        infer_provider_from_doi(DOI)
        == infer_provider_from_doi("10.1017/S0022112056000019")
        == "cambridge"
    )
    assert (
        infer_provider_from_url(ARTICLE)
        == infer_provider_from_publisher("Cambridge University Press (CUP)")
        == "cambridge"
    )
    client = CambridgeClient(None, {})
    assert client.html_candidates(
        DOI, {"source_url": ARTICLE, "landing_page_url": PRODUCT}
    ) == [ARTICLE, PRODUCT, f"https://doi.org/{DOI}"]
    assert client.html_candidates(
        DOI,
        {
            "source_url": ARTICLE.replace(
                "www.cambridge.org", "www.cambridge.org.example"
            ),
            "landing_page_url": "https://www.cambridge.org/core/books/title",
        },
    ) == [f"https://doi.org/{DOI}"]


def test_jats_commentary_with_unheaded_paragraphs_and_online_summary(tmp_path):
    text = (
        "The survey maps changes across the study area over a twenty-year period. " * 8
    )
    html = (
        PREVIEW.replace(
            'data-abstract-type="normal"', 'data-abstract-type="online-only"'
        )
        + f"""
    <meta name="citation_keywords" content="ocean flow; tidal waves">
    <meta name="citation_keyword" content="model A; version 2">
    <div id="content-container"><div class="content-box">
      <div class="article article-commentary JATS">
        <div class="body"><p>{text}</p><p>Field results. {text}</p></div>
        <div class="back"><div class="sec"><h2>Financial support</h2><p>None.</p></div></div>
      </div>
    </div></div>
    """
    )
    client = _client(tmp_path, html)
    article = client.fetch_result(DOI, {"doi": DOI}, None).article
    assert set(article.metadata.keywords) == {
        "ocean flow",
        "tidal waves",
        "model A; version 2",
    }
    assert article.quality.has_fulltext
    assert [s.kind for s in article.sections] == ["abstract", "body", "back_matter"]
    assert article.sections[0].text == ABSTRACT
    assert "Field results." in article.sections[1].text
    assert article.sections[2].text == "None."
    client.deps.fetch_pdf_with_browser.assert_not_called()


def test_article_body_keeps_figure_caption_and_equation_in_order(tmp_path):
    paragraph = "A wave packet propagates through a slowly varying ocean current. " * 9
    image = "https://static.cambridge.org/binary/version/id/figure.png"
    html = (
        PREVIEW
        + rf"""
    <div id="content-container"><div class="article NLM"><div class="body">
      <div class="sec"><h2>Wave dynamics</h2><p>{paragraph}</p>
        <div class="disp-formula" id="eqn1"><span class="label">(1)</span>
          <span class="tex-math">\begin{{equation}}u = x\end{{equation}}</span></div>
        <section><div class="fig-ada" id="fig01">
          <div class="figure-thumb"><img class="aop-lazy-load-image" data-src="{image}"></div>
          <div class="caption"><span class="label">Figure 1.</span>
            <p>Wave field <a class="xref bibr"><span class="show-for-sr">Reference</span>Smith</a></p>
          </div>
        </div></section><p>After the wave passes, {paragraph}</p>
      </div></div></div></div>
    <div id="figures-tab">Unrelated figure controls</div>
    """
    )
    client = _client(tmp_path, html)
    article = client.fetch_result(
        DOI, {"title": TITLE}, None, asset_profile="body"
    ).article
    assert article.quality.has_fulltext and article.source == "cambridge_html"
    body = next(s for s in article.sections if s.kind == "body")
    assert body.heading == "Wave dynamics"
    assert (
        body.text.index(r"u = x \tag{1}")
        < body.text.index(image)
        < body.text.index("After the wave passes")
    )
    assert "Unrelated figure controls" not in body.text
    (figure,) = client.extract_markdown(html, ARTICLE, metadata={"doi": DOI})[1][
        "extracted_assets"
    ]
    assert (
        figure["caption"]
        == article.assets[0].caption
        == "**Figure 1.**\nWave field Smith"
    )
    client.deps.fetch_pdf_with_browser.assert_not_called()


@pytest.mark.parametrize("prefix", ["", "Prior work.", '<img src="/earlier.png">'])
def test_cambridge_reference_heading_only_skips_an_empty_container(prefix):
    from tests.support.silverchair import build_html_payload
    from tests.support.verification.source_audit import audit_source

    # The heading in jfm.2020.709 owns the first layout slot, before ref1.
    page = (
        PREVIEW
        + f"""
    <div id="content-container"><div class="article NLM"><div class="body">
      <div class="sec"><p>{"We measured ocean currents. " * 14}</p></div></div></div>
      <div id="references-list"><h2>References</h2>
        <div><h4>REFERENCES</h4><div class="circle-list__item__grouped">
          <div class="circle-list__item__grouped__content">{prefix}</div></div></div>
        <div class="circle-list__item" id="ref1"><div class="circle-list__item__grouped">
          <div class="circle-list__item__grouped__content">Li 2020. Turbulence.<a class="ref-link"
            aria-label="CrossRef" href="https://dx.doi.org/10.1000/example">CrossRef</a></div>
        </div></div>
      </div>
    </div>"""
    )
    client = CambridgeClient(None, {})
    payload = build_html_payload(client, page, ARTICLE, {"doi": DOI})
    article = client.to_article_model({"doi": DOI}, payload)
    assert len(article.references) == (2 if prefix else 1)
    assert article.references[-1].doi == "10.1000/example"
    assert not audit_source(payload.content, article)["checks"]["issues"]
    article.references = article.references[1:]
    issues = audit_source(payload.content, article)["checks"]["issues"]
    assert "reference_target_mismatch" in {issue["code"] for issue in issues}


def test_cambridge_display_zoom_button_does_not_hide_an_equation_image_change():
    from bs4 import BeautifulSoup

    from tests.support.verification.fidelity_templates import Template
    from tests.support.verification.linked_document import _observations

    template = Template(
        "cambridge",
        "browser_html",
        "cambridge-document",
        "subresources/main-document.html",
        ".body .sec",
    )
    icon = """<button class="enlarge-image-icon"><img class="app-icon enlarge-image"
        alt="" src="data:image/svg+xml,%3Csvg/%3E"></button>"""
    page = f"""<div class="body"><div class="sec"><div class="disp-formula">
        <span class="alternatives"><img class="mathjax-alternative" data-src="/eq.png">{icon}</span>
        </div></div></div>"""

    def images(source):
        rows = _observations(BeautifulSoup(source, "lxml"), template, ARTICLE)
        return [row[-1] for row in rows if row[0] == "img"]

    expected = images(page.replace(icon, ""))
    assert images(page) == expected == ["https://www.cambridge.org/eq.png"]
    for altered in (
        page.replace("eq.png", "other.png"),
        page.replace('alt=""', 'alt="Formula"'),
        page.replace("data:image/svg+xml,%3Csvg/%3E", "/second.png"),
        page.replace("mathjax-alternative", "graphic"),
    ):
        assert images(altered) != expected


def test_tex_recovery_requires_same_navigation_article_and_graphic():
    from paper_fetch.source_snapshot import SourceInputs

    page, response = Mock(), Mock(url=ARTICLE)
    response.request.frame = page.main_frame
    image = '<img class="mathjax-alternative" data-original-image="/eq1.png">'
    dom = f"""{PREVIEW}<div id="content-container"><div class="article NLM"><div class="body">
    <p>{"The flow was measured under controlled conditions. " * 14}
    <span class="inline-formula"><span class="alternatives">{image}</span></span>.</p>
    </div></div></div>"""
    raw = dom.replace(image, image + '<span class="tex-math">x+y</span>')

    def recover(document):
        response.body.return_value = document.encode()
        inputs = SourceInputs()
        inputs.record_html(dom, ARTICLE)
        provider_bundle("cambridge").browser_page_policy.capture_document(
            dom,
            response=response,
            page=page,
            source_url=ARTICLE,
            doi=DOI,
            deadline=monotonic() + 10,
            inputs=inputs,
        )
        with inputs.sources.extract("cambridge", DOI, "browser_html"):
            markdown, _ = CambridgeClient(None, {}).extract_markdown(
                dom, ARTICLE, metadata={"doi": DOI}
            )
        assert inputs.primary == dom.encode() and not inputs.sources.roots[
            "primary"
        ].select_one(".tex-math")
        if inputs.resources:
            assert inputs.resources["main-document.html"] == document.encode()
            assert inputs.sources.roots["subresources/main-document.html"].select_one(
                ".tex-math"
            )
        return markdown

    assert "x+y" in recover(raw)
    assert "x+y" not in recover(raw.replace("/eq1.png", "/eq2.png"))
    assert "x+y" not in recover(raw + raw.replace("x+y", "z"))
    assert "x+y" not in recover(raw.replace("/eq1.png", "/other/eq1.png"))
    assert "x+y" not in recover(raw.replace(DOI, "10.1017/other"))
    response.request.frame = Mock()
    assert "x+y" not in recover(raw)


def test_pdf_requires_matching_page_and_article_control(tmp_path):
    html = (
        PREVIEW
        + f"""
    <div id="article-tab"><div class="action-bar"><div class="pdf-buttons">
      <a href="{PDF.replace(ID, "F" * 32)}">Wrong product</a>
      <a href="{PDF.replace("www.cambridge.org", "elsewhere.example")}">Offsite</a>
      <a href="{SUPPLEMENT}">Supplement</a>
      <a href="{PDF}">Save PDF</a>
    </div></div></div>
    <div id="references-list"><a href="{PDF.replace("article.pdf", "cited.pdf")}">Citation PDF</a></div>
    """
    )
    client = _client(tmp_path, html)
    result = client.fetch_result(
        DOI,
        {
            "doi": DOI,
            "title": TITLE,
            "landing_page_url": PRODUCT,
            "fulltext_links": [{"url": SUPPLEMENT}],
        },
        None,
    )
    assert result.article.quality.content_kind == "abstract_only"
    assert result.article.metadata.abstract == ABSTRACT
    assert not result.article.quality.has_fulltext
    pdf = client.deps.fetch_pdf_with_browser
    assert pdf.call_args.args[0] == [PDF]
    assert pdf.call_args.kwargs["request"].browser_only
    assert pdf.call_args.kwargs["request"].expected_identity == {
        "doi": DOI,
        "title": TITLE,
    }
    assert pdf.call_args.kwargs["referer"] == ARTICLE
    client.deps.warm_browser_context.assert_not_called()


def test_browser_pdf_provenance_and_converter_passthrough(tmp_path):
    client = _client(tmp_path, PREVIEW)
    text = "# Title\n\nPage 1\n\nUnchanged text\n"
    pdf = client.deps.fetch_pdf_with_browser
    pdf.side_effect = None
    pdf.return_value = PdfFetchResult(PDF, PDF, b"%PDF-1.7", text)
    payload = client.fetch_raw_fulltext(DOI, {"doi": DOI, "title": TITLE})
    assert payload.content.markdown_text == text
    assert payload.content.body == b"%PDF-1.7"
    assert payload.content.route_name == "browser_pdf"
    assert client.article_source_for_payload(payload) == "cambridge_pdf"


@pytest.mark.parametrize(
    "html,url",
    [
        (PREVIEW.replace(DOI, "10.1017/jfm.2025.99"), ARTICLE),
        (PREVIEW + '<meta name="citation_doi" content="10.1017/other">', ARTICLE),
        (PREVIEW.replace(META, ""), ARTICLE),
        (PREVIEW, ARTICLE.replace("www.cambridge.org", "external.example")),
    ],
)
def test_unverified_page_cannot_supply_html_or_pdf(html, url):
    client = CambridgeClient(None, {})
    with pytest.raises(HtmlExtractionFailure, match="DOI"):
        client.extract_markdown(html, url, metadata={"doi": DOI})
    assert client.pdf_candidates_from_html(html, url, doi=DOI) == []


def test_challenge_is_not_a_fulltext_or_pdf_source(tmp_path):
    client = _client(tmp_path, PREVIEW)
    client.deps.fetch_html_with_browser.side_effect = BrowserRuntimeFailure(
        "cloudflare_challenge", "Verification pending"
    )
    with pytest.raises(ProviderFailure):
        client.fetch_raw_fulltext(DOI, {"doi": DOI})
    assert client.deps.fetch_pdf_with_browser.call_args.args[0] == []


def test_confirmed_paywall_stops_at_abstract(tmp_path):
    client = _client(
        tmp_path,
        PREVIEW + '<div class="paywall">You do not have access to this article.</div>',
    )
    article = client.fetch_result(DOI, {"doi": DOI}, None).article
    assert article.quality.content_kind == "abstract_only"
    assert article.metadata.abstract == ABSTRACT
    assert any(event.code == CONFIRMED_PAYWALL for event in article.trace)
    client.deps.fetch_pdf_with_browser.assert_not_called()


def test_back_matter_and_references_do_not_establish_body(tmp_path):
    text = "Only an appendix and the bibliography are visible. " * 30
    html = (
        PREVIEW
        + f"""
    <div id="content-container"><div class="article NLM"><div class="body"></div>
    <div class="back"><div class="app"><h2>Appendix</h2><p>{text}</p></div></div></div>
    <div id="references-list"><div class="circle-list__item__grouped__content">{text}</div></div></div>
    """
    )
    article = _client(tmp_path, html).fetch_result(DOI, {"doi": DOI}, None).article
    assert not article.quality.has_fulltext
    assert [s.kind for s in article.sections] == ["abstract", "back_matter"]
    assert article.references[0].raw == text.strip()


def test_supplementary_inventory_only_uses_attached_downloads():
    from paper_fetch.providers.supplementary import _html_assets, _material_inputs

    html = f"""
    <a href="{SUPPLEMENT}">Publishing supplementary material</a>
    <div id="supplementary-materials-tab"><div class="materials-table__item">
      <h3 class="materials-table__row__title">Measurements</h3>
      <div class="materials-table__row__description">Original data</div>
      <a class="materials-table__row__download-button" href="{SUPPLEMENT}"></a>
    </div></div>"""
    client = CambridgeClient(None, {})
    assets, failures = _html_assets(_material_inputs(html, ARTICLE), client.name)
    assert not failures
    assert [(a["heading"], a["caption"], a["url"]) for a in assets] == [
        ("Measurements", "Original data", SUPPLEMENT)
    ]
    with pytest.raises(HtmlExtractionFailure) as captured:
        client.extract_markdown(PREVIEW + html, ARTICLE, metadata={"doi": DOI})
    from tests.support.silverchair import build_html_payload

    assert captured.value.partial_extraction
    payload = build_html_payload(
        client, PREVIEW + html, ARTICLE, {"doi": DOI}, allow_partial=True
    )
    assert client.inventory_for_profile(payload.content, "body") == []
    (attached,) = client.inventory_for_profile(payload.content, "all")
    assert attached["url"] == assets[0]["url"]
    other = _material_inputs(
        html.replace("static.cambridge.org", "other.example"), ARTICLE
    )
    assert _html_assets(other, client.name) == ([], [])


@pytest.mark.parametrize("display", [False, True])
def test_recovered_tex_and_its_bitmap_are_verified_against_the_two_originals(display):
    from dataclasses import replace

    from paper_fetch.extraction.source_ledger import DocumentSources, Resource
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.schema import Asset
    from paper_fetch.models.segments import MathInline
    from paper_fetch.quality.assets import (
        article_assets_for_audit,
        build_asset_quality_summary,
    )
    from tests.support.silverchair import build_html_payload
    from tests.support.verification.cambridge import check_cambridge_alternatives
    from tests.support.verification.fidelity import Checks
    from tests.support.verification.source_coverage import _inspect

    image_url = "https://static.cambridge.org/binary/version/id/eq.png"
    graphic = f'<img class="mathjax-alternative" data-original-image="/binary/version/id/eq.png" data-src="{image_url}">'
    alternatives = f'<span class="alternatives">{graphic}</span>'
    if display:
        formula = (
            '<div class="disp-formula"><span class="label">(1.1<em>a</em>)</span>'
            + alternatives
            + "</div>"
        )
        expression = r"\begin{equation}\frac{x}{v}\end{equation}"
        expected = r"\frac{x}{v} \tag{1.1a}"
    else:
        formula = f'<p><span class="inline-formula">{alternatives}</span>.</p>'
        expression = "$x$"
        expected = "$x$"
    primary = (
        PREVIEW
        + '<div id="content-container"><div class="article NLM"><div class="body"><p>'
        + "Measurements show the amplitude of the wave packet. " * 12
        + "</p>"
        + formula
        + "</div></div></div>"
    )
    witness = primary.replace(
        graphic,
        graphic
        + f'<span class="mathjax-tex-wrapper"><span class="tex-math">{expression}</span></span>',
    )
    raw = Resource("primary", "html", primary.encode(), ARTICLE)
    sources = DocumentSources()
    sources.add(raw)
    sources.add(
        Resource("subresources/main-document.html", "html", witness.encode(), ARTICLE)
    )
    client = CambridgeClient(None, {})
    with sources.extract("cambridge", DOI, "browser_html"):
        payload = build_html_payload(
            client,
            primary,
            ARTICLE,
            {"doi": DOI},
        )
    article = article_from_payload(
        client.to_article_model({"doi": DOI}, payload).to_dict()
    )
    assert expected in article.to_ai_markdown()
    assert image_url not in article.to_ai_markdown(asset_profile="all")

    def check():
        checks = Checks()
        page = raw.parse()
        nodes = {p: node for p, _, node in _inspect(page, "html")}
        check_cambridge_alternatives(checks, sources, page, nodes, article)
        return {issue.code for issue in checks.issues}

    assert not check()
    (block,) = [s for s in article.sections if s.kind == "body"]
    text, paragraph = block.segments
    original = block.segments
    damaged = expected.replace("1.1a", "1.1b") if display else "y"
    block.segments = (
        text,
        replace(
            paragraph,
            content=tuple(
                replace(item, latex=damaged) if isinstance(item, MathInline) else item
                for item in paragraph.content
            ),
        ),
    )
    assert "inline_semantics_lost" in check()
    block.segments = original
    (formula,) = [
        obj for obj in article.object_registry.objects.values() if obj.kind == "formula"
    ]
    (bitmap,) = [rep for rep in formula.representations if rep.role == "image"]
    assert bitmap.source_locator["url"] == image_url
    asset = Asset("formula", "Equation", url=image_url, object_id=formula.object_id)
    projected = replace(article, assets=[asset])
    assert not article_assets_for_audit(projected, "body")
    rows = article.object_registry.asset_rows()
    audit = build_asset_quality_summary(rows, asset_profile="all", archive_enabled=True)
    assert not audit.diagnostics and audit.remote_only_count == 0

    # The same DOM without the TeX response requires the bitmap.
    image_only = build_html_payload(client, primary, ARTICLE, {"doi": DOI})
    for required in (
        image_only.content.source_inputs.sources.registry.asset_rows(),
        article_assets_for_audit(replace(projected, object_registry=None), "body"),
    ):
        audit = build_asset_quality_summary(
            required, asset_profile="body", archive_enabled=True
        )
        assert audit.diagnostics[0].failure_code == "missing_path"
    bitmap.source_locator["url"] = image_url.replace("eq.png", "wrong.png")
    assert "object_binding_unresolved" in check()


@pytest.mark.parametrize("template", ["NLM", "JATS"])
def test_article_license_and_grouped_keywords_require_their_own_fields(
    tmp_path, template
):
    """Constructed metadata with overlapping terms and unrelated license links."""
    statement = "https://creativecommons.org/licenses/by/4.0/"
    reference = "https://creativecommons.org/licenses/by-nc/4.0/"
    keywords = ["A; C", "B"]
    html = (
        PREVIEW
        + f"""
    <meta name="citation_keywords" content="A; B; C">
    <meta name="citation_keyword" content="A; B">
    <div id="article-tab"><dl class="article-details"><dd>
      <div class="creative-commons__description"><a href="{statement}">Article</a></div>
    </dd></dl>
    <div id="content-container"><div class="article {template}">
      <div class="body"><p>{"Measurements in the current experiment. " * 14}
        <a href="{reference}">Conditions of data reuse</a></p></div>
    </div></div></div>
    <div class="article-details"><div class="creative-commons__description">
      <a href="{reference}">Other article</a>
    </div></div>
    """
    )
    article = (
        _client(tmp_path, html)
        .fetch_result(DOI, {"doi": DOI, "keywords": keywords}, None)
        .article
    )
    assert article.metadata.license_urls == [statement]
    assert article.metadata.keywords == ["A; C", "B", "A; B", "A", "C"]
    assert keywords == ["A; C", "B"]
    assert f"[Conditions of data reuse]({reference})" in article.to_ai_markdown()


def test_collapsed_byline_needs_ordered_names_and_an_adjacent_identifier(tmp_path):
    """Constructed short preview with the complete byline in a separate panel."""
    orcid = "0000-0001-5794-9477"
    control = '<a class="reverse" href="#"><img class="arrow-down">Show all authors</a>'
    meta = '<meta name="citation_author" content="Last Author">'
    html = (
        META
        + f"""
    <meta name="citation_author" content="First Author">
    {meta}<meta name="citation_author_orcid" content="{orcid}">
    <div class="contributors-details"><div class="contributors"><div class="contributor-type">
      <div class="contributor-type__contributor">
        <a class="app-link__text">First Author</a>
      </div>{control}
    </div></div><dl id="authors-details">
      <div class="row author" data-test-author="First Author"><dt>First Author</dt><dd>One</dd></div>
      <div class="row author" data-test-author="Last Author"><dt>Last Author</dt><dd>Two</dd></div>
    </dl></div>
    <div id="content-container"><div class="article NLM"><div class="body">
      <p>{"Observations include the first and the last samples. " * 12}</p>
    </div></div></div>
    """
    )

    def identities(source):
        article = (
            _client(tmp_path, source).fetch_result(DOI, {"doi": DOI}, None).article
        )
        return [a.identifiers for a in article.metadata.author_records]

    assert identities(html) == [[], ["https://orcid.org/" + orcid]]
    for changed in (
        html.replace(control, ""),
        html.replace(meta, '<meta name="citation_author" content="Other Author">'),
        html.replace("Last Author", "First Author"),
        html.replace(meta, meta + '<meta name="citation_author_email" content="">'),
        html.replace('class="app-link__text">First', 'class="app-link__text">Other'),
    ):
        assert identities(changed) == [[], []]


def test_back_sections_distinguish_a_file_notice_from_other_self_links(tmp_path):
    """Constructed older supplementary notice, open review and data statement."""
    self_link = f'<a class="uri" href="https://doi.org/{DOI}">Article</a>'
    panel = f"""<div id="supplementary-materials-tab"><div class="materials-table__item">
      <a class="materials-table__row__download-button" href="{SUPPLEMENT}" download></a>
    </div></div>"""
    html = (
        PREVIEW
        + f"""
    <div id="content-container"><div class="article NLM">
      <div class="body"><p>{"The observed currents follow the seasonal cycle. " * 12}</p></div>
      <div class="back">
        <div class="sec other"><h2>Supplementary material</h2><p>See {self_link}.</p></div>
        <div class="sec other"><h2>Open peer review</h2><p>Review of {self_link}.</p></div>
        <div class="sec data-availability"><h2>Data availability statement.</h2><p>See Appendix.</p></div>
      </div>
    </div></div>
    """
    )

    def sections(source):
        article = (
            _client(tmp_path, source).fetch_result(DOI, {"doi": DOI}, None).article
        )
        return [(s.kind, s.heading) for s in article.sections[-3:]]

    assert sections(html + panel) == [
        ("supplementary", "Supplementary material"),
        ("back_matter", "Open peer review"),
        ("data_availability", "Data availability statement."),
    ]
    assert sections(html)[0][0] == "back_matter"
    other_doi = html.replace(self_link, self_link.replace(DOI, "10.1017/other"))
    assert sections(other_doi + panel)[0][0] == "back_matter"


def test_caption_citations_and_gallery_need_both_printed_text_and_image_identity(
    tmp_path,
):
    """Constructed caption with a screen reader label and a sole link label."""
    from bs4 import BeautifulSoup

    from tests.support.verification.cambridge import check_gallery
    from tests.support.verification.fidelity import Checks

    image = "https://static.cambridge.org/binary/version/id/urn:cambridge.org:id:X_fig01.jpg"
    citation = '<a class="xref bibr" href="#r1"><span class="show-for-sr">Reference Hall</span>2002</a>'
    single = '<a class="xref bibr" href="#r2"><span class="show-for-sr">Other paper</span></a>'
    caption = (
        f'<div class="caption"><p>Observed by Hall ({citation}) and {single}.</p></div>'
    )
    mirror = caption.replace('<span class="show-for-sr">Reference Hall</span>', "")
    html = (
        PREVIEW
        + f"""
    <div id="content-container"><div class="article NLM"><div class="body">
      <p>{"The observed currents follow the seasonal cycle. " * 12}</p>
      <section><div class="fig-ada" id="fig01">
        <div class="figure-thumb"><img class="aop-lazy-load-image" data-src="{image}"></div>
        {caption}
      </div></section>
    </div></div></div>
    <div id="figures-tab"><div class="figures__item">
      <div class="figures__item__image-box">
        <img class="graphic" data-src="{image}" data-enlarged-image="{image}">
      </div>{mirror}
    </div></div>
    """
    )
    article = _client(tmp_path, html).fetch_result(DOI, {"doi": DOI}, None).article
    (asset,) = article.assets
    assert "Reference Hall" not in asset.caption
    for text, target in [("2002", "#r1"), ("Other paper", "#r2")]:
        link = f"[{text}]({ARTICLE}{target})"
        assert link in asset.caption
        assert article.to_ai_markdown(asset_profile="all").count(link) == 1

    native = html.replace(
        'class="aop-lazy-load-image"',
        'class="aop-lazy-load-image" data-original-image="urn:cambridge.org:id:binary:001:X:X_fig01.jpeg"',
    )
    for source, valid in (
        (html, True),
        (native, True),
        (native.replace("X_fig01.jpeg", "X_fig02.jpeg"), False),
        (native.replace("X_fig01.jpg", "X_fig02.jpg", 1), False),
        (html.replace(mirror, mirror.replace("Other paper", "Different paper")), False),
        (
            html.replace(
                'data-enlarged-image="' + image,
                'data-enlarged-image="' + image.replace("fig01", "fig02"),
            ),
            False,
        ),
    ):
        checks = Checks()
        covered = check_gallery(checks, BeautifulSoup(source, "lxml"), "primary")
        assert bool(covered) is valid
        assert [(issue.gate, issue.code) for issue in checks.issues] == (
            [] if valid else [("G4", "object_binding_unresolved")]
        )


def test_media_and_repeated_material_titles_have_separate_owners(tmp_path):
    """Constructed two download rows sharing a title and a real article image."""
    from bs4 import BeautifulSoup

    from paper_fetch.providers.supplementary import _html_assets, _material_inputs
    from tests.support.verification.source_coverage import _publisher_control

    url = "https://static.cambridge.org/binary/version/id/figure.png"
    icon = (
        '<img class="img app-icon materials-table__row__left-elem" '
        'alt="Supplementary material: Image" src="data:image/svg+xml,%3Csvg/%3E">'
    )
    files = [SUPPLEMENT, SUPPLEMENT.replace("sup001.pdf", "sup002.tif")]
    rows = "".join(
        f"""<div class="materials-table__item">
          <h3 class="materials-table__row__title">Measurements</h3>
          <div class="materials-table__row">
            {icon}
            <div class="materials-table__row__description">Data {i}</div>
            <a class="materials-table__row__download-button" href="{link}" download></a>
          </div></div>"""
        for i, link in enumerate(files, start=1)
    )
    html = (
        PREVIEW
        + f"""
    <div id="content-container"><div class="article NLM"><div class="body">
      <p>{"These measurements represent the observed currents. " * 12}</p>
      <section><div class="fig-ada" id="fig01">
        <div class="figure-thumb">
          <img class="img app-icon materials-table__row__left-elem aop-lazy-load-image"
             data-src="{url}" alt="Supplementary material: Image">
        </div>
        <div class="caption"><p>Observed currents.</p></div>
      </div></section>
    </div></div></div>
    <div id="supplementary-materials-tab">{rows}</div>
    """
    )
    page = BeautifulSoup(html, "lxml")
    media, first, second = page.select("img")
    assert not _publisher_control(media, "cambridge")
    assert all(_publisher_control(node, "cambridge") for node in (first, second))
    first.parent.a.decompose()
    assert not _publisher_control(first, "cambridge")
    expected = [
        ("Measurements", f"Data {i}", link) for i, link in enumerate(files, start=1)
    ]
    standalone, failures = _html_assets(_material_inputs(html, ARTICLE), "cambridge")
    assert not failures
    assert [(a["heading"], a["caption"], a["url"]) for a in standalone] == expected
    article = (
        _client(tmp_path, html)
        .fetch_result(DOI, {"doi": DOI}, None, asset_profile="all")
        .article
    )
    figure, *supplements = article.assets
    assert figure.kind == "figure" and figure.original_url == url
    assert f"]({url})" in article.to_ai_markdown(asset_profile="all")
    assert [(a.heading, a.caption, a.original_url) for a in supplements] == expected


@pytest.mark.parametrize("description", ["Original data", "Different data"])
def test_document_download_requires_matching_material_row(description):
    from paper_fetch.extraction.source_ledger import DocumentSources, Resource
    from paper_fetch.providers._cambridge_html import _prepare_article

    panel = f"""<div id="supplementary-materials-tab"><div class="materials-table__item">
      <h3 class="materials-table__row__title">Measurements</h3>
      <div class="materials-table__row__description">Original data</div>
      <a class="materials-table__row__download-button" href="{SUPPLEMENT}"></a>
    </div></div>"""
    primary = PREVIEW + panel
    original = primary.replace("Original data", description)
    sources = DocumentSources()
    sources.add(Resource("primary", "html", primary.encode(), ARTICLE))
    key = "subresources/main-document.html"
    sources.add(Resource(key, "html", original.encode(), ARTICLE))
    with sources.extract("cambridge", DOI, "browser_html") as registry:
        _prepare_article(primary, ARTICLE)
    (obj,) = registry.objects.values()
    (control,) = sources.attachments[key]
    if description == "Original data":
        assert control.equivalent_to == sources.attachments["primary"][0].source
        assert [o.source.resource_id for o in obj.origins] == ["primary", key]
    else:
        assert control.equivalent_to is None
        assert [o.source.resource_id for o in obj.origins] == ["primary"]
