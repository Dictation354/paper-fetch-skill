from __future__ import annotations

import re
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from zipfile import ZipFile

import pytest
from bs4 import BeautifulSoup

from paper_fetch.providers.browser_runtime import types as browser_types
from tests.golden_corpus import (
    build_article_from_fixture,
    golden_corpus_fixture_for_doi,
)
from tests.golden_criteria import golden_criteria_asset, golden_criteria_dir_for_doi
from tests.support.reviewed_publisher_content import _words

AIP_STRUCTURE_DOI = "10.1063/5.0129134"
AIP_TABLE_FORMULA_DOI = "10.1063/5.0188905"


@pytest.mark.parametrize(
    "archive,success",
    [
        ("original.html", True),
        ("acquisition/known-gaps-2026-09-16/000-browser_rendered_dom.html", True),
        ("acquisition/primary-refresh-2026-11-29/original.html", True),
        ("acquisition/primary-refresh-2026-11-29/original.html", False),
    ],
)
def test_aip_supplement_download_merges_with_article_control(
    archive, success, tmp_path, monkeypatch
):
    from paper_fetch.models.codec import envelope_from_payload
    from paper_fetch.providers.aip import AipClient
    from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
    from tests.support.replay import freeze_reading_artifacts
    from tests.support.reviewed_block_provider_paths import _fetch_through_service

    fixture = golden_corpus_fixture_for_doi(AIP_STRUCTURE_DOI)
    folder = golden_criteria_dir_for_doi(fixture.doi)
    html = (folder / archive).read_text()
    source = BeautifulSoup(html, "lxml")
    (control,) = source.select(".widget-ArticleDataSupplements .dataSuppLink a[href]")
    url = urljoin(fixture.source_url, control["href"])
    responses = {}
    for image in source.select(".fig-section .graphic-wrap img"):
        preview = image["src"]
        path = folder / "body_assets" / Path(urlsplit(preview).path).name
        responses[preview] = http_response(preview, path.read_bytes(), "image/jpeg")
    # Replay the original HTML and archived previews. Only the ZIP is synthetic.
    if success:
        data = BytesIO()
        with ZipFile(data, "w") as package:
            package.writestr("supplement.txt", b"simulated attachment\n" * 128)
        responses[url] = http_response(url, data.getvalue(), "application/zip")
    transport = FixtureHtmlTransport(responses)
    client = AipClient(transport, {})
    metadata = {
        "doi": fixture.doi,
        "title": fixture.title,
        "landing_page_url": fixture.source_url,
    }
    from tests.support.silverchair import build_html_payload

    raw = build_html_payload(client, html, fixture.source_url, metadata)
    (extracted,) = [
        a for a in raw.content.extracted_assets if a["kind"] == "supplementary"
    ]
    assert source.select_one(extracted["anchor_key"]) is control
    assert extracted["source_href"] == control["href"]
    monkeypatch.setattr(client, "fetch_raw_fulltext", lambda *a, **kw: raw)
    monkeypatch.setattr(client, "_direct_http_asset_mode", lambda _: True)
    result = _fetch_through_service(
        client,
        fixture,
        metadata,
        output_dir=tmp_path,
        asset_profile="all",
    )
    envelope = envelope_from_payload(result.to_dict())
    article = envelope.article
    artifacts, delivery = freeze_reading_artifacts(
        article, tmp_path / "reading", "all", root=tmp_path
    )
    report = evaluate_fetch_acceptance(
        envelope,
        asset_profile="all",
        expected_doi=fixture.doi,
        delivery_checks=delivery.publication,
    )
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert len(article.assets) == 5
    figures = [a for a in article.assets if a.kind == "figure"]
    assert [a.anchor_key for a in figures] == [f"f{i}:image-1" for i in range(1, 5)]
    for i, figure in enumerate(figures, 1):
        assert markdown.count(f"![Figure {i}]({figure.path})") == 1
    (asset,) = [a for a in article.assets if a.kind == "supplementary"]
    (indexed,) = envelope.supplementary.assets
    assert asset.anchor_key == indexed["anchor_key"] == extracted["anchor_key"]
    assert asset.source_href == indexed["source_href"] == control["href"]
    assert asset.original_url == url
    assert sum(call["url"] == url for call in transport.calls) == 1
    assert (
        f"See the [supplementary material]({asset.path or url}) for Figs. S1–S4"
        in markdown
    )
    if success:
        path = Path(asset.path)
        assert path.name == "125205_1_epaps.zip"
        assert path.read_bytes() == data.getvalue()
        label = control.get_text(" ", strip=True)
        assert markdown.count(f"[{label}]({asset.path})") == 1
        assert path.name in artifacts["body.md"].decode()
        assert not delivery.issues
        assert url not in markdown
        assert not article.quality.asset_failures
        assert report.asset.supplementary.failed == 0
        assert report.asset.local == report.asset.discovered == 5
        assert "missing_path" not in report.asset.failure_codes
        assert report.overall == "complete", report
    else:
        assert not asset.path
        (failure,) = article.quality.asset_failures
        assert failure["status"] == 404 and failure["source_url"] == url
        assert failure["anchor_key"] == asset.anchor_key
        assert report.asset.supplementary.failed == 1
        assert report.overall == "degraded"


