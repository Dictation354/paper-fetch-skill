from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from unittest import mock

import pytest

from paper_fetch import publisher_identity
from paper_fetch.extraction.html.signals import (
    HtmlExtractionFailure,
    detect_html_access_signals,
)
from paper_fetch.provider_catalog import (
    PROVIDER_CATALOG,
    SOURCE_PROVIDER_MAP,
    default_asset_profile_for_provider,
    provider_base_domains,
    provider_html_path_templates,
    provider_pdf_path_templates,
)
from paper_fetch.providers import _iop_html
from paper_fetch.providers._registry import provider_bundle
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.iop import IopClient
from paper_fetch.quality.html_availability import assess_html_fulltext_availability
from paper_fetch.runtime import RuntimeContext
from paper_fetch.tracing import trace_event
from tests.support.iop_provider import (
    _FakeIopSupplementaryIndexFetcher,
    _iop_supplementary_test_deps,
)

IOP_SAMPLE_DOI = "10.1088/1748-9326/ab7d02"
IOP_SAMPLE_LANDING = f"https://iopscience.iop.org/article/{IOP_SAMPLE_DOI}"
IOP_SAMPLE_TITLE = (
    "Quantifying the role of internal variability in the temperature we expect "
    "to observe in the coming decades"
)
IOP_CURRENT_SUPPLEMENTARY_DOI = "10.1088/2752-5295/ae2d89"
IOP_CURRENT_SUPPLEMENTARY_LANDING = (
    f"https://iopscience.iop.org/article/{IOP_CURRENT_SUPPLEMENTARY_DOI}"
)
IOP_TEST_SIGNED_SUPPLEMENTARY_URL = (
    "https://iop-supplements.example.test/path/erclae2d89supp1.docx"
    "?X-Amz-Signature=test"
)


def _iop_article_html() -> str:
    body = " ".join(
        [
            "Internal climate variability can shift observed decadal temperature "
            "trends while forced warming remains detectable across model ensembles."
        ]
        * 50
    )
    return f"""
<html>
  <head>
    <title>{IOP_SAMPLE_TITLE}</title>
    <meta name="citation_title" content="{IOP_SAMPLE_TITLE}" />
    <meta name="citation_author" content="Ada Example" />
    <meta name="citation_pdf_url" content="/article/{IOP_SAMPLE_DOI}/pdf" />
    <meta name="citation_reference" content="citation_journal_title=Example Journal; citation_title=Example meta reference; citation_author=Smith A; citation_publication_date=2020; citation_doi=10.1234/example;" />
  </head>
  <body>
    <header class="iopscience-nav">IOPscience navigation Download PDF</header>
    <main>
      <article id="article">
        <h1>{IOP_SAMPLE_TITLE}</h1>
        <section id="abstracts">
          <section role="doc-abstract">
            <h2>Abstract</h2>
            <p>This article quantifies how internal variability changes the temperature we expect to observe over the coming decades.</p>
          </section>
        </section>
        <section property="articleBody">
          <h2 class="header-anchor">1. Introduction</h2>
          <p>{body}</p>
          <figure>
            <img src="/article/figure/example.png" alt="Figure 1" />
            <figcaption><p>Figure 1. Example IOP figure caption.</p>
            <p class="mb-05 print-hide">Download figure:</p>
            <span class="btn-multi-block print-hide"><a class="fig-dwnld-std-img" href="/f1_lr.jpg">Standard image</a>
            <a class="fig-dwnld-hi-img" href="/f1_hr.jpg">High-resolution image</a></span></figcaption>
          </figure>
          <h2 class="header-anchor">2. Results</h2>
          <p>{body}</p>
          <p>Supplementary table 1 is available at stacks.iop.org/ERL/15/054014/mmedia.</p>
          <section data-title="References">
            <h2>References</h2>
            <ol>
              <li>Smith A 2020 Example reference Environmental Research Letters 15 012001.</li>
            </ol>
          </section>
        </section>
      </article>
    </main>
    <aside class="article-metrics">Article metrics Export citation</aside>
  </body>
</html>
"""


