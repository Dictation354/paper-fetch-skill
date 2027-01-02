"""Source-driven list contracts shared by full-paper review regressions."""

import re
from collections import Counter

from bs4 import BeautifulSoup

from tests.support.canonical_content import BODY_SELECTORS
from tests.support.reviewed_publisher_content import _words


def assert_source_list_items(body, rendered):
    """Locate source items in actual body lists, including their nested level."""
    sources = body.select(
        'ol.label-provided, ol.NLM_list, ul.NLM_list, ol.content-list, ul.content-list, ul.unordered-list, ul.html-bullet, dl.html-simple, dl.html-order, table.listgroup, [role="list"], list'
    )
    if not sources:
        sources = body.select("ol, ul")
    sources = [
        node
        for node in sources
        if not any(
            re.search(
                r"referenc|bibliograph|ref-list",
                " ".join(parent.get("class", [])) + " " + str(parent.get("id", "")),
                re.I,
            )
            for parent in [node, *node.parents]
            if getattr(parent, "attrs", None)
        )
    ]
    assert sources
    main = BeautifulSoup(str(rendered), "lxml")
    references = next(
        (h for h in main.select("h2") if h.get_text().startswith("References")), None
    )
    if references:
        for sibling in list(references.next_siblings):
            sibling.extract()
    actual = main.select("li")
    used = set()
    checked = 0
    for source in sources:
        ordered = source.name == "ol"
        labels = []
        if source.name == "table":
            items = [
                row for row in source.select("tr") if row.find_parent("table") is source
            ]
            labels = [item.find(["td", "th"]).get_text(strip=True) for item in items]
            ordered = bool(labels) and all(re.fullmatch(r"\d+[.)]", s) for s in labels)
        elif source.name == "dl":
            items = source.find_all("dd", recursive=False)
            labels = [
                dt.get_text(strip=True) for dt in source.find_all("dt", recursive=False)
            ]
        elif source.get("role") == "list":
            items = source.find_all(attrs={"role": "listitem"}, recursive=False)
            labels = [
                label.get_text(strip=True)
                if (label := item.find(class_="label", recursive=False))
                else ""
                for item in items
            ]
        elif source.name == "list":
            items = source.find_all("list-item", recursive=False)
            labels = [
                label.get_text(strip=True)
                if (label := item.find("label", recursive=False))
                else ""
                for item in items
            ]
        else:
            items = source.find_all("li", recursive=False)
        if labels:
            assert len(items) == len(labels)
        for index, item in enumerate(items):
            item_ordered = ordered
            explicit_label = (
                labels[index] if labels else item.get("data-list-item-label")
            )
            if explicit_label:
                item_ordered = ordered and bool(
                    re.fullmatch(r"\d+[.)]?", explicit_label)
                )
            if "label-provided" in source.get("class", []):
                label = item.select_one(":scope > span.mr-1")
                item_ordered = label is not None and bool(
                    re.fullmatch(r"\d+[.)]", label.get_text(strip=True))
                )
            text = next(
                (
                    str(s)
                    for s in item.strings
                    if len(_words(str(s))) >= 8
                    and not s.find_parent(["math", "annotation", "tex-math"])
                ),
                None,
            )
            if text is None:
                text = next(
                    (
                        str(s)
                        for s in item.strings
                        if _words(str(s))
                        and not s.find_parent(["math", "annotation", "tex-math"])
                    ),
                    item.get_text(" ", strip=True),
                )
            anchor = _words(text)
            nested = any(parent in sources for parent in source.parents)
            matches = [
                n
                for n in actual
                if id(n) not in used
                and n.parent.name == ("ol" if item_ordered else "ul")
                and bool(n.find_parent("li")) == nested
                and anchor in _words(n.get_text())
            ]
            assert matches, (
                source.name,
                "ordered" if item_ordered else "unordered",
                text[:180],
            )
            if explicit_label:
                if item_ordered:
                    matched = matches[0]
                    number = int(matched.parent.get("start", 1)) + len(
                        matched.find_previous_siblings("li")
                    )
                    assert number == int(explicit_label.rstrip(".)"))
                elif explicit_label == "•" and set(labels) <= {"", "•"}:
                    # The ul supplies the label. Compare any leading dots in
                    # the paragraph separately from that structural marker.
                    prose = item.get_text(strip=True).removeprefix("•")
                    visible = matches[0].get_text(strip=True)
                    assert len(visible) - len(visible.lstrip("•")) == len(prose) - len(
                        prose.lstrip("•")
                    )
                else:
                    assert matches[0].get_text(strip=True).startswith(explicit_label)
            cursor = 0
            actual_item = _words(matches[0].get_text())
            for run in item.strings:
                if run.find_parent(["math", "annotation", "tex-math"]) or (
                    item.name in {"li", "dd"}
                    and run.find_parent(["li", "dd"]) is not item
                ):
                    continue
                if run.find_parent(class_="link") and run.find_parent(class_="formula"):
                    continue
                expected = _words(str(run))
                if len(expected) < 8:
                    continue
                found = actual_item.find(expected, cursor)
                assert found >= 0, str(run)
                cursor = found + len(expected)
            used.add(id(matches[0]))
            checked += 1
    assert checked


