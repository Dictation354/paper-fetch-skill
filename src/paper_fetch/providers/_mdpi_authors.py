"""MDPI author extraction helpers."""

from __future__ import annotations

from bs4 import BeautifulSoup, Tag

from ..extraction.html.shared import source_selector
from ..models.attribution import (
    AffiliationRecord,
    AuthorNoteRecord,
    AuthorRecord,
    ContributionRecord,
    FundingRecord,
)
from ..utils import dedupe_authors, extend_unique
from ._attribution import append_statement, byline_payload
from ._html_authors import extract_meta_authors


def extract_authors(html_text: str, soup: BeautifulSoup) -> list[str]:
    authors = extract_meta_authors(
        html_text,
        keys={"citation_author", "dc.creator"},
    )
    if authors:
        return authors
    candidates: list[str] = []
    for selector in (
        ".art-authors .profile-card-drop",
        "[data-testid='article-author'] [itemprop='name']",
        "[itemprop='author'] > [itemprop='name']",
    ):
        for node in soup.select(selector):
            if isinstance(node, Tag):
                extend_unique(candidates, [node.get_text(" ", strip=True)])
    return dedupe_authors(candidates)


def append_author_details(
    article: Tag,
    soup: BeautifulSoup,
    container: Tag,
    panel: Tag | None,
    source_url: str,
) -> dict:
    owners = container.select(".art-authors > .inlineblock")
    if not owners and (layout := container.find_parent(id="article-layout")):
        owners = layout.select("[data-testid=article-author] [itemprop=author]")
    authors: list[AuthorRecord] = []
    contacts = []
    addresses: list[AffiliationRecord] = []
    labels: dict[str, list[AuthorRecord]] = {}
    for owner in owners:
        name = owner.select_one(":scope > .profile-card-drop, :scope > [itemprop=name]")
        if not name:
            continue
        marker = owner.find("sup", recursive=False)
        links = owner.select(
            ":scope > a[href^='https://orcid.org/'], :scope > a[href^='mailto:']"
        )
        key = source_selector(owner)
        person = AuthorRecord(
            f"author-{len(authors) + 1}",
            name.get_text(" ", strip=True),
            len(authors),
            source_selector=key,
        )
        authors.append(person)
        for value in marker.get_text(strip=True).split(",") if marker else []:
            if value.strip():
                labels.setdefault(value.strip(), []).append(person)
        for link in links:
            target = str(link["href"])
            if target.startswith("mailto:"):
                anchor = source_selector(link)
                person.note_ids.append(anchor)
                contacts.append(
                    AuthorNoteRecord(
                        anchor,
                        "contact",
                        [person.author_id],
                        target.removeprefix("mailto:"),
                        [target],
                        anchor,
                    )
                )
            else:
                person.identifiers.append(target)
        if not (links or (marker and marker.get_text(strip=True))):
            continue
        # The author card can contain a second copy of the name and profile
        # buttons. The superscript and contact links belong to this byline.
        row = soup.new_tag(
            "p",
            attrs={
                "data-paper-fetch-source": key,
                "data-paper-fetch-path": owner.get("data-paper-fetch-path", ""),
                "data-paper-fetch-section-kind": "front_matter",
            },
        )
        row.append(name.extract())
        if marker:
            row.append(marker.extract())
        for link in links:
            href = str(link["href"])
            link.string = (
                href.removeprefix("mailto:") if href.startswith("mailto:") else "ORCID"
            )
            row.append(" ")
            row.append(link.extract())
        article.append(row)
    if panel:
        rows = panel.select(
            ":scope > [data-testid=article-affiliation], :scope > .affiliation"
        )
        for row in rows:
            address = row.select_one(".m-rich-text, .affiliation-name")
            if not address:
                continue
            label = row.find("sup")
            value = label.get_text(strip=True) if label else ""
            text = address.get_text(" ", strip=True)
            selector = source_selector(row)
            people = labels.get(value, [])
            if not value and not labels and len(authors) == len(rows) == 1:
                people = authors
            if value == "*" and "correspondence" in text.casefold():
                contacts.append(
                    AuthorNoteRecord(
                        selector,
                        "correspondence",
                        [a.author_id for a in people],
                        text,
                        [a["href"] for a in address.select("a[href]")],
                        selector,
                    )
                )
                for author in people:
                    author.note_ids.append(selector)
                    author.corresponding = True
            else:
                identity = f"affiliation-{len(addresses) + 1}"
                addresses.append(
                    AffiliationRecord(identity, value or None, text, selector)
                )
                for author in people:
                    author.affiliation_ids.append(identity)
    contributions: list[ContributionRecord] = []
    funding: list[FundingRecord] = []
    for heading in container.select("section.html-notes > h2"):
        role = {"author contributions": "contribution", "funding": "funding"}.get(
            heading.get_text(" ", strip=True).casefold()
        )
        if role:
            for paragraph in heading.find_next_siblings(class_="html-p"):
                append_statement(
                    role,
                    paragraph,
                    source_url=source_url,
                    contributions=contributions,
                    funding=funding,
                )
    return byline_payload(authors, addresses, contacts, contributions, funding)


__all__ = [
    "append_author_details",
    "extract_authors",
]
