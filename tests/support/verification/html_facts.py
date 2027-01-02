"""Original article wrappers with known non-prose owners.

These checks read the saved tree. In particular, a second copy in a side
panel needs a matching peer in the source, even when extraction lost both.
"""

from __future__ import annotations

import re
from collections import Counter
from copy import deepcopy
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

from bs4 import NavigableString, Tag

from paper_fetch.models.segments import Inline, Paragraph, SourceRef, Text, walk_content
from paper_fetch.workflow.acceptance.source_coverage import public_field

from . import sciencedirect
from .browser_regions import browser_owner
from .inline_fidelity import (
    check_abstract,
    check_content,
    model_events,
    normalized,
    source_events,
)
from .observations import ieee_appendix_number
from .publisher_regions import publisher_owner
from .source_coverage import source_selector
from .source_facts import Fact, check_identifier, visible_key

_SPRINGER_CONTROLS = {
    "researcher-profile-container",
    "app-explore-related-subjects",
    "c-article-authors-search",
    "c-article-references__download",
    "c-article-recommendations",
    "c-article-recommendations-card",
    "c-article-associated-content__container",
    "c-article-sidebar",
    "c-ad",
    "c-article-social-list",
    "c-article-subjects",
    "c-article-latest-content__container",
    "js-jobs-career-wrapper",
    "c-nature-box--mobile",
    "app-masthead",
    "c-card",
    "c-article-share-box",
    "c-bibliographic-information",
}
_ATYPON_CONTROLS = {
    "signup-alert-ad",
    "signup-ad",
    "adplaceholder",
    "aside-ads",
    "article-further-reading",
    "show-recommended",
    "current-issue-aside",
    "cited-by",
    "eletters-wrapper",
    "video-playback",
    "transcript-panel",
    "card-do",
    "to-citation__wrapper",
    "core-self-citation",
    "core-sdg-tags",
    "core-versions",
    "core-permissions",
    "core-history",
}


def _panel_signature(node: Tag) -> tuple:
    return normalized(source_events(node))


def panel_copies(root: Tag) -> Counter:
    copies: Counter = Counter()
    for node in root.select(
        "article :is(#data-availability,.core-data-availability,#acknowledgments,#acknowledgements,"
        "#bodymatter figure,#backmatter figure) :is(p,[role=paragraph])"
    ):
        if node.find_parent(id="core-collateral-info") or node.find_parent(
            class_="core-collateral"
        ):
            continue
        if node.find_parent("figure"):
            group = "caption"
        elif node.find_parent(id=["acknowledgments", "acknowledgements"]):
            group = "acknowledgments"
        else:
            group = "availability"
        copies[group, _panel_signature(node)] += 1
    return copies


def _science_section_owners(checks, nodes, headings):
    """Science places the editor, author abstracts and acknowledgments in peer panels."""
    roots = {
        "editor-abstract": "back_matter",
        "structured-abstract": "abstract",
        "abstract": "abstract",
        "acknowledgments": "back_matter",
        "acknowledgements": "back_matter",
    }
    panels = {}
    for path, node in nodes.items():
        if node.name not in {"h2", "h3", "h4"} or node.parent.name != "section":
            continue
        owner = node.parent
        if owner.find_parent(class_="core-collateral") or _publisher_license(node):
            continue
        expected = roots.get(owner.get("id"))
        owner_path = path.rpartition("/")[0]
        parent_id = None
        if expected:
            panels[owner_path] = headings.get(path)
        elif parent := panels.get(owner_path.rpartition("/")[0]):
            parent_id = parent.section_id
            if owner.parent.get("id") == "structured-abstract":
                expected = "abstract"
        else:
            continue
        actual = headings.get(path)
        checks.check(
            "G4",
            bool(
                actual
                and actual.parent_id == parent_id
                and (not expected or actual.kind == actual.region == expected)
            ),
            "section_owner_mismatch",
            "primary" + path,
            actual.section_id if actual else "heading",
        )


def _annual_abstract_field(checks, root, article, nodes, by_path):
    """Validate the attribute itself only when there is no author abstract panel."""
    if root.select_one("#abstract_content .articleabstract, .article-abstract"):
        return
    fields: dict[str, tuple[str, str]] = {}
    for path, node in nodes.items():
        if node.name == "meta" and str(node.get("content", "")).strip():
            name = (
                node.get("name") or node.get("property") or node.get("http-equiv") or ""
            )
            fields.setdefault(name.casefold(), (path, node["content"]))
    for name in (
        "citation_abstract",
        "dc.abstract",
        "dc.description.abstract",
        "eprints.abstract",
        "prism.abstract",
        "article:abstract",
        "og:article:abstract",
    ):
        if name not in fields:
            continue
        path, content = fields[name]
        location, target = "primary" + path, "metadata.abstract"
        blocks = by_path.get(path, ())
        if len(blocks) != 1 or not isinstance(blocks[0][3], Paragraph):
            checks.issue(
                "G2",
                "block_added" if len(blocks) > 1 else "block_missing",
                location,
                target,
            )
            return
        _, _, section, block = blocks[0]
        source = SourceRef("primary", path, "abstract")
        checks.check(
            "G4",
            section.kind == section.region == "abstract" and block.source == source,
            "section_owner_mismatch",
            location,
            target,
        )
        expected = public_field(" ".join(content.split()))
        checks.check(
            "G2",
            len(block.content) == 1
            and isinstance(block.content[0], Text)
            and block.content[0].source == source
            and " ".join(block.content[0].value.split()) == expected,
            "inline_semantics_lost",
            location,
            target,
        )
        check_abstract(checks, article.metadata.abstract, [(location, block.content)])
        return


