"""Ownership facts from publisher controls on the untouched HTML tree."""

import re
from urllib.parse import urljoin, urlsplit

from bs4 import Tag

from paper_fetch.models.segments import (
    Link,
    ListBlock,
    ObjectEmbed,
    Paragraph,
    SourceRef,
    walk_content,
)

from .inline_fidelity import (
    check_content,
    inside_source,
    markdown_events,
    model_events,
    normalized,
    source_events,
)
from .publisher_citations import check_publisher_citations
from .silverchair_byline import check_card_fields

_SILVERCHAIR = {"acs", "aip", "oxfordacademic", "royalsocietypublishing", "rsc"}
_SILVERCHAIR_CONTROLS = {
    "master-header",
    "footer_wrap",
    "content-nav",
    "widget-ArticleJumpLinks",
    "widget-SelfServeContent",
    "widget-ArticleListNewAndPopular",
    "widget-RelatedContentSolr",
    "widget-ArticleCitedBy",
    "widget-SitePageFooter",
    "adblock-advertisement-text",
    "backreferences-title",
    "info-widget-wrap",
    "site-menu",
    "journal-footer",
    "rail-widget_wrap",
    "widget-related-taxonomies",
    "vt-related-content",
    "alerts-widget-header",
    "widget-ArticleLevelMetrics",
    "widget-SelfServeContentByResource",
    "contentmet-wrapper",
    "widget-OUPEmailAlerts",
    "widget-ActivityAlert",
    "widget-LoginBoxOnlyUser",
    "widget-RelatedTaxonomies",
    "widget-RelatedTags",
    "widget-JobTarget",
    "alerts-sign-up-wrapper",
    "artmet-full-wrap",
}


def _same_inline(node: Tag, candidates: list[Tag]) -> bool:
    events = normalized(source_events(node))
    return bool(events) and any(
        normalized(source_events(n)) == events for n in candidates
    )


def article_title(node: Tag) -> str:
    """A Silverchair access icon is a sibling of the title's last text run."""
    badge = node.select_one(
        ":scope.wi-article-title > span[data-resource-id-access] > i.js-access-icon-placeholder"
    )
    if legacy := node.select_one(
        ":scope.wi-article-title > i:is(.icon-availability_open,.icon-availability_unlocked)[title]"
    ):
        label = legacy.select_one(":scope > .screenreader-text:only-child")
        if (
            label
            and legacy.get_text(strip=True)
            == label.get_text(strip=True)
            == legacy["title"]
        ):
            badge = legacy
    note = node.select_one(":scope.wi-article-title > sup > a.xref-fn[reveal-id]")
    if note:
        target = node.find_next(id=note["reveal-id"])
        if (
            not target
            or not (label := target.select_one(".fn-label"))
            or label.get_text(strip=True) != note.get_text(strip=True)
        ):
            note = None
    value = "".join(
        run
        for run in node.strings
        if (badge is None or run.find_parent("i") is not badge)
        and (note is None or run.find_parent("a") is not note)
    )
    return " ".join(value.split())


