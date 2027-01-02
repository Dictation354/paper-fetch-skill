"""ScienceDirect DOM boundary scenarios."""

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.html.assets import filter_assets_for_profile
from paper_fetch.providers import _elsevier_html as html
from paper_fetch.providers._payloads import build_provider_payload
from paper_fetch.providers.browser_runtime.api import load_runtime_config
from paper_fetch.providers.elsevier import ElsevierClient
from tests.support.browser_assets import browser_payload

DOI = "10.1016/example"
PII = "S016819232400090X"
URL = f"https://www.sciencedirect.com/science/article/pii/{PII}"


@pytest.mark.parametrize("relation", [r"\propto", "=", ""])
def test_mathml_proportionality_must_match_the_exact_relation(relation):
    from paper_fetch.models.segments import MathInline, SourceRef
    from tests.support.verification.fidelity import Checks
    from tests.support.verification.formula_fidelity import check_formula

    math = "<math><mi>p</mi><mo>∝</mo><mi>q</mi></math>"
    dom = BeautifulSoup(f'<span data-paper-fetch-mathml="{math}"></span>', "lxml")
    ref = SourceRef("primary", "/span[1]", "formula")
    checks = Checks()
    check_formula(
        checks,
        dom.span,
        MathInline(ref, f"p {relation} q"),
        source=ref.node_path,
        target="body.md",
    )
    assert [i.code for i in checks.issues] == (
        [] if relation == r"\propto" else ["inline_semantics_lost"]
    )


def test_candidates_prefer_known_pii_and_pdf_belongs_to_current_article():
    client = ElsevierClient(None, {})
    assert client.html_candidates(
        DOI,
        {
            "pii": PII,
            "landing_page_url": "https://linkinghub.elsevier.com/retrieve/pii/" + PII,
        },
    ) == [
        URL,
        "https://linkinghub.elsevier.com/retrieve/pii/" + PII,
        "https://doi.org/" + DOI,
    ]
    source = f'''<meta name="citation_doi" content="{DOI}">
    <a href="{URL}/pdfft?download=true">Download PDF</a>
    <div id="references"><a href="{URL}/pdf">Cited PDF</a></div>
    <div class="RecommendedArticles"><a href="{URL}/pdfft?recommended=1">PDF</a></div>
    <a href="/science/article/pii/S0034425726001392/pdfft">Other article PDF</a>'''
    assert html.extract_pdf_candidate_urls_from_html(source, URL, expected_doi=DOI) == [
        URL + "/pdfft?download=true"
    ]
    assert (
        html.extract_pdf_candidate_urls_from_html(
            source, URL, expected_doi="10.1016/other"
        )
        == []
    )


def test_main_document_requires_matching_url_host_pii_and_doi():
    from types import SimpleNamespace

    from paper_fetch.providers._registry import browser_page_policy
    from paper_fetch.providers.browser_runtime.html_documents import (
        _OwnedDocumentTracker,
    )

    tracker = _OwnedDocumentTracker(browser_page_policy("elsevier"))
    request = object()
    page = SimpleNamespace(request=request, url=URL)
    tracker.requests[id(request)] = request
    tracker.finished_requests.add(id(request))
    tracker.responses.append(page)
    source = f'<meta name="citation_doi" content="{DOI}">'

    def selected(final_url=URL, html_text=source, doi=DOI):
        return tracker.select_response(
            None, final_url=final_url, html=html_text, doi=doi
        )

    assert selected(URL + "#results") is page
    assert selected(URL.replace(PII, "S0034425726001392")) is None
    assert selected(doi="10.1016/other") is None
    assert selected(html_text="<html></html>") is None
    page.url = URL.replace("www.sciencedirect.com", "example.org")
    assert selected(page.url) is None
    page.url = "https://www.sciencedirect.com/"
    assert selected(page.url) is None


