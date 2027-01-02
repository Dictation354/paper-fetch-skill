from __future__ import annotations

from pathlib import Path
from unittest import mock

import pytest

from paper_fetch import publisher_identity
from paper_fetch.extraction.html.signals import HtmlExtractionFailure
from paper_fetch.provider_catalog import (
    PROVIDER_CATALOG,
    default_asset_profile_for_provider,
    provider_base_domains,
    provider_html_path_templates,
    provider_pdf_path_templates,
)
from paper_fetch.providers import _acs_html
from paper_fetch.providers._registry import browser_page_policy, provider_bundle
from paper_fetch.providers.acs import AcsClient
from paper_fetch.providers.atypon_browser_workflow import (
    extract_atypon_browser_workflow_markdown,
)
from paper_fetch.providers.browser_runtime import api as browser_api
from paper_fetch.providers.browser_workflow.client import BrowserWorkflowClient
from tests.support.silverchair import html_inventory

ACS_SAMPLE_DOI = "10.1021/acsomega.4c03987"
ACS_SAMPLE_LANDING = f"https://pubs.acs.org/doi/{ACS_SAMPLE_DOI}"


def test_acs_asset_extraction_promotes_largest_srcset_rendition() -> None:
    preview_url = "https://acs.example/figure-preview.png"
    original_url = "https://acs.example/figure-original.png"
    assets = html_inventory(
        AcsClient(None, {}),
        f"""
        <div class="article-body"><figure id="fig1">
          <img src="{preview_url}" srcset="{preview_url} 320w, {original_url} 1600w">
          <figcaption>Figure 1. Example.</figcaption>
        </figure></div>
        """,
        ACS_SAMPLE_LANDING,
        asset_profile="body",
    )

    figure = next(asset for asset in assets if asset["kind"] == "figure")
    assert figure["full_size_url"] == original_url


def test_acs_provider_bundle_declares_routing_and_browser_workflow() -> None:
    bundle = provider_bundle("acs")
    catalog = PROVIDER_CATALOG["acs"]

    assert bundle.catalog == catalog
    assert catalog.domains == ("www.acs.org", "pubs.acs.org", "acs.org")
    assert catalog.doi_prefixes == ("10.1021/",)
    assert catalog.base_domains == ("pubs.acs.org",)
    assert any(
        route.browser_required or route.browser_optional for route in catalog.routes
    )
    assert default_asset_profile_for_provider("acs") == "body"
    assert bundle.catalog.sources == ("acs",)
    assert bundle.html_rules is not None


def test_acs_provider_candidates_use_acs_publications_base_host() -> None:
    client = AcsClient(None, {})
    assert provider_base_domains("acs") == ("pubs.acs.org",)
    assert provider_html_path_templates("acs") == ("/doi/full/{doi}", "/doi/{doi}")
    assert provider_pdf_path_templates("acs") == (
        "/doi/epdf/{doi}",
        "/doi/pdf/{doi}",
        "/doi/pdf/{doi}?download=true",
    )
    assert client.html_candidates(ACS_SAMPLE_DOI, {})[:2] == [
        f"https://pubs.acs.org/doi/full/{ACS_SAMPLE_DOI}",
        ACS_SAMPLE_LANDING,
    ]
    assert client.pdf_candidates(ACS_SAMPLE_DOI, {})[:3] == [
        f"https://pubs.acs.org/doi/epdf/{ACS_SAMPLE_DOI}",
        f"https://pubs.acs.org/doi/pdf/{ACS_SAMPLE_DOI}",
        f"https://pubs.acs.org/doi/pdf/{ACS_SAMPLE_DOI}?download=true",
    ]


def test_acs_provider_identity_matches_domain_publisher_and_doi() -> None:
    assert publisher_identity.infer_provider_from_url(ACS_SAMPLE_LANDING) == "acs"
    assert (
        publisher_identity.infer_provider_from_url("https://www.acs.org/pressroom.html")
        == "acs"
    )
    assert (
        publisher_identity.infer_provider_from_publisher("American Chemical Society")
        == "acs"
    )
    assert publisher_identity.infer_provider_from_doi(ACS_SAMPLE_DOI) == "acs"


