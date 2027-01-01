"""SpringerLink source ownership through the provider, renderer and CLI."""

import json
import re
from pathlib import Path
from urllib.parse import quote, urljoin

import pytest
from bs4 import BeautifulSoup

from paper_fetch import cli, runtime
from paper_fetch.cli import fetch_runner
from paper_fetch.models.codec import article_from_payload
from paper_fetch.providers.springer import SpringerClient
from paper_fetch.providers.supplementary import fetch_provider_supplementary
from paper_fetch.runtime import RuntimeContext
from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
from tests.support.acquired_publisher_inputs import capture_records, captured_body
from tests.support.markdown_presentation import markdown_soup, visible_markdown
from tests.support.replay import build_article_from_fixture, freeze_reading_artifacts
from tests.support.springer_table_pages import captured_table_pages
from tests.support.verification.source_audit import audit_source
from tests.support.wiley_page_assets import png_bytes

CLASSIC = "10.1007/s10584-011-0143-4"
MODERN = "10.1007/s13158-025-00473-x"
OBSERVATION = "Permissions metrics quantify variation across samples."
CONTINUATION = "Calibration continued after the first subgroup."
NOTE = "Uncertainty was estimated independently for this table."


def test_bmc_declarations_and_additional_file_keep_their_owners(tmp_path):
    doi = "10.1186/s12859-018-2079-4"
    main, *tables, supplement = capture_records(doi)
    url = main["requested_url"]
    pages = {
        row["requested_url"]: http_response(
            row["final_url"],
            captured_body(doi, row),
            row["response_headers"]["content-type"],
        )
        for row in [main, *tables]
    }
    source = BeautifulSoup(pages[url]["body"], "lxml")
    assert source.select_one("meta[name=citation_doi]")["content"] == doi
    assert [row["requested_url"] for row in tables] == [
        urljoin(url, a["href"])
        for a in source.select(".main-content a[data-test=table-link]")
    ]
    metadata = {"doi": doi, "landing_page_url": url}
    transport = FixtureHtmlTransport(pages)
    client = SpringerClient(transport, {})
    with RuntimeContext(
        env={}, transport=transport, asset_profile="all", artifact_mode="none"
    ) as context:
        raw = client.fetch_raw_fulltext(doi, metadata, context=context)
        article = client.to_article_model(metadata, raw, context=context)
        article = client.finalize_fetch_result_article(article, raw_payload=raw)
    restored = article_from_payload(json.loads(article.to_json()))
    files, checks = freeze_reading_artifacts(
        restored, tmp_path / "reading", "all", root=tmp_path, operation="index"
    )
    assert not checks.issues
    md = files["body.md"]
    sections = {s.source_selector: s for s in restored.sections}
    index = {s["section_id"]: s for s in json.loads(files["sections.json"])["sections"]}
    registry = json.loads(files["objects.json"])
    objects = registry["objects"]
    assert not registry["media_files"]
    assert len([o for o in objects if o["kind"] == "figure"]) == 6
    assert {call["url"] for call in transport.calls} == set(pages)

    def fragment(row):
        return md[row["start_byte"] : row["end_byte"]].decode()

    abstract = source.select_one('section[aria-labelledby="Abs1"]')
    parts = abstract.select("#Abs1-content > :is(h3, p)")
    assert [node.name for node in parts] == ["h3", "p"] * 3
    expected = "\n\n".join(node.get_text() for node in parts)
    assert article.metadata.abstract == restored.metadata.abstract == expected
    parent, *children = [s for s in restored.sections if s.kind == "abstract"]
    assert parent.heading == abstract.h2.get_text() and not parent.segments
    for child, title, paragraph in zip(children, parts[::2], parts[1::2], strict=True):
        row = index[child.section_id]
        assert child.parent_id == row["parent_id"] == parent.section_id
        assert child.heading == row["title"] == title.get_text()
        assert child.text == paragraph.get_text()
        assert (
            fragment(row).strip() == f"### {title.get_text()}\n\n{paragraph.get_text()}"
        )
    assert not audit_source(raw.content, restored)["checks"]["issues"]

    abbreviation_list = source.select("#abbreviations-content dl > :is(dt,dd)")
    assert len(abbreviation_list) == 12
    abbreviations = [n.get_text(strip=True) for n in abbreviation_list]
    thanks, funding, availability = [
        n.get_text(strip=True) for n in source.select("#Ack1-content > p")
    ]
    assert thanks == funding and md.count(thanks.encode()) == 2
    positions = []
    for key, role, paragraphs in [
        ("#abbreviations", "back_matter", abbreviations),
        ("#Ack1", "back_matter", [thanks]),
        ("#FPar1", "back_matter", [funding]),
        ("#FPar2", "data_availability", [availability]),
        ("#Sec13", "supplementary", []),
    ]:
        section = sections[key]
        row = index[section.section_id]
        assert section.kind == row["kind"] == role
        assert (
            section.heading
            == row["title"]
            == source.select_one(key).get_text(strip=True)
        )
        assert section.text == "\n\n".join(paragraphs)
        assert visible_markdown(fragment(row)) == " ".join(
            [section.heading, *paragraphs]
        )
        if key in {"#FPar1", "#FPar2"}:
            assert section.parent_id == row["parent_id"] == sections["#Ack1"].section_id
        positions.append(row["start_byte"])
    assert positions == sorted(positions)

    link = source.select_one("#MOESM1 a[data-test=supp-info-link]")
    description = " ".join(source.select_one("#MOESM1 p").get_text().split())
    [attachment] = [o for o in objects if o["kind"] == "attachment"]
    owner = index[attachment["section_id"]]
    assert owner["parent_id"] == sections["#Sec13"].section_id
    assert owner["kind"] == attachment["region"] == "supplementary"
    assert attachment["supplementary"]["status"] == "not_archived"
    assert link["href"] in fragment(owner)
    assert visible_markdown(fragment(owner)) == f"Additional file 1: {description}"
    for profile in ("body", "none"):
        body = restored.to_ai_markdown(asset_profile=profile, max_tokens="full_text")
        assert "#MOESM1)" in body and link["href"] not in body
        assert (
            "## Additional file\n" not in body
            and description not in visible_markdown(body)
        )

    def cells(table):
        return [
            [
                (
                    cell.name,
                    " ".join(cell.get_text().split()),
                    int(cell.get("rowspan", 1)),
                    int(cell.get("colspan", 1)),
                )
                for cell in row.select("td,th")
            ]
            for row in table.select("tr")
        ]

    indexed = [o for o in objects if o["kind"] == "table"]
    assert len(tables) == len(indexed) == 4
    for page, obj in zip(tables, indexed, strict=True):
        original = BeautifulSoup(pages[page["requested_url"]]["body"], "lxml")
        [table] = [
            fragment(r)
            for r in obj["occurrences"]
            if r["artifact"] == "body.md" and r["role"] == "table_body"
        ]
        assert cells(markdown_soup(table).table) == cells(original.table)

    # The standalone materials request must archive the exact control bound
    # to the file-only section, without requesting any main-body images.
    href = supplement["requested_url"]
    assert href == link["href"]
    pdf = captured_body(doi, supplement)
    transport = FixtureHtmlTransport(
        {url: pages[url], href: http_response(href, pdf, supplement["content_type"])}
    )
    with RuntimeContext(
        env={},
        transport=transport,
        asset_profile="all",
        download_dir=tmp_path,
        artifact_mode="all",
    ) as context:
        result, _ = fetch_provider_supplementary(
            SpringerClient(transport, {}), doi, metadata, tmp_path, context=context
        )
    assert result.discovery_complete and not result.asset_failures
    [saved] = result.assets
    assert saved["object_id"] == attachment["object_id"]
    assert saved["content_type"] == "application/pdf"
    assert saved["download_url"] == href
    assert saved["sha256"] == supplement["sha256"]
    assert Path(saved["path"]).read_bytes() == pdf


