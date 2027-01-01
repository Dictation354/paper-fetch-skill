"""Read publisher bylines and explicit contributor and grant statements."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from urllib.parse import urljoin, urlsplit

from bs4 import Tag

from paper_fetch.models.attribution import ContributionRecord, FundingRecord
from paper_fetch.models.schema import Metadata, Section
from paper_fetch.models.segments import Paragraph
from paper_fetch.workflow.acceptance.source_coverage import public_field

from .fidelity import Checks
from .inline_fidelity import check_content, model_events, source_events
from .source_coverage import source_selector


def verify_statement(
    checks: Checks,
    role: str,
    node: Tag,
    record: ContributionRecord | FundingRecord | None,
    *,
    source_url: str,
    assigned: Iterable[str] = (),
    content: Tag | None = None,
) -> None:
    field = content or node
    anchors = field.find_all("a", href=True)
    if role == "funding":
        expected: str | None
        if field.name == "li" and field.find_parent(id="pane-pcw-details"):
            expected = field.get_text(" ", strip=True).partition(". Grant Number")[0]
            numbers = [
                span.get_text().strip(" ,")
                for span in field.find_all(
                    "span", class_="fundingNumber", recursive=False
                )
            ]
        else:
            agencies = [a for a in anchors if "10.13039/" in str(a["href"])]
            expected = agencies[0].get_text(" ", strip=True) if agencies else None
            numbers = [
                a.get_text(" ", strip=True)
                for a in field.find_all(property="awardNumber")
            ]
        ok = (
            isinstance(record, FundingRecord)
            and record.agency == (public_field(expected) if expected else expected)
            and record.award_numbers == [public_field(n) for n in numbers]
            and Counter(record.recipient_ids) == Counter(assigned)
        )
    else:
        ok = (
            isinstance(record, ContributionRecord)
            and record.role == role
            and record.links
            == [public_field(urljoin(source_url, str(a["href"]))) for a in anchors]
            and Counter(record.author_ids) == Counter(assigned)
        )
    _verify(
        checks,
        ok
        and record is not None
        and record.source_text == public_field(field.get_text(" ", strip=True))
        and record.source_selector == source_selector(node),
        node,
        "funding" if role == "funding" else "contributions",
    )


def _verify(checks: Checks, ok: bool, source: Tag, field: str) -> None:
    checks.check(
        "G4",
        ok,
        "attribution_mismatch",
        "primary:" + source_selector(source),
        "metadata." + field,
    )


def _iop(
    checks: Checks,
    root: Tag,
    metadata: Metadata,
    sections: Sequence[Section],
) -> list[Tag]:
    contributions = iter(metadata.contributions)
    funding = iter(metadata.funding)
    for panel in root.select(
        ".wd-jnl-art-full-text > .article-text[data-mobile-collapse]"
    ):
        title = panel.find_previous_sibling()
        if not title or not title.css.match("h2.header-anchor"):
            continue
        if not title.find_previous_sibling(
            "h2", id=re.compile(r"^Acknowledge?ments?$")
        ):
            continue
        label = title.get_text(strip=True).lower()
        if label not in {
            "contributions",
            "author contributions",
            "author contributions statement",
            "funding",
        }:
            continue
        for paragraph in panel.find_all("p", recursive=False):
            role = "funding" if label == "funding" else "contribution"
            record = (
                next(funding, None) if role == "funding" else next(contributions, None)
            )
            verify_statement(
                checks,
                role,
                paragraph,
                record,
                source_url=metadata.landing_page_url or "",
            )
    _verify(checks, next(contributions, None) is None, root, "contributions")
    _verify(checks, next(funding, None) is None, root, "funding")
    panels = root.select(
        "#page-content .article-head :is(#nav-dropdown-authors dl, [data-toolbar-container=authors])"
    )
    if not panels:
        return []
    directory = root.select_one("#nav-dropdown-authors dl") or panels[0]

    # A mobile panel is redundant only if it exposes the same fields and targets.
    def fields(node):
        return [
            (
                entry.name,
                entry.get_text(" ", strip=True),
                [a["href"] for a in entry.select("a[href]")],
            )
            for entry in node.select("dt,dd > .author-list__heading,dd p")
        ]

    for panel in panels:
        if panel is not directory:
            _verify(checks, fields(panel) == fields(directory), panel, "author_records")
    cards = directory.select("dt.author-list__name")
    addresses = {a.source_selector: a for a in metadata.affiliations}
    notes = {n.source_selector: n for n in metadata.author_notes}
    base = metadata.landing_page_url or ""
    for name, author in zip(cards, metadata.author_records, strict=False):
        details = name.find_next_sibling("dd")
        if not details:
            _verify(checks, False, name, "author_records")
            continue
        _verify(
            checks,
            author.identifiers
            == [
                public_field(a["href"])
                for a in details.select(":scope > p > a[href]")
                if urlsplit(a["href"]).hostname in {"orcid.org", "www.orcid.org"}
            ],
            name,
            "author_records.identifiers",
        )
        units = []
        remarks = []
        corresponding = None
        for paragraph in details.select(":scope > div > p"):
            where = source_selector(paragraph)
            value = public_field(paragraph.get_text(" ", strip=True))
            heading = paragraph.parent.find_previous_sibling()
            label = heading.get_text(strip=True).lower() if heading else ""
            if label in {"affiliations", "author notes"} and value.lstrip("* ") in {
                "Author to whom any correspondence should be addressed.",
                "Authors to whom any correspondence should be addressed.",
            }:
                corresponding = True
                role = "correspondence"
            elif label == "affiliations":
                unit = addresses.get(where)
                _verify(
                    checks,
                    unit is not None
                    and unit.text == value
                    and unit.source_label is None,
                    paragraph,
                    "affiliations",
                )
                if unit:
                    units.append(unit.affiliation_id)
                continue
            elif label == "email":
                role = "contact"
            else:
                role = "author_note"
                retained = [s for s in sections if s.source_selector == where]
                blocks = retained[0].segments if len(retained) == 1 else ()
                if len(blocks) == 1 and isinstance(blocks[0], Paragraph):
                    check_content(
                        checks,
                        where,
                        "front_matter",
                        source_events(paragraph, base),
                        model_events(blocks[0].content),
                        source_url=base,
                    )
                else:
                    checks.issue("G2", "block_missing", where, "front_matter")
            note = notes.get(where)
            _verify(
                checks,
                note is not None
                and note.source_text == value
                and note.author_ids == [author.author_id]
                and note.role == role
                and note.links
                == [
                    public_field(urljoin(base, a["href"]))
                    for a in paragraph.select("a[href]")
                ],
                paragraph,
                "author_notes",
            )
            if note:
                remarks.append(note.record_id)
        _verify(
            checks,
            author.affiliation_ids == units
            and author.note_ids == remarks
            and author.corresponding is corresponding
            and not author.contribution_ids
            and author.equal_contribution is None,
            name,
            "author_records",
        )
    _verify(
        checks,
        [a.affiliation_id for a in metadata.affiliations]
        == [key for row in metadata.author_records for key in row.affiliation_ids],
        directory,
        "affiliations",
    )
    _verify(
        checks,
        [n.record_id for n in metadata.author_notes]
        == [key for row in metadata.author_records for key in row.note_ids],
        directory,
        "author_notes",
    )
    return cards


def _annual(checks: Checks, root: Tag, metadata: Metadata) -> list[Tag]:
    names = root.select("li.item-meta-data__author a.nonDisambigAuthorLink")
    if not names:
        return []
    institutions = root.select("li.item-meta-data__author-affiliations .affiliations")
    _verify(
        checks,
        len(institutions) == len(metadata.affiliations),
        names[0],
        "affiliations",
    )
    for source, institution in zip(institutions, metadata.affiliations, strict=False):
        _verify(
            checks,
            institution.text == public_field(source.get_text(" ", strip=True))
            and institution.source_selector == source_selector(source)
            and institution.source_label
            == (source.sup.get_text(strip=True) if source.sup else None),
            source,
            "affiliations",
        )
    # The institutions following the citation names disambiguate the sole
    # unnumbered unit. Do not infer a contact from emails in an institution.
    citations = root.select("meta[name=citation_author]")
    by_id = {a.affiliation_id: a for a in metadata.affiliations}
    header = root.select_one(".article-title-and-authors .flat.authors")
    lineup = header.get_text().split(";") if header else []
    selected = []
    for position, (name, author) in enumerate(
        zip(names, metadata.author_records, strict=False)
    ):
        marker = name.find_next_sibling()
        labels = (
            re.split(r"\s*,\s*", marker.get_text(strip=True))
            if marker and marker.name == "sup"
            else []
        )
        if "*" in labels:
            selected.append(author.author_id)
            labels.remove("*")
        elif position < len(lineup) and lineup[position].strip().endswith("*"):
            _verify(
                checks,
                public_field(lineup[position].strip()).startswith(author.display_name),
                name,
                "contributions",
            )
            selected.append(author.author_id)

        # The printed list gives the order. Adjacent citation metadata can
        # enumerate the same institutions in reverse order.
        units = [by_id.get(key) for key in author.affiliation_ids]
        _verify(
            checks,
            len(units) == len(labels)
            and all(
                unit
                and (
                    unit.source_label == label
                    or (
                        label == "1"
                        and len(institutions) == 1
                        and unit.source_label is None
                    )
                )
                for unit, label in zip(units, labels, strict=False)
            ),
            name,
            "author_records.affiliation_ids",
        )
        cited = citations[position] if position < len(citations) else None
        paired = cited.find_next_sibling() if cited else None
        if cited and paired and paired.get("name") == "citation_author_institution":
            expected = []
            item = paired
            while item and item.get("name") == "citation_author_institution":
                expected.append("".join(public_field(item["content"]).split()))
                item = item.find_next_sibling()
            _verify(
                checks,
                public_field(cited.get("content", "")) == author.display_name
                and Counter("".join(unit.text.split()) for unit in units if unit)
                == Counter(expected),
                paired,
                "author_records.affiliation_ids",
            )
        _verify(
            checks,
            not author.note_ids
            and not author.identifiers
            and author.corresponding is None,
            name,
            "author_records",
        )
    page = root.select_one('meta[property="og:url"][content]')
    source_url = page["content"] if page else metadata.landing_page_url or ""
    declarations = iter(metadata.contributions)
    equal_ids = []
    for note in root.select(".article-title-and-authors .author-footnote > p"):
        if note.get_text(" ", strip=True).partition("* ")[2].rstrip(".") not in {
            "These authors contributed equally to this work",
            "These authors contributed equally to this article",
        }:
            continue
        row = next(declarations, None)
        verify_statement(
            checks,
            "equal_contribution",
            note,
            row,
            source_url=source_url,
            assigned=selected,
        )
        _verify(checks, row and row.author_ids == selected, note, "contributions")
        if row:
            equal_ids.append(row.record_id)
    for section in root.select("#article-level-0-back > .articleSection"):
        title = section.select_one(".sectionDivider > .title")
        if title and title.get_text(strip=True).lower() == "author contributions":
            for p in section.select(":scope > p"):
                verify_statement(
                    checks,
                    "contribution",
                    p,
                    next(declarations, None),
                    source_url=source_url,
                )
    _verify(
        checks,
        next(declarations, None) is None and not metadata.author_notes,
        names[0],
        "contributions",
    )
    for name, author in zip(names, metadata.author_records, strict=False):
        linked = bool(equal_ids) and author.author_id in selected
        _verify(
            checks,
            author.equal_contribution is (True if linked else None)
            and author.contribution_ids == (equal_ids if linked else []),
            name,
            "author_records.contribution_ids",
        )
    return names


def check_publisher_attribution(
    checks: Checks,
    root: Tag,
    provider: str,
    metadata: Metadata,
    sections: Sequence[Section],
) -> list[str]:
    names = (
        _iop(checks, root, metadata, sections)
        if provider == "iop"
        else _annual(checks, root, metadata)
    )
    records = metadata.author_records
    for keys, field in (
        ([a.author_id for a in records], "author_records"),
        ([a.affiliation_id for a in metadata.affiliations], "affiliations"),
        ([n.record_id for n in metadata.author_notes], "author_notes"),
        ([c.record_id for c in metadata.contributions], "contributions"),
    ):
        _verify(checks, all(keys) and len(set(keys)) == len(keys), root, field)
    _verify(checks, len(records) == len(names), root, "author_records")
    for index, (name, author) in enumerate(zip(names, records, strict=False)):
        _verify(
            checks,
            author.source_order == index
            and author.source_selector == source_selector(name)
            and author.display_name == public_field(name.get_text(" ", strip=True)),
            name,
            f"author_records[{index}]",
        )
    return [n.get_text(" ", strip=True) for n in names]
