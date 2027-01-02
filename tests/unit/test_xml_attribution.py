"""F04. Check typed bylines and statement edges against the original XML."""

import json
from dataclasses import replace

import pytest

from paper_fetch.models.codec import article_from_payload, model_to_payload
from paper_fetch.models.segments import Text
from paper_fetch.providers._payloads import build_provider_payload
from paper_fetch.providers.elsevier import ElsevierClient
from paper_fetch.providers.plos import PlosClient
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
from tests.support.verification.source_audit import audit_source

DOI = "10.1371/journal.pone.0012345"
URL = f"https://journals.plos.org/plosone/article/file?id={DOI}&type=manuscript"
JATS = f"""<article xmlns:xlink="http://www.w3.org/1999/xlink" article-type="research-article">
<front><journal-meta><journal-title>Research</journal-title></journal-meta>
<article-meta><article-id pub-id-type="doi">{DOI}</article-id>
<title-group><article-title>Study of measurement</article-title>
<alt-title alt-title-type="running-head">Short title</alt-title></title-group>
<contrib-group>
<contrib id="alice" equal-contrib="yes" corresp="yes" rid="a b">
<name><surname>Lee</surname></name>
<ext-link>https://orcid.org/0000-0002-1825-0097</ext-link>
<role content-type="http://credit.casrai.org/">Data analysis</role><xref rid="c"/>
</contrib>
<contrib id="lee" equal-contrib="yes" corresp="no">
<name><surname>Lee</surname></name><contrib-id contrib-id-type="orcid">0000-0001-5109-3700</contrib-id>
<xref ref-type="aff" rid="b"/><xref ref-type="author-notes" rid="c"/>
</contrib>
<author-comment content-type="econtrib"><p>Both contributed equally.</p></author-comment>
</contrib-group>
<aff id="a"><label>1</label> Laboratory A</aff><aff id="b"><sup>2</sup> Laboratory B</aff>
<author-notes><corresp id="c">Contact <ext-link xlink:href="mailto:info@example.org">office</ext-link>.</corresp></author-notes>
<funding-group><award-group id="award"><funding-source>Agency</funding-source><award-id>FX-1</award-id>
<principal-award-recipient><xref rid="lee"/></principal-award-recipient></award-group>
<funding-statement>A.L. received funding.</funding-statement></funding-group>
<permissions><license xlink:href="https://example.org/license"/></permissions>
<kwd-group><kwd>Rates</kwd><kwd>Flux</kwd></kwd-group>
<pub-date pub-type="epub"><year>2024</year><month>June</month><day>7</day></pub-date>
<related-article related-article-type="companion" xlink:href="info:doi/10.1371/journal.pone.0000100"/>
</article-meta></front><body><sec><title>Results</title><p>Observed.</p></sec></body></article>""".encode()

ELSEVIER = b"""<full-text-retrieval-response>
<coredata><doi>10.1016/example</doi><publicationName>Research</publicationName>
<coverDate>2024-08-01</coverDate><pubType>fla</pubType>
<openaccessUserLicense>https://example.org/terms</openaccessUserLicense></coredata>
<originalText><article><head><title>Measurements</title>
<author-group><author id="A" orcid="0000-0002-1825-0097"><given-name>Ann</given-name><surname>Lee</surname>
<cross-ref refid="i c"/><contributor-role role="https://credit.niso.org/investigation">Investigation</contributor-role></author>
<affiliation id="i"><label>a</label><textfn>Lab A</textfn><source-text>Mirror</source-text></affiliation>
<correspondence id="c"><text>Contact.</text></correspondence></author-group>
<keywords><keyword><text>Flow</text></keyword></keywords></head>
<body><sections><section><section-title>Results</section-title><para>Text.</para>
<para><grant-sponsor id="sponsor">Agency</grant-sponsor> <grant-number refid="sponsor">G32</grant-number></para>
</section></sections></body></article></originalText></full-text-retrieval-response>"""


