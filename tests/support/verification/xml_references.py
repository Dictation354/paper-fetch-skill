"""Check the identity and native fields of each XML bibliography item."""

from __future__ import annotations

import re
from xml.etree.ElementTree import Element

from paper_fetch.models.segments import (
    Inline,
    Link,
    Paragraph,
    SourceRef,
    Text,
    walk_content,
)
from paper_fetch.workflow.acceptance.source_coverage import public_field

from .fidelity import Checks
from .inline_fidelity import check_content, markdown_events, model_events, source_events
from .observations import name, primary_citation, text
from .source_facts import Fact, check_identifier, visible_key


def _under(source, path):
    return source.node_path == path or source.node_path.startswith(path + "/")


def _jats(checks, entry, ref, target, paths, url, targets, provider):
    # A mixed citation carries the visible wording. A parallel structured
    # citation can supply fields but cannot displace that wording.
    versions = {
        child: parent
        for parent in entry.iter()
        if name(parent) == "citation-alternatives"
        for child in parent
    }
    order = []
    for item in entry.iter():
        tag = name(item)
        if tag == "note":
            note = paths[item]
            blocks = [b for b in ref.segments if _under(b.source, note)]
            checks.check(
                "G2", bool(blocks) or not text(item), "block_missing", note, target
            )
            for p in item.iter():
                if name(p) != "p":
                    continue
                position = paths[p]
                actual = [b for b in blocks if b.source.node_path == position]
                checks.check(
                    "G2",
                    len(actual) == 1,
                    "block_missing" if not actual else "block_duplicated",
                    position,
                    target,
                )
                check_content(
                    checks,
                    position,
                    target,
                    source_events(p, url, targets=targets),
                    model_events(actual),
                    source_url=url,
                )
                order.append(position)
            continue
        if tag not in {
            "citation",
            "mixed-citation",
            "element-citation",
            "nlm-citation",
        }:
            continue
        if (
            item in versions
            and tag != "mixed-citation"
            and any(
                name(sibling) == "mixed-citation"
                and text(sibling)
                and sibling.get("{http://www.w3.org/XML/1998/namespace}lang")
                == item.get("{http://www.w3.org/XML/1998/namespace}lang")
                for sibling in versions[item]
            )
        ):
            continue
        if not text(item) and not len(item):
            continue
        field = paths[item]
        order.append(field)
        paragraphs = [
            s
            for s in ref.segments
            if isinstance(s, Paragraph) and s.source.node_path == field
        ]
        checks.check("G2", len(paragraphs) == 1, "block_missing", field, target)
        if not paragraphs:
            continue
        # JATS element siblings need punctuation in prose. Compare the native
        # text/tail slots and all explicit formatting, links and math.
        parts: list[Inline] = []
        for value in paragraphs[0].content:
            if value.source.role == "reference_label":
                continue
            if (
                isinstance(value, Text)
                and value.source.role not in {"text", "tail"}
                and value.value in {" ", ",", ", "}
            ):
                # The generated comma can share a space with the beginning
                # of the next name. Only the source-owned space is required.
                if (
                    value.source.role == "name"
                    and value.value == ", "
                    and any(
                        paths[n] == value.source.node_path and (n.text or "").isspace()
                        for n in item.findall("person-group/name")
                    )
                ):
                    parts.append(Text(value.source, " "))
                continue
            parts.append(value)
        # In the old Frontiers NLM entries, a bare identifier is an independent
        # field even where the XML has no intervening whitespace.
        identifiers = {}
        if provider == "frontiers" and tag == "citation":
            identifiers = {
                id(child): text(child)
                for index, child in enumerate(item)
                if index
                and name(child) == "pub-id"
                and not len(child)
                and name(item[index - 1]) in {"pub-id", "fpage", "lpage"}
                and item[index - 1].tail in {None, "."}
            }
        events = source_events(item, url, targets=targets, slots=identifiers)
        check_content(
            checks,
            field,
            target,
            (
                ("text", " " + value) if kind == "object_slot" else (kind, value)
                for kind, value in events
            ),
            model_events(parts),
            source_url=url,
        )
    positions = set(order)
    checks.check(
        "G4",
        [b.source.node_path for b in ref.segments if b.source.node_path in positions]
        == order,
        "block_order_changed",
        paths[entry],
        target,
    )


