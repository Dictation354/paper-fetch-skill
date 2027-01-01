"""Raw XML can disagree with a self-consistent table locator or reference field."""

import json
from pathlib import Path

import pytest

from paper_fetch.models.objects import _representation_id
from paper_fetch.providers.plos import PlosClient
from tests.support.jats_delivery import history, lookup
from tests.support.jats_delivery import paper as paper
from tests.support.springer_delivery import nature as nature
from tests.support.verification.comparisons import comparison as comparison


@pytest.mark.parametrize(
    ("field", "value"),
    [
        (None, None),
        ("resource_id", "other.xml"),
        ("role", "image"),
        ("ordinal", 7),
        ("raw", "1. Prior work."),
    ],
)
def test_f09_f11_structured_locator_and_raw_label_survive_serialization(
    comparison, paper, monkeypatch, tmp_path, capsys, field, value
):
    raw = """<table-wrap id="t7"><label>Table 7</label><alternatives>
    <graphic xlink:href="measurement.png"/>
    <table><tr><th>Count</th></tr><tr><td>120</td></tr></table>
    </alternatives></table-wrap>"""
    back = """<back><ref-list><ref id="r9"><label>9</label>
    <mixed-citation>Prior work.</mixed-citation></ref></ref-list></back>"""
    build = PlosClient.to_article_model

    def damaged(*args, **kwargs):
        article = build(*args, **kwargs)
        if field == "raw":
            article.references[0].raw = value
        else:
            (owner,) = article.object_registry.objects.values()
            grid = next(
                r for r in owner.representations if r.role == "structured_markdown"
            )
            grid.source_locator[field] = value
            # A stale ID would fail in the codec before the source check.
            grid.representation_id = _representation_id(
                owner,
                grid.role,
                grid.source_locator,
                grid.part_id,
                grid.download_tier,
            )
            article.object_registry.validate()
        return article

    if field:
        monkeypatch.setattr(PlosClient, "to_article_model", damaged)
    receipt = paper(
        "--format",
        "both",
        "--include-refs",
        "all",
        "--save-source-snapshot",
        blocks=raw,
        back=back,
    )
    snapshot = Path(receipt["source_snapshot_path"]).parent / "primary/article.xml"
    assert snapshot.read_bytes() == paper.original
    record = history(receipt)
    files = {f["kind"]: tmp_path / f["path"] for f in record["output_artifacts"]}
    combined = json.loads(files["primary_both"].read_bytes())
    (reference,) = combined["article"]["references"]
    assert reference["label"] == "9"
    assert reference["raw"] == (value if field == "raw" else "9. Prior work.")
    body = files["reading_markdown"].read_text()
    assert body == combined["markdown"]
    assert "9. Prior work." in body and "120" in body
    (table,) = json.loads(files["object_index"].read_bytes())["objects"]
    grid, image = table["representations"]
    assert grid["role"] == "structured_markdown" and image["role"] == "image"
    assert image["acquisition_status"] == "not_requested"
    expected = {
        "resource_id": "primary",
        "role": "table_body",
        "ordinal": 0,
        "node_path": "/article[1]/body[1]/sec[1]/table-wrap[1]/alternatives[1]/table[1]",
    }
    if field and field != "raw":
        expected[field] = value
    assert grid["source_locator"] == expected
    report = record["acceptance"]
    compact = receipt["acceptance"]["fidelity"]
    assert lookup(receipt, capsys)["acceptance"]["fidelity"] == compact
    if field:
        gate, code = (
            ("G4", "reference_target_mismatch")
            if field == "raw"
            else ("G3", "representation_missing")
        )
        assert code in comparison.codes(gate)
    else:
        assert report["overall"] == "complete" and compact["status"] == "passed"