def _source(xml=JATS):
    if xml.startswith(b"<article "):
        metadata = {"doi": DOI, "keywords": ["Rates", "Study"]}
        client = PlosClient(
            FixtureHtmlTransport({URL: http_response(URL, xml, "application/xml")}), {}
        )
        raw = client.fetch_raw_fulltext(DOI, metadata)
    else:
        metadata = {"doi": "10.1016/example", "keywords": ["Study", "Flow"]}
        client = ElsevierClient(FixtureHtmlTransport({}), {})
        raw = build_provider_payload(
            provider="elsevier",
            route_kind="official",
            route_name="xml_api",
            source_url="https://api.elsevier.com/example",
            content_type="text/xml",
            body=xml,
        )
    article = client.to_article_model(metadata, raw)
    assert raw.content.source_inputs.sources.resources["primary"].body == xml
    assert not audit_source(raw.content, article)["checks"]["issues"]
    wire = json.loads(json.dumps(model_to_payload(article)))
    restored = article_from_payload(wire)
    assert restored.metadata == article.metadata
    assert restored.to_ai_markdown(max_tokens="full_text") == article.to_ai_markdown(
        max_tokens="full_text"
    )
    assert not audit_source(raw.content, restored)["checks"]["issues"]
    return raw.content, restored


def test_jats_abstract_math_requires_its_own_compiler_diagnostic():
    xml = JATS.replace(
        b"</article-meta>",
        b'<abstract><p>A measured <inline-formula><math id="abs-x">'
        b"<mi>x</mi></math></inline-formula> value.</p></abstract></article-meta>",
    )
    content, article = _source(xml)
    (formula,) = article.quality.semantic_losses.formula_diagnostics
    assert formula["node_id"] == "abs-x" and formula["final_latex"] == "x"
    article.quality.semantic_losses.formula_diagnostics.clear()
    assert any(
        issue["code"] == "formula_diagnostic_missing"
        and issue["source"].endswith("/abstract[1]/p[1]")
        for issue in audit_source(content, article)["checks"]["issues"]
    )


def test_empty_funding_source_does_not_supply_an_agency():
    content, article = _source(
        JATS.replace(b"<funding-source>Agency</funding-source>", b"<funding-source/>")
    )
    award = article.metadata.funding[0]
    assert award.agency is None and award.award_numbers == ["FX-1"]
    award.agency = "Invented"
    assert "attribution_mismatch" in _codes(content, article, "G4")


def test_explicit_many_to_many_edges_and_unassigned_original_funding():
    _, article = _source()
    m = article.metadata
    assert m.authors == ["Lee", "Lee"]
    a, b = m.author_records
    assert a.identifiers == ["https://orcid.org/0000-0002-1825-0097"]
    assert a.equal_contribution and a.corresponding
    assert b.equal_contribution and b.corresponding is False
    assert a.affiliation_ids == ["a", "b"] and b.affiliation_ids == ["b"]
    assert m.affiliations[1].source_label == "2"
    assert [row.author_ids for row in m.contributions] == [["alice"], ["alice", "lee"]]
    assert m.author_notes[0].author_ids == ["alice", "lee"]
    assert m.author_notes[0].links == ["mailto:info@example.org"]
    assert m.funding[0].recipient_ids == ["lee"]
    assert (
        m.funding[1].source_text == "A.L. received funding."
        and not m.funding[1].recipient_ids
    )
    assert m.keywords == ["Rates", "Flux", "Study"]
    assert m.publication_dates == [
        dict(kind="online", value="2024-06-07", source="jats:pub-date:epub")
    ]
    assert m.relations[0]["doi"] == "10.1371/journal.pone.0000100"
    assert "Short title" in article.to_ai_markdown(max_tokens="full_text")


