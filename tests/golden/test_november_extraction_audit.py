"""November audit: final persisted output and immutable source identities."""

import hashlib
import json
import os
import re
import subprocess
from urllib.parse import urlsplit

import pytest
from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from paper_fetch.acquisition import is_pdf_article
from paper_fetch.models.codec import article_from_payload, model_to_payload
from paper_fetch.models.markdown import iter_markdown_images
from paper_fetch.models.render import render_provider_preview
from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.golden_criteria import golden_criteria_asset, golden_criteria_sample
from tests.paths import REPO_ROOT
from tests.support.replay import build_article_from_fixture, persisted_fixture_markdown

CURRENT = [
    "10.1016_j.edumed.2018.09.002",
    "10.1021_acsomega.3c06992",
    "10.1021_acsomega.4c03987",
    "10.1029_2004gb002273",
    "10.1038_nature12915",
    "10.1038_nature13376",
    "10.1038_s41612-021-00218-2",
    "10.1063_1.39658",
    "10.1063_5.0188905",
    "10.1073_pnas.2317456120",
    "10.1088_1681-7575_ae1dfc",
    "10.1088_1748-9326_ab7d02",
    "10.1088_2058-9565_ac3460",
    "10.1093_bioinformatics_btaa823",
    "10.1109_CICTN64563.2025.10932570",
    "10.1109_RITA.2026.3668995",
    "10.1109_TBME.2024.3434477",
    "10.1109_TCOMM.2024.3395332",
    "10.1109_TDEI.2024.3373549",
    "10.1109_TIM.2024.3509573",
    "10.1111_cas.16395",
    "10.1111_gcb.15322",
    "10.1111_gcb.16011",
    "10.1111_gcb.16386",
    "10.1111_gcb.16414",
    "10.1111_gcb.16455",
    "10.1111_gcb.16561",
    "10.1111_gcb.16745",
    "10.1111_gcb.16758",
    "10.1111_gcb.16998",
    "10.1111_gcb.17141",
    "10.1126_science.adz3492",
    "10.1371_journal.pcbi.1003118",
    "10.3389_fmars.2023.1101972",
    "10.3389_fpls.2020.01216",
    "10.3390_ijerph18094484",
    "10.3390_s23010001",
]


