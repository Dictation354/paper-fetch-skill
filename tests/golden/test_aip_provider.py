from __future__ import annotations

import re
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from zipfile import ZipFile

import pytest
from bs4 import BeautifulSoup

from tests.golden_corpus import (
    build_article_from_fixture,
    golden_corpus_fixture_for_doi,
)
from tests.golden_criteria import golden_criteria_asset, golden_criteria_dir_for_doi
from tests.support.reviewed_publisher_content import _words

AIP_STRUCTURE_DOI = "10.1063/5.0129134"
AIP_STRUCTURE_LANDING = (
    "https://pubs.aip.org/aip/adv/article/12/12/125205/2820011/"
    "On-chip-on-demand-delivery-of-K-for-in-vitro"
)
AIP_TABLE_FORMULA_DOI = "10.1063/5.0188905"
REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "archive,success",
    [
        ("original.html", True),
        ("acquisition/known-gaps-2026-09-16/000-browser_rendered_dom.html", True),
        ("acquisition/primary-refresh-2026-11-29/original.html", True),
        ("acquisition/primary-refresh-2026-11-29/original.html", False),
    ],
)
def test_aip_supplement_download_merges_with_article_control(
    archive, success, tmp_path, monkeypatch
):
    from paper_fetch.models.codec import envelope_from_payload
    from paper_fetch.providers.aip import AipClient
    from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
    from paper_fetch.tracing import fulltext_event
    from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
    from tests.support.reviewed_block_provider_paths import _fetch_through_service

    fixture = golden_corpus_fixture_for_doi(AIP_STRUCTURE_DOI)
    folder = golden_criteria_dir_for_doi(fixture.doi)
    html = (folder / archive).read_text()
    source = BeautifulSoup(html, "lxml")
    (control,) = source.select(".widget-ArticleDataSupplements .dataSuppLink a[href]")
    url = urljoin(fixture.source_url, control["href"])
    responses = {}
    for image in source.select(".fig-section .graphic-wrap img"):
        preview = image["src"]
        path = folder / "body_assets" / Path(urlsplit(preview).path).name
        responses[preview] = http_response(preview, path.read_bytes(), "image/jpeg")
    # Replay the original HTML and archived previews. Only the ZIP is synthetic.
    if success:
        data = BytesIO()
        with ZipFile(data, "w") as package:
            package.writestr("supplement.txt", b"simulated attachment\n" * 128)
        responses[url] = http_response(url, data.getvalue(), "application/zip")
    transport = FixtureHtmlTransport(responses)
    client = AipClient(transport, {})
    metadata = {
        "doi": fixture.doi,
        "title": fixture.title,
        "landing_page_url": fixture.source_url,
    }
    text, extraction = client.extract_markdown(
        html, fixture.source_url, metadata=metadata
    )
    (extracted,) = [
        a for a in extraction["extracted_assets"] if a["kind"] == "supplementary"
    ]
    assert source.select_one(extracted["anchor_key"]) is control
    assert extracted["source_href"] == control["href"]
    raw = RawFulltextPayload(
        provider="aip",
        content=ProviderContent(
            route_kind="html",
            route_name="browser_html",
            source_url=fixture.source_url,
            content_type="text/html",
            body=html.encode(),
            markdown_text=text,
            diagnostics={
                "extraction": extraction,
                "availability_diagnostics": extraction["availability_diagnostics"],
            },
        ),
        trace=[fulltext_event("aip", "ok", route="html")],
    )
    monkeypatch.setattr(client, "fetch_raw_fulltext", lambda *a, **kw: raw)
    monkeypatch.setattr(client, "_direct_http_asset_mode", lambda _: True)
    result = _fetch_through_service(
        client,
        fixture,
        metadata,
        output_dir=tmp_path,
        asset_profile="all",
    )
    envelope = envelope_from_payload(result.to_dict())
    article = envelope.article
    report = evaluate_fetch_acceptance(
        envelope, asset_profile="all", expected_doi=fixture.doi
    )
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert len(article.assets) == 5
    figures = [a for a in article.assets if a.kind == "figure"]
    assert [a.anchor_key for a in figures] == [f"f{i}:image-1" for i in range(1, 5)]
    for i, figure in enumerate(figures, 1):
        assert markdown.count(f"![Figure {i}]({figure.path})") == 1
    (asset,) = [a for a in article.assets if a.kind == "supplementary"]
    (indexed,) = envelope.supplementary.assets
    assert asset.anchor_key == indexed["anchor_key"] == extracted["anchor_key"]
    assert asset.source_href == indexed["source_href"] == control["href"]
    assert asset.original_url == url
    assert sum(call["url"] == url for call in transport.calls) == 1
    assert (
        f"See the [supplementary material]({asset.path or url}) for Figs. S1–S4"
        in markdown
    )
    if success:
        path = Path(asset.path)
        assert path.name == "125205_1_epaps.zip"
        assert path.read_bytes() == data.getvalue()
        label = control.get_text(" ", strip=True)
        assert markdown.count(f"[{label}]({asset.path})") == 1
        assert url not in markdown
        assert not article.quality.asset_failures
        assert report.asset.supplementary.failed == 0
        assert report.asset.local == report.asset.discovered == 5
        assert "missing_path" not in report.asset.failure_codes
        assert report.overall == "complete", report
    else:
        assert not asset.path
        (failure,) = article.quality.asset_failures
        assert failure["status"] == 404 and failure["source_url"] == url
        assert failure["anchor_key"] == asset.anchor_key
        assert report.asset.supplementary.failed == 1
        assert report.overall == "degraded"


