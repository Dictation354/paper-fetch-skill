from __future__ import annotations

import re
from unittest import mock
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from paper_fetch.providers.atypon_browser_workflow import (
    extract_atypon_browser_workflow_markdown,
)
from paper_fetch.providers.browser_workflow.assets import (
    _discover_browser_workflow_figure_original_url,
)
from tests.golden_criteria import golden_criteria_asset

ACS_SAMPLE_DOI = "10.1021/acsomega.4c03987"
ACS_SAMPLE_LANDING = f"https://pubs.acs.org/doi/{ACS_SAMPLE_DOI}"
ACS_FORMULA_DOI = "10.1021/acsomega.3c06992"


def test_acs_paired_figure_retains_viewer_only_caption_paragraph(tmp_path):
    from dataclasses import replace

    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import (
        build_article_from_fixture,
        golden_corpus_fixture_for_doi,
    )
    from tests.support.markdown_presentation import visible_markdown

    fixture = golden_corpus_fixture_for_doi(ACS_SAMPLE_DOI)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    figure = source.select_one(".fig-section[data-id]")
    viewer = source.find(class_="fig-modal", attrs={"content-id": figure["data-id"]})
    if viewer is None:
        viewer = source.find(class_="fig-modal", id=figure["data-id"])
    caption = figure.select_one(".graphic-bottom .caption")
    alternate = viewer.select_one(".graphic-bottom .caption")
    assert alternate == caption
    # Insert a paragraph on each side of the caption's repeated source text.
    note = source.new_tag("p")
    note.string = "Panel annotations follow the order of the labeled molecules."
    alternate.append(note)
    first_note = source.new_tag("p")
    first_note.string = "The inset uses the scale of the first panel."
    alternate.insert(0, first_note)
    path = tmp_path / "original.html"
    path.write_text(str(source))
    binding = dict(fixture.baseline_input, path=str(path))
    article = build_article_from_fixture(
        replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
    )
    restored = article_from_payload(article.to_dict())
    original_text = " ".join(caption.stripped_strings)
    sections = [
        s for s in restored.sections if original_text in visible_markdown(s.text)
    ]
    assert len(sections) == 1
    assert note.string in sections[0].text
    output = visible_markdown(
        restored.to_ai_markdown(
            include_refs="all", asset_profile="body", max_tokens="full_text"
        )
    )
    cursor = 0
    for text in (first_note.string, original_text, note.string):
        assert output.count(text) == 1
        cursor = output.index(text, cursor) + len(text)


def test_acs_silverchair_structure_fixture_extracts_complete_current_article() -> None:

    html = golden_criteria_asset(ACS_SAMPLE_DOI, "original.html").read_text(
        encoding="utf-8"
    )
    # The original already contains a loaded nested Figshare article. Verify
    # this positive template separately from the oversized injected viewer.
    soup = BeautifulSoup(html, "lxml")
    viewer = soup.select_one("figshare-widget article")
    assert viewer is not None
    assert "Skip to fig share navigation" in viewer.get_text(" ", strip=True)

    markdown, extraction = extract_atypon_browser_workflow_markdown(
        html,
        ACS_SAMPLE_LANDING,
        "acs",
        metadata={
            "doi": ACS_SAMPLE_DOI,
            "title": (
                "Functionalized Metal-Free Carbon Nanosphere Catalyst for the "
                "Selective C–N Bond Formation under Open-Air Conditions"
            ),
        },
    )
    assets = extraction["extracted_assets"]
    assert len(markdown) > 30_000
    assert "## 1. Introduction" in markdown
    assert "## 5. Conclusions" in markdown
    assert "Open figure viewer" not in markdown
    assert "Close modal" not in markdown
    assert "View Large" not in markdown
    assert "Skip to fig share navigation" not in markdown
    assert len(extraction["references"]) == 45
    assert extraction["references"][0]["year"] == "2018"
    graphic = soup.select_one(".graphical-abstract .fig-graphic img")
    assert [a["url"] for a in assets if a["heading"] == "Visual Abstract"] == [
        graphic.get("data-src") or graphic["src"]
    ]
    assert sum(asset["kind"] == "figure" for asset in assets) == 9
    figures = [asset for asset in assets if asset.get("dom_id", "").startswith("fig")]
    table_graphics = [
        asset for asset in assets if asset.get("dom_id") in {"gr8", "gr9"}
    ]
    assert [a["heading"] for a in table_graphics if a["kind"] == "table"] == [
        "Table 2.",
        "Table 3.",
    ]
    assert all("Expires=" in asset["url"] for asset in table_graphics)
    assert all(not asset.get("full_size_url") for asset in table_graphics)
    assert all(
        urlparse(figure["full_size_url"]).hostname == "acs.silverchair-cdn.com"
        for figure in figures
    )
    assert [
        urlparse(figure["full_size_url"]).path.rsplit("/", 1)[-1] for figure in figures
    ] == [f"ao4c03987_{index:04d}.png" for index in range(1, 9)]
    assert [asset["url"] for asset in assets if asset["kind"] == "supplementary"] == [
        "https://pubs.acs.org/acsodf/article-supplement/358560/pdf/ao4c03987_si_001/"
    ]

    figure_page_fetcher = mock.Mock()
    assert (
        _discover_browser_workflow_figure_original_url(
            figures[0],
            figure_page_fetcher=figure_page_fetcher,
            direct_original_first=True,
        )
        == ""
    )
    figure_page_fetcher.assert_not_called()


