from __future__ import annotations

import json
import re
from pathlib import Path
from unittest.mock import Mock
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
from tests.support.replay import freeze_reading_artifacts
from tests.support.verification.source_coverage import source_elements


def _read_appendix_article(doi, tmp_path):
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.providers.browser_runtime.types import BrowserFetchedHtml
    from paper_fetch.providers.browser_workflow.asset_download import (
        plan_browser_asset_download,
    )
    from paper_fetch.providers.royalsocietypublishing import (
        RoyalsocietypublishingClient,
    )
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.source_snapshot import SourceSnapshotBundle
    from tests.support._browser_workflow_deps import (
        browser_runtime_config,
        browser_workflow_deps,
    )
    from tests.support._paper_fetch_support import FixtureHtmlTransport
    from tests.support.verification.source_audit import audit_source

    record, data = _record(doi, "acquisition/original.html")
    page = BeautifulSoup(data.decode(), "lxml")
    assert page.select_one("meta[name=citation_doi]")["content"] == doi
    browser = BrowserFetchedHtml(
        record["requested_url"],
        record["final_url"],
        data.decode(),
        None,
        {},
        None,
        "",
        {},
    )
    provider = "royalsocietypublishing"
    deps = browser_workflow_deps(
        load_runtime_config=Mock(
            return_value=browser_runtime_config(str(tmp_path), provider, doi)
        ),
        ensure_runtime_ready=Mock(),
        fetch_html_with_browser=Mock(return_value=browser),
        fetch_pdf_with_browser=Mock(side_effect=AssertionError("Unexpected fallback")),
    )
    metadata = {"doi": doi}
    transport = FixtureHtmlTransport({})
    with RuntimeContext(transport=transport, asset_profile="none") as ctx:
        client = RoyalsocietypublishingClient(transport, ctx.env, deps=deps)
        result = client.fetch_result(
            doi, metadata, tmp_path, asset_profile="none", context=ctx
        )
        snapshot = SourceSnapshotBundle.capture(provider, doi, metadata, result.content)
        assert snapshot.primary == data
        replay = extract_source_payload(client, snapshot, ctx)
        restored = client.to_article_model(metadata, replay, context=ctx)
        deps.fetch_html_with_browser.assert_called_once()
        assert not transport.calls
        article = article_from_payload(json.loads(result.article.to_json()))
        assert restored.sections == article.sections
        assert restored.references == article.references
        assert restored.object_registry == article.object_registry
        assert not audit_source(result.content, article)["checks"]["issues"]
        plans = {
            profile: plan_browser_asset_download(
                client=client,
                article_id=doi,
                output_dir=tmp_path,
                asset_profile=profile,
                assets=client.inventory_for_profile(result.content, profile),
            )
            for profile in ("body", "all")
        }
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "all", root=tmp_path, operation="index"
    )
    assert not checks.issues and not checks.publication.issues
    body = files["body.md"]
    objects = json.loads(files["objects.json"])["objects"]
    sections = json.loads(files["sections.json"])["sections"]
    by_id = {row["section_id"]: row for row in sections}
    group, first, second = [s for s in article.sections if s.kind == "appendix"]
    assert [page.select_one(s.source_selector) for s in (group, first, second)] == (
        page.select("h2.backappendixgroup-title, h3.appendix-title")
    )
    assert first.parent_id == second.parent_id == group.section_id
    assert (
        by_id[group.section_id]["subtree_end_byte"]
        == by_id[second.section_id]["end_byte"]
    )
    [supplement] = [s for s in article.sections if s.kind == "supplementary"]
    assert not supplement.parent_id
    [control] = page.select(".widget-ArticleDataSupplements .dataSuppLink a[href]")
    [attachment] = [o for o in objects if o["kind"] == "attachment"]
    assert attachment["section_id"] == supplement.section_id
    assert not plans["body"].supplementary_assets
    [asset] = plans["all"].supplementary_assets
    assert asset["source_href"] == control["href"]
    [span] = attachment["occurrences"]
    assert body[span["start_byte"] : span["end_byte"]].decode() == (
        f"[{control.get_text(strip=True)}]({urljoin(record['final_url'], control['href'])})"
    )
    return page, article, body, objects, by_id, plans


