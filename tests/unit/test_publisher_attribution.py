"""Author cards and explicit declarations through publisher model assembly."""

from dataclasses import replace

import pytest

from paper_fetch.models.codec import article_from_payload
from tests.support.silverchair import build_html_payload


def _publisher_article(client, doi, url, raw):
    from tests.support.verification.source_audit import audit_source

    metadata = {"doi": doi, "title": "Study"}
    payload = build_html_payload(client, raw, url, metadata)
    article = article_from_payload(client.to_article_model(metadata, payload).to_dict())

    def issues():
        return {
            (i["gate"], i["code"])
            for i in audit_source(payload.content, article)["checks"]["issues"]
        }

    return article, issues


@pytest.mark.parametrize(
    "label", ["Author contributions", "Author contributions statement"]
)
def test_iop_contribution_statement_requires_the_post_acknowledgments_panel(label):
    from bs4 import BeautifulSoup

    from paper_fetch.models.attribution import ContributionRecord
    from paper_fetch.models.schema import Metadata
    from tests.support.verification.fidelity import Checks
    from tests.support.verification.publisher_attribution import (
        check_publisher_attribution,
    )

    html = f"""<div class="wd-jnl-art-full-text">
      <h2 class="header-anchor">Author contributions</h2>
      <div class="article-text" data-mobile-collapse><p>Earlier research.</p></div>
      <h2 class="header-anchor" id="Acknowledgments">Acknowledgments</h2>
      <h2 class="header-anchor" id="paperapp3">{label}</h2>
      <div class="article-text" data-mobile-collapse><p id="note">A B led the study.</p></div>
    </div>"""
    root = BeautifulSoup(html, "lxml")
    note = ContributionRecord(
        "c1", "contribution", [], "A B led the study.", [], "#note"
    )

    def audit(records):
        checks = Checks()
        check_publisher_attribution(
            checks, root, "iop", Metadata(contributions=records), []
        )
        return checks.codes("G4")

    assert not audit([note])
    assert "attribution_mismatch" in audit([])
    assert "attribution_mismatch" in audit([replace(note, author_ids=["a1"])])
    assert "attribution_mismatch" in audit(
        [replace(note, source_text="Earlier research.")]
    )


def test_iop_author_card_keeps_only_explicit_correspondence_and_one_research_note():
    from paper_fetch.providers.iop import IopClient

    doi = "10.1088/1234-5678/abc"
    url = "https://iopscience.iop.org/article/" + doi
    card = """<dt class="author-list__name">A Doe</dt><dd>
      <p class="author-list__heading">AFFILIATIONS</p><div><p>Lab One</p><p>Lab Two</p></div>
      <p class="author-list__heading">EMAIL</p><div><p><a href="mailto:a@example.org">a@example.org</a></p></div>
      <h2 class="author-list__heading">Author notes</h2>
      <div><p>Data collection at <em>Station 1</em>.</p></div>
      <p><a href="https://orcid.org/0000-0001-2345-6789">ORCID</a></p></dd>
      <dt class="author-list__name">B Doe</dt><dd>
      <p class="author-list__heading">AFFILIATIONS</p><div><p>Lab One</p>
      <p>Author to whom any correspondence should be addressed.</p></div></dd>"""
    raw = f"""<div id="page-content"><div class="article-head"><div id="articleInfoContainer">
       <div id="nav-dropdown-authors"><dl data-toolbar-container="authors">{card}</dl></div>
       <div data-toolbar-container="authors">{card}</div></div></div>
       <article class="article-content"><section class="article-text" property="articleBody">
       <h2>Results</h2><p>{"The response is proportional to concentration. " * 27}</p>
       </section></article></div>"""
    client = IopClient(None, {})
    article, issues = _publisher_article(client, doi, url, raw)
    assert not issues()
    first, second = article.metadata.author_records
    assert first.corresponding is None and second.corresponding is True
    assert first.identifiers == ["https://orcid.org/0000-0001-2345-6789"]
    assert len(first.affiliation_ids) == 2 and len(second.affiliation_ids) == 1
    assert first.affiliation_ids[0] != second.affiliation_ids[0]
    assert (
        article.to_ai_markdown(max_tokens="full_text").count(
            "Data collection at *Station 1*."
        )
        == 1
    )
    assert not {"A Doe", "B Doe"}.intersection(s.heading for s in article.sections)
    for record, field, changed in (
        (first, "identifiers", []),
        (first, "corresponding", True),
        (second, "affiliation_ids", first.affiliation_ids[:1]),
        (article.metadata.author_notes[0], "links", ["mailto:b@example.org"]),
        (article.metadata.author_notes[1], "author_ids", [second.author_id]),
    ):
        original = getattr(record, field)
        setattr(record, field, changed)
        assert ("G4", "attribution_mismatch") in issues()
        setattr(record, field, original)
    article.sections[:] = [s for s in article.sections if s.kind != "front_matter"]
    assert ("G2", "block_missing") in issues()
    shifted = raw.replace(
        f"{card}</div>", f"{card.replace('Lab Two', 'Lab Three')}</div>"
    )
    _, issues = _publisher_article(client, doi, url, shifted)
    assert ("G4", "attribution_mismatch") in issues()


