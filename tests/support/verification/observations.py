"""Source-side observations. No provider, model builder or renderer is used here."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterator
from copy import deepcopy
from dataclasses import dataclass, replace
from typing import TypeAlias
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree.ElementTree import Element

from bs4 import Comment, Tag

from paper_fetch.extraction.source_ledger import (
    DocumentSources,
    Resource,
    SourceRef,
)

from .fidelity import Checks
from .fidelity_templates import latexml_cell_lines, latexml_grid
from .formula_fidelity import is_source_display
from .source_coverage import source_elements
from .source_facts import ExpectedObject, Fact

Node: TypeAlias = Tag | Element
_XLINK = "{http://www.w3.org/1999/xlink}href"


def name(node: Node) -> str:
    return node.name if isinstance(node, Tag) else node.tag.split("}")[-1]


def text(node: Node) -> str:
    value = node.get_text() if isinstance(node, Tag) else "".join(node.itertext())
    return " ".join(value.split())


def descendants(node: Node) -> Iterator[Node]:
    if isinstance(node, Tag):
        yield from node.find_all(True)
    else:
        it = node.iter()
        next(it)
        yield from it


def _href(node: Node) -> str:
    return str(node.get(_XLINK) or node.get("href") or "")


def _grid_targets(node: Tag) -> tuple[tuple[str, str], ...]:
    marks = []
    for item in descendants(node):
        tag = name(item)
        if tag in {"sub", "sup", "inf", "superscript", "subscript"}:
            marks.append(
                ("sup" if tag in ("sup", "superscript") else "sub", text(item))
            )
        elif (
            tag in {"a", "ext-link", "inter-ref"}
            and _href(item)
            and _href(item) != "javascript:;"
        ):
            marks.append(("link", unquote(_href(item))))
        elif tag == "a" and (
            target := item.get("ref-data-modal-source-id")
            or item.get("data-modal-source-id")
        ):
            marks.extend(("rid", rid) for rid in str(target).split())
        elif (
            tag == "a"
            and item.get("data-open")
            and item.get("reveal-id") == item.get("data-open")
        ):
            value = str(item.get("data-open"))
            ids = value.split() if "xref-bibr" in item.get("class", ()) else [value]
            marks.extend(("rid", rid) for rid in ids)
        elif tag in {"xref", "cross-ref"}:
            marks.extend(
                ("rid", rid)
                for rid in str(item.get("rid") or item.get("refid") or "").split()
            )
        elif (
            tag == "span"
            and "inline-formula" in item.get("class", ())
            and not item.find(True)
            and (match := re.fullmatch(r"\|(\$.*\$)\|", item.get_text(), re.S))
        ):
            marks.append(("formula", match[1]))
        elif tag == "inline-formula" and item.select_one(
            ":scope > tex-math[notation=LaTeX]:only-child"
        ):
            marks.append(("formula", item.get_text()))
        elif tag in {
            "inline-formula",
            "disp-formula",
            "math",
            "inline-equation",
            "display-equation",
        }:
            if tag == "math":
                tree = ",".join(name(c) for c in descendants(item))
                marks.append(("formula", tree + ":" + text(item)))
            elif not any(name(c) == "math" for c in descendants(item)):
                marks.append(("formula", text(item)))
    return tuple(marks)


def primary_citation(entry: Element) -> tuple[Element, ...]:
    """Only the first work can own the fields of a compound reference."""
    for child in entry:
        if name(child) == "citation-alternatives":
            if not len(child):
                continue
            language = "{http://www.w3.org/XML/1998/namespace}lang"
            return tuple(v for v in child if v.get(language) == child[0].get(language))
        if name(child) in {
            "mixed-citation",
            "element-citation",
            "nlm-citation",
            "citation",
        }:
            return (child,)
    return (entry,)


def _metadata(node: Node, path: str, resource: Resource) -> Iterator[Fact]:
    def fact(
        role: str, value: str, owner: str = "", links: tuple[str, ...] = ()
    ) -> Fact:
        return Fact(SourceRef(resource.resource_id, path, role), value, owner, links)

    tag = name(node)
    if tag == "meta" and isinstance(node, Tag):
        key = str(
            node.get("name") or node.get("property") or node.get("http-equiv") or ""
        ).lower()
        value = " ".join(str(node.get("content") or "").split())
        if not value:
            return
        if key in {"citation_keyword", "citation_keywords", "keywords"}:
            terms = value.split(",") if key == "keywords" else [value]
            for index, term in enumerate(terms):
                if term.strip():
                    yield Fact(
                        SourceRef(resource.resource_id, path, "keyword", index),
                        term.strip(),
                        key,
                    )
            return
        if key == "dc.type" and value.casefold() == "text":
            # DCMI Text describes the medium, not an article category.
            return
        field = {
            "citation_title": "title",
            "dc.title": "title",
            "citation_journal_title": "journal",
            "prism.publicationname": "journal",
            "citation_doi": "identifier",
            "citation_author": "author_name",
            "citation_article_type": "article_type",
            "dc.type": "article_type",
            "citation_date": "date",
            "citation_publication_date": "date",
            "citation_online_date": "date",
            "citation_cover_date": "date",
            "dc.date.issued": "date",
            "dc.date.created": "date",
            "dc.date": "date",
            "prism.publicationdate": "date",
            "publish_date": "date",
            "article:published_time": "date",
        }.get(key)
        if field:
            owner = key if field in {"title", "journal", "date", "article_type"} else ""
            yield fact(field, value, owner)
        elif key == "dc.relation" and (
            link := re.fullmatch(
                r"(?:https?://(?:dx\.)?doi\.org/)?(10\.\d+/\S+)", value, re.I
            )
        ):
            yield fact("relation", link[1], key)
        elif key == "dc.rights" and value.startswith(("https://", "http://")):
            yield fact("license", value, key)
    if isinstance(node, Tag):
        if tag == "a" and re.match(
            r"https?://creativecommons\.org/licenses/", _href(node)
        ):
            owners = list(node.parents)
            ids = {t.get("id") for t in owners}
            classes = {c for t in owners for c in t.get("class", [])}
            if (
                urlsplit(resource.url).hostname == "pubs.rsc.org"
                and not text(node)
                and node.select_one("img.license-icon")
                and node.parent.css.match(".license-icon-wrap")
                and (badge := node.parent.parent).css.match(
                    ".license-creative-commons.hide"
                )
                and badge.parent.css.match(
                    ".metadata-copyright, .permissionstatement-section-wrapper"
                )
                and (statement := badge.find_previous_sibling())
                and statement.css.match(".license")
                and any(
                    text(anchor)
                    for anchor in statement.select(
                        ":scope > .license-p a[href^='https://creativecommons.org/licenses/']"
                    )
                )
            ):
                # The RSC badge is a second, stock rendering, not a second grant.
                return
            if (
                ids & {"rightslink-content", "html-copyright"}
                or "tab-information" in ids
                and "core-copyright" in classes
                or "license" in classes
                and classes & {"license-p", "license-icon-wrap"}
                or "acs-combined-copyright-license" in classes
                or "article" in ids
                and "content-meta-license" in classes
                and any(
                    parent.find("h1", class_="content-title", recursive=False)
                    for parent in owners
                )
                or {"permissionstatement-section-wrapper", "copyright"} <= classes
                or {"doi-access-wrapper", "article-citation"} <= classes
                or {"accessIcon", "license-link"} <= classes
                or "contributor-note" in classes
                and node.find_parent("contributor-notes")
                or {"article-content", "media-body"} <= classes
            ):
                yield fact(
                    "license",
                    _href(node),
                    "html-copyright" if "html-copyright" in ids else "",
                )
        if tag == "li" and node.has_attr("data-bib-id"):
            bullet = node.select_one(":scope > .bullet")
            if bullet:
                yield fact("reference_label", text(bullet), str(node["data-bib-id"]))
        if (
            tag == "a"
            and re.match(r"^https?://(?:dx\.)?doi\.org/", _href(node), re.I)
            and node.find_parent(
                class_=["reference", "c-article-references__item", "ref", "citation"]
            )
        ):
            doi = unquote(_href(node).split("/", 3)[-1])
            group = node.find_parent(
                class_=["citations", "c-article-references__item", "reference", "ref"]
            )
            anchor = (
                str(group.get("data-counter") or group.get("id") or "") if group else ""
            )
            yield fact("doi", doi, anchor, (doi.lower(),))
        return
    parent = path.rsplit("/", 2)[-2].split("[")[0]
    if parent == "coredata":
        role = {
            "doi": "identifier",
            "title": "core_title",
            "publicationName": "journal",
            "pubType": "article_type",
            "coverDate": "cover_date",
            "openaccessUserLicense": "license",
        }.get(tag)
        if role and text(node):
            yield fact(role, text(node))
    if parent == "head" and tag == "title":
        yield fact("title", text(node))
    if tag == "keyword" and parent == "keywords":
        yield fact("keyword", text(node))
    if parent == "author-group" and "/editors[" not in path:
        if tag in {"author", "collaboration"}:
            byline = " ".join(
                text(c)
                for key in ("given-name", "surname", "suffix")
                for c in node
                if name(c) == key
            )
            yield fact("author", byline or text(node), node.get("id", ""))
        elif tag == "affiliation":
            yield fact("affiliation", text(node), node.get("id", ""))
        elif tag in {"correspondence", "footnote"}:
            yield fact("author_note", text(node), node.get("id", ""))
    elif (
        parent == "author"
        and tag == "contributor-role"
        and "/author-group[" in path
        and "/editors[" not in path
    ):
        yield fact("contribution", text(node), node.get("id", ""))
    if tag == "grant-sponsor":
        yield fact("funding", text(node), node.get("id", ""))
    if tag == "grant-number":
        yield fact("award", text(node), node.get("refid") or node.get("rid", ""))
    if tag == "grant-num" and parent == "article-meta":
        yield fact("award", text(node), node.get("rid", ""))
    if "/article-meta[" in path:
        if tag == "article-title" and parent in {"title-group", "article-meta"}:
            yield fact("title", text(node))
        elif tag == "alt-title":
            yield fact("short_title", text(node), node.get("alt-title-type", ""))
        elif tag == "article-id":
            yield fact("identifier", text(node), node.get("pub-id-type", ""))
        elif tag == "contrib" and node.get("contrib-type", "author") in {
            "author",
            "editor",
        }:
            members = list(descendants(node))
            full_name = " ".join(
                text(m)
                for key in (
                    "given-names",
                    "given-name",
                    "surname",
                    "suffix",
                    "collab",
                    "collaboration",
                )
                for m in members
                if name(m) == key
            )
            author_id = node.get("id", "")
            relations = []
            for m in members:
                if name(m) == "contrib-id":
                    relations.append(
                        m.get("contrib-id-type", "id")
                        + ":"
                        + text(m).removeprefix("https://orcid.org/")
                    )
                elif name(m) == "xref":
                    relations.extend(
                        m.get("ref-type", "") + ":" + key
                        for key in m.get("rid", "").split()
                    )
            if node.get("equal-contrib") == "yes":
                relations.append("equal-contrib")
            if node.get("corresp") == "yes":
                relations.append("corresp")
            yield fact(
                node.get("contrib-type", "author"),
                full_name,
                author_id,
                tuple(relations),
            )
        elif tag == "aff":
            yield fact("affiliation", text(node), node.get("id", ""))
        elif parent == "author-notes":
            role = (
                "contribution"
                if node.get("fn-type") in {"con", "contribution", "contrib"}
                else "author_note"
            )
            yield fact(role, text(node), node.get("id", ""))
        elif tag == "role" and parent == "contrib":
            yield fact("contributor_role", text(node), node.get("id", ""))
        elif tag == "author-comment":
            role = (
                "contribution"
                if node.get("content-type") == "econtrib"
                else "author_note"
            )
            yield fact(role, text(node), node.get("id", ""))
        elif tag in {"award-group", "contract-sponsor"} or (
            tag == "funding-statement" and "/award-group[" not in path
        ):
            recipients = tuple(
                rid
                for n in descendants(node)
                if name(n) == "principal-award-recipient"
                for el in n.iter()
                for rid in el.get("rid", "").split()
            )
            yield fact("funding", text(node), node.get("id", ""), recipients)
        elif tag == "pub-date":
            parts = {name(c): text(c) for c in node}
            date = "-".join(
                parts[k].zfill(2) for k in ("year", "month", "day") if parts.get(k)
            )
            yield fact(
                "date",
                date,
                node.get("pub-type")
                or node.get("date-type")
                or node.get("publication-format", "unspecified"),
            )
        elif tag == "kwd":
            keyword_parts = [node.text or ""]
            for child in node:
                value = "".join(child.itertext())
                mark = name(child)
                if mark in {"sub", "sup"}:
                    value = f"<{mark}>{value}</{mark}>"
                elif mark == "italic":
                    value = f"*{value}*"
                keyword_parts.extend([value, child.tail or ""])
            yield fact("keyword", " ".join("".join(keyword_parts).split()))
        elif tag in {"license", "ext-link"} and "/permissions[" in path and _href(node):
            yield fact("license", _href(node))
        elif tag == "related-article":
            yield fact("relation", _href(node), node.get("related-article-type", ""))
    if tag == "journal-title" and "/journal-meta[" in path:
        yield fact("journal", text(node))
    if isinstance(node, Element) and tag == "ref" and "/ref-list[" in path:
        key = node.get("id", "")
        for child in node:
            if name(child) == "label":
                yield fact("reference_label", text(child), key)
        seen: dict[str, list[str]] = {}
        for member in (m for c in primary_citation(node) for m in c.iter()):
            if name(member) == "pub-id" and member.get("pub-id-type") == "doi":
                role = "doi"
            elif name(member) in {"article-title", "year"}:
                role = (
                    "reference_title"
                    if name(member) == "article-title"
                    else "reference_year"
                )
            else:
                continue
            value = text(member)
            values = seen.setdefault(role, [])
            if value and value not in values:
                yield Fact(
                    SourceRef(resource.resource_id, path, role, len(values)),
                    value,
                    key,
                    (value.lower(),) if role == "doi" else (),
                )
                values.append(value)


@dataclass(frozen=True, slots=True)
class Observation:
    facts: tuple[Fact, ...]
    objects: tuple[ExpectedObject, ...]
    equivalents: tuple[tuple[SourceRef, SourceRef], ...] = ()


def _springer_object(node: Tag, resource: Resource, path: str) -> ExpectedObject | None:
    """The page link belongs to the surrounding definition, even on HTTP failure."""
    if node.get("data-test") != "inline-table" and "c-article-table" not in node.get(
        "class", ()
    ):
        return None
    if node.find("table"):
        return None
    ref = SourceRef(resource.resource_id, path, "definition")
    controls = tuple(
        SourceRef(resource.resource_id, path + subpath.split("]", 1)[1], "viewer_entry")
        for subpath, child in source_elements(node)
        if isinstance(child, Tag)
        and child.name == "a"
        and (child.get("data-test") == "table-link" or "/tables/" in _href(child))
    )
    anchor = (
        "#" + str(node["id"]) if node.get("id") else resource.resource_id + ":" + path
    )
    return ExpectedObject(
        ref,
        "table",
        anchor,
        ("viewer_entry",) if controls else (),
        origins=(ref, *controls),
    )


def _figure(node: Node, ref: SourceRef) -> ExpectedObject | None:
    """Count the definition separately from its media and any subsequent mention."""
    if (
        isinstance(node, Tag)
        and node.css.match(".figure-wrap > figure.boxed-text")
        and (
            node.select_one(":scope > figcaption > .heading")
            or node.parent.select_one(":scope > header .label")
        )
    ):
        return ExpectedObject(
            replace(ref, role="box"),
            "box",
            str(node.get("id") or ref.node_path),
            ("structured_markdown",),
        )
    # LaTeXML floats may hold several independent numbers, nested
    # subfigures or layout grids. Their source check is check_latexml.
    if isinstance(node, Tag) and "ltx_figure" in node.get("class", ()):
        return None
    graphics = []
    for subpath, child in source_elements(node):
        if name(child) in {"table-wrap", "table", "fig"} and child is not node:
            return None
        if (
            name(child) in {"img", "graphic", "inline-graphic", "object", "media"}
            or isinstance(child, Element)
            and name(child) == "link"
            and child.get("locator")
        ) and (
            child.get("src")
            or child.get("locator")
            or _href(child)
            or child.get("data")
            or child.get("data-src")
        ):
            if (
                isinstance(child, Tag)
                and child.find_parent(["figure", "figcaption"]) is not node
            ):
                continue
            graphics.append(
                SourceRef(
                    ref.resource_id, ref.node_path + subpath.split("]", 1)[1], "image"
                )
            )
    if not graphics:
        return None
    anchor = str(node.get("id") or ref.node_path)
    kind = (
        "table"
        if isinstance(node, Tag) and "table" in node.get("class", ())
        else "figure"
    )
    # AMS prints one caption for several image wrappers. The media belong
    # to their individual panels, verified against the gallery in source_coverage.
    panel_group = (
        isinstance(node, Tag)
        and node.css.match("#articleBody .figure[id] > figure")
        and node.select_one(".figure-text-wrapper > figcaption")
        and len(
            node.select(".figure-body > .figure-image-wrapper > .image-wrapper > img")
        )
        > 1
    )
    return ExpectedObject(
        ref,
        kind,
        anchor,
        ("structured_markdown" if panel_group else "image",),
        aliases=("#" + anchor,),
        origins=(ref, *graphics),
    )


def ams_math_frame(formula: Tag) -> Tag | None:
    """Identify a generated MathJax view adjacent to a retained AMS expression."""
    frame = formula.select_one(":scope > span.MathJax_CHTML[id]")
    if not frame or not re.fullmatch(r"MathJax-Element-\d+-Frame", str(frame["id"])):
        return None
    script = formula.find("script", recursive=False)
    if script:
        if (
            script.get("type") != "math/mml"
            or not script.string
            or frame.find_next_sibling() is not script
            or frame["id"] != str(script.get("id")) + "-Frame"
        ):
            return None
    elif not formula.select_one(":scope > .MathJax_Preview > math:only-child"):
        return None
    # Archived browser DOMs can have the MathML preview but no script.
    if frame.contents and (
        not frame.select_one(":scope > span.mjx-math:only-child")
        or frame.select_one(":scope :not(span)")
    ):
        return None
    return frame


def _ams_gallery_content(figure: Tag, base: str) -> tuple | None:
    """Verify a gallery thumbnail against its independently identified article figure."""
    image = figure.find("img")
    label = figure.find("figcaption")
    if (
        not image
        or not label
        or not (url := image.get("data-image-src") or image.get("src"))
    ):
        return None
    paragraphs = figure.select("p:not(.citation)")
    # The viewer may already have drawn the frame while the body has not.
    # Both still have to agree on the full native MathML or script.
    previews = {
        id(s)
        for formula in figure.select("inline-formula")
        if (preview := ams_math_frame(formula))
        for s in preview.strings
    }
    return (
        urljoin(base, url),
        text(label),
        tuple(
            " ".join("".join(s for s in p.strings if id(s) not in previews).split())
            for p in paragraphs
        ),
        tuple(
            (n.name, n.get("href"), n.get("src"), n if n.name == "math" else text(n))
            for p in paragraphs
            for n in p.select(
                'a[href], math, sub, sup, i, em, strong, b, script[type^="math"], img'
            )
        ),
    )


def _nature_companion_matches(aside: Tag, figure: Tag, base: str) -> bool:
    """A reading companion repeats the linked figure title, preview and viewer."""
    title = figure.select_one("figcaption > b.c-article-section__figure-caption[id]")
    label = aside.select_one("figcaption > b.c-reading-companion__figure-title[id]")
    preview = figure.select_one("picture img[src]")
    image = aside.select_one("picture img[data-src]")
    viewer = figure.select_one(".c-article-section__figure-link > a[href]")
    anchor = aside.select_one('a[data-track-action="figure anchor"][href]')
    link = aside.select_one("a.c-reading-companion__figure-full-link[href]")
    if not (title and label and preview and image and viewer and anchor and link):
        return False
    return (
        anchor["href"] == "#" + title["id"]
        and label["id"] == "rc-" + title["id"] == image.get("aria-describedby")
        and label.contents == title.contents
        and image.get("alt") == preview.get("alt")
        and urljoin(base, image["data-src"]) == urljoin(base, preview["src"])
        and urljoin(base, link["href"]) == urljoin(base, viewer["href"])
        and list(aside.stripped_strings)
        == [*label.stripped_strings, "View in article", "Full size image"]
        and len(aside.select("a[href]")) == 2
        and len(aside.select("img")) == 1
        and all(
            urlsplit(urljoin(base, src.get("data-srcset") or ""))
            == urlsplit(urljoin(base, preview["src"]))
            for src in aside.select("source")
        )
    )


def _xml_tables(node: Element, ref: SourceRef) -> ExpectedObject:
    # A graphic within a cell is not an alternative rendition of its parent.
    graphics: list[SourceRef] = []
    tables: list[SourceRef] = []
    anchor = node.get("id")
    pending = [(node, ref.node_path)]
    while pending:
        current, path = pending.pop()
        kind = name(current)
        if kind in {"graphic", "inline-graphic"}:
            graphics.append(SourceRef(ref.resource_id, path, "image"))
            continue
        if kind == "table":
            anchor = anchor or current.get("id")
        if kind == "tgroup" or (
            kind == "table" and not any(name(c) == "tgroup" for c in current)
        ):
            tables.append(SourceRef(ref.resource_id, path, "table_body"))
            continue
        if kind in {"table-wrap", "alternatives", "table"}:
            counts: Counter[str] = Counter()
            children = []
            for child in current:
                tag = name(child)
                counts[tag] += 1
                children.append((child, f"{path}/{tag}[{counts[tag]}]"))
            pending.extend(reversed(children))
    return ExpectedObject(
        ref,
        "table",
        anchor or ref.node_path,
        ("structured_markdown",) * len(tables) + ("image",) * len(graphics),
        tuple(f"part-{i + 1}" for i in range(len(tables))),
        part_sources=tuple(tables),
        origins=(ref, *graphics),
    )


_HTML_INLINES = {
    "span",
    "i",
    "em",
    "small",
    "b",
    "strong",
    "sup",
    "sub",
    "mark",
    "a",
    "u",
}


def text_inline(node: Tag) -> bool:
    # Direct LaTeXML frontmatter notes own separate fields or blocks.
    return node.name in _HTML_INLINES and not (
        node.name == "span"
        and "ltx_note" in node.get("class", ())
        and node.css.match(
            "article.ltx_document > .ltx_note:is(.ltx_role_thanks, .ltx_role_journal, .ltx_role_ccs, .ltx_role_submissionid), "
            "article.ltx_document > span.ltx_note.ltx_role_footnotetext, "
            "article.ltx_document > .ltx_keywords + span.ltx_note.ltx_role_affiliationnotice"
        )
    )


def _mixed_owner(node: Tag) -> bool:
    if node.name in {"article", "main", "section", "aside", "blockquote"}:
        return True
    return bool(
        node.name == "div"
        and not node.get("class")
        and node.parent
        and node.parent.name in {"article", "main", "section", "aside", "blockquote"}
    )


def ieee_appendix_number(node: Tag, url: str) -> str:
    """The outer heading can contain both the ordinal and the printed title."""
    if urlsplit(url).hostname != "ieeexplore.ieee.org" or not node.css.match(
        "#article > .section > h2 > .header.article-hdr > .kicker + h2"
    ):
        return ""
    number = node.find_previous_sibling().get_text(strip=True)
    return number if re.fullmatch(r"[A-Z]\.\d+\.", number) else ""


def observe(
    resource: Resource,
    root: Node | None = None,
    *,
    table_mirrors: dict[SourceRef, SourceRef] | None = None,
) -> Observation:
    """Enumerate source facts in document order, before comparing any model."""
    root = resource.parse() if root is None else root
    facts: list[Fact] = []
    objects = []
    equivalents: list[tuple[SourceRef, SourceRef]] = []
    ranks: dict[str, int] = {}
    tables: list[tuple[SourceRef, Tag]] = []
    article_figures: dict[str, list[tuple[SourceRef, Tag]]] = {}
    gallery: dict[SourceRef, tuple[str, Tag]] = {}
    frames: dict[str, tuple[str, str, bool]] = {}
    direct = urlsplit(resource.url).hostname in {
        "www.sciencedirect.com",
        "sciencedirect.com",
    }
    for path, node in source_elements(root):
        ranks[path] = len(ranks)
        tag = name(node)
        key = str(node.get("id") or path)
        parent_path = path.rpartition("/")[0]
        owner, region, covered = frames.get(parent_path, ("", "", False))
        facts.extend(_metadata(node, path, resource))
        if isinstance(node, Element) and tag in {
            "notes",
            "supplementary-material",
            "ref-list",
            "fn-group",
            "fn",
        }:
            owner = path
            if tag == "supplementary-material":
                region = "supplementary"
        attr = str(node.get("role") or "")
        if tag in {
            "article",
            "body",
            "main",
            "sec",
            "section",
            "abstract",
            "ack",
            "app",
            "back",
            "floats-group",
            "boxed-text",
        } or (
            isinstance(node, Tag)
            and tag == "div"
            and key == "article"
            and (
                node.find_parent(id="BodyWrapper")
                or node.select_one(".section > .header.article-hdr")
            )
        ):
            if tag == "body" and isinstance(node, Tag):
                region = ""
            elif key == "editor-abstract":
                region = "back_matter"
            elif (
                tag == "abstract"
                or key in {"structured-abstract", "abstract"}
                or attr == "doc-abstract"
            ):
                region = "abstract"
            elif tag in {"back", "ack"} or key in {
                "acknowledgments",
                "backmatter",
            }:
                region = "back_matter"
            elif tag == "app":
                region = "appendix"
            elif tag in {"body", "main", "article"} or not region:
                region = "body"
            if tag in {"sec", "section", "abstract", "ack", "app", "boxed-text"}:
                facts.append(
                    Fact(
                        SourceRef(resource.resource_id, path, "section"),
                        key,
                        owner,
                        (region,),
                    )
                )
                owner = key
        if (
            isinstance(node, Tag)
            and tag == "div"
            and node.find_parent(id="article")
            and set(node.get("class", ())) & {"section", "section_2", "algorithm"}
        ):
            owner = key
        if (
            isinstance(node, Tag)
            and "bodyCssRoot" in node.get("class", ())
            and node.css.match(
                ".container-fulltext-display .component-content-html .content-box-body > div.bodyCssRoot"
            )
        ):
            owner, region = key, "body"
        if (
            isinstance(node, Tag)
            and tag == "div"
            and {"section", "footnoteGroup"}.intersection(node.get("class", ()))
            and node.find_parent(class_="bodyCssRoot")
        ):
            owner = key
        if (
            isinstance(node, Tag)
            and "metaDataBlock__Item" in node.get("class", ())
            and node.css.match(
                "#abstract_content > .metaDataBlock > .metaDataBlock__Item"
            )
        ):
            # Each associated-media card owns its heading inside the tabbed page.
            owner = key
        if tag in {
            "nav",
            "script",
            "style",
            "button",
            "date-input-polyfill",
        } or attr in {"toolbar", "navigation"}:
            covered = True
        if tag in {"article-meta", "journal-meta", "ref-list", "ref", "front", "head"}:
            region = ""
        if (
            isinstance(node, Tag)
            and tag == "div"
            and {"ltx_theorem", "ltx_proof"}.intersection(node.get("class", ()))
        ):
            owner = key
        if (
            isinstance(node, Tag)
            and tag in {"h6", "code", "pre"}
            and node.css.match(
                "article.ltx_document .ltx_inline-block svg.ltx_picture "
                "foreignobject :is(.ltx_theorem > .ltx_title, code, pre)"
            )
        ):
            # The vector comparison checks the theorem or code inside its picture.
            covered = True
        if isinstance(node, Tag) and (
            "ltx_abstract" in node.get("class", ())
            or (
                {"article-abstract", "articleabstract"}.intersection(
                    node.get("class", ())
                )
                and node.css.match(
                    "#html-body .article-abstract, #abstract_content .articleabstract"
                )
            )
        ):
            owner, region = key, "abstract"
        if isinstance(node, Tag) and tag in {"div", "figure"}:
            viewer = _springer_object(node, resource, path)
            if viewer is not None:
                objects.append(viewer)
        if tag in {"figure", "fig"} and (
            not covered
            or isinstance(node, Tag)
            and node.css.match(
                ".bodyCssRoot #articleBody div.p > div.figure[id] > figure"
            )
        ):
            fig = _figure(node, SourceRef(resource.resource_id, path, "figure"))
            if fig:
                objects.append(fig)
                if isinstance(node, Tag) and node.parent:
                    parent_id = node.parent.get("id") or ""
                    classes = node.parent.get("class", ())
                    if "content-figures-figure" in classes and parent_id.endswith(
                        "-thumb"
                    ):
                        gallery[fig.source] = (parent_id.removesuffix("-thumb"), node)
                    elif (
                        parent_id
                        and "figure" in classes
                        and node.find_parent(id="articleBody")
                    ):
                        article_figures.setdefault(parent_id, []).append(
                            (fig.source, node)
                        )
                    elif "c-reading-companion__figure-item" in classes:
                        anchor = node.select_one(
                            'a[data-track-action="figure anchor"][href^="#"]'
                        )
                        if anchor:
                            gallery[fig.source] = (anchor["href"][1:], node)
                    elif "c-article-section__figure" in classes:
                        label = node.select_one(
                            "figcaption > b.c-article-section__figure-caption[id]"
                        )
                        if label:
                            article_figures.setdefault(label["id"], []).append(
                                (fig.source, node)
                            )
        if tag == "table-wrap" or (
            (tag == "table" or isinstance(node, Tag) and latexml_grid(node))
            and "/table-wrap[" not in parent_path
            and (isinstance(node, Tag) or "/table[" not in parent_path)
        ):
            ref = SourceRef(resource.resource_id, path, "table")
            if isinstance(node, Element):
                objects.append(_xml_tables(node, ref))
            else:
                if table_mirrors and (peer := table_mirrors.get(ref)):
                    equivalents.append((ref, peer))
                else:
                    tables.append((ref, node))
            covered = True
        if (
            isinstance(node, Tag)
            and {"table-note", "table-wrap-foot"}.intersection(node.get("class", ()))
            and node.parent.css.match(".table-wrap > .table-modal")
        ):
            # One native note belongs to the wrapper, even when this modal
            # contains several grids. Its path is independent of every grid.
            wrapper = node.parent.parent
            facts.append(
                Fact(
                    SourceRef(resource.resource_id, path, "note"),
                    text(node),
                    _silverchair_anchor(wrapper, parent_path.rpartition("/")[0]),
                    (),
                )
            )
        if isinstance(node, Tag) and node.get("data-test") == "table-caption":
            facts.append(
                Fact(
                    SourceRef(resource.resource_id, path, "caption"),
                    text(node),
                    key,
                    (),
                )
            )
            covered = True
        if (
            isinstance(node, Tag)
            and is_source_display(node)
            and region
            and not node.find_parent(["table", "figure"])
        ):
            facts.append(
                Fact(
                    SourceRef(resource.resource_id, path, "formula"),
                    text(node),
                    owner,
                    (region,),
                )
            )
            covered = True
        if isinstance(node, Tag) and (
            "display-formula" in node.get("class", ())
            or "ltx_eqn_table" in node.get("class", ())
        ):
            label = node.select_one(":scope > .label, .ltx_tag_equation")
            if label:
                facts.append(
                    Fact(
                        SourceRef(resource.resource_id, path, "formula_label"),
                        text(label),
                        key,
                    )
                )
        nested_item = (
            attr == "listitem"
            and isinstance(node, Tag)
            and node.name == "div"
            and node.find_parent(attrs={"role": "list"}) is not None
            and node.find(class_="content", recursive=False) is not None
        )
        if isinstance(node, Element) and tag == "list":
            covered = False
        if (
            tag == "p"
            and isinstance(node, Tag)
            and node.css.match("section > .ltx_para > p.ltx_p")
            and (scaled := node.select_one(".ltx_transformed_inner span.ltx_tabular"))
            and latexml_grid(scaled)
            and node.get_text().strip() == scaled.get_text().strip()
            and not node.find(["img", "object", "svg"])
        ):
            # The grid owns the entire paragraph. Its original cells are
            # checked by the table verifier, without a second prose copy.
            covered = True
        if (
            isinstance(node, Tag)
            and tag in {"ul", "ol"}
            and node.parent
            and (
                node.parent.name == "p"
                or {"html-p", "block-child-p", "paragraph-element", "p"}.intersection(
                    node.parent.get("class", ())
                )
            )
        ):
            # A paragraph can wrap a whole list. Each source item still needs
            # its own position, explicit label and embedded-object checks.
            covered = False
        if region and (not covered or nested_item):
            role = ""
            if isinstance(node, Element) and tag == "title" and "/list[" in parent_path:
                role = "paragraph"
            elif (
                tag in {"p", "para", "simple-para"}
                or attr == "paragraph"
                or (
                    isinstance(node, Tag)
                    and tag == "div"
                    and {
                        "block-child-p",
                        "html-p",
                        "paragraph-element",
                        "p",
                    }.intersection(node.get("class", ()))
                )
            ):
                role = "paragraph"
            elif (
                direct
                and isinstance(node, Tag)
                and tag == "div"
                and (
                    re.fullmatch(r"(?:s?para?|s?p|np)\d+", key)
                    or "para" in node.get("class", ())
                )
                and node.find_parent(id=["body", "abstracts"])
                and not node.find(["ul", "ol", "figure", "table", "section", "p"])
            ):
                # ScienceDirect places native paragraphs and their displays
                # in addressable blocks, often with a separate outer wrapper.
                role = "paragraph"
            elif tag in {"h1", "h2", "h3", "h4", "h5", "h6", "title", "section-title"}:
                nested = (
                    isinstance(node, Tag)
                    and tag == "h2"
                    and node.select_one(":scope > .header.article-hdr > h2")
                )
                if (
                    not nested
                    or not isinstance(node, Tag)
                    or node.get_text(strip=True)
                    != ieee_appendix_number(nested, resource.url)
                    + nested.get_text(strip=True)
                ):
                    role = "heading"
            elif tag in {"li", "list-item"} or nested_item:
                role = "list_item"
            elif tag in {"pre", "preformat", "code-block"} or tag == "code" and region:
                role = "code"
            elif tag in {"caption", "figcaption"}:
                role = "caption"
            elif tag == "disp-formula" or (
                tag == "tex-math"
                and isinstance(node, Tag)
                and node.css.match(
                    "#article > tex-math, #article :is(.section,.section_2,.algorithm) > tex-math"
                )
            ):
                role = "formula"
            elif (
                isinstance(node, Tag)
                and text_inline(node)
                and node.parent
                and _mixed_owner(node.parent)
            ):
                role = "text"
            if role:
                if role == "code":
                    value = (
                        node.get_text()
                        if isinstance(node, Tag)
                        else "".join(node.itertext())
                    )
                else:
                    value = text(node)
                if value or role == "formula":
                    facts.append(
                        Fact(
                            SourceRef(resource.resource_id, path, role),
                            value,
                            owner,
                            (region,),
                        )
                    )
                covered = True
            elif (isinstance(node, Tag) and _mixed_owner(node)) or tag in {
                "article",
                "body",
                "sec",
                "section",
                "app",
                "ack",
                "main",
                "aside",
            }:
                if isinstance(node, Tag):
                    children = (
                        c
                        for c in node.contents
                        if isinstance(c, str) and not isinstance(c, Comment)
                    )
                    for index, child in enumerate(children):
                        if (
                            isinstance(child, str)
                            and not isinstance(child, Comment)
                            and child.strip()
                        ):
                            facts.append(
                                Fact(
                                    SourceRef(
                                        resource.resource_id, path, "text", index
                                    ),
                                    str(child),
                                    owner,
                                    (region,),
                                )
                            )
                elif node.text and node.text.strip():
                    facts.append(
                        Fact(
                            SourceRef(resource.resource_id, path, "text"),
                            node.text,
                            owner,
                            (region,),
                        )
                    )
        if isinstance(node, Element) and node.tail and node.tail.strip():
            enclosing, scope, inside_block = frames.get(parent_path, ("", "", False))
            if scope and not inside_block:
                facts.append(
                    Fact(
                        SourceRef(resource.resource_id, path, "tail"),
                        node.tail,
                        enclosing,
                        (scope,),
                    )
                )
        frames[path] = (owner, region, covered)
    if tables:
        objects.extend(_html_tables(resource, tables, facts, equivalents))
        objects.sort(key=lambda o: ranks[o.source.node_path])
        facts.sort(key=lambda f: ranks[f.source.node_path])
    if gallery:
        for ref, (key, thumbnail) in gallery.items():
            candidates = article_figures.get(key, ())
            if len(candidates) == 1:
                peer, original = candidates[0]
                if "c-reading-companion__figure-item" in thumbnail.parent.get(
                    "class", ()
                ):
                    if _nature_companion_matches(thumbnail, original, resource.url):
                        equivalents.append((ref, peer))
                    continue
                content = _ams_gallery_content(thumbnail, resource.url)
                if content and content == _ams_gallery_content(original, resource.url):
                    equivalents.append((ref, peer))
        mirrors = dict(equivalents)
        objects = [obj for obj in objects if obj.source not in mirrors]
    if isinstance(root, Tag):
        # A named citation field takes priority over a generic page field.
        explicit = {
            f.source.role
            for f in facts
            if f.owner
            in {"citation_title", "citation_journal_title", "citation_article_type"}
        }
        facts = [
            f
            for f in facts
            if f.owner not in {"dc.title", "prism.publicationname", "dc.type"}
            or f.source.role not in explicit
        ]
    return Observation(tuple(facts), tuple(objects), tuple(equivalents))


def _same_viewer_matrix(preview: Tag, original: Tag) -> bool:
    """Older captures contain either physical cells or empty colspan padding."""
    raw_rows = original.find_all("tr")
    display_rows = preview.find_all("tr")
    if not raw_rows or len(display_rows) != len(raw_rows):
        return False
    for line, rendered in zip(raw_rows, display_rows, strict=True):
        raw = line.find_all(["th", "td"], recursive=False)
        display = rendered.find_all(["th", "td"], recursive=False)
        padded = len(display) != len(raw)
        cursor = 0
        for cell in raw:
            if cursor >= len(display):
                return False
            visible = "".join(
                str(t) for t in cell.strings if not t.find_parent(class_="off-screen")
            )
            if "".join(visible.split()) != "".join(text(display[cursor]).split()):
                return False
            cursor += 1
            if padded:
                width = str(cell.get("colspan", "1"))
                if not width.isdecimal() or len(width) > 5:
                    return False
                end = cursor + int(width) - 1
                if (
                    end < cursor
                    or end > len(display)
                    or any(text(c) or c.find(True) for c in display[cursor:end])
                ):
                    return False
                cursor = end
        if cursor != len(display):
            return False
    return True


def check_tandf_viewers(
    checks: Checks, sources: DocumentSources, *, embedded: set[str] | None = None
) -> dict[SourceRef, SourceRef]:
    """Inspect same-page viewer controls and original fragments before recognizing legacy previews."""
    soup = sources.roots["primary"]
    data = sources.roots.get("subresources/viewer.json", {})
    for script in soup.find_all("script"):
        raw = script.string or ""
        marker = re.search(r"tandf\.tfviewerdata\s*=\s*", raw)
        if marker:
            try:
                data, _ = json.JSONDecoder().raw_decode(raw[marker.end() :])
            except ValueError:
                checks.issue("G1", "source_entry_missing", "primary", "viewer.json")
            break
    if not isinstance(data, dict):
        checks.issue("G1", "source_entry_missing", "primary", "viewer.json")
        return {}
    paths = {id(node): path for path, node in source_elements(soup)}
    mirrors = {}
    for kind, event in [("table", "table"), ("figure", "fig")]:
        for entry in data.get(kind + "s", []):
            if not isinstance(entry, dict) or not isinstance(entry.get("content"), str):
                continue
            identity = entry.get("id")
            controls = [
                node
                for node in soup.select(f"a[data-popup-event-type={event}][data-id]")
                if node.get("data-id") == identity
                and (
                    node.find_parent(class_="tableView")
                    if kind == "table"
                    else node.find_parent(class_="figureView")
                )
            ]
            if not controls:
                continue
            key = f"subresources/{kind}-{identity}.html"
            child = sources.resources.get(key)
            valid = bool(
                child
                and child.body == entry["content"].encode()
                and any(
                    child.parent == SourceRef("primary", paths[id(node)], "link")
                    for node in controls
                )
            )
            checks.check("G1", valid, "source_entry_missing", "primary", key)
            if valid and embedded is not None:
                embedded.add(key)
            if not valid or kind != "table":
                continue
            native = [
                (path, node)
                for path, node in source_elements(sources.roots[key])
                if name(node) == "table"
            ]
            checks.check("G3", bool(native), "table_body_missing", key)
            if not native:
                continue
            for control in controls:
                owner = control.find_parent(class_="tableView")
                preview = owner.find(
                    "table", attrs={"data-paper-fetch-hydrated-table": identity}
                )
                if not preview:
                    continue
                source = SourceRef("primary", paths[id(preview)], "table")
                path, table = native[0]
                if isinstance(table, Tag) and _same_viewer_matrix(preview, table):
                    mirrors[source] = SourceRef(key, path, "table_body")
                else:
                    checks.issue("G1", "unresolved_region", source.node_path, key)
    return mirrors


def _silverchair_anchor(wrapper: Tag, path: str) -> str:
    title = wrapper.select_one(":scope > .table-wrap-title[id]")
    return str(title["id"] if title else wrapper.get("id") or path)


def arxiv_resource_table(table: Tag) -> bool:
    """A badge must belong to an addressable, labelled resource in the front matter."""
    if not table.select_one("td:first-child .ltx_img_square"):
        return False
    if table.find_parent(["section", "figure", "table"]) or table.find_previous(
        "section"
    ):
        return False
    if table.select_one(
        "table, math, caption, th, [scope], [headers], [rowspan], [colspan]"
    ):
        return False
    rows = table.find_all("tr")
    widths = {len(row.select(":scope > td")) for row in rows}
    if widths not in ({1}, {2}, {3}):
        return False
    addresses = (
        widths == {2}
        and table.css.match(".ltx_para table.ltx_tabular")
        and all(
            (a := row.select_one("td:last-child > a.ltx_ref.ltx_url[href]:only-child"))
            and text(a) == a.get("href")
            for row in rows
        )
    )
    for row in rows:
        icons = row.select("img, object, svg")
        if widths == {3} and not icons:
            cells = row.select(":scope > td")
            if (
                not text(cells[0])
                and not cells[0].find(True)
                and cells[1].select_one(":scope > .ltx_font_bold:only-child")
                and text(cells[1])
                and cells[2].select_one(
                    ":scope > a.ltx_href.ltx_ref[href]:only-child > .ltx_path:only-child"
                )
                and text(cells[2])
            ):
                continue
            return False
        if len(icons) != 1 or not (
            icons[0].css.match("td:first-child :is(img,object).ltx_img_square")
            or addresses
            and icons[0].css.match(
                "td:first-child > span.ltx_text > img.ltx_graphics.ltx_img_landscape"
            )
        ):
            return False
        if icons[0].get("alt") not in {None, "", "[Uncaptioned image]"} or icons[0].get(
            "title"
        ):
            return False
        links = row.select("td:last-child a[href]")
        if len(links) != 1 or not text(links[0]):
            return False
        if widths == {1}:
            if icons[0].find_parent("a") is not links[0]:
                return False
        elif text(row.find("td")):
            return False
        if widths == {3} and (
            not links[0].css.match(".ltx_ref.ltx_href")
            or not row.select_one("td:nth-child(2) .ltx_font_bold")
            or not text(row.select_one("td:nth-child(2)"))
        ):
            return False
    return True


def _table_owner(table: Tag, path: str, source_url: str) -> tuple[str, str]:
    classes = set(table.get("class", ()))
    if (
        (
            table.find_parent("date-input-polyfill")
            and table.find_parent(class_="day-matrix-wrapper")
        )
        or table.find_parent(class_="artmet-table")
        or (
            "metrics-table" in classes
            and table.find_parent(class_="component-content-metrics")
        )
        or (
            {"reference-tab", "box-content"} <= classes
            and table.find_parent(class_="box-tan-con")
            and not table.find(True)
            and not text(table)
        )
    ):
        return "ui", path
    if (
        "formula" in classes
        and source_url.startswith("https://www.the-innovation.org/article/doi/")
        and table.find_parent("section", class_=["section1", "section2"])
    ):
        cells = table.select("td, th")
        if (
            len(cells) in (1, 2)
            and table.select_one(
                ":scope > tr:only-child > td:first-child > p.disp_formula:only-child"
            )
            and re.fullmatch(r"\$[^$]+\$", text(cells[0]))
            and (len(cells) == 1 or cells[1].css.match("td.order-number"))
        ):
            return "formula", str(table.get("id", path))
    if "ltx_eqn_table" in classes:
        return "formula", str(table.get("id", path))
    if "listgroup" in classes:
        return "list_item", path
    if "def-list" in classes and table.find_parent(class_="box"):
        return "list_item", path
    if "reference-tab" in classes and table.find_parent(class_="References-wrap"):
        return "reference", path
    if "article-tab" in classes and table.find_parent(class_="article-header"):
        return "citation", path
    if "support-info__table" in classes and table.find_parent(
        class_="article-section__supporting"
    ):
        return "attachments", path
    if table.find_parent(class_="html-fn_group"):
        return "note", path
    if table.find_parent(class_="list-paired"):
        return "list_item", path
    if "html-array_table" in classes and table.find_parent(id="html-glossary"):
        rows = table.select(":scope > tbody > tr")
        if (
            rows
            and table.select_one(":scope > tbody:only-child")
            and not table.select_one(
                "th, [rowspan], [colspan], [scope], [headers], table"
            )
            and all(
                len(row.select(":scope > td")) == 2
                and all(text(c) for c in row.select("td"))
                for row in rows
            )
        ):
            return "list_item", path
    if "body" in classes and table.find_parent(class_="articleSection"):
        return "box", str(table.get("id", path))
    if arxiv_resource_table(table):
        return "list_item", path
    if "ltx_tabular" in classes:
        if latexml_cell_lines(table):
            return "cell_lines", path
        if latexml_grid(table):
            panel = table.find_parent("p", class_="ltx_figure_panel")
            wrapper = panel or table.find_parent("figure")
            return "table", str(wrapper.get("id") or path) if wrapper else path
        if (
            (panel := table.find_parent("figure", class_="ltx_figure_panel"))
            and (tag := panel.select_one(":scope > figcaption .ltx_tag_figure"))
            and re.fullmatch(r"Table\s+\d+[:.]?", text(tag))
        ):
            return "table", str(panel.get("id") or path)
        # Count the printed table numbers independently of any generated
        # wrapper. A letter is a panel label, not a separate table number.
        for wrapper in table.find_parents("figure", class_="ltx_table"):
            labels = wrapper.select(":scope > figcaption > .ltx_tag_table")
            numbers = {
                match[1]
                for marker in labels
                if (match := re.fullmatch(r"Table\s+(\d+)\s*[:.]?", text(marker)))
            }
            if len(numbers) > 1:
                return "table", path
            if (
                numbers
                and wrapper.get("id")
                and (
                    any(
                        re.fullmatch(r"\([a-z]\)", text(marker))
                        for marker in wrapper.select("figcaption > .ltx_tag_table")
                    )
                    or (
                        len(
                            wrapper.select(
                                ":scope > .ltx_flex_figure table.ltx_tabular"
                            )
                        )
                        > 1
                        and not wrapper.select_one(
                            ".ltx_flex_figure :is(figcaption,caption)"
                        )
                    )
                )
            ):
                return "table", str(wrapper["id"])
        # Separate headers can belong to successive grids under one printed
        # table number. A panel with its own title keeps its own identity.
        flex = table.find_parent("div", class_="ltx_flex_table")
        if (
            flex
            and flex.css.match("figure.ltx_table[id] > .ltx_flex_figure")
            and flex.parent.select_one(
                ":scope > figcaption:only-of-type > .ltx_tag_table"
            )
            and not flex.select_one("caption, figcaption, .ltx_tag_table")
        ):
            cells = flex.select(":scope > .ltx_flex_cell")
            grids = [
                cell.select_one(
                    ":scope > .ltx_figure_panel.ltx_transformed_outer:only-child"
                    " > .ltx_transformed_inner:only-child > table.ltx_tabular:only-child"
                )
                for cell in cells
            ]
            if len(cells) > 1 and all(grids) and any(g is table for g in grids):
                return "table", str(flex.parent["id"])
        if table.select_one("caption, th, [scope], [headers], table"):
            return "table", path
        figure = table.find_parent("figure")
        if figure:
            if (
                "ltx_figure" in figure.get("class", ())
                and table.find(["object", "img"])
                and not figure.select_one(".ltx_tag_table")
            ):
                return "figure", path
        elif not table.find_parent("section") and not table.find_previous("section"):
            if (
                table.select_one(".ltx_rule")
                and not text(table)
                and not table.find(["math", "object", "img", "svg", "a"])
            ):
                return "spacer", path
            rows = table.find_all("tr")
            if (
                rows
                and table.find_parent(class_="ltx_para")
                and not table.select_one("math, [rowspan], [colspan], img, object, svg")
                and all(len(r.select("td")) == 1 for r in rows)
                and table.select_one('a[href^="mailto:"]')
            ):
                return "list_item", path
    if wrapper := table.find_parent(class_="table-wrap"):
        if table.css.match(".table-wrap > :is(.table-modal,.table-overflow) > table"):
            anchor = _silverchair_anchor(wrapper, path.rsplit("/", 2)[0])
            role = "viewer" if table.parent.css.match(".table-modal") else "table"
            return role, anchor
        if title := wrapper.select_one(":scope > .table-wrap-title[id]"):
            return "table", str(title["id"])
    if full := table.find_parent(class_="html-table_show"):
        return "table", str(full.get("id", path)).removeprefix("table_body_display_")
    if region := table.find_parent(class_="c-article-table-container"):
        title = region.find_previous(
            class_="c-article-satellite-title"
        ) or region.find_previous("h1", id=True)
        if title and title.get("id"):
            return "table", str(title["id"]).removesuffix("-title")
        return "table", str(region.get("id") or path.rsplit("/div[", 2)[0])
    if table.parent and "table-container" in table.parent.get("class", ()):
        prev = table.parent.find_previous_sibling(class_="table-caption-container")
        if prev and prev.get("id"):
            return "table", str(prev["id"])
    if table.get("data-paper-fetch-hydrated-table"):
        return "table", str(table["data-paper-fetch-hydrated-table"])
    owner = table.find_parent(
        class_=[
            "article-table-content",
            "ltx_table",
            "c-article-table",
            "boxout",
            "tables",
        ]
    ) or table.find_parent("figure")
    if owner and owner.get("id"):
        return "table", str(owner["id"])
    return "table", str(table.get("id", path))


def _html_tables(
    resource: Resource,
    items: list[tuple[SourceRef, Tag]],
    facts: list[Fact],
    equivalents: list[tuple[SourceRef, SourceRef]],
) -> Iterator[ExpectedObject]:
    owners: dict[str, list[SourceRef]] = {}
    illustrated: set[str] = set()
    by_node = {id(table): ref for ref, table in items}
    for ref, table in items:
        if latexml_cell_lines(table):
            continue
        if table.find_parent("table"):
            role, anchor = "table", ref.node_path
        else:
            role, anchor = _table_owner(table, ref.node_path, resource.url)
        if role == "table":
            owners.setdefault(anchor, []).append(ref)
            if (
                urlsplit(resource.url).hostname == "pubs.acs.org"
                and table.css.match(".table-wrap > .table-overflow > table")
                and table.parent.parent.select_one(
                    ":scope > .fig-graphic[id] > a.jumplink-placeholder > img[path-from-xml]"
                )
            ):
                illustrated.add(anchor)
        elif role == "viewer":
            # Match only the neighbouring primary grid or the sole grid in
            # the wrapper. A distinct or viewer-only grid is an independent part.
            viewer = table.parent
            primary = viewer.find_previous_sibling()
            if primary and primary.css.match(".table-overflow"):
                candidates = primary.find_all("table", recursive=False)
            else:
                candidates = viewer.parent.select(":scope > .table-overflow > table")
                if len(candidates) != 1:
                    candidates = []
            peer = next(
                (t for t in candidates if _same_grid(t, table, resource.url)), None
            )
            if peer is not None:
                equivalents.append((ref, by_node[id(peer)]))
            else:
                owners.setdefault(anchor, []).append(ref)
        elif role not in {"ui", "spacer", "attachments"}:
            if role == "box" and table.select_one(
                ".tl-lowest-section,.tl-third-level-section"
            ):
                yield ExpectedObject(
                    replace(ref, role="box"), "box", anchor, ("structured_markdown",)
                )
            facts.append(
                Fact(
                    SourceRef(ref.resource_id, ref.node_path, role),
                    text(table),
                    anchor,
                    (),
                )
            )
    for anchor, parts in owners.items():
        roles = ("structured_markdown",) * len(parts)
        if anchor in illustrated:
            roles += ("image",)
        yield ExpectedObject(
            parts[0],
            "table",
            anchor,
            roles,
            tuple(f"part-{i + 1}" for i in range(len(parts))),
            aliases=("#" + anchor,),
            part_sources=tuple(replace(r, role="table_body") for r in parts),
            origins=tuple(parts),
        )


def _same_grid(first: Tag, second: Tag, source_url: str = "") -> bool:
    from .inline_fidelity import normalized, source_events

    if (
        urlsplit(source_url).hostname == "academic.oup.com"
        and second.css.match(".table-wrap > .table-modal > table")
        and second.find("inline-graphic")
    ):
        # The two editions of an OUP table bitmap carry the same filename.
        # Require a unique corresponding rendition and compare its position,
        # adjacent text, and cell spans with the ordinary grid checks below.
        second = deepcopy(second)
        images = first.select(
            '.inline-formula > img[alt="formula"][data-path-from-xml][src], '
            ':is(th,td) > img[alt="graphic"][data-path-from-xml][src]'
        )
        for graphic in second.select(
            ":is(inline-formula,th,td) > inline-graphic[href]:only-child"
        ):
            formula = graphic.parent.name == "inline-formula"
            matches = [
                image
                for image in images
                if image["data-path-from-xml"] == graphic["href"]
                and urlsplit(image["src"]).path.endswith("/m_" + graphic["href"])
                and (image["alt"] == "formula") == formula
            ]
            if (
                len(matches) != 1
                or graphic.contents
                or graphic.parent.get_text(strip=True)
            ):
                return False
            target = graphic.parent if formula else graphic
            target.replace_with(deepcopy(matches[0]))
    has_acs_links = first.select_one("a.xref-bibr[ref-data-modal-source-id]")
    rsc_graphics = (
        urlsplit(source_url).hostname == "pubs.rsc.org"
        and second.css.match(".table-wrap > .table-modal > table")
        and second.select_one(":is(td,th) > graphic[position=anchor]")
    )

    def content(cell: Tag):
        # The same link can be an HTML popup and an XML xref. Its destination,
        # formula structure and image identity are checked separately below.
        parenthesized = {
            "#" + str(link["rid"])
            for link in cell.select(
                'xref[ref-type="bibr"][specific-use="ref-style=base-text"][rid]'
            )
        }
        # ACS prints the parentheses of a citation list only on the page.
        # Verify the viewer has a complete alternating sequence of references
        # and commas. The target sequence still has to agree in _grid_targets.
        grouped = False
        if has_acs_links and cell.name == "td" and cell.find("xref"):
            nodes = [v for v in cell.children if isinstance(v, Tag) or v.strip()]
            grouped = (
                len(nodes) >= 3
                and len(nodes) % 2 == 1
                and all(
                    isinstance(v, Tag)
                    and v.css.match("xref[ref-type=bibr][rid]:not([specific-use])")
                    if i % 2 == 0
                    else isinstance(v, str) and v.strip() == ","
                    for i, v in enumerate(nodes)
                )
            )
        if grouped:
            yield "text", "("
        closing = False
        for kind, value in source_events(cell, ""):
            if kind == "a" and isinstance(value, str) and value in parenthesized:
                yield "text", "("
                closing = True
            if kind == "text":
                value = value.replace("\u2060", "")
            yield kind, "" if kind in {"a", "image", "math"} else value
            if kind == "/a" and closing:
                yield "text", ")"
                closing = False
        if grouped:
            yield "text", ")"

    def row_values(t: Tag):
        for row in t.find_all("tr"):
            cells = []
            for c in row.find_all(["td", "th"], recursive=False):
                value = normalized(content(c))
                media = []
                for item in c.find_all(["img", "inline-graphic", "graphic"]):
                    if item.name == "graphic" and not rsc_graphics:
                        continue
                    if item.name == "img":
                        identity = (
                            item.get("path-from-xml")
                            or item.get("data-src")
                            or item.get("src")
                        )
                        alt = item.get("alt", "")
                        if (
                            rsc_graphics
                            and item.css.match(
                                ":is(td,th) > .fig-graphic[id] > a.jumplink-placeholder[data-filename] "
                                "> img.content-image[path-from-xml]"
                            )
                            and item.parent["data-filename"] == identity
                        ):
                            identity = (item.parent.parent["id"], identity)
                    else:
                        identity = item.get("href")
                        alt = text(label) if (label := item.find("alt-text")) else ""
                        if item.name == "graphic":
                            identity = (item.get("id"), identity)
                    media.append((identity, alt))
                cells.append(
                    (
                        c.name,
                        c.get("rowspan"),
                        c.get("colspan"),
                        value,
                        tuple(media),
                        _grid_targets(c),
                    )
                )
            yield tuple(cells)

    # Modal clones can omit explicit primary header links. A conflicting declaration cannot be discarded.
    for main, mirror in zip(
        first.select("th,td"), second.select("th,td"), strict=False
    ):
        if rsc_graphics and (graphic := mirror.find("graphic")):
            if not (
                graphic.css.match(
                    ":is(td,th) > graphic[position=anchor][id][href]:only-child"
                )
                and (label := graphic.select_one(":scope > alt-text:only-child"))
                and not label.find(True)
                and text(graphic) == text(label)
            ):
                return False
        if any(
            mirror.has_attr(k) and mirror[k] != main.get(k)
            for k in ("scope", "headers")
        ):
            return False
    return list(row_values(first)) == list(row_values(second))