def test_backend_and_profile_are_isolated_from_pnas(monkeypatch, tmp_path):
    env = {
        "XDG_DATA_HOME": str(tmp_path),
    }
    other = load_runtime_config(env, provider="pnas", doi="10.1073/test")
    actual = load_runtime_config(env, provider="elsevier", doi=DOI)
    assert actual.backend == "scrapling"
    assert actual.user_data_dir.name == "chromium"
    assert actual.user_data_dir.parent.name == "elsevier"
    assert actual.user_data_dir != other.user_data_dir


def test_article_scope_authors_captions_references_and_asset_profiles():
    source = f'''<meta name="citation_doi" content="{DOI}"><h1>Example</h1>
    <div class="author-group"><button><span class="react-xocs-alternative-link"><span class="given-name">Ana</span> <span class="surname">García</span></span><sup>1</sup></button></div>
    <div id="abstracts"><div class="abstract author-highlights"><h2>Highlights</h2><p>Highlighted finding.</p></div>
    <div class="abstract author" lang="es"><h2>Resumen</h2><p>Resumen español.</p></div></div>
    <div id="body"><section><h2>1. Results</h2><div id="para1">{"Scientific results establish the observed process through independent measurements. " * 20}</div>
    <figure><img src="low.jpg"><a class="download-link" href="high.jpg">Download high-res image</a><span class="captions"><p>Fig. 1. Observed result.</p></span></figure>
    <div id="para2">{"These observations explain the mechanism and its physical interpretation. " * 20}</div>
    <div class="Appendices"><h2>Appendix A</h2><figure><img src="appendix.jpg"><span class="captions">Appendix figure.</span></figure>
    <span class="display"><span class="e-component"><a class="download-link" href="supplement.zip">Supplementary data</a></span></span></div></section></div>
    <div id="references"><h2>References</h2><ol class="references"><li><span class="label">7</span><span class="reference"><div class="authors">A. Author</div><div class="title">Prior finding [Internet]</div><div class="host">Journal (2024) <a href="https://doi.org/10.1000/test">10.1000/test</a></div><a class="link" href="https://scholar.google.com/">Google Scholar</a></span></li></ol></div>
    <aside>Assistant recommendation</aside>'''
    markdown, extraction = html.extract_markdown(source, URL, metadata={"doi": DOI})
    assert extraction["extracted_authors"] == ["Ana García"]
    assert extraction["abstract_sections"][0].heading == "Resumen"
    assert extraction["references"][0]["label"] == "7"
    assert extraction["references"][0]["doi"] == "10.1000/test"
    assert (
        r"Author Prior finding \[Internet\] Journal"
        in extraction["references"][0]["raw"]
    )
    assert (
        "Google Scholar" not in markdown and "Assistant recommendation" not in markdown
    )
    assert "Observed result." in markdown
    assert "Supplementary data" in markdown
    all_assets = extraction["extracted_assets"]
    assert filter_assets_for_profile(all_assets, asset_profile="none") == []
    body = filter_assets_for_profile(all_assets, asset_profile="body")
    assert any(
        asset.get("url") == URL.rsplit("/", 1)[0] + "/high.jpg" for asset in body
    )
    assert any(asset.get("section") == "appendix" for asset in body)
    assert not any(asset["kind"] == "supplementary" for asset in body)
    assert sum(asset["kind"] == "supplementary" for asset in all_assets) == 1


def test_sciencedirect_component_control_does_not_depend_on_a_file_suffix():
    from paper_fetch.extraction.attachment_ledger import discover_attachments

    page = BeautifulSoup(
        """<article><figure><a class="download-link" download href="/large.jpg">Image</a></figure>
        <span class="e-component">
          <span class="article-attachment">
            <a class="download-link" href="/content/attachment">Appendix</a>
          </span>
        </span></article>""",
        "lxml",
    )
    (entry,) = discover_attachments(page, provider="elsevier", source_url=URL)
    assert entry.control is page.select_one(".article-attachment a")
    assert entry.source.role == "attachment"
    assert entry.targets == (
        "https://www.sciencedirect.com/content/attachment",
        "/content/attachment",
    )


