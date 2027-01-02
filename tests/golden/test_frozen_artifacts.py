"""Validate visible body, ranges and requested materials after real corpus replay."""

import json
from collections import Counter
from hashlib import sha256

import pytest
from bs4 import BeautifulSoup

from paper_fetch.acquisition import is_pdf_article
from tests.golden_corpus import (
    golden_corpus_fixture_for_doi,
    iter_golden_corpus_fixtures,
)
from tests.golden_criteria import golden_criteria_dir_for_doi
from tests.paths import REPO_ROOT
from tests.support.replay import build_article_from_fixture, freeze_reading_artifacts


def _freeze(article, dest, profile):
    artifacts, checks = freeze_reading_artifacts(article, dest, profile, root=REPO_ROOT)
    assert not checks.publication.issues, checks.publication.issues[:5]
    assert not checks.issues, checks.issues[:5]
    assert checks.checked["G5"] and checks.checked["G6"]
    assert artifacts["body.md"] and artifacts["sections.json"]
    return json.loads(artifacts["objects.json"])


@pytest.mark.parametrize(
    "fixture",
    [f for f in iter_golden_corpus_fixtures() if f.route_kind != "pdf_fallback"],
    ids=lambda f: f"{f.provider}:{f.doi}",
)
def test_complete_reading_artifacts_after_model_round_trip(fixture, tmp_path):
    article = build_article_from_fixture(fixture, asset_profile="none")
    if is_pdf_article(article):
        # A later HTML capture can contain just the abstract. Such a fallback
        # must have an actual old PDF route and no hidden HTML body paragraphs.
        assert fixture.sample["route_kind"] == "pdf_fallback"
        source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
        body = source.select_one(".article-body")
        assert body and body.select_one(".abstract p")
        assert body.select("p") == body.select(".abstract p")
        assert not body.select("table, figure, .article-section")
        return
    index = _freeze(article, tmp_path / "reading", "none")
    # "official" denotes transport, and can carry the same XML as an XML route.
    assert index["route_kind"] == fixture.raw_path.suffix.removeprefix(".")
    assert fixture.content_type.endswith("/" + index["route_kind"])
    assert index["asset_profile"] == "none"
    assert index["media_files"] == []


@pytest.mark.parametrize(
    "doi",
    [
        "10.1063/5.0129134",
        "10.1146/annurev-control-090419-075625",
        "10.1038/s43247-024-01295-w",
    ],
)
def test_captured_images_match_every_bound_representation(doi, tmp_path):
    fixture = golden_corpus_fixture_for_doi(doi)
    directory = golden_criteria_dir_for_doi(doi)
    captures = json.loads((directory / "acquisition/provenance.json").read_bytes())
    records = {
        name: row
        for row in captures["records"]
        for name in (row["body_file"], row.get("original_body_file"))
        if name
    }
    expected = Counter()
    for target in fixture.sample["asset_collection"]["targets"]:
        if target["asset"]["kind"] not in {"figure", "formula", "table"}:
            continue
        assert target["validation"]["valid"]
        record = records[target["record"]]
        payload = (directory / record["body_file"]).read_bytes()
        digest = sha256(payload).hexdigest()
        assert digest == record["sha256"]
        expected[digest] += 1
    assert expected
    article = build_article_from_fixture(fixture, asset_profile="body")
    index = _freeze(article, tmp_path / "reading", "body")
    media = {file["media_id"]: file for file in index["media_files"]}
    actual = Counter()
    for obj in index["objects"]:
        for rep in obj["representations"]:
            if rep["binary_required"]:
                file = media[rep["media_id"]]
                assert file["verification_status"] == "verified"
                actual[file["sha256"]] += 1
    assert actual == expected


def test_wiley_mathml_and_bitmap_share_exactly_one_visible_expression(tmp_path):
    from urllib.parse import urljoin

    from paper_fetch.providers.wiley import WileyClient
    from tests.support.silverchair import build_html_payload
    from tests.support.verification.source_audit import audit_source

    doi = "10.1111/gcb.16758"
    source_url = "https://onlinelibrary.wiley.com/doi/full/" + doi
    raw = (
        golden_criteria_dir_for_doi(doi)
        / "acquisition/problem-fixes-2026-09-18-p02/native-mathml-dom.html"
    ).read_bytes()
    soup = BeautifulSoup(raw, "lxml")
    original = soup.select("math[location]")
    assert Counter(node["display"] for node in original) == {"inline": 19, "block": 7}
    bitmaps = [
        urljoin(source_url, node["data-altimg"])
        for node in soup.select(".fallback__mathEquation[data-altimg]")
    ]
    assert len(bitmaps) == len(set(bitmaps)) == 26
    client = WileyClient(None, {})
    metadata = {"doi": doi}
    payload = build_html_payload(client, raw.decode(), source_url, metadata)
    article = client.to_article_model(metadata, payload)
    assert not audit_source(payload.content, article)["checks"]["issues"]
    dest = tmp_path / "reading"
    index = _freeze(article, dest, "none")
    body = (dest / "body.md").read_bytes()
    objects = [obj for obj in index["objects"] if obj["kind"] == "formula"]
    previous = 0
    for math, bitmap, obj in zip(original, bitmaps, objects, strict=True):
        expression, image = obj["representations"]
        assert expression["role"] == "structured_markdown" and expression["selected"]
        assert image["role"] == "image" and not image["selected"]
        assert image["source_locator"]["url"] == bitmap
        assert bitmap.endswith("/" + math["location"].split("/")[-1])
        (use,) = obj["occurrences"]
        assert use["role"] == "definition" and use["artifact"] == "body.md"
        assert use["representation_id"] == expression["representation_id"]
        assert use["start_byte"] >= previous
        previous = use["end_byte"]
        value = body[use["start_byte"] : previous].decode()
        if math["display"] == "block":
            assert value.startswith("$$\n") and value.endswith("\n$$")
        else:
            assert (
                value.startswith("$") and value.endswith("$") and value.count("$") == 2
            )
        for word in math.select("mtext"):
            if word.get_text(strip=True).isalpha():
                assert word.get_text(strip=True) in value


