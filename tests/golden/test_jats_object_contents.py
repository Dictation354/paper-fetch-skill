"""Round-trip original PLOS object citations and same-article JATS object variants."""

import xml.etree.ElementTree as ET
from dataclasses import replace

import pytest
from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from paper_fetch.models.codec import article_from_payload
from paper_fetch.xml_security import parse_xml
from tests.golden_corpus import (
    build_article_from_fixture,
    golden_corpus_fixture_for_doi,
)


@pytest.mark.parametrize(
    ("doi", "works"),
    [
        ("10.5194/hess-28-1-2024", [(1, "1958–2015", "2018")]),
        (
            "10.5194/amt-17-1-2024",
            [
                (8, "1 July 2023", "2016"),
                (12, "28 November 2023", None),
                (15, "1999–2049", "2020"),
            ],
        ),
        (
            "10.5194/gmd-17-1-2024",
            [
                (84, "2011a.", "2011"),
                (85, "2011b.", "2011"),
                (127, "September 2020", "2020"),
                (130, "2019 World Population Prospects", None),
            ],
        ),
        ("10.1371/journal.pcbi.1003118", [(4, "Stein C (2001)", "2001")]),
        ("10.1371/journal.pone.0218513", [(8, "(QIA33).2002", "2002")]),
        (
            "10.1371/journal.pone.0263725",
            [
                (23, "2010–2019", "2021"),
                (39, "2013: Springer", "2013"),
            ],
        ),
        ("10.3389/fmars.2023.1101972", [(44, "August 1, 2022", None)]),
    ],
)
def test_printed_years_are_owned_by_the_work(doi, works):
    fixture = golden_corpus_fixture_for_doi(doi)
    root = parse_xml(fixture.raw_path.read_bytes(), allow_external_doctype=True)
    entries = root.findall(".//ref-list/ref")
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    assert len(entries) == len(article.references)
    for ordinal, detail, expected in works:
        source = " ".join("".join(entries[ordinal - 1].itertext()).split())
        reference = article.references[ordinal - 1]
        assert detail in source and detail in " ".join(reference.raw.split())
        assert reference.year == expected
        if expected:
            assert expected in source and expected in reference.raw


@pytest.mark.parametrize(
    ("doi", "journal", "count"),
    [
        ("10.1371/journal.pcbi.1003118", "ploscompbiol", 1),
        ("10.1371/journal.pbio.0040298", "plosbiology", 1),
        ("10.1371/journal.pone.0304873", "plosone", 34),
    ],
)
def test_original_plos_object_citations_keep_their_source_targets(doi, journal, count):
    fixture = golden_corpus_fixture_for_doi(doi)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "xml")
    expected = []
    base = f"https://journals.plos.org/{journal}/article?id={doi}#"
    for node in source.select(
        'fig xref[ref-type="bibr"], table-wrap xref[ref-type="bibr"]'
    ):
        rid = node["rid"]
        assert source.find("ref", id=rid) is not None
        expected.append((base + rid, node.get_text(strip=True)))
    assert len(expected) == count
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    parser = MarkdownIt("commonmark", {"html": True}).enable("table")
    for refs in ("none", "top1", "all"):
        markdown = article.to_ai_markdown(
            include_refs=refs, asset_profile="body", max_tokens="full_text"
        )
        doc = BeautifulSoup(parser.render(markdown), "lxml")
        actual = [
            (a["href"], a.get_text(strip=True))
            for a in doc.select("a[href]")
            if a["href"].startswith(base)
        ]
        assert actual == expected