def _iop_loaded_article_with_residual_challenge_html() -> str:
    body = " ".join(
        [
            "Observed warming remains detectable while internal variability shifts "
            "the exact decadal sequence of temperatures in model ensembles."
        ]
        * 45
    )
    return f"""
<html>
  <head>
    <title>{IOP_SAMPLE_TITLE}</title>
    <meta name="citation_title" content="{IOP_SAMPLE_TITLE}" />
    <meta name="citation_author" content="Ada Example" />
    <meta name="citation_pdf_url" content="/article/{IOP_SAMPLE_DOI}/pdf" />
    <meta name="citation_reference" content="citation_journal_title=Example Journal; citation_title=Example meta reference; citation_author=Smith A; citation_publication_date=2020; citation_doi=10.1234/example;" />
  </head>
  <body>
    <div class="challenge-residue">
      Radware Bot Manager validate.perfdrive.com confirm you are a human
    </div>
    <main>
      <article>
        <h1>{IOP_SAMPLE_TITLE}</h1>
        <div class="article-content">
          <div class="article-abstract">
            <h2 id="artAbst">Abstract</h2>
            <div class="article-text" itemprop="description">
              <p>This article quantifies the role of internal variability.</p>
            </div>
          </div>
          <p><small>Export citation and abstract</small></p>
          <div itemprop="articleBody" class="wd-jnl-art-full-text article-text">
            <h2 class="header-anchor">1. Introduction</h2>
            <p>{body}</p>
            <h2 class="header-anchor">2. Results</h2>
            <p>{body}</p>
          </div>
        </div>
      </article>
    </main>
  </body>
</html>
"""


def _iop_supplementary_article_html() -> str:
    return f"""
    <html>
      <body>
        <article>
          <figure>
            <img src="https://content.cld.iop.org/example/f1_online.jpg" alt="Figure 1" />
            <figcaption>Figure 1. A body figure.</figcaption>
            <a href="https://content.cld.iop.org/example/f1_lr.jpg">Standard image</a>
            <a href="https://content.cld.iop.org/example/f1_hr.jpg">High-resolution image</a>
          </figure>
        </article>
        <div>
          <a href="/article/{IOP_CURRENT_SUPPLEMENTARY_DOI}/data">
            <h2 id="supplDataLink">Supplementary data</h2>
          </a>
        </div>
        <footer>
          <a href="https://iopscience.iop.org/wechat-qr-code.png">Supplementary QR image</a>
        </footer>
      </body>
    </html>
    """


def _iop_supplementary_data_html(
    doi: str = IOP_CURRENT_SUPPLEMENTARY_DOI,
) -> str:
    return f"""
    <html>
      <head>
        <title>Supplementary data for: Example IOP article - IOPscience</title>
        <meta name="citation_doi" content="{doi}" />
        <link rel="canonical" href="https://iopscience.iop.org/article/{doi}" />
      </head>
      <body>
        <div id="supplementarydata" data-content-move-source="supplementarydata">
          <div>
            <a
              id="SM0001"
              href="{IOP_TEST_SIGNED_SUPPLEMENTARY_URL}"
            >Supplementary data</a>
            <div>(3.4 MB DOCX)</div>
          </div>
          <div>
            <a id="SM0002" href="/attachments/table-s1.xlsx">Table S1</a>
            <span>(18 KB XLSX)</span>
          </div>
          <a href="/attachments/not-numbered.zip">Supplementary unnumbered link</a>
        </div>
        <footer>
          <a href="/wechat-qr-code.png">Supplementary QR image</a>
        </footer>
      </body>
    </html>
    """


def _iop_html_raw_payload(
    html: str,
    *,
    doi: str = IOP_CURRENT_SUPPLEMENTARY_DOI,
) -> RawFulltextPayload:
    source_url = f"https://iopscience.iop.org/article/{doi}"
    body = html.encode("utf-8")
    return RawFulltextPayload(
        provider="iop",
        content=ProviderContent(
            route_kind="html",
            source_url=source_url,
            content_type="text/html",
            body=body,
            markdown_text="# Example IOP article\n",
            browser_context_seed={
                "browser_user_agent": "UnitTestAgent/1.0",
                "browser_final_url": source_url,
                "browser_cookies": [
                    {
                        "name": "iop-session",
                        "value": "test",
                        "domain": ".iopscience.iop.org",
                        "path": "/",
                    }
                ],
            },
        ),
    )


