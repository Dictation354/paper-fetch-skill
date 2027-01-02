from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from paper_fetch.models.codec import article_from_payload
from paper_fetch.models.schema import SupplementaryResult
from paper_fetch.models.segments import Link, MathInline, walk_content
from paper_fetch.providers import _iop_html
from paper_fetch.providers.browser_runtime.types import BrowserFetchedHtml
from paper_fetch.providers.iop import IopClient
from paper_fetch.runtime import RuntimeContext
from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.support._browser_workflow_deps import (
    browser_runtime_config,
    browser_workflow_deps,
)
from tests.support.acquired_publisher_inputs import capture_records, captured_body
from tests.support.iop_provider import _FakeIopSupplementaryIndexFetcher
from tests.support.markdown_presentation import visible_markdown
from tests.support.replay import (
    build_article_from_fixture,
    freeze_reading_artifacts,
    persisted_fixture_markdown,
)
from tests.support.silverchair import build_html_payload, html_inventory
from tests.support.verification.source_audit import audit_source
from tests.support.verification.source_coverage import source_elements

IOP_SAMPLE_DOI = "10.1088/1748-9326/ab7d02"
IOP_SAMPLE_LANDING = f"https://iopscience.iop.org/article/{IOP_SAMPLE_DOI}"
IOP_TABLE_FORMULA_DOI = "10.1088/2058-9565/ac3460"
IOP_TABLE_FORMULA_LANDING = (
    f"https://iopscience.iop.org/article/{IOP_TABLE_FORMULA_DOI}"
)
IOP_TABLE_FORMULA_TITLE = "Quantum pattern recognition in photonic circuits"
IOP_PDF_FALLBACK_DOI = "10.1088/1748-9326/aa9f73"
REPO_ROOT = Path(__file__).resolve().parents[2]


def _golden_fixture_text(doi: str, filename: str) -> str:
    path = (
        REPO_ROOT
        / "tests"
        / "fixtures"
        / "golden_criteria"
        / doi.replace("/", "_")
        / filename
    )
    return path.read_text(encoding="utf-8", errors="ignore")


def test_iop_real_article_replay_does_not_promote_figure_controls_or_qr_to_supplementary() -> (
    None
):
    html = _golden_fixture_text(IOP_SAMPLE_DOI, "original.html")

    assets = html_inventory(
        IopClient(None, {}),
        html,
        IOP_SAMPLE_LANDING,
        asset_profile="all",
    )
    index_urls = _iop_html.extract_supplementary_index_urls(
        html,
        IOP_SAMPLE_LANDING,
        doi=IOP_SAMPLE_DOI,
    )

    assert assets
    assert all(asset["kind"] == "figure" for asset in assets)
    assert index_urls == [f"{IOP_SAMPLE_LANDING}/data"]
    assert not any("wechat" in str(asset).lower() for asset in assets)


