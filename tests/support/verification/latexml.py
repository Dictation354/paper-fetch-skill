"""Checks on LaTeXML float membership, inline callouts and document fields."""

from __future__ import annotations

import base64
import re
import unicodedata
from collections import defaultdict
from copy import deepcopy
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

from bs4 import BeautifulSoup, Tag

from paper_fetch.extraction.source_ledger import Resource
from paper_fetch.models.attribution import AuthorRecord
from paper_fetch.models.schema import ArticleModel, Section
from paper_fetch.models.segments import (
    CodeBlock,
    Link,
    MathInline,
    ObjectEmbed,
    Paragraph,
    Text,
    walk_content,
)
from paper_fetch.workflow.acceptance.source_coverage import public_field
from tests.support.object_content import svg_content_signature

from .fidelity import Checks
from .formula_fidelity import _tex, check_formula
from .inline_fidelity import check_content, model_events, source_events
from .source_coverage import source_selector


def verified_abstract(sources) -> Tag | None:
    """Bind a catalogue page to the versioned HTML using both original URLs."""
    key = "subresources/arxiv-abstract.html"
    page = sources.roots.get(key)
    primary = sources.resources.get("primary")
    if not isinstance(page, Tag) or not primary or key not in sources.resources:
        return None
    match = re.fullmatch(r"https://arxiv\.org/html/(.+v\d+)", primary.url)
    native = page.select_one('meta[name="citation_arxiv_id"][content]')
    link = page.select_one("#abs .arxividv a[href]")
    if not match or not native or not link or not page.select_one("#abs h1.title"):
        return None
    version = match[1]
    base = version.rsplit("v", 1)[0]
    url = sources.resources[key].url
    if (
        native["content"] in {base, version}
        and url == "https://arxiv.org/abs/" + version
        and urljoin(url, link["href"]) == url
    ):
        return page
    return None


def catalogue_table(page: Tag, table: Tag) -> bool:
    """The version link is a field of this metadata grid, outside the paper."""
    if table is not page.select_one("#abs > .metatable > table"):
        return False
    rows = table.find_all("tr")
    return bool(
        table.select_one("td.tablecell.arxividv a[href]")
        and not table.select_one("table, caption, th")
        and rows
        and all(
            len(row.find_all(recursive=False)) == 2
            and row.select_one(":scope > td.tablecell.label + td.tablecell")
            for row in rows
        )
    )


def catalogue_icons(page: Tag, article: ArticleModel) -> set[int]:
    """Check a bookmark's service target, or a presentation icon's licence."""
    markers = set()
    for icon in page.select(
        "#abs-outer .extra-services > .bookmarks > a.abs-button[href] > img[src]"
    ):
        service = urlsplit(icon.parent["href"]).hostname
        image = urlsplit(urljoin("https://arxiv.org", icon["src"]))
        if (
            image.hostname == "arxiv.org"
            and re.fullmatch(
                r"/static/browse/[^/]+/images/icons/social/[^/]+", image.path
            )
            and (service, image.path.rsplit("/", 1)[1])
            in {
                ("www.bibsonomy.org", "bibsonomy.png"),
                ("reddit.com", "reddit.png"),
            }
        ):
            markers.add(id(icon))
    for icon in page.select(
        '#abs-outer .full-text > .abs-license > a.has_license[href] > img[role="presentation"]'
    ):
        if icon.parent["href"] in article.metadata.license_urls:
            markers.add(id(icon))
    return markers


def title_icon(sources, article: ArticleModel) -> Tag | None:
    """Compare a standalone title badge against both printed titles."""
    root = sources.roots["primary"]
    title = root.select_one("article.ltx_document > h1.ltx_title_document")
    if not title:
        return None
    wrapper = title.find(recursive=False)
    if not wrapper or not wrapper.css.match("span.ltx_text, img.ltx_img_square"):
        return None
    image = wrapper if wrapper.name == "img" else wrapper.find("img", recursive=False)
    alternate = wrapper.find("span", class_="ltx_inline-block", recursive=False)
    if not (
        image
        and image.css.match('img.ltx_graphics[alt="[Uncaptioned image]"]')
        and (
            "ltx_img_square" in image["class"]
            and not wrapper.get_text(strip=True)
            and not image.find_previous_sibling()
            or "ltx_img_landscape" in image["class"]
            and alternate
            and wrapper.find_all(recursive=False) == [alternate, image]
            and not alternate.find(True)
            and alternate.get_text(strip=True) == wrapper.get_text(strip=True) != ""
            and alternate.get("style") == "width:0.0pt;--ltx-fg-color:#FFFFFF;"
        )
        and not image.get("title")
        and not image.find_next_sibling()
        and not wrapper.find_next_sibling()
        and not "".join(wrapper.previous_siblings).strip()
        and not any(
            part.get("id")
            and any(
                urlsplit(a["href"]).fragment == part["id"]
                for a in root.select("a[href]")
            )
            for part in (wrapper, image)
        )
    ):
        return None
    words = " ".join(title.get_text().split())
    if not words or words != article.metadata.title:
        return None
    catalogue = verified_abstract(sources)
    if catalogue is None:
        if "subresources/arxiv-abstract.html" in sources.resources:
            return None
        printed = root.select_one("head > title")
        mark = root.select_one("#infobox > #watermark-tr")
        if not printed or not mark or mark.find_parent("article"):
            return None
        version = re.fullmatch(
            r"arXiv:\s*(\S+v\d+)(?: \[[^\]]+\])?(?: \d{1,2} [A-Za-z]{3} \d{4})?",
            " ".join(mark.get_text().split()),
        )
        if (
            version
            and sources.resources["primary"].url
            == "https://arxiv.org/html/" + version[1]
            and words == " ".join(printed.get_text().split())
        ):
            return image
        return None
    printed = catalogue.select_one("#abs h1.title")
    citation = catalogue.select_one('meta[name="citation_title"][content]')
    if not printed or not citation:
        return None
    visible = "".join(
        t for t in printed.strings if not t.find_parent(class_="descriptor")
    )
    if words == " ".join(visible.split()) == citation["content"]:
        return image
    return None


def check_abstract_grid(checks, scope, article):
    """The metadata variant keeps the final grouped resource grid without media."""
    value = article.metadata.abstract
    grid = scope.select_one(":scope > table.ltx_tabular:last-child:has(td[rowspan])")
    if not grid or not grid.select_one("td a.ltx_ref[href]"):
        return value
    first, _, tail = (value or "").rpartition("\n\n")
    rendered = BeautifulSoup(tail, "lxml").body
    location = source_selector(grid)
    target = "metadata.abstract"
    if not (
        rendered
        and rendered.table
        and rendered.table.parent is rendered
        and len(rendered.find_all(recursive=False)) == 1
        and not any(t.strip() for t in rendered.find_all(string=True, recursive=False))
    ):
        checks.issue("G2", "metadata_mismatch", location, target)
        return value
    original = [
        row.find_all(["td", "th"], recursive=False) for row in grid.select("tr")
    ]
    actual = [
        row.find_all(["td", "th"], recursive=False) for row in rendered.select("tr")
    ]
    if [len(row) for row in original] != [len(row) for row in actual]:
        checks.issue("G2", "metadata_mismatch", location, target)
        return first
    for a, b in zip(original, actual, strict=True):
        for native, cell in zip(a, b, strict=True):
            checks.check(
                "G4",
                native.name == cell.name
                and all(
                    native.get(attr) == cell.get(attr)
                    for attr in ("rowspan", "colspan")
                ),
                "table_column_mapping_unresolved",
                source_selector(native),
                target,
            )
            check_content(
                checks,
                source_selector(native),
                target,
                (event for event in source_events(native) if event[0] != "image"),
                source_events(cell),
            )
    return first


def check_abstract_fields(checks, page: Tag, article: ArticleModel, merged) -> None:
    source = "subresources/arxiv-abstract.html"
    version = page.select_one("#abs .arxividv a[href]")["href"]
    data = article.metadata
    checks.check(
        "G2",
        data.landing_page_url == version
        and article.doi
        == "10.48550/arxiv." + version.removeprefix("https://arxiv.org/abs/"),
        "metadata_mismatch",
        source,
        "doi",
    )
    for license_link in page.select("#abs-outer .full-text > .abs-license > a[href]"):
        checks.check(
            "G2",
            data.license_urls.count(license_link["href"]) == 1,
            "metadata_mismatch",
            source,
            "metadata.license_urls",
        )
    for name, field in (
        ("citation_abstract", "abstract"),
        ("citation_doi", "external_doi"),
    ):
        if tag := page.find("meta", attrs={"name": name}):
            value = " ".join(tag["content"].split())
            actual = merged.get(field) or ""
            checks.check(
                "G2",
                actual.casefold() == value.casefold()
                if field == "external_doi"
                else actual == value,
                "metadata_mismatch",
                source,
                "merged_metadata." + field,
            )


def check_catalogue_title(checks, node, page, article, location):
    """An unlabelled title needs the whole printed byline and following abstract."""
    if not node.css.match(
        "article.ltx_document > div.ltx_logical-block:first-child > div.ltx_para > p.ltx_align_center:first-child"
    ):
        return False
    cover = node.parent.parent
    root = cover.parent
    if root.select_one("h1, .ltx_abstract") or not root.select_one(
        ":scope > .ltx_logical-block:first-child + .ltx_noindent + .ltx_pagination + nav.ltx_TOC"
    ):
        return False
    title = page.select_one("#abs h1.title")
    summary = page.select_one("#abs blockquote.abstract")
    names = [a.get_text(strip=True) for a in page.select("#abs .authors a")]
    byline = node.find_next_sibling()
    printed = cover.find_next_sibling()
    if not title or not summary or not names or not byline:
        return False

    def catalogue_text(tag):
        return " ".join(
            "".join(
                t for t in tag.strings if not t.find_parent(class_="descriptor")
            ).split()
        )

    heading = catalogue_text(title)
    markers = byline.select("span.ltx_text > sup.ltx_sup")
    if (
        " ".join(node.stripped_strings) != heading
        or [str(m.previous_sibling).strip().removeprefix(", ") for m in markers]
        != names
        or not byline.find_next_sibling("p", class_="ltx_align_center")
    ):
        return False
    # Compare the annotation and visible MathML as one expression. Only a
    # single letter can drop its braces after a blackboard-bold command.
    clone = deepcopy(printed)
    for math in clone.find_all("math"):
        if not math.annotation or math.get("alttext") != math.annotation.get_text():
            return False
        tex = re.sub(r"\\mathbb\{([A-Za-z])\}", r"\\mathbb \1", math["alttext"])
        math.replace_with("$" + tex + "$")
    abstract = re.sub(r"/\s+(?=\\mathbb )", "/", catalogue_text(summary))
    if " ".join(clone.get_text().split()) != abstract:
        return False
    checks.check(
        "G2",
        article.metadata.title == heading and article.metadata.authors == names,
        "metadata_mismatch",
        location,
        "metadata.title",
    )
    checks.check(
        "G4",
        [(s.kind, s.source_selector) for s in article.sections[:2]]
        == [
            ("front_matter", source_selector(cover)),
            ("abstract", source_selector(printed)),
        ],
        "section_owner_mismatch",
        location,
    )
    return True


def _printed_function(terms, expression, node, abstract):
    """An applied identifier may be bold in HTML and plain in the catalogue."""
    if not abstract or [n.name for n in terms if n] != ["mi", "mo", "mrow"]:
        return None
    ident, token, group = terms
    if token.get_text() != "\u2061" or ident.find():
        return None
    args = group.find_all(recursive=False)
    if (
        [n.name for n in args] != ["mo", "mn", "mo"]
        or args[0].get_text() != "("
        or args[2].get_text() != ")"
        or any(arg.find() for arg in args)
    ):
        return None
    visual = ident.get_text() + group.get_text()
    literal = unicodedata.normalize("NFKC", visual)
    document = node.find_parent("html")
    printed = document.select_one("head > title") if document else None
    catalogue = abstract.select_one("#abs h1.title")
    if (
        not printed
        or not catalogue
        or not re.fullmatch(r"[A-Za-z]\([0-9]+\)", literal)
        or expression != r"\boldsymbol{" + literal + "}"
    ):
        return None
    name = "".join(
        t for t in catalogue.strings if not t.find_parent(class_="descriptor")
    )
    return (
        literal
        if printed.get_text().replace(visual, literal).split() == name.split()
        and visual in printed.get_text()
        else None
    )


