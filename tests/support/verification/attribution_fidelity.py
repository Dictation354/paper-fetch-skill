"""Check byline records and both ends of each explicit HTML attribution edge."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Sequence
from contextlib import suppress
from copy import copy
from urllib.parse import urljoin, urlsplit

from bs4 import Tag

from paper_fetch.models.attribution import ContributionRecord, FundingRecord
from paper_fetch.models.schema import Metadata, Section
from paper_fetch.models.segments import Paragraph, Styled, Text, walk_content
from paper_fetch.workflow.acceptance.source_coverage import public_field

from .fidelity import Checks
from .observations import Node
from .publisher_attribution import check_publisher_attribution, verify_statement
from .source_coverage import source_selector


def check_author_names(
    checks: Checks, citation: list[str], displayed: list[str]
) -> None:
    """A bibliography may write Family, Given where a byline writes Given Family."""

    def name(value: str) -> str:
        return " ".join(value.split()).casefold()

    checks.check(
        "G2",
        len(citation) == len(displayed),
        "metadata_mismatch",
        "primary:authors",
        "metadata.authors",
    )
    for index, (expected, actual) in enumerate(zip(citation, displayed, strict=False)):
        expected = public_field(expected)
        allowed = {name(expected)}
        if expected.count(",") == 1:
            family, given = expected.split(",")
            if family.strip() and given.strip():
                allowed.add(name(given + " " + family))
        checks.check(
            "G2",
            name(actual) in allowed,
            "metadata_mismatch",
            f"primary:authors[{index}]",
            f"metadata.authors[{index}]",
        )


def _statement(row: Tag) -> str:
    """Read original section labels, including Science inline heading paragraphs."""
    section = row.parent
    if not section:
        return ""
    if section.get("data-type") in {"author-contributions", "funding"}:
        return str(section["data-type"]).replace("-", " ")
    label = row.find_previous_sibling(["h2", "h3", "h4"])
    return label.get_text(strip=True).rstrip(":").casefold() if label else ""


def _labels(row: Tag) -> list[Tag]:
    """Only a paragraph leading with a statement label defines inline sections."""
    labels = [
        n
        for n in row.find_all(["b", "strong"], recursive=False)
        if n.get_text(strip=True).casefold()
        in {
            "funding:",
            "author contributions:",
            "competing interests:",
            "data and materials availability:",
            "license information:",
        }
    ]
    if not labels or any(str(s).strip() for s in labels[0].previous_siblings):
        return []
    return labels


def _statement_content(node: Tag) -> Tag:
    if node.name not in {"b", "strong"} or not node.parent:
        return node
    # Several statements share one source paragraph. Keep their links separate.
    ends = {id(n) for n in _labels(node.parent)}
    group = Tag(name="div")
    group.append(copy(node))
    for part in node.next_siblings:
        if id(part) in ends:
            break
        group.append(copy(part))
    return group


def _statements(root: Tag, springer: bool) -> Iterator[tuple[str, Tag]]:
    if springer:
        for item in root.select(
            ".c-article-author-affiliation__list > li, "
            ".c-article-author-information__list > li, .c-article-author-institutional-author[id], "
            "#author-information-content > p, #corresponding-author-list, [data-test=author-contribution], "
            "section[data-title=Funding] p"
        ):
            if item.find(class_="c-article-author-affiliation__address"):
                yield "affiliation", item
            elif "c-article-author-institutional-author" in item.get("class", []):
                yield "group_members", item
            elif item.name == "li":
                yield "author_note", item
            elif item.get("id") == "corresponding-author-list":
                yield "correspondence", item
            elif item.find_parent("section", attrs={"data-title": "Funding"}):
                yield "funding", item
            elif (
                item.get("data-test") == "author-contribution"
                or _statement(item) == "contributions"
            ):
                yield "contribution", item
        return

    linked = {
        str(a["href"])[1:]
        for a in root.select(
            '#tab-contributors [property=author] a[role=doc-noteref][href^="#cor"]'
        )
    }
    for item in root.select(
        '#tab-contributors [property=author] a[property=email][href^="mailto:"], '
        '#tab-contributors [property=author] a[property=email][href^="/cdn-cgi/l/email-protection"]:has(> [data-cfemail]), '
        "#tab-contributors [property=author] .affiliations, "
        "#tab-contributors .author-notes [role=paragraph], "
        "#tab-contributors .core-authors-notes [role=paragraph], "
        "#tab-contributors .core-credits, #tab-contributors .core-funding [role=paragraph], "
        "#acknowledgments [role=paragraph]"
    ):
        classes = item.get("class", [])
        if "affiliations" in classes:
            for address in item.select("[property=affiliation]") or [item]:
                yield "affiliation", address
        elif "core-credits" in classes:
            yield "contribution", item
        elif item.name == "a":
            yield "contact", item
        elif item.find_parent(class_="core-funding"):
            yield "funding", item
        elif item.find_parent(id="tab-contributors"):
            # A saved DOM may omit the card superscript yet keep the original
            # correspondence instructions. This establishes the note's role,
            # never a link to any particular author.
            identity = str(item.get("id") or "")
            correspondence = identity in linked or (
                identity.startswith("cor")
                and identity[3:].isdigit()
                and item.get_text(" ", strip=True).startswith(
                    "To whom correspondence may be addressed."
                )
            )
            if correspondence and item.select_one(
                'a[href^="mailto:"], a[href^="/cdn-cgi/l/email-protection"] > [data-cfemail]'
            ):
                yield "correspondence", item
            else:
                yield "author_note", item
        elif item.parent and item.parent.get("id") == "acknowledgments":
            labels = _labels(item)
            for label in labels:
                heading = label.get_text(strip=True).casefold()
                if heading in {"funding:", "author contributions:"}:
                    yield (
                        "contribution"
                        if heading == "author contributions:"
                        else "funding",
                        item if len(labels) == 1 else label,
                    )
        elif (role := _statement(item)) in {"author contributions", "funding"}:
            yield "contribution" if role == "author contributions" else role, item


def _name_and_identifiers(card: Tag, springer: bool) -> tuple[str, list[str]]:
    heading = card if springer else card.find(class_="heading")
    if not heading:
        return "", []
    if springer:
        name = heading.select_one("[data-test=author-name]")
        display = name.get_text(" ", strip=True) if name else ""
    else:
        display = " ".join(
            n.get_text(strip=True)
            for n in heading.select("[property=givenName], [property=familyName]")
        )
    ids = [
        str(link["href"])
        for link in heading.select("a[href]")
        if urlsplit(str(link["href"])).hostname in {"orcid.org", "www.orcid.org"}
    ]
    return display, ids


def _mdpi_affiliations(
    root: Tag,
    checks: Checks,
    nodes: Mapping[str, Node],
    sections: Sequence[Section],
    projected: Sequence[tuple[int, str, str]],
) -> list[tuple[str, str]]:
    """The collapsed panel's visible rows must be the prefix of this article's guest record."""
    values = []
    for row in root.select(
        "[data-testid=article-affiliation], .art-affiliations > .affiliation"
    ):
        if address := row.select_one(".m-rich-text, .affiliation-name"):
            label = row.find("sup")
            values.append(
                (
                    label.get_text(strip=True) if label else "",
                    address.get_text(" ", strip=True),
                )
            )
    button = root.select_one("[data-testid=article-affiliations-section] > button")
    if not button:
        return values
    from .mdpi_facts import affiliations

    script = root.find(id="__NUXT_DATA__")
    link = root.select_one("link[rel=canonical][href]")
    path = next((p for p, node in nodes.items() if node is script), None)
    records = []
    if path and script and link:
        with suppress(TypeError, KeyError, IndexError, ValueError):
            records = affiliations(script, str(link["href"]))
    elif projected:
        path = next(p for p, node in nodes.items() if node is button)
        records = list(projected)
    all_addresses = [(label, name) for _, label, name in records]
    if not records or all_addresses[: len(values)] != values:
        checks.issue(
            "G4",
            "attribution_mismatch",
            "primary:collapsed_byline",
            "metadata.affiliations",
        )
        return values
    expected = [
        (f"{path}#/{row}/{key}", key == "identifier", value)
        for row, label, name in records[len(values) :]
        for key, value in (("identifier", label), ("name", name))
    ]
    actual = []
    for section in sections:
        for block in section.segments:
            source = block.source
            if not isinstance(block, Paragraph) or "#/" not in source.node_path:
                continue
            parts = list(walk_content(block.content))
            checks.check(
                "G4",
                source.resource_id == "primary"
                and all(
                    part.source.resource_id == source.resource_id
                    and part.source.node_path == source.node_path
                    for part in parts
                ),
                "attribution_mismatch",
                "primary:collapsed_byline",
                "affiliation.source",
            )
            is_label = (
                len(block.content) == 1
                and isinstance(block.content[0], Styled)
                and block.content[0].style == "sup"
            )
            text = "".join(part.value for part in parts if isinstance(part, Text))
            actual.append((source.node_path, is_label, text))
    checks.check(
        "G4",
        actual == expected,
        "attribution_mismatch",
        "primary:collapsed_byline",
        "affiliation.fields",
    )
    return all_addresses


def _ams_correspondence(root: Tag, metadata: Metadata, verify) -> None:
    display = root.select_one(".container-fulltext-display") or root
    statements = display.select("contributor-notes corresp")
    records = metadata.author_notes
    verify(len(statements) == len(records), "primary:contributor-notes", "author_notes")
    by_name: dict[str, list[str]] = defaultdict(list)
    for person in metadata.author_records:
        by_name[person.display_name].append(person.author_id)
    assigned: dict[str, list[str]] = defaultdict(list)
    for original, record in zip(statements, records, strict=False):
        text = public_field(original.get_text(" ", strip=True))
        owners = []
        for entry in text.partition(":")[2].split(";"):
            person_name = entry.partition(",")[0].strip()
            ids = by_name[person_name]
            if len(ids) == 1 and ids[0] not in owners:
                owners.append(ids[0])
                assigned[ids[0]].append(record.record_id)
        selector = source_selector(original)
        if display is not root and selector.startswith("#"):
            selector = f".container-fulltext-display {selector}"
        verify(
            record.source_selector == selector
            and record.role == "correspondence"
            and record.source_text == text
            and record.links
            == [public_field(a["href"]) for a in original.select("a[href]")]
            and record.author_ids == owners,
            selector,
            "author_notes",
        )
    for person in metadata.author_records:
        expected = assigned[person.author_id]
        verify(
            person.note_ids == expected
            and person.corresponding is (True if expected else None),
            person.source_selector or "primary:byline",
            "correspondence",
        )


def check_declarations(
    checks: Checks,
    metadata: Metadata,
    paragraphs: Sequence[Tag],
    source_url: str,
    card_credits: set[str],
) -> None:
    """Check standalone statements separately from CRediT on each author's card."""
    credits = [
        c for c in metadata.contributions if c.source_selector not in card_credits
    ]
    counts: Counter[str] = Counter()
    rows: Sequence[ContributionRecord | FundingRecord]
    for original in paragraphs:
        heading = original.find_previous_sibling(["h2", "h3"])
        label = heading.get_text(" ", strip=True).casefold() if heading else ""
        if label == "author contributions":
            role = "contribution"
            rows = credits
        elif label in {"funding", "funding information"} or original.name == "li":
            role = "funding"
            rows = metadata.funding
        else:
            continue
        i = counts[role]
        verify_statement(
            checks,
            role,
            original,
            rows[i] if i < len(rows) else None,
            source_url=source_url,
        )
        counts[role] += 1
    checks.check(
        "G4",
        counts["funding"] == len(metadata.funding)
        and counts["contribution"] == len(credits),
        "attribution_mismatch",
        "primary:declarations",
        "metadata.statements",
    )


