"""Verify the image and navigation page accompanying a Frontiers XML article."""

import re
from collections import Counter
from dataclasses import replace
from pathlib import PurePosixPath
from xml.etree.ElementTree import Element

from bs4 import NavigableString, Tag

from paper_fetch.extraction.source_ledger import DocumentSources, Resource
from paper_fetch.models.objects import ObjectRegistry

from .fidelity import Checks
from .observations import Node, Observation

_TAGS = {"sub", "sup", "i", "b", "br", "thead", "tbody", "tfoot", "tr", "td", "th"}


def redirected_landing(xml: Element, url: str, original: str, landing: str) -> bool:
    """Bind a legacy resolver link to the journal and DOI of the XML response."""
    doi = xml.findtext("./front/article-meta/article-id[@pub-id-type='doi']")
    if not doi or not re.fullmatch(
        rf"https://www\.frontiersin\.org/journals/[^/?#]+/articles/{re.escape(doi)}/xml",
        url,
    ):
        return False
    return landing == url.removesuffix("/xml") + "/full" and original in {
        f"https://www.frontiersin.org/article/{doi}/full",
        f"https://www.frontiersin.org/articles/{doi}/full",
        f"http://journal.frontiersin.org/article/{doi}/full",
        f"http://journal.frontiersin.org/Article/{doi}/abstract",
    }


def _field(node) -> str:
    """Compare mirror text and styles, retaining the positions of empty math slots."""
    if isinstance(node, Element):
        # The article page leaves an empty span where the XML supplies MathML.
        # The XML audit checks that formula against the model independently.
        if node.tag == "inline-formula" and node.find(".//{*}math") is not None:
            return "\ufffc"
        tag = {"italic": "i", "bold": "b", "break": "br"}.get(node.tag, node.tag)
        value = " ".join((node.text or "").split()) + "".join(
            _field(c) + " ".join((c.tail or "").split()) for c in node
        )
    elif isinstance(node, Tag):
        if node.name == "span" and not node.attrs and not node.contents:
            return "\ufffc"
        tag = node.name
        value = "".join(_field(c) for c in node.contents)
    else:
        return " ".join(node.split()) if type(node) is NavigableString else ""
    if tag not in _TAGS:
        return value
    span = ""
    if tag in {"th", "td"}:
        span = f" {node.get('rowspan', '1')}x{node.get('colspan', '1')}"
    return f"<{tag}{span}>{value}</{tag}>"


def _origin(url: str) -> str:
    return re.sub(r"^https://www\.frontiersin\.org/api/ipx/[^/?#]+/", "", url)