def title_matches(node: Tag, title: str | None, abstract: Tag | None = None) -> bool:
    """MathML's visual glyphs and annotation describe one title expression."""
    heading = deepcopy(node)
    for note in heading.select(".ltx_pubnotes, .ltx_note"):
        note.decompose()
    for linebreak in heading.select("br.ltx_break"):
        linebreak.replace_with(" <br> ")
    expressions = []
    linear = []
    for math in heading.find_all("math"):
        expressions.append(_tex([math, *math.find_all(True)]))
        # The catalogue can spell a single identifier or a simple equality
        # without TeX. Read only the visual row, never its annotation twice.
        visual = math.select_one(":scope > semantics > :first-child")
        terms = (
            visual.find_all(recursive=False)
            if visual and visual.name == "mrow"
            else [visual]
        )
        if all(term and not term.find() for term in terms) and (
            [term.name for term in terms] == ["mi"]
            or [term.name for term in terms] == ["mi", "mo", "mn"]
            and terms[1].get_text() == "="
        ):
            linear.append(
                "".join(
                    unicodedata.normalize("NFKC", term.get_text())
                    if term.name == "mi"
                    else term.get_text()
                    for term in terms
                )
            )
        elif term := _printed_function(terms, expressions[-1], node, abstract):
            linear.append(term)
        math.replace_with("\x01")
    for styled in heading.select("em.ltx_font_italic"):
        styled.insert_before("*")
        styled.insert_after("*")
    fields = re.split(r"(?<!\\)\$([^$]+)(?<!\\)\$", title or "")
    expected = public_field(heading.get_text()).split()
    delivered = "\x01".join(fields[::2]).replace("<br>", " <br> ").split()
    if fields[1::2] == expressions and expected == delivered:
        return True
    citation = abstract.select_one('meta[name="citation_title"]') if abstract else None
    if not citation or fields[1::2] or len(linear) != len(expressions):
        return False
    literal = " ".join(word for word in expected if word != "<br>")
    for term in linear:
        literal = literal.replace("\x01", term, 1)
    if citation["content"].split() != delivered:
        return False
    if delivered == literal.split():
        return True
    # The catalogue may retain a TeX dash that the HTML title and heading
    # both print as a hyphen. The delivered text must match the catalogue.
    document = node.find_parent("html")
    printed = document.select_one("head > title") if document else None
    catalogue = abstract.select_one("#abs h1.title")
    return bool(
        not expressions
        and printed
        and catalogue
        and printed.get_text().split() == expected
        and "".join(
            t for t in catalogue.strings if not t.find_parent(class_="descriptor")
        ).split()
        == delivered
        and ["-" if token == "--" else token for token in delivered] == expected
    )


def _diagram_terms(checks, math, expr, block, resource, paths, objects):
    """Match each embedded file, its TeX identifier and the corresponding position."""
    graphic_selector = "mtext > object[type='image/svg+xml'][data]"
    graphics = math.select(graphic_selector)
    if not graphics:
        return math
    original = _tex([math, *math.find_all(True)])
    symbols = re.findall(r"\\includegraphics(?:\[[^]]*\])?\{([^{}]+)\}", original)
    sources = [urljoin(resource.url, obj["data"]) for obj in graphics]
    names = [url.rsplit("/", 1)[-1].removesuffix(".svg") for url in sources]
    location = resource.resource_id + paths[id(math)]
    checks.check(
        "G4",
        expr.degraded
        and original == math.get("alttext")
        and names == symbols
        and all(
            url == f"{resource.url}/{name}.svg"
            for url, name in zip(sources, names, strict=True)
        ),
        "formula_evidence_missing",
        location,
    )
    start = block.content.index(expr) + 1
    end = start
    while end < len(block.content) and isinstance(block.content[end], ObjectEmbed):
        end += 1
    slots = block.content[start:end]
    checks.check("G4", len(slots) == len(graphics), "representation_missing", location)
    for index, (source, url, name) in enumerate(
        zip(graphics, sources, names, strict=True)
    ):
        use = slots[index] if index < len(slots) else None
        matched = [
            obj
            for obj in objects
            if obj.kind == "formula"
            and any(
                o.source.resource_id == resource.resource_id
                and o.source.node_path == paths[id(source)]
                and o.role == "image"
                for o in obj.origins
            )
        ]
        checks.check(
            "G4",
            len(matched) == 1
            and not matched[0].parent_role
            and matched[0].source_alt == name
            and isinstance(use, ObjectEmbed)
            and use.role == "formula"
            and use.source.node_path == paths[id(source)]
            and use.source.resource_id == resource.resource_id
            and use.object_id == matched[0].object_id
            and [
                r.source_locator.get("url")
                for r in matched[0].representations
                if r.role == "image" and r.selected
            ]
            == [url],
            "object_binding_unresolved",
            resource.resource_id + paths[id(source)],
        )
    # The replacement is evidence from the original URL. Comparing the whole
    # expression catches a misplaced operand even if every file was registered.
    visual = deepcopy(math)
    for image, name in zip(visual.select(graphic_selector), names, strict=True):
        image.replace_with(name)
    return visual


def check_equations(
    checks: Checks,
    table: Tag,
    resource: Resource,
    paths: dict[int, str],
    actual: list[tuple[Section, Paragraph]],
    objects,
) -> None:
    """Check physical lines and the span of each original equation identifier."""

    def path(node: Tag) -> str:
        return paths[id(node)]

    rid = resource.resource_id
    lines = [
        r for r in table.find_all("tr") if r.find("math") or r.get_text(strip=True)
    ]
    # One equation may occupy multiple lines. A separate tag starts a new
    # equation, and explanatory prose always interrupts the aligned display.
    groups: list[list[Tag]] = []
    span = 0
    for row in lines:
        number = row.select_one(".ltx_eqn_eqno")
        owner = row.parent
        same_id = (
            owner is not None
            and owner.name == "tbody"
            and owner.get("id")
            and groups
            and groups[-1][0].parent is owner
            and not groups[-1][0].select_one(".ltx_eqn_eqno")
            and groups[-1][-1].find("math")
        )
        if groups and (span > 0 or same_id) and not number and row.find("math"):
            groups[-1].append(row)
            span -= 1
        else:
            groups.append([row])
            width = str(number.get("rowspan", "1")) if number else "1"
            span = int(width) - 1 if width.isdecimal() else 0
    checks.check(
        "G4",
        len(groups) == len(actual),
        "block_boundary_lost",
        rid + path(table),
        ",".join(dict.fromkeys(s.section_id for s, _ in actual if s.section_id))
        or "article.sections",
    )
    for rows, (section, block) in zip(groups, actual, strict=False):
        row = rows[0]
        owner = row if len(rows) == 1 else row.parent
        assert isinstance(owner, Tag)
        ref = rid + path(owner)
        target = section.section_id or ""
        checks.check(
            "G4",
            block.source.node_path == path(owner)
            or (
                not row.find("math")
                and block.source.node_path.startswith(path(owner) + "/")
            ),
            "block_order_changed",
            ref,
            target,
        )
        if not row.find("math"):
            check_content(
                checks,
                ref,
                target,
                source_events(row, resource.url),
                model_events(block.content),
                source_url=resource.url,
            )
            continue
        labels = [
            (path(t), t.get_text(strip=True))
            for r in rows
            for cell in r.select(".ltx_eqn_eqno")
            if cell.get_text(strip=True)
            for t in (cell.select_one(".ltx_tag") or cell,)
        ]
        numbered = [
            (t.source.node_path, t.value)
            for t in block.content
            if isinstance(t, Text) and t.source.role == "formula_label"
        ]
        checks.check(
            "G4",
            labels == numbered
            and (not labels or block.content[-1].source.role == "formula_label"),
            "formula_label_mismatch",
            ref,
            target,
        )
        expected = []
        for index, line in enumerate(rows):
            if index:
                expected.append((path(line), "equation_break", "\n"))
            for cell in line.find_all(["td", "th"], recursive=False):
                phrase = cell.select_one(".ltx_markedasmath:has(math)")
                for child in phrase.contents if phrase else cell.find_all("math"):
                    if isinstance(child, str):
                        left = child.find_previous_sibling("math")
                        right = child.find_next_sibling("math")
                        role = (
                            "equation_join"
                            if left and right
                            else "equation_prefix"
                            if right
                            else "equation_suffix"
                        )
                        expected.append((path(phrase), role, str(child)))
                    elif child.name == "math":
                        expected.append((path(child), "formula", ""))
                        for image in child.select(
                            "mtext > object[type='image/svg+xml'][data]"
                        ):
                            expected.append((path(image), "image", ""))
                if (
                    "ltx_td" in cell.get("class", ())
                    and not cell.find("math")
                    and not cell.get_text(strip=True)
                ):
                    expected.append((path(cell), "equation_slot", ""))
        cells = [
            (t.source.node_path, t.source.role, t.value if isinstance(t, Text) else "")
            for t in block.content
            if t.source.role != "formula_label"
        ]
        checks.check(
            "G4",
            block.source.role == "equation"
            and cells == expected
            and all(t.source.resource_id == rid for t in block.content),
            "block_boundary_lost",
            ref,
            target,
        )
        formulas = [m for line in rows for m in line.find_all("math")]
        terms = [v for v in block.content if isinstance(v, MathInline)]
        checks.check(
            "G4",
            len(terms) == len(formulas) and all(e.display for e in terms),
            "formula_diagnostic_missing",
            ref,
            target,
        )
        for form, expr in zip(formulas, terms, strict=False):
            visual = _diagram_terms(checks, form, expr, block, resource, paths, objects)
            check_formula(checks, visual, expr, source=rid + path(form), target=target)


def check_arxiv_page(checks, template, node, resource, article):
    """The version link is authoritative for both companion resources."""
    source = resource.resource_id
    version = (article.doi or "").casefold().removeprefix("10.48550/arxiv.")
    is_abstract = template == "arxiv-abstract"
    link = node.select_one(".arxividv a[href]" if is_abstract else "h2 a[href]")
    checks.check(
        "G4",
        link is not None
        and bool(re.search(r"v\d+$", version))
        and urljoin(resource.url, link["href"]).casefold()
        == "https://arxiv.org/abs/" + version,
        "reference_target_mismatch",
        source,
        "doi",
    )
    if is_abstract:
        names = [
            public_field(a.get_text(" ", strip=True)) for a in node.select(".authors a")
        ]
        if names:
            data = article.metadata
            checks.check(
                "G2",
                data.authors == names
                or any(
                    c.get("field") == "authors"
                    and c.get("alternative") == names
                    and c.get("selected") == data.authors
                    and c.get("reason") == "versioned_html_byline"
                    for c in data.field_conflicts
                ),
                "metadata_mismatch",
                source,
                "metadata.authors",
            )
    else:
        files = node.select("a.anc-file-name[href]")
        count = re.search(r"(\d+)\s+ancillary files", node.get_text(" ", strip=True))
        checks.check(
            "G1",
            bool(files and count and int(count[1]) == len(files)),
            "source_entry_missing",
            source,
            "supplementary",
        )


def _identity_text(value: str) -> str:
    return "".join(value.split()).replace("\u200b", "")


