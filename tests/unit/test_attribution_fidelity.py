"""F04. Assert relation endpoints directly against immutable HTML source examples."""

import pytest
from bs4 import BeautifulSoup

from paper_fetch.models.attribution import (
    AffiliationRecord,
    AuthorNoteRecord,
    AuthorRecord,
    ContributionRecord,
    FundingRecord,
)
from paper_fetch.models.codec import metadata_from_payload, model_to_payload
from paper_fetch.models.schema import Metadata
from paper_fetch.providers._science_sections import _inline_statements
from paper_fetch.providers._springer_authors import springer_attribution
from paper_fetch.providers.atypon_browser_workflow.article_objects import (
    contributor_attribution,
)
from tests.support.verification.attribution_fidelity import check_attribution
from tests.support.verification.fidelity import Checks


def production_metadata(source, provider="springer"):
    """Keep the control rows independent from the values read through production."""
    url = "https://example.org/article"
    if provider == "springer":
        payload = springer_attribution(source, url)
    else:
        payload = contributor_attribution(
            source,
            url,
            inline_statements=_inline_statements if provider == "science" else None,
        )
    metadata = metadata_from_payload(
        {"landing_page_url": "https://example.org/article", **payload}
    )
    return metadata_from_payload(model_to_payload(metadata))


@pytest.mark.parametrize(
    ("provider", "name", "institution"),
    [
        ("springer", "Ada", "Institute A"),
        ("science", "Bo", "Institute B"),
        ("pnas", "Bo", "Institute B"),
    ],
)
def test_each_entry_owns_only_its_byline_format(provider, name, institution):
    """Synthetic mixed cards separate the two publisher template families."""
    source = BeautifulSoup(
        """
        <header class="c-article-header"><ul data-test="authors-list">
          <li><a data-test="author-name">Ada</a><sup><a href="#lab">1</a></sup></li>
        </ul></header>
        <ul class="c-article-author-affiliation__list"><li id="lab">
          <p class="c-article-author-affiliation__address">Institute A</p>
        </li></ul>
        <section id="tab-contributors"><div property="author">
          <div class="heading"><span property="givenName">Bo</span></div>
          <div class="affiliations"><div property="affiliation">Institute B</div></div>
        </div></section>
        """,
        "html.parser",
    )
    actual = production_metadata(source, provider)
    assert actual.authors == [name]
    [person] = actual.author_records
    [address] = actual.affiliations
    assert address.text == institution
    assert person.affiliation_ids == [address.affiliation_id]


def test_source_position_counts_equal_siblings_without_working_copy_markers():
    from tests.support.verification.source_coverage import source_selector

    page = BeautifulSoup(
        '<section id="authors"><h2>Names</h2><div><p>A. Rao</p><i>or</i>'
        '<p data-paper-fetch-source="#other">A. Rao</p></div></section>',
        "html.parser",
    )
    first, second = page.find_all("p")
    assert source_selector(first) == "#authors > div:nth-of-type(1) > p:nth-of-type(1)"
    assert source_selector(second) == "#authors > div:nth-of-type(1) > p:nth-of-type(2)"


def review(source, metadata, provider="springer"):
    original = str(source)
    checks = Checks()
    check_attribution(
        checks, root=source, provider=provider, metadata=metadata, nodes={}, sections=()
    )
    assert str(source) == original
    return checks