def test_annual_reviews_uses_superscripts_and_checks_the_paired_citation_institution():
    from paper_fetch.providers.annualreviews import AnnualreviewsClient

    doi = "10.1146/annurev-fit-123"
    url = "https://www.annualreviews.org/content/journals/" + doi
    raw = f"""<meta name="citation_author" content="A Doe"><meta name="citation_author_institution" content="2Lab East">
      <meta name="citation_author" content="B Doe"><meta name="citation_author_institution" content="1Lab West">
      <li class="item-meta-data__author"><span class="authors">
      <a class="nonDisambigAuthorLink">A Doe</a><sup>2</sup> and <a class="nonDisambigAuthorLink">B Doe</a><sup>1</sup></span></li>
      <li class="item-meta-data__author-affiliations"><div class="affiliation-details">
      <span class="affiliations"><sup>1</sup>Lab West</span>
      <span class="affiliations"><sup>2</sup>Lab East</span></div></li>
      <div id="itemFullTextId"><div class="article-title-and-authors">
      <ul class="flat authors">A Doe<span class="au-label">2, </span>*; B Doe<span class="au-label">1, </span>*</ul>
      <span class="author-footnote"><span class="au-label">*</span>
      <p><span class="fn-label"><span class="au-label">*</span></span>These authors contributed equally to this work.</p></span></div>
      <div class="articleSection"><div class="sectionDivider"><div class="tl-main-part title">Results</div></div>
      <p>{"Results were measured in both sites. " * 47}</p></div></div>"""
    client = AnnualreviewsClient(None, {})
    article, issues = _publisher_article(client, doi, url, raw)
    assert not issues()
    first, second = article.metadata.author_records
    west, east = article.metadata.affiliations
    assert first.affiliation_ids == [east.affiliation_id]
    assert second.affiliation_ids == [west.affiliation_id]
    (contribution,) = article.metadata.contributions
    assert contribution.author_ids == [first.author_id, second.author_id]
    first.affiliation_ids = [west.affiliation_id]
    assert ("G4", "attribution_mismatch") in issues()
    first.affiliation_ids = [east.affiliation_id]
    contribution.author_ids.pop()
    assert ("G4", "attribution_mismatch") in issues()
    _, issues = _publisher_article(
        client, doi, url, raw.replace('content="2Lab East"', 'content="1Lab West"')
    )
    assert ("G4", "attribution_mismatch") in issues()


@pytest.mark.parametrize("panel_class", ["", 'class="export-options"'])
def test_iop_export_buttons_do_not_claim_prose_with_the_same_label(panel_class):
    from paper_fetch.providers.iop import IopClient

    doi = "10.1088/1234-5678/abc"
    url = "https://iopscience.iop.org/article/" + doi
    title = "Export citation and abstract BibTeX RIS"
    raw = f"""<div class="article-content">
      <div class="article-abstract"><h2>Abstract</h2>
      <div class="article-text wd-jnl-art-abstract"><p class="export-options">{title}</p></div>
      <p {panel_class}><small>Export citation and abstract</small><span class="btn-multi-block">
      <a class="wd-btn-cit-abs-bib" data-ga-event="view-abstract--bibtex" href="/export?type=bib">BibTeX</a>
      <a class="wd-btn-cit-abs-ris" data-ga-event="view-abstract--ris" href="/export?type=ris">RIS</a>
      </span></p></div>
      <section property="articleBody"><h2>Results</h2><p>{"The response is proportional to concentration. " * 27}</p>
      </section></div>"""
    article, issues = _publisher_article(IopClient(None, {}), doi, url, raw)
    assert not issues()
    assert article.metadata.abstract == title
    output = article.to_ai_markdown(max_tokens="full_text")
    assert output.count(title) == 1
    assert "/export?type" not in output