def test_missing_byline_flags_do_not_claim_negative_source_evidence():
    content, article = _source()
    wire = model_to_payload(article)
    for r in wire["metadata"]["author_records"]:
        del r["equal_contribution"], r["corresponding"]
    restored = article_from_payload(wire)
    assert all(
        r.corresponding is None and r.equal_contribution is None
        for r in restored.metadata.author_records
    )
    assert restored.to_ai_markdown(max_tokens="full_text") == article.to_ai_markdown(
        max_tokens="full_text"
    )
    assert "attribution_mismatch" in _codes(content, restored, "G4")


def _codes(content, article, gate):
    return {
        i["code"]
        for i in audit_source(content, article)["checks"]["issues"]
        if i["gate"] == gate
    }


@pytest.mark.parametrize(
    "fault",
    [
        "truncated",
        "subtitle",
        "merged",
        "second_version",
        "disowned",
        "swapped",
        "both",
    ],
)
def test_abstract_covers_all_scientific_subsections_of_the_first_version(fault):
    xml = ELSEVIER.replace(
        b"</head>",
        b"""<abstract xml:lang="es">
        <abstract-sec><section-title>Contexto</section-title>
        <simple-para>Sobre <italic>x</italic>.</simple-para></abstract-sec>
        <abstract-sec><section-title>Resultados</section-title>
        <simple-para>Un caso.</simple-para></abstract-sec></abstract>
        <abstract xml:lang="en"><abstract-sec><simple-para>One case.</simple-para>
        </abstract-sec></abstract></head>""",
    )
    content, article = _source(xml)
    text = "Contexto\n\nSobre *x*.\n\nResultados\n\nUn caso."
    assert article.metadata.abstract == text
    markdown = article.to_ai_markdown(max_tokens="full_text")
    assert (
        markdown.index("Resultados")
        < markdown.index("Un caso.")
        < markdown.index("One case.")
    )
    results = next(s for s in article.sections if s.heading == "Resultados")
    if fault in {"disowned", "swapped"}:
        if fault == "disowned":
            results.parent_id = None
        else:
            second = next(s for s in article.sections if s.text == "One case.")
            for s in article.sections:
                if s.heading in {"Contexto", "Resultados"}:
                    s.parent_id = second.section_id
        assert "section_owner_mismatch" in _codes(content, article, "G4")
        return
    if fault == "both":
        results.segments = ()
    article.metadata.abstract = {
        "truncated": "Sobre *x*.",
        "subtitle": text.replace("Resultados\n\n", ""),
        "merged": text + "\n\nOne case.",
        "second_version": "One case.",
        "both": text.removesuffix("\n\nUn caso."),
    }[fault]
    assert "metadata_mismatch" in _codes(content, article, "G2")


@pytest.mark.parametrize(
    "before,after",
    [("guide", "other"), ("$x$", "$y$"), ("\n\nThen", " Then"), ("Context", "Setup")],
)
def test_jats_abstract_retains_formula_and_link_without_title_or_translation(
    before, after
):
    content, article = _source(
        JATS.replace(
            b"</article-meta>",
            b"""<abstract><title/></abstract><abstract><title>Zusammenfassung</title>
            <sec><title>Context</title>
            <p>Check <ext-link xlink:href="https://example.test/guide">Read it</ext-link>.</p>
            </sec><p>Then <inline-formula><tex-math>x</tex-math></inline-formula>.</p>
            </abstract><trans-abstract><p>A later version.</p></trans-abstract></article-meta>""",
        )
    )
    expected = "Context\n\nCheck [Read it](https://example.test/guide).\n\nThen $x$."
    assert article.metadata.abstract == expected
    assert "A later version." in article.to_ai_markdown(max_tokens="full_text")
    article.metadata.abstract = expected.replace(before, after)
    assert "metadata_mismatch" in _codes(content, article, "G2")
    if before == "guide":
        assert "reference_target_mismatch" in _codes(content, article, "G4")


