from __future__ import annotations

import tempfile
from dataclasses import replace
from pathlib import Path
from unittest import mock

import pytest
from bs4 import BeautifulSoup

from paper_fetch.http import RequestFailure
from paper_fetch.models.codec import article_from_payload
from paper_fetch.provider_catalog import PROVIDER_CATALOG, SOURCE_PROVIDER_MAP
from paper_fetch.providers import _annualreviews_html
from paper_fetch.providers._registry import provider_bundle
from paper_fetch.providers.annualreviews import AnnualreviewsClient
from paper_fetch.providers.browser_workflow.profile import (
    BrowserWorkflowBootstrapResult,
)
from paper_fetch.runtime import RuntimeContext
from paper_fetch.targeted_assets import discover_content_images
from tests.support._atypon_browser_workflow_provider_support import (
    AssetTransport,
    _typed_raw_payload,
    png_header,
)
from tests.support._browser_workflow_deps import (
    browser_runtime_config,
    install_browser_workflow_deps,
)
from tests.support.silverchair import build_html_payload
from tests.support.verification.source_audit import audit_source

HTML_DOI = "10.1146/annurev-control-030123-013355"
HTML_SOURCE_URL = f"https://www.annualreviews.org/content/journals/{HTML_DOI}"
EMPTY_SHELL_DOI = "10.1146/annurev.pp.19.060168.001235"


def test_provider_bundle_round_trip() -> None:
    bundle = provider_bundle("annualreviews")
    assert bundle.catalog.name == "annualreviews"
    assert bundle.catalog.display_name == "Annual Reviews"
    assert bundle.html_rules is not None
    assert bundle.html_rules.name == "annualreviews"
    assert SOURCE_PROVIDER_MAP["annualreviews_html"] == "annualreviews"
    assert SOURCE_PROVIDER_MAP["annualreviews_pdf"] == "annualreviews"


def test_provider_catalog_is_readable() -> None:
    assert PROVIDER_CATALOG["annualreviews"].name == "annualreviews"
    assert any(
        route.browser_required or route.browser_optional
        for route in PROVIDER_CATALOG["annualreviews"].routes
    )


def test_landing_html_and_article_html_candidates_cover_manifest_route() -> None:
    # route-contract: landing_html article_html annualreviews_html 10.1146_annurev-control-030123-013355
    client = AnnualreviewsClient(None, {})
    candidates = client.html_candidates(
        HTML_DOI,
        {"landing_page_url": HTML_SOURCE_URL},
    )

    assert candidates[0] == HTML_SOURCE_URL
    assert f"https://www.annualreviews.org/content/journals/{HTML_DOI}" in candidates
    assert f"https://www.annualreviews.org/doi/{HTML_DOI}" in candidates
    assert f"https://doi.org/{HTML_DOI}" in candidates


def test_abstract_only_and_metadata_only_contract_are_provider_managed() -> None:
    # route-contract: abstract_only metadata_only provider-managed degradation after HTML/PDF failure
    assert PROVIDER_CATALOG["annualreviews"].provider_managed_abstract_only is True


