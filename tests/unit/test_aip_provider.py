from __future__ import annotations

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
from paper_fetch.providers._registry import browser_page_policy, provider_bundle
from paper_fetch.providers.aip import AipClient
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.browser_runtime import types as browser_types
from paper_fetch.providers.browser_workflow.client import BrowserWorkflowClient
from tests.support._browser_workflow_deps import install_browser_workflow_deps
from tests.support.silverchair import html_inventory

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


def test_aip_browser_client_profile_and_article_authors() -> None:
    client = AipClient(transport=None, env={})
    html = f"""
    <html><head>
      <meta name="citation_author" content="Ada Lovelace" />
      <meta name="citation_author" content="Grace Hopper" />
    </head><body><article><div class="article-body"><div class="NLM_sec">
      <h2>Results</h2><p>{"The measurements agreed across independent stations. " * 12}</p>
    </div></div></article></body></html>
    """

    assert isinstance(client, BrowserWorkflowClient)
    assert client.profile.catalog.name == "aip"
    assert client._article_source_for_route(route_kind="html") == "aip_html"
    assert client.provider_label() == "AIP Publishing"
    _, extracted = client.extract_markdown(html, AIP_STRUCTURE_LANDING, metadata={})
    assert extracted["extracted_authors"] == [
        "Ada Lovelace",
        "Grace Hopper",
    ]
    assert not client.profile.blocked_resource_types


