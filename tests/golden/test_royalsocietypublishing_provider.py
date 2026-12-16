from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup

from paper_fetch.providers import (
    _royalsocietypublishing_html,
)
from tests.golden_corpus import (
    build_article_from_fixture,
    golden_corpus_fixture_for_doi,
)
from tests.golden_criteria import golden_criteria_sample_for_doi
from tests.support.acquired_publisher_inputs import CapturedSourceFixture, _record
from tests.support.canonical_content import comparable_cell
from tests.support.markdown_presentation import visible_markdown


def test_recorded_section_links_resolve_to_original_heading_targets() -> None:
    doi = "10.1098/rsif.2019.0334"
    path = "acquisition/article-response-2026-09-15.bin"
    record, body = _record(doi, path)
    soup = BeautifulSoup(body, "lxml")
    assert soup.select_one('meta[name="citation_doi"]')["content"] == doi
    links = soup.select('.article-body a[href="#s2"], .article-body a[href="#s3"]')
    assert [a["href"] for a in links] == ["#s2", "#s3", "#s2", "#s2", "#s2", "#s3"]
    sample = golden_criteria_sample_for_doi(doi)
    sample.update(
        captured_source_path=sample["assets"][path],
        source_url=record["final_url"],
        landing_url=record["final_url"],
        route_kind="html",
    )
    article = build_article_from_fixture(
        CapturedSourceFixture(sample["sample_id"], sample)
    )
    assert article.quality.has_fulltext
    markdown = article.to_ai_markdown(include_refs="all", max_tokens="full_text")
    cursor = 0
    for link in links:
        legacy_id = link["href"][1:]
        targets = soup.select(f'.article-body h2[data-legacyid="{legacy_id}"]')
        assert len(targets) == 1
        target = targets[0]
        assert target["id"] == {"s2": "19033670", "s3": "19033689"}[legacy_id]
        assert soup.find(id=target["id"]) is target
        assert f"## {target.get_text(' ', strip=True)}" in markdown
        expected = (
            f"[{link.get_text(strip=True)}]({record['final_url']}#{target['id']})"
        )
        cursor = markdown.index(expected, cursor) + len(expected)
        assert f"]({link['href']})" not in markdown
    assert markdown.count(f"]({record['final_url']}#19033670)") == 4
    assert markdown.count(f"]({record['final_url']}#19033689)") == 2
    external = soup.select_one(
        '.article-body a[href="https://github.com/ogplexus/WAIT"]'
    )
    assert f"[{external.get_text(strip=True)}]({external['href']})" in markdown


def _render_markdown_for_fixture(doi: str, *, historical: bool = False) -> str:
    fixture = golden_corpus_fixture_for_doi(doi, historical=historical)
    article = build_article_from_fixture(fixture)
    return article.to_ai_markdown(include_refs="all")


def test_royal_fixture_extracts_signed_original_viewer_and_preview_urls() -> None:
    fixture_path = Path(
        "tests/fixtures/golden_criteria/10.1098_rsta.2019.0558/original.html"
    )
    extraction = _royalsocietypublishing_html.extract_markdown(
        fixture_path.read_text(encoding="utf-8"),
        "https://royalsocietypublishing.org/doi/10.1098/rsta.2019.0558",
    )
    figures = [
        asset for asset in extraction.extracted_assets if asset.get("kind") == "figure"
    ]

    assert len(figures) == 2
    for index, asset in enumerate(figures, start=1):
        full_size_url = str(asset["full_size_url"])
        preview_url = str(asset["preview_url"])
        figure_page_url = str(asset["figure_page_url"])
        assert asset["url"] == full_size_url
        assert f"rsta20190558f0{index}.png" in urlparse(full_size_url).path
        assert f"m_rsta20190558f0{index}.png" in urlparse(preview_url).path
        assert "/view-large/figure/" in figure_page_url
        assert urlparse(figure_page_url).path.endswith(f"rsta20190558f0{index}.tif")
        assert set(parse_qs(urlparse(full_size_url).query)) >= {
            "Expires",
            "Signature",
            "Key-Pair-Id",
        }
        assert "/view-large/figure/" not in full_size_url


def test_royal_grouped_slide_url_is_not_assigned_to_the_wrong_figure() -> None:
    fixture_path = Path(
        "tests/fixtures/golden_criteria/10.1098_rsos.150470/original.html"
    )
    extraction = _royalsocietypublishing_html.extract_markdown(
        fixture_path.read_text(encoding="utf-8"),
        "https://royalsocietypublishing.org/doi/10.1098/rsos.150470",
    )
    figures = {
        str(asset["heading"]): asset
        for asset in extraction.extracted_assets
        if asset.get("kind") == "figure"
    }

    assert len(figures) == 5
    assert "full_size_url" not in figures["Figure 1"]
    assert "/m_rsos150470f01.jpeg" in figures["Figure 1"]["preview_url"]
    assert "/rsos150470f02.jpeg" in figures["Figure 2"]["full_size_url"]
    assert "full_size_url" not in figures["Figure 3"]
    assert "/rsos150470f04.jpeg" in figures["Figure 4"]["full_size_url"]