@pytest.mark.parametrize(
    "doi",
    [
        "10.5194/hess-28-1-2024",
        "10.1371/journal.pcbi.1003118",
        "10.3389/fmars.2023.1101972",
    ],
)
def test_jats_same_article_objects_interleave_owned_text_and_panels(doi, tmp_path):
    fixture = golden_corpus_fixture_for_doi(doi)
    root = parse_xml(
        fixture.raw_path.read_bytes(), source=doi, allow_external_doctype=True
    )
    fig = root.find(".//body//fig")
    table = root.find(".//body//table-wrap")
    image_base = "https://example.org"
    extension = "png"
    if fixture.provider == "frontiers":
        image_base = "https://www.frontiersin.org/files/Articles/1101972/xml-images"
        extension = "webp"
    equation_url = f"{image_base}/equation.{extension}"
    panel_url = f"{image_base}/panel-two.{extension}"
    for owner in (fig, table):
        caption = owner.find("caption")
        caption_index = list(owner).index(caption)
        secondary = ET.fromstring(
            '<caption xml:lang="fr"><p>Légende traduite.</p></caption>'
        )
        owner.insert(caption_index + 1, secondary)
        prefix = ET.fromstring(
            f'<p>Object annotation <inline-formula><inline-graphic href="{equation_url}"/></inline-formula> at this position.</p>'
        )
        owner.insert(caption_index + 2, prefix)
        ET.SubElement(owner, "long-desc").text = "Object description."
        ET.SubElement(owner, "attrib").text = "Source attribution."
    fig.insert(
        list(fig).index(fig.find("long-desc")),
        ET.fromstring(
            f'<alternatives><graphic id="second-panel" href="{panel_url}"/>'
            '<graphic href="https://example.org/panel-two.tiff"/></alternatives>'
        ),
    )
    table.insert(
        list(table).index(table.find("long-desc")),
        ET.fromstring("<table><tr><td>Second grid value</td></tr></table>"),
    )
    path = tmp_path / "variant.xml"
    path.write_bytes(ET.tostring(root))
    binding = dict(
        fixture.baseline_input,
        path=str(path),
        source_url=fixture.source_url,
        route_kind="xml",
    )
    variant = replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
    article = article_from_payload(build_article_from_fixture(variant).to_dict())
    panels = [
        a
        for a in article.assets
        if a.kind == "figure" and a.anchor_key in {fig.get("id"), "second-panel"}
    ]
    assert len(panels) == 2 and panels[0].anchor_key != panels[1].anchor_key
    assert (panels[0].url or panels[0].original_url) != equation_url
    assert (panels[1].url or panels[1].original_url) == panel_url
    assert any(
        a.kind == "formula" and (a.url or a.original_url) == equation_url
        for a in article.assets
    )
    for assets in ("body", "all"):
        markdown = article.to_ai_markdown(
            asset_profile=assets, include_refs="none", max_tokens="full_text"
        )
        for owner, content in (
            (fig, panel_url),
            (table, "Second grid value"),
        ):
            label = " ".join(owner.findtext("label").split())
            expected = [
                label,
                "Légende traduite.",
                "Object annotation",
                equation_url,
                "at this position.",
                content,
                "Object description.",
                "Source attribution.",
            ]
            start = markdown.rindex("Légende traduite.", 0, markdown.index(content))
            section = next(s for s in article.sections if content in s.text)
            assert section.kind == "body"
            cursor = markdown.rindex(label, 0, start)
            for item in expected:
                cursor = markdown.index(item, cursor) + len(item)
        assert all(
            markdown.count(text) == 2
            for text in (
                "Légende traduite.",
                "Object annotation",
                "Source attribution.",
            )
        )
        assert markdown.count(panel_url) == 1
        assert "https://example.org/panel-two.tiff" not in markdown