def test_aip_asset_extraction_prefers_largest_official_srcset_rendition() -> None:
    preview_url = "https://pubs.aip.org/cms/asset/preview.jpg"
    original_url = "https://pubs.aip.org/cms/asset/original.jpg"

    assets = html_inventory(
        AipClient(None, {}),
        f"""
        <div class="article-body"><figure id="fig1">
          <img src="{preview_url}"
               srcset="{preview_url} 500w, {original_url} 2200w">
          <figcaption>Figure 1. AIP rendition selection.</figcaption>
        </figure></div>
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

    assets = html_inventory(
        AipClient(None, {}),
        f"""
        <div class="article-body"><figure id="fig1">
          <img src="{preview_url}">
          <figcaption>Figure 1. Preview only.</figcaption>
        </figure></div>
        """,
        AIP_STRUCTURE_LANDING,
        asset_profile="body",
    )

    figure = next(asset for asset in assets if asset["kind"] == "figure")
    assert not figure.get("full_size_url")
    assert figure["provenance"] == ["official_full_size_not_exposed"]


def test_aip_profile_uses_source_sections_and_scoped_assets():
    profile = browser_page_policy("aip")
    assert profile.extract_source_markdown is _aip_html.extract_source_markdown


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
    (reference,) = payload["references"]
    assert reference["segments"]
    assert reference["canonical_doi"] == "10.1002/example"
    assert reference["rendered_target"] == "https://doi.org/10.1002/example"
    assert [{k: reference[k] for k in ("label", "raw", "doi", "year")}] == [
        {
            "label": "1.",
            "raw": "1. Seitanidou M., Adv. Healthcare Mater., 2019, 8, 1900813",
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
    from tests.support.silverchair import build_html_payload

    raw = build_html_payload(
        client, body, AIP_STRUCTURE_LANDING, {"doi": AIP_STRUCTURE_DOI}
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
    assert [s.kind for s in partial["body_sections"]] == ["supplementary"]
    _, ordinary = AipClient(None, {}).extract_markdown(
        notice("https://doi.org/10.1234/publication"),
        AIP_STRUCTURE_LANDING,
        metadata={},
    )
    assert [s.kind for s in ordinary["body_sections"]] == ["body"]


def test_aip_article_source_tracks_pdf_fallback_payload() -> None:
    client = AipClient(None, {})
    payload = RawFulltextPayload(
        provider="aip",
        content=ProviderContent(
            route_kind="pdf_fallback",
            source_url=f"https://pubs.aip.org/doi/pdf/{AIP_STRUCTURE_DOI}",
            content_type="application/pdf",
            body=b"%PDF-1.7",
            markdown_text="# PDF text",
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
            content=ProviderContent(
                route_kind="html",
                source_url=AIP_STRUCTURE_LANDING,
                content_type="text/html",
                body=b"<html></html>",
                markdown_text="# AIP",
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
    from paper_fetch.providers.supplementary import _html_assets, _material_inputs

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
    indexed, failures = _html_assets(
        _material_inputs(html, AIP_STRUCTURE_LANDING), client.name
    )
    assert not failures
    assets = fields["extracted_assets"]
    assert len(assets) == len(indexed) == 2
    for asset, original in zip(assets, indexed, strict=True):
        for key in (
            "kind",
            "anchor_key",
            "source_href",
            "url",
            "filename_hint",
            "heading",
        ):
            assert asset[key] == original[key]
        assert asset["object_id"] and asset["origins"]
    assert [a["anchor_key"] for a in indexed] == [
        f"#files > div:nth-of-type({i}) > a:nth-of-type(1)" for i in (1, 2)
    ]
    assert [a["source_href"] for a in indexed] == [relative, absolute]
    assert [a["url"] for a in indexed] == ["https://pubs.aip.org" + relative, absolute]
    assert [a["filename_hint"] for a in indexed] == ["first.zip", "second.zip"]
    assert f"[supplementary material](https://pubs.aip.org{relative})" in markdown
    assert "https://figshare.com/articles/1" in markdown
    assert "https://figshare.com/files/2" in markdown
    assert not html_inventory(
        AipClient(None, {}), html, AIP_STRUCTURE_LANDING, asset_profile="body"
    )


def test_aip_index_retains_standalone_files_on_abstract_pages() -> None:
    from paper_fetch.providers.supplementary import _html_assets, _material_inputs

    links = [
        "/adv/article-supplement/2820011/zip/data/",
        "/doi/suppl/10.1063/5.0129134/suppl_file/data.pdf",
    ]
    html = '<section class="abstract">Abstract only</section>' + "".join(
        f'<a href="{href}">Supplementary material</a>' for href in links
    )
    indexed, failures = _html_assets(
        _material_inputs(html, AIP_STRUCTURE_LANDING), "aip"
    )
    assert not failures
    assert [asset["source_href"] for asset in indexed] == links


def test_aip_zip_attachment_filename_uses_endpoint_format() -> None:
    from paper_fetch.providers.supplementary import _html_assets, _material_inputs

    url = "https://pubs.aip.org/aip/adv/article-supplement/2820011/zip/125205_1_epaps"
    inputs = _material_inputs(
        f'<a href="{url}">Supplementary material</a>',
        AIP_STRUCTURE_LANDING,
    )
    assets, failures = _html_assets(inputs, "aip")
    assert not failures
    assert len(assets) == 1
    assert assets[0]["filename_hint"] == "125205_1_epaps.zip"
    assert assets[0]["url"] == url

    other_inputs = _material_inputs(
        '<a href="https://example.org/article-supplement/1/zip/other">Supplement</a>',
        AIP_STRUCTURE_LANDING,
    )
    other, failures = _html_assets(other_inputs, "aip")
    assert not failures
    assert "filename_hint" not in other[0]


def test_aip_caption_sizes_only_match_with_equivalent_assistive_mathml():
    """Constructed pairs isolate MathJax display sizing from semantic changes."""
    from tests.support.silverchair import build_html_payload

    def caption(size, symbol):
        assistive = (
            f"<mjx-assistive-mml><math><mi>{symbol}</mi></math></mjx-assistive-mml>"
            if symbol
            else ""
        )
        return f"""<p>Response at the probe
          <mjx-container class="MathJax"><mjx-math aria-hidden="true">
          <mjx-mrow {size}><mjx-mn></mjx-mn></mjx-mrow></mjx-math>{assistive}</mjx-container>.</p>"""

    client = AipClient(None, {})
    for first, second, style, count in (
        ("x", "x", "font-size: 75%;", 1),
        ("x", "y", "font-size: 75%;", 2),
        ("x", "x", "font-size: 75%; color: blue", 2),
        ("", "", "font-size: 75%;", 2),
    ):
        inline = caption('size="s"', first)
        viewer = caption(f'style="{style}"', second)
        html = f"""<article class="article-body"><h2>Results</h2>
        <p>The recorded response was stable under each condition throughout the experiment.</p>
        <div class="fig-section" data-id="f1"><figure><img src="/one.png">
        <figcaption class="fig-caption">{inline}</figcaption></figure></div>
        <div class="fig-modal" content-id="f1"><figure>
        <figcaption class="fig-caption">{viewer}<p>Independent note.</p></figcaption>
        </figure></div></article>"""
        raw = build_html_payload(client, html, AIP_STRUCTURE_LANDING, {})
        model = client.to_article_model({}, raw)
        (figure,) = model.object_registry.objects.values()
        assert len(figure.rich_caption) == count + 1
        output = model.to_ai_markdown(asset_profile="body", max_tokens="full_text")
        assert output.count("Response at the probe") == count
        assert output.count("Independent note.") == 1
        assert output.rindex("Response at the probe") < output.index(
            "Independent note."
        )
        if first != second:
            assert output.index("$x$") < output.index("$y$")


def test_aip_unlinked_notice_requires_the_adjacent_article_file_panel():
    """Constructed wrappers vary only the supporting section and file controls."""
    from paper_fetch.models.codec import article_from_payload
    from tests.support.silverchair import build_html_payload

    files = """<div class="widget-ArticleDataSupplements">
      <h2 class="supplementary-data-section-title">Supplementary Material</h2>
      <div class="dataSuppLink"><a data-doctype="dataSupplementDoc"
        href="/adv/article-supplement/123/zip/report/">Supplementary materials</a></div>
    </div>"""
    for zone, expected in (
        (files, "supplementary"),
        (files.replace("dataSupplementDoc", "articleDoc"), "body"),
        ("<div></div>" + files, "body"),
        ("", "body"),
    ):
        html = f"""<article class="article-body"><div class="widget-ArticleFulltext">
        <h2 class="section-title">Results</h2>
        <p>The original observations were checked separately for every population in the study.</p>
        <h2 class="section-title" data-section-title="SUPPLEMENTARY MATERIAL" id="s2">Supplementary Material</h2>
        <div><div class="article-section-wrapper" data-section-parent-id="s2">
        <p>Details of the numerical simulations.</p></div></div>
        <h2 class="backacknowledgements-title">Acknowledgments</h2>
        <p>Funding note.</p></div>{zone}</article>"""
        client = AipClient(None, {})
        raw = build_html_payload(client, html, AIP_STRUCTURE_LANDING, {})
        model = article_from_payload(client.to_article_model({}, raw).to_dict())
        (notice,) = (s for s in model.sections if s.source_selector == "#s2")
        assert notice.kind == expected
        assert notice.text == "Details of the numerical simulations."
        assert (
            next(s.kind for s in model.sections if "Funding note" in s.text)
            == "back_matter"
        )
        for profile in ("body", "all"):
            output = model.to_ai_markdown(asset_profile=profile, max_tokens="full_text")
            assert output.count(notice.text) == int(
                profile == "all" or expected == "body"
            )


def test_aip_license_is_owned_by_the_article_permission_statement():
    """Constructed permissions distinguish a naked URL, icons and research links."""
    from paper_fetch.models.codec import article_from_payload
    from tests.support.silverchair import build_html_payload

    stated = "http://creativecommons.org/licenses/by/4.0"
    data = "https://creativecommons.org/licenses/by-sa/4.0/"
    icon = f"""<div class="license license-creative-commons">
       <a href="{stated}">Creative Commons Attribution</a>
       <div class="license-icon-wrap"><a href="{stated}"><img src="/cc.svg"></a></div></div>"""
    printed = "https://creativecommons.org/licenses/by/4.0/"
    notice = f"All article content is under a Creative Commons license ({printed})."
    for statement, links, expected in (
        (notice, "", [printed]),
        (notice, icon, [stated]),
        ("Exclusive publisher license.", "", []),
    ):
        html = f"""<article class="article-body"><h2>Results</h2>
          <p>All survey records underwent a second review before the research team deposited the anonymized measurements under the <a href="{data}">data license</a>.</p>
          <div class="permissionstatement-section-wrapper">
            <div class="copyright copyright-statement">{statement}</div>{links}
            <p>Analysis protocol.</p></div></article>"""
        client = AipClient(None, {})
        metadata = {"license_urls": ["https://example.org/terms"]}
        raw = build_html_payload(client, html, AIP_STRUCTURE_LANDING, metadata)
        model = article_from_payload(client.to_article_model(metadata, raw).to_dict())
        assert model.metadata.license_urls == [*metadata["license_urls"], *expected]
        output = model.to_ai_markdown(asset_profile="all", max_tokens="full_text")
        assert output.count(f"[data license]({data})") == 1
        assert output.count("Analysis protocol.") == 1
        assert statement not in output and "cc.svg" not in output


def test_aip_empty_video_players_have_separate_origins_without_downloads(tmp_path):
    """Constructed Cadmore pairs distinguish a modal copy and a different player."""
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers.browser_workflow.asset_download import (
        plan_browser_asset_download,
    )
    from paper_fetch.workflow.acceptance.source_audit import audit_source
    from tests.support.silverchair import build_html_payload

    def player(key):
        template = '<div class="cmpl_iframe_div"></div>'
        if key != "v1":
            alt = "unrelated" if key == "v3" else key
            template = (
                '<div class="cmpl_picture_pop embed-template" data-delayed="true" '
                f'data-altid="{alt}"></div>'
            )
        return f"""<figure><div class="video-wrap">
        <div class="js-cadmore-embed-placeholder" data-cadmoreid="{key}">
        {template}</div></div></figure>"""

    def pair(anchor, other):
        return f"""<div class="article-section-wrapper">
        <div class="video video-section" data-id="{anchor}">{player(anchor)}</div>
        <div class="video video-modal reveal-modal" content-id="{anchor}">
         {player(other)}
         <a class="close-reveal-modal"><i class="icon-general-close" aria-hidden="true"></i>
         <span class="screenreader-text">Close video</span></a>
         <p>Note on recording {anchor}.</p>
        </div></div>"""

    html = f"""<article class="article-body"><h2>Results</h2>
    <p>Close video analysis allowed us to inspect fluctuations in the experimental response.</p>
    {pair("v1", "v1")}{pair("v2", "unrelated")}<div class="article-section-wrapper"><div class="video video-section" data-id="v3">{player("v3")}</div></div>
    <p><a class="close-reveal-modal" href="/notes">Additional records</a></p></article>"""
    client = AipClient(None, {})
    raw = build_html_payload(client, html, AIP_STRUCTURE_LANDING, {})
    model = article_from_payload(client.to_article_model({}, raw).to_dict())
    first, second = model.object_registry.objects.values()
    for anchor, obj in (("v1", first), ("v2", second)):
        assert obj.kind == "video" and obj.source_anchor == anchor
        assert obj.reference_targets == (anchor,)
        assert obj.origins[0].source.role == "video_placeholder"
        assert not obj.representations
    assert [o.role for o in first.origins] == ["definition", "reference"]
    assert [o.role for o in second.origins] == ["definition"]
    issues = audit_source(raw.content, model)["checks"]["issues"]
    assert [(x["code"], x["source"], x["target"]) for x in issues] == [
        (
            "representation_missing",
            "primary" + o.origins[0].source.node_path,
            o.object_id,
        )
        for o in (first, second)
    ]
    output = model.to_ai_markdown(asset_profile="all", max_tokens="full_text")
    assert output.count("Close video") == 1 and "Close video analysis" in output
    assert output.index("recording v1.") < output.index("recording v2.")
    assert "[Additional records](https://pubs.aip.org/notes)" in output
    for profile in ("body", "all"):
        plan = plan_browser_asset_download(
            article_id=AIP_STRUCTURE_DOI,
            output_dir=tmp_path,
            client=client,
            asset_profile=profile,
            assets=client.inventory_for_profile(raw.content, profile),
        )
        assert not plan.body_assets and not plan.supplementary_assets


def test_aip_math_verification_checks_dotless_symbols_and_long_arrows():
    """Constructed MathML and TeX pairs isolate symbol identity and count."""
    from bs4 import BeautifulSoup

    from tests.support.verification.formula_fidelity import _latex_symbols, _mathml

    math = BeautifulSoup(
        "<math><mi>ı</mi><mo>⟼</mo><mi>ȷ</mi><mo>⟼</mo></math>", "lxml"
    ).math
    expected = tuple(_mathml(math))
    assert expected == ("ı", "⟼", "ȷ", "⟼")
    assert tuple(_latex_symbols(r"\imath \longmapsto \jmath \longmapsto")) == expected
    assert tuple(_latex_symbols(r"i \longmapsto j \longmapsto")) != expected
    assert tuple(_latex_symbols(r"\imath \longmapsto \jmath")) != expected


def test_aip_math_verification_preserves_implication_and_limit_arguments():
    """Constructed TeX alternatives must preserve the direction and limit base."""
    from bs4 import BeautifulSoup

    from tests.support.verification.formula_fidelity import _latex_symbols, _mathml

    math = BeautifulSoup(
        '<math><mo>⟹</mo><munder><mo movablelimits="true">lim</mo>'
        "<mrow><mi>α</mi><mo>→</mo><mi>∞</mi></mrow></munder></math>",
        "lxml",
    ).math
    expected = tuple(_mathml(math))
    assert expected == ("⟹", "l", "i", "m", "subscript", "α", "→", "∞")
    latex = r"\Longrightarrow \underset{\alpha\rightarrow\mathrm{∞}}{\lim }"
    assert tuple(_latex_symbols(latex)) == expected
    for wrong in (
        latex.replace("Long", "long"),
        latex.replace("alpha", "beta"),
        latex.replace("lim", "max"),
    ):
        assert tuple(_latex_symbols(wrong)) != expected


def test_aip_table_compares_plain_roman_units_on_the_viewer_copy_only():
    """Constructed modal headers vary unit, context, attributes and citation IDs."""
    from paper_fetch.models.codec import article_from_payload
    from tests.support.silverchair import build_html_payload

    for unit, targets, count in (
        ("<roman>Å</roman>", "c2 c3", 1),
        ("<roman>Å</roman>", "c3 c2", 2),
        ("<roman>nm</roman>", "c2 c3", 2),
        ('<roman lang="en">Å</roman>', "c2 c3", 2),
        ("<em><roman>Å</roman></em>", "c2 c3", 2),
        ("<roman><strong>Å</strong></roman>", "c2 c3", 2),
    ):
        html = f"""<article class="article-body"><h2>Results</h2>
        <p>The measurements were taken independently and compared with the baseline model.</p>
        <p>Values were read from the same source by both participants under controlled conditions.</p>
        <div class="table-wrap"><div class="table-wrap-title" id="t1">
        <span class="label">Table I</span><div class="caption"><p>Comparison.</p></div></div>
        <div class="table-overflow"><table>
        <thead><tr><th scope="col">Force (meV/Å)</th></tr></thead>
        <tbody><tr><td>Measured <a data-modal-source-id="c2 c3"><sup>2,3</sup></a></td></tr></tbody>
        </table></div><div class="table-modal"><table>
        <thead><tr><th>Force (meV/{unit})</th></tr></thead>
        <tbody><tr><td>Measured <xref ref-type="bibr" rid="{targets}"><sup>2,3</sup></xref></td></tr></tbody>
        </table><div class="table-note"><p>Uncertainty is absolute.</p></div></div>
        </div></article>"""
        client = AipClient(None, {})
        raw = build_html_payload(client, html, AIP_STRUCTURE_LANDING, {})
        article = article_from_payload(client.to_article_model({}, raw).to_dict())
        (table,) = article.object_registry.objects.values()
        assert len(table.parts) == count
        output = article.to_ai_markdown(asset_profile="all", max_tokens="full_text")
        assert output.count("Measured") == count
        assert output.count("Uncertainty is absolute.") == 1
        if "nm" in unit:
            assert output.index("meV/Å") < output.index("meV/nm")


def test_aip_grid_verification_preserves_multi_reference_target_order():
    """Constructed cells differ only in the modal target sequence."""
    from bs4 import BeautifulSoup

    from tests.support.verification.observations import _grid_targets

    field = BeautifulSoup(
        '<td><a data-modal-source-id="c25 c34 c35">25,34,35</a></td>', "lxml"
    ).td
    expected = (("rid", "c25"), ("rid", "c34"), ("rid", "c35"))
    assert _grid_targets(field) == expected
    for ids in ("c25 c35 c34", "c25 c34 c34", "c25 c35"):
        field.a["data-modal-source-id"] = ids
        assert _grid_targets(field) != expected


def test_aip_math_verification_preserves_monospace_identifiers():
    """Constructed MathML distinguishes a literal underscore from a subscript."""
    from bs4 import BeautifulSoup

    from tests.support.verification.formula_fidelity import _latex_symbols, _mathml

    math = BeautifulSoup(
        '<math><mi mathvariant="monospace">k</mi><mi mathvariant="monospace">_</mi>'
        '<mi mathvariant="monospace">t</mi><mo>=</mo><mn>2</mn></math>',
        "lxml",
    ).math
    expected = tuple(_mathml(math))
    value = r"\mathtt{k}\mathtt{\_}\mathtt{t} = 2"
    assert tuple(_latex_symbols(value)) == expected
    assert tuple(_latex_symbols(r"k\_t=2")) != expected
    assert tuple(_latex_symbols(r"\mathtt{k}_{\mathtt{t}}=2")) != expected


def test_aip_appendix_boundary_uses_its_own_heading_and_parent_ids():
    """Constructed siblings keep an ordinary h3 inside data availability."""
    from paper_fetch.models.codec import article_from_payload
    from tests.support.silverchair import build_html_payload

    html = """<article class="article-body"><h2>Results</h2>
    <p>The simulation showed the same general trend as the measured values.</p>
    <p>The two independent measurements remained in agreement over the observation period.</p>
    <h2 class="dataavailabilitystatement-title" id="data">Data availability</h2>
    <p>The data are available upon request.</p>
    <h3 class="section-title" id="detail">Appendix access</h3>
    <div class="article-section-wrapper" data-section-parent-id="detail"><p>Repository details.</p></div>
    <h3 class="appendix-title jumplink-heading" id="app">Additional derivation</h3>
    <div><div class="article-section-wrapper" data-section-parent-id="app"><p>First step.</p></div>
    <div class="article-section-wrapper" data-section-parent-id="app"><p>Second step.</p></div></div>
    <h2 class="backsection-title" id="end">Declarations</h2><p>Final note.</p></article>"""
    client = AipClient(None, {})
    payload = build_html_payload(client, html, AIP_STRUCTURE_LANDING, {})
    model = article_from_payload(client.to_article_model({}, payload).to_dict())
    _, data, detail, appendix, end = model.sections
    assert data.kind == detail.kind == "data_availability"
    assert detail.parent_id == data.section_id
    assert appendix.kind == appendix.region == "appendix"
    assert appendix.parent_id is None and appendix.source_heading_level == 3
    assert appendix.source_selector == "#app"
    assert [p.content[0].value for p in appendix.segments] == [
        "First step.",
        "Second step.",
    ]
    assert end.kind == "back_matter" and end.parent_id is None
    output = model.to_ai_markdown(asset_profile="all", max_tokens="full_text")
    assert output.index("Repository details.") < output.index("First step.")
    assert (
        output.index("First step.")
        < output.index("Second step.")
        < output.index("Final note.")
    )


def test_aip_math_verification_keeps_prime_counts_and_exponents():
    """Constructed prime groups isolate presentation from order and powers."""
    from bs4 import BeautifulSoup

    from tests.support.verification.formula_fidelity import _latex_symbols, _mathml

    math = BeautifulSoup(
        "<math><msup><mi>n</mi><mrow><mi>′</mi></mrow></msup><mo>+</mo>"
        "<msup><mi>m</mi><mrow><mi>′</mi><mi>′</mi></mrow></msup></math>",
        "lxml",
    ).math
    expected = tuple(_mathml(math))
    single = r"^{\mathrm{′}}"
    double = r"^{\mathrm{′}\mathrm{′}}"
    assert tuple(_latex_symbols("n" + single + "+m" + double)) == expected
    assert tuple(_latex_symbols("n" + double + "+m" + single)) != expected
    assert tuple(_latex_symbols("n" + single + "+m" + single)) != expected
    assert tuple(_latex_symbols("n" + single + "+m_" + double[1:])) != expected
    assert tuple(_latex_symbols(r"n^{\mathrm{′}2}")) == ("n", "^", "′", "2")


def test_aip_math_verification_preserves_bar_and_long_bidirectional_arrow():
    """Constructed MathML checks combining macrons and perpendicular superscripts."""
    from bs4 import BeautifulSoup

    from tests.support.verification.formula_fidelity import _latex_symbols, _mathml

    math = BeautifulSoup(
        '<math><mover accent="true"><mi>F</mi><mo>\u0304</mo></mover><mo>⟷</mo>'
        "<msup><mi>S</mi><mrow><mo>⊥</mo></mrow></msup></math>",
        "lxml",
    ).math
    expected = tuple(_mathml(math))
    assert expected == ("¯", "F", "⟷", "S", "^", "⊥")
    formula = r"\bar{F}\longleftrightarrow S^{\bot}"
    assert tuple(_latex_symbols(formula)) == expected
    for omitted in (r"\bar", "long", "^", r"\bot"):
        assert tuple(_latex_symbols(formula.replace(omitted, ""))) != expected


def test_aip_appendix_objects_follow_the_section_for_downloads(tmp_path):
    """Constructed appendices put a figure and table under a nested heading."""
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers.browser_workflow.asset_download import (
        plan_browser_asset_download,
    )
    from tests.support.silverchair import build_html_payload

    html = """<article class="article-body"><h2>Results</h2>
    <p>The measurements and the theoretical results showed agreement over two years.</p>
    <p>The data comprise two carefully calibrated sets of independent observations.</p>
    <p>Several controls were added to measure the precision of each observation and replayed in two further independent experiments.</p>
    <div class="fig-section" data-id="f1"><figure><img src="/main.png">
    <figcaption><p>Main observations.</p></figcaption></figure></div>
    <h2 class="dataavailabilitystatement-title" id="data">Data availability</h2>
    <p>The data are available upon request.</p>
    <h3 class="appendix-title" id="app1">Additional derivation</h3>
    <div class="article-section-wrapper" data-section-parent-id="app1"><p>Original derivation.</p></div>
    <h3 class="appendix-title" id="app2">Further measurements</h3>
    <div></div>
    <h4 id="child">Separated samples</h4>
    <div class="article-section-wrapper" data-section-parent-id="child">
    <div class="fig-section" data-id="f2"><figure><img src="/appendix.png">
    <figcaption><p>Additional observations.</p></figcaption></figure></div>
    <div class="table-wrap"><div class="table-wrap-title" id="t1">
    <span class="label">Table I</span></div><div class="table-overflow">
    <table><tr><td>Independent values</td></tr></table></div></div>
    </div></article>"""
    client = AipClient(None, {})
    raw = build_html_payload(client, html, AIP_STRUCTURE_LANDING, {})
    article = article_from_payload(client.to_article_model({}, raw).to_dict())
    main, _, first, second, child = article.sections
    assert first.source_scope_id != second.source_scope_id == child.source_scope_id
    assert child.parent_id == second.section_id and second.parent_id is None
    registry = article.object_registry
    figure, additional, table = registry.objects.values()
    assert figure.region == "body" and figure.section_id == main.section_id
    for obj in (additional, table):
        assert obj.region == "appendix" and obj.section_id == child.section_id
        assert obj.origins[0].region == "appendix"
    assert [row["section"] for row in registry.transfer_rows()] == [
        "body",
        "appendix",
        "appendix",
    ]
    for profile, expected in (
        ("none", []),
        ("body", [figure]),
        ("all", [figure, additional]),
    ):
        assets = client.inventory_for_profile(raw.content, profile)
        assert [item["object_id"] for item in assets if item["kind"] == "figure"] == [
            obj.object_id for obj in expected
        ]
        plan = plan_browser_asset_download(
            client=client,
            article_id=AIP_STRUCTURE_DOI,
            output_dir=tmp_path,
            asset_profile=profile,
            assets=assets,
        )
        assert [item["object_id"] for item in plan.body_assets] == [
            o.object_id for o in expected
        ]
        assert not plan.supplementary_assets
        output = article.to_ai_markdown(asset_profile=profile, max_tokens="full_text")
        assert output.count("Additional observations.") == 1
        assert output.count("Independent values") == 1


def test_aip_math_verification_distinguishes_star_and_quantifiers():
    """Constructed operators keep the star, asterisk and quantifiers distinct."""
    from bs4 import BeautifulSoup

    from tests.support.verification.formula_fidelity import _latex_symbols, _mathml

    math = BeautifulSoup(
        "<math><mo>∃</mo><mi>r</mi><mo>=</mo><msup><mi>R</mi><mo>⋆</mo></msup></math>",
        "lxml",
    ).math
    expected = tuple(_mathml(math))
    assert expected == ("∃", "r", "=", "R", "^", "⋆")
    assert tuple(_latex_symbols(r"\exists r=R^{\star}")) == expected
    assert tuple(_latex_symbols(r"\exists r=R^{\ast}")) != expected
    assert tuple(_latex_symbols(r"\forall r=R^{\star}")) != expected


def test_aip_reference_uses_printed_doi_only_for_an_empty_resolver_target():
    """Constructed AIP citation links isolate an empty DOI target from valid URLs."""
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import Link, walk_content
    from tests.support.silverchair import build_html_payload
    from tests.support.verification.source_audit import audit_source

    printed = "https://doi.org/10.5281/zenodo.12345"
    existing = "https://doi.org/10.5281/zenodo.98765"
    repository = "https://example.org/data"
    resolver = "https://doi.org/"
    for href, label, kind, expected in (
        (resolver, printed, "link-doi", printed),
        (existing, printed, "link-doi", existing),
        (repository, printed, "link-doi", repository),
        (resolver, printed, "link-uri", resolver),
        (resolver, "DOI", "link-doi", resolver),
        (resolver, "https://doi.org.example/10.5281/other", "link-doi", resolver),
    ):
        html = f"""<article class="article-body"><h2>Results</h2>
        <p>The temperature measurements were repeated over a longer period to correct for fluctuations.</p>
        <p>We recorded the results separately for each sample, retaining the complete record for analysis.</p>
        <div class="ref-list"><div class="ref"><div class="ref-content">
        <span class="label">1.</span><div class="ref-body"><div class="citation mixed-citation">
        Researcher (2023). Dataset. <a class="link link-uri" href="{repository}">Code</a>
        <a class="link {kind}" href="{href}">{label}</a></div></div></div></div></div></article>"""
        client = AipClient(None, {})
        raw = build_html_payload(client, html, AIP_STRUCTURE_LANDING, {})
        model = article_from_payload(client.to_article_model({}, raw).to_dict())
        (ref,) = model.references
        assert [
            x.destination for x in walk_content(ref.segments) if isinstance(x, Link)
        ] == [repository, expected]
        if expected in (printed, existing):
            assert ref.raw_identifier == ref.rendered_target == expected
            assert ref.doi == ref.canonical_doi == expected.removeprefix(resolver)
            output = model.to_ai_markdown(
                asset_profile="none", max_tokens="full_text", include_refs="all"
            )
            assert f"]({expected})" in output and f"]({repository})" in output
            assert not audit_source(raw.content, model)["checks"]["issues"]


def test_aip_sici_reference_keeps_the_empty_fragment_in_the_published_link():
    """Reference 55 of 10.1063/5.0156691 ends its resolver URL in a hash."""
    from tests.support.silverchair import build_html_payload
    from tests.support.verification.fidelity import Checks
    from tests.support.verification.markdown_evidence import check_reference
    from tests.support.verification.source_audit import audit_source

    address = "https://doi.org/10.1002/1521-396X(200112)188:2&lt;575::AID-PSSA575&gt;3.0.CO;2-#"
    html = f"""<article class="article-body"><h2>Results</h2>
    <p>The sample temperatures followed the daily cycle of the reference readings.</p>
    <p>Both experiments gave consistent values for the material throughout the second week.</p>
    <div class="ref-list"><div class="ref"><div class="ref-content">
    <span class="label">55.</span><div class="ref-body"><div class="citation mixed-citation">
    Author (2001).<div class="pub-id-doi"><a href="{address}">{address}</a></div>
    </div></div></div></div></div></article>"""
    client = AipClient(None, {})
    raw = build_html_payload(client, html, AIP_STRUCTURE_LANDING, {})
    article = client.to_article_model({}, raw)
    [ref] = article.references
    assert ref.raw.endswith("%3E3.0.CO;2-#)")
    assert not audit_source(raw.content, article)["checks"]["issues"]
    for ending in ("#", "", "#other"):
        checks = Checks()
        value = ref.raw.removesuffix("#)") + ending + ")"
        check_reference(checks, ref, value, source="ref", target="body.md")
        if ending == "#":
            assert not checks.issues
        else:
            assert "reference_target_mismatch" in checks.codes("G4")


def test_aip_author_statement_follows_explicit_legacy_heading_links():
    """Constructed source aliases must match the original heading in source order."""
    from paper_fetch.models.codec import article_from_payload
    from tests.support.silverchair import build_html_payload
    from tests.support.verification.source_audit import audit_source

    html = """<article class="article-body"><div class="widget-ArticleFulltext">
    <h2>Results</h2><h3 id="sec1" data-legacyid="sA">Measurements</h3>
    <p>The measurements cover several different experiments, with controls repeated in each case.</p>
    <h4 id="sec2" data-legacyid="sB">Analysis</h4>
    <p>The results were independently assessed using the calibration records for all original samples.</p>
    <h2 id="author" class="backsection-title">Author contributions</h2>
    <div class="article-section-wrapper" data-section-parent-id="author" id="notice"><p>
    <strong>Analyses:</strong> A.B. <a class="js-jumplink" href="#sB">II</a>
    and C.D. <a class="sectionLink xref-sec js-sec-jumplink" href="#sA">I</a>.</p></div></div></article>"""
    client = AipClient(None, {})
    raw = build_html_payload(client, html, AIP_STRUCTURE_LANDING, {})
    model = article_from_payload(client.to_article_model({}, raw).to_dict())
    (note,) = model.metadata.contributions
    assert note.links == [
        AIP_STRUCTURE_LANDING + "#sec2",
        AIP_STRUCTURE_LANDING + "#sec1",
    ]

    def issues():
        return [x["code"] for x in audit_source(raw.content, model)["checks"]["issues"]]

    assert "attribution_mismatch" not in issues()
    note.links.reverse()
    assert "attribution_mismatch" in issues()
