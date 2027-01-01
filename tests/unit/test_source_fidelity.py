"""Freeze source observations, then change only the ledger/model side."""

from dataclasses import replace

import pytest
from pydantic import ValidationError

from paper_fetch.extraction.source_ledger import (
    DocumentSources,
    Resource,
    SourceRef,
    register,
)
from paper_fetch.models.segments import Link, MathInline, Styled, Text
from paper_fetch.provider_catalog import PROVIDER_CATALOG
from tests.support.fidelity_sources import (
    ARTICLE_URL,
    HTML_CONTROL,
    JATS_CONTROL,
    WILEY_REF,
    Claim,
    check_facts,
    check_objects,
)
from tests.support.verification.deep_scope import reconcile_templates
from tests.support.verification.fidelity import GATES, Checks, Fidelity, summarize
from tests.support.verification.fidelity_templates import SUPPORTED, Template, identify
from tests.support.verification.inline_fidelity import (
    check_content,
    model_events,
    source_events,
)
from tests.support.verification.observations import observe
from tests.support.verification.source_coverage import (
    check_coverage,
    check_resources,
    excluded_regions,
)
from tests.support.verification.source_facts import ExpectedObject


def _source(kind="html", raw=HTML_CONTROL):
    return Resource("primary", kind, raw.encode(), ARTICLE_URL)


@pytest.mark.parametrize(
    "kind,raw,marker",
    [
        ("html", HTML_CONTROL, "/section[1]/p[1]"),
        ("xml", JATS_CONTROL, "/floats-group[1]"),
        ("json", '{"body":[{"a":"First"},{"a":"Second"}]}', "/body/1"),
    ],
)
def test_f01_recheck_is_independent_of_registration_and_selection(kind, raw, marker):
    resource = _source(kind, raw)
    ledger = register(resource)
    checks = Checks()
    check_coverage(checks, resource, ledger)
    assert not checks.issues
    reduced = replace(ledger, paths=tuple(r for r in ledger.paths if marker not in r))
    check_coverage(checks, resource, reduced)
    assert "source_region_missing" in checks.codes("G1")


@pytest.mark.parametrize(
    "kind,raw,location",
    [
        ("html", HTML_CONTROL, "/html[1]/head[1]/meta[1]"),
        (
            "xml",
            JATS_CONTROL,
            "/article[1]/front[1]/article-meta[1]/title-group[1]/article-title[1]",
        ),
    ],
)
def test_source_expectations_survive_a_failed_production_tree_walk(
    monkeypatch, kind, raw, location
):
    resource = _source(kind, raw)
    monkeypatch.setattr(
        "paper_fetch.extraction.source_ledger.child_elements", lambda *_: ()
    )
    broken = register(resource)
    assert location not in broken.paths
    titles = [
        (field.source.node_path, field.value)
        for field in observe(resource).facts
        if field.source.role == "title"
    ]
    assert titles == [(location, "Long study title")]
    checks = Checks()
    check_coverage(checks, resource, broken)
    assert "source_region_missing" in checks.codes("G1")


@pytest.mark.parametrize("field", ["text", "tail"])
def test_f01_unchanged_xml_paths_do_not_hide_mutated_mixed_text(field):
    resource = _source("xml", "<p>See <xref rid='t1'>Table 1</xref> after.</p>")
    root = resource.parse()
    ledger = register(resource, root)
    if field == "text":
        root.text = "Before "
    else:
        root[0].tail = " instead."
    assert register(resource, root).paths == ledger.paths
    checks = Checks()
    check_coverage(checks, resource, ledger, root=root)
    assert checks.codes("G1") == ("source_region_missing",)
    assert "".join(resource.parse().itertext()) == "See Table 1 after."


def test_f01_entry_and_response_disappear_together():
    source = _source()
    original = register(source)
    assert "ui.nav" in excluded_regions(source).values()
    [entry] = original.entries
    assert entry.target == "https://publisher.example/study/data.csv"
    for fault in ("control", "response", "both"):
        sources = DocumentSources()
        sources.add(source)
        if fault != "response":
            sources.ledgers["primary"] = replace(original, entries=())
        if fault != "control":
            sources.request("data.csv", entry.target, path=entry.source.node_path)
        checks = Checks()
        check_resources(checks, sources)
        assert "source_entry_missing" in checks.codes("G1")


