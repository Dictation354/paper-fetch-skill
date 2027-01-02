"""Captured LaTeXML articles and excerpts with inline and figure content."""

import base64
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urljoin
from xml.etree import ElementTree as ET

import pytest
from bs4 import BeautifulSoup

from paper_fetch.artifacts import ArtifactStore
from paper_fetch.models.markdown import iter_markdown_images
from paper_fetch.providers._arxiv_graphics import INLINE_SVG_PREFIX
from tests.support.arxiv_graphic_replay import (
    GRAPHIC_IDS,
    graphic_acceptance,
    graphic_article,
    graphic_payload,
    graphic_source,
)
from tests.support.canonical_content import source_prose_blocks
from tests.support.markdown_presentation import visible_markdown
from tests.support.object_content import (
    assert_image_occurrences,
    assert_object_position,
    assert_svg_content,
    svg_content_signature,
)


def _assert_graphic_output(markdown, objects, source_url, runs):
    images = list(iter_markdown_images(markdown))
    inline = {}
    for image in images:
        if image.url.startswith("data:image/svg+xml;base64,"):
            body = base64.b64decode(image.url.split(",", 1)[1])
            node_id = ET.fromstring(body).get("id")
            inline.setdefault(node_id, []).append((image, body))
    retained = []
    for node, signature in objects:
        if node.name == "object":
            expected = urljoin(source_url, node["data"])
            matched = [image for image in images if image.url == expected]
            assert len(matched) == 1, (
                node["id"],
                "remote SVG occurrence lost/duplicated",
            )
            image = matched[0]
            assert expected.split("?", 1)[0].endswith(".svg")
        else:
            matched = inline.get(node["id"], [])
            assert len(matched) == 1, (
                node["id"],
                "inline SVG occurrence lost/duplicated",
            )
            image, body = matched[0]
            assert_svg_content(signature, body)
        assert assert_object_position(node, markdown, image.start, image.end, runs), (
            node["id"]
        )
        retained.append(image)
    assert [image.start for image in retained] == sorted(
        image.start for image in retained
    )
    return retained


@pytest.mark.parametrize("arxiv_id", GRAPHIC_IDS)
def test_captured_graphic_nodes_keep_source_identity_and_original_position(arxiv_id):
    # Register original type, node identity and complete vector tree before rendering.
    source = BeautifulSoup(graphic_source(arxiv_id).read_bytes(), "lxml")
    objects = []
    for node_id in GRAPHIC_IDS[arxiv_id]:
        node = source.find(id=node_id)
        assert node is not None and node.name in {"object", "svg"}
        objects.append(
            (node, svg_content_signature(node) if node.name == "svg" else None)
        )
    runs = [
        run
        for _, group in source_prose_blocks(
            SimpleNamespace(provider="arxiv", doi="10.48550/arxiv." + arxiv_id), source
        )
        for run in group
    ]
    client, extracted, payload = graphic_payload(arxiv_id)
    article, markdown = graphic_article(client, extracted, payload)
    images = _assert_graphic_output(markdown, objects, payload.content.source_url, runs)
    for (node, _), image in zip(objects, images, strict=True):
        assets = [
            a for a in extracted.extracted_assets if a.get("image_id") == node["id"]
        ]
        assert len(assets) == 1 and assets[0]["url"] == image.url
        expected_kind = (
            "arxiv_html_object" if node.name == "object" else "arxiv_inline_svg"
        )
        assert assets[0]["source_kind"] == expected_kind
        for damaged in (
            markdown[: image.start] + markdown[image.end :],
            markdown + "\n" + image.text,
        ):
            with pytest.raises(AssertionError):
                _assert_graphic_output(
                    damaged, objects, payload.content.source_url, runs
                )
        if node.name == "svg":
            vector = ET.fromstring(base64.b64decode(image.url.split(",", 1)[1]))
            path = vector.find(".//{http://www.w3.org/2000/svg}path")
            assert path is not None
            path.set("d", "M 0 0 L 1 1")
            bad_url = (
                "data:image/svg+xml;base64,"
                + base64.b64encode(ET.tostring(vector)).decode()
            )
            with pytest.raises(AssertionError):
                _assert_graphic_output(
                    markdown.replace(image.url, bad_url),
                    objects,
                    payload.content.source_url,
                    runs,
                )
    assert article.quality.has_fulltext
    assert graphic_acceptance(article, markdown, require_local=True).asset.local == 0
    assert (
        graphic_acceptance(article, markdown, require_local=True).asset.status
        == "degraded"
    )