def test_pdf_fallback_uses_resolved_pii_after_page_download_links():
    source = f'<meta name="citation_doi" content="{DOI}"><a href="{URL}/pdf">PDF</a>'
    candidates = html.browser_pdf_candidates(source, URL, expected_doi=DOI)
    assert candidates[0] == URL + "/pdf"
    assert candidates[1].startswith(URL + "/pdfft?")


@pytest.mark.parametrize(
    "suffix,heading",
    [("new-one", "Data availability"), ("other-two", "Source access statement")],
)
def test_unclassified_body_sibling_declarations_keep_order_once(suffix, heading):
    source = f'''<h1>Example</h1><article><div class="body-area">
    <section id="{suffix}-before"><h2>{heading}</h2><p>Earlier statement.</p></section>
    <div id="body"><section><h2>Results</h2><p>{"Scientific observations explain the measurement process. " * 35}</p></section></div>
    <div id="{suffix}-after"><h2>Later statement</h2><div><p>Access the observations here.</p></div></div>
    <aside><h2>Recommendation</h2><p>Repeat measurements after calibration.</p></aside>
    <div class="reading-assistant"><h2>Assistant</h2><p>Excluded assistant.</p></div>
    <nav><h2>Navigation</h2><p>Excluded navigation.</p></nav>
    </div><div class="related-content-area"><aside><h2>Recommendation</h2>
    <p>Excluded recommendation.</p></aside></div></article>'''
    markdown, _ = html.extract_markdown(source, URL, metadata={"doi": DOI})
    assert (
        markdown.index("Earlier statement.")
        < markdown.index("Scientific observations")
        < markdown.index("Access the observations here.")
    )
    assert markdown.count("Access the observations here.") == 1
    assert markdown.count("Repeat measurements after calibration.") == 1
    assert "Excluded" not in markdown


def test_bilingual_abstract_subsections_are_not_body_or_duplicated():
    source = f"""<h1>Example</h1><article>
    <div id="abstracts"><div class="abstract author" lang="es"><h2>Resumen</h2>
    <div class="abstract author" id="new-id"><h3>Propósito</h3><p>Una observación única.</p></div></div>
    <div class="abstract author" lang="en"><h2>Abstract</h2>
    <div class="abstract author" id="another-id"><h3>Objective</h3><p>A unique observation.</p></div></div></div>
    <div id="body"><h2>Results</h2><p>{"Scientific observations explain the measurement process. " * 35}</p></div></article>"""
    markdown, extraction = html.extract_markdown(source, URL, metadata={"doi": DOI})
    assert [
        (s.heading, s.language, s.source_order) for s in extraction["abstract_sections"]
    ] == [
        ("Resumen", "es", 0),
        ("Propósito", "es", 1),
        ("Abstract", "en", 2),
        ("Objective", "en", 3),
    ]
    assert "### Propósito" in markdown
    raw = build_provider_payload(
        provider="elsevier",
        route_kind="html",
        source_url=URL,
        content_type="text/html",
        body=source.encode(),
        markdown_text=markdown,
        body_sections=extraction.pop("body_sections"),
        diagnostics={"extraction": extraction},
    )
    article = ElsevierClient(None, {}).to_article_model(
        {"doi": DOI, "title": "Example"}, raw
    )
    rendered = article.to_ai_markdown(max_tokens="full_text")
    for text in ["Una observación única.", "A unique observation."]:
        assert markdown.count(text) == rendered.count(text) == 1
        assert all(text not in s.text for s in article.sections if s.kind == "body")
    assert "### Objective" in rendered