def test_real_aip_ion_pump_figure_identity_and_caption() -> None:
    article = build_article_from_fixture(
        golden_corpus_fixture_for_doi(AIP_STRUCTURE_DOI)
    )
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )
    # original.html .fig[data-id=f1]. Compare the complete stable CDN identity;
    # the archived query contains an expiring publisher signature.
    image = re.search(r"!\[Figure 1\]\(([^)]+)\)", markdown)
    assert image
    figure = next(
        a for a in article.assets if a.kind == "figure" and a.path == image.group(1)
    )
    parsed = urlsplit(figure.download_url)
    assert parsed.scheme == "https"
    assert parsed.netloc == "aipp.silverchair-cdn.com"
    assert (
        parsed.path
        == "/aipp/content_public/journal/adv/12/12/10.1063_5.0129134/2/m_125205_1_f1.jpeg"
    )
    assert "Image of the ion pump with the adapter" in figure.caption
    assert "Reactions taking place at the working electrode" in figure.caption
    assert markdown.index(image.group(0)) < markdown.index(
        "Image of the ion pump with the adapter"
    )


def test_real_aip_energy_equations_and_lattice_parameter_table() -> None:
    article = build_article_from_fixture(
        golden_corpus_fixture_for_doi(AIP_TABLE_FORMULA_DOI)
    )
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )
    source = BeautifulSoup(
        golden_criteria_asset(AIP_TABLE_FORMULA_DOI, "original.html").read_bytes(),
        "lxml",
    )
    equations = re.findall(r"(?ms)^\$\$\n(.*?)\n\$\$\n\n(\(\d+\))$", markdown)
    # The source encloses each of the first two definitions in one MathML matrix cell.
    for number, expected in [
        (1, r"E = \sum\limits_{i}\varepsilon_{i},"),
        (2, r"\varepsilon_{i} = F({\varphi_{i}^{(1)},\ldots,\varphi_{i}^{(p)}}),"),
    ]:
        native = source.find(id=f"jumplink-d{number}")
        assert native.select_one("math mtable mtr mtd")
        expression, label = equations[number - 1]
        assert (
            label
            == native.parent.select_one(":scope > .label").get_text(strip=True)
            == f"({number})"
        )
        assert expression == r"\begin{matrix} {" + expected + r"} \end{matrix}"
    table = next(
        t
        for t in BeautifulSoup(markdown, "lxml").select("table")
        if "Lattice parameter" in t.get_text()
    )
    top, lower = table.select("thead tr")
    assert [
        (c.get_text(strip=True), c.get("rowspan"), c.get("colspan"))
        for c in top.select("th")
    ] == [
        ("Method", "2", None),
        ("Lattice parameter", None, "3"),
        ("Max relative error against Expt. (%)", "2", None),
    ]
    assert [c.get_text() for c in lower.select("th")] == [
        r"${a/b}(\text{Å})$",
        r"$c(\text{Å})$",
        "γ (deg)",
    ]
    assert lower.select_one("th strong em").get_text() == "γ"
    actual = [
        [c.get_text() for c in row.select("td")] for row in table.select("tbody tr")
    ]
    native_table = next(
        t
        for t in source.select(".table-overflow > table")
        if "Lattice parameter" in t.get_text()
    )
    assert actual == [
        [" ".join(c.get_text().split()) for c in row.select("td")]
        for row in native_table.select("tbody tr")
    ]
    assert actual[0] == [
        "ACE potential relaxation",
        "3.115 58",
        "4.981 53",
        "120",
        "0.116",
    ]
    assert actual[2] == [
        "DFT relaxation (PBEsol)",
        "3.112 88",
        "4.982 47",
        "120",
        "0.032",
    ]
    assert actual[-1] == ["Experiment64", "3.111 97", "4.980 89", "120", "0"]
    assert table.select_one('tbody tr:last-child td a[href$="#c64"] sup').text == "64"