@pytest.mark.parametrize(
    "fault",
    [
        "author",
        "orcid",
        "duplicate",
        "order",
        "affiliation",
        "affiliation_id",
        "affiliation_label",
        "affiliation_text",
        "orphan",
        "extra",
        "corresponding",
        "equal",
        "contribution",
        "note",
        "links",
        "funding",
        "award",
        "unknown_recipient",
    ],
)
def test_jats_edges_require_both_source_endpoints(fault):
    content, article = _source()
    m = article.metadata
    a, b = m.author_records
    if fault == "author":
        a.display_name = "Other"
    elif fault == "orcid":
        a.identifiers, b.identifiers = b.identifiers, a.identifiers
    elif fault == "duplicate":
        m.author_records.append(a)
    elif fault == "order":
        a.source_order = 4
    elif fault == "affiliation":
        a.affiliation_ids.reverse()
    elif fault == "affiliation_id":
        m.affiliations[1].affiliation_id = "other"
    elif fault == "affiliation_label":
        m.affiliations[1].source_label = "3"
    elif fault == "affiliation_text":
        m.affiliations[1].text = "Lab C"
    elif fault == "orphan":
        m.affiliations.pop()
    elif fault == "extra":
        a.contribution_ids.append("new")
    elif fault == "corresponding":
        a.corresponding = False
    elif fault == "equal":
        b.equal_contribution = False
    elif fault == "contribution":
        m.contributions[1].author_ids.pop()
    elif fault == "note":
        m.author_notes[0].author_ids.pop()
    elif fault == "links":
        m.author_notes[0].links = ["mailto:other@example.org"]
    elif fault == "funding":
        m.funding[0].source_text = "Different."
    elif fault == "award":
        m.funding[0].award_numbers = []
    else:
        m.funding[1].recipient_ids = ["alice"]
    assert "attribution_mismatch" in _codes(content, article, "G4")


@pytest.mark.parametrize(
    "field",
    [
        "article_type",
        "journal",
        "abstract",
        "title",
        "authors",
        "license_urls",
        "keywords",
        "relations",
        "date_kind",
        "date_value",
        "short_title",
    ],
)
def test_jats_article_metadata_is_not_interchangeable(field):
    content, article = _source()
    data = article.metadata
    if field.startswith("date_"):
        data.publication_dates[0][field[5:]] = "other"
    elif field == "short_title":
        section = next(s for s in article.sections if s.heading == "Running title")
        block = section.segments[0]
        section.segments = (replace(block, content=(Text(block.source, "Changed"),)),)
    elif isinstance(getattr(data, field), list):
        getattr(data, field).pop()
    else:
        setattr(data, field, "Other")
    assert _codes(content, article, "G2") & {
        "metadata_mismatch",
        "inline_semantics_lost",
    }


@pytest.mark.parametrize(
    "fault",
    ["journal", "award", "role", "date", "license", "affiliation", "correspondence"],
)
def test_elsevier_coredata_and_sponsor_refid(fault):
    content, article = _source(ELSEVIER)
    m = article.metadata
    assert m.journal == "Research" and m.article_type == "fla"
    assert m.publication_dates[0]["value"] == "2024-08-01"
    assert m.keywords == ["Study", "Flow"]
    assert m.license_urls == ["https://example.org/terms"]
    assert m.affiliations[0].text == "Lab A"
    assert m.funding[0].award_numbers == ["G32"]
    assert m.contributions[0].links == ["https://credit.niso.org/investigation"]
    if fault == "journal":
        m.journal = None
    elif fault == "award":
        m.funding[0].award_numbers.clear()
    elif fault == "role":
        m.contributions[0].links.clear()
    elif fault == "date":
        m.publication_dates.clear()
    elif fault == "license":
        m.license_urls.clear()
    elif fault == "affiliation":
        m.affiliations[0].text = "Mirror"
    else:
        m.author_notes[0].author_ids.clear()
    if fault in {"journal", "date", "license"}:
        assert "metadata_mismatch" in _codes(content, article, "G2")
    else:
        assert "attribution_mismatch" in _codes(content, article, "G4")


