from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from dataclasses import replace
from urllib.parse import urljoin, urlsplit

import pytest
from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from paper_fetch.extraction.image_payloads import image_dimensions_from_bytes
from paper_fetch.providers._pdf_common import (
    PdfFetchFailure,
    pdf_fetch_result_from_bytes,
    render_pdf_markdown_result,
)
from paper_fetch.providers.browser_runtime.types import (
    BrowserFetchedHtml,
    BrowserRuntimeConfig,
)
from paper_fetch.providers.browser_workflow.asset_download import (
    plan_browser_asset_download,
)
from paper_fetch.providers.rsc import RscClient
from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.golden_criteria import golden_criteria_asset, golden_criteria_sample_for_doi
from tests.support.acquired_publisher_inputs import capture_url_identity
from tests.support.canonical_content import source_soup
from tests.support.replay import (
    build_article_from_fixture,
    persisted_fixture_markdown,
    replay_with_content,
)
from tests.support.scientific_content import scientific_text_key

DOI = "10.1039/d5gc03562g"
HTML_DOIS = (
    "10.1039/d5sc03855c",
    "10.1039/d5mh02051d",
    "10.1039/c4sc02365j",
    DOI,
)


def _dom_key(node):
    clone = deepcopy(node)
    for script in reversed(clone.find_all(["sup", "sub"])):
        marker = "^" if script.name == "sup" else "_"
        script.replace_with(f"{marker}{{{script.get_text()}}}")
    return scientific_text_key(clone.get_text())


def _replay_client(tmp_path, sample, html):
    client = RscClient(None, {})
    config = BrowserRuntimeConfig("rsc", sample["doi"], tmp_path, True, None)
    page = BrowserFetchedHtml(
        source_url=sample["landing_url"],
        final_url=sample["source_url"],
        html=html,
        response_status=200,
        response_headers={"content-type": "text/html"},
        title=sample["title"],
        summary="",
        browser_context_seed={},
    )
    client.deps = replace(
        client.deps,
        load_runtime_config=lambda *args, **kwargs: config,
        ensure_runtime_ready=lambda config: None,
        fetch_html_with_browser=lambda *args, **kwargs: page,
    )
    return client


def test_rsc_silverchair_golden_html_keeps_sections_references_and_asset_ownership(
    tmp_path,
) -> None:
    sample = golden_criteria_sample_for_doi(DOI)
    html = golden_criteria_asset(DOI, "original.html").read_text()
    client = _replay_client(tmp_path, sample, html)
    result = client.fetch_result(
        DOI,
        {"doi": DOI, "landing_page_url": sample["landing_url"]},
        None,
        asset_profile="all",
    )
    article = result.article
    assert article.source == "rsc_html"
    assert article.quality.content_kind == "fulltext"
    assert article.acquisition.route == "browser_html"
    headings = [section.heading for section in article.sections]
    expected_headings = [
        "Introduction",
        "Results and discussion",
        "Conclusions",
        "Experimental",
    ]
    assert [
        heading for heading in headings if heading in expected_headings
    ] == expected_headings
    assert len(article.references) == 64
    assert article.references[0].doi == "10.1016/j.wasman.2007.09.011"

    assets = result.content.extracted_assets
    figure = next(asset for asset in assets if asset["heading"] == "Fig. 1")
    assert figure["kind"] == "figure" and figure["section"] == "body"
    assert urlsplit(figure["url"]).path.endswith(
        "/10.1039_d5gc03562g/1/d5gc03562g-f1.png"
    )
    assert "Characterisation of the prepared photocatalysts" in figure["caption"]
    markdown = article.to_ai_markdown(include_refs="all", max_tokens="full_text")
    assert markdown.count("![Figure 1](") == 1
    supplements = [asset for asset in assets if asset["kind"] == "supplementary"]
    assert len(supplements) == 1
    assert supplements[0]["section"] == "supplementary"
    assert (
        supplements[0]["url"]
        == "https://pubs.rsc.org/gc/article-supplement/894100/pdf/d5gc03562g1_suppl/"
    )
    assert supplements[0]["source_page_url"] == sample["source_url"]