def test_reference_plain_doi_keeps_block_boundaries_and_ignores_recommendations():
    source = """<article><div id="body"></div><div id="references"><ol class="references">
    <li><span class="reference"><div class="authors">A. Writer</div><div class="title">A finding</div>
    <div class="host">Journal (2024) 10.1000/plain</div><div class="ReferenceLinks"><a href="https://scholar.google.com/">Google Scholar</a></div></span></li>
    <li><span class="reference"><div>Printed DOI 10.1000/printed</div><a href="https://doi.org/10.1000/linked">Article</a></span></li>
    </ol></div><aside class="recommended-articles"><div id="references"><ol class="references"><li>10.1000/unrelated</li></ol></div></aside></article>"""
    from paper_fetch.extraction.source_ledger import mark_paths

    soup = BeautifulSoup(source, "lxml")
    mark_paths(soup)
    refs = html._references(soup)
    assert [r["doi"] for r in refs] == ["10.1000/plain", "10.1000/linked"]
    assert "Writer A finding Journal" in refs[0]["raw"]
    assert "Google" not in refs[0]["raw"]


def test_table_reader_hint_removed_without_dropping_real_cell_text():
    soup = BeautifulSoup(
        '<table><tr><td><span class="screen-reader-only">Empty Cell</span></td><td>Observed <span class="screen-reader-only">minimum</span> value</td></tr></table>',
        "lxml",
    )
    html._prepare_dom(soup, URL)
    assert [n.get_text() for n in soup.select("td")] == ["", "Observed minimum value"]


def test_heading_labels_and_front_highlights_follow_structure():
    source = f"""<h1>Example</h1><article>
    <div class="Highlights"><h2>Summary in another language</h2><p>Front finding.</p></div>
    <div id="abstracts"><div class="abstract author-highlights"><h2>Highlights</h2><p>Front bullets.</p></div>
    <div class="abstract author"><h2>Abstract</h2><p>Retained abstract.</p></div>
    <div class="graphical"><h2>Graphical abstract</h2><figure><img src="ga.jpg"></figure></div></div>
    <div id="body"><section><span class="label">3.</span><h2>Results</h2>
    <h3><span class="label">3.1.</span>3.1. Observations</h3>
    <p>{"Scientific observations explain the measurement process. " * 35}</p>
    <div class="highlights"><h4>Highlights</h4><p>Body finding.</p></div></section></div>
    <div class="highlights"><h2>Later statement</h2><p>Tail finding.</p></div></article>"""
    markdown, extraction = html.extract_markdown(source, URL)
    roles = {s.text: s.kind for s in extraction["body_sections"]}
    assert roles["Front finding."] == roles["Front bullets."] == "front_matter"
    assert roles["Body finding."] == "body"
    assert "## 3. Results" in markdown and "### 3.1. Observations" in markdown
    assert "3.1. 3.1." not in markdown
    assert markdown.index("Front finding.") < markdown.index("Front bullets.")
    assert markdown.index("Front bullets.") < markdown.index("Retained abstract.")
    assert "Body finding." in markdown and "Tail finding." in markdown
    assert "Retained abstract." in markdown and "ga.jpg" in markdown


def test_reference_numbers_are_shared_by_extraction_and_article_without_year_counters():
    source = f"""<h1>Example</h1><article><div id="body"><h2>Results</h2>
    <p>{"Scientific observations explain the measurement process. " * 35}</p></div>
    <div id="references"><ol class="references">
    <li><span class="label">Writer, 2024</span><span class="reference" id="key-one">A. Writer. First finding (2024).</span></li>
    <li><span class="label">2023</span><span class="reference">2023 was the observation year.</span></li>
    <li><span class="label">7</span><span class="reference">B. Writer. Last finding.</span></li>
    </ol></div></article>"""
    markdown, extraction = html.extract_markdown(source, URL)
    raw = build_provider_payload(
        provider="elsevier",
        route_kind="html",
        source_url=URL,
        content_type="text/html",
        body=source.encode(),
        markdown_text=markdown,
        body_sections=extraction.pop("body_sections"),
        diagnostics={"extraction": extraction},
    )
    article = ElsevierClient(None, {}).to_article_model({"doi": DOI}, raw)
    expected = [
        r'<a id="elsevier-key-one"></a>A. Writer. First finding (2024). \[Writer, 2024\]',
        r"2023 was the observation year. \[2023\]",
        "7. B. Writer. Last finding.",
    ]
    assert [r["raw"] for r in extraction["references"]] == expected
    assert [r.raw for r in article.references] == expected
    assert all(value in markdown for value in expected)


