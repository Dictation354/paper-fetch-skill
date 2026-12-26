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
    assert selected_backend(provider="cambridge") == "scrapling"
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
    (figure,) = client.page_asset_extractor(html, ARTICLE, asset_profile="body")
    assert figure["caption"] == article.assets[0].caption == "Wave field Smith"
    client.deps.fetch_pdf_with_browser.assert_not_called()


def test_tex_recovery_requires_same_navigation_article_and_graphic():
    page, response = Mock(), Mock(url=ARTICLE)
    response.request.frame = page.main_frame
    dom = (
        META
        + '<span class="alternatives"><img class="mathjax-alternative" data-original-image="/eq1.png"></span>'
    )
    raw = dom.replace("</span>", '<span class="tex-math">x+y</span></span>')

    def recover(document):
        response.body.return_value = document.encode()
        return provider_bundle("cambridge").browser_page_policy.restore_document(
            dom,
            response=response,
            page=page,
            source_url=ARTICLE,
            doi=DOI,
            deadline=monotonic() + 10,
        )

    assert "x+y" in recover(raw)
    assert "x+y" not in recover(raw.replace("/eq1.png", "/eq2.png"))
    assert recover(raw.replace(DOI, "10.1017/other")) == dom
    response.request.frame = Mock()
    assert recover(raw) == dom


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
    html = f"""
    <a href="{SUPPLEMENT}">Publishing supplementary material</a>
    <div id="supplementary-materials-tab"><div class="materials-table__item">
      <h3 class="materials-table__row__title">Measurements</h3>
      <div class="materials-table__row__description">Original data</div>
      <a class="materials-table__row__download-button" href="{SUPPLEMENT}"></a>
    </div></div>"""
    client = CambridgeClient(None, {})
    assets = client.supplementary_extractor(html, ARTICLE)
    assert [(a["heading"], a["caption"], a["url"]) for a in assets] == [
        ("Measurements", "Original data", SUPPLEMENT)
    ]
    assert client.page_asset_extractor(html, ARTICLE, asset_profile="body") == []
    assert client.page_asset_extractor(html, ARTICLE, asset_profile="all") == assets
    assert not client.supplementary_extractor(
        html.replace("static.cambridge.org", "other.example"), ARTICLE
    )