def test_original_aip_alt_and_modal_caption_variants_render_once():
    doi = AIP_TABLE_FORMULA_DOI
    soup = BeautifulSoup(
        golden_criteria_asset(doi, "original.html").read_text(), "lxml"
    )
    article = build_article_from_fixture(golden_corpus_fixture_for_doi(doi))
    markdown = article.to_ai_markdown(asset_profile="body", max_tokens="full_text")
    rendered = _words(markdown)
    for figure_id, anchor in [
        (
            "f1",
            "Room temperature thermal conductivities of different materials vs their electronic bandgaps",
        ),
        ("f5", "The effects of biaxial strains on thermal conductivities of"),
    ]:
        figure = soup.select_one(f'.fig-section[data-id="{figure_id}"]')
        modal = soup.select_one(f'.fig-modal[content-id="{figure_id}"]')
        assert anchor in figure.img["alt"]
        assert anchor in modal.select_one(".fig-caption").get_text()
        caption = figure.select_one(".fig-caption")
        for formula in caption.select(".inline-formula"):
            formula.replace_with("FORMULA")
        for run in caption.get_text(" ", strip=True).split("FORMULA"):
            if len(_words(run)) > 20:
                assert _words(run) in rendered
        assert rendered.count(_words(anchor)) == 1
    assert "Refer to the image caption for details" not in markdown


def test_abstract_only_capture_routes_to_same_article_pdf(tmp_path):
    import hashlib
    from types import SimpleNamespace
    from unittest.mock import Mock

    from paper_fetch.providers._pdf_common import pdf_fetch_result_from_bytes
    from paper_fetch.providers.aip import AipClient
    from tests.support._browser_workflow_deps import install_browser_workflow_deps
    from tests.support.canonical_content import source_prose_blocks, source_soup

    doi = "10.1063/1.39658"
    fixture = golden_corpus_fixture_for_doi(doi)
    soup = source_soup(fixture)
    assert source_prose_blocks(fixture, soup) == []
    assert soup.select_one("meta[name=citation_doi]")["content"] == doi
    pdf_url = soup.select_one("meta[name=citation_pdf_url]")["content"]
    pdf = golden_corpus_fixture_for_doi(doi, historical=True).raw_path.read_bytes()
    page = browser_types.BrowserFetchedHtml(
        source_url=fixture.source_url,
        final_url=fixture.source_url,
        html=fixture.raw_path.read_text(),
        title=fixture.title,
        summary="",
        response_status=200,
        response_headers={"content-type": "text/html"},
        browser_context_seed={},
    )
    runtime = browser_types.BrowserRuntimeConfig(
        provider="aip",
        doi=doi,
        artifact_dir=tmp_path,
        headless=True,
        user_agent=None,
    )

    def download(candidates, *, request, **kwargs):
        assert candidates[0] == pdf_url
        assert request.expected_identity["doi"] == doi
        return pdf_fetch_result_from_bytes(
            artifact_dir=None,
            source_url=pdf_url,
            final_url=pdf_url,
            pdf_bytes=pdf,
            expected_identity=request.expected_identity,
        )

    client = AipClient(None, {})
    browser_pdf = Mock(side_effect=download)
    install_browser_workflow_deps(
        client,
        load_runtime_config=Mock(return_value=runtime),
        ensure_runtime_ready=Mock(),
        fetch_html_with_browser=Mock(return_value=page),
        warm_browser_context=Mock(return_value=SimpleNamespace(seed={})),
        fetch_pdf_with_browser=browser_pdf,
    )
    metadata = {
        "doi": doi,
        "title": fixture.title,
        "landing_page_url": fixture.source_url,
    }
    payload = client.fetch_raw_fulltext(doi, metadata)
    browser_pdf.assert_called_once()
    assert payload.content.source_url == pdf_url
    assert payload.content.body == pdf
    converted = payload.content.markdown_text
    article = client.to_article_model(metadata, payload)
    assert article.source == "aip_pdf" and article.doi == doi
    assert article.sections[0].text == converted
    delivered = article.to_ai_markdown(max_tokens="full_text").split(
        f"# {fixture.title}\n", 1
    )[1]
    assert (
        hashlib.sha256(delivered.encode()).hexdigest()
        == fixture.load_expected()["pdf_body_sha256"]
    )


