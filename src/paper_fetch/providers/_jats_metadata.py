"""JATS metadata."""

from __future__ import annotations

import calendar
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from typing import Any

from ..extraction.rich_text import source_ref
from ..publication_dates import PublicationDate, publication_date
from ..publisher_identity import normalize_doi
from ..utils import normalize_text
from ._article_markdown_common import (
    child_text,
    first_child,
    first_descendant,
    iter_children,
    iter_descendants,
    orcid_identity,
    render_inline_text,
    xml_local_name,
)
from ._article_markdown_jats_blocks import (
    _href,
)


def _text_from_first_descendant(element: ET.Element | None, local_name: str) -> str:
    return normalize_text(render_inline_text(first_descendant(element, local_name)))


def _extract_contrib_name(contrib: ET.Element) -> str:
    name = first_child(contrib, "name")
    if name is not None:
        given = normalize_text(
            child_text(name, "given-names") or child_text(name, "given-name")
        )
        surname = normalize_text(child_text(name, "surname"))
        if given or surname:
            return normalize_text(
                " ".join((given, surname, child_text(name, "suffix")))
            )
    return normalize_text(
        child_text(contrib, "collab") or child_text(contrib, "collaboration")
    )


def _article_meta(root: ET.Element) -> ET.Element | None:
    front = first_child(root, "front")
    return first_descendant(front, "article-meta")


def _orcid(node: ET.Element) -> tuple[str, str] | None:
    value = _href(node) or normalize_text("".join(node.itertext()))
    return orcid_identity(value)


def _role_uri(node: ET.Element) -> str:
    uri = node.get("vocab-term-identifier") or node.get("content-type", "")
    return uri if uri.startswith(("http://", "https://")) else ""


def _fundref_sponsor(node: ET.Element) -> str:
    """A standalone agency name followed only by its FundRef identifier."""
    if (
        len(node) == 1
        and xml_local_name(node[0].tag) == "named-content"
        and node[0].get("content-type") == "fundref-id"
        and not (node[0].tail or "").strip()
    ):
        return normalize_text(node.text or "")
    return ""