def test_annual_related_video_is_a_link_owned_by_its_media_card():
    from paper_fetch.providers.annualreviews import AnnualreviewsClient

    doi = "10.1146/annurev-fit-123"
    url = "https://www.annualreviews.org/content/journals/" + doi
    cards = "".join(
        f"""<div class="metaDataBlock__Item"><h3>Associated Article</h3>
      <div class="consanguinityBlurbContainer">Related records</div>
      <a href="/content/multimedia/10.1146/test.{n}">Video {n}</a></div>"""
        for n in [2, 1]
    )
    raw = f"""<section id="tabbedpages"><div id="abstract_content">
      <div class="metaDataBlock">{cards}</div></div>
      <div id="itemFullTextId"><div class="articleSection">
      <div class="sectionDivider"><div class="tl-main-part title">Results</div></div>
      <p>{"The test was repeated at both sites. " * 43}</p></div></div></section>"""
    article, issues = _publisher_article(AnnualreviewsClient(None, {}), doi, url, raw)
    assert not issues()
    second, first = (s for s in article.sections if s.kind == "supplementary")
    assert second.source_selector != first.source_selector
    assert "Video 2" in second.text and "Video 1" in first.text
    assert not any("multimedia" in (a.url or "") for a in article.assets)
    block = first.segments[-1]
    (link,) = block.content
    first.segments = (
        *first.segments[:-1],
        replace(
            block,
            content=(
                replace(link, destination=second.segments[-1].content[0].destination),
            ),
        ),
    )
    assert ("G4", "reference_target_mismatch") in issues()


def test_shared_note_uses_card_targets_and_unresolved_initials_stay_unassigned():
    from paper_fetch.providers.aip import AipClient

    def card(name, marked):
        footnote = (
            """<span class="info-card-footnote"><a href="javascript:;" data-open="N"
                reveal-id="N" class="xref-author-notes">†</a></span>"""
            if marked
            else ""
        )
        return f"""<div class="al-author-name"><span class="al-author-info-wrap"><div class="info-card-author">
        <div class="name-role-wrap"><div class="info-card-name">{name}{footnote}</div></div>
        <div class="info-card-affilitation"><div class="aff">Shared institute</div></div>
        <div class="info-card-location"><a href="https://orcid.org/{name[0]}">ORCID</a></div>
        </div></span></div>"""

    html = f"""<div class="content-inner-wrap"><div class="widget-ArticleTopInfo">
        <div class="wi-authors">{card("Alice Doe", True)}{card("Ben Poe", False)}{card("Chris Roe", True)}</div>
        <div class="wi-footnotes"><div class="article-footnote">
        <div class="fn" content-id="N" id="N"><span>†</span><p>These authors contributed equally to this study.</p></div>
        </div></div></div><article class="article-body"><div class="widget-ArticleFulltext">
        <h2>Results</h2><p>{"The findings agree across the two sites. " * 32}</p>
        <h3 id="credit" class="section-title">Author Contributions</h3>
        <div class="article-section-wrapper" data-section-parent-id="credit"><p>A.D. evaluated the data.</p></div>
        <h2 id="support" class="backsection-title">Funding</h2>
        <div class="article-section-wrapper" data-section-parent-id="support"><p>
          <a href="https://doi.org/10.13039/001">Foundation</a> awarded <span property="awardNumber">A1</span> to C.R.</p></div>
        </div></article></div>"""
    article, issues = _publisher_article(
        AipClient(None, {}),
        "10.1063/5.1234567",
        "https://pubs.aip.org/jap/article/1/1/1",
        html,
    )
    assert not issues()
    metadata = article.metadata
    a, b, c = metadata.author_records
    shared, personal = metadata.contributions
    assert [a.author_id, c.author_id] == shared.author_ids
    assert a.equal_contribution and c.equal_contribution and not b.equal_contribution
    assert (
        personal.source_text == "A.D. evaluated the data." and not personal.author_ids
    )
    (grant,) = metadata.funding
    assert grant.agency == "Foundation" and grant.award_numbers == ["A1"]
    assert not grant.recipient_ids
    for record, field, changed in (
        (a, "identifiers", b.identifiers),
        (c, "affiliation_ids", a.affiliation_ids),
        (a, "contribution_ids", []),
        (shared, "author_ids", [a.author_id, b.author_id]),
        (personal, "author_ids", [a.author_id]),
        (grant, "award_numbers", ["A2"]),
        (grant, "recipient_ids", [c.author_id]),
    ):
        original = getattr(record, field)
        setattr(record, field, changed)
        assert ("G4", "attribution_mismatch") in issues()
        setattr(record, field, original)


