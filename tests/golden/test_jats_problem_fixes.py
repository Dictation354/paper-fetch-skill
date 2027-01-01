"""P19/P22 source-object identity and position regressions."""

from types import SimpleNamespace

import pytest

from paper_fetch.models.markdown import iter_markdown_images
from tests.golden_criteria import golden_criteria_sample_for_doi, source_selections
from tests.paths import REPO_ROOT
from tests.support.canonical_content import source_prose_blocks, source_xml_soup
from tests.support.object_content import assert_object_position
from tests.support.test_evidence import evidence_cache
from tests.support.verified_source_inputs import (
    build_verified_source_article,
    inspect_original,
)


@evidence_cache
def _source(doi, provider):
    rows = source_selections()
    row = next((r for r in rows if r["doi"] == doi), None)
    if row is None:
        sample = golden_criteria_sample_for_doi(doi)
        row = dict(
            doi=doi,
            provider=provider,
            format="xml",
            sample_id=sample["sample_id"],
            source_url=sample["source_url"],
            source=f"tests/fixtures/golden_criteria/{doi.replace('/', '_', 1)}/original.xml",
        )
    raw = (REPO_ROOT / row["source"]).read_bytes()
    identity = inspect_original(raw, provider, doi, row["source_url"])
    assert identity and identity["identity"] == "matched"
    return source_xml_soup(raw), build_verified_source_article(
        {**row, "identity": identity}
    )


@pytest.mark.parametrize(
    "doi,journal,count",
    [
        ("10.1371/journal.pbio.0040298", "plosbiology", 1),
        ("10.1371/journal.pcbi.1003118", "ploscompbiol", 7),
    ],
)
def test_plos_eight_inline_graphics_keep_original_identity_and_position(
    doi, journal, count
):
    soup, article = _source(doi, "plos")
    formulas = soup.select("body inline-formula > inline-graphic")
    assert len(formulas) == count
    expected = []
    for graphic in formulas:
        href = graphic["xlink:href"]
        assert href.startswith(f"info:doi/{doi}.e")
        expected.append(
            f"https://journals.plos.org/{journal}/article/file?id={href.removeprefix('info:doi/')}&type=thumbnail"
        )
    markdown = article.to_ai_markdown(include_refs="all", asset_profile="all")
    images = [i for i in iter_markdown_images(markdown) if i.url in set(expected)]
    assert [i.url for i in images] == expected
    runs = [
        run
        for _, group in source_prose_blocks(
            SimpleNamespace(provider="plos", doi=doi), soup
        )
        for run in group
    ]
    for original, image in zip(formulas, images, strict=True):
        assert assert_object_position(
            original.parent, markdown, image.start, image.end, runs
        )
    assets = [a for a in article.assets if a.kind == "formula"]
    assert set(expected) <= {a.source_url for a in assets}
    assert {g["xlink:href"] for g in formulas} <= {a.original_url for a in assets}
    assert article.quality.semantic_losses.formula_missing_count == 0
    graphic_formulas = soup.select(
        "body inline-formula > inline-graphic, body disp-formula > graphic"
    )
    assert article.quality.semantic_losses.formula_fallback_count == len(
        graphic_formulas
    )
    assert "[Formula unavailable]" not in markdown