def _attribution(
    meta: ET.Element | None,
) -> tuple[dict[str, Any], dict[ET.Element, str]]:
    """Bind explicit contributor controls once for both metadata and front matter."""
    from collections import defaultdict
    from dataclasses import asdict

    from ..models.attribution import (
        AffiliationRecord,
        AuthorNoteRecord,
        AuthorRecord,
        ContributionRecord,
        FundingRecord,
    )

    records: dict[str, Any] = defaultdict(list)
    labels: dict[ET.Element, str] = {}
    if meta is None:
        return {}, labels

    affiliations: dict[str, list[str]] = defaultdict(list)
    owners: dict[str, list[AuthorRecord]] = defaultdict(list)
    authors: dict[ET.Element, AuthorRecord] = {}
    orcid_owners: dict[str, set[str]] = defaultdict(set)
    flags = {"yes": True, "no": False}
    for node in iter_descendants(meta, "contrib"):
        if not (display := _extract_contrib_name(node)):
            continue
        labels[node] = display
        targets = node.get("rid", "").split()
        for ref in iter_children(node, "xref"):
            targets.extend(ref.get("rid", "").split())
        for key in dict.fromkeys(targets):
            affiliations[key].append(display)
        if node.get("contrib-type", "author") != "author":
            continue
        order = len(authors)
        author = AuthorRecord(
            node.get("id") or f"author-{order + 1}",
            display,
            order,
            source_selector=source_ref(node, "author").node_path,
            corresponding=flags.get(node.get("corresp", "")),
            equal_contribution=flags.get(node.get("equal-contrib", "")),
        )
        authors[node] = author
        records["author_records"].append(author)
        for field in node:
            tag = xml_local_name(field.tag)
            if tag == "contrib-id":
                author.identifiers.append(render_inline_text(field))
            if tag == "ext-link" or (
                tag == "contrib-id" and field.get("contrib-id-type") == "orcid"
            ):
                if orcid := _orcid(field):
                    orcid_owners[orcid[1]].add(author.author_id)
                    if tag == "ext-link":
                        author.identifiers.append(orcid[0])
        for key in dict.fromkeys(targets):
            owners[key].append(author)

    def record_note(node, role, members, *, contribution=False):
        path = source_ref(node, "note").node_path
        key = node.get("id") or path
        for author in members:
            (author.contribution_ids if contribution else author.note_ids).append(key)
        record = ContributionRecord if contribution else AuthorNoteRecord
        links = [_href(n) for n in node.iter() if _href(n)]
        if role == "role" and (uri := _role_uri(node)):
            links.insert(0, uri)
        records["contributions" if contribution else "author_notes"].append(
            record(
                key,
                role,
                [author.author_id for author in members],
                normalize_text("".join(node.itertext())),
                links,
                path,
            )
        )

    parents = {node: parent for parent in meta.iter() for node in parent}
    for node in meta.iter():
        if node is meta:
            continue
        group = parents[node]
        parent = xml_local_name(group.tag)
        tag = xml_local_name(node.tag)
        path = source_ref(node, "attribution").node_path
        key = node.get("id") or path
        if tag == "aff":
            records["affiliations"].append(
                AffiliationRecord(
                    key,
                    child_text(node, "label")
                    or (
                        normalize_text("".join(node[0].itertext()))
                        if len(node)
                        and xml_local_name(node[0].tag) == "sup"
                        and not (node.text or "").strip()
                        else None
                    ),
                    normalize_text("".join(node.itertext())),
                    path,
                )
            )
            for author in owners[key]:
                author.affiliation_ids.append(key)
            labels[node] = ", ".join(affiliations[key])
        elif tag == "role" and group in authors:
            record_note(node, "role", [authors[group]], contribution=True)
        elif tag == "author-comment" and parent == "contrib-group":
            role = node.get("content-type") or tag
            equal = role == "econtrib"
            members = (
                [
                    authors[m]
                    for m in group
                    if m in authors and authors[m].equal_contribution
                ]
                if equal
                else owners[key]
            )
            labels[node] = ", ".join(a.display_name for a in members)
            record_note(node, role, members, contribution=equal)
        elif parent == "author-notes":
            role = node.get("fn-type") or tag
            record_note(
                node,
                role,
                owners[key],
                contribution=role in {"con", "contribution", "contrib"},
            )
        elif (
            tag in {"award-group", "funding-statement"} and parent == "funding-group"
        ) or (tag == "contract-sponsor" and group is meta):
            recipients: set[str] = set()
            for person in iter_descendants(node, "principal-award-recipient"):
                recipient_targets = {
                    k for ref in person.iter() for k in ref.get("rid", "").split()
                }
                if recipient_targets:
                    recipients.update(recipient_targets)
                    continue
                # A named recipient may instead carry the author's own ORCID.
                # Names and identifiers shared by multiple authors cannot bind it.
                for field in iter_children(person, "contrib-id"):
                    if field.get("contrib-id-type") != "orcid":
                        continue
                    if orcid := _orcid(field):
                        matches = orcid_owners[orcid[1]]
                        if len(matches) == 1:
                            recipients.update(matches)
            value = normalize_text("".join(node.itertext()))
            records["funding"].append(
                FundingRecord(
                    key,
                    _fundref_sponsor(node) or value
                    if tag == "contract-sponsor"
                    else child_text(node, "funding-source") or None,
                    [
                        normalize_text("".join(n.itertext()))
                        for n in iter_children(node, "award-id")
                    ],
                    [
                        a.author_id
                        for a in authors.values()
                        if a.author_id in recipients
                    ],
                    value,
                    path,
                )
            )
    return {k: [asdict(row) for row in rows] for k, rows in records.items()}, labels


def _journal_meta(root: ET.Element) -> ET.Element | None:
    front = first_child(root, "front")
    return first_descendant(front, "journal-meta")


def _article_id(article_meta: ET.Element | None, pub_id_type: str) -> str:
    for node in iter_children(article_meta, "article-id"):
        if normalize_text(str(node.get("pub-id-type") or "")).lower() == pub_id_type:
            return normalize_text("".join(node.itertext()))
    return ""