@pytest.mark.parametrize("unique", [True, False])
def test_a_complete_name_in_an_equal_contribution_statement_must_be_unique(unique):
    from paper_fetch.providers.aip import AipClient

    names = ["Alice Doe", "Ben Poe"] + ([] if unique else ["Alice Doe"])
    cards = "".join(
        f"""<div class="al-author-name"><span class="al-author-info-wrap"><div class="info-card-author">
       <div class="name-role-wrap"><div class="info-card-name">{name}</div></div>
       </div></span></div>"""
        for name in names
    )
    raw = f"""<div class="widget-ArticleTopInfo"><div class="wi-authors">{cards}</div></div>
       <article class="article-body"><div class="widget-ArticleFulltext">
       <h2>Results</h2><p>{"A physical measurement was made in both labs. " * 33}</p>
       <div class="paywall"><h3 class="section-title" id="credit">Author Contributions</h3></div>
       <div class="paywall"><div class="article-section-wrapper" data-section-parent-id="credit">
       <p>Alice Doe and Ben Poe contributed equally to this work.</p></div></div>
       </div></article>"""
    article, issues = _publisher_article(
        AipClient(None, {}),
        "10.1063/5.1234567",
        "https://pubs.aip.org/jap/article/1/1/1",
        raw,
    )
    assert not issues()
    (note,) = article.metadata.contributions
    assert note.author_ids == (
        [a.author_id for a in article.metadata.author_records] if unique else []
    )
    assert article.to_ai_markdown(max_tokens="full_text").count(note.source_text) == 1


def test_acs_search_widgets_cannot_reassign_an_article_to_an_issue():
    from paper_fetch.providers.acs import AcsClient

    citation = "https://doi.org/10.1021/a.123"
    html = f"""<div class="article-body"><div class="article-section-wrapper">
       <h2>Results</h2><p>{"The sample was dissolved in a glass vial. " * 34}</p>
       <div class="ref-list"><div class="ref"><div class="ref-content"><div class="ref-label">1.</div>
       <div class="citation mixed-citation"><div class="crossref-doi"><a href="/author">Author's article</a></div>
       <div class="pub-id-doi"><a href="{citation}">{citation}</a></div>
       <div class="crossref-doi js-ref-link">Article erratum. <a href="https://dx.doi.org/10.1021/a.v1">Crossref</a></div>
       <div class="crossref-doi js-ref-link"><a href="/method">Crossref</a></div>
       <div class="adsDoiReference hide"><a href="https://adsabs.harvard.edu/?qsearch=10.1021/a.v1">Search ADS</a></div>
       <div class="xslopenurl empty-target"><span class="inst-open-url-holders">
       <a href="https://example.com/?rft_id=info:doi/10.1021/a.v1">OpenURL</a></span></div></div></div></div></div>
       </div></div>"""
    article, issues = _publisher_article(
        AcsClient(None, {}), "10.1021/abc", "https://pubs.acs.org/doi/10.1021/abc", html
    )
    assert not issues()
    (ref,) = article.references
    assert ref.raw_identifier == citation
    assert "Author's article" in ref.raw and "10.1021/a.v1" not in ref.raw
    assert "Article erratum." in ref.raw and "https://pubs.acs.org/method" in ref.raw


