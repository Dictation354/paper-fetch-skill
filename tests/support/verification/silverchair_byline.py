"""Attribute explicit contributor fields to their original card or article statement."""

from __future__ import annotations

import re
from collections import defaultdict
from copy import deepcopy
from urllib.parse import urljoin

from bs4 import Tag

from paper_fetch.models.schema import ArticleModel
from paper_fetch.models.segments import Paragraph

from .fidelity import Checks
from .inline_fidelity import check_content, model_events, source_events
from .publisher_attribution import verify_statement


def _article_statements(root: Tag):
    """Look up the paragraphs belonging to each native heading, before regrouping."""
    for panel in root.select(".widget-ArticleFulltext"):
        groups = defaultdict(list)
        for group in panel.select(".article-section-wrapper[data-section-parent-id]"):
            groups[group["data-section-parent-id"]].extend(
                group.find_all("p", recursive=False)
            )
        for h in panel.select("h2[id],h3[id]"):
            title = h.get_text(strip=True).lower()
            if title == "funding":
                role = "funding"
            elif title in {
                "author contributions",
                "authors' contributions",
                "authors’ roles",
            }:
                role = "contribution"
            else:
                continue
            paragraph = h.find_next_sibling()
            if paragraph and paragraph.css.match("p.chapter-para"):
                yield role, paragraph
            for p in groups[h["id"]]:
                yield role, p
    for p in root.select("#ContentTab .footnote[content-id] p.footnote-compatibility"):
        if re.search(
            r"(?:contributed equally to this work|equally contributed to this work|joint first authors)\.$",
            p.get_text(" ", strip=True),
            re.I,
        ):
            yield "contribution", p


