"""Identify local browser-template controls and verify layout tables in source order."""

from __future__ import annotations

from datetime import datetime

from bs4 import Tag

from paper_fetch.models.segments import ListBlock, Paragraph

from .inline_fidelity import check_content, model_events, normalized, source_events
from .observations import ams_math_frame


def _ams_summary_events(node: Tag):
    """Each rendering of the same abstract has its own MathJax frame number."""
    for kind, value in normalized(source_events(node)):
        if (
            kind == "math"
            and isinstance(value, Tag)
            and value.name == "inline-formula"
            and (frame := ams_math_frame(value))
        ):
            script = value.find("script", recursive=False)
            # Compare both original subtrees, including the publisher's
            # formula ID, the preview and the complete script contents.
            parts = [
                (n.name, {k: v for k, v in n.attrs.items() if k != "id"}, n.contents)
                if n is frame or n is script
                else n
                for n in value.children
            ]
            value = value.name, value.attrs, parts
        yield kind, value


def browser_owner(node: Tag, provider: str) -> str:
    parents = (node, *node.parents)
    ids = {n.get("id") for n in parents if n.get("id")}
    classes = {c for n in parents for c in n.get("class", ())}
    if provider == "ieee":
        if "article" not in ids:
            if node.css.match(
                "xpl-document-details .document-header-title-container h1.document-title"
            ):
                return "article_title"
            if node.css.match(
                "xpl-document-details ul.stats-document-lh-actions > li.doc-actions-item,"
                "xpl-document-accordion .accordion-item > h2:has(> button),"
                "xpl-document-abstract .metadata-toggle-btn > h2,"
                "xpl-reference-panel #references-anchor > .header h1,"
                "#xploreFooter .stats-footer .Footer-header,"
                "#xploreFooter .stats-footer .Footer-list > li,"
                "#xploreFooter .stats-footer .Menu > .Menu-item,"
                "#xploreFooter .stats-footer p.Footer-bottom-terms"
            ):
                return "publisher_controls"
            if node.css.match(
                "xpl-related-article-list .header-rel-art-title,"
                "xpl-related-article-list .header-rel-art-item > p.header-rel-art-pub"
            ):
                return "outside_article"
            if node.css.match(
                "xpl-document-abstract .abstract-text h2,"
                "xpl-document-abstract .abstract-mobile-div .mobile-col-12 h2,"
                "xpl-document-abstract .stats-document-abstract-fundedBy h2"
            ):
                return "metadata"
        if (
            node.css.match(".figure.figure-full > p.links")
            and node.find("button", attrs={"class": "all", "ref-type": "fig-link"})
            and all(
                t.name == "button" if isinstance(t, Tag) else not str(t).strip()
                for t in node.contents
            )
        ):
            return "publisher_controls"
    elif provider == "ams":
        if (
            node.name == "h2"
            and node.css.match("article.contentItem .title-wrapper .itemTitle")
            and node.find("a", href=True)
        ):
            return "publisher_controls"
        if "refSection" in classes and (
            (
                node.css.match(".refList > li")
                and node.select_one(".reference > p.citationText")
            )
            or node.css.match(".refSection > h2")
        ):
            return "bibliography"
        if "supplementary-materials" in ids and (
            node.css.match("#supplementary-materials > h2")
            or node.css.match("li.ListItem:has(a[href*='/supplemental/'])")
        ):
            return "material_entry"
        if "abstract" in classes and "container-fulltext-display" not in classes:
            peers = parents[-1].select(
                ".container-fulltext-display section.abstract " + node.name
            )
            events = tuple(_ams_summary_events(node))
            if events and any(tuple(_ams_summary_events(p)) == events for p in peers):
                return "panel_equivalent"
    elif provider == "mdpi":
        if (
            node.name == "b"
            and node.parent.get("id") == "html-abstract"
            and not node.find()
            and node.get_text(strip=True) == ":"
            and (title := node.find_previous_sibling())
            and title.get("id") == "html-abstract-title"
            and (body := node.find_next_sibling())
            and "html-p" in body.get("class", ())
        ):
            return "publisher_controls"
        if (
            "supplementaryModal" in ids
            and "reveal-modal" in classes
            and (
                node.name == "h2"
                or (
                    node.name == "li"
                    and node.select_one(':scope > a[name^="supplementary_file"]')
                    and node.select_one(":scope > p > a[href]")
                )
            )
        ):
            return "material_entry"
        if "left-column" in ids and node.css.match(
            ".UI_ArticleMenu > .generic-item > h2, "
            "ul.accordion__menu > li.accordion-navigation:has(> a.accordion__title), "
            "ul.accordion__menu > li:has(> a.js-similarity-related-articles)"
        ):
            return "publisher_controls"
        if "reveal-modal" in classes and ids & {
            "main-help-modal",
            "jmolModal",
            "cite-modal",
        }:
            return "publisher_controls"
        if "html-article-content" in classes and node.css.match(
            ".additional-content > h2:has(> a[name=cite], > a[name=metrics]), "
            ".additional-content > .in-tab p, .additional-content #article_stats_div > h3, "
            ".additional-content #framed_div_cited_count.in-tab > h3, "
            ".additional-content #article_stats_div .highcharts-container svg > g.highcharts-button > title"
        ):
            return "publisher_controls"
        if "Article_Metrics" in ids or (
            "m-accordion" in classes and node.find_parent("aside")
        ):
            return "publisher_controls"
        if node.css.match(
            "#article-layout h1[itemprop=headline], "
            "article .html-article-content > h1.title[itemprop=name]"
        ):
            return "article_title"
        if "html-references_list" in ids and node.name in {"li", "h2"}:
            return "bibliography"
        if "article-layout" in ids and "article-contents" not in ids:
            if node.name == "li" and node.select_one(":scope > .m-tag"):
                return "metadata"
            if (
                node.name == "p"
                and node.parent.select_one(":scope > ul > li > .m-tag")
                and any(
                    block.select_one(":scope > h1[itemprop=headline]")
                    for block in (node.parent.parent, node.parent.parent.parent)
                )
                and (date := parents[-1].select_one('meta[name="dc.date"][content]'))
            ):
                try:
                    printed = datetime.strptime(node.get_text(strip=True), "%d %B %Y")
                except ValueError:
                    return "prose"
                if printed.date().isoformat() == date["content"]:
                    return "metadata"
    elif provider == "tandf":
        if (
            node.name == "span"
            and node.css.match("article > div#mathJaxToggle > span.mathJaxLogo")
            and (label := node.parent.select_one(":scope > label[for=mathJaxToggle]"))
            and (
                label.select_one("input[type=checkbox]#mathJaxToggleCheck")
                or (
                    node.select_one(":scope > img[alt='MathJax Logo']")
                    and node.select_one("[data-tooltip-wrapper] .auPopUp[data-tooltip]")
                )
            )
        ):
            return "publisher_controls"
        if node.css.match(".hlFld-KeywordText p.kwd-title") and node.parent.select_one(
            "li a.kwd-btn"
        ):
            return "metadata"
        if node.css.match(".hlFld-KeywordText li:has(a.kwd-btn)"):
            return "keyword"
        if node.css.match(
            "#references-Section1 ul.references > li, #references-Section1 > div > h2"
        ):
            return "bibliography"
        if (
            node.name in {"h3", "h4"}
            and "supplement-box" in classes
            and node.parent.select_one(":scope > a[href*='/action/downloadSupplement']")
        ):
            return "material_entry"
        if node.css.match(".scholix_box > .scholix_title") and node.parent.select_one(
            ':scope > .data > a[href*="type=Scholix"]'
        ):
            return "publisher_controls"
    return "prose"