@pytest.mark.parametrize("position", ["bitmap", "cell", "inline_cell"])
def test_f09_table_bitmap_and_cell_graphic_have_separate_owners(
    paper, capsys, position
):
    url = "https://journals.plos.org/measurements.png"
    graphic = "inline-graphic" if position == "inline_cell" else "graphic"
    picture = f'<{graphic} xlink:href="{url}"/>'
    content = (
        picture
        if position == "bitmap"
        else f"<table><tr><th>Diagram</th></tr><tr><td>Left {picture} Right</td></tr></table>"
    )
    raw = (
        '<table-wrap id="T2"><label>Table 2</label>'
        f"<caption><title>Intensity</title></caption>{content}</table-wrap>"
    )
    receipt = paper("--format", "both", "--save-source-snapshot", blocks=raw)
    snapshot = Path(receipt["source_snapshot_path"]).parent / "primary/article.xml"
    assert snapshot.read_bytes() == paper.original
    report = history(receipt)["acceptance"]
    assert report["overall"] == "complete" and report["fidelity"]["status"] == "passed"
    assert (
        lookup(receipt, capsys)["acceptance"]["fidelity"]
        == receipt["acceptance"]["fidelity"]
    )
    body = Path(receipt["body_path"]).read_bytes()
    objects = json.loads(Path(receipt["object_index_path"]).read_bytes())["objects"]
    table = objects[0]
    assert table["kind"] == "table" and table["label"] == "Table 2"
    caption, definition = table["occurrences"]
    assert caption["role"] == "caption"
    assert body[caption["start_byte"] : caption["end_byte"]] == b"**Table 2** Intensity"
    head = "/article[1]/body[1]/sec[1]/table-wrap[1]"
    if position == "bitmap":
        assert len(objects) == 1 and not table["parts"]
        image = table["representations"][0]
        assert len(table["representations"]) == 1
        source = head + "/graphic[1]"
        occurrence = definition
        expected = f"![Table 2]({url})"
        assert b"<table>" not in body
    else:
        _, child = objects
        assert (
            child["kind"] == "figure"
            and child["parent_object_id"] == table["object_id"]
        )
        (grid,) = table["representations"]
        (part,) = table["parts"]
        assert grid["role"] == "structured_markdown"
        assert (
            part["format"] == "semantic_html" and part["visibility"] == "fully_rendered"
        )
        assert (
            definition["role"] == "table_body"
            and definition["part_id"] == part["part_id"]
        )
        assert definition["representation_id"] == grid["representation_id"]
        (image,) = child["representations"]
        (occurrence,) = child["occurrences"]
        source = head + f"/table[1]/tr[2]/td[1]/{graphic}[1]"
        expected = f'<img src="{url}" alt="">'
        markup = body[definition["start_byte"] : definition["end_byte"]].decode()
        assert (
            "<th>Diagram</th>" in markup and f"<td>Left {expected} Right</td>" in markup
        )
        assert (
            definition["start_byte"]
            < occurrence["start_byte"]
            < occurrence["end_byte"]
            < definition["end_byte"]
        )
    assert image["role"] == "image" and image["acquisition_status"] == "not_requested"
    assert image["source_locator"]["source"]["node_path"] == source
    assert occurrence["role"] == "inline_media"
    assert occurrence["representation_id"] == image["representation_id"]
    assert body[occurrence["start_byte"] : occurrence["end_byte"]].decode() == expected
    assert body.count(url.encode()) == 1