def _detached_contribution(root, data, people, versioned, by_source, verify, stars):
    note = root.select_one(
        "article > .ltx_abstract + .ltx_role_footnotetext"
        if stars
        else "article > .ltx_abstract + .ltx_pagination.ltx_role_newpage:empty + .ltx_role_footnotetext"
    )
    if not note or versioned != data.authors:
        return {}
    content = note.find(class_="ltx_note_content")
    marks = [m.get_text(strip=True) for m in note.select("sup.ltx_note_mark")]
    if not content or len(marks) != 2 or not marks[0] or marks[0] != marks[1]:
        return {}
    declaration = "".join(
        s
        for s in content.strings
        if not s.find_parent(class_=["ltx_note_type", "ltx_note_mark"])
    ).strip()
    if any(u.source_label == marks[0] for u in data.affiliations):
        return {}
    if stars:
        if stars != versioned[:2] or declaration.casefold().removeprefix("the ") != (
            "first two authors contributed equally."
        ):
            return {}
        owners = [a.author_id for a in data.author_records[:2]]
    else:
        if not re.fullmatch(r"Equal contributions?\.", declaration, re.I):
            return {}
        names = [
            source_selector(p)
            for p in people
            if (m := p.select_one(":scope > sup.ltx_sup:only-child"))
            and m.get_text(strip=True) == marks[0]
        ]
        if len(names) < 2:
            return {}
        owners = [a.author_id for path in names for a in by_source.get(path, ())]
    location = source_selector(content)
    verify(
        [
            (c.role, c.author_ids, c.source_text)
            for c in data.contributions
            if c.source_selector == location
        ]
        == [("equal_contribution", owners, declaration)],
        location,
        "contributions",
    )
    return dict.fromkeys(owners, location)


def _check_marked_contacts(root, versioned, data, verify):
    """Read alternating name/email and address rows directly from the raw byline."""
    area = root.select_one(
        "article.ltx_document > .ltx_authors > .ltx_creator:only-child"
    )
    if not area or not versioned:
        return None
    controls = area.select("span.ltx_ERROR.undefined")
    if [t.get_text(strip=True) for t in controls] != [
        r"\name",
        r"\email",
        r"\addr",
    ] * len(versioned):
        return None
    names = controls[::3]
    if [str(t.next_sibling).strip() for t in names] != versioned:
        return None
    locations = []
    cards = data.author_records
    verify(data.authors == versioned, source_selector(area), "authors")
    verify(len(data.affiliations) == len(names), source_selector(area), "affiliations")
    for i, (name, email, address) in enumerate(
        zip(names, controls[1::3], controls[2::3], strict=True)
    ):
        verify(
            name.parent is email.parent
            and address.parent.css.match(".ltx_contact.ltx_role_affiliation")
            and address.parent is not name.parent,
            source_selector(name),
            "author_records",
        )
        if i >= len(cards) or i >= len(data.affiliations):
            continue
        card = cards[i]
        unit = data.affiliations[i]
        verify(
            card.source_selector == source_selector(name)
            and unit.source_selector == source_selector(address)
            and unit.text == public_field(str(address.next_sibling).strip())
            and card.affiliation_ids == [unit.affiliation_id],
            source_selector(name),
            "author_records.affiliation_ids",
        )
        locations.append((email, card, "email"))
    for mark in root.select(
        "article > .ltx_abstract + .ltx_role_footnote .ltx_note_content > .ltx_sup"
    ):
        matches = [
            card
            for name, card in zip(names, cards, strict=False)
            if (s := name.parent.find("sup", class_="ltx_sup"))
            and s.get_text(strip=True) == mark.get_text(strip=True) != ""
        ]
        if len(matches) == 1:
            locations.append((mark, matches[0], "author_note"))
    for field, owner, role in locations:
        location = source_selector(field)
        notes = [n for n in data.author_notes if n.source_selector == location]
        verify(
            len(notes) == 1
            and notes[0].role == role
            and notes[0].author_ids == [owner.author_id]
            and notes[0].record_id in owner.note_ids
            and not notes[0].links
            and notes[0].source_text == public_field(str(field.next_sibling).strip()),
            location,
            "author_notes",
        )
    return {source_selector(n) for n, _, _ in locations}


def _check_separate_byline(root, versioned, article, verify):
    """Verify a separate author paragraph against the versioned catalogue and its own keys."""
    printed = root.select_one(
        "article.ltx_document > .ltx_abstract + .ltx_keywords + div.ltx_para > p.ltx_p:only-child"
    )
    contact = root.select_one(
        'article > .ltx_authors > .ltx_creator:only-child .ltx_role_email a[href^="mailto:"]'
    )
    if not printed or not contact or not versioned:
        return False
    names = printed.select(":scope > span.ltx_font_bold")
    fields = printed.select(":scope > sup.ltx_sup")
    address = printed.select_one(":scope > br.ltx_break + span.ltx_font_typewriter")
    labels = [m.get_text(strip=True) for m in fields]
    marks = [
        [m.get_text(strip=True) for m in name.select(":scope > sup.ltx_sup")]
        for name in names
    ]
    if not (
        [
            public_field(" ".join(v.find_all(string=True, recursive=False)).strip())
            for v in names
        ]
        == versioned
        and all(marks)
        and labels
        and len(labels) == len(set(labels))
        and set(labels) == {v for group in marks for v in group}
        and all(
            isinstance(m.next_sibling, str) and m.next_sibling.strip() for m in fields
        )
        and address
        and address.get_text(strip=True)
        == contact.get_text(strip=True)
        == contact["href"].removeprefix("mailto:")
        and printed.select_one(
            ":scope > br.ltx_break + a.ltx_ref.ltx_url[href]:last-child"
        )
    ):
        return False
    data = article.metadata
    key = source_selector(printed.parent)
    verify(
        [(s.kind, s.parent_id) for s in article.sections if s.source_selector == key]
        == [("front_matter", None)],
        key,
        "author_records",
    )
    verify(
        [(a.source_selector, a.display_name) for a in data.author_records]
        == [
            (source_selector(n), name) for n, name in zip(names, versioned, strict=True)
        ],
        key,
        "author_records",
    )
    verify(
        [(u.source_selector, u.source_label, u.text) for u in data.affiliations]
        == [
            (source_selector(n), label, public_field(n.next_sibling.strip()))
            for n, label in zip(fields, labels, strict=True)
        ],
        key,
        "affiliations",
    )
    units = {u.source_label: u.affiliation_id for u in data.affiliations}
    verify(
        [c.affiliation_ids for c in data.author_records]
        == [
            [units.get(label) for label in labels if label in group] for group in marks
        ],
        key,
        "author_records.affiliation_ids",
    )
    return True


