from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from unittest import mock

from paper_fetch import publisher_identity
from paper_fetch.provider_catalog import (
    PROVIDER_CATALOG,
    SOURCE_PROVIDER_MAP,
    default_asset_profile_for_provider,
    provider_base_domains,
    provider_html_path_templates,
    provider_pdf_path_templates,
)
from paper_fetch.providers import _aip_html
from paper_fetch.providers._atypon_browser_workflow_profiles import (
    publisher_profile,
)
from paper_fetch.providers._registry import provider_bundle
from paper_fetch.providers.aip import AipClient
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.browser_runtime import types as browser_types
from paper_fetch.providers.browser_workflow.client import BrowserWorkflowClient
from tests.support._browser_workflow_deps import install_browser_workflow_deps

AIP_STRUCTURE_DOI = "10.1063/5.0129134"
AIP_STRUCTURE_LANDING = (
    "https://pubs.aip.org/aip/adv/article/12/12/125205/2820011/"
    "On-chip-on-demand-delivery-of-K-for-in-vitro"
)


def test_aip_normal_html_load_retains_seed_with_native_profile(
    monkeypatch,
    tmp_path,
) -> None:
    client = AipClient(transport=None, env={})
    profile_dir = tmp_path / "aip"
    runtime = browser_types.BrowserRuntimeConfig(
        provider="aip",
        doi=AIP_STRUCTURE_DOI,
        artifact_dir=tmp_path / "artifacts",
        headless=True,
        user_agent=None,
        profile_dir=profile_dir,
    )
    seed = {
        "browser_cookies": [
            {
                "name": "__cf_bm",
                "value": "transient-session",
                "domain": ".aip.org",
                "path": "/",
            }
        ],
        "browser_final_url": AIP_STRUCTURE_LANDING,
    }
    mocked_browser = mock.Mock(
        side_effect=[
            browser_types.BrowserFetchedHtml(
                source_url=AIP_STRUCTURE_LANDING,
                final_url=AIP_STRUCTURE_LANDING,
                html="<html><body><article>Full article</article></body></html>",
                response_status=200,
                response_headers={"content-type": "text/html"},
                title="AIP article",
                summary="Full article",
                browser_context_seed=seed,
            ),
        ]
    )
    mocked_extractor = mock.Mock(
        side_effect=[
            (
                "# AIP article\n\n## Results\n\n" + ("Body text " * 120),
                {
                    "title": "AIP article",
                    "availability_diagnostics": {"content_kind": "fulltext"},
                },
            ),
        ]
    )
    monkeypatch.setattr(
        "paper_fetch.providers.browser_workflow.html_extraction.extract_atypon_browser_workflow_markdown",
        mocked_extractor,
    )
    install_browser_workflow_deps(
        client,
        load_runtime_config=mock.Mock(return_value=runtime),
        ensure_runtime_ready=mock.Mock(),
        fetch_html_with_browser=mocked_browser,
    )

    raw_payload = client.fetch_raw_fulltext(
        AIP_STRUCTURE_DOI,
        {
            "doi": AIP_STRUCTURE_DOI,
            "title": "AIP article",
            "landing_page_url": AIP_STRUCTURE_LANDING,
        },
    )

    assert mocked_browser.call_count == 1
    for browser_call in mocked_browser.call_args_list:
        assert not browser_call.kwargs["options"].empty_script_response_urls
        assert not browser_call.kwargs["options"].blocked_resource_types
        assert not browser_call.kwargs.get("disable_media", False)
    assert "browser_context_seed" not in mocked_browser.call_args_list[0].kwargs
    assert mocked_browser.call_args_list[0].args[0][0] == AIP_STRUCTURE_LANDING
    assert mocked_browser.call_args.kwargs["config"].profile_dir == profile_dir
    assert raw_payload.content is not None
    assert raw_payload.content.route_kind == "html"
    attempts = raw_payload.content.diagnostics["html_attempts"]
    assert [attempt["result"] for attempt in attempts] == ["success"]
    assert (
        raw_payload.content.browser_context_seed["browser_cookies"]
        == seed["browser_cookies"]
    )


def test_aip_provider_bundle_declares_routing_sources_and_browser_runtime() -> None:
    bundle = provider_bundle("aip")
    catalog = PROVIDER_CATALOG["aip"]

    assert bundle.catalog == catalog
    assert catalog.domains == ("pubs.aip.org",)
    assert catalog.doi_prefixes == ("10.1063/",)
    assert provider_base_domains("aip") == ("pubs.aip.org",)
    assert any(
        route.browser_required or route.browser_optional for route in catalog.routes
    )
    assert default_asset_profile_for_provider("aip") == "body"
    assert SOURCE_PROVIDER_MAP["aip_html"] == "aip"
    assert SOURCE_PROVIDER_MAP["aip_pdf"] == "aip"
    assert bundle.catalog.sources == ("aip_html", "aip_pdf")
    assert bundle.html_rules is not None