def test_appendix_foreignobject_vectors_keep_source_content_and_index_order(tmp_path):
    import json

    from paper_fetch.models.objects import descriptors
    from tests.support.replay import freeze_reading_artifacts

    version = "2605.06663v1"
    root = BeautifulSoup(graphic_source(version).read_bytes(), "lxml")
    originals = root.select(
        ".ltx_appendix .ltx_inline-block svg.ltx_picture:has(foreignobject)"
    )
    assert len(originals) == 21
    assert all(not svg.find_parent("figure") for svg in originals)
    article, _ = graphic_article(*graphic_payload(version))
    artifacts, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "body", root=tmp_path, operation="index"
    )
    assert not checks.issues and not checks.publication.issues
    index = json.loads(artifacts["objects.json"])
    by_id = {obj["object_id"]: obj for obj in index["objects"]}
    vectors = [
        item
        for item in descriptors(index)
        if item.get("source_kind") == "arxiv_inline_svg"
    ]
    starts = []
    for source, item in zip(originals, vectors, strict=True):
        assert item["image_id"] == item["dom_id"] == source["id"]
        assert item["url"].startswith(INLINE_SVG_PREFIX)
        raw = base64.b64decode(item["url"][len(INLINE_SVG_PREFIX) :], validate=True)
        assert_svg_content(svg_content_signature(source), raw)
        obj = by_id[item["object_id"]]
        assert not obj["parent_object_id"]
        (position,) = obj["occurrences"]
        assert obj["section_id"] == position["section_id"]
        start, end = position["start_byte"], position["end_byte"]
        starts.append(start)
        assert item["url"].encode() in artifacts["body.md"][start:end]
    assert starts == sorted(set(starts))


def test_captured_gan_title_yaml_h1_and_meaningful_body():
    client, extracted, payload = graphic_payload("1406.2661v1")
    article, markdown = graphic_article(client, extracted, payload)
    assert (
        extracted.merged_metadata["title"]
        == article.metadata.title
        == "Generative Adversarial Nets"
    )
    assert 'title: "Generative Adversarial Nets"' in markdown
    assert "# Generative Adversarial Nets\n" in markdown
    source = BeautifulSoup(payload.content.body, "lxml")
    author_notes = [
        note.get_text(" ", strip=True)
        for note in source.select("h1.ltx_title_document .ltx_role_thanks .ltx_text")
    ]
    assert len(author_notes) == 2
    frontmatter = markdown.split("## Abstract", 1)[0]
    for text in author_notes:
        assert frontmatter.count(text) == 1
        assert text not in article.metadata.title
    between = markdown.split("## Abstract", 1)[1].split("## 1 Introduction", 1)[0]
    assert "|" not in between
    assert "We propose a new framework for estimating generative models" in between
    assert "The promise of deep learning" in markdown
    assert "## 6 Advantages and disadvantages" in markdown
    assert "## 7 Conclusions and future work" in markdown


def test_captured_ddpm_source_figures_13_14_are_legitimate_separate_occurrences():
    client, extracted, payload = graphic_payload("2006.11239v2")
    _, markdown = graphic_article(client, extracted, payload)
    source = BeautifulSoup(payload.content.body, "lxml")
    images = list(iter_markdown_images(markdown))
    source_urls = []
    for node_id, number in (("S0.F1", 1), ("S4.F6", 6), ("A4.F13", 13), ("A4.F14", 14)):
        figure = source.find(id=node_id)
        assert figure is not None
        assert (
            figure.select_one(".ltx_tag_figure").get_text(strip=True)
            == f"Figure {number}:"
        )
        assert markdown.count(f"**Figure {number}:**") == 1
        for image in figure.select("img[src]"):
            url = urljoin(payload.content.source_url, image["src"])
            source_urls.append(url)
            assert (
                sum(
                    item.url == url and item.alt == f"Figure {number}"
                    for item in images
                )
                == 1
            )
    assert_image_occurrences(markdown, source_urls)
    for node_id in ("A4.F13", "A4.F14"):
        assert source.select(f'a[href="#{node_id}"]')
    assert visible_markdown(
        "Figure 11, 13, 16, 17, 18, and 19 show uncurated samples"
    ) in visible_markdown(markdown)
    assert visible_markdown("(Figs. 14 and 10)") in visible_markdown(markdown)
    assert visible_markdown(
        "Unconditional CIFAR10 generated samples"
    ) in visible_markdown(markdown)
    assert visible_markdown(
        "Unconditional CIFAR10 progressive generation"
    ) in visible_markdown(markdown)
    for suffix in (
        "cifar10_eps-fixedlarge-mse_20x20.png",
        "cifar10_eps-fixedlarge-mse_20_progressive.jpg",
    ):
        assert sum(image.url.endswith(suffix) for image in images) == 2
    assert "## Figures" not in markdown