@pytest.mark.parametrize(
    "doi,count", [(CLASSIC, 5), (MODERN, 5), ("10.1186/s40359-026-04991-8", 4)]
)
def test_keywords_match_published_list(doi, count):
    fixture = golden_corpus_fixture_for_doi(doi)
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    heading = source.find("h3", string="Keywords")
    expected = [
        item.get_text(" ", strip=True)
        for item in heading.find_next_sibling("ul").select("li")
    ]
    assert len(expected) == count
    assert build_article_from_fixture(fixture).metadata.keywords == expected


def _capture(doi):
    fixture = golden_corpus_fixture_for_doi(doi)
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    fragment = BeautifulSoup(
        f"<section><h3>Metrics</h3><p class='permissions-metrics'>{OBSERVATION}</p></section>"
        f"<p>{CONTINUATION}</p><section><h3>Metrics</h3><p>{OBSERVATION}</p></section>",
        "html.parser",
    )
    source.select_one("#Sec1-content").extend(list(fragment.contents))
    note = source.new_tag("p")
    note.string = NOTE
    source.select_one(".c-article-table figcaption").append(note)
    url = fixture.source_url
    responses = captured_table_pages(fixture)
    responses[url] = http_response(
        url, str(source).encode(), "text/html; charset=utf-8"
    )
    return fixture, source, responses