@pytest.mark.parametrize("sample_id", CURRENT)
def test_audited_current_output_is_persisted_and_links_are_portable(
    sample_id, tmp_path
):
    fixture = golden_corpus_fixture_for_doi(golden_criteria_sample(sample_id)["doi"])
    article = build_article_from_fixture(fixture)
    markdown = persisted_fixture_markdown(fixture, article)
    baseline = golden_criteria_asset(fixture.doi, "extracted.md")
    output = tmp_path / "article.md"
    output.write_text(markdown)
    assert output.read_bytes() == baseline.read_bytes()
    if not is_pdf_article(article):
        assert "javascript:" not in markdown
    html = BeautifulSoup(
        MarkdownIt("commonmark", {"html": True}).render(markdown), "lxml"
    )
    local_ids = {n["id"] for n in html.select("[id]")}
    for anchor in [] if is_pdf_article(article) else html.select("a[href]"):
        href = anchor["href"]
        assert not href.startswith("/"), href
        if href.startswith("#"):
            assert href[1:] in local_ids, href
    if fixture.provider == "ieee":
        soup = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
        originals = soup.select("div.figure.figure-full.table")
        expected = [
            re.search(r"TABLE\s+([IVXLCDM]+|\d+)", n.get_text(" "), re.I)[1]
            for n in originals
        ]
        actual = [
            i.alt.removeprefix("Table ")
            for i in iter_markdown_images(markdown)
            if i.alt.startswith("Table ")
        ]
        assert actual == expected
    if sample_id == "10.1093_bioinformatics_btaa823":
        soup = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
        calls = [
            a
            for a in soup.select("table a[data-open]")
            if str(a.get("href", "")).startswith("javascript:")
        ]
        assert len(calls) == 20
        for call in calls:
            note = soup.find(class_="footnote", attrs={"content-id": call["data-open"]})
            target = note.find_previous_sibling()["id"]
            assert f"{fixture.source_url}#{target}" in markdown
    if sample_id == "10.1126_science.adz3492":
        soup = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
        for anchor in soup.select('a[data-xml-rid][href^="#core-collateral-"]'):
            assert f"{fixture.source_url}#{anchor['data-xml-rid']}" in markdown
    if sample_id == "10.1073_pnas.2317456120":
        assert "> The study quantifies" in markdown
        assert "&gt; The study quantifies" not in markdown
    if sample_id == "10.1016_j.edumed.2018.09.002":
        xml = BeautifulSoup(fixture.raw_path.read_bytes(), "xml")
        labels = [node.get_text(strip=True) for node in xml.select("figure > label")]
        assert labels == ["Figura 1", "Figura 2", "Figura 3"]
        rendered = BeautifulSoup(MarkdownIt().render(markdown), "lxml")
        images = rendered.select('img[alt^="Figura "]')
        assert [img["alt"] for img in images] == labels
        assert [
            img.parent.find_next_sibling().strong.get_text() for img in images
        ] == labels
    if fixture.provider == "frontiers":
        assert not re.search(r"et al\.\s*\.", markdown)
        count = 6 if "fpls" in sample_id else 1
        assert markdown.count("## Supplementary") == 1
        xml = BeautifulSoup(fixture.raw_path.read_bytes(), "xml")
        expected = [
            item["xlink:href"]
            for item in xml.select("back > sec > supplementary-material")
        ]
        assert expected == [f"Table_{number}.docx" for number in range(1, count + 1)]
        assert [
            a.get_text(strip=True)
            for a in html.select("a[href]")
            if a.get_text(strip=True) in expected
        ] == expected
        if count == 1:
            assert "public-pages-files-2025.frontiersin.org" in markdown
    if sample_id == "10.1063_1.39658":
        assert article.metadata.title == "High throughput x-ray astronomy"
        assert 'title: "High throughput x-ray astronomy"' in markdown
        assert "# High throughput x-ray astronomy\n" in markdown
        # The converter's complete body is retained byte for byte.
        expected = json.loads(
            golden_criteria_asset(fixture.doi, "expected.json").read_text()
        )
        body = markdown.split("# High throughput x-ray astronomy\n", 1)[1]
        assert hashlib.sha256(body.encode()).hexdigest() == expected["pdf_body_sha256"]


@pytest.mark.parametrize(
    "doi,count",
    [
        ("10.1021/acsomega.3c06992", 8),
        ("10.1021/acsomega.4c03987", 10),
        ("10.1063/5.0188905", 6),
    ],
)
def test_all_24_signed_images_match_saved_source_objects(doi, count):
    from tests.support.acquired_publisher_inputs import capture_url_identity

    fixture = golden_corpus_fixture_for_doi(doi)
    article = build_article_from_fixture(fixture)
    markdown = persisted_fixture_markdown(fixture, article)
    baseline = golden_criteria_asset(doi, "extracted.md")
    images = list(iter_markdown_images(markdown))
    if fixture.provider == "acs":
        # These captures contain signed body images. The separately sourced
        # visual abstract is retained even when its bytes were never archived.
        source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
        graphic = source.select_one(".graphical-abstract .fig-graphic img")
        from tests.support.silverchair import public_cdn_link

        expected_url = public_cdn_link(graphic.get("data-src") or graphic["src"])
        assert [i.url for i in images if i.alt == "Visual Abstract"] == [expected_url]
        images = [i for i in images if i.alt != "Visual Abstract"]
    assert len(images) == count
    provenance = json.loads(
        golden_criteria_asset(doi, "acquisition/provenance.json").read_text()
    )

    def identity(url):
        return capture_url_identity(url, provider=fixture.provider)

    records = provenance["records"]
    for image in images:
        assert not urlsplit(image.url).scheme
        path = (baseline.parent / image.url).resolve()
        assert path.is_file()
        asset = next(
            a
            for a in article.assets
            if a.path and (REPO_ROOT / a.path).resolve() == path
        )
        record = next(
            r
            for r in records
            if golden_criteria_asset(doi, r["body_file"]).resolve() == path
            and identity(asset.download_url)
            in {identity(r.get(k, "")) for k in ("requested_url", "final_url")}
        )
        assert hashlib.sha256(path.read_bytes()).hexdigest() == record["sha256"]