def test_aip_candidates_cover_article_html_pdf_fallback_and_landing_url() -> None:
    # route-contract: article_html aip_html pdf_fallback aip_pdf 10.1063_5.0129134
    client = AipClient(None, {})
    metadata = {"doi": AIP_STRUCTURE_DOI, "landing_page_url": AIP_STRUCTURE_LANDING}

    assert provider_html_path_templates("aip") == ("/doi/full/{doi}", "/doi/{doi}")
    assert provider_pdf_path_templates("aip") == ("/doi/epdf/{doi}", "/doi/pdf/{doi}")
    assert client.html_candidates(AIP_STRUCTURE_DOI, {})[:2] == [
        f"https://pubs.aip.org/doi/full/{AIP_STRUCTURE_DOI}",
        f"https://pubs.aip.org/doi/{AIP_STRUCTURE_DOI}",
    ]
    assert client.pdf_candidates(AIP_STRUCTURE_DOI, {})[:2] == [
        f"https://pubs.aip.org/doi/epdf/{AIP_STRUCTURE_DOI}",
        f"https://pubs.aip.org/doi/pdf/{AIP_STRUCTURE_DOI}",
    ]
    assert (
        client.html_candidates(AIP_STRUCTURE_DOI, metadata)[0] == AIP_STRUCTURE_LANDING
    )


def test_aip_provider_identity_matches_domain_publisher_and_doi() -> None:
    assert publisher_identity.infer_provider_from_url(AIP_STRUCTURE_LANDING) == "aip"
    assert publisher_identity.infer_provider_from_doi(AIP_STRUCTURE_DOI) == "aip"
    assert publisher_identity.infer_provider_from_publisher("AIP Publishing") == "aip"
    assert (
        publisher_identity.infer_provider_from_publisher(
            "American Institute of Physics"
        )
        == "aip"
    )


def test_aip_browser_client_profile_and_author_fallback() -> None:
    client = AipClient(transport=None, env={})
    html = """
    <html><head>
      <meta name="citation_author" content="Ada Lovelace" />
      <meta name="citation_author" content="Grace Hopper" />
    </head><body></body></html>
    """

    assert isinstance(client, BrowserWorkflowClient)
    assert client.profile.catalog.name == "aip"
    assert client._article_source_for_route(route_kind="html") == "aip_html"
    assert client.provider_label() == "AIP Publishing"
    assert client.profile.fallback_author_extractor is not None
    assert client.profile.fallback_author_extractor(html) == [
        "Ada Lovelace",
        "Grace Hopper",
    ]
    assert not client.profile.policy.empty_script_response_urls
    assert not client.profile.policy.blocked_resource_types


def test_aip_asset_extraction_prefers_largest_official_srcset_rendition() -> None:
    preview_url = "https://pubs.aip.org/cms/asset/preview.jpg"
    original_url = "https://pubs.aip.org/cms/asset/original.jpg"

    assets = _aip_html.scoped_asset_extractor(
        f"""
        <figure id="fig1">
          <img src="{preview_url}"
               srcset="{preview_url} 500w, {original_url} 2200w">
          <figcaption>Figure 1. AIP rendition selection.</figcaption>
        </figure>
        """,
        AIP_STRUCTURE_LANDING,
        asset_profile="body",
    )

    figure = next(asset for asset in assets if asset["kind"] == "figure")
    assert figure["preview_url"] == preview_url
    assert figure["full_size_url"] == original_url
    assert "official_full_size_not_exposed" not in figure.get("provenance", [])


def test_aip_asset_extraction_marks_preview_when_official_original_is_absent() -> None:
    preview_url = "https://pubs.aip.org/cms/asset/preview-only.jpg"

    assets = _aip_html.scoped_asset_extractor(
        f"""
        <figure id="fig1">
          <img src="{preview_url}">
          <figcaption>Figure 1. Preview only.</figcaption>
        </figure>
        """,
        AIP_STRUCTURE_LANDING,
        asset_profile="body",
    )

    figure = next(asset for asset in assets if asset["kind"] == "figure")
    assert not figure.get("full_size_url")
    assert figure["provenance"] == ["official_full_size_not_exposed"]


def test_aip_profile_uses_source_sections_and_scoped_assets():
    profile = publisher_profile("aip")
    assert profile.extract_source_markdown is _aip_html.extract_source_markdown
    assert profile.scoped_asset_extractor is _aip_html.scoped_asset_extractor


