"""Atypon paired article declarations and table wrappers for Science and PNAS."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from typing import Any
from urllib.parse import urljoin, urlsplit

from bs4 import Tag

from ...extraction.html.shared import source_selector
from ...extraction.rich_text import read_blocks, source_ref
from ...extraction.source_ledger import current_sources
from ...extraction.source_objects import read_table_fields
from ...models.objects import ObjectOrigin
from .._attribution import declaration_role, linked_attribution


def _author_cards(article: Tag):
    for card in article.select("#tab-contributors [property=author]"):
        header = card.select_one(":scope > .heading")
        if not header:
            continue
        display = " ".join(
            n.get_text(strip=True)
            for n in header.select("[property=givenName], [property=familyName]")
        )
        yield card, header, display, []


def _contributor_fields(article, inline_statements):
    for node in article.select(
        "#tab-contributors [property=author] .heading a[property=email][href], "
        "#tab-contributors [property=author] .affiliations, "
        "#tab-contributors .core-credits, #tab-contributors .core-authors-notes [role=paragraph], "
        "#tab-contributors .author-notes [role=paragraph], "
        "#tab-contributors .core-funding [role=paragraph], #acknowledgments [role=paragraph]"
    ):
        classes = node.get("class", [])
        if "affiliations" in classes:
            for address in node.select("[property=affiliation]") or [node]:
                yield "affiliation", address, address
        elif node.get("property") == "email":
            yield "contact", node, node
        elif "core-credits" in classes:
            yield "contribution", node, node
        elif node.find_parent(class_="core-funding"):
            yield "funding", node, node
        elif node.find_parent(id="tab-contributors"):
            if re.fullmatch(r"cor\d+", node.get("id", "")) and any(
                a["href"].startswith("mailto:")
                or (
                    urlsplit(a["href"]).path == "/cdn-cgi/l/email-protection"
                    and a.select_one(":scope > span.__cf_email__[data-cfemail]")
                )
                for a in node.select("a[href]")
            ):
                yield "correspondence", node, node
            else:
                yield "author_note", node, node
        elif node.parent.get("id") == "acknowledgments":
            if inline_statements:
                yield from inline_statements(node)
        elif role := declaration_role(node):
            yield role, node, node


def contributor_attribution(article: Tag, url: str, *, inline_statements=None) -> dict:
    return linked_attribution(
        url, _author_cards(article), _contributor_fields(article, inline_statements)
    )


def _paragraph_signature(node: Tag) -> tuple:
    """A panel mirror must preserve ordered inline structure and all targets."""
    return tuple(
        (
            child.name,
            child.get("href"),
            child.get("src"),
            child.get("alt"),
            _paragraph_signature(child),
        )
        if isinstance(child, Tag)
        else str(child)
        for child in node.children
    )


def retain_collateral_statements(
    article: Tag, *, is_license_notice: Callable[[Tag], bool]
) -> list[Tag]:
    """Reconcile each mirrored paragraph before changing the primary article."""
    out = []
    selector = 'p, [role="paragraph"]'
    originals: Counter = Counter()
    for owner in article.select(
        "#data-availability, .core-data-availability, #acknowledgments, #acknowledgements"
    ):
        if owner.find_parent(id="core-collateral-info"):
            continue
        is_data = owner.get("id") not in {"acknowledgments", "acknowledgements"}
        originals.update(
            (is_data, _paragraph_signature(n)) for n in owner.select(selector)
        )
    for panel in article.select(
        "#core-collateral-info #tab-information > :is(.core-acknowledgments,.core-data-availability,.core-copyright)"
    ):
        classes = panel.get("class", [])
        policy = "core-copyright" in classes
        availability = "core-data-availability" in classes
        for node in panel.select(selector):
            if policy:
                if not is_license_notice(node):
                    continue
            else:
                key = (availability, _paragraph_signature(node))
                if not originals[key]:
                    continue
                originals[key] -= 1
            node.decompose()
        for section in [*reversed(panel.select("section")), panel]:
            if not any(
                child.name not in {"h4", "h5", "h6"}
                if isinstance(child, Tag)
                else str(child).strip()
                for child in section.children
            ):
                section.decompose()
        if panel.parent:
            panel["data-paper-fetch-section-kind"] = (
                "data_availability" if availability else "back_matter"
            )
            out.append(panel)
    return out


def figure_label(figure: Tag) -> Tag | None:
    wrapper = figure.find_parent(class_="figure-wrap")
    label = wrapper.select_one(":scope > header > .label") if wrapper else None
    return label or figure.select_one(":scope > figcaption > .label")


def _slot(key: str, role: str) -> Tag:
    return Tag(
        name="div",
        attrs={
            "data-paper-fetch-object-key": key,
            "data-paper-fetch-object-role": role,
        },
    )


def prepare_tables(
    root: Tag,
    source_url: str,
    *,
    table_label: Callable[[Tag], Tag | None] = figure_label,
) -> None:
    """Keep each label, caption, grid and note in the source's own position."""
    sources = current_sources.get()
    assert sources is not None
    for owner in root.select("figure.table"):
        tables = [
            table for table in owner.select("table") if not table.find_parent("table")
        ]
        image = owner.select_one("img[src]") if not tables else None
        if image is None and not tables:
            continue
        key = source_selector(owner)
        region = (
            "supplementary"
            if owner.find_parent(
                attrs={"data-paper-fetch-section-kind": "supplementary"}
            )
            else "body"
        )
        ref = source_ref(owner, "definition")
        origins = [ObjectOrigin(ref, region, None, "definition")]
        row: dict[str, Any] = {
            "kind": "table",
            "origins": origins,
            "anchor_key": key,
            "section": region,
            "reference_targets": [str(owner["id"])] if owner.get("id") else [],
        }
        if image is not None:
            from ...extraction.source_objects import image_targets

            origins.append(
                ObjectOrigin(source_ref(image, "image"), region, None, "image")
            )
            row.update(
                url=urljoin(source_url, str(image["src"])),
                source_alt=image.get("alt"),
                binding_status="bound",
                table_body_status="no_structured_source",
                **image_targets(image, source_url),
            )
        else:
            read_table_fields(owner, ref, source_url, row=row)

        caption = owner.find("figcaption", recursive=False)
        label = table_label(owner)
        if label:
            heading = label.get_text(" ", strip=True)
            origins.append(
                ObjectOrigin(source_ref(label, "label"), region, None, "label")
            )
            if label.find_parent("figcaption") is None:
                label.replace_with(_slot(key, "table"))
            else:
                label.decompose()
                assert caption is not None
                caption.insert_before(_slot(key, "table"))
            row["heading"] = heading
        if notes := owner.select_one(":scope > .notes, :scope > figcaption > .notes"):
            note_ref = source_ref(notes, "table_note")
            origins.append(ObjectOrigin(note_ref, region, None, "note"))
            row["notes"] = read_blocks(notes, note_ref, source_url=source_url)
            if (
                caption
                and notes.parent is caption
                and not caption.select_one(":scope > .caption")
            ):
                notes.decompose()
                caption.insert_after(_slot(key, "note"))
            else:
                notes.replace_with(_slot(key, "note"))
        if caption:
            content = caption.select_one(":scope > .caption") or caption
            caption_ref = source_ref(content, "caption")
            origins.append(ObjectOrigin(caption_ref, region, None, "caption"))
            row["rich_caption"] = read_blocks(
                content, caption_ref, source_url=source_url
            )
            row["caption_bound"] = bool(row["rich_caption"])
            content.replace_with(_slot(key, "caption"))
        if image is not None:
            image.replace_with(_slot(key, "image"))
        else:
            tables[0].replace_with(_slot(key, "table_body"))
            for other in tables[1:]:
                other.decompose()
        owner.name = "div"
        owner["data-paper-fetch-nonprose"] = "1"
        sources.objects.append(row)