def check_byline(checks, root, article, resolver, url, catalogue=None):
    """Compare the quoted names, markers and ownership on the untouched front page."""

    data = article.metadata
    cards = data.author_records
    people = []
    unit_rows = []
    for name in root.select("article.ltx_document .ltx_authors .ltx_personname"):
        # A single source wrapper can hold several rows of author cells.
        # Unit labels come from the separate lines beneath those rows.
        rows = name.select(":scope > .ltx_parbox > .ltx_p")
        cells = [
            cell
            for row in rows
            for cell in row.select(".ltx_tabular .ltx_tr > .ltx_td")
        ]
        units = [
            row for row in rows if row.select_one(":scope > sup.ltx_sup:first-child")
        ]
        labels = {
            label.get_text(strip=True)
            for row in units
            for label in row.select(":scope > sup")
        }
        if cells and all(
            (mark := cell.select_one(":scope > sup.ltx_sup"))
            and mark.get_text(strip=True) in labels
            and isinstance(mark.previous_sibling, str)
            and mark.previous_sibling.strip()
            for cell in cells
        ):
            people.extend(cells)
            unit_rows.extend(units)
        else:
            people.append(name)

    def verify(ok, location, field):
        checks.check(
            "G4", bool(ok), "attribution_mismatch", location, "metadata." + field
        )

    versioned = (
        [
            public_field(" ".join(a.get_text().split()))
            for a in catalogue.select("#abs .authors a")
        ]
        if catalogue
        else []
    )
    if versioned and len(people) > len(versioned):
        names = people[: len(versioned)]
        suffix = people[len(versioned) :]
        numbers = [p.select_one(":scope > sup.ltx_sup") for p in suffix]
        if (
            all(
                marker
                and marker.get_text(strip=True).isdigit()
                and not str(marker.previous_sibling or "").strip()
                and isinstance(marker.next_sibling, str)
                and marker.next_sibling.strip()
                for marker in numbers
            )
            and [str(n.contents[0]).strip() if n.contents else "" for n in names]
            == versioned
            and {
                m.get_text(strip=True) for n in names for m in n.select(":scope > sup")
            }
            == {m.get_text(strip=True) for m in numbers}
        ):
            people = names
            unit_rows.extend(suffix)
    separate = not people and _check_separate_byline(root, versioned, article, verify)
    if not people and not cards and not separate:
        return
    by_source = defaultdict(list)
    for i, card in enumerate(cards):
        by_source[card.source_selector].append(card)
        verify(i == card.source_order, card.source_selector, "author_records")
    ids = {a.author_id for a in cards}
    verify(
        len(ids) == len(cards) and data.authors == [a.display_name for a in cards],
        "primary:byline",
        "authors",
    )
    cited = [public_field(name) for name in resolver.get("authors") or ()]
    if cited and cited != data.authors:
        checks.check(
            "G2",
            any(
                f.get("field") == "authors"
                and f.get("alternative") == cited
                and f.get("selected") == data.authors
                and f.get("reason") == "versioned_html_byline"
                for f in data.field_conflicts
            ),
            "metadata_mismatch",
            "resolver.authors",
            "metadata.authors",
        )

    # Check each name and the following printed markers in place. Never
    # infer an institutional edge from a common address or shared surname.
    order: list[AuthorRecord] = []
    units = {u.affiliation_id: u for u in data.affiliations}
    verify(len(units) == len(data.affiliations), "primary:byline", "affiliations")
    if separate:
        _check_byline_notes(root, data, by_source, verify, url, set(), shared=True)
        return
    contacts = _check_marked_contacts(root, versioned, data, verify)
    if contacts is not None:
        _check_byline_notes(root, data, by_source, verify, url, contacts)
        return
    printed_lines = [
        v.strip() for name in people for v in name.get_text().split("\u2003\n")
    ]
    if printed_lines == versioned and len(printed_lines) > len(people):
        verify(data.authors == printed_lines, "primary:byline", "authors")
    stars = []
    shared_address = None
    if len(people) == 1 and versioned:
        person = people[0]
        rows = (
            "".join(person.find_all(string=True, recursive=False))
            .strip()
            .split("\n\u2003 ")
        )
        supers = person.select(":scope > sup.ltx_sup")
        if (
            rows == versioned
            and 0 < len(supers) < len(rows)
            and all(
                t.get_text(strip=True) == "*"
                and isinstance(t.previous_sibling, str)
                and t.previous_sibling.strip() == rows[i]
                for i, t in enumerate(supers)
            )
        ):
            stars = rows[: len(supers)]
            verify(data.authors == rows, source_selector(person), "authors")
            email = root.select_one(
                '.ltx_authors .ltx_role_affiliation + .ltx_role_email > a[href^="mailto:"]'
            )
            if email:
                field = email.parent.find_previous_sibling()
                group = field.select_one(
                    ":scope > .ltx_contact_name + .ltx_font_typewriter:last-child"
                )
                if group and re.fullmatch(
                    r"\{[^{}\s@,]+(?:,\s*[^{}\s@,]+)+\}@[^\s@,{}]+",
                    group.get_text(strip=True),
                ):
                    shared_address = field
    confirmed = _detached_contribution(
        root, data, people, versioned, by_source, verify, stars
    )
    observed_notes = set(confirmed.values())
    if len(people) == 2 and all(p.select_one(".ltx_parbox > .ltx_p") for p in people):
        printed = [
            name.strip() for name in people[0].get_text(" ", strip=True).split(",")
        ]
        if [name.removesuffix("*") for name in printed] == versioned:
            first = source_selector(people[0])
            verify(
                data.authors == versioned and by_source[first] == cards,
                first,
                "authors",
            )
            declaration = root.select_one(
                "article > .ltx_role_footnotetext:has(+ h1) .ltx_note_content"
            )
            if declaration:
                text = "".join(
                    s
                    for s in declaration.strings
                    if not s.find_parent("annotation")
                    and not s.find_parent(class_=["ltx_note_mark", "ltx_note_type"])
                )
                if text.strip().startswith("*,† denote equal contribution."):
                    owners = [
                        a.author_id
                        for a, n in zip(cards, printed, strict=False)
                        if n.endswith("*")
                    ]
                    position = source_selector(declaration)
                    records = [
                        c for c in data.contributions if c.source_selector == position
                    ]
                    verify(
                        len(records) == 1
                        and records[0].role == "equal_contribution"
                        and records[0].author_ids == owners
                        and [
                            a.author_id
                            for a in cards
                            if a.equal_contribution
                            and records[0].record_id in a.contribution_ids
                        ]
                        == owners,
                        position,
                        "contributions",
                    )
                    observed_notes.add(position)
            _check_byline_notes(
                root, data, by_source, verify, url, observed_notes, shared=True
            )
            return
    if len(people) == 1 and len(versioned) > 1 and data.authors == versioned:
        for address in root.select(
            ".ltx_authors .ltx_role_affiliation:last-child > .ltx_font_typewriter:only-of-type, "
            ".ltx_authors .ltx_role_affiliation:last-child > .ltx_contact_name + .ltx_font_typewriter"
        ):
            if re.fullmatch(
                r"\{[^{}\s@,]+(?:,\s*[^{}\s@,]+)+\}@[^\s@,{}]+",
                address.get_text(strip=True),
            ):
                shared_address = address.parent
    wrapped = {}
    contribution_keys = {}
    for node in people:
        path = source_selector(node)
        group = by_source.get(path, ())
        verify(group, path, "author_records")
        order.extend(group)
        owner = node.find_parent(class_="ltx_creator")
        declared = owner.select(".ltx_role_orcid a[href]") if owner else []
        verify(
            [public_field(a["href"]) for a in declared]
            == [v for a in group for v in a.identifiers],
            path,
            "author_records.identifiers",
        )
        names = _identity_text(
            public_field(
                "".join(
                    t
                    for t in node.strings
                    if not t.find_parent(["sup", "math"])
                    and not t.find_parent(class_="ltx_note")
                )
            )
        )
        if (
            macro := node.select_one(":scope > .ltx_ERROR.undefined")
        ) and macro.get_text(strip=True) == r"\authfootnotemark":
            number = str(macro.next_sibling).strip()
            if number.isdigit() and any(
                marker.get_text(strip=True) == r"\authfootnotetext"
                and re.match(
                    number + r"(?!\d)",
                    marker.find_next_sibling("p").get_text(strip=True),
                )
                for marker in root.select(
                    "article > .ltx_para:has(+ h1.ltx_title_document) > .ltx_ERROR:has(+ p)"
                )
            ):
                names = _identity_text(str(macro.previous_sibling))
        markers = [
            m for m in node.select("sup, math") if not m.find_parent(class_="ltx_note")
        ]
        # A star or dagger in a separately styled name does not establish
        # an institutional edge without a keyed affiliation.
        if (
            len(group) > 1
            and all(m.find_parent("span", class_="ltx_font_bold") for m in markers)
            and not any(unit.source_label for unit in units.values())
            and all(m.get_text(strip=True) in {"*", "†"} for m in markers)
            and [a.display_name for a in group]
            == [
                "".join(t for t in b.strings if not t.find_parent("sup"))
                .strip()
                .lstrip("\u200b")
                for b in node.select(":scope > .ltx_font_bold")
            ]
        ):
            markers = []
        if len(group) > 1 and [a.display_name for a in group] == versioned:
            for mark in markers[len(group) :]:
                if not (
                    isinstance(mark.next_sibling, str)
                    and mark.next_sibling.strip().casefold() == "equal contribution."
                ):
                    continue
                key = mark.get_text(strip=True)
                location = source_selector(mark)
                contributors = [
                    c for c in data.contributions if c.source_selector == location
                ]
                owners = [
                    a.author_id
                    for a, tag in zip(group, markers, strict=False)
                    if key in tag.get_text(strip=True)
                ]
                verify(
                    len(contributors) == 1
                    and contributors[0].role == "equal_contribution"
                    and contributors[0].author_ids == owners
                    and [
                        a.author_id
                        for a in group
                        if a.equal_contribution
                        and contributors[0].record_id in a.contribution_ids
                    ]
                    == owners,
                    location,
                    "contributions",
                )
                observed_notes.add(location)
                contribution_keys[path] = key
        if owner and group and [a.display_name for a in group] == versioned:
            keys = owner.select(".ltx_role_correspondent sup.ltx_sup")
            for key in keys:
                symbol = key.get_text(strip=True)
                value = str(key.next_sibling).strip().removeprefix(": ")
                if value not in {
                    "Core contributors.",
                    "Project lead.",
                    "Corresponding author.",
                }:
                    continue
                # A marker follows the last name before it, not necessarily
                # the next person in the full list (unmarked names can intervene).
                credited = [
                    a.author_id
                    for a in group
                    if any(
                        symbol in mark.get_text(strip=True).split(",")
                        and str(mark.previous_sibling).split(",")[-1].strip()
                        == a.display_name
                        for mark in markers
                    )
                ]
                position = source_selector(key)
                contact = value == "Corresponding author."
                records = data.author_notes if contact else data.contributions
                found = [n for n in records if n.source_selector == position]
                verify(
                    len(found) == 1
                    and found[0].source_text == value
                    and found[0].author_ids == credited
                    and found[0].role
                    == ("correspondence" if contact else "contribution")
                    and [
                        a.author_id
                        for a in group
                        if (
                            a.corresponding and found[0].record_id in a.note_ids
                            if contact
                            else found[0].record_id in a.contribution_ids
                        )
                    ]
                    == credited,
                    position,
                    "author_notes",
                )
                observed_notes.add(position)
            if keys and all(source_selector(key) in observed_notes for key in keys):
                markers = []
        definitions = [
            m
            for m in node.select(":scope > .ltx_text:only-child > sup.ltx_sup")
            if getattr(m.previous_sibling, "name", None) == "br"
            and isinstance(m.next_sibling, str)
            and m.next_sibling.strip()
        ]
        if (
            definitions
            and len(people) == 1
            and len(versioned) > 1
            and len(markers) == len(definitions) + len(versioned)
            and all(
                isinstance(mark.previous_sibling, str)
                and mark.previous_sibling.strip(", \n\t") == expected
                for mark, expected in zip(
                    markers[: len(versioned)], versioned, strict=True
                )
            )
            and all(mark.get_text(strip=True).isdigit() for mark in definitions)
        ):
            wrapped[path] = definitions
            verify([a.display_name for a in group] == versioned, path, "authors")
        for i, author in enumerate(group):
            name = _identity_text(author.display_name)
            names = names.lstrip(",")
            if i and not names.startswith(name):
                names = names.removeprefix("and").removeprefix("&")
            verify(names.startswith(name), path, "authors")
            names = names.removeprefix(name)
            actual = [units[k] for k in author.affiliation_ids if k in units]
            verify(
                len(actual) == len(author.affiliation_ids),
                path,
                "author_records.affiliation_ids",
            )
            if author.author_id in confirmed:
                verify(
                    not actual
                    and author.equal_contribution
                    and any(
                        c.source_selector == confirmed[author.author_id]
                        and c.record_id in author.contribution_ids
                        for c in data.contributions
                    ),
                    path,
                    "author_records.contribution_ids",
                )
            elif stars:
                verify(
                    not actual and not author.equal_contribution, path, "author_records"
                )
            elif markers and i < len(markers):
                field = markers[i]
                symbols = (
                    "".join(x.get_text() for x in field.select("mi,mn"))
                    if field.name == "math"
                    else field.get_text()
                )
                if path in wrapped:
                    symbols = symbols.removeprefix("∗")
                if path in contribution_keys:
                    symbols = symbols.replace(contribution_keys[path], "")
                    # Multiple unit IDs follow the order of the definitions.
                    verify(
                        sorted(symbols) == sorted(a.source_label or "" for a in actual),
                        path,
                        "author_records.affiliation_ids",
                    )
                    continue
                verify(
                    _identity_text(symbols).replace(",", "")
                    == "".join(a.source_label or "" for a in actual),
                    path,
                    "author_records.affiliation_ids",
                )
            elif len(group) > 1:
                verify(not actual, path, "author_records.affiliation_ids")
        if not node.find("br"):
            verify(not names.strip(","), path, "authors")
    # The source can put a final row of *names* in an affiliation field.
    # The corresponding author suffix must be explicit in both inputs.
    fields = root.select(".ltx_authors .ltx_role_affiliation")
    continuation = [
        field
        for field in fields
        if field.select_one(
            ":scope > .ltx_contact_name:first-child + .ltx_font_bold:last-child"
        )
    ]
    lines = [
        " ".join(field.find(class_="ltx_font_bold").get_text().split())
        for field in continuation
    ]
    full = [a.display_name for a in order] + " ".join(lines).split(", ")
    continued = (
        len(lines) > 1
        and full == versioned
        and all(s.endswith(",") for s in lines[:-1])
    )
    shared_rows = set()
    if len(continuation) == 1 and full == versioned:
        row = continuation[0]
        prefix = row.find(class_="ltx_font_bold").previous_sibling
        if isinstance(prefix, str) and prefix.strip() == "[1pt]":
            shared_rows = {
                id(row),
                *(id(f) for f in row.find_next_siblings(class_="ltx_role_affiliation")),
            }
    for field in fields:
        extra = by_source.get(source_selector(field), ())
        printed = _identity_text(
            public_field(
                "".join(
                    t
                    for t in field.strings
                    if not t.find_parent(
                        class_=["ltx_contact_name", "ltx_role_footnote"]
                    )
                )
            )
        )
        if id(field) in shared_rows:
            printed = printed.removeprefix("[1pt]")
        prefix = [card.display_name for card in order]
        remaining = cited[len(prefix) :]
        if (
            remaining
            and cited[: len(prefix)] == prefix
            and printed == _identity_text(",".join(remaining))
        ):
            verify(
                [c.display_name for c in extra] == remaining,
                source_selector(field),
                "authors",
            )
        if extra:
            order.extend(extra)
            line = ",".join(a.display_name for a in extra)
            if continued and field in continuation[:-1]:
                line += ","
            verify(
                cited == data.authors and _identity_text(line) == printed,
                source_selector(field),
                "authors",
            )
        if continued and field in continuation:
            verify(extra, source_selector(field), "authors")
    verify(order == cards, "primary:byline", "author_records")

    fields = root.select(
        ".ltx_authors .ltx_role_affiliation, .ltx_authors .ltx_role_address, .ltx_authors .ltx_personname:has(br)"
    )
    fields.extend(unit_rows)
    seen = []
    for field in fields:
        if field is shared_address:
            continue
        path = source_selector(field)
        if path in by_source and "ltx_personname" not in field.get("class", ()):
            continue
        owner = field.find_parent(class_="ltx_creator")
        members = (
            by_source.get(source_selector(p), ())
            if owner and (p := owner.select_one(".ltx_personname"))
            else ()
        )
        bound = [u for u in data.affiliations if u.source_selector == path]
        if "ltx_personname" in field.get("class", ()):
            # Older versions print unit definitions directly after the names.
            marks = field.find_all(["math", "sup"], recursive=False)
            if marks and marks[0].find_previous_sibling("br") is None:
                marks = marks[len(members) :]
            if path in wrapped:
                marks = wrapped[path]
        else:
            marks = field.find_all("sup", recursive=False)
            if not marks:
                value = "".join(
                    t
                    for t in field.strings
                    if not t.find_parent(
                        class_=["ltx_contact_name", "ltx_role_footnote"]
                    )
                )
                if id(field) in shared_rows:
                    members = []
                    value = value.strip().removeprefix("[1pt]").strip()
                    if field.select_one("a.ltx_url[href]") or re.fullmatch(
                        r"\{[^{}]+\}@\S+", value
                    ):
                        matches = [
                            n for n in data.author_notes if n.source_selector == path
                        ]
                        verify(
                            not bound
                            and len(matches) == 1
                            and not matches[0].author_ids
                            and matches[0].source_text == value
                            and matches[0].links
                            == [a["href"] for a in field.select("a[href]")],
                            path,
                            "author_notes",
                        )
                        observed_notes.add(path)
                        continue
                verify(
                    len(bound) == 1
                    and _identity_text(bound[0].text)
                    == _identity_text(public_field(value)),
                    path,
                    "affiliations",
                )
                for u in bound:
                    actual = [
                        a.author_id
                        for a in cards
                        if u.affiliation_id in a.affiliation_ids
                    ]
                    verify(
                        actual == ([members[0].author_id] if len(members) == 1 else []),
                        path,
                        "author_records.affiliation_ids",
                    )
                    seen.append(u.affiliation_id)
        for mark in marks:
            key = source_selector(mark)
            if key in observed_notes:
                continue
            symbol = (
                mark.get_text(strip=True)
                if mark.name == "sup"
                else "".join(v.get_text() for v in mark.select("mi,mn"))
            )
            candidates = [u for u in data.affiliations if u.source_selector == key]
            verify(
                len(candidates) == 1
                and candidates[0].source_label == symbol
                and _identity_text(candidates[0].text)
                == _identity_text(public_field(str(mark.next_sibling))),
                key,
                "affiliations",
            )
            seen.extend(u.affiliation_id for u in candidates)
    verify(seen == list(units), "primary:byline", "affiliations")
    _check_byline_notes(
        root,
        data,
        by_source,
        verify,
        url,
        observed_notes,
        shared=bool(stars),
        shared_address=shared_address,
    )