def check_html_abstract(checks, root, article, nodes, by_path, source_headings):
    """Compare the first author version in its native root, including its own headings."""
    registry = article.object_registry
    provider = registry.provider if registry else ""
    if provider == "science":
        _science_section_owners(checks, nodes, source_headings)
    selector = {
        "ams": ".container-fulltext-display section.abstract",
        "annualreviews": "#html-body .article-abstract",
        "arxiv": ".ltx_abstract",
        "iop": ".article-abstract > .article-text",
        "mdpi": "section.html-abstract",
        "science": "#abstracts section[role=doc-abstract]:not(#editor-abstract), #structured-abstract, #abstract",
        "springer": "section[data-title=Abstract]",
        "tandf": ".hlFld-Fulltext .hlFld-Abstract",
        "wiley": ".abstract-group > section.article-section__abstract",
    }.get(
        provider, "section.abstract:not(.graphicalAbstract), section[role=doc-abstract]"
    )
    if provider == "wiley":
        versions = {
            (urljoin(registry.source_url, "#" + section["id"]), section["lang"])
            for section in root.select(selector + "[lang][id]")
        }
        for path, heading in nodes.items():
            if heading.name == "div" and heading.css.match(
                selector + " > .lang-container"
            ):
                controls = tuple(
                    a
                    for a in heading.find_all("a", href=True, recursive=False)
                    if "lang" in a.get("class", ())
                    and a.get("data-lang-of") == a.get("hreflang")
                    and (urljoin(registry.source_url, a["href"]), a.get("hreflang"))
                    in versions
                )
                check_content(
                    checks,
                    "primary" + path,
                    "abstract.language",
                    source_events(heading, registry.source_url, omit=controls),
                    model_events(
                        tuple(
                            v
                            for _, _, _, b in by_path.get(path, ())
                            if isinstance(b, Paragraph)
                            for v in b.content
                        )
                    ),
                    source_url=registry.source_url,
                )
            if heading.name != "h2" or not heading.css.match(selector + "[lang] > h2"):
                continue
            owner = source_headings.get(path)
            checks.check(
                "G4",
                bool(
                    owner
                    and owner.kind == "abstract"
                    and owner.language == heading.parent["lang"]
                ),
                "section_owner_mismatch",
                "primary" + path,
                "abstract.language",
            )
    scope = next((s for s in root.select(selector) if s.get_text(strip=True)), None)
    if scope is None:
        if provider == "annualreviews":
            _annual_abstract_field(checks, root, article, nodes, by_path)
        return
    scope_path = next(path for path, node in nodes.items() if node is scope)
    fields: list[tuple[str, tuple[Inline, ...]]] = []
    springer_title = None
    if provider == "mdpi":
        prefix = scope.select_one(":scope > h2 + b")
        if prefix and browser_owner(prefix, provider) == "prose":
            # Direct inline content before the first .html-p has the abstract
            # container's path. G2 also verifies the source span and its links.
            fields.extend(
                ("primary" + scope_path, block.content)
                for _, _, section, block in by_path.get(scope_path, ())
                if section.kind == "abstract" and isinstance(block, Paragraph)
            )
    for path, node in nodes.items():
        if not path.startswith(scope_path + "/"):
            continue
        location = "primary" + path
        if provider == "springer":
            # BMC places subheadings and paragraphs in the same abstract container.
            if (
                node.name == "h2"
                and node.get("id")
                and node["id"] == scope.get("aria-labelledby")
            ):
                springer_title = source_headings.get(path)
            if node.name == "h3" and node.css.match(
                ".c-article-section__content > h3.c-article__sub-heading"
            ):
                section = source_headings.get(path)
                checks.check(
                    "G4",
                    bool(
                        springer_title
                        and springer_title.section_id
                        and section
                        and springer_title.kind == section.kind == "abstract"
                        and section.parent_id == springer_title.section_id
                    ),
                    "section_owner_mismatch",
                    location,
                    "metadata.abstract",
                )
                if section:
                    fields.append((location, section.rich_heading))
                continue
        if (
            node.name in {"h3", "h4", "h5", "h6"}
            or provider == "oxfordacademic"
            and node.css.match("section.abstract > .sec > div.title")
        ) and (
            node.parent is not scope
            and (
                node.parent.name == "section"
                or set(node.parent.get("class", ())) & {"sec", "section"}
            )
        ):
            section = source_headings.get(path)
            checks.check(
                "G4",
                bool(section and section.kind == "abstract" and section.parent_id),
                "section_owner_mismatch",
                location,
                "metadata.abstract",
            )
            if section:
                if node.name == "div":
                    check_content(
                        checks,
                        location,
                        "metadata.abstract",
                        source_events(node),
                        model_events(section.rich_heading),
                    )
                fields.append((location, section.rich_heading))
        elif node.name == "figcaption" and registry and provider == "science":
            # An inline abstract figure contributes its caption, not the image.
            figure = path.rpartition("/")[0]
            for obj in registry.objects.values():
                if obj.kind == "figure" and any(
                    o.source.node_path == figure for o in obj.origins
                ):
                    fields.append((location, obj.rich_title))
                    fields.extend(
                        ("primary" + p.source.node_path, p.content)
                        for p in obj.rich_caption
                        if isinstance(p, Paragraph)
                    )
        elif provider == "wiley" and "lang-container" in node.get("class", ()):
            fields.extend(
                (location, b.content)
                for _, _, _, b in by_path.get(path, ())
                if isinstance(b, Paragraph)
            )
        elif provider == "arxiv" and node.css.match(
            ".ltx_abstract > table.ltx_tabular > tbody > tr > td:not(:first-child)"
        ):
            from .observations import arxiv_resource_table

            table = node.find_parent("table")
            if not arxiv_resource_table(table):
                continue
            blocks = by_path.get(path, ())
            checks.check(
                "G4",
                len(blocks) == 1 and blocks[0][2].kind == "abstract",
                "section_owner_mismatch",
                location,
                "metadata.abstract",
            )
            for _, _, _, block in blocks:
                if isinstance(block, Paragraph):
                    check_content(
                        checks,
                        location,
                        "metadata.abstract",
                        source_events(node, registry.source_url),
                        model_events(block.content),
                        source_url=registry.source_url,
                    )
                    fields.append((location, block.content))
        elif (
            node.name == "p"
            or node.get("role") == "paragraph"
            or "html-p" in node.get("class", ())
        ):
            if node.find_parent(["figure", "table"]) or not node.get_text(strip=True):
                continue
            blocks = by_path.get(path, ())
            checks.check(
                "G4",
                bool(blocks) and all(s.kind == "abstract" for _, _, s, _ in blocks),
                "section_owner_mismatch",
                location,
                "metadata.abstract",
            )
            fields.extend(
                (location, b.content)
                for _, _, _, b in blocks
                if isinstance(b, Paragraph)
            )
    if fields:
        abstract = article.metadata.abstract
        if provider == "arxiv":
            from .latexml import check_abstract_grid

            abstract = check_abstract_grid(checks, scope, article)
        if provider == "wiley" and abstract:
            # A single list contributes one Markdown line per abstract paragraph.
            lists = scope.select(":scope > .article-section__content > :is(ul,ol)")
            if len(lists) == 1:
                rows = lists[0].find_all("li", recursive=False)
                lines = abstract.splitlines()
                if len(rows) == len(fields) and all(
                    len(row.find_all("p", recursive=False)) == 1 for row in rows
                ):
                    marks = [
                        f"{i + 1}. " if lists[0].name == "ol" else "- "
                        for i in range(len(rows))
                    ]
                    if len(lines) == len(rows) and all(
                        line.startswith(mark)
                        for line, mark in zip(lines, marks, strict=True)
                    ):
                        abstract = "\n\n".join(
                            line[len(mark) :]
                            for line, mark in zip(lines, marks, strict=True)
                        )
                    else:
                        checks.issue(
                            "G2",
                            "metadata_mismatch",
                            "primary" + scope_path,
                            "metadata.abstract",
                        )
        if (
            provider == "tandf"
            and abstract
            and (listing := scope.select_one(":scope > ul.NLM_list-list_type-bullet"))
        ):
            # A terminal list of single-paragraph policy points shares one
            # Markdown block. Check every bullet before comparing the fields.
            rows = listing.select(":scope > li")
            if (
                rows
                and len(listing.select(":scope > li > p:only-child")) == len(rows)
                and all(
                    s.name == "p" and not s.contents
                    for s in listing.find_next_siblings()
                )
            ):
                start, sep, tail = abstract.rpartition("\n\n")
                lines = tail.splitlines()
                valid = len(lines) == len(rows) and all(
                    line.startswith("- ") for line in lines
                )
                checks.check(
                    "G2",
                    valid,
                    "metadata_mismatch",
                    "primary" + scope_path,
                    "metadata.abstract",
                )
                if valid:
                    abstract = start + sep + "\n\n".join(line[2:] for line in lines)
        check_abstract(checks, abstract, fields, registry=registry)