def _publication_dates(article_meta: ET.Element | None) -> list[PublicationDate]:
    dates = []
    for node in iter_children(article_meta, "pub-date"):
        raw_kind = str(
            node.get("pub-type")
            or node.get("date-type")
            or node.get("publication-format")
            or "unspecified"
        )
        kind = {"epub": "online", "ppub": "print", "electronic": "online"}.get(
            raw_kind, raw_kind
        )
        parts = [
            normalize_text(child_text(node, key)) for key in ("year", "month", "day")
        ]
        year, month, day = parts
        months = {
            name.casefold(): index
            for names in (calendar.month_name, calendar.month_abbr)
            for index, name in enumerate(names)
            if name
        }
        month_number = months.get(month.casefold().rstrip(".")) or (
            int(month) if month.isdecimal() else None
        )
        if year and month_number and 1 <= month_number <= 12:
            parts[1] = f"{month_number:02d}"
            if day.isdecimal():
                parts[2] = day.zfill(2)
        value = "-".join(part for part in parts if part)
        dates.extend(publication_date(kind, value, "jats:pub-date:" + raw_kind))
    return dates


def _license_urls(article_meta: ET.Element | None) -> list[str]:
    urls: list[str] = []
    permissions = first_child(article_meta, "permissions")
    if permissions is None:
        return urls
    for node in permissions.iter():
        if xml_local_name(node.tag) not in {"license", "ext-link"}:
            continue
        href = _href(node)
        if href and href not in urls:
            urls.append(href)
    return urls


def extract_jats_metadata(
    root: ET.Element,
    *,
    base_metadata: Mapping[str, Any] | None = None,
    source_url: str = "",
) -> dict[str, Any]:
    base = dict(base_metadata or {})
    article_meta = _article_meta(root)
    journal_meta = _journal_meta(root)
    title_group = first_child(article_meta, "title-group")
    title = _text_from_first_descendant(title_group, "article-title") or normalize_text(
        render_inline_text(first_child(article_meta, "article-title"))
    )
    response_doi = normalize_doi(_article_id(article_meta, "doi"))
    doi = response_doi or normalize_doi(str(base.get("doi") or ""))
    journal_title = _text_from_first_descendant(journal_meta, "journal-title")
    article_type = normalize_text(
        str(root.get("article-type") or base.get("article_type") or "")
    )

    metadata = dict(base)
    metadata.update(
        {
            "title": title or normalize_text(str(base.get("title") or "")) or None,
            "doi": doi or normalize_doi(str(base.get("doi") or "")) or None,
            "journal_title": journal_title
            or normalize_text(str(base.get("journal_title") or ""))
            or None,
            "publication_dates": [
                *_publication_dates(article_meta),
                *(base.get("publication_dates") or []),
            ],
            "relations": [
                *(base.get("relations") or []),
                *[
                    {
                        "kind": node.get("related-article-type") or "unspecified",
                        "doi": normalize_doi(_href(node).removeprefix("info:doi/")),
                        "source": "jats:related-article",
                    }
                    for node in iter_descendants(article_meta, "related-article")
                    if _href(node)
                    and (
                        node.get("ext-link-type") == "doi"
                        or _href(node).startswith("info:doi/")
                    )
                ],
            ],
            "authors": list(base.get("authors") or []),
            "abstract": normalize_text(str(base.get("abstract") or "")) or None,
            "landing_page_url": normalize_text(
                str(base.get("landing_page_url") or source_url or "")
            )
            or None,
            "license_urls": list(
                dict.fromkeys(
                    [
                        *list(base.get("license_urls") or []),
                        *_license_urls(article_meta),
                    ]
                )
            ),
            "references": list(base.get("references") or []),
            "article_type": article_type or None,
            "identity_evidence": {
                key: value
                for key, value in {
                    "doi": response_doi or None,
                    "title": title or None,
                }.items()
                if value
            },
        }
    )
    return metadata
