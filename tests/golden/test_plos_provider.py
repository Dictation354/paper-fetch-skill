from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

from paper_fetch.providers.plos import (
    PlosClient,
)
from paper_fetch.reason_codes import PDF_FALLBACK
from paper_fetch.tracing import trace_event
from tests.golden_corpus import (
    build_article_from_fixture,
    golden_corpus_fixture_for_doi,
)
from tests.support._atypon_browser_workflow_provider_support import png_header
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
from tests.support.markdown_presentation import visible_markdown
from tests.support.trace import trace_facts

STRUCTURE_DOI = "10.1371/journal.pone.0263725"
TABLE_DOI = "10.1371/journal.pone.0304873"
FORMULA_DOI = "10.1371/journal.pone.0126635"
FIGURE_DOI = "10.1371/journal.pone.0015338"
SUPPLEMENTARY_DOI = "10.1371/journal.pone.0218513"
REFERENCES_DOI = "10.1371/journal.pone.0026949"
PDF_FALLBACK_DOI = "10.1371/journal.pbio.0040298"
STRUCTURE_XML_URL = "https://journals.plos.org/plosone/article/file?id=10.1371/journal.pone.0263725&type=manuscript"
FIGURE_XML_URL = "https://journals.plos.org/plosone/article/file?id=10.1371/journal.pone.0015338&type=manuscript"
PDF_FALLBACK_XML_URL = "https://journals.plos.org/plosbiology/article/file?id=10.1371/journal.pbio.0040298&type=manuscript"
PDF_FALLBACK_URL = "https://journals.plos.org/plosbiology/article/file?id=10.1371/journal.pbio.0040298&type=printable"


def _markdown_for(doi: str) -> str:
    # Replay the captured XML/PDF through today's extraction and assembly.
    return build_article_from_fixture(
        golden_corpus_fixture_for_doi(doi)
    ).to_ai_markdown(include_refs="all", asset_profile="all", max_tokens="full_text")


def test_plos_xml_route_replays_jats_fixture_as_fulltext() -> None:
    fixture = golden_corpus_fixture_for_doi(STRUCTURE_DOI)

    article = build_article_from_fixture(fixture)
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )

    assert article.source == "plos_xml"
    assert trace_facts(trace_event("fulltext", "plos_xml", "ok")) in trace_facts(
        article.trace
    )
    assert article.quality.content_kind == "fulltext"
    assert "## Abstract" in markdown
    assert "Download PDF" not in markdown


def test_plos_runtime_xml_route_fetches_and_converts_jats_fixture() -> None:
    fixture = golden_corpus_fixture_for_doi(STRUCTURE_DOI)
    transport = FixtureHtmlTransport(
        {
            STRUCTURE_XML_URL: http_response(
                STRUCTURE_XML_URL, fixture.raw_path.read_bytes(), "application/xml"
            )
        }
    )
    client = PlosClient(transport, {})

    raw_payload = client.fetch_raw_fulltext(STRUCTURE_DOI, {"doi": STRUCTURE_DOI})
    article = client.to_article_model({"doi": STRUCTURE_DOI}, raw_payload)

    assert raw_payload.content is not None
    assert raw_payload.content.route_kind == "xml"
    assert article.source == "plos_xml"
    assert article.quality.content_kind == "fulltext"
    assert trace_facts(trace_event("fulltext", "plos_xml", "ok")) in trace_facts(
        article.trace
    )


