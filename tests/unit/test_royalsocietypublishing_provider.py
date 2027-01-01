from __future__ import annotations

import tempfile
from pathlib import Path
from unittest import mock

import pytest
from bs4 import BeautifulSoup

from paper_fetch.provider_catalog import PROVIDER_CATALOG
from paper_fetch.providers import (
    _royalsocietypublishing_html,
)
from paper_fetch.providers._pdf_common import PdfFetchFailure, PdfFetchResult
from paper_fetch.providers._registry import provider_bundle
from paper_fetch.providers.base import ProviderFailure
from paper_fetch.providers.browser_runtime import types as browser_types
from paper_fetch.providers.browser_runtime.types import BrowserWarmResult
from paper_fetch.providers.royalsocietypublishing import RoyalsocietypublishingClient
from paper_fetch.resolve.query import ResolvedQuery
from paper_fetch.tracing import trace_event
from paper_fetch.workflow import resolution
from tests.support._atypon_browser_workflow_provider_support import (
    AssetTransport,
    png_header,
)
from tests.support._browser_workflow_deps import install_browser_workflow_deps
from tests.support._paper_fetch_support import (
    FixtureProvider,
    fetch_paper_model,
    fulltext_pdf_bytes,
)
from tests.support.silverchair import build_html_payload
from tests.support.trace import trace_facts


def test_contour_integrals_retain_their_operator_and_subscript():
    """Constructed MathML and TeX distinguish closed paths from open ones."""
    from tests.support.verification.formula_fidelity import _latex_symbols, _mathml

    math = BeautifulSoup(
        "<math><msub><mo>∮</mo><mi>C</mi></msub><mi>x</mi></math>", "lxml"
    ).math
    expected = tuple(_mathml(math))
    assert expected == ("∮", "subscript", "C", "x")
    assert tuple(_latex_symbols(r"\oint_{C}x")) == expected
    assert tuple(_latex_symbols(r"\int_{C}x")) != expected
    assert tuple(_latex_symbols(r"\text{oint}_{C}x")) != expected
    assert tuple(_latex_symbols(r"\oint C x")) != expected


@pytest.mark.parametrize("root", ["article-body", "widget-ArticleFulltext"])
def test_statement_ends_before_the_parent_paragraph_in_its_container(root):
    """Constructed from adjacent statement and parent wrappers on the flat page."""
    html = f"""
    <div class="{root}">
      <h2 class="section-title" id="a">Results</h2>
      <h3 class="section-title" id="b">Model</h3><p>Setup.</p>
      <h4 class="formalstatement-title" id="c">Theorem</h4>
      <div>
        <div class="article-section-wrapper" id="c-content" data-section-parent-id="b">
          <div class="statement"><p>First.</p><p>Second.</p></div>
        </div>
        <div class="article-section-wrapper" id="d-content" data-section-parent-id="b">
          <p>Discussion.</p>
        </div>
      </div>
      <h4 class="formalstatement-title" id="e">Proof</h4>
      <div>
        <div class="article-section-wrapper" id="e-content" data-section-parent-id="b">
          <div class="statement"><p>Argument.</p></div>
        </div>
      </div>
      <h3 class="section-title" id="f">Limits</h3><p>Next.</p>
    </div>
    """
    result = _royalsocietypublishing_html.extract_markdown(
        html, "https://royalsocietypublishing.org/article"
    )
    assert [(s.heading, s.level, s.text) for s in result.body_sections] == [
        ("Results", 2, ""),
        ("Model", 3, "Setup."),
        ("Theorem", 4, "First.\n\nSecond."),
        ("", 3, "Discussion."),
        ("Proof", 4, "Argument."),
        ("Limits", 3, "Next."),
    ]
    top, model, theorem, tail, proof, peer = result.body_sections
    assert theorem.parent_id == proof.parent_id == model.section_id
    assert tail.continuation_of == model.section_id
    assert model.parent_id == tail.parent_id == peer.parent_id == top.section_id