@pytest.mark.parametrize(
    "fault",
    [
        "orcid",
        "author_order",
        "affiliation",
        "author_ids",
        "text",
        "shared_note",
        "note_owner",
        "note_reference",
        "correspondence",
        "corresponding_marker",
        "initials",
        "duplicate_id",
    ],
)
def test_f04_byline_and_shared_notes_must_have_both_endpoints(fault):
    source = BeautifulSoup(
        """
    <header class="c-article-header"><ul data-test="authors-list">
    <li id="a"><a data-test="author-name" data-corresp-id="c1">Ada</a>
    <a href="https://orcid.org/0000-0001-1111-1111">ID</a>
    <sup><a href="#lab">1</a><a href="#equal">†</a></sup></li>
    <li id="b"><a data-test="author-name">Bo</a>
    <a href="https://orcid.org/0000-0002-2222-2222">ID</a>
    <sup><a href="#lab">1</a><a href="#uni">2</a><a href="#equal">†</a></sup></li>
    </ul></header>
    <div id="author-information-content">
      <ol class="c-article-author-information__list"><li id="equal">Equal contribution.</li></ol>
      <ol class="c-article-author-affiliation__list">
        <li id="lab"><p class="c-article-author-affiliation__address">Laboratory</p></li>
        <li id="uni"><p class="c-article-author-affiliation__address">University</p></li>
      </ol>
      <p id="corresponding-author-list"><a id="corresp-c1">Ada</a></p>
    </div>
    <section data-title="Funding"><p id="f">Support for A.</p></section>
    <footer><a href="https://orcid.org/0000-0003-3333-3333">Editor</a></footer>
    """,
        "html.parser",
    )
    first = AuthorRecord(
        "a",
        "Ada",
        0,
        ["https://orcid.org/0000-0001-1111-1111"],
        ["one"],
        ["eq", "cor"],
        source_selector="#a",
        corresponding=True,
    )
    second = AuthorRecord(
        "b",
        "Bo",
        1,
        ["https://orcid.org/0000-0002-2222-2222"],
        ["one", "two"],
        ["eq"],
        source_selector="#b",
    )
    equal = AuthorNoteRecord(
        "eq", "author_note", ["a", "b"], "Equal contribution.", [], "#equal"
    )
    correspondence = AuthorNoteRecord(
        "cor", "correspondence", ["a"], "Ada", [], "#corresponding-author-list"
    )
    metadata = Metadata(
        authors=["Ada", "Bo"],
        author_records=[first, second],
        affiliations=[
            AffiliationRecord("one", None, "Laboratory", "#lab"),
            AffiliationRecord("two", None, "University", "#uni"),
        ],
        author_notes=[equal, correspondence],
        funding=[FundingRecord("grant", None, [], [], "Support for A.", "#f")],
    )
    assert not review(source, metadata).issues
    actual = production_metadata(source)
    assert not review(source, actual).issues
    assert [n.author_ids for n in actual.author_notes] == [
        [actual.author_records[0].author_id, actual.author_records[1].author_id],
        [actual.author_records[0].author_id],
    ]
    if fault == "orcid":
        first.identifiers, second.identifiers = second.identifiers, first.identifiers
    elif fault == "author_order":
        metadata.author_records.reverse()
    elif fault == "affiliation":
        first.affiliation_ids, second.affiliation_ids = (
            second.affiliation_ids,
            first.affiliation_ids,
        )
    elif fault == "author_ids":
        second.author_id = first.author_id
    elif fault == "text":
        metadata.affiliations[0].text = "Other lab"
    elif fault == "shared_note":
        metadata.author_notes.pop(0)
        first.note_ids.remove("eq")
        second.note_ids.remove("eq")
    elif fault == "note_owner":
        equal.author_ids.pop()
        second.note_ids.clear()
    elif fault == "note_reference":
        first.note_ids.remove("eq")
    elif fault == "correspondence":
        correspondence.author_ids = ["b"]
    elif fault == "corresponding_marker":
        first.corresponding = None
    elif fault == "initials":
        metadata.funding[0].recipient_ids = ["a"]
    elif fault == "duplicate_id":
        metadata.affiliations[1].affiliation_id = "one"
        second.affiliation_ids = ["one", "one"]
    assert review(source, metadata).codes("G4") == ("attribution_mismatch",)


