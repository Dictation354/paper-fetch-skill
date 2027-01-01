"""Read each reference once, keeping parallel representations within the same citation."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from xml.etree.ElementTree import Element

from ..extraction.references import reference_entry
from ..extraction.rich_text import read_blocks, read_inline, source_ref
from ..extraction.source_ledger import local_name
from ..models.segments import Paragraph, Segment
from ..publisher_identity import doi_in_text
from ..utils import normalize_text
from ._article_markdown_common import child_text, iter_children, iter_descendants
from ._article_markdown_jats_blocks import _href
from ._jats_metadata import _text_from_first_descendant
from ._reference_doi import reference_doi, reference_doi_match

_CITATIONS = {"citation", "element-citation", "mixed-citation", "nlm-citation"}


def _reference_parts(ref: Element) -> Iterator[tuple[Element, ...]]:
    for child in iter_children(ref):
        name = local_name(child)
        if name in _CITATIONS or name == "note":
            yield (child,)
        elif name == "citation-alternatives":
            versions: dict[str, list[Element]] = {}
            for version in iter_children(child):
                if local_name(version) in _CITATIONS:
                    lang = version.get("{http://www.w3.org/XML/1998/namespace}lang", "")
                    versions.setdefault(lang, []).append(version)
            for group in versions.values():
                # Empty presentation shells cannot displace a populated citation.
                yield tuple(
                    sorted(
                        group,
                        key=lambda n: (
                            not "".join(n.itertext()).strip(),
                            local_name(n) != "mixed-citation",
                        ),
                    )
                )


def _identifier(group: tuple[Element, ...]) -> tuple[str | None, str | None]:
    for item in group:
        for node in iter_descendants(item, "pub-id"):
            if node.get("pub-id-type", "").lower() == "doi":
                value = "".join(node.itertext()).strip()
                if doi := reference_doi(value, structured=True):
                    return value, doi
        for link in iter_descendants(item, "ext-link"):
            if (value := _href(link)) and (
                doi := reference_doi(value, structured=True)
            ):
                return value, doi
    for item in group:
        if match := reference_doi_match("".join(item.itertext())):
            value = doi_in_text(match[0])
            return value, reference_doi(value)
    return None, None


def _publication_year(
    group: tuple[Element, ...], label: str, provider: str
) -> str | None:
    for item in group:
        for field in iter_descendants(item, "year"):
            if value := normalize_text("".join(field.itertext())):
                return value
    if not group or local_name(group[0]) != "mixed-citation":
        return None
    # Years in study periods, page ranges, links and access dates do not
    # identify a work. Use only publication slots in the printed style.
    from ._registry import optional_provider_bundle

    bundle = optional_provider_bundle(provider)
    if bundle and bundle.jats_publication_year:
        return bundle.jats_publication_year(group[0], label)
    return None


def extract_jats_references(
    root: Element, *, provider: str, source_url: str = ""
) -> list[dict[str, Any]]:
    from ._registry import optional_provider_bundle

    bundle = optional_provider_bundle(provider)
    references = []
    for index, ref in enumerate(iter_descendants(root, "ref"), 1):
        parts = list(_reference_parts(ref)) or [(ref,)]
        primary = next((group for group in parts if local_name(group[0]) != "note"), ())
        label = normalize_text(child_text(ref, "label"))
        year = _publication_year(primary, label, provider)
        blocks: list[Segment] = []
        for group in parts:
            part = group[0]
            if local_name(part) == "note" or part is ref:
                blocks.extend(
                    read_blocks(
                        part,
                        source_url=source_url,
                        xml_blocks={"label": lambda node, out: None},
                    )
                )
            else:
                content = read_inline(part, source_url=source_url)
                if content:
                    blocks.append(Paragraph(source_ref(part, "citation"), content))
        if not blocks:
            continue
        if (
            bundle
            and bundle.jats_mixed_citation_label
            and primary
            and local_name(primary[0]) == "mixed-citation"
        ):
            label = bundle.jats_mixed_citation_label(label)
        else:
            label = label or str(index)
        raw, doi = _identifier(primary)
        title = next(
            (
                value
                for field in ("article-title", "chapter-title", "source")
                for item in primary
                if (value := _text_from_first_descendant(item, field))
            ),
            "",
        )
        references.append(
            reference_entry(
                tuple(blocks),
                source=source_ref(ref, "reference"),
                label=label,
                raw_identifier=raw,
                doi=doi,
                title=title,
                year=year,
            )
        )
    return references