def check_layout_list(checks, node: Tag, path, by_path, resource, targets) -> bool:
    """Check each original label, value and row position in a definition or list table."""
    location = resource.resource_id + path
    glossary = node.css.match("#html-glossary table.html-array_table")
    if glossary or node.css.match(".list-paired > table"):
        rows = node.select(":scope > tbody > tr")
        records = by_path[path + "/tbody[1]"]
        if len(records) != 1 or not isinstance(listing := records[0][3], ListBlock):
            checks.issue("G2", "block_missing", location, "article.sections")
            return True
        checks.check(
            "G4",
            len(rows) == len(listing.items) and not listing.ordered,
            "block_boundary_lost",
            location,
        )
        for i, (row, parts) in enumerate(zip(rows, listing.items, strict=False)):
            if glossary:
                fields = row.find_all("td", recursive=False)
                checks.check(
                    "G4",
                    len(fields) == len(parts) == 2,
                    "block_boundary_lost",
                    location,
                    f"row[{i}]",
                )
                for column, (cell, part) in enumerate(zip(fields, parts, strict=False)):
                    target = f"row[{i}].cell[{column}]"
                    if not isinstance(part, Paragraph):
                        checks.issue("G4", "block_boundary_lost", location, target)
                        continue
                    check_content(
                        checks,
                        location,
                        target,
                        source_events(cell, resource.url, targets=targets),
                        model_events(part.content),
                        source_url=resource.url,
                    )
                continue
            term = row.select_one(":scope > th > li")
            definition = row.select_one(":scope > td > li")
            if term is None or definition is None:
                checks.issue("G4", "block_boundary_lost", location, f"row[{i}]")
                continue
            check_content(
                checks,
                location,
                f"row[{i}]",
                [
                    ("strong", ""),
                    *source_events(term, resource.url, targets=targets),
                    ("/strong", ""),
                    *source_events(definition, resource.url, targets=targets),
                ],
                model_events(parts),
                source_url=resource.url,
            )
        return True
    if not node.css.match(".box table.def-list, table.listgroup"):
        return False
    if "listgroup" in node.get("class", ()):
        records = by_path[path]
        if len(records) != 1 or not isinstance(listing := records[0][3], ListBlock):
            checks.issue("G2", "block_missing", location, "article.sections")
            return True
        rows = node.select("tr")
        checks.check(
            "G4",
            len(rows) == len(listing.items),
            "block_boundary_lost",
            location,
            f"{records[0][2].section_id}/{records[0][1]}",
        )
        for i, (row, parts) in enumerate(zip(rows, listing.items, strict=False)):
            cells = row.find_all(["td", "th"], recursive=False)
            marker = listing.explicit_markers[i] if listing.explicit_markers else None
            checks.check(
                "G4",
                bool(cells) and cells[0].get_text(strip=True) == (marker or ""),
                "block_boundary_lost",
                location,
                f"row[{i}]",
            )
            expected = (
                e
                for cell in cells[1:]
                for e in source_events(cell, resource.url, targets=targets)
            )
            check_content(
                checks,
                location,
                f"row[{i}]",
                expected,
                model_events(parts),
                source_url=resource.url,
            )
        return True
    records = sorted(
        (s, i, p)
        for key, values in by_path.items()
        if key.startswith(path + "/")
        for s, i, _, p in values
        if isinstance(p, Paragraph)
    )
    fields = [
        p
        for cell in node.select("tr > td")
        for p in (cell.find_all("p", recursive=False) or [cell])
        if p.get_text(strip=True) or p.find(True)
    ]
    checks.check("G4", len(records) == len(fields), "block_boundary_lost", location)
    for index, (field, (_, _, block)) in enumerate(zip(fields, records, strict=False)):
        check_content(
            checks,
            location,
            f"field[{index}]",
            normalized(source_events(field, resource.url, targets=targets)),
            model_events(block.content),
            source_url=resource.url,
        )
    return True