def test_archived_aip_reading_columns_round_trip_with_notes_keywords_and_reference_links():
    from urllib.parse import urljoin

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers.aip import AipClient
    from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
    from tests.support.markdown_presentation import visible_markdown

    client = AipClient(None, {})
    for doi in (AIP_STRUCTURE_DOI, AIP_TABLE_FORMULA_DOI, "10.1063/5.0260731"):
        fixture = golden_corpus_fixture_for_doi(doi)
        originals = [fixture.raw_path]
        older = fixture.raw_path.parents[2] / "original.html"
        if older.exists():
            originals.append(older)
        for path in originals:
            html = path.read_text()
            soup = BeautifulSoup(html, "lxml")
            body = soup.select_one(".article-body")
            source = fixture.source_url
            md, fields = client.extract_markdown(html, source, metadata={"doi": doi})
            payload = RawFulltextPayload(
                provider="aip",
                content=ProviderContent(
                    route_kind="html",
                    source_url=source,
                    content_type="text/html",
                    body=html.encode(),
                    markdown_text=md,
                    extracted_assets=fields["extracted_assets"],
                    body_sections=fields.pop("body_sections"),
                    diagnostics={
                        "extraction": fields,
                        "availability_diagnostics": fields["availability_diagnostics"],
                    },
                ),
            )
            current = client.to_article_model({"doi": doi}, payload)
            encoded = article_from_payload(current.to_dict())
            if doi == AIP_TABLE_FORMULA_DOI:
                statement = body.select_one(
                    ".permissionstatement-section-wrapper > .copyright-statement"
                )
                url = "https://creativecommons.org/licenses/by/4.0/"
                assert f"license ({url})" in statement.get_text()
                assert not statement.select("a[href]")
                assert encoded.metadata.license_urls == [url]
            markdown = encoded.to_ai_markdown(
                include_refs="all", asset_profile="all", max_tokens="full_text"
            )
            assert markdown == current.to_ai_markdown(
                include_refs="all", asset_profile="all", max_tokens="full_text"
            )
            expected_headings = body.select(
                ".widget-ArticleFulltext h2.jumplink-heading, .widget-ArticleFulltext h3.jumplink-heading, .widget-ArticleFulltext h4.section-title"
            )
            expected_headings = [
                n
                for n in expected_headings
                if n.get("id") and not n.css.match(".backreferences-title")
            ]
            expected_by_id = {
                "#" + heading.css.escape(heading["id"]): int(heading.name[1])
                for heading in expected_headings
            }
            observed = [
                (section.source_selector, section.level)
                for section in encoded.sections
                if section.heading and section.source_selector in expected_by_id
            ]
            assert observed == list(expected_by_id.items())
            notice = body.find(
                "h2", attrs={"data-section-title": "SUPPLEMENTARY MATERIAL"}
            )
            assert (
                next(
                    s.kind
                    for s in encoded.sections
                    if s.source_selector == "#" + notice.css.escape(notice["id"])
                )
                == "supplementary"
            )
            for section in encoded.sections:
                assert (
                    section.source_selector
                    and soup.select_one(section.source_selector) is not None
                )
            notes = " ".join(
                s.text for s in encoded.sections if s.kind == "front_matter"
            )
            for note in soup.select(
                ".widget-ArticleTopInfo .wi-footnotes .article-footnote"
            ):
                for piece in note.stripped_strings:
                    assert _words(piece) in _words(visible_markdown(notes)), (
                        doi,
                        piece,
                    )
                for link in note.select("a[href]"):
                    if link["href"].startswith("mailto:"):
                        assert link["href"] in notes
            topics = body.select(
                ".article-metadata-taxonomies > .content-metadata:has(> .article-metadata-taxonomies-title) > a[href]"
            )
            assert all(
                t.get_text(" ", strip=True) in encoded.metadata.keywords for t in topics
            )
            citations = body.select(".ref-list .ref .mixed-citation")
            for node, ref in zip(citations, encoded.references, strict=True):
                for link in node.select("a[href]"):
                    if link.find_parent(class_="citation-links") is None:
                        assert urljoin(source, link["href"]) in ref.raw, (
                            doi,
                            link["href"],
                        )
            for viewer in body.select("#articlefulltext_figshare figshare-widget"):
                for link in viewer.select(
                    'nav[aria-label="Figshare"] a[aria-label][href]'
                ):
                    assert link["href"] in markdown
                for name in viewer.select(
                    "header span.frontend-filesViewer-inlineMode-header-module__fileName--l1HGx"
                ):
                    assert name.get_text(strip=True) in visible_markdown(markdown)
            controls = body.select(
                ".graphic-wrap .fig-orig a, .fig-modal > .close-reveal-modal, .citation-links a"
            )
            assert controls
            assert all(
                x not in markdown
                for x in (
                    "Open figure viewer",
                    "Download slide",
                    "Google Scholar",
                    "Search ADS",
                    "Showing 1/2:",
                )
            )
            assert all(
                s.get_text(strip=True) not in markdown.split("\n\n")
                for s in body.select(
                    ".permissionstatement-section-wrapper > .copyright-holder"
                )
            )