def test_rsc_author_without_card_owns_each_adjacent_institution():
    from paper_fetch.providers.rsc import RscClient

    doi = "10.1039/d5sc03855c"
    raw = f"""<html><head><meta name="citation_doi" content="{doi}">
    <meta name="citation_author" content="Poe, A.">
    <meta name="citation_author_institution" content="Laboratory A">
    <meta name="citation_author" content="Doe, B.">
    <meta name="citation_author_institution" content="Laboratory A">
    <meta name="citation_author_institution" content="Institute B">
    <meta name="citation_title" content="Study"></head><body>
    <div class="article-body"><div class="widget-ArticleFulltext">
    <div class="widget-items" data-widgetname="ArticleFulltext">
    <h2 class="section-title" id="res">Results</h2>
    <div class="article-section-wrapper" data-section-parent-id="res">
    <p>{"The yield was measured under controlled conditions. " * 30}</p>
    </div></div></div></div></body></html>"""
    article, issues = _publisher_article(
        RscClient(None, {}),
        doi,
        "https://pubs.rsc.org/sc/article/16/35/16027/894100/study",
        raw,
    )
    assert not issues()
    first, second = article.metadata.author_records
    a, b, c = article.metadata.affiliations
    assert a.text == b.text == "Laboratory A" and a.affiliation_id != b.affiliation_id
    assert c.text == "Institute B"
    assert first.affiliation_ids == [a.affiliation_id]
    assert second.affiliation_ids == [b.affiliation_id, c.affiliation_id]
    first.affiliation_ids[0], second.affiliation_ids[0] = (
        b.affiliation_id,
        a.affiliation_id,
    )
    assert ("G4", "attribution_mismatch") in issues()


def test_oup_structured_abstract_owns_each_native_div_title_and_heading():
    from paper_fetch.providers.oxfordacademic import OxfordAcademicClient
    from tests.support.oxford_html import build_oxford_html_payload
    from tests.support.verification.source_audit import audit_source

    raw = f"""<meta name="citation_title" content="A result">
       <div class="widget-ArticleTopInfo"><h1 class="wi-article-title">A result
       <i class="icon-availability_unlocked" title="Purchased"><span class="screenreader-text">Purchased</span></i>
       </h1></div><article class="article-body"><div class="widget-ArticleFulltext">
       <h2 class="abstract-title">Abstract</h2><section class="abstract">
       <div class="sec"><div class="title">Motivation</div><p class="chapter-para">Background.</p></div>
       <div class="sec"><div class="title">Results</div><p class="chapter-para">Purchased.</p></div></section>
       <h2>Results</h2><p class="chapter-para">{"The quantity was estimated. " * 48}</p>
       </div></article>"""
    payload = build_oxford_html_payload(
        raw, "https://academic.oup.com/bioinformatics/article/1/2/3", "10.1093/abc"
    )
    client = OxfordAcademicClient(None, {})
    article = article_from_payload(
        client.to_article_model({"doi": "10.1093/abc"}, payload).to_dict()
    )

    def mismatch():
        return {
            (i["gate"], i["code"])
            for i in audit_source(payload.content, article)["checks"]["issues"]
        }

    assert not mismatch()
    assert article.metadata.title == "A result"
    assert "Purchased." in article.metadata.abstract
    _, first, second = (s for s in article.sections if s.kind == "abstract")
    assert first.parent_id and first.parent_id == second.parent_id
    first.rich_heading = second.rich_heading
    assert ("G4", "section_owner_mismatch") in mismatch()


