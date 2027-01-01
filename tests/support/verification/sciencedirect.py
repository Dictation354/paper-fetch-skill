"""Direct checks on ScienceDirect fields and their Article API counterparts."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from copy import deepcopy
from urllib.parse import quote, urlsplit
from xml.etree.ElementTree import Element

from bs4 import Tag

from paper_fetch.models.segments import Link, ObjectEmbed, Paragraph, Text, walk_content

from .inline_fidelity import check_content, model_events, source_events
from .observations import name, text


def entry(node: Tag) -> bool:
    if "bib-reference" in node.get("class", ()):
        return bool(
            node.find_parent(id="bibliography")
            or node.find_parent(class_=["References", "references"])
        )
    return (
        node.name == "li"
        and "references" in node.parent.get("class", ())
        and node.find_parent(id="references") is not None
    )


def owner(node: Tag, classes: set[str], ids: set[str]) -> str | None:
    if not {"body", "abstracts", "references", "bibliography"}.intersection(ids):
        if (
            classes & {"related-content-area", "publication-details-area"}
            or "RA-ReadingAssistantPanel" in ids
        ):
            return "site_control"
        if node.name == "li" and "issue-navigation" in node.parent.get("class", ()):
            return "site_control"
        if node.name == "h1" and "content-title" in node.get("class", ()):
            return "article_title"
        if (
            node.name in {"h2", "h3", "h4"}
            and "section-title" in node.get("class", ())
            and node.parent.find(class_="keyword", recursive=False)
        ):
            return "keywords"
    if {"references", "bibliography"}.intersection(ids) or classes & {
        "References",
        "references",
    }:
        if entry(node) or any(entry(p) for p in node.parents if isinstance(p, Tag)):
            return "bibliography"
        if (
            node.name in {"h2", "h3", "h4", "h5", "h6"}
            and node.find_previous_sibling() is None
            and (
                node.parent.get("id") in {"references", "bibliography"}
                or set(node.parent.get("class", ()))
                & {
                    "bibliography",
                    "bibliography-sec",
                    "further-reading",
                    "further-reading-sec",
                }
            )
            and node.parent.select_one(
                "ol.references > li, ul.references > li, .bib-reference"
            )
        ):
            return "bibliography"
    return None


def check_entry(checks, resource, path, node, ref, target, targets):
    location = resource.resource_id + path
    # Aliases on the label link and its bibliographic text are scoped to one entry.
    keys = []
    if node.get("id"):
        keys.append(node["id"])
    keys.extend(el["id"] for el in node.find_all(class_="reference", id=True))
    for label in node.find_all(class_="label", recursive=False):
        keys.extend(a["id"][7:] for a in label.find_all("a", id=re.compile("^ref-id-")))
    anchors = [
        item
        for item in walk_content(ref.segments)
        if isinstance(item, Link) and item.source.role == "anchor"
    ]
    checks.check(
        "G4",
        len(anchors) == int(bool(keys))
        and (
            not keys
            or (
                anchors[0].target_ids == tuple(dict.fromkeys(keys))
                and anchors[0].destination == "#elsevier-" + quote(keys[0], safe="-_.:")
            )
        ),
        "reference_target_mismatch",
        location,
        target,
    )
    body = deepcopy(node)
    for widget in body.select(
        ":scope > .label, .ReferenceLinks,[data-aa-region=reference-links]"
    ):
        widget.decompose()
    for control in body.find_all("a", class_="link", href=True):
        if urlsplit(control["href"]).hostname in {
            "www.scopus.com",
            "scholar.google.com",
        }:
            control.decompose()
    # Adjacent field elements have visual block spacing. A printed paragraph
    # retains its own boundaries independently of the field layout.
    for field in body.find_all("div"):
        if field.find_previous_sibling():
            field.insert_before(" ")
    marker = node.find(class_="label", recursive=False)
    label = " ".join(marker.get_text(" ", strip=True).split()) if marker else ""
    printed = [
        item
        for item in walk_content(ref.segments)
        if isinstance(item, Text) and item.source.role == "reference_label"
    ]
    checks.check(
        "G4",
        label == (ref.label or "")
        and len(printed) == int(bool(label))
        and (
            not label
            or printed[0].value.strip() in {label, label + ".", "[" + label + "]"}
        ),
        "reference_target_mismatch",
        location,
        target,
    )
    for segment in ref.segments:
        checks.check(
            "G4",
            segment.source.node_path == path
            or segment.source.node_path.startswith(path + "/"),
            "reference_target_mismatch",
            location,
            target,
        )

    def events():
        for index, segment in enumerate(ref.segments):
            if isinstance(segment, Paragraph):
                if index:
                    yield "text", " "
                yield from model_events(
                    item
                    for item in segment.content
                    if item.source.role != "reference_label"
                )
            else:
                yield from model_events((segment,))

    check_content(
        checks,
        location,
        target,
        source_events(body, resource.url, targets=targets),
        events(),
        source_url=resource.url,
    )


def check_list_objects(
    checks,
    resource,
    location,
    target,
    node,
    addresses,
    registry,
    blocks,
    printed,
    targets,
    events,
):
    """Verify each in-list object use at the raw component, retaining intervening prose."""
    slots = {}
    uses = {}
    anchors = {}
    omit = [printed] if printed else []

    def component(owner_path, raw, role, expected):
        slots[id(raw)] = addresses[id(raw)]
        uses[owner_path, role, addresses[id(expected)]] = addresses[id(raw)]

    for owner in node.select(".list-content :is(figure,.tables)"):
        path = addresses[id(owner)]
        if key := owner.get("id"):
            anchors[path] = "#elsevier-" + quote(key, safe="-_.:")
        if owner.name == "figure":
            for image in owner.select(":scope > img, :scope > span > img"):
                component(path, image, "figure", image)
                controls = image.find_next_sibling()
                if controls and controls.name == "ol":
                    links = controls.select(
                        ":scope > li > a.download-link[download][href]"
                    )
                    if links and controls.get_text(strip=True) == "".join(
                        link.get_text(strip=True) for link in links
                    ):
                        omit.append(controls)
            for caption in owner.select(":scope > .captions, :scope > figcaption"):
                for field in caption.select("p") or [caption]:
                    component(path, field, "caption", field)
        else:
            for caption in owner.select(":scope > .captions"):
                component(path, caption, "caption", owner)
            for grid in owner.select(":scope > .groups > table"):
                component(path, grid, "table_body", grid)

    def anchor(block):
        if not isinstance(block, Paragraph) or len(block.content) != 1:
            return False
        link = block.content[0]
        return (
            isinstance(link, Link)
            and link.source.role == "anchor"
            and not link.children
            and link.destination == anchors.get(link.source.node_path)
        )

    before = tuple(
        source_events(
            node, resource.url, targets=targets, omit=tuple(omit), slots=slots
        )
    )
    after = []
    for kind, value in events(tuple(b for b in blocks if not anchor(b))):
        if isinstance(value, ObjectEmbed) and value.role in {
            "figure",
            "caption",
            "table_body",
        }:
            obj = registry.objects.get(value.object_id)
            if obj and obj.origins:
                key = (
                    obj.origins[0].source.node_path,
                    value.role,
                    value.source.node_path,
                )
                if key in uses:
                    after.append(("object_slot", uses[key]))
                    continue
            checks.issue("G4", "object_binding_unresolved", location, target)
        after.append((kind, value))

    boundaries = {"object_slot", "p", "/p"}
    checks.check(
        "G4",
        [e for e in before if e[0] in boundaries]
        == [e for e in after if e[0] in boundaries],
        "block_order_changed",
        location,
        target,
    )
    check_content(checks, location, target, before, after, source_url=resource.url)


def check_figure_labels(checks, nodes, resource, article):
    """An image alt is independent of the printed number in the paper."""
    registry = article.object_registry
    locations = {id(n): p for p, n in nodes.items()}
    captions = defaultdict(list)
    for section in article.sections:
        for index, item in enumerate(walk_content(section.segments)):
            if isinstance(item, ObjectEmbed) and item.role == "caption":
                captions[item.object_id].append(
                    (section.section_id, index, item.source)
                )
    for obj in registry.objects.values():
        if obj.kind != "figure" or not obj.origins:
            continue
        ref = obj.origins[0].source
        if ref.resource_id != resource.resource_id:
            continue
        figure = nodes.get(ref.node_path)
        if isinstance(figure, Element) and name(figure) == "figure":
            label = next((child for child in figure if name(child) == "label"), None)
            if label is None or not any(name(c) == "caption" for c in figure):
                continue
            # The XML has two distinct siblings. Check their adjacency as
            # well as the label's own physical position.
            records = captions[obj.object_id]
            valid = (
                len(records) == 2
                and records[0][0] == records[1][0]
                and records[1][1] == records[0][1] + 1
                and records[0][2].role == "figure_title"
                and records[0][2].node_path == locations[id(label)]
                and records[1][2].node_path == ref.node_path
                and records[1][2].role == "caption"
            )
        elif isinstance(figure, Tag):
            label = figure.select_one(".captions p > .label:first-child")
            if not label:
                continue
            records = captions[obj.object_id]
            valid = bool(
                records
                and records[0][2].role == "figure_caption"
                and records[0][2].ordinal == 0
                and records[0][2].node_path == locations[id(label.parent)]
            )
        else:
            continue
        checks.check(
            "G4",
            valid and " ".join(text(label).split()) == obj.label,
            "figure_label_mismatch",
            resource.resource_id + locations[id(label)],
            obj.object_id,
        )


def check_panel(checks, root, resource, article, nodes):
    """The embedded XOCS records belong to this panel only if both identifiers agree."""
    data = article.metadata
    for script in root.find_all(
        "script", string=re.compile(r"^\s*window\.__PRELOADED_STATE__\s*=")
    ):
        try:
            payload, _ = json.JSONDecoder().raw_decode(
                script.string.partition("=")[2].lstrip()
            )
        except ValueError:
            continue
        info = payload.get("article") if isinstance(payload, dict) else None
        if (
            not isinstance(info, dict)
            or not info.get("pii")
            or info["pii"] not in urlsplit(resource.url).path.split("/")
            or str(info.get("doi", "")).casefold() != (article.doi or "").casefold()
        ):
            continue
        groups = payload.get("authors")
        if not isinstance(groups, dict) or not isinstance(groups.get("content"), list):
            continue
        source = next(p for p, n in nodes.items() if n is script) + "#/authors/content"
        records = [
            (f"{source}/{g}/$$/{n}", entry)
            for g, group in enumerate(groups["content"])
            if isinstance(group, dict) and group.get("#name") == "author-group"
            for n, entry in enumerate(group.get("$$", []))
            if isinstance(entry, dict)
        ]

        def verify(ok, path, field):
            checks.check("G2", bool(ok), "attribution_mismatch", path, field)

        def content(item):
            return item.get("_", "") + "".join(
                content(child) for child in item.get("$$", ())
            )

        def value(item, key):
            return " ".join(
                "".join(
                    content(child)
                    for child in item.get("$$", ())
                    if child.get("#name") == key
                ).split()
            )

        byline = {a.source_selector: a for a in data.author_records}
        details = {a.source_selector: a for a in data.affiliations}
        notes = {a.source_selector: a for a in data.author_notes}
        contributions = {a.source_selector: a for a in data.contributions}
        origins = {
            s.source_selector: s for s in article.sections if s.kind == "front_matter"
        }
        targets = {
            entry.get("$", {}).get("id"): entry["#name"]
            for path, entry in records
            if entry.get("#name") in {"affiliation", "footnote", "correspondence"}
        }
        authors = [path for path, item in records if item.get("#name") == "author"]
        verify(
            authors == [a.source_selector for a in data.author_records],
            source,
            "author_records",
        )
        for path, item in records:
            kind = item.get("#name")
            attrs = item.get("$", {})
            key = attrs.get("id")
            if kind == "author":
                person = byline.get(path)
                name = " ".join(
                    filter(
                        None,
                        (value(item, n) for n in ("given-name", "surname", "suffix")),
                    )
                )
                verify(
                    person and (person.author_id, person.display_name) == (key, name),
                    path,
                    "author_records",
                )
                if not person:
                    continue
                if identifier := attrs.get("orcid"):
                    section = origins.get(path)
                    verify(
                        identifier in person.identifiers
                        and section
                        and any(
                            isinstance(link, Link)
                            and link.destination == "https://orcid.org/" + identifier
                            for link in walk_content(section.segments)
                        ),
                        path,
                        "author_records.identifiers",
                    )
                references = set()
                roles = []
                for n, field in enumerate(item.get("$$", ())):
                    origin = f"{path}/$$/{n}"
                    if field.get("#name") == "cross-ref":
                        references.update(field.get("$", {}).get("refid", "").split())
                    if field.get("#name") == "contributor-role":
                        role = contributions.get(origin)
                        url = field.get("$", {}).get("role")
                        verify(
                            role
                            and role.author_ids == [key]
                            and role.source_text == content(field)
                            and (not url or url in role.links),
                            origin,
                            "contributions",
                        )
                        if role:
                            roles.append(role.record_id)
                verify(
                    person.contribution_ids == roles,
                    path,
                    "author_records.contribution_ids",
                )
                verify(
                    set(person.affiliation_ids)
                    == {k for k in references if targets.get(k) == "affiliation"}
                    and set(person.note_ids)
                    == {
                        k
                        for k in references
                        if targets.get(k) in {"correspondence", "footnote"}
                    },
                    path,
                    "author_records.cross-ref",
                )
            elif kind == "affiliation":
                affiliation = details.get(path)
                verify(
                    affiliation
                    and affiliation.affiliation_id == key
                    and affiliation.text == value(item, "textfn")
                    and (affiliation.source_label or "") == value(item, "label"),
                    path,
                    "affiliations",
                )
            elif kind in {"correspondence", "footnote"}:
                note = notes.get(path)
                verify(
                    note
                    and note.record_id == key
                    and note.role == kind
                    and note.author_ids
                    == [a.author_id for a in data.author_records if key in a.note_ids]
                    and note.source_text
                    == value(item, "text" if kind == "correspondence" else "note-para"),
                    path,
                    "author_notes",
                )
        return