@pytest.mark.parametrize("parent", ['data-section-parent-id="s"', ""])
def test_statement_parent_requires_a_source_relationship(parent):
    """Constructed pair with and without the wrapper's explicit parent ID."""
    from tests.support.verification.source_audit import audit_source

    html = f"""
    <div class="article-body">
      <h2 class="section-title" id="r">Results</h2>
      <h3 class="section-title" id="s">Model</h3>
      <p>{"The model compares independent observations. " * 27}</p>
      <h4 class="formalstatement-title" id="t">Claim</h4>
      <div>
        <div class="article-section-wrapper" id="t-content" {parent}>
          <div class="statement"><p>Statement.</p></div>
        </div>
        <div class="article-section-wrapper" {parent}>
          <p>Discussion.</p>
        </div>
      </div>
      <h4 id="u">Limits</h4><div><p>Ordinary paragraph.</p></div>
    </div>
    """
    meta = {"doi": "10.1098/rsos.123456", "title": "Study"}
    client = RoyalsocietypublishingClient(None, {})
    payload = build_html_payload(
        client, html, "https://royalsocietypublishing.org/article", meta
    )
    article = client.to_article_model(meta, payload)

    def issues():
        result = audit_source(payload.content, article)
        return {item["code"] for item in result["checks"]["issues"]}

    assert not issues()
    assert article.sections[-1].text == "Ordinary paragraph."
    if not parent:
        assert article.sections[-2].text == "Statement.\n\nDiscussion."
        assert not any(s.continuation_of for s in article.sections)
        return
    top, model, claim, tail, _ = article.sections
    assert tail.continuation_of == model.section_id
    claim.parent_id = top.section_id
    assert "section_owner_mismatch" in issues()
    claim.parent_id = model.section_id
    tail.continuation_of = claim.section_id
    assert "section_owner_mismatch" in issues()


@pytest.mark.parametrize("root", ["article-body", "widget-ArticleFulltext"])
def test_declaration_and_appendix_scopes_end_at_the_next_peer(root):
    """Constructed Silverchair boundaries for the article and fallback roots."""
    html = f"""
    <div class="{root}">
      <h2 class="section-title">Data accessibility</h2><p>Study methods.</p>
      <h2 class="dataavailabilitystatement-title">Data accessibility</h2>
      <div><p>Archive A.</p><p>Archive B.</p></div>
      <h2 class="backappendixgroup-title">Appendix</h2>
      <h3 class="appendix-title">A</h3><div><p>Panel A.</p></div>
      <h3 class="appendix-title">B</h3><div><p>Panel B.</p></div>
      <h2 class="section-title">Appendix</h2><p>Study results.</p>
      <h2 class="backsection-title">Data accessibility</h2><p>Archive C.</p>
    </div>
    """
    extraction = _royalsocietypublishing_html.extract_markdown(
        html, "https://royalsocietypublishing.org/article"
    )
    assert [(s.kind, s.heading, s.text) for s in extraction.body_sections] == [
        ("body", "Data accessibility", "Study methods."),
        ("data_availability", "Data accessibility", "Archive A.\n\nArchive B."),
        ("appendix", "Appendix", ""),
        ("appendix", "A", "Panel A."),
        ("appendix", "B", "Panel B."),
        ("body", "Appendix", "Study results."),
        ("data_availability", "Data accessibility", "Archive C."),
    ]
    assert [e.paragraphs for e in extraction.body_evidence] == [
        ("Study methods.",),
        ("Study results.",),
    ]


@pytest.mark.parametrize(
    "source_url",
    [
        "https://royalsocietypublishing.org/article/example?view=full#old",
        "",
        "file:///article.html",
    ],
)
def test_section_links_use_source_heading_ids_without_rewriting_other_links(source_url):
    html = """
    <div class="article-body">
      <h2 id="123" data-legacyid="s2">2 Methods</h2>
      <h3 data-legacyid="s3">No source ID</h3>
      <p><a href="#s2">Legacy section</a> <a href="#123">Current section</a>
      <a href="#s3">Unresolved section</a> <a href="#figure1">Figure</a>
      <a href="/article/other#s2">Another article</a>
      <a href="https://example.org/#s2">External</a></p>
      <figure id="figure1">Caption</figure>
    </div>
    """
    body = BeautifulSoup(html, "lxml").select_one(".article-body")
    _royalsocietypublishing_html._resolve_section_links(body, source_url)
    links = [a["href"] for a in body.select("a")]
    expected_sections = (
        ["https://royalsocietypublishing.org/article/example?view=full#123"] * 2
        if source_url.startswith("https:")
        else ["#s2", "#123"]
    )
    assert links == [
        *expected_sections,
        "#s3",
        "#figure1",
        "/article/other#s2",
        "https://example.org/#s2",
    ]