def test_acs_silverchair_formula_fixture_preserves_mathml_and_tables() -> None:
    html = golden_criteria_asset(ACS_FORMULA_DOI, "original.html").read_text(
        encoding="utf-8"
    )

    markdown, extraction = extract_atypon_browser_workflow_markdown(
        html,
        f"https://pubs.acs.org/doi/{ACS_FORMULA_DOI}",
        "acs",
        metadata={
            "doi": ACS_FORMULA_DOI,
            "title": (
                "General Equation to Estimate the Physicochemical Properties "
                "of Aliphatic Amines"
            ),
        },
    )

    assert len(markdown) > 45_000
    assert markdown.count("$$") == 42
    assert r"S_{\mathrm{CNE}}" in markdown
    first_table = BeautifulSoup(html, "lxml").select_one(".table-overflow table")
    expected_headers = [
        cell.get_text(" ", strip=True)
        for cell in first_table.select("thead tr:first-child th")
    ]
    output_table = BeautifulSoup(markdown, "lxml").table
    assert (
        [
            c.get_text(" ", strip=True)
            for c in output_table.select("thead tr:first-child th")
        ][:2]
        == expected_headers[:2]
        == ["n", "PEI"]
    )
    assert "## 3. Conclusions" in markdown
    assert len(extraction["references"]) == 20
    assert extraction["references"][0]["year"] == "2015"


def _assert_article_owners(page, article):
    from tests.support.verification.source_coverage import _inspect

    paths = {id(node): path for path, _, node in _inspect(page, "html")}
    affiliations = {a.affiliation_id: a.text for a in article.metadata.affiliations}
    cards = page.select(".widget-ArticleTopInfo .info-card-author")
    for card, person in zip(cards, article.metadata.author_records, strict=True):
        name = card.select_one(".info-card-name")
        assert person.display_name == " ".join(
            name.find(string=True, recursive=False).split()
        )
        native = card.select(".aff")
        assert person.affiliation_ids == [paths[id(n)] for n in native]
        assert [affiliations[key] for key in person.affiliation_ids] == [
            n.get_text(" ", strip=True) for n in native
        ]
        assert bool(person.corresponding) == bool(name.select_one(".xref-corresp"))

    objects = article.object_registry.objects.values()
    (attachment,) = (o for o in objects if o.kind == "attachment")
    (widget,) = page.select(".widget-ArticleDataSupplements .dataSuppLink a[href]")
    mentions = page.select("a.supplementary-material-link")
    assert mentions and all(n["href"] == widget["href"] for n in mentions)
    assert [(o.source.node_path, o.role) for o in attachment.origins] == [
        (paths[id(widget)], "definition"),
        *((paths[id(n)], "reference") for n in mentions),
    ]
    tables = [o for o in objects if o.kind == "table"]
    for wrapper, table in zip(
        page.select(".article-body .table-wrap"), tables, strict=True
    ):
        assert (
            wrapper.select_one(".table-wrap-title .label").get_text(strip=True)
            == table.label
        )
        originals = wrapper.select(".table-overflow > table")
        viewers = wrapper.select(".table-modal > table")
        assert len(originals) == len(viewers)
        assert [part.source.node_path for part in table.parts] == [
            paths[id(n)] for n in originals
        ]
        assert [o.source.node_path for o in table.origins if o.role == "reference"] == [
            paths[id(n)] for n in viewers
        ]
        assert [o.source.node_path for o in table.origins if o.role == "note"] == [
            paths[id(n)] for n in wrapper.select(".table-wrap-foot")
        ]