def _publisher_links(checks, provider, nodes, paths, article, resource, targets):
    """Compare each landing-page label and URL at its own source position."""
    blocks = [
        block
        for section in article.sections
        if section.kind == "supplementary"
        for block in section.segments
        if isinstance(block, Paragraph)
        and block.source.resource_id == resource.resource_id
    ]

    def verify(owner, link, label):
        path = paths[id(owner)]
        location = resource.resource_id + path
        matches = [b for b in blocks if b.source.node_path == path]
        if len(matches) != 1:
            checks.issue(
                "G2", "block_duplicated" if matches else "block_missing", location
            )
            return
        content = matches[0].content
        if link:
            source = paths[id(link)]
            actual = content[0] if len(content) == 1 else None
            if (
                not isinstance(actual, Link)
                or actual.source.resource_id != resource.resource_id
                or actual.source.node_path != source
            ):
                checks.issue(
                    "G4",
                    "reference_target_mismatch",
                    resource.resource_id + source,
                    location,
                )
                return
            checks.check(
                "G4",
                actual.destination == urljoin(resource.url, link["href"]),
                "reference_target_mismatch",
                resource.resource_id + source,
                location,
            )
            content = actual.children
        origin = SourceRef(resource.resource_id, paths[id(label or link)], "label")
        checks.check(
            "G2",
            inside_source(origin, content),
            "block_missing",
            resource.resource_id + origin.node_path,
            location,
        )
        expected = (
            source_events(label, resource.url, targets=targets)
            if label
            else (("text", link["aria-label"]),)
        )
        check_content(
            checks,
            resource.resource_id + origin.node_path,
            location,
            expected,
            model_events(content),
            source_url=resource.url,
        )
        return matches[0]

    previous = -1
    for node in nodes.values():
        if (
            provider == "annualreviews"
            and node.get("id") == "itemFullTextId"
            and node.css.match("#html_fulltext > .retrieveFullTextHtml.hidden-js-div")
            and not node.find()
            and urlsplit(node.get_text(strip=True)).path.startswith(
                "/deliver/fulltext/"
            )
        ):
            path = paths[id(node)]
            checks.check(
                "G2",
                not any(
                    block.source.node_path == path
                    and block.source.resource_id == resource.resource_id
                    for section in article.sections
                    for block in section.segments
                ),
                "inline_semantics_lost",
                resource.resource_id + path,
                "article.sections",
            )
        if (
            provider == "annualreviews"
            and node.name == "a"
            and node.css.match(
                "#abstract_content .metaDataBlock__Item > "
                '.consanguinityBlurbContainer + a[href^="/content/multimedia/"]'
            )
        ):
            owner = node.parent
            label = node.find_previous_sibling()
            heading = owner.find("h3", recursive=False)
            if not heading:
                continue
            body = (verify(label, None, label), verify(owner, node, node))
            matches = [
                i
                for i, section in enumerate(article.sections)
                if section.kind == "supplementary"
                and section.rich_heading
                and section.rich_heading[0].source.node_path == paths[id(heading)]
            ]
            location = resource.resource_id + paths[id(owner)]
            if len(matches) != 1 or article.sections[matches[0]].segments != body:
                checks.issue("G4", "section_owner_mismatch", location, "supplementary")
                continue
            checks.check(
                "G2",
                matches[0] > previous,
                "block_order_changed",
                location,
                "supplementary",
            )
            previous = matches[0]
        if provider == "iop" and node.get("id") == "supplDataLink":
            link = (
                node if node.css.match("a[href]") else node.find_parent("a", href=True)
            )
            if link and link.css.match(
                ":is(.article-content,#article-content,article,#article) a"
            ):
                verify(link, link, node)
        if (
            provider == "aip"
            and node.name == "figshare-widget"
            and node.find_parent(id="articlefulltext_figshare")
        ):
            if not (nav := node.select_one('nav[aria-label="Figshare"]')):
                continue
            title = node.select_one(
                "header p.frontend-filesViewer-inlineMode-header-module__title--WcAab"
            )
            filename = node.select_one(
                "header span.frontend-filesViewer-inlineMode-header-module__fileName--l1HGx"
            )
            item = nav.select_one('a[aria-label="Open in figshare"][href]')
            download = nav.select_one('a[aria-label="Download"][href]')
            if item or title:
                verify(node if item else title, item, title)
            if download or filename:
                verify(download or filename, download, filename)


