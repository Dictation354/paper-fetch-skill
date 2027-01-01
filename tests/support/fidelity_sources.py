"""Small, independently specified source controls for v11. These are not archive replays."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal
from urllib.parse import unquote

from paper_fetch.extraction.source_ledger import SourceRef
from tests.support.verification.fidelity import Checks
from tests.support.verification.source_facts import ExpectedObject, Fact

ARTICLE_URL = "https://publisher.example/study/article"
ASCE = "10.1061/(asce)1084-0699(2002)7:1(64)"
SICI = "10.1175/1520-0493(1950)078<0001:VOFEIT>2.0.CO;2"
WILEY_REF = """<ol class="article-section__references">
<li data-bib-id="B7"><span class="bullet">7.</span>Independent result.</li></ol>"""
HTML_CONTROL = """<html><head>
<meta name="citation_title" content="Long study title">
<meta name="citation_publication_date" content="2024-06-09">
</head><body><nav><p>Menu</p></nav>
<article><section id="s1"><h2>Menu</h2>
<p>Subscribe to the treatment group.</p><p>Observed twice.</p><p>Observed twice.</p>
<section id="s2"><h3>Analysis</h3><p>Nested.</p></section><p>Continued.</p>
<pre><code># References
  x = 10</code></pre></section></article>