def test_iop_real_replay_covers_table_and_formula_purposes() -> None:
    html = _golden_fixture_text(IOP_TABLE_FORMULA_DOI, "original.html")
    client = IopClient(None, {})
    markdown, extraction = client.extract_markdown(
        html,
        IOP_TABLE_FORMULA_LANDING,
        metadata={
            "doi": IOP_TABLE_FORMULA_DOI,
            "title": IOP_TABLE_FORMULA_DOI,
        },
    )

    assert markdown.startswith(f"# {IOP_TABLE_FORMULA_TITLE}\n")
    assert f"# {IOP_TABLE_FORMULA_DOI}" not in markdown
    assert extraction["title"] == IOP_TABLE_FORMULA_TITLE
    assert extraction["availability_diagnostics"]["accepted"] is True

    raw_payload = build_html_payload(
        client,
        html,
        IOP_TABLE_FORMULA_LANDING,
        {"doi": IOP_TABLE_FORMULA_DOI, "title": IOP_TABLE_FORMULA_DOI},
    )
    article = client.to_article_model(
        {"doi": IOP_TABLE_FORMULA_DOI, "title": IOP_TABLE_FORMULA_DOI},
        raw_payload,
    )
    article_markdown = article.to_ai_markdown(
        include_refs="all",
        asset_profile="body",
        max_tokens="full_text",
    )
    assert f'title: "{IOP_TABLE_FORMULA_TITLE}"' in article_markdown
    assert f'title: "{IOP_TABLE_FORMULA_DOI}"' not in article_markdown
    assert f"# {IOP_TABLE_FORMULA_TITLE}" in article_markdown

    # markdown-review: purpose=table doi=10.1088/2058-9565/ac3460
    assert "Table 1" in markdown
    assert "| Mean" in markdown
    assert re.search(r"\*\*Table 1\.\*\*\s+Fidelities achieved", markdown)
    assert "Article metrics" not in markdown

    # markdown-review: purpose=formula doi=10.1088/2058-9565/ac3460
    assert "$$" in markdown
    assert r"\begin{equation}" in markdown
    assert r"\vert {\psi }_{\text{in}}\rangle" in markdown
    assert r"initial state $\vert {\psi }_{\text{I}}\rangle" in markdown
    assert r"initial state \vert {\psi }_{\text{I}}\rangle" not in markdown
    assert "![Formula]" not in markdown
    assert "qstac3460eqn1.gif" not in markdown
    assert "Download PDF" not in markdown

    assets = html_inventory(
        IopClient(None, {}),
        html,
        IOP_TABLE_FORMULA_LANDING,
        asset_profile="body",
    )
    assert len([a for a in assets if a["kind"] == "table"]) == 5
    assert [
        len(o.parts)
        for o in article.object_registry.objects.values()
        if o.kind == "table"
    ] == [1, 2, 2, 2, 2]
    assert "called *ε*-tube" in article_markdown
    assert not any(
        a.get("url") == "https://cdn.images.iop.org/Entities/epsi.gif" for a in assets
    )
    assets = [a for a in assets if a["kind"] != "table"]
    asset_urls = [asset.get("url", "") for asset in assets]
    assert [asset["kind"] for asset in assets] == ["figure", "figure"]
    assert all(asset.get("preview_accepted") is True for asset in assets)
    assert any("qstac3460f1_online.jpg" in url for url in asset_urls)
    assert any("qstac3460f2_online.jpg" in url for url in asset_urls)
    assert any(
        str(asset.get("full_size_url", "")).endswith("qstac3460f1_hr.jpg")
        for asset in assets
    )
    assert any(
        str(asset.get("full_size_url", "")).endswith("qstac3460f2_hr.jpg")
        for asset in assets
    )
    assert not any(
        "qstac3460eqn" in url or "qstac3460ieqn" in url for url in asset_urls
    )


def test_iop_real_pdf_fallback_fixture_records_iop_pdf_source() -> None:
    fixture = golden_corpus_fixture_for_doi(IOP_PDF_FALLBACK_DOI, historical=True)
    body = fixture.raw_path.read_bytes()
    markdown = persisted_fixture_markdown(fixture, build_article_from_fixture(fixture))

    assert body.startswith(b"%PDF")

    # markdown-review: purpose=pdf_fallback doi=10.1088/1748-9326/aa9f73
    assert 'source: "iop_pdf"' in markdown
    assert "## **Abstract**" in markdown
    assert "Radware Bot Manager" not in markdown
    assert "hCaptcha" not in markdown