def test_royal_appendix_figures_preserve_source_order_and_download_scope(tmp_path):
    page, article, body, objects, by_id, plans = _read_appendix_article(
        "10.1098/rspa.2021.0180", tmp_path
    )
    paths = {id(node): path for path, node in source_elements(page)}
    sources = page.select(
        ".article-body .fig-section, .article-body p > img.content-image"
    )
    figures = [o for o in objects if o["kind"] == "figure"]
    assert len(figures) == len(sources) == 19
    assert [n.get("data-id") for n in sources[-4:]] == [
        None,
        "RSPA20210180F16",
        "RSPA20210180F17",
        "RSPA20210180F18",
    ]
    expected = {"body": [], "all": []}
    assets = {a.object_id: a for a in article.assets}
    grouped = []
    for source, obj in zip(sources, figures, strict=True):
        owner = source.find_parent(class_="article-section-wrapper")
        title = page.find(id=owner["data-section-parent-id"])
        section = by_id[obj["section_id"]]
        assert page.select_one(section["source_selector"]) is title
        region = "appendix" if title.css.match("h3.appendix-title") else "body"
        assert obj["region"] == section["region"] == region
        model = article.object_registry.objects[obj["object_id"]]
        assert {origin.region for origin in model.origins} == {region}
        native = source if source.name == "img" else source.figure
        assert obj["origins"][0]["source"]["node_path"] == paths[id(native)]
        [image] = [o for o in obj["occurrences"] if o["role"] == "inline_media"]
        assert (
            section["start_byte"]
            <= image["start_byte"]
            < image["end_byte"]
            <= section["end_byte"]
        )
        image_bytes = body[image["start_byte"] : image["end_byte"]]
        if source.name == "img":
            assert not obj["label"]
            assert b"m_rspa20210180f19.png" in image_bytes
        else:
            preview = Path(urlparse(native.img["data-src"]).path).name
            viewer = Path(urlparse(native.select_one("a.fig-link")["href"]).path)
            assert viewer.stem == Path(preview.removeprefix("m_")).stem
            control = urlparse(native.select_one("a.download-slide")["href"])
            slide = Path(urlparse(parse_qs(control.query)["image"][0]).path)
            full = assets[obj["object_id"]].full_size_url
            if slide.stem == viewer.stem:
                assert full and Path(urlparse(full).path).name == slide.name
                assert slide.name.encode() in image_bytes
            else:
                grouped.append(source["data-id"])
                assert not full and preview.encode() in image_bytes
            [caption] = [o for o in obj["occurrences"] if o["role"] == "description"]
            assert image["end_byte"] <= caption["start_byte"]
            assert source.select_one(".fig-label").get_text(strip=True) in (
                body[caption["start_byte"] : caption["end_byte"]].decode()
            )
        if region == "body":
            expected["body"].append(obj["object_id"])
        expected["all"].append(obj["object_id"])
    assert grouped == [f"RSPA20210180F{i}" for i in (4, 5, 7, 10, 14)]
    assert len(expected["body"]) == 15
    for key, ids in expected.items():
        assert [asset["object_id"] for asset in plans[key].body_assets] == ids