def test_acs_wide_table_keeps_all_source_rows_under_one_number():
    fixture = golden_corpus_fixture_for_doi("10.1021/acsomega.3c06992")
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    wrapper = source.find(id="tbl2").find_parent(class_="table-wrap")
    article = build_article_from_fixture(fixture)
    restored = article_from_payload(json.loads(json.dumps(model_to_payload(article))))
    markdown = persisted_fixture_markdown(fixture, restored)
    assert markdown.count("**Table 2.**") == 1
    actual = BeautifulSoup(markdown.split("**Table 2.**")[1], "lxml").select("table")
    visible = wrapper.select(".table-overflow > table")
    assert len(visible) == len(actual) == 2

    def content(cell):
        return "".join(cell.get_text().split()).replace("\xad", "")

    for original, final in zip(visible, actual, strict=True):
        assert [
            [content(c) for c in row.select("td")] for row in final.select("tbody tr")
        ] == [
            [content(c) for c in row.select("td")]
            for row in original.select("tbody tr")
        ]
        assert [
            (c["colspan"], content(c)) for c in final.select("thead th[colspan]")
        ] == [(c["colspan"], content(c)) for c in original.select("thead th[colspan]")]


def _historical_html(doi):
    fixture = golden_corpus_fixture_for_doi(doi)
    paths = {
        "10.1021/jacs.6c10062": "acquisition/current-19-2026-09-18/001-browser_rendered_dom.html",
        "10.1088/1681-7575/ae1dfc": "acquisition/fulltext-baselines-2026-10-21/service-001-browser_rendered_dom.html",
    }
    key = paths.get(doi)
    if key is None:
        key = next(
            k
            for k in fixture.sample["assets"]
            if "official-reacquisition-2026-09-19/raw_sources/" in k
            and k.endswith(".html")
        )
    return fixture, golden_criteria_asset(doi, key).read_text()


def test_historical_acs_multiline_title_and_sections_are_complete():
    from paper_fetch.providers.acs import AcsClient
    from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
    from tests.support._paper_fetch_support import FixtureHtmlTransport

    fixture, source = _historical_html("10.1021/jacs.6c10062")
    soup = BeautifulSoup(source, "lxml")
    client = AcsClient(FixtureHtmlTransport({}), {})
    metadata = {"doi": fixture.doi}
    markdown, extraction = client.extract_markdown(
        source, fixture.source_url, metadata=metadata
    )
    article = client.to_article_model(
        metadata,
        RawFulltextPayload(
            provider="acs",
            content=ProviderContent(
                route_kind="html",
                source_url=fixture.source_url,
                content_type="text/html",
                body=source.encode(),
                markdown_text=markdown,
                merged_metadata=metadata,
                body_sections=extraction.pop("body_sections"),
                diagnostics={"extraction": extraction},
            ),
        ),
    )
    rendered = article.to_ai_markdown(max_tokens="full_text")
    assert "# " + " ".join(soup.h1.get_text(" ", strip=True).split()) + "\n" in rendered
    for heading in soup.select("h2, h3, h4"):
        text = " ".join(heading.get_text(" ", strip=True).split())
        if text.startswith(("Preparation", "Cation-Dependent")):
            assert any(
                line.startswith("#") and text in line for line in rendered.splitlines()
            )