def test_acs_archived_source_positions_notes_and_bibliography(subtests):
    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import iter_golden_corpus_fixtures
    from tests.support.markdown_presentation import visible_markdown
    from tests.support.replay import (
        build_article_from_fixture,
        persisted_fixture_markdown,
    )
    from tests.support.scientific_content import scientific_text_key

    for fixture in iter_golden_corpus_fixtures():
        if fixture.provider != "acs" or fixture.route_kind == "pdf_fallback":
            continue
        with subtests.test(doi=fixture.doi):
            soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
            article = build_article_from_fixture(fixture)
            restored = article_from_payload(article.to_dict())
            assert restored is not None
            _assert_article_owners(soup, restored)
            output = persisted_fixture_markdown(fixture, restored)
            assert output == persisted_fixture_markdown(fixture, article)
            body = soup.select_one(".article-body")
            for viewer in body.select("figshare-widget"):
                viewer.decompose()
            source_headings = [
                h
                for h in body.select("h2,h3,h4,h5,h6")
                if "backreferences-title" not in h.get("class", ())
            ]
            assert [
                "".join(visible_markdown("## " + s.heading).split())
                for s in restored.sections
                if s.heading
            ] == [
                "".join(h.stripped_strings).replace(" ", "").replace("\n", "")
                for h in source_headings
            ]
            assert all(s.source_selector for s in restored.sections)
            assert [s.heading for s in restored.sections if s.kind == "abstract"] == [
                "Abstract",
                "Visual Abstract",
            ]
            assert len(restored.references) == len(body.select(".ref-list .ref"))
            front = " ".join(
                s.text for s in restored.sections if s.kind == "front_matter"
            )
            notes = soup.select(
                ".widget-ArticleTopInfo .wi-footnotes .article-footnote"
            )
            for note in notes:
                for string in note.stripped_strings:
                    key = scientific_text_key(string)
                    if key:
                        assert key in scientific_text_key(front)
                for email in note.select('a[href^="mailto:"]'):
                    assert email["href"] in output
            for subject in body.select(
                ".content-metadata-taxonomies .article-metadata > a[href]"
            ):
                assert subject.get_text(" ", strip=True) in front
            for label in (
                "Open figure viewer",
                "Close modal",
                "View Large",
                "Download to Slide",
                "Skip to fig share navigation",
            ):
                assert label not in output
            original_labels = [
                label.get_text(strip=True)
                for label in body.select(".formula-wrap > .label")
            ]
            assert re.findall(r"(?m)^\$\$\n\n(\(\d+\))$", output) == original_labels
            for ref, original in zip(
                restored.references, body.select(".ref-list .ref"), strict=True
            ):
                for link in original.select(".pub-id-doi a[href]"):
                    assert link["href"] in ref.raw
                assert all(
                    value not in ref.raw
                    for value in ("Google Scholar", "OpenURL", "Search ADS")
                )


def _assert_acs_table_citation_groups(page, article, record, body, url, aliases):
    from paper_fetch.models.segments import Link, Text, walk_content
    from tests.support.markdown_presentation import visible_markdown

    source = page.select_one("#tbl8").parent
    primary, viewer = source.select("table")
    original = primary.select("th, td")
    mirror = viewer.select("th, td")
    (part,) = article.object_registry.objects[record["object_id"]].parts
    cells = [c for group in part.groups for row in group.rows for c in row]
    assert len(part.grid) == len(primary.select("tr")) == 17
    assert len(cells) == len(original) == len(mirror) == 163
    spans = [s for s in record["occurrences"] if s["role"] != "cross_reference"]
    assert [s["role"] for s in spans] == [
        "caption",
        "description",
        "table_body",
        "note",
    ]
    grid, notes = [body[s["start_byte"] : s["end_byte"]].decode() for s in spans[2:]]
    assert body.count(grid.encode()) == 1
    saved = BeautifulSoup(grid, "lxml").select("th, td")
    group_count = 0
    for main, alternate, cell, delivered in zip(
        original, mirror, cells, saved, strict=True
    ):
        links = main.select("a.xref-bibr[ref-data-modal-source-id]")
        if len(links) < 2:
            continue
        group_count += 1
        targets = [n["ref-data-modal-source-id"] for n in links]
        labels = [n.get_text(strip=True) for n in links]
        assert [n["rid"] for n in alternate.select("xref")] == targets
        assert alternate.get_text().strip() == ", ".join(labels)
        expected = "(" + ", ".join(labels) + ")"
        assert main.get_text().strip() == delivered.get_text() == expected
        content = list(walk_content(cell.content))
        assert "".join(t.value for t in content if isinstance(t, Text)) == expected
        actual = [t for t in content if isinstance(t, Link)]
        assert [link.target_ids for link in actual] == [(rid,) for rid in targets]
        destinations = [f"{url}#{aliases[rid]}" for rid in targets]
        assert [link.destination for link in actual] == destinations
        assert [link["href"] for link in delivered.select("a")] == destinations
    assert group_count == 8
    note_nodes = source.select(".table-wrap-foot > .fn")
    assert len(note_nodes) == 5
    assert "".join(visible_markdown(notes).split()) == "".join(
        "".join(node.get_text().split()) for node in note_nodes
    )
    assert f"{url}#{aliases['ref55']}" in notes