@pytest.mark.parametrize("doi", HTML_DOIS)
def test_rsc_reviewed_markdown_and_captured_images_follow_article_dom(doi, tmp_path):
    fixture = golden_corpus_fixture_for_doi(doi)
    content, article = replay_with_content(fixture)
    snapshot = golden_criteria_asset(doi, "extracted.md")
    markdown = persisted_fixture_markdown(fixture, article)
    assert markdown == snapshot.read_text()
    assert article.source == "rsc_html"
    page = source_soup(fixture)
    body = page.select_one(".widget-ArticleFulltext")
    assert body.select_one(".fig-modal .original-slide")
    assert body.select_one(".permissionstatement-section-wrapper .license-icon")
    assert page.select_one("nav, .vt-toolbar-wrap")

    output = BeautifulSoup(MarkdownIt().render(markdown), "lxml")
    source_images = [
        img
        for img in body.select("img.content-image[data-src]")
        if not img.find_parent(class_=["fig-modal", "table-modal"])
    ]
    records = [
        record
        for record in json.loads(
            golden_criteria_asset(doi, "acquisition/provenance.json").read_text()
        )["records"]
        if "source_image_url" in record
    ]

    def identity(url):
        return capture_url_identity(url, provider="rsc")

    original_by_file = {record["body_file"]: record for record in records}
    resolved_paths = [img["src"] for img in output.select("img")]
    assert len(resolved_paths) == len(set(resolved_paths)) == len(records)
    assert set(resolved_paths) == set(original_by_file)
    for src, dest in zip(source_images, resolved_paths, strict=True):
        record = original_by_file[dest]
        assert identity(src["data-src"]) == identity(record["source_image_url"])
        assert record["article_url"] == fixture.source_url
        data = (snapshot.parent / dest).read_bytes()
        assert len(data) == record["size"]
        assert hashlib.sha256(data).hexdigest() == record["sha256"]
        assert image_dimensions_from_bytes(data) == (record["width"], record["height"])

    for original, rendered in zip(
        body.select(".table-overflow > table"), output.select("table"), strict=True
    ):
        for expected, actual in zip(
            original.select("th, td"), rendered.select("th, td"), strict=True
        ):
            assert [identity(img["data-src"]) for img in expected.select("img")] == [
                identity(original_by_file[img["src"]]["source_image_url"])
                for img in actual.select("img")
            ]
            assert [img.get("alt") for img in actual.select("img")] == [
                img.get("alt") for img in expected.select("img")
            ]

    client = RscClient(None, {})
    assets = client.inventory_for_profile(content, "all")
    assert assets
    plan = plan_browser_asset_download(
        article_id=doi,
        output_dir=tmp_path,
        client=client,
        asset_profile="all",
        assets=assets,
    )
    by_source = {
        identity(asset.get("preview_url") or asset["original_url"]): asset["kind"]
        for asset in plan.body_assets
    }
    assert by_source == {
        identity(record["source_image_url"]): record["capture_kind"]
        for record in records
    }
    entries = [
        (urljoin(fixture.source_url, a["href"]), a.get_text(" ", strip=True))
        for a in page.select(".widget-ArticleDataSupplements a[href]")
    ]
    pdf_url = urljoin(
        fixture.source_url, page.select_one('meta[name="citation_pdf_url"]')["content"]
    )
    assert client.pdf_candidates_from_html(
        fixture.raw_path.read_text(), fixture.source_url, doi=doi
    ) == [pdf_url]
    assert [a["source_href"] for a in plan.supplementary_assets] == [
        link["href"] for link in page.select(".widget-ArticleDataSupplements a[href]")
    ]
    callouts = {
        "10.1039/d5gc03562g": [("Fig. 1a", "fig1")],
        "10.1039/c4sc02365j": [("Table 1", "tab1"), ("†", "fn1")],
    }
    for label, target in callouts.get(doi, []):
        assert page.find(id=target)
        assert any(
            a.get_text(strip=True) == label
            for a in body.select(f'a[data-open="{target}"]')
        )
        assert any(
            a.get_text(strip=True) == label
            for a in output.find_all(
                "a", href=urljoin(fixture.source_url, "#" + target)
            )
        )
    assert pdf_url not in {url for url, _heading in entries}
    assert [(a["url"], a["heading"]) for a in plan.supplementary_assets] == entries
    article_id = urlsplit(fixture.source_url).path.split("/")[6]
    for asset, (url, _heading) in zip(plan.supplementary_assets, entries, strict=True):
        assert f"/article-supplement/{article_id}/" in url
        assert doi.split("/")[1] in url
        assert asset["source_page_url"] == fixture.source_url
        assert output.find("a", href=url)
    # The fallback is part of the source's table image metadata. It must
    # never be promoted to visible prose or to an unrelated image.
    assert markdown.count("Alt-text is not available") == len(
        output.select('table img[alt="Alt-text is not available for this image."]')
    )
    assert not re.search(
        r"Formula unavailable|preloader\.gif|Creative Commons|"
        r"View large|Download slide|Open figure viewer|Skip to Main Content|"
        r"<(?:html|body|div|nav|button)\b|javascript:|license-icon",
        markdown,
        re.I,
    )


