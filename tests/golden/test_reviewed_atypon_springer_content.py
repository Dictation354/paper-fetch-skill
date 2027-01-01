"""Reviewed publisher originals: prose order, complete visible references and cells.

Image-only equations/tables prove source identity, never OCR transcription.
Old Nature, modern Nature and Springer Classic are separate original templates.
"""

import html
import json
import re
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import pytest
from bs4 import BeautifulSoup

from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.support.canonical_content import comparable_cell
from tests.support.markdown_presentation import visible_markdown
from tests.support.replay import build_article_from_fixture
from tests.support.reviewed_html_publisher_content import _table_cell
from tests.support.reviewed_publisher_content import _words
from tests.support.test_evidence import evidence_cache as cache

CASES = [
    (
        "10.1111/gcb.16414",
        ".article-section__full",
        ".article-section__references li",
        59,
    ),
    ("10.1126/science.ady3136", "#bodymatter", '#bibliography [role="listitem"]', 71),
    ("10.1073/pnas.2406303121", "#bodymatter", '#bibliography [role="listitem"]', 78),
    ("10.1038/nature12915", ".main-content", ".c-article-references__text", 51),
    ("10.1038/s41561-022-00912-7", ".main-content", ".c-article-references__text", 95),
    ("10.1007/s10584-011-0143-4", ".main-content", ".c-article-references__text", 39),
    (
        "10.1175/jamc-d-24-0048.1",
        "#articleBody",
        "#contentRoot .reference > p.citationText",
        44,
    ),
]


REFERENCE_CAPTURES = [
    (*case, case[0].startswith(("10.1073/", "10.1126/"))) for case in CASES
] + [
    (doi, body, "#bibliography .citations[id]", count, False)
    for doi, body, _, count in CASES
    if doi.startswith(("10.1073/", "10.1126/"))
]


@cache
def _review(doi, historical=False):
    fixture = golden_corpus_fixture_for_doi(doi, historical=historical)
    soup = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    article = build_article_from_fixture(fixture)
    return (
        soup,
        article,
        article.to_ai_markdown(
            include_refs="all", asset_profile="all", max_tokens="full_text"
        ),
    )


@pytest.mark.parametrize(
    "doi,body_selector,ref_selector,count,historical", REFERENCE_CAPTURES
)
def test_all_visible_reference_entries_preserve_text_and_order(
    doi, body_selector, ref_selector, count, historical
):
    soup, article, markdown = _review(doi, historical)
    originals = soup.select(ref_selector)
    assert len(originals) == len(article.references) == count
    rendered = _words(html.unescape(markdown.split("## References", 1)[1]))
    cursor = 0
    for index, (node, ref) in enumerate(
        zip(originals, article.references, strict=True), 1
    ):
        original = BeautifulSoup(str(node), "lxml")
        for ui in original.select(
            ".label, .citation-label, .citation-links, .extra-links, .ref-links, .external-links"
        ):
            ui.decompose()
        expected = _words(original.get_text(" ", strip=True))
        assert _words(html.unescape(re.sub(r"^\d+\.\s*", "", ref.raw))) == expected, (
            doi,
            index,
            ref.raw,
            original.get_text(" ", strip=True),
        )
        cursor = rendered.index(expected, cursor) + len(expected)


@pytest.mark.parametrize("doi,body_selector,ref_selector,count", CASES)
def test_major_body_sections_prose_runs_remain_in_source_order(
    doi, body_selector, ref_selector, count
):
    soup, _, markdown = _review(doi)
    body = soup.select_one(body_selector)
    assert body is not None
    rendered = _words(markdown.split("## References", 1)[0])
    cursor = checked = 0
    for node in body.select("h2,h3,h4,p,div[role=paragraph]"):
        if (
            node.find_parent(["figure", "table"])
            or node.find_parent(class_="c-article-references__item")
            or node.find_parent(class_="reference")
        ):
            continue
        title = node.get_text(" ", strip=True)
        if node.name.startswith("h") and title.casefold().rstrip(".") in {
            "references",
            "references and notes",
            "acknowledgments",
            "acknowledgements",
            "author contributions",
            "change history",
        }:
            break
        if node.name in {"p", "div"} and node.find(["p", "h2", "h3", "h4"]):
            continue
        if not title:
            continue
        runs = (
            [title]
            if node.name.startswith("h")
            else [str(t) for t in node.strings if len(_words(str(t))) >= 55]
        )
        for run in runs:
            if doi == "10.1038/nature12915" and run == "Online Methods":
                run = "Methods"
            expected = _words(re.sub(r"\brefs?\.\s*$", "", run))
            assert expected in rendered[cursor:], (doi, node.name, run[:230])
            cursor = rendered.index(expected, cursor) + len(expected)
            checked += 1
    assert checked >= 25, (doi, checked)