def _assert_acs_printed_ranges_and_popup_targets(page, article, body, url, aliases):
    from paper_fetch.models.segments import Link, inline_text, walk_content

    # The publisher's ranges and popup IDs disagree within one paragraph.
    # Preserve both without inferring an ID from a printed endpoint.
    labels = {
        node.select_one(".mixed-citation")["id"]: node.select_one(".label")
        .get_text(strip=True)
        .strip("().")
        for node in page.select(".ref-list .ref")
    }
    expected = []
    for anchor in page.select(".article-body p a.xref-bibr[ref-data-modal-source-id]"):
        ids = tuple(anchor["ref-data-modal-source-id"].split())
        label = anchor.get_text(strip=True)
        targets = {labels[aliases[rid]] for rid in ids}
        if not set(re.findall(r"\d+", label)) <= targets:
            expected.append((label, ids))
    assert expected == [
        ("49−51", ("ref49", "ref50", "ref91", "ref92")),
        ("90−92", ("ref90",)),
        ("67−69", ("ref67", "ref68", "ref72", "ref81", "ref82")),
        ("71−73", ("ref71",)),
        ("80−82", ("ref80",)),
    ]
    ranges = dict(expected)
    links = [
        link
        for section in article.sections
        for link in walk_content(section.segments)
        if isinstance(link, Link) and inline_text(link.children) in ranges
    ]
    without_references = article.to_ai_markdown(
        include_refs="none", max_tokens="full_text"
    )
    for link, (label, ids) in zip(links, expected, strict=True):
        assert inline_text(link.children) == label and link.target_ids == ids
        target = f"{url}#{aliases[ids[0]]}" if len(ids) == 1 else ""
        assert link.destination == target
        printed = f"[{label}]({target})" if target else label
        assert body.count(printed.encode()) == without_references.count(printed) == 1


def _assert_acs_degree_exponents(page, article, sections, body):
    from paper_fetch.models.segments import MathInline, walk_content
    from tests.support.verification.source_coverage import _inspect

    source = page.select_one("#jumplink-eq35")
    bases = [
        power.get_text(strip=True)
        for power in source.select("math msup")
        if power.find_all(recursive=False)[1].get_text(strip=True) == "°"
    ]
    assert bases == ["H°", "H°"]
    path = next(path for path, _, node in _inspect(page, "html") if node is source)
    ((owner, formula),) = [
        (s.section_id, t)
        for s in article.sections
        for t in walk_content(s.segments)
        if isinstance(t, MathInline) and t.source.node_path == path
    ]
    assert formula.display and formula.latex.count(r"H^{\circ}") == len(bases)
    assert formula.latex.count(r"\circ") == len(bases)
    label = source.find_next_sibling(class_="label").get_text(strip=True)
    assert label == "(35)"
    section = next(s for s in sections if s["section_id"] == owner)
    expected = f"$$\n{formula.latex}\n$$\n\n{label}".encode()
    assert expected in body[section["start_byte"] : section["end_byte"]]
    assert body.count(expected) == 1