def test_iop_archives_preserve_author_records_and_object_owners():
    from bs4 import BeautifulSoup

    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import iter_golden_corpus_fixtures

    for fixture in iter_golden_corpus_fixtures():
        if fixture.provider != "iop" or fixture.raw_path.suffix != ".html":
            continue
        source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
        column = source.select_one("[itemprop=articleBody]")
        article = build_article_from_fixture(fixture)
        output = article.to_ai_markdown(
            include_refs="all", max_tokens="full_text", asset_profile="all"
        )
        restored = article_from_payload(article.to_dict())
        assert output == restored.to_ai_markdown(
            include_refs="all", max_tokens="full_text", asset_profile="all"
        )
        cards = source.select("#nav-dropdown-authors dt.author-list__name")
        front = [s for s in article.sections if s.kind == "front_matter"]
        notices = source.select(".article-head > .linked-articles > p:has(a[href])")
        assert [
            source.select_one(section.source_selector)
            for section in front[: len(notices)]
        ] == notices
        assert len(front) == len(notices)
        meta = restored.metadata
        assert meta == article.metadata
        assert meta.authors == [n.get_text(" ", strip=True) for n in cards]
        units = {u.affiliation_id: u for u in meta.affiliations}
        notes = {n.record_id: n for n in meta.author_notes}
        for name, author in zip(cards, meta.author_records, strict=True):
            details = name.find_next_sibling("dd")
            assert source.select_one(author.source_selector) is name
            assert author.display_name == name.get_text(" ", strip=True)
            assert author.display_name not in [s.heading for s in article.sections]
            addresses = [units[key] for key in author.affiliation_ids]
            remarks = [notes[key] for key in author.note_ids]
            assert all(n.author_ids == [author.author_id] for n in remarks)
            assert [a.text for a in addresses] + [n.source_text for n in remarks] == [
                p.get_text(" ", strip=True) for p in details.select("div > p")
            ]
            assert [
                source.select_one(x.source_selector) for x in (*addresses, *remarks)
            ] == details.select("div > p")
            assert [url for n in remarks for url in n.links] + author.identifiers == [
                str(link["href"]) for link in details.select("a[href]")
            ]
            correspondent = "to whom any correspondence" in details.get_text()
            assert author.corresponding is (True if correspondent else None)
        figures = column.select('figure[data-toolbar-type="figure"]')
        tables = [
            owner
            for owner in column.select(".boxout[id]")
            if owner.select_one(":scope > table[data-toolbar-type=table]")
        ]
        entities = column.select("img:not(figure img):not(.texImage img)")
        figure_assets = [a for a in article.assets if a.kind == "figure"]
        assert [a.anchor_key for a in figure_assets[: len(figures)]] == [
            f"#{n['id']}" for n in figures
        ]
        assert len(figure_assets) == len(figures)
        for image in entities:
            assert image.parent.name == "em"
            assert image["src"] == "https://cdn.images.iop.org/Entities/epsi.gif"
            assert image["alt"] == "epsilon" and image["align"] == "baseline"
            assert "called *ε*-tube" in output
            assert image["src"] not in output
        assert [a.anchor_key for a in article.assets if a.kind == "table"] == [
            f"#{n['id']}" for n in tables
        ]
        refs = [
            n
            for n in source.select("meta[name=citation_reference]")
            if str(n["content"]).strip()
        ]
        assert len(article.references) == len(refs)
        for node, reference in zip(refs, article.references, strict=True):
            fields = [
                part.strip().partition("=") for part in str(node["content"]).split(";")
            ]
            for key, _, value in fields:
                if key == "citation_title":
                    assert reference.title == value.strip()
                if key == "citation_author" and value.strip():
                    assert value.strip() in reference.raw
        for control in source.select(
            ".export-options, .zoom-tools, .figure-caption ~ .btn-multi-block, #references-wrapper .loading-icon"
        ):
            label = control.get_text(" ", strip=True)
            if label:
                assert label not in output


def test_captured_iop_supplementary_index_and_blocked_article_preserve_public_scope():
    import pytest
    from bs4 import BeautifulSoup

    from paper_fetch.extraction.html.signals import HtmlExtractionFailure

    index_path = (
        REPO_ROOT
        / "tests/fixtures/golden_criteria"
        / IOP_SAMPLE_DOI.replace("/", "_")
        / "acquisition/network-repair/supplementary-index.html"
    )
    source = index_path.read_text()
    anchor = BeautifulSoup(source, "lxml").select_one("#supplementarydata a#supp1")
    entries = _iop_html.extract_supplementary_data_assets(
        source, IOP_SAMPLE_LANDING + "/data", expected_doi=IOP_SAMPLE_DOI
    )
    assert [(a["anchor_key"], a["heading"], a["source_href"]) for a in entries] == [
        (anchor["id"], anchor.get_text(" ", strip=True), anchor["href"])
    ]

    doi = "10.1088/0034-4885/53/3/002"
    html = (
        REPO_ROOT / "tests/fixtures/block" / doi.replace("/", "_") / "raw.html"
    ).read_text()
    soup = BeautifulSoup(html, "lxml")
    assert soup.select_one("#wd-jnl-art-turn-away-panel")
    assert soup.select_one("[itemprop=articleBody]") is None
    with pytest.raises(HtmlExtractionFailure) as failure:
        IopClient(None, {}).extract_markdown(
            html, _iop_html.direct_article_url(doi), metadata={"doi": doi}
        )
    assert failure.value.partial_extraction is not None
    md, data = failure.value.partial_extraction
    assert data["availability_diagnostics"]["accepted"] is False
    assert "From simple micelles" in data["abstract_text"]
    assert "The computer you are using" not in md