def _royal_article_html(
    *, doi: str, body_text: str | None = None, pdf_url: str | None = None
) -> bytes:
    repeated_body = body_text or (
        "Royal Society full text paragraph describing browser article content, "
        "methods, results, and discussion. " * 80
    )
    pdf_meta = (
        f'<meta name="citation_pdf_url" content="{pdf_url}" />' if pdf_url else ""
    )
    html = f"""
    <html>
      <head>
        <title>Royal Society Direct HTML Test</title>
        <meta name="citation_title" content="Royal Society Direct HTML Test" />
        <meta name="citation_doi" content="{doi}" />
        <meta name="citation_author" content="Alice Example" />
        <meta name="citation_abstract" content="This abstract describes a Royal Society article." />
        <meta name="citation_journal_title" content="Royal Society Open Science" />
        <meta name="citation_xml_url" content="https://royalsocietypublishing.org/article-xml/doi/{doi}/example" />
        <meta name="citation_reference" content="citation_title=Reference Title; citation_author=Smith A; citation_year=2020; citation_doi=10.1000/example;" />
        {pdf_meta}
      </head>
      <body>
        <div class="article-body">
          <span id="sr-fig-viewer-action" hidden>Open figure viewer</span>
          <h2 class="abstract-title">Abstract</h2>
          <p>This abstract describes a Royal Society article.</p>
          <h2 class="section-title">1 Introduction</h2>
          <p>{repeated_body}</p>
          <figure><figcaption>Figure 1. Direct HTML figure caption.</figcaption></figure>
          <table><tr><th>Metric</th><th>Value</th></tr><tr><td>alpha</td><td>1</td></tr></table>
          <h2 class="backreferences-title">References</h2>
          <div class="ref-list"><div class="ref"><div class="ref-content"><div class="citation-links">Google Scholar Crossref Search ADS</div></div></div></div>
        </div>
      </body>
    </html>
    """
    return html.encode("utf-8")


def test_reference_label_next_to_mixed_citation_stays_separate_from_prose():
    from paper_fetch.models.codec import article_from_payload
    from tests.support.verification.source_audit import audit_source

    doi = "10.1098/rsos.201188"
    url = "https://royalsocietypublishing.org/doi/10.1098/rsos.201188"
    page = BeautifulSoup(_royal_article_html(doi=doi), "lxml")
    page.figure.decompose()
    page.table.decompose()
    markup = """<span class="label title-label">7</span>
    <div class="citation mixed-citation"><span class="person-group">Lim A</span>.
    <div class="year">2012</div> <div class="article-title">Measurements</div>.
    <a href="https://doi.org/10.1000/example">doi:10.1000/example</a></div>"""
    page.select_one(".citation-links").insert_before(
        BeautifulSoup(markup, "html.parser")
    )
    client = RoyalsocietypublishingClient(AssetTransport({}), {})
    payload = build_html_payload(client, str(page), url, {"doi": doi})
    article = article_from_payload(
        client.to_article_model({"doi": doi}, payload).to_dict()
    )

    def problems():
        return {
            (issue["gate"], issue["code"])
            for issue in audit_source(payload.content, article)["checks"]["issues"]
        }

    assert not problems()
    (reference,) = article.references
    assert (reference.label, reference.year) == ("7", "2012")
    assert (
        article.to_ai_markdown(include_refs="all").count("7. Lim A. 2012 Measurements.")
        == 1
    )
    reference.label = "1"
    assert ("G4", "reference_target_mismatch") in problems()


def _runtime_config(tmpdir: str, doi: str) -> browser_types.BrowserRuntimeConfig:
    tmp = Path(tmpdir)
    return browser_types.BrowserRuntimeConfig(
        provider="royalsocietypublishing",
        doi=doi,
        artifact_dir=tmp / "artifacts",
        headless=True,
        user_agent="paper-fetch-test/1",
    )


def test_provider_bundle_round_trip() -> None:
    bundle = provider_bundle("royalsocietypublishing")
    assert bundle.catalog.name == "royalsocietypublishing"
    assert bundle.catalog.status_order == 11
    assert bundle.html_rules is not None
    assert bundle.html_rules.name == "royalsocietypublishing"
    assert set(bundle.catalog.sources) == {
        "royalsocietypublishing_html",
        "royalsocietypublishing_pdf",
    }


def test_provider_catalog_is_readable() -> None:
    assert PROVIDER_CATALOG["royalsocietypublishing"].name == "royalsocietypublishing"
    assert any(
        route.browser_required or route.browser_optional
        for route in PROVIDER_CATALOG["royalsocietypublishing"].routes
    )