def _elsevier(checks, entry, ref, target, paths, url, targets):
    items = [v for s in ref.segments if isinstance(s, Paragraph) for v in s.content]
    original = [
        node.get("id")
        for node in entry.iter()
        if name(node) in {"bib-reference", "reference"} and node.get("id")
    ]
    anchors = [v for v in items if isinstance(v, Link) and v.source.role == "anchor"]
    checks.check(
        "G4",
        [v.target_ids for v in anchors] == [(k,) for k in original],
        "reference_target_mismatch",
        paths[entry],
        target,
    )
    fields = [
        node
        for node in entry.iter()
        if name(node) in {"contribution", "host", "comment", "textref"}
    ]
    positions = []
    for field in fields:
        path = paths[field]
        within = [i for i, v in enumerate(items) if _under(v.source, path)]
        kind = name(field)
        if kind in {"comment", "textref"}:
            check_content(
                checks,
                path,
                target,
                source_events(field, url, targets=targets),
                model_events(items[i] for i in within),
                source_url=url,
            )
        if within:
            positions.append(within[0])
        if kind == "contribution":
            title = next((t for t in field.iter() if name(t) == "maintitle"), None)
            if title is not None:
                checks.check(
                    "G4",
                    visible_key(text(title)) == visible_key(ref.title),
                    "reference_target_mismatch",
                    paths[title],
                    target,
                )
                check_content(
                    checks,
                    paths[title],
                    target,
                    source_events(title, url, targets=targets),
                    model_events(
                        items[i]
                        for i in within
                        if _under(items[i].source, paths[title])
                    ),
                    source_url=url,
                )
            words = {"surname", "given-name", "suffix", "collaboration"}
        elif kind == "host":
            words = {
                "maintitle",
                "volume-nr",
                "issue-nr",
                "first-page",
                "last-page",
                "article-number",
                "edition",
                "name",
                "location",
            }
            for node in field.iter():
                if name(node) == "date":
                    checks.check(
                        "G4",
                        ref.year == text(node),
                        "reference_target_mismatch",
                        paths[node],
                        target,
                    )
        else:
            continue
        # Inspect only this author group or host. Neither the publisher's
        # redundant source-text nor a second host can supply a missing field.
        visible = "".join(
            t.value
            for t in walk_content(items[i] for i in within)
            if isinstance(t, Text)
        )
        visible = "".join(visible.split()).casefold()
        cursor = 0
        for node in field.iter():
            if name(node) not in words or not text(node):
                continue
            value = "".join(text(node).split()).casefold()
            pos = visible.find(
                value, cursor if name(node) in {"surname", "given-name"} else 0
            )
            checks.check("G2", pos >= 0, "inline_semantics_lost", paths[node], target)
            if name(node) in {"surname", "given-name"} and pos >= 0:
                cursor = pos + len(value)
    checks.check(
        "G4",
        positions == sorted(positions),
        "block_order_changed",
        paths[entry],
        target,
    )