def _claims(facts):
    return [Claim(f, f"section.block[{i}]") for i, f in enumerate(facts)]


def _compare(facts, actual):
    checks = Checks()
    check_facts(checks, facts, actual)
    return checks


@pytest.mark.parametrize(
    "operation,code",
    [
        ("delete", "block_missing"),
        ("copy", "block_duplicated"),
        ("swap", "block_order_changed"),
        ("merge", "block_boundary_lost"),
        ("invent", "block_added"),
        ("truncate", "block_content_mismatch"),
    ],
)
def test_f02_order_multiplicity_and_boundaries(operation, code):
    facts = [f for f in observe(_source()).facts if f.source.role == "paragraph"]
    assert [f.value for f in facts] == [
        "Subscribe to the treatment group.",
        "Observed twice.",
        "Observed twice.",
        "Nested.",
        "Continued.",
        "Adjacent evidence.",
    ]
    claims = _claims(facts)
    assert not _compare(facts, claims).issues
    if operation == "delete":
        claims.pop(2)
    elif operation == "copy":
        claims.insert(2, claims[1])
    elif operation == "swap":
        claims[0], claims[1] = claims[1], claims[0]
    elif operation == "merge":
        claims[2] = replace(claims[2], target=claims[1].target)
    elif operation == "invent":
        claims.append(
            Claim(
                replace(facts[1], source=SourceRef("primary", "/bogus", "paragraph")),
                "other",
            )
        )
    else:
        claims[1] = replace(claims[1], fact=replace(facts[1], value="Observed"))
    assert code in _compare(facts, claims).codes("G2")


def test_f02_xml_tail_and_transparent_html_wrapper():
    [fact] = [
        f
        for f in observe(_source("xml", JATS_CONTROL)).facts
        if f.source.role == "paragraph"
    ]
    assert fact.value == "See Table 7 after."
    original = _source("xml", JATS_CONTROL).parse().find(".//sec/p")
    assert ("a", "#T7") in source_events(original)
    assert "block_content_mismatch" in _compare(
        [fact], [Claim(replace(fact, value="See Table 7"), "p")]
    ).codes("G2")
    wrapped = HTML_CONTROL.replace("Observed twice.", "<span>Observed twice.</span>")
    assert observe(_source(raw=wrapped)) == observe(_source())


@pytest.mark.parametrize(
    "value,bad_owner", [("s3", "s1"), ("Continued.", "s2"), ("Nested.", "s1")]
)
def test_f03_wrong_acyclic_owner_or_continuation(value, bad_owner):
    [fact] = [f for f in observe(_source()).facts if f.value == value]
    assert fact.owner != bad_owner
    checks = _compare([fact], [Claim(replace(fact, owner=bad_owner), "sections.1")])
    assert checks.codes("G4") == ("section_owner_mismatch",)


def test_f03_independent_abstract_editor_and_nested_sections():
    raw = """<article><section id="editor-abstract" role="doc-abstract"><p>Editor.</p></section>
    <section id="structured-abstract"><section id="methods"><h3>Methods</h3><p>Results.</p></section></section>
    <section id="abstract"><p>Results.</p></section></article>"""
    facts = [f for f in observe(_source(raw=raw)).facts if f.source.role == "section"]
    assert [(f.value, f.owner, f.relations[0]) for f in facts] == [
        ("editor-abstract", "", "back_matter"),
        ("structured-abstract", "", "abstract"),
        ("methods", "structured-abstract", "abstract"),
        ("abstract", "", "abstract"),
    ]
    claims = _claims(facts)
    claims[1] = replace(claims[1], fact=replace(facts[1], relations=("back_matter",)))
    assert "section_owner_mismatch" in _compare(facts, claims).codes("G4")