def test_captured_ddpm_all_five_inline_vectors_publish_and_assemble(tmp_path):
    original = BeautifulSoup(graphic_source("2006.11239v2").read_bytes(), "lxml")
    signatures = {
        node_id: svg_content_signature(original.find(id=node_id))
        for node_id in GRAPHIC_IDS["2006.11239v2"]
    }
    client, extracted, payload = graphic_payload("2006.11239v2")
    inline = [
        asset
        for asset in extracted.extracted_assets
        if asset.get("source_kind") == "arxiv_inline_svg"
    ]
    # Download only the five acquired vectors; the remaining body assets must
    # stay in the denominator and prevent strict whole-paper acceptance.
    selected = replace(
        payload, content=replace(payload.content, extracted_assets=inline)
    )
    result = client.download_related_assets(
        "", {}, selected, tmp_path, asset_profile="body"
    )
    assert result["asset_failures"] == []
    assert len(result["assets"]) == 5
    article, markdown = graphic_article(client, extracted, payload, result["assets"])
    for asset in result["assets"]:
        path = Path(asset["path"])
        assert ET.fromstring(path.read_bytes()).attrib["id"] == asset["image_id"]
        assert_svg_content(signatures[asset["image_id"]], path.read_bytes())
        assert path.read_bytes() == base64.b64decode(
            asset["url"][len(INLINE_SVG_PREFIX) :]
        )
        assert markdown.count(f"]({path})") == 1
        assert asset["url"] not in markdown
    ArtifactStore.from_download_dir(tmp_path).audit_article_assets(
        article, asset_profile="body", archive_enabled=True
    )
    acceptance = graphic_acceptance(article, markdown, require_local=True)
    assert acceptance.asset.audited
    assert acceptance.asset.local == 5
    assert not acceptance.asset.local_body_assets_satisfied
    assert (
        sum(
            article.quality.asset_summary.by_kind[kind].requested
            for kind in ("figure", "formula", "table")
        )
        > 5
    )
    assert acceptance.asset.status == "degraded"
    assert graphic_acceptance(article, markdown, require_local=False).asset.local == 5