def test_iop_research_list_in_references_named_section_stays_in_body(tmp_path):
    from bs4 import BeautifulSoup

    from tests.golden_corpus import build_article_from_fixture as replay_variant
    from tests.support.markdown_presentation import visible_markdown

    fixture = golden_corpus_fixture_for_doi(IOP_SAMPLE_DOI)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    listing = source.select_one(".wd-jnl-art-full-text ul.wd-inline-list")
    items = [
        item.get_text(" ", strip=True)
        for item in listing.find_all("li", recursive=False)
    ]
    assert len(items) > 1 and source.select_one("#references-wrapper .loading-icon")
    scope = source.new_tag(
        "section", attrs={"class": "references", "data-title": "References"}
    )
    listing.wrap(scope)
    heading = source.new_tag("h3", id="research-references")
    heading.string = "References"
    scope.insert(0, heading)
    path = tmp_path / "article.html"
    path.write_text(str(source))
    binding = dict(fixture.baseline_input, path=str(path))
    variant = replay_variant(
        replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
    )
    canonical = build_article_from_fixture(fixture)
    assert variant.references == canonical.references
    section = next(
        s for s in variant.sections if s.source_selector == "#research-references"
    )
    assert section.kind == "body"
    for refs in ("none", "all"):
        output = visible_markdown(
            variant.to_ai_markdown(include_refs=refs, max_tokens="full_text")
        )
        cursor = 0
        for item in items:
            # The source uses a separate span for the parenthesized list marker.
            wording = " ".join(re.sub(r"^\([a-z]\)\s*", "", item).split())
            assert output.count(wording) == 1
            cursor = output.index(wording, cursor) + len(wording)
        assert "Please wait… references are loading." not in output


def test_iop_header_correction_relation_precedes_the_article():
    from urllib.parse import urljoin

    from bs4 import BeautifulSoup

    from tests.support.markdown_presentation import visible_markdown

    fixture = golden_corpus_fixture_for_doi("10.1088/1748-9326/ab7d02")
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    notice = source.select_one("#page-content .article-head > .linked-articles > p")
    article = build_article_from_fixture(fixture)
    target = urljoin(fixture.source_url, notice.a["href"])
    (retained,) = [s for s in article.sections if target in s.text]
    assert (
        retained.kind == "front_matter"
        and source.select_one(retained.source_selector) is notice
    )
    assert visible_markdown(retained.text) == notice.get_text(" ", strip=True)
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert markdown.count(target) == 1
    assert markdown.index(target) < markdown.index("## Abstract")
    for control in source.select(".linked-articles--issue-nav a.linked-articles__btn"):
        assert control.get_text(" ", strip=True) not in markdown


def test_license_panel_retains_independent_notes_in_both_archives(tmp_path):
    from bs4 import BeautifulSoup

    from tests.golden_corpus import build_article_from_fixture as replay

    for doi in (IOP_SAMPLE_DOI, IOP_PDF_FALLBACK_DOI):
        fixture = golden_corpus_fixture_for_doi(doi)
        source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
        panels = source.select(".article-content > .wd-jnl-art-license")
        first = panels[0].select_one(".media-body > p")
        license_link = first.select_one("a.webref")
        last = panels[-1].select_one(".media-body")
        original = build_article_from_fixture(fixture)
        assert license_link.get_text(strip=True) not in original.to_ai_markdown(
            max_tokens="full_text"
        )

        note = source.new_tag("a", href="https://example.org/observation-terms")
        note.string = "The archived observations use a separate agreement."
        first.append(note)
        following = source.new_tag("p")
        following.string = "The authors retain the corresponding maps."
        last.append(following)
        path = tmp_path / "article.html"
        path.write_text(str(source))
        binding = dict(fixture.baseline_input, path=str(path))
        article = replay(
            replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
        )
        output = article.to_ai_markdown(max_tokens="full_text")
        for field in (note.string, following.string):
            assert output.count(field) == 1
            assert any(
                field in s.text for s in article.sections if s.kind == "back_matter"
            )
        assert output.index(note.string) < output.index(following.string)
        assert f"]({note['href']})" in output
        assert license_link.get_text(strip=True) not in output