def test_shared_contribution_requires_both_the_statement_and_a_personal_reference():
    page = BeautifulSoup(
        """
        <header class="c-article-header"><ul data-test="authors-list">
          <li><a data-test="author-name">A</a><sup><a href="#na1">†</a></sup></li>
          <li><a data-test="author-name">B</a><sup><a href="#na1">†</a><a href="#na2">‡</a></sup></li>
          <li><a data-test="author-name">C</a><sup><a href="#na2">‡</a></sup></li>
        </ul></header>
        <ol class="c-article-author-information__list">
          <li id="na1"><p>These authors contributed equally: A, B.</p></li>
          <li id="na2"><p>These authors jointly supervised this work: B, C.</p></li>
        </ol>
        """,
        "html.parser",
    )
    data = production_metadata(page)
    a, b, c = data.author_records
    assert (a.equal_contribution, b.equal_contribution, c.equal_contribution) == (
        True,
        True,
        None,
    )
    assert [note.author_ids for note in data.author_notes] == [
        [a.author_id, b.author_id],
        [b.author_id, c.author_id],
    ]
    assert not review(page, data).issues
    b.equal_contribution = None
    assert review(page, data).codes("G4") == ("attribution_mismatch",)
    b.equal_contribution = c.equal_contribution = True
    assert review(page, data).codes("G4") == ("attribution_mismatch",)


@pytest.mark.parametrize("provider", ["science", "pnas"])
def test_f04_card_contact_links_and_correspondence_have_distinct_owners(provider):
    source = BeautifulSoup(
        """
        <section id="tab-contributors">
          <div id="a" property="author"><div class="heading">
            <span property="givenName">Ada</span>
            <a property="email" href="mailto:ada@example.org?cc=other@example.org"></a>
            <a role="doc-noteref" href="#cor1">*</a>
          </div></div>
          <div id="b" property="author"><div class="heading">
            <span property="givenName">Bo</span>
            <a property="email" href="mailto:bo@example.org"></a>
          </div></div>
          <div class="author-notes"><div id="cor1" role="paragraph">
            * Correspondence <a href="mailto:ada@example.org">Ada</a>
            <a href="mailto:other@example.org">Other</a>
          </div></div>
        </section>
        """,
        "html.parser",
    )
    actual = production_metadata(source, provider)
    assert not review(source, actual, provider).issues
    a, b = actual.author_records
    first, second, note = actual.author_notes
    assert (a.corresponding, b.corresponding) == (True, None)
    assert first.links == ["mailto:ada@example.org?cc=other@example.org"]
    assert second.links == ["mailto:bo@example.org"]
    assert note.links == ["mailto:ada@example.org", "mailto:other@example.org"]
    assert a.note_ids == [first.record_id, note.record_id]
    assert b.note_ids == [second.record_id]
    assert note.author_ids == [a.author_id]
    b.corresponding = True
    assert review(source, actual, provider).codes("G4") == ("attribution_mismatch",)
    b.corresponding = None
    first.links = [note.links[0]]
    assert review(source, actual, provider).codes("G4") == ("attribution_mismatch",)


def test_f04_protected_contact_and_correspondence_keep_original_links_and_owners():
    source = BeautifulSoup(
        """
        <section id="tab-contributors">
          <div id="a" property="author"><div class="heading">
            <span property="givenName">Ada</span>
            <a property="email" href="/cdn-cgi/l/email-protection#contact"><span class="__cf_email__" data-cfemail="contact">[email protected]</span></a>
            <sup><a role="doc-noteref" href="#cor1">*</a></sup>
          </div></div>
          <div id="b" property="author"><div class="heading">
            <span property="givenName">Bo</span>
          </div></div>
          <div class="core-authors-notes"><div id="cor1" role="paragraph">
            Corresponding author. Email:
            <a href="/cdn-cgi/l/email-protection#note"><span class="__cf_email__" data-cfemail="note">[email protected]</span></a>
          </div></div>
        </section>
        """,
        "html.parser",
    )
    actual = production_metadata(source, "science")
    a, b = actual.author_records
    contact, note = actual.author_notes
    assert (a.corresponding, b.corresponding) == (True, None)
    assert contact.role == "contact" and note.role == "correspondence"
    assert contact.links == ["https://example.org/cdn-cgi/l/email-protection#contact"]
    assert note.links == ["https://example.org/cdn-cgi/l/email-protection#note"]
    assert contact.author_ids == note.author_ids == [a.author_id]
    assert not review(source, actual, "science").issues
    contact.links = note.links
    assert review(source, actual, "science").codes("G4") == ("attribution_mismatch",)


