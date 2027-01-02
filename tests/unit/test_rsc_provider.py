from __future__ import annotations

from unittest.mock import Mock

import pytest

from paper_fetch.auth import browser_auth_provider_names
from paper_fetch.http import HttpTransport, RequestFailure
from paper_fetch.provider_catalog import provider_for_source, provider_routes
from paper_fetch.providers import rsc
from paper_fetch.providers._pdf_common import PdfFetchFailure
from paper_fetch.providers.base import ProviderFailure
from paper_fetch.providers.browser_runtime.types import (
    BrowserFetchedHtml,
    BrowserRuntimeConfig,
)
from paper_fetch.providers.crossref import CrossrefClient
from paper_fetch.publisher_identity import infer_provider_from_publisher
from paper_fetch.quality.access_boundary import CONFIRMED_PAYWALL, raise_for_paywall
from paper_fetch.resolve import query as resolver
from paper_fetch.runtime import RuntimeContext
from paper_fetch.service import fetch_paper
from paper_fetch.workflow.types import FetchStrategy
from tests.support._browser_workflow_deps import install_browser_workflow_deps

DOI = "10.1039/d5gc03562g"
TITLE = "A study of heterogeneous photocatalytic reactions"
LEGACY = "https://pubs.rsc.org/en/content/articlelanding/2025/gc/D5GC03562G"
ARTICLE = "https://pubs.rsc.org/gc/article/28/1/309/894100/article-title"
CITATION_PDF = "https://pubs.rsc.org/gc/article-pdf/28/1/309/10402405/d5gc03562g.pdf"
CROSSREF_PDF = "http://pubs.rsc.org/en/content/articlepdf/2026/GC/D5GC03562G"
DERIVED_PDF = "https://pubs.rsc.org/en/content/articlepdf/2025/gc/D5GC03562G"
SUPPLEMENT = "https://pubs.rsc.org/gc/article-supplement/894100/pdf/d5gc03562g1_suppl/"
ABSTRACT = "The authors describe the goals of the study."
PAGE = f"""
<meta name="citation_doi" content="{DOI}">
<meta name="citation_title" content="{TITLE}">
<meta name="citation_pdf_url" content="{SUPPLEMENT}">
<meta name="citation_pdf_url" content="{CITATION_PDF}">
<div class="article-body"><div class="widget-ArticleFulltext">
<div class="article-section-wrapper"><section class="abstract"><p>{ABSTRACT}</p></section></div>
</div></div><a href="{SUPPLEMENT}">Supplementary information (PDF)</a>
"""
PAYWALL = (
    PAGE
    + '<div class="widget-ArticlePaywall">You do not have access to this article.</div>'
)


def _browser_page(html: str, url: str = ARTICLE) -> BrowserFetchedHtml:
    return BrowserFetchedHtml(
        source_url=url,
        final_url=url,
        html=html,
        response_status=200,
        response_headers={},
        title=TITLE,
        summary="",
        browser_context_seed={"browser_final_url": url},
    )


@pytest.mark.parametrize("query, kind", [(DOI.upper(), "doi"), (LEGACY, "url")])
def test_doi_and_legacy_url_route_without_a_request(query, kind) -> None:
    transport = Mock(spec=HttpTransport)
    resolved = resolver.resolve_query(query, transport=transport, env={})
    assert (resolved.doi, resolved.provider_hint, resolved.query_kind) == (
        DOI,
        "rsc",
        kind,
    )
    assert not transport.mock_calls
    assert infer_provider_from_publisher("Royal Society of Chemistry (RSC)") == "rsc"
    assert [route.name for route in provider_routes("rsc")] == [
        "metadata",
        "browser_html",
        "browser_pdf",
        "assets",
    ]
    assert provider_for_source("rsc_html") == provider_for_source("rsc_pdf") == "rsc"
    assert "rsc" in browser_auth_provider_names()


@pytest.mark.parametrize("http_has_doi", [True, False])
def test_silverchair_url_uses_browser_only_when_http_lacks_doi(
    monkeypatch, http_has_doi
) -> None:
    html = PAGE if http_has_doi else "<title>Single Sign-On</title>"
    transport = Mock(spec=HttpTransport)
    transport.request.return_value = {
        "url": ARTICLE,
        "status_code": 200,
        "headers": {"content-type": "text/html"},
        "body": html.encode(),
    }
    browser = Mock(return_value=_browser_page(PAGE))
    monkeypatch.setattr(rsc, "ensure_runtime_ready", Mock())
    monkeypatch.setattr(rsc, "fetch_html_with_browser", browser)
    resolved = resolver.resolve_query(ARTICLE, transport=transport, env={})
    assert (resolved.doi, resolved.landing_url, resolved.provider_hint) == (
        DOI,
        ARTICLE,
        "rsc",
    )
    assert browser.call_count == (0 if http_has_doi else 1)
    if not http_has_doi:
        assert browser.call_args.args == ([ARTICLE],)