@pytest.mark.parametrize(
    "fault",
    [
        "orcid",
        "affiliation",
        "equal_contribution",
        "missing_author",
        "funding",
        "date",
        "title",
        "short_title",
    ],
)
def test_f04_metadata_and_attribution(fault):
    facts = observe(_source("xml", JATS_CONTROL)).facts
    claims = _claims(facts)
    authors = [i for i, f in enumerate(facts) if f.source.role == "author"]
    first, second = (facts[i] for i in authors)
    assert first.relations == (
        "orcid:0000-0002-1825-0097",
        "aff:i1",
        "aff:i2",
        "equal-contrib",
    )
    assert second.relations == ("orcid:0000-0001-5109-3700", "aff:i2", "equal-contrib")
    assert not _compare(facts, claims).issues
    if fault == "missing_author":
        claims.pop(authors[1])
    elif fault in {"orcid", "affiliation", "equal_contribution"}:
        i = authors[0]
        edges = {
            "orcid": (second.relations[0], *first.relations[1:]),
            "affiliation": (first.relations[0], *second.relations[1:]),
            "equal_contribution": first.relations[:-1],
        }[fault]
        claims[i] = replace(claims[i], fact=replace(first, relations=edges))
    else:
        i = next(i for i, f in enumerate(facts) if f.source.role == fault)
        altered = (
            replace(facts[i], relations=("a1",))
            if fault == "funding"
            else replace(facts[i], value="wrong")
        )
        claims[i] = replace(claims[i], fact=altered)
    checks = _compare(facts, claims)
    if fault in {"date", "title", "short_title"}:
        assert "metadata_mismatch" in checks.codes("G2")
    else:
        assert "attribution_mismatch" in checks.codes("G4")


def _table(anchor, n, graphic=False):
    parts = [{"part_id": f"part-{i + 1}", "status": "exact"} for i in range(n)]
    reps = [
        {
            "role": "structured_markdown",
            "part_id": p["part_id"],
            "acquisition_status": "no_binary_required",
        }
        for p in parts
    ]
    if graphic:
        reps.append({"role": "image", "acquisition_status": "not_requested"})
    return dict(
        object_id="obj_" + anchor,
        kind="table",
        source_anchor=anchor,
        representations=reps,
        parts=parts,
    )


@pytest.mark.parametrize("n,retained", [(4, 1), (2, 1), (1, 0)])
def test_f05_logical_table_missing_parts(n, retained):
    tables = "<table><tr><td>A</td></tr></table>" * n
    raw = f'<article><figure id="t1"><figcaption>Temperature</figcaption>{tables}</figure></article>'
    expected = observe(_source(raw=raw)).objects
    assert len(expected) == 1 and len(expected[0].parts) == n
    checks = Checks()
    check_objects(checks, expected, [_table("t1", n)])
    assert not checks.issues
    check_objects(checks, expected, [_table("t1", retained)])
    assert "table_part_missing" in checks.codes("G3")
    empty = _table("t1", n)
    empty["parts"][0]["status"] = "missing"
    check_objects(checks, expected, [empty])
    assert "table_body_missing" in checks.codes("G3")


@pytest.mark.parametrize(
    "style,role", [("ltx_eqn_table", "formula"), ("listgroup", "list_item")]
)
def test_f08_layout_has_payload_and_cannot_be_a_data_object(style, role):
    raw = f'<article><table class="{style}"><tr><td>A</td><td>10</td></tr></table></article>'
    obs = observe(_source(raw=raw))
    assert not obs.objects and obs.facts[0].source.role == role
    assert _compare(obs.facts, []).codes("G1") == ("source_unclaimed",)
    checks = Checks()
    check_objects(checks, obs.objects, [_table("layout", 1)])
    assert "object_binding_unresolved" in checks.codes("G3")


def test_f08_unique_note_in_modal_is_an_independent_obligation():
    grid = "<table><tr><td>x<sup>2</sup></td></tr></table>"
    raw = f"""<article><div class="table-wrap"><div class="table-wrap-title" id="t1"></div>
    <div class="table-overflow">{grid}</div><div class="table-modal">{grid}
    <div class="table-note">Independent note.</div></div></div></article>"""
    obs = observe(_source(raw=raw))
    assert len(obs.objects) == 1 and obs.objects[0].parts == ("part-1",)
    assert [(f.value, f.owner) for f in obs.facts] == [("Independent note.", "t1")]
    assert _compare(obs.facts, []).codes("G1") == ("source_unclaimed",)