def check_html_publication(
    checks, root, article, resolver, facts: tuple[Fact, ...]
) -> None:
    """Verify publisher fields independently against the original document and resolver."""
    data = article.metadata
    heading = root.select_one(
        'article h1[property=name], article h1.c-article-title, h1[data-test="article-title"], '
        ".widget-ArticleTopInfo h1.wi-article-title, h1 > .NLM_article-title.hlFld-title"
    )
    cited = root.select_one(
        'meta[name="citation_title" i][content]'
    ) or root.select_one('meta[name="dc.title" i][content]')
    if heading and cited and resolver.get("title"):
        visible = " ".join(
            "".join(
                part
                for part in heading.strings
                if not part.find_parent(
                    class_=["js-access-icon-placeholder", "open_science_badges"]
                )
            ).split()
        )
        resolved_title = resolver["title"]
        plain = visible_key(resolved_title, literal_entities=True)
        spacing = (
            heading.find(["i", "em", "b", "strong"])
            and plain != visible.casefold()
            and plain.replace(" ", "") == visible.casefold().replace(" ", "")
        )
        if (
            visible == " ".join(cited["content"].split())
            and visible != resolved_title
            and (
                spacing
                or visible.replace("–", "-").replace("‐", "-").replace("’", "'")
                == resolved_title
            )
        ):
            checks.check(
                "G2",
                {
                    "field": "title",
                    "selected": data.title,
                    "selected_source": source_selector(heading),
                    "alternative": public_field(resolver["title"]),
                    "alternative_source": "resolver.title",
                    "reason": "heading_and_citation_agree",
                }
                in data.field_conflicts,
                "metadata_mismatch",
                "primary:title",
                "metadata.field_conflicts",
            )

    stated = {
        public_field(f.value)
        for f in facts
        if f.source.role == "license" and f.owner == "html-copyright"
    }
    for fact in facts:
        field = fact.source.role
        if field not in {"date", "article_type", "keyword", "relation", "license"}:
            continue
        value = public_field(fact.value)
        if field == "date":
            field = "publication_dates"
            kind = {
                "citation_online_date": "online",
                "dc.date.issued": "issued",
                "dc.date.created": "created",
                "citation_cover_date": "cover",
                "article:published_time": "published",
            }.get(fact.owner, "unspecified")
            valid = {
                "kind": kind,
                "value": value,
                "source": fact.owner,
            } in data.publication_dates
        elif field == "article_type":
            resolved = public_field(resolver.get("article_type") or "")
            if resolved and resolved != value:
                valid = (
                    data.article_type == resolved
                    and {
                        "field": field,
                        "selected": resolved,
                        "selected_source": "resolver.article_type",
                        "alternative": value,
                        "alternative_source": f"meta[{fact.owner}]",
                        "reason": "resolver_priority",
                    }
                    in data.field_conflicts
                )
            else:
                valid = data.article_type == value
        elif field == "keyword":
            field = "keywords"
            terms = (
                value.split(";")
                if fact.owner == "citation_keywords"
                and article.object_registry
                and article.object_registry.provider == "cambridge"
                else [value]
            )
            if article.object_registry and article.object_registry.provider == "wiley":
                # The details pane supplies typography absent from citation meta.
                valid = [
                    visible_key(word, literal_entities=True) for word in data.keywords
                ].count(visible_key(value, literal_entities=True)) == 1
            else:
                valid = all(
                    term.strip() in data.keywords for term in terms if term.strip()
                )
        elif field == "relation":
            field = "relations"
            if value.lower() == (article.doi or "").lower():
                continue
            valid = any(
                r.get("kind") == "unspecified"
                and r.get("source") == fact.owner
                and r.get("doi") == value.lower()
                for r in data.relations
            )
        elif field == "license":
            field = "license_urls"
            if fact.owner == "dc.rights" and stated and value not in stated:
                valid = any(
                    {
                        "field": field,
                        "selected": url,
                        "selected_source": "#html-copyright",
                        "alternative": value,
                        "alternative_source": "meta[dc.rights]",
                        "reason": "article_license_statement",
                    }
                    in data.field_conflicts
                    for url in stated
                )
            else:
                valid = value in data.license_urls
        checks.check(
            "G2", valid, "metadata_mismatch", fact.location, "metadata." + field
        )