def _indexed_iop_article(doi, tmp_path):
    dom, *indexes = capture_records(doi)
    assert dom["capture_kind"] == "browser_rendered_dom"
    url = dom["final_url"]
    html = captured_body(doi, dom).decode()
    original = BeautifulSoup(html, "lxml")
    metadata = {"doi": doi, "landing_page_url": url}
    response = None
    if indexes:
        (index,) = indexes
        assert index["parent_resource_id"] == dom["resource_id"]
        assert index["final_url"] == url + "/data"
        response = {
            "url": index["final_url"],
            "status_code": 200,
            "body": captured_body(doi, index),
        }
    fetcher = _FakeIopSupplementaryIndexFetcher(response)
    deps = browser_workflow_deps(
        load_runtime_config=Mock(
            return_value=browser_runtime_config(str(tmp_path), "iop", doi)
        ),
        ensure_runtime_ready=Mock(),
        fetch_html_with_browser=Mock(
            return_value=BrowserFetchedHtml(
                url, url, html, dom["status_code"], {}, None, "", {}
            )
        ),
        fetch_pdf_with_browser=Mock(
            side_effect=AssertionError("Unexpected PDF fallback")
        ),
        file_fetcher_factory=Mock(return_value=fetcher),
    )
    with RuntimeContext(env={}, artifact_mode="none", asset_profile="all") as context:
        client = IopClient(context.transport, context.env, deps=deps)
        result = client.fetch_result(
            doi,
            metadata,
            None,
            asset_profile="all",
            artifact_store=context.artifact_store,
            context=context,
        )
        separate, _ = client.fetch_supplementary(doi, metadata, None, context=context)
    assert [call[0] for call in fetcher.calls] == [i["final_url"] for i in indexes]
    assert result.article.quality.has_fulltext
    assert result.article.acquisition.route == "browser_html"
    restored = article_from_payload(json.loads(result.article.to_json()))
    assert restored.sections == result.article.sections
    assert restored.object_registry == result.article.object_registry
    assert restored.metadata == result.article.metadata
    materials = SupplementaryResult(**restored.diagnostics["attached_supplementary"])
    assert separate.discovery_complete and materials.discovery_complete
    # Only the separate retrieval records the outcome of local file delivery.
    for standalone, attached in zip(separate.assets, materials.assets, strict=True):
        assert standalone["archive_state"] == "not_archived"
        assert standalone["not_archived_reason"]
        assert standalone == dict(
            attached,
            archive_state="not_archived",
            not_archived_reason=standalone["not_archived_reason"],
        )
    if indexes:
        from paper_fetch.cli.reextract import offline_context
        from paper_fetch.delivery.contracts import FetchExecutionOptions
        from paper_fetch.providers._replay import extract_source_payload
        from paper_fetch.source_snapshot import SourceSnapshotBundle
        from paper_fetch.workflow.acceptance.source_audit import audit_source as check

        saved = SourceSnapshotBundle.capture("iop", doi, metadata, result.content)
        with offline_context(
            tmp_path, FetchExecutionOptions(asset_profile="none")
        ) as ctx:
            offline = ctx.get_clients().get("iop")
            raw = extract_source_payload(offline, saved, ctx)
            model = offline.to_article_model(metadata, raw, context=ctx)
            assert not check(raw.content, model)["checks"]["issues"]
            inputs = raw.content.source_inputs
            name = saved.info["parameters"]["supplementary_pages"][0]["name"]
            resource = inputs.sources.resources["subresources/" + name]
            assert resource.parent.role == "index"
            assert resource.body == captured_body(doi, index)
            inputs.resources.pop(name)
            issues = check(raw.content, model)["checks"]["issues"]
            assert [issue["code"] for issue in issues] == ["source_entry_missing"]
    checks = audit_source(result.content, restored, materials=materials)["checks"]
    assert not checks["issues"]
    files, delivery = freeze_reading_artifacts(
        restored, tmp_path / "reader", "all", root=tmp_path, operation="index"
    )
    assert not delivery.issues and not delivery.publication.issues
    return original, restored, result.content.source_inputs.sources, files


def _byte_text(body, span):
    return body[span["start_byte"] : span["end_byte"]].decode()