def _check_ieee_table_prefixes(checks, root, article):
    """Verify text outside the first grid row at its own table occurrence."""
    from bs4 import NavigableString

    from .source_coverage import source_elements, source_selector

    grids = {
        block.source.node_path: (section, i)
        for section in article.sections
        for i, block in enumerate(section.segments)
        if block.source.role == "table_body"
    }
    for path, node in source_elements(root):
        if not isinstance(node, Tag) or node.name != "table" or path not in grids:
            continue
        row = node.find("tr", recursive=False)
        if not row or not node.css.match(
            "#article > table, #article > .section > table"
        ):
            continue
        section, index = grids[path]
        if heading := node.find("h1", recursive=False):
            checks.check(
                "G4",
                section.source_selector == source_selector(heading)
                and section.heading == heading.get_text(" ", strip=True),
                "section_owner_mismatch",
                path,
                section.section_id,
            )
        label = row.previous_sibling
        if type(label) is NavigableString and label.strip():
            previous = section.segments[index - 1] if index else None
            checks.check(
                "G2",
                isinstance(previous, Paragraph)
                and previous.source.node_path == path
                and tuple(model_events(previous.content)) == (("text", label.strip()),),
                "inline_semantics_lost",
                path,
                section.section_id,
            )


def check_ieee_metadata(checks, sources, article) -> None:
    """Verify Xplore's JSON fields at their own coordinates, including page overlaps."""
    from bs4 import BeautifulSoup

    from paper_fetch.models.segments import SourceRef, Text, walk_content
    from paper_fetch.workflow.acceptance.source_coverage import public_field

    from .attribution_fidelity import check_author_names
    from .inline_fidelity import check_abstract
    from .source_facts import Fact, check_identifier

    _check_ieee_table_prefixes(checks, sources.roots["primary"], article)
    key = "subresources/landing.json"
    landing = sources.roots.get(key, {})
    metadata = article.metadata
    authors = landing.get("authors")
    if (
        isinstance(authors, list)
        and authors
        and all(isinstance(author, dict) and author.get("name") for author in authors)
    ):
        check_author_names(checks, [a["name"] for a in authors], metadata.authors)
        affiliations = {r.affiliation_id: r for r in metadata.affiliations}
        checks.check(
            "G4",
            len(authors) == len(metadata.author_records),
            "attribution_mismatch",
            key + "/authors",
        )
        for i, (author, record) in enumerate(
            zip(authors, metadata.author_records, strict=False)
        ):
            path = f"{key}#/authors/{i}"
            identifiers = [public_field(author["orcid"])] if author.get("orcid") else []
            linked = [affiliations.get(k) for k in record.affiliation_ids]
            expected = author.get("affiliation") or []
            if isinstance(expected, str):
                expected = [expected]
            checks.check(
                "G4",
                record.display_name == public_field(author["name"])
                and record.identifiers == identifiers
                and record.source_selector == path
                and record.source_order == i
                and len(linked) == len(expected)
                and all(
                    a
                    and a.text == public_field(value)
                    and a.source_selector == f"{path}/affiliation/{n}"
                    for n, (value, a) in enumerate(zip(expected, linked, strict=True))
                ),
                "attribution_mismatch",
                path,
                record.author_id,
            )
    if raw := landing.get("abstract"):
        # A malformed Xplore abstract can use <italic>...</i>. The text
        # and the individual marked runs must agree with the source field.
        if "<italic" in raw and "<i>" not in raw:
            raw = raw.replace("</i>", "</italic>")
        markup = BeautifulSoup(raw, "html.parser")
        for uri in markup.find_all("uri"):
            if (
                destination := uri.get("xlink:href") or uri.get_text(strip=True)
            ).startswith(("https://", "http://")):
                uri.name = "a"
                uri["href"] = destination
        parts = [
            block
            for s in article.sections
            if s.kind == "abstract"
            for block in s.segments
            if block.source.resource_id == key
        ]
        checks.check("G2", bool(parts), "block_missing", key + "/abstract")
        check_content(
            checks,
            key + "/abstract",
            "abstract",
            source_events(markup, ""),
            model_events(parts),
        )
        check_abstract(
            checks,
            metadata.abstract,
            (
                (key + "/abstract", part.content)
                for part in parts
                if isinstance(part, Paragraph)
            ),
            registry=article.object_registry,
        )
    funders = (landing.get("fundingAgencies") or {}).get("fundingAgency", ())
    if (
        funders
        and str(landing.get("doi") or "").casefold()
        == str(article.doi or "").casefold()
    ):
        text = [
            seg
            for s in article.sections
            for seg in s.segments
            if seg.source.role == "funding" and seg.source.resource_id == key
        ]
        checks.check(
            "G4",
            len(metadata.funding) == len(funders) == len(text),
            "attribution_mismatch",
            key + "/fundingAgencies",
        )
        for i, (raw_funding, record, paragraph) in enumerate(
            zip(funders, metadata.funding, text, strict=False)
        ):
            path = f"/fundingAgencies/fundingAgency/{i}"
            agency = raw_funding.get("fundingName")
            grant = raw_funding.get("grantNumber")
            expected = " ".join(filter(None, (agency, grant)))
            shown = "".join(
                v.value for v in walk_content((paragraph,)) if isinstance(v, Text)
            )
            checks.check(
                "G4",
                record.source_selector == key + "#" + path
                and paragraph.source.node_path == path
                and record.agency == (public_field(agency) if agency else agency)
                and record.award_numbers == ([public_field(grant)] if grant else [])
                and not record.recipient_ids
                and shown == record.source_text == public_field(expected),
                "attribution_mismatch",
                key + path,
                record.funding_id,
            )

    key = "subresources/references.json"
    pages = sources.roots.get(key, ())
    count = str(landing.get("referenceCount") or "")
    advertised = str((landing.get("sections") or {}).get("references")).lower()
    if (count.isdigit() and int(count)) or advertised in {"1", "true"}:
        origin = "subresources/landing.json/" + (
            "referenceCount" if count else "sections/references"
        )
        checks.check("G1", bool(pages), "source_entry_missing", origin, key)
        if count.isdigit():
            checks.check(
                "G2",
                int(count) == len(article.references),
                "reference_target_mismatch",
                origin,
            )
    if not pages:
        return
    sources_by_cell = {}
    previous: dict[str, tuple[int, dict]] = {}
    for page_index, page in enumerate(pages):
        if page.get("articleNumber") and landing.get("articleNumber"):
            checks.check(
                "G4",
                str(page["articleNumber"]) == str(landing["articleNumber"]),
                "reference_target_mismatch",
                f"{key}/{page_index}/articleNumber",
            )
        for j, item in enumerate(page.get("references") or []):
            if not item.get("text"):
                continue
            # Overlapping pages repeat the same publisher entry, not two
            # citations with different ordinals and identical text.
            label = str(item.get("order") or "")
            if (
                label in previous
                and previous[label][0] != page_index
                and previous[label][1] == item
            ):
                continue
            if label:
                previous[label] = (page_index, item)
            sources_by_cell[f"/{page_index}/references/{j}/text"] = item
    if not sources_by_cell:
        return
    checks.check(
        "G2",
        len(sources_by_cell) == len(article.references),
        "reference_target_mismatch",
        key,
    )
    for i, ((path, item), ref) in enumerate(
        zip(sources_by_cell.items(), article.references, strict=False)
    ):
        source = key + path
        target = f"references[{i}]"
        label = str(item.get("order") or "")
        if len(ref.segments) != 1 or not isinstance(ref.segments[0], Paragraph):
            checks.issue("G2", "block_boundary_lost", source, target)
            continue
        paragraph = ref.segments[0]
        checks.check(
            "G4",
            paragraph.source.resource_id == key
            and paragraph.source.node_path == path
            and (ref.label or "") == label,
            "reference_target_mismatch",
            source,
            target,
        )
        visible = paragraph.content
        if label and visible and isinstance(visible[0], Text):
            checks.check(
                "G2",
                visible[0].value.strip().rstrip(".") == label.rstrip("."),
                "reference_target_mismatch",
                source,
                target,
            )
            visible = visible[1:]
        check_content(
            checks,
            source,
            target,
            source_events(BeautifulSoup(item["text"], "html.parser"), ""),
            model_events(visible),
        )
        links = item.get("links") or {}
        if (
            raw_doi := links.get("crossRefLink")
            or links.get("doiLink")
            or item.get("doi")
        ):
            raw_doi = public_field(raw_doi)
            checks.check(
                "G4",
                raw_doi == ref.raw_identifier and ref.doi == ref.canonical_doi,
                "reference_target_mismatch",
                source,
                target,
            )
            check_identifier(
                checks,
                Fact(SourceRef(key, path, "doi"), raw_doi),
                canonical=ref.doi,
                destination=ref.rendered_target,
                visible=None,
                target=target,
            )