def test_real_aip_ion_pump_figure_identity_and_caption() -> None:
    article = build_article_from_fixture(
        golden_corpus_fixture_for_doi(AIP_STRUCTURE_DOI)
    )
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )
    # original.html .fig[data-id=f1]. Compare the complete stable CDN identity;
    # the archived query contains an expiring publisher signature.
    image = re.search(r"!\[Figure 1\]\(([^)]+)\)", markdown)
    assert image
    figure = next(
        a for a in article.assets if a.kind == "figure" and a.path == image.group(1)
    )
    parsed = urlsplit(figure.download_url)
    assert parsed.scheme == "https"
    assert parsed.netloc == "aipp.silverchair-cdn.com"
    assert (
        parsed.path
        == "/aipp/content_public/journal/adv/12/12/10.1063_5.0129134/2/m_125205_1_f1.jpeg"
    )
    assert "Image of the ion pump with the adapter" in figure.caption
    assert "Reactions taking place at the working electrode" in figure.caption
    assert markdown.index(image.group(0)) < markdown.index(
        "Image of the ion pump with the adapter"
    )


def test_real_aip_energy_equations_and_lattice_parameter_table() -> None:
    article = build_article_from_fixture(
        golden_corpus_fixture_for_doi(AIP_TABLE_FORMULA_DOI)
    )
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )
    # original.html jumplink-d1/d2: E=sum_i epsilon_i; epsilon_i=F(phi_i^(1),...,phi_i^(p)).
    from tests.support.canonical_content import comparable_cell

    for number, expected in [
        (1, r"E = \sum\limits_{i}\varepsilon_{i},"),
        (2, r"\varepsilon_{i} = F(\varphi_{i}^{(1)},…,\varphi_{i}^{(p)}),"),
    ]:
        equation = re.search(
            r"\*\*Equation " + str(number) + r"\.\*\*\s*\$\$(.*?)\$\$", markdown, re.S
        )
        assert equation and comparable_cell(expected) == comparable_cell(equation[1])
    compact = re.sub(r"\s+", " ", markdown)
    header = next(line for line in markdown.splitlines() if line.startswith("| Method"))
    assert comparable_cell(
        r"| Method | Lattice parameter / $a / b(\text{Å})$ | Lattice parameter / $c(\text{Å})$ | Lattice parameter / <strong><em>γ</em></strong> (deg) | Max relative error against Expt. (%) |"
    ) == comparable_cell(header)
    assert "<strong><em>γ</em></strong>" in header

    assert "| ACE potential relaxation | 3.115 58 | 4.981 53 | 120 | 0.116 |" in compact
    assert "| DFT relaxation (PBEsol) | 3.112 88 | 4.982 47 | 120 | 0.032 |" in compact
    row = next(
        line for line in markdown.splitlines() if line.startswith("| Experiment")
    )
    assert comparable_cell(
        "| Experiment<sup>64</sup> | 3.111 97 | 4.980 89 | 120 | 0 |"
    ) == comparable_cell(row)
    assert "#c64" in row