def test_iop_provider_bundle_declares_routing_sources_and_browser_runtime() -> None:
    bundle = provider_bundle("iop")
    catalog = PROVIDER_CATALOG["iop"]

    assert bundle.catalog == catalog
    assert catalog.domains == ("iopscience.iop.org",)
    assert catalog.doi_prefixes == ("10.1088/",)
    assert provider_base_domains("iop") == ("iopscience.iop.org",)
    assert provider_html_path_templates("iop") == ("/article/{doi}",)
    assert provider_pdf_path_templates("iop") == ("/article/{doi}/pdf",)
    assert any(route.requires_playwright for route in catalog.routes)
    assert any(
        route.browser_required or route.browser_optional for route in catalog.routes
    )
    assert default_asset_profile_for_provider("iop") == "body"
    assert SOURCE_PROVIDER_MAP["iop_html"] == "iop"
    assert SOURCE_PROVIDER_MAP["iop_pdf"] == "iop"
    assert bundle.catalog.sources == ("iop_html", "iop_pdf")
    assert bundle.html_rules is not None
    assert bundle.html_rules.availability.text_marker_signal_set is not None


def test_iop_provider_identity_matches_domain_publisher_and_doi() -> None:
    assert publisher_identity.infer_provider_from_url(IOP_SAMPLE_LANDING) == "iop"
    assert publisher_identity.infer_provider_from_doi(IOP_SAMPLE_DOI) == "iop"
    assert publisher_identity.infer_provider_from_publisher("IOP Publishing") == "iop"
    assert (
        publisher_identity.infer_provider_from_publisher(
            "Institute of Physics Publishing"
        )
        == "iop"
    )


def test_iop_candidates_cover_article_html_pdf_fallback_and_doi_org() -> None:
    # route-contract: article_html iop_html pdf_fallback iop_pdf 10.1088_1748-9326_ab7d02
    client = IopClient(None, {})
    metadata = {
        "doi": IOP_SAMPLE_DOI,
        "landing_page_url": IOP_SAMPLE_LANDING,
        "fulltext_links": [
            {
                "url": f"https://iopscience.iop.org/article/{IOP_SAMPLE_DOI}/pdf",
                "content_type": "application/pdf",
            }
        ],
    }

    html_candidates = client.html_candidates(IOP_SAMPLE_DOI, metadata)
    pdf_candidates = client.pdf_candidates(IOP_SAMPLE_DOI, metadata)

    assert html_candidates[0] == IOP_SAMPLE_LANDING
    assert f"https://doi.org/{IOP_SAMPLE_DOI}" in html_candidates
    assert f"{IOP_SAMPLE_LANDING}/pdf" in pdf_candidates
    assert pdf_candidates.count(f"{IOP_SAMPLE_LANDING}/pdf") == 1


def test_iop_rejects_radware_hcaptcha_html_challenge() -> None:
    challenge_html = """
    <html><head><title>Radware Bot Manager Captcha</title></head>
    <body>
      We apologize for the inconvenience. Please confirm you are a human.
      <div class="h-captcha" data-sitekey="example"></div>
      validate.perfdrive.com
    </body></html>
    """

    signals = detect_html_access_signals(
        "Radware Bot Manager Captcha",
        challenge_html,
        200,
    )
    assert signals == ["cloudflare_challenge"]

    diagnostics = assess_html_fulltext_availability(
        "",
        {"doi": IOP_SAMPLE_DOI},
        provider="iop",
        html_text=challenge_html,
        title="Radware Bot Manager Captcha",
        final_url=IOP_SAMPLE_LANDING,
        response_status=200,
    )
    assert diagnostics.accepted is False
    assert "iop_radware_challenge" in diagnostics.blocking_fallback_signals
    assert "iop_captcha_challenge" in diagnostics.blocking_fallback_signals