@pytest.mark.parametrize("doi", HTML_DOIS)
def test_rsc_abstract_headings_notes_and_formulas_keep_source_content(doi):
    fixture = golden_corpus_fixture_for_doi(doi)
    article = build_article_from_fixture(fixture)
    markdown = persisted_fixture_markdown(fixture, article)
    source = source_soup(fixture).select_one(".widget-ArticleFulltext")
    output = BeautifulSoup(MarkdownIt().render(markdown), "lxml")
    abstracts = [section for section in article.sections if section.kind == "abstract"]
    expected_title = source.select_one(".graphical-abstract-label").get_text(strip=True)
    assert [section.heading for section in abstracts] == ["Abstract", expected_title]
    for section, selector in zip(
        abstracts,
        (".abstract", ".graphical-abstract .fig-section .fig-caption"),
        strict=True,
    ):
        expected = _dom_key(source.select_one(selector))
        assert scientific_text_key(section.text) == expected
        assert markdown.count(f"## {section.heading}\n") == 1
    assert (
        scientific_text_key(markdown).count(scientific_text_key(abstracts[0].text)) == 1
    )
    headings = [
        (tag.name, tag.get_text(" ", strip=True))
        for tag in source.select(
            ".section-title, .boxed-text h3, .dataavailabilitystatement-title, .backacknowledgements-title, .footNotes-section-title"
        )
    ]
    rendered_headings = [
        (tag.name, tag.get_text(" ", strip=True))
        for tag in output.select("h2,h3,h4,h5")
    ]
    assert [heading for heading in rendered_headings if heading in headings] == headings

    from paper_fetch.providers.rsc import RscClient
    from tests.support.silverchair import html_inventory

    assets = html_inventory(
        RscClient(None, {}),
        fixture.raw_path.read_text(),
        fixture.source_url,
        asset_profile="body",
    )
    native = {
        urlsplit(a["url"]).path
        for a in assets
        if a.get("formula_source") == "native_image"
    }
    for original in source.select(".formula-wrap"):
        number = original.select_one(":scope > .label").get_text(strip=True)
        formula = original.select_one(".disp-formula")
        marker = f"\n\n{number}\n"
        assert markdown.count(marker) == 1
        actual = markdown.split(marker)[0].rsplit("\n\n", 1)[1]
        if image := formula.select_one("img"):
            assert urlsplit(image["data-src"]).path in native
            name = urlsplit(image["data-src"]).path.rsplit("/", 1)[-1]
            assert actual == f"![Formula](body_assets/{name})"
        else:
            expected = _dom_key(formula)
            assert (
                _dom_key(BeautifulSoup(MarkdownIt().renderInline(actual), "lxml"))
                == expected
            )
            assert actual.count("<br>") == len(formula.select("br"))

    for image in source.select(
        "p > img.content-image, .block-child-p > img.content-image"
    ):
        name = urlsplit(image["data-src"]).path.rsplit("/", 1)[-1]
        link = f"![Formula](body_assets/{name})"
        (line,) = [line for line in markdown.splitlines() if link in line]
        before, after = line.split(link)
        for text, sibling in (
            (before, image.previous_sibling),
            (after, image.next_sibling),
        ):
            if isinstance(sibling, str):
                assert scientific_text_key(str(sibling)) in scientific_text_key(text)

    for node in source.select(
        ".table-wrap-title, .table-wrap-foot .fn, .footnote-section-wrapper .fn"
    ):
        assert _dom_key(node) in scientific_text_key(markdown)

    source_references = source.select(".js-splitview-ref-list .ref")
    for node, reference in zip(source_references, article.references, strict=True):
        for note in node.select(".ref-body > .citation + .ref-note"):
            start = note.get_text(" ", strip=True).split()[0]
            assert re.search(rf"\s{re.escape(start)}\b", reference.raw)