def test_original_aip_alt_and_modal_caption_variants_render_once():
    doi = AIP_TABLE_FORMULA_DOI
    soup = BeautifulSoup(
        golden_criteria_asset(doi, "original.html").read_text(), "lxml"
    )
    article = build_article_from_fixture(golden_corpus_fixture_for_doi(doi))
    markdown = article.to_ai_markdown(asset_profile="body", max_tokens="full_text")
    rendered = _words(markdown)
    for figure_id, anchor in [
        (
            "f1",
            "Room temperature thermal conductivities of different materials vs their electronic bandgaps",
        ),
        ("f5", "The effects of biaxial strains on thermal conductivities of"),
    ]:
        figure = soup.select_one(f'.fig-section[data-id="{figure_id}"]')
        modal = soup.select_one(f'.fig-modal[content-id="{figure_id}"]')
        assert anchor in figure.img["alt"]
        assert anchor in modal.select_one(".fig-caption").get_text()
        caption = figure.select_one(".fig-caption")
        for formula in caption.select(".inline-formula"):
            formula.replace_with("FORMULA")
        for run in caption.get_text(" ", strip=True).split("FORMULA"):
            if len(_words(run)) > 20:
                assert _words(run) in rendered
        assert rendered.count(_words(anchor)) == 1
    assert "Refer to the image caption for details" not in markdown


def test_abstract_only_capture_routes_to_same_article_pdf(tmp_path):
    import hashlib
    from types import SimpleNamespace
    from unittest.mock import Mock

    from paper_fetch.providers import browser_runtime
    from paper_fetch.providers._pdf_common import pdf_fetch_result_from_bytes
    from paper_fetch.providers.aip import AipClient
    from tests.support._browser_workflow_deps import install_browser_workflow_deps
    from tests.support.canonical_content import source_prose_blocks, source_soup

    doi = "10.1063/1.39658"
    fixture = golden_corpus_fixture_for_doi(doi)
    soup = source_soup(fixture)
    assert source_prose_blocks(fixture, soup) == []
    assert soup.select_one("meta[name=citation_doi]")["content"] == doi
    pdf_url = soup.select_one("meta[name=citation_pdf_url]")["content"]
    pdf = golden_corpus_fixture_for_doi(doi, historical=True).raw_path.read_bytes()
    page = browser_runtime.BrowserFetchedHtml(
        source_url=fixture.source_url,
        final_url=fixture.source_url,
        html=fixture.raw_path.read_text(),
        title=fixture.title,
        summary="",
        response_status=200,
        response_headers={"content-type": "text/html"},
        browser_context_seed={},
    )
    runtime = browser_runtime.BrowserRuntimeConfig(
        provider="aip",
        doi=doi,
        artifact_dir=tmp_path,
        headless=True,
        user_agent=None,
    )

    def download(candidates, *, request, **kwargs):
        assert candidates[0] == pdf_url
        assert request.expected_identity["doi"] == doi
        return pdf_fetch_result_from_bytes(
            artifact_dir=None,
            source_url=pdf_url,
            final_url=pdf_url,
            pdf_bytes=pdf,
            expected_identity=request.expected_identity,
        )

    client = AipClient(None, {})
    browser_pdf = Mock(side_effect=download)
    install_browser_workflow_deps(
        client,
        load_runtime_config=Mock(return_value=runtime),
        ensure_runtime_ready=Mock(),
        fetch_html_with_browser=Mock(return_value=page),
        warm_browser_context=Mock(return_value=SimpleNamespace(seed={})),
        fetch_pdf_with_browser=browser_pdf,
    )
    metadata = {
        "doi": doi,
        "title": fixture.title,
        "landing_page_url": fixture.source_url,
    }
    payload = client.fetch_raw_fulltext(doi, metadata)
    browser_pdf.assert_called_once()
    assert payload.content.source_url == pdf_url
    assert payload.content.body == pdf
    converted = payload.content.markdown_text
    article = client.to_article_model(metadata, payload)
    assert article.source == "aip_pdf" and article.doi == doi
    assert article.sections[0].text == converted
    delivered = article.to_ai_markdown(max_tokens="full_text").split(
        f"# {fixture.title}\n", 1
    )[1]
    assert (
        hashlib.sha256(delivered.encode()).hexdigest()
        == fixture.load_expected()["pdf_body_sha256"]
    )