def test_acs_browser_client_profile_and_article_authors() -> None:
    client = AcsClient(transport=None, env={})
    html = f"""
    <html><head>
      <meta name="citation_author" content="Ada Lovelace" />
      <meta name="citation_author" content="Grace Hopper" />
    </head><body><article><div class="article-body"><div class="NLM_sec">
      <h2>Results</h2><p>{"The measurements agreed across independent stations. " * 12}</p>
    </div></div></article></body></html>
    """

    assert isinstance(client, BrowserWorkflowClient)
    assert client.profile.catalog.name == "acs"
    assert client._article_source_for_route(route_kind="html") == "acs"
    assert client.provider_label() == "ACS"
    assert (
        client.html_candidates(
            ACS_SAMPLE_DOI, {"landing_page_url": ACS_SAMPLE_LANDING}
        )[0]
        == ACS_SAMPLE_LANDING
    )
    _, extracted = client.extract_markdown(html, ACS_SAMPLE_LANDING, metadata={})
    assert extracted["extracted_authors"] == [
        "Ada Lovelace",
        "Grace Hopper",
    ]


def test_acs_profile_exposes_provider_owned_hooks_for_article_html_pdf_fallback_and_abstract_only() -> (
    None
):
    profile = browser_page_policy("acs")

    assert profile.extract_source_markdown is _acs_html.extract_source_markdown


def test_acs_silverchair_browser_waits_for_article_body() -> None:
    assert browser_page_policy("acs").body_selectors == (
        ".article-body",
        ".widget-ArticleFulltext",
    )


def test_acs_silverchair_body_excludes_loaded_figshare_viewer() -> None:
    body_html = "".join(
        f"<p>Transition-metal catalyst observation {index} describes a distinct "
        "industrial reaction condition and its measured conversion response.</p>"
        for index in range(80)
    )
    supplementary_html = "".join(
        f"<p>Supporting-information experiment S{index} records an auxiliary "
        "condition that must not replace the article extraction.</p>"
        for index in range(90)
    )
    html = f"""
    <html>
      <head>
        <title>ACS Silverchair Article</title>
        <meta name="citation_author" content="Ada Example" />
      </head>
      <body>
        <div class="page-column-wrap article-browse_content">
          <div class="article-body">
            <div class="abstract">
              <h2 class="abstract-title">Abstract</h2>
              <p>Silverchair abstract text with enough detail to remain.</p>
            </div>
            <div class="graphical-abstract">
              <h2 class="graphical-abstract-label">Visual Abstract</h2>
              <p>Visual summary of reaction conditions.</p>
            </div>
            <div class="widget-ArticleFulltext">
                <div class="article-section-wrapper">
                  <h2 class="section-title">1. Introduction</h2>
                  {body_html}
              </div>
              <div class="widget-ArticleDataSupplements">
                <h2 class="supplementary-data-section-title">
                  Supporting Information
                    </h2>
                    <figshare-widget>
                      <article class="frontend-filesViewer-inlineMode-index-module__container--LzxR7">
                        {supplementary_html}
                  </article>
                </figshare-widget>
              </div>
            </div>
          </div>
        </div>
      </body>
    </html>
    """

    markdown, extraction = extract_atypon_browser_workflow_markdown(
        html,
        ACS_SAMPLE_LANDING,
        "acs",
        metadata={"doi": ACS_SAMPLE_DOI, "title": "ACS Silverchair Article"},
    )

    assert extraction["availability_diagnostics"]["accepted"] is True
    assert "## 1. Introduction" in markdown
    assert "Transition-metal catalyst observation 79" in markdown
    assert "S2 experimental supporting information" not in markdown
    assert markdown.count("## Abstract") == 1
    assert "## Visual Abstract" in markdown
    assert "Visual summary of reaction conditions." in markdown
    assert "Supporting-information experiment S89" not in markdown