def _innovation_landing(checks, nodes, paths, article, resource, targets):
    """The landing page owns front matter even when the API supplies the full text."""
    rid = resource.resource_id

    def compare(node, content, section_id):
        ref = SourceRef(rid, paths[id(node)], "text")
        checks.check(
            "G2", inside_source(ref, content), "block_missing", rid + ref.node_path
        )
        check_content(
            checks,
            rid + ref.node_path,
            section_id,
            source_events(node, resource.url, targets=targets),
            model_events(content),
            source_url=resource.url,
        )

    index = 0
    for path, panel in nodes.items():
        key = panel.get("id")
        if key not in {"graphicalAbstractInfoEn", "summaryInfo", "Abstract"}:
            continue
        image = panel.select_one(".graphicalAbstractBorder > img.figure_img[src]")
        bullets = panel.select("list[list-type=bullet] > p")
        abstract = panel.select_one(".article-abstract")
        if not (image or bullets or abstract):
            continue
        source = rid + path
        section = article.sections[index] if index < len(article.sections) else None
        index += 1
        if section is None or section.source_selector != "#" + key:
            checks.issue("G2", "block_missing", source)
            continue
        checks.check(
            "G4",
            section.kind == ("abstract" if abstract else "front_matter"),
            "section_owner_mismatch",
            source,
            section.section_id,
        )
        if title := panel.select_one(":scope > h3.navTitle"):
            compare(title, section.rich_heading, section.section_id)
        if abstract:
            compare(abstract, section.segments, section.section_id)
        if bullets:
            listing = section.segments[0] if len(section.segments) == 1 else None
            if (
                not isinstance(listing, ListBlock)
                or listing.ordered
                or len(listing.items) != len(bullets)
            ):
                checks.issue("G2", "block_boundary_lost", source)
                continue
            for row, item in zip(bullets, listing.items, strict=True):
                compare(row, item, section.section_id)
        if image:
            embeds = [
                x for x in walk_content(section.segments) if isinstance(x, ObjectEmbed)
            ]
            obj = (
                article.object_registry.objects.get(embeds[0].object_id)
                if len(embeds) == 1
                else None
            )
            origin = SourceRef(rid, paths[id(image)], "image")
            checks.check(
                "G4",
                obj is not None
                and obj.kind == "figure"
                and embeds[0].source == origin
                and any(
                    o.source == origin and o.section_id == section.section_id
                    for o in obj.origins
                )
                and any(
                    r.role == "image"
                    and r.selected
                    and r.source_locator.get("url")
                    == urljoin(resource.url, image["src"])
                    for r in obj.representations
                ),
                "object_binding_unresolved",
                rid + origin.node_path,
                section.section_id,
            )


