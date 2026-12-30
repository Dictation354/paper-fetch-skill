"""Publisher bylines, card-scoped addresses and referenced notes."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict
from typing import Any
from urllib.parse import urljoin

from ..extraction.html.shared import source_selector
from ..models.attribution import (
    AffiliationRecord,
    AuthorNoteRecord,
    AuthorRecord,
    ContributionRecord,
    FundingRecord,
)


def html_attribution(article, url):
    authors: list[AuthorRecord] = []
    affiliations = []
    notes: list[AuthorNoteRecord] = []
    contributions: list[AuthorNoteRecord] = []
    funding = []
    targets = defaultdict(list)
    card_owners = {}
    author_targets = {}
    for card in article.select(
        ".c-article-header [data-test=authors-list] > li:has(> [data-test=author-name]), #tab-contributors .core-authors [property=author]"
    ):
        name = card.select_one(":scope > [data-test=author-name]")
        display = (
            name.get_text(" ", strip=True)
            if name
            else " ".join(
                n.get_text(strip=True)
                for n in card.select(
                    ":scope > .heading [property=givenName],:scope > .heading [property=familyName]"
                )
            )
        )
        if not display:
            continue
        author = AuthorRecord(
            f"author-{len(authors) + 1}",
            display,
            len(authors),
            source_selector=source_selector(card),
        )
        authors.append(author)
        card_owners[id(card)] = author
        if card.get("id"):
            author_targets["#" + card["id"]] = author.author_id
        if name and name.get("data-corresp-id"):
            targets[urljoin(url, "#corresp-" + name["data-corresp-id"])].append(author)

        author.identifiers = [
            a["href"]
            for a in card.select("a.js-orcid[href], .heading a.orcid-id[href]")
        ]
        for ref in card.select("sup a[href], .heading a[role=doc-noteref][href]"):
            targets[urljoin(url, ref["href"])].append(author)
        addresses = card.select(".content > .affiliations")
        for address in [
            node
            for block in addresses
            for node in (block.select(":scope > [property=affiliation]") or [block])
        ]:
            key = source_selector(address)
            affiliations.append(
                AffiliationRecord(key, None, address.get_text(" ", strip=True), key)
            )
            author.affiliation_ids.append(key)
    for item in article.select(".c-article-author-affiliation__list > li"):
        address = item.select_one(".c-article-author-affiliation__address")
        if not address:
            continue
        key = source_selector(item)
        affiliations.append(
            AffiliationRecord(key, None, address.get_text(" ", strip=True), key)
        )
        for owner in targets[urljoin(url, key)]:
            owner.affiliation_ids.append(key)
    for item in article.select(
        "#tab-contributors .core-authors-notes [role=paragraph], "
        "#tab-contributors .core-authors .author-notes > [role=paragraph], "
        "#author-information-content #corresponding-author-list, "
        "#author-information-content #contributions + p, "
        "#author-information [data-test=author-contribution], "
        "#acknowledgments > section[data-type=author-contributions] > [role=paragraph], "
        '#acknowledgments > [data-paper-fetch-statement="author contributions"], '
        "#acknowledgments > section > h3 + [role=paragraph]"
    ):
        key = source_selector(item)
        owners = targets[urljoin(url, key)].copy()
        card = item.find_parent(attrs={"property": "author"})
        role = "contribution"
        if card is not None and id(card) in card_owners:
            owners = [card_owners[id(card)]]
            role = "author_note"
        elif item.find_parent(class_="core-authors-notes"):
            role = "author_note"
        elif item.get("id") == "corresponding-author-list":
            role = "correspondence"
            for ref in item.select("a[id]"):
                owners.extend(targets[urljoin(url, "#" + ref["id"])])
        elif (
            item.parent.name == "section"
            and not item.has_attr("data-paper-fetch-statement")
            and item.parent.get("data-type") != "author-contributions"
        ):
            heading = item.find_previous_sibling("h3")
            if (
                not heading
                or heading.get_text(strip=True).strip(":").casefold()
                != "author contributions"
            ):
                continue
        is_note = role != "contribution"
        linked = {a.author_id: a for a in owners}
        for owner in linked.values():
            (owner.note_ids if is_note else owner.contribution_ids).append(key)
        cls = AuthorNoteRecord if is_note else ContributionRecord
        (notes if is_note else contributions).append(
            cls(
                key,
                role,
                list(linked),
                item.get_text(" ", strip=True),
                [urljoin(url, a["href"]) for a in item.select("a[href]")],
                key,
            )
        )
    for row in article.select(
        ".core-funding > [role=paragraph], section[data-title=Funding] p, "
        "#acknowledgments > [data-paper-fetch-statement=funding], "
        "#acknowledgments > section[data-type=funding] > [role=paragraph]"
    ):
        agency = row.select_one('a[href*="10.13039/"]')
        key = source_selector(row)
        recipients = [
            author_targets[ref["href"]]
            for ref in row.select('a[href^="#"]')
            if ref["href"] in author_targets
        ]
        funding.append(
            FundingRecord(
                key,
                agency.get_text(" ", strip=True) if agency else None,
                [],
                list(dict.fromkeys(recipients)),
                row.get_text(" ", strip=True),
                key,
            )
        )
    records: dict[str, Any] = dict(
        author_records=authors,
        affiliations=affiliations,
        author_notes=notes,
        contributions=contributions,
        funding=funding,
    )
    return {k: [asdict(item) for item in rows] for k, rows in records.items() if rows}
