"""Real Wiley recapture retains each inline/display formula image identity."""

import hashlib
import json
from urllib.parse import urljoin

import pytest
from bs4 import BeautifulSoup

from paper_fetch.models.markdown import iter_markdown_images
from paper_fetch.providers.wiley import WileyClient
from tests.paths import REPO_ROOT
from tests.support.verified_source_inputs import (
    build_verified_source_article,
    inspect_original,
)


def test_gcb16758_all_26_formula_positions_keep_their_official_image():
    base = REPO_ROOT / "tests/fixtures/golden_criteria/10.1111_gcb.16758"
    path = base / "acquisition/problem-fixes-2026-09-18-p02/002-rendered-dom.html"
    source_url = "https://onlinelibrary.wiley.com/doi/full/10.1111/gcb.16758"
    body = path.read_bytes()
    records = json.loads((base / "acquisition/provenance.json").read_text())["records"]
    record = next(r for r in records if r["body_file"] == str(path.relative_to(base)))
    assert record["sha256"] == hashlib.sha256(body).hexdigest()
    assert record["status_code"] == 200
    identity = inspect_original(body, "wiley", "10.1111/gcb.16758", source_url)
    assert identity and identity["identity"] == "matched"
    soup = BeautifulSoup(body.decode(), "lxml")
    expected = []
    for math in soup.select("math"):
        assert not math.get_text(strip=True)
        fallback = math.find_parent("mjx-container").find_previous_sibling()
        assert "fallback__mathEquation" in fallback.get("class", [])
        expected.append(urljoin(source_url, fallback["data-altimg"]))
    assert len(expected) == len(set(expected)) == 26
    article = build_verified_source_article(
        dict(
            sample_id="10.1111_gcb.16758",
            doi="10.1111/gcb.16758",
            provider="wiley",
            format="html",
            source=str(path.relative_to(REPO_ROOT)),
            source_url=source_url,
            identity=identity,
        )
    )
    markdown = article.to_ai_markdown(
        include_refs="all", max_tokens="full_text", asset_profile="all"
    )
    actual = [
        image.url
        for image in iter_markdown_images(markdown)
        if "gcb16758-math-" in image.url
    ]
    assert actual == expected
    assert "[Formula unavailable]" not in markdown
    assert "](/cms/asset/" not in markdown
    assert article.quality.has_fulltext
    assert article.quality.semantic_losses.formula_missing_count == 0
    assert article.quality.semantic_losses.formula_fallback_count == 26


@pytest.mark.parametrize(
    "filename", ["native-mathml-dom.html", "002-rendered-dom.html"]
)
def test_gcb16758_asset_pipeline_keeps_all_official_formula_urls(filename, tmp_path):
    base = REPO_ROOT / "tests/fixtures/golden_criteria/10.1111_gcb.16758"
    path = base / "acquisition/problem-fixes-2026-09-18-p02" / filename
    body = path.read_bytes()
    records = json.loads((base / "acquisition/provenance.json").read_text())["records"]
    record = next(r for r in records if r["body_file"] == str(path.relative_to(base)))
    assert record["sha256"] == hashlib.sha256(body).hexdigest()
    source_url = "https://onlinelibrary.wiley.com/doi/10.1111/gcb.16758"
    soup = BeautifulSoup(body, "lxml")
    assert (
        soup.select_one('meta[name="citation_doi"]')["content"] == "10.1111/gcb.16758"
    )
    expected = [
        urljoin(source_url, node["data-altimg"])
        for node in soup.select(".fallback__mathEquation[data-altimg]")
    ]
    assert len(expected) == len(set(expected)) == 26
    client = WileyClient(transport=None, env={})
    from tests.support.browser_assets import browser_payload

    raw = browser_payload(
        client, body.decode(), source_url, {"doi": "10.1111/gcb.16758"}
    )
    registry = raw.content.source_inputs.sources.registry
    assets = registry.asset_rows()
    if filename == "native-mathml-dom.html":
        paired = [obj for obj in registry.objects.values() if obj.kind == "formula"]
        assert len(paired) == len(expected)
        for obj, url in zip(paired, expected, strict=True):
            expression, bitmap = obj.representations
            assert (
                expression.role == "structured_markdown"
                and expression.acquisition_status == "no_binary_required"
            )
            assert bitmap.role == "image" and bitmap.source_locator["url"] == url
            assert not bitmap.selected and not bitmap.binary_required
    formulas = [asset for asset in assets if asset["kind"] == "formula"]
    assert [asset["url"] for asset in formulas] == expected
    if filename == "002-rendered-dom.html":
        assert {a["formula_source"] for a in formulas} == {"unknown_image"}
    assert [asset["preview_url"] for asset in formulas] == expected