def test_silverchair_resolver_rejects_offsite_citation_doi(monkeypatch) -> None:
    transport = Mock(spec=HttpTransport)
    transport.request.side_effect = RequestFailure(403, "Forbidden", url=ARTICLE)
    browser = Mock(
        return_value=_browser_page(PAGE, "https://sso.example.org/gc/article/894100")
    )
    monkeypatch.setattr(rsc, "ensure_runtime_ready", Mock())
    monkeypatch.setattr(rsc, "fetch_html_with_browser", browser)
    with pytest.raises(ProviderFailure, match="Failed to fetch landing page"):
        resolver.resolve_query(ARTICLE, transport=transport, env={})
    browser.assert_called_once()


def test_rsc_pdf_candidates_and_public_abstract_fallback(tmp_path) -> None:
    transport = Mock(spec=HttpTransport)
    client = rsc.RscClient(transport, {})
    html = Mock(return_value=_browser_page(PAGE))
    pdf = Mock(side_effect=PdfFetchFailure("downloaded_file_not_pdf", "PDF failed"))
    warm = Mock()
    install_browser_workflow_deps(
        client,
        load_runtime_config=Mock(
            return_value=BrowserRuntimeConfig(
                "rsc",
                DOI,
                tmp_path,
                True,
                None,
            )
        ),
        fetch_html_with_browser=html,
        ensure_runtime_ready=Mock(),
        fetch_pdf_with_browser=pdf,
        warm_browser_context=warm,
    )
    crossref = CrossrefClient(transport, {})
    crossref.fetch_metadata = Mock(
        return_value={
            "doi": DOI,
            "title": TITLE,
            "publisher": "Royal Society of Chemistry (RSC)",
            "landing_page_url": ARTICLE,
            "fulltext_links": [{"url": SUPPLEMENT}, {"url": CROSSREF_PDF}],
        }
    )
    with RuntimeContext(
        env={},
        transport=transport,
        clients={"rsc": client, "crossref": crossref},
        artifact_mode="none",
        download_dir=tmp_path,
    ) as context:
        result = fetch_paper(LEGACY, modes={"article"}, context=context)
    assert result.article.source == "rsc_html"
    assert result.article.quality.content_kind == "abstract_only"
    assert result.article.metadata.abstract == ABSTRACT
    assert not result.article.quality.has_fulltext
    assert html.call_args.args[0] == [
        LEGACY.replace("articlelanding", "articlehtml"),
        ARTICLE,
        f"https://doi.org/{DOI}",
    ]
    assert pdf.call_args.args[0] == [CITATION_PDF, CROSSREF_PDF, DERIVED_PDF]
    assert pdf.call_args.kwargs["request"].browser_only
    assert pdf.call_args.kwargs["seed_urls"] is None
    assert pdf.call_args.kwargs["request"].expected_identity == {
        "doi": DOI,
        "title": TITLE,
    }
    warm.assert_not_called()
    assert (
        client.pdf_candidates_from_html(
            PAGE.replace(DOI, "10.1039/d5gc00000a"),
            ARTICLE,
            doi=DOI,
        )
        == []
    )


def test_confirmed_rsc_paywall_short_circuits_pdf_and_keeps_article_metadata(
    tmp_path,
) -> None:
    client = rsc.RscClient(Mock(spec=HttpTransport), {})
    html = Mock(return_value=_browser_page(PAYWALL))
    pdf = Mock()
    install_browser_workflow_deps(
        client,
        load_runtime_config=Mock(
            return_value=BrowserRuntimeConfig(
                "rsc",
                DOI,
                tmp_path,
                True,
                None,
            )
        ),
        fetch_html_with_browser=html,
        ensure_runtime_ready=Mock(),
        fetch_pdf_with_browser=pdf,
    )
    result = client.fetch_result(DOI, {"doi": DOI, "landing_page_url": ARTICLE}, None)
    assert result.article.source == "rsc_html"
    assert result.article.quality.content_kind == "abstract_only"
    assert result.article.metadata.abstract == ABSTRACT
    assert result.article.metadata.title == TITLE
    assert any(event.code == CONFIRMED_PAYWALL for event in result.article.trace)
    html.assert_called_once()
    pdf.assert_not_called()