def assert_article_lists(fixture, source, rendered):
    body = source.select_one(BODY_SELECTORS[fixture.provider]) or source
    assert_source_list_items(body, rendered)


def assert_equation_rows(source, article, markdown):
    """Verify alignment positions, continuation lines and labels against LaTeXML."""
    from paper_fetch.models.segments import (
        MathInline,
        ObjectEmbed,
        Paragraph,
        Text,
        walk_content,
    )
    from tests.support.canonical_content import math_identifier_text
    from tests.support.verification.source_coverage import _inspect

    paths = {id(n): p for p, _, n in _inspect(source, "html")}
    blocks = [
        b
        for section in article.sections
        for b in walk_content(section.segments)
        if isinstance(b, Paragraph) and b.source.role == "equation"
    ]
    displays = [
        m["body"].replace("\n" + m["indent"], "\n")
        for m in re.finditer(
            r"(?ms)^(?P<indent>[ \t]*)\$\$[ \t]*\n(?P=indent)(?P<body>.*?)\n(?P=indent)\$\$",
            markdown,
        )
        if m["body"].startswith(r"\begin{aligned}")
    ]
    # Each archived tbody here covers a single equation. Confirm its native
    # identifier or its number-cell rowspan before matching multiple lines.
    groups = source.select("table.ltx_eqn_table > tbody:has(math)")
    assert groups
    for group, block, final in zip(groups, blocks, displays, strict=True):
        rows = group.find_all("tr", recursive=False)
        labels = [
            x.get_text(strip=True) for x in group.select(".ltx_eqn_eqno .ltx_tag")
        ]
        if len(rows) > 1:
            if labels:
                assert int(group.select_one(".ltx_eqn_eqno")["rowspan"]) == len(rows)
            else:
                assert group.get("id")
        assert block.source.node_path == paths[id(group if len(rows) > 1 else rows[0])]
        assert [
            t.value
            for t in block.content
            if isinstance(t, Text) and t.source.role == "formula_label"
        ] == labels
        equation, end, tag = final.removeprefix(r"\begin{aligned}" + "\n").rpartition(
            "\n" + r"\end{aligned}"
        )
        assert end and tag == "".join(r"\tag{" + v.strip("()") + "}" for v in labels)
        tokens = iter(block.content)
        for row_no, (row, line) in enumerate(
            zip(rows, equation.split(" \\\\\n"), strict=True)
        ):
            if row_no:
                br = next(tokens)
                assert (
                    br.source.role == "equation_break"
                    and br.source.node_path == paths[id(row)]
                )
            for cell_no, cell in enumerate(row.select("td.ltx_td, td:has(math)")):
                if cell_no:
                    assert line.startswith(" & ")
                    line = line[3:]
                part = next(tokens)
                if not cell.find("math"):
                    assert not cell.get_text(strip=True)
                    assert (
                        part.source.node_path == paths[id(cell)]
                        and part.source.role == "equation_slot"
                    )
                    continue
                phrase = cell.select_one(".ltx_markedasmath:has(math)")
                sequence = phrase.contents if phrase else cell.find_all("math")
                assert phrase or len(sequence) == 1
                for index, node in enumerate(sequence):
                    if index:
                        part = next(tokens)
                    if isinstance(node, str):
                        assert isinstance(part, Text)
                        role = "equation_join"
                        if not index:
                            role = "equation_prefix"
                        elif index == len(sequence) - 1:
                            role = "equation_suffix"
                        assert part.source.role == role
                        assert part.source.node_path == paths[id(phrase)]
                        assert part.value == node
                        literal = r"\text{" + node + "}"
                        assert line.startswith(literal)
                        line = line[len(literal) :]
                        continue
                    assert (
                        node.name == "math"
                        and isinstance(part, MathInline)
                        and part.display
                        and part.source.node_path == paths[id(node)]
                    )
                    expected = Counter(
                        "".join(
                            math_identifier_text(symbol.get_text())
                            for symbol in node.select("mi")
                        )
                    )
                    literal = part.latex
                    # TeX \dots can be centred between operators. Require the
                    # exact native source before matching that presentation.
                    if (
                        "⋯" in expected
                        and node.annotation
                        and (
                            literal == node.get("alttext") == node.annotation.get_text()
                            and len(re.findall(r"\\dots\b", literal)) == expected["⋯"]
                        )
                    ):
                        literal = re.sub(r"\\dots\b", "⋯", literal)
                    assert not expected - Counter(math_identifier_text(literal)), (
                        expected,
                        part.latex,
                    )
                    assert line.startswith(part.latex)
                    line = line[len(part.latex) :]
                    for image in node.select(
                        "mtext > object[type='image/svg+xml'][data]"
                    ):
                        use = next(tokens)
                        assert isinstance(use, ObjectEmbed) and use.role == "formula"
                        assert use.source.node_path == paths[id(image)]
            assert not line
        assert [t.value for t in tokens] == labels