def test_paired_silverchair_figures_keep_unique_viewer_content_in_order(tmp_path):
    from dataclasses import replace

    from paper_fetch.models.codec import article_from_payload
    from tests.support.markdown_presentation import visible_markdown

    for doi in (AIP_TABLE_FORMULA_DOI, "10.1098/rsif.2019.0334"):
        fixture = golden_corpus_fixture_for_doi(doi)
        source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
        owner = source.select_one(".fig-section[data-id]")
        viewer = source.select_one(f'.fig-modal[content-id="{owner["data-id"]}"]')
        caption = viewer.select_one("figure > .fig-caption")
        original = owner.select_one(".fig-caption p")
        anchor = next(t.strip() for t in original.strings if len(t.strip()) > 35)
        assert anchor in caption.get_text()
        # The archive repeats the caption. This variant adds a distinct
        # opening paragraph and a note alongside the paired figure.
        extra = source.new_tag("p")
        extra.string = "Measurement uncertainty in this panel is shown by shading."
        caption.insert(0, extra)
        note = source.new_tag("p")
        note.string = "The second axis uses the same calibration."
        viewer.figure.insert_after(note)
        path = tmp_path / "article.html"
        path.write_text(str(source))
        binding = dict(fixture.baseline_input, path=str(path))
        article = build_article_from_fixture(
            replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
        )
        article = article_from_payload(article.to_dict())
        output = visible_markdown(
            article.to_ai_markdown(
                include_refs="all", asset_profile="body", max_tokens="full_text"
            )
        )
        expected = [
            " ".join(text.split()) for text in (extra.string, anchor, note.string)
        ]
        for text in expected:
            assert output.count(text) == 1
        assert (
            output.index(expected[0])
            < output.index(expected[1])
            < output.index(expected[2])
        )
        [figure] = [
            a
            for a in article.assets
            if a.kind == "figure"
            and a.anchor_key in {owner["data-id"], f"{owner['data-id']}:image-1"}
        ]
        assert expected[0] in figure.caption


def test_topic_panel_keeps_neighboring_note_and_link(tmp_path):
    from dataclasses import replace

    from paper_fetch.models.quality import filtered_body_sections

    fixture = golden_corpus_fixture_for_doi(AIP_STRUCTURE_DOI)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    panel = source.select_one(".article-metadata-taxonomies > .content-metadata")
    topics = [a.get_text(strip=True) for a in panel.select(":scope > a[href]")]
    note = source.new_tag("p")
    note.string = "Additional classification details accompany the source data."
    link = source.new_tag("a", href="https://example.org/classification")
    link.string = "Classification protocol"
    panel.append(note)
    panel.append(link)
    path = tmp_path / "original.html"
    path.write_text(str(source))
    sample = dict(
        fixture.sample, baseline_input=dict(fixture.baseline_input, path=str(path))
    )
    article = build_article_from_fixture(replace(fixture, sample=sample))
    assert article.metadata.keywords == topics
    (section,) = (s for s in article.sections if note.string in s.text)
    assert section.kind == "front_matter" and section not in filtered_body_sections(
        article.sections
    )
    markdown = article.to_ai_markdown(max_tokens="full_text")
    assert markdown.count(note.string) == 1
    assert markdown.index(note.string) < markdown.index(
        f"[{link.string}]({link['href']})"
    )