def _check_printed_year(checks, entry, provider, label, year, path, target):
    """Require a publication field, not merely the same digits somewhere in a work."""
    citation = primary_citation(entry)[0]
    years = set()
    if name(citation) == "mixed-citation":
        # Keep linked identifiers, titles and access-date elements out of the
        # search. Direct character data still contains the printed separators.
        printed = " ".join([citation.text or "", *(c.tail or "" for c in citation)])
        if provider == "copernicus":
            years.update(re.findall(r"\((\d{4})[a-z]?\)", label))
            last = printed.rpartition(",")[2].strip().rstrip(".")
            if "access" not in last.casefold() and (
                field := re.fullmatch(r"(?:[A-Z][a-z]+\s+)?(\d{4})[a-z]?", last)
            ):
                years.add(field[1])
        elif provider == "plos":
            authors = printed.partition(".")[0]
            years.update(re.findall(r"\((\d{4})\)", authors))
            if len(citation):
                if name(citation[0]) == "etal":
                    after_authors = (citation[0].tail or "").lstrip(". ")
                    if after_authors.startswith("("):
                        field = after_authors[1:].partition(")")[0]
                        if re.fullmatch(r"\d{4}", field):
                            years.add(field)
                # The URL and access-date annotation are outside the work.
                # Check the field immediately preceding that element.
                for pos, child in enumerate(citation):
                    if name(child) != "ext-link" and not (
                        name(child) == "comment"
                        and any(name(c) == "ext-link" for c in child)
                    ):
                        continue
                    before = (citation[pos - 1].tail if pos else citation.text) or ""
                    field = before.strip().removesuffix(".")
                    if found := re.search(r"(?:\.\s+|;\s*)(\d{4})$", field):
                        years.add(found[1])
            years.update(re.findall(r";\s*(\d{4})\s*[:\[]", printed))
            # Check the last field before the access statement, excluding
            # the linked URL and any year inside the access date itself.
            work = printed.partition("Available from:")[0].strip().rstrip(".")
            publisher, sep, slot = work.rpartition(";")
            if sep and publisher and re.fullmatch(r"\d{4}", slot.strip()):
                years.add(slot.strip())
            work, cited, _ = printed.partition("[cited ")
            if cited and re.fullmatch(
                r"\d{4}", slot := work.rpartition(".")[2].strip()
            ):
                years.add(slot)
            # A DOI ending in .1476 is not a standalone final year.
            final = printed.strip().rstrip(".")
            if found := re.search(r"(?:\.\s+|\)\.)(\d{4})$", final):
                years.add(found[1])
    checks.check(
        "G4",
        years == ({year} if year else set()),
        "reference_target_mismatch",
        path,
        target + ".year",
    )


def _math_title_matches(title, ref, paths, url, targets):
    # Match the source's styled text and MathML to the title spans, then check
    # the independent title field against those exact spans in the same order.
    path = paths[title]
    fields = [
        field
        for block in ref.segments
        if isinstance(block, Paragraph)
        for field in block.content
        if _under(field.source, path)
        and not (field.source.node_path == path and field.source.role == "tail")
    ]
    probe = Checks()
    check_content(
        probe,
        path,
        "reference.title",
        source_events(title, url, targets=targets),
        model_events(fields),
        source_url=url,
    )
    check_content(
        probe,
        path,
        "reference.title",
        model_events(fields),
        markdown_events(ref.title or ""),
        rendered=True,
    )
    return not probe.issues