@pytest.mark.parametrize("doi,ref_count", [(CLASSIC, 39), (MODERN, 18)])
def test_source_sections_survive_assembly_and_render(doi, ref_count):
    fixture, source, responses = _capture(doi)
    metadata = {
        "doi": doi,
        "title": fixture.title,
        "landing_page_url": fixture.source_url,
    }
    transport = FixtureHtmlTransport(responses)
    client = SpringerClient(transport, {})
    with RuntimeContext(env={}, transport=transport) as context:
        raw = client.fetch_raw_fulltext(doi, metadata, context=context)
        figure = next(a for a in raw.content.extracted_assets if a["kind"] == "figure")
        article = client.to_article_model(
            metadata,
            raw,
            downloaded_assets=[{**figure, "path": "assets/first.png"}],
            context=context,
        )
    full = article.to_ai_markdown(
        include_refs="all", max_tokens="full_text", asset_profile="all"
    )
    body = article.to_ai_markdown(
        include_refs="none", max_tokens="full_text", asset_profile="body"
    )
    sections = article.sections
    index = next(i for i, s in enumerate(sections) if s.heading == "Metrics")
    first, continuation, second = sections[index : index + 3]
    assert (first.heading, continuation.heading, second.heading) == (
        "Metrics",
        "",
        "Metrics",
    )
    assert first.level == second.level == 3 and continuation.level == 2
    assert continuation.source_selector == "#Sec1"
    assert first.source_selector != second.source_selector
    assert all(source.select_one(s.source_selector) for s in sections)
    assert first.text == second.text == OBSERVATION
    assert continuation.text == CONTINUATION
    assert full.count(OBSERVATION) == 2
    assert full.index(OBSERVATION) < full.index(CONTINUATION) < full.rindex(OBSERVATION)
    assert full.count(NOTE) == 1 and full.index("**Table 1**") < full.index(NOTE)
    assert "assets/first.png)" in full and "assets/first.png)" in body
    assert len(article.references) == ref_count
    reference = visible_markdown(article.references[0].raw)
    assert reference in visible_markdown(full) and reference not in visible_markdown(
        body
    )
    assert source.select_one(".main-content a[data-test=citation-ref]")["href"] in body
    for selector in (
        "a[data-track-action='submit manuscript']",
        ".c-article-recommendations-title",
    ):
        assert source.select_one(selector).get_text(" ", strip=True) not in full
    assert "Save article" not in full
    limited = article.to_ai_markdown(
        include_refs="all", max_tokens=256, asset_profile="all"
    )
    assert len(limited) < len(full) and NOTE not in limited
    assert article.quality.has_fulltext
    if doi == CLASSIC:
        assert "## 1 Introduction" in full and "### 3.1 Glaciers" in full
        assert (
            len(source.select(".main-content [data-test=figure]"))
            == full.count("![Figure ")
            == 10
        )
        assert "Equilibrium shear stress" in full and "N m<sup>-2</sup>" in full
        funding = source.select_one("#Ack1-content > p").get_text()
        assert visible_markdown(
            next(s.text for s in sections if s.heading == "Acknowledgements")
        ) == " ".join(funding.split())
    else:
        abstracts = raw.content.diagnostics["extraction"]["abstract_sections"]
        originals = source.select("section[aria-labelledby^=Abs]")
        assert [(b.heading, b.language) for b in abstracts] == [
            (s.h2.get_text(), s["lang"]) for s in originals
        ]
        assert len(abstracts) == 3
        expected_languages = [(s.h2.get_text(), s["lang"]) for s in originals]
        wire = json.loads(article.to_json())
        restored = article_from_payload(wire)
        for model in (article, restored):
            assert [
                (s.heading, s.language) for s in model.sections if s.kind == "abstract"
            ] == expected_languages
            assert (
                model.to_ai_markdown(
                    include_refs="all", max_tokens="full_text", asset_profile="all"
                )
                == full
            )
        for section in wire["sections"]:
            section.pop("language")
        legacy = article_from_payload(wire)
        assert all(s.language is None for s in legacy.sections)
        assert (
            legacy.to_ai_markdown(
                include_refs="all", max_tokens="full_text", asset_profile="all"
            )
            == full
        )
        for s in originals:
            assert full.count("## " + s.h2.get_text() + "\n") == 1
        assert full.count("**Table 2**") == 1
        thesis = source.select_one(
            "#additional-information-content > p:last-child"
        ).get_text()
        owners = [
            source.select_one(s.source_selector).find_parent("section")["data-title"]
            for s in sections
            if thesis in s.text
        ]
        assert (
            owners == ["Acknowledgements", "Additional information"]
            and full.count(thesis) == 2
        )
        for selector in (
            "#data-availability",
            "#code-availability",
            "#contributions",
            "#FPar7",
            "#FPar8",
            "#FPar9",
        ):
            assert any(s.source_selector == selector and s.text for s in sections)


