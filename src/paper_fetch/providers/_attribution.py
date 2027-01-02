"""Bylines, original statements and their explicit article-local references."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import asdict
from urllib.parse import urljoin, urlsplit

from bs4 import Tag

from ..extraction.html.shared import source_selector
from ..models.attribution import (
    AffiliationRecord,
    AuthorNoteRecord,
    AuthorRecord,
    ContributionRecord,
    FundingRecord,
)


def declaration_role(paragraph: Tag) -> str | None:
    """Read the heading or declared type of an identified statement section."""
    heading = paragraph.find_previous_sibling(["h2", "h3", "h4"])
    kind = paragraph.parent.get("data-type") or (
        heading.get_text(strip=True).strip(":").casefold().replace(" ", "-")
        if heading
        else ""
    )
    if kind in {"author-contributions", "contributions"}:
        return "contribution"
    if kind == "funding":
        return "funding"
    return None


def cited_article_title(root):
    node = root.select_one('meta[name="citation_title" i][content]') or root.select_one(
        'meta[name="dc.title" i][content]'
    )
    return " ".join(node["content"].split()) if node else None


def published_title(root, heading, metadata, *, formatted=None):
    """Prefer the heading's confirmed punctuation or spacing and retain both sources."""
    alternative = (metadata or {}).get("title")
    if not heading or not alternative:
        return {}
    visible = " ".join(heading.get_text().split())
    if not visible or cited_article_title(root) != visible or visible == alternative:
        return {}
    # A resolver can insert whitespace outside emphasis, e.g. ( <i>name</i> ).
    # Recover those boundaries only when the heading and declaration agree.
    emphasis = r"</?(?:i|em|strong|b)>"
    spaced = (
        formatted
        and re.sub(emphasis, "", alternative, flags=re.I) != visible
        and re.sub(rf"\s*{emphasis}\s*", "", alternative, flags=re.I) == visible
    )
    # The resolver can place each script tag on its own line. Require the
    # complete formatted expression, including script attachment, to agree.
    scripts = (
        formatted
        and re.search(r"\n<(?:sub|sup)>", alternative)
        and re.sub(r"\s*(</?su[bp]>)\s*", r"\1", alternative) == formatted
    )
    if (
        not spaced
        and not scripts
        and visible.translate(str.maketrans("–‐’", "--'")) != alternative
    ):
        return {}
    selected = formatted or visible
    return {
        "title": selected,
        "field_conflicts": [
            *(metadata.get("field_conflicts") or []),
            {
                "field": "title",
                "selected": selected,
                "selected_source": source_selector(heading),
                "alternative": alternative,
                "alternative_source": "resolver.title",
                "reason": "heading_and_citation_agree",
            },
        ],
    }


def append_statement(
    role: str,
    node: Tag,
    *,
    source_url: str,
    contributions: list[ContributionRecord],
    funding: list[FundingRecord],
    owners: Iterable[AuthorRecord] = (),
    author_targets: Mapping[str, AuthorRecord] | None = None,
    content: Tag | None = None,
) -> None:
    """Keep article-level declarations even when they identify nobody by reference."""
    field = content or node
    key = source_selector(node)
    text = field.get_text(" ", strip=True)
    links = [urljoin(source_url, str(a["href"])) for a in field.select("a[href]")]
    people = {person.author_id: person for person in owners}
    if author_targets:
        for link in links:
            if person := author_targets.get(link):
                people[person.author_id] = person
    if role == "funding":
        agency = field.select_one('a[href*="10.13039/"]')
        agency_name = agency.get_text(" ", strip=True) if agency else None
        numbers = [
            n.get_text(" ", strip=True) for n in field.select("[property=awardNumber]")
        ]
        funding.append(
            FundingRecord(key, agency_name, numbers, list(people), text, key)
        )
    else:
        for person in people.values():
            person.contribution_ids.append(key)
        contributions.append(
            ContributionRecord(key, role, list(people), text, links, key)
        )


def linked_attribution(
    url: str,
    author_cards: Iterable[tuple[Tag, Tag, str, list[str]]],
    fields: Iterable[tuple[str, Tag, Tag]],
) -> dict:
    """Bind provider-selected people and fields by ancestry and explicit references."""
    authors: list[AuthorRecord] = []
    affiliations = []
    notes: list[AuthorNoteRecord] = []
    contributions: list[ContributionRecord] = []
    funding: list[FundingRecord] = []
    references = defaultdict(list)
    cards = {}
    author_targets = {}
    for card, header, display, targets in author_cards:
        if not display:
            continue
        author = AuthorRecord(
            f"author-{len(authors) + 1}",
            display,
            len(authors),
            identifiers=[
                a["href"]
                for a in header.select("a[href]")
                if urlsplit(a["href"]).hostname in {"orcid.org", "www.orcid.org"}
            ],
            source_selector=source_selector(card),
        )
        authors.append(author)
        cards[id(card)] = author
        for target in targets:
            references[urljoin(url, target)].append(author)
        for ref in card.select("sup a[href], a[role=doc-noteref][href]"):
            references[urljoin(url, ref["href"])].append(author)
        if card.get("id"):
            author_targets[urljoin(url, "#" + card["id"])] = author

    for role, source, field in fields:
        owners = {}
        for parent in source.parents:
            if owner := cards.get(id(parent)):
                owners[owner.author_id] = owner
                break
        targets = [
            urljoin(url, "#" + anchor["id"])
            for anchor in [source, *source.select("[id]")]
            if anchor.get("id")
        ]
        for target in targets:
            for owner in references.get(target, ()):
                owners[owner.author_id] = owner
        if role in {"funding", "contribution"}:
            append_statement(
                role,
                source,
                source_url=url,
                contributions=contributions,
                funding=funding,
                owners=owners.values(),
                author_targets=author_targets,
                content=field,
            )
            continue
        key = source_selector(source)
        text = field.get_text(" ", strip=True)
        if role == "affiliation":
            affiliations.append(AffiliationRecord(key, None, text, key))
            for owner in owners.values():
                owner.affiliation_ids.append(key)
        else:
            anchors = [field] if role == "contact" else field.select("a[href]")
            links = [urljoin(url, a["href"]) for a in anchors]
            equal = (
                role == "author_note"
                and len(owners) > 1
                and re.fullmatch(
                    r"These authors? contributed equally: .+|.+ contributed equally to this work\.",
                    text,
                )
            )
            for owner in owners.values():
                owner.note_ids.append(key)
                if role == "correspondence":
                    owner.corresponding = True
                if equal:
                    owner.equal_contribution = True
            notes.append(AuthorNoteRecord(key, role, list(owners), text, links, key))
    payload = byline_payload(authors, affiliations, notes, contributions, funding)
    if authors:
        payload["authors"] = [author.display_name for author in authors]
    return payload


def byline_payload(
    authors, affiliations, notes=(), contributions=(), funding=()
) -> dict:
    return {
        name: [asdict(item) for item in rows]
        for name, rows in (
            ("author_records", authors),
            ("affiliations", affiliations),
            ("author_notes", notes),
            ("contributions", contributions),
            ("funding", funding),
        )
        if rows
    }