def _check_author_cards(
    checks: Checks,
    root: Tag,
    provider: str,
    metadata: Metadata,
    nodes: Mapping[str, Node],
    sections: Sequence[Section],
    mdpi_rows: Sequence[tuple[int, str, str]],
) -> None:
    cards, names = {
        "ams": (
            "#mainContent .type-index-card:has(h1) .component-content-contributors .contributor-details-pop-up",
            ".contributor-details-pop-up-name",
        ),
        "mdpi": (
            "#article-layout [data-testid=article-author] [itemprop=author], .art-authors > .inlineblock",
            ":scope > [itemprop=name], :scope > .profile-card-drop",
        ),
        "tandf": (
            ".literatumAuthors .NLM_contrib-group .entryAuthor",
            ":scope > a.author",
        ),
    }[provider]
    byline = root.select(cards)
    authors = metadata.author_records

    def verify(value: bool, location: str, target: str) -> None:
        checks.check(
            "G4", value, "attribution_mismatch", location, "metadata." + target
        )

    if provider == "ams":
        _ams_correspondence(root, metadata, verify)
    verify(
        len(byline) == len(authors) == len({a.author_id for a in authors}),
        "primary:byline",
        "author_records",
    )
    citation = [
        str(item["content"])
        for item in root.select("meta[name=citation_author][content]")
    ]
    rows = []
    if provider == "mdpi":
        rows = _mdpi_affiliations(root, checks, nodes, sections, mdpi_rows)
        verify(
            [(r.source_label or "", r.text) for r in metadata.affiliations]
            == [(k, public_field(v)) for k, v in rows if k != "*"],
            "primary:affiliations",
            "affiliations",
        )
    addresses = {a.affiliation_id: a for a in metadata.affiliations}
    contact_owners = []
    card_credits: set[str] = set()
    expected_notes = 0
    for index, (card, author) in enumerate(zip(byline, authors, strict=False)):
        name = card.select_one(names)
        path = source_selector(card)
        org = (
            card.find_parent(class_="contributor-details")
            if provider == "ams"
            else card
        )
        identifiers = [
            str(n["href"])
            for n in (org or card).select(
                ":scope > a.orcid[href]"
                if provider == "ams"
                else "a.orcid-author[href]"
                if provider == "tandf"
                else ":scope > a[href^='https://orcid.org/']"
            )
        ]
        verify(
            bool(name)
            and author.source_selector == path
            and author.display_name == public_field(name.get_text(" ", strip=True))
            and author.source_order == index
            and author.identifiers == [public_field(v) for v in identifiers],
            path,
            f"author_records[{index}]",
        )
        linked = [addresses[k] for k in author.affiliation_ids if k in addresses]
        verify(len(linked) == len(author.affiliation_ids), path, "affiliations")
        if provider == "mdpi":
            sup = card.find("sup", recursive=False)
            labels = (
                [s.strip() for s in sup.get_text(strip=True).split(",")] if sup else []
            )
            if len(byline) == len(rows) == 1 and not rows[0][0] and not any(labels):
                labels = [""]
            else:
                labels = [k for k in labels if k]
            verify(
                [r.source_label or "" for r in linked]
                == [k for k in labels if k != "*"],
                path,
                "affiliations",
            )
            if "*" in labels and any(k == "*" for k, _ in rows):
                contact_owners.append(author.author_id)
            for link in card.select(":scope > a[href^='mailto:']"):
                expected_notes += 1
                verify(
                    any(
                        n.links == [public_field(link["href"])]
                        and n.role == "contact"
                        and n.source_selector == source_selector(link)
                        and n.source_text
                        == public_field(str(link["href"]).removeprefix("mailto:"))
                        and n.author_ids == [author.author_id]
                        and n.record_id in author.note_ids
                        for n in metadata.author_notes
                    ),
                    path,
                    "author_notes",
                )
        elif provider == "ams":
            if name and index < len(citation):
                primary = citation[index]
                visible = name.get_text(" ", strip=True)
                if primary != visible:
                    verify(
                        index < len(metadata.authors)
                        and metadata.authors[index] == public_field(primary)
                        and any(
                            conflict.get("field") == f"authors[{index}]"
                            and conflict.get("selected_source")
                            == "meta[citation_author]"
                            and conflict.get("selected") == public_field(primary)
                            and conflict.get("alternative_source") == path
                            and conflict.get("alternative") == public_field(visible)
                            and conflict.get("reason") == "citation_author_priority"
                            for conflict in metadata.field_conflicts
                        ),
                        path,
                        "field_conflicts",
                    )
            fields = card.select(":scope > .contributor-details-pop-up-affiliation")
            for field in fields:
                printed = []
                for child in field.children:
                    if isinstance(child, Tag) and child.name == "sup":
                        continue
                    if (
                        isinstance(child, str)
                        and child.strip().startswith("Search for other papers by ")
                        and field.select_one(
                            'a[href^="https://journals.ametsoc.org/search?f_0=author"]'
                        )
                    ):
                        break
                    printed.append(
                        ("\n" if child.name == "br" else child.get_text())
                        if isinstance(child, Tag)
                        else child
                    )
                lines = [
                    public_field(" ".join(line.split()))
                    for line in "".join(printed).splitlines()
                    if line.strip()
                ]
                records = [
                    r for r in linked if r.source_selector == source_selector(field)
                ]
                verify(
                    [" ".join(r.text.split()) for r in records] == lines,
                    path,
                    "affiliations",
                )
                verify(
                    [a.source_label for a in records if a.source_label]
                    == [n.get_text(strip=True) for n in field.select(":scope > sup")],
                    path,
                    "affiliations",
                )
        elif overlay := card.select_one(":scope > .overlay"):
            text = " ".join(
                s.strip()
                for s in overlay.find_all(string=True, recursive=False)
                if s.strip()
            )
            verify(
                [r.text for r in linked] == ([public_field(text)] if text else []),
                path,
                "affiliations",
            )
            for node in overlay.select(".corr-sec"):
                roles = node.select_one(".contrib-roles")
                if not roles and not node.select_one(".corr-email"):
                    continue
                if roles:
                    position = len(card_credits)
                    card_credits.add(source_selector(node))
                    verify_statement(
                        checks,
                        "contribution",
                        node,
                        metadata.contributions[position]
                        if position < len(metadata.contributions)
                        else None,
                        source_url=metadata.landing_page_url or "",
                        assigned=(author.author_id,),
                    )
                    continue
                contact_owners.append(author.author_id)
                expected_notes += 1
                verify(
                    any(
                        n.record_id in author.note_ids
                        and n.role == "correspondence"
                        and n.source_selector == source_selector(node)
                        and n.author_ids == [author.author_id]
                        and n.links
                        == [public_field(a["href"]) for a in node.select("a[href]")]
                        and n.source_text
                        == public_field(node.get_text(" ", strip=True))
                        for n in metadata.author_notes
                    ),
                    path,
                    "author_notes",
                )
    for label, text in rows:
        if label == "*":
            expected_notes += 1
            verify(
                any(
                    n.role == "correspondence"
                    and n.source_text == public_field(text)
                    and n.author_ids == contact_owners
                    and all(
                        n.record_id in a.note_ids
                        for a in authors
                        if a.author_id in contact_owners
                    )
                    for n in metadata.author_notes
                ),
                "primary:correspondence",
                "author_notes",
            )
    if provider in {"mdpi", "tandf"}:
        paragraphs = root.select(
            "section.html-notes > .html-p"
            if provider == "mdpi"
            else "article #infos-holder > div.funding-statement"
        )
        check_declarations(
            checks, metadata, paragraphs, metadata.landing_page_url or "", card_credits
        )
        verify(
            len(metadata.author_notes) == expected_notes
            and len({n.record_id for n in metadata.author_notes if n.record_id})
            == expected_notes
            and len({c.record_id for c in metadata.contributions if c.record_id})
            == len(metadata.contributions)
            and len(
                {c.source_selector for c in metadata.contributions if c.source_selector}
            )
            == len(metadata.contributions),
            "primary:byline",
            "author_notes",
        )
        for author in authors:
            verify(
                author.corresponding
                is (True if author.author_id in contact_owners else None)
                and author.note_ids
                == [
                    n.record_id
                    for n in metadata.author_notes
                    if author.author_id in n.author_ids
                ]
                and author.contribution_ids
                == [
                    c.record_id
                    for c in metadata.contributions
                    if author.author_id in c.author_ids
                ],
                author.source_selector or "primary:byline",
                "author_records",
            )