@pytest.mark.parametrize("viewer_note", [False, True])
def test_aip_basis_set_table_preserves_card_roles_and_distinct_viewer_note(
    viewer_note, tmp_path
):
    import json

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers.aip import AipClient
    from tests.support.markdown_presentation import markdown_soup, visible_markdown
    from tests.support.replay import freeze_reading_artifacts
    from tests.support.silverchair import build_html_payload

    fixture = golden_corpus_fixture_for_doi("10.1063/5.0260731")
    html = fixture.raw_path.read_text()
    page = BeautifulSoup(html, "lxml")
    wrapper = page.select_one(".article-body .table-wrap")
    original = wrapper.select_one(".table-overflow > table")
    popup = wrapper.select_one(".table-modal")

    def rows(table):
        return [
            [" ".join(c.get_text().split()) for c in tr.select("th,td")]
            for tr in table.select("tr")
        ]

    expected = rows(original)
    assert expected == rows(popup.table)
    assert expected[-1] == ["aug-cc-pVQZ (aQZ)", "5s4p3d2f", "46"]
    assert not wrapper.select(".table-note, .table-wrap-foot")
    value = "The last column counts basis functions per hydrogen atom."
    if viewer_note:
        note = page.new_tag("p", attrs={"class": "table-note"})
        note.string = value
        popup.append(note)
        html = str(page)
    client = AipClient(None, {})
    metadata = {"doi": fixture.doi}
    payload = build_html_payload(client, html, fixture.source_url, metadata)
    article = article_from_payload(client.to_article_model(metadata, payload).to_dict())
    credits = {c.record_id: c for c in article.metadata.contributions}
    cards = page.select(".widget-ArticleTopInfo .wi-authors .info-card-author")
    assert len(cards) == 6
    for card, person in zip(cards, article.metadata.author_records, strict=True):
        name = card.select_one(".info-card-name")
        for marker in name.select(".info-card-footnote"):
            marker.decompose()
        assert person.display_name == name.get_text(" ", strip=True)
        role = card.select_one(".info-card-role").get_text(" ", strip=True)
        [credit] = [
            credits[k] for k in person.contribution_ids if credits[k].role == "role"
        ]
        assert credit.author_ids == [person.author_id]
        assert visible_markdown(credit.source_text) == role
    files, _ = freeze_reading_artifacts(article, tmp_path, "body", root=tmp_path)
    [table] = [
        o for o in json.loads(files["objects.json"])["objects"] if o["kind"] == "table"
    ]
    [part] = table["parts"]
    [grid] = [r for r in table["occurrences"] if r["role"] == "table_body"]
    assert grid["part_id"] == part["part_id"]
    body = files["body.md"]
    saved = body[grid["start_byte"] : grid["end_byte"]].decode()
    assert rows(markdown_soup(saved).table) == expected
    notes = [r for r in table["occurrences"] if r["role"] == "note"]
    assert len(notes) == body.count(value.encode()) == int(viewer_note)
    if viewer_note:
        [mark] = notes
        assert grid["end_byte"] <= mark["start_byte"]
        assert body[mark["start_byte"] : mark["end_byte"]].decode() == value