def _publisher_license(node: Tag) -> bool:
    if node.name in {"h2", "h3", "h4"} and node.parent.get("data-type") == "license":
        children = node.parent.find_all(recursive=False)
        return (
            len(children) == 2
            and children[0] is node
            and node.get_text(strip=True).casefold() == "license information:"
            and _publisher_license(children[1])
        )
    if node.get("role") != "paragraph" and node.name != "p":
        return False
    links = node.select("a[href]")
    if len(links) != 1:
        return False
    url = urlsplit(str(links[0]["href"]))
    if url.hostname not in {
        "www.science.org",
        "science.org",
        "www.sciencemag.org",
    } or url.path not in {
        "/content/page/science-licenses-journal-article-reuse",
        "/about/science-licenses-journal-article-reuse",
    }:
        return False
    before = links[0].previous_sibling
    if before is None:
        return False
    prefix = [child for child in before.previous_siblings if str(child).strip()]
    explicit = (
        len(prefix) == 1
        and isinstance(prefix[0], Tag)
        and prefix[0].name in {"b", "strong"}
        and prefix[0].get_text(strip=True).casefold() == "license information:"
    )
    return bool(
        (
            explicit
            or (
                not prefix
                and node.find_parent("section", attrs={"data-type": "license"})
            )
        )
        and re.fullmatch(
            r"Copyright © \d{4} the authors, some rights reserved; exclusive licensee American Association for the Advancement of Science\. No claim to original US government works\.",
            str(before).strip(),
            re.I,
        )
        and not links[0].find_next_sibling()
        and not any(str(s).strip(" .\r\n\t") for s in links[0].next_siblings)
    )


def _science_control(node: Tag, source_url: str) -> bool:
    if node.name == "li" and node.css.match(
        ".related .card-related__wrapper[role=list] > .card-related[role=listitem] .authors > li"
    ):
        card = node.find_parent(class_="card-related")
        link = card.select_one('.card-title a[href^="/doi/"]')
        return bool(
            link and not urlsplit(source_url).path.endswith(str(link["href"])[5:])
        )
    if not node.css.match(
        "#backmatter > .core-container > #supplementary-materials + div[role=paragraph]"
    ):
        return False
    link = node.select_one(":scope > a[href]:only-child")
    if not link or node.get_text(strip=True) != link.get_text(strip=True):
        return False
    target = urlsplit(str(link["href"]))
    identifier = parse_qs(target.query).get("eid", [])
    return bool(
        target.hostname == "en.bio-protocol.org"
        and target.path == "/cjrap.aspx"
        and len(identifier) == 1
        and urlsplit(source_url).path.rstrip("/").endswith("/" + identifier[0])
    )