def test_iop_accepts_loaded_article_body_with_residual_challenge_scripts() -> None:
    html = _iop_loaded_article_with_residual_challenge_html()

    diagnostics = assess_html_fulltext_availability(
        "",
        {"doi": IOP_SAMPLE_DOI, "title": IOP_SAMPLE_TITLE},
        provider="iop",
        html_text=html,
        title=IOP_SAMPLE_TITLE,
        final_url=IOP_SAMPLE_LANDING,
        response_status=200,
    )

    assert diagnostics.accepted is True
    assert "cloudflare_challenge" not in diagnostics.hard_negative_signals
    assert "iop_radware_challenge" not in diagnostics.blocking_fallback_signals
    assert "iop_captcha_challenge" not in diagnostics.blocking_fallback_signals
    assert (
        "residual_challenge_outside_body_ignored" in diagnostics.soft_positive_signals
    )

    markdown, extraction = IopClient(None, {}).extract_markdown(
        html,
        IOP_SAMPLE_LANDING,
        metadata={"doi": IOP_SAMPLE_DOI, "title": IOP_SAMPLE_TITLE},
    )

    assert "## Abstract" in markdown
    assert "## 1. Introduction" in markdown
    assert "Radware Bot Manager" not in markdown
    assert "validate.perfdrive.com" not in markdown
    assert "## References" in markdown
    assert "Example meta reference" in markdown
    assert "Export citation" not in str(extraction.get("abstract_text"))
    assert extraction["references"][0]["raw"].startswith("Smith A 2020")
    assert extraction["availability_diagnostics"]["accepted"] is True


def test_iop_extract_markdown_preserves_article_sections_figure_and_references() -> (
    None
):
    markdown, extraction = IopClient(None, {}).extract_markdown(
        _iop_article_html(),
        IOP_SAMPLE_LANDING,
        metadata={"doi": IOP_SAMPLE_DOI, "title": IOP_SAMPLE_TITLE},
    )

    assert f"# {IOP_SAMPLE_TITLE}" in markdown
    assert "## Abstract" in markdown
    assert "## 1. Introduction" in markdown
    assert "**Figure 1.** Example IOP figure caption." in markdown
    assert (
        extraction["extracted_assets"][0]["full_size_url"]
        == "https://iopscience.iop.org/f1_hr.jpg"
    )
    assert "**Figure 1.** **Figure 1.**" not in markdown
    assert "Download figure:" not in markdown
    assert "## References" in markdown
    assert extraction["extracted_authors"] == ["Ada Example"]
    assert extraction["references"][0]["raw"].startswith("Smith A 2020")
    assert extraction["pdf_candidates"] == [f"{IOP_SAMPLE_LANDING}/pdf"]
    assert "Download PDF" not in markdown
    assert "Article metrics" not in markdown
    assert "Export citation" not in markdown

    # markdown-review: purpose=structure doi=10.1088/1748-9326/ab7d02
    assert "## Abstract" in markdown
    assert "Download PDF" not in markdown

    # markdown-review: purpose=figure doi=10.1088/1748-9326/ab7d02
    assert "Figure 1" in markdown
    assert "Article metrics" not in markdown

    # markdown-review: purpose=references doi=10.1088/1748-9326/ab7d02
    assert "## References" in markdown
    assert "Export citation" not in markdown

    # markdown-review: purpose=supplementary doi=10.1088/1748-9326/ab7d02
    assert "stacks.iop.org/ERL/15/054014/mmedia" in markdown
    assert "Download PDF" not in markdown