@pytest.mark.parametrize("label", ["(1)", "1.", "a)", "•"])
def test_list_label_first_paragraph_and_nested_blocks(label):
    from paper_fetch.extraction.markdown_render.sections import render_source_sections
    from tests.support.markdown_lists import ancestor, inline_text, markdown_tree

    soup = BeautifulSoup(
        f"""<div><ul><li><span class="list-label">{label}</span><span class="list-content">
    <div></div><p>Dividing observations.</p><p>A separate paragraph.</p>
    <div class="display-formula"><script type="math/tex; mode=display">x=1</script></div>
    <figure><img src="figure.png"><figcaption>Fig. 1. Original caption.</figcaption></figure>
    <ul><li>Nested observation.</li></ul></span></li>
    <li><span class="list-label">•</span><span class="list-content"><p>Following observation.</p></span></li></ul></div>""",
        "lxml",
    )
    html._prepare_dom(soup, URL)
    markdown = render_source_sections(soup.div, source_url=URL)[0].text
    assert "•" not in markdown
    tree = markdown_tree(markdown)
    items = tree.children[0].children
    assert len(items) == 2
    assert inline_text(items[0].children[0]) == (
        (label + " " if label != "•" else "") + "Dividing observations."
    )
    assert "A separate paragraph." in inline_text(items[0])
    assert "Original caption." in inline_text(items[0])
    assert "Nested observation." in inline_text(items[0])
    assert "x=1" in inline_text(items[0])
    images = [n for n in tree.walk() if n.type == "image"]
    assert len(images) == 1 and ancestor(images[0], "list_item") is items[0]


def test_article_license_is_distinct_from_a_license_in_the_data_paragraph():
    from paper_fetch.models.codec import article_from_payload
    from tests.support.verification.source_audit import audit_source

    stated = "http://creativecommons.org/licenses/by/4.0/"
    data_terms = "https://creativecommons.org/licenses/by-sa/3.0/"
    source = f"""<div id="article"><div class="content-meta-title-authors">
    <div class="content-meta"><div class="content-meta-license">
    <a href="{stated}">Creative Commons</a></div></div>
    <h1 class="content-title">Example</h1></div></div>
    <div class="body-area"><section id="body"><section><h2>Methods</h2>
    <p>Data follow <a href="{data_terms}">these terms</a>.</p>
    <p>{"Repeated measurements show the same pattern in the second region. " * 20}</p>
    </section></section></div>"""
    metadata = {"doi": DOI, "title": "Example"}
    client = ElsevierClient(None, {})
    raw = browser_payload(client, source, URL, metadata)
    result = article_from_payload(client.to_article_model(metadata, raw).to_dict())
    assert result.metadata.license_urls == [stated]
    assert result.to_ai_markdown(max_tokens="full_text").count(data_terms) == 1

    def mismatches():
        return [
            issue["target"]
            for issue in audit_source(raw.content, result)["checks"]["issues"]
            if issue["code"] == "metadata_mismatch"
        ]

    assert not mismatches()
    result.metadata.license_urls = [data_terms]
    assert mismatches() == ["metadata.license_urls"]