def test_article_controls_title_badges_and_reference_metadata_are_scoped():
    html = """<html><head>
      <meta name="citation_author" content="Ada Example">
      <meta name="citation_reference" content="citation_author=Seitanidou M.; citation_journal_title=Adv. Healthcare Mater.; citation_year=2019; citation_volume=8; citation_pages=1900813; citation_doi=10.1002/example">
      </head><body><article><h1>Evidence about Open Access<span data-resource-id-access="1"><i class="js-access-icon-placeholder">Open Access</i></span></h1>
      <div class="article-navigation">Article Navigation Download Citation</div>
      <div class="article-metadata-taxonomies"><div class="content-metadata"><strong class="article-metadata-taxonomies-title">Topics</strong><a href="/taxonomies/topic">Topic X</a></div></div>
      <section property="articleBody"><h2>Topics</h2>
      <p class="article-metrics">Download Citation</p>
      <p>The article investigates how research on article metrics has changed over three decades of scientific publishing.</p></section>
      </article></body></html>"""
    md, payload = AipClient(None, {}).extract_markdown(
        html, AIP_STRUCTURE_LANDING, metadata={}
    )
    assert "Article Navigation" not in md
    assert md.count("Download Citation") == md.count("## Topics") == 1
    assert "Topic X" not in md and payload["keywords"] == ["Topic X"]
    assert payload["title"] == "Evidence about Open Access"
    assert payload["extracted_authors"] == ["Ada Example"]
    assert payload["references"] == [
        {
            "label": "1.",
            "raw": "Seitanidou M., Adv. Healthcare Mater., 2019, 8, 1900813",
            "doi": "10.1002/example",
            "year": "2019",
        }
    ]


def test_sections_retain_scope_order_repeats_and_language_through_model():
    from paper_fetch.models.codec import article_from_payload

    body = """<div class="article-body"><div class="widget-ArticleFulltext"><div class="widget-items">
    <section class="abstract" lang="de"><p>Repeated abstract.</p></section>
    <section class="abstract" lang="en"><p>Repeated abstract.</p></section>
    <section id="parent"><h2>Article Contents</h2><div><p>Parent paragraph.</p></div>
    <section id="child"><h3>Article Contents</h3><blockquote>Nested source quote.</blockquote></section>
    <div><ul><li>Parent paragraph.</li></ul></div></section>
    <h2 class="backacknowledgements-title">Acknowledgments</h2><div><p>Peer review note.</p></div>
    <div class="paywall js-paywall"><h2 class="dataavailabilitystatement-title">Availability</h2></div>
    <div class="paywall js-paywall"><p>Original data note.</p></div>
    <div class="paywall js-paywall"><h2 class="section-title">Data Availability</h2></div>
    <div class="paywall js-paywall"><p>The experiment assessed whether availability of source records affected their interpretation under both conditions.</p></div>
    <h2 class="backreferences-title">References</h2><div class="ref-list"><div class="ref"><div class="ref-content"><span class="label">1.</span><div class="ref-body"><div class="mixed-citation"><div class="article-title"><a href="/study">Download Citation</a></div><div class="citation-links"><a href="/tools">Search references</a></div></div></div></div></div><p>A note beside the bibliography.</p></div>
    </div></div></div>"""
    client = AipClient(None, {})
    markdown, extraction = client.extract_markdown(
        body, AIP_STRUCTURE_LANDING, metadata={}
    )
    raw = RawFulltextPayload(
        provider="aip",
        content=ProviderContent(
            route_kind="html",
            source_url=AIP_STRUCTURE_LANDING,
            content_type="text/html",
            body=body.encode(),
            markdown_text=markdown,
            diagnostics={
                "extraction": extraction,
                "availability_diagnostics": extraction["availability_diagnostics"],
            },
        ),
    )
    model = article_from_payload(
        client.to_article_model({"doi": AIP_STRUCTURE_DOI}, raw).to_dict()
    )
    assert [s.language for s in model.sections if s.kind == "abstract"] == ["de", "en"]
    assert [
        s.kind
        for s in model.sections
        if s.heading in {"Acknowledgments", "Availability", "Data Availability"}
    ] == ["back_matter", "data_availability", "body"]
    output = model.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert output.count("Parent paragraph.") == output.count("Repeated abstract.") == 2
    assert (
        output.index("Parent paragraph.")
        < output.index("Nested source quote.")
        < output.rindex("Parent paragraph.")
    )
    assert (
        output.index("Peer review note.")
        < output.index("Original data note.")
        < output.index("The experiment assessed")
    )
    assert "A note beside the bibliography." in output
    assert (
        "[Download Citation](https://pubs.aip.org/study)" in output
        and "Search references" not in output
    )