def test_plos_runtime_xml_route_follows_relative_and_signed_redirects() -> None:
    fixture = golden_corpus_fixture_for_doi(STRUCTURE_DOI)
    encoded_candidate = (
        "https://journals.plos.org/plosone/article/file"
        "?id=10.1371%2Fjournal.pone.0263725&type=manuscript"
    )
    signed_url = (
        "https://storage.googleapis.com/plos-corpus-prod/"
        "10.1371/journal.pone.0263725/1/pone.0263725.xml"
        "?X-Goog-Algorithm=GOOG4-RSA-SHA256"
        "&X-Goog-Credential=temporary-credential"
        "&X-Goog-Signature=temporary-signature"
    )
    transport = FixtureHtmlTransport(
        {
            STRUCTURE_XML_URL: http_response(
                STRUCTURE_XML_URL,
                b"",
                "text/html",
                status_code=302,
                headers={
                    "location": (
                        "/plosone/article/file"
                        "?id=10.1371%2Fjournal.pone.0263725&type=manuscript"
                    )
                },
            ),
            encoded_candidate: http_response(
                encoded_candidate,
                b"",
                "text/html",
                status_code=302,
                headers={"location": signed_url},
            ),
            signed_url: http_response(
                signed_url, fixture.raw_path.read_bytes(), "application/xml"
            ),
        }
    )
    client = PlosClient(transport, {})

    raw_payload = client.fetch_raw_fulltext(STRUCTURE_DOI, {"doi": STRUCTURE_DOI})
    article = client.to_article_model({"doi": STRUCTURE_DOI}, raw_payload)

    assert raw_payload.content is not None
    assert raw_payload.content.route_kind == "xml"
    assert article.source == "plos_xml"
    assert trace_facts(trace_event("fulltext", "plos_xml", "ok")) in trace_facts(
        article.trace
    )
    assert trace_facts(trace_event("fulltext", "plos_xml", "fail")) not in trace_facts(
        article.trace
    )
    assert "temporary-credential" not in raw_payload.content.source_url
    assert "temporary-signature" not in raw_payload.content.source_url
    assert "X-Goog-Credential=%2A%2A%2A" in raw_payload.content.source_url
    assert "X-Goog-Signature=%2A%2A%2A" in raw_payload.content.source_url


def test_plos_xml_redirect_failure_continues_to_pdf_fallback() -> None:
    fixture = golden_corpus_fixture_for_doi(PDF_FALLBACK_DOI, historical=True)
    transport = FixtureHtmlTransport(
        {
            PDF_FALLBACK_XML_URL: http_response(
                PDF_FALLBACK_XML_URL,
                b"",
                "text/html",
                status_code=302,
            ),
            PDF_FALLBACK_URL: http_response(
                PDF_FALLBACK_URL, fixture.raw_path.read_bytes(), "application/pdf"
            ),
        }
    )
    client = PlosClient(transport, {})

    raw_payload = client.fetch_raw_fulltext(PDF_FALLBACK_DOI, {"doi": PDF_FALLBACK_DOI})
    article = client.to_article_model({"doi": PDF_FALLBACK_DOI}, raw_payload)

    assert raw_payload.content is not None
    assert raw_payload.content.route_kind == PDF_FALLBACK
    assert article.source == "plos_pdf"
    assert trace_facts(trace_event("fulltext", "plos_xml", "fail")) in trace_facts(
        article.trace
    )
    assert trace_facts(
        trace_event("fulltext", "plos_pdf_fallback", "ok")
    ) in trace_facts(article.trace)
    assert any(
        "PLOS XML redirect chain was not usable" in warning
        for warning in article.quality.warnings
    )


def test_plos_pdf_fallback_route_uses_pdf_magic_and_rejects_html_wrapper() -> None:
    fixture = golden_corpus_fixture_for_doi(PDF_FALLBACK_DOI, historical=True)
    pdf_bytes = fixture.raw_path.read_bytes()

    article = build_article_from_fixture(fixture)
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )

    assert pdf_bytes.startswith(b"%PDF"), (
        "PLOS pdf_fallback fixture must preserve PDF magic bytes"
    )
    assert fixture.content_type == "application/pdf"
    assert article.source == "plos_pdf"
    assert trace_facts(
        trace_event("fulltext", "plos_pdf_fallback", "ok")
    ) in trace_facts(article.trace)
    assert "Access Denied" not in markdown
    assert "<html" not in markdown.lower(), (
        "PLOS pdf_fallback must not capture an HTML wrapper"
    )