@pytest.mark.parametrize(
    "fault", ["only_image", "only_structure", "overwritten", "split"]
)
def test_f09_alternative_representations(fault):
    expected = observe(_source("xml", JATS_CONTROL)).objects
    assert [(e.anchor, e.roles) for e in expected] == [
        ("T1", ("structured_markdown",)),
        ("T7", ("structured_markdown", "image")),
    ]
    objs = [_table("T1", 1), _table("T7", 1, True)]
    checks = Checks()
    check_objects(checks, expected, objs)
    assert not checks.issues
    reps = objs[-1]["representations"]
    if fault == "overwritten":
        reps[0]["acquisition_status"] = "not_requested"
    elif fault == "split":
        objs.append(_table("T7", 0, True))
    else:
        reps.pop(0 if fault == "only_image" else 1)
    check_objects(checks, expected, objs)
    assert (
        "object_binding_unresolved" if fault == "split" else "representation_missing"
    ) in checks.codes("G3")


def test_f10_same_location_is_not_identity_and_failure_cannot_duplicate():
    expected = [
        ExpectedObject(SourceRef("primary", "/" + x, "figure"), "figure", x, ("image",))
        for x in ("f1", "f2")
    ]
    actual = [
        dict(
            object_id=x,
            source_anchor=x,
            kind="figure",
            representations=[{"role": "image", "url": "same"}],
        )
        for x in ("f1", "f2")
    ]
    checks = Checks()
    check_objects(checks, expected, actual)
    assert not checks.issues
    check_objects(checks, expected, actual[:1])
    assert "object_missing" in checks.codes("G3")
    check_objects(checks, expected, [*actual, actual[0]])
    assert "object_binding_unresolved" in checks.codes("G3")


def test_f11_fields_and_rich_scientific_context():
    facts = observe(_source("xml", JATS_CONTROL)).facts
    assert {f.source.role: f.value for f in facts if f.owner == "r9"} == {
        "reference_label": "9",
        "reference_title": "Prior study",
        "reference_year": "2020",
        "doi": "10.1000/ref",
    }
    assert (
        next(
            f.value
            for f in observe(_source(raw=WILEY_REF)).facts
            if f.source.role == "reference_label"
        )
        == "7."
    )
    raw = '<article><figure><figcaption>R<sup>2</sup> b<sub>T</sub> <a href="#ref">2</a></figcaption></figure></article>'
    resource = _source(raw=raw)
    [caption] = observe(resource).facts
    ref = caption.source
    original = resource.parse().figcaption
    parts = (
        Text(ref, "R"),
        Styled(ref, "sup", (Text(ref, "2"),)),
        Text(ref, " b"),
        Styled(ref, "sub", (Text(ref, "T"),)),
        Text(ref, " "),
        Link(ref, ARTICLE_URL + "#ref", (Text(ref, "2"),)),
    )
    for i in (None, 1, 3, 5):
        actual = parts if i is None else parts[:i] + parts[i].children + parts[i + 1 :]
        checks = Checks()
        check_content(
            checks,
            caption.location,
            "table.title",
            source_events(original, ARTICLE_URL),
            model_events(actual),
            source_url=ARTICLE_URL,
        )
        if i is None:
            assert not checks.issues
        else:
            assert "inline_semantics_lost" in checks.codes("G2")


def test_f15_registry_is_exact():
    assert SUPPORTED == {
        (p, r.name)
        for p, s in PROVIDER_CATALOG.items()
        for r in s.routes
        if r.kind in ("html", "xml")
    }
    assert len(SUPPORTED) == 24


def _complete():
    checks = Checks()
    for gate in GATES:
        checks.check(gate, True, "control")
    return checks


