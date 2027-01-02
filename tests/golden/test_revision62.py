"""PLOS XML and LaTeXML regressions from archived publisher responses."""

import base64
import json
import re
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree

from paper_fetch.artifacts import ArtifactStore
from paper_fetch.asset_budget import AssetBudget
from paper_fetch.delivery.archive_reader import asset_checks, load_manifest
from paper_fetch.models.codec import article_from_payload
from paper_fetch.models.segments import Styled, walk_content
from paper_fetch.providers.arxiv import ArxivClient
from paper_fetch.providers.plos import PlosClient
from paper_fetch.runtime import RuntimeContext
from paper_fetch.source_snapshot import SourceSnapshotBundle
from tests.paths import FIXTURE_DIR
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
from tests.support.fetch_fixtures import published_reading
from tests.support.replay import freeze_reading_artifacts
from tests.support.verification.source_audit import audit_source

SOURCES = FIXTURE_DIR / "golden_criteria/_scenarios/revision62"


def test_plos_textpresso_underlined_words_and_letters(tmp_path):
    raw = (SOURCES / "pbio.0020309.xml").read_bytes()
    root = ElementTree.fromstring(raw)
    expected = []
    for paragraph, count in (
        ("sec[2]/p[1]", 3),
        ("sec[2]/sec[3]/p[3]", 14),
        ("sec[2]/sec[6]/p[6]", 3),
    ):
        words = root.findall(f"body/{paragraph}/inline-formula/underline")
        assert len(words) == count
        expected.extend(
            (
                f"/article[1]/body[1]/{paragraph}/inline-formula[{i}]/underline[1]",
                word.text,
            )
            for i, word in enumerate(words, 1)
        )
    doi = "10.1371/journal.pbio.0020309"
    url = f"https://journals.plos.org/plosbiology/article/file?id={doi}&type=manuscript"
    client = PlosClient(
        FixtureHtmlTransport({url: http_response(url, raw, "application/xml")}), {}
    )
    metadata = {"doi": doi}
    first = client.fetch_raw_fulltext(doi, metadata)
    snapshot = SourceSnapshotBundle.capture("plos", doi, metadata, first.content)
    replay = client.replay_source(snapshot, None)
    for name, payload in (("original", first), ("replay", replay)):
        article = client.to_article_model(metadata, payload)
        restored = article_from_payload(json.loads(article.to_json()))
        assert restored.sections == article.sections
        assert not audit_source(payload.content, restored)["checks"]["issues"]
        assert [
            (item.source.node_path, item.children[0].value)
            for section in restored.sections
            for item in walk_content(section.segments)
            if isinstance(item, Styled) and item.style == "u"
        ] == expected
        assert not restored.quality.semantic_losses.formula_fallback_count
        assert not restored.quality.semantic_losses.formula_missing_count
        files, checks = freeze_reading_artifacts(
            restored, tmp_path / name, "none", root=tmp_path
        )
        assert not checks.issues and not checks.publication.issues
        body = files["body.md"].decode()
        assert re.findall(r"<u>(.*?)</u>", body) == [text for _, text in expected]
        assert "e<u>X</u>tensible <u>M</u>arkup <u>L</u>anguage (XML)" in body
        assert "<u>egg</u>-laying" in body and "lin-11-<u>AB</u> (pYK452F7-3)" in body
        assert (
            "<u>lin-35</u> and <u>lin-53</u>, two genes that <u>antagonize</u>" in body
        )
        if name == "original":
            baseline = files
        else:
            for key in ("body.md", "sections.json", "objects.json"):
                assert files[key] == baseline[key]


def test_astraios_keeps_svg_and_delivers_its_original_png(tmp_path):
    version = "2401.00788v2"
    fragment = (SOURCES.parent / "revision58/notes" / f"{version}.html").read_text()
    raw = f'<article class="ltx_document">{fragment}</article>'.encode()
    png = (SOURCES / "astraios.png").read_bytes()
    assert (
        sha256(png).hexdigest()
        == "5e4412556451a440bd95f7b6f5aa65a9632198b1898cb5770073145d274edf98"
    )
    page = f"https://arxiv.org/html/{version}"
    target = page + "/figure/astraios.png"
    doi = "10.48550/arxiv." + version
    metadata = {"doi": doi, "arxiv_id": version}
    client = ArxivClient(FixtureHtmlTransport({}), {})
    browser = SimpleNamespace(
        runtime=SimpleNamespace(asset_budget=AssetBudget()),
        read_bitmap={target: png}.__getitem__,
    )
    first = client._extract_html_payload(
        metadata, raw, page, "text/html", browser=browser
    )
    snapshot = SourceSnapshotBundle.capture("arxiv", doi, metadata, first.content)
    replay = client.replay_source(snapshot, None)
    [source] = replay.content.extracted_assets
    assert source == first.content.extracted_assets[0]
    assert not replay.content.source_inputs.sources.unresolved_media
    vector = ElementTree.fromstring(base64.b64decode(source["url"].split(",", 1)[1]))
    assert vector.get("id") == "p1.pic1" and vector.get("viewBox") == "0 0 1 1"
    assert vector.find(".//{*}img").get("id") == "p1.pic1.g1"
    assert source["full_size_url"] == target
    for name, payload in (("original", first), ("replay", replay)):
        root = tmp_path / name
        with RuntimeContext(
            env={},
            download_dir=root,
            asset_profile="body",
            asset_budget=AssetBudget(max_bytes_per_asset=len(png)),
        ) as context:
            if name == "original":
                result = client.download_related_assets(
                    doi, metadata, payload, root, asset_profile="body", context=context
                )
            else:
                result = client.regenerate_graphic(source, snapshot, context)
        [asset] = result["assets"]
        file = Path(asset["path"])
        assert file.name == "p1.pic1.png" and file.read_bytes() == png
        assert (
            asset["source_url"] == page + "#p1.pic1" and asset["download_url"] == target
        )
        assert asset["conversion"]["reason"] == "svg_bitmap_outside_viewbox"
        article = client.to_article_model(metadata, payload, downloaded_assets=[asset])
        ArtifactStore.from_download_dir(root).audit_article_assets(
            article, asset_profile="body", archive_enabled=True
        )
        assert not audit_source(payload.content, article)["checks"]["issues"]
        _, manifest = published_reading(
            root, article, profile="body", content=payload.content
        )
        assert asset_checks(*load_manifest(manifest)) == [
            {"path": str(file), "status": "verified"}
        ]
        files, checks = freeze_reading_artifacts(
            article, root / "reading", "body", root=root
        )
        assert not checks.issues and not checks.publication.issues
        [obj] = json.loads(files["objects.json"])["objects"]
        assert obj["object_id"] == source["object_id"]
        [occurrence] = obj["occurrences"]
        assert occurrence["role"] == "inline_media"
        assert (
            b"p1.pic1.png"
            in files["body.md"].splitlines()[occurrence["start_line"] - 1]
        )

    limited = tmp_path / "limited"
    with RuntimeContext(
        env={},
        download_dir=limited,
        asset_profile="body",
        asset_budget=AssetBudget(max_files=0),
    ) as context:
        denied = client.regenerate_graphic(source, snapshot, context)
    assert not denied["assets"]
    [failure] = denied["asset_failures"]
    assert failure["reason"] == "asset_file_limit_exceeded"
    assert not list(limited.rglob("*.png"))
