"""MDPI author extraction helpers."""

from __future__ import annotations

from bs4 import BeautifulSoup, Tag

from ..extraction.html.parsing import choose_parser
from ..extraction.html.shared import source_selector
from ..utils import dedupe_authors, extend_unique
from ._html_authors import extract_meta_authors


def extract_authors(html_text: str) -> list[str]:
    authors = extract_meta_authors(
        html_text,
        keys={"citation_author", "dc.creator"},
    )
    if authors:
        return authors
    soup = BeautifulSoup(html_text, choose_parser())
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


def append_author_details(article: Tag, soup: BeautifulSoup, container: Tag) -> None:
    owners = container.select(".art-authors > .inlineblock")
    if not owners and (layout := container.find_parent(id="article-layout")):
        owners = layout.select("[data-testid=article-author] [itemprop=author]")
    for owner in owners:
        name = owner.select_one(":scope > .profile-card-drop, :scope > [itemprop=name]")
        marker = owner.find("sup", recursive=False)
        links = owner.select(
            ":scope > a[href^='https://orcid.org/'], :scope > a[href^='mailto:']"
        )
        if name is None or not (links or (marker and marker.get_text(strip=True))):
            continue
        # The author card can contain a second copy of the name and profile
        # buttons. The superscript and contact links belong to this byline.
        row = soup.new_tag(
            "p",
            attrs={
                "data-paper-fetch-source": source_selector(owner),
                "data-paper-fetch-section-kind": "front_matter",
            },
        )
        row.append(name.get_text(" ", strip=True))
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


__all__ = [
    "append_author_details",
    "extract_authors",
]