@pytest.mark.parametrize("doi", ["10.1073/pnas.2406303121"])
def test_complete_representative_table_preserves_every_value_and_column(doi):
    soup, _, markdown = _review(doi)
    originals = [
        [
            _table_cell(c.get_text(" ", strip=True))
            for c in tr.find_all(["td", "th"], recursive=False)
        ]
        for tr in soup.select_one("table").select("tr")
    ]
    rows = [
        [_table_cell(c) for c in line.strip().strip("|").split("|")]
        for line in markdown.splitlines()
        if line.startswith("|")
    ]
    assert len(originals) == 13
    cursor = 0
    for row in originals:
        assert row in rows[cursor:], (doi, row)
        cursor = rows.index(row, cursor) + 1


@pytest.mark.parametrize(
    "doi,index,author,title,identifier",
    [
        (
            CASES[0][0],
            0,
            "Arora",
            "Small temperature benefits provided by realistic afforestation efforts",
            "10.1038/ngeo1182",
        ),
        (
            CASES[0][0],
            29,
            "Lian",
            "Biophysical impacts of northern vegetation changes on seasonal warming patterns",
            "10.1038/s41467-022-31671-z",
        ),
        (
            CASES[0][0],
            58,
            "Zhu",
            "Greening of the Earth and its drivers",
            "10.1038/nclimate3004",
        ),
        (
            CASES[1][0],
            0,
            "Mutsaers",
            "The impact of fibrotic diseases on global mortality from 1990 to 2019",
            "10.1186/s12967-023-04690-7",
        ),
        (
            CASES[1][0],
            35,
            "Currie",
            "Live Imaging of Axolotl Digit Regeneration Reveals Spatiotemporal Choreography",
            "10.1016/j.devcel.2016.10.013",
        ),
        (
            CASES[1][0],
            70,
            "Mui",
            "JosephJYW/HA_TissueMechanics_Science2026",
            "10.5281/zenodo.18458384",
        ),
        (
            CASES[2][0],
            0,
            "World Health Organization",
            "Number of COVID-19 deaths reported to WHO",
            None,
        ),
        (CASES[2][0], 39, "Samuel", "Antiviral actions of interferons", None),
        (
            CASES[2][0],
            77,
            "Miao",
            "On identifiability of nonlinear ODE models and applications in viral dynamics",
            "10.1137/090757009",
        ),
        (
            CASES[3][0],
            0,
            "Cox",
            "Acceleration of global warming due to carbon-cycle feedbacks",
            None,
        ),
        (
            CASES[3][0],
            25,
            "Schwalm",
            "Does terrestrial drought explain global CO2 flux anomalies",
            None,
        ),
        (
            CASES[3][0],
            50,
            "Alexander",
            "Climate Change 2013: The Physical Science Basis",
            None,
        ),
        (CASES[4][0], 0, "Ligtvoet", "The Geography of Future Water Challenges", None),
        (
            CASES[4][0],
            47,
            "Findell",
            "Rising temperatures increase importance of oceanic evaporation",
            "10.1175/jcli-d-19-0145.1",
        ),
        (
            CASES[4][0],
            94,
            "Pfahl",
            "On the relationship between extratropical cyclone precipitation and intensity",
            "10.1002/2016gl068018",
        ),
        (
            CASES[5][0],
            0,
            "Aerts",
            "Climate change in contrasting river basins",
            "10.1079/9780851998350.0000",
        ),
        (
            CASES[5][0],
            19,
            "Mae",
            "Thermail drilling and temperature measurements",
            None,
        ),
        (
            CASES[5][0],
            38,
            "Zhang",
            "Observed degree-day factors and their spatial variation",
            "10.3189/172756406781811952",
        ),
        (
            CASES[6][0],
            0,
            "Akter",
            "Climatology of the premonsoon Indian dryline",
            "10.1002/joc.4968",
        ),
        (
            CASES[6][0],
            22,
            "Jiménez",
            "Assessment of the GOES-16 clear sky mask product",
            "10.3390/rs12101630",
        ),
        (
            CASES[6][0],
            43,
            "Ziegler",
            "Convective initiation at the dryline: A modeling study",
            "10.1175/1520-0493(1997)125<1001:ciatda>2.0.co;2",
        ),
    ],
)
def test_reviewed_first_middle_last_reference_identity(
    doi, index, author, title, identifier
):
    _, article, _ = _review(doi)
    ref = article.references[index]
    assert author in visible_markdown(ref.raw) and title in visible_markdown(ref.raw)
    assert ref.doi == identifier