def test_acs_silverchair_references_extract_structured_citations() -> None:
    html = """
    <div class="ref-list js-splitview-ref-list">
      <div class="ref false">
        <div class="ref-content">
          <div class="ref-label">1.</div>
          <div class="citation mixed-citation" id="cit1">
            Example, A.; Author, B. A complete reference title.
            <i>Chem. Rev.</i> <div class="year">2024</div>, 12, 10-20.
            <div class="pub-id-doi">
              <a href="https://doi.org/10.1021/example">DOI</a>
            </div>
            <div class="crossref-doi"><a>Crossref</a></div>
          </div>
        </div>
      </div>
    </div>
    """

    with pytest.raises(HtmlExtractionFailure) as preview:
        AcsClient(None, {}).extract_markdown(
            f'<div class="article-body">{html}</div>', ACS_SAMPLE_LANDING, metadata={}
        )
    _, extraction = preview.value.partial_extraction
    references = extraction["references"]

    (reference,) = references
    assert reference["segments"]
    assert reference["raw_identifier"] == "https://doi.org/10.1021/example"
    assert reference["canonical_doi"] == "10.1021/example"
    assert reference["rendered_target"] == "https://doi.org/10.1021/example"
    assert [{k: reference[k] for k in ("label", "raw", "doi", "year")}] == [
        {
            "label": "1.",
            "raw": (
                "1. Example, A.; Author, B. A complete reference title. "
                "*Chem. Rev.* 2024, 12, 10-20. [DOI](https://doi.org/10.1021/example)"
            ),
            "doi": "10.1021/example",
            "year": "2024",
        }
    ]


def test_acs_silverchair_supplementary_widget_is_scoped_to_all_assets() -> None:
    html = """
    <div class="page-column-wrap article-browse_content">
      <div class="article-body">
        <div class="widget-ArticleFulltext">
          <h2>Results</h2>
          <p>Article body remains outside the supplementary widget.</p>
          <div class="widget-ArticleDataSupplements">
            <h2 class="supplementary-data-section-title">
              Supporting Information
            </h2>
            <a href="https://ndownloader.figstatic.com/files/48275169">
              Download
            </a>
            <a
              class="openInAnotherWindow js-download-file-gtm-datalayer-event"
              href="/acsodf/article-supplement/358560/pdf/ao4c03987_si_001/"
            >
              sifile1
            </a>
          </div>
        </div>
      </div>
    </div>
    """

    body_assets = html_inventory(
        AcsClient(None, {}),
        html,
        ACS_SAMPLE_LANDING,
        asset_profile="body",
    )
    all_assets = html_inventory(
        AcsClient(None, {}),
        html,
        ACS_SAMPLE_LANDING,
        asset_profile="all",
    )

    assert [asset for asset in body_assets if asset["kind"] == "supplementary"] == []
    assert [
        asset["url"] for asset in all_assets if asset["kind"] == "supplementary"
    ] == ["https://pubs.acs.org/acsodf/article-supplement/358560/pdf/ao4c03987_si_001/"]


def test_acs_silverchair_missing_original_retains_preview_and_viewer_reference() -> (
    None
):
    html = """
    <div class="article-body">
      <div class="fig fig-section" data-id="fig1">
        <a href="/view-large/figure/123/examplef01.tif" aria-label="View large Figure 1">
          <img src="https://acs.silverchair-cdn.com/acs/journals/m_examplef01.gif"
               path-from-xml="examplef01.tif" alt="Figure 1">
        </a>
        <div class="caption">Figure 1. Preview fallback.</div>
      </div>
    </div>
    """

    figures = [
        asset
        for asset in html_inventory(
            AcsClient(None, {}),
            html,
            ACS_SAMPLE_LANDING,
            asset_profile="body",
        )
        if asset["kind"] == "figure"
    ]

    assert len(figures) == 1
    assert not figures[0].get("full_size_url")
    assert figures[0]["preview_url"].endswith("/m_examplef01.gif")
    assert figures[0]["figure_page_url"].endswith(
        "/view-large/figure/123/examplef01.tif"
    )


def test_acs_probe_status_uses_browser_runtime_requirements() -> None:
    with (
        mock.patch.object(
            browser_api,
            "package_versions",
            return_value=browser_api.BROWSER_PACKAGE_PINS,
        ),
        mock.patch.object(
            browser_api,
            "inspect_chromium",
            return_value=(Path("/test/chrome"), "151", True),
        ),
    ):
        result = AcsClient(transport=None, env={}).probe_status()

    checks = {check.name: check for check in result.checks}
    assert result.status == "ready"
    assert checks["runtime_env"].status == "ok"
    assert checks["playwright_dependency"].status == "ok"