def test_rsc_table_note_keeps_linked_continuation_with_its_table(tmp_path):
    doi = "10.1039/c4sc02365j"
    fixture = golden_corpus_fixture_for_doi(doi)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    first, second = source.select(".table-wrap .table-wrap-foot .fn")[:2]
    first_text = first.p.get_text(strip=True)
    second_marker = second.select_one(".fn-label").get_text(strip=True)
    original_start = next(second.p.strings)
    prefix, remainder = original_start.split(" of ", 1)
    original_start.replace_with("of " + remainder)
    second.p.insert_before(prefix + " ")
    supplement = source.select_one(".widget-ArticleDataSupplements .dataSuppLink a")
    href = urljoin(fixture.source_url, supplement["href"])
    label = supplement.get_text(" ", strip=True)
    continuation = source.new_tag("p")
    assert supplement.select_one(":scope > div.caption > div.title")
    continuation.append(deepcopy(supplement))
    first.append(continuation)

    client = _replay_client(tmp_path, fixture.sample, str(source))
    article = client.fetch_result(doi, {"doi": doi}, None, asset_profile="body").article
    markdown = article.to_ai_markdown(asset_profile="body", max_tokens="full_text")
    following_marker = f"<sup>*{second_marker}*</sup>"
    note = markdown[markdown.index(first_text) : markdown.index(following_marker)]
    assert note.startswith(first_text + "\n\n")
    assert note.count(f"[{label}]({href})") == 1
    assert markdown.count(first_text) == 1
    assert markdown.index(following_marker) < markdown.index(
        prefix, markdown.index(first_text)
    )


def test_rsc_pdf_replay_validates_bytes_identity_and_converter_passthrough(
    tmp_path,
) -> None:
    sample = golden_criteria_sample_for_doi(DOI)
    pdf_path = golden_criteria_asset(DOI, "original.pdf")
    pdf_bytes = pdf_path.read_bytes()
    capture = sample["capture"]
    citation_url, final_url = capture["pdf_request_url"], capture["pdf_final_url"]
    # Replay a same-paper page that only carries a main PDF link.
    html = f'<meta name="citation_doi" content="{DOI}"><meta name="citation_pdf_url" content="{citation_url}">'
    client = _replay_client(tmp_path, sample, html)

    def fetch_pdf(urls, *, artifact_dir, request, **kwargs):
        assert urls == [citation_url]
        assert request.browser_only
        return pdf_fetch_result_from_bytes(
            artifact_dir=artifact_dir,
            source_url=urls[0],
            final_url=final_url,
            pdf_bytes=pdf_bytes,
            bytes_transport="browser_download",
            expected_identity=request.expected_identity,
        )

    client.deps = replace(client.deps, fetch_pdf_with_browser=fetch_pdf)
    result = client.fetch_result(
        DOI,
        {
            "doi": DOI,
            "title": sample["title"],
            "landing_page_url": sample["landing_url"],
        },
        None,
    )
    article, content = result.article, result.content
    assert article.source == "rsc_pdf"
    assert article.acquisition.route == "browser_pdf"
    assert article.acquisition.transport == "browser"
    assert content.source_url == final_url
    assert content.body == pdf_bytes and content.body.startswith(b"%PDF-")
    assert hashlib.sha256(content.body).hexdigest() == capture["pdf_sha256"]
    assert content.diagnostics["pdf"]["identity"]["observed_doi"] == DOI
    assert content.diagnostics["pdf"]["identity"]["status"] == "match"
    assert content.diagnostics["pdf"]["bytes_transport"] == "browser_download"
    assert (
        article.sections[0].text
        == content.markdown_text
        == render_pdf_markdown_result(pdf_path).markdown_text
    )

    for body, doi, reason in [
        (b"<!doctype html><title>SSO</title>", DOI, "downloaded_file_not_pdf"),
        (b"%PDF- invalid content", DOI, "invalid_pdf_structure"),
        (pdf_bytes, "10.1039/d5gc00000a", "identity_mismatch"),
    ]:
        with pytest.raises(PdfFetchFailure) as exc:
            pdf_fetch_result_from_bytes(
                artifact_dir=tmp_path,
                source_url=citation_url,
                final_url=final_url,
                pdf_bytes=body,
                bytes_transport="browser_download",
                expected_identity={"doi": doi},
            )
        assert exc.value.kind == reason