def test_markdown_contract_structure_fixture() -> None:

    # markdown-review: purpose=structure doi=10.1098/rsta.2019.0558
    markdown = _render_markdown_for_fixture("10.1098/rsta.2019.0558")
    assert visible_markdown(
        "# Creation and application of virtual patient cohorts of heart models"
    ) in visible_markdown(markdown)
    assert "# 10.1098/rsta.2019.0558" not in markdown
    assert visible_markdown("## Abstract") in visible_markdown(markdown)
    assert markdown.count("## Abstract") == 1
    assert visible_markdown("virtual patient cohorts") in visible_markdown(markdown)
    assert visible_markdown(
        "Schematic of the strategies for obtaining a virtual cohort"
    ) in visible_markdown(markdown)
    assert visible_markdown(
        "| [9] | 35 samples from ex vivo RAA | atrial model calibration | 0D | RVAC |"
    ) in visible_markdown(markdown)
    assert visible_markdown(
        "The parameter set for each member of the virtual cohort can be obtained in three ways"
    ) in visible_markdown(markdown)
    assert comparable_cell(
        "| [22] | $70\\,\\text{(training)} + 60\\,\\text{(test)} + 3\\,(12\\, k\\,\\text{samples})$ | shape uncertainty | LA | SID |"
    ) in comparable_cell(markdown)
    assert visible_markdown(
        "| [23,24] | 5 PsAF | patient-specific modelling of atrial action potentials |  | 1:1 |"
    ) in visible_markdown(markdown)
    assert "| [ |" not in markdown
    assert visible_markdown("## Authors' contributions") in visible_markdown(markdown)
    assert visible_markdown("## Competing interests") in visible_markdown(markdown)
    assert visible_markdown("## Funding") in visible_markdown(markdown)
    assert visible_markdown(
        "We declare we have no competing interest."
    ) in visible_markdown(markdown)
    assert visible_markdown("RF Government Act No. 211") in visible_markdown(markdown)
    assert visible_markdown(
        "Bootstrap methods: another look at the jackknife"
    ) in visible_markdown(markdown)
    assert visible_markdown(
        "A new optimizer using particle swarm theory"
    ) in visible_markdown(markdown)
    assert re.search(r"(?m)^1\. Niederer SA", markdown)
    assert not re.search(r"(?m)^- Niederer SA", markdown)
    assert not re.search(r"(?m)^- Efron B\\s*\\.?\\s*1992\\s*$", markdown)
    assert not re.search(r"(?m)^- Eberhart R, Kennedy J\\s*\\.?\\s*1995\\s*$", markdown)
    assert "creativecommons" not in markdown.lower()
    assert "which permits unrestricted use" not in markdown
    assert "Close navigation menu" not in markdown
    assert "Open figure viewer" not in markdown
    assert "javascript:;" not in markdown
    assert not re.search(r"(?m)^- Figure$", markdown)
    assert "\n## Figures\n" not in markdown


def test_markdown_contract_table_fixture() -> None:
    # markdown-review: purpose=table doi=10.1098/rspb.2020.0097
    markdown = _render_markdown_for_fixture("10.1098/rspb.2020.0097")
    assert visible_markdown("table 1") in visible_markdown(markdown)
    assert visible_markdown("male reproductive success") in visible_markdown(markdown)
    assert visible_markdown(
        "Table 1: Results from PCA for male dominance"
    ) in visible_markdown(markdown)
    assert visible_markdown(
        "Table 2: Full model outputs from generalized linear negative binomial model"
    ) in visible_markdown(markdown)
    assert len(re.findall(r"(?m)^\|\s*\| PC1\s*\| PC2\s*\|", markdown)) == 1
    assert (
        comparable_cell(markdown).count(
            comparable_cell(r"| parameter | estimate | s.e. | z-value | Pr(>\|z\|) |")
        )
        == 1
    )
    # Original table cells use a superscript Roman numeral for this estimator.
    assert re.search(r"(?m)^\|\s*\*F\*<sup>III</sup>\s*\| .+ \|$", markdown)
    assert re.search(r"(?m)^\|\s*PC2: \*F\*<sup>III</sup>\s*\| .+ \|$", markdown)
    assert not re.search(r"(?m)^(?:F|PC2: F) <sup>III</sup> \|", markdown)
    assert visible_markdown("## Ethics") in visible_markdown(markdown)
    assert visible_markdown("## Data accessibility") in visible_markdown(markdown)
    assert visible_markdown("Dryad Digital Repository") in visible_markdown(markdown)
    assert visible_markdown("## Acknowledgements") in visible_markdown(markdown)
    assert visible_markdown("Daniel Nugent") in visible_markdown(markdown)
    assert "Download slide" not in markdown
    assert "Article navigation" not in markdown
    assert re.search("(?m)^\\|.+\\|$", markdown)