def assert_explicit_source_breaks(source, rendered, *, tables_only=False):
    """Match source processing instructions to visible breaks in the same block."""
    from bs4 import NavigableString, ProcessingInstruction, Tag

    from tests.support.reviewed_publisher_content import _words

    checked = 0
    for directive in source.find_all(
        string=lambda s: isinstance(s, ProcessingInstruction)
    ):
        if not re.search(r"newline|hfill.*break|\\\\", str(directive)):
            continue
        if tables_only and not directive.find_parent(["td", "th", "entry"]):
            continue
        if tables_only and (
            not re.search(r"hfill.*break", str(directive))
            or directive.find_parent("thead")
        ):
            continue
        left, right = directive.previous_sibling, directive.next_sibling
        while isinstance(left, ProcessingInstruction):
            left = left.previous_sibling
        while isinstance(right, ProcessingInstruction):
            right = right.next_sibling
        if left is None or right is None:
            continue
        before = left.get_text() if isinstance(left, Tag) else str(left)
        after = right.get_text() if isinstance(right, Tag) else str(right)
        before, after = _words(before[-45:]), _words(after[:45])
        if not before or not after:
            continue
        matches = []
        for br in rendered.select("td br, th br" if tables_only else "br"):
            block = br.find_parent(["p", "td", "th", "li"])
            if block is None:
                continue
            descendants = list(block.descendants)
            index = next(i for i, child in enumerate(descendants) if child is br)
            preceding = "".join(
                str(n) for n in descendants[:index] if isinstance(n, NavigableString)
            )
            following = "".join(
                str(n)
                for n in descendants[index + 1 :]
                if isinstance(n, NavigableString)
            )
            if before in _words(preceding) and after in _words(following):
                matches.append(br)
        # Header labels may be flattened by the existing grid normalization;
        # body cell paragraphs must retain their explicit break.
        if tables_only and any(
            before in _words(n.get_text()) and after in _words(n.get_text())
            for n in rendered.select("th")
        ):
            continue
        assert matches, (before, after)
        checked += 1
    assert checked