def test_acs_structured_scopes_keep_source_siblings_and_linked_objects():
    body = """<p>Direct research paragraph.</p>
    <section id="one"><h2>Article views</h2>
    <div class="article-tools"><p>Download Citation appears in the source.</p></div>
    <div class="article-tools"><button>Download Citation control</button></div>
    <section id="a"><h3>References</h3><p>Repeated research finding.</p></section>
    <section id="b"><h3>References</h3><p>Repeated research finding.</p></section>
    <div class="widget-ArticleDataSupplements"><h3>Supporting Information</h3>
    <p>Declared supplementary availability.</p><figshare-widget><article>Unrelated viewer</article></figshare-widget></div>
    <blockquote>After both nested sections.</blockquote><ul><li>First item</li></ul></section>
    <div class="ref-list"><p>Authors' note in bibliography.</p>
    <div class="ref"><div class="ref-content"><div class="label">1.</div>
    <div class="citation mixed-citation">Open access <a class="ext-link" href="/paper">dataset</a>
    <div class="citation-links"><a>Search library</a></div></div>
    <p>Further note beside citation.</p></div></div></div>"""
    paper = " ".join(
        f"Run {i} measures the catalyst in each condition and reports the measured result."
        for i in range(70)
    )
    html = f'<article><div class="article-body"><div class="abstract" lang="en"><h2>Abstract</h2><p>Equal summary.</p></div><div class="abstract" lang="fr"><h2>Résumé</h2><p>Equal summary.</p></div>{body}<p>{paper}</p></div></article>'
    markdown, payload = AcsClient(None, {}).extract_markdown(
        html, ACS_SAMPLE_LANDING, metadata={"title": "Test"}
    )
    sections = payload["body_sections"]
    assert [s.heading for s in sections].count("References") == 2
    assert markdown.count("Repeated research finding.") == 2
    assert [s.language for s in payload["abstract_sections"]] == ["en", "fr"]
    assert markdown.count("Equal summary.") == 2
    assert all(
        x not in markdown
        for x in ("Download Citation control", "Search library", "Unrelated viewer")
    )
    assert all(
        x in markdown
        for x in (
            "Article views",
            "Download Citation appears in the source.",
            "Authors' note in bibliography.",
            "Further note beside citation.",
        )
    )
    assert [
        (s.kind, s.source_selector) for s in sections if "After both nested" in s.text
    ] == [("body", "#one > h2:nth-of-type(1)")]
    assert (
        markdown.index("Declared supplementary")
        < markdown.index("After both nested")
        < markdown.index("First item")
    )
    assert (
        payload["references"][0]["raw"]
        == "1. Open access [dataset](https://pubs.acs.org/paper)"
    )


def test_acs_same_image_in_two_source_figures_and_one_modal():
    html = """<div class="article-body"><div class="fig-section fig" data-id="f1"><div class="graphic-wrap"><img src="/same.jpg"></div><div class="graphic-bottom"><p>Caption one.</p></div></div>
    <div class="fig-modal fig" content-id="f1"><div class="graphic-wrap"><img src="/same.jpg"></div><div class="graphic-bottom"><p>Caption one.</p></div></div>
    <div class="fig-section fig" data-id="f2"><div class="graphic-wrap"><img src="/same.jpg"></div><div class="graphic-bottom"><p>Caption two.</p></div></div></div>"""
    with pytest.raises(HtmlExtractionFailure) as failure:
        AcsClient(None, {}).extract_markdown(html, ACS_SAMPLE_LANDING, metadata={})
    markdown, payload = failure.value.partial_extraction
    assert markdown.count("https://pubs.acs.org/same.jpg") == 2
    assert markdown.count("Caption one.") == markdown.count("Caption two.") == 1
    assert [a["anchor_key"] for a in payload["extracted_assets"]] == [
        "acs:figure:f1:1",
        "acs:figure:f2:1",
    ]


def test_acs_backmatter_never_suffices_for_an_empty_primary_article():
    text = " ".join(
        f"Additional data for measurement {n} and detailed analysis supplied here."
        for n in range(120)
    )
    html = f'<div class="article-body"><h2 class="abstract-title">Abstract</h2><section class="abstract" lang="en"><p>Public summary.</p></section><h2 class="backacknowledgements-title">Acknowledgements</h2><p>{text}</p></div>'
    with pytest.raises(HtmlExtractionFailure) as failure:
        AcsClient(None, {}).extract_markdown(
            html, ACS_SAMPLE_LANDING, metadata={"title": "Preview"}
        )
    _, payload = failure.value.partial_extraction
    assert payload["abstract_sections"][0].text == "Public summary."
    assert payload["body_sections"][0].kind == "back_matter"
    assert payload["availability_diagnostics"]["accepted"] is False