def test_modern_cli_persists_source_order(tmp_path, capsys, monkeypatch):
    fixture, source, responses = _capture(MODERN)
    url = fixture.source_url
    # The archived article identifies the image. Only its transport bytes are
    # substituted to verify the relative path written by the real CLI.
    picture = source.select_one(".main-content [data-test=figure] img")
    preview = urljoin(url, picture["src"])
    full_image = preview.replace("/lw685/", "/full/")
    bitmap = png_bytes(685, 230)
    responses[full_image] = http_response(full_image, bitmap, "image/png")
    api = "https://api.crossref.org/works/" + quote(MODERN, safe="")
    message = {
        "DOI": MODERN,
        "URL": url,
        "title": [fixture.title],
        "publisher": "Springer Nature",
    }
    responses[api] = http_response(
        api, json.dumps({"message": message}).encode(), "application/json"
    )
    transport = FixtureHtmlTransport(responses)
    monkeypatch.setattr(fetch_runner, "build_runtime_env", lambda: {})
    monkeypatch.setattr(
        runtime, "build_http_transport_for_context", lambda *a, **k: transport
    )
    assert (
        cli.main(
            [
                "fetch",
                "--query",
                url,
                "--output-dir",
                str(tmp_path),
                "--artifact-mode",
                "markdown-assets",
                "--save-source-snapshot",
                "--asset-profile",
                "body",
                "--include-refs",
                "all",
                "--max-tokens",
                "full_text",
            ]
        )
        == 0
    )
    receipt = json.loads(capsys.readouterr().out)
    body_path = Path(receipt["body_path"])
    markdown = body_path.read_text()
    local_image = re.search(r"^!\[Figure 1\]\(([^)]+)\)$", markdown, re.M)[1]
    assert not Path(local_image).is_absolute()
    assert (body_path.parent / local_image).read_bytes() == bitmap
    indexed = json.loads(Path(receipt["section_index_path"]).read_text())["sections"]
    metrics = [s for s in indexed if s["title"] == "Metrics"]
    assert len(metrics) == 2
    assert metrics[0]["section_id"] != metrics[1]["section_id"]
    parent = next(s for s in indexed if s["source_selector"] == "#Sec1")
    assert metrics[0]["parent_id"] == metrics[1]["parent_id"] == parent["section_id"]
    direct = parent["content_ranges"]
    raw = body_path.read_bytes()
    continued = next(
        r
        for r in direct
        if CONTINUATION.encode() in raw[r["start_byte"] : r["end_byte"]]
    )
    assert metrics[0]["subtree_end_byte"] == continued["start_byte"]
    assert metrics[1]["start_byte"] == continued["end_byte"]
    assert parent["subtree_end_byte"] >= metrics[1]["subtree_end_byte"]
    assert all(
        OBSERVATION.encode() not in raw[r["start_byte"] : r["end_byte"]] for r in direct
    )
    for item in metrics:
        assert markdown.splitlines()[item["start_line"] - 1] == "### Metrics"
    assert markdown.count(OBSERVATION) == 2
    assert (
        markdown.index(OBSERVATION)
        < markdown.index(CONTINUATION)
        < markdown.rindex(OBSERVATION)
    )
    assert NOTE in markdown and "## References (18 total" in markdown
    _check_offline_replay(tmp_path, receipt, bitmap, capsys, monkeypatch)