def test_f15_skip_disabled_partial_and_contradictory_results():
    r = _source("xml", JATS_CONTROL)
    specs = identify(r, r.parse(), "plos", "xml")
    assert len(specs) == 4
    ran = {s: _complete() for s in specs}

    def result(expected=specs):
        return summarize(
            _complete(), scope="fulltext", templates=reconcile_templates(expected, ran)
        )

    good = result()
    assert (good.status, good.coverage_level) == ("passed", "deep")
    for field in ("G1", "G2", "G3", "G4", "G5", "G6"):
        broken = good.model_dump()
        del broken["gates"][field]
        with pytest.raises(ValidationError):
            Fidelity.model_validate(broken)
    ran.pop(specs[0])
    assert (
        result().deep_scope.status == "failed_to_run"
        and result().coverage_level == "partial"
    )
    unknown = Template("plos", "xml", "unknown", "primary", "", None)
    assert (
        result([unknown]).coverage_level == "global_only"
        and result([unknown]).status == "degraded"
    )
    assert result([unknown, *specs[1:]]).coverage_level == "partial"
    skipped = summarize(Checks(), scope="fulltext", templates=good.deep_scope.templates)
    assert skipped.global_gate == "failed_to_run" and skipped.status == "degraded"
    invalid = skipped.model_dump()
    invalid.update(status="passed", coverage_level="deep")
    with pytest.raises(ValidationError):
        Fidelity.model_validate(invalid)


def test_f15_later_evidence_only_adds_issues_and_scope_controls_applicability():
    checks = _complete()
    checks.issue("G4", "section_owner_mismatch")
    checks.extend(_complete())
    no_depth = summarize(checks, scope="fulltext")
    assert set(no_depth.issue_codes) == {"section_owner_mismatch", "deep_scope_missing"}
    limited = summarize(Checks(), scope="not_applicable")
    assert (
        limited.status
        == limited.coverage_level
        == limited.global_gate
        == "not_applicable"
    )
    attachments = summarize(_complete(), scope="supplementary")
    assert (attachments.status, attachments.coverage_level) == ("passed", "global_only")
    assert (
        attachments.gates["G2"].status
        == attachments.gates["G4"].status
        == "not_applicable"
    )
    unavailable = summarize(
        _complete(), scope="supplementary", snapshot_status="unavailable"
    )
    assert "requested_snapshot_unavailable" in unavailable.gates["G6"].issue_codes


@pytest.mark.parametrize(
    "which", ["canonical", "visible", "destination", "half_entity"]
)
def test_f11_paired_identifier_boundaries_and_target_escaping(which):
    from urllib.parse import quote

    from tests.support.fidelity_sources import ASCE, SICI
    from tests.support.verification.source_facts import Fact, check_identifier

    raw = SICI if which == "half_entity" else ASCE
    expected = Fact(SourceRef("primary", "/ref", "doi"), raw)
    values = dict(
        canonical=raw.lower(),
        destination="https://doi.org/" + quote(raw),
        visible=raw.replace("<", "&lt;").replace(">", "&gt;"),
    )
    checks = Checks()
    check_identifier(checks, expected, **values, target="ref.doi")
    assert not checks.issues
    if which == "half_entity":
        values["visible"] = raw.replace(">", "&gt;")
    else:
        values[which] = raw[:-1]
    check_identifier(checks, expected, **values, target="ref.doi")
    assert checks.codes("G4" if which == "canonical" else "G2")


def test_f11_encoded_entity_in_doi_path_is_not_a_fragment():
    from urllib.parse import urlsplit

    from paper_fetch.extraction.references import reference_entry
    from tests.support.verification.source_facts import Fact, check_identifier

    source = SourceRef("primary", "/ref[1]/ext-link[1]", "doi")
    url = "https://doi.org/10.1234/Vol.778%26%23x2013%3B809"
    canonical = "10.1234/vol.778&#x2013;809"
    row = reference_entry((), source=source, raw_identifier=url, doi=canonical)
    assert (row["raw_identifier"], row["canonical_doi"]) == (url, canonical)
    assert row["rendered_target"] == url
    assert not urlsplit(row["rendered_target"]).fragment

    def audit(identifier, destination):
        checks = Checks()
        check_identifier(
            checks,
            Fact(source, url),
            canonical=identifier,
            destination=destination,
            visible=None,
            target="reference",
        )
        return checks

    assert not audit(canonical, url).issues
    assert "reference_target_mismatch" in audit("10.1234/vol.778–809", url).codes("G4")
    broken = audit(canonical, "https://doi.org/" + canonical)
    assert "reference_target_mismatch" in broken.codes("G4")
    assert "inline_semantics_lost" in broken.codes("G2")