def test_iop_source_objects_controls_and_parent_continuations_survive_assembly():
    from paper_fetch.models.codec import article_from_payload

    text = "In this model permissions and article metrics vary independently between observations. "
    repeated = "Article metrics were recorded."
    html = f"""<article id="article"><section role="doc-abstract" lang="en"><h2>Abstract</h2>
    <p>Export citation and abstract describes the command we studied.</p></section>
    <section role="doc-abstract" lang="fr"><h2>Résumé</h2><p>Second abstract.</p></section>
    <section itemprop="articleBody"><section id="parent"><h2>Permissions</h2>
    <div><p>{repeated}</p><p>{text * 3}</p></div><section><h3>Permissions</h3>
    <ul><li>Download PDF in a controlled trial.</li></ul></section>
    <p>{repeated}</p><section data-title="Appendix"><h3>Appendix</h3>
    <figure id="one"><img src="/shared.jpg"><figcaption><p>Figure A.1. Shared observation.</p>
    <p class="mb-05 print-hide">Download figure:</p><span class="btn-multi-block print-hide">
    <a class="fig-dwnld-std-img" href="/rendition">Standard image</a><em>Retained adjacent note.</em></span>
    </figcaption></figure></section><figure id="two"><img src="/shared.jpg">
    <figcaption>Figure 2. Download figure: Standard image High-resolution image was the prompt.</figcaption>
    </figure></section><section data-title="References"><h2>References</h2><ol>
    <li><a href="/paper">Article metrics</a> 2017<span class="reference-links">Google Scholar</span></li>
    </ol><p>Reference corpus note.</p></section></section></article>"""
    client = IopClient(None, {})
    markdown, data = client.extract_markdown(html, IOP_SAMPLE_LANDING, metadata={})
    payload = _iop_html_raw_payload(html, doi=IOP_SAMPLE_DOI)
    payload.content = replace(
        payload.content,
        markdown_text=markdown,
        extracted_assets=data["extracted_assets"],
        diagnostics={
            "extraction": data,
            "availability_diagnostics": data["availability_diagnostics"],
        },
    )
    article = client.to_article_model(
        {"doi": IOP_SAMPLE_DOI},
        payload,
        context=RuntimeContext(env={}, asset_profile="all"),
    )
    rendered = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert rendered == article_from_payload(article.to_dict()).to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert [s.language for s in article.sections if s.kind == "abstract"] == [
        "en",
        "fr",
    ]
    assert "Export citation and abstract describes the command we studied." in rendered
    assert rendered.count(repeated) == 2
    assert (
        rendered.index(repeated)
        < rendered.index("### Permissions")
        < rendered.rindex(repeated)
    )
    assert "Download PDF in a controlled trial." in rendered
    assert rendered.count("https://iopscience.iop.org/shared.jpg") == 2
    assert [
        (a.anchor_key, a.render_state) for a in article.assets if a.kind == "figure"
    ] == [("#one:image-1", "inline"), ("#two:image-1", "inline")]
    assert "Retained adjacent note." in rendered and "/rendition" not in rendered
    assert (
        "Download figure: Standard image High-resolution image was the prompt."
        in rendered
    )
    assert "Google Scholar" not in rendered
    assert (
        "[Article metrics](https://iopscience.iop.org/paper)"
        in article.references[0].raw
    )
    assert "Reference corpus note." in rendered


def test_iop_appendix_and_reference_notes_alone_do_not_supply_a_fulltext():
    text = "Only the published appendix is visible in this preview. "
    html = f"""<div class="article-content"><div class="article-abstract"><h2>Abstract</h2><p>Short abstract.</p></div>
    <div itemprop="articleBody"><section role="doc-appendix"><h2>Appendix</h2><p>{text * 30}</p></section></div>
    <div id="references-wrapper"><p>Reference note.</p></div></div>"""
    with pytest.raises(HtmlExtractionFailure) as caught:
        IopClient(None, {}).extract_markdown(html, IOP_SAMPLE_LANDING, metadata={})
    markdown, extraction = caught.value.partial_extraction
    assert extraction["availability_diagnostics"]["accepted"] is False
    assert text.strip() in markdown and "Reference note." in markdown


def test_iop_extracts_high_resolution_candidate_from_standard_figure_url() -> None:
    html = """
    <article>
      <figure>
        <img src="https://content.cld.iop.org/journals/1748-9326/19/7/074035/revision2/erlad560bf1_lr.jpg" alt="Figure 1" />
        <figcaption>Figure 1. Example caption.</figcaption>
      </figure>
      <figure>
        <img src="https://content.cld.iop.org/journals/1748-9326/19/7/074035/revision2/erlad560bf2_online.jpg" alt="Figure 2" />
        <figcaption>Figure 2. Example caption.</figcaption>
      </figure>
      <figure>
        <img src="https://example.test/figure3_lr.jpg" alt="Figure 3" />
        <figcaption>Figure 3. Non-IOP image.</figcaption>
      </figure>
    </article>
    """

    assets = _iop_html.extract_scoped_html_assets(
        html,
        IOP_SAMPLE_LANDING,
        asset_profile="body",
    )

    assert assets[0]["url"].endswith("erlad560bf1_lr.jpg")
    assert assets[0]["preview_url"].endswith("erlad560bf1_lr.jpg")
    assert assets[0]["full_size_url"].endswith("erlad560bf1_hr.jpg")
    assert assets[1]["url"].endswith("erlad560bf2_online.jpg")
    assert assets[1]["preview_url"].endswith("erlad560bf2_online.jpg")
    assert assets[1]["full_size_url"].endswith("erlad560bf2_hr.jpg")
    assert "full_size_url" not in assets[2]