def test_citation_doi_is_bound_to_the_article_and_conflicts_are_rejected():
    from paper_fetch.providers._errors import ProviderFailure

    source = f'<meta name="citation_doi" content="{DOI}"><h1>Results</h1>'
    payload = build_provider_payload(
        provider="elsevier",
        route_kind="html",
        source_url=URL,
        body=source.encode(),
        content_type="text/html",
        markdown_text="## Results\n\nArticle body.",
        merged_metadata={"title": "Results"},
        trace_events=[],
    )
    client = ElsevierClient(None, {})
    assert client.to_article_model({}, payload).doi == DOI
    with pytest.raises(ProviderFailure) as exc:
        client.to_article_model({"doi": "10.1016/different"}, payload)
    assert exc.value.code == "identity_mismatch"


def test_source_sections_keep_mixed_reference_notes_and_parent_continuations():
    from paper_fetch.models.codec import article_from_payload

    source = f"""<h1>Example</h1><div class="body-area">
    <div id="abstracts"><div class="abstract author" lang="fr"><h2>Résumé</h2><p>Même texte.</p></div></div>
    <section id="body"><section id="parent"><h2 id="title">Reference metrics</h2>
    <custom-wrap><p id="metrics-value">Download</p></custom-wrap>
    <section id="child"><h3 id="same">Permissions</h3><p>Repeated observation.</p></section>
    <div><p>Repeated observation.</p><div data-testid="data-availability"><h3>Source access</h3><p>Local statement.</p></div>
    <p>Research continued here.</p><p>{"The experiment measures the response under the stated conditions. " * 25}</p></div>
    <figure><img src="fig.jpg"><a class="download-link" href="high.jpg">Download high-res image</a>
    <figcaption>Download measurements. <a href="data.zip">Supporting data</a></figcaption></figure>
    </section></section><p>Adjacent observation.</p><div class="reading-assistant">Reader prompt</div>
    <div id="references"><section class="bibliography"><h2>References</h2>
    <ol class="references"><li><span class="reference"><div class="title">Permissions and download</div>
    <a class="link" href="https://example.test/report">Original study</a><div class="ReferenceLinks">Find via Scopus</div></span></li></ol>
    <p>Bibliographic history.</p></section></div></div>"""
    client = ElsevierClient(None, {})
    metadata = {"doi": DOI, "title": "Example"}
    payload = browser_payload(client, source, URL, metadata)
    article = client.to_article_model(metadata, payload)
    restored = article_from_payload(article.to_dict())
    assert restored.sections == article.sections
    assert restored.sections[0].language == "fr"
    sections = restored.sections
    assert [
        (s.heading, s.source_selector)
        for s in sections
        if s.heading in {"Reference metrics", "Permissions"}
    ] == [
        ("Reference metrics", "#title"),
        ("Permissions", "#same"),
    ]
    before, after_child, after_declaration = [
        s for s in sections if s.source_selector == "#title"
    ]
    assert "Download" in before.text
    assert "Repeated observation." in after_child.text and after_child.heading == ""
    assert (
        "Research continued here." in after_declaration.text
        and after_declaration.heading == ""
    )
    assert (
        next(s.kind for s in sections if "Local statement." in s.text)
        == "data_availability"
    )
    assert (
        next(s.kind for s in sections if "Research continued here." in s.text) == "body"
    )
    rendered = restored.to_ai_markdown(
        max_tokens="full_text", include_refs="all", asset_profile="all"
    )
    expected = [
        "## Reference metrics",
        "Download",
        "### Permissions",
        "Repeated observation.",
        "Repeated observation.",
        "Local statement.",
        "Research continued here.",
        "Download measurements.",
        "Adjacent observation.",
        "Bibliographic history.",
        "Permissions and download",
    ]
    offset = 0
    for value in expected:
        offset = rendered.index(value, offset) + len(value)
    assert rendered.count("Repeated observation.") == 2
    assert all(
        text not in rendered
        for text in ("Reader prompt", "Find via Scopus", "Download high-res image")
    )
    assert "[Original study](https://example.test/report)" in rendered
    assert "[Supporting data](" + URL.rsplit("/", 1)[0] + "/data.zip)" in rendered