def test_royal_data_statement_and_numbered_appendix_equations(tmp_path):
    from paper_fetch.models.segments import MathInline, walk_content
    from tests.support.verification.formula_fidelity import _latex_symbols, _mathml

    page, article, body, _, by_id, _ = _read_appendix_article(
        "10.1098/rspa.2024.0753", tmp_path
    )
    paths = {id(node): path for path, node in source_elements(page)}
    assert len(page.select("meta[name=citation_reference]")) == 85
    assert len(page.select(".ref-list .ref")) == len(article.references) == 86
    [data] = [s for s in article.sections if s.kind == "data_availability"]
    heading = page.select_one("h2.dataavailabilitystatement-title")
    assert page.select_one(data.source_selector) is heading
    paragraphs = heading.find_next_sibling().select(".article-section-wrapper > p")
    assert len(paragraphs) == 2
    assert [paths[id(p)] for p in paragraphs] == [
        b.source.node_path for b in data.segments
    ]
    row = by_id[data.section_id]
    assert row["region"] == "availability"
    visible = visible_markdown(body[row["start_byte"] : row["end_byte"]].decode())
    expected = heading.get_text() + "".join(p.get_text() for p in paragraphs)
    assert "".join(visible.split()) == "".join(expected.split())
    _, first, second = [s for s in article.sections if s.kind == "appendix"]
    assert row["end_byte"] < by_id[first.section_id]["start_byte"]
    assert [b.source.node_path for b in first.segments] == [
        paths[id(p)]
        for p in page.select_one(first.source_selector).find_next_sibling().select("p")
    ]
    group = page.select_one(second.source_selector).find_next_sibling()
    sources = group.select(".formula-wrap > .disp-formula")
    equations = [
        n
        for n in walk_content(second.segments)
        if isinstance(n, MathInline) and n.display
    ]
    assert len(sources) == len(equations) == 3
    row = by_id[second.section_id]
    part = body[row["start_byte"] : row["end_byte"]].decode()
    cursor = 0
    for index, (source, equation) in enumerate(zip(sources, equations, strict=True), 1):
        assert equation.source.node_path == paths[id(source)]
        assert tuple(_mathml(source.math)) == tuple(_latex_symbols(equation.latex))
        label = source.find_next_sibling(class_="label").get_text(strip=True)
        assert label == f"B {index}"
        assert part.count(equation.latex) == 1
        cursor = part.index(equation.latex, cursor) + len(equation.latex)
        cursor = part.index(label, cursor) + len(label)