def check_xml_references(checks, article, facts, nodes, paths, url, targets):
    named = {
        (f.source.node_path, f.source.role): f
        for f in facts
        if f.source.role in {"reference_title", "reference_year"}
        and not f.source.ordinal
    }
    entries = [
        (p, n)
        for p, n in nodes.items()
        if isinstance(n, Element)
        and (name(n) == "bib-reference" or name(n) == "ref" and "/ref-list[" in p)
    ]
    checks.check(
        "G2",
        len(entries) == len(article.references),
        "reference_target_mismatch",
        "primary",
        "references",
    )
    for i, ((path, entry), ref) in enumerate(
        zip(entries, article.references, strict=False)
    ):
        target = f"references[{i}]"
        checks.check(
            "G4",
            bool(ref.segments)
            and all(_under(s.source, path) for s in ref.segments)
            and all(
                item.source.resource_id == "primary"
                or isinstance(item, Text)
                and item.source.role == "reference_completion"
                for item in walk_content(ref.segments)
            ),
            "reference_target_mismatch",
            path,
            target,
        )
        for role, value in (
            ("reference_title", ref.title),
            ("reference_year", ref.year),
        ):
            if fact := named.get((path, role)):
                title = entry.find("citation/article-title")
                matches = (
                    _math_title_matches(title, ref, paths, url, targets)
                    if role == "reference_title"
                    and title is not None
                    and title.find("inline-formula") is not None
                    else visible_key(public_field(fact.value)) == visible_key(value)
                )
                checks.check(
                    "G4",
                    matches,
                    "reference_target_mismatch",
                    fact.location,
                    target,
                )
        label = next((text(node) for node in entry if name(node) == "label"), "")
        provider = article.object_registry.provider if article.object_registry else ""
        if name(entry) == "ref" and (path, "reference_year") not in named:
            _check_printed_year(checks, entry, provider, label, ref.year, path, target)
        if not label and name(entry) == "ref" and provider and provider != "copernicus":
            # Plain JATS entries with no printed label use the archive's sequential list numbering.
            label = str(i + 1)
        # Copernicus natbib labels hold alternate programmatic citation keys.
        if label and (label.rstrip(".").isdecimal() or provider != "copernicus"):
            marked = [
                v.value.strip()
                for v in walk_content(ref.segments)
                if isinstance(v, Text) and v.source.role == "reference_label"
            ]
            checks.check(
                "G4",
                ref.label == label and marked in ([label], [label + "."]),
                "reference_target_mismatch",
                path,
                target,
            )
        if name(entry) == "bib-reference":
            _elsevier(checks, entry, ref, target, paths, url, targets)
        else:
            _jats(checks, entry, ref, target, paths, url, targets, provider)
        # Only a structured identifier or a DOI resolver is conclusive here.
        # A general web link may contain a DOI belonging to another work.
        fields = [
            (n, "".join(n.itertext()).strip())
            for c in primary_citation(entry)
            for n in c.iter()
            if name(n) == "doi"
            or name(n) == "pub-id"
            and n.get("pub-id-type", "").lower() == "doi"
        ]
        fields.extend(
            (n, n.get("{http://www.w3.org/1999/xlink}href") or n.get("href") or "")
            for c in primary_citation(entry)
            for n in c.iter()
            if name(n) in {"ext-link", "inter-ref"}
        )
        for node, raw in fields:
            raw = public_field(raw)
            if not re.match(
                r"(?:doi:\s*|https?://(?:dx\.)?doi\.org/)?10\.\d{4,9}/", raw, re.I
            ):
                continue
            if re.fullmatch(r"(?:https?://(?:dx\.)?doi\.org/)?10\.\d{4,9}/", raw, re.I):
                # A resolver prefix and a possible suffix outside the link
                # cannot prove the work's identity. Keep the original link.
                checks.issue("G4", "reference_target_mismatch", paths[node], target)
                break
            checks.check(
                "G4",
                ref.raw_identifier == raw and ref.doi == ref.canonical_doi,
                "reference_target_mismatch",
                paths[node],
                target,
            )
            check_identifier(
                checks,
                Fact(SourceRef("primary", paths[node], "doi"), raw),
                canonical=ref.doi,
                destination=ref.rendered_target,
                visible=None,
                target=target,
            )
            break


def _retained_match(entry, row, keys, ref):
    """Old snapshots retain the matched citation and its XML keys, not a candidate page."""
    if "source_name" in row or not keys or set(row.get("reference_keys", ())) != keys:
        return False
    evidence = row["evidence"]
    fields = {
        "title": ref.title,
        "year": ref.year,
        "first_author": next(
            (text(n) for n in entry.iter() if name(n) == "surname"), ""
        ),
        "volume": next((text(n) for n in entry.iter() if name(n) == "volume-nr"), ""),
        "first_page": next(
            (
                text(n)
                for n in entry.iter()
                if name(n) in {"first-page", "article-number"}
            ),
            "",
        ),
    }
    return all(
        not evidence.get(key) or visible_key(evidence[key]) == visible_key(value)
        for key, value in fields.items()
    )