def test_ddpm_model_and_final_image_index_cover_every_source_object(tmp_path):
    import json

    from paper_fetch.delivery.receipts import save_reading_artifacts
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.objects import descriptors
    from paper_fetch.models.schema import RenderOptions
    from paper_fetch.workflow.rendering import build_fetch_envelope

    client, extracted, payload = graphic_payload("2006.11239v2")
    article, _ = graphic_article(client, extracted, payload)
    article = article_from_payload(article.to_dict())
    env = build_fetch_envelope(
        article,
        modes={"article", "markdown"},
        render=RenderOptions(
            include_refs="all", asset_profile="body", max_tokens="full_text"
        ),
    )
    save_reading_artifacts(tmp_path, envelope=env)
    markdown = (tmp_path / "body.md").read_text()
    index = json.loads((tmp_path / "objects.json").read_bytes())
    indexed = list(descriptors(index))
    soup = BeautifulSoup(payload.content.body, "lxml")
    nodes = soup.select("article figure img[src], article figure svg.ltx_picture")
    parents = [
        item
        for item in indexed
        if item.get("no_binary_required") and item["kind"] == "figure"
    ]
    tables = [item for item in indexed if item["kind"] == "table"]
    assert [soup.select_one(t["anchor_key"])["id"] for t in tables] == [
        "S4.T1",
        "S4.T2",
        "Ax1.T3",
        "Ax1.T4",
    ]
    for parent in parents:
        children = [
            item
            for item in indexed
            if item.get("parent_object_id") == parent["object_id"]
        ]
        assert [i["image_id"] for i in children] == [
            img["id"]
            for img in soup.select_one(parent["anchor_key"]).select(
                "img[src], svg.ltx_picture"
            )
        ]
    # Five composites have a common caption. The remaining float is a
    # layout for two independently numbered and captioned figures.
    groups = [
        f
        for f in soup.select("article figure")
        if len(f.select("img[src], svg.ltx_picture")) > 1
    ]
    composite = [f for f in groups if f.find("figcaption", recursive=False)]
    assert [f["id"] for f in composite] == [
        "S0.F1",
        "S4.F5",
        "A4.F10",
        "A4.F12",
        "A4.F15",
    ]
    assert [soup.select_one(p["anchor_key"])["id"] for p in parents] == [
        f["id"] for f in composite
    ]
    by_id = {o["object_id"]: o for o in index["objects"]}
    for group, parent in zip(composite, parents, strict=True):
        caption = group.find("figcaption", recursive=False)
        label = caption.select_one(".ltx_tag_figure").get_text(strip=True)
        record = by_id[parent["object_id"]]
        (rep,) = record["representations"]
        assert rep["role"] == "structured_markdown"
        (use,) = [p for p in record["occurrences"] if p["role"] != "cross_reference"]
        assert use["representation_id"] == rep["representation_id"]
        assert record["section_id"] == use["section_id"]
        visible = markdown.encode()[use["start_byte"] : use["end_byte"]].decode()
        assert "".join(visible_markdown(visible).split()).startswith(
            "".join(label.split())
        )
    (layout,) = [f for f in groups if not f.find("figcaption", recursive=False)]
    assert layout["id"] == "S4.F4"
    separate = layout.find_all("figure")
    assert [f["id"] for f in separate] == ["S4.F4.fig1", "S4.F4.fig2"]
    for figure, label in zip(separate, ("Figure 3", "Figure 4"), strict=True):
        assert "".join(figure.figcaption.get_text().split()).startswith(
            label.replace(" ", "") + ":"
        )
        (entry,) = [
            o for o in index["objects"] if figure["id"] in o["reference_targets"]
        ]
        assert entry["kind"] == "figure" and not entry["parent_object_id"]
        assert entry["label"] == label
        assert (layout["id"] in entry["reference_targets"]) == (label == "Figure 4")
        assert [
            u["role"] for u in entry["occurrences"] if u["role"] != "cross_reference"
        ] == ["inline_media", "description"]
    indexed = [item for item in indexed if not item.get("no_binary_required")]
    assert len(nodes) == len(article.assets) == len(indexed) == 25
    assert len({item["url"] for item in indexed}) == 23
    assert len({item["asset_id"] for item in indexed}) == 25
    lines = markdown.splitlines()
    for node, item, asset in zip(nodes, indexed, article.assets, strict=True):
        assert item["image_id"] == node["id"]
        assert item["anchor_key"] == asset.anchor_key
        (point,) = item["body_positions"]
        assert lines[point["line"] - 1][point["column"] - 1 :].startswith("![")
        assert item["url"] in lines[point["line"] - 1]


@pytest.mark.parametrize(
    "arxiv_id", ["2605.06667v1", "2605.06598v1", "2605.06556v1", "2606.00587v2"]
)
def test_reference_years_follow_archived_author_year_labels(arxiv_id):
    import re

    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.arxiv_graphic_replay import arxiv_html_payload

    fixture = golden_corpus_fixture_for_doi("10.48550/arxiv." + arxiv_id)
    body = fixture.raw_path.read_bytes()
    source = BeautifulSoup(body, "lxml")
    client, extracted, payload = arxiv_html_payload(arxiv_id, fixture.source_url, body)
    article = client.to_article_model(extracted.merged_metadata, payload)
    references = article_from_payload(article.to_dict()).references
    entries = source.select(".ltx_bibitem")
    assert len(entries) == len(references)
    checked = 0
    for node, reference in zip(entries, references, strict=True):
        for selector in (".ltx_bib_year", ".ltx_bib_author-year"):
            label = node.select_one(selector)
            if label and (
                year := re.search(
                    r"\b((?:18|19|20)\d{2})([a-z]?)\b", label.get_text(" ", strip=True)
                )
            ):
                assert reference.year == year[1]
                if year[2]:
                    assert year[0] in reference.raw
                checked += 1
                break
    assert checked


def _arxiv_excerpt(version):
    from tests.paths import FIXTURE_DIR
    from tests.support.arxiv_graphic_replay import arxiv_html_payload

    path = FIXTURE_DIR / "golden_criteria/_scenarios/revision57" / f"{version}.html"
    excerpt = path.read_text()
    html = f'<article class="ltx_document"><section>{excerpt}</section></article>'
    client, extracted, payload = arxiv_html_payload(
        version, f"https://arxiv.org/html/{version}", html.encode()
    )
    article, _ = graphic_article(client, extracted, payload)
    return BeautifulSoup(excerpt, "lxml"), article, payload.content