@pytest.mark.parametrize(
    ("doi", "path", "block_tag"),
    [
        ("10.1371/journal.pcbi.1003118", ".//body//disp-quote", "blockquote"),
        ("10.1371/journal.pone.0304873", ".//body//list-item", "li"),
    ],
)
def test_jats_mixed_content_around_original_paragraphs(doi, path, block_tag, tmp_path):
    fixture = golden_corpus_fixture_for_doi(doi)
    root = parse_xml(
        fixture.raw_path.read_bytes(), source=doi, allow_external_doctype=True
    )
    contexts = []
    for name, node in (
        ("summary", root.find(".//article-meta/abstract")),
        ("note", root.find(".//article-meta/author-notes/fn")),
        ("body", root.find(path)),
    ):
        paragraph = node.find("p")
        first_words = "".join(paragraph.itertext()).split()
        prefix, suffix = f"Original {name} preface.", f"Original {name} conclusion."
        node.text = prefix
        wrapper = ET.Element("statement")
        node.insert(list(node).index(paragraph), wrapper)
        node.remove(paragraph)
        wrapper.append(paragraph)
        wrapper.tail = suffix
        contexts.append((prefix, " ".join(first_words[:6]), suffix))

    variant = tmp_path / "variant.xml"
    variant.write_bytes(ET.tostring(root))
    binding = dict(
        fixture.baseline_input,
        path=str(variant),
        source_url=fixture.source_url,
        route_kind="xml",
    )
    article = article_from_payload(
        build_article_from_fixture(
            replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
        ).to_dict()
    )
    doc = BeautifulSoup(
        MarkdownIt("commonmark", {"html": True}).render(
            article.to_ai_markdown(
                include_refs="none", asset_profile="all", max_tokens="full_text"
            )
        ),
        "lxml",
    )
    for kind, expected in zip(
        ("abstract", "back_matter", "body"), contexts, strict=True
    ):
        section = next(s for s in article.sections if expected[0] in s.text)
        assert section.kind == kind
        owner = next(t for t in doc.strings if expected[0] in t)
        scope = owner.find_parent(block_tag) if kind == "body" else doc
        rendered = " ".join(scope.get_text(" ", strip=True).split())
        cursor = 0
        for text in expected:
            cursor = rendered.index(text, cursor) + len(text)
        for text in (expected[0], expected[-1]):
            assert doc.get_text().count(text) == 1


@pytest.mark.parametrize(
    "doi,list_path",
    [
        ("10.1371/journal.pone.0015338", ".//body//sec/list"),
        ("10.1371/journal.pone.0126635", ".//body//p/list"),
    ],
)
def test_jats_list_keeps_wrapped_items_and_explicit_source_labels(
    doi, list_path, tmp_path
):
    fixture = golden_corpus_fixture_for_doi(doi)
    root = parse_xml(
        fixture.raw_path.read_bytes(), source=doi, allow_external_doctype=True
    )
    listing = root.find(list_path)
    items = listing.findall("list-item")
    originals = [next(item.iter("p")) for item in items]
    markers = [p.findtext("bold").strip() for p in originals]
    title = ET.Element("title")
    title.text = "Source list annotation."
    listing.insert(0, title)
    wrapped = ET.Element("wrapper")
    listing.insert(1, wrapped)
    for position, item in enumerate(items):
        listing.remove(item)
        wrapped.append(item)
        label = ET.Element("label")
        label.text = str(position + 4) + ")"
        item.insert(0, label)
    path = tmp_path / "list.xml"
    path.write_bytes(ET.tostring(root))
    binding = dict(
        fixture.baseline_input,
        path=str(path),
        source_url=fixture.source_url,
        route_kind="xml",
    )
    article = article_from_payload(
        build_article_from_fixture(
            replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
        ).to_dict()
    )
    doc = BeautifulSoup(
        MarkdownIt("commonmark", {"html": True}).render(
            article.to_ai_markdown(
                include_refs="none", asset_profile="all", max_tokens="full_text"
            )
        ),
        "lxml",
    )
    visible = " ".join(doc.get_text(" ", strip=True).split())
    assert visible.count(title.text) == 1
    assert any(
        title.text in section.text and section.kind == "body"
        for section in article.sections
    )
    if listing.get("list-type") == "order":
        # CommonMark consumes the numeric marker and exposes the start on ol.
        from paper_fetch.models.segments import ListBlock

        titles = doc.find(string=title.text)
        ordered = titles.find_next("ol")
        assert ordered["start"] == "4"
        assert [
            li.strong.get_text(strip=True)
            for li in ordered.find_all("li", recursive=False)
        ] == markers
        block = next(
            block
            for section in article.sections
            if title.text in section.text
            for block in section.segments
            if isinstance(block, ListBlock)
        )
        assert block.explicit_markers == tuple(i.findtext("label") for i in items)
        return
    offset = visible.index(title.text)
    for position, marker in enumerate(markers):
        offset = visible.index(str(position + 4) + ")", offset)
        offset = visible.index(marker, offset) + len(marker)