def html_owner(node: Tag, provider: str, copies: Counter, source_url: str = "") -> str:
    """Only structurally identified owners can remove a fact from prose checks."""
    if node.name == "h1" and (
        provider == "wiley"
        and node.css.match(".article-citation .citation > h1.citation__title")
        or "c-article-title" in node.get("class", ())
        or "ltx_title_document" in node.get("class", ())
        or node.get("data-test") == "article-title"
        or provider in {"science", "pnas", "wiley", "springer"}
        and node.parent
        and node.parent.name == "article"
        and node.parent.find("h1", recursive=False) is node
    ):
        return "article_title"
    parents = [node, *node.parents]
    classes = {c for parent in parents for c in parent.get("class", ())}
    ids = {parent["id"] for parent in parents if parent.get("id")}
    if provider == "arxiv" and "ltx_pubnotes_meta" in classes:
        return "publication_notes"
    if (
        provider == "mdpi"
        and "html-copyright" in ids
        and node.css.match(
            "section#html-copyright:has(a[href]), section#html-copyright > a[href]"
        )
    ):
        return "license"
    if provider == "elsevier" and (role := sciencedirect.owner(node, classes, ids)):
        return role
    if classes & {
        "c-article-references__item",
        "ltx_bibitem",
        "ltx_title_bibliography",
        "mixed-citation",
        "biblioentry",
        "citation-content",
    }:
        return "bibliography"
    if node.name in {"h2", "h3", "h4"} and (
        "bibliography" in ids or "backreferences-title" in classes
    ):
        return "bibliography"
    if provider == "wiley":
        if "pane-pcw-details" in ids and "info-tab-wrapper" in classes:
            if node.css.match("section.keywords li") and node.select_one(
                ":scope > a.badge-type[href]"
            ):
                return "keyword"
            if node.css.match("section.publication-history > ul > li") and node.find(
                "label", recursive=False
            ):
                return "publication_milestone"
            if node.css.match(
                "section.keywords > h3.info-header, section.publication-history > h3.info-header"
            ):
                return "publisher_heading"
            if node.css.match(
                "section.details > ul.cross-mark > li"
            ) and node.select_one("a[data-target=crossmark][role=button]"):
                return "publisher_controls"
        if "article-section__references" in classes:
            if node.has_attr("data-bib-id") or node.select_one(
                ":scope > .accordion__control[data-references] .section__title"
            ):
                return "bibliography"
        if any(p.get("data-pb-dropzone") == "citedBy-dropzone" for p in parents):
            return "citing_articles"
        if "article-section__supporting" in classes and node.css.match(
            ".support-info__table-wrapper > p.disclaimer_text"
        ):
            return "publisher_disclaimer"
        if (
            "ux-modal-container" in classes
            and ids & {"articleMetrics", "articleExportCitation", "qrcode"}
            or {"publication-cover-info", "cover-image__details"} <= classes
            or "tab__nav" in classes
            and "tab__nav__item" in classes
            or "show-recommended" in classes
            and classes & {"show-recommended__title", "grid-item"}
        ):
            return "publisher_controls"
    if provider == "springer":
        if "app-nls-widget" in classes and node.css.match(
            ".app-nls-widget > .app-nls-widget__heading, "
            ".app-nls-widget > .app-nls-widget__description > p, "
            ".app-nls-widget > ul.app-nls-widget__list > li:has(> article.app-card-with-icon)"
        ):
            return "publisher_controls"
        if node.name in {"h2", "h3"} and (
            slides := node.find_parent(
                "section", attrs={"data-title": "PowerPoint slides"}
            )
        ):
            control = (
                "a[data-test='supp-info-link'][href$='.ppt']"
                ":is([data-track-context='PowerPoint slides'], [data-track-action='view supplementary info'])"
            )
            if (
                node.name == "h3"
                and node.select_one(":scope > " + control + ":only-child")
                and not any(
                    s.strip() for s in node.find_all(string=True, recursive=False)
                )
            ):
                return "material_entry"
            if (
                node.name == "h2"
                and node.get_text(strip=True) == "PowerPoint slides"
                and slides.select_one("[data-test=supplementary-info] " + control)
            ):
                return "publisher_heading"
        if "u-js-hide" in classes and (
            "c-article-header" in classes
            or any(
                parent.get("data-component") == "article-subject-links"
                for parent in parents
            )
        ):
            subject = (
                "a:only-child[href^='/subjects/']"
                ":is([data-track-action='view subject'],[data-track-action='view ontology'])"
            )
            if (
                node.css.match("ul.c-article-subject-list > li")
                and node.select_one(":scope > " + subject)
                and not any(
                    str(s).strip() for s in node.find_all(string=True, recursive=False)
                )
            ):
                return "publisher_controls"
            if (
                node.css.match("h3.c-article__sub-heading")
                and (links := node.find_next_sibling())
                and links.css.match("ul.c-article-subject-list")
                and links.select_one(subject)
            ):
                return "publisher_heading"
        if "container-type-article" in classes:
            if (
                node.css.match(".c-article-main-column > h2#related-articles")
                and (recommendations := node.find_next_sibling())
                and recommendations.css.match("ul.c-article-related-articles")
                and recommendations.select_one(
                    "a[data-track-action='view related article'][href]"
                )
            ):
                return "publisher_heading"
            if node.css.match(
                ".c-nature-box--side > p[data-test=access-message], "
                ".nature-briefing-box:has(form[data-track=signup_nature_briefing_box]) .nature-briefing-box__header > :is(h2,p), "
                ".c-article-related-articles > li:has(a[data-track-action='view related article']), "
                ".c-article-extras-heading:has(+ .c-article-related-articles, + .c-article-subjects)"
            ):
                return "publisher_controls"
            if node.name == "p":
                if not node.find_all(
                    string=lambda s: bool(s.strip()), recursive=False
                ) and node.select_one(
                    ":scope.c-article-rights > a[data-track-action='view rights and permissions']:only-child, "
                    ":scope > article.recommended:only-child > a[data-track-action='view recommended article']:only-child"
                ):
                    return "publisher_controls"
                if node.css.match(
                    ".c-article-main-column > p:has(> em:only-child)"
                ) and re.fullmatch(
                    r"doi: https://doi\.org/10\.\d+/\S+", node.get_text(strip=True)
                ):
                    return "article_doi"
        if "c-article-supplementary__title" in node.get("class", ()):
            control = node.select_one(
                ':scope > a[data-test="supp-info-link"][href]:only-child'
            )
            if control and not any(
                t.strip() for t in node.find_all(string=True, recursive=False)
            ):
                label = " ".join(control.stripped_strings)
                if re.fullmatch(
                    r"(?:transparent )?peer review(?:er)?(?: file| information| reports?)?(?: \(download PDF\s*\))?",
                    label,
                    re.I,
                ):
                    return "peer_review_control"
        if classes & _SPRINGER_CONTROLS or ids & {
            "researcher-profile-container",
            "rightslink-section",
            "article-info-section",
        }:
            return "publisher_controls"
        if node.get("id") in {
            "subjects",
            "author-information",
            "Bib1",
            "references",
            "rightslink",
            "article-info",
        }:
            return "publisher_heading"
    if provider in {"science", "pnas"}:
        if (
            "to-citation__accordion" in classes
            and node.css.match(
                ".citation .external-links > .to-citation__accordion > ul > li[role=none]"
            )
            and node.select_one(
                ":scope > a.to-citation:only-child[role=menuitem][href^='#core-']"
            )
            and not any(
                str(s).strip() for s in node.find_all(string=True, recursive=False)
            )
        ):
            return "publisher_controls"
        if (
            provider == "science"
            and classes & {"authors", "core-container"}
            and _science_control(node, source_url)
        ):
            return "publisher_controls"
        if classes & _ATYPON_CONTROLS or ids & {
            "core-collateral-references",
            "core-collateral-metrics",
            "core-collateral-share",
            "core-collateral-fulltext-options",
        }:
            return "publisher_controls"
        if "core-collateral-media" in ids and "figcaption" in classes:
            key = "caption", _panel_signature(node)
            if copies[key]:
                copies[key] -= 1
                return "panel_equivalent"
        if "core-collateral-info" in ids:
            if classes & {"core-acknowledgments", "core-data-availability"}:
                if node.name in {"h4", "h5"}:
                    return "panel_heading"
                group = (
                    "availability"
                    if "core-data-availability" in classes
                    else "acknowledgments"
                )
                key = group, _panel_signature(node)
                if copies[key]:
                    copies[key] -= 1
                    return "panel_equivalent"
            if (
                node.name == "h4"
                and node.parent.parent.get("id") == "tab-information"
                and node.parent.select_one('ol a[alt="Search on this keyword"]')
            ):
                return "metadata_heading"
            if "core-authors" in classes and node.name in {"h4", "h5"}:
                return "attribution"
            if "core-copyright" in classes:
                return "publisher_license"
            if node.name == "h3" and node.parent.get("id") in {
                "tab-information",
                "tab-contributors",
            }:
                return "panel_heading"
            if node.name == "li" and node.select_one('a[alt="Search on this keyword"]'):
                return "keyword"
            if node.name == "li" and node.parent.parent.get("id") == "tab-information":
                return "metadata"
        if ids & {"acknowledgments", "acknowledgements"} and _publisher_license(node):
            return "publisher_license"
        if (
            not node.find_parent("article")
            and classes
            & {"article-container", "top-content", "multi-search", "card-header"}
            and not ids & {"abstracts", "bodymatter", "backmatter"}
        ):
            return "outside_article"
        if (
            "main-title-2--decorated" in classes
            and node.find_parent("aside")
            and not ids & {"abstracts", "bodymatter", "backmatter"}
        ):
            return "publisher_controls"
        if "modal-header" in classes:
            return "dialog"
    if provider in {"ams", "mdpi", "tandf", "ieee"}:
        return browser_owner(node, provider)
    return publisher_owner(node, provider)