@pytest.mark.parametrize("ordinal", [False, True])
def test_f11_wiley_identifiers_follow_source_labels_not_dom_positions(
    comparison, monkeypatch, tmp_path, capsys, ordinal
):
    from paper_fetch import cli
    from paper_fetch.providers import _wiley_html
    from tests.support._browser_workflow_deps import mock_browser_article
    from tests.support.springer_delivery import report_for

    doi = "10.1111/water.study"
    url = "https://onlinelibrary.wiley.com/doi/full/" + doi
    title = "Water records"
    raw = f"""<html><head><meta name="citation_doi" content="{doi}">
    <meta name="citation_title" content="{title}"></head><body>
    <article><h1>{title}</h1><section class="article-section__full">
    <section id="results"><h2>Results</h2>
    <p>{"Daily values were confirmed against the downstream gauge records. " * 25}</p>
    </section>
    <section class="article-section__references"><h2>References</h2><ol>
    <li data-bib-id="r7"><span class="bullet">7</span>River flows.</li>
    <li data-bib-id="r11"><span class="bullet">11</span>Groundwater levels.</li>
    </ol></section></section></article></body></html>"""
    mock_browser_article(
        monkeypatch,
        tmp_path,
        provider="wiley",
        doi=doi,
        url=url,
        title=title,
        publisher="Wiley",
        html=raw,
    )
    extract = _wiley_html._take_references

    def renumber(scope, source_url):
        labels = scope.select("li[data-bib-id] > .bullet")
        assert [item.get_text(strip=True) for item in labels] == ["7", "11"]
        for index, item in enumerate(labels, 1):
            item.string = str(index)
        return extract(scope, source_url)

    if ordinal:
        monkeypatch.setattr(_wiley_html, "_take_references", renumber)
    assert (
        cli.main(
            [
                "fetch",
                doi,
                "--output-dir",
                str(tmp_path),
                "--format",
                "both",
                "--asset-profile",
                "none",
                "--max-tokens",
                "full_text",
                "--include-refs",
                "all",
                "--save-source-snapshot",
            ]
        )
        == 0
    )
    receipt = json.loads(capsys.readouterr().out)
    record = history(receipt)
    report = report_for(receipt, capsys, doi=doi)
    assert receipt["target_satisfied"]
    folder = Path(receipt["manifest_path"]).parent
    assert (folder / "source_snapshot/primary/article.html").read_text() == raw
    body = Path(receipt["body_path"]).read_text()
    exported = next(
        a for a in record["output_artifacts"] if a["kind"] == "primary_both"
    )
    model = json.loads((tmp_path / exported["path"]).read_bytes())
    assert model["markdown"] == body
    labels = ["1", "2"] if ordinal else ["7", "11"]
    refs = model["article"]["references"]
    assert [r["label"] for r in refs] == labels
    expected = [f"{labels[0]}. River flows.", f"{labels[1]}. Groundwater levels."]
    assert [r["raw"] for r in refs] == expected
    assert "\n\n".join(expected) in body
    if ordinal:
        assert "reference_target_mismatch" in comparison.codes("G4")
    else:
        assert report["fidelity"]["status"] == "passed"
        assert report["overall"] == "complete"


@pytest.mark.parametrize("drop_ordinal", [False, True])
def test_independent_table_payload_keeps_source_fields_even_when_zero(
    nature, capsys, monkeypatch, drop_ordinal
):
    from paper_fetch.delivery import manifest_io
    from tests.support._paper_fetch_support import http_response
    from tests.support.springer_delivery import GRID, TABLE_HTML, TABLE_URL, report_for

    control = TABLE_HTML.replace("Table 1", "Extended Data Table 1")
    table = GRID.replace(b"Table 1", b"Extended Data Table 1")
    nature.http.responses[TABLE_URL] = http_response(TABLE_URL, table, "text/html")
    save = manifest_io.save_reading_artifacts

    def damaged(stage, **options):
        specs = save(stage, **options)
        path = stage / "objects.json"
        index = json.loads(path.read_bytes())
        (entry,) = index["objects"]
        (part,) = entry["parts"]
        # SourceRef constructors default an omitted ordinal to zero. The field
        # must still be present in the original frozen attachment payload.
        assert part["payload"]["source"].pop("ordinal") == 0
        path.write_text(json.dumps(index))
        return specs

    if drop_ordinal:
        monkeypatch.setattr(manifest_io, "save_reading_artifacts", damaged)
    receipt = nature(
        "supplementary",
        materials=f'<div data-test="supp-item" class="c-article-supplementary__item">{control}</div>',
    )
    report = report_for(receipt, capsys)
    root = Path(receipt["manifest_path"]).parent
    (obj,) = json.loads((root / "objects.json").read_bytes())["objects"]
    (part,) = obj["parts"]
    assert ("ordinal" in part["payload"]["source"]) != drop_ordinal
    assert "Station" in json.dumps(part["payload"]["groups"])
    evidence = report["fidelity"]
    if drop_ordinal:
        assert "artifact_semantics_mismatch" in evidence["delivery_issue_codes"]
        assert "supplementary_not_archived" in evidence["issue_codes"]
        assert report["overall"] == "degraded"
    else:
        assert report["overall"] == "complete"