def test_iop_article_page_discovers_only_supplementary_index_not_ui_assets() -> None:
    html = _iop_supplementary_article_html()

    assets = _iop_html.extract_scoped_html_assets(
        html,
        IOP_CURRENT_SUPPLEMENTARY_LANDING,
        asset_profile="all",
    )
    index_urls = _iop_html.extract_supplementary_index_urls(
        html,
        IOP_CURRENT_SUPPLEMENTARY_LANDING,
        doi=IOP_CURRENT_SUPPLEMENTARY_DOI,
    )

    assert [asset["kind"] for asset in assets] == ["figure"]
    assert not any(asset.get("kind") == "supplementary" for asset in assets)
    assert index_urls == [f"{IOP_CURRENT_SUPPLEMENTARY_LANDING}/data"]


@pytest.mark.parametrize("prefix", ["SM", "supp"])
def test_iop_data_page_scenario_extracts_only_sm_numbered_attachments(
    prefix: str,
) -> None:
    assets = _iop_html.extract_supplementary_data_assets(
        _iop_supplementary_data_html().replace('id="SM', f'id="{prefix}'),
        f"{IOP_CURRENT_SUPPLEMENTARY_LANDING}/data",
        expected_doi=IOP_CURRENT_SUPPLEMENTARY_DOI,
    )

    assert [asset["source_ref"] for asset in assets] == [
        f"{prefix}0001",
        f"{prefix}0002",
    ]
    assert [asset["filename_hint"] for asset in assets] == [
        "erclae2d89supp1.docx",
        "table-s1.xlsx",
    ]
    assert assets[0]["url"].endswith("X-Amz-Signature=test")
    assert assets[0]["referer_url"] == (f"{IOP_CURRENT_SUPPLEMENTARY_LANDING}/data")
    assert not any("wechat" in str(asset).lower() for asset in assets)
    assert not any("not-numbered" in str(asset) for asset in assets)


@pytest.mark.parametrize(
    ("html", "expected_reason"),
    [
        (
            _iop_supplementary_data_html("10.1088/2752-5295/different"),
            "iop_supplementary_index_doi_mismatch",
        ),
        (
            "<html><title>Radware Bot Manager</title><body>Confirm you are a human. h-captcha</body></html>",
            "iop_supplementary_index_blocked",
        ),
        (
            f"""
            <html><head><meta name="citation_doi" content="{IOP_CURRENT_SUPPLEMENTARY_DOI}" /></head>
            <body><div id="supplementarydata"><a href="/footer.png">Footer</a></div></body></html>
            """,
            "iop_supplementary_index_empty",
        ),
    ],
)
def test_iop_data_page_rejects_mismatch_challenge_and_empty_scope(
    html: str,
    expected_reason: str,
) -> None:
    with pytest.raises(HtmlExtractionFailure) as exc_info:
        _iop_html.extract_supplementary_data_assets(
            html,
            f"{IOP_CURRENT_SUPPLEMENTARY_LANDING}/data",
            expected_doi=IOP_CURRENT_SUPPLEMENTARY_DOI,
        )

    assert exc_info.value.reason == expected_reason