@pytest.mark.parametrize(
    ("source", "field", "expected"),
    [
        (JATS, "1", "inline_semantics_lost"),
        (JATS, "Laboratory A", "inline_semantics_lost"),
        (JATS, "Lee, Lee:", "attribution_mismatch"),
        (JATS, "Data analysis", "inline_semantics_lost"),
        (JATS, "Both contributed equally.", "inline_semantics_lost"),
        (JATS, "FX-1", "inline_semantics_lost"),
        (JATS, "https://orcid.org/0000-0002-1825-0097", "attribution_mismatch"),
        (
            JATS,
            "https://doi.org/10.1371/journal.pone.0000100",
            "reference_target_mismatch",
        ),
        (ELSEVIER, "Ann Lee a ", "attribution_mismatch"),
        (ELSEVIER, "Lab A", "inline_semantics_lost"),
        (ELSEVIER, "Contact.", "inline_semantics_lost"),
    ],
    ids=lambda v: "JATS" if v == JATS else "Elsevier" if v == ELSEVIER else str(v),
)
def test_intact_records_do_not_cover_changed_visible_fields(source, field, expected):
    content, article = _source(source)
    section, block, item = next(
        (s, p, i)
        for s in article.sections
        for p in s.segments
        for i in p.content
        if (i.value if isinstance(i, Text) else getattr(i, "destination", None))
        == field
    )
    changed = (
        replace(item, value="Changed")
        if isinstance(item, Text)
        else replace(item, destination="https://example.org/other")
    )
    section.segments = tuple(
        replace(p, content=tuple(changed if i is item else i for i in p.content))
        if p is block
        else p
        for p in section.segments
    )
    gate = "G2" if expected == "inline_semantics_lost" else "G4"
    assert expected in _codes(content, article, gate)


@pytest.mark.parametrize(
    "fault", ["prefix", "intro", "paragraph", "order", "links", "edge", "punctuation"]
)
def test_footnote_mixed_content_and_author_link(fault):
    xml = ELSEVIER.replace(b'refid="i c"', b'refid="i c fn"').replace(
        b"</author-group>",
        b'<footnote id="fn"><label>1</label><wrapper>Site visit.'
        b'<note-para>Current <inter-ref href="https://example.org/lab">lab</inter-ref>.</note-para>'
        b"<note-para>Next visit.</note-para></wrapper></footnote></author-group>",
    )
    content, article = _source(xml)
    section = next(s for s in article.sections if s.heading == "Article notes")
    note = article.metadata.author_notes[-1]
    assert note.author_ids == ["A"] and note.links == ["https://example.org/lab"]
    assert note.source_text == "Site visit. Current lab. Next visit."
    intro, main, end = section.segments
    assert section.kind == "front_matter"
    assert (
        "Ann Lee 1 Site visit.\n\nCurrent [lab](https://example.org/lab).\n\nNext visit."
        in article.to_ai_markdown(max_tokens="full_text")
    )
    if fault == "intro":
        section.segments = (replace(intro, content=intro.content[:-1]), main, end)
    elif fault == "paragraph":
        section.segments = (intro, main)
    elif fault == "order":
        section.segments = (intro, end, main)
    elif fault == "prefix":
        section.segments = (replace(intro, content=intro.content[-1:]), main, end)
    elif fault == "links":
        note.links.clear()
    elif fault == "punctuation":
        note.source_text = note.source_text.replace("lab.", "lab .")
    else:
        article.metadata.author_records[0].note_ids.remove("fn")
    assert _codes(
        content,
        article,
        "G4" if fault in {"prefix", "links", "edge", "punctuation"} else "G2",
    )