def test_wiley_complete_approved_device_table_preserves_all_rows():
    soup, _, markdown = _review("10.1111/cas.16395")
    original = soup.select_one("table.article-section__table")
    header = original.find("th").get_text(" ", strip=True)
    blocks = re.findall(r"(?m)(?:^\|[^\n]*\n)+", markdown)
    (table,) = (
        block
        for block in blocks
        if _table_cell(block.split("|", 2)[1]) == _table_cell(header)
    )
    rows = [
        [_table_cell(c) for c in line.strip().strip("|").split("|")]
        for line in table.splitlines()
    ]
    cursor = 0
    for tr in original.select("tr"):
        row = [
            _table_cell(c.get_text(" ", strip=True))
            for c in tr.find_all(["th", "td"], recursive=False)
        ]
        assert len(row) == 7
        assert row in rows[cursor:], row
        cursor = rows.index(row, cursor) + 1
    assert cursor == len(rows) == 20


def test_science_entire_precipitation_variability_equation():
    soup, _, markdown = _review("10.1126/science.adp0212")
    formula = soup.select_one('math[display="block"]')
    assert formula.get_text(" ", strip=True) == "σ P ≈ σ − ω m q l g"
    expected = r"\sigma P \approx \sigma(- \frac{\omega_{\text{m}}q_{\text{l}}}{g})"
    blocks = [comparable_cell(v) for v in re.findall(r"\$\$(.*?)\$\$", markdown, re.S)]
    assert any(comparable_cell(expected) in block for block in blocks)


def test_wiley_original_figure_and_image_only_formula_identity():
    from paper_fetch.providers.atypon_browser_workflow import (
        extract_atypon_browser_workflow_markdown,
    )
    from tests.golden_criteria import golden_criteria_asset

    soup, article, markdown = _review("10.1111/gcb.16414")
    image_url = (
        "/cms/asset/6ec811d9-e77c-4f0b-86f6-b34f4f936ff2/gcb16414-fig-0001-m.jpg"
    )
    assert soup.select_one(".article-section__full img")["data-lg-src"] == image_url
    figure = next(asset for asset in article.assets if asset.kind == "figure")
    assert urlsplit(figure.full_size_url).path == image_url
    assert figure.download_url == figure.full_size_url
    assert Path(figure.path).read_bytes().startswith(b"\xff\xd8")
    assert markdown.count(f"![Figure 1]({figure.path})") == 1
    doi = "10.1111/gcb.15322"
    raw = golden_criteria_asset(doi, "original.html").read_text()
    soup = BeautifulSoup(raw, "lxml")
    image_url = "/cms/asset/9841141f-ff64-4347-a2f1-c0fa2b92a994/gcb15322-math-0001.png"
    node = soup.select_one(f'img[src="{image_url}"]')
    assert node is not None
    # No alt equation text is supplied for this bitmap; preserve identity only.
    assert node["alt"] == "urn:x-wiley:13541013:media:gcb15322:gcb15322-math-0001"
    source_url = f"https://onlinelibrary.wiley.com/doi/full/{doi}"
    markdown, _ = extract_atypon_browser_workflow_markdown(
        raw,
        source_url,
        "wiley",
        metadata={"doi": doi},
    )
    assert f"![Formula]({urljoin(source_url, image_url)})" in markdown
    label = node.find_parent(class_="inline-equation").select_one(
        ".inline-equation__label"
    )
    assert label.get_text(strip=True) == ""
    assert "**Equation 1.**" not in markdown