def _check_byline_notes(
    root, data, by_source, verify, url, observed, *, shared=False, shared_address=None
):

    notes = [*data.author_notes, *data.contributions]
    funded = []
    fields = root.select(
        ".ltx_authors .ltx_role_email, .ltx_authors .ltx_role_thanks, "
        ".ltx_authors .ltx_personname .ltx_note.ltx_role_footnote, "
        ".ltx_authors .ltx_role_affiliation .ltx_note.ltx_role_footnote, "
        "article > .ltx_note.ltx_role_thanks, h1 .ltx_pubnote.ltx_role_thanks"
    )
    if shared_address:
        fields.insert(0, shared_address)
    for field in fields:
        raw = field.select_one(".ltx_note_content") or field
        key = source_selector(raw)
        creator = field.find_parent(class_="ltx_creator")
        value = "".join(
            t
            for t in raw.strings
            if not t.find_parent(
                class_=[
                    "ltx_contact_name",
                    "ltx_note_mark",
                    "ltx_note_type",
                    "ltx_note_name",
                    "ltx_tag_note",
                ]
            )
        )
        value = public_field(value)
        if field is shared_address or shared and creator:
            members = []
        elif row := field.find_parent(class_="ltx_role_affiliation"):
            names = by_source.get(source_selector(row), ())
            preceding = _identity_text(
                public_field(
                    "".join(str(s) for s in reversed(list(field.previous_siblings)))
                )
            )
            members = [
                person
                for i, person in enumerate(names)
                if preceding
                == _identity_text(",".join(n.display_name for n in names[: i + 1]))
            ]
        elif creator and (person := creator.select_one(".ltx_personname")):
            members = by_source.get(source_selector(person), ())
        else:
            members = [
                a
                for a in data.author_records
                if value.strip().startswith(a.display_name + " ")
            ]
        ids = [a.author_id for a in members]
        matches = [n for n in notes if n.source_selector == key]
        verify(len(matches) == 1, key, "author_notes")
        for note in matches:
            observed.add(key)
            verify(
                note.author_ids == ids
                and _identity_text(note.source_text) == _identity_text(value)
                and note.links
                == [
                    public_field(urljoin(url, a["href"])) for a in raw.select("a[href]")
                ],
                key,
                "author_notes",
            )
            statement = value
            if field.css.match(".ltx_thanks_contribution") and raw.select_one(
                ":scope > br.ltx_break"
            ):
                statement = next(
                    (
                        s
                        for s in raw.find_all(string=True, recursive=False)
                        if s.strip()
                    ),
                    "",
                )
            equal = "contributed equally" in value.casefold() or (
                field.css.match(".ltx_thanks_contribution, .ltx_role_footnote")
                and re.fullmatch(r"Equal Contributions?\.", statement.strip(), re.I)
                is not None
            )
            correspondence = field.css.match(".ltx_thanks_correspondence") or (
                field.css.match(".ltx_role_footnote")
                and re.fullmatch(r"Corresponding Authors?\.", value.strip(), re.I)
                is not None
            )
            verify(
                note.role
                == (
                    "equal_contribution"
                    if equal
                    else "correspondence"
                    if correspondence
                    else "email"
                    if field is shared_address
                    or "ltx_role_email" in field.get("class", [])
                    else "thanks"
                ),
                key,
                "author_notes",
            )
            verify(
                [
                    a.author_id
                    for a in data.author_records
                    if note.record_id in (a.contribution_ids if equal else a.note_ids)
                ]
                == ids,
                key,
                "author_records",
            )
            if equal:
                verify(all(a.equal_contribution for a in members), key, "contributions")
            if correspondence:
                verify(all(a.corresponding for a in members), key, "author_records")
        if "ltx_thanks_funding" in field.get("class", ()):
            funded.append((key, ids, _identity_text(value)))
    # Explicit, separate statements in the last unnumbered section. A name
    # in a thank-you sentence alone is not a funding recipient.
    for wrapper in root.select(
        "article > .ltx_para:has(+ .ltx_bibliography), "
        "article > section:has(+ .ltx_bibliography), "
        "article > section:has(+ .ltx_bibliography) section"
    ):
        heading = wrapper.select_one(":scope > .ltx_title")
        if heading and heading.find(class_="ltx_tag"):
            continue
        label = heading.get_text(strip=True).casefold() if heading else ""
        for paragraph in wrapper.select(":scope > .ltx_p, :scope > .ltx_para .ltx_p"):
            text = " ".join(paragraph.get_text().split())
            key = source_selector(paragraph)
            if not label and not (
                text.casefold().startswith("acknowledg")
                or (
                    text.startswith("We thank ")
                    and any(k in text for k in ("grant ", "contract"))
                )
            ):
                continue
            if label == "declarations" and paragraph.find_parent("li"):
                field = text.partition(":")[0].casefold()
                if field in {"author contribution", "author contributions"}:
                    matches = [
                        r for r in data.contributions if r.source_selector == key
                    ]
                    verify(
                        len(matches) == 1
                        and matches[0].role == "contribution"
                        and matches[0].source_text == public_field(text)
                        and not matches[0].author_ids
                        and matches[0].links
                        == [
                            public_field(urljoin(url, a["href"]))
                            for a in paragraph.select("a[href]")
                        ],
                        key,
                        "contributions",
                    )
                    observed.add(key)
                    continue
                if field != "funding":
                    continue
            elif (label and "acknowledg" not in label) or not any(
                marker in text
                for marker in (
                    "supported by ",
                    "supported in part by ",
                    "acknowledges support from ",
                )
            ):
                continue
            ids = [
                a.author_id
                for a in data.author_records
                if any(
                    value.startswith(a.display_name + " ") and "supported by " in value
                    for value in text.split(". ")
                )
            ]
            funded.append((key, ids, _identity_text(public_field(text))))
    verify(len(observed) == len(notes), "primary:byline", "author_notes")
    verify(
        [
            (n.source_selector, n.recipient_ids, _identity_text(n.source_text))
            for n in data.funding
        ]
        == funded,
        "primary:byline",
        "funding",
    )


def _is_terminal_impact_section(section: Tag | None) -> bool:
    if not isinstance(section, Tag) or not section.css.match(
        "article.ltx_document > section.ltx_section"
    ):
        return False
    items = section.find_all(recursive=False)
    if (
        len(items) < 2
        or not items[0].css.match(".ltx_title")
        or items[0].find(class_="ltx_tag")
        or items[0].get_text(strip=True).casefold() != "impact statement"
        or not items[1].css.match("div.ltx_para")
        or not items[1].select_one(":scope > p.ltx_p:only-child")
    ):
        return False
    for sub in items[2:]:
        parts = sub.find_all(recursive=False)
        if (
            not sub.css.match("section.ltx_subsection")
            or len(parts) != 2
            or not parts[0].css.match("h3.ltx_title")
            or parts[0].find(class_="ltx_tag")
            or not parts[1].css.match("div.ltx_para")
            or not parts[1].select_one(
                ":scope > :is(p.ltx_p, ul.ltx_itemize):only-child"
            )
        ):
            return False
    following = section.find_next_sibling()
    if following and following.css.match("section.ltx_section"):
        thanks = following.select_one(":scope > .ltx_title")
        if (
            not thanks
            or thanks.find(class_="ltx_tag")
            or not re.fullmatch(
                r"acknowledgements?|acknowledgments?", thanks.get_text(strip=True), re.I
            )
        ):
            return False
        following = following.find_next_sibling()
    return bool(following and following.css.match("section.ltx_bibliography"))


def _terminal_impact_statement(title: Tag) -> bool:
    """A standalone declaration can precede the bibliography or the final thanks."""
    owner = title.parent
    if not isinstance(owner, Tag):
        return False
    if _is_terminal_impact_section(owner):
        return True
    return bool(
        owner.css.match("section.ltx_subsection")
        and _is_terminal_impact_section(owner.parent)
    )


def check_section_owners(checks, root, paths, headings):
    """A preamble is never the parent of a peer LaTeXML section."""
    owners: dict[int, Section] = {}
    scopes = set()
    previous = -1
    for title in root.select(
        "article :is(section:not(.ltx_bibliography), .ltx_theorem, .ltx_proof) > .ltx_title"
    ):
        if title.css.match(
            ".ltx_inline-block svg.ltx_picture foreignobject .ltx_title"
        ):
            # The inline vector owns this heading, checked with its text below.
            continue
        source = title.parent
        path = paths[id(title)]
        section = headings.get(path)
        if section is None:
            checks.issue("G2", "block_missing", "primary" + path)
            continue
        parent = next((owners[id(a)] for a in source.parents if id(a) in owners), None)
        checks.check(
            "G4",
            section.parent_id == (parent.section_id if parent else None)
            and section.source_scope_id not in scopes
            and section.continuation_of is None
            and section.source_order > previous,
            "section_owner_mismatch",
            "primary" + path,
            section.section_id,
        )
        owners[id(source)] = section
        scopes.add(section.source_scope_id)
        previous = section.source_order
        if (
            _terminal_impact_statement(title)
            or source.css.match(
                ".ltx_appendix, .ltx_appendix *, .ltx_acknowledgements, .ltx_acknowledgments"
            )
            or (
                not title.find(class_="ltx_tag")
                and title.get_text(strip=True)
                .casefold()
                .startswith(("acknowledg", "declarations", "supplementary information"))
                and source.find_next("section", class_="ltx_bibliography")
                and not source.find_next(class_="ltx_tag_section")
            )
        ):
            checks.check(
                "G4",
                section.kind == section.region == "back_matter",
                "section_owner_mismatch",
                "primary" + path,
                section.section_id,
            )