def _check_offline_replay(root, receipt, bitmap, capsys, monkeypatch):
    from hashlib import sha256

    from paper_fetch.providers import _springer_markdown

    snapshot = Path(receipt["source_snapshot_path"])
    info = json.loads(snapshot.read_bytes())
    assert info["replay_capabilities"]["body"]
    assert info["replay_capabilities"]["level"] == 2
    assert info["provider"] == "springer"
    assert any(k.startswith("subresources/table-") for k in info["members"])
    assert (
        "markdown_text" not in snapshot.read_text()
        and "merged_metadata" not in snapshot.read_text()
    )
    manifest = Path(receipt["manifest_path"])
    original = json.loads(manifest.read_bytes())
    files = {a["path"]: a for a in original["output_artifacts"]}
    for name, digest in info["members"].items():
        path = snapshot.parent / name
        assert (
            files[str(path.relative_to(root))]["sha256"]
            == digest
            == sha256(path.read_bytes()).hexdigest()
        )
    old_primary = Path(receipt["output_paths"][0])
    old_body = old_primary.read_bytes()
    old_snapshot = snapshot.read_bytes()
    from paper_fetch.workflow.acceptance import source_audit
    from tests.support.verification.source_audit import audit_source

    collect = source_audit.audit_source
    inspected = []

    def compare(content, article, **kwargs):
        inspected.extend(audit_source(content, article, **kwargs)["checks"]["issues"])
        return collect(content, article, **kwargs)

    monkeypatch.setattr(source_audit, "audit_source", compare)
    current = _springer_markdown.extract_html_payload
    changed = "The updated extractor retained this paragraph."

    def extract(text, *args, **kwargs):
        assert OBSERVATION in text
        prepared = kwargs["prepared"]
        nodes = prepared.find_all(string=OBSERVATION)
        assert len(nodes) == 2
        for node in nodes:
            node.replace_with(changed)
        return current(text, *args, **kwargs)

    monkeypatch.setattr(_springer_markdown, "extract_html_payload", extract)
    monkeypatch.setattr(
        runtime,
        "build_http_transport_for_context",
        lambda *a, **kw: pytest.fail("Unexpected network transport"),
    )
    monkeypatch.setattr(
        SpringerClient,
        "fetch_result",
        lambda *a, **kw: pytest.fail("Unexpected acquisition"),
    )
    args = ["reextract", "--manifest", str(manifest), "--output-dir", str(root)]
    code = cli.main(args)
    output = capsys.readouterr()
    assert code == 0, output
    replay = json.loads(output.out)
    record = json.loads(Path(replay["manifest_path"]).read_bytes())
    assert record["run_id"] != original["run_id"]
    assert record["acquired_at"] == original["acquired_at"]
    assert record["reextracted_from"] == {
        "run_id": original["run_id"],
        "record_id": original["record_id"],
        "snapshot_sha256": sha256(old_snapshot).hexdigest(),
        "extraction_revision": original["extraction_revision"],
        "overall": original["acceptance"]["overall"],
    }
    body_path = Path(replay["body_path"])
    body = body_path.read_text()
    assert body.count(changed) == 2 and OBSERVATION not in body
    assert any(i["gate"] == "G2" for i in inspected)
    assert NOTE in body and CONTINUATION in body
    relative = re.search(r"^!\[Figure 1\]\(([^)]+)\)$", body, re.M)[1]
    assert (body_path.parent / relative).read_bytes() == bitmap
    assert (
        old_primary.read_bytes() == old_body and snapshot.read_bytes() == old_snapshot
    )
    page = next(snapshot.parent.glob("subresources/table-*.html"))
    page.unlink()
    assert cli.main(args) == 1
    assert page.name in capsys.readouterr().err


def test_wrapped_main_and_adjacent_prose_keep_source_order():
    from tests.golden_corpus import replay_springer_direct_html

    fixture = golden_corpus_fixture_for_doi(MODERN)
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    original, _ = replay_springer_direct_html(fixture)
    originals = [s for s in original.sections if s.kind == "body"]
    assert len(originals) == 12
    main = source.select_one(".c-article-body .main-content")
    wrapper = main.wrap(source.new_tag("div"))
    sibling = source.new_tag("p", id="independent-observation")
    sibling.string = OBSERVATION
    wrapper.insert_after(sibling)
    responses = captured_table_pages(fixture)
    responses[fixture.source_url] = http_response(
        fixture.source_url, str(source).encode(), "text/html; charset=utf-8"
    )
    article, _ = replay_springer_direct_html(fixture, responses)
    blocks = [s for s in article.sections if s.kind == "body"]
    # The wrapper changes every source path, not the emitted content or ownership.
    assert [
        (s.heading, s.level, s.text, s.source_selector, s.parent_id)
        for s in blocks[:-1]
    ] == [
        (s.heading, s.level, s.text, s.source_selector, s.parent_id) for s in originals
    ]
    assert (
        blocks[0].segments[0].source.node_path
        != originals[0].segments[0].source.node_path
    )
    assert blocks[-1].source_selector == "#independent-observation"
    assert all(source.select_one(s.source_selector) for s in blocks)
    full = article.to_ai_markdown(max_tokens="full_text")
    assert full.count(OBSERVATION) == 1 and full.index(OBSERVATION) > full.index(
        originals[-1].heading
    )