def test_ams_full_boundary_layer_water_equation_and_table_bitmap_boundary():
    soup, article, markdown = _review("10.1175/jamc-d-24-0048.1")
    original = soup.select_one('#contentRoot .formula script[type="math/mml"]')
    assert original is not None and "<msubsup><mo>∫</mo>" in original.string
    assert "<mtext>in\u2009mm</mtext>" in original.string
    expected = r"\text{BLPW} = \frac{1}{\rho_{w}}\int_{z_{\text{sfc}}}^{z_{b}}\rho q_{\upsilon}dz = \frac{-1}{\rho_{w}g}\int_{p_{s}}^{p_{b}}q_{\upsilon}dp(\text{in\,mm}),"

    # Ignore renderer-only grouping braces/delimiter sizing; retain the complete
    # ordered operator/operand/subscript/superscript token sequence.
    def tokens(value):
        return re.sub(r"[{}\s]", "", value.replace(r"\left", "").replace(r"\right", ""))

    blocks = re.findall(r"\$\$(.*?)\$\$", markdown, re.S)
    assert tokens(expected) in [tokens(b) for b in blocks]
    path = "/view/journals/apme/63/12/full-JAMC-D-24-0048.1-t1.jpg"
    assert soup.select_one(f'img[data-image-src="{path}"]') is not None
    bitmap = next(asset for asset in article.assets if asset.anchor_key == "#tbl1")
    assert bitmap.kind == "table" and urlsplit(bitmap.full_size_url).path == path
    assert bitmap.download_url == bitmap.full_size_url
    assert Path(bitmap.path).read_bytes().startswith(b"\xff\xd8")
    assert markdown.count(f"![Table 1]({bitmap.path})") == 1
    # This capture provides a table image, no HTML cells to mislabel as parsed.
    table = soup.select_one("#contentRoot .tableWrap")
    assert table is not None and table.select_one("table") is None


@pytest.mark.parametrize(
    "doi,body_selector,ref_selector,count,historical", REFERENCE_CAPTURES
)
def test_original_body_citations_map_to_preserved_reference_entries(
    doi, body_selector, ref_selector, count, historical
):
    soup, article, markdown = _review(doi, historical)
    body = soup.select_one(body_selector)
    originals = soup.select(ref_selector)
    targets = {}
    for index, node in enumerate(originals):
        # AMS reference paragraph is inside refList_bibN; Wiley owns data-bib-id.
        for candidate in [node, *list(node.parents)[:2], *node.select("[id]")]:
            key = candidate.get("id") or candidate.get("data-bib-id")
            if key:
                targets[key] = index
    checked = 0
    for anchor in body.select("a[href]"):
        key = str(anchor["href"]).partition("#")[2].replace("core-collateral-", "")
        if key not in targets:
            continue
        label = anchor.get_text(" ", strip=True)
        if not label:
            continue
        ref = article.references[targets[key]]
        assert _words(label) in _words(markdown.split("## References", 1)[0])
        assert _words(html.unescape(ref.raw)) in _words(
            html.unescape(markdown.split("## References", 1)[1])
        )
        if doi.startswith("10.1038/"):
            assert re.sub(r"\D", "", label) == str(targets[key] + 1)
            assert ref.raw.startswith(f"{targets[key] + 1}.")
        checked += 1
    assert checked >= 10, (doi, checked)


@pytest.mark.parametrize("historical", [True, False])
def test_wiley_original_abstract_switches_and_languages(historical, tmp_path):
    from tests.support.replay import freeze_reading_artifacts, replay_with_content
    from tests.support.verification.source_audit import audit_source

    fixture = golden_corpus_fixture_for_doi("10.1111/gcb.16386", historical=historical)
    raw = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    originals = raw.select(".abstract-group > section.article-section__abstract")
    assert [n["lang"] for n in originals] == ["en", "pt"]
    assert len(raw.select(".article-section__abstract .lang-container a[href]")) == (
        0 if historical else 4
    )
    content, article = replay_with_content(fixture, asset_profile="none")
    assert not audit_source(content, article)["checks"]["issues"]
    abstracts = [s for s in article.sections if s.kind == "abstract"]
    files, checked = freeze_reading_artifacts(
        article, tmp_path / "run", "none", root=tmp_path
    )
    assert not checked.issues
    sections = json.loads(files["sections.json"])["sections"]
    stored = [s for s in sections if s["region"] == "abstract"]
    body = files["body.md"].decode()
    assert "This link goes to" not in body
    for section, entry, original in zip(abstracts, stored, originals, strict=True):
        title = original.h2.get_text(strip=True)
        assert section.heading == entry["heading"] == title
        assert section.language == entry["language"] == original["lang"]
        intro = original.p.get_text(strip=True)[:46]
        assert section.text.startswith(intro) and intro in body
    abstracts[1].language = "en"
    issues = audit_source(content, article)["checks"]["issues"]
    assert any(
        i["gate"] == "G4"
        and i["code"] == "section_owner_mismatch"
        and i["target"] == "abstract.language"
        for i in issues
    )