def test_sciencedirect_appendices_and_references_do_not_make_empty_body_sufficient():
    prose = (
        "The appendix contains an independently documented research observation. " * 90
    )
    source = f'<div class="body-area"><div id="body"><div class="Appendices"><h2>Appendix</h2><p>{prose}</p></div></div><div id="references"><p>{prose}</p></div></div>'
    with pytest.raises(html.HtmlExtractionFailure):
        html.extract_markdown(source, URL)


@pytest.mark.parametrize("has_markdown", [True, False])
def test_legacy_body_markdown_is_replaced_by_original_html_extraction(has_markdown):
    observations = "Scientific observations explain the measurement process. " * 35
    source = (
        f'<article><div id="body"><h2>Results</h2><p>{observations}</p></div></article>'
    )
    raw = build_provider_payload(
        provider="elsevier",
        route_kind="html",
        source_url=URL,
        content_type="text/html",
        body=source.encode(),
        markdown_text="### Abstract subsection" if has_markdown else None,
        diagnostics={
            "extraction": {"body_markdown": "## Results\n\nArchived results."}
        },
    )
    article = ElsevierClient(None, {}).to_article_model({"doi": DOI}, raw)
    rendered = article.to_ai_markdown(max_tokens="full_text")
    assert "Abstract subsection" not in rendered
    assert "Archived results." not in rendered
    assert "Scientific observations" in rendered
    assert article.object_registry and article.object_registry.discovery_complete


@pytest.mark.parametrize("change", ["remove-caption", "label", "sentence"])
def test_figure_number_belongs_to_the_caption_sentence(change):
    from dataclasses import replace

    from paper_fetch.models.segments import ObjectEmbed
    from tests.support.verification.source_audit import audit_source

    client = ElsevierClient(None, {})
    metadata = {"doi": DOI, "title": "Plot"}
    source = f"""<meta name="citation_doi" content="{DOI}"><h1>Plot</h1>
    <div id="body"><section><h2>Results</h2><p>{"The measured result is stable. " * 60}</p>
    <figure id="f1" class="figure"><img src="plot.png"><span class="captions">
    <span><p id="fc"><span class="label">Fig. 3</span>. Measurements with <em>n</em> samples.</p></span></span>
    </figure></section></div>"""
    raw = browser_payload(client, source, URL, metadata)
    article = client.to_article_model(metadata, raw)

    def issues():
        return {
            (i["gate"], i["code"])
            for i in audit_source(raw.content, article)["checks"]["issues"]
        }

    assert not issues()
    (obj,) = article.object_registry.objects.values()
    assert obj.label == "Fig. 3"
    assert "**Fig. 3**. Measurements with *n* samples." in article.to_ai_markdown(
        max_tokens="full_text"
    )
    if change == "remove-caption":
        for section in article.sections:
            section.segments = tuple(
                b
                for b in section.segments
                if not (isinstance(b, ObjectEmbed) and b.role == "caption")
            )
    elif change == "label":
        obj.label = "Fig. 1"
    else:
        (sentence,) = obj.rich_caption
        obj.rich_caption = (replace(sentence, content=sentence.content[1:]),)
    assert ("G4", "figure_label_mismatch") in issues()


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("delete", "block_missing"),
        ("move", "block_order_changed"),
        ("style", "inline_semantics_lost"),
        ("text", "inline_semantics_lost"),
    ],
)
def test_inline_runs_between_block_siblings_survive_production(change, code):
    from dataclasses import replace

    from paper_fetch.models.codec import article_from_payload
    from tests.support.verification.source_audit import audit_source

    client = ElsevierClient(None, {})
    metadata = {"doi": DOI, "title": "Plot"}
    native = f"""<h1>Plot</h1><div id="body"><section><h2>Results</h2>
    <p>{"The measured result is stable. " * 60}</p>First <span>Menu</span> and <em>p</em>.
    <p>Between.</p><div>Subscribe to the treatment group.</div>Last.</section></div>"""
    payload = browser_payload(client, native, URL, metadata)
    article = article_from_payload(client.to_article_model(metadata, payload).to_dict())

    def issues():
        return {
            (i["gate"], i["code"])
            for i in audit_source(payload.content, article)["checks"]["issues"]
        }

    assert not issues()
    md = article.to_ai_markdown(max_tokens="full_text")
    assert (
        md.index("First Menu and *p*.")
        < md.index("Between.")
        < md.index("Subscribe to the treatment group.")
        < md.index("Last.")
    )
    section = article.sections[-1]
    intro, first, between, observation, last = section.segments
    if change == "delete":
        section.segments = intro, first, between, last
    elif change == "move":
        section.segments = intro, between, first, observation, last
    else:
        start, label, join, em, end = first.content
        content = (
            (start, label, join, *em.children, end)
            if change == "style"
            else (start, replace(label, value="Edited"), join, em, end)
        )
        section.segments = (
            intro,
            replace(first, content=content),
            between,
            observation,
            last,
        )
    assert ("G2", code) in issues()


