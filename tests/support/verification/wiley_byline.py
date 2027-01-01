"""Verify Wiley contributor fields against each original author card."""

from __future__ import annotations

import re
from collections import Counter
from urllib.parse import urljoin

from bs4 import Tag

from paper_fetch.extraction.source_ledger import Resource
from paper_fetch.models.schema import ArticleModel
from paper_fetch.models.segments import Paragraph, Styled
from paper_fetch.workflow.acceptance.source_coverage import public_field

from .attribution_fidelity import check_declarations
from .fidelity import Checks
from .inline_fidelity import XmlTargets, model_events, normalized, source_events
from .observations import Node
from .source_coverage import source_selector


def check_wiley_byline(
    checks: Checks,
    nodes: dict[str, Node],
    article: ArticleModel,
    resource: Resource,
    targets: XmlTargets,
) -> set[str]:
    def destination(anchor):
        return public_field(urljoin(resource.url, str(anchor["href"])))

    paths = {id(node): path for path, node in nodes.items()}
    groups: dict[tuple[str, str], list[Tag]] = {}
    declarations = []
    card_credits: set[str] = set()
    for path, card in nodes.items():
        if isinstance(card, Tag) and card.name == "p" and card.parent:
            if {
                "article-section__content",
                "article-section__sub-content",
            }.intersection(card.parent.get("class", ())):
                declarations.append(card)
        if (
            isinstance(card, Tag)
            and card.name == "li"
            and card.parent
            and card.parent.name == "ul"
            and card.parent.parent
            and "research-funding" in card.parent.parent.get("class", ())
            and card.find_parent(id="pane-pcw-details")
        ):
            declarations.append(card)
        if not isinstance(card, Tag) or "author-info" not in card.get("class", ()):
            continue
        if not card.find_parent(class_="article-citation") or not (
            name := card.find(class_="author-name", recursive=False)
        ):
            continue
        panel = re.fullmatch("am?([0-9]+)", str(card.get("id", "")))
        groups.setdefault(
            (panel[1] if panel else path, name.get_text(" ", strip=True)), []
        ).append(card)
        card_credits.update(
            source_selector(field)
            for field in card.select(":scope > p")
            if field.get_text(" ", strip=True).startswith("Contribution:")
        )
    check_declarations(
        checks, article.metadata, declarations, resource.url, card_credits
    )
    if not groups:
        return set()

    data = article.metadata
    rows = [
        [p for p in section.segments if isinstance(p, Paragraph)]
        for section in article.sections
        if section.kind == "front_matter"
        and section.segments
        and section.segments[0].source.role == "author_name"
    ]
    checks.check(
        "G4",
        len(groups) == len(rows) == len(data.author_records),
        "attribution_mismatch",
        "primary:author-info",
        "metadata.author_records",
    )
    claimed: set[str] = set()
    for index, ((_, display), cards) in enumerate(groups.items()):
        if index >= len(rows) or index >= len(data.author_records):
            break
        person = data.author_records[index]
        target = f"metadata.author_records[{index}]"
        checks.check(
            "G4",
            person.display_name == public_field(display)
            and person.source_order == index
            and person.source_selector == source_selector(cards[0]),
            "attribution_mismatch",
            paths[id(cards[0])],
            target,
        )
        # A second responsive panel may repeat a field, or add its own fields.
        # Check each tuple of marked text and links at the original multiplicity.
        expected: Counter[tuple] = Counter()
        actual: Counter[tuple] = Counter()
        for row in rows[index]:
            parts = row.content
            if (
                row.source.role == "author_name"
                and len(parts) == 1
                and isinstance(parts[0], Styled)
            ):
                parts = parts[0].children
            actual[normalized(model_events(parts))] += 1
        fields = [
            n
            for card in cards
            for n in card.select(":scope > p, :scope > ul.sm-account a")
        ]
        selectors = {source_selector(n) for n in fields}
        addresses = [a for a in data.affiliations if a.source_selector in selectors]
        notes = [n for n in data.author_notes if n.source_selector in selectors]
        credits = [c for c in data.contributions if c.source_selector in selectors]
        identifiers = {
            destination(n)
            for n in fields
            if n.name == "a" and n.has_attr("href") and n.select_one(".icon-orcid")
        }
        order = {paths[id(n)]: pos for pos, n in enumerate(fields)}
        positions = [order.get(row.source.node_path, -1) for row in rows[index]]
        checks.check(
            "G4",
            person.affiliation_ids == [a.affiliation_id for a in addresses]
            and person.note_ids == [n.record_id for n in notes]
            and person.contribution_ids == [c.record_id for c in credits]
            and all(n.author_ids == [person.author_id] for n in [*notes, *credits])
            and set(person.identifiers) == identifiers
            and -1 not in positions
            and positions[1:] == sorted(positions[1:]),
            "attribution_mismatch",
            paths[id(cards[0])],
            target,
        )
        for card in cards:
            panel_fields: Counter[tuple] = Counter()
            correspondence = False
            for node in card.select(":scope > p, :scope > ul.sm-account > li"):
                path = paths[id(node)]
                claimed.add(path)
                value = public_field(node.get_text(" ", strip=True))
                links = [destination(a) for a in node.select("a[href]")]
                if node.name == "li":
                    if not links:
                        continue
                    if node.select_one(".icon-orcid"):
                        linked = links[0] in person.identifiers
                    else:
                        linked = any(links[0] in n.links for n in notes)
                    if any(
                        destination(a) == links[0]
                        and public_field(a.get_text(" ", strip=True)) == value
                        for a in card.select("p a.corr-email[href]")
                    ):
                        checks.check("G4", linked, "attribution_mismatch", path, target)
                        continue
                elif "author-name" in node.get("class", ()):
                    linked = value == person.display_name
                elif value.startswith("Contribution:"):
                    linked = any(c.source_text == value for c in credits)
                elif "author-type" in node.get("class", ()):
                    linked = any(n.source_text == value for n in notes) and (
                        value != "Corresponding Author" or person.corresponding is True
                    )
                elif (
                    correspondence
                    or node.find("b", string="Correspondence")
                    or node.select_one("a.corr-email")
                ):
                    correspondence = True
                    linked = any(
                        n.source_text == value and links == n.links for n in notes
                    )
                else:
                    linked = any(a.text == value for a in addresses)
                checks.check("G4", linked, "attribution_mismatch", path, target)
                panel_fields[
                    normalized(
                        (
                            k,
                            public_field(v)
                            if k in {"a", "text"} and isinstance(v, str)
                            else v,
                        )
                        for k, v in source_events(node, resource.url, targets=targets)
                    )
                ] += 1
            expected |= panel_fields
        checks.check(
            "G4",
            actual == expected,
            "attribution_mismatch",
            paths[id(cards[0])],
            f"front_matter[{index}]",
        )
    return claimed