def test_new_url_paywall_stops_retrieval_during_resolution(
    tmp_path, monkeypatch
) -> None:
    transport = Mock(spec=HttpTransport)
    transport.request.return_value = {
        "url": ARTICLE,
        "status_code": 200,
        "headers": {"content-type": "text/html"},
        "body": b"<title>Single Sign-On</title>",
    }
    client = rsc.RscClient(transport, {})
    fulltext_html = Mock()
    crossref = Mock()
    install_browser_workflow_deps(client, fetch_html_with_browser=fulltext_html)
    with pytest.raises(ProviderFailure) as failure:
        raise_for_paywall(PAYWALL, source_url=ARTICLE, provider="rsc")
    browser = Mock(side_effect=failure.value)
    monkeypatch.setattr(rsc, "ensure_runtime_ready", Mock())
    monkeypatch.setattr(rsc, "fetch_html_with_browser", browser)
    with RuntimeContext(
        env={},
        transport=transport,
        clients={"rsc": client, "crossref": crossref},
        artifact_mode="none",
        download_dir=tmp_path,
    ) as context:
        result = fetch_paper(
            ARTICLE, modes={"article"}, strategy=FetchStrategy(), context=context
        )
    assert result.article.doi == DOI
    assert result.article.quality.content_kind == "abstract_only"
    assert result.article.metadata.abstract == ABSTRACT
    assert any(event.code == CONFIRMED_PAYWALL for event in result.article.trace)
    browser.assert_called_once()
    crossref.fetch_metadata.assert_not_called()
    fulltext_html.assert_not_called()


def test_flat_headings_parent_continuations_and_group_notes_survive_round_trip():
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers.base import ProviderContent, RawFulltextPayload

    html = f"""<meta name="citation_doi" content="{DOI}"><meta name="citation_title" content="{TITLE}">
    <div class="article-body"><div class="widget-ArticleFulltext"><div class="widget-items" data-widgetname="ArticleFulltext">
      <section class="abstract" lang="en"><p>Same abstract.</p></section>
      <section class="abstract" lang="fr"><p>Same abstract.</p></section>
      <h2 id="owner" class="section-title jumplink-heading">References</h2>
      <div data-section-parent-id="owner"><p class="my-metrics-panel">The authors studied how permissions and download options influence the use of scientific data across two independent cohorts.</p></div>
      <div><span><h3 id="child" class="section-title jumplink-heading">References</h3></span></div>
      <div data-section-parent-id="child"><blockquote>Open figure viewer</blockquote></div>
      <div data-section-parent-id="owner"><ul><li>Parent continuation</li></ul></div>
      <h3 id="other" class="section-title jumplink-heading">References</h3>
      <div hidden><p>Hidden research note.</p></div>
      <div class="fig-section" data-id="a"><div class="graphic-wrap"><img class="content-image" src="/same.png" path-from-xml="a.png"></div><div class="fig-caption"><p>A caption.</p></div></div>
      <div class="fig-modal" content-id="a"><div class="graphic-wrap"><img class="content-image" src="/same.png" path-from-xml="a.png"><p>Viewer-only provenance.</p></div><div class="fig-caption"><p>A caption.</p></div><a class="close-reveal-modal">Close dialog</a></div>
      <div class="fig-section" data-id="b"><div class="graphic-wrap"><img class="content-image" src="/same.png" path-from-xml="b.png"></div><div class="fig-caption"><p>A caption.</p></div></div>
      <div class="table-wrap"><div class="table-overflow"><table><tr><th>Measure</th></tr><tr><td>Value from original grid</td></tr></table></div>
      <div class="table-modal"><table aria-hidden="true"><caption>Viewer-only table annotation.</caption><tr><th>Measure</th></tr><tr><td>Value from original grid</td></tr></table></div></div>
      <div class="permissionstatement-section-wrapper"><p>Permissions in the experiment.</p></div>
      <h2 class="backreferences-title jumplink-heading" id="bib">References</h2><div class="ref-list js-splitview-ref-list">
        <div class="ref-list"><span class="label title-label">Background sources</span><p>Group introduction.</p><div class="ref"><div class="ref-content"><span class="label">1.</span><div class="ref-body"><div class="citation"><a href="/paper">Download citation</a></div><span class="ref-note">This is a note on the first citation.</span></div></div></div><p>The authors' separate bibliography note.</p></div>
        <div class="ref-list"><p>Additional note beside an empty entry.</p><div class="ref"><div class="ref-content"><div class="ref-body"></div></div></div></div>
      </div>
    </div></div></div>"""
    client = rsc.RscClient(None, {})
    markdown, extraction = client.extract_markdown(html, ARTICLE, metadata={"doi": DOI})
    payload = RawFulltextPayload(
        provider="rsc",
        content=ProviderContent(
            route_kind="html",
            route_name="browser_html",
            source_url=ARTICLE,
            content_type="text/html",
            body=html.encode(),
            markdown_text=markdown,
            extracted_assets=extraction["extracted_assets"],
            body_sections=extraction.pop("body_sections"),
            diagnostics={
                "extraction": extraction,
                "availability_diagnostics": extraction["availability_diagnostics"],
            },
        ),
    )
    with RuntimeContext(env={}, asset_profile="all") as context:
        model = article_from_payload(
            client.to_article_model({"doi": DOI}, payload, context=context).to_dict()
        )
    output = model.to_ai_markdown(
        include_refs="all", max_tokens="full_text", asset_profile="all"
    )
    assert [s.language for s in model.sections if s.kind == "abstract"] == ["en", "fr"]
    assert [
        s.source_selector for s in model.sections if s.kind == "body" and s.text
    ] == ["#owner", "#child", "#owner", "#other"]
    assert (
        output.count("Same abstract.")
        == output.count("A caption.")
        == output.count("![Figure](")
        == 2
    )
    assert (
        len({asset.anchor_key for asset in model.assets if asset.kind == "figure"}) == 2
    )
    assert [s.heading for s in model.sections if s.kind == "body" and s.heading] == [
        "References"
    ] * 3
    assert "Close dialog" not in output and "> Open figure viewer" in output
    assert (
        "Hidden research note." in output and "Permissions in the experiment." in output
    )
    assert output.count("Viewer-only provenance.") == 1
    assert (
        output.count("Viewer-only table annotation.")
        == output.count("Value from original grid")
        == 1
    )
    assert [s.text for s in model.sections if s.kind == "back_matter"] == [
        "Permissions in the experiment.",
        "Background sources\n\nThe authors' separate bibliography note.\n\nAdditional note beside an empty entry.",
    ]
    assert model.references[0].group_intro == "Group introduction."
    assert "This is a note on the first citation." in model.references[0].raw
    assert output.count("Group introduction.") == 1
    assert output.index("Group introduction.") < output.index("[Download citation]")