def test_copernicus_all_83_empty_xrefs_keep_their_101_bibliography_targets():
    import re

    doi = "10.5194/hess-28-1-2024"
    soup, article = _source(doi, "copernicus")
    nodes = soup.select('body xref[ref-type="bibr"]')
    empty = [n for n in nodes if not n.get_text(strip=True)]
    assert len(nodes) == 90 and len(empty) == 83
    refs = {r["id"]: r for r in soup.select("ref[id]")}
    assert sum(len(n["rid"].split()) for n in empty) == 101
    source = "https://hess.copernicus.org/articles/28/1/2024/hess-28-1-2024.xml"
    runs = [
        run
        for _, group in source_prose_blocks(
            SimpleNamespace(provider="copernicus", doi=doi), soup
        )
        for run in group
    ]
    expected = []
    for node in empty:
        links = []
        for rid in node["rid"].split():
            reference = refs[rid]
            label = " ".join(reference.label.get_text().split())
            assert ")" in label
            short = label.split(")", 1)[0] + ")"
            author, year = short.rsplit("(", 1)
            label = author.rstrip() + (
                ", " + year.removesuffix(")")
                if node.get("id", "").startswith("paren.")
                else " (" + year
            )
            if node.find_parent("table"):
                links.append(f'<a href="{source}#{rid}">{label}</a>')
            else:
                links.append(f"[{label}]({source}#{rid})")
        prefix = "".join(
            n.get_text() for n in node.select('named-content[content-type="pre"]')
        ).rstrip()
        group = (prefix + " " if prefix else "") + "; ".join(links)
        expected.append(
            "(" + group + ")" if node.get("id", "").startswith("paren.") else group
        )
    for mode in ("all", "partial", "none"):
        markdown = article.to_ai_markdown(include_refs=mode, asset_profile="all")
        cursor = 0
        for node, rendered in zip(empty, expected, strict=True):
            start = markdown.index(rendered, cursor)
            end = start + len(rendered)
            assert assert_object_position(node, markdown, start, end, runs), node["id"]
            cursor = end
        for node in nodes:
            if node.get_text(strip=True):
                assert " ".join(node.get_text().split()) in " ".join(markdown.split())
        from tests.support.markdown_presentation import visible_markdown

        assert "using the method of (Hargreaves and Samani, 1982)" in visible_markdown(
            markdown
        )
        assert "[Reference unavailable" not in markdown
        # Every restored target remains linked to the official source even when refs are filtered.
        all_empty = [
            n
            for n in soup.select('xref[ref-type="bibr"]')
            if not n.get_text(strip=True)
        ]
        outside_body = [n for n in all_empty if n.find_parent("body") is None]
        assert len(outside_body) == 1 and outside_body[0]["id"] == "paren.91"
        assert outside_body[0]["rid"] == "bib1.bibx76"
        assert "data compiled herein" in outside_body[0].parent.get_text()
        assert sum(len(n["rid"].split()) for n in all_empty) == 102
        restored = [
            n
            for n in soup.select('xref[ref-type="bibr"]')
            if not n.get_text(strip=True)
            or (
                n.find("named-content", attrs={"content-type": "pre"}) is not None
                and n.get_text(strip=True)
                == n.find("named-content").get_text(strip=True)
            )
        ]
        targets = [rid for n in restored for rid in n["rid"].split()]
        assert len(targets) == 111
        assert (
            re.findall(re.escape(source) + r'#(bib1\.bibx\d+)(?:\)|")', markdown)
            == targets
        )


def test_registered_plos_declarations_and_roles_are_owned_by_their_source_authors():
    from tests.golden_criteria import iter_manifest_samples
    from tests.support.markdown_presentation import visible_markdown

    count = 0
    for sample in iter_manifest_samples(fixture_family="golden"):
        assets = sample["assets"]
        if sample["publisher"] != "plos" or "original.xml" not in assets:
            continue
        soup = source_xml_soup((REPO_ROOT / assets["original.xml"]).read_bytes())
        markdown = (REPO_ROOT / assets["extracted.md"]).read_text()
        meta = soup.find("article-meta")
        if not meta:
            continue
        checked = False
        for selector, heading in [
            ('author-notes fn[fn-type="con"]', "Author contributions"),
            ('author-notes fn[fn-type="conflict"]', "Competing interests"),
            ("funding-statement", "Funding"),
            ('custom-meta[id="data-availability"] meta-value', "Data availability"),
        ]:
            for node in meta.select(selector):
                assert "## " + heading in markdown
                checked = True
                text = node.find("p") or node
                first_words = " ".join(text.stripped_strings).split()[:5]
                assert (
                    " ".join(first_words).casefold()
                    in visible_markdown(markdown).casefold()
                )
        for author in meta.select('contrib[contrib-type="author"]'):
            roles = [
                r.get_text(strip=True) for r in author.find_all("role", recursive=False)
            ]
            if roles:
                name = " ".join(
                    author.find(t).get_text(strip=True)
                    for t in ("given-names", "surname")
                )
                assert name + ": " + ", ".join(roles) in markdown
                checked = True
        if checked:
            count += 1
    assert count == 7