def test_iop_licence_notice_statements_and_article_numbered_file(tmp_path):
    doi = "10.1088/2515-7620/ab92af"
    original, article, sources, files = _indexed_iop_article(doi, tmp_path)
    body = files["body.md"]
    sections = json.loads(files["sections.json"])["sections"]
    rows = json.loads(files["objects.json"])["objects"]
    panel = original.select_one(".article-content > .wd-jnl-art-license .media-body p")
    assert article.metadata.license_urls == [panel.a["href"]]
    assert not panel.a["href"].endswith("/")
    assert panel.a.get_text(strip=True) not in body.decode()

    credit = original.select_one("figure .figure-caption a[href*=creativecommons]")
    owner = "#" + credit.find_parent("figure", id=True)["id"]
    figure = next(v for v in rows if v["source_anchor"] == owner)
    rich = article.object_registry.objects[figure["object_id"]].rich_caption
    assert [t.destination for t in walk_content(rich) if isinstance(t, Link)].count(
        credit["href"]
    ) == 1
    (caption,) = [x for x in figure["occurrences"] if x["role"] == "description"]
    link = f"[{credit.get_text(strip=True)}]({credit['href']})"
    assert link in _byte_text(body, caption) and body.count(link.encode()) == 1

    abstract, data, front, introduction = article.sections[:4]
    assert [q.kind for q in (abstract, data, front, introduction)] == [
        "abstract",
        "supplementary",
        "front_matter",
        "body",
    ]
    paragraphs = original.select(".wd-jnl-art-abstract > p")
    assert len(paragraphs) == 3
    assert visible_markdown(abstract.text) == " ".join(
        " ".join(p.get_text().split()) for p in paragraphs
    )
    assert f"**{paragraphs[1].b.get_text()}**" in abstract.text
    notice = original.select_one(".wd-jnl-art-info-bottom:has(+ .wd-jnl-art-full-text)")
    assert original.select_one(front.source_selector) is notice
    section = {r["section_id"]: r for r in sections}
    span = section[front.section_id]
    assert span["kind"] == "front_matter"
    assert span["source_selector"] == front.source_selector
    assert section[data.section_id]["end_byte"] <= span["start_byte"]
    assert span["end_byte"] <= section[introduction.section_id]["start_byte"]
    notice_text = notice.get_text(" ", strip=True)
    assert _byte_text(body, span).strip() == front.text == notice_text
    assert body.count(notice_text.encode()) == 1

    (contribution,) = article.metadata.contributions
    assert not contribution.author_ids
    for suffix, kind in enumerate(
        ("data_availability", "code_availability", "back_matter"), 1
    ):
        selector = "#ercab92afapp" + str(suffix)
        paragraph = original.select_one(selector).find_next_sibling().p
        text = " ".join(paragraph.get_text().split())
        model = next(q for q in article.sections if q.source_selector == selector)
        assert model.kind == section[model.section_id]["kind"] == kind
        assert visible_markdown(model.text) == text
        assert visible_markdown(_byte_text(body, section[model.section_id])).endswith(
            text
        )
        if paragraph.a:
            assert paragraph.a["href"] in model.text
        else:
            assert original.select_one(contribution.source_selector) is paragraph
            assert contribution.source_text == text and body.count(text.encode()) == 1

    dom, index = capture_records(doi)
    page = BeautifulSoup(captured_body(doi, index).decode(), "lxml")
    control = page.select_one("#supplementarydata > .reveal-content > p > a")
    assert (
        control["id"] == Path(urlsplit(control["href"]).path).stem == "ercab92afsupp1"
    )
    assert not urlsplit(control["href"]).query
    (asset,) = article.diagnostics["attached_supplementary"]["assets"]
    assert asset["url"] == control["href"]
    assert asset["source_ref"] == control["id"]
    assert asset["filename_hint"] == Path(urlsplit(control["href"]).path).name
    (item,) = [r for r in rows if r["kind"] == "attachment"]
    assert item["source_anchor"] == control["id"]
    (origin,) = item["origins"]
    address = origin["source"]
    assert address["resource_id"] == index["resource_id"]
    assert dict(source_elements(page))[address["node_path"]] is control
    resource = sources.resources[address["resource_id"]]
    assert resource.url == index["final_url"]
    assert resource.parent.resource_id == dom["resource_id"]
    parent = dict(source_elements(original))[resource.parent.node_path]
    assert parent is original.select_one("#supplDataLink")
    assert urljoin(dom["final_url"], parent["href"]) == resource.url
    assert [v["artifact"] for v in item["occurrences"]] == [
        "body.md",
        "supplementary.md",
    ]
    for occurrence in item["occurrences"]:
        rendered = _byte_text(files[occurrence["artifact"]], occurrence)
        assert control["href"] in rendered and control.get_text(strip=True) in rendered