def test_preview_with_supplements_and_only_public_abstract_or_appendix():
    from paper_fetch.extraction.html.signals import HtmlExtractionFailure

    html = f"""<meta name="citation_doi" content="{DOI}"><div class="article-body">
        <section class="abstract" lang="fr"><p>Public abstract.</p></section>
        <div class="widget-ArticleDataSupplements"><h2>An attachment</h2><p>{"Attachment sentence. " * 30}</p></div></div>"""
    client = rsc.RscClient(None, {})
    with pytest.raises(HtmlExtractionFailure) as failure:
        client.extract_markdown(html, ARTICLE, metadata={"doi": DOI})
    markdown, fields = failure.value.partial_extraction
    assert fields["abstract_sections"][0].language == "fr"
    assert "Public abstract." in markdown and "Attachment sentence." in markdown
    assert not fields["availability_diagnostics"]["accepted"]


def _constructed_article(
    fragment, *, head="", outline="", methods=True, metadata=None, citation=TITLE
):
    """Constructed Silverchair fragments with a confirmed RSC research paragraph."""
    from paper_fetch.models.codec import article_from_payload
    from tests.support.silverchair import build_html_payload

    opening = """
        <h2 id="work" class="section-title jumplink-heading">Methods</h2>
        <div><div class="article-section-wrapper" data-section-parent-id="work">
          <p>The experiments measure the interaction between applied voltage and observed current in a series of independent assays.</p>
        </div></div>"""
    html = f"""<meta name="citation_doi" content="{DOI}"><meta name="citation_title" content="{citation}">{head}
      {outline}
      <div class="article-body"><div class="widget-ArticleFulltext">
      <div class="widget-items" data-widgetname="ArticleFulltext">
        {opening if methods else ""}{fragment}
      </div></div></div>"""
    client = rsc.RscClient(None, {})
    meta = {"doi": DOI, **(metadata or {})}
    raw = build_html_payload(client, html, ARTICLE, meta)
    with RuntimeContext(env={}, asset_profile="all") as ctx:
        article = client.to_article_model(meta, raw, context=ctx)
    return article_from_payload(article.to_dict())


