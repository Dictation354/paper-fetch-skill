"""AMS author extraction helpers."""

from __future__ import annotations

from copy import deepcopy
from functools import partial

from bs4 import NavigableString, Tag

from ..extraction.html.shared import short_text, source_selector
from ..extraction.markdown_render.sections import render_retained_text_from_html
from ..models.schema import Section
from ._html_authors import (
    ATYPON_AUTHOR_NOISE_TEXT,
    AuthorExtractionPipeline,
    AuthorStep,
    extract_meta_authors,
    extract_property_authors,
    extract_selector_authors,
)


def _extract_ams_property_authors(html_text: str) -> list[str]:
    return extract_property_authors(
        html_text,
        selectors="[property='author']",
        ignored_text=ATYPON_AUTHOR_NOISE_TEXT,
        reject_email=True,
    )


def _extract_ams_selector_authors(html_text: str) -> list[str]:
    return extract_selector_authors(
        html_text,
        selectors=(
            "[property='author'] [property='name']",
            ".article__authors a",
            ".authors a",
        ),
        ignored_text=ATYPON_AUTHOR_NOISE_TEXT,
        node_text=short_text,
        reject_email=True,
        reject_affiliation=True,
    )


_AUTHOR_PIPELINE = AuthorExtractionPipeline(
    AuthorStep(
        "meta",
        partial(extract_meta_authors, keys={"citation_author", "dc.creator"}),
    ),
    AuthorStep("property", _extract_ams_property_authors),
    AuthorStep("selector", _extract_ams_selector_authors),
)


def extract_authors(html_text: str) -> list[str]:
    return _AUTHOR_PIPELINE(html_text)


def affiliation_sections(soup: Tag, source_url: str) -> list[Section]:
    sections = []
    for card in soup.select(
        "#mainContent .type-index-card:has(h1) "
        ".component-content-contributors .contributor-details-pop-up"
    ):
        name = card.select_one(":scope > .contributor-details-pop-up-name")
        if name is None:
            continue
        fields = []
        for field in card.select(":scope > .contributor-details-pop-up-affiliation"):
            field = deepcopy(field)
            # AMS puts its search prompt and links inside the affiliation text.
            for link in field.select(
                ':scope > a[href^="https://journals.ametsoc.org/search?f_0=author"], '
                ':scope > a[href^="https://scholar.google.com/scholar?"], '
                ':scope > a[href^="https://pubmed.ncbi.nlm.nih.gov/?term="]'
            ):
                if link.get_text(strip=True) == "Current site":
                    br = link.find_previous_sibling()
                    prompt = br.previous_sibling if br and br.name == "br" else None
                    if isinstance(prompt, NavigableString) and prompt.strip() == (
                        f"Search for other papers by {name.get_text(strip=True)} in"
                    ):
                        prompt.extract()
                if link.get_text(strip=True) in {
                    "Current site",
                    "Google Scholar",
                    "PubMed",
                }:
                    link.decompose()
            text = render_retained_text_from_html(field, source_url=source_url)
            if text:
                fields.append(text)
        owner = card.find_parent(class_="contributor-details")
        if owner is not None:
            for link in owner.select(":scope > a.orcid[href]"):
                fields.append(
                    render_retained_text_from_html(link, source_url=source_url)
                )
        if fields:
            author = render_retained_text_from_html(name, source_url=source_url)
            sections.append(
                Section(
                    "",
                    2,
                    "front_matter",
                    f"**{author}** " + "\n\n".join(fields),
                    source_selector(card),
                )
            )
    return sections


__all__ = [
    "_AUTHOR_PIPELINE",
    "extract_authors",
]