def test_royal_statement_tails_belong_to_the_source_subsection(tmp_path):
    fixture = golden_corpus_fixture_for_doi("10.1098/rsos.201188")
    page = BeautifulSoup(fixture.raw_path.read_bytes().decode(), "lxml")
    article = build_article_from_fixture(fixture, asset_profile="none")
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "all", root=tmp_path, operation="index"
    )
    assert not checks.issues and not checks.publication.issues
    body = files["body.md"]
    by_id = {s["section_id"]: s for s in json.loads(files["sections.json"])["sections"]}
    paths = {id(node): path for path, node in source_elements(page)}
    heads = {
        page.select_one(section.source_selector)["id"]: section
        for section in article.sections
        if section.heading
    }
    statements = page.select("h4.formalstatement-title")
    assert len(statements) == 20
    tails = []
    for title in statements:
        claim = heads[title["id"]]
        wrapper = page.find(id=title["id"] + "-content")
        parent = heads[wrapper["data-section-parent-id"]]
        assert (parent.level, claim.level) == (3, 4)
        assert claim.parent_id == parent.section_id
        assert claim.segments and all(
            segment.source.node_path.startswith(paths[id(wrapper)] + "/")
            for segment in claim.segments
        )
        for sibling in wrapper.find_next_siblings():
            assert (
                sibling["data-section-parent-id"] == wrapper["data-section-parent-id"]
            )
            tail = article.sections[claim.source_order + 1]
            assert tail.continuation_of == parent.section_id
            assert tail.parent_id == parent.parent_id
            assert tail.level == 3 and not tail.heading
            [paragraph] = tail.segments
            assert paragraph.source.node_path == paths[id(sibling.p)]
            first, continued = by_id[parent.section_id]["content_ranges"]
            assert first["end_byte"] <= by_id[claim.section_id]["start_byte"]
            assert by_id[claim.section_id]["end_byte"] == continued["start_byte"]
            fragment = body[continued["start_byte"] : continued["end_byte"]]
            assert body.count(fragment) == 1 and not fragment.startswith(b"#")
            lead = sibling.p.find(string=True, recursive=False).strip()
            assert lead in visible_markdown(fragment.decode())
            tails.append(tail.section_id)
    assert len(tails) == 4
    assert tails == [s.section_id for s in article.sections if s.continuation_of]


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
    assert "full_size_url" not in figures["Figure 1."]
    assert "/m_rsos150470f01.jpeg" in figures["Figure 1."]["preview_url"]
    assert "/rsos150470f02.jpeg" in figures["Figure 2."]["full_size_url"]
    assert "full_size_url" not in figures["Figure 3."]
    assert "/rsos150470f04.jpeg" in figures["Figure 4."]["full_size_url"]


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
    rows = [
        [td.get_text(strip=True) for td in tr.select("td")]
        for tr in BeautifulSoup(markdown, "lxml").select("table tbody tr")
    ]
    assert (
        rows.count(
            [
                "[9]",
                "35 samples from ex vivo RAA",
                "atrial model calibration",
                "0D",
                "RVAC",
            ]
        )
        == 1
    )
    assert visible_markdown(
        "The parameter set for each member of the virtual cohort can be obtained in three ways"
    ) in visible_markdown(markdown)
    assert (
        rows.count(
            [
                "[22]",
                r"$70\ {}\text{(training)} + 60\ {}\text{(test)} + 3\ {}(12\ {}k\ {}\text{samples})$",
                "shape uncertainty",
                "LA",
                "SID",
            ]
        )
        == 1
    )
    assert (
        rows.count(
            [
                "[23,24]",
                "5 PsAF",
                "patient-specific modelling of atrial action potentials",
                "",
                "1:1",
            ]
        )
        == 1
    )
    assert all(row[0] != "[" for row in rows if row)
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
    assert "**Table 1** Results from PCA for male dominance" in " ".join(
        markdown.split()
    )
    assert (
        "**Table 2** Full model outputs from generalized linear negative binomial model"
        in " ".join(markdown.split())
    )
    first, second = BeautifulSoup(markdown, "lxml").select("table")
    assert [cell.text for cell in first.select("thead th")] == ["", "PC1", "PC2"]
    assert [cell.text for cell in second.select("thead th")] == [
        "parameter",
        "estimate",
        "s.e.",
        "z-value",
        "Pr(>|z|)",
    ]
    # In the source these estimators use a superscript Roman numeral.
    estimators = [
        cell
        for cell in second.select("tbody td:first-child")
        if cell.select_one("em + sup")
    ]
    assert [cell.decode_contents() for cell in estimators] == [
        "<em>F</em><sup>III</sup>",
        "PC2: <em>F</em><sup>III</sup>",
    ]
    assert visible_markdown("## Ethics") in visible_markdown(markdown)
    assert visible_markdown("## Data accessibility") in visible_markdown(markdown)
    assert visible_markdown("Dryad Digital Repository") in visible_markdown(markdown)
    assert visible_markdown("## Acknowledgements") in visible_markdown(markdown)
    assert visible_markdown("Daniel Nugent") in visible_markdown(markdown)
    assert "Download slide" not in markdown
    assert "Article navigation" not in markdown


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
    assert re.findall(r"(?m)^- — \*\*Condition (\d):", markdown) == ["1", "2"]
    assert not re.search(r"(?m)^- —$", markdown)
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
    equations = re.findall(r"(?ms)^\$\$\n(.*?)\n\$\$\n\n(3\.[12])$", markdown)
    assert [label for _, label in equations] == ["3.1", "3.2"]
    assert r"\mathrm{d}S" in equations[0][0]
    assert r"\mathrm{d}I_{E}" in equations[1][0]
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
    assert "A quantal system in an eigenstate" in extraction.abstract_sections[0].text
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