def test_iop_all_profile_expands_data_index_before_existing_asset_downloader(
    tmp_path: Path,
) -> None:
    index_url = f"{IOP_CURRENT_SUPPLEMENTARY_LANDING}/data"
    index_fetcher = _FakeIopSupplementaryIndexFetcher(
        {
            "status_code": 200,
            "headers": {"content-type": "text/html; charset=utf-8"},
            "body": _iop_supplementary_data_html().encode("utf-8"),
            "url": index_url,
        }
    )
    deps = _iop_supplementary_test_deps(index_fetcher)
    client = IopClient(None, {}, deps=deps)
    raw_payload = _iop_html_raw_payload(_iop_supplementary_article_html())
    downloaded = {
        "kind": "supplementary",
        "heading": "Supplementary data",
        "path": str(tmp_path / "erclae2d89supp1.docx"),
        "download_url": IOP_TEST_SIGNED_SUPPLEMENTARY_URL,
        "source_url": IOP_TEST_SIGNED_SUPPLEMENTARY_URL,
        "download_tier": "supplementary_file",
    }

    with mock.patch.object(
        client,
        "_download_browser_backed_related_assets",
        return_value={"assets": [downloaded], "asset_failures": []},
    ) as download_assets:
        result = client.download_related_assets(
            IOP_CURRENT_SUPPLEMENTARY_DOI,
            {"doi": IOP_CURRENT_SUPPLEMENTARY_DOI},
            raw_payload,
            tmp_path,
            asset_profile="all",
        )

    passed_assets = download_assets.call_args.kwargs["assets"]
    supplementary_assets = [
        asset for asset in passed_assets if asset["kind"] == "supplementary"
    ]
    assert result["asset_failures"] == []
    assert result["assets"][0]["path"] == downloaded["path"]
    assert "X-Amz-Signature=test" not in result["assets"][0]["download_url"]
    assert "X-Amz-Signature=%2A%2A%2A" in result["assets"][0]["download_url"]
    assert "X-Amz-Signature=test" not in result["assets"][0]["source_url"]
    assert len(supplementary_assets) == 2
    assert supplementary_assets[0]["url"] == IOP_TEST_SIGNED_SUPPLEMENTARY_URL
    assert supplementary_assets[0]["source_ref"] == "SM0001"
    assert supplementary_assets[0]["filename_hint"] == "erclae2d89supp1.docx"
    assert not any(asset.get("url") == index_url for asset in passed_assets)
    assert index_fetcher.calls == [
        (
            index_url,
            {
                "kind": "supplementary",
                "section": "supplementary",
                "referer_url": IOP_CURRENT_SUPPLEMENTARY_LANDING,
            },
        )
    ]
    assert index_fetcher.closed is True
    seed_getter = deps.file_fetcher_factory.call_args.kwargs[
        "browser_context_seed_getter"
    ]
    assert seed_getter()["browser_cookies"][0]["name"] == "iop-session"


def test_iop_unresolved_declared_data_index_records_asset_failure(
    tmp_path: Path,
) -> None:
    index_url = f"{IOP_CURRENT_SUPPLEMENTARY_LANDING}/data"
    index_fetcher = _FakeIopSupplementaryIndexFetcher(
        None,
        failure={
            "reason": "login_or_access_html",
            "status": 403,
            "content_type": "text/html",
        },
    )
    client = IopClient(
        None,
        {},
        deps=_iop_supplementary_test_deps(index_fetcher),
    )
    raw_payload = _iop_html_raw_payload(
        f"""
        <html><body><a href="{index_url}"><h2 id="supplDataLink">Supplementary data</h2></a></body></html>
        """
    )

    with mock.patch.object(
        client,
        "_download_browser_backed_related_assets",
    ) as download_assets:
        result = client.download_related_assets(
            IOP_CURRENT_SUPPLEMENTARY_DOI,
            {"doi": IOP_CURRENT_SUPPLEMENTARY_DOI},
            raw_payload,
            tmp_path,
            asset_profile="all",
        )

    download_assets.assert_not_called()
    assert result["assets"] == []
    assert result["asset_failures"] == [
        {
            "kind": "supplementary",
            "heading": "Supplementary data",
            "caption": "",
            "source_url": index_url,
            "reason": "iop_supplementary_index_fetch_failed",
            "section": "supplementary",
            "source_kind": "iop_supplementary_index",
            "upstream_reason": "login_or_access_html",
            "status": 403,
            "content_type": "text/html",
        }
    ]
    assert index_fetcher.closed is True