def test_article_html_route_uses_browser_doi_candidate_without_xml_route() -> None:
    doi = "10.1098/rsta.2019.0558"
    doi_url = f"https://royalsocietypublishing.org/doi/{doi}"
    article_url = "https://royalsocietypublishing.org/rsta/article/378/2173/20190558/41050/example"
    fetch_html = mock.Mock(
        return_value=browser_types.BrowserFetchedHtml(
            source_url=doi_url,
            final_url=article_url,
            html=_royal_article_html(doi=doi).decode("utf-8"),
            response_status=200,
            response_headers={"content-type": "text/html; charset=utf-8"},
            title="Royal Society Direct HTML Test",
            summary="Royal Society summary",
            browser_context_seed={"browser_final_url": article_url},
        )
    )
    client = RoyalsocietypublishingClient(AssetTransport({}), {})

    with tempfile.TemporaryDirectory() as tmpdir:
        install_browser_workflow_deps(
            client,
            load_runtime_config=mock.Mock(return_value=_runtime_config(tmpdir, doi)),
            ensure_runtime_ready=mock.Mock(),
            fetch_html_with_browser=fetch_html,
            fetch_pdf_with_browser=mock.Mock(),
        )
        raw_payload = client.fetch_raw_fulltext(doi, {"doi": doi})
    article = client.to_article_model(
        raw_payload.content.merged_metadata or {}, raw_payload
    )

    assert raw_payload.content is not None
    assert raw_payload.content.route_kind == "html"
    assert raw_payload.content.source_url == article_url
    assert article.source == "royalsocietypublishing_html"
    assert trace_facts(
        trace_event("fulltext", "royalsocietypublishing_html", "ok")
    ) in trace_facts(raw_payload.trace)
    assert "Royal Society Direct HTML Test" in article.to_ai_markdown(
        include_refs="all"
    )
    assert "Open figure viewer" not in article.to_ai_markdown(include_refs="all")
    fetch_html.assert_called_once()
    html_candidates = list(fetch_html.call_args.args[0])
    assert html_candidates == [doi_url, f"https://doi.org/{doi}"]
    assert all("article-xml" not in candidate for candidate in html_candidates)