def _check_contacts(
    checks: Checks, root: Tag, provider: str, metadata: Metadata
) -> None:
    """Check the two explicit panels, including the original markers on both ends."""
    cambridge = provider == "cambridge"
    page = "primary" if cambridge else "landing.html"
    if cambridge:
        cards = root.select("#authors-details > .row.author")
        addresses = root.select("#authors-details .author dd.content > div > span")
        notes = [
            r
            for r in root.select("#authors-details > .row")
            if r.select_one(".corresp")
        ]
        summary = root.select(".contributors-details .contributor-type__contributor")
    else:
        cards = root.select("ul.article-author > li:has(> sup.authorTag)")
        addresses = root.select(".addresswrap li.article-author-address")
        notes = [
            r
            for r in root.select(".about-author1 > li")
            if r.find("p", recursive=False) or r.select_one('a[href^="mailto:"]')
        ]
        summary = []

    def verify(ok, where, field):
        checks.check("G4", bool(ok), "attribution_mismatch", page + ":" + where, field)

    authors = metadata.author_records
    for nodes, records, field in (
        (cards, authors, "author_records"),
        (addresses, metadata.affiliations, "affiliations"),
        (notes, metadata.author_notes, "author_notes"),
    ):
        verify(
            [source_selector(node) for node in nodes]
            == [r.source_selector for r in records],
            "byline",
            field,
        )
    verify(
        len({a.author_id for a in authors if a.author_id}) == len(authors),
        "byline",
        "author_ids",
    )
    verify(
        len({n.record_id for n in metadata.author_notes if n.record_id}) == len(notes),
        "byline",
        "note_ids",
    )
    collapsed: dict[int, str] = {}
    if cambridge:
        if 0 < len(summary) < len(cards) and root.select_one(
            '.contributors .contributor-type > a.reverse[href="#"] > img.arrow-down'
        ):
            names = [row["data-test-author"] for row in cards]
            preview = root.select(".contributor-type__contributor > a.app-link__text")
            declarations = root.select("head meta[name=citation_author]")
            verify(
                [item.get_text(strip=True) for item in preview] == names[: len(summary)]
                and [item["content"] for item in declarations] == names,
                "byline",
                "contributors",
            )
            for i, item in enumerate(declarations):
                sibling = item.find_next_sibling()
                if (
                    i >= len(summary)
                    and sibling
                    and sibling.get("name") == "citation_author_orcid"
                    and names.count(item["content"]) == 1
                ):
                    collapsed[i] = "https://orcid.org/" + sibling["content"]
        else:
            verify(len(summary) == len(cards), "byline", "contributors")
    by_address = {}
    for node, record in zip(addresses, metadata.affiliations, strict=False):
        label = None if cambridge else node.span.get_text(strip=True)
        text = node if cambridge else node.p
        verify(
            record.source_label == label
            and record.text == public_field(text.get_text(" ", strip=True)),
            source_selector(node),
            "affiliations",
        )
        key = source_selector(node) if label is None else label.rstrip(".")
        by_address[key] = record.affiliation_id
    verify(
        len({key for key in by_address.values() if key}) == len(addresses),
        "byline",
        "affiliation_ids",
    )
    owners: dict[str, list[str]] = defaultdict(list)
    if cards:
        verify(len(cards) == len(metadata.authors), "byline", "authors")
    for i, (card, author) in enumerate(zip(cards, authors, strict=False)):
        where = source_selector(card)
        if cambridge:
            name = card["data-test-author"]
            badges = (
                summary[i].select("a.contributor-type__contributor__orcid[href]")
                if i < len(summary)
                else []
            )
            identifiers = [public_field(a["href"]) for a in badges]
            if i in collapsed:
                identifiers.append(collapsed[i])
            verify(
                author.identifiers == identifiers
                and all(a.get("data-test-orcid") == name for a in badges),
                where,
                "identifiers",
            )
            keys = [source_selector(n) for n in card.select("dd.content > div > span")]
            related = [
                n
                for n in notes
                if card.dt.get_text(strip=True) == name + n.dt.get_text(strip=True)
            ]
        else:
            name = card.select_one("a.mainColor").get_text(" ", strip=True)
            verify(
                author.identifiers
                == [
                    public_field(a["href"])
                    for a in card.select('a[href^="https://orcid.org/"]')
                ],
                where,
                "identifiers",
            )
            keys = [
                token.strip()
                for marker in card.select("sup a.com-num")
                for token in marker.get_text(strip=True).split(",")
            ]
            links = {a["href"] for a in card.select('sup a[href^="mailto:"]')}
            related = [
                n for n in notes if any(a["href"] in links for a in n.select("a[href]"))
            ]
            # The numbered address list and the byline notes share a column of
            # markers. A co-first statement without a printed label has no edge.
            numbered = [
                n
                for n in notes
                if (label := n.select_one("p > sup:first-child"))
                and label.get_text(strip=True) in keys
                and label.get_text(strip=True) not in by_address
            ]
            for note in numbered:
                owners[source_selector(note)].append(author.author_id)
            keys = [k for k in keys if k in by_address]
            equal = any(
                n.get_text(" ", strip=True).endswith(
                    " These authors contributed equally"
                )
                for n in numbered
            )
            verify(
                author.equal_contribution is (True if equal else None),
                where,
                "equal_contribution",
            )
        verify(
            author.source_order == i
            and author.display_name == public_field(name)
            and i < len(metadata.authors)
            and metadata.authors[i] == public_field(name),
            where,
            "author_records",
        )
        verify(
            author.affiliation_ids == [by_address.get(k) for k in keys],
            where,
            "affiliation_ids",
        )
        for n in related:
            owners[source_selector(n)].append(author.author_id)
        expected = [
            r.record_id
            for r in metadata.author_notes
            if author.author_id in r.author_ids
        ]
        verify(
            author.note_ids == expected
            and author.corresponding is (True if related else None),
            where,
            "correspondence",
        )
    for node, note in zip(notes, metadata.author_notes, strict=False):
        where = source_selector(node)
        role = (
            "correspondence"
            if cambridge or node.select_one('a[href^="mailto:"]')
            else "author_note"
        )
        verify(
            note.author_ids == owners[where]
            and note.role == role
            and note.source_text == public_field(node.get_text(" ", strip=True))
            and note.links == [public_field(a["href"]) for a in node.select("a[href]")],
            where,
            "author_notes",
        )


