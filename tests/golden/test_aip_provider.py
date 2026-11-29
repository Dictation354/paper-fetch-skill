from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from tests.golden_corpus import (
    build_article_from_fixture,
    golden_corpus_fixture_for_doi,
)
from tests.golden_criteria import golden_criteria_asset
from tests.support.reviewed_publisher_content import _words

AIP_STRUCTURE_DOI = "10.1063/5.0129134"
AIP_STRUCTURE_LANDING = (
    "https://pubs.aip.org/aip/adv/article/12/12/125205/2820011/"
    "On-chip-on-demand-delivery-of-K-for-in-vitro"
)
AIP_TABLE_FORMULA_DOI = "10.1063/5.0188905"
REPO_ROOT = Path(__file__).resolve().parents[2]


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