def check_publisher_fields(
    checks, provider, nodes, article, resource, targets
) -> set[str]:
    """Check Silverchair funding records and the RSC equations and bibliography headings."""
    claimed: set[str] = set()
    paths = {id(n): path for path, n in nodes.items()}
    if provider in _SILVERCHAIR and resource.resource_id == "primary" and nodes:
        root = next(iter(nodes.values()))
        check_card_fields(
            checks,
            provider,
            root,
            paths,
            article,
            resource.url,
        )
    if (
        provider in {"aip", "iop", "annualreviews"}
        and resource.resource_id == "primary"
    ):
        _publisher_links(checks, provider, nodes, paths, article, resource, targets)
    if provider == "innovation" and resource.resource_id == "landing.html":
        _innovation_landing(checks, nodes, paths, article, resource, targets)
    if provider != "innovation" or resource.resource_id == "landing.html":
        claimed.update(
            check_publisher_citations(
                checks, provider, nodes, article, resource, targets
            )
        )
    if provider not in {"rsc", "acs"}:
        return claimed
    displayed = {
        block.source.node_path: section.segments[index : index + 2]
        for section in article.sections
        for index, block in enumerate(section.segments)
        if isinstance(block, Paragraph) and block.source.role == "formula"
    }
    lists = {
        item.source.node_path: item
        for section in article.sections
        for item in walk_content(section.segments)
        if isinstance(item, ListBlock)
    }
    grants = {f.source_selector: f for f in article.metadata.funding}
    for path, node in nodes.items():
        if not isinstance(node, Tag):
            continue
        if (
            provider == "rsc"
            and node.css.match(".formula-wrap > .disp-formula")
            and not node.find(["math", "img", "script"])
            and node.find(["em", "sup", "sub", "br"])
        ):
            parts = displayed.get(path)
            if not parts:
                checks.issue("G2", "block_missing", path)
                continue
            check_content(
                checks,
                path,
                "formula",
                source_events(node, resource.url, targets=targets),
                model_events(parts[0].content),
                source_url=resource.url,
            )
            if label := node.parent.select_one(":scope > .label"):
                checks.check(
                    "G4",
                    len(parts) == 2
                    and parts[1].source.node_path == paths[id(node.parent)]
                    and normalized(model_events([parts[1]]))
                    == (("text", label.get_text(strip=True)),),
                    "formula_label_mismatch",
                    paths[id(label)],
                    path,
                )
            claimed.add(path)
        if (
            node.name == "li"
            and (group := node.select_one(":scope > .award-group"))
            and node.find_parent(class_="metadata-funding")
        ):
            row = grants.get(paths[id(group)])
            agency = group.select_one(".funding-source")
            numbers = [n.get_text(" ", strip=True) for n in group.select(".award-id")]
            checks.check(
                "G4",
                row is not None
                and row.award_numbers == numbers
                and row.agency == (agency.get_text(" ", strip=True) if agency else None)
                and row.source_text == group.get_text(" ", strip=True),
                "metadata_mismatch",
                path,
                "metadata.funding",
            )
            listing = lists.get(paths[id(node.parent)])
            index = len(node.find_previous_siblings("li"))
            if not listing or index >= len(listing.items):
                checks.issue("G2", "block_missing", path)
                continue
            events = model_events(listing.items[index])
            if not node.find("p"):
                events = (e for e in events if e[0] not in {"p", "/p"})
            check_content(
                checks,
                path,
                "funding",
                source_events(node, resource.url, targets=targets),
                events,
                source_url=resource.url,
            )
            claimed.add(path)
        elif (
            provider == "rsc"
            and node.name == "p"
            and node.parent.css.match(".js-splitview-ref-list > .ref-list")
        ):
            if first := node.find_next_sibling(attrs={"data-content-id": True}):
                owner = paths[id(first)] + "/"
                intro = next(
                    (
                        r.group_intro
                        for r in article.references
                        if any(b.source.node_path.startswith(owner) for b in r.segments)
                    ),
                    "",
                )
                check_content(
                    checks,
                    path,
                    "group_intro",
                    source_events(node, resource.url, targets=targets),
                    markdown_events(intro or ""),
                    source_url=resource.url,
                )
                claimed.add(path)
    return claimed


def annual_navigation(node: Tag) -> bool:
    """The front and bibliography menus precede their owners as empty wrappers."""
    if not node.css.match(".articleSection > .articleSection"):
        return False
    if node.find(string=lambda s: s.strip(), recursive=False):
        return False
    children = node.find_all(recursive=False)
    if len(children) != 2:
        return False
    divider, menu = children
    if not (
        divider.css.match(".sectionDivider:has(> .menuButton)")
        and menu.css.match(".dropDownMenu:has(a.menuLink[href])")
    ):
        return False
    title = divider.select_one(
        ":scope > .title > a[id], :scope > .title > :is(h2,h3).section-title > a[id]"
    )
    following = node.find_next_sibling()
    if not title or not following or divider.select_one("p, figure, table"):
        return False
    text = title.get_text(strip=True)
    button = divider.find(class_="menuButton", recursive=False)
    if divider.get_text(strip=True) != text + button.get_text(strip=True):
        return False
    links = [a for a in menu.select("a.menuLink") if a.get("href") == "#" + title["id"]]
    if not links:
        return False
    if node.css.match(".article-title-and-authors > .articleSection"):
        return not text and following.css.match("h1:has(.article-title)")
    return (
        node.css.match("#article-level-0-back > .articleSection > .articleSection")
        and any(link.get_text(strip=True) == text for link in links)
        and following.css.match(".references")
        and following.select_one(":scope > ol#articlereference > li.refbody")
        is not None
    )