def test_markdown_contract_formula_fixture() -> None:
    # markdown-review: purpose=formula doi=10.1098/rsos.201188
    markdown = _render_markdown_for_fixture("10.1098/rsos.201188")
    assert "Black" in markdown
    assert "Scholes" in markdown
    assert r"\text{price} = \text{BS}(S_{0},K,T,\sigma)." in markdown
    assert comparable_cell(
        r"x_{t}^{i} = \sum\limits_{\, j = 1}^{n}a_{ij}x_{t - 1}^{j}"
    ) in comparable_cell(markdown)
    assert "consensus to $" in markdown
    assert r"}{\overset{\sim}{X}}_{t - 1}e_{t}" not in markdown
    # The captured mtext literally contains a backslash followed by NBSP.
    assert r"\text{and\textbackslash{}~}" in markdown
    assert "Atand" not in markdown
    assert "εinot" not in markdown
    assert "- —" not in markdown
    assert "Open figure viewer" not in markdown
    assert "Download slide" not in markdown
    assert "javascript:;" not in markdown
    assert re.search(r"(?m)^1\. Schinckus C", markdown)
    assert not re.search(r"(?m)^- Schinckus C", markdown)
    assert re.search("(?:\\$|Equation|BS)", markdown)


def test_markdown_contract_figure_fixture() -> None:

    # markdown-review: purpose=figure doi=10.1098/rsos.150470
    markdown = _render_markdown_for_fixture("10.1098/rsos.150470")
    assert "figures 1" in markdown
    assert "Plesiochelys" in markdown
    assert "Palaeobiogeographic distribution" in markdown
    assert "### 3.3 Referred material" in markdown
    assert "NHMUK R3370, a basicranium" in markdown
    assert "### 3.9 Referred material" in markdown
    assert "NHMUK OR44178b" in markdown
    assert "Download slide" not in markdown
    assert "Article navigation" not in markdown
    assert not re.search(r"(?m)^- Figure$", markdown)
    assert re.search("(?:figure|figures 1)", markdown)
    assert "\n## Figures\n" not in markdown


def test_markdown_contract_supplementary_fixture() -> None:
    # markdown-review: purpose=supplementary doi=10.1098/rsif.2019.0334
    markdown = _render_markdown_for_fixture("10.1098/rsif.2019.0334")
    assert "electronic supplementary material" in markdown
    assert "hepatitis C virus" in markdown
    assert "\nEquation 3.2:" in markdown
    assert not re.search(r"Equation 3\.1: .+ Equation 3\.2:", markdown)
    assert "Download citation" not in markdown
    assert "Article navigation" not in markdown


def test_markdown_contract_references_fixture() -> None:
    # markdown-review: purpose=references doi=10.1098/rsos.201200
    markdown = _render_markdown_for_fixture("10.1098/rsos.201200")
    assert "## References" in markdown
    assert re.search(r"(?m)^1\. Wright PA", markdown)
    assert re.search(r"(?m)^2\. Zimmer AM", markdown)
    assert not re.search(r"(?m)^- Wright PA", markdown)
    assert "Reference" in markdown
    assert "Google Scholar" not in markdown
    assert "Download citation" not in markdown


def test_markdown_contract_pdf_fallback_fixture() -> None:
    """PDF fallback Markdown uses the shared text-only PDF conversion baseline."""

    # markdown-review: purpose=pdf_fallback doi=10.1098/rsta.2020.0108
    markdown = _render_markdown_for_fixture("10.1098/rsta.2020.0108", historical=True)
    assert markdown.strip()
    assert re.search(r"(?m)^#{1,6}\s+\S+", markdown) or re.search(
        r"[A-Za-z]{20,}", markdown
    )
    assert "## 1. Introduction" in markdown
    assert "Many recent and spectacular advances in the world of materials" in markdown
    assert "Access Denied" not in markdown
    assert "<html" not in markdown.lower()
    assert "Object moved" not in markdown