def test_constructed_license_badge_requires_an_adjacent_written_statement():
    from bs4 import BeautifulSoup

    from paper_fetch.extraction.source_ledger import Resource
    from tests.support.verification.observations import _metadata

    older = "https://creativecommons.org/licenses/by/3.0/"
    newer = "https://creativecommons.org/licenses/by/4.0"
    statement = f'<div class="license"><div class="license-p"><a href="{older}">CC BY 3</a></div></div>'
    badge = f"""<div class="license license-creative-commons hide">
       <div class="license-icon-wrap"><a href="{newer}"><img class="license-icon"></a></div></div>"""
    for preceding, expected in (
        (statement, [older]),
        ("", [newer]),
        (statement.replace("CC BY 3", ""), [older, newer]),
        (statement + "<p>Separate material.</p>", [older, newer]),
    ):
        fragment = (
            f'<div class="permissionstatement-section-wrapper">{preceding}{badge}</div>'
        )
        assert _constructed_article(fragment).metadata.license_urls == expected
        page = BeautifulSoup(fragment, "lxml")
        for url in (ARTICLE, "https://example.org/"):
            source = Resource("primary", "html", fragment.encode(), url)
            observed = [
                fact.value
                for a in page.select("a[href]")
                for fact in _metadata(a, "/a", source)
            ]
            assert observed == (
                expected if url == ARTICLE else [a["href"] for a in page.select("a")]
            )


def test_constructed_empty_math_slot_only_pairs_with_the_next_native_symbol():
    from bs4 import BeautifulSoup

    from tests.support.verification.inline_fidelity import source_events

    slot = '<span class="mathFormula"></span>'
    native = "<math><mi>b</mi></math>"
    fragment = f"""<div class="article-section-wrapper"><p>{slot}{native} x {slot}, y
      <span class="mathFormula" id="marked"></span>{native} z <span class="mathFormula">x</span>{native}</p></div>"""
    paragraph = BeautifulSoup(fragment, "lxml").p
    for url in (ARTICLE, "https://example.org/"):
        names = [
            node.name for kind, node in source_events(paragraph, url) if kind == "math"
        ]
        assert names == ([] if url == ARTICLE else ["span"]) + [
            "math",
            "span",
            "span",
            "math",
            "span",
            "math",
        ]
    article = _constructed_article(fragment)
    output = article.to_ai_markdown(max_tokens="full_text")
    assert output.count("$b$") == 3
    assert output.count("[Formula unavailable]") == 2
    assert "z x$b$" in output


def test_constructed_heading_and_unnumbered_display_keep_distinct_image_roles():
    def graphic(i, section, path):
        return f"""<p>Equation</p><div class="fig-graphic" id="ugt{i}">
        <a class="jumplink-placeholder" data-sectionid="{section}" data-filename="{path}">
        <img class="content-image js-graphic-position-anchor" path-from-xml="r-t{i}.tif" src="/same.png">
        </a></div>where <em>J</em><sub>{i}</sub> is the current."""

    article = _constructed_article(
        f"""<h4 id="mark" class="section-title jumplink-heading">Label
          <img class="content-image" path-from-xml="r-t5.tif" src="/same.png"> and
          <img class="content-image" path-from-xml="r-u5.tif" src="/same.png"></h4>
        <div><div class="article-section-wrapper" id="1-content" data-section-parent-id="mark">
          {graphic(1, 1, "r-t1.tif")}{graphic(2, 2, "r-t2.tif")}{graphic(3, 1, "r-t4.tif")}
        </div></div>
        <h4 id="other" class="section-title jumplink-heading">Unrelated
          <img class="content-image" path-from-xml="r-t5.tif" src="/same.png"></h4>
        <div><div class="article-section-wrapper" data-section-parent-id="absent"><p>Separate analysis.</p></div></div>"""
    )
    objects = list(article.object_registry.objects.values())
    assert [obj.kind for obj in objects] == [
        "formula",
        "figure",
        "formula",
        "figure",
        "figure",
        "figure",
    ]
    assert all(obj.section_id == article.sections[1].section_id for obj in objects[:5])
    assert objects[-1].section_id == article.sections[2].section_id
    output = article.to_ai_markdown(max_tokens="full_text", asset_profile="all")
    assert output.count("![Formula](") == 2 and output.count("![Figure](") == 4
    for i in (1, 2, 3):
        assert output.count(f"where *J*<sub>{i}</sub> is the current.") == 1


def test_constructed_end_declaration_requires_its_panel_and_boundary():
    def heading(key, owner):
        return f"""<h2 class="section-title jumplink-heading" id="{key}"
        data-section-title="Conflicts of interest">Conflicts of interest</h2>
        <div><div class="article-section-wrapper" data-section-parent-id="{owner}"><p>Part {key}.</p></div></div>"""

    article = _constructed_article(
        heading("study", "study")
        + heading("part", "other")
        + '<h2 class="dataavailabilitystatement-title jumplink-heading" id="db">Data</h2><p>Evidence.</p>'
        + heading("final", "final")
        + '<h2 class="backacknowledgements-title jumplink-heading" id="end">Thanks</h2><p>Research support.</p>'
    )
    assert [(s.kind, s.text) for s in article.sections[1:]] == [
        ("body", "Part study."),
        ("body", "Part part."),
        ("data_availability", "Evidence."),
        ("back_matter", "Part final."),
        ("back_matter", "Research support."),
    ]
    assert (
        article.to_ai_markdown(max_tokens="full_text").count("## Conflicts of interest")
        == 3
    )