@pytest.mark.parametrize("operation", ["index", "download"])
def test_f17_image_transfer_uses_original_signature_but_public_files_do_not(
    nature, capsys, caplog, tmp_path, operation
):
    from html import escape, unescape

    from paper_fetch import cli
    from tests.support._paper_fetch_support import http_response
    from tests.support.springer_delivery import report_for
    from tests.support.wiley_page_assets import png_bytes

    base = "https://media.springernature.com/full/figure.png?plate=2"
    signed = base + "&Signature=FAKE_PRIVATE&Key-Pair-Id=FAKE_PRIVATE&lang=en"
    public = base + "&lang=en"
    original = f'<figure id="fig-1"><img src="{escape(signed)}" alt="Body figure"><figcaption>Figure 1. Body figure.</figcaption></figure>'
    raw = png_bytes()
    nature.http.responses[signed] = http_response(signed, raw, "image/png")
    receipt = nature(
        operation=operation,
        materials="",
        blocks=original,
        extra=("--save-source-snapshot", "--format", "both"),
    )
    transfer = operation == "download"
    requests = [c["url"] for c in nature.http.calls]
    assert requests.count(signed) == int(transfer)
    assert public not in requests
    snapshot = Path(receipt["source_snapshot_path"]).parent / "primary/article.html"
    assert public in unescape(snapshot.read_text())
    model = json.loads(
        next(
            Path(p) for p in receipt["output_paths"] if p.endswith(".both.json")
        ).read_bytes()
    )["article"]
    (asset,) = model["assets"]
    assert asset["original_url"] == public
    assert asset["download_url"] == (public if transfer else None)

    nature.http.calls.clear()
    output = tmp_path / "replay"
    status = cli.main(
        [
            "reextract",
            "--manifest",
            receipt["manifest_path"],
            "--output-dir",
            str(output),
        ]
    )
    io = capsys.readouterr()
    assert status == 0 and not nature.http.calls
    replay = json.loads(io.out)
    assert not any(
        b"FAKE_PRIVATE" in f.read_bytes() for f in tmp_path.rglob("*") if f.is_file()
    )
    assert "FAKE_PRIVATE" not in caplog.text + io.out + io.err
    for row, root in ((receipt, tmp_path), (replay, output)):
        assert report_for(row, capsys)["overall"] == "complete"
        objects = json.loads(Path(row["object_index_path"]).read_bytes())
        (figure,) = objects["objects"]
        (rep,) = figure["representations"]
        assert rep["source_locator"]["url"] == public
        assert len(objects["media_files"]) == int(transfer)
        body = Path(row["body_path"])
        if transfer:
            (file,) = objects["media_files"]
            assert rep["media_id"] == file["media_id"]
            path = root / file["path"]
            assert path.read_bytes() == raw
            assert path.relative_to(body.parent).as_posix() in body.read_text()
        else:
            assert f"![Figure 1]({public})" in body.read_text()