def test_iop_index_cache_dedupes_signed_indexes_and_attachment_signatures() -> None:
    index_base = f"{IOP_CURRENT_SUPPLEMENTARY_LANDING}/data"
    first_index = f"{index_base}?X-Amz-Signature=first-secret"
    second_index = f"{index_base}?X-Amz-Signature=second-secret"
    duplicate_attachment = IOP_TEST_SIGNED_SUPPLEMENTARY_URL.replace(
        "Signature=test", "Signature=refreshed"
    )
    index_html = _iop_supplementary_data_html().replace(
        "        </div>\n        <footer>",
        (
            f'          <a id="SM0001" href="{duplicate_attachment}">'
            "Duplicate signed attachment</a>\n"
            "        </div>\n        <footer>"
        ),
    )
    index_fetcher = _FakeIopSupplementaryIndexFetcher(
        {
            "status_code": 200,
            "headers": {"content-type": "text/html; charset=utf-8"},
            "body": index_html.encode("utf-8"),
            "url": first_index,
        }
    )
    deps = _iop_supplementary_test_deps(index_fetcher)
    client = IopClient(None, {}, deps=deps)
    from dataclasses import replace

    from paper_fetch.models.schema import SupplementaryResult
    from paper_fetch.providers.iop import replay_supplementary_pages
    from paper_fetch.source_snapshot import SourceInputs, SourceSnapshotBundle

    raw_payload = _iop_html_raw_payload(_iop_supplementary_article_html())
    raw_payload.content = replace(raw_payload.content, source_inputs=SourceInputs())
    context = RuntimeContext(env={})
    try:
        first_assets, first_failures = client._resolve_supplementary_data_assets(
            IOP_CURRENT_SUPPLEMENTARY_DOI,
            raw_payload,
            [first_index, second_index],
            context=context,
        )
        raw_payload.content = replace(raw_payload.content, source_inputs=SourceInputs())
        second_assets, second_failures = client._resolve_supplementary_data_assets(
            IOP_CURRENT_SUPPLEMENTARY_DOI,
            raw_payload,
            [second_index],
            context=context,
        )
        cache_keys = list(context.session_cache)
    finally:
        context.close()

    assert first_failures == []
    assert second_failures == []
    assert [asset["source_ref"] for asset in first_assets] == ["SM0001", "SM0002"]
    assert second_assets == first_assets
    assert len(index_fetcher.calls) == 1
    assert deps.file_fetcher_factory.call_count == 1
    assert "first-secret" not in repr(cache_keys)
    assert "second-secret" not in repr(cache_keys)
    assert "%2A%2A%2A" in repr(cache_keys)
    bundle = SourceSnapshotBundle.capture(
        "iop", IOP_CURRENT_SUPPLEMENTARY_DOI, {}, raw_payload.content
    )
    assert bundle.info["replay_capabilities"]["supplementary"]
    assert "X-Amz-Signature" not in repr(bundle)
    materials = SupplementaryResult(discovery_complete=True)
    replay_supplementary_pages(bundle, materials)
    assert materials.discovery_complete
    assert [a["source_ref"] for a in materials.assets] == ["SM0001", "SM0002"]


def test_iop_pdf_fallback_contract_uses_pdf_magic_and_source() -> None:
    # route-contract: pdf_fallback iop_pdf application/pdf PDF magic bytes reject HTML wrapper not a PDF text/html
    body = b"%PDF-1.7\n% IOP PDF fixture\n"
    raw_payload = RawFulltextPayload(
        provider="iop",
        content=ProviderContent(
            route_kind="pdf_fallback",
            source_url=f"{IOP_SAMPLE_LANDING}/pdf",
            content_type="application/pdf",
            body=body,
            markdown_text="# IOP PDF\n\nBody text",
        ),
        trace=[trace_event("fulltext", "iop_pdf_fallback", "ok")],
    )

    assert body.startswith(b"%PDF")
    assert IopClient(None, {}).article_source_for_payload(raw_payload) == "iop_pdf"


def test_iop_abstract_only_and_metadata_only_contract_are_provider_managed() -> None:
    # route-contract: abstract_only metadata_only provider-managed degradation after HTML/PDF failure
    assert PROVIDER_CATALOG["iop"].provider_managed_abstract_only is True


def test_citation_metadata_keeps_conference_and_dissertation_institution():
    from paper_fetch.providers._iop_html import _parse_citation_reference_meta

    reference = _parse_citation_reference_meta(
        "citation_author=Author; citation_publication_date=2024; citation_title=Thesis; citation_conference_title=Conference 2024; citation_dissertation_institution=University"
    )
    assert "Conference 2024" in reference["raw"]
    assert "University" in reference["raw"]