def publisher_owner(node: Tag, provider: str) -> str:
    """Classify only an explicit source owner. Unknown regions stay in prose checks."""
    if provider not in _SILVERCHAIR | {"iop", "annualreviews", "cambridge"}:
        return "prose"
    parents = (node, *node.parents)
    classes = {c for parent in parents for c in parent.get("class", ())}
    ids = {p.get("id") for p in parents if p.get("id")}
    root = parents[-1]
    if provider in {"rsc", "cambridge"} and ids & {
        "onetrust-consent-sdk",
        "onetrust-pc-sdk",
    }:
        return "publisher_controls"
    if provider == "royalsocietypublishing" and not (
        "article-body" in classes or node.find_parent(["figure", "table"])
    ):
        if "scite-badge" in classes and node.css.match(
            ".right-rail .article-scite-badge .widget-SciteBadge > .scite-badge[data-doi] :is(p,img)"
        ):
            return "publisher_controls"
        if "onetrust-pc-sdk" in ids and node.css.match(
            "body > #onetrust-consent-sdk #onetrust-pc-sdk[role=region] "
            ":is(h2,h3,h4,p,img,.ot-search-cntr > svg > title,ul.ot-fltr-opts > li.ot-fltr-opt)"
        ):
            return "publisher_controls"
    if provider in _SILVERCHAIR:
        if provider == "oxfordacademic" and node.css.match(
            "#ContentTab > .comments > .widget-UserCommentBody .comment-body__title > h2, "
            "#ContentTab > .comments > .widget-UserCommentBody .comment-body__entry .comment-body__text :is(p,h3), "
            ".page-column--right .widget-AstrophysicsDataSystem > h2"
        ):
            return "publisher_controls"
        if classes & _SILVERCHAIR_CONTROLS:
            return "publisher_controls"
        if "wi-article-title" in node.get("class", ()):
            return "article_title"
        if {"section-jump-link", "widget-ArticleDataSupplements"} <= classes:
            return "publisher_controls"
        if "al-author-footnotes" in classes and _same_inline(
            node, root.select("#ContentTab .footnote .footnote-compatibility")
        ):
            return "panel_equivalent"
    if provider == "cambridge" and (
        "platform-logo" in classes or "post-comments-modal" in ids
    ):
        return "publisher_controls"
    if provider == "annualreviews":
        if "itemFullTextLoading" in classes and node.css.match(
            "#html_fulltext > .itemFullTextLoading > p"
        ):
            return "publisher_controls"
        if node.name == "h1" and classes & {
            "item-meta-data__item-title",
            "article-title-and-authors",
        }:
            return "article_title"
        if "refbody" in classes or "referencedetails" in ids:
            return "bibliography"
        if (
            node.name in {"h2", "h3"}
            and node.css.match(
                "#article-level-0-back .articleSection > .sectionDivider > .title > .section-title"
            )
            and annual_navigation(node.find_parent(class_="articleSection"))
        ):
            return "bibliography"
        if ids & {
            "metrics_content",
            "messageBox",
            "dataandmedia",
            "mostcited",
            "mostread",
        } or classes & {
            "mostreadcontainer",
            "mostcitedcontainer",
            "article-meta-data",
            "item-meta-data",
            "dropDownMenu",
        }:
            return "publisher_controls"
        if node.css.match("#article-level-0-front-and-body > ul.fm > li"):
            return "metadata"
        if node.css.match(
            ".html-fulltext-responsive-figure .image > a.media-link > p"
        ) and node.parent.find("img"):
            return "publisher_controls"
        if (
            "abstract_content" in ids
            and "articleabstract" in classes
            and node.name in {"p", "h2"}
        ):
            preview = node.find_parent(class_="articleabstract")
            label = preview.find("h2")
            subtitle = preview.select_one(".description > .tl-main-part")
            paragraphs = [normalized(source_events(p)) for p in preview.select("p")]
            for original in root.select("#html-body .article-abstract"):
                title = original.select_one(".sectionDivider > .title")
                if not title or not label or not paragraphs:
                    continue
                if next(
                    (n.get("lang") for n in parents if n.has_attr("lang")), None
                ) != next(
                    (
                        n.get("lang")
                        for n in (original, *original.parents)
                        if n.has_attr("lang")
                    ),
                    None,
                ):
                    continue
                if paragraphs != [
                    normalized(source_events(p)) for p in original.select(":scope > p")
                ]:
                    continue
                if subtitle:
                    if not _same_inline(subtitle, [title]):
                        continue
                    title = title.find(class_="jp-bold")
                if (
                    title
                    and label.get_text(strip=True).casefold()
                    == title.get_text(strip=True).casefold()
                ):
                    return "panel_equivalent"
    if provider == "iop":
        if (
            node.css.match(".article-abstract > p")
            and [
                a.get("data-ga-event") for a in node.select(".btn-multi-block a[href]")
            ]
            == ["view-abstract--bibtex", "view-abstract--ris"]
            and (
                node.get_text(" ", strip=True)
                == "Export citation and abstract BibTeX RIS"
            )
        ):
            return "publisher_controls"
        if node.css.match(
            ".hover-trigger > .epub-label > p#epub-description:has(> a[href]), "
            ".article-meta > p:has(> a#wd-jnl-art-reprint[href]:only-child), "
            ".article-content a[href] > h2#supplDataLink.collapse-blocked"
        ):
            return "publisher_controls"
        if node.css.match(
            ".article-meta > .wd-jnl-art-dates > ol > li:has(> span[itemprop]), "
            ".article-meta > .wd-jnl-art-peer-review > p:has(> a#wd-peer-method)"
        ):
            return "metadata"
        if node.css.match(".wd-jnl-art-license > .media-body > p"):
            attribution = "Any further distribution of this work must maintain attribution to the author(s) and the title of the work, journal citation and DOI."
            content = " ".join(node.get_text().split())
            if content == attribution and not node.find(True):
                return "publisher_license"
            license_link = node.select_one(":scope > a.webref[href]:only-child")
            if (
                license_link
                and (
                    license_url := re.fullmatch(
                        r"https?://creativecommons\.org/licenses/by/([34]\.0)/?",
                        str(license_link["href"]),
                    )
                )
                and re.fullmatch(
                    r"Original content from this work may be used under the terms of the Creative Commons Attribution "
                    + re.escape(license_url[1])
                    + r" licen[cs]e\.(?: "
                    + re.escape(attribution)
                    + ")?",
                    content,
                )
            ):
                return "publisher_license"
        if "wd-jnl-art-title" in node.get("class", ()):
            return "article_title"
        if classes & {
            "content-tools",
            "side-and-below",
            "overlay-set",
            "related-content-lists",
            "wd-pw-jobs",
        }:
            return "publisher_controls"
        if node.css.match(
            "#page-content .article-head > p.mb-0, #page-content .article-head > p.small"
        ):
            return "metadata"
        if node.css.match(
            ".article-references__title:has(button[aria-controls=references-wrapper])"
        ):
            return "bibliography"
        if "articleInfoContainer" in ids:
            return "metadata"
        if (
            node.name == "h2"
            and "reveal-container" in classes
            and classes & {"article-info__toolbar", "article-info__info"}
        ):
            return "panel_heading"
        if (
            "toolbar-mobile" in classes
            and "article-info__toolbar" in classes
            and _same_inline(node, root.select("#nav-dropdown-authors " + node.name))
        ):
            return "panel_equivalent"
    return "prose"