def test_pii_only_request_binds_declared_page_doi_before_objects():
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers.base import ProviderFailure

    body = f"""<html><head><meta name="citation_doi" content="{DOI}"></head>
    <body><div id="body"><section><h2>Results</h2><p>{"Measured values agree. " * 90}</p>
    <figure id="f1" class="figure"><img src="plot.png"><span class="captions">
    <span><p><span class="label">Fig. 1</span>. Results.</p></span></span>
    </figure></section></div></body></html>""".encode()
    client = ElsevierClient(None, {})

    def fetch(metadata):
        raw = build_provider_payload(
            provider="elsevier",
            route_kind="html",
            source_url=URL,
            content_type="text/html",
            body=body,
        )
        article = client.to_article_model(metadata, raw)
        declared = raw.content.source_inputs.sources.registry
        assert declared.article_id == article.doi == DOI
        (object_id,) = declared.objects
        restored = article_from_payload(article.to_dict())
        assert list(restored.object_registry.objects) == [object_id]
        return object_id

    assert fetch({"landing_page_url": URL}) == fetch({"doi": DOI})
    with pytest.raises(ProviderFailure) as exc:
        fetch({"doi": "10.1016/unrelated"})
    assert exc.value.code == "identity_mismatch"


@pytest.mark.parametrize("original", [False, True])
def test_sciencedirect_mathjax_requires_structured_expression(original):
    attr = (
        'data-paper-fetch-mathml="&lt;math&gt;&lt;msub&gt;&lt;mi&gt;x&lt;/mi&gt;&lt;mi&gt;i&lt;/mi&gt;&lt;/msub&gt;&lt;/math&gt;"'
        if original
        else ""
    )
    math = f'<span class="math"><mjx-container jax="CHTML" {attr}><mjx-math><mjx-msub>xi</mjx-msub></mjx-math></mjx-container></span>'
    page = f"""<h1>Example</h1><article><div id="body"><section><h2>Results</h2>
        <p>{"Scientific observations explain the measurement process. " * 35} Estimate {math}.</p>
        <span class="display"><span class="formula"><span class="label">(1)</span>{math}</span></span>
        </section></div><div class="recommended-articles">{math}</div></article>"""
    client = ElsevierClient(None, {})
    raw = browser_payload(client, page, URL, {"doi": DOI})
    article = client.to_article_model({"doi": DOI}, raw)
    body = article.to_ai_markdown(max_tokens="full_text")
    assert article.quality.semantic_losses.formula_fallback_count == (
        0 if original else 2
    )
    assert body.count("x_{i}" if original else "xi") == 2
    assert body.count("(1)") == 1