def _read_acs_archive(doi, tmp_path):
    import hashlib
    import json

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.providers.acs import AcsClient
    from paper_fetch.providers.browser_runtime.types import BrowserFetchedHtml
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.source_snapshot import SourceSnapshotBundle
    from tests.support._browser_workflow_deps import (
        browser_runtime_config,
        browser_workflow_deps,
    )
    from tests.support._paper_fetch_support import FixtureHtmlTransport
    from tests.support.replay import freeze_reading_artifacts
    from tests.support.verification.source_audit import audit_source

    manifest = golden_criteria_asset(doi, "acquisition/provenance.json")
    (capture,) = json.loads(manifest.read_bytes())["records"]
    raw = golden_criteria_asset(doi, capture["body_file"]).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == capture["sha256"]
    page = BeautifulSoup(raw.decode(), "lxml")
    assert page.select_one("meta[name=citation_doi]")["content"] == doi
    url = capture["final_url"]
    browser = BrowserFetchedHtml(
        capture["requested_url"], url, raw.decode(), None, {}, None, "", {}
    )
    deps = browser_workflow_deps(
        load_runtime_config=mock.Mock(
            return_value=browser_runtime_config(str(tmp_path), "acs", doi)
        ),
        ensure_runtime_ready=mock.Mock(),
        fetch_html_with_browser=mock.Mock(return_value=browser),
        fetch_pdf_with_browser=mock.Mock(
            side_effect=AssertionError("Unexpected PDF fallback")
        ),
    )
    metadata = {"doi": doi}
    with RuntimeContext(
        env={}, transport=FixtureHtmlTransport({}), asset_profile="none"
    ) as ctx:
        client = AcsClient(ctx.transport, ctx.env, deps=deps)
        result = client.fetch_result(
            doi, metadata, tmp_path, asset_profile="none", context=ctx
        )
        deps.fetch_html_with_browser.assert_called_once()
        bundle = SourceSnapshotBundle.capture("acs", doi, metadata, result.content)
        assert bundle.primary == raw
        replay = extract_source_payload(client, bundle, ctx)
        restored = client.to_article_model(metadata, replay, context=ctx)
    article = article_from_payload(json.loads(result.article.to_json()))
    assert restored.sections == article.sections
    assert restored.references == article.references
    assert restored.object_registry == article.object_registry
    assert not audit_source(result.content, article)["checks"]["issues"]
    _assert_article_owners(page, article)
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "all", root=tmp_path, operation="index"
    )
    assert not checks.publication.issues and not checks.issues
    body = files["body.md"]
    objects = json.loads(files["objects.json"])["objects"]
    sections = json.loads(files["sections.json"])["sections"]
    return page, url, article, body, objects, sections


def test_acs_grouped_table_citations_and_degree_exponents_survive_delivery(tmp_path):
    page, url, article, body, objects, sections = _read_acs_archive(
        "10.1021/acsomega.2c06856", tmp_path
    )
    (record,) = [
        o for o in objects if o["kind"] == "table" and o["label"] == "Table 8."
    ]
    aliases = {
        node.find_parent(attrs={"data-content-id": True})["data-content-id"]: node["id"]
        for node in page.select(".ref-list .mixed-citation[id]")
    }
    _assert_acs_table_citation_groups(page, article, record, body, url, aliases)
    _assert_acs_printed_ranges_and_popup_targets(page, article, body, url, aliases)
    _assert_acs_degree_exponents(page, article, sections, body)


def test_acs_equal_contribution_by_note_and_distinct_grids_in_one_table(tmp_path):
    from tests.support.markdown_presentation import visible_markdown

    page, _, article, body, objects, sections = _read_acs_archive(
        "10.1021/acscentsci.1c00546", tmp_path
    )
    note = page.select_one(".wi-footnotes #notes2")
    source_text = note.p.get_text(" ", strip=True)
    text = " ".join(source_text.split())
    assert text == "A.P.S., A.A., and S.G. contributed equally."
    names = page.select(".widget-ArticleTopInfo .info-card-name")
    contributors = [
        i
        for i, name in enumerate(names)
        if name.find(class_="xref-author-notes", attrs={"reveal-id": note["id"]})
    ]
    assert contributors == [0, 1, 2] and len(names) == 6
    authors = article.metadata.author_records
    (record,) = article.metadata.contributions
    assert record.role == "equal_contribution" and record.source_text == source_text
    assert record.author_ids == [authors[i].author_id for i in contributors]
    assert all(
        a.equal_contribution is (True if i in contributors else None)
        and a.contribution_ids == ([record.record_id] if i in contributors else [])
        for i, a in enumerate(authors)
    )
    assert all(n.source_text != source_text for n in article.metadata.author_notes)
    assert body.count(text.encode()) == 1
    assert any(
        s["kind"] == "front_matter"
        and text in visible_markdown(body[s["start_byte"] : s["end_byte"]].decode())
        for s in sections
    )
    (table,) = [item for item in objects if item["kind"] == "table"]
    source = page.select(".table-wrap .table-overflow > table")
    parts = article.object_registry.objects[table["object_id"]].parts
    grids = [s for s in table["occurrences"] if s["role"] == "table_body"]
    assert len(grids) == len(source) == 2
    for part, native, span in zip(parts, source, grids, strict=True):
        assert span["part_id"] == part.part_id
        saved = BeautifulSoup(
            body[span["start_byte"] : span["end_byte"]].decode(), "lxml"
        )
        assert (
            len(saved.select("tr")) == len(part.grid) == len(native.select("tr")) == 7
        )
        for cell, rendered in zip(
            native.select("th,td"), saved.select("th,td"), strict=True
        ):
            assert (
                cell.get_text(strip=True).split()
                == rendered.get_text(strip=True).split()
            )
