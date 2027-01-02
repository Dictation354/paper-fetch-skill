"""Read author-owned fields from the Silverchair article-header dialogs."""

from collections import defaultdict
from collections.abc import Callable, Iterable
from copy import deepcopy
from typing import Any
from urllib.parse import urljoin

from bs4 import NavigableString, Tag

from ..extraction.html.shared import source_selector
from ..extraction.rich_text import read_blocks, read_inline, source_ref
from ..models.attribution import (
    AffiliationRecord,
    AuthorNoteRecord,
    AuthorRecord,
    ContributionRecord,
    FundingRecord,
)
from ..models.schema import Section
from ..models.segments import Link, Paragraph, Segment, Text
from ._attribution import append_statement, byline_payload


def _statements(page: Tag):
    """Match wrapped declaration paragraphs to their heading by source ID."""
    labels = {
        "funding": "funding",
        "author contributions": "contribution",
        "authors' contributions": "contribution",
    }
    for panel in page.select(".widget-ArticleFulltext"):
        roles = {
            h["id"]: labels[title]
            for h in panel.select(
                ":is(h2,h3)[id]:is(.section-title,.backsection-title)"
            )
            if (title := h.get_text(" ", strip=True).casefold()) in labels
        }
        for p in panel.select(".article-section-wrapper[data-section-parent-id] > p"):
            if role := roles.get(p.parent["data-section-parent-id"]):
                yield role, p, []


def _equal_authors(paragraph: Tag, authors: list[AuthorRecord]) -> list[AuthorRecord]:
    # A stand-alone sentence can explicitly identify both people by full name.
    text = paragraph.get_text(" ", strip=True)
    suffix = " contributed equally to this work."
    if not text.casefold().endswith(suffix):
        return []
    names = text[: -len(suffix)].removesuffix(" authors").split(" and ")
    if len(names) != 2 or names[0] == names[1]:
        return []
    people = []
    for name in names:
        matches = [author for author in authors if author.display_name == name]
        if len(matches) != 1:
            return []
        people.append(matches[0])
    return people