def test_wiley_language_style_on_an_article_link_preserves_its_destination(tmp_path):
    from dataclasses import replace

    from tests.support.replay import freeze_reading_artifacts, replay_with_content
    from tests.support.verification.source_audit import audit_source

    original = golden_corpus_fixture_for_doi("10.1111/gcb.16386")
    changed = tmp_path / "variant.html"
    container = '<div class="lang-container">'
    link = '<a class="lang" data-lang-of="pt" hreflang="pt" href="/publication/sources">Dados de campo</a>'
    changed.write_text(
        original.raw_path.read_text().replace(container, container + link, 1)
    )
    fixture = replace(
        original,
        sample=dict(
            original.sample,
            baseline_input=dict(original.baseline_input, path=str(changed)),
        ),
    )
    content, article = replay_with_content(fixture, asset_profile="none")
    assert not audit_source(content, article)["checks"]["issues"]
    files, checked = freeze_reading_artifacts(
        article, tmp_path / "run", "none", root=tmp_path
    )
    assert not checked.issues
    destination = urljoin(original.source_url, "/publication/sources")
    assert files["body.md"].decode().count(f"[Dados de campo]({destination})") == 1


@pytest.mark.parametrize(
    "doi,path,count",
    [
        (
            "10.1029/2004GB002273",
            "acquisition/known-gaps-2026-09-16/001-http_response_entity.bin",
            2,
        ),
        (
            "10.1111/gcb.16414",
            "acquisition/assets-2026-09-15/wiley-headed-all-000-http_response_entity.bin",
            4,
        ),
    ],
)
def test_wiley_original_protected_contact_targets_keep_their_author(
    doi, path, count, tmp_path
):
    from markdown_it import MarkdownIt

    from paper_fetch.models.codec import article_from_payload
    from tests.golden_criteria import golden_criteria_sample_for_doi
    from tests.support.acquired_publisher_inputs import CapturedSourceFixture, _record
    from tests.support.replay import freeze_reading_artifacts, replay_with_content
    from tests.support.verification.source_audit import audit_source

    record, body = _record(doi, path)
    url = record["final_url"]
    sample = golden_criteria_sample_for_doi(doi)
    sample.update(
        captured_source_path=sample["assets"][path],
        source_url=url,
        landing_url=url,
        route_kind="html",
    )
    fixture = CapturedSourceFixture(sample["sample_id"], sample)
    source = BeautifulSoup(body, "lxml")
    expected = []
    for link in source.select(
        '.article-citation .author-info a[href^="/cdn-cgi/l/email-protection#"]'
    ):
        card = link.find_parent(class_="author-info")
        expected.append(
            (
                card.select_one(".author-name").get_text(" ", strip=True),
                urljoin(url, link["href"]),
                link.get_text(" ", strip=True).replace(" ", " "),
            )
        )
    assert len(expected) == count
    content, article = replay_with_content(fixture, asset_profile="none")
    restored = article_from_payload(article.to_dict())
    assert not audit_source(content, restored)["checks"]["issues"]
    people = {a.author_id: a.display_name for a in restored.metadata.author_records}
    assert [
        (people[author], link)
        for n in restored.metadata.author_notes
        for author in n.author_ids
        for link in n.links
        if "/cdn-cgi/l/email-protection#" in link
    ] == [(name, url) for name, url, _ in expected]
    files, checks = freeze_reading_artifacts(
        restored, tmp_path / "read", "none", root=tmp_path
    )
    assert not checks.issues
    rendered = BeautifulSoup(
        MarkdownIt("commonmark", {"html": True}).render(files["body.md"].decode()),
        "lxml",
    )
    assert [
        (a["href"], a.get_text(" ", strip=True))
        for a in rendered.select('a[href*="/cdn-cgi/l/email-protection#"]')
    ] == [(href, text) for _, href, text in expected]
    note = next(n for n in restored.metadata.author_notes if n.role == "email")
    note.links.clear()
    assert any(
        i["gate"] == "G4" and i["code"] == "attribution_mismatch"
        for i in audit_source(content, restored)["checks"]["issues"]
    )