def check_landing(
    checks: Checks,
    sources: DocumentSources,
    resource: Resource,
    registry: ObjectRegistry,
    nodes: dict[str, Node],
    observed: Observation,
) -> Observation:
    """Claim only verified renditions. Leave every other object for the native audit."""
    key = resource.resource_id
    page = sources.roots[key]
    xml = sources.roots["primary"]
    doi = xml.findtext("./front/article-meta/article-id[@pub-id-type='doi']")
    primary = sources.resources["primary"].url
    checks.check(
        "G1",
        bool(doi)
        and doi == registry.article_id
        and [m["content"] for m in page.select('meta[name="citation_doi"][content]')]
        == [doi]
        and (
            bool(sources.resolver_metadata.get("landing_page_url"))
            or [a["href"] for a in page.select('head link[rel="canonical"][href]')]
            == [resource.url]
        )
        and primary == resource.url.removesuffix("/full") + "/xml"
        and any(a["href"] == primary for a in page.select("a[href]")),
        "source_unclaimed",
        key,
        "article_id",
    )
    paths = {id(n): p for p, n in nodes.items()}
    claimed: Counter[tuple[str, str]] = Counter()
    matched: set[int] = set()

    def picture(figure: Tag, target: str, *, article: bool) -> tuple[str, ...] | None:
        pictures = figure.select(":scope > picture.FrontiersImage")
        if len(pictures) != 1:
            return None
        images = pictures[0].select("img[src]")
        variants = pictures[0].select("source[srcset]")
        if len(images) != 1 or not variants:
            return None
        image = images[0]
        if _origin(str(image["src"])) != target:
            return None
        if article and (
            len(variants) == 1
            or image["src"] != target
            or variants[-1]["srcset"] != target
        ):
            return None
        urls = [(paths[id(image)], image["src"])]
        for source in variants:
            candidates = [s.split() for s in source["srcset"].split(",")]
            if not all(c and _origin(c[0]) == target for c in candidates):
                return None
            if article and source is not variants[-1]:
                if [c[1:] for c in candidates] != [["1x"], ["2x"], ["3x"]]:
                    return None
                widths = [
                    int(m[1])
                    for candidate in candidates
                    if (m := re.search(r"/api/ipx/w=(\d+)&", candidate[0]))
                ]
                if len(widths) != 3 or widths != [widths[0] * n for n in (1, 2, 3)]:
                    return None
            urls.extend((paths[id(source)], c[0]) for c in candidates)
        claimed.update(urls)
        matched.add(id(figure))
        return tuple(n.get("media", "") for n in variants)

    # Journal covers and announcements are separate cards outside the paper.
    # Only their own picture can be a control, never an adjoining figure.
    for figure in page.select(
        "aside.ArticleDetailsV4__asideLeft article.CardJournal "
        "a.CardJournal__JournalLink--image[href] > .CardJournal__ImgWrapper > figure.CardJournal__Img, "
        "aside.ArticleDetailsV4__asideRight .AnnouncementCard > article.CardA > "
        ".CardA__wrapper > figure.CardA__img"
    ):
        image = figure.select_one("picture img[src]")
        if not image or figure.has_attr("id") or figure.get_text(strip=True):
            continue
        url = _origin(image["src"])
        if "CardJournal__Img" in figure["class"]:
            if figure.parent.parent["href"] != primary.partition("/articles/")[0]:
                continue
            if not url.startswith("https://d2csxpduxe849s.cloudfront.net/media/"):
                continue
        elif not url.startswith("https://brand.frontiersin.org/asset/"):
            continue
        picture(figure, url, article=False)
    for icon in page.select(
        "button.CrossmarkUpdates > img.CrossmarkUpdates__img"
        "[src='https://static2.frontiersin.org/static-resources/images/crossmark_color.webp']"
    ):
        claimed[paths[id(icon)], icon["src"]] += 1

    anchors = {o.source_anchor: o for o in registry.objects.values()}
    figures = list(xml.iter("fig"))
    panels = page.select(
        "main.ArticleDetailsV4__main .ArticleContent .ArticleFigure[id]"
    )
    outlines = page.select(
        "aside.ArticleDetailsV4__asideLeft .FiguresOutline__list > "
        "li.FiguresOutlineItem:has(> button.FiguresOutlineItem__image)"
    )
    checks.check(
        "G3",
        len(panels) == len(outlines) == len(figures),
        "object_missing",
        key,
        "figures",
    )
    for native, panel, outline in zip(figures, panels, outlines, strict=False):
        anchor = native.get("id")
        owner = anchors.get(anchor)
        label = _field(native.find("label"))
        link = outline.select_one(":scope > a.FiguresOutlineItem__link[href]")
        main = panel.select_one(
            ":scope > button.ArticleFigure__figureButton > figure.FrontiersImage"
        )
        thumb = outline.select_one(
            ":scope > button.FiguresOutlineItem__image > figure.FrontiersImage"
        )
        graphic = native.find("graphic")
        images = (
            [
                r.source_locator
                for r in owner.representations
                if r.role == "image" and r.selected
            ]
            if owner
            else []
        )
        location = key + paths[id(panel)]
        if not (
            owner
            and owner.kind == "figure"
            and anchor
            and main
            and thumb
            and link
            and graphic is not None
            and len(images) == 1
        ):
            checks.issue("G3", "object_missing", location, "figure")
            continue
        original = main.select_one("picture img[src]")
        url = str(original["src"]) if original else ""
        file = PurePosixPath(graphic.get("{http://www.w3.org/1999/xlink}href", ""))
        checks.check(
            "G4",
            panel["id"] == anchor
            and link["href"] == "#" + anchor
            and _field(panel.select_one(".ArticleFigure__title")) == label
            and _field(outline.select_one(".FiguresOutlineItem__title")) == label
            and _field(main.select_one("figcaption")) == _field(native.find("caption"))
            and bool(
                re.fullmatch(
                    r"https://www\.frontiersin\.org/files/Articles/\d+/xml-images/[^/?#]+\.webp",
                    url,
                )
            )
            and PurePosixPath(url).stem == file.stem
            and all(
                images[0].get(k) == url
                for k in ("url", "download_url", "original_url", "full_size_url")
            ),
            "object_binding_unresolved",
            location,
            owner.object_id,
        )
        display = picture(main, url, article=True)
        preview = picture(thumb, url, article=True)
        checks.check(
            "G3",
            bool(display) and display == preview,
            "representation_missing",
            location,
            owner.object_id,
        )

    # Only a physical table in the article panel can mirror an XML table.
    # Outline links alone can point to references or to caption-only supplements.
    tables = [t for t in xml.iter("table-wrap") if t.find("table") is not None]
    panels = page.select(
        "main.ArticleDetailsV4__main .ArticleContent .ArticleTable[id]"
    )
    checks.check("G3", len(tables) == len(panels), "table_part_missing", key, "tables")
    for native, panel in zip(tables, panels, strict=False):
        table = panel.select_one(":scope > .ArticleTable__content > table")
        owner = anchors.get(native.get("id"))
        if (
            table
            and owner
            and owner.kind == "table"
            and owner.parts
            and panel["id"] == owner.source_anchor
            and _field(panel.select_one(".ArticleTable__title"))
            == _field(native.find("label"))
            and _field(panel.select_one(".ArticleTable__description"))
            == _field(native.find("caption"))
            and _field(panel.select_one(".ArticleTable__foot"))
            == _field(native.find("table-wrap-foot"))
            and _field(table) == _field(native.find("table"))
        ):
            matched.add(id(table))
        else:
            checks.issue(
                "G4", "object_binding_unresolved", key + paths[id(panel)], "table"
            )

    for entry in sources.ledgers[key].entries:
        ref = entry.source
        if ref.role == "link":
            continue
        pair = (ref.node_path, entry.target)
        checks.check(
            "G1",
            ref.role == "media" and claimed[pair] > 0,
            "source_unclaimed",
            key + ref.node_path,
            ref.role,
        )
        claimed[pair] -= 1
    return replace(
        observed,
        objects=tuple(
            fact
            for fact in observed.objects
            if id(nodes[fact.source.node_path]) not in matched
        ),
    )