def program_control(listing, program):
    """Check literal lines against the download and diff escapes against both layers."""
    if not isinstance(listing, Tag) or not listing.css.match(
        "div.ltx_listing.ltx_lstlisting"
    ):
        return None
    control = listing.select_one(
        ':scope > .ltx_listing_data > a[download][href^="data:text/plain;base64,"]:only-child'
    )
    if not control:
        return None
    try:
        raw = base64.b64decode(
            control["href"].partition(",")[2], validate=True
        ).decode()
    except ValueError:
        return None
    runs = getattr(program, "colors", ())
    if not runs:
        if r"~\diff" not in raw:
            return control if raw == program.text else None
        rows = listing.find_all(class_="ltx_listingline", recursive=False)
        source = raw.split("\n")
        actual = program.text.split("\n")
        if len(source) != len(actual):
            return None
        for i, (value, line) in enumerate(zip(source, actual, strict=True)):
            if not value.startswith((r"~\diffadd{", r"~\diffremove{")):
                if line != value:
                    return None
                continue
            command, _, argument = value.partition("{")
            sign = {r"~\diffadd": "+", r"~\diffremove": "-"}.get(command)
            if not sign or not argument.endswith("}~") or i >= len(rows):
                return None
            if not line.startswith(sign) or rows[i].get_text().rstrip("\n") != line:
                return None
            body = argument[:-2]
            code = line[1:]
            if body.startswith(r"\hspace*{"):
                _, _, body = body.partition("}")
                if not code or not code[0].isspace():
                    return None
                code = code.lstrip()
            if code != body:
                return None
        return control
    # Reinsert the paired escapes using model offsets. A coloured region can
    # go across several source lines, including an intervening empty line.
    result = []
    cursor = 0
    for run in runs:
        between = program.text[cursor : run.start]
        if cursor and between.strip("\n"):
            result.extend(("*!", between, "!*"))
        elif not cursor:
            result.extend((between, "!*"))
        else:
            result.append(between)
        result.append(program.text[run.start : run.end])
        cursor = run.end
    result.extend(("*!", program.text[cursor:]))
    return control if "".join(result) == raw else None


def check_latexml(
    checks: Checks,
    node: Tag,
    resource: Resource,
    paths: dict[int, str],
    article: ArticleModel,
    sources,
) -> None:
    rid = resource.resource_id
    registry = article.object_registry
    objects = list(registry.objects.values()) if registry else []
    blocks = {
        item.source.node_path: (i, section, item)
        for i, section in enumerate(article.sections)
        for item in walk_content(section.segments)
        if item.source.resource_id == rid and isinstance(item, Paragraph)
    }
    checks.check("G1", bool(blocks), "source_unclaimed", rid + paths[id(node)])
    for report in node.select(":scope > .ltx_para:has(+ h1.ltx_title_document)"):
        tag = report.select_one(":scope > .ltx_ERROR.undefined:first-child")
        value = report.select_one(":scope > p.ltx_p:last-child")
        if not tag or tag.get_text(strip=True) != r"\reportnumber" or not value:
            continue
        path = paths[id(value)]
        actual = blocks.get(path)
        checks.check(
            "G4",
            bool(
                actual
                and actual[1].region == actual[1].kind == "front_matter"
                and actual[1].source_selector == source_selector(report)
                and not actual[1].parent_id
            ),
            "section_owner_mismatch",
            rid + path,
        )
    bibliography = node.select_one(":scope > section.ltx_bibliography")
    if bibliography and bibliography.find_previous_sibling(
        "section", class_="ltx_section"
    ):
        end = list(bibliography.next_siblings)
        figures = [n for n in end if isinstance(n, Tag)]
        if (
            figures
            and all(
                f.name == "figure"
                and f.get("id")
                and "ltx_figure" in f.get("class", ())
                and f.select_one(":scope > figcaption > .ltx_tag_figure")
                for f in figures
            )
            and not any(str(t).strip() for t in end if not isinstance(t, Tag))
        ):
            paths_in_order = [paths[id(f)] for f in figures]
            actual = [
                (section, path)
                for section in article.sections
                for item in walk_content(section.segments)
                if isinstance(item, ObjectEmbed) and item.source.resource_id == rid
                for path in paths_in_order
                if item.source.node_path.startswith(path + "/")
            ]
            checks.check(
                "G4",
                list(dict.fromkeys(path for _, path in actual)) == paths_in_order
                and len({section.section_id for section, _ in actual}) == 1
                and all(
                    section.region == section.kind == "back_matter"
                    and section.source_selector == source_selector(figures[0])
                    and not (
                        section.heading or section.parent_id or section.continuation_of
                    )
                    for section, _ in actual
                ),
                "section_owner_mismatch",
                rid + paths_in_order[0],
            )
    for intro in node.select(
        ":scope > section.ltx_bibliography + div.ltx_para:has(+ section.ltx_appendix)"
    ):
        references = intro.select(":scope > p.ltx_p a.ltx_ref[href]")
        if not references and (
            intro.find("a")
            or not intro.select_one(":scope > p.ltx_p:only-child")
            or not intro.find_previous_sibling("section", class_="ltx_section")
        ):
            continue
        if not all(
            ref["href"].startswith("#")
            and (target := node.find(id=ref["href"][1:]))
            and target.css.match("article > section.ltx_appendix")
            and target.find_previous_sibling(class_="ltx_para") is intro
            for ref in references
        ):
            continue
        for paragraph in intro.select(":scope > p.ltx_p"):
            path = paths[id(paragraph)]
            actual = blocks.get(path)
            checks.check(
                "G4",
                bool(
                    actual
                    and actual[1].region == actual[1].kind == "back_matter"
                    and actual[1].source_selector == source_selector(intro)
                    and not (
                        actual[1].heading
                        or actual[1].parent_id
                        or actual[1].continuation_of
                    )
                ),
                "section_owner_mismatch",
                rid + path,
                actual[1].section_id or "" if actual else "",
            )
    for paragraph in node.select(
        ":scope > .ltx_para:has(+ .ltx_bibliography) > .ltx_p"
    ):
        text = " ".join(paragraph.get_text().split())
        if (
            text.startswith("We thank ")
            and "under contracts " in text
            or paragraph.select_one(":scope > .ltx_font_bold")
            and text.startswith("Acknowledgment.")
            and "Grant No." in text
        ):
            path = paths[id(paragraph)]
            actual = blocks.get(path)
            checks.check(
                "G4",
                bool(
                    actual
                    and actual[1].region == actual[1].kind == "back_matter"
                    and actual[1].parent_id is None
                ),
                "section_owner_mismatch",
                rid + path,
                actual[1].section_id or "" if actual else "",
            )
    links: dict[str, list[Link]] = defaultdict(list)
    programs: dict[str, list[CodeBlock]] = defaultdict(list)
    fields = [(*s.rich_heading, *s.segments) for s in article.sections]
    fields.extend(content for obj in objects for _, content in obj.content_fields())
    for field in fields:
        for item in walk_content(field):
            if isinstance(item, Link) and item.source.resource_id == rid:
                links[item.source.node_path].append(item)
            if isinstance(item, CodeBlock) and item.source.resource_id == rid:
                programs[item.source.node_path].append(item)
    for contact in node.select(".ltx_authors a[href]"):
        address = paths[id(contact)]
        checks.check(
            "G4",
            [item.destination for item in links[address]]
            == [urljoin(resource.url, contact["href"])],
            "reference_target_mismatch",
            rid + address,
            "author notes",
        )
    for listing in node.select(
        "div.ltx_listing.ltx_lstlisting:has(> .ltx_listing_data)"
    ):
        if listing.find_parent("svg"):
            continue
        key = paths[id(listing)]
        blocks_here = programs.get(key, ())
        if not blocks_here:
            if listing.select_one(
                ':scope > .ltx_listing_data > a[download][href^="data:text/plain;base64,"]'
            ):
                checks.issue("G4", "block_boundary_lost", rid + key)
            continue
        block = blocks_here[0]
        checks.check(
            "G4",
            len(blocks_here) == 1 and program_control(listing, block) is not None,
            "block_boundary_lost",
            rid + key,
        )
        colors = getattr(block, "colors", ())
        if colors:
            marks = [
                s
                for s in listing.select(".ltx_listingline > span.ltx_font_typewriter")
                if "--ltx-fg-color:" in s.get("style", "")
            ]
            checks.check(
                "G4",
                len(marks) == len(colors),
                "inline_semantics_lost",
                rid + key,
            )
            for span, run in zip(marks, colors, strict=False):
                native = " ".join(span.get_text().split())
                value = " ".join(block.text[run.start : run.end].split())
                checks.check(
                    "G4",
                    run.source.resource_id == rid
                    and run.source.node_path == paths[id(span)]
                    and span["style"].endswith("--ltx-fg-color:" + run.color + ";")
                    and value.replace("'", "’").replace("`", "‘") == native,
                    "inline_semantics_lost",
                    rid + paths[id(span)],
                )
    for field in node.select(".ltx_role_journal, .ltx_role_ccs, div.ltx_dates"):
        path = paths[id(field)]
        value = " ".join(
            "".join(
                s
                for s in field.strings
                if not s.find_parent(
                    class_=["ltx_note_name", "ltx_note_mark", "ltx_note_type"]
                )
            ).split()
        )
        classes = field.get("class", ())
        if "ltx_role_ccs" in classes:
            checks.check(
                "G2",
                article.metadata.keywords.count(value) == 1,
                "metadata_mismatch",
                rid + path,
                "metadata.keywords",
            )
            continue
        if "ltx_role_journal" in classes:
            value = "Journal: " + value
        actual = blocks.get(path)
        checks.check(
            "G2",
            bool(
                actual
                and actual[1].kind == "back_matter"
                and " ".join(
                    "".join(
                        t.value
                        for t in walk_content(actual[2].content)
                        if isinstance(t, Text)
                    ).split()
                )
                == value
            ),
            "metadata_mismatch",
            rid + path,
            "back_matter",
        )
    for field in node.select(".ltx_classification:has(.ltx_title_classification)"):
        label = field.select_one(".ltx_title_classification")
        assert label
        name = label.get_text(strip=True).casefold()
        value = " ".join(
            "".join(s for s in field.strings if label not in s.parents).split()
        )
        path = paths[id(field)]
        if name == "keywords":
            words = [w.strip() for w in value.split(",") if w.strip()]
            checks.check(
                "G2",
                [w for w in article.metadata.keywords if w in words] == words,
                "metadata_mismatch",
                rid + path,
                "metadata.keywords",
            )
        elif name == "pacs":
            actual = blocks.get(path)
            checks.check(
                "G2",
                bool(
                    actual
                    and actual[1].kind == "back_matter"
                    and "".join(
                        t.value for t in actual[2].content if isinstance(t, Text)
                    )
                    == "PACS: " + value
                ),
                "metadata_mismatch",
                rid + path,
            )
    table_notes = {
        (obj.object_id, embedded.source.node_path): (
            i,
            section,
            obj.notes[embedded.source.ordinal],
        )
        for i, section in enumerate(article.sections)
        for embedded in walk_content(section.segments)
        if isinstance(embedded, ObjectEmbed)
        and embedded.role == "note"
        and embedded.source.resource_id == rid
        and registry
        and (obj := registry.objects.get(embedded.object_id))
        and obj.kind == "table"
        and 0 <= embedded.source.ordinal < len(obj.notes)
    }
    for note in node.select(
        "span.ltx_note:is(.ltx_role_footnote, .ltx_role_endnote), "
        ":scope > span.ltx_note.ltx_role_footnotetext, "
        ":scope > .ltx_keywords + span.ltx_note.ltx_role_affiliationnotice"
    ):
        content = note.select_one(".ltx_note_content")
        if not content:
            continue
        location = paths[id(content)]
        actual = blocks.get(location)
        if (
            (cell := note.find_parent(class_="ltx_td"))
            and (table := cell.find_parent("figure", class_="ltx_table"))
            and table.select_one(":scope > figcaption .ltx_tag_table")
        ):
            table_path = paths[id(table)]
            entries = [
                entry
                for obj in objects
                if obj.kind == "table"
                and any(
                    origin.source.node_path == table_path
                    and origin.role == "definition"
                    for origin in obj.origins
                )
                and (entry := table_notes.get((obj.object_id, location)))
                and entry[2].source.node_path == location
                and isinstance(entry[2], Paragraph)
            ]
            checks.check(
                "G4",
                not actual and len(entries) == 1,
                "object_binding_unresolved",
                rid + location,
            )
            actual = entries[0] if len(entries) == 1 else None
        checks.check("G2", bool(actual), "block_missing", rid + location)
        if not actual:
            continue
        i, section, block = actual
        if note.css.match(
            "article > .ltx_role_footnotetext, "
            ".ltx_keywords + .ltx_role_affiliationnotice"
        ):
            checks.check(
                "G4",
                section.kind == "back_matter"
                and not section.parent_id
                and section.source_selector == source_selector(note),
                "section_owner_mismatch",
                rid + location,
                section.section_id or "",
            )
        anchor = note.find_parent(["li", "p", "figcaption"])
        if anchor and anchor.name == "p" and not cell:
            base = blocks.get(paths[id(anchor)])
            checks.check(
                "G4",
                bool(
                    base
                    and i == base[0] + 1
                    and section.kind == "back_matter"
                    and section.parent_id
                    == (base[1].continuation_of or base[1].section_id)
                ),
                "section_owner_mismatch",
                rid + location,
                section.section_id or "",
            )
        original = deepcopy(content)
        for aux in original.select(".ltx_tag_note, .ltx_note_type, .ltx_note_mark"):
            aux.decompose()
        expected = list(source_events(original, resource.url))
        if marker := note.select_one(":scope > .ltx_note_mark"):
            expected[:0] = [
                ("sup", ""),
                ("text", marker.get_text(strip=True)),
                ("/sup", ""),
            ]
        check_content(
            checks,
            rid + location,
            section.section_id or "",
            expected,
            model_events(block.content),
            source_url=resource.url,
        )

    _check_graphics(checks, node, resource, paths, objects, links, programs, sources)