def check_completion_sources(checks, sources, article):
    """Trace every appended DOI back to a unique source row and its actual XML owner."""
    retained = sources.roots.get("subresources/reference_completion.json", [])
    selected = [
        (i, item)
        for i, ref in enumerate(article.references)
        for item in walk_content(ref.segments)
        if item.source.role == "reference_completion"
    ]
    if not selected and not retained:
        return
    entries = [
        node
        for node in sources.roots["primary"].iter()
        if name(node) == "bib-reference"
    ]
    locations = []
    for index, item in selected:
        target = f"references[{index}]"
        origin = item.source
        page = sources.roots.get(origin.resource_id)
        path = re.fullmatch(r"/(\d+)/(doi|DOI)", origin.node_path)
        if not (
            path
            and isinstance(item, Text)
            and isinstance(page, list)
            and int(path[1]) < len(page)
            and index < len(entries)
            and isinstance(page[int(path[1])], dict)
        ):
            checks.issue("G1", "source_entry_missing", origin.resource_id, target)
            continue
        ref = article.references[index]
        entry = entries[index]
        row = page[int(path[1])]
        raw = row.get(path[2], "")
        location = origin.resource_id + origin.node_path
        locations.append((origin.resource_id, origin.node_path))
        checks.check(
            "G4",
            bool(raw) and raw == ref.raw_identifier and ref.doi == ref.canonical_doi,
            "reference_target_mismatch",
            location,
            target,
        )
        check_identifier(
            checks,
            Fact(origin, raw),
            canonical=ref.doi,
            destination=ref.rendered_target,
            visible=item.value.removeprefix(".").strip(),
            visible_required=True,
            target=target,
        )
        keys = {
            n.get("id").casefold()
            for n in entry.iter()
            if name(n) in {"reference", "bib-reference"} and n.get("id")
        }
        prefix = (article.doi or "").casefold() + "_"

        related = [
            r
            for r in page
            if isinstance(r, dict)
            and str(r.get("key", "")).casefold().removeprefix(prefix) in keys
        ]
        if page is retained:
            valid = _retained_match(entry, row, keys, ref)
        elif related:
            valid = len(related) == 1 and related[0] is row
        else:
            # Search candidates have no XML keys. Check the work's identifying
            # fields at this position, never a title or DOI elsewhere on the page.
            title = row.get("article-title") or row.get("title") or ""
            if isinstance(title, list):
                title = title[0] if title else ""
            surname = next((text(n) for n in entry.iter() if name(n) == "surname"), "")
            author = row.get("author") or row.get("authors") or ""
            if isinstance(author, list):
                author = author[0] if author else ""
            if isinstance(author, dict):
                author = author.get("family") or author.get("name") or ""
            years = {str(row.get("year", ""))}
            years.update(
                str(d.get("value", ""))[:4] for d in row.get("publication_dates", ())
            )
            for field in ("published", "published-print", "published-online", "issued"):
                dates = (row.get(field) or {}).get("date-parts")
                if dates and dates[0]:
                    years.add(str(dates[0][0]))
            valid = bool(
                title
                and visible_key(title) == visible_key(ref.title)
                and surname
                and visible_key(surname) in visible_key(author)
                and ref.year
                and str(ref.year) in years
            )
        checks.check("G4", valid, "reference_target_mismatch", location, target)
    claimed = [
        (
            "subresources/" + r.get("source_name", ""),
            f"/{r.get('source_index')}/{r.get('source_field')}",
        )
        if "source_name" in r
        else ("subresources/reference_completion.json", f"/{i}/doi")
        for i, r in enumerate(retained)
    ]
    checks.check(
        "G4",
        sorted(locations) == sorted(claimed),
        "reference_target_mismatch",
        "subresources/reference_completion.json",
        "references",
    )