@pytest.mark.parametrize(
    "change",
    [
        "",
        "different_id",
        "different_path",
        "different_alt",
        "extra_text",
        "other_column",
        "both_headers",
        "header_only_in_viewer",
    ],
)
def test_constructed_table_graphic_needs_a_matching_viewer_cell(change):
    from bs4 import BeautifulSoup

    from tests.support.verification.observations import _same_grid

    identifier = "other" if change == "different_id" else "ugr1"
    path = "other.tif" if change == "different_path" else "r-u1.tif"
    alt = "Other product" if change == "different_alt" else "Product"
    extra = "Viewer-only annotation" if change == "extra_text" else ""
    primary_tag = "th" if change == "both_headers" else "td"
    viewer_tag = "th" if change in ("both_headers", "header_only_in_viewer") else "td"
    viewer_cell = f'<{viewer_tag}><graphic position="anchor" id="{identifier}" href="{path}"><alt-text>{alt}</alt-text></graphic>{extra}</{viewer_tag}>'
    other_cell = "<td>Value</td>"
    viewer_row = (
        other_cell + viewer_cell
        if change == "other_column"
        else viewer_cell + other_cell
    )
    fragment = f"""<div class="table-wrap"><div class="table-overflow"><table>
        <tr><{primary_tag}><div class="fig-graphic" id="ugr1"><a class="jumplink-placeholder" data-filename="r-u1.tif">
        <img class="content-image js-graphic-position-anchor" src="/r-u1.png" path-from-xml="r-u1.tif" alt="Product">
        </a></div></{primary_tag}>{other_cell}</tr></table></div>
        <div class="table-modal"><table><tr>{viewer_row}</tr></table></div></div>"""
    source, viewer = BeautifulSoup(fragment, "lxml").select("table")
    duplicate = change in ("", "both_headers")
    assert _same_grid(source, viewer, ARTICLE) is duplicate
    assert not _same_grid(source, viewer, "https://example.org/")
    article = _constructed_article(fragment)
    objects = list(article.object_registry.objects.values())
    table = next(obj for obj in objects if obj.kind == "table")
    count = 1 if duplicate else 2
    assert len(table.parts) == count
    assert sum(obj.kind == "table_graphic" for obj in objects) == count
    output = article.to_ai_markdown(max_tokens="full_text", asset_profile="all")
    assert output.count("Value") == count
    if extra:
        assert output.count(extra) == 1


def test_constructed_truncated_article_requires_an_unresolved_outline_tail():
    from paper_fetch.extraction.html.signals import HtmlExtractionFailure

    def link(key, kind):
        return f"""<li class="section-jump-link {kind}"><div class="section-jump-link__link-wrap">
          <a class="jumplink scrollTo" href="#{key}">Item {key}</a></div></li>"""

    outline = (
        '<div class="widget-ArticleJumpLinks"><ul class="jumplink-list">'
        + link(1, "section-section-jumplink")
        + link(2, "section-section-jumplink")
        + link(3, "backreferences-section-jumplink")
        + "</ul></div>"
    )
    head = '<meta name="citation_reference" content="A source record.">'
    start = """<h2 id="1" class="section-title jumplink-heading">Results</h2>
       <div class="article-section-wrapper" data-section-parent-id="1">
       <p>Preserve the partial measurements <sup><a class="xref-bibr" data-modal-source-id="r1">1</a></sup>.</p></div>"""
    with pytest.raises(HtmlExtractionFailure) as failure:
        _constructed_article(start, head=head, outline=outline)
    markdown, fields = failure.value.partial_extraction
    assert fields["availability_diagnostics"]["reason"] == "insufficient_body"
    assert "Preserve the partial measurements" in markdown
    # A missing menu, one broken jump or a present bibliography is insufficient.
    for menu, content in (
        ("", start),
        (
            outline,
            start
            + '<h2 id="3" class="backreferences-title jumplink-heading">References</h2>',
        ),
        (
            outline,
            start
            + '<h2 id="2" class="section-title jumplink-heading">Conclusions</h2><p>Results.</p>',
        ),
        (
            outline,
            start
            + '<div class="js-splitview-ref-list"><div class="ref"><div class="ref-content"><div class="ref-body">A source record.</div></div></div></div>',
        ),
    ):
        article = _constructed_article(content, head=head, outline=menu)
        assert article.quality.has_fulltext
        assert "Preserve the partial measurements" in article.to_ai_markdown(
            max_tokens="full_text"
        )