def test_wiley_owned_response_restores_only_the_26_matching_expressions():
    from types import SimpleNamespace

    from paper_fetch.providers._wiley_html import capture_document
    from paper_fetch.source_snapshot import SourceInputs

    folder = (
        REPO_ROOT
        / "tests/fixtures/golden_criteria/10.1111_gcb.16758/acquisition/problem-fixes-2026-09-18-p02"
    )
    original = (folder / "native-mathml-dom.html").read_bytes()
    html = (folder / "002-rendered-dom.html").read_text()
    url = "https://onlinelibrary.wiley.com/doi/full/10.1111/gcb.16758"
    page = SimpleNamespace(main_frame=object())
    request = SimpleNamespace(
        frame=page.main_frame,
        resource_type="document",
        is_navigation_request=lambda: True,
    )
    response = SimpleNamespace(url=url, request=request, body=lambda: original)

    def capture():
        inputs = SourceInputs()
        inputs.record_html(html, url)
        capture_document(
            html,
            inputs=inputs,
            response=response,
            page=page,
            source_url=url,
            doi="10.1111/gcb.16758",
            deadline=float("inf"),
        )
        return inputs

    inputs = capture()
    assert inputs.primary == html.encode()
    assert inputs.resources["main-document.html"] == original
    native = BeautifulSoup(original.decode(), "lxml")
    expected = [
        (m["location"], m.get_text(strip=True)) for m in native.find_all("math")
    ]
    assert len(expected) == 26
    original_markup = str(inputs.sources.roots["primary"])
    with inputs.sources.extract(
        "wiley", "10.1111/gcb.16758", "browser_html"
    ) as registry:
        markdown, _ = WileyClient(None, {}).extract_markdown(
            html, url, metadata={"doi": "10.1111/gcb.16758"}
        )
    assert str(inputs.sources.roots["primary"]) == original_markup
    assert str(inputs.sources.roots["subresources/main-document.html"]) == str(native)
    formulas = [obj for obj in registry.objects.values() if obj.kind == "formula"]
    assert [
        obj.representation("image").source_locator["url"].split("/")[-1]
        for obj in formulas
    ] == [loc.split("/")[-1] for loc, _ in expected]
    assert "gcb16758-math-" not in markdown and "[Formula unavailable]" not in markdown
    response.body = lambda: original.replace(b"10.1111/gcb.16758", b"10.1111/gcb.16759")
    assert not capture().resources
    request.frame = object()
    response.body = lambda: pytest.fail("foreign response")
    assert not capture().resources


def test_older_dom_with_empty_mathjax_shells_uses_only_its_own_bitmaps(tmp_path):
    from dataclasses import replace

    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.replay import freeze_reading_artifacts, replay_with_content
    from tests.support.verification.source_audit import audit_source

    f = golden_corpus_fixture_for_doi("10.1111/gcb.16758")
    path = f.expected_path.parent / "original.html"
    fixture = replace(
        f, sample=dict(f.sample, baseline_input=dict(f.baseline_input, path=str(path)))
    )
    dom = BeautifulSoup(path.read_bytes(), "lxml")
    labels = dom.select(".fallback__mathEquation[data-altimg] + mjx-container")
    assert len(labels) == 26
    assert all(not n.math.get_text(strip=True) for n in labels)
    urls = [
        urljoin(f.source_url, n.find_previous_sibling()["data-altimg"]) for n in labels
    ]

    content, article = replay_with_content(fixture, asset_profile="none")
    assert not audit_source(content, article)["checks"]["issues"]
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "run", "none", root=tmp_path
    )
    assert not checks.issues
    formulas = [
        o
        for o in json.loads(files["objects.json"])["objects"]
        if o["kind"] == "formula"
    ]
    for url, obj in zip(urls, formulas, strict=True):
        (rep,) = obj["representations"]
        assert rep["role"] == "image" and rep["selected"]
        (use,) = [u for u in obj["occurrences"] if u["role"] == "inline_media"]
        assert use["representation_id"] == rep["representation_id"]
        image = files["body.md"][use["start_byte"] : use["end_byte"]].decode()
        assert image == f"![Formula]({url})"

    actual = article.object_registry.objects[formulas[0]["object_id"]]
    actual.representations[0].source_locator["url"] = urls[1]
    issues = audit_source(content, article)["checks"]["issues"]
    assert any(
        i["gate"] == "G4"
        and i["code"] == "object_binding_unresolved"
        and i["target"] == actual.object_id
        for i in issues
    )
