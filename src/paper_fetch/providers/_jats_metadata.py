"""JATS metadata."""

from __future__ import annotations

import calendar
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from typing import Any

from ..publication_dates import PublicationDate, publication_date
from ..publisher_identity import normalize_doi
from ..utils import dedupe_authors, normalize_text
from ._article_markdown_common import (
    child_text,
    first_child,
    first_descendant,
    iter_children,
    iter_descendants,
    render_inline_text,
)
from ._article_markdown_jats_blocks import (
    _href,
    _render_paragraph_texts,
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
            return normalize_text(" ".join(item for item in (given, surname) if item))
    return normalize_text(
        child_text(contrib, "collab") or child_text(contrib, "collaboration")
    )


def extract_jats_authors(root: ET.Element) -> list[str]:
    authors: list[str] = []
    for contrib in iter_descendants(root, "contrib"):
        contrib_type = normalize_text(str(contrib.get("contrib-type") or "")).lower()
        if contrib_type and contrib_type != "author":
            continue
        name = _extract_contrib_name(contrib)
        if name:
            authors.append(name)
    return dedupe_authors(authors)


def _article_meta(root: ET.Element) -> ET.Element | None:
    front = first_child(root, "front")
    return first_descendant(front, "article-meta")


def _attribution(meta):
    from collections import defaultdict

    from ..models.attribution import (
        AffiliationRecord,
        AuthorNoteRecord,
        AuthorRecord,
        ContributionRecord,
        FundingRecord,
    )

    owners: dict[str, list[AuthorRecord]] = defaultdict(list)
    authors: list[AuthorRecord] = []
    for node in iter_descendants(meta, "contrib"):
        if node.get("contrib-type", "author") != "author" or not (
            display := _extract_contrib_name(node)
        ):
            continue
        order = len(authors)
        key = node.get("id") or f"author-{order + 1}"
        author = AuthorRecord(
            key,
            display,
            order,
            source_selector="#" + key if node.get("id") else f"contrib[{order + 1}]",
        )
        author.identifiers = [
            render_inline_text(n) for n in iter_children(node, "contrib-id")
        ]
        authors.append(author)
        for ref in iter_descendants(node, "xref"):
            for target in ref.get("rid", "").split():
                if author not in owners[target]:
                    owners[target].append(author)
    affiliations = []
    for i, node in enumerate(iter_descendants(meta, "aff"), 1):
        key = node.get("id") or f"aff[{i}]"
        affiliations.append(
            AffiliationRecord(
                key, child_text(node, "label") or None, render_inline_text(node), key
            )
        )
        for author in owners[key]:
            author.affiliation_ids.append(key)
    notes: list[AuthorNoteRecord] = []
    contributions: list[AuthorNoteRecord] = []
    for group in iter_descendants(meta, "author-notes"):
        for node in group:
            role = node.get("fn-type", node.tag.rsplit("}", 1)[-1])
            key = node.get("id") or f"note-{len(notes) + len(contributions) + 1}"
            contribution = role in {"con", "contribution", "contrib"}
            for author in owners[key]:
                (author.contribution_ids if contribution else author.note_ids).append(
                    key
                )
            cls = ContributionRecord if contribution else AuthorNoteRecord
            (contributions if contribution else notes).append(
                cls(
                    key,
                    role,
                    [a.author_id for a in owners[key]],
                    render_inline_text(node),
                    [_href(n) for n in node.iter() if _href(n)],
                    key,
                )
            )
    funding = []
    for i, group in enumerate(iter_descendants(meta, "award-group"), 1):
        key = group.get("id") or f"award-{i}"
        recipients = {
            id
            for n in iter_descendants(group, "principal-award-recipient")
            for ref in n.iter()
            for id in ref.get("rid", "").split()
        }
        funding.append(
            FundingRecord(
                key,
                child_text(group, "funding-source") or None,
                [render_inline_text(n) for n in iter_children(group, "award-id")],
                [a.author_id for a in authors if a.author_id in recipients],
                render_inline_text(group),
                key,
            )
        )
    from dataclasses import asdict

    records: dict[str, Any] = dict(
        author_records=authors,
        affiliations=affiliations,
        author_notes=notes,
        contributions=contributions,
        funding=funding,
    )
    return {k: [asdict(a) for a in group] for k, group in records.items() if group}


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
    for node in iter_descendants(permissions, "ext-link"):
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
    abstract_node = first_child(article_meta, "abstract")
    abstract_text = normalize_text("\n\n".join(_render_paragraph_texts(abstract_node)))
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
            **_attribution(article_meta),
            "authors": extract_jats_authors(root) or list(base.get("authors") or []),
            "abstract": abstract_text
            or normalize_text(str(base.get("abstract") or ""))
            or None,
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