@pytest.mark.parametrize("glyph, paired", [("σ", True), ("τ", True), ("σ", False)])
def test_constructed_mathjax_accent_keeps_independent_visible_symbols(glyph, paired):
    from paper_fetch.models.segments import MathInline, Text, walk_content

    assistive = """<mjx-assistive-mml><math><mrow><mover accent="true"><mrow>
        <mtext>σ</mtext></mrow><mo>̂</mo></mover></mrow></math></mjx-assistive-mml>"""
    fragment = f"""<div class="article-section-wrapper"><div class="block-child-p">
      Estimate <span class="mathFormula"></span><mjx-container class="MathJax">
      <mjx-math aria-hidden="true"><mjx-mover><mjx-mtext><mjx-utext>{glyph}</mjx-utext></mjx-mtext>
      </mjx-mover></mjx-math>{assistive if paired else ""}</mjx-container> in context.
    </div></div>"""
    article = _constructed_article(fragment)
    sequence = list(walk_content(article.sections[0].segments))
    visible = "".join(node.value for node in sequence if isinstance(node, Text))
    assert (glyph in visible) is (not paired or glyph != "σ")
    output = article.to_ai_markdown(max_tokens="full_text")
    assert ("[Formula unavailable]" in output) is (not paired)
    if paired:
        [symbol] = [node for node in sequence if isinstance(node, MathInline)]
        assert "σ" in symbol.latex and output.count(symbol.latex) == 1


@pytest.mark.parametrize("owner, caption", [("b", True), ("other", True), ("b", False)])
def test_constructed_portrait_and_biography_have_a_distinct_parent(owner, caption):
    label = '<div class="caption graphic-caption"><p>Test author</p></div>'
    article = _constructed_article(
        f"""<h2 class="backacknowledgements-title jumplink-heading" id="a">Acknowledgements</h2>
        <div><div class="article-section-wrapper" data-section-parent-id="a"><p>Thanks to the group.</p></div>
        <div id="2-content" class="article-section-wrapper" data-section-parent-id="b">
          <div class="fig-graphic" id="plt1"><a class="jumplink-placeholder" data-sectionid="2" data-filename="r-p1.tif">
          <img class="content-image" path-from-xml="r-p1.tif" src="/portrait.png"></a></div>
          {label if caption else ""}
        </div><div class="article-section-wrapper" data-section-parent-id="{owner}"><p>Biographical details.</p></div></div>
        <h2 id="refs" class="backreferences-title jumplink-heading">References</h2>
        <div class="js-splitview-ref-list"><p>Source note.</p></div>"""
    )
    [portrait] = article.object_registry.objects.values()
    if owner == "b" and caption:
        [profile] = [s for s in article.sections if s.section_id == portrait.section_id]
        assert profile.kind == portrait.region == "back_matter"
        assert not (profile.parent_id or profile.heading or profile.continuation_of)
        assert "Biographical details." in profile.text
        assert len(portrait.rich_caption) == 1
        assert article.sections[1].text == "Thanks to the group."
    else:
        assert not portrait.rich_caption
    output = article.to_ai_markdown(max_tokens="full_text", asset_profile="all")
    assert output.count("Test author") == int(caption)
    assert output.count("Biographical details.") == output.count("portrait.png") == 1
    assert (
        output.index("Thanks to the group.")
        < output.index("portrait.png")
        < output.index("Biographical details.")
        < output.index("Source note.")
    )


def test_constructed_unheaded_body_is_a_sibling_of_the_next_heading():
    article = _constructed_article(
        """<div class="article-metadata-panel"></div>
        <div class="article-section-wrapper" id="first" data-section-parent-id="group">
          <p>Start of the study.</p></div>
        <div class="text-break"></div>
        <div class="article-section-wrapper" data-section-parent-id="group">
          <p>End of the study.</p></div>
        <h2 id="next" class="section-title jumplink-heading">Conclusions</h2>
        <div><div class="article-section-wrapper" data-section-parent-id="next">
          <p>The measured voltage in the second group remained constant during the experiment.</p></div></div>""",
        methods=False,
    )
    opening, conclusion = article.sections[-2:]
    assert opening.kind == conclusion.kind == "body"
    assert opening.level == conclusion.level == 2
    assert opening.parent_id is None and conclusion.parent_id is None
    assert not opening.heading and conclusion.heading == "Conclusions"
    assert opening.source_selector == "#first"
    assert opening.text == "Start of the study.\n\nEnd of the study."
    assert conclusion.text.startswith("The measured voltage")