@pytest.mark.parametrize("viewer_id", ["ref17", "ref18"])
def test_acs_base_text_citation_matches_only_the_same_table_target(viewer_id):
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import Link, Text, walk_content
    from tests.support.silverchair import build_html_payload

    source = f"""<div class="article-body"><h2>Results</h2>
    <p>{"The observations span a range of catalyst concentrations. " * 30}</p>
    <div class="table-wrap"><div class="table-wrap-title"><span class="label">Table 2.</span></div>
    <div class="table-overflow"><table><tr><td>(<a href="javascript:;" ref-data-modal-source-id="ref17">17</a>)</td></tr></table></div>
    <div class="table-modal"><table><tr><td><xref ref-type="bibr" rid="{viewer_id}" specific-use="ref-style=base-text">17</xref></td></tr></table>
    <div class="table-note">Viewer-only observation.</div></div></div></div>"""
    client = AcsClient(None, {})
    metadata = {"doi": ACS_SAMPLE_DOI, "title": "Catalyst measurements"}
    payload = build_html_payload(client, source, ACS_SAMPLE_LANDING, metadata)
    article = article_from_payload(client.to_article_model(metadata, payload).to_dict())
    (table,) = article.object_registry.objects.values()
    cells = [
        list(walk_content(part.groups[0].rows[0][0].content)) for part in table.parts
    ]
    assert [
        (
            "".join(t.value for t in cell if isinstance(t, Text)),
            [t.target_ids for t in cell if isinstance(t, Link)],
        )
        for cell in cells
    ] == (
        [("(17)", [("ref17",)])]
        if viewer_id == "ref17"
        else [("(17)", [("ref17",)]), ("17", [("ref18",)])]
    )
    assert len(table.notes) == 1
    assert (
        article.to_ai_markdown(max_tokens="full_text").count("Viewer-only observation.")
        == 1
    )


@pytest.mark.parametrize(
    ("ids", "separator", "duplicate"),
    [
        (("ref18", "ref37"), ", ", True),
        (("ref37", "ref18"), ", ", False),
        (("ref18", "ref38"), ", ", False),
        (("ref18", "ref37"), " and ", False),
    ],
)
def test_acs_table_citation_group_requires_the_same_order_and_targets(
    ids, separator, duplicate
):
    """Constructed variants of a grouped citation in the ACS table viewer."""
    from bs4 import BeautifulSoup

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import Link, Text, walk_content
    from tests.support.silverchair import build_html_payload
    from tests.support.verification.observations import _same_grid

    html = f"""<div class="article-body"><h2>Results</h2>
    <p>{"The observations span a range of catalyst concentrations. " * 30}</p>
    <div class="table-wrap"><div class="table-wrap-title"><span class="label">Table 8.</span></div>
    <div class="table-overflow"><table><tr><td>
    (<a class="xref-bibr js-link-ref" ref-data-modal-source-id="ref18">18</a>,
    <a class="xref-bibr js-link-ref" ref-data-modal-source-id="ref37">37</a>)
    </td></tr></table></div>
    <div class="table-modal"><table><tr><td>
    <xref ref-type="bibr" rid="{ids[0]}">18</xref>{separator}<xref ref-type="bibr" rid="{ids[1]}">37</xref>
    </td></tr></table><div class="table-note">Viewer-only measurement.</div></div>
    </div></div>"""
    client = AcsClient(None, {})
    metadata = {"doi": ACS_SAMPLE_DOI, "title": "Catalyst measurements"}
    payload = build_html_payload(client, html, ACS_SAMPLE_LANDING, metadata)
    article = article_from_payload(client.to_article_model(metadata, payload).to_dict())
    (table,) = article.object_registry.objects.values()
    cells = [
        list(walk_content(part.groups[0].rows[0][0].content)) for part in table.parts
    ]
    expected = [("(18, 37)", [("ref18",), ("ref37",)])]
    if not duplicate:
        expected.append((f"18{separator}37", [(ids[0],), (ids[1],)]))
    assert [
        (
            "".join(t.value for t in cell if isinstance(t, Text)),
            [t.target_ids for t in cell if isinstance(t, Link)],
        )
        for cell in cells
    ] == expected
    assert (
        article.to_ai_markdown(max_tokens="full_text").count("Viewer-only measurement.")
        == 1
    )
    assert _same_grid(*BeautifulSoup(html, "lxml").select("table")) is duplicate