@pytest.mark.parametrize(
    "fault", ["credit", "merged", "agency", "award", "recipient", "links"]
)
def test_f04_card_roles_and_distinct_statements_inside_one_paragraph(fault):
    source = BeautifulSoup(
        """
    <section id="acknowledgments"><div role="paragraph">
       <b id="fund">Funding:</b><a href="https://doi.org/10.13039/001">Grant</a>
       <span property="awardNumber">AB12</span> for <a href="#a">Ada</a>
       <b id="contrib">Author contributions:</b> A. designed the work.
       <b>Competing interests:</b> None.
    </div><div role="paragraph">We studied <b>Funding:</b> in peer review.</div></section>
    <section id="tab-contributors"><div class="core-authors">
      <div property="author" id="a">
        <div class="heading"><span property="givenName">Ada</span><span property="familyName">Lee</span></div>
        <div class="content"><div class="affiliations">
         <div id="unit" property="affiliation">Laboratory</div></div>
         <div class="core-credits" id="credit">Roles: Formal analysis</div>
        </div>
      </div>
    </div></section>
    """,
        "html.parser",
    )
    author = AuthorRecord(
        "a",
        "Ada Lee",
        0,
        affiliation_ids=["unit"],
        contribution_ids=["roles"],
        source_selector="#a",
    )
    credit = ContributionRecord(
        "roles", "contribution", ["a"], "Roles: Formal analysis", [], "#credit"
    )
    statement = ContributionRecord(
        "statement",
        "contribution",
        [],
        "Author contributions: A. designed the work.",
        [],
        "#contrib",
    )
    fund = FundingRecord(
        "g", "Grant", ["AB12"], ["a"], "Funding: Grant AB12 for Ada", "#fund"
    )
    metadata = Metadata(
        authors=["Ada Lee"],
        author_records=[author],
        affiliations=[AffiliationRecord("unit", None, "Laboratory", "#unit")],
        contributions=[statement, credit],
        funding=[fund],
    )
    assert not review(source, metadata, "science").issues
    actual = production_metadata(source, "science")
    assert not review(source, actual, "science").issues
    assert [r.source_text for r in actual.contributions] == [
        statement.source_text,
        credit.source_text,
    ]
    assert actual.funding[0].source_text == fund.source_text
    actual.contributions[-1].author_ids.clear()
    assert review(source, actual, "science").codes("G4") == ("attribution_mismatch",)
    if fault == "credit":
        author.contribution_ids.clear()
        metadata.contributions.pop()
    elif fault == "merged":
        fund.source_text += " " + statement.source_text
    elif fault == "agency":
        fund.agency = "Other"
    elif fault == "award":
        fund.award_numbers = []
    elif fault == "recipient":
        fund.recipient_ids = []
    elif fault == "links":
        statement.links = ["https://example.test"]
    assert review(source, metadata, "science").codes("G4") == ("attribution_mismatch",)


def test_f04_same_name_and_group_are_distinct_byline_positions():
    source = BeautifulSoup(
        """
        <meta name="citation_author" content="Lee, Ada">
        <meta name="citation_author" content="Lee, Ada">
        <header class="c-article-header"><ul data-test="authors-list">
          <li><a data-test="author-name" data-author-search="Lee, Ada">Ada Lee</a></li>
          <li><a data-test="author-name" data-author-search="Lee, Ada">Ada Lee</a></li>
          <li><a data-test="author-name" href="#team">Team</a></li>
        </ul></header>
        <div class="c-article-author-institutional-author" id="team">
          <ul><li>Bo</li><li>Dee</li></ul>
        </div>
    """,
        "html.parser",
    )
    actual = production_metadata(source)
    assert actual.authors == ["Ada Lee", "Ada Lee", "Team"]
    assert len({a.author_id for a in actual.author_records}) == 3
    [members] = actual.author_notes
    assert members.role == "group_members" and members.source_text == "Bo Dee"
    assert members.author_ids == [actual.author_records[2].author_id]
    assert not review(source, actual).issues
    actual.authors.pop(1)
    assert review(source, actual).codes("G2") == ("metadata_mismatch",)
    actual.authors.insert(1, "Ada Lee")
    members.author_ids = []
    assert review(source, actual).codes("G4") == ("attribution_mismatch",)