def test_archived_aip_reading_columns_round_trip_with_notes_keywords_and_reference_links():
    from urllib.parse import urljoin

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers.aip import AipClient
    from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
    from tests.support.markdown_presentation import visible_markdown

    client = AipClient(None, {})
    for doi in (AIP_STRUCTURE_DOI, AIP_TABLE_FORMULA_DOI, "10.1063/5.0260731"):
        fixture = golden_corpus_fixture_for_doi(doi)
        originals = [fixture.raw_path]
        older = fixture.raw_path.parents[2] / "original.html"
        if older.exists():
            originals.append(older)
        for path in originals:
            html = path.read_text()
            soup = BeautifulSoup(html, "lxml")
            body = soup.select_one(".article-body")
            source = fixture.source_url
            md, fields = client.extract_markdown(html, source, metadata={"doi": doi})
            payload = RawFulltextPayload(
                provider="aip",
                content=ProviderContent(
                    route_kind="html",
                    source_url=source,
                    content_type="text/html",
                    body=html.encode(),
                    markdown_text=md,
                    extracted_assets=fields["extracted_assets"],
                    diagnostics={
                        "extraction": fields,
                        "availability_diagnostics": fields["availability_diagnostics"],
                    },
                ),
            )
            current = client.to_article_model({"doi": doi}, payload)
            encoded = article_from_payload(current.to_dict())
            markdown = encoded.to_ai_markdown(
                include_refs="all", asset_profile="all", max_tokens="full_text"
            )
            assert markdown == current.to_ai_markdown(
                include_refs="all", asset_profile="all", max_tokens="full_text"
            )
            expected_headings = body.select(
                ".widget-ArticleFulltext h2.jumplink-heading, .widget-ArticleFulltext h3.jumplink-heading, .widget-ArticleFulltext h4.section-title"
            )
            expected_headings = [
                n
                for n in expected_headings
                if n.get("id") and not n.css.match(".backreferences-title")
            ]
            expected_by_id = {
                "#" + heading.css.escape(heading["id"]): int(heading.name[1])
                for heading in expected_headings
            }
            observed = [
                (section.source_selector, section.level)
                for section in encoded.sections
                if section.heading and section.source_selector in expected_by_id
            ]
            assert observed == list(expected_by_id.items())
            notice = body.find(
                "h2", attrs={"data-section-title": "SUPPLEMENTARY MATERIAL"}
            )
            assert (
                next(
                    s.kind
                    for s in encoded.sections
                    if s.source_selector == "#" + notice.css.escape(notice["id"])
                )
                == "supplementary"
            )
            for section in encoded.sections:
                assert (
                    section.source_selector
                    and soup.select_one(section.source_selector) is not None
                )
            notes = " ".join(
                s.text for s in encoded.sections if s.kind == "front_matter"
            )
            for note in soup.select(
                ".widget-ArticleTopInfo .wi-footnotes .article-footnote"
            ):
                for piece in note.stripped_strings:
                    assert _words(piece) in _words(visible_markdown(notes)), (
                        doi,
                        piece,
                    )
                for link in note.select("a[href]"):
                    if link["href"].startswith("mailto:"):
                        assert link["href"] in notes
            topics = body.select(
                ".article-metadata-taxonomies > .content-metadata:has(> .article-metadata-taxonomies-title) > a[href]"
            )
            assert all(
                t.get_text(" ", strip=True) in encoded.metadata.keywords for t in topics
            )
            citations = body.select(".ref-list .ref .mixed-citation")
            for node, ref in zip(citations, encoded.references, strict=True):
                for link in node.select("a[href]"):
                    if link.find_parent(class_="citation-links") is None:
                        assert urljoin(source, link["href"]) in ref.raw, (
                            doi,
                            link["href"],
                        )
            for viewer in body.select("#articlefulltext_figshare figshare-widget"):
                for link in viewer.select(
                    'nav[aria-label="Figshare"] a[aria-label][href]'
                ):
                    assert link["href"] in markdown
                for name in viewer.select(
                    "header span.frontend-filesViewer-inlineMode-header-module__fileName--l1HGx"
                ):
                    assert name.get_text(strip=True) in visible_markdown(markdown)
            controls = body.select(
                ".graphic-wrap .fig-orig a, .fig-modal > .close-reveal-modal, .citation-links a"
            )
            assert controls
            assert all(
                x not in markdown
                for x in (
                    "Open figure viewer",
                    "Download slide",
                    "Google Scholar",
                    "Search ADS",
                    "Showing 1/2:",
                )
            )
            assert all(
                s.get_text(strip=True) not in markdown.split("\n\n")
                for s in body.select(
                    ".permissionstatement-section-wrapper > .copyright-holder"
                )
            )