@pytest.mark.parametrize("title", ["", "Purpose"])
def test_single_abstract_label_is_a_heading_and_does_not_repeat_in_metadata(title):
    content, article = _source(
        ELSEVIER.replace(
            b"</head>",
            f"""<abstract><abstract-sec><section-title>{title}</section-title>
            <simple-para>Observation.</simple-para></abstract-sec></abstract></head>""".encode(),
        )
    )
    assert article.metadata.abstract == "Observation."
    assert f"## {title or 'Abstract'}\n\nObservation." in article.to_ai_markdown(
        max_tokens="full_text"
    )
    article.metadata.abstract = "Wrong."
    assert "metadata_mismatch" in _codes(content, article, "G2")


def test_jats_bare_text_and_tail_are_required_even_when_projection_agrees():
    content, article = _source(
        JATS.replace(
            b"</article-meta>",
            b"<abstract>Intro.<p>Explanation.</p>Tail.</abstract></article-meta>",
        )
    )
    assert article.metadata.abstract == "Intro.\n\nExplanation.\n\nTail."
    section = next(s for s in article.sections if s.kind == "abstract")
    section.segments = section.segments[:-1]
    article.metadata.abstract = "Intro.\n\nExplanation."
    assert "inline_semantics_lost" in _codes(content, article, "G2")


def _elsevier_sections(*sections: str, numbered=True, conflict=True) -> bytes:
    number = "<label>1</label>" if numbered else ""
    statements = "".join(f"<section>{s}</section>" for s in sections)
    closing = (
        "<conflict-of-interest><section-title>Declaration</section-title>"
        "<para>None.</para></conflict-of-interest>"
        if conflict
        else ""
    )
    body = (
        f"<body><sections><section>{number}<section-title>Results</section-title>"
        f"<para>Text.</para></section>{statements}</sections>{closing}</body>"
    )
    return (
        ELSEVIER[: ELSEVIER.index(b"<body>")]
        + body.encode()
        + b"</article></originalText></full-text-retrieval-response>"
    )


_CREDIT = (
    "<section-title>CRediT authorship contribution statement</section-title>"
    "<para><bold>Ann Lee:</bold> Investigation.</para>"
)


@pytest.mark.parametrize("author, owners", [("Ann Lee", ["A"]), ("AL", [])])
def test_named_contribution_is_a_distinct_source_with_only_explicit_owners(
    author, owners
):
    contribution = f"{author} contributed to data collection."
    section = f'<section-title>Author contributions</section-title><para id="note">{contribution}</para>'
    content, article = _source(_elsevier_sections(section, _CREDIT))
    roles = article.metadata.contributions
    assert [(r.role, r.source_text) for r in roles] == [
        ("contributor-role", "Investigation"),
        ("contribution", contribution),
    ]
    assert roles[1].author_ids == owners and roles[1].record_id == "note"
    assert ("note" in article.metadata.author_records[0].contribution_ids) == bool(
        owners
    )
    assert [s.kind for s in article.sections if "contribution" in s.heading] == [
        "back_matter",
        "back_matter",
    ]
    markdown = article.to_ai_markdown(max_tokens="full_text")
    assert markdown.count(contribution) == 1
    assert (
        markdown.index("Text.")
        < markdown.index(contribution)
        < markdown.index("CRediT")
    )
    roles[1].author_ids = [] if owners else ["A"]
    article.metadata.author_records[0].contribution_ids = [
        roles[0].record_id,
        *([] if owners else ["note"]),
    ]
    assert "attribution_mismatch" in _codes(content, article, "G4")