def _caption_images(checks, resource, paths, objects, outer, parent):
    images = outer.select(":scope > figcaption > img.ltx_graphics[src]")
    if not images:
        return set()
    rid = resource.resource_id
    expected = [paths[id(img)] for img in images]
    members = [
        (origin.source.node_path, obj)
        for obj in objects
        for origin in obj.origins
        if origin.role == "image"
        and origin.source.resource_id == rid
        and origin.source.node_path in expected
    ]
    checks.check(
        "G4",
        [path for path, _ in members] == expected
        and parent is not None
        and [
            (item.source.node_path, item.object_id, item.role)
            for item in walk_content(parent.rich_caption)
            if isinstance(item, ObjectEmbed) and item.source.node_path in expected
        ]
        == [(path, obj.object_id, "image") for path, obj in members],
        "block_order_changed",
        rid + paths[id(outer)],
    )
    for img, (path, obj) in zip(images, members, strict=False):
        checks.check(
            "G3",
            parent is not None
            and obj.parent_object_id == parent.object_id
            and obj.parent_role == "caption"
            and [
                rep.source_locator.get("url")
                for rep in obj.representations
                if rep.role == "image"
            ]
            == [urljoin(resource.url, img["src"])],
            "object_binding_unresolved",
            rid + path,
            obj.object_id,
        )
    return set(expected)


def _panel_groups(checks, rid, paths, objects, definitions, outer, parent, graphics):
    # A panel with two plots of its own is a distinct intermediate object.
    # A column wrapping other labelled figures is only a layout container.
    groups = {}
    containers = set()
    for panel in outer.select("figure.ltx_figure_panel"):
        if panel.find_parent("figure") is not outer:
            continue
        plots = [g for g in graphics if g.find_parent("figure") is panel]
        if len(plots) < 2:
            continue
        location = paths[id(panel)]
        container = definitions.get(location)
        checks.check(
            "G4",
            container is not None
            and container.kind == "figure_panel"
            and container.parent_role == "panel"
            and container.parent_object_id == parent.object_id
            and [r.role for r in container.representations] == ["structured_markdown"],
            "object_binding_unresolved",
            rid + location,
            parent.object_id,
        )
        containers.add(id(panel))
        for plot in plots:
            groups[id(plot)] = container
    if groups:
        nodes = containers | {id(graphic) for graphic in graphics}
        order = [
            paths[id(outer)],
            *(paths[id(n)] for n in outer.descendants if id(n) in nodes),
        ]
        checks.check(
            "G4",
            [
                origin.source.node_path
                for obj in objects
                for origin in obj.origins
                if origin.source.resource_id == rid and origin.source.node_path in order
            ]
            == order,
            "block_order_changed",
            rid + paths[id(outer)],
            parent.object_id,
        )
    return groups