def test_paired_silverchair_figures_keep_unique_viewer_content_in_order(tmp_path):
    from dataclasses import replace

    from paper_fetch.models.codec import article_from_payload
    from tests.support.markdown_presentation import visible_markdown

    for doi in (AIP_TABLE_FORMULA_DOI, "10.1098/rsif.2019.0334"):
        fixture = golden_corpus_fixture_for_doi(doi)
        source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
        owner = source.select_one(".fig-section[data-id]")
        viewer = source.select_one(f'.fig-modal[content-id="{owner["data-id"]}"]')
        caption = viewer.select_one("figure > .fig-caption")
        original = owner.select_one(".fig-caption p")
        anchor = next(t.strip() for t in original.strings if len(t.strip()) > 35)
        assert anchor in caption.get_text()
        # The archive repeats the caption. This variant adds a distinct
        # opening paragraph and a note alongside the paired figure.
        extra = source.new_tag("p")
        extra.string = "Measurement uncertainty in this panel is shown by shading."
        caption.insert(0, extra)
        note = source.new_tag("p")
        note.string = "The second axis uses the same calibration."
        viewer.figure.insert_after(note)
        path = tmp_path / "article.html"
        path.write_text(str(source))
        binding = dict(fixture.baseline_input, path=str(path))
        article = build_article_from_fixture(
            replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
        )
        article = article_from_payload(article.to_dict())
        output = visible_markdown(
            article.to_ai_markdown(
                include_refs="all", asset_profile="body", max_tokens="full_text"
            )
        )
        expected = [
            " ".join(text.split()) for text in (extra.string, anchor, note.string)
        ]
        for text in expected:
            assert output.count(text) == 1
        assert (
            output.index(expected[0])
            < output.index(expected[1])
            < output.index(expected[2])
        )
        [figure] = [
            a
            for a in article.assets
            if a.kind == "figure"
            and a.anchor_key in {owner["data-id"], f"{owner['data-id']}:image-1"}
        ]
        assert expected[0] in figure.caption


def test_topic_panel_keeps_neighboring_note_and_link(tmp_path):
    from dataclasses import replace

    from paper_fetch.models.quality import filtered_body_sections

    fixture = golden_corpus_fixture_for_doi(AIP_STRUCTURE_DOI)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    panel = source.select_one(".article-metadata-taxonomies > .content-metadata")
    topics = [a.get_text(strip=True) for a in panel.select(":scope > a[href]")]
    note = source.new_tag("p")
    note.string = "Additional classification details accompany the source data."
    link = source.new_tag("a", href="https://example.org/classification")
    link.string = "Classification protocol"
    panel.append(note)
    panel.append(link)
    path = tmp_path / "original.html"
    path.write_text(str(source))
    sample = dict(
        fixture.sample, baseline_input=dict(fixture.baseline_input, path=str(path))
    )
    article = build_article_from_fixture(replace(fixture, sample=sample))
    assert article.metadata.keywords == topics
    (section,) = (s for s in article.sections if note.string in s.text)
    assert section.kind == "front_matter" and section not in filtered_body_sections(
        article.sections
    )
    markdown = article.to_ai_markdown(max_tokens="full_text")
    assert markdown.count(note.string) == 1
    assert markdown.index(note.string) < markdown.index(
        f"[{link.string}]({link['href']})"
    )