def check_card_fields(
    checks: Checks,
    provider: str,
    root: Tag,
    paths: dict[int, str],
    article: ArticleModel,
    source_url: str,
) -> None:
    metadata = article.metadata

    def verify(ok, node, field):
        checks.check(
            "G4",
            ok,
            "attribution_mismatch",
            "primary" + paths[id(node)],
            "metadata." + field,
        )

    def links(node):
        return [urljoin(source_url, link["href"]) for link in node.select("a[href]")]

    cards = root.select(
        ".widget-ArticleTopInfo .wi-authors .al-author-info-wrap > .info-card-author"
    )
    names = [n for card in cards if (n := card.select_one(".info-card-name"))]
    metadata_units = defaultdict(list)
    if not names and provider == "rsc":
        names = root.select("head meta[name=citation_author][content]")
        for unit in root.select("head meta[name=citation_author_institution][content]"):
            owner = unit.find_previous_sibling(
                "meta", attrs={"name": "citation_author"}
            )
            if owner:
                metadata_units[id(owner)].append(unit)
    people = metadata.author_records
    keys = {a.author_id for a in people}
    verify(len(names) == len(people) == len(keys) and all(keys), root, "author_records")
    refs = defaultdict(list)
    credits = defaultdict(list)
    notes = defaultdict(list)
    full_names = defaultdict(list)
    shared = set()
    card_notes = defaultdict(list)
    addresses = iter(metadata.affiliations)
    remarks = iter(metadata.author_notes)
    contributions = iter(metadata.contributions)
    funding = iter(metadata.funding)

    def note(field, assigned, role, content=None):
        row = next(remarks, None)
        content = content or field
        text = content.get_text(" ", strip=True)
        recorded = row.source_text if row else ""
        if provider == "oxfordacademic" and content.select_one(
            "span.__cf_email__[data-cfemail]"
        ):
            # The visible label is stored in the front-matter paragraph.
            # Compare it in the publisher's original representation first.
            matches = [
                b
                for s in article.sections
                if s.kind == "front_matter"
                for b in s.segments
                if isinstance(b, Paragraph) and b.source.node_path == paths[id(field)]
            ]
            verify(len(matches) == 1, field, "author_notes")
            if len(matches) == 1:
                events = list(model_events(matches[0].content))
                check_content(
                    checks,
                    paths[id(field)],
                    "author_notes",
                    source_events(field, source_url),
                    events,
                    source_url=source_url,
                )
                text = " ".join(
                    v.strip() for k, v in events if k == "text" and v.strip()
                )
                # Inline prose normalizes non-breaking spaces, while the
                # source transcription retains them in the contact line.
                recorded = recorded.replace("\xa0", " ")
        verify(
            row is not None
            and row.source_selector == paths[id(field)]
            and row.author_ids == assigned
            and row.role == role
            and recorded == text
            and row.links == links(content),
            field,
            "author_notes",
        )
        if row:
            for who in assigned:
                notes[who].append(row.record_id)

    for i, (name, author) in enumerate(zip(names, people, strict=False)):
        card = name.find_parent(class_="info-card-author")
        printed = (
            name["content"]
            if name.name == "meta"
            else " ".join(
                s.strip()
                for s in name.strings
                if s.strip() and not s.find_parent(class_="info-card-footnote")
            )
        )
        verify(
            author.source_selector == paths[id(name)]
            and author.source_order == i
            and author.display_name == printed,
            name,
            "author_records",
        )
        full_names[printed].append(author.author_id)
        for event in name.select(".xref-author-notes[reveal-id]"):
            refs[event["reveal-id"]].append(author.author_id)
        addresses_here = []
        units = (
            card.select(".info-card-affilitation .aff")
            if card
            else metadata_units[id(name)]
        )
        for unit in units:
            address = next(addresses, None)
            verify(
                address is not None
                and address.source_selector == paths[id(unit)]
                and address.text
                == (
                    unit["content"]
                    if unit.name == "meta"
                    else unit.get_text(" ", strip=True)
                ),
                unit,
                "affiliations",
            )
            if address:
                addresses_here.append(address.affiliation_id)
        verify(
            author.affiliation_ids == addresses_here,
            name,
            "author_records.affiliation_ids",
        )
        if not card:
            verify(
                author.corresponding is None and not author.identifiers,
                name,
                "author_records",
            )
            continue
        if provider == "oxfordacademic":
            for entry in card.select(":scope > .info-card-note > p"):
                card_notes[entry.get_text(" ", strip=True)].append(author.author_id)
        dialog = card.find_parent(class_="al-author-name")
        contacts = card.select(".info-author-correspondence > [content-id]")
        for contact in contacts:
            note(contact, [author.author_id], "correspondence")
        verify(
            author.corresponding is (True if contacts else None),
            name,
            "author_records.corresponding",
        )
        identifiers = [
            urljoin(source_url, a["href"])
            for a in dialog.select(".info-card-location a[href],.al-orcid-id > a[href]")
        ]
        verify(
            author.identifiers == list(dict.fromkeys(identifiers)),
            name,
            "author_records.identifiers",
        )
        for role in card.select(".name-role-wrap > .info-card-role"):
            entry = next(contributions, None)
            verify(
                entry is not None
                and entry.source_selector == paths[id(role)]
                and entry.role == "role"
                and entry.author_ids == [author.author_id]
                and entry.source_text == role.get_text(" ", strip=True)
                and entry.links == links(role),
                role,
                "contributions",
            )
            if entry:
                credits[author.author_id].append(entry.record_id)

    def statement(node, assigned, content=None):
        record = next(contributions, None)
        jumps = 'a:is(.js-jumplink, .xref-sec.js-sec-jumplink)[href^="#"]'
        if provider == "aip" and node.select_one(jumps):
            headings = defaultdict(list)
            for heading in root.select(
                ".widget-ArticleFulltext :is(h3,h4,h5)[data-legacyid][id]"
            ):
                headings[heading["data-legacyid"]].append(heading["id"])
            content = deepcopy(content or node)
            for link in content.select(jumps):
                matches = headings[link["href"][1:]]
                if len(matches) == 1:
                    link["href"] = "#" + matches[0]
        verify_statement(
            checks,
            "equal_contribution" if assigned else "contribution",
            node,
            record,
            source_url=source_url,
            assigned=assigned,
            content=content,
        )
        if record:
            for who in assigned:
                credits[who].append(record.record_id)
                shared.add(who)

    for field in root.select(".widget-ArticleTopInfo .wi-footnotes .fn[id]"):
        if assigned := refs.get(field["id"]):
            paragraphs = field.find_all("p", recursive=False)
            payload = paragraphs[0] if len(paragraphs) == 1 else field
            brief = False
            if provider == "acs" and len(assigned) > 1:
                claim = " ".join(payload.get_text().split())
                initials, separator, end = claim.partition(" contributed equally.")
                brief = bool(
                    separator
                    and not end
                    and ", and " in initials
                    and all(
                        re.fullmatch(r"(?:[A-Z]\.)+", name)
                        for name in initials.replace(", and ", ", ").split(", ")
                    )
                )
            if (
                re.search(
                    r"contributed\s+equally to this (work|study)\.", field.get_text()
                )
                or brief
            ):
                statement(field, assigned, payload)
            else:
                note(field, assigned, "author_note", payload)

    for grant in root.select(".metadata-funding .award-group"):
        entry_grant = next(funding, None)
        verify(
            entry_grant is not None
            and entry_grant.source_selector == paths[id(grant)]
            and not entry_grant.recipient_ids,
            grant,
            "funding",
        )

    for role, p in _article_statements(root):
        if role == "funding":
            verify_statement(
                checks, role, p, next(funding, None), source_url=source_url
            )
            continue
        pair = re.fullmatch(
            r"(.+?) and (.+?)(?: authors)? contributed equally to this work\.",
            p.get_text(" ", strip=True),
        )
        owners = []
        if (
            pair
            and pair[1] != pair[2]
            and all(len(full_names.get(n, ())) == 1 for n in pair.groups())
        ):
            owners = [full_names[n][0] for n in pair.groups()]
        if not owners and p.css.match(".footnote-content > p.footnote-compatibility"):
            owners = card_notes.get(p.get_text(" ", strip=True), [])
        statement(p, owners)

    for author, name in zip(people, names, strict=False):
        verify(
            author.note_ids == notes[author.author_id]
            and author.contribution_ids == credits[author.author_id]
            and author.equal_contribution
            is (True if author.author_id in shared else None),
            name,
            "author_records",
        )
    for slots, field in (
        (addresses, "affiliations"),
        (remarks, "author_notes"),
        (funding, "funding"),
        (contributions, "contributions"),
    ):
        verify(next(slots, None) is None, root, field)