def assert_source_declarations(fixture, source, article):
    """Read retained scientific declaration headings/prose from original sources."""
    from tests.support.markdown_presentation import visible_markdown
    from tests.support.reviewed_publisher_content import _words

    roots = source.select(BODY_SELECTORS[fixture.provider]) + source.select(
        "back, ack, acknowledgment, .html-back, #acknowledgments, #acknowledgements"
    )
    if fixture.provider == "tandf":
        roots.extend(source.select("article > #infos-holder"))
    names = {"h2", "h3", "h4", "h5", "h6", "title", "section-title"}
    for heading in source.find_all(list(names)):
        label = (
            " ".join(heading.get_text(" ", strip=True).split()).strip(" .:").casefold()
        )
        if not (
            fixture.provider == "iop" and label == "contributions"
        ) and not re.fullmatch(
            r"acknowledg(?:e)?ments?(?: and disclosure of funding)?|agradecimientos|author(?:s[’'])? contributions|authors[’'] roles|funding(?: information)?|financial support|competing interests|conflicts? of interests?(?: statement)?|disclosure statement",
            label,
        ):
            continue
        if not any(root is heading or root in heading.parents for root in roots):
            continue
        if heading.find_parent(
            ["ref", "ref-list", "bib-reference", "nav", "header", "footer"]
        ):
            continue
        matches = [s for s in article.sections if _words(s.heading) == _words(label)]
        declared_back_matter = (
            fixture.provider == "wiley"
            and "article-section__title" in heading.get("class", [])
        ) or (
            fixture.provider in {"science", "pnas"}
            and heading.find_parent(
                id=["acknowledgments", "acknowledgements", "backmatter"]
            )
            is not None
        )
        if (
            fixture.provider == "copernicus"
            and heading.find_parent(["back", "ack", "notes"]) is not None
        ):
            declared_back_matter = True
        if fixture.provider == "frontiers":
            owner = heading.find_parent(["sec", "ack"])
            if owner is not None and (
                owner.name == "ack"
                or owner.get("sec-type")
                in {"author-contributions", "funding-information", "COI-statement"}
            ):
                declared_back_matter = True
            if fixture.doi == "10.3389/fpls.2020.01216":
                tail = source.select("body > sec")[-4:]
                assert [n.title.get_text(strip=True) for n in tail] == [
                    "Data Availability Statement",
                    "Author Contributions",
                    "Funding",
                    "Conflict of Interest",
                ]
                if any(owner is n for n in tail[1:]):
                    declared_back_matter = True
        if fixture.provider == "arxiv" and heading.css.match(
            "section > .ltx_title:not(:has(.ltx_tag))"
        ):
            # Unnumbered closing statements, sometimes nested in the last section.
            following = heading.find_next("section")
            if (
                following
                and following.select_one(":scope > .ltx_title")
                and (
                    following.select_one(":scope > .ltx_title").get_text(strip=True)
                    == "Declarations"
                )
            ):
                following = following.find_next_sibling("section")
            if following and "ltx_bibliography" in following.get("class", []):
                declared_back_matter = True
        if fixture.provider == "elsevier":
            if heading.find_parent("acknowledgment") is not None:
                declared_back_matter = True
            elif heading.css.match("sections > section > section-title"):
                # In these XML originals a numbered conclusion precedes the
                # unnumbered declarations at the end of the main sections.
                sections = heading.parent.parent
                numbered = sections.select(":scope > section:has(> label)")
                if numbered:
                    last = numbered[-1]
                    tail = last.find_next_siblings("section")
                    if (
                        any(n is heading.parent for n in tail)
                        and last.find("section-title").get_text(strip=True)
                        in {"Conclusion", "Conclusions"}
                        and (
                            sections.find_next_sibling("conflict-of-interest")
                            or heading.parent.find("grant-sponsor")
                        )
                        and sections.find_next("bibliography")
                    ):
                        declared_back_matter = True
        if (
            fixture.provider
            in {"royalsocietypublishing", "oxfordacademic", "aip", "acs", "rsc"}
            and (widget := heading.find_parent(class_="widget-ArticleFulltext"))
            is not None
        ):
            section_heading = (
                heading.find_previous("h2")
                if fixture.provider in {"oxfordacademic", "aip", "rsc"}
                and heading.name == "h3"
                else heading
            )
            if (
                section_heading
                and section_heading.find_parent(class_="widget-ArticleFulltext")
                is widget
                and {
                    "backsection-title",
                    "backacknowledgements-title",
                }
                & set(section_heading.get("class", []))
            ):
                declared_back_matter = True
        if fixture.provider == "mdpi" and (
            heading.find_parent(class_="html-notes")
            or heading.find_parent(class_="html-ack")
        ):
            declared_back_matter = True
        if fixture.provider == "ams" and heading.find_parent("ack") is not None:
            declared_back_matter = True
        if fixture.provider == "tandf" and heading.css.match(
            "article > .hlFld-Fulltext > :is(#ack, #coi-statement).NLM_sec :is(h2,h3), "
            "article > #infos-holder > :is(h2,h3)"
        ):
            declared_back_matter = True
        if fixture.provider == "rsc" and label in {
            "author contributions",
            "conflicts of interest",
        }:
            owner = heading.parent
            if owner.get("data-widgetname") == "ArticleFulltext":
                headings = owner.find_all("h2", recursive=False)
                for authors, conflicts, data, ack in zip(
                    headings, headings[1:], headings[2:], headings[3:], strict=False
                ):
                    if (
                        (heading is authors or heading is conflicts)
                        and authors.get("data-section-title") == "Author contributions"
                        and conflicts.get("data-section-title")
                        == "Conflicts of interest"
                        and "dataavailabilitystatement-title" in data.get("class", [])
                        and "backacknowledgements-title" in ack.get("class", [])
                    ):
                        declared_back_matter = True
        if fixture.provider == "iop" and heading.css.match(
            ".wd-jnl-art-full-text > h2.header-anchor:is(#Acknowledgment, #Acknowledgments)"
        ):
            declared_back_matter = True
        if (
            fixture.provider == "iop"
            and label in {"contributions", "funding"}
            and heading.css.match(".wd-jnl-art-full-text > h2.header-anchor")
            and heading.find_previous_sibling(
                "h2", id=["Acknowledgment", "Acknowledgments"]
            )
            and (region := heading.find_next_sibling())
            and region.css.match(".article-text[data-mobile-collapse]")
        ):
            declared_back_matter = True
        if (
            fixture.provider == "ieee"
            and heading.name == "h3"
            and heading.parent.get("id") == "article"
            and heading.find_previous_sibling("div", class_="section")
        ):
            declared_back_matter = True
        expected_kind = "back_matter" if declared_back_matter else "body"
        assert matches and all(s.kind == expected_kind for s in matches), (
            fixture.doi,
            label,
        )

        visible = " ".join(
            visible_markdown(s.text)
            for s in [
                *matches,
                *(
                    s
                    for s in article.sections
                    if s.kind in {"data_availability", "code_availability"}
                ),
            ]
        )
        for following in heading.next_elements:
            if getattr(following, "name", None) in names:
                break
            if not isinstance(following, str) or len(str(following).split()) < 6:
                continue
            if following.find_parent(["math", "annotation", "script", "style"]):
                continue
            if fixture.provider == "science" and following.find_parent(
                id="acknowledgments"
            ):
                # The fixed copyright notice is immediately followed by the
                # publisher's article-reuse link in the license paragraph.
                anchor = following.next_sibling
                if (
                    getattr(anchor, "name", None) == "a"
                    and anchor.get("href", "")
                    in {
                        "https://www.science.org/about/science-licenses-journal-article-reuse",
                        "https://www.science.org/content/page/science-licenses-journal-article-reuse",
                    }
                    and re.fullmatch(
                        r"\s*Copyright © \d{4} the authors, some rights reserved; exclusive licensee American Association for the Advancement of Science\. No claim to original US government works\.\s*",
                        str(following),
                    )
                    and not any(str(n).strip(" .\r\n\t") for n in anchor.next_siblings)
                ):
                    assert _words(str(following)) not in _words(visible)
                    continue
            assert _words(str(following)) in _words(visible), (
                fixture.doi,
                label,
                str(following),
            )