def test_plos_runtime_pdf_fallback_rejects_html_xml_candidate() -> None:
    fixture = golden_corpus_fixture_for_doi(PDF_FALLBACK_DOI, historical=True)
    html_body = (
        b"<!doctype html><html><title>Not XML</title><body>Download PDF</body></html>"
    )
    transport = FixtureHtmlTransport(
        {
            PDF_FALLBACK_XML_URL: http_response(
                PDF_FALLBACK_XML_URL, html_body, "text/html"
            ),
            PDF_FALLBACK_URL: http_response(
                PDF_FALLBACK_URL, fixture.raw_path.read_bytes(), "application/pdf"
            ),
        }
    )
    client = PlosClient(transport, {})

    raw_payload = client.fetch_raw_fulltext(PDF_FALLBACK_DOI, {"doi": PDF_FALLBACK_DOI})
    article = client.to_article_model({"doi": PDF_FALLBACK_DOI}, raw_payload)

    assert raw_payload.content is not None
    assert raw_payload.content.route_kind == PDF_FALLBACK
    assert article.source == "plos_pdf"
    assert article.quality.content_kind == "fulltext"
    assert trace_facts(trace_event("fulltext", "plos_xml", "fail")) in trace_facts(
        article.trace
    )
    assert trace_facts(
        trace_event("fulltext", "plos_pdf_fallback", "ok")
    ) in trace_facts(article.trace)


def test_plos_markdown_review_loop_non_null_fixture_contracts() -> None:
    # markdown-review: purpose=structure doi=10.1371/journal.pone.0263725
    markdown = _markdown_for(STRUCTURE_DOI)
    assert "## Abstract" in markdown
    assert (
        "Social media usage to share information in communication journals" in markdown
    )
    assert "Download PDF" not in markdown

    # markdown-review: purpose=table doi=10.1371/journal.pone.0304873
    markdown = _markdown_for(TABLE_DOI)
    assert "Table" in markdown
    assert "lookup table technique" in markdown
    assert re.search(r"(?m)^\|.+\|$", markdown)
    assert "Article metrics" not in markdown

    # markdown-review: purpose=formula doi=10.1371/journal.pone.0126635
    markdown = _markdown_for(FORMULA_DOI)
    assert "Boussinesq-Burgers Equation" in markdown
    assert "Equation" in markdown
    assert "[Formula unavailable" not in markdown

    # markdown-review: purpose=figure doi=10.1371/journal.pone.0015338
    markdown = _markdown_for(FIGURE_DOI)
    assert "Figure Text Extraction in Biomedical Literature" in markdown
    assert "![Figure 1]" in markdown
    assert "[Formula unavailable" not in markdown
    assert markdown.count("![Formula](") == 4
    assert "Article metrics" not in markdown

    # markdown-review: purpose=supplementary doi=10.1371/journal.pone.0218513
    markdown = _markdown_for(SUPPLEMENTARY_DOI)
    assert "Supporting Information" in markdown
    assert "desiccation tolerance" in markdown
    assert "Download PDF" not in markdown

    # markdown-review: purpose=references doi=10.1371/journal.pone.0026949
    markdown = _markdown_for(REFERENCES_DOI)
    assert "## References" in markdown
    assert "Non-Hodgkin Lymphoma" in markdown
    assert "Google Scholar" not in markdown

    # markdown-review: purpose=pdf_fallback doi=10.1371/journal.pbio.0040298
    markdown = _markdown_for(PDF_FALLBACK_DOI)
    assert "#" in markdown
    assert "Escherichia coli" in markdown
    assert "Access Denied" not in markdown