<section id="s3"><h2>Appendix</h2><p>Adjacent evidence.</p>
<a href="data.csv" download="">Source Data</a></section></body></html>"""
SCIENCE_GROUP = """<table><tbody><tr><td rowspan="2">A</td><td>10</td></tr>
<tr><td>20</td></tr></tbody></table>"""
JATS_CONTROL = """<article xmlns:xlink="http://www.w3.org/1999/xlink">
<front><article-meta><title-group><article-title>Long study title</article-title>
<alt-title alt-title-type="running-head">Brief</alt-title></title-group>
<contrib-group><contrib id="a1" contrib-type="author" equal-contrib="yes">
<name><surname>Lim</surname><given-names>A</given-names></name>
<contrib-id contrib-id-type="orcid">0000-0002-1825-0097</contrib-id>
<xref ref-type="aff" rid="i1 i2"/></contrib>
<contrib id="a2" contrib-type="author" equal-contrib="yes">
<name><surname>Chu</surname><given-names>B</given-names></name>
<contrib-id contrib-id-type="orcid">0000-0001-5109-3700</contrib-id>
<xref ref-type="aff" rid="i2"/></contrib></contrib-group>
<aff id="i1">First lab</aff><aff id="i2">Second lab</aff>
<funding-group><funding-statement>AL received funding.</funding-statement></funding-group>
<pub-date pub-type="epub"><year>2023</year></pub-date></article-meta></front>
<body><sec id="s1"><title>Results</title>
<p>See <xref ref-type="table" rid="T7">Table 7</xref> after.</p>
<table-wrap id="T1"><label>Table 1</label><caption><p>First.</p></caption>
<table><thead><tr><th>A</th></tr></thead><tbody><tr><td>1</td></tr></tbody></table></table-wrap>
</sec></body>
<back><ref-list><ref id="r9"><label>9</label><citation-alternatives>
<mixed-citation>Readable citation.</mixed-citation>
<element-citation><article-title>Prior study</article-title><year>2020</year>
<pub-id pub-id-type="doi">10.1000/ref</pub-id></element-citation>
</citation-alternatives></ref></ref-list></back>
<floats-group><table-wrap id="T7"><label>Table 7</label>
<caption><p>Rate R<sup>2</sup>.</p></caption><alternatives>
<graphic xlink:href="tab7.png"/><table><thead><tr><th>Observations</th><th>Notes</th></tr></thead>
<tbody><tr><td><p>10</p><p>20</p></td><td><list><list-item><p>Subgroup</p></list-item></list>
<inline-formula><inline-graphic xlink:href="eq.png"/></inline-formula>
<ext-link xlink:href="related">Details</ext-link></td></tr></tbody></table>
</alternatives></table-wrap></floats-group></article>"""


# Deliberately small M1 claims and object stubs. The production entry points
# verify real document fields and the object registry directly.
@dataclass(frozen=True, slots=True)
class Claim:
    fact: Fact
    target: str
    disposition: Literal[
        "CLAIMED", "CLAIMED_EQUIVALENT", "EXCLUDED_WITH_EVIDENCE", "UNCLAIMED"
    ] = "CLAIMED"
    equivalent_to: SourceRef | None = None
    rule: str = ""


_BLOCK_ROLES = {
    "paragraph",
    "list_item",
    "code",
    "heading",
    "caption",
    "note",
    "formula",
    "tail",
}
_AUTHORS = {"author", "affiliation", "funding", "contribution", "author_note"}


def _normalized(value: str, role: str) -> str:
    if role == "code":
        return value
    if role == "doi":
        return unquote(value).lower()
    return " ".join(value.split())


def check_facts(
    checks: Checks,
    expected: Sequence[Fact],
    claims: Sequence[Claim],
    *,
    exclusions: Mapping[SourceRef, str] | None = None,
    equivalents: Mapping[SourceRef, SourceRef] | None = None,
) -> None:
    """Use source identities for matching. Equal text is never an identity."""
    by_source = defaultdict(list)
    actual_order = []
    required_order = []
    known = {fact.source: fact for fact in expected}
    targets: set[str] = set()
    for claim in claims:
        source = claim.fact.source
        by_source[source].append(claim)
        if source not in known:
            checks.issue("G2", "block_added", target=claim.target)
        elif claim.disposition == "CLAIMED":
            if source.role in _BLOCK_ROLES:
                actual_order.append(source)
            if claim.target in targets:
                checks.issue(
                    "G2", "block_boundary_lost", claim.fact.location, claim.target
                )
            targets.add(claim.target)
    for fact in expected:
        ref = fact.source
        role = ref.role
        where = fact.location
        matches = by_source[ref]
        if len(matches) > 1:
            checks.issue("G2", "block_duplicated", where, matches[1].target)
        missing = not matches or matches[0].disposition == "UNCLAIMED"
        checks.check("G1", not missing, "source_unclaimed", where)
        if missing:
            if role in _AUTHORS:
                checks.issue("G4", "attribution_mismatch", where)
            else:
                checks.issue(
                    "G2",
                    "block_missing" if role in _BLOCK_ROLES else "metadata_mismatch",
                    where,
                )
            continue
        claim = matches[0]
        target = claim.target
        if claim.disposition == "EXCLUDED_WITH_EVIDENCE":
            checks.check(
                "G1",
                bool(claim.rule) and (exclusions or {}).get(ref) == claim.rule,
                "source_unclaimed",
                where,
                target,
            )
            continue
        if claim.disposition == "CLAIMED_EQUIVALENT":
            key = claim.equivalent_to
            main = known.get(key) if key else None
            valid = (
                main is not None
                and key is not None
                and key != ref
                and (equivalents or {}).get(ref) == key
                and len(by_source[key]) == 1
                and by_source[key][0].disposition == "CLAIMED"
                and by_source[key][0].target == target
                and main.value == fact.value
                and main.relations == fact.relations
            )
            checks.check("G1", valid, "source_unclaimed", where, target)
            continue
        actual = claim.fact
        checks.check("G1", bool(target), "source_unclaimed", where, target)
        if role in _BLOCK_ROLES:
            required_order.append(ref)
        code = "block_content_mismatch" if role in _BLOCK_ROLES else "metadata_mismatch"
        checks.check(
            "G2",
            _normalized(fact.value, role) == _normalized(actual.value, role),
            code,
            where,
            target,
        )
        if role in _AUTHORS:
            error = "attribution_mismatch"
        elif role == "doi" or role == "reference":
            error = "reference_target_mismatch"
        elif role in {"caption", "formula", "note"}:
            error = "object_owner_mismatch"
        else:
            error = "section_owner_mismatch"
        checks.check(
            "G4",
            (fact.owner, fact.relations) == (actual.owner, actual.relations),
            error,
            where,
            target,
        )
    # Diagnose reordering independently of insertions/deletions.
    unique = list(dict.fromkeys(actual_order))
    if unique != required_order:
        for i, ref in enumerate(required_order):
            if i >= len(unique) or ref != unique[i]:
                checks.issue(
                    "G2",
                    "block_order_changed",
                    known[ref].location,
                    by_source[ref][0].target,
                )
                break
    checks.check("G1", len(known) == len(expected), "source_region_conflict", "facts")


def check_objects(
    checks: Checks,
    expected: Sequence[ExpectedObject],
    objects: Sequence[Mapping],
    *,
    complete_inventory: bool = True,
) -> None:
    """Verify object identity and every representation/part before request projection."""
    indexed = defaultdict(list)
    for obj in objects:
        indexed[obj["source_anchor"]].append(obj)
    seen: set[str] = set()
    representations: set[str] = set()
    ordered = []
    for exp in expected:
        location = exp.source.resource_id + exp.source.node_path
        matches = [
            obj for anchor in (exp.anchor, *exp.aliases) for obj in indexed[anchor]
        ]
        if not matches:
            checks.issue("G3", "object_missing", location)
            continue
        obj = matches[0]
        oid = obj["object_id"]
        ordered.append(oid)
        checks.check(
            "G3",
            len(matches) == 1
            and bool(oid)
            and oid not in seen
            and obj["kind"] == exp.kind,
            "object_binding_unresolved",
            location,
            oid,
        )
        seen.add(oid)
        if exp.parent:
            parents = indexed[exp.parent]
            checks.check(
                "G3",
                len(parents) == 1
                and parents[0]["object_id"] == obj.get("parent_object_id"),
                "object_binding_unresolved",
                location,
                oid,
            )
        elif obj.get("parent_object_id"):
            checks.issue("G3", "object_binding_unresolved", location, oid)
        reps = obj["representations"]
        counts = Counter(r["role"] for r in reps)
        for rep in reps:
            if "representation_id" in rep:
                rid = rep["representation_id"]
                checks.check(
                    "G3",
                    bool(rid) and rid not in representations,
                    "object_binding_unresolved",
                    location,
                    oid,
                )
                representations.add(rid)
        roles = Counter(exp.roles)
        for role, count in roles.items():
            checks.check(
                "G3",
                counts[role] >= count,
                "representation_missing",
                location,
                oid + "." + role,
            )
        for role in counts - roles:
            checks.issue("G3", "object_binding_unresolved", location, oid + "." + role)
        parts = obj.get("parts", ())
        ids = [p["part_id"] for p in parts]
        checks.check(
            "G3",
            len(set(ids)) == len(ids) and tuple(ids) == exp.parts,
            "table_part_missing",
            location,
            oid,
        )
        if exp.parts:
            structured = [r for r in reps if r["role"] == "structured_markdown"]
            checks.check(
                "G3",
                tuple(r.get("part_id") for r in structured) == exp.parts
                and all(
                    r.get("acquisition_status") == "no_binary_required"
                    for r in structured
                ),
                "representation_missing",
                location,
                oid,
            )
            for part in parts:
                checks.check(
                    "G3",
                    part.get("status") in ("exact", "normalized", "unresolved"),
                    "table_body_missing",
                    location,
                    part["part_id"],
                )
    if complete_inventory:
        for obj in objects:
            if obj["object_id"] not in seen:
                checks.issue("G3", "object_binding_unresolved", target=obj["object_id"])
        checks.check(
            "G3",
            ordered == [obj["object_id"] for obj in objects],
            "object_binding_unresolved",
            "inventory",
        )