def test_iop_algorithm_indentation_math_and_surrounding_prose(tmp_path):
    original, article, _, files = _indexed_iop_article(
        "10.1088/1367-2630/ab14b5", tmp_path
    )
    body = files["body.md"]
    table = original.select_one("#njpab14b5ft1")
    title = table.find_previous_sibling()
    anchor = "#" + title.select_one("strong > a.proclaim-title[name]")["name"]
    assert title.select_one("span.proclaim.italic")
    owner = next(s for s in article.sections if s.source_selector == "#njpab14b5s2-2")
    section = next(
        s
        for s in json.loads(files["sections.json"])["sections"]
        if s["section_id"] == owner.section_id
    )
    (entry,) = [
        v for v in json.loads(files["objects.json"])["objects"] if v["kind"] == "table"
    ]
    model = article.object_registry.objects[entry["object_id"]]
    assert entry["source_anchor"] == model.source_anchor == "#" + table["id"]
    assert entry["section_id"] == model.section_id == owner.section_id
    (span,) = [x for x in entry["occurrences"] if x["role"] == "table_body"]
    assert (
        section["start_byte"]
        < span["start_byte"]
        < span["end_byte"]
        < section["end_byte"]
    )
    preceding = body[section["start_byte"] : span["start_byte"]].decode()
    following = body[span["end_byte"] : section["end_byte"]].decode()
    label = title.strong.get_text(strip=True)
    citation = title.select_one("span.proclaim a.cite")
    assert preceding.count(f"**{label}** *iRprop<sup>−</sup>") == 1
    intro = title.find_previous_sibling()
    assert [a["href"] for a in intro.select("a[href]")][-2:] == [
        citation["href"],
        anchor,
    ]
    assert preceding.count(citation["href"]) == 2
    assert (
        preceding.index(citation["href"])
        < preceding.index(anchor)
        < preceding.index(label)
        < preceding.rindex(citation["href"])
    )
    prose = next(p for p in table.find_next_siblings("p") if p.get_text(strip=True))
    assert visible_markdown(following).startswith(" ".join(prose.get_text().split()))
    before = [
        t for t in table.parent.select("script") if not t.find_parent(id=table["id"])
    ]
    expected = [(t.string.strip(), "mode=display" in t["type"]) for t in before]
    assert len(expected) == 4 and sum(display for _, display in expected) == 2
    assert [
        (t.latex, t.display)
        for t in walk_content(owner.segments)
        if isinstance(t, MathInline)
    ] == expected
    cursor = 0
    for math, _ in expected:
        cursor = preceding.index(math, cursor) + len(math)

    rendered = BeautifulSoup(_byte_text(body, span), "lxml")
    cells = [row[0] for group in model.parts[0].groups for row in group.rows]
    source = table.select("table > tbody > tr > td")
    assert len(source) == 13
    assert len(table.select('script[type="math/tex"]')) == 13
    for i, (raw, cell, output) in enumerate(
        zip(source, cells, rendered.select("td"), strict=True)
    ):
        if i >= 2:
            prefix = raw.contents[0]
            assert re.fullmatch(rf"\xa0+{i - 1}:\xa0+", prefix)
            assert cell.content[0].content[0].value == prefix
            assert re.match(r"\xa0+\d+:\xa0+", output.contents[0])[0] == prefix
        scripts = [m.string.strip() for m in raw.select('script[type="math/tex"]')]
        assert [
            m.latex for m in walk_content(cell.content) if isinstance(m, MathInline)
        ] == scripts
        assert re.findall(r"\$([^$]+)\$", output.get_text()) == scripts
        for tag in ("strong", "em"):
            assert [n.get_text() for n in raw.select(tag)] == [
                n.get_text() for n in output.select(tag)
            ]
