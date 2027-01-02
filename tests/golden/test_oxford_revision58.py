"""Unmodified Oxford regions captured before provider cleanup."""

import json
from dataclasses import replace
from urllib.parse import urljoin

import pytest
from bs4 import BeautifulSoup

from paper_fetch.models.codec import article_from_payload
from paper_fetch.providers.oxfordacademic import OxfordAcademicClient
from paper_fetch.workflow.acceptance.source_audit import verify_article_sources
from tests.paths import REPO_ROOT
from tests.support.oxford_html import build_oxford_html_payload
from tests.support.replay import freeze_reading_artifacts
from tests.support.verification.observations import _same_grid
from tests.support.verification.source_audit import audit_source

SOURCES = REPO_ROOT / "tests/fixtures/golden_criteria/_scenarios/revision58/oxford"
URL = "https://academic.oup.com/nar/article/1"


def replay(key, tmp_path):
    excerpt = (SOURCES / f"{key}.html").read_text()
    doi = f"10.1093/nar/{key}"
    payload = build_oxford_html_payload(
        f"<article><h2>Results</h2>{excerpt}</article>", URL, doi, asset_profile="none"
    )
    article = OxfordAcademicClient(None, {}).to_article_model({"doi": doi}, payload)
    verify_article_sources(payload.content, article)
    restored = article_from_payload(json.loads(article.to_json()))
    assert restored.object_registry == article.object_registry
    assert not audit_source(payload.content, restored)["checks"]["issues"]
    files, checks = freeze_reading_artifacts(
        restored, tmp_path / "reading", "none", root=tmp_path
    )
    assert not checks.publication.issues and not checks.issues
    return (
        BeautifulSoup(excerpt, "lxml"),
        restored,
        files["body.md"],
        json.loads(files["objects.json"])["objects"],
    )


def occurrence(body, obj, role):
    [hit] = [o for o in obj["occurrences"] if o["role"] == role]
    assert hit["artifact"] == "body.md"
    return body[hit["start_byte"] : hit["end_byte"]].decode()


@pytest.mark.parametrize("key", ["gkv777", "gki490"])
def test_figure_rendition_and_its_printed_number(key, tmp_path):
    source, article, body, objects = replay(key, tmp_path)
    [obj] = objects
    label = source.select_one(".fig-label").get_text(strip=True)
    assert label == obj["label"]
    caption = occurrence(body, obj, "description")
    assert caption.count(label) == 1
    assert source.select_one(".fig-caption p").get_text(strip=True)[:25] in caption
    codes = [i["code"] for i in article.source_evidence["checks"]["issues"]]
    if source.img["src"]:
        assert caption.startswith(f"**{label}**")
        assert source.img["src"] in occurrence(body, obj, "inline_media")
        assert not codes
    else:
        viewer = source.select_one("a.fig-view-orig")
        assert viewer["data-path-from-xml"] == source.img["data-path-from-xml"]
        target = urljoin(URL, viewer["href"])
        assert occurrence(body, obj, "cross_reference") == f"[**{label}**]({target})"
        assert body.decode().count(label) == 1
        [entry] = [r for r in obj["representations"] if r["role"] == "viewer_entry"]
        assert entry["source_locator"]["url"] == target
        assert entry["source_locator"]["source"]["node_path"].endswith("/a[1]")
        assert not any(r["role"] == "image" for r in obj["representations"])
        assert codes == ["unsupported_media"]


def test_viewer_target_is_checked_separately_from_the_printed_number():
    excerpt = (SOURCES / "gkv777.html").read_text()
    payload = build_oxford_html_payload(
        f"<article><h2>Results</h2>{excerpt}</article>", URL, asset_profile="none"
    )
    article = OxfordAcademicClient(None, {}).to_article_model({}, payload)
    [figure] = article.object_registry.objects.values()
    label, *rest = figure.rich_caption
    [link] = label.content
    wrong = replace(link, destination=URL)
    figure.rich_caption = (replace(label, content=(wrong,)), *rest)
    issues = audit_source(payload.content, article)["checks"]["issues"]
    assert [i["code"] for i in issues] == ["reference_target_mismatch"]


def test_repeated_empty_jump_id_keeps_each_original_bitmap(tmp_path):
    source, article, body, objects = replay("gkp1204", tmp_path)
    assert [f["id"] for f in source.select(".disp-formula")] == ["jumplink-"] * 2
    assert len({o["object_id"] for o in objects}) == 2
    for image, obj in zip(source.select("img"), objects, strict=True):
        assert obj["kind"] == "formula"
        assert occurrence(body, obj, "inline_media") == f"![Formula]({image['src']})"
    assert [i["code"] for i in article.source_evidence["checks"]["issues"]] == [
        "formula_degraded"
    ]


@pytest.mark.parametrize("key", ["gkx1132", "gkq871"])
def test_paired_viewer_has_one_grid_and_preserves_each_header_image_or_link(
    key, tmp_path
):
    source, article, body, objects = replay(key, tmp_path)
    [table] = [o for o in article.object_registry.objects.values() if o.kind == "table"]
    [obj] = [o for o in objects if o["kind"] == "table"]
    [part] = table.parts
    native, viewer = source.select("table")
    shown = BeautifulSoup(occurrence(body, obj, "table_body"), "lxml")
    assert (
        len(part.grid)
        == len(native.select("tr"))
        == len(viewer.select("tr"))
        == len(shown.select("tr"))
    )
    if key == "gkx1132":
        targets = [a["href"] for a in native.select("a")]
        assert len(targets) == 10
        assert (
            targets
            == [x["href"] for x in viewer.select("ext-link")]
            == [x["href"] for x in shown.select("a")]
        )
    else:
        files = [a["data-path-from-xml"] for a in native.select("th img")]
        assert len(files) == 2
        assert files == [x["href"] for x in viewer.select("th inline-graphic")]
        assert [x["src"] for x in native.select("th img")] == [
            x["src"] for x in shown.select("th img")
        ]
        assert "Formula unavailable" not in shown.get_text()
        assert _same_grid(native, viewer, URL)
        viewer.find("inline-graphic")["href"] = files[1]
        assert not _same_grid(native, viewer, URL)