def test_figure_modal_copy_uses_object_id_and_keeps_unrelated_identical_prose():
    caption = (
        "The effects of biaxial strains on thermal conductivities of the material."
    )
    html = f"""<article class="article-body"><h2>Results</h2><p>{caption}</p>
    <div class="fig-section" data-id="f1"><figure><div class="fig-label">FIG. 1.</div><div class="graphic-wrap"><img src="https://example.org/shared.png"></div><figcaption class="fig-caption">{caption}</figcaption></figure></div>
    <div class="fig-modal" content-id="f1"><figure><figcaption class="fig-caption">{caption}</figcaption></figure><a class="close-reveal-modal">Close modal</a></div>
    <div class="fig-section" data-id="f2"><figure><div class="fig-label">FIG. 2.</div><div class="graphic-wrap"><img src="https://example.org/shared.png"></div><figcaption class="fig-caption">{caption}</figcaption></figure></div>
    <p>View large</p><p>The manuscript records each observation separately, including independent experiments with the same reported outcome.</p></article>"""
    md, p = AipClient(None, {}).extract_markdown(
        html, AIP_STRUCTURE_LANDING, metadata={}
    )
    assert md.count(caption) == 3 and md.count("https://example.org/shared.png") == 2
    figures = [a for a in p["extracted_assets"] if a["kind"] == "figure"]
    assert [a["anchor_key"] for a in figures] == ["f1:image-1", "f2:image-1"]
    assert md.count("View large") == 1 and "Close modal" not in md


def test_abstract_and_back_sections_do_not_count_towards_primary_text():
    import pytest

    from paper_fetch.extraction.html.signals import HtmlExtractionFailure

    text = (
        "Data required to replicate the statistical result were deposited with the research group. "
        * 12
    )
    html = f'<div class="article-body"><section class="abstract"><p>Summary.</p></section><h2 class="dataavailabilitystatement-title">Data availability</h2><div><p>{text}</p></div></div>'
    with pytest.raises(HtmlExtractionFailure) as failure:
        AipClient(None, {}).extract_markdown(html, AIP_STRUCTURE_LANDING, metadata={})
    markdown, p = failure.value.partial_extraction
    assert p["availability_diagnostics"]["accepted"] is False
    assert "Summary." in markdown and "deposited" in markdown

    def notice(target):
        return f"""<article class=article-body>
        <h2 class=section-title data-section-title="SUPPLEMENTARY MATERIAL" id="s9">SUPPLEMENTARY MATERIAL</h2>
        <div class=article-section-wrapper data-section-parent-id="s9"><p>{text}<a class=link-doi href="{target}">Materials</a></p></div></article>"""

    with pytest.raises(HtmlExtractionFailure) as failure:
        AipClient(None, {}).extract_markdown(
            notice("https://doi.org/10.60893/figshare.jcp.c.7732025"),
            AIP_STRUCTURE_LANDING,
            metadata={},
        )
    _, partial = failure.value.partial_extraction
    assert [s["kind"] for s in partial["body_sections"]] == ["supplementary"]
    _, ordinary = AipClient(None, {}).extract_markdown(
        notice("https://doi.org/10.1234/publication"),
        AIP_STRUCTURE_LANDING,
        metadata={},
    )
    assert [s["kind"] for s in ordinary["body_sections"]] == ["body"]


def test_aip_article_source_tracks_pdf_fallback_payload() -> None:
    client = AipClient(None, {})
    payload = RawFulltextPayload(
        provider="aip",
        content=replace(
            ProviderContent(
                route_kind="pdf_fallback",
                source_url=f"https://pubs.aip.org/doi/pdf/{AIP_STRUCTURE_DOI}",
                content_type="application/pdf",
                body=b"%PDF-1.7",
                markdown_text="# PDF text",
            ),
            source_url=f"https://pubs.aip.org/doi/pdf/{AIP_STRUCTURE_DOI}",
            content_type="application/pdf",
            body=b"%PDF-1.7",
        ),
    )

    assert client.article_source_for_payload(payload) == "aip_pdf"