def test_plos_asset_download_contract_resolves_figure_doi_uri(tmp_path: Path) -> None:
    fixture = golden_corpus_fixture_for_doi(FIGURE_DOI)
    image_body = png_header(8, 8) + b"plos-figure"
    transport = FixtureHtmlTransport(
        {
            FIGURE_XML_URL: http_response(
                FIGURE_XML_URL, fixture.raw_path.read_bytes(), "application/xml"
            ),
            "https://journals.plos.org/plosone/article/figure/image?size=large&id=10.1371/journal.pone.0015338.g001": http_response(
                "https://journals.plos.org/plosone/article/figure/image?size=large&id=10.1371/journal.pone.0015338.g001",
                image_body,
                "image/png",
            ),
        }
    )
    client = PlosClient(transport, {})
    raw_payload = client.fetch_raw_fulltext(FIGURE_DOI, {"doi": FIGURE_DOI})
    article = client.to_article_model({"doi": FIGURE_DOI}, raw_payload)
    body_figures = [
        asset
        for asset in article.assets
        if asset.kind == "figure"
        and asset.section == "body"
        and (asset.original_url or "").startswith("info:doi/")
    ]
    first_figure = body_figures[0].__dict__
    figure_id = first_figure["original_url"].removeprefix("info:doi/")
    image_url = f"https://journals.plos.org/plosone/article/figure/image?size=large&id={figure_id}"
    assert raw_payload.content is not None
    raw_payload.content = replace(raw_payload.content, extracted_assets=[first_figure])

    # asset-download-contract: provider=plos
    result = client.download_related_assets(
        FIGURE_DOI,
        {"doi": FIGURE_DOI},
        raw_payload,
        tmp_path,
        asset_profile="body",
    )
    assert result["asset_failures"] == []
    assert result["assets"][0]["downloaded_bytes"] == len(image_body)
    assert result["assets"][0]["download_url"] == image_url
    path = Path(result["assets"][0]["path"])
    assert path.is_file()
    assert path.read_bytes() == image_body

    article_with_assets = client.to_article_model(
        {"doi": FIGURE_DOI},
        raw_payload,
        downloaded_assets=result["assets"],
    )
    rendered = article_with_assets.to_ai_markdown(
        include_refs="all",
        asset_profile="body",
        max_tokens="full_text",
    )
    assert f"![Figure 1]({path})" in rendered
    assert f"![Figure 1](info:doi/{figure_id})" not in rendered


def test_plos_asset_download_follows_signed_image_redirect(tmp_path: Path) -> None:
    fixture = golden_corpus_fixture_for_doi(FIGURE_DOI)
    image_url = "https://journals.plos.org/plosone/article/figure/image?size=large&id=10.1371/journal.pone.0015338.g001"
    redirected_url = "https://storage.googleapis.com/plos-corpus-prod/10.1371/journal.pone.0015338/1/pone.0015338.g001.PNG_L"
    image_body = png_header(9, 9) + b"plos-redirected-figure"
    transport = FixtureHtmlTransport(
        {
            FIGURE_XML_URL: http_response(
                FIGURE_XML_URL, fixture.raw_path.read_bytes(), "application/xml"
            ),
            image_url: http_response(
                image_url,
                b"",
                "",
                status_code=302,
                headers={"location": redirected_url},
            ),
            redirected_url: http_response(redirected_url, image_body, "image/png"),
        }
    )
    client = PlosClient(transport, {})
    raw_payload = client.fetch_raw_fulltext(FIGURE_DOI, {"doi": FIGURE_DOI})
    article = client.to_article_model({"doi": FIGURE_DOI}, raw_payload)
    first_figure = next(
        asset.__dict__
        for asset in article.assets
        if asset.kind == "figure" and asset.heading == "Figure 1"
    )
    raw_payload.content = replace(raw_payload.content, extracted_assets=[first_figure])

    result = client.download_related_assets(
        FIGURE_DOI,
        {"doi": FIGURE_DOI},
        raw_payload,
        tmp_path,
        asset_profile="body",
    )

    assert result["asset_failures"] == []
    assert result["assets"][0]["download_url"] == image_url
    assert result["assets"][0]["source_url"] == redirected_url
    assert result["assets"][0]["downloaded_bytes"] == len(image_body)
    assert Path(result["assets"][0]["path"]).read_bytes() == image_body