def test_python_identifiers_keep_their_printed_typewriter_runs(tmp_path):
    from paper_fetch.models.segments import Styled, walk_content
    from tests.support.replay import freeze_reading_artifacts

    source, article, _ = _arxiv_excerpt("2404.10830v2")
    expected = [node.get_text() for node in source.select("p > .ltx_font_typewriter")]
    assert len(expected) == 8
    [section] = article.sections
    assert [
        item.children[0].value
        for item in walk_content(section.segments)
        if isinstance(item, Styled) and item.style == "code"
    ] == expected
    saved, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "none", root=tmp_path
    )
    assert not checks.issues and not checks.publication.issues
    assert saved["body.md"].decode().split("`")[1::2] == expected


def test_same_plot_in_two_numbered_figures_keeps_each_grid_and_caption(tmp_path):
    import json

    from tests.support.replay import freeze_reading_artifacts
    from tests.support.verification.source_audit import audit_source

    source, article, content = _arxiv_excerpt("2412.04403v2")
    issues = audit_source(content, article)["checks"]["issues"]
    assert not [issue for issue in issues if "/figcaption[" in issue["source"]]
    saved, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "none", root=tmp_path
    )
    assert not checks.issues and not checks.publication.issues
    entries = {o["object_id"]: o for o in json.loads(saved["objects.json"])["objects"]}
    targets = {
        target: obj
        for obj in article.object_registry.objects.values()
        for target in obj.reference_targets
    }
    first, last = source.select("figure")
    assert first.img["src"] == last.img["src"]
    assert targets[first["id"]].object_id != targets[last["id"]].object_id
    end = 0
    for native in (first, last):
        owner = targets[native["id"]]
        label = native.figcaption.select_one(".ltx_tag_figure").get_text(strip=True)
        assert owner.kind == "figure" and owner.label == label.rstrip(":")
        plot = targets[native.img["id"]]
        grid = targets[native.table["id"]]
        legend = targets[native.figcaption.svg["id"]]
        for child, role in ((plot, "panel"), (grid, "table_body"), (legend, "caption")):
            assert child.parent_role == role
            assert (
                child.parent_object_id
                == entries[child.object_id]["parent_object_id"]
                == owner.object_id
            )
        for obj in (plot, grid, owner):
            [use] = entries[obj.object_id]["occurrences"]
            start = use["start_byte"]
            assert start >= end
            end = use["end_byte"]
            block = saved["body.md"][start:end].decode()
            if obj is plot:
                assert (
                    block
                    == f"![{owner.label}](https://arxiv.org/html/{native.img['src']})"
                )
            elif obj is grid:
                cells = BeautifulSoup(block, "lxml").select("td, th")
                assert [c.get_text(strip=True) for c in cells] == [
                    c.get_text(strip=True) for c in native.table.select("td, th")
                ]
            else:
                assert block.startswith(f"**{label}**")
                [symbol] = entries[legend.object_id]["occurrences"]
                assert start < symbol["start_byte"] < symbol["end_byte"] <= end
                assert f"${native.figcaption.math['alttext']}$" in block


def test_anonymous_dataset_icons_keep_their_cell_links_and_source_positions(tmp_path):
    import json

    from tests.support.replay import freeze_reading_artifacts

    source, article, _ = _arxiv_excerpt("2506.14965v1")
    saved, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "none", root=tmp_path
    )
    assert not checks.issues and not checks.publication.issues
    table, *icons = json.loads(saved["objects.json"])["objects"]
    original = source.select("td a[href] img")
    delivered = BeautifulSoup(saved["body.md"].decode(), "lxml").select(
        "td a[href] img"
    )
    assert (
        table["kind"] == "table"
        and table["label"] == source.select_one(".ltx_tag_table").get_text().strip()
    )
    assert len(original) == len({icon["object_id"] for icon in icons}) == 14
    end = 0
    for native, icon, shown in zip(original, icons, delivered, strict=True):
        assert icon["parent_object_id"] == table["object_id"]
        assert icon["parent_role"] == "table_cell" and icon["kind"] == "table_graphic"
        assert shown.find_parent("a")["href"] == native.find_parent("a")["href"]
        expected = urljoin("https://arxiv.org/html/2506.14965v1", native["src"])
        assert shown["src"] == expected
        [use] = icon["occurrences"]
        start = use["start_byte"]
        assert start >= end
        end = use["end_byte"]
        assert BeautifulSoup(saved["body.md"][start:end].decode(), "lxml").img == shown