@pytest.mark.parametrize("observed", ["missing", "formula_twice", "dom_order"])
def test_f11_publisher_labels_and_formula_multiplicity(observed):
    raw = """<article><div class="display-formula"><span class="label">5a</span>
    <p><math><msup><mi>x</mi><mn>2</mn></msup></math></p></div></article>"""
    facts = observe(_source(raw=raw)).facts
    assert [(f.source.role, f.value) for f in facts] == [
        ("formula", "5a x2"),
        ("formula_label", "5a"),
    ]
    claims = _claims(facts)
    if observed == "missing":
        claims.pop(0)
    elif observed == "formula_twice":
        original = _source(raw=raw).parse().find("p")
        formula = MathInline(facts[0].source, "x^{2}")
        for count in (1, 2):
            checks = Checks()
            check_content(
                checks,
                facts[0].location,
                "formula",
                source_events(original),
                model_events((formula,) * count),
            )
            assert ("inline_semantics_lost" in checks.codes("G2")) == (count == 2)
            if count == 1:
                assert not checks.issues
        return
    else:
        claims[1] = replace(claims[1], fact=replace(facts[1], value="1"))
    assert _compare(facts, claims).codes("G2") == (
        {
            "missing": "block_missing",
            "dom_order": "metadata_mismatch",
        }[observed],
    )


@pytest.mark.parametrize("fault", ["no_evidence", "cycle", "other_value", "unclaimed"])
def test_f08_equivalence_requires_a_claimed_equal_primary(fault):
    facts = [f for f in observe(_source()).facts if f.value == "Observed twice."]
    primary, mirror = facts
    marks = {mirror.source: primary.source}
    claims = [
        Claim(primary, "component"),
        Claim(mirror, "component", "CLAIMED_EQUIVALENT", primary.source),
    ]
    checks = Checks()
    check_facts(checks, facts, claims, equivalents=marks)
    assert not checks.issues
    if fault == "no_evidence":
        marks = {}
    elif fault == "cycle":
        marks[primary.source] = mirror.source
        claims[0] = Claim(primary, "component", "CLAIMED_EQUIVALENT", mirror.source)
    elif fault == "other_value":
        facts[1] = replace(mirror, value="unique note")
    else:
        claims[0] = Claim(primary, "", "UNCLAIMED")
    check_facts(checks, facts, claims, equivalents=marks)
    assert "source_unclaimed" in checks.codes("G1")


def test_f01_illegitimate_navigation_claim_cannot_swallow_an_adjacent_section():
    source = _source()
    ledger = register(source)
    excluded = {path: "ui.nav" for path in ledger.paths if path.endswith("section[1]")}
    assert excluded
    checks = Checks()
    check_coverage(checks, source, ledger, exclusions=excluded)
    assert checks.codes("G1") == ("unresolved_region",)


@pytest.mark.parametrize(
    "value,saved",
    [
        (
            "https://data.test/path;jsessionid=test-value/part;v=3#x",
            "https://data.test/path/part;v=3#x",
        ),
        ("10.1175/a<1>2.0.CO;2", "10.1175/a<1>2.0.CO;2"),
        ('Discuss "token": and "user": ""', 'Discuss "token": and "user": ""'),
        (
            "Data Password: controlled-value; archive",
            "Data Password: [REDACTED]; archive",
        ),
    ],
)
def test_f17_only_local_security_edits_preserve_replayable_fields(value, saved):
    from paper_fetch.workflow.acceptance.source_coverage import check_security_edits

    checks = Checks()
    check_security_edits(checks, value, saved, location="primary/p[1]")
    assert not checks.issues
    check_security_edits(checks, value, "", location="primary/p[1]")
    assert checks.codes("G6") == ("snapshot_redaction_mismatch",)
    assert "controlled-value" not in repr(checks.issues)