def test_plos_formula_graphic_assets_are_rendered_and_downloaded(
    tmp_path: Path,
) -> None:
    fixture = golden_corpus_fixture_for_doi(FIGURE_DOI)
    formula_url = "https://journals.plos.org/plosone/article/file?id=10.1371/journal.pone.0015338.e001&type=thumbnail"
    image_body = png_header(10, 10) + b"plos-formula"
    transport = FixtureHtmlTransport(
        {
            FIGURE_XML_URL: http_response(
                FIGURE_XML_URL, fixture.raw_path.read_bytes(), "application/xml"
            ),
            formula_url: http_response(formula_url, image_body, "image/png"),
        }
    )
    client = PlosClient(transport, {})
    raw_payload = client.fetch_raw_fulltext(FIGURE_DOI, {"doi": FIGURE_DOI})
    article = client.to_article_model({"doi": FIGURE_DOI}, raw_payload)
    rendered = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )

    assert "[Formula unavailable" not in rendered
    assert f"![Formula]({formula_url})" in rendered
    formula_asset = next(
        asset.__dict__
        for asset in article.assets
        if asset.kind == "formula"
        and asset.original_url == "info:doi/10.1371/journal.pone.0015338.e001"
    )
    raw_payload.content = replace(raw_payload.content, extracted_assets=[formula_asset])

    result = client.download_related_assets(
        FIGURE_DOI,
        {"doi": FIGURE_DOI},
        raw_payload,
        tmp_path,
        asset_profile="body",
    )

    assert result["asset_failures"] == []
    assert result["assets"][0]["kind"] == "formula"
    assert result["assets"][0]["download_url"] == formula_url
    assert result["assets"][0]["downloaded_bytes"] == len(image_body)
    path = Path(result["assets"][0]["path"])
    assert path.read_bytes() == image_body

    article_with_assets = client.to_article_model(
        {"doi": FIGURE_DOI},
        raw_payload,
        downloaded_assets=result["assets"],
    )
    rendered_with_assets = article_with_assets.to_ai_markdown(
        include_refs="all",
        asset_profile="body",
        max_tokens="full_text",
    )
    assert f"![Formula]({path})" in rendered_with_assets
    assert (
        "![Formula](info:doi/10.1371/journal.pone.0015338.e001)"
        not in rendered_with_assets
    )


def test_real_plos_table_preserves_cipher_parameters() -> None:
    article = build_article_from_fixture(golden_corpus_fixture_for_doi(TABLE_DOI))
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )
    # original.xml pone.0304873.t001. Read all nine columns together, so a
    # shifted register/table-size/access-count value cannot pass.
    assert visible_markdown(
        "Implementation parameters based on lookup tables for linear matrices"
    ) in visible_markdown(markdown)
    compact = re.sub(r"\s+", " ", markdown)
    assert visible_markdown(
        "| № | Cipher | Matrix size, Finite field | Register size (bits) | Lookup table size | Number of lookup tables | Number of memory accesses | Number of XORs | Size of the linear transform |"
    ) in visible_markdown(compact)
    assert visible_markdown(
        "| 1 | LED block cipher [25] | 4×4,<br>*GF*(2<sup>4</sup>) | 16 | 128 B | 4 | 4 | 4 | 16 bits |"
    ) in visible_markdown(compact)
    assert visible_markdown(
        "| 2 | AES block cipher [22, 23]) | 4×4,<br>*GF*(2<sup>8</sup>) | 32 | 4 KB | 4 | 4 | 4 | 32 bits |"
    ) in visible_markdown(compact)
    assert visible_markdown(
        "| 4 | Kuznyechik [24, 32] | 16×16,<br>*GF*(2<sup>8</sup>) | 64 | 64 KB | 32 | 32 | 32 | 128 bits |"
    ) in visible_markdown(compact)