def test_signed_metadata_and_author_card_links_keep_their_public_parameters(tmp_path):
    from paper_fetch.providers.iop import IopClient
    from tests.support.replay import freeze_reading_artifacts

    doi = "10.1088/1234-5678/abc"
    url = "https://iopscience.iop.org/article/" + doi
    private = "https://example.org/data?x=1&amp;token=FAKE_MARKER&amp;y=2"
    public = "https://example.org/data?x=1&y=2"
    markup = "".join(
        f'<meta name="citation_{name}" content="Study {private}">'
        for name in ("title", "author", "journal_title", "article_type", "keyword")
    )
    markup += f"""<div id="page-content"><div class="article-head"><div id="nav-dropdown-authors">
       <dl><dt class="author-list__name">Study {private}</dt><dd>
       <p class="author-list__heading">AFFILIATIONS</p><div><p>Lab {private}</p></div>
       <p class="author-list__heading">EMAIL</p><div><p><a href="{private}">Contact</a></p></div>
       <p><a href="https://orcid.org/0000-0001-2345-6789?token=FAKE_MARKER">ORCID</a></p></dd></dl>
       </div></div><article class="article-content"><section class="article-text" property="articleBody">
       <h2>Results</h2><p>{"The response is proportional to concentration. " * 27}</p>
       </section></article></div>"""
    from tests.support.verification.source_audit import audit_source

    client = IopClient(None, {})
    payload = build_html_payload(client, markup, url, {"doi": doi})
    article = article_from_payload(
        client.to_article_model({"doi": doi}, payload).to_dict()
    )
    data = article.metadata
    assert "FAKE_MARKER" in payload.content.body.decode()
    assert "FAKE_MARKER" not in article.to_json()
    assert data.title == data.journal == data.article_type == "Study " + public
    assert data.authors == data.keywords == [data.title]
    (author,) = data.author_records
    assert author.display_name == data.title
    assert author.identifiers == ["https://orcid.org/0000-0001-2345-6789"]
    assert data.affiliations[0].text == "Lab " + public
    (note,) = data.author_notes
    assert note.links == [public] and note.author_ids == [author.author_id]
    assert not audit_source(payload.content, article)["checks"]["issues"]
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "read", "none", root=tmp_path
    )
    assert not checks.issues
    assert all(b"FAKE_MARKER" not in file for file in files.values())
    note.links = [public.partition("&")[0]]
    data.title = data.title.partition("&")[0]
    issues = audit_source(payload.content, article)["checks"]["issues"]
    assert {("G2", "metadata_mismatch"), ("G4", "attribution_mismatch")} <= {
        (i["gate"], i["code"]) for i in issues
    }


@pytest.mark.parametrize("panel", [False, True])
def test_annual_attribute_abstract_keeps_its_real_node_and_literal_text(
    panel, tmp_path
):
    from paper_fetch.providers.annualreviews import AnnualreviewsClient
    from tests.support.replay import freeze_reading_artifacts

    doi = "10.1146/annurev-example"
    url = "https://www.annualreviews.org/content/journals/" + doi
    original = (
        "3 &lt; 4 and CO&lt;sub&gt;2&lt;/sub&gt; &amp;notin; "
        "https://example.org/a?x=1&amp;token=PRIVATE_FIELD&amp;y=2"
    )
    native = '<div class="article-abstract"><h2>Abstract</h2><p>CO<sub>2</sub> results.</p></div>'
    html = f"""<meta property="dc.abstract" content="Another version.">
        <meta name="CITATION_ABSTRACT" content="{original}">
        <article id="html-body">{native if panel else ""}
        <div class="articleSection"><p>{"We repeated the observations. " * 31}</p></div></article>"""
    article, issues = _publisher_article(AnnualreviewsClient(None, {}), doi, url, html)
    assert not issues()
    (abstract,) = [s for s in article.sections if s.kind == "abstract"]
    (block,) = abstract.segments
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "read", "none", root=tmp_path
    )
    assert not checks.issues
    assert "PRIVATE_FIELD" not in article.to_json()
    assert all(b"PRIVATE_FIELD" not in file for file in files.values())
    if panel:
        assert article.metadata.abstract == "CO<sub>2</sub> results."
        assert block.source.node_path.endswith("/div[1]/p[1]")
        body = next(s for s in article.sections if s.kind == "body")
        assert body.segments[0].source.node_path.endswith("/div[2]/p[1]")
        abstract.segments = ()
        body.segments = (block, *body.segments)
        assert ("G4", "section_owner_mismatch") in issues()
    else:
        assert block.source.resource_id == "primary"
        assert block.source.node_path == "/html[1]/head[1]/meta[2]"
        (field,) = block.content
        assert (
            field.value
            == "3 < 4 and CO<sub>2</sub> &notin; https://example.org/a?x=1&y=2"
        )
        assert b"CO&lt;sub&gt;2&lt;/sub&gt; &amp;notin;" in files["body.md"]
        abstract.segments = (
            replace(block, content=(replace(field, value="Another version."),)),
        )
        assert ("G2", "inline_semantics_lost") in issues()
        abstract.segments = (block,)
        abstract.region = "body"
        assert ("G4", "section_owner_mismatch") in issues()
        abstract.region = "abstract"
        article.metadata.abstract = "Another version."
        assert ("G2", "metadata_mismatch") in issues()
        article.sections.remove(abstract)
        assert ("G2", "block_missing") in issues()