def _check_graphics(checks, node, resource, paths, objects, links, programs, sources):
    """Each printed figure owns its media, whether in one float or in a shared layout."""
    rid = resource.resource_id
    pictures = node.select(
        ".ltx_inline-block svg.ltx_picture:has(foreignobject), "
        "figure svg.ltx_picture:has(img[src], svg)"
    )
    picture_ids = {id(picture) for picture in pictures}
    for svg in pictures:
        # An embedded drawing must survive in its containing vector. It does
        # not have a second independent image representation.
        if any(id(parent) in picture_ids for parent in svg.parents):
            continue
        location = paths[id(svg)]
        images = [
            (obj, rep.source_locator)
            for obj in objects
            if any(
                o.source.resource_id == rid
                and o.source.node_path == location
                and o.role == "image"
                for o in obj.origins
            )
            for rep in obj.representations
            if rep.role == "image"
        ]
        prefix = "data:image/svg+xml;base64,"
        if len(images) != 1 or not images[0][1].get("url", "").startswith(prefix):
            checks.issue("G3", "representation_missing", rid + location)
            continue
        obj, locator = images[0]
        raw = base64.b64decode(locator["url"][len(prefix) :], validate=True)
        vector = ElementTree.fromstring(raw)
        if svg.select_one("foreignobject :is(svg, pre, code)"):
            children = [
                (item.tag, item.get("id"), "".join(item.itertext()))
                for item in vector.iter()
                if item is not vector
                and item.tag.split("}")[-1] in {"svg", "pre", "code"}
            ]
            expected = [
                (
                    "{http://www.w3.org/2000/svg}svg"
                    if child.name == "svg"
                    else "{http://www.w3.org/1999/xhtml}" + child.name,
                    child.get("id"),
                    child.get_text(),
                )
                for child in svg.select("svg, pre, code")
            ]
            checks.check(
                "G4", children == expected, "inline_semantics_lost", rid + location
            )
        checks.check(
            "G4",
            "".join(vector.itertext()) == svg.get_text()
            and [item.get("id") for item in vector.findall(".//{*}math")]
            == [item.get("id") for item in svg.select("math")],
            "inline_semantics_lost",
            rid + location,
        )
        if svg.select_one("foreignobject img[src]"):
            original = deepcopy(svg)
            bitmaps = {
                r.url: r.body for r in sources.resources.values() if r.kind == "image"
            }
            external = False
            for image in original.select("foreignobject img[src]"):
                address = image["src"]
                if address and not address.startswith(("data:image/", "#")):
                    target = urljoin(resource.url, address)
                    if target in bitmaps and target.startswith(resource.url + "/"):
                        image["src"] = (
                            "data:image/png;base64,"
                            + base64.b64encode(bitmaps[target]).decode()
                        )
                        if (
                            svg.get("width") == svg.get("height") == "1"
                            and svg.get("viewbox") == "0 0 1 1"
                        ):
                            # A unit canvas cannot substitute for the file. Check
                            # that the sole original graphic was actually delivered.
                            rep = obj.representation("image")
                            external |= not (
                                [n.name for n in svg.find_all(True)]
                                == "g foreignobject span span div span img".split()
                                and not svg.get_text(strip=True)
                                and rep.media_id
                                and rep.evidence.get("content_type") == "image/png"
                                and rep.evidence.get("download_url") == target
                                and locator.get("full_size_url") == target
                            )
                    else:
                        external = True
                        image["src"] = public_field(target)
            delivered = BeautifulSoup(raw.decode(), "xml").find("svg")
            checks.check(
                "G4",
                bool(
                    delivered
                    and svg_content_signature(delivered)
                    == svg_content_signature(original)
                ),
                "inline_semantics_lost",
                rid + location,
            )
            if external:
                checks.issue(
                    "G3", "unsupported_media", rid + location, "embedded_image"
                )
        if svg.css.match("figure.ltx_table td > .ltx_inline-block > svg"):
            original = svg_content_signature(svg)
            saved = BeautifulSoup(raw.decode(), "xml").find("svg")
            checks.check(
                "G4",
                saved and svg_content_signature(saved) == original,
                "inline_semantics_lost",
                rid + location,
            )
            # The visible label comes from the foreground, not the hidden
            # TeX annotation. The last coincident filled path is on top.
            layers = svg.select("g[fill] > path[d]")
            printed = "".join(t for t in svg.strings if not t.find_parent("annotation"))
            if (
                re.fullmatch(r"[↑↓]\d+\.\d+", printed)
                and len(layers) == 2
                and layers[0]["d"] == layers[1]["d"]
                and layers[1].parent.get("fill-opacity") == "1.0"
            ):
                checks.check(
                    "G4",
                    obj.kind == "table_graphic"
                    and obj.source_alt == printed
                    and locator.get("background_color") == layers[1].parent["fill"],
                    "inline_semantics_lost",
                    rid + location,
                )
    definitions = {
        origin.source.node_path: obj
        for obj in objects
        for origin in obj.origins
        if origin.role == "definition" and origin.source.resource_id == rid
    }
    targets = {
        f["id"]: definitions.get(paths[id(f)])
        for f in node.select("figure.ltx_figure[id]")
    }
    for block in node.select("article.ltx_document > div.ltx_logical-block"):
        parts = block.find_all(recursive=False)
        if len(parts) != 2 or not parts[0].css.match("div.ltx_para"):
            continue
        row, holder = parts
        svg = row.select_one(
            ':scope > object.ltx_graphics[data][type="image/svg+xml"]:only-child'
        )
        caption = holder.select_one(":scope > figcaption:only-child > .ltx_tag_figure")
        key = holder.get("id", "")
        if not (
            svg
            and caption
            and key in targets
            and (match := re.search(r"(?:^|\.)F(\d+)$", key))
            and caption.get_text(strip=True).rstrip(":.") == "Figure " + match[1]
            and not any(
                t.strip()
                for n in (block, row, holder)
                for t in n.find_all(string=True, recursive=False)
            )
            and not any(
                n.get("id") and node.find("a", href="#" + n["id"]) for n in (row, svg)
            )
        ):
            continue
        refs = node.find_all("a", href="#" + key)
        if not refs or any(link.get_text(strip=True) != match[1] for link in refs):
            continue
        path = paths[id(svg)]
        images = [
            (
                obj,
                rep.source_kind,
                rep.source_locator.get("url"),
                rep.source_locator.get("image_id"),
            )
            for obj in objects
            if any(
                o.role == "image" and o.source.node_path == path for o in obj.origins
            )
            for rep in obj.representations
            if rep.role == "image"
        ]
        owner = targets[key]
        checks.check(
            "G3",
            bool(
                owner
                and owner.label == "Figure " + match[1]
                and images
                == [
                    (
                        owner,
                        "arxiv_html_object",
                        urljoin(resource.url, svg["data"]),
                        svg.get("id"),
                    )
                ]
            ),
            "object_binding_unresolved",
            rid + path,
            owner.object_id if owner else "",
        )
    for grid in node.select(".ltx_abstract > table.ltx_tabular:has(td[rowspan])"):
        owner = definitions.get(paths[id(grid)])
        for image in grid.select('td object[type="image/svg+xml"][data], td img[src]'):
            location = paths[id(image)]
            expected = urljoin(resource.url, image.get("data") or image["src"])
            bindings = [
                (obj.parent_object_id, obj.parent_role, rep.source_locator.get("url"))
                for obj in objects
                if obj.kind == "table_graphic"
                and any(
                    origin.role == "image"
                    and origin.source.resource_id == rid
                    and origin.source.node_path == location
                    for origin in obj.origins
                )
                for rep in obj.representations
                if rep.role == "image"
            ]
            checks.check(
                "G3",
                bool(owner and bindings == [(owner.object_id, "table_cell", expected)]),
                "object_binding_unresolved",
                rid + location,
                owner.object_id if owner else "",
            )
    for group in node.select("figure.ltx_table[id]"):
        if group.select_one(":scope > figcaption"):
            continue
        labels = group.select(".ltx_flex_table figure > figcaption .ltx_tag_figure")
        native = group["id"]
        number = re.search(r"(?:^|\.)T(\d+)$", native)
        incoming = node.find_all("a", href="#" + native)
        if (
            len(labels) > 1
            and number
            and incoming
            and all(link.get_text(strip=True) == number[1] for link in incoming)
        ):
            found = [
                marker.find_parent("figure")
                for marker in labels
                if marker.get_text(strip=True).rstrip(":.") == "Table " + number[1]
            ]
            if len(found) == 1:
                targets[native] = definitions.get(paths[id(found[0])])
    # A caption's linked notebook icon is a child of the caption. Its
    # original click target and its image must both survive at this position.
    icons = set()
    for icon in node.select(
        'figure.ltx_figure figcaption a[href] object.ltx_graphics[type="image/svg+xml"][data]'
    ):
        address = paths[id(icon)]
        icons.add(address)
        control = icon.find_parent("a")
        owner = definitions.get(paths[id(icon.find_parent("figure"))])
        refs = links[paths[id(control)]]
        actual = [
            obj
            for obj in objects
            if any(
                o.role == "image"
                and o.source.resource_id == rid
                and o.source.node_path == address
                for o in obj.origins
            )
        ]
        checks.check(
            "G3",
            bool(
                owner
                and len(actual) == 1
                and actual[0].parent_object_id == owner.object_id
                and actual[0].parent_role == "caption"
                and [
                    r.source_locator.get("url")
                    for r in actual[0].representations
                    if r.role == "image"
                ]
                == [urljoin(resource.url, icon["data"])]
                and len(refs) == 1
                and refs[0].destination == urljoin(resource.url, control["href"])
                and [
                    item.object_id
                    for item in walk_content(refs[0].children)
                    if isinstance(item, ObjectEmbed)
                ]
                == [actual[0].object_id]
            ),
            "object_binding_unresolved",
            rid + address,
            owner.object_id if owner else "",
        )
    for listing in node.select(
        "figure.ltx_figure div.ltx_lstlisting, "
        "figure.ltx_float.ltx_lstlisting > div.ltx_lstlisting"
    ):
        figure = listing.find_parent("figure")
        marker = figure.select_one(":scope > figcaption .ltx_tag_figure")
        standalone = figure.select_one(":scope > figcaption > .ltx_tag_float")
        if not (marker or standalone):
            continue
        owner = definitions.get(paths[id(figure)])
        if marker:
            checks.check(
                "G3",
                bool(
                    owner
                    and owner.kind == "figure"
                    and owner.label == marker.get_text(strip=True).rstrip(":.")
                    and figure.get("id") in owner.reference_targets
                ),
                "object_binding_unresolved",
                rid + paths[id(figure)],
            )
        control = listing.select_one(
            '.ltx_listing_data a[download][href^="data:text/plain;base64,"]'
        )
        if not control:
            continue
        raw = base64.b64decode(control["href"].partition(",")[2], validate=True)
        visible = [
            line.get_text().strip() for line in listing.select(".ltx_listingline")
        ]
        source = [line.strip() for line in raw.decode().splitlines()]
        if len(visible) == len(source) and all(
            len(a) == len(b)
            and all(
                a[i] == value or a[i] == {"'": "’", "`": "‘"}.get(value)
                for i, value in enumerate(b)
            )
            for a, b in zip(visible, source, strict=True)
        ):
            key = paths[id(listing)]
            checks.check(
                "G4",
                [code.text.encode() for code in programs[key]] == [raw],
                "block_boundary_lost",
                rid + key,
                owner.object_id if owner else "",
            )
            if standalone:
                number = " ".join(standalone.get_text().split()).rstrip(":")
                checks.check(
                    "G3",
                    bool(
                        owner
                        and owner.kind == "figure"
                        and owner.label == number
                        and figure.get("id") in owner.reference_targets
                    ),
                    "object_binding_unresolved",
                    rid + paths[id(figure)],
                )
                targets[figure["id"]] = owner
    for outer in node.select("figure.ltx_figure"):
        if outer.select_one(".ltx_tag_table"):
            continue
        ancestor = outer.find_parent("figure")
        if ancestor and (
            not ancestor.find("table", class_="ltx_tabular")
            or ancestor.select_one(":scope > figcaption .ltx_tag_figure")
            and ancestor.find("table", class_="ltx_figure_panel")
        ):
            continue
        graphics = [
            img
            for img in outer.select("img, object[data], svg.ltx_picture")
            if not img.find_parent(["figcaption", "svg", "object"])
        ]
        grids = [
            grid
            for grid in outer.select("table.ltx_tabular")
            if grid.find_parent(["figure", "table", "figcaption"]) is outer
            and (
                grid.find_parent(class_="ltx_figure_panel")
                or "ltx_figure_panel" in grid.get("class", ())
                or grid.find("th")
                and grid.find(["img", "object"])
            )
        ]
        if (
            outer.find("table", class_="ltx_tabular")
            and outer.find("figure")
            and not grids
        ):
            continue
        if not graphics and not grids:
            continue
        root = paths[id(outer)]
        parent = definitions.get(root)
        nested_panel = bool(
            len(graphics) == 1
            and graphics[0].find_parent("figure") is not outer
            and outer.select_one(":scope > figcaption .ltx_tag_figure")
            and graphics[0]
            .find_parent("figure")
            .select_one(":scope > figcaption .ltx_tag_figure")
        )
        numbers = [
            m[1]
            for label in outer.select("figcaption .ltx_tag_figure")
            if (
                m := re.fullmatch(
                    r"(?:Figure|Fig\.?)\s+(\d+[A-Za-z]?)\s*[:.]?",
                    label.get_text(strip=True),
                )
            )
        ]
        tabular = len(numbers) == 1 and bool(grids)
        if tabular:
            graphics = [img for img in graphics if not img.find_parent("table")]
        elif not graphics:
            continue
        independent = len(set(numbers)) == len(graphics) > 1
        if independent:
            checks.check("G3", parent is None, "object_binding_unresolved", rid + root)
        else:
            checks.check(
                "G3",
                bool(parent and parent.kind == "figure"),
                "object_missing",
                rid + root,
            )
            if not parent:
                continue
            if len(graphics) > 1 or nested_panel or tabular:
                checks.check(
                    "G3",
                    [r.role for r in parent.representations] == ["structured_markdown"],
                    "representation_missing",
                    rid + root,
                    parent.object_id,
                )
            if tabular:
                # A single printed figure number covers all plots and grids
                # in their original interleaving, not the caption's symbols.
                panel_ids = {id(p) for p in grids}
                for graphic in graphics:
                    owner = graphic.find_parent("figure")
                    panel_ids.add(id(graphic if owner is outer else owner))
                panels = [p for p in outer.descendants if id(p) in panel_ids]
                children = [
                    obj
                    for obj in objects
                    if obj.parent_object_id == parent.object_id
                    and obj.parent_role != "caption"
                ]
                checks.check(
                    "G4",
                    [paths[id(p)] for p in panels]
                    == [child.origins[0].source.node_path for child in children],
                    "block_order_changed",
                    rid + root,
                    parent.object_id,
                )
                checks.check(
                    "G3",
                    len(panels) == len(children)
                    and parent.label == "Figure " + numbers[0]
                    and parent.caption_bound
                    and outer.get("id") in parent.reference_targets
                    and all(
                        p.name != "table"
                        or (
                            child.kind == "table"
                            and child.parent_role == "table_body"
                            and [part.source.node_path for part in child.parts]
                            == [paths[id(p)]]
                        )
                        for p, child in zip(panels, children, strict=True)
                    ),
                    "object_binding_unresolved",
                    rid + root,
                    parent.object_id,
                )
        icons.update(_caption_images(checks, resource, paths, objects, outer, parent))
        groups = (
            _panel_groups(
                checks, rid, paths, objects, definitions, outer, parent, graphics
            )
            if parent and not independent
            else {}
        )
        for glyph in outer.select(":scope > figcaption svg.ltx_picture"):
            location = paths[id(glyph)]
            icons.add(location)
            checks.check(
                "G3",
                bool(
                    parent
                    and [
                        obj.parent_object_id
                        for obj in objects
                        if obj.parent_role == "caption"
                        and any(
                            o.role == "image" and o.source.node_path == location
                            for o in obj.origins
                        )
                    ]
                    == [parent.object_id]
                ),
                "object_binding_unresolved",
                rid + location,
            )
        members = [
            (origin.source.node_path, obj)
            for obj in objects
            for origin in obj.origins
            if origin.source.resource_id == rid
            and origin.role == "image"
            and origin.source.node_path.startswith(root + "/")
            and origin.source.node_path not in icons
            and not (tabular and obj.parent_role == "table_cell")
        ]
        checks.check(
            "G4",
            [paths[id(g)] for g in graphics] == [key for key, obj in members],
            "block_order_changed",
            rid + root,
            parent.object_id if parent else "",
        )
        for index, (graphic, (path, child)) in enumerate(
            zip(graphics, members, strict=False)
        ):
            if independent:
                # LaTeXML's outer fragment names the final printed number.
                fragment = outer.get("id", "")
                if fragment.rsplit(".", 1)[-1] == "F" + numbers[index]:
                    targets[fragment] = child
                related = (
                    child.kind == "figure"
                    and child.parent_object_id is None
                    and child.label == "Figure " + numbers[index]
                )
            elif len(graphics) == 1 and not nested_panel and not tabular:
                related = child is parent
            else:
                owner = groups.get(id(graphic), parent)
                related = (
                    owner is not None
                    and child.kind == "figure_panel"
                    and child.parent_object_id == owner.object_id
                    and child.parent_role == "panel"
                )
            checks.check(
                "G4",
                related,
                "object_binding_unresolved",
                rid + path,
                child.object_id,
            )
            image = next((r for r in child.representations if r.role == "image"), None)
            url = graphic.get("src") or graphic.get("data-src") or graphic.get("data")
            checks.check(
                "G3",
                bool(
                    image
                    and (
                        not url
                        or image.source_locator.get("url")
                        == urljoin(resource.url, str(url))
                    )
                ),
                "representation_missing",
                rid + path,
                child.object_id,
            )

    for link in node.select('a[href^="#"]:not(.ltx_bib_cited *)'):
        key = link["href"][1:]
        if key not in targets:
            continue
        owner = targets[key]
        address = paths[id(link)]
        checks.check(
            "G4",
            bool(
                owner
                and key in owner.reference_targets
                and [
                    (t.target_ids, t.target_object_id, t.destination)
                    for t in links[address]
                ]
                == [((key,), owner.object_id, urljoin(resource.url, link["href"]))]
            ),
            "reference_target_mismatch",
            rid + address,
            owner.object_id if owner else "",
        )