def test_constructed_partial_bibliography_needs_an_exact_cited_prefix_and_missing_note():
    from paper_fetch.extraction.html.signals import HtmlExtractionFailure

    metadata = '<meta name="citation_reference" content="First"><meta name="citation_reference" content="Second">'
    title = '<h1 class="wi-article-title">Study<sup><a class="xref-fn" data-open="fn1" reveal-id="fn1">†</a></sup></h1>'
    fragment = """<p>Prior work <a class="xref-bibr" data-modal-source-id="cit1 cit2">1,2</a>.</p>
        <div class="js-splitview-ref-list"><div class="ref-list"><div data-content-id="cit1">
          <div class="ref"><div class="ref-content"><div class="ref-body">First record.</div></div></div>
        </div></div></div>"""
    with pytest.raises(HtmlExtractionFailure) as failure:
        _constructed_article(fragment, head=metadata, outline=title)
    markdown, fields = failure.value.partial_extraction
    assert fields["availability_diagnostics"]["reason"] == "insufficient_body"
    assert "Prior work" in markdown and len(fields["references"]) == 1
    for meta, heading, content in (
        ("", title, fragment),
        (metadata, "", fragment),
        (metadata, title, fragment.replace("cit1 cit2", "cit1")),
        (
            metadata,
            title,
            fragment.replace('data-content-id="cit1"', 'data-content-id="cit2"'),
        ),
        (
            metadata,
            title,
            fragment
            + '<div class="footnote-section-wrapper"><p id="fn1">Title note.</p></div>',
        ),
    ):
        article = _constructed_article(content, head=meta, outline=heading)
        assert article.quality.has_fulltext and len(article.references) == 1


@pytest.mark.parametrize("accent, expected_missing", [("true", 0), ("false", 1)])
def test_constructed_empty_slot_before_native_accent(accent, expected_missing):
    article = _constructed_article(
        f"""<div class="article-section-wrapper"><p>Rate <span class="mathFormula"></span><math>
            <mrow><mover accent="{accent}"><mrow><mtext>γ</mtext></mrow><mo>̇</mo></mover></mrow>
            </math> was recorded.</p></div>"""
    )
    output = article.to_ai_markdown(max_tokens="full_text")
    assert output.count("[Formula unavailable]") == expected_missing
    assert output.count("γ") == 1 and "was recorded." in output


@pytest.mark.parametrize(
    "identifier, filename, label, expected",
    [
        ("ugt52", "r-t52.tif", "Value", "formula"),
        ("ugr52", "r-t52.tif", "Value", "table_graphic"),
        ("ugt52", "other.tif", "Value", "table_graphic"),
        ("ugt52", "r-t52.tif", "Different", "table_graphic"),
    ],
)
def test_constructed_inline_table_formula_requires_the_matching_viewer(
    identifier, filename, label, expected
):
    article = _constructed_article(
        f"""<div class="table-wrap"><div class="table-overflow"><table>
        <tr><td>Metric <img class="content-image" path-from-xml="r-t52.tif" src="/r-t52.png" alt="Value"></td></tr>
        </table></div><div class="table-modal"><table>
        <tr><td>Metric <inline-graphic id="{identifier}" href="{filename}"><alt-text>{label}</alt-text></inline-graphic></td></tr>
        </table></div></div>"""
    )
    objects = list(article.object_registry.objects.values())
    table = next(obj for obj in objects if obj.kind == "table")
    embedded = [obj for obj in objects if obj.kind != "table"]
    assert embedded[0].kind == expected
    assert embedded[0].parent_role == "table_cell"
    if expected == "formula":
        assert len(embedded) == len(table.parts) == 1
    if filename == "other.tif" or label == "Different":
        assert len(table.parts) == 2


@pytest.mark.parametrize("citation", ["H2O2", "H2O"])
def test_rsc_chemical_title_spacing_requires_both_page_fields(citation):
    original = "H\n<sub>2</sub>\nO\n<sub>2</sub>"
    article = _constructed_article(
        "",
        citation=citation,
        metadata={"title": original},
        head="""<div class="widget-ArticleTopInfo">
        <h1 id="name" class="wi-article-title">H<sub>2</sub>O<sub>2</sub><sup><a
        class="xref-fn" data-open="fn1" reveal-id="fn1">†</a></sup>
        <span data-resource-id-access="1"><i class="js-access-icon-placeholder">Available</i></span>
        </h1></div>""",
    )
    if citation == "H2O2":
        assert article.metadata.title == "H<sub>2</sub>O<sub>2</sub>"
        [conflict] = article.metadata.field_conflicts
        assert conflict["selected_source"] == "#name"
        assert conflict["alternative"] == original
    else:
        assert not article.metadata.field_conflicts
        assert article.metadata.title == "H<sub>2</sub> O<sub>2</sub>"