@pytest.mark.parametrize(
    "doi",
    [
        "10.48550/arxiv.1406.2661v1",
        "10.48550/arxiv.2605.06659v1",
        "10.48550/arxiv.2605.06667v1",
        "10.1088/1681-7575/ae1dfc",
    ],
)
def test_historical_math_replays_from_html_in_current_reader(doi, tmp_path):
    reader = os.environ.get("PAPER_FETCH_REVIEW_READER_ROOT")
    if not reader:
        pytest.skip("requires explicitly selected installed LitRoot")
    fixture, source = _historical_html(doi)
    if fixture.provider == "arxiv":
        from paper_fetch.providers._arxiv_html import _extract_arxiv_html_markdown

        extracted = _extract_arxiv_html_markdown(
            source,
            "https://arxiv.org/html/" + doi.split("arxiv.")[1],
            metadata={"doi": doi},
        )
        markdown = extracted.markdown_text
    else:
        from paper_fetch.providers.iop import IopClient
        from tests.support._paper_fetch_support import FixtureHtmlTransport

        markdown, _ = IopClient(FixtureHtmlTransport({}), {}).extract_markdown(
            source, fixture.source_url, metadata={"doi": doi}
        )
    presentation = BeautifulSoup(
        MarkdownIt("commonmark", {"html": True}).render(markdown), "lxml"
    )
    assert not any("$" in code.get_text() for code in presentation.select("pre code"))
    output = tmp_path / "replayed.md"
    output.write_text(markdown)
    result = subprocess.run(
        [
            "node",
            str(REPO_ROOT / "scripts/review_markdown_math.mjs"),
            "--modules-root",
            reader,
            str(output),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr or result.stdout[-2000:]
    report = json.loads(result.stdout)["files"][0]
    assert report["formulas"] > 0 and not report["errors"]


def test_historical_emo_decorative_icons_do_not_split_the_resource_table():
    from paper_fetch.providers._arxiv_html import _extract_arxiv_html_markdown

    fixture, source = _historical_html("10.48550/arxiv.2605.06663v1")
    soup = BeautifulSoup(source, "lxml")
    icons = [
        image
        for image in soup.select("img")
        if image.get("src", "").endswith(("blog.png", "search.png"))
    ]
    assert len(icons) == 2
    extracted = _extract_arxiv_html_markdown(
        source, "https://arxiv.org/html/2605.06663v1", metadata={"doi": fixture.doi}
    )
    markdown = extracted.markdown_text
    images = list(iter_markdown_images(markdown))
    assert not any(image.url.endswith(("blog.png", "search.png")) for image in images)
    for icon in icons:
        links = icon.find_parent("tr").select("a[href]")
        assert links
        for link in links:
            assert link["href"] in markdown
    assert not any(line.strip() == "|" for line in markdown.splitlines())


def test_saved_plos_xml_tables_appear_once_and_reference_names_keep_spacing():
    from paper_fetch.providers.plos import parse_plos_xml

    for doi in ["10.1371/journal.pcbi.1003118", "10.1371/journal.pbio.0040298"]:
        source = golden_criteria_asset(
            doi, "acquisition/source-completion-2026-09-18/001-http_response_entity.xml"
        ).read_bytes()
        soup = BeautifulSoup(source, "xml")
        extracted = parse_plos_xml(
            source, source_url="https://journals.plos.org/article/file?id=" + doi
        )
        assert extracted is not None
        markdown = render_provider_preview(extracted.body_sections)
        rendered = BeautifulSoup(MarkdownIt("commonmark").render(markdown), "lxml")
        objects = [
            o for o in extracted.sources.registry.objects.values() if o.kind == "table"
        ]
        for table, obj in zip(soup.select("table-wrap"), objects, strict=True):
            label = table.find("label").get_text(" ", strip=True)
            assert obj.label == label and table["id"] in obj.reference_targets
            object_doi = table.select_one(
                ":scope > object-id[pub-id-type=doi]"
            ).get_text(strip=True)
            url = f"https://doi.org/{object_doi}"
            (link,) = rendered.select(f'a[href="{url}"]')
            assert link.get_text(strip=True) == label
            assert link.parent.name == "strong" and link.parent.parent.name == "p"
        for original, reference in zip(
            soup.select("ref-list > ref"), extracted.references, strict=True
        ):
            for name in original.select("name"):
                expected = " ".join(
                    " ".join(n.get_text(strip=True).split())
                    for n in name.find_all(recursive=False)
                )
                assert expected in reference["raw"]


@pytest.mark.parametrize(
    "doi,count",
    [
        ("10.1088/1681-7575/ae1dfc", 22),
        ("10.1088/1748-9326/ab7d02", 27),
        ("10.1088/2058-9565/ac3460", 44),
        ("10.1088/1748-9326/aa9f73", 70),
    ],
)
def test_iop_bibliography_preserves_nonempty_publisher_slots(doi, count):
    fixture = golden_corpus_fixture_for_doi(doi)
    soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    original = soup.select('meta[name="citation_reference"]')
    slots = [
        index
        for index, node in enumerate(original, 1)
        if node.get("content", "").strip()
    ]
    article = build_article_from_fixture(fixture)
    assert len(slots) == len(article.references) == count
    # The physical meta ordinal survives empty records. Author-year citations
    # supply no printed number, even when the target ID ends in an integer.
    seen = {
        a.get_text(strip=True)
        for a in soup.select('a[href*="#"]')
        if (m := re.search(r"bib(\d+)$", a["href"])) and a.get_text(strip=True) == m[1]
    }
    for slot, ref in zip(slots, article.references, strict=True):
        node = original[slot - 1]
        ordinal = len(node.find_previous_siblings("meta")) + 1
        assert ref.segments[0].source.node_path == f"/html[1]/head[1]/meta[{ordinal}]"
        if str(slot) in seen:
            assert ref.label == str(slot) and ref.raw.startswith(f"{slot}. ")
        else:
            assert not ref.label and not ref.raw.startswith(f"{slot}. ")
        if match := re.search(
            r"citation_doi=(.*?)(?=;\s*citation_\w+=|;?\s*$)", node["content"]
        ):
            raw = match[1]
            assert ref.raw_identifier == raw
            if ";" in raw:
                from html import escape
                from urllib.parse import unquote

                restored = article_from_payload(model_to_payload(article))
                copy = restored.references[slots.index(slot)]
                assert copy.raw_identifier == raw
                assert copy.canonical_doi == raw.casefold()
                assert unquote(copy.rendered_target) == "https://doi.org/" + raw
                output = persisted_fixture_markdown(fixture, restored)
                assert escape(raw) in output
                assert f"[DOI]({copy.rendered_target})" in output
    if doi.endswith("ae1dfc"):
        assert re.search(
            r"10\s*\^\s*\{?[-−]\s*8", persisted_fixture_markdown(fixture, article)
        )


@pytest.mark.parametrize(
    "doi,markers",
    [
        ("10.1109/TCOMM.2024.3395332", ["#### Remark 2:"]),
        (
            "10.1038/s41586-026-11124-z",
            [
                "## Acknowledgements",
                "## Funding",
                "## Contributions",
                "## Ethics declarations",
            ],
        ),
        (
            "10.1126/science.ady3136",
            [
                "### License information:",
                "Author Accepted Manuscript (AAM)",
                "## Supplementary Materials",
            ],
        ),
        (
            "10.1126/science.adp0212",
            [
                "## Supplementary Materials",
                "Correction (8 August 2024)",
                "Figures 1 and 4, A to C",
            ],
        ),
        (
            "10.1111/gcb.15322",
            ["By obtaining a time derivative"],
        ),
        (
            "10.1175/jpo-d-23-0234.1",
            [
                "## APPENDIX A",
                "### Numerical Solution of the Instanton Equations",
                "This pseudocode is used",
                "## APPENDIX B",
            ],
        ),
        (
            "10.1098/rsos.150470",
            ["*Plesiochelys etalloni*", "## References (58 total, showing 58)"],
        ),
    ],
)
def test_source_specific_statements_and_controls(doi, markers):
    fixture = golden_corpus_fixture_for_doi(doi)
    article = build_article_from_fixture(fixture)
    markdown = persisted_fixture_markdown(fixture, article)
    if fixture.provider == "wiley":
        soup = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
        before, after = [
            soup.select_one(f'.inline-equation[id$="-disp-{n:04d}"]') for n in (8, 9)
        ]
        assert all(
            not n.select_one(".inline-equation__label").get_text(strip=True)
            for n in (before, after)
        )
        markers = [before.img["src"], *markers, after.img["src"]]
    pos = 0
    for marker in markers:
        pos = markdown.index(marker, pos) + len(marker)


def test_arxiv_abstract_ends_before_four_figures_and_methods():
    fixture = golden_corpus_fixture_for_doi("10.48550/arxiv.2605.06666v1")
    soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    original = soup.select_one(".ltx_abstract")
    assert original and not original.select("figure")
    article = build_article_from_fixture(fixture)
    markdown = persisted_fixture_markdown(fixture, article)
    abstract, body = markdown.split("## Full text")
    assert "![" not in abstract
    prose, _ = body.split("## I Methods")
    for number in range(1, 5):
        assert f"![Figure {number}]" in prose


def test_mdpi_new_template_equation_and_inline_variables_from_same_article():
    fixture = golden_corpus_fixture_for_doi("10.3390/math11030657")
    soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    state = json.loads(soup.select_one("#__NUXT_DATA__").string)
    key = (
        urlsplit(soup.select_one("link[rel=canonical]")["href"])
        .path.strip("/")
        .replace("/", "-")
    )
    record = next(entry for entry in state if isinstance(entry, dict) and key in entry)
    contents = BeautifulSoup(state[state[record[key]]["contents"]], "lxml")
    formula_id = "FD1-mathematics-11-00657"
    assert soup.find(id=formula_id).find("mjx-lazy")
    equation = contents.find(id=formula_id).math
    assert equation.find("msub") and equation.find("msup")
    assert equation.find("mi").get_text(strip=True) == "Y"
    article = build_article_from_fixture(fixture)
    markdown = persisted_fixture_markdown(fixture, article)
    display = markdown.split("An SFA model can be described by Equation (1):", 1)[
        1
    ].split("where", 1)[0]
    assert re.search(r"\$\$\s*Y_\{i\}.*?e\^\{vi - ui\}.*?\$\$\s*\(1\)", display, re.S)
    assert re.search(r"The random error term \$[^$]*v_\{i\}[^$]+\$ is mainly", markdown)
    assert re.search(
        r"The non-negative error term \$[^$]*u_\{i\}[^$]+\$ takes", markdown
    )


def test_ieee_pdf_rejects_same_prefix_with_different_final_digit():
    from paper_fetch.providers._pdf_common import (
        PdfFetchFailure,
        pdf_fetch_result_from_bytes,
    )

    fixture = golden_corpus_fixture_for_doi("10.1109/PGEC.1967.264619")
    with pytest.raises(PdfFetchFailure) as failure:
        pdf_fetch_result_from_bytes(
            artifact_dir=None,
            source_url=fixture.source_url,
            final_url=fixture.source_url,
            pdf_bytes=fixture.raw_path.read_bytes(),
            expected_identity={"doi": "10.1109/PGEC.1967.264618"},
        )
    assert failure.value.kind == "identity_mismatch"