def test_f17_unbounded_session_is_not_replayable():
    from paper_fetch.workflow.acceptance.source_coverage import check_security_edits

    checks = Checks()
    value = "Bearer controlled-value"
    check_security_edits(checks, value, value, location="primary/code")
    assert checks.codes("G6") == ("snapshot_redaction_mismatch",)
    assert "controlled-value" not in repr(checks.issues)


def test_f01_entry_role_and_individual_srcset_targets_are_not_optional():
    source = _source(
        raw="""<article><picture><source srcset="one.jpg 1x, two.jpg 2x">
        <img data-srcset="three.jpg 1x, four.jpg 2x"></picture>
        <a href="/data.csv?download=1">Data</a></article>"""
    )
    ledger = register(source)
    assert [e.target.rsplit("/", 1)[-1] for e in ledger.entries] == [
        "one.jpg",
        "two.jpg",
        "three.jpg",
        "four.jpg",
        "data.csv?download=1",
    ]
    checks = Checks()
    check_coverage(checks, source, ledger)
    assert not checks.issues
    last = ledger.entries[-1]
    forged = replace(last, source=replace(last.source, role="link"))
    altered = replace(ledger, entries=ledger.entries[:-1] + (forged,))
    check_coverage(checks, source, altered)
    assert "source_entry_missing" in checks.codes("G1")


@pytest.mark.parametrize(
    "fault", ["orphan", "wrong_url", "empty", "unproved", "scope", "cycle"]
)
def test_f01_response_edges_and_explicit_exclusion_evidence(fault):
    source = _source(raw='<article><a href="/tables/1#frame">View</a></article>')
    ledger = register(source)
    (entry,) = ledger.entries
    page = Resource(
        "table-1",
        "html",
        b"<table><tr><td>B</td></tr></table>",
        "https://publisher.example/tables/redirect",
        entry.source,
        request_url="https://publisher.example/tables/1",
    )
    sources = DocumentSources()
    sources.add(source)
    sources.add(page)
    checks = Checks()
    assert check_resources(checks, sources) == {entry.source: page}
    assert not checks.issues
    if fault == "orphan":
        page = replace(page, parent=None)
    elif fault == "unproved":
        page = replace(
            page, parent=replace(entry.source, role="excluded_with_evidence")
        )
    elif fault == "scope":
        page = replace(page, parent=replace(entry.source, role="out_of_request_scope"))
    elif fault == "wrong_url":
        page = replace(page, request_url="https://other.example/elsewhere")
    elif fault == "empty":
        page = replace(page, body=b"")
    else:
        page = replace(page, parent=replace(entry.source, resource_id="table-1"))
    sources.resources["table-1"] = page
    check_resources(checks, sources)
    assert checks.codes("G1")


@pytest.mark.parametrize("difference", ["content", "link", "no_proof", "self"])
def test_f01_equivalent_regions_require_proof_and_matching_descendants(difference):
    from tests.support.verification.source_coverage import check_coverage

    def verify(first, second, proof=True, self_link=False):
        source = _source(
            raw=f"<article><section>{first}</section><section>{second}</section></article>"
        )
        ledger = register(source)
        main, other = [
            path
            for path in ledger.paths
            if path.endswith(("/section[1]", "/section[2]"))
        ]
        target = other if self_link else main
        equivalence = {
            SourceRef("primary", other, "region"): SourceRef(
                "primary", target, "region"
            )
        }
        checks = Checks()
        check_coverage(
            checks,
            source,
            ledger,
            mirrors={other: target},
            equivalents=equivalence if proof else {},
        )
        return checks.codes("G1")

    original = '<p>Read <a href="#t1">Table</a>.</p>'
    assert not verify(original, original)
    changed = original
    if difference == "content":
        changed = original.replace("Read", "See")
    elif difference == "link":
        changed = original.replace("#t1", "#t2")
    assert "unresolved_region" in verify(
        original, changed, difference != "no_proof", difference == "self"
    )