def test_aip_download_related_assets_contract_marker(monkeypatch, tmp_path) -> None:
    """asset-download-contract: provider=aip"""
    asset_path = tmp_path / "aip-figure-1.jpeg"
    asset_path.write_bytes(b"fake-image")
    client = AipClient(None, {})

    def fake_download(*args, **kwargs):
        return {
            "assets": [
                {
                    "kind": "figure",
                    "path": str(asset_path),
                    "downloaded_bytes": asset_path.stat().st_size,
                }
            ],
            "asset_failures": [],
        }

    monkeypatch.setattr(
        client, "_download_browser_backed_related_assets", fake_download
    )
    result = client.download_related_assets(
        AIP_STRUCTURE_DOI,
        {"doi": AIP_STRUCTURE_DOI},
        RawFulltextPayload(
            provider="aip",
            content=replace(
                ProviderContent(
                    route_kind="html",
                    source_url=AIP_STRUCTURE_LANDING,
                    content_type="text/html",
                    body=b"<html></html>",
                    markdown_text="# AIP",
                ),
                source_url=AIP_STRUCTURE_LANDING,
                content_type="text/html",
                body=b"<html></html>",
            ),
        ),
        tmp_path,
        asset_profile="body",
    )

    downloaded = result["assets"][0]
    assert Path(downloaded["path"]).is_file()
    assert Path(downloaded["path"]).read_bytes() == b"fake-image"
    assert downloaded["downloaded_bytes"] == len(b"fake-image")
    assert result["asset_failures"] == []


def test_aip_supplementary_controls_keep_source_identity_and_order() -> None:
    from paper_fetch.providers.supplementary import _html_assets

    relative = "/adv/article-supplement/2820011/zip/first/"
    absolute = "https://pubs.aip.org/adv/article-supplement/2820011/zip/second.zip"
    html = f"""<article class="article-body"><h2>Results</h2>
    <p>The measured current was stable throughout the experiment.
    See the <a href="{relative}">supplementary material</a> for calibration data.</p>
    <div class="widget-ArticleDataSupplements" id="files">
      <div class="dataSuppLink"><a href="{relative}">Data</a></div>
      <div class="dataSuppLink"><a href="{absolute}">Code</a></div>
    </div>
    <div id="articlefulltext_figshare"><figshare-widget>
      <nav aria-label="Figshare"><a aria-label="Open in figshare" href="https://figshare.com/articles/1"></a>
      <a aria-label="Download" href="https://figshare.com/files/2"></a></nav>
    </figshare-widget></div></article>"""
    client = AipClient(None, {})
    markdown, fields = client.extract_markdown(html, AIP_STRUCTURE_LANDING, metadata={})
    indexed, failures = _html_assets(client, html, AIP_STRUCTURE_LANDING, None)
    assert not failures
    assert fields["extracted_assets"] == indexed
    assert [a["anchor_key"] for a in indexed] == [
        f"#files > div:nth-of-type({i}) > a:nth-of-type(1)" for i in (1, 2)
    ]
    assert [a["source_href"] for a in indexed] == [relative, absolute]
    assert [a["url"] for a in indexed] == ["https://pubs.aip.org" + relative, absolute]
    assert [a["filename_hint"] for a in indexed] == ["first.zip", "second.zip"]
    assert f"[supplementary material](https://pubs.aip.org{relative})" in markdown
    assert "https://figshare.com/articles/1" in markdown
    assert "https://figshare.com/files/2" in markdown
    assert not _aip_html.scoped_asset_extractor(
        html, AIP_STRUCTURE_LANDING, asset_profile="body"
    )


def test_aip_index_retains_standalone_files_on_abstract_pages() -> None:
    from paper_fetch.providers.supplementary import _html_assets

    links = [
        "/adv/article-supplement/2820011/zip/data/",
        "/doi/suppl/10.1063/5.0129134/suppl_file/data.pdf",
    ]
    html = '<section class="abstract">Abstract only</section>' + "".join(
        f'<a href="{href}">Supplementary material</a>' for href in links
    )
    indexed, failures = _html_assets(
        AipClient(None, {}), html, AIP_STRUCTURE_LANDING, None
    )
    assert not failures
    assert [asset["source_href"] for asset in indexed] == links


def test_aip_zip_attachment_filename_uses_endpoint_format() -> None:
    url = "https://pubs.aip.org/aip/adv/article-supplement/2820011/zip/125205_1_epaps"
    assets = _aip_html.scoped_asset_extractor(
        f'<a href="{url}">Supplementary material</a>',
        AIP_STRUCTURE_LANDING,
        asset_profile="all",
    )
    assert len(assets) == 1
    assert assets[0]["filename_hint"] == "125205_1_epaps.zip"
    assert assets[0]["url"] == url

    other = _aip_html.scoped_asset_extractor(
        '<a href="https://example.org/article-supplement/1/zip/other">Supplement</a>',
        AIP_STRUCTURE_LANDING,
        asset_profile="all",
    )
    assert "filename_hint" not in other[0]
