"""Check XML bylines, statement endpoints and article fields at their raw source paths."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping
from contextlib import suppress
from datetime import datetime
from typing import Any
from xml.etree.ElementTree import Element

from paper_fetch.models.schema import ArticleModel, Metadata, Section
from paper_fetch.models.segments import (
    Inline,
    Link,
    ListBlock,
    Paragraph,
    SourceRef,
    Text,
)
from paper_fetch.workflow.acceptance.source_coverage import public_field

from .attribution_fidelity import check_author_names
from .fidelity import Checks
from .inline_fidelity import (
    Event,
    check_abstract,
    check_content,
    model_events,
    source_events,
)
from .observations import Node, Observation, name, text
from .source_facts import Fact


def _href(node: Element) -> str:
    return node.get("{http://www.w3.org/1999/xlink}href") or node.get("href", "")


def _child(node: Element, *tags: str) -> Element | None:
    return next((c for tag in tags for c in node if name(c) == tag), None)


def _value(node: Element, *tags: str) -> str | None:
    child = _child(node, *tags)
    return text(child) if child is not None else None


def _identifiers(node: Element) -> Iterator[tuple[Element, str, str | None]]:
    """Read identifiers as supplied and the URL, if this field names an ORCID."""
    for field in (node, *node):
        tag = name(field)
        if field is node:
            if not (value := field.get("orcid")):
                continue
        elif tag in {"contrib-id", "ext-link"}:
            value = (_href(field) if tag == "ext-link" else "") or text(field)
        else:
            continue
        if (
            tag == "contrib-id"
            and field.get("contrib-id-type") != "orcid"
            or not re.fullmatch(
                r"(?:https?://orcid\.org/)?\d{4}(-\d{4}){2}-\d{3}[\dX]", value
            )
        ):
            if tag != "ext-link":
                yield field, value, None
            continue
        link = value if "://" in value else "https://orcid.org/" + value
        yield field, link if tag == "ext-link" else value, link


def _closing_fields(
    checks: Checks,
    nodes: Mapping[str, Element],
    paths: Mapping[Element, str],
    headings: Mapping[str, Section],
    facts: dict[str, list[Fact]],
) -> None:
    """Check terminal declarations anchored by author roles or grant markers."""

    roles = {f.source.node_path.rpartition("/")[0] for f in facts["contribution"]}
    authors = {f.value for f in facts["author"] if f.source.node_path in roles}
    grants = {f.source.node_path for f in facts["funding"]}
    for path, group in nodes.items():
        if not path.endswith("/body[1]/sections[1]"):
            continue
        # The preceding numbered material gives a boundary. Check only the
        # closing statements with actual author labels or sponsor evidence.
        start = max(
            (i + 1 for i, n in enumerate(group) if _value(n, "label")), default=0
        )
        if not 0 < start < len(group):
            continue
        tail = list(group)[start:]
        body = nodes[path.rpartition("/")[0]]
        after = list(body)[list(body).index(group) + 1 :]
        last = tail[-1]
        sponsored = {
            n
            for n in tail
            if (_value(n, "section-title") or "").casefold()
            in {"funding", "funding information"}
            and any(p.startswith(paths[n] + "/") for p in grants)
        }
        ending = (_value(last, "section-title") or "").casefold()
        if after:
            names = {text(n).rstrip(": ") for n in last.iter() if name(n) == "bold"}
            marked = (
                ending == "credit authorship contribution statement" and names & authors
            )
            if name(after[0]) != "conflict-of-interest" or not (
                marked or last in sponsored
            ):
                continue
        elif not (
            sponsored
            and ending == "declarations of competing interest"
            and any(
                name(n) == "bibliography" for n in nodes[path.rsplit("/", 2)[0]].iter()
            )
        ):
            continue
        for node in tail:
            title = _child(node, "section-title")
            if title is None:
                continue
            label = text(title).casefold()
            kind = "back_matter"
            if label == "author contributions":
                for p in node:
                    if name(p) == "para":
                        src = SourceRef("primary", paths[p], "contribution")
                        facts["contribution"].append(
                            Fact(src, text(p), p.get("id", ""))
                        )
            elif label in {"data accessibility statement", "code availability"}:
                if not any(name(n) == "inter-ref" for n in node.iter()):
                    continue
                kind = (
                    "data_availability"
                    if label.startswith("data ")
                    else "code_availability"
                )
            elif node is not last and node not in sponsored:
                continue
            section = headings.get(paths[title])
            checks.check(
                "G4",
                bool(
                    section
                    and section.kind == kind
                    and section.source_selector == paths[node]
                ),
                "section_owner_mismatch",
                "primary" + paths[title],
                "sections",
            )


def _byline(
    checks: Checks,
    data: Metadata,
    facts: dict[str, list[Fact]],
    nodes: Mapping[str, Element],
) -> dict[str, str]:
    """Match endpoint instances in source order, then check each reverse edge."""
    people = {fact.source.node_path: fact for fact in facts["author"]}
    authors: dict[str, str] = {}
    owners: dict[str, list[str]] = defaultdict(list)
    equal: dict[str, list[str]] = defaultdict(list)
    edges: dict[tuple[str, str], list[str]] = defaultdict(list)
    labels: dict[str, str] = {}

    def match(ok: bool, path: str, target: str) -> None:
        checks.check(
            "G4", ok, "attribution_mismatch", "primary" + path, "metadata." + target
        )

    def flag(node: Element, key: str) -> bool | None:
        value = node.get(key)
        return value == "yes" if value in {"yes", "no"} else None

    for i, (path, fact) in enumerate(people.items()):
        node = nodes[path]
        person = fact.owner or (f"author-{i + 1}" if name(node) == "contrib" else path)
        if node.get("equal-contrib") == "yes":
            equal[path.rsplit("/", 1)[0]].append(person)
        authors[path] = person
        for item in node.iter():
            if item is not node and name(item) not in {"cross-ref", "xref"}:
                continue
            for target in (item.get("refid") or item.get("rid", "")).split():
                if person not in owners[target]:
                    owners[target].append(person)
        author = data.author_records[i] if i < len(data.author_records) else None
        match(
            bool(
                author
                and author.author_id == person
                and author.source_order == i
                and author.source_selector == path
                and author.display_name == public_field(fact.value)
                and author.identifiers
                == [public_field(v) for _, v, _ in _identifiers(node)]
                and author.equal_contribution is flag(node, "equal-contrib")
                and author.corresponding is flag(node, "corresp")
            ),
            path,
            f"author_records[{i}]",
        )
    match(
        len(people) == len(data.author_records) == len(set(authors.values())),
        "",
        "author_records",
    )

    names = {authors[path]: fact.value for path, fact in people.items()}
    occurrences = Counter(names.values())
    declarations = {
        fact.owner
        for role in ("affiliation", "author_note", "contribution")
        for fact in facts[role]
        if fact.owner
    }
    for key in owners:
        match(key in declarations, "", "author_records")
    for role, field in (
        ("affiliation", "affiliations"),
        ("author_note", "author_notes"),
        ("contribution", "contributions"),
        ("funding", "funding"),
    ):
        rows = getattr(data, field)
        sources = facts[role]
        match(len(rows) == len(sources), "", field)
        for i, (fact, row) in enumerate(zip(sources, rows, strict=False)):
            path = fact.source.node_path
            node = nodes[path]
            tag = name(node)
            key = fact.owner or path
            valid = row.source_selector == path
            associated = owners[key]
            if role == "affiliation":
                address = (
                    _value(node, "textfn", "source-text")
                    if tag == "affiliation"
                    else None
                )
                label = _value(node, "label")
                marker = _child(node, "label")
                if (
                    tag == "aff"
                    and marker is not None
                    and len(marker) == 1
                    and name(marker[0]) == "sup"
                    and text(marker[0]) == label
                ):
                    label = f"<sup>{label}</sup>"
                if (
                    label is None
                    and len(node)
                    and name(node[0]) == "sup"
                    and not (node.text or "").strip()
                ):
                    label = text(node[0])
                valid &= (
                    row.affiliation_id == key
                    and row.source_label == label
                    and " ".join(row.text.split())
                    == public_field(address or fact.value)
                )
                for person in associated:
                    edges[person, "affiliation_ids"].append(key)
            elif role == "funding":
                if tag == "grant-sponsor":
                    awards = [n.value for n in facts["award"] if key in n.owner.split()]
                else:
                    awards = [text(n) for n in node if name(n) == "award-id"]
                agency = (
                    (_value(node, "funding-source") or None)
                    if tag == "award-group"
                    else fact.value
                    if tag in {"grant-sponsor", "contract-sponsor"}
                    else None
                )
                if (
                    tag == "contract-sponsor"
                    and len(node) == 1
                    and name(node[0]) == "named-content"
                    and node[0].get("content-type") == "fundref-id"
                    and not (node[0].tail or "").strip()
                    and (node.text or "").strip()
                ):
                    agency = " ".join((node.text or "").split())
                recipients = set(fact.relations)
                for recipient in node:
                    if name(recipient) != "principal-award-recipient" or any(
                        ref.get("rid") for ref in recipient.iter()
                    ):
                        continue
                    for identifier, _, uri in _identifiers(recipient):
                        if not uri or name(identifier) != "contrib-id":
                            continue
                        owners_by_id = [
                            author
                            for byline, author in authors.items()
                            if any(
                                link
                                and link.rsplit("/", 1)[-1] == uri.rsplit("/", 1)[-1]
                                for _, _, link in _identifiers(nodes[byline])
                            )
                        ]
                        if len(owners_by_id) == 1:
                            recipients.update(owners_by_id)
                valid &= (
                    row.funding_id == key
                    and " ".join(row.source_text.split()) == public_field(fact.value)
                    and (" ".join(row.agency.split()) if row.agency else row.agency)
                    == (public_field(agency) if agency else agency)
                    and row.award_numbers == [public_field(a) for a in awards]
                    and row.recipient_ids
                    == [a for a in authors.values() if a in recipients]
                    and recipients <= set(authors.values())
                )
            else:
                category = (
                    node.get("content-type")
                    if tag == "author-comment"
                    else node.get("fn-type")
                ) or tag
                if tag in {"role", "contributor-role"}:
                    associated = [authors[path.rsplit("/", 1)[0]]]
                elif tag == "para" and role == "contribution":
                    associated = [
                        person
                        for person, full in names.items()
                        if len(full.split()) > 1
                        and occurrences[full] == 1
                        and re.search(rf"\b{re.escape(full)}\b", fact.value)
                    ]
                    category = "contribution"
                elif tag == "author-comment" and category == "econtrib":
                    associated = equal[path.rsplit("/", 1)[0]]
                statement = _child(node, "text") if tag == "correspondence" else None
                if statement is None:
                    statement = node
                statement_text = text(statement)
                if tag == "footnote":
                    values = []
                    for mark, token in source_events(node, omit=_child(node, "label")):
                        if mark in {"text", "math"}:
                            values.append(
                                text(token) if isinstance(token, Element) else token
                            )
                        elif mark in {"p", "/p", "br"}:
                            values.append(" ")
                    statement_text = " ".join("".join(values).split())
                links = [_href(n) for n in statement.iter() if _href(n)]
                if tag in {"role", "contributor-role"}:
                    link = (
                        node.get("vocab-term-identifier")
                        or node.get("content-type")
                        or node.get("role")
                        or ""
                    )
                    if re.match(r"^https?://", link):
                        links.insert(0, link)
                valid &= (
                    row.record_id == key
                    and row.role == category
                    and " ".join(row.source_text.split())
                    == public_field(statement_text)
                    and row.author_ids == associated
                    and row.links == [public_field(link) for link in links]
                )
                for person in associated:
                    edges[
                        person, role + "_ids" if role == "contribution" else "note_ids"
                    ].append(key)
            if tag in {
                "aff",
                "affiliation",
                "correspondence",
                "footnote",
                "author-comment",
            }:
                prefix = [names[person] for person in associated]
                if tag == "aff":
                    prefix.extend(
                        f.value for f in facts["editor"] if "aff:" + key in f.relations
                    )
                labels[path] = ", ".join(prefix)
            match(valid, path, f"{field}[{i}]")

    for i, (path, person) in enumerate(authors.items()):
        if i >= len(data.author_records):
            break
        for field in ("affiliation_ids", "note_ids", "contribution_ids"):
            match(
                getattr(data.author_records[i], field) == edges[person, field],
                path,
                f"author_records[{i}].{field}",
            )

    return labels


def _statements(
    checks: Checks,
    facts: dict[str, list[Fact]],
    labels: dict[str, str],
    nodes: Mapping[str, Element],
    paths: dict[Element, str],
    by_path,
    url: str,
    targets,
) -> None:
    """Check displayed fields at the original paragraph, independently of the records."""

    def paragraph(node: Element, label: str = "") -> tuple[Inline, ...]:
        path = paths[node]
        rows = by_path.get(path, ())
        if len(rows) != 1 or not isinstance(rows[0][3], Paragraph):
            checks.issue("G2", "block_missing", "primary" + path, "sections")
            return ()
        return without_prefix(path, rows[0][3].content, label)

    def without_prefix(
        path: str, content: tuple[Inline, ...], label: str
    ) -> tuple[Inline, ...]:
        if content and content[0].source.role == "anchor":
            content = content[1:]
        if label:
            valid = bool(
                content
                and isinstance(content[0], Text)
                and content[0].value.strip().removesuffix(":") == label
            )
            checks.check(
                "G4", valid, "attribution_mismatch", "primary" + path, "sections"
            )
            content = content[1:]
        return content

    def compare(
        source: Element, content: tuple[Inline, ...], omit: Element | None = None
    ):
        check_content(
            checks,
            "primary" + paths[source],
            "sections",
            source_events(source, url, targets=targets, omit=omit),
            model_events(content),
            source_url=url,
        )

    for role in (
        "short_title",
        "author_note",
        "contribution",
        "affiliation",
        "funding",
    ):
        for fact in facts[role]:
            path = fact.source.node_path
            node = nodes[path]
            tag = name(node)
            if tag in {"grant-sponsor", "role", "contributor-role"}:
                continue
            if tag == "fn" and (parts := [p for p in node if name(p) == "p"]):
                for part in parts:
                    if (
                        len(part) == 1
                        and name(part[0]) == "list"
                        and not (part.text or "").strip()
                        and not (part[0].tail or "").strip()
                    ):
                        rows = by_path.get(paths[part[0]], ())
                        checks.check(
                            "G2",
                            len(rows) == 1 and isinstance(rows[0][3], ListBlock),
                            "block_missing",
                            "primary" + paths[part[0]],
                            "sections",
                        )
                        check_content(
                            checks,
                            "primary" + paths[part],
                            "sections",
                            source_events(part, url, targets=targets),
                            model_events(row[3] for row in rows),
                            source_url=url,
                        )
                    else:
                        compare(part, paragraph(part))
                continue
            source = node
            label = labels.get(path, "")
            if tag == "footnote":
                sections = {
                    index: section
                    for key, rows in by_path.items()
                    if key == path or key.startswith(path + "/")
                    for index, _, section, _ in rows
                }
                if len(sections) != 1:
                    checks.issue("G2", "block_missing", fact.location, "sections")
                    continue
                section = next(iter(sections.values()))
                checks.check(
                    "G4",
                    section.source_selector == path
                    and section.kind == "front_matter"
                    and section.heading == "Article notes",
                    "attribution_mismatch",
                    fact.location,
                    "sections",
                )
                label = (label + " " + (_value(node, "label") or "")).strip()
                actual: list[Event] = []
                for i, part in enumerate(section.segments):
                    if not isinstance(part, Paragraph):
                        actual.extend(model_events((part,)))
                        continue
                    content = (
                        part.content if i else without_prefix(path, part.content, label)
                    )
                    # Explicit paragraphs delimit mixed content. Bare text in
                    # an enclosing wrapper has no source paragraph tag.
                    owner = nodes.get(part.source.node_path)
                    explicit = owner is not None and name(owner) in {
                        "note-para",
                        "p",
                        "para",
                        "simple-para",
                    }
                    if explicit:
                        actual.append(("p", ""))
                    actual.extend(model_events(content))
                    if explicit:
                        actual.append(("/p", ""))
                check_content(
                    checks,
                    fact.location,
                    "sections",
                    source_events(
                        node, url, targets=targets, omit=_child(node, "label")
                    ),
                    actual,
                    source_url=url,
                )
                continue
            if tag in {"affiliation", "correspondence"}:
                if (
                    statement := _child(node, "textfn", "source-text", "text")
                ) is not None:
                    source = statement
                    if marker := _value(node, "label"):
                        label = (label + " " + marker).strip()
            content = paragraph(node, label)
            if tag == "award-group":
                groups: list[list[Inline]] = [[]]
                for item in content:
                    if (
                        isinstance(item, Text)
                        and item.source.role == "separator"
                        and item.value == " "
                    ):
                        groups.append([])
                    else:
                        groups[-1].append(item)
                # An empty JATS funding-source supplies no printed field.
                fields = [
                    child
                    for child in node
                    if not (
                        name(child) == "funding-source"
                        and not len(child)
                        and not child.attrib
                        and not (child.text or "").strip()
                    )
                ]
                checks.check(
                    "G2",
                    len(groups) == len(fields),
                    "inline_semantics_lost",
                    fact.location,
                    "sections.funding",
                )
                for child, group in zip(fields, groups, strict=False):
                    compare(child, tuple(group))
            elif (
                tag == "contract-sponsor"
                and len(node) == 1
                and name(node[0]) == "named-content"
                and node[0].get("content-type") == "fundref-id"
                and not (node[0].tail or "").strip()
                and (node.text or "").strip()
            ):
                # The sponsor and its FundRef identifier are separate printed fields.
                check_content(
                    checks,
                    fact.location,
                    "sections.funding",
                    (
                        ("text", (node.text or "").rstrip() + " "),
                        *source_events(node[0], url, targets=targets),
                        ("text", node[0].tail or ""),
                    ),
                    model_events(content),
                    source_url=url,
                )
            elif tag == "aff" and (marker_node := _child(node, "label")) is not None:
                # The XML label may touch the institution name. Its tail belongs
                # to the institution, even when both share the same node path.
                if content and isinstance(content[0], Text) and content[0].value == " ":
                    content = content[1:]
                start = paths[marker_node]
                k = 0
                for item in content:
                    path = item.source.node_path
                    if not (
                        path.startswith(start + "/")
                        or path == start
                        and item.source.role != "tail"
                    ):
                        break
                    k += 1
                compare(marker_node, content[:k])
                compare(node, content[k:], omit=marker_node)
            else:
                compare(source, content)

    for fact in facts["author"]:
        node = nodes[fact.source.node_path]
        for ref, original, expected in _identifiers(node):
            if not expected:
                continue
            links = [
                n
                for n in paragraph(ref, fact.value)
                if not isinstance(n, Text) or n.value.strip()
            ]
            checks.check(
                "G4",
                len(links) == 1
                and isinstance(links[0], Link)
                and links[0].destination == expected
                and len(links[0].children) == 1
                and isinstance(links[0].children[0], Text)
                and links[0].children[0].value
                == "ORCID " + original.rsplit("/", 1)[-1],
                "attribution_mismatch",
                "primary" + paths[ref],
                "sections.orcid",
            )
        if name(node) == "contrib":
            roles = [n for n in node if name(n) == "role"]
            seen: list[Inline] = []
            for control in roles:
                if paths[control] in by_path:
                    seen.extend(
                        n
                        for n in paragraph(control, fact.value)
                        if n.source.role != "separator"
                    )
            checks.check(
                "G4",
                [item.source.node_path for item in seen] == [paths[n] for n in roles],
                "attribution_mismatch",
                fact.location,
                "sections.contributions",
            )
            for field, item in zip(roles, seen, strict=False):
                term = field.get("vocab-term-identifier")
                if not text(field):
                    term = term or field.get("content-type")
                if term and re.match(r"^https?://", term):
                    checks.check(
                        "G4",
                        isinstance(item, Link)
                        and item.destination == public_field(term),
                        "reference_target_mismatch",
                        "primary" + paths[field],
                        "sections.contributions",
                    )
                    if isinstance(item, Link):
                        if text(field):
                            compare(field, item.children)
                        else:
                            check_content(
                                checks,
                                "primary" + paths[field],
                                "sections.contributions",
                                [("text", term)],
                                model_events(item.children),
                            )
                else:
                    compare(field, (item,))
    for fact in facts["relation"]:
        node = nodes[fact.source.node_path]
        items = paragraph(node)
        if not fact.value:
            compare(node, items)
            continue
        destination = fact.value
        if destination.startswith("info:doi/") or node.get("ext-link-type") == "doi":
            destination = (
                "https://doi.org/" + destination.removeprefix("info:doi/").casefold()
            )
        if (
            len(items) != 1
            or not isinstance(items[0], Link)
            or items[0].destination != destination
        ):
            checks.issue(
                "G4", "reference_target_mismatch", fact.location, "sections.relation"
            )
        elif fact.value and not text(node):
            children = items[0].children
            checks.check(
                "G2",
                len(children) == 1
                and isinstance(children[0], Text)
                and children[0].value == fact.value,
                "inline_semantics_lost",
                fact.location,
                "sections.relation",
            )
        else:
            compare(node, items[0].children)


def _dates(
    checks: Checks,
    data: Metadata,
    facts: dict[str, list[Fact]],
    original: Mapping[str, Any],
) -> None:
    expected = []
    for field in facts["date"]:
        kind = {"epub": "online", "ppub": "print", "electronic": "online"}.get(
            field.owner, field.owner
        )
        parts = field.value.split("-")
        if len(parts) > 1 and parts[1].isalpha():
            with suppress(ValueError):
                parts[1] = datetime.strptime(parts[1][:3], "%b").strftime("%m")

        expected.append((kind, "-".join(parts), "jats:pub-date:" + field.owner))
    expected.extend(
        ("unspecified", f.value, "elsevier:prism:coverDate")
        for f in facts["cover_date"]
    )

    def fields(date):
        return (
            date.get("kind") or "unspecified",
            date["value"],
            date.get("source", ""),
        )

    expected.extend(
        fields(d) for d in original.get("publication_dates") or [] if d.get("value")
    )
    checks.check(
        "G2",
        [fields(d) for d in data.publication_dates] == list(dict.fromkeys(expected)),
        "metadata_mismatch",
        "primary:dates",
        "metadata.publication_dates",
    )


def _abstract(
    checks: Checks,
    article: ArticleModel,
    observed: Observation,
    nodes: Mapping[str, Element],
    by_path,
    source_headings: Mapping[str, Section],
    fallback: str | None,
    url: str,
    targets,
) -> None:
    """Check one complete version, including the subtitles below its original root."""
    value = article.metadata.abstract
    target = "metadata.abstract"
    for root, node in nodes.items():
        if name(node) not in {"abstract", "trans-abstract"} or name(
            nodes[root.rpartition("/")[0]]
        ) not in {"head", "article-meta"}:
            continue
        scopes = {root}
        # A title on the only child of a transparent Elsevier abstract
        # wrapper labels this entire version, unlike the titles of peers.
        if (
            len(node) == 1
            and name(node[0]) == "abstract-sec"
            and not ((node.text or "") + (node[0].tail or "")).strip()
        ):
            scopes.add(root + "/abstract-sec[1]")
        paths = [
            f.source.node_path
            for f in observed.facts
            if f.source.node_path.startswith(root + "/")
            and (
                f.source.role == "paragraph"
                or (
                    f.source.role == "heading"
                    and f.source.node_path.rpartition("/")[0] not in scopes
                    and name(nodes[f.source.node_path.rpartition("/")[0]])
                    in {"abstract-sec", "sec"}
                )
            )
        ]
        mixed = (node.text or "").strip() or any(
            (child.tail or "").strip()
            or (
                not paths
                and name(child) not in {"title", "section-title"}
                and text(child)
            )
            for child in node
        )
        if not paths and not mixed:
            continue
        owners = [
            s.section_id
            for s in article.sections
            if s.kind == "abstract"
            and not s.parent_id
            and not s.continuation_of
            and (s.source_scope_id in scopes or s.source_selector in scopes)
        ]
        checks.check(
            "G4", len(owners) == 1, "section_owner_mismatch", "primary" + root, target
        )
        fields: list[tuple[str, Section, tuple[Inline, ...]]] = []
        if mixed:
            # Text between explicit XML paragraphs belongs to the wrapper.
            # Verify these runs at their actual positions in that source.
            actual: list[Event] = []
            records = sorted(row for p in [root, *paths] for row in by_path.get(p, ()))
            for _, _, section, block in records:
                path = block.source.node_path
                if not isinstance(block, Paragraph):
                    checks.issue("G2", "metadata_mismatch", "primary" + path, target)
                    continue
                actual.extend(model_events(block.content if path == root else (block,)))
                fields.append((path, section, block.content))
            check_content(
                checks,
                "primary" + root,
                target,
                source_events(node, url, targets=targets, omit=_child(node, "title")),
                actual,
                source_url=url,
            )
        else:
            for path in paths:
                heading = source_headings.get(path)
                rows = by_path.get(path, ())
                if heading is not None:
                    fields.append((path, heading, heading.rich_heading))
                elif (
                    "/article-meta[" in root and _child(nodes[path], "list") is not None
                ):
                    # A list interrupts the source paragraph. Compare the
                    # complete stream, including the paragraph's continuation.
                    actual = []
                    pieces = sorted(
                        row
                        for key in by_path
                        if key == path or key.rpartition("/")[0] == path
                        for row in by_path[key]
                    )
                    for _, _, section, block in pieces:
                        if isinstance(block, Paragraph):
                            actual.extend(model_events(block.content))
                            fields.append((path, section, block.content))
                        elif isinstance(block, ListBlock) and not block.ordered:
                            actual.extend(model_events((block,)))
                            bullets: list[Inline] = []
                            for item in block.items:
                                if len(item) != 1 or not isinstance(item[0], Paragraph):
                                    checks.issue(
                                        "G2",
                                        "metadata_mismatch",
                                        "primary" + path,
                                        target,
                                    )
                                    continue
                                bullets.append(
                                    Text(block.source, " - " if bullets else "- ")
                                )
                                bullets.extend(item[0].content)
                            fields.append(
                                (block.source.node_path, section, tuple(bullets))
                            )
                        else:
                            checks.issue(
                                "G2", "metadata_mismatch", "primary" + path, target
                            )
                    check_content(
                        checks,
                        "primary" + path,
                        target,
                        source_events(nodes[path], url, targets=targets),
                        actual,
                        source_url=url,
                    )
                elif len(rows) == 1 and isinstance(rows[0][3], Paragraph):
                    _, _, section, block = rows[0]
                    fields.append((path, section, block.content))
                    # The body audit excludes all of JATS article-meta. Check
                    # the original paragraph before its plain-text projection.
                    if "/article-meta[" in root:
                        check_content(
                            checks,
                            "primary" + path,
                            target,
                            source_events(nodes[path], url, targets=targets),
                            model_events(block.content),
                            source_url=url,
                        )
                else:
                    checks.issue("G2", "metadata_mismatch", "primary" + path, target)
        for path, section, _ in fields:
            owner = section.continuation_of or section.parent_id or section.section_id
            checks.check(
                "G4",
                section.kind == "abstract" and owner in owners,
                "section_owner_mismatch",
                "primary" + path,
                target,
            )
        check_abstract(
            checks,
            value,
            (("primary" + path, content) for path, _, content in fields),
            registry=article.object_registry,
        )
        return
    checks.check(
        "G2", value == fallback, "metadata_mismatch", "resolver:abstract", target
    )


def check_xml_metadata(
    checks: Checks,
    article: ArticleModel,
    observed: Observation,
    root: Element,
    raw: Mapping[str, Node],
    resolver: Mapping[str, Any],
    url: str,
    by_path,
    paths,
    targets,
    source_headings: Mapping[str, Section],
) -> None:
    """Read article-level fields only. References and body blocks have separate checks."""
    nodes = {p: n for p, n in raw.items() if isinstance(n, Element)}
    facts: dict[str, list[Fact]] = defaultdict(list)
    for fact in observed.facts:
        role = fact.source.role
        if role == "contributor_role":
            parent = nodes[fact.source.node_path.rsplit("/", 1)[0]]
            if parent.get("contrib-type", "author") != "author":
                continue
            role = "contribution"
        facts[role].append(fact)
    _closing_fields(checks, nodes, paths, source_headings, facts)
    data = article.metadata
    labels = _byline(checks, data, facts, nodes)
    _statements(checks, facts, labels, nodes, paths, by_path, url, targets)
    _dates(checks, data, facts, resolver)
    check_author_names(
        checks,
        [f.value for f in facts["author"]] or list(resolver.get("authors") or []),
        data.authors,
    )

    def field(key: str, expected: Any):
        checks.check(
            "G2",
            getattr(data, key)
            == (public_field(expected) if isinstance(expected, str) else expected),
            "metadata_mismatch",
            "primary:" + key,
            "metadata." + key,
        )

    if not facts["title"]:
        field(
            "title",
            facts["core_title"][0].value
            if facts["core_title"]
            else resolver.get("title"),
        )
    if not facts["journal"]:
        field("journal", resolver.get("journal_title") or resolver.get("journal"))
    if not any(f.owner in {"", "doi"} for f in facts["identifier"]) and resolver.get(
        "doi"
    ):
        checks.check(
            "G2",
            str(resolver["doi"]).casefold() == str(article.doi).casefold(),
            "metadata_mismatch",
            "resolver:doi",
            "doi",
        )
    field(
        "article_type",
        facts["article_type"][0].value
        if facts["article_type"]
        else root.get("article-type") or resolver.get("article_type"),
    )
    jats = name(root) == "article" and _child(root, "head") is None
    field(
        "landing_page_url",
        resolver.get("landing_page_url") or (url if jats else None),
    )
    for role in ("keyword", "license"):
        key = "keywords" if role == "keyword" else "license_urls"
        values = [f.value for f in facts[role]]
        base = list(resolver.get(key) or [])
        first = role == "keyword" and jats
        field(
            key,
            [
                public_field(v)
                for v in dict.fromkeys(values + base if first else base + values)
            ],
        )
    field("update_to", resolver.get("update_to") or [])
    relations = list(resolver.get("relations") or [])
    for f in facts["relation"]:
        if (
            f.value.startswith("info:doi/")
            or nodes[f.source.node_path].get("ext-link-type") == "doi"
        ):
            relations.append(
                dict(
                    kind=f.owner or "unspecified",
                    doi=f.value.removeprefix("info:doi/").casefold(),
                    source="jats:related-article",
                )
            )
    field("relations", relations)
    _abstract(
        checks,
        article,
        observed,
        nodes,
        by_path,
        source_headings,
        resolver.get("abstract"),
        url,
        targets,
    )