def test_empty_shell_html_failure_continues_to_annualreviews_pdf_fallback(
    monkeypatch,
) -> None:
    client = AnnualreviewsClient(None, {})
    source_url = f"https://www.annualreviews.org/content/journals/{EMPTY_SHELL_DOI}"
    pdf_url = f"https://www.annualreviews.org/doi/pdf/{EMPTY_SHELL_DOI}"
    pdf_payload = _typed_raw_payload(
        provider="annualreviews",
        source_url=pdf_url,
        content_type="application/pdf",
        body=b"%PDF-1.7\n% test payload",
        route="pdf_fallback",
        markdown_text="# Transpiration and Leaf Temperature\n\n## Body\n\n"
        + ("Recovered PDF body text. " * 100),
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        runtime = browser_runtime_config(tmpdir, "annualreviews", EMPTY_SHELL_DOI)
        bootstrap = BrowserWorkflowBootstrapResult(
            normalized_doi=EMPTY_SHELL_DOI,
            runtime=runtime,
            landing_page_url=source_url,
            html_candidates=[source_url],
            pdf_candidates=[pdf_url],
            html_failure_reason="insufficient_body",
            html_failure_message="HTML extraction did not produce enough article body text.",
        )
        mocked_pdf = mock.Mock(return_value=pdf_payload)
        monkeypatch.setattr(
            "paper_fetch.providers.browser_workflow.bootstrap.bootstrap_browser_workflow",
            mock.Mock(return_value=bootstrap),
        )
        monkeypatch.setattr(
            "paper_fetch.providers.browser_workflow.pdf_fallback.fetch_seeded_browser_pdf_payload",
            mocked_pdf,
        )

        result = client.fetch_raw_fulltext(
            EMPTY_SHELL_DOI,
            {
                "doi": EMPTY_SHELL_DOI,
                "title": "Transpiration and Leaf Temperature",
                "landing_page_url": source_url,
            },
        )

    mocked_pdf.assert_called_once()
    assert mocked_pdf.call_args.kwargs["html_failure_reason"] == "insufficient_body"
    assert result is pdf_payload
    assert client.article_source_for_payload(result) == "annualreviews_pdf"


def test_annualreviews_table_uses_shared_span_and_header_normalization() -> None:
    soup = BeautifulSoup(
        """
<div class="table-container">
  <table class="html-fulltext-inline-table">
    <thead>
      <tr><th rowspan="2">Region</th><th colspan="2">Period</th></tr>
      <tr><th>Mean</th><th>Trend</th></tr>
    </thead>
    <tbody>
      <tr><td rowspan="2">Asia</td><td>10</td><td>+1</td></tr>
      <tr><td>11</td><td>+2</td></tr>
    </tbody>
  </table>
  <div class="tabFoot"><p>Source note.</p></div>
</div>
""",
        "html.parser",
    )
    table_container = soup.select_one(".table-container")
    table = soup.select_one("table")
    assert table_container is not None
    assert table is not None

    source = (
        '<article id="itemFullTextId"><p>'
        + "We tracked daily temperature and compared the regions. " * 18
        + "</p>"
        + str(table_container)
        + "</article>"
    )
    markdown, _ = _annualreviews_html.extract_markdown(
        source, "https://annualreviews.org/article"
    )
    final = BeautifulSoup(markdown, "lxml").table
    assert final.select_one('th[rowspan="2"]').text == "Region"
    assert final.select_one('th[colspan="2"]').text == "Period"
    assert final.select_one('td[rowspan="2"]').text == "Asia"
    assert [c.text for c in final.select("tbody td")] == [
        "Asia",
        "10",
        "+1",
        "11",
        "+2",
    ]
    assert [c.text for c in final.select("thead tr:nth-child(2) th")] == [
        "Mean",
        "Trend",
    ]
    assert "Source note." in markdown


def test_annualreviews_asset_extraction_promotes_largest_srcset_rendition() -> None:
    preview_url = "https://www.annualreviews.org/figure-preview.png"
    original_url = "https://www.annualreviews.org/figure-original.png"
    html = f"""
    <html><body><div id="itemFullTextId">
      <div class="articleSection">
        <div class="sectionDivider"><div class="tl-main-part title">Results</div></div>
        <p>{"Annual Reviews body text. " * 100}</p>
        <figure id="fig1">
          <img src="{preview_url}" srcset="{preview_url} 320w, {original_url} 1600w">
          <figcaption>Figure 1. Example.</figcaption>
        </figure>
      </div>
    </div></body></html>
    """

    client = AnnualreviewsClient(None, {})

    content = build_html_payload(
        client, html, HTML_SOURCE_URL, {"doi": HTML_DOI}
    ).content
    with RuntimeContext(env={}) as context:
        assets = discover_content_images(
            content, provider=client.name, client=client, context=context
        )

    (figure,) = assets
    assert figure["kind"] == "figure"
    assert figure["anchor_key"] == "#fig1"
    assert figure["full_size_url"] == original_url
    assert figure["preview_url"] == preview_url


def test_download_related_assets_fetches_annualreviews_body_figure() -> None:
    """asset-download-contract: provider=annualreviews"""

    figure_url = (
        "https://www.annualreviews.org/docserver/fulltext/control/8/1/as801.f1.png"
    )
    html = f"""
<html><body>
  <div id="itemFullTextId">
    <div class="articleSection">
      <div class="sectionDivider"><div class="tl-main-part title"><a>1. Results</a></div></div>
      <p>{"Annual Reviews body text " * 80}</p>
      <div class="figure html-fulltext-responsive-figure" id="f1">
        <div class="caption"><span class="label">Figure 1</span> Annual Reviews figure caption.</div>
        <div class="image"><a class="media-link" href="{figure_url}"><img src="{figure_url}" alt="Figure 1" /></a></div>
      </div>
    </div>
  </div>
</body></html>
"""
    image_body = png_header(640, 480)
    client = AnnualreviewsClient(
        transport=AssetTransport(
            {
                ("GET", figure_url): RequestFailure(
                    403,
                    "Browser session required.",
                    url=figure_url,
                )
            }
        ),
        env={},
    )
    shared_fetcher = mock.Mock(
        return_value={
            "status_code": 200,
            "headers": {"content-type": "image/png"},
            "body": image_body,
            "url": figure_url,
        }
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        raw_payload = build_html_payload(
            client, html, HTML_SOURCE_URL, {"doi": HTML_DOI}
        )
        mocked_builder = mock.Mock(return_value=shared_fetcher)
        install_browser_workflow_deps(
            client,
            load_runtime_config=mock.Mock(
                return_value=browser_runtime_config(tmpdir, "annualreviews", HTML_DOI)
            ),
            ensure_runtime_ready=mock.Mock(),
            image_fetcher_factory=mocked_builder,
        )

        result = client.download_related_assets(
            HTML_DOI,
            {"doi": HTML_DOI, "title": "Annual Reviews Figure"},
            raw_payload,
            Path(tmpdir),
            asset_profile="body",
        )
        saved_path = Path(result["assets"][0]["path"])
        saved_exists = saved_path.is_file()
        saved_bytes = saved_path.read_bytes()

    mocked_builder.assert_called_once()
    shared_fetcher.assert_called_once()
    assert shared_fetcher.call_args.args[0] == figure_url
    assert result["asset_failures"] == []
    assert len(result["assets"]) == 1
    assert result["assets"][0]["kind"] == "figure"
    assert result["assets"][0]["downloaded_bytes"] == len(image_body)
    assert saved_exists
    assert saved_bytes == image_body


def test_image_in_figure_caption_retains_its_own_formula_and_parent() -> None:
    from tests.support.verification.source_audit import audit_source

    client = AnnualreviewsClient(None, {})
    metadata = {"doi": HTML_DOI, "title": "Study"}
    chart = '<div class="image"><a class="media-link" href="/chart-original.png"><img alt="Plot" src="/chart.jpg"/></a></div>'
    for image in (chart, ""):
        html = f"""<div id="itemFullTextId"><div class="articleSection">
          <div class="sectionDivider"><div class="tl-main-part title">Results</div></div>
          <p>{"Annual Reviews body text. " * 90}</p>
          <div id="f3" class="figure html-fulltext-responsive-figure">
            <div class="caption"><span class="captionLabel"><span class="jp-bold">Figure 3.</span></span> Caption before <img class="inline-formula" alt="a" src="/eq.gif"/> and after.</div>
            {image}
          </div>
        </div></div>"""
        raw = build_html_payload(client, html, HTML_SOURCE_URL, metadata)
        model = client.to_article_model(metadata, raw)
        article = article_from_payload(model.to_dict())
        assert not audit_source(raw.content, article)["checks"]["issues"]
        registry = article.object_registry
        figure, formula = registry.asset_rows()
        assert figure["kind"] == "figure" and formula["kind"] == "formula"
        chart_url = "https://www.annualreviews.org/chart-original.png"
        formula_url = "https://www.annualreviews.org/eq.gif"
        assert figure.get("url") == (chart_url if image else None)
        assert formula["url"] == formula_url
        assert (
            registry.objects[formula["object_id"]].parent_object_id
            == figure["object_id"]
        )
        caption = f"**Figure 3.** Caption before ![Formula]({formula_url}) and after."
        assert figure["caption"] == caption
        rendered = article.to_ai_markdown(max_tokens="full_text", asset_profile="body")
        assert rendered.count(caption) == rendered.count(formula_url) == 1
        assert rendered.count(chart_url) == int(bool(image))


# Constructed controls for tabs, early title labels and bylines.
DOI = "10.1146/annurev-fit-123"
URL = "https://www.annualreviews.org/content/journals/" + DOI
BODY = (
    "<p>" + "The two methods differed in their experimental predictions. " * 25 + "</p>"
)


def _assemble(html):
    client = AnnualreviewsClient(None, {})
    metadata = {"doi": DOI, "title": "Study"}
    payload = build_html_payload(client, html, URL, metadata)
    model = client.to_article_model(metadata, payload)
    return payload.content, article_from_payload(model.to_dict())


def test_abstract_tab_keeps_journal_notice_separate_from_media_and_recommendations():
    related = "10.1146/annurev-fit-456"
    html = f"""<div id="abstract_content"><div class="metaDataBlock">
      <div class="metaDataBlock__Item"><h3 class="metaDataBlock__title">Erratum</h3>
      <div class="consanguinityBlurbContainer">An erratum has been published for this article:</div>
      <a id="correction" href="/content/journals/{related}">Erratum: Study</a></div>
      <div class="metaDataBlock__Item"><h3>Associated Article</h3>
      <div class="consanguinityBlurbContainer">Related records</div>
      <a href="/content/multimedia/{DOI}.1">Video 1</a></div></div></div>
      <div id="itemFullTextId"><div class="articleSection">
      <div class="sectionDivider"><div class="tl-main-part title">Results</div></div>
      {BODY}</div></div><span class="articleTitle">
      <a href="/content/journals/{related}">Erratum: Study</a></span>"""
    _, article = _assemble(html)
    notice, video, results = article.sections
    assert notice.kind == "front_matter" and notice.heading == "Erratum"
    assert notice.parent_id is None
    assert video.kind == "supplementary" and "Video 1" in video.text
    assert results.kind == "body" and results.heading == "Results"
    assert article.metadata.relations == [
        {"kind": "erratum", "doi": related, "source": "#correction"}
    ]
    text = article.to_ai_markdown(max_tokens="full_text", asset_profile="body")
    assert "Video 1" not in text and text.count("Erratum: Study") == 1
    assert text.index("An erratum has been published") < text.index("## Results")


def test_tab_files_require_a_unique_same_article_id_and_a_local_download():
    file = f"/deliver/fulltext/test/1/1/movie.mpg?itemId=/content/suppdata/{DOI}/1"
    html = f"""<div id="itemFullTextId">{BODY}<p><a href="{file}">See video</a></p></div>
      <div id="supplementary_data_contents">
      <p><b>Supplemental Video 1</b>: Peak <sub>2</sub>. <a href="{file}">Download video file</a> (MPG)</p>
      <p><a href="{file.replace(DOI, "10.1146/another")}">Another article</a></p>
      <p><a href="{file}&amp;itemId=/content/suppdata/{DOI}/2">Ambiguous</a></p>
      <p><a href="https://example.org{file}">Another site</a></p>
      <p><a href="/content/multimedia/{DOI}.v1">Related article</a></p>
      </div>"""
    content, article = _assemble(html)
    (asset,) = [a for a in content.extracted_assets if a["kind"] == "supplementary"]
    assert asset["heading"] == "Supplemental Video 1"
    assert (
        asset["caption"] == "Supplemental Video 1 : Peak 2 . Download video file (MPG)"
    )
    assert asset["url"] == "https://www.annualreviews.org" + file
    (attachment,) = [
        o for o in article.object_registry.objects.values() if o.kind == "attachment"
    ]
    assert attachment.origins[0].source.node_path.endswith("/p[1]/a[1]")
    assert "See video" in article.to_ai_markdown(
        max_tokens="full_text", asset_profile="body"
    )


@pytest.mark.parametrize("linked", [True, False])
@pytest.mark.parametrize("license_first", [False, True])
def test_panel_labels_bind_in_printed_order_and_never_guess_unmarked_people(
    linked, license_first
):
    license_url = "http://creativecommons.org/licenses/by/4.0/"
    notice = (
        f"""<span class="author-footnote"><p>This work is licensed under a
        <a href="{license_url}">Creative Commons Attribution 4.0 International License</a>.</p>
        <p><span class="capture-id"></span></p></span>"""
        if license_first
        else ""
    )
    star = ",*" if linked else ""
    marker = (
        '<span class="fn-label"><span class="au-label">*</span></span>'
        if linked
        else '<span class="fn-label">fn1a</span><sup>*</sup>'
    )
    html = f"""<meta name="citation_author" content="A Doe">
      <meta name="citation_author_institution" content="1Lab West">
      <meta name="citation_author_institution" content="2Lab East">
      <meta name="citation_author" content="B Doe">
      <meta name="citation_author_institution" content="2Lab East">
      <meta name="citation_author_institution" content="1Lab West">
      <meta name="citation_author" content="C Doe">
      <meta name="citation_author_institution" content="2Lab East">
      <li class="item-meta-data__author"><span class="authors">
      <a class="nonDisambigAuthorLink">A Doe</a><sup>2,1{star}</sup>,
      <a class="nonDisambigAuthorLink">B Doe</a><sup>1,2{star}</sup> and
      <a class="nonDisambigAuthorLink">C Doe</a><sup>2</sup></span></li>
      <li class="item-meta-data__author-affiliations"><div class="affiliation-details">
      <span class="affiliations"><sup>1</sup>Lab West</span>
      <span class="affiliations"><sup>2</sup>Lab East</span></div></li>
      <div id="itemFullTextId"><div id="html-body">
      <div class="article-title-and-authors"><ul class="flat authors">; ; </ul>
      {notice}
      <span class="author-footnote"><p>{marker}These authors contributed equally to this article</p></span></div>
      <div class="articleSection"><div class="sectionDivider"><div class="tl-main-part title">Results</div></div>
      {BODY}</div>
      <div id="article-level-0-back"><div class="articleSection"><div class="articleSection">
      <div class="sectionDivider"><div class="tl-main-part title">author contributions</div></div></div>
      <p>A.D. and B.D. reviewed the article.</p></div></div></div></div>"""
    content, article = _assemble(html)
    a, b, c = article.metadata.author_records
    west, east = article.metadata.affiliations
    assert a.affiliation_ids == [east.affiliation_id, west.affiliation_id]
    assert b.affiliation_ids == [west.affiliation_id, east.affiliation_id]
    assert c.affiliation_ids == [east.affiliation_id]
    equal, statement = article.metadata.contributions
    assert equal.role == "equal_contribution"
    assert equal.author_ids == ([a.author_id, b.author_id] if linked else [])
    assert a.equal_contribution is b.equal_contribution is (True if linked else None)
    assert c.equal_contribution is None
    assert statement.role == "contribution" and not statement.author_ids
    full = article.to_ai_markdown(max_tokens="full_text")
    assert full.count("These authors contributed equally to this article") == 1
    assert full.count(statement.source_text) == 1
    assert article.metadata.license_urls == ([license_url] if license_first else [])
    if license_first:
        assert full.count(license_url) == 1
        assert full.index(license_url) < full.index("These authors contributed equally")

    def issues():
        return {i["code"] for i in audit_source(content, article)["checks"]["issues"]}

    assert not issues()
    article.metadata.contributions.remove(equal)
    assert "attribution_mismatch" in issues()
    article.metadata.contributions.insert(0, equal)
    a.affiliation_ids.pop()
    assert "attribution_mismatch" in issues()
    a.affiliation_ids.append(west.affiliation_id)
    equal.author_ids.append(c.author_id)
    assert "attribution_mismatch" in issues()


@pytest.mark.parametrize("different", ["", "style", "language", "words"])
def test_early_abstract_title_copy_keywords_and_final_acknowledgments(different):
    from tests.support.verification.publisher_regions import publisher_owner

    title = '▪ <span class="jp-bold">Abstract</span>'
    text = "Some cancers develop resistance."
    language = "fr" if different == "language" else "en"
    preview = f"<em>{text}</em>" if different == "style" else text
    if different == "words":
        preview = "Other cancers remain sensitive."
    html = f"""<div id="abstract_content" lang="{language}"><div class="articleabstract"><h2>Abstract</h2>
      <div class="description"><span class="tl-main-part">{title}</span><p>{preview}</p></div></div></div>
      <div id="itemFullTextId" lang="en"><div id="html-body"><div id="article-level-0-front-and-body">
      <div class="articleSection article-abstract"><div class="articleSection">
      <div class="sectionDivider"><div class="tl-main-part title"><a id="abstract">{title}</a></div></div></div>
      <p>{text}</p><span class="tl-lowest-section">Key Words</span><ul class="keywords">
      <li><a href="/topic">cancer</a></li></ul></div>
      <div class="articleSection"><div class="articleSection"><div class="sectionDivider">
      <div class="tl-main-part title">ACKNOWLEDGMENTS</div></div></div>{BODY}</div>
      <div class="articleSection"><div class="articleSection"><div class="sectionDivider">
      <div class="tl-main-part title">RESULTS</div></div></div><p>The second experiment concluded.</p></div>
      <div class="articleSection"><div class="articleSection"><div class="sectionDivider">
      <div class="tl-main-part title">ACKNOWLEDGMENTS</div></div></div><p>We thank all participants.</p></div></div>
      <div id="article-level-0-back"><ol class="articlereference-vancouver">
      <li class="refbody">A published study.</li></ol></div></div></div>"""
    source = BeautifulSoup(html, "lxml")
    for node in source.select("#abstract_content h2, #abstract_content p"):
        assert publisher_owner(node, "annualreviews") == (
            "prose" if different else "panel_equivalent"
        )
    content, article = _assemble(html)
    abstracts = [s for s in article.sections if s.kind == "abstract"]
    assert [s.language for s in abstracts] == (
        [language, "en"] if different else ["en"]
    )
    assert abstracts[-1].text == text
    assert abstracts[-1].rendered_heading == "▪ **Abstract**"
    assert [s.kind for s in article.sections if s.heading == "Key Words"] == [
        "front_matter"
    ]
    assert [s.kind for s in article.sections if s.heading == "ACKNOWLEDGMENTS"] == [
        "body",
        "back_matter",
    ]
    rendered = article.to_ai_markdown(max_tokens="full_text")
    assert rendered.count(text) == 1 + int(different in {"style", "language"})
    assert rendered.count("Other cancers remain sensitive.") == (different == "words")
    assert rendered.index("Key Words") < rendered.index("ACKNOWLEDGMENTS")
    assert rendered.count("We thank all participants.") == 1
    if different:
        article.sections.remove(abstracts[0])
        assert "block_missing" in {
            issue["code"]
            for issue in audit_source(content, article)["checks"]["issues"]
        }


@pytest.mark.parametrize("separator", ["", "&nbsp;\n", "&ensp;&nbsp;\n\t"])
def test_numbered_subheading_has_one_space_before_its_title(separator):
    html = f"""<div id="itemFullTextId"><div class="articleSection">
      {BODY}<div><span class="label">2.1.{separator}</span>
      <h3 class="tl-lowest-section">Quality</h3>
      <p>The experiments were repeated.</p></div></div></div>"""
    _, article = _assemble(html)
    (title,) = [s for s in article.sections if s.source_heading_level == 3]
    assert title.rendered_heading == title.heading == "2.1. Quality"


@pytest.mark.parametrize("level", [2, 3])
@pytest.mark.parametrize(
    "extra,inside,fragment,retained",
    [
        ("", "", "refs", False),
        ("", "", "methods", True),
        ("<p>The report covers both years.</p>", "", "refs", True),
        ("", ' <span class="jp-italic">Our own methods</span>', "refs", True),
    ],
)
def test_native_titles_require_exact_navigation_and_keep_adjacent_prose(
    level, extra, inside, fragment, retained
):
    from tests.support.verification.publisher_regions import (
        annual_navigation,
        publisher_owner,
    )

    html = f"""<div id="itemFullTextId"><div id="html-body">
      <div class="articleSection article-abstract"><div class="articleSection">
      <div class="sectionDivider"><div class="tl-main-part title">
      <h{level} class="section-title"><a id="abstract">ABSTRACT</a></h{level}></div></div></div>
      <p>An account of the measurements.</p></div>
      <div class="articleSection"><div class="articleSection">
      <div class="sectionDivider"><div class="tl-main-part title"><h{level} class="section-title">
      <a id="methods">2. <span class="jp-italic">Methods</span></a></h{level}></div></div></div>
      {BODY}
      <div><span class="label">2.1.</span><h{level + 1} class="tl-lowest-section">Quality</h{level + 1}>
      <p>The experiments were repeated.</p>
      <div><span class="label">2.1.1.</span><h5 class="tl-third-level-section">Data</h5>
      <p>Participants were randomly assigned.</p></div></div></div>
      <div id="article-level-0-back"><div class="articleSection">
      <div class="articleSection"><div class="sectionDivider">
      <div class="tl-main-part title"><h{level} class="section-title">
      <a id="refs"><span class="jp-small">literature cited</span></a>{inside}</h{level}></div>
      {extra}<div class="menuButton">Go to section</div></div>
      <div class="dropDownMenu"><a class="menuLink ref-section-link" href="#{fragment}">
      <span class="jp-small">literature cited</span></a></div></div>
      <span class="references"><ol id="articlereference"><li class="refbody">
      First reported study.</li></ol></span></div></div></div></div>"""
    source = BeautifulSoup(html, "lxml")
    nav = source.select_one("#article-level-0-back .articleSection > .articleSection")
    assert annual_navigation(nav) is (not retained)
    assert publisher_owner(nav.find(f"h{level}"), "annualreviews") == (
        "prose" if retained else "bibliography"
    )
    content, article = _assemble(html)
    abstract, methods, quality, data, *_ = article.sections
    assert abstract.heading == "ABSTRACT" and abstract.source_selector.endswith(
        f"h{level}:nth-of-type(1)"
    )
    assert methods.rendered_heading == "2. *Methods*"
    assert methods.source_heading_level == level
    assert quality.source_heading_level == level + 1
    assert quality.heading == "2.1. Quality" and quality.parent_id == methods.section_id
    assert data.heading == "2.1.1. Data" and data.parent_id == quality.section_id
    assert data.source_heading_level == 5
    rendered = article.to_ai_markdown(max_tokens="full_text", include_refs="all")
    assert rendered.count("literature cited") == int(retained)
    assert rendered.count("The report covers both years.") == bool(extra)
    assert rendered.count("*Our own methods*") == bool(inside)
    assert rendered.count("First reported study.") == 1
    assert "Go to section" not in rendered
    assert not audit_source(content, article)["checks"]["issues"]


@pytest.mark.parametrize("field", ["fpage", "lpage"])
def test_numbered_citation_keeps_the_separator_and_the_original_doi(field):
    from paper_fetch.models.segments import Text

    doi = "10.1234/report.45"
    html = f"""<div id="itemFullTextId"><div id="html-body">
      <div class="articleSection">{BODY}</div><div id="article-level-0-back">
      <ol id="articlereference"><li class="refbody"><div class="citation">
      <div class="citation-label">1.</div><div class="ref-content">Study 5:<span
      class="reference-{field}">432</span><span class="reference-pub-id">{doi}</span></div>
      </div><a class="externallink" href="https://doi.org/{doi}">[Crossref]</a>
      </li></ol></div></div></div>"""
    content, article = _assemble(html)
    (ref,) = article.references
    assert ref.raw_identifier == f"https://doi.org/{doi}"
    assert ref.canonical_doi == doi and f"432 {doi}" in ref.raw
    rendered = article.to_ai_markdown(max_tokens="full_text", include_refs="all")
    assert f"432 {doi}" in rendered and "[Crossref]" not in rendered
    assert not audit_source(content, article)["checks"]["issues"]
    (paragraph,) = ref.segments
    label = paragraph.content[0]
    for wrong in (f"432{doi}", "432 10.1234/another"):
        ref.segments = (
            replace(
                paragraph,
                content=(label, Text(paragraph.source, "Study 5:" + wrong)),
            ),
        )
        assert "inline_semantics_lost" in {
            issue["code"]
            for issue in audit_source(content, article)["checks"]["issues"]
        }


def test_annualreviews_badge_requires_a_matching_license_notice():
    notice = "http://creativecommons.org/licenses/by/4.0/"
    badge = "combined_OA_CC_logo_XML.png"

    def footnote(link, image):
        return f"""<span class="author-footnote"><p><a href="{link}">Terms</a></p>
        <p><span class="capture-id"><img class="inline-formula" src="/docserver/{image}"/></span></p></span>"""

    html = f"""<div id="itemFullTextId"><div id="html-body">
      <div class="article-title-and-authors">
        {footnote(notice, badge)}
        {footnote(notice, "eq-001.gif")}
        {footnote("/research", badge)}
      </div><div class="articleSection">{BODY}</div></div></div>"""
    _, article = _assemble(html)
    output = article.to_ai_markdown(max_tokens="full_text", asset_profile="body")
    assert notice in output and output.count(badge) == 1
    assert "eq-001.gif" in output
    assert [o.kind for o in article.object_registry.objects.values()] == ["formula"] * 2