@pytest.mark.parametrize(
    "fault", ["extra_representation", "extra_parent", "duplicated_id", "reordered"]
)
def test_f09_reverse_inventory_checks(fault):
    expected = observe(_source("xml", JATS_CONTROL)).objects
    actual = [_table("T1", 1), _table("T7", 1, True)]
    if fault == "extra_representation":
        actual[0]["representations"].append({"role": "viewer_entry"})
    elif fault == "extra_parent":
        actual[0]["parent_object_id"] = "obj_T7"
    elif fault == "duplicated_id":
        for obj in actual:
            obj["representations"][0]["representation_id"] = "same"
    else:
        actual.reverse()
    checks = Checks()
    check_objects(checks, expected, actual)
    assert "object_binding_unresolved" in checks.codes("G3")


def test_f11_visible_identifier_and_button_have_distinct_requirements():
    from tests.support.verification.source_facts import Fact, check_identifier

    raw = "10.1000/example"
    source = Fact(SourceRef("primary", "/ref", "doi"), raw)
    checks = Checks()
    values = dict(
        canonical=raw,
        destination="https://doi.org/" + raw,
        visible=None,
        target="ref.doi",
    )
    check_identifier(checks, source, **values)
    assert not checks.issues
    check_identifier(checks, source, **values, visible_required=True)
    assert "inline_semantics_lost" in checks.codes("G2")
    checks = Checks()
    values["destination"] = None
    check_identifier(checks, source, **values)
    assert "inline_semantics_lost" in checks.codes("G2")


@pytest.mark.parametrize(
    "original,saved",
    [
        (
            "Data Password: controlled-value. Archive.",
            "Data Password: [REDACTED]. Archive.",
        ),
        (
            "https://a.test/a;sessionid=controlled-value;b=1/d?q=2&token=controlled-value#s",
            "https://a.test/a;b=1/d?q=2#s",
        ),
        (
            "https://a.test/a?api_key=controlled-value&amp;q=2&amp;b=3",
            "https://a.test/a?q=2&amp;b=3",
        ),
        ("https://a.test/a?sid=controlled-value", "https://a.test/a"),
        (
            "https://videodelivery.net/eyJxx.abc.def/thumbnail.jpg",
            "https://videodelivery.net/[redacted]/thumbnail.jpg",
        ),
    ],
)
def test_f17_bounded_url_and_local_password_edits_preserve_neighbors(original, saved):
    from paper_fetch.workflow.acceptance.source_coverage import check_security_edits

    checks = Checks()
    check_security_edits(checks, original, saved, location="primary/a")
    assert not checks.issues
    check_security_edits(checks, original, original, location="primary/a")
    assert "snapshot_redaction_mismatch" in checks.codes("G6")
    assert "controlled-value" not in repr(checks.issues)


def test_f01_independent_region_observation_includes_bare_text_and_xml_tails():
    source = _source(
        "xml",
        """<article><body><sec><p>First.</p> Tail.
    <fig id="f"><graphic href="plot.png"/></fig></sec></body></article>""",
    )
    observed = observe(source)
    assert [(x.anchor, x.kind) for x in observed.objects] == [("f", "figure")]
    tail = next(f for f in observed.facts if f.source.role == "tail")
    assert tail.value.strip() == "Tail."
    assert tail.source.node_path.endswith("/p[1]")
    assert "block_missing" in _compare([tail], []).codes("G2")
    source = _source(
        raw="""<article><span>Intro.</span>
    <figure id="f"><img src="plot.png"><figcaption>Caption.</figcaption></figure>
    </article>"""
    )
    observed = observe(source)
    assert [(x.anchor, x.kind) for x in observed.objects] == [("f", "figure")]
    assert [f.value for f in observed.facts] == ["Intro.", "Caption."]


def test_f01_subpage_and_f10_table_definition_are_observed_before_request():
    html = """<article><div class="c-article-table" id="t1"><figure>
        <a href="/tables/1" data-test="table-link">View</a></figure></div></article>"""
    resource = _source(raw=html)
    (definition,) = observe(resource).objects
    assert definition.anchor == "#t1"
    assert [o.role for o in definition.origins] == ["definition", "viewer_entry"]
    assert definition.roles == ("viewer_entry",)
    checks = Checks()
    check_objects(checks, [definition], [])
    assert "object_missing" in checks.codes("G3")