def test_acs_ad_pixel_is_outside_the_article_only_in_its_page_slot():
    """Constructed controls for the page-level advertising image."""
    from bs4 import BeautifulSoup

    from tests.support.verification.source_coverage import _publisher_control

    pixel = '<img width="1" height="1" border="0" alt="" src="https://ipv4.d.adroll.com/seg4/site/campaign">'
    page = BeautifulSoup(
        f"""<body>{pixel}
        {pixel.replace("site/campaign", "data.png")}
        {pixel.replace("ipv4.d.adroll.com", "images.example.org")}
        <article class="article-body"><figure>{pixel}</figure></article></body>""",
        "lxml",
    )
    assert [_publisher_control(n, "acs") for n in page.select("img")] == [
        True,
        False,
        False,
        False,
    ]


@pytest.mark.parametrize(
    ("statement", "shared"),
    [
        ("A.D., B.P., and C.R. contributed equally.", True),
        (
            "A.D., B.P., and C.R. contributed equally to this work. All authors revised the manuscript.",
            True,
        ),
        (
            "A.D., B.P., and C.R. contributed equally to this work package. All authors revised it.",
            False,
        ),
        ("A.D., B.P., and C.R. supervised the study equally.", False),
        ("A.D., B.P., and C.R. have a shared affiliation.", False),
        ("A.D. wrote that the research assistants contributed equally.", False),
    ],
)
def test_acs_brief_contribution_uses_only_the_cards_pointing_to_the_note(
    statement, shared
):
    """Constructed variations of an ACS shared footnote and an unrelated card."""
    from paper_fetch.models.codec import article_from_payload
    from tests.support.silverchair import build_html_payload

    def card(name, target):
        marker = f'<a data-open="{target}" reveal-id="{target}" class="xref-author-notes">○</a>'
        return f"""<div class="al-author-name"><div class="al-author-info-wrap">
        <div class="info-card-author"><div class="name-role-wrap"><div class="info-card-name">{name}<span class="info-card-footnote">{marker}</span></div></div>
        <div class="info-card-affilitation"><div class="aff">Institute</div></div>
        </div></div></div>"""

    html = f"""<div class="content-inner-wrap">
    <div class="widget-ArticleTopInfo"><div class="wi-authors">
    {card("Amy Dane", "N")}{card("Ann Doe", "M")}{card("Ben Poe", "N")}{card("Chris Roe", "N")}
    </div><div class="wi-footnotes">
    <div class="article-footnote"><div class="fn" id="N" content-id="N"><span>○</span><p>{statement}</p></div></div>
    <div class="article-footnote"><div class="fn" id="M" content-id="M"><p>Present address of A.D.</p></div></div>
    </div></div>
    <article class="article-body"><h2>Results</h2><p>{"The catalyst was active in two consecutive trials. " * 25}</p></article></div>"""
    client = AcsClient(None, {})
    metadata = {"doi": ACS_SAMPLE_DOI, "title": "Catalyst activity"}
    payload = build_html_payload(client, html, ACS_SAMPLE_LANDING, metadata)
    article = article_from_payload(client.to_article_model(metadata, payload).to_dict())
    authors = article.metadata.author_records
    owners = [authors[i].author_id for i in (0, 2, 3)]
    records = (
        article.metadata.contributions if shared else article.metadata.author_notes
    )
    (record,) = [item for item in records if item.source_text == statement]
    assert record.role == ("equal_contribution" if shared else "author_note")
    assert record.author_ids == owners
    assert [a.equal_contribution for a in authors] == (
        [True, None, True, True] if shared else [None] * 4
    )
    assert article.metadata.author_notes[-1].author_ids == [authors[1].author_id]
    assert article.to_ai_markdown(max_tokens="full_text").count(statement) == 1