def test_plos_xml_sections_author_notes_and_glossary_match_captured_sources():
    from xml.etree import ElementTree

    from paper_fetch.models.codec import article_from_payload

    for doi in (
        STRUCTURE_DOI,
        TABLE_DOI,
        FORMULA_DOI,
        FIGURE_DOI,
        SUPPLEMENTARY_DOI,
        REFERENCES_DOI,
        PDF_FALLBACK_DOI,
        "10.1371/journal.pcbi.1003118",
    ):
        fixture = golden_corpus_fixture_for_doi(doi)
        root = ElementTree.parse(fixture.raw_path).getroot()
        meta = root.find("./front/article-meta")
        article = build_article_from_fixture(fixture)
        restored = article_from_payload(article.to_dict())
        assert restored.sections == article.sections
        markdown = restored.to_ai_markdown(
            include_refs="all", asset_profile="all", max_tokens="full_text"
        )
        assert len(
            [section for section in article.sections if section.kind == "abstract"]
        ) == len(meta.findall("abstract"))
        positions = {node: i for i, node in enumerate(root.iter())}
        front_sections = [
            section
            for section in restored.sections
            if section.source_selector
            and section.source_selector.startswith("./front/")
        ]
        origins = [root.find(s.source_selector) for s in front_sections]
        expected_editors = {
            role: f"{person.findtext('name/given-names')} {person.findtext('name/surname')}: {role.text}"
            for person in meta.findall("contrib-group/contrib[@contrib-type='editor']")
            for role in person.findall("role")
        }
        assert [
            (origin, section.text)
            for section, origin in zip(front_sections, origins, strict=True)
            if section.kind == "front_matter" and section.heading == "Editors"
        ] == list(expected_editors.items())
        for text in expected_editors.values():
            assert markdown.count(text) == 1
            assert text.rsplit(": ", 1)[0] not in restored.metadata.authors
        front_order = [positions[node] for node in origins]
        assert front_order == sorted(front_order)
        assert restored.sections[: len(front_sections)] == front_sections
        notes = [
            n for n in meta.findall("author-notes/*") if n.tag in {"fn", "corresp"}
        ]
        assert [node for node in origins if node in notes] == notes
        offset = 0
        for section, original in zip(front_sections, origins, strict=True):
            marker = (
                f"\n{'#' * section.level} {section.heading}\n"
                if section.heading
                else section.text
            )
            if original in notes:
                assert section.kind == "back_matter" and section.heading
                expected = " ".join("".join(original.itertext()).split())
                assert visible_markdown(section.text) == expected
                marker += "\n" + section.text
            offset = markdown.index(marker, offset) + len(marker)
        assert len(article.references) == len(root.findall("./back/ref-list/ref"))
        # The locator must resolve each titled source section; titles alone are
        # ambiguous for repeated subsection names.
        for sec in restored.sections:
            if sec.kind not in {"body", "supplementary"} or not sec.heading:
                continue
            original = root.find(sec.source_selector)
            assert original is not None
            title = original.find("title")
            if title is not None and not len(title) and title.text:
                assert visible_markdown("## " + sec.heading) == title.text.strip()
        for group in root.findall("./back/glossary"):
            glossary = [
                s for s in restored.sections if s.heading == group.findtext("title")
            ]
            assert len(glossary) == 1
            source_items = group.findall("./def-list/def-item")
            offset = 0
            for item in source_items:
                term = "".join(item.find("term").itertext()).strip()
                definition = "".join(item.find("def").itertext()).strip()
                offset = glossary[0].text.index(term, offset) + len(term)
                offset = glossary[0].text.index(definition, offset) + len(definition)
                assert term in markdown and definition in markdown
        if doi == "10.1371/journal.pcbi.1003118":
            quote = root.find("./body/sec/disp-quote/p")
            assert " ".join("".join(quote.itertext()).split()) in visible_markdown(
                markdown
            )
        for supplement in root.findall("./body/sec/supplementary-material"):
            heading = supplement.findtext("label").strip()
            index = next(
                s
                for s in article.sections
                if s.kind == "supplementary" and f"[{heading}](" in s.text
            )
            assert index.source_selector and root.find(index.source_selector).get(
                "id"
            ) == supplement.get("id")