@pytest.mark.parametrize("doi", [CLASSIC, MODERN, "10.1038/d41586-022-01795-9"])
def test_body_siblings_and_notes_in_reference_lists_reach_delivery(doi):
    from tests.golden_corpus import replay_springer_direct_html

    fixture = golden_corpus_fixture_for_doi(doi)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    body = source.select_one(".c-article-body")
    fragment = BeautifulSoup(
        """
        <section id="workflow"><h2 id="protocol">Sampling protocol</h2>
        <p>Samples were measured independently.</p>
        <div data-test="supplementary-info"><p>Attached workbook details.</p></div>
        <p>The laboratory repeated the measurements.</p></section>
        <p id="nearby">Replicates were paired.</p>
        <div class="c-article-box"><div><p>Box observation about variation.</p></div></div>
        <hr><div><ol><li>Calibration preceded measurement.</li><li>Measurements preceded analysis.</li></ol></div>
        <aside><section data-title="Other article"><p>Sidebar recommendation.</p></section></aside>
    """,
        "html.parser",
    )
    body.insert_after(*list(fragment.contents))
    opening = source.new_tag("p")
    opening.string = "The first survey preceded the sampling protocol."
    body.insert_before(opening)
    region = source.select_one(
        ".c-article-references, .c-article-references__container"
    )
    if not region.select_one("li.c-article-references__item"):
        region.append(
            BeautifulSoup(
                '<ol><li class="c-article-references__item" data-counter="1"><p class="c-article-references__text">Study.</p></li></ol>',
                "html.parser",
            ).ol
        )
    item = region.select_one("li.c-article-references__item")
    citation = item.select_one(".c-article-references__text")
    citation.string = "Indexing the cohort in PubMed"
    note = source.new_tag("p")
    note.string = "The bibliography covers both sampling periods."
    item.append(note)
    outside = source.new_tag("li")
    outside.string = "Archive annotations follow the cited edition."
    item.insert_after(outside)
    expected_notes = [note.get_text(strip=True), outside.get_text(strip=True)]
    responses = captured_table_pages(fixture)
    responses[fixture.source_url] = http_response(
        fixture.source_url, str(source).encode(), "text/html; charset=utf-8"
    )
    article, _ = replay_springer_direct_html(fixture, responses)
    full = article.to_ai_markdown(
        max_tokens="full_text", asset_profile="all", include_refs="all"
    )
    body_only = article.to_ai_markdown(
        max_tokens="full_text", asset_profile="body", include_refs="none"
    )
    expected_label = item.get("data-counter")
    expected_raw = (
        f"{expected_label.rstrip('.')}. {citation.string}"
        if expected_label
        else citation.string
    )
    assert article.references[0].raw == expected_raw
    assert full.count(citation.string) == 1 and citation.string not in body_only
    for output in [body_only, full]:
        assert output.count(opening.string) == 1
        teaser = source.select_one(".c-article-main-column .c-article-teaser-text")
        if teaser:
            visible = visible_markdown(output)
            assert visible.index(teaser.get_text(strip=True)) < visible.index(
                opening.string
            )
        positions = [output.index(opening.string)]
        for p in source.select(
            "#workflow > p, #nearby, #nearby + .c-article-box p, #nearby ~ hr + div li"
        ):
            text = p.get_text()
            assert output.count(text) == 1
            positions.append(output.index(text))
            assert next(s for s in article.sections if text in s.text).kind == "body"
        assert positions == sorted(positions)
        for text in expected_notes:
            assert output.count(text) == 1
            assert (
                next(s for s in article.sections if text in s.text).kind
                == "back_matter"
            )
        assert output.index(expected_notes[0]) < output.index(expected_notes[1])
        assert "Sidebar recommendation." not in output
    assert body_only.count("Attached workbook details.") == 0
    assert full.count("Attached workbook details.") == 1