@pytest.mark.parametrize(
    "doi",
    [
        "10.5194/acp-24-1-2024",
        "10.5194/bg-21-1-2024",
        "10.5194/hess-28-1-2024",
        "10.5194/nhess-24-1-2024",
        "10.5194/tc-18-1-2024",
    ],
)
def test_copernicus_original_attachment_sentence_and_link_share_one_owner(
    doi, tmp_path
):
    from markdown_it import MarkdownIt

    from tests.support.replay import replay_with_content
    from tests.support.verification.source_audit import audit_source

    fixture = golden_corpus_fixture_for_doi(doi)
    raw = fixture.raw_path.read_bytes()
    original = BeautifulSoup(raw, "xml")
    [link] = original.select(
        "supplementary-material > p > inline-supplementary-material"
    )
    href = link["xlink:href"]
    expected = " ".join(link.parent.get_text().split())
    assert (
        expected.startswith(link.previous_sibling.strip())
        and link.next_sibling.strip() == "."
    )

    content, article = replay_with_content(fixture, asset_profile="all")
    assert content.source_inputs.sources.resources["primary"].body == raw
    assert not audit_source(content, article)["checks"]["issues"]
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "all", root=REPO_ROOT
    )
    index = json.loads(files["objects.json"])
    [item] = [o for o in index["objects"] if o["kind"] == "attachment"]
    [usage] = item["occurrences"]
    assert usage["artifact"] == "body.md" and usage["role"] == "attachment"
    assert usage["representation_id"] == item["representations"][0]["representation_id"]
    body = files["body.md"]
    line = body[usage["start_byte"] : usage["end_byte"]].decode()
    assert line == f"[{link.get_text()}]({href})"
    doc = BeautifulSoup(
        MarkdownIt("commonmark", {"html": True}).render(body.decode()), "lxml"
    )
    [visible] = doc.find_all("a", href=href)
    assert " ".join(visible.find_parent("p").get_text().split()) == expected

    # These captures contain the source article but none of its requested
    # binaries. Every absent picture and the attachment must remain reported.
    figures = {
        o["source_anchor"]: o["object_id"]
        for o in index["objects"]
        if o["kind"] == "figure"
    }
    assert set(figures) == {node["id"] for node in original.select("fig")}
    missing = set(figures.values()) | {item["object_id"]}
    assert not checks.issues
    actual = Counter(
        (issue.stage, issue.code, issue.source) for issue in checks.publication.issues
    )
    expected_issues = Counter(
        ("delivery", "media_evidence_missing", oid) for oid in missing
    )
    expected_issues["projection", "supplementary_not_archived", item["object_id"]] += 1
    assert actual == expected_issues


@pytest.mark.parametrize(
    "doi, expected",
    [
        ("10.1175/aies-d-23-0093.1", 1),
        ("10.1038/s41467-018-07899-z", 1),
        ("10.1038/s41467-019-11472-7", 1),
        ("10.1038/s41561-022-00912-7", 3),
        ("10.1038/s41558-022-01584-2", 12),
    ],
)
def test_original_material_controls_define_exactly_one_reading_link(
    doi, expected, tmp_path
):
    from urllib.parse import urljoin, urlsplit

    from tests.support.replay import replay_with_content
    from tests.support.verification.source_audit import audit_source

    fixture = golden_corpus_fixture_for_doi(doi)
    raw = fixture.raw_path.read_bytes()
    original = BeautifulSoup(raw, "lxml")
    content, article = replay_with_content(fixture, asset_profile="none")
    assert content.source_inputs.sources.resources["primary"].body == raw
    assert not audit_source(content, article)["checks"]["issues"]
    # Reading all material controls in index mode must not require downloads.
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "all", root=REPO_ROOT, operation="index"
    )
    assert not checks.issues, checks.issues[:3]
    body = files["body.md"]
    index = json.loads(files["objects.json"])
    assert index["media_files"] == []
    if fixture.provider == "ams":
        [download] = original.select("#supplementary-materials a[data-docuri][href]")
        (stable,) = {a["href"] for a in original.select("a.inline-supplement[href]")}
        assert urlsplit(download["href"]).path == stable.replace("//", "/")
        expected_links = [
            (download.get_text(strip=True), urljoin(download["href"], stable))
        ]
        kind, prefix = "attachment", "- "
        assert b"## Supplementary Materials\n\n- [" in body
    else:
        controls = original.select(
            'h3 > a[data-test="supp-info-link"][data-track-label^="source data"]'
        )
        expected_links = [
            (node.get_text(strip=True).partition(" (download ")[0], node["href"])
            for node in controls
        ]
        kind, prefix = "source_data", "### "
    objects = [item for item in index["objects"] if item["kind"] == kind]
    assert len(expected_links) == len(objects) == expected
    for (label, target), obj in zip(expected_links, objects, strict=True):
        assert obj["label"] == label
        [use] = [o for o in obj["occurrences"] if o["role"] == "attachment"]
        assert use["artifact"] == "body.md"
        assert (
            use["representation_id"] == obj["representations"][0]["representation_id"]
        )
        assert (use["section_id"] == "generated-supplementary") == (prefix == "- ")
        link = f"[{label}]({target})".encode()
        assert body[use["start_byte"] : use["end_byte"]] == link
        assert body.splitlines()[use["start_line"] - 1] == prefix.encode() + link
        assert body.count(link) == 1