@pytest.mark.parametrize("doi", HTML_DOIS)
def test_current_and_historical_rsc_sections_and_bibliography_match_source(
    doi, tmp_path
):
    from paper_fetch.models.codec import article_from_payload

    fixture = golden_corpus_fixture_for_doi(doi)
    prior = golden_criteria_asset(doi, "original.html")
    for path in [fixture.raw_path, prior]:
        html = path.read_text()
        source = BeautifulSoup(html, "lxml")
        client = _replay_client(tmp_path, fixture.sample, html)
        result = client.fetch_result(
            doi,
            {"doi": doi, "landing_page_url": fixture.source_url},
            None,
            asset_profile="none",
        )
        current = result.article
        restored = article_from_payload(current.to_dict())
        (declaration,) = source.select(
            ".permissionstatement-section-wrapper .license-p > a[href]"
        )
        assert declaration.get_text(strip=True)
        assert (
            current.metadata.license_urls
            == restored.metadata.license_urls
            == [declaration["href"]]
        )
        if path == prior:
            people = restored.metadata.author_records
            units = restored.metadata.affiliations
            names = source.select('head meta[name="citation_author"]')
            addresses = source.select('head meta[name="citation_author_institution"]')
            assert [row.display_name for row in people] == [
                name["content"] for name in names
            ]
            assert [row.text for row in units] == [n["content"] for n in addresses]
            for author, name in zip(people, names, strict=True):
                assert author.affiliation_ids == [
                    unit.affiliation_id
                    for unit, node in zip(units, addresses, strict=True)
                    if node.find_previous_sibling(
                        "meta", attrs={"name": "citation_author"}
                    )
                    is name
                ]
        markdown = restored.to_ai_markdown(
            include_refs="all", max_tokens="full_text", asset_profile="all"
        )
        assert current.quality.has_fulltext
        assert all(
            section.source_selector and source.select_one(section.source_selector)
            for section in restored.sections
        )
        front = " ".join(s.text for s in restored.sections if s.kind == "front_matter")
        for note in source.select(
            ".widget-ArticleTopInfo .wi-footnotes .article-footnote"
        ):
            assert _dom_key(note) in scientific_text_key(front)
            for email in note.select('a[href^="mailto:"]'):
                owners = [
                    c
                    for c in source.select(".wi-authors .info-card-author")
                    if any(
                        a["href"] == email["href"]
                        for a in c.select(".info-author-correspondence a[href]")
                    )
                ]
                assert front.count(email["href"]) == max(1, len(owners))
        for owner in source.select(
            ".widget-items > .article-metadata-panel + .article-section-wrapper > .boxed-text"
        ):
            for p in owner.select("p"):
                assert _dom_key(p) in scientific_text_key(front)
        for group in source.select(".js-splitview-ref-list > .ref-list:has(> p)"):
            introduction = group.select_one(":scope > p").get_text(" ", strip=True)
            label = "".join(group.select_one(".ref .label").stripped_strings)
            first = next(
                r for r in restored.references if r.raw.startswith(label + " ")
            )
            assert first.group_intro == introduction and introduction not in first.raw
            index = restored.references.index(first)
            assert (
                markdown.index(restored.references[index - 1].raw)
                < markdown.index(introduction)
                < markdown.index(first.raw)
            )
        for expected, observed in zip(
            source.select(".js-splitview-ref-list .ref"),
            restored.references,
            strict=True,
        ):
            for note in expected.select(".ref-body > .ref-note"):
                assert _dom_key(note) in scientific_text_key(observed.raw)
            for a in expected.select(".ref-body a[href]"):
                if a.find_parent(class_="citation-links") is None:
                    assert urljoin(fixture.source_url, a["href"]) in observed.raw
        assert "Open figure viewer" not in markdown and "Google Scholar" not in markdown