def _read_aip_archive(doi, tmp_path):
    import hashlib
    import json

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.providers.aip import AipClient
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.source_snapshot import SourceSnapshotBundle
    from tests.support._paper_fetch_support import FixtureHtmlTransport
    from tests.support.replay import freeze_reading_artifacts
    from tests.support.silverchair import build_html_payload
    from tests.support.verification.source_audit import audit_source

    provenance = golden_criteria_asset(doi, "acquisition/provenance.json")
    [record] = json.loads(provenance.read_bytes())["records"]
    source = golden_criteria_asset(doi, record["body_file"]).read_bytes()
    assert hashlib.sha256(source).hexdigest() == record["sha256"]
    page = BeautifulSoup(source.decode(), "lxml")
    assert page.select_one("meta[name=citation_doi]")["content"] == doi
    url = record["final_url"]
    metadata = {"doi": doi, "landing_page_url": url}
    offline = FixtureHtmlTransport({})
    with RuntimeContext(env={}, transport=offline, asset_profile="none") as ctx:
        client = AipClient(offline, {})
        raw = build_html_payload(client, source.decode(), url, metadata)
        original = client.to_article_model(metadata, raw, context=ctx)
        article = article_from_payload(json.loads(original.to_json()))
        bundle = SourceSnapshotBundle.capture("aip", doi, metadata, raw.content)
        assert bundle.primary == source
        replay = extract_source_payload(client, bundle, ctx)
        restored = client.to_article_model(metadata, replay, context=ctx)
    assert not offline.calls
    assert article.sections == original.sections == restored.sections
    assert article.references == original.references == restored.references
    assert (
        article.object_registry == original.object_registry == restored.object_registry
    )
    assert not audit_source(raw.content, article)["checks"]["issues"]
    declared = page.select(
        '.permissionstatement-section-wrapper a[href*="creativecommons.org/licenses/"]'
    )
    [license_url] = {a["href"] for a in declared}
    assert (
        article.metadata.license_urls == restored.metadata.license_urls == [license_url]
    )
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "all", root=tmp_path, operation="index"
    )
    assert not checks.issues and not checks.publication.issues
    index = json.loads(files["objects.json"])["objects"]
    assert [entry["object_id"] for entry in index] == list(
        article.object_registry.objects
    )
    return page, url, article, files["body.md"], index


def _occurrence(body, entry, role):
    [span] = [item for item in entry["occurrences"] if item["role"] == role]
    assert span["section_id"] == entry["section_id"]
    return body[span["start_byte"] : span["end_byte"]].decode()


def test_aip_chaos_mathjax_captions_and_unlinked_supplement_notice(tmp_path):
    from paper_fetch.models.segments import MathInline, walk_content
    from paper_fetch.providers.supplementary import _html_assets, _material_inputs

    page, url, article, body, index = _read_aip_archive("10.1063/5.0143190", tmp_path)
    assert len(article.metadata.author_records) == 2
    assert len(article.references) == 125
    figures = page.select(".fig-section[data-id]")
    assert len(figures) == 9
    for fig, entry, count in zip(
        figures, index[:-1], [4, 7, 3, 7, 7, 8, 12, 25, 7], strict=True
    ):
        obj = article.object_registry.objects[entry["object_id"]]
        assert obj.reference_targets == (fig["data-id"],)
        other = page.select_one(f'.fig-modal[content-id="{fig["data-id"]}"]')
        primary, modal = [box.select_one("figcaption > p") for box in (fig, other)]
        math = "mjx-assistive-mml > math"
        assert len(primary.select(math)) == len(modal.select(math)) == count
        assert [n.get_text() for n in primary.select(math)] == [
            n.get_text() for n in modal.select(math)
        ]
        [caption] = obj.rich_caption
        formulas = [
            n.latex for n in walk_content([caption]) if isinstance(n, MathInline)
        ]
        assert len(formulas) == count
        text = _occurrence(body, entry, "description")
        assert all(latex in text for latex in formulas)
    fourth = _occurrence(body, index[3], "description")
    assert fourth.count(r"Bifurcation diagram for the steady state $E^{\ast}$") == 1
    notice, listing = [
        section for section in article.sections if section.kind == "supplementary"
    ]
    title = page.select_one(notice.source_selector)
    [paragraph] = page.select(f'[data-section-parent-id="{title["id"]}"] > p')
    assert not paragraph.find("a")
    assert notice.text == paragraph.get_text(" ", strip=True)
    assert body.count(notice.text.encode()) == 1
    assert (
        index[-1]["kind"] == "attachment"
        and index[-1]["section_id"] == listing.section_id
    )
    [control] = page.select(".widget-ArticleDataSupplements .dataSuppLink a[href]")
    endpoint = urljoin(url, control["href"])
    assert endpoint in _occurrence(body, index[-1], "attachment")
    assert body.count(endpoint.encode()) == 1
    records, failures = _html_assets(_material_inputs(str(page), url), "aip")
    assert not failures and [row["source_href"] for row in records] == [control["href"]]
    main = article.to_ai_markdown(asset_profile="body", max_tokens="full_text")
    assert notice.text not in main and endpoint not in main