def test_article_html_fetch_result_downloads_figure_assets_and_rewrites_inline_links() -> (
    None
):
    """asset-download-contract: provider=royalsocietypublishing"""

    doi = "10.1098/rsos.150470"
    article_url = "https://royalsocietypublishing.org/rsos/article/2/10/150470/example"
    figure_page_url = (
        "https://royalsocietypublishing.org/view-large/figure/18113020/"
        "rsos150470f01.tif"
    )
    preview_url = (
        "https://trs.silverchair-cdn.com/trs/content_public/journal/rsos/"
        "m_rsos150470f01.png?Expires=1&Signature=preview"
    )
    figure_url = (
        "https://trs.silverchair-cdn.com/trs/content_public/journal/rsos/"
        "rsos150470f01.png?Expires=1&Signature=full+signature&Key-Pair-Id=test"
    )
    download_wrapper_url = (
        "https://trs.silverchair-cdn.com/DownloadFile/DownloadImage.aspx?"
        f"image={figure_url}&sec=18113020"
    )
    body_text = (
        "Royal Society body paragraph discusses the fossil record and introduces Figure 1 "
        "as the main visual evidence for the article. " * 80
    )
    html = (
        _royal_article_html(doi=doi, body_text=body_text)
        .decode("utf-8")
        .replace(
            "<figure><figcaption>Figure 1. Direct HTML figure caption.</figcaption></figure>",
            f"""
        <div class="fig-section" id="f1" data-id="f1">
          <div class="graphic-wrap">
            <a href="{figure_page_url}">
              <img src="{preview_url}" alt="Figure 1. Direct HTML figure caption." />
            </a>
            <div class="fig-orig">
              <a class="download-slide" href="{download_wrapper_url}">Download slide</a>
            </div>
          </div>
          <div class="fig-label">Figure 1.</div>
          <div class="fig-caption">Direct HTML figure caption.</div>
        </div>
        """,
        )
    )
    image_bytes = png_header(640, 480)
    client = RoyalsocietypublishingClient(AssetTransport({}), {})
    raw_payload = build_html_payload(client, html, article_url, {"doi": doi})
    shared_fetcher = mock.Mock(
        return_value={
            "status_code": 200,
            "headers": {"content-type": "image/png"},
            "body": image_bytes,
            "url": figure_url,
        }
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        mocked_builder = mock.Mock(return_value=shared_fetcher)
        install_browser_workflow_deps(
            client,
            load_runtime_config=mock.Mock(return_value=_runtime_config(tmpdir, doi)),
            ensure_runtime_ready=mock.Mock(),
            image_fetcher_factory=mocked_builder,
        )
        asset_result = client.download_related_assets(
            doi,
            {"doi": doi},
            raw_payload,
            Path(tmpdir),
            asset_profile="body",
        )
        article = client.to_article_model(
            {"doi": doi},
            raw_payload,
            downloaded_assets=asset_result["assets"],
            asset_failures=asset_result["asset_failures"],
        )
        markdown = article.to_ai_markdown(asset_profile="body", max_tokens="full_text")
        downloaded_asset = asset_result["assets"][0]
        saved_path = Path(downloaded_asset["path"])

        assert saved_path.is_file()
        assert saved_path.read_bytes() == image_bytes
        assert downloaded_asset["downloaded_bytes"] == len(image_bytes)
        assert downloaded_asset["kind"] == "figure"
        assert downloaded_asset["path"] in markdown
        assert "![Figure 1](" in markdown
        assert figure_url not in markdown
        assert downloaded_asset["download_url"] == figure_url
        (published,) = (item for item in article.assets if item.kind == "figure")
        assert published.download_url == figure_url.split("&Signature=")[0]
        assert published.preview_url == preview_url.split("&Signature=")[0]
        exported = article.to_json()
        assert "Signature=" not in exported and "Key-Pair-Id=" not in exported
        assert markdown.index("Figure 1 as the main visual evidence") < markdown.index(
            "![Figure 1]("
        )
        assert asset_result["asset_failures"] == []
    mocked_builder.assert_called_once()
    shared_fetcher.assert_called_once()
    assert shared_fetcher.call_args.args[0] == figure_url


def test_royal_download_image_wrapper_rejects_non_silverchair_nested_host() -> None:
    preview_url = "https://trs.silverchair-cdn.com/path/m_examplef01.png"
    html = f"""
    <html><body><div class="article-body">
      <div class="fig fig-section" data-id="EXAMPLEF1">
        <div class="fig-label">Figure 1</div>
        <div class="graphic-wrap">
          <img src="{preview_url}" alt="Safe preview" />
          <a class="download-slide"
             href="https://trs.silverchair-cdn.com/DownloadFile/DownloadImage.aspx?image=https://attacker.test/examplef01.png?Expires=1&Signature=bad&Key-Pair-Id=bad">
            Download slide
          </a>
        </div>
        <div class="fig-caption">Safe preview</div>
      </div>
    </div></body></html>
    """

    extraction = _royalsocietypublishing_html.extract_markdown(
        html,
        "https://royalsocietypublishing.org/doi/10.1098/example",
    )

    assert len(extraction.extracted_assets) == 1
    asset = extraction.extracted_assets[0]
    assert asset["url"] == preview_url
    assert asset["preview_url"] == preview_url
    assert "full_size_url" not in asset


def test_royal_figure_asset_uses_viewer_only_when_direct_original_is_missing() -> None:
    doi = "10.1098/rsos.150470"
    article_url = "https://royalsocietypublishing.org/rsos/article/example"
    figure_page_url = (
        "https://royalsocietypublishing.org/view-large/figure/18113020/"
        "rsos150470f01.tif"
    )
    preview_url = (
        "https://trs.silverchair-cdn.com/trs/content_public/journal/rsos/"
        "m_rsos150470f01.png?Expires=1&Signature=preview"
    )
    full_size_url = (
        "https://trs.silverchair-cdn.com/trs/content_public/journal/rsos/"
        "rsos150470f01.png?Expires=2&Signature=fresh&Key-Pair-Id=test"
    )
    body_text = "Royal Society figure-page fallback body text. " * 120
    html = (
        _royal_article_html(doi=doi, body_text=body_text)
        .decode("utf-8")
        .replace(
            "<figure><figcaption>Figure 1. Direct HTML figure caption.</figcaption></figure>",
            f"""
        <div class="fig-section" data-id="RSOS150470F1">
          <div class="graphic-wrap">
            <a href="{figure_page_url}">
              <img src="{preview_url}" alt="Figure 1. Fallback caption." />
            </a>
          </div>
          <div class="fig-label">Figure 1.</div>
          <div class="fig-caption">Fallback caption.</div>
        </div>
        """,
        )
    )
    client = RoyalsocietypublishingClient(AssetTransport({}), {})
    raw_payload = build_html_payload(client, html, article_url, {"doi": doi})
    image_bytes = png_header(1200, 800)
    shared_fetcher = mock.Mock(
        return_value={
            "status_code": 200,
            "headers": {"content-type": "image/png"},
            "body": image_bytes,
            "url": full_size_url,
        }
    )
    figure_page_fetch = mock.Mock(
        return_value=browser_types.BrowserFetchedHtml(
            source_url=figure_page_url,
            final_url=figure_page_url,
            html=(
                "<html><body>"
                f'<figure><img class="content-image" src="{full_size_url}" /></figure>'
                "</body></html>"
            ),
            response_status=200,
            response_headers={"content-type": "text/html"},
            title="Figure 1",
            summary="Full-size Royal Society figure",
            browser_context_seed={},
        )
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        install_browser_workflow_deps(
            client,
            load_runtime_config=mock.Mock(return_value=_runtime_config(tmpdir, doi)),
            ensure_runtime_ready=mock.Mock(),
            fetch_html_with_browser=figure_page_fetch,
            image_fetcher_factory=mock.Mock(return_value=shared_fetcher),
        )
        result = client.download_related_assets(
            doi,
            {"doi": doi},
            raw_payload,
            Path(tmpdir),
            asset_profile="body",
        )

    figure_page_fetch.assert_called_once()
    assert figure_page_fetch.call_args.args[0] == [figure_page_url]
    readiness = figure_page_fetch.call_args.kwargs["readiness"]
    assert readiness.wait_for_article_body is False
    assert readiness.selector == "img.content-image[src], img.content-image[data-src]"
    assert figure_page_fetch.call_args.kwargs["wait_seconds"] == 2
    assert figure_page_fetch.call_args.kwargs["options"].reuse_runtime_page is True
    shared_fetcher.assert_called_once()
    assert shared_fetcher.call_args.args[0] == full_size_url
    assert result["asset_failures"] == []
    assert result["assets"][0]["download_tier"] == "full_size"


def test_distinct_figures_reusing_a_rendition_keep_source_identity_and_inline_captions():
    source = "https://royalsocietypublishing.org/article"
    common = '<div class="graphic-wrap"><a href="/view-large/figure/shared.tif"><img src="/shared.png"></a></div>'
    html = (
        '<div class="article-body"><p>'
        + "Scientific evidence corroborates this measurement. " * 30
        + "</p>"
    )
    for key in ("first", "second"):
        html += (
            f'<div class="fig-section" data-id="{key}"><figure>{common}'
            '<div class="fig-label">Figure 1</div><figcaption class="fig-caption">Repeated caption.</figcaption></figure></div>'
            f'<div class="fig-modal" id="{key}"><figure><figcaption class="fig-caption">Repeated caption.</figcaption><p>Panel note for {key}.</p></figure></div>'
        )
    result = _royalsocietypublishing_html.extract_markdown(html + "</div>", source)
    assert [a["anchor_key"] for a in result.extracted_assets] == ["first", "second"]
    assert all(
        a["url"] == source.replace("/article", "/shared.png")
        for a in result.extracted_assets
    )
    assert all(
        a["figure_page_url"].endswith("/view-large/figure/shared.tif")
        for a in result.extracted_assets
    )
    assert result.markdown_text.count("Repeated caption.") == 2
    assert (
        result.markdown_text.count("](https://royalsocietypublishing.org/shared.png)")
        == 2
    )
    for key in ("first", "second"):
        assert result.markdown_text.count(f"Panel note for {key}.") == 1
    files = '<div class="widget-ArticleDataSupplements"><h2 class="supplementary-data-section-title">Supplementary data</h2><div class="dataSuppLink"><a href="/shared.zip">A</a><a href="/shared.zip">B</a></div></div>'
    result = _royalsocietypublishing_html.extract_markdown(
        html + files + "</div>", source, asset_profile="all"
    )
    attachments = [a for a in result.extracted_assets if a["kind"] == "supplementary"]
    assert [a["heading"] for a in attachments] == ["A", "B"]
    assert [a["source_href"] for a in attachments] == ["/shared.zip"] * 2
    assert attachments[0]["anchor_key"] != attachments[1]["anchor_key"]


def test_pdf_fallback_uses_citation_pdf_url_after_html_is_not_fulltext() -> None:
    doi = "10.1098/rsta.2020.0108"
    pdf_url = "https://royalsocietypublishing.org/rsta/article-pdf/doi/10.1098/rsta.2020.0108/example.pdf"
    watermark_url = (
        "https://watermark02.silverchair.com/rsta.2020.0108.pdf?token=%2A%2A%2A"
    )
    fetch_html = mock.Mock(
        side_effect=browser_types.BrowserRuntimeFailure(
            "forced_stop",
            "HTML route did not expose full text.",
            browser_context_seed={
                "browser_final_url": f"https://royalsocietypublishing.org/doi/{doi}"
            },
        )
    )
    fetch_pdf = mock.Mock(
        return_value=PdfFetchResult(
            source_url=pdf_url,
            final_url=watermark_url,
            pdf_bytes=fulltext_pdf_bytes(),
            markdown_text="# Royal Society PDF\n\n## Results\n\n"
            + ("Body text " * 120),
            suggested_filename="rsta.2020.0108.pdf",
        )
    )
    warm = mock.Mock(
        return_value=BrowserWarmResult(
            seed={
                "browser_cookies": [{"name": "__cf_bm", "value": "seed"}],
                "browser_user_agent": "Mozilla/5.0",
                "browser_final_url": f"https://royalsocietypublishing.org/doi/{doi}",
            },
            changed=True,
            accepted=True,
        )
    )
    metadata = {
        "doi": doi,
        "raw_meta": {"citation_pdf_url": [pdf_url]},
    }
    client = RoyalsocietypublishingClient(AssetTransport({}), {})

    with tempfile.TemporaryDirectory() as tmpdir:
        install_browser_workflow_deps(
            client,
            load_runtime_config=mock.Mock(return_value=_runtime_config(tmpdir, doi)),
            ensure_runtime_ready=mock.Mock(),
            fetch_html_with_browser=fetch_html,
            warm_browser_context=warm,
            fetch_pdf_with_browser=fetch_pdf,
        )
        raw_payload = client.fetch_raw_fulltext(doi, metadata)
    article = client.to_article_model(
        raw_payload.content.merged_metadata or {}, raw_payload
    )

    assert raw_payload.content is not None
    assert raw_payload.content.route_kind == "pdf_fallback"
    assert raw_payload.content.content_type == "application/pdf"
    assert raw_payload.content.body.startswith(
        b"%PDF-"
    )  # pdf magic bytes route_contract coverage
    assert article.source == "royalsocietypublishing_pdf"
    trail = raw_payload.trace
    assert trace_facts(
        trace_event("fulltext", "royalsocietypublishing_html", "fail")
    ) in trace_facts(trail)
    assert trace_facts(
        trace_event("fulltext", "royalsocietypublishing_pdf_fallback", "ok")
    ) in trace_facts(trail)
    fetch_pdf.assert_called_once()
    assert list(fetch_pdf.call_args.args[0])[:2] == [
        pdf_url,
        f"https://royalsocietypublishing.org/doi/pdf/{doi}",
    ]


def test_pdf_fallback_rejects_html_wrapper_and_text_html_content(
    monkeypatch,
) -> None:
    doi = "10.1098/rsta.2020.0108"
    client = RoyalsocietypublishingClient(AssetTransport({}), {})

    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setattr(
            "paper_fetch.providers.browser_workflow.pdf_fallback.fetch_seeded_browser_pdf_payload",
            mock.Mock(
                side_effect=PdfFetchFailure(
                    "downloaded_file_not_pdf",
                    "Royal Society Publishing PDF fallback candidate returned an HTML wrapper or other non-PDF content.",
                )
            ),
        )
        install_browser_workflow_deps(
            client,
            load_runtime_config=mock.Mock(return_value=_runtime_config(tmpdir, doi)),
            ensure_runtime_ready=mock.Mock(),
            fetch_html_with_browser=mock.Mock(
                side_effect=browser_types.BrowserRuntimeFailure(
                    "forced_stop",
                    "HTML route did not expose full text.",
                )
            ),
        )
        with pytest.raises(ProviderFailure) as exc_info:
            client.fetch_raw_fulltext(doi, {"doi": doi})

    message = exc_info.value.message.lower()
    assert "html wrapper" in message or "non-pdf" in message


def test_metadata_only_route_contract_is_service_fallback_after_provider_failure(
    tmp_path, monkeypatch
) -> None:
    # Mechanism evidence: real provider + service, injected HTML/PDF failures.
    # No original Royal Society rejection response is claimed by this test.
    doi = "10.1098/rsta.2020.0108"
    landing = f"https://royalsocietypublishing.org/doi/{doi}"
    client = RoyalsocietypublishingClient(AssetTransport({}), {})
    html = mock.Mock(
        side_effect=browser_types.BrowserRuntimeFailure(
            "forced_stop", "HTML route did not expose full text."
        )
    )
    pdf = mock.Mock(
        side_effect=PdfFetchFailure(
            "downloaded_file_not_pdf",
            "Royal Society PDF candidate returned an HTML wrapper.",
        )
    )
    monkeypatch.setattr(
        "paper_fetch.providers.browser_workflow.pdf_fallback.fetch_seeded_browser_pdf_payload",
        pdf,
    )
    install_browser_workflow_deps(
        client,
        load_runtime_config=mock.Mock(return_value=_runtime_config(str(tmp_path), doi)),
        ensure_runtime_ready=mock.Mock(),
        fetch_html_with_browser=html,
    )
    monkeypatch.setattr(
        resolution,
        "resolve_paper",
        lambda *args, **kwargs: ResolvedQuery(
            query=doi,
            query_kind="doi",
            doi=doi,
            landing_url=landing,
            provider_hint="royalsocietypublishing",
            confidence=1.0,
        ),
    )
    metadata = {
        "doi": doi,
        "title": "Royal Society fallback evidence",
        "landing_page_url": landing,
        "authors": [],
        "references": [],
        "fulltext_links": [],
    }
    failure = []
    original_fetch = client.fetch_raw_fulltext

    def capture_failure(*args, **kwargs):
        try:
            return original_fetch(*args, **kwargs)
        except ProviderFailure as exc:
            failure.append(exc)
            raise

    monkeypatch.setattr(client, "fetch_raw_fulltext", capture_failure)
    article = fetch_paper_model(
        doi,
        allow_downloads=False,
        clients={
            "royalsocietypublishing": client,
            "crossref": FixtureProvider(metadata=metadata),
        },
    )
    html.assert_called_once()
    pdf.assert_called_once()
    assert len(failure) == 1
    assert failure[0].code == "no_result"
    assert any(event.code == "forced_stop" for event in failure[0].trace)
    assert "HTML wrapper" in failure[0].message
    assert article.source == "crossref_meta"
    assert article.quality.content_kind == "metadata_only"
    assert article.quality.has_fulltext is False
    assert trace_facts(
        trace_event("fulltext", "royalsocietypublishing", "fail")
    ) in trace_facts(article.trace)
    assert trace_facts(trace_event("fallback", "metadata_only", "info")) in trace_facts(
        article.trace
    )


def test_scoped_sections_keep_prose_and_neighbouring_bibliography_notes():
    from paper_fetch.extraction.html.signals import HtmlExtractionFailure

    client = RoyalsocietypublishingClient(AssetTransport({}), {})
    source = "https://royalsocietypublishing.org/article"
    prefix = (
        '<div class="article-body"><span id="sr-fig-viewer-action">Open figure viewer</span>'
        '<h2 class="abstract-title" lang="en">Abstract</h2><p>Common text.</p>'
        '<h2 class="abstract-title" lang="fr">Résumé</h2><p>Common text.</p>'
    )
    research = (
        "<h2>Permissions</h2><p>Open figure viewer</p><p>Common text.</p><div><p>"
        + "This is substantive research on references and metrics. " * 20
        + "</p></div>"
    )
    body = (
        '<section id="parent"><h2>Repeated</h2><p>Parent text.</p>'
        "<section><h3>Repeated</h3><blockquote>Source quotation.</blockquote></section>"
        '<p>Parent text.</p></section><h2 class="backreferences-title">References</h2>'
        '<div class="ref-list"><p>Note from authors.</p><div class="ref"><div class="ref-content">'
        '<a href="/prior">Download citation</a><div class="citation-links">Google Scholar</div></div>'
        "<p>Explanation from authors.</p></div></div></div>"
    )
    model_md, payload = client.extract_markdown(
        prefix + research + body, source, metadata={}
    )
    assert model_md.count("Open figure viewer") == 1
    assert model_md.count("Common text.") == 3
    assert (
        model_md.index("Parent text.")
        < model_md.index("Source quotation.")
        < model_md.rindex("Parent text.")
    )
    assert model_md.index("Note from authors.") < model_md.index(
        "Explanation from authors."
    )
    assert [s.language for s in payload["abstract_sections"]] == ["en", "fr"]
    assert (
        "[Download citation](https://royalsocietypublishing.org/prior)"
        in payload["references"][0]["raw"]
    )
    assert "Google Scholar" not in payload["references"][0]["raw"]
    preview = (
        prefix
        + '<h2 class="backsection-title">Funding</h2><p>'
        + "Known funding details. " * 80
        + "</p></div>"
    )
    with pytest.raises(HtmlExtractionFailure) as rejected:
        client.extract_markdown(preview, source, metadata={})
    assert rejected.value.partial_extraction
    assert "Known funding details." in rejected.value.partial_extraction[0]