def test_paired_rsc_figure_keeps_viewer_only_caption_paragraph(tmp_path):
    fixture = golden_corpus_fixture_for_doi("10.1039/c4sc02365j")
    soup = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    figure = soup.select_one(".fig-section[data-id]:has(.fig-label)")
    viewer = soup.find(class_="fig-modal", attrs={"content-id": figure["data-id"]})
    caption = figure.select_one(".fig-caption")
    alternate = viewer.select_one(".fig-caption")
    assert alternate == caption
    original = next(t.strip() for t in caption.strings if len(t.strip()) > 30)
    note = soup.new_tag("p")
    note.string = "The inset shows the precursor used for this reaction."
    alternate.insert(0, note)
    client = _replay_client(tmp_path, fixture.sample, str(soup))
    article = client.fetch_result(
        fixture.doi, {"doi": fixture.doi}, None, asset_profile="body"
    ).article
    rendered = article.to_ai_markdown(asset_profile="body", max_tokens="full_text")
    assert rendered.count(original) == rendered.count(note.string) == 1
    assert rendered.index(note.string) < rendered.index(original)
    (asset,) = [
        a
        for a in article.assets
        if a.kind == "figure" and original in (a.caption or "")
    ]
    assert asset.caption.index(note.string) < asset.caption.index(original)


def test_reference_search_controls_keep_independent_bibliographic_link(tmp_path):
    fixture = golden_corpus_fixture_for_doi(DOI)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    entry = source.select_one(".js-splitview-ref-list .ref:has(.crossref-doi)")
    panel = entry.select_one(".citation-links")
    control = panel.select_one(".crossref-doi > a")
    journal = entry.select_one(".source").get_text(strip=True)
    source_link = source.new_tag("a", href="/datasets/replication")
    source_link.string = "Replication data"
    control.insert_after(source_link)
    control.insert_after(" See also ")
    client = _replay_client(tmp_path, fixture.sample, str(source))
    article = client.fetch_result(DOI, {"doi": DOI}, None, asset_profile="body").article
    doi = urlsplit(control["href"]).path.lstrip("/")
    reference = next(ref for ref in article.references if ref.doi == doi)
    url = urljoin(fixture.source_url, source_link["href"])
    assert (
        reference.raw.index(journal)
        < reference.raw.index("See also")
        < reference.raw.index(url)
    )
    rendered = article.to_ai_markdown(include_refs="all", max_tokens="full_text")
    assert rendered.count(url) == 1
    assert control.get_text(strip=True) not in reference.raw
    assert "Google Scholar" not in rendered