def test_silverchair_source_regions_survive_model_roundtrip(subtests):
    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import iter_golden_corpus_fixtures
    from tests.support.scientific_content import scientific_text_key

    for fixture in iter_golden_corpus_fixtures():
        if (
            fixture.provider != "royalsocietypublishing"
            or fixture.route_kind == "pdf_fallback"
        ):
            continue
        with subtests.test(doi=fixture.doi):
            soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
            body = soup.select_one(".article-body")
            article = build_article_from_fixture(fixture)
            restored = article_from_payload(article.to_dict())
            assert restored is not None
            output = restored.to_ai_markdown(
                include_refs="all", asset_profile="all", max_tokens="full_text"
            )
            assert output == article.to_ai_markdown(
                include_refs="all", asset_profile="all", max_tokens="full_text"
            )
            expected = [
                h.get_text(" ", strip=True)
                for h in body.select("h2,h3,h4,h5,h6")
                if "backreferences-title" not in h.get("class", [])
            ]
            assert [
                "".join(visible_markdown("## " + s.heading).split())
                for s in restored.sections
                if s.heading
            ] == ["".join(text.split()) for text in expected]
            assert all(s.source_selector for s in restored.sections)
            notes = soup.select(
                ".widget-ArticleTopInfo .wi-footnotes .article-footnote"
            )
            front = [s for s in restored.sections if s.kind == "front_matter"]
            if notes:
                before_abstract = restored.sections[
                    : next(
                        i
                        for i, s in enumerate(restored.sections)
                        if s.kind == "abstract"
                    )
                ]
                visible = scientific_text_key(
                    " ".join(
                        s.text for s in before_abstract if s.kind == "front_matter"
                    )
                )
                for note in notes:
                    assert scientific_text_key(note.get_text()) in visible
                    for link in note.select('a[href^="mailto:"]'):
                        assert any(link["href"] in s.text for s in front)
            subjects = body.select_one(
                ".widget-SolrResourceMetadata .content-metadata-subjects"
            )
            label = subjects.strong.get_text(strip=True)
            expected = f"**{label}** " + ", ".join(
                f"[{link.get_text(strip=True)}]({urljoin(fixture.source_url, link['href'])})"
                for link in subjects.select(":scope > a")
            )
            [panel] = [s for s in front if s.text == expected]
            assert output.count(expected) == 1
            assert restored.sections.index(panel) < next(
                i for i, s in enumerate(restored.sections) if s.kind == "body"
            )
            assert restored.metadata.keywords == [
                n.get_text(" ", strip=True)
                for n in body.select(
                    ".content-metadata-keywords a.content-metadata--item"
                )
            ]
            assert len(restored.references) == len(body.select(".ref-list .ref"))
            for source, asset in zip(
                body.select(".fig-section"),
                (a for a in restored.assets if a.kind == "figure"),
                strict=True,
            ):
                assert asset.anchor_key == source["data-id"]
                modal = body.find(id=source["data-id"])
                assert modal is not None
                assert source.select_one(".fig-caption").get_text(
                    strip=True
                ) == modal.select_one(".fig-caption").get_text(strip=True)
                for anchor in source.select(".graphic-wrap .fig-orig > a"):
                    assert f"]({anchor['href']})" not in output
            for text in (
                "Open figure viewer",
                "Search ADS",
                "Download slide",
                "Google Scholar",
            ):
                assert text not in output


def test_pdf_only_silverchair_widget_exposes_original_abstract_and_fulltext_gate():
    from paper_fetch.extraction.html.signals import HtmlExtractionFailure
    from paper_fetch.http import HttpTransport
    from paper_fetch.providers.royalsocietypublishing import (
        RoyalsocietypublishingClient,
    )
    from tests.support.acquired_publisher_inputs import _record

    doi = "10.1098/rspa.1984.0023"
    record, data = _record(doi, "acquisition/subscription-2026-09-15/response-001.bin")
    html = data.decode()
    source = BeautifulSoup(html, "lxml")
    assert source.select_one(".widget-instance-ArticleFulltext_Abstract")
    expected = source.select_one("section.abstract").get_text(" ", strip=True)
    extraction = _royalsocietypublishing_html.extract_markdown(
        html, record["final_url"]
    )
    assert not extraction.body_evidence
    assert "A quantal system in an eigenstate" in expected
    assert (
        "A quantal system in an eigenstate" in extraction.abstract_sections[0]["text"]
    )
    for component in source.select(
        ".article-body .pdf-notice, .article-body .article-top-info-user-restricted-options"
    ):
        assert component.get_text(" ", strip=True) not in extraction.markdown_text
    client = RoyalsocietypublishingClient(HttpTransport(), {})
    import pytest

    with pytest.raises(HtmlExtractionFailure) as rejected:
        client.extract_markdown(html, record["final_url"], metadata={"doi": doi})
    assert rejected.value.reason in {
        "abstract_only",
        "insufficient_body",
        "confirmed_paywall",
        "confirmed_article_paywall",
    }
