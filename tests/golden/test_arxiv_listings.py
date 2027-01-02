"""Raw LaTeXML figures containing code listings and tabular panels."""

import base64
import json
from dataclasses import replace

import pytest
from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from paper_fetch.models.segments import CodeBlock
from tests.paths import FIXTURE_DIR
from tests.support.arxiv_graphic_replay import arxiv_html_payload, graphic_article
from tests.support.replay import freeze_reading_artifacts
from tests.support.verification.latexml import program_control
from tests.support.verification.source_audit import audit_source


def _read_figure_excerpt(version, tmp_path):
    files = FIXTURE_DIR / "golden_criteria/_scenarios/revision58/listings"
    excerpt = (files / (version + ".html")).read_text()
    source = BeautifulSoup(excerpt, "lxml")
    document = f'<article class="ltx_document"><section>{excerpt}</section></article>'
    client, content, payload = arxiv_html_payload(
        version, "https://arxiv.org/html/" + version, document.encode()
    )
    article, _ = graphic_article(client, content, payload)
    saved, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "none", root=tmp_path
    )
    assert not checks.issues and not checks.publication.issues
    issues = audit_source(content, article)["checks"]["issues"]
    assert not [issue for issue in issues if "/figure[" in issue["source"]]
    return source, article, saved


def test_table_panel_belongs_to_its_printed_figure_even_without_an_image(tmp_path):
    source, article, saved = _read_figure_excerpt("2401.04088v1", tmp_path)
    table, figure = source.select("figure.ltx_figure")
    assert [
        f.select_one(".ltx_tag_figure").get_text(strip=True) for f in (table, figure)
    ] == ["Table 1:", "Figure 5:"]
    targets = {
        key: obj
        for obj in json.loads(saved["objects.json"])["objects"]
        for key in obj["reference_targets"]
    }
    standalone = targets[table["id"]]
    assert standalone["kind"] == "table" and not standalone.get("parent_object_id")
    parent = targets[figure["id"]]
    grid = targets[figure.table["id"]]
    assert parent["kind"] == "figure" and parent["label"] == "Figure 5"
    assert article.object_registry.objects[parent["object_id"]].caption_bound
    assert grid["kind"] == "table" and grid["parent_role"] == "table_body"
    assert grid["parent_object_id"] == parent["object_id"]
    [panel] = grid["occurrences"]
    caption, reference = parent["occurrences"]
    assert reference["role"] == "cross_reference"
    assert panel["end_byte"] <= caption["start_byte"] < reference["start_byte"]
    assert (
        b"**Figure 5:**"
        in saved["body.md"][caption["start_byte"] : caption["end_byte"]]
    )
    body = saved["body.md"].decode()
    assert body.count("**Figure 5:**") == 1
    assert body.index("BBQ accuracy") < body.index("**Figure 5:**")
    assert "Table [5](https://arxiv.org/html/2401.04088v1#S3.F5)" in body


@pytest.mark.parametrize(
    ("version", "count"),
    [("2412.04139v4", 7), ("2402.19173v1", 2), ("2506.04178v2", 1)],
)
def test_captured_listings_match_their_download_and_own_caption(
    version, count, tmp_path
):
    source, article, saved = _read_figure_excerpt(version, tmp_path)
    [section] = article.sections
    programs = [item for item in section.segments if isinstance(item, CodeBlock)]
    assert len(programs) == count
    body = saved["body.md"].decode()
    assert "⬇" not in body and "data:text" not in body
    assert [
        token.content for token in MarkdownIt().parse(body) if token.type == "fence"
    ] == [code.text + "\n" for code in programs]
    rows = json.loads(saved["objects.json"])["objects"]
    by_label = {row["label"]: row for row in rows}
    for native, block in zip(source.select("div.ltx_listing"), programs, strict=True):
        raw = base64.b64decode(native.a["href"].split(",")[1]).decode()
        if native["id"] == "LST3.3":
            # Seven printed diff lines are escaped TeX. Read the signs, spacing
            # and operands directly from the visible panels.
            lines = raw.splitlines()
            printed = native.select(".ltx_listingline")
            for index in (0, 1, 2, 3, 11, 12, 13):
                lines[index] = printed[index].span.get_text()
            assert [lines[i][0] for i in (0, 1, 2, 3, 11, 12, 13)] == list("-+-+-++")
            raw = "\n".join(lines)
            assert (
                program_control(
                    native, replace(block, text=raw.replace("-class", "+class"))
                )
                is None
            )
        assert block.text == raw
        assert program_control(native, block) is native.a
        assert body.count(raw) == 1
        figure = native.find_parent("figure")
        if figure.figcaption:
            label = " ".join(
                figure.figcaption.select_one(".ltx_tag").get_text().split()
            ).rstrip(":")
            owner = by_label[label]
            assert figure["id"] in owner["reference_targets"]
            [caption] = owner["occurrences"]
            assert saved["body.md"].index(raw.encode()) < caption["start_byte"]
            assert (
                label.encode()
                in saved["body.md"][caption["start_byte"] : caption["end_byte"]]
            )
        else:
            assert body.index(figure.p.get_text()) < body.index(raw)