def test_crystal_structure_lookup_preserves_the_public_client_name_offline(tmp_path):
    from urllib.parse import parse_qsl

    from paper_fetch.cli.reextract import offline_context
    from paper_fetch.delivery.contracts import FetchExecutionOptions
    from paper_fetch.models.segments import Link, walk_content
    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.source_snapshot import SourceSnapshotBundle
    from tests.support.verification.source_audit import audit_source

    doi = "10.1039/c4sc02365j"
    fixture = golden_corpus_fixture_for_doi(doi)
    metadata = {"doi": doi, "landing_page_url": fixture.source_url}
    current = source_soup(fixture)
    client_name = current.select_one("input#ClientShortName[name=ClientShortName]")
    assert client_name["type"] == "hidden" and client_name["value"] == "RSCJ"
    for path in (fixture.raw_path, golden_criteria_asset(doi, "original.html")):
        html = path.read_text()
        source = BeautifulSoup(html, "lxml")
        (anchor,) = source.select("a.link-ccdc[href]")
        href = anchor["href"]
        assert parse_qsl(urlsplit(href).query) == [
            ("pid", "ccdc:" + anchor.get_text(strip=True)),
            ("issn", "2041-6520"),
            ("id", "doi:" + doi),
            ("sid", client_name["value"]),
        ]
        client = _replay_client(tmp_path, fixture.sample, html)
        fetched = client.fetch_result(doi, metadata, None, asset_profile="none")
        bundle = SourceSnapshotBundle.capture("rsc", doi, metadata, fetched.content)
        snapshot = BeautifulSoup(bundle.primary, "lxml")
        assert snapshot.select_one("a.link-ccdc")["href"] == href
        assert not snapshot.select("input[type=hidden]")
        with offline_context(
            tmp_path, FetchExecutionOptions(save_source_snapshot=True)
        ) as context:
            replay = context.get_clients().get("rsc")
            raw = extract_source_payload(replay, bundle, context)
            restored = replay.to_article_model(metadata, raw, context=context)
        for content, article in (
            (fetched.content, fetched.article),
            (raw.content, restored),
        ):
            assert article.metadata.license_urls == [
                "https://creativecommons.org/licenses/by/3.0/"
            ]
            (link,) = [
                item
                for section in article.sections
                if section.kind == "back_matter"
                for item in walk_content(section.segments)
                if isinstance(item, Link)
                and urlsplit(item.destination).netloc == "www.ccdc.cam.ac.uk"
            ]
            assert link.destination == href
            markdown = article.to_ai_markdown(max_tokens="full_text")
            assert markdown.count(f"[{anchor.get_text(strip=True)}]({href})") == 1
            assert not audit_source(content, article)["checks"]["issues"]
        badge = snapshot.select_one(
            ".permissionstatement-section-wrapper .license-creative-commons.hide "
            ".license-icon-wrap > a[href]"
        )
        assert urlsplit(badge["href"]).path.rstrip("/") == "/licenses/by/4.0"
        wrong = deepcopy(restored)
        wrong.metadata.license_urls[:] = [badge["href"]]
        issues = audit_source(raw.content, wrong)["checks"]["issues"]
        assert any(i["code"] == "metadata_mismatch" for i in issues)