def test_aip_jap_table_viewers_inline_images_and_appendix(tmp_path):
    from paper_fetch.models.segments import (
        Link,
        ListBlock,
        MathInline,
        Text,
        walk_content,
    )
    from tests.support.markdown_presentation import markdown_soup

    page, _, article, body, index = _read_aip_archive("10.1063/5.0299305", tmp_path)
    assert len(article.metadata.author_records) == 6
    assert len(article.references) == 141
    entries = [entry for entry in index if entry["kind"] == "table"]
    sources = page.select(".widget-ArticleFulltext .table-wrap")
    sizes = [52, 24, 27, 28, 80, 36, 12, 18, 25, 35]
    for i, (wrapper, entry, size) in enumerate(
        zip(sources, entries, sizes, strict=True), 1
    ):
        obj = article.object_registry.objects[entry["object_id"]]
        assert (
            obj.reference_targets
            == (wrapper.select_one(".table-wrap-title")["id"],)
            == (f"t{i}",)
        )
        [part] = obj.parts
        cells = [c for group in part.groups for row in group.rows for c in row]
        primary = wrapper.select_one(".table-overflow > table").select("td,th")
        assert len(cells) == len(primary) == size
        if i == 1:
            target = primary[24].a["data-modal-source-id"].split()
            assert (
                target
                == wrapper.select_one(".table-modal xref[rid='c25 c34 c35']")[
                    "rid"
                ].split()
            )
            [link] = [x for x in walk_content(cells[24].content) if isinstance(x, Link)]
            assert link.target_ids == tuple(target)
        if i == 4:
            assert wrapper.select_one(".table-modal th > roman").string == "Å"
            assert primary[2].get_text(strip=True) == "RMSE F (meV/Å)"
            expected = [" ".join(c.get_text().split()) for c in primary]
            values = [
                "".join(
                    x.value for x in walk_content(cell.content) if isinstance(x, Text)
                )
                for cell in cells
            ]
            assert [" ".join(v.split()) for v in values] == expected
            grid = _occurrence(body, entry, "table_body")
            saved = markdown_soup(grid).table.select("td,th")
            assert [" ".join(c.get_text().split()) for c in saved] == expected
    content = [n for sec in article.sections for n in walk_content(sec.segments)]
    lists = page.select(".article-section-wrapper ul.list-simple")
    assert (
        [len(n.items) for n in content if isinstance(n, ListBlock)]
        == [len(group.select(":scope > li")) for group in lists]
        == [4, 7, 3]
    )
    images = page.select(".article-section-wrapper > p > img.content-image")
    figures = [entry for entry in index if entry["kind"] == "figure"]
    inline = [
        entry
        for entry in figures
        if not article.object_registry.objects[entry["object_id"]].reference_targets
    ]
    assert len(images) == len(inline) == 6 and len(figures) == 17
    for img, entry in zip(images, inline, strict=True):
        assert Path(urlsplit(img["src"]).path).name in _occurrence(
            body, entry, "inline_media"
        )
    [heading] = page.select("h3.appendix-title[id]")
    paragraphs = page.select(
        f'.article-section-wrapper[data-section-parent-id="{heading["id"]}"]'
    )
    [appendix] = [s for s in article.sections if s.kind == "appendix"]
    assert page.select_one(appendix.source_selector) is heading
    assert appendix.parent_id is None and appendix.source_heading_level == 3
    assert len(paragraphs) == 11
    math = [n for n in walk_content(appendix.segments) if isinstance(n, MathInline)]
    assert len(math) == sum(len(p.find_all("math")) for p in paragraphs) == 50
    assert all(n.latex.encode() in body for n in math)
    for profile in ("none", "body", "all"):
        output = article.to_ai_markdown(asset_profile=profile, max_tokens="full_text")
        assert output.count(heading.get_text(strip=True)) == 1
