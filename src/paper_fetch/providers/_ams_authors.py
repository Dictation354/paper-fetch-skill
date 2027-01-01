"""AMS author extraction helpers."""

from __future__ import annotations

from copy import deepcopy
from functools import partial

from bs4 import NavigableString, Tag

from ..extraction.html.shared import short_text, source_selector
from ..extraction.rich_text import read_blocks, read_inline, source_ref
from ..models.attribution import AffiliationRecord, AuthorNoteRecord, AuthorRecord
from ..models.schema import Section
from ..models.segments import Paragraph, Segment, Styled
from ._attribution import byline_payload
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


def _contact_notes(scope: Tag, authors: list[AuthorRecord]) -> list[AuthorNoteRecord]:
    notes = []
    for note in scope.select("contributor-notes corresp"):
        key = source_selector(note)
        # The abstract panel repeats the correspondence ID from the full text.
        if note.get("id") and "container-fulltext-display" in scope.get("class", []):
            key = f".container-fulltext-display {key}"
        owners = []
        for email in note.select('a[href^="mailto:"]'):
            label = email.previous_sibling
            if not isinstance(label, NavigableString):
                continue
            name = " ".join(label.split()).strip(":;, ")
            matches = [a for a in authors if a.display_name == name]
            if len(matches) == 1 and matches[0].author_id not in owners:
                owner = matches[0]
                owner.corresponding = True
                owner.note_ids.append(key)
                owners.append(owner.author_id)
        notes.append(
            AuthorNoteRecord(
                key,
                "correspondence",
                owners,
                note.get_text(" ", strip=True),
                [str(a["href"]) for a in note.select("a[href]")],
                key,
            )
        )
    return notes


def affiliation_sections(
    soup: Tag, scope: Tag, source_url: str
) -> tuple[list[Section], dict]:
    sections = []
    authors: list[AuthorRecord] = []
    addresses: list[AffiliationRecord] = []
    for card in soup.select(
        "#mainContent .type-index-card:has(h1) "
        ".component-content-contributors .contributor-details-pop-up"
    ):
        name = card.select_one(":scope > .contributor-details-pop-up-name")
        if name is None:
            continue
        person = AuthorRecord(
            f"author-{len(authors) + 1}",
            name.get_text(" ", strip=True),
            len(authors),
            source_selector=source_selector(card),
        )
        authors.append(person)
        fields: list[Segment] = []
        for field in card.select(":scope > .contributor-details-pop-up-affiliation"):
            selector = source_selector(field)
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
                        for separator in list(link.previous_siblings):
                            if isinstance(separator, Tag) and separator.name == "br":
                                separator.extract()
                            elif str(separator).strip():
                                break
                if link.get_text(strip=True) in {
                    "Current site",
                    "Google Scholar",
                    "PubMed",
                }:
                    if (separator := link.next_sibling) and getattr(
                        separator, "name", None
                    ) == "br":
                        separator.extract()
                    link.decompose()
            # Each physical line is a separate address. A leading superscript
            # labels only that line, including when another follows in the card.
            label = None
            line: list[str] = []
            for part in [*field.children, None]:
                if part is None or isinstance(part, Tag) and part.name == "br":
                    if address := "".join(line).strip():
                        identity = f"affiliation-{len(addresses) + 1}"
                        addresses.append(
                            AffiliationRecord(identity, label, address, selector)
                        )
                        person.affiliation_ids.append(identity)
                    label = None
                    line.clear()
                elif (
                    isinstance(part, Tag)
                    and part.name == "sup"
                    and not "".join(line).strip()
                ):
                    label = part.get_text(strip=True)
                else:
                    line.append(part.get_text() if isinstance(part, Tag) else str(part))
            fields.extend(
                read_blocks(
                    field, source_ref(field, "affiliation"), source_url=source_url
                )
            )
        owner = card.find_parent(class_="contributor-details")
        if owner is not None:
            for link in owner.select(":scope > a.orcid[href]"):
                person.identifiers.append(str(link["href"]))
                ref = source_ref(link, "orcid")
                if content := read_inline(link, ref, source_url=source_url):
                    fields.append(Paragraph(ref, content))
        if fields:
            source = source_ref(name, "author")
            author = Styled(
                source, "strong", read_inline(name, source, source_url=source_url)
            )
            sections.append(
                Section(
                    "",
                    2,
                    "front_matter",
                    None,
                    source_selector(card),
                    segments=(Paragraph(source, (author,)), *fields),
                )
            )
    return sections, byline_payload(authors, addresses, _contact_notes(scope, authors))


__all__ = [
    "_AUTHOR_PIPELINE",
    "extract_authors",
]