@pytest.mark.parametrize(
    "title, kind",
    [
        ("Data Accessibility Statement", "data_availability"),
        ("Code availability", "code_availability"),
    ],
)
def test_linked_availability_before_credit_requires_a_closing_group(title, kind):
    heading = f"<section-title>{title}</section-title>"
    link = '<para>See <inter-ref href="https://example.org/data">dataset</inter-ref>.</para>'
    announcement = heading + link
    content, article = _source(_elsevier_sections(announcement, _CREDIT))
    owner = next(s for s in article.sections if s.heading == title)
    assert owner.kind == kind
    owner.kind = "body"
    assert "section_owner_mismatch" in _codes(content, article, "G4")
    for xml in (
        _elsevier_sections(announcement, _CREDIT, numbered=False),
        _elsevier_sections("<label>2</label>" + announcement, _CREDIT),
        _elsevier_sections(announcement, _CREDIT, conflict=False),
        _elsevier_sections(
            announcement,
            _CREDIT,
            "<label>3</label><section-title>Discussion</section-title><para>Analysis.</para>",
        ),
        _elsevier_sections(heading + "<para>A scientific assessment.</para>", _CREDIT),
    ):
        _, ordinary = _source(xml)
        section = next(s for s in ordinary.sections if s.heading.endswith(title))
        assert section.kind == "body" and (
            "dataset" in section.text or "assessment" in section.text
        )


def test_xml_metadata_and_affiliation_links_preserve_unsigned_source_fields():
    private = b"https://example.org/data?x=1&amp;token=FAKE_MARKER&amp;y=2"
    public = "https://example.org/data?x=1&y=2"
    xml = (
        JATS.replace(b"mailto:info@example.org", private)
        .replace(b"http://credit.casrai.org/", private)
        .replace(b"https://example.org/license", private)
        .replace(b"Laboratory B", b"Lab " + private)
    )
    content, article = _source(xml)
    assert "FAKE_MARKER" not in article.to_json()
    data = article.metadata
    assert data.affiliations[1].text.endswith("Lab " + public)
    assert data.license_urls == [public]
    assert data.author_notes[0].links == data.contributions[0].links == [public]
    data.author_notes[0].links = [public.partition("&")[0]]
    data.license_urls = [public.partition("&")[0]]
    issues = audit_source(content, article)["checks"]["issues"]
    assert {("G2", "metadata_mismatch"), ("G4", "attribution_mismatch")} <= {
        (i["gate"], i["code"]) for i in issues
    }


def test_nested_affiliation_label_preserves_superscript():
    content, article = _source(
        JATS.replace(b"<label>1</label>", b"<label><sup>1</sup></label>")
    )
    label = article.metadata.affiliations[0]
    assert label.source_label == "<sup>1</sup>"
    label.source_label = "1"
    assert audit_source(content, article)["checks"]["issues"]


@pytest.mark.parametrize("floats", [False, True])
def test_elsevier_shared_figure_panels(floats):
    figure = b"""<figure id="f"><label>Fig. 4</label>
    <caption><simple-para>Shared caption.</simple-para></caption>
    <link id="a" locator="gr4a"/><link id="b" locator="gr4b"/></figure>"""
    if floats:
        xml = ELSEVIER.replace(b"</body>", b"<floats>" + figure + b"</floats></body>")
    else:
        xml = ELSEVIER.replace(b"</section>", figure + b"</section>")
    content, article = _source(
        xml.replace(
            b"</full-text-retrieval-response>",
            b"""
    <object ref="gr4b" type="IMAGE-HIGH-RES">https://example.org/b.jpg</object>
    <object ref="gr4a" type="IMAGE-HIGH-RES">https://example.org/a.jpg</object>
    </full-text-retrieval-response>""",
        )
    )
    parent, child = article.object_registry.objects.values()
    assert child.parent_object_id == parent.object_id
    md = article.to_ai_markdown(max_tokens="full_text")
    positions = []
    for value in (
        "https://example.org/a.jpg",
        "https://example.org/b.jpg",
        "Fig. 4",
        "Shared caption.",
    ):
        assert md.count(value) == 1
        positions.append(md.index(value))
    assert positions == sorted(positions)
    child.parent_object_id = None
    assert any(
        x["code"] == "object_binding_unresolved"
        for x in audit_source(content, article)["checks"]["issues"]
    )