@pytest.mark.parametrize("fault", [None, "cell", "image", "owner"])
def test_f14_standalone_table_embeds_its_image_without_an_extra_control(
    nature, capsys, monkeypatch, fault
):
    from paper_fetch.delivery import manifest_io
    from tests.support.springer_delivery import cell_material, report_for

    save = manifest_io.save_reading_artifacts

    def embedded(owner):
        (part,) = owner["parts"]
        cell = part["payload"]["groups"][-1]["rows"][0][1]
        (paragraph,) = cell["content"]
        number, reference = paragraph["content"]
        assert number["value"].strip() == "19"
        assert reference["type"] == "object_embed" and reference["role"] == "image"
        return reference

    def damaged(stage, **options):
        specs = save(stage, **options)
        path = stage / "objects.json"
        index = json.loads(path.read_bytes())
        table, child, data = index["objects"]
        if fault == "cell":
            embedded(table)["object_id"] = data["object_id"]
        elif fault == "image":
            child["representations"][0]["visibility"] = "omitted_by_request"
        elif fault == "owner":
            child["parent_object_id"] = data["object_id"]
        path.write_text(json.dumps(index))
        return specs

    if fault:
        monkeypatch.setattr(manifest_io, "save_reading_artifacts", damaged)
    receipt = nature("supplementary", materials=cell_material(nature))
    report = report_for(receipt, capsys)
    root = Path(receipt["manifest_path"]).parent
    index = json.loads((root / "objects.json").read_bytes())
    table, child, data = index["objects"]
    assert index["supplementary"]["discovered"] == 2
    assert len((root / "supplementary.md").read_text().splitlines()) == 2
    assert child["supplementary"] is None and child["occurrences"] == []
    assert (
        child["parent_object_id"] == (data if fault == "owner" else table)["object_id"]
    )
    assert (
        embedded(table)["object_id"]
        == (data if fault == "cell" else child)["object_id"]
    )
    (image,) = child["representations"]
    assert image["visibility"] == (
        "omitted_by_request" if fault == "image" else "fully_rendered"
    )
    assert image["acquisition_status"] == "available"
    if fault:
        evidence = report["fidelity"]
        gate, code = {
            "cell": ("G5", "artifact_semantics_mismatch"),
            "image": ("G6", "projection_mismatch"),
            "owner": ("G3", "object_binding_unresolved"),
        }[fault]
        assert code in evidence["issue_codes"]
        assert code in receipt["acceptance"]["fidelity"]["issue_codes"]
        assert report["overall"] == "degraded"
        if fault == "owner":
            diagnostic = json.loads((root / "diagnostics.json").read_bytes())
            errors = diagnostic["fidelity"]["delivery"]["issues"]
            assert any(
                error["stage"] == "objects"
                and error["code"] == code
                and error["source"].startswith("subresources/table-001.html/")
                and error["source"].endswith("/td[2]/img[1]")
                and error["target"] == child["object_id"]
                for error in errors
            )
    else:
        assert report["overall"] == "complete"