def test_digital_discovery_keeps_symbols_heading_images_caption_and_notes(tmp_path):
    from paper_fetch.cli.reextract import offline_context
    from paper_fetch.delivery.contracts import FetchExecutionOptions
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import MathInline, ObjectEmbed, walk_content
    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.source_snapshot import SourceSnapshotBundle
    from tests.support.replay import freeze_reading_artifacts
    from tests.support.verification.source_audit import audit_source
    from tests.support.verification.source_coverage import source_elements

    doi = "10.1039/d3dd00117b"
    (record,) = json.loads(
        golden_criteria_asset(doi, "acquisition/provenance.json").read_text()
    )["records"]
    html = golden_criteria_asset(doi, record["body_file"]).read_bytes()
    assert hashlib.sha256(html).hexdigest() == record["sha256"]
    page = BeautifulSoup(html.decode(), "lxml")
    paths = {id(node): path for path, node in source_elements(page)}
    sample = dict(
        golden_criteria_sample_for_doi(doi), landing_url=record["requested_url"]
    )
    client = _replay_client(tmp_path, sample, html.decode())
    metadata = {"doi": doi, "landing_page_url": sample["landing_url"]}
    result = client.fetch_result(doi, metadata, None, asset_profile="none")
    article = article_from_payload(json.loads(result.article.to_json()))
    bundle = SourceSnapshotBundle.capture("rsc", doi, metadata, result.content)
    assert bundle.primary == html and not bundle.resources
    with offline_context(
        tmp_path, FetchExecutionOptions(save_source_snapshot=True)
    ) as ctx:
        replay = ctx.get_clients().get("rsc")
        raw = extract_source_payload(replay, bundle, ctx)
        restored = replay.to_article_model(metadata, raw, context=ctx)
    assert article.sections == result.article.sections == restored.sections
    assert article.references == result.article.references == restored.references
    assert (
        article.object_registry
        == result.article.object_registry
        == restored.object_registry
    )

    files, checks = freeze_reading_artifacts(
        restored, tmp_path / "readings", "all", root=tmp_path, operation="index"
    )
    assert not checks.issues and not checks.publication.issues
    body = files["body.md"]
    objects = json.loads(files["objects.json"])["objects"]
    indexed = {entry["object_id"]: entry for entry in objects}
    sections = {
        s["section_id"]: s for s in json.loads(files["sections.json"])["sections"]
    }

    assert not audit_source(raw.content, restored)["checks"]["issues"]
    symbols = page.select(
        ".article-section-wrapper span.mathFormula:empty + math > mi:only-child"
    )
    assert [symbol.get_text() for symbol in symbols] == ["𝓁"] * 48
    converted = [
        part
        for section in article.sections
        for part in walk_content(section.segments)
        if isinstance(part, MathInline)
    ]
    assert [(n.latex, n.degraded) for n in converted] == [
        (r"\mathcal{l}", False)
    ] * len(symbols)
    assert body.count(rb"\mathcal{l}") == len(symbols)
    assert article.quality.semantic_losses.formula_missing_count == 0
    assert b"Formula unavailable" not in body
    assert sum(entry["kind"] == "formula" for entry in objects) == 95

    # The first two headings each use one URL for two different source nodes.
    headings = page.select("h4.section-title:has(img)")
    assert [heading["id"] for heading in headings] == [
        "47307738",
        "47307740",
        "47307899",
    ]
    for heading, roles in zip(
        headings, [["image", "formula"], ["image", "formula"], ["formula"]], strict=True
    ):
        images = heading.select("img.content-image")
        assert len({img["data-src"] for img in images}) == 1
        (section,) = [
            s for s in article.sections if page.select_one(s.source_selector) is heading
        ]
        embeds = [n for n in section.rich_heading if isinstance(n, ObjectEmbed)]
        assert [n.role for n in embeds] == roles
        assert len({n.object_id for n in embeds}) == len(images)
        line = sections[section.section_id]
        assert line["level"] == 4
        for embed, image in zip(embeds, images, strict=True):
            obj = indexed[embed.object_id]
            assert obj["section_id"] == section.section_id
            assert paths[id(image)] in [
                o["source"]["node_path"] for o in obj["origins"]
            ]
            (mark,) = [m for m in obj["occurrences"] if m["role"] == "inline_media"]
            assert (
                line["start_byte"]
                <= mark["start_byte"]
                < mark["end_byte"]
                <= line["end_byte"]
            )
            assert body[mark["start_byte"] : mark["end_byte"]].decode()

    (figure,) = [o for o in objects if o["reference_targets"] == ["fig6"]]
    (formula,) = [o for o in objects if o["parent_role"] == "caption"]
    assert formula["parent_object_id"] == figure["object_id"]
    (caption,) = [m for m in figure["occurrences"] if m["role"] == "description"]
    (mark,) = formula["occurrences"]
    assert (
        caption["start_byte"]
        <= mark["start_byte"]
        < mark["end_byte"]
        <= caption["end_byte"]
    )
    notes = page.select(".footnote-section-wrapper > .fn[content-id]")
    assert [n["content-id"] for n in notes] == ["fn1", "fn2"]
    (section,) = [s for s in article.sections if s.heading == "Footnotes"]
    assert section.kind == "back_matter"
    assert [n.source.node_path for n in section.segments] == [
        paths[id(tag)] for note in notes for tag in (note, note.p)
    ]
    assert b"IIS-1845922, OAC-1910213" in body