@pytest.mark.parametrize(
    "doi",
    [
        "10.1371/journal.pcbi.1003118",
        "10.3389/fmars.2023.1101972",
        "10.5194/hess-28-1-2024",
    ],
)
def test_jats_reference_note_surrounding_text_wrapped_paragraphs_and_links(
    doi, tmp_path
):
    fixture = golden_corpus_fixture_for_doi(doi)
    root = parse_xml(
        fixture.raw_path.read_bytes(), source=doi, allow_external_doctype=True
    )
    references = root.findall("./back/ref-list/ref")
    assert len(references) > 1 and references[0].find("note") is None
    note = ET.fromstring(
        '<note>Before the correction. <ext-link href="https://example.org/proof">Source proof</ext-link>.'
        "<p>Repeated observation.</p><wrapper>Between the observations."
        '<p>Repeated observation.</p>Final <ext-link href="https://example.org/record">record</ext-link>.'
        "</wrapper> End of the note.</note>"
    )
    references[0].append(note)
    path = tmp_path / "reference-note.xml"
    path.write_bytes(ET.tostring(root))
    binding = dict(
        fixture.baseline_input,
        path=str(path),
        source_url=fixture.source_url,
        route_kind="xml",
    )
    article = article_from_payload(
        build_article_from_fixture(
            replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
        ).to_dict()
    )
    assert len(article.references) == len(references)
    raw = article.references[0].raw
    assert raw.endswith(
        "Before the correction. [Source proof](https://example.org/proof).\n\n"
        "Repeated observation.\n\nBetween the observations.\n\nRepeated observation.\n\n"
        "Final [record](https://example.org/record). End of the note."
    )
    assert all("Source proof" not in ref.raw for ref in article.references[1:])
    parser = MarkdownIt("commonmark", {"html": True})
    expected = " ".join(note.itertext()).replace(" .", ".").split()
    for mode in ("none", "top1", "all"):
        doc = BeautifulSoup(
            parser.render(
                article.to_ai_markdown(
                    asset_profile="none", include_refs=mode, max_tokens="full_text"
                )
            ),
            "lxml",
        )
        text = " ".join(doc.get_text(" ", strip=True).replace(" .", ".").split())
        assert text.count(" ".join(expected)) == int(mode != "none")
        assert text.count("Repeated observation.") == 2 * int(mode != "none")
        for link in note.iter("ext-link"):
            found = doc.find_all("a", href=link.get("href"))
            assert [a.get_text(strip=True) for a in found] == (
                [link.text] if mode != "none" else []
            )


@pytest.mark.parametrize(
    "doi",
    [
        "10.1371/journal.pbio.0040298",
        "10.1371/journal.pcbi.1003118",
        "10.1371/journal.pone.0015338",
        "10.1371/journal.pone.0026949",
        "10.1371/journal.pone.0218513",
        "10.1371/journal.pone.0263725",
        "10.1371/journal.pone.0304873",
    ],
)
def test_source_object_doi_stays_on_its_own_label(doi):
    fixture = golden_corpus_fixture_for_doi(doi)
    root = parse_xml(
        fixture.raw_path.read_bytes(), source=doi, allow_external_doctype=True
    )
    expected = [
        (owner.findtext("label").strip(), "https://doi.org/" + identifier.text.strip())
        for owner in root.find("body").iter()
        if owner.tag in {"fig", "table-wrap"}
        for identifier in owner.findall("object-id[@pub-id-type='doi']")
    ]
    assert expected
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    parser = MarkdownIt("commonmark", {"html": True}).enable("table")
    targets = {url for _, url in expected}
    output = article.to_ai_markdown(
        asset_profile="body", include_refs="none", max_tokens="full_text"
    )
    doc = BeautifulSoup(parser.render(output), "lxml")
    assert [
        (link.get_text(strip=True), link["href"])
        for link in doc.select("a[href]")
        if link["href"] in targets
    ] == expected