def test_copernicus_dates_follow_the_source_calendar_fields():
    import calendar
    import json
    from datetime import date

    from tests.golden_corpus import build_article_from_fixture
    from tests.golden_criteria import iter_manifest_samples
    from tests.support.acquired_publisher_inputs import CapturedSourceFixture, _record

    count = 0
    captured = set()
    for sample in iter_manifest_samples(fixture_family="golden"):
        assets = sample["assets"]
        if sample["publisher"] != "copernicus" or sample.get("route_kind") != "xml":
            continue
        if "acquisition/original.xml" in assets:
            filename = "acquisition/original.xml"
            _, xml = _record(sample["doi"], filename)
            soup = source_xml_soup(xml)
            fixture = CapturedSourceFixture(
                sample["sample_id"], dict(sample, captured_source_path=assets[filename])
            )
            markdown = build_article_from_fixture(fixture).to_ai_markdown(
                include_refs="all", max_tokens="full_text", asset_profile="all"
            )
            captured.add(sample["doi"])
        else:
            soup = source_xml_soup((REPO_ROOT / assets["original.xml"]).read_bytes())
            markdown = (REPO_ROOT / assets["extracted.md"]).read_text()
            count += 1
        dates = json.loads(
            next(
                line.removeprefix("publication_dates: ")
                for line in markdown.splitlines()
                if line.startswith("publication_dates: ")
            )
        )
        for node in soup.select("article-meta > pub-date"):
            month = node.find("month").get_text(strip=True)
            number = (
                int(month)
                if month.isdecimal()
                else list(calendar.month_name).index(month)
            )
            value = date(
                int(node.year.string), number, int(node.day.string)
            ).isoformat()
            assert value in [item["value"] for item in dates]
    assert count == 8
    assert captured == {
        "10.5194/acp-26-16047-2026",
        "10.5194/essd-18-8865-2026",
        "10.5194/gmd-9-1937-2016",
    }


def test_incomplete_doi_link_and_external_suffix_stay_separate(tmp_path):
    """Both captured versions of reference 24 stop the link at the DOI prefix."""
    import hashlib
    import json

    from bs4 import BeautifulSoup

    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.replay import freeze_reading_artifacts, replay_with_content
    from tests.support.verification.source_audit import audit_source

    fixture = golden_corpus_fixture_for_doi("10.5194/essd-16-1-2024")
    root = fixture.raw_path.parent
    records = json.loads((root / "acquisition/provenance.json").read_bytes())["records"]
    (landing,) = [item for item in records if item["body_file"].endswith(".html")]
    page = (root / landing["body_file"]).read_bytes()
    assert hashlib.sha256(page).hexdigest() == landing["sha256"]
    xml = BeautifulSoup(fixture.raw_path.read_bytes(), "xml")
    link = xml.find("ref", id="bib1.bib24").find("ext-link")
    other = BeautifulSoup(page, "lxml").find("p", id="bib1.bib24").a
    assert link["xlink:href"] == other["href"] == "https://doi.org/10.1007/"
    assert link.get_text() == "10.1007/"
    tail = " s10546-005-9020-x, 2006."
    assert str(link.next_sibling).startswith(tail)
    assert str(other.next_sibling).startswith(tail)

    content, original = replay_with_content(fixture, asset_profile="none")
    model = article_from_payload(json.loads(original.to_json()))
    ref = model.references[23]
    assert ref.label == "24" and not ref.doi and not ref.canonical_doi
    assert ref.raw.endswith("[10.1007/](https://doi.org/10.1007/)" + tail)
    assert audit_source(content, model)["checks"]["issues"] == [
        dict(
            gate="G4",
            code="reference_target_mismatch",
            source="/article[1]/back[1]/ref-list[1]/ref[24]/mixed-citation[1]/ext-link[1]",
            target="references[23]",
        )
    ]
    files, checks = freeze_reading_artifacts(
        model, tmp_path / "read", "none", root=tmp_path
    )
    assert not checks.issues
    assert ref.raw in files["body.md"].decode()