def contributor_prefix(node: Tag) -> list[tuple[str, str]]:
    """Only explicit noteref edges justify adding names to an unlabelled note."""
    if not node.get("id") or not node.find_parent(class_="core-authors-notes"):
        return []
    panel = node.find_parent(id="tab-contributors")
    if not panel:
        return []
    names = []
    for link in panel.select('.core-authors a[role="doc-noteref"][href]'):
        if link["href"] != "#" + str(node["id"]):
            continue
        heading = link.find_parent(class_="heading")
        if heading:
            names.append(
                " ".join(
                    part.get_text(" ", strip=True)
                    for part in heading.select(
                        "[property=givenName], [property=familyName]"
                    )
                )
            )
    return (
        [("strong", ""), ("text", ", ".join(names)), ("/strong", "")] if names else []
    )


def check_statement(
    checks, node: Tag, source: str, positions, targets, url: str
) -> bool:
    """Science permits a labelled availability statement inside acknowledgments."""
    if not node.find_parent(id=["acknowledgments", "acknowledgements"]):
        return False
    labels = {
        label.get_text(" ", strip=True).rstrip(":")
        for label in node.find_all(["strong", "b"], recursive=False)
        if re.fullmatch(
            r"(?:data(?: and (?:materials|code)|, code, and materials)?|code|software) availability(?: statement)?:?",
            label.get_text(" ", strip=True),
            re.I,
        )
    }
    if not labels:
        return False
    original = list(source_events(node, url, targets=targets))
    actual = []
    seen = []
    for _, _, section, block in positions:
        if not isinstance(block, Paragraph):
            continue
        if section.kind in {"data_availability", "code_availability"}:
            label = section.heading.strip()
            seen.append(label)
            actual.extend([("strong", ""), ("text", label), ("/strong", "")])
        actual.extend(model_events(block.content))
    for i, (kind, value) in enumerate(original):
        if (
            kind == "text"
            and value.strip().rstrip(":") in labels
            and i
            and original[i - 1][0] == "strong"
        ):
            original[i] = (kind, value.strip().rstrip(":"))
    checks.check(
        "G4",
        set(seen) == labels and len(seen) == len(labels),
        "section_owner_mismatch",
        source,
        "availability",
    )
    check_content(checks, source, "availability", original, actual, source_url=url)
    return True