@pytest.mark.parametrize(
    "doi", ["10.1371/journal.pbio.0040298", "10.3389/fmars.2023.1101972"]
)
@pytest.mark.parametrize("shared", [True, False])
def test_jats_attachment_and_body_duplicate_diagnostics(doi, shared, tmp_path):
    """Two original object anchors, with controlled shared or distinct XML targets."""
    import json
    from hashlib import sha256

    from paper_fetch.delivery.receipts import save_reading_artifacts
    from paper_fetch.models.codec import envelope_from_payload
    from paper_fetch.models.schema import SupplementaryResult
    from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance
    from tests.support._paper_fetch_support import build_envelope
    from tests.support.acquired_publisher_inputs import _record
    from tests.support.replay import replay_with_content
    from tests.support.wiley_page_assets import png_bytes

    fixture = golden_corpus_fixture_for_doi(doi)
    root = parse_xml(
        fixture.raw_path.read_bytes(), source=doi, allow_external_doctype=True
    )
    figure = root.find(".//fig")
    supplement = root.find(".//supplementary-material")
    anchors = [node.attrib["id"] for node in (figure, supplement)]
    href = "{http://www.w3.org/1999/xlink}href"
    graphic = figure.find(".//graphic")
    assert graphic.get(href) and graphic.get(href) != supplement.get(href)
    if fixture.provider == "frontiers":
        capture = next(
            t
            for t in fixture.sample["asset_collection"]["targets"]
            if t["asset"]["anchor_key"] == anchors[0]
        )
        url = capture["download_url"]
        record, data = _record(doi, capture["record"])
        assert sha256(data).hexdigest() == record["sha256"]
        media_type = "webp"
    else:
        # PLOS has the original XML but no captured picture for this object.
        url = "https://journal.test/body.png"
        graphic.set(href, url)
        data = png_bytes()
        media_type = "png"
    extra = url if shared else "https://journal.test/extra." + media_type
    supplement.set(href, extra)
    supplement.set("mimetype", "image/" + media_type)
    source = tmp_path / "variant.xml"
    source.write_bytes(ET.tostring(root))
    binding = dict(
        fixture.baseline_input,
        path=str(source),
        source_url=fixture.source_url,
        route_kind="xml",
    )
    variant = replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
    downloads = []

    def download(client, metadata, payload):
        assert payload.content.body == source.read_bytes()
        for anchor, target in zip(anchors, (url, extra), strict=True):
            asset = next(
                r for r in payload.content.extracted_assets if r["anchor_key"] == anchor
            )
            assert asset["url"] == target
            path = tmp_path / (anchor + "." + media_type)
            path.write_bytes(data)
            downloads.append(
                dict(
                    asset,
                    download_url=target,
                    source_url=target,
                    path=str(path),
                    content_type="image/" + media_type,
                    downloaded_bytes=len(data),
                    sha256=sha256(data).hexdigest(),
                )
            )
        return downloads

    _, article = replay_with_content(variant, asset_profile="all", download=download)
    env = build_envelope(article)
    env.supplementary = SupplementaryResult(
        operation="download",
        discovery_complete=True,
        identity_verified=True,
        assets=[downloads[1]],
    )
    env = envelope_from_payload(env.to_dict())
    report = evaluate_fetch_acceptance(env, asset_profile="all")
    assert report.supplementary_goal_satisfied("download") is shared
    assert report.asset.supplementary.placeholder_suspected == int(not shared)
    save_reading_artifacts(
        tmp_path, envelope=env, asset_profile="all", output_dir=tmp_path
    )
    index = json.loads((tmp_path / "objects.json").read_bytes())
    media = {m["media_id"]: m for m in index["media_files"]}
    bound = {
        obj["source_anchor"]: (obj, rep)
        for obj in index["objects"]
        for rep in obj["representations"]
        if rep.get("media_id")
    }
    assert set(bound) == set(anchors)
    for anchor, asset in zip(anchors, downloads, strict=True):
        obj, rep = bound[anchor]
        assert obj["object_id"] == asset["object_id"]
        assert rep["binding_status"] == "verified"
        assert media[rep["media_id"]]["sha256"] == sha256(data).hexdigest()
        assert ("duplicate_sha256" in rep["suspected_reasons"]) is not shared