def test_companion_synopsis_and_mixed_attachment_caption_keep_their_owners(tmp_path):
    import xml.etree.ElementTree as ET

    from bs4 import BeautifulSoup
    from markdown_it import MarkdownIt

    from paper_fetch.models.codec import article_from_payload

    xlink = "{http://www.w3.org/1999/xlink}"
    fixture = golden_corpus_fixture_for_doi(PDF_FALLBACK_DOI)
    root = ET.fromstring(fixture.raw_path.read_bytes())
    meta = root.find("front/article-meta")
    relation = meta.find("related-article")
    companion = relation.findtext("article-title")
    target = relation.get(xlink + "href").removeprefix("info:doi/")
    title = " ".join("".join(meta.find("title-group/article-title").itertext()).split())
    attachment = root.find(".//supplementary-material")
    source_caption = attachment.find("caption")
    crosslink = "https://example.org/caption-reading"
    license_url = "https://example.org/terms-for-figure"

    for layout in ("original", "caption_with_attachment", "caption_only"):
        current = fixture
        if layout == "caption_with_attachment":
            meta.remove(relation)
            meta.insert(0, relation)
            source_caption.text = "Independent caption prefix."
            note = ET.fromstring(
                f'<wrapper>Before <ext-link href="{crosslink}">the cited study</ext-link>.'
                "<p>Additional observation.</p>After the observation.</wrapper>"
            )
            source_caption.append(note)
            credit = ET.Element("attrib")
            credit.text = "Credit to the data curator."
            attachment.insert(list(attachment).index(source_caption), credit)
            description = ET.SubElement(attachment, "long-desc")
            description.text = "Full description of the measurement."
            permissions = ET.SubElement(attachment, "permissions")
            permissions.append(
                ET.fromstring(
                    f'<license-p>Published under the <ext-link href="{license_url}">'
                    "terms for this figure</ext-link>.</license-p>"
                )
            )
        if layout == "caption_only":
            del attachment.attrib[xlink + "href"]
        if layout != "original":
            path = tmp_path / "mixed-caption.xml"
            path.write_bytes(ET.tostring(root))
            current = replace(
                fixture,
                sample=dict(
                    fixture.sample,
                    baseline_input=dict(
                        fixture.baseline_input,
                        path=str(path),
                        route_kind="xml",
                        source_url=fixture.source_url,
                    ),
                ),
            )
        article = article_from_payload(build_article_from_fixture(current).to_dict())
        assert visible_markdown(article.metadata.title) == title
        assert {
            "kind": relation.get("related-article-type"),
            "doi": target,
            "source": "jats:related-article",
        } in article.metadata.relations
        (section,) = [
            s for s in article.sections if s.heading == relation.get(xlink + "title")
        ]
        assert (
            section.kind == "front_matter"
            and root.find(section.source_selector) is relation
        )
        assert section.text == f"[{companion}](https://doi.org/{target})"
        output = article.to_ai_markdown(
            asset_profile="all", include_refs="none", max_tokens="full_text"
        )
        doc = BeautifulSoup(
            MarkdownIt("commonmark", {"html": True}).render(output), "lxml"
        )
        assert [
            a.get_text() for a in doc.find_all("a", href=f"https://doi.org/{target}")
        ] == [companion]
        if layout != "original":
            assert all(
                {crosslink, license_url}.isdisjoint({a.url, a.original_url})
                for a in article.assets
            )
            (owner,) = [
                s
                for s in article.sections
                if s.source_selector and root.find(s.source_selector) is attachment
            ]
            assert owner.kind == "supplementary"
            expected = " ".join(
                [source_caption.text]
                + [
                    " ".join("".join(child.itertext()).split())
                    for child in source_caption
                    if child is not note
                ]
                + ["Before the cited study.", note.findtext("p"), note.find("p").tail]
            )
            if layout == "caption_with_attachment":
                (asset,) = [
                    a for a in article.assets if a.anchor_key == attachment.get("id")
                ]
                assert visible_markdown(asset.caption) == expected
            full_description = " ".join(
                (
                    credit.text,
                    expected,
                    description.text,
                    "".join(permissions.itertext()),
                )
            )
            assert full_description in visible_markdown(owner.text)
            assert visible_markdown(output).count(full_description) == 1
            assert [a.get_text() for a in doc.find_all("a", href=license_url)] == [
                "terms for this figure"
            ]
            assert [a.get_text() for a in doc.find_all("a", href=crosslink)] == [
                "the cited study"
            ]