def heading_events(node, url, targets):
    events = list(source_events(node, url, targets=targets))
    if isinstance(node, Tag) and node.css.match(
        "#html-body .articleSection span.label + :is(h3,h4).tl-lowest-section, "
        "#html-body .articleSection span.label + h5.tl-third-level-section"
    ):
        number = node.find_previous_sibling()
        events[:0] = [*source_events(number, url, targets=targets), ("text", " ")]
    if (
        isinstance(node, Tag)
        and node.find_parent(id="article")
        and node.css.match(".header.article-hdr > h2, .section > h2")
    ):
        kicker = node.find_previous_sibling()
        if kicker and "kicker" in kicker.get("class", ()):
            prefix = kicker.get_text(" ", strip=True)
            if prefix.upper().startswith("SECTION "):
                label = prefix.split(" ", 1)[1]
                if (
                    urlsplit(url).hostname == "ieeexplore.ieee.org"
                    and label.isdecimal()
                ):
                    label += "."
                events.insert(0, ("text", label + " "))
            elif number := ieee_appendix_number(node, url):
                events.insert(0, ("text", number + " "))
    if not isinstance(node, Tag) or "c-article-supplementary__title" not in node.get(
        "class", ()
    ):
        return events
    if node.select_one(
        ':scope > a[data-test="supp-info-link"] > svg[aria-hidden="true"] > use'
    ):
        # Only the final download button belongs to the control. Keep the title
        # and every preceding inline mark, including a second parenthesis.
        index = len(events) - 2
        if index > 0 and events[index][0] == "text" and events[index][1].strip() == ")":
            index -= 1
            if index >= 0 and events[index][0] == "text":
                before = events[index][1]
                after = re.sub(r"\s*\(download [\w.]+\s*$", "", before, flags=re.I)
                if before != after:
                    events[index : index + 2] = [("text", after)]
    return events