@pytest.mark.parametrize(
    "fault", ["none", "owner", "identifier", "field", "extra_credit", "card_location"]
)
def test_wiley_paired_cards_keep_distinct_fields_and_explicit_contributors(fault):
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers.wiley import WileyClient
    from paper_fetch.runtime import RuntimeContext
    from tests.support._paper_fetch_support import RecordingTransport
    from tests.support.browser_assets import browser_payload
    from tests.support.verification.inline_fidelity import xml_targets
    from tests.support.verification.source_coverage import source_elements
    from tests.support.verification.wiley_byline import check_wiley_byline

    html = """
    <html><head>
    <meta name="citation_author" content="A. Rao"/>
    <meta name="citation_author" content="A. Rao"/>
    </head><body>
    <article lang="en"><h1>Explicit contributor links</h1>
    <div class="article-citation">
      <div id="a1" class="author-info">
        <p class="author-name">A. Rao</p>
        <p>Department A</p><p>Contribution: Methodology</p>
      </div>
      <div id="a2" class="author-info">
        <p class="author-name">A. Rao</p><p>Department B</p>
      </div>
      <div id="am1" class="author-info">
        <p class="author-type">Corresponding Author</p>
        <p class="author-name">A. Rao</p>
        <ul class="sm-account"><li><a href="https://orcid.org/0000-0002-1825-0097"><i class="icon-orcid"></i>ORCID</a></li></ul>
        <p>Department A</p><p>Department C</p>
        <p>Email: <a class="corr-email" href="mailto:author@example.org">author@example.org</a></p>
        <p>Contribution: Methodology</p>
      </div>
    </div>
    <section class="article-section article-section__full">
    <h2>Results</h2><div class="article-section__content">
      <p>Two contributors have identical names. The original author byline records two distinct people, each with their own institutional links, and only the first has a corresponding address.</p>
      <p>In the mobile view an additional institution occurs in the first card. An account identifier occurs there as well. These fields should survive through delivery without duplicate addresses.</p>
    </div></section></article></body></html>
    """
    metadata = {"doi": "10.1111/example", "title": "Explicit contributor links"}
    client = WileyClient(RecordingTransport({}), {})
    payload = browser_payload(
        client,
        html,
        "https://onlinelibrary.wiley.com/doi/full/10.1111/example",
        metadata,
    )
    with RuntimeContext(env={}, asset_profile="body") as context:
        model = client.to_article_model(metadata, payload, context=context)
    article = article_from_payload(model_to_payload(model))
    first, second = article.metadata.author_records
    assert first.corresponding and not second.corresponding
    assert [
        a.text
        for a in article.metadata.affiliations
        if a.affiliation_id in first.affiliation_ids
    ] == ["Department A", "Department C"]
    assert len(first.contribution_ids) == 1 and not second.contribution_ids
    assert article.sections[0].text.count("Department A") == 1
    assert "Department C" in article.sections[0].text
    if fault == "owner":
        article.metadata.contributions[0].author_ids = [second.author_id]
    elif fault == "identifier":
        second.identifiers, first.identifiers = first.identifiers, []
    elif fault == "field":
        article.sections[0].segments = article.sections[0].segments[:-1]
    elif fault == "extra_credit":
        second.contribution_ids = list(first.contribution_ids)
    sources = payload.content.source_inputs.sources
    if fault == "card_location":
        # A misplaced working-copy marker cannot certify its own location.
        sources.roots["primary"].select_one("#a1")["data-paper-fetch-source"] = "#a2"
        first.source_selector = "#a2"
    nodes = dict(source_elements(sources.roots["primary"]))
    checks = Checks()
    claimed = check_wiley_byline(
        checks, nodes, article, sources.resources["primary"], xml_targets(nodes)
    )
    assert claimed
    if fault == "none":
        assert not checks.issues
    else:
        assert "attribution_mismatch" in checks.codes("G4")