def check_attribution(
    checks: Checks,
    *,
    root: Tag,
    provider: str,
    metadata: Metadata,
    nodes: Mapping[str, Node],
    sections: Sequence[Section],
    mdpi_rows: Sequence[tuple[int, str, str]] = (),
) -> None:
    """Use the original author cards and explicit references, never infer from initials."""
    if provider in {"iop", "annualreviews"}:
        names = check_publisher_attribution(checks, root, provider, metadata, sections)
        if names:
            check_author_names(checks, names, metadata.authors)
        return
    if provider in {"innovation", "cambridge"}:
        _check_contacts(checks, root, provider, metadata)
        return
    if provider in {"ams", "tandf", "mdpi"}:
        _check_author_cards(
            checks, root, provider, metadata, nodes, sections, mdpi_rows
        )
        return
    if provider not in {"springer", "science", "pnas"}:
        return
    if provider == "science":
        for anchor in root.select("#acknowledgments a[href]"):
            paragraph = anchor.parent
            heading = paragraph.find(["b", "strong"], recursive=False)
            if not paragraph.find_parent(
                "section", attrs={"data-type": "license"}
            ) and not (
                heading
                and heading.get_text(strip=True).casefold() == "license information:"
            ):
                continue
            href = str(anchor["href"])
            if href.rstrip("/").endswith("/science-licenses-journal-article-reuse"):
                checks.check(
                    "G2",
                    href in metadata.license_urls,
                    "metadata_mismatch",
                    "primary:acknowledgments.license",
                    "metadata.license_urls",
                )
    springer = provider == "springer"
    cards = root.select(
        "[data-test=authors-list] > li:has(> [data-test=author-name])"
        if springer
        else "#tab-contributors [property=author]"
    )
    authors = metadata.author_records
    if cards:
        check_author_names(
            checks,
            [_name_and_identifiers(card, springer)[0] for card in cards],
            metadata.authors,
        )

    if springer and cards:
        cited = [
            str(meta["content"])
            for meta in root.select('meta[name="citation_author"][content]')
        ]
        if cited:
            names = []
            for card in cards:
                byline = card.select_one("[data-test=author-name]")
                if not byline:
                    continue
                fragment = str(byline.get("href", ""))
                if fragment.startswith("#") and root.find(
                    id=fragment[1:], class_="c-article-author-institutional-author"
                ):
                    # Group members appear under this explicit byline, outside
                    # the individual citation_author fields.
                    continue
                names.append(
                    str(
                        byline.get("data-author-search")
                        or byline.get_text(" ", strip=True)
                    )
                )
            check_author_names(checks, cited, [public_field(n) for n in names])

    def verify(ok: bool, location: str, target: str) -> None:
        checks.check("G4", ok, "attribution_mismatch", location, target)

    ids = {a.author_id for a in authors if a.author_id}
    verify(len(cards) == len(authors) == len(ids), "byline", "author_records")
    links: dict[str, set[str]] = defaultdict(set)
    owners = {}
    author_ids = {}
    base = metadata.landing_page_url or ""
    for i, (card, author) in enumerate(zip(cards, authors, strict=False)):
        key = source_selector(card)
        name, identifiers = _name_and_identifiers(card, springer)
        verify(
            author.source_order == i
            and author.source_selector == key
            and author.display_name == public_field(name)
            and author.identifiers == [public_field(v) for v in identifiers],
            key,
            f"author_records[{i}]",
        )
        owners[id(card)] = author.author_id
        if card.get("id"):
            author_ids["#" + str(card["id"])] = author.author_id
        for anchor in card.select(
            'sup a[href], a[role=doc-noteref][href], [data-test=author-name][href^="#"]'
        ):
            links[urljoin(base, str(anchor["href"]))].add(author.author_id)
        for marker in card.select("[data-corresp-id]"):
            links[urljoin(base, "#corresp-" + str(marker["data-corresp-id"]))].add(
                author.author_id
            )

    rows = {
        "affiliations": [
            (r.source_selector, r.affiliation_id) for r in metadata.affiliations
        ],
        "author_notes": [
            (r.source_selector, r.record_id) for r in metadata.author_notes
        ],
        "contributions": [
            (r.source_selector, r.record_id) for r in metadata.contributions
        ],
        "funding": [(r.source_selector, r.funding_id) for r in metadata.funding],
    }
    positions = {
        field: {key: i for i, (key, _) in enumerate(records)}
        for field, records in rows.items()
    }
    expected: dict[str, list[str]] = defaultdict(list)
    reverse: dict[tuple[str, str], list[str]] = defaultdict(list)
    correspondents: set[str] = set()
    equal_contributors: set[str] = set()
    for role, node in _statements(root, springer):
        field = {
            "affiliation": "affiliations",
            "author_note": "author_notes",
            "group_members": "author_notes",
            "correspondence": "author_notes",
            "contact": "author_notes",
            "contribution": "contributions",
            "funding": "funding",
        }[role]
        key = source_selector(node)
        expected[field].append(key)
        index = positions[field].get(key)
        if index is None:
            verify(False, key, field)
            continue
        target = f"{field}[{index}]"
        card = node.find_parent(attrs={"property": "author"})
        assigned = {owners[id(card)]} if id(card) in owners else set()
        for anchor in [node, *node.select("[id]")]:
            if anchor.get("id"):
                assigned.update(links[urljoin(base, "#" + str(anchor["id"]))])
        original = node
        node = _statement_content(node)
        hrefs = (
            [str(node["href"])]
            if role == "contact"
            else [str(a["href"]) for a in node.select("a[href]")]
        )
        if role == "correspondence":
            correspondents.update(assigned)
        if role == "author_note" and len(assigned) > 1:
            statement = original.get_text(" ", strip=True)
            if statement.startswith(
                (
                    "These authors contributed equally:",
                    "These author contributed equally:",
                )
            ) or statement.endswith(" contributed equally to this work."):
                equal_contributors.update(assigned)
        if role in {"funding", "contribution"}:
            assigned.update(author_ids[h] for h in hrefs if h in author_ids)
            verify_statement(
                checks,
                role,
                original,
                metadata.funding[index]
                if role == "funding"
                else metadata.contributions[index],
                source_url=base,
                assigned=assigned,
                content=node,
            )
            if role == "funding":
                continue
            row_id = metadata.contributions[index].record_id
        elif role == "affiliation":
            affiliation = metadata.affiliations[index]
            address = node.find(class_="c-article-author-affiliation__address") or node
            verify(
                affiliation.text == public_field(address.get_text(" ", strip=True)),
                key,
                target,
            )
            row_id = affiliation.affiliation_id
        else:
            note = metadata.author_notes[index]
            verify(
                note.role == role
                and note.source_text == public_field(node.get_text(" ", strip=True))
                and Counter(note.author_ids) == Counter(assigned)
                and note.links == [public_field(urljoin(base, href)) for href in hrefs],
                key,
                target,
            )
            row_id = note.record_id
        for owner in assigned:
            reverse[(field, owner)].append(row_id)
    for field, records in rows.items():
        verify(
            list(positions[field]) == expected[field]
            and len(records)
            == len({key for _, key in records if key})
            == len(positions[field]),
            "attribution",
            field,
        )
    for i, author in enumerate(authors):
        verify(
            author.equal_contribution
            is (True if author.author_id in equal_contributors else None),
            f"byline[{i}]",
            f"author_records[{i}].equal_contribution",
        )
        verify(
            author.corresponding
            is (True if author.author_id in correspondents else None),
            f"byline[{i}]",
            f"author_records[{i}].corresponding",
        )
        for field, actual in (
            ("affiliations", author.affiliation_ids),
            ("author_notes", author.note_ids),
            ("contributions", author.contribution_ids),
        ):
            verify(
                Counter(actual) == Counter(reverse[(field, author.author_id)]),
                f"byline[{i}]",
                f"author_records[{i}].{field}",
            )