def check_citations(checks, resource, nodes, article, provider, targets) -> None:
    """Compare visible content in its own entry, not sibling toolbars or previews."""
    if provider not in {
        "elsevier",
        "springer",
        "pnas",
        "science",
        "arxiv",
        "wiley",
        "ams",
        "mdpi",
        "tandf",
    }:
        return
    entries: list[tuple[Tag, list[tuple[str, Tag]]]] = []
    for path, node in nodes.items():
        if not isinstance(node, Tag):
            continue
        classes = node.get("class", ())
        if provider == "elsevier" and sciencedirect.entry(node):
            if node.find_parent(
                class_=[
                    "recommended-articles",
                    "RecommendedArticles",
                    "related-content-area",
                ]
            ) or any(sciencedirect.entry(parent) for parent in node.parents):
                continue
            owner = node
        elif (
            provider == "arxiv"
            and "ltx_bibitem" in classes
            and node.find_parent(class_=["ltx_bibliography", "ltx_biblist"])
        ):
            owner = node
            node = deepcopy(node)
            for widget in node.select(".ltx_tag_bibitem,.ltx_bib_cited"):
                widget.decompose()
            for links in node.select(".ltx_bibblock > .ltx_bib_links"):
                if (
                    isinstance(prefix := links.previous_sibling, NavigableString)
                    and prefix.strip().casefold() == "external links:"
                ):
                    prefix.extract()
        elif (
            provider == "wiley"
            and node.name == "li"
            and node.get("data-bib-id")
            and node.find_parent(class_="article-section__references")
        ):
            owner = node
            node = deepcopy(node)
            for widget in node.select(":scope > .bullet,:scope > .extra-links"):
                widget.decompose()
        elif (
            provider == "mdpi"
            and node.name == "li"
            and node.css.match(
                "#html-references_list ol > li, ol#html-references_list > li"
            )
        ):
            owner = node
            node = deepcopy(node)
            for tool in node.select("a[href]"):
                left, right = tool.previous_sibling, tool.next_sibling
                if (
                    isinstance(left, NavigableString)
                    and isinstance(right, NavigableString)
                    and left.rstrip().endswith("[")
                    and right.lstrip().startswith("]")
                    and (
                        {
                            "cross-ref",
                            "google-scholar",
                            "pubmed",
                            "pub_med",
                        }.intersection(tool.get("class", ()))
                        or tool.get_text(strip=True) == "Green Version"
                    )
                ):
                    left.replace_with(left.rstrip()[:-1])
                    right.replace_with(right.lstrip()[1:])
                    tool.decompose()
        elif (
            provider == "ams"
            and "citationText" in classes
            and node.find_parent(class_="refList")
        ):
            owner = node
        elif (
            provider == "tandf"
            and node.name in {"li", "div"}
            and node.css.match(
                "ul.references.numeric-ordered-list > li, #references-Section1 .summation-section > div[id^=FN]"
            )
        ):
            owner = node
            node = deepcopy(node)
            for links in node.select(".extra-links"):
                links.decompose()
        elif "c-article-references__text" in classes:
            owner = node.find_parent(class_="c-article-references__item")
        elif "citation-content" in classes and node.find_parent(id="bibliography"):
            owner = (
                node.find_parent(class_="biblioentry")
                or node.find_parent(attrs={"role": "listitem"})
                or node.find_parent(class_="citations")
            )
        else:
            continue
        if not owner or not node.get_text(strip=True):
            continue
        if entries and provider == "science" and entries[-1][0] is owner:
            entries[-1][1].append((path, node))
        else:
            entries.append((owner, [(path, node)]))
    if not entries:
        return
    checks.check(
        "G2",
        len(entries) == len(article.references),
        "reference_target_mismatch",
        resource.resource_id,
        "references",
    )
    for i, ((owner, contents), ref) in enumerate(
        zip(entries, article.references, strict=False)
    ):
        target = f"references[{i}]"
        source = resource.resource_id + contents[0][0]
        checks.check(
            "G4",
            all(
                item.source.resource_id == resource.resource_id
                for item in walk_content(ref.segments)
            ),
            "reference_target_mismatch",
            source,
            target,
        )
        if provider == "elsevier":
            sciencedirect.check_entry(
                checks, resource, contents[0][0], owner, ref, target, targets
            )
        else:
            marker = owner.find(
                class_=["label", "ref-label", "ltx_tag_bibitem", "bullet"],
                recursive=False,
            )
            label = str(
                owner.get("data-counter")
                or (marker.get_text(strip=True) if marker else "")
            )
            if provider == "arxiv" and (marker := owner.select_one(".ltx_tag_bibitem")):
                label = marker.get_text(strip=True)
            if provider == "mdpi":
                label = str(owner.get("data-content") or "")
            if provider == "tandf" and owner.name == "li":
                label = f"{i + 1}."
            if label:
                printed = [
                    item.value.strip()
                    for item in walk_content(ref.segments)
                    if isinstance(item, Text) and item.source.role == "reference_label"
                ]
                checks.check(
                    "G4",
                    label == ref.label and printed in ([label], [label + "."]),
                    "reference_target_mismatch",
                    source,
                    target,
                )
            checks.check(
                "G4",
                len(contents) == len(ref.segments),
                "block_boundary_lost",
                source,
                target,
            )
            for (position, content), segment in zip(
                contents, ref.segments, strict=False
            ):
                if not isinstance(segment, Paragraph):
                    checks.issue(
                        "G2", "block_missing", resource.resource_id + position, target
                    )
                    continue
                checks.check(
                    "G4",
                    segment.source.node_path == position,
                    "reference_target_mismatch",
                    resource.resource_id + position,
                    target,
                )
                value = segment.content
                if value and value[0].source.role == "reference_label":
                    checks.check(
                        "G2",
                        isinstance(value[0], Text)
                        and value[0].value.strip().rstrip(".")
                        == (ref.label or "").rstrip("."),
                        "reference_target_mismatch",
                        source,
                        target,
                    )
                    value = value[1:]
                check_content(
                    checks,
                    resource.resource_id + position,
                    target,
                    source_events(content, resource.url, targets=targets),
                    model_events(value),
                    source_url=resource.url,
                )
        identifiers = owner
        if provider in {"science", "pnas"}:
            # Numbered groups can contain several independent citations.
            identifiers = contents[0][1].find_parent(class_="citation") or owner
        doi = next(
            (
                a["href"]
                for a in identifiers.select("a[href]")
                if re.match(
                    r"^https?://(?:dx\.)?doi\.org/(?:https?://doi\.org/|doi:)?10\.\d+(/|%2f)",
                    a["href"],
                    re.I,
                )
            ),
            None,
        )
        article_dois = {}
        if provider == "pnas" and not doi:
            from tests.support.canonical_content import pnas_lookup_field

            doi = pnas_lookup_field(contents[0][1])
        if (
            not doi
            and provider in {"science", "pnas"}
            and identifiers is not owner
            and ref.raw_identifier
            and ref.raw_identifier not in contents[0][1].get_text()
        ):
            checks.issue("G4", "reference_target_mismatch", source, target)
        if provider == "arxiv":
            for item in owner.select("a[href]"):
                url = urlsplit(item["href"])
                match = re.fullmatch(r"/stable/(10\.\d{4,9}/\S+)", unquote(url.path))
                if match and url.hostname in {"www.jstor.org", "jstor.org"}:
                    article_dois[item["href"]] = match[1]
                    doi = doi or item["href"]
        if provider == "springer":
            for link in owner.select(
                ".c-article-references__links a[data-track-action='article reference'][href]"
            ):
                href = str(link["href"])
                location = urlsplit(href)
                parts = unquote(location.path).split("/", 2)
                if (
                    location.hostname == "link.springer.com"
                    and len(parts) == 3
                    and parts[1] in {"article", "doi"}
                    and re.match(r"^10\.\d{4,9}/\S", parts[2])
                ):
                    article_dois[href] = parts[2]
                    doi = doi or href
        if provider == "tandf" and not doi:
            control = owner.select_one(".extra-links .getFTR[data-target]")
            if control and re.match(r"^10\.\d+/", str(control["data-target"])):
                doi = str(control["data-target"])
        if provider == "wiley":
            if not doi and (control := owner.select_one(".extra-links .data-doi")):
                doi = control.get_text(strip=True)
        if doi:
            doi = public_field(doi)
            checks.check(
                "G4",
                ref.raw_identifier == doi and ref.doi == ref.canonical_doi,
                "reference_target_mismatch",
                source,
                target,
            )
            for order, citation_value in enumerate({doi: doi, **article_dois}.values()):
                check_identifier(
                    checks,
                    Fact(
                        SourceRef(resource.resource_id, contents[0][0], "doi", order),
                        citation_value,
                    ),
                    canonical=ref.doi,
                    destination=ref.rendered_target,
                    visible=None,
                    target=target,
                )