@pytest.mark.parametrize(
    ("field", "fault"),
    [
        ("title", "redirect"),
        ("caption", "absolute"),
        ("table_note", "redirect"),
        ("table_note", "drop"),
    ],
)
def test_f14_standalone_table_verifies_each_displayed_field_against_its_file(
    nature, capsys, monkeypatch, tmp_path, field, fault
):
    from paper_fetch.delivery import manifest_io
    from tests.support.springer_delivery import cell_material, report_for

    save = manifest_io.save_reading_artifacts
    key = "notes" if field == "table_note" else field

    def damaged(stage, **options):
        specs = save(stage, **options)
        path = stage / "objects.json"
        index = json.loads(path.read_bytes())
        table, child, data = index["objects"]
        image = next(
            f["path"]
            for f in index["media_files"]
            if f["media_id"] == child["representations"][0]["media_id"]
        )
        assert not Path(image).is_absolute() and image.endswith("Diagram.png")
        original = table[key][0] if key == "notes" else table[key]
        assert f"]({image})" in original
        if fault == "drop":
            del table[key]
        else:
            wrong = (
                str(tmp_path / image)
                if fault == "absolute"
                else data["supplementary"]["path"]
            )
            assert (tmp_path / wrong).is_file()
            altered = original.replace(image, wrong)
            table[key] = [altered] if key == "notes" else altered
        path.write_text(json.dumps(index))
        return specs

    monkeypatch.setattr(manifest_io, "save_reading_artifacts", damaged)
    receipt = nature("supplementary", materials=cell_material(nature, field=field))
    report = report_for(receipt, capsys)
    root = Path(receipt["manifest_path"]).parent
    visible = json.loads((root / "objects.json").read_bytes())["objects"][0]
    assert "Diagram.png" not in str(visible.get(key)) or fault == "absolute"
    reason = (
        "artifact_semantics_mismatch" if fault == "drop" else "media_evidence_missing"
    )
    assert reason in report["fidelity"]["delivery_issue_codes"]
    assert reason in receipt["acceptance"]["fidelity"]["issue_codes"]
    assert report["overall"] == "degraded"


def test_f14_ordinary_caption_links_do_not_create_missing_media(
    nature, capsys, monkeypatch
):
    from paper_fetch.delivery import manifest_io
    from tests.support._paper_fetch_support import http_response
    from tests.support.springer_delivery import GRID, TABLE_HTML, TABLE_URL, report_for

    control = TABLE_HTML.replace("Table 1", "Extended Data Table 1")
    table = GRID.replace(b"Table 1", b"Extended Data Table 1").replace(
        b"Observations</figcaption>",
        b'Observations <a href="https://example.org/methods">Methods</a></figcaption>',
    )
    nature.http.responses[TABLE_URL] = http_response(TABLE_URL, table, "text/html")
    save = manifest_io.save_reading_artifacts

    def damage_caption(stage, **options):
        specs = save(stage, **options)
        path = stage / "objects.json"
        index = json.loads(path.read_bytes())
        (entry,) = index["objects"]
        assert "[Methods](https://example.org/methods)" in entry["caption"]
        entry["caption"] = entry["caption"].replace("Methods", "Discussion")
        path.write_text(json.dumps(index))
        return specs

    monkeypatch.setattr(manifest_io, "save_reading_artifacts", damage_caption)
    receipt = nature(
        "supplementary",
        materials=f'<div data-test="supp-item" class="c-article-supplementary__item">{control}</div>',
    )
    report = report_for(receipt, capsys)
    assert report["overall"] == "degraded"
    assert report["fidelity"]["delivery_issue_codes"] == ["artifact_semantics_mismatch"]


