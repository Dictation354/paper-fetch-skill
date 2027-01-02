"""Discover publisher material controls before selecting downloads or asset scope."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree.ElementTree import Element

from bs4 import Tag

from .source_ledger import SourceRef, walk_elements
from .xml_nodes import xml_local_name


@dataclass(frozen=True, slots=True)
class AttachmentEntry:
    source: SourceRef
    rule: str
    # Used only in memory. URLs (including signatures) are never issue locations.
    targets: tuple[str, ...] = field(repr=False)
    equivalent_to: SourceRef | None = None
    material_fields: Callable[[AttachmentEntry, dict[str, Any]], None] | None = field(
        default=None, repr=False, compare=False
    )
    # Original click locations of aliases bound to this control, in source order.
    alias_hrefs: tuple[str, ...] = field(default=(), repr=False, kw_only=True)
    # Runtime only. Derive material headings and file names from the original node.
    control: Tag | Element | Mapping[str, Any] | None = field(
        default=None, repr=False, compare=False
    )


@dataclass(frozen=True, slots=True)
class AttachmentDisposition:
    source: SourceRef
    state: str
    rule: str
    target: str


@dataclass(frozen=True, slots=True)
class AttachmentCandidateLedger:
    entries: tuple[AttachmentDisposition, ...]
    discovery_complete: bool


MATERIAL_HEADINGS = {
    "electronic supplementary material",
    "extended data",
    "extended data figures and tables",
    "source data",
    "supplementary information",
    "supplementary material",
    "supplementary materials",
    "supplemental material",
    "supplementary data",
    "supporting information",
    "supporting materials",
}
_SCOPES = {
    "supplementary",
    "supplementary-information",
    "supplementary-material",
    "supplementary-materials",
    "supporting-information",
    "multimedia-files",
    "multimedia",
}


def attachment_scope(link: Tag) -> str:
    for node in link.parents:
        if (
            node.get("id") in _SCOPES
            or _SCOPES.intersection(node.get("class", []))
            or node.get("data-paper-fetch-section-kind") == "supplementary"
        ):
            return "supplementary"
        if node.name in ("section", "div"):
            label = node.get("data-title") or node.get("aria-label")
            if not label:
                heading = node.find(["h2", "h3", "h4"], recursive=False)
                label = heading.get_text(" ", strip=True) if heading else ""
            key = " ".join(str(label).casefold().split())
            if key in MATERIAL_HEADINGS:
                return key
    return ""


def _html_role(
    link: Tag,
    source_url: str,
    classifier: Callable[[Tag, str], tuple[str, str] | None],
) -> tuple[str, str] | None:
    href = str(link.get("href") or "").strip()
    if href.startswith("#") or (not href and link.get("role") == "button"):
        return None
    url = urlsplit(urljoin(source_url, href))
    path = unquote(url.path)
    if url.fragment and url.path == urlsplit(source_url).path:
        return None
    if url.hostname in {"doi.org", "dx.doi.org"} and unquote(
        urlsplit(source_url).path
    ).casefold().endswith(path.casefold()):
        return None
    return classifier(link, source_url)


def material_section_role(link: Tag, source_url: str) -> tuple[str, str] | None:
    """Recognize an explicit material link or file control in a named section."""
    if link.get("ref-type") == "supplementary-material":
        return "attachment", "publisher.material"
    path = unquote(
        urlsplit(urljoin(source_url, str(link.get("href") or "").strip())).path
    )
    if (
        link.has_attr("download")
        or "downloadsupplement" in path.casefold().split("/")
        or re.search(r"/s\d+$", path)
        or re.search(r"\.[a-z0-9]{1,8}$", path, re.I)
    ) and attachment_scope(link):
        return "attachment", "publisher.material_section"
    return None


def jats_attachments(
    root: Element, url: str, resource: str
) -> Iterator[AttachmentEntry]:
    for path, node in walk_elements(root):
        name = xml_local_name(node.tag)
        href = node.get("{http://www.w3.org/1999/xlink}href") or node.get("href")
        ref = SourceRef(resource, path, "attachment")
        if name not in {
            "supplementary-material",
            "inline-supplementary-material",
            "graphic",
            "media",
            "ext-link",
        }:
            continue
        if not re.search(r"/(?:inline-)?supplementary-material\[", path):
            continue
        if re.search(r"/(?:caption|attrib|permissions|long-desc|alt-text)\[", path):
            continue
        if not href:
            continue
        resolved = (
            "https://doi.org/" + href[9:]
            if href.startswith("info:doi/")
            else urljoin(url, href)
        )
        yield AttachmentEntry(ref, "jats.material", (href, resolved), control=node)


def document_aliases(sources, primary, provider, rule, material_key):
    """Pair only unique, identical download rows across hydration."""
    resource = "subresources/main-document.html"
    original = sources.attachment_entries(provider, resource)
    rows = defaultdict(list)
    for entry in primary:
        if entry.rule == rule:
            rows[material_key(entry)].append(entry.source)
    counts = Counter(material_key(e) for e in original if e.rule == rule)
    paired = []
    for entry in original:
        if entry.rule == rule:
            key = material_key(entry)
            if counts[key] == 1 and len(rows[key]) == 1:
                entry = replace(entry, equivalent_to=rows[key][0])
        paired.append(entry)
    sources.attachments[resource] = tuple(paired)
    return [e for e in paired if e.equivalent_to]


def discover_attachments(
    root: Tag | Element | Mapping[str, Any] | bytes,
    *,
    provider: str,
    source_url: str,
    resource_id: str = "primary",
) -> tuple[AttachmentEntry, ...]:
    """Enumerate publisher-owned file and index controls, including excluded material."""
    from ..providers._registry import optional_provider_bundle

    bundle = optional_provider_bundle(provider)
    if isinstance(root, bytes):
        return ()
    if isinstance(root, Mapping):
        if bundle and bundle.json_attachments:
            return tuple(bundle.json_attachments(root, source_url, resource_id))
        return ()
    if isinstance(root, Element):
        if provider == "jats":
            return tuple(jats_attachments(root, source_url, resource_id))
        if bundle and bundle.xml_attachments:
            return tuple(bundle.xml_attachments(root, source_url, resource_id))
        return ()
    if not isinstance(root, Tag):
        return ()
    entries: list[AttachmentEntry] = []
    references: dict[int, str] = {}
    owners: dict[str, list[int]] = {}
    file_controls: dict[tuple[str, str], SourceRef] = {}
    classifier = (
        bundle.attachment_role
        if bundle and bundle.attachment_role
        else material_section_role
    )
    for path, link in walk_elements(root):
        if not isinstance(link, Tag):
            continue
        if (
            bundle
            and bundle.unavailable_material
            and bundle.unavailable_material(link, source_url)
        ):
            entries.append(
                AttachmentEntry(
                    SourceRef(resource_id, path, "attachment"),
                    "unavailable_material",
                    (),
                    material_fields=bundle.material_fields,
                    control=link,
                )
            )
            continue
        if link.name != "a":
            continue
        role = _html_role(link, source_url, classifier)
        if not role:
            continue
        kind, rule = role
        href = str(link.get("href") or "").strip()
        absolute = urljoin(source_url, href)
        targets: tuple[str, ...] = (
            (absolute, href)
            if href and urlsplit(absolute).scheme in {"https", "http"}
            else ()
        )
        if bundle and bundle.attachment_alias:
            if group := bundle.attachment_alias(link, absolute, rule):
                key, is_reference = group
                if is_reference:
                    references[len(entries)] = key
                else:
                    owners.setdefault(key, []).append(len(entries))
        ref = SourceRef(resource_id, path, kind)
        equivalent = None
        if targets and bundle and bundle.attachment_identity:
            if identity := bundle.attachment_identity(link, absolute, rule):
                targets = tuple(dict.fromkeys((*targets, identity[1])))
                owner = file_controls.setdefault(identity, ref)
                if owner != ref:
                    equivalent = owner
        entries.append(
            AttachmentEntry(
                ref,
                rule,
                targets,
                equivalent,
                material_fields=bundle.material_fields if bundle else None,
                control=link,
            )
        )
    for index, key in references.items():
        matches = owners.get(key, [])
        if len(matches) == 1:
            control = entries[matches[0]]
            alias = entries[index]
            entries[index] = replace(alias, equivalent_to=control.source)
            # Either official address binds this control, preserving each location.
            hrefs = control.alias_hrefs
            if isinstance(alias.control, Tag) and alias.targets:
                href = str(alias.control["href"])
                if href not in hrefs:
                    hrefs = (*hrefs, href)
            entries[matches[0]] = replace(
                control,
                targets=tuple(dict.fromkeys(control.targets + alias.targets)),
                alias_hrefs=hrefs,
            )
    return tuple(entries)