def author_card_sections(
    page: Tag,
    source_url: str,
    *,
    statements: Callable[[Tag], Iterable[tuple[str, Tag, list[Tag]]]] = _statements,
    extra_equal_note: Callable[[str], bool] | None = None,
) -> tuple[list[Section], dict[str, Any]]:
    sections = []
    authors: list[AuthorRecord] = []
    affiliations = []
    notes = []
    contributions: list[ContributionRecord] = []
    funding: list[FundingRecord] = []
    for header in page.select(".widget-ArticleTopInfo"):
        correspondence: dict[str, set[str]] = defaultdict(set)
        cited: dict[str, list[AuthorRecord]] = defaultdict(list)
        for dialog in header.select(
            ".wi-authors .al-author-name > .al-author-info-wrap"
        ):
            card = dialog.select_one(":scope > .info-card-author")
            if card is None:
                continue
            name = card.select_one(":scope > .name-role-wrap > .info-card-name")
            if name is None:
                continue
            # The correspondence opener may be an empty button after a line of
            # indentation. Keep its target without appending whitespace to the name.
            marker = name.select_one(":scope > .info-card-footnote:last-child")
            if (
                marker is not None
                and not marker.get_text(strip=True)
                and not marker.select_one("img, svg, math")
                and isinstance(before := marker.previous_sibling, NavigableString)
            ):
                before.replace_with(str(before).rstrip())
            author_path = source_ref(name, "author").node_path
            plain = deepcopy(name)
            for marker in plain.select(".info-card-footnote"):
                marker.decompose()
            author = AuthorRecord(
                author_path,
                plain.get_text(" ", strip=True),
                len(authors),
                source_selector=author_path,
            )
            for link in name.select(".xref-author-notes[data-open]"):
                cited[link["data-open"]].append(author)
            authors.append(author)
            fields: list[Segment] = []
            for field in card.select(
                ":scope > .name-role-wrap > .info-card-role, "
                ":scope > .info-card-affilitation .aff, "
                ":scope > .info-author-correspondence > [content-id], "
                ":scope > .info-card-location"
            ):
                fragment = deepcopy(field)
                if field.css.match(".aff"):
                    for part in fragment.select("div"):
                        part.name = "span"
                        if isinstance(part.previous_sibling, Tag):
                            part.insert_before(" ")
                        if isinstance(part.next_sibling, Tag):
                            part.insert_after(" ")
                for icon in fragment.select(
                    'a[href^="https://orcid.org/"] > img.orchid-icon'
                ):
                    icon.decompose()
                path = source_ref(field, "author_field").node_path
                blocks = read_blocks(fragment, source_url=source_url)
                if not blocks:
                    continue
                fields.extend(blocks)
                text = field.get_text(" ", strip=True)
                links = [str(link["href"]) for link in field.select("a[href]")]
                if field.css.match(".aff"):
                    affiliations.append(AffiliationRecord(path, None, text, path))
                    author.affiliation_ids.append(path)
                elif field.has_attr("content-id"):
                    author.corresponding = True
                    correspondence[text].add(str(field["content-id"]))
                    notes.append(
                        AuthorNoteRecord(
                            path, "correspondence", [author_path], text, links, path
                        )
                    )
                    author.note_ids.append(path)
                elif field.css.match(".info-card-role"):
                    contributions.append(
                        ContributionRecord(
                            path, "role", [author_path], text, links, path
                        )
                    )
                    author.contribution_ids.append(path)
                elif field.css.match(".info-card-location"):
                    author.identifiers.extend(links)
            for link in dialog.parent.select(
                ":scope > .al-orcid-info-wrap .al-orcid-id > a[href]"
            ):
                destination = str(link["href"])
                if destination in author.identifiers:
                    continue
                author.identifiers.append(destination)
                ref = source_ref(link, "identifier")
                fields.append(
                    Paragraph(
                        ref,
                        (
                            Link(
                                ref,
                                destination,
                                (
                                    Text(
                                        ref,
                                        link.get_text(" ", strip=True) or destination,
                                    ),
                                ),
                            ),
                        ),
                    )
                )
            if fields:
                fields.insert(
                    0,
                    Paragraph(
                        source_ref(name, "author"),
                        read_inline(name, source_url=source_url),
                    ),
                )
                sections.append(
                    Section(
                        "",
                        2,
                        "front_matter",
                        segments=tuple(fields),
                        source_selector=source_selector(dialog),
                    )
                )
        for tag in header.select(".wi-footnotes .fn[content-id]"):
            owners = cited.get(tag["content-id"])
            if not owners:
                continue
            # The sibling fn-label can contain a return-to-author control.
            field = tag.select_one(":scope > p:only-of-type") or tag
            text = field.get_text(" ", strip=True)
            normalized = " ".join(text.split())
            if normalized.endswith(
                (
                    "contributed equally to this work.",
                    "contributed equally to this study.",
                )
            ) or (
                extra_equal_note and len(owners) > 1 and extra_equal_note(normalized)
            ):
                append_statement(
                    "equal_contribution",
                    tag,
                    source_url=source_url,
                    contributions=contributions,
                    funding=funding,
                    owners=owners,
                    content=field,
                )
                for author in owners:
                    author.equal_contribution = True
            else:
                key = source_ref(tag, "author_note").node_path
                links = [
                    urljoin(source_url, a["href"]) for a in field.select("a[href]")
                ]
                notes.append(
                    AuthorNoteRecord(
                        key,
                        "author_note",
                        [a.author_id for a in owners],
                        text,
                        links,
                        key,
                    )
                )
                for author in owners:
                    author.note_ids.append(key)
        for note in header.select(".wi-footnotes .article-footnote"):
            candidates = correspondence.get(note.get_text(" ", strip=True), set())
            ids = {
                str(n[attr])
                for n in [note, *note.select("[id], [content-id]")]
                for attr in ("id", "content-id")
                if n.get(attr)
            }
            if len(candidates) == 1 and (
                ids == candidates or (not ids and note.select_one('a[href^="mailto:"]'))
            ):
                note.decompose()
    for panel in page.select(".metadata-funding:has(.award-group)"):
        for grant in panel.select(".award-group"):
            path = source_ref(grant, "funding").node_path
            agency = grant.select_one(".funding-source")
            record = FundingRecord(
                path,
                agency.get_text(" ", strip=True) if agency else None,
                [n.get_text(" ", strip=True) for n in grant.select(".award-id")],
                [],
                grant.get_text(" ", strip=True),
                path,
            )
            funding.append(record)
        sections.append(
            Section(
                "",
                2,
                "front_matter",
                source_selector=source_selector(panel),
                segments=read_blocks(panel, source_url=source_url),
            )
        )
        panel.extract()
    for role, paragraph, names in statements(page):
        owners = []
        if names:
            paths = {source_ref(name, "author").node_path for name in names}
            owners = [author for author in authors if author.author_id in paths]
        elif role == "contribution":
            owners = _equal_authors(paragraph, authors)
        for author in owners:
            author.equal_contribution = True
        append_statement(
            "equal_contribution" if owners else role,
            paragraph,
            source_url=source_url,
            contributions=contributions,
            funding=funding,
            owners=owners,
        )
    return sections, byline_payload(
        authors, affiliations, notes, contributions, funding
    )