def test_f17_public_metadata_keeps_the_location_without_private_query_values(
    nature, monkeypatch, capsys, caplog, tmp_path
):
    from html import escape

    from paper_fetch import cli
    from tests.support import springer_delivery as fixture
    from tests.support._paper_fetch_support import http_response

    names = {
        "title": "title",
        "author": "authors",
        "keywords": "keywords",
        "journal_title": "journal",
        "article_type": "article_type",
    }
    addresses = {
        k: f"Study https://example.org/{k}?x=1&token=FAKE_PRIVATE&y=2" for k in names
    }
    endpoint = "https://api.crossref.org/works/" + fixture.DOI.replace("/", "%2F")
    info = {
        "DOI": fixture.DOI,
        "URL": fixture.URL,
        "title": [addresses["title"]],
        "publisher": "Springer Nature",
    }
    nature.http.responses[endpoint] = http_response(
        endpoint, json.dumps({"message": info}).encode(), "application/json"
    )

    def landing(url, body, *args, **kwargs):
        if url == fixture.URL:
            page = body.decode().replace("Station series", escape(addresses["title"]))
            meta = "".join(
                f'<meta name="citation_{k}" content="{escape(v)}">'
                for k, v in addresses.items()
                if k != "title"
            )
            body = page.replace("</head>", meta + "</head>").encode()
        return http_response(url, body, *args, **kwargs)

    monkeypatch.setattr(fixture, "http_response", landing)
    receipt = nature(materials="", extra=("--format", "both", "--save-source-snapshot"))
    assert "FAKE_PRIVATE" not in json.dumps(receipt)
    nature.http.calls.clear()
    status = cli.main(
        [
            "reextract",
            "--manifest",
            receipt["manifest_path"],
            "--output-dir",
            str(tmp_path / "replay"),
        ]
    )
    io = capsys.readouterr()
    assert status == 0 and not nature.http.calls
    assert "FAKE_PRIVATE" not in caplog.text + io.out + io.err
    for row in (receipt, json.loads(io.out)):
        assert fixture.report_for(row, capsys)["overall"] == "complete"
        metadata = json.loads(Path(row["object_index_path"]).read_bytes())["metadata"]
        for key, attr in names.items():
            public = f"Study https://example.org/{key}?x=1&y=2"
            assert metadata[attr] == (
                [public] if attr in {"authors", "keywords"} else public
            )
    assert not any(
        b"FAKE_PRIVATE" in f.read_bytes() for f in tmp_path.rglob("*") if f.is_file()
    )


@pytest.mark.parametrize("change_public_query", [False, True])
def test_f17_reference_edits_preserve_public_fields_and_checked_doi(
    comparison, paper, monkeypatch, tmp_path, caplog, change_public_query
):
    from xml.etree import ElementTree

    public = "https://doi.org/10.1234/example?edition=2&part=7"
    original = (
        "https://doi.org/10.1234/example;jsessionid=FAKE_PRIVATE"
        "?edition=2&amp;token=FAKE_PRIVATE&amp;part=7"
    )
    back = (
        '<back><ref-list><ref id="r1"><label>9</label><mixed-citation>Example J. '
        "<article-title>Study https://example.org/work?token=FAKE_PRIVATE&amp;keep=1</article-title> "
        f'<ext-link ext-link-type="doi" xlink:href="{original}">Official version</ext-link>'
        "</mixed-citation></ref></ref-list></back>"
    )
    build = PlosClient.to_article_model

    def damaged(*args, **kwargs):
        article = build(*args, **kwargs)
        (ref,) = article.references
        assert ref.raw_identifier == public
        ref.raw_identifier = public.replace("part=7", "part=3")
        return article

    if change_public_query:
        monkeypatch.setattr(PlosClient, "to_article_model", damaged)
    receipt = paper(
        "--format", "both", "--include-refs", "all", "--save-source-snapshot", back=back
    )
    assert b"FAKE_PRIVATE" in paper.original
    saved = Path(receipt["source_snapshot_path"]).parent / "primary/article.xml"
    refnode = ElementTree.fromstring(saved.read_bytes()).find(".//ext-link")
    assert refnode.get("{http://www.w3.org/1999/xlink}href") == public
    report = history(receipt)
    paths = {r["kind"]: tmp_path / r["path"] for r in report["output_artifacts"]}
    exported = json.loads(paths["primary_both"].read_bytes())
    (record,) = exported["article"]["references"]
    assert record["raw_identifier"] == (
        public.replace("part=7", "part=3") if change_public_query else public
    )
    assert record["canonical_doi"] == "10.1234/example"
    assert record["rendered_target"] == "https://doi.org/10.1234/example"
    assert record["title"] == "Study https://example.org/work?keep=1"
    assert (
        record["title"] in exported["markdown"]
        and "Official version" in exported["markdown"]
    )
    assert not any(
        b"FAKE_PRIVATE" in p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()
    )
    assert "FAKE_PRIVATE" not in caplog.text
    if change_public_query:
        assert "reference_target_mismatch" in comparison.codes("G4")
    else:
        assert report["acceptance"]["overall"] == "complete"
