"""Re-read each parent from the source. Never traverse via selected article roots."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterator, Mapping
from itertools import pairwise
from typing import Any
from urllib.parse import urldefrag, urljoin, urlsplit
from xml.etree.ElementTree import Element

from bs4 import BeautifulSoup, Tag

from paper_fetch.extraction.source_ledger import (
    DocumentSources,
    Resource,
    SourceLedger,
    SourceRef,
)

from .fidelity import Checks


def _digest(role: str, value: str) -> str:
    return role + ":" + hashlib.sha256(value.encode()).hexdigest()


def _inspect(root: Any, kind: str) -> Iterator[tuple[str, tuple[str, ...], Any]]:
    """Build paths independently. One item per immediate child, including mixed text."""
    pending = (
        [("", root)]
        if kind in {"json", "csv"} or getattr(root, "name", None) == "[document]"
        else [(f"/{root.tag.split('}')[-1] if kind == 'xml' else root.name}[1]", root)]
    )
    while pending:
        path, node = pending.pop()
        members: list[str] = []
        children = []
        if kind in {"json", "csv"}:
            if isinstance(node, (dict, list)):
                for k, value in (
                    node.items() if isinstance(node, dict) else enumerate(node)
                ):
                    key = str(k).replace("~", "~0").replace("/", "~1")
                    children.append((path + "/" + key, value))
                    members.append(key)
            else:
                members.append(_digest("value", json.dumps(node)))
        else:
            names: Counter[str] = Counter()
            if kind == "xml" and node.text:
                members.append(_digest("text", node.text))
            for c in node if kind == "xml" else node.contents:
                if isinstance(c, str):
                    members.append(_digest("text", c))
                    continue
                tag = c.tag.split("}")[-1] if kind == "xml" else c.name
                names[tag] += 1
                members.append(tag)
                children.append((f"{path}/{tag}[{names[tag]}]", c))
                if kind == "xml" and c.tail:
                    members.append(_digest("tail", c.tail))
        if path or kind in {"json", "csv"}:
            yield path, tuple(members), node
        pending.extend(reversed(children))


def source_elements(root: Tag | Element) -> Iterator[tuple[str, Tag | Element]]:
    """Read positions from the original tree without the production ledger."""
    for path, _, node in _inspect(root, "html" if isinstance(root, Tag) else "xml"):
        yield path, node


def source_selector(node: Tag) -> str:
    """Locate a raw author or heading independently of working-copy markers."""
    steps = []
    while True:
        if node.get("id"):
            steps.append("#" + node.css.escape(str(node["id"])))
            break
        parent = node.parent
        if parent is None or isinstance(parent, BeautifulSoup):
            steps.append(node.name)
            break
        index = 0
        for sibling in parent.children:
            if isinstance(sibling, Tag) and sibling.name == node.name:
                index += 1
            if sibling is node:
                break
        steps.append(f"{node.name}:nth-of-type({index})")
        node = parent
    return " > ".join(reversed(steps))


def _links(node: Any, kind: str, url: str) -> Iterator[tuple[str, str]]:
    if kind == "csv":
        return
    if kind == "json":
        if isinstance(node, str) and node.startswith(("https://", "http://", "/")):
            yield "api", urljoin(url, node)
        return
    tag = node.name if isinstance(node, Tag) else node.tag.split("}")[-1]
    if tag in {"style", "script", "link"}:
        return
    for key in (
        "href",
        "{http://www.w3.org/1999/xlink}href",
        "src",
        "data-src",
        "poster",
        "data",
        "srcset",
        "data-srcset",
        "data-supp-info-image",
        "xlink:href",
        "data-full-src",
        "data-original-image",
        "data-enlarged-image",
        "data-original",
        "data-full-size",
        "data-fullsize",
        "data-zoom-src",
        "data-zoom-image",
        "data-lg-src",
        "data-hi-res-src",
        "data-hires",
        "data-large-src",
        "data-image-full",
        "data-download-url",
        "data-image-src",
        "data-lazy-src",
    ):
        value = node.get(key)
        if (
            isinstance(value, str)
            and value.strip()
            and (key != "data" or tag == "object")
        ):
            if key.endswith("srcset"):
                for rendition in value.split(","):
                    if rendition.strip():
                        yield "media", urljoin(url, rendition.split()[0])
                continue
            try:
                path = urlsplit(value).path.lower()
            except ValueError:
                yield "invalid_url", value
                continue
            if key == "poster":
                role = "poster"
            elif (
                key.startswith("data-")
                and key not in {"data-src", "data-lazy-src", "data-image-src"}
            ) or tag in {
                "img",
                "object",
                "video",
                "source",
                "graphic",
                "inline-graphic",
                "media",
                "audio",
            }:
                role = "media"
            elif "/tables/" in path:
                role = "table_page"
            elif "/figures/" in path:
                role = "figure_page"
            elif tag in {"supplementary-material", "inline-supplementary-material"} or (
                node.get("download") is not None
                or re.search(r"\.(?:csv|tsv|mp4|zip|xlsx?|docx|pptx)$", path)
            ):
                role = "attachment"
            else:
                role = "link"
            yield role, urljoin(url, value)


def _subtree(node: Any, kind: str) -> Iterator[tuple]:
    """Structural equivalence is stronger than matching the immediate child tags."""
    for path, children, item in _inspect(node, kind):
        attributes: tuple = ()
        if kind not in {"json", "csv"}:
            attrs = item.attrs if isinstance(item, Tag) else item.attrib
            attributes = tuple(
                sorted((k, v) for k, v in attrs.items() if k not in {"class", "id"})
            )
        yield path, children, attributes


def _control_rule(node: Any, rule: str) -> str:
    """Independently classify a potential control, allowing nested paper content."""
    if isinstance(node, Tag):
        role = node.get("role")
        if role in {"navigation", "toolbar"}:
            rule = f"ui.{role}"
        elif node.name in {"nav", "style", "script", "link", "button", "meta"}:
            rule = f"ui.{node.name}"
        elif node.name == "table":
            tags = node.get("class", ())
            if node.find_parent(class_="day-matrix-wrapper") and node.find_parent(
                "date-input-polyfill"
            ):
                rule = "ui.date_picker"
            elif node.find_parent(class_="artmet-table") or (
                node.find_parent(class_="component-content-metrics")
                and "metrics-table" in tags
            ):
                rule = "ui.article_metrics"
            elif (
                "reference-tab" in tags
                and "box-content" in tags
                and node.find_parent(class_="box-tan-con")
                and not node.find(True)
                and not node.get_text(strip=True)
            ):
                rule = "ui.empty_reference_popup"
            else:
                rule = ""
        elif node.name in {
            "section",
            "aside",
            "article",
            "main",
            "figure",
        } or role in {"paragraph", "article"}:
            rule = ""
    return rule


def excluded_regions(resource: Resource) -> dict[str, str]:
    regions = {}
    for path, _, node in _inspect(resource.parse(), resource.kind):
        rule = _control_rule(node, regions.get(path.rpartition("/")[0], ""))
        if rule:
            regions[path] = rule
    return regions


def check_coverage(
    checks: Checks,
    resource: Resource,
    ledger: SourceLedger,
    *,
    root: Any = None,
    exclusions: Mapping[str, str] | None = None,
    mirrors: Mapping[str, str] | None = None,
    equivalents: Mapping[SourceRef, SourceRef] | None = None,
) -> None:
    if root is None:
        root = resource.parse()
    rid = resource.resource_id
    checks.check(
        "G1",
        (ledger.resource_id, ledger.sha256) == (rid, resource.sha256),
        "source_region_missing",
        rid,
        "ledger",
    )
    if resource.kind == "image":
        from paper_fetch.extraction.image_payloads import image_dimensions_from_bytes

        checks.check(
            "G1",
            root == resource.body
            and ledger.paths == ("/image[1]",)
            and not ledger.entries,
            "source_region_missing",
            rid,
            "ledger.paths",
        )
        checks.check(
            "G3",
            bool(image_dimensions_from_bytes(resource.body)),
            "media_evidence_missing",
            rid,
            "image",
        )
        return
    # Compare the retained input tree with the actual original bytes. The
    # production ledger records paths, never a second version of mixed text.
    originals = {
        path: children
        for path, children, _ in _inspect(resource.parse(), resource.kind)
    }
    mirrors = mirrors or {}
    needed = set(mirrors) | set(mirrors.values())
    candidates = {}
    paths = []
    entry_keys = []
    ui: dict[str, str] = {}
    for path, children, node in _inspect(root, resource.kind):
        if path in needed:
            candidates[path] = node
        paths.append(path)
        checks.check(
            "G1",
            originals.pop(path, None) == children,
            "source_region_missing",
            rid + path,
            "ledger.paths",
        )
        ui[path] = _control_rule(node, ui.get(path.rpartition("/")[0], ""))
        for i, (category, target) in enumerate(
            _links(node, resource.kind, resource.url)
        ):
            entry_keys.append((path, i, category, target))
    for path, rule in (exclusions or {}).items():
        checks.check(
            "G1",
            bool(rule and ui.get(path) == rule),
            "unresolved_region",
            rid + path,
            "exclusions",
        )
    for path, target in mirrors.items():
        checks.check(
            "G1",
            path in candidates
            and target in candidates
            and not ui[target]
            and target not in mirrors
            and (equivalents or {}).get(SourceRef(rid, path, "region"))
            == SourceRef(rid, target, "region")
            and tuple(_subtree(candidates[path], resource.kind))
            == tuple(_subtree(candidates[target], resource.kind)),
            "unresolved_region",
            rid + path,
        )
    checks.check(
        "G1",
        not originals and tuple(paths) == ledger.paths,
        "source_region_missing",
        rid,
        "ledger.paths",
    )
    actual = [
        (e.source.node_path, e.source.ordinal, e.source.role, e.target)
        for e in ledger.entries
        if e.source.resource_id == rid
    ]
    if actual != entry_keys:
        available = Counter(actual)
        for item in entry_keys:
            if available[item] > 0:
                available[item] -= 1
            else:
                checks.issue(
                    "G1", "source_entry_missing", rid + item[0], "ledger.entries"
                )
    checks.check(
        "G1",
        len(actual) == len(ledger.entries) and actual == entry_keys,
        "source_entry_missing",
        rid,
        "ledger.entries",
    )


def check_resources(
    checks: Checks,
    sources: DocumentSources,
) -> dict[SourceRef, Resource]:
    """Follow actual request edges, in capture order, including all shared controls."""
    resources = sources.resources
    checks.check(
        "G1",
        list(resources)[:1] == ["primary"]
        and list(resources) == list(sources.ledgers) == list(sources.roots),
        "source_region_missing",
        "primary",
        "sources.ledgers",
    )
    targets: dict[SourceRef, tuple[str, ...]] = {
        entry.source: (entry.target,)
        for ledger in sources.ledgers.values()
        for entry in ledger.entries
    }
    # A nested index is an attachment control, not the ordinary in-text link
    # that might be present at the same DOM coordinate.
    targets.update(
        (entry.source, entry.targets)
        for entries in sources.attachments.values()
        for entry in entries
        if entry.source.role == "index"
    )
    for ref, address in sources.requests.items():
        targets[ref] = (address,)
        if not ref.node_path.startswith("@request/"):
            origin = sources.ledgers.get(ref.resource_id)
            checks.check(
                "G1",
                bool(origin and ref.node_path in origin.paths),
                "source_entry_missing",
                ref.resource_id + ref.node_path,
                "ledger.paths",
            )
    reached: set[str] = set()
    received: dict[SourceRef, Resource] = {}
    for key, res in resources.items():
        ledger = sources.ledgers.get(key)
        if ledger is None or key not in sources.roots or key != res.resource_id:
            checks.issue("G1", "source_region_missing", key, "sources.ledgers")
            continue
        check_coverage(checks, res, ledger, root=sources.roots[key])
        if res.parent is None:
            checks.check(
                "G1",
                key == "primary" and not res.aliases,
                "source_entry_missing",
                key,
                "resource.parent",
            )
        else:
            for ref in (res.parent, *res.aliases):
                requested = urldefrag(res.request_url or res.url).url
                valid = (
                    ref.resource_id in reached
                    and ref not in received
                    and bool(requested and res.body)
                    and any(
                        urldefrag(url).url == requested for url in targets.get(ref, ())
                    )
                )
                checks.check(
                    "G1",
                    valid,
                    "source_entry_missing",
                    ref.resource_id + ref.node_path,
                    key,
                )
                if valid:
                    received[ref] = res
        reached.add(key)
    for ref in sources.requests:
        checks.check(
            "G1",
            ref in received,
            "source_entry_missing",
            ref.resource_id + ref.node_path,
            "sources.resources",
        )
    return received


def check_entry_owners(
    checks: Checks,
    sources: DocumentSources,
    resource: Resource,
    nodes: Mapping[str, Any],
    article,
    received: Mapping[SourceRef, Resource],
) -> dict[SourceRef, SourceRef]:
    """Check visible controls and identify companion tables matching the primary XML."""
    from paper_fetch.models.segments import (
        CodeBlock,
        Link,
        MathInline,
        ObjectEmbed,
        Text,
        walk_content,
    )

    from .html_facts import html_owner
    from .inline_fidelity import source_events

    registry = article.object_registry
    key = resource.resource_id
    ledger = sources.ledgers[key]
    owned = {
        origin.source.node_path
        for obj in registry.objects.values()
        for origin in obj.origins
        if origin.source.resource_id == key
    }
    images: dict[str, set[str]] = {}
    for obj in registry.objects.values():
        for rep in obj.representations:
            source = rep.source_locator.get("source")
            if isinstance(source, dict) and source.get("resource_id") == key:
                owned.add(source.get("node_path"))
            if rep.role == "image":
                for name in ("url", "preview_url", "full_size_url"):
                    if url := rep.source_locator.get(name):
                        images.setdefault(url, set()).add(obj.source_anchor)
                        if registry.provider == "innovation":
                            images[url].update(
                                "#" + ref for ref in obj.reference_targets
                            )
    owned.update(
        control.source.node_path for control in sources.attachments.get(key, ())
    )
    # A bibliography link can itself end in a viewer path such as /FIGURES/2.
    # Require its actual rendered destination and exact source control.
    links = {
        item.source.node_path: urljoin(resource.url, item.destination)
        for reference in article.references
        for item in walk_content(reference.segments)
        if isinstance(item, Link) and item.source.resource_id == key
    }
    program_controls = set()
    for section in article.sections:
        for item in walk_content((*section.rich_heading, *section.segments)):
            if item.source.resource_id != key:
                continue
            if isinstance(item, (MathInline, ObjectEmbed)):
                owned.add(item.source.node_path)
            elif isinstance(item, CodeBlock) and registry.provider == "arxiv":
                from .latexml import program_control

                if control := program_control(nodes.get(item.source.node_path), item):
                    program_controls.add(id(control))
            elif isinstance(item, Link):
                links[item.source.node_path] = urljoin(resource.url, item.destination)
            elif isinstance(item, Text) and registry.provider == "iop":
                node = nodes.get(item.source.node_path)
                if (
                    isinstance(node, Tag)
                    and node.name == "img"
                    and list(source_events(node.parent, resource.url))
                    == [("text", item.value)]
                ):
                    owned.add(item.source.node_path)
    controls: dict[str, str] = {}
    for path, node in nodes.items():
        controls[path] = _control_rule(node, controls.get(path.rpartition("/")[0], ""))
    registered = {id(nodes[p]) for p in owned if p in nodes}
    registered.update(program_controls)
    if registry.provider == "arxiv" and key == "subresources/arxiv-abstract.html":
        from .latexml import catalogue_icons, verified_abstract

        page = verified_abstract(sources)
        if page is not None:
            registered.update(catalogue_icons(page, article))
    if registry.provider == "arxiv" and key == "primary":
        from .latexml import title_icon

        if icon := title_icon(sources, article):
            registered.add(id(icon))
    mirrors = {}
    if registry.provider == "copernicus" and key == "subresources/landing.html":
        covered, copies = _copernicus_landing(checks, sources, resource, registry)
        registered.update(covered)
        mirrors = {
            SourceRef(key, path, "table"): copies[id(node)]
            for path, node in nodes.items()
            if id(node) in copies
        }
    if registry.provider == "cambridge" and key == "primary":
        from .cambridge import check_gallery

        registered.update(check_gallery(checks, sources.roots[key], key, registered))
    if registry.provider == "mdpi" and key == "primary":
        from .mdpi_facts import panel_copies

        registered.update(
            panel_copies(sources.roots[key], nodes, registry, resource.url)
        )
    if registry.provider == "pnas" and key == "primary":
        registered.update(_pnas_players(sources.roots[key], registered))
    if registry.provider == "ams" and key == "primary":
        page = sources.roots[key]
        registered.update(_ams_gallery(page, nodes, registry, resource))
        licenses = set(article.metadata.license_urls)
        license_link = "a[href^='https://creativecommons.org/licenses/']"
        page_license = any(
            link["href"] in licenses
            for link in page.select(license_link + "[rel~=license]")
        )
        for note in page.select(".contributor-note contributor-notes > div > p"):
            for icon in note.select(
                ":scope > img[alt=''], :scope > " + license_link + " > img[alt='']"
            ):
                linked = (
                    page_license
                    if icon.parent is note
                    else icon.parent["href"] in licenses
                )
                if (
                    linked
                    and not any(icon.get(k) for k in ("title", "srcset", "data-src"))
                    and re.fullmatch(
                        r"/view/journals/[^/?#]+/\d+/\d+/full-creativecommons\.gif",
                        str(icon.get("src")),
                    )
                ):
                    registered.add(id(icon))
    if (
        registry.provider == "tandf"
        and resource.parent
        and key.startswith("subresources/figure-")
        and (
            caption := sources.roots[key].select_one(
                "caption > p.captionText:has(math)"
            )
        )
    ):
        # The popup repeats the article caption, including its formula
        # controls. Require the same owner and the whole original subtree.
        parent = resource.parent
        control = dict(source_elements(sources.roots[parent.resource_id])).get(
            parent.node_path
        )
        if (
            isinstance(control, Tag)
            and control.css.match(
                '.figureView > a[data-popup-event-type="fig"][data-id]'
            )
            and key == f"subresources/figure-{control['data-id']}.html"
            and caption
            == control.parent.select_one(":scope > .short-legend > p.captionText")
        ):
            for native in caption.select(
                ".NLM_disp-formula-image + .NLM_disp-formula:has(math)"
            ):
                for wrapper in (native.find_previous_sibling(), native):
                    registered.update(
                        id(img)
                        for img in wrapper.select(
                            ':scope > img[src="//:0"][data-formula-source]'
                        )
                    )
    if registry.provider == "tandf" and key == "primary":
        expected: dict[str, list[str]] = {}
        bitmaps = {}
        for position, native in nodes.items():
            if not isinstance(native, Tag) or not (bitmap := tandf_bitmap(native)):
                continue
            expected.setdefault(position.rsplit("/", 1)[0], []).append(position)
            bitmaps[position] = urljoin(resource.url, bitmap)
        if bitmaps:
            from .formula_fidelity import formula_occurrences

            actual: dict[str, list[str]] = {}
            for item, _ in formula_occurrences(article):
                position = item.source.node_path
                if item.source.resource_id != key or position not in bitmaps:
                    continue
                actual.setdefault(position.rsplit("/", 1)[0], []).append(position)
                formula = (
                    registry.objects.get(item.object_id)
                    if isinstance(item, ObjectEmbed)
                    else None
                )
                matched = (
                    formula is not None
                    and formula.kind == "formula"
                    and [o.source for o in formula.origins if o.role == "image"]
                    == [item.source]
                    and [
                        rep.source_locator.get("url")
                        for rep in formula.representations
                        if rep.role == "image" and rep.selected
                    ]
                    == [bitmaps[position]]
                )
                checks.check(
                    "G4",
                    matched,
                    "object_binding_unresolved",
                    key + position,
                    "formula.image",
                )
                if matched:
                    registered.add(id(nodes[position].find_previous_sibling().img))
            for parent, order in expected.items():
                checks.check(
                    "G4",
                    actual.get(parent) == order,
                    "inline_semantics_lost",
                    key + parent,
                    "formula.image",
                )
    for entry in ledger.entries:
        ref = entry.source
        if ref.role == "link" or ref in received:
            continue
        path = ref.node_path
        node = nodes.get(path)
        if node is None:
            continue  # Missing regions and entries are reported by check_coverage.
        if id(node) in registered or controls.get(path):
            continue
        if (
            registry.provider == "pnas"
            and isinstance(node, Tag)
            and node.name == "video"
        ):
            checks.issue("G1", "source_unclaimed", key + ref.node_path, ref.role)
            continue
        while path and path not in owned:
            path = path.rpartition("/")[0]
        if path:
            continue  # Check the bound object's own representations in G3/G4.
        if links.get(ref.node_path) == entry.target and node.get("download") is None:
            continue
        if isinstance(node, Tag):
            if _publisher_control(node, registry.provider) or _alternate_control(
                node, registry.provider, images, registered, resource
            ):
                continue
            owner = html_owner(node, registry.provider, Counter(), resource.url)
            if owner in {
                "outside_article",
                "publisher_controls",
                "publisher_license",
                "publisher_disclaimer",
                "panel_equivalent",
                "citing_articles",
            }:
                continue
        checks.issue("G1", "source_unclaimed", key + ref.node_path, ref.role)
    return mirrors


def copernicus_panel_labels(xml: Element, page: Tag) -> dict[str, str]:
    """Index printed numbers from the companion resource, apart from XML order."""
    doi = xml.findtext("./front/article-meta/article-id[@pub-id-type='doi']")
    cited = {
        str(tag["content"]).removeprefix("https://doi.org/")
        for tag in page.select("meta[name=citation_doi][content]")
    }
    if not doi or cited != {doi}:
        return {}
    labels = {}
    for title in page.select("div[id] > div.caption > p > .caption-number"):
        panel = title.parent.parent.parent
        key = str(panel["id"])
        owners = [x for x in xml.iter() if x.get("id") == key]
        if len(owners) != 1 or len(page.find_all(id=key)) != 1:
            continue
        obj = owners[0]
        if (
            obj.tag in ("fig", "table-wrap")
            and obj.tag in panel.get("class", ())
            and obj.find("label") is None
        ):
            labels[key] = "" if key in labels else " ".join(title.get_text().split())
    return labels


def _copernicus_appendix_table(
    xml: Element, page: Tag, panel: Tag, url: str
) -> tuple[Tag, SourceRef] | None:
    """Match the unnumbered appendix grid to its one native CALS definition."""
    anchor = panel["id"]
    owner = panel.find_parent("div", class_="app")
    if not owner or not anchor or len(page.find_all(id=anchor)) != 1:
        return None
    headings = owner.select(".h1[id]")
    tables = panel.select(":scope > table:only-child")
    if (
        len(headings) != 1
        or len(tables) != 1
        or len(page.find_all(id=headings[0]["id"])) != 1
    ):
        return None
    apps = [
        app
        for app in xml.findall("back/app-group/app")
        if app.get("id") == headings[0]["id"]
    ]
    matches = [(path, n) for path, n in source_elements(xml) if n.get("id") == anchor]
    if len(apps) != 1 or len(matches) != 1:
        return None
    path, wrap = matches[0]
    if wrap not in apps[0].findall("p/table-wrap[@position='anchor']"):
        return None
    cals = "{http://docs.oasis-open.org/ns/oasis-exchange/table}"
    groups = wrap.findall(f"{cals}table/{cals}tgroup")
    table = tables[0]
    if (
        len(groups) != 1
        or wrap.find("label") is not None
        or groups[0].find(cals + "thead") is not None
        or table.select_one("th, thead, tfoot, caption, [rowspan], [colspan]")
    ):
        return None
    rows = groups[0].findall(f"{cals}tbody/{cals}row")
    copies = table.select(":scope > tbody > tr")
    if not rows or len(rows) != len(copies):
        return None
    for row, copy in zip(rows, copies, strict=True):
        cells = copy.find_all("td", recursive=False)
        if len(row) != len(cells) or str(len(row)) != groups[0].get("cols"):
            return None
        for i, (entry, cell) in enumerate(zip(row, cells, strict=True), 1):
            if entry.tag != cals + "entry" or entry.attrib != {"colname": f"col{i}"}:
                return None
            native = " ".join((entry.text or "").split())
            if len(entry):
                if not _copernicus_table_citation(xml, entry, cell, url):
                    return None
            elif cell.find(True) or native != " ".join(cell.get_text().split()):
                return None
    return table, SourceRef("primary", path, "table")


def _copernicus_table_citation(
    xml: Element, entry: Element, cell: Tag, url: str
) -> bool:
    """The page prints the author and year as two links for one empty xref."""
    from .inline_fidelity import _citation_label

    if len(entry) != 1 or entry[0].tag != "xref" or entry[0].get("ref-type") != "bibr":
        return False
    ref = entry[0]
    key = ref.get("rid")
    citations = cell.select(":scope > span.cit")
    refs = [r for r in xml.findall("back/ref-list/ref") if r.get("id") == key]
    if not key or len(citations) != 1 or len(refs) != 1 or len(ref) or ref.text:
        return False
    citation = citations[0]
    links = citation.find_all("a", recursive=False)
    label = citation.get_text()
    return (
        len(links) == 2
        and cell.find_all(True) == [citation, *links]
        and all(a.get("href") == url + "#" + key for a in links)
        and _citation_label(refs[0].findtext("label", ""), label)
        and cell.get_text().split()
        == ((entry.text or "") + label + (ref.tail or "")).split()
    )


def _continued_tables(xml: Element, page: Tag) -> set[str]:
    """The split panel carries the first wrap's caption ID and the last wrap's foot ID."""
    continued = set()
    for panel in page.select("div.table-wrap.splitted[id]"):
        caption = panel.select_one(":scope > .caption > p[id]")
        foot = panel.select_one(":scope > .table-wrap-foot > p[id]")
        if not caption or not foot:
            continue
        for section in xml.iter("sec"):
            for first, last in pairwise(
                c for c in section if c.tag != "{urn:paper-fetch:xml}instruction"
            ):
                if (
                    first.tag != "table-wrap"
                    or last.tag != "table-wrap"
                    or first.get("id") != panel["id"]
                    or not last.get("id")
                    or last.find("label") is not None
                    or last.findtext("caption/p", "").strip() != "Continued."
                    or first.find("caption/p") is None
                    or first.find("caption/p").get("id") != caption["id"]
                    or last.find("table-wrap-foot/p") is None
                    or last.find("table-wrap-foot/p").get("id") != foot["id"]
                ):
                    continue
                headers = [
                    [
                        " ".join("".join(cell.itertext()).split())
                        for cell in wrap.findall(".//{*}thead/{*}row/{*}entry")
                    ]
                    for wrap in (first, last)
                ]
                if headers[0] and headers[0] == headers[1]:
                    continued.add(last.attrib["id"])
    return continued


def _copernicus_landing(
    checks: Checks, sources: DocumentSources, resource: Resource, registry
) -> tuple[set[int], dict[int, SourceRef]]:
    """Account for the article page's renditions of the primary XML objects."""
    key = resource.resource_id
    page = sources.roots[key]
    if sources.resources["primary"].kind != "xml" or not page.select_one("div.article"):
        return set(), {}
    xml = sources.roots["primary"]
    doi = xml.findtext("./front/article-meta/article-id[@pub-id-type='doi']")
    meta = page.select_one('meta[name="citation_doi"][content]')
    same_article = bool(
        meta
        and str(meta["content"]).strip().removeprefix("https://doi.org/")
        == doi
        == registry.article_id
        and any(
            a["href"] == sources.resources["primary"].url
            for a in page.select("a[href]")
        )
    )
    checks.check("G1", same_article, "source_unclaimed", key, "article_id")
    if not same_article:
        return set(), {}
    paper = sources.resources["primary"].url.removesuffix(".xml")
    covered = {
        id(icon)
        for icon in page.select(
            'a.licence-icon-svg[href^="https://creativecommons.org/"] > img[src$="/licenceSVG_16.svg"], '
            'a.ror-authors-logo[href^="https://ror.org/"] > img[alt="ROR"]'
        )
    }
    for icon in page.select("a.share-one-line[href] > img[alt][src]"):
        host = urlsplit(icon.parent["href"]).hostname or ""
        if (
            urlsplit(icon["src"]).path
            == "/" + host.removeprefix("www.").split(".")[0] + ".png"
        ):
            covered.add(id(icon))
    for image in page.select("div.article > a.article-avatar > img"):
        if image.get("src") == paper + "-avatar-thumb150.png":
            covered.add(id(image))
    for obj in registry.objects.values():
        if obj.kind != "attachment" or obj.label not in {"pdf", "zip"}:
            continue
        if any(
            rep.role == "attachment_file"
            and rep.source_locator.get("url") == f"https://doi.org/{doi}-supplement"
            for rep in obj.representations
        ):
            covered.update(
                id(a)
                for a in page.select(
                    ".widget ul.additional_info a.triangle, "
                    "#main-navigation a.scrollto, ul.toc-styling a.scrollto"
                )
                if a.get("href") == f"{paper}-supplement.{obj.label}"
            )

    # The landing page collapses continued table wraps under a single
    # .splitted panel. Each individual XML wrap must still be registered.
    printed = copernicus_panel_labels(xml, page)
    native = [
        (
            "figure" if n.tag == "fig" else "table",
            n.get("id", ""),
            " ".join(n.findtext("label", "").split()) or printed.get(n.get("id", "")),
        )
        for n in xml.iter()
        if n.tag in {"fig", "table-wrap"}
    ]
    actual = [
        (o.kind, o.source_anchor, o.label)
        for o in registry.objects.values()
        if o.kind in {"figure", "table"}
    ]
    checks.check("G1", actual == native, "source_unclaimed", key, "xml_objects")
    split = {
        n.get_text(" ", strip=True).replace("\xa0", " ")
        for n in page.select("div.table-wrap.splitted .caption-number")
    }
    continued = _continued_tables(xml, page)
    expected = []
    for kind, anchor, label in native:
        if kind == "table" and label is None and anchor in continued:
            continue
        if kind == "table" and label in split and expected and expected[-1][2] == label:
            continue
        expected.append((kind, anchor.removeprefix("Ch1."), label))
    panels = []
    copies = {}
    for panel in page.select("div.fig[id], div.table-wrap[id]"):
        kind = "figure" if "fig" in panel["class"] else "table"
        if kind == "table" and "tabular" in panel["class"]:
            mirror = _copernicus_appendix_table(xml, page, panel, resource.url)
            if mirror:
                table, original = mirror
                copies[id(table)] = original
                panels.append((kind, panel["id"], None))
            continue
        images = panel.select(f":scope > a.{kind}-link[href] > img[src]")
        caption = panel.select_one(".caption-number")
        if len(images) != 1 or not caption:
            continue
        image = images[0]
        label = " ".join(caption.get_text().split())
        number = label.rsplit(" ", 1)[-1].zfill(2)
        stem = f"{paper}-{kind[0]}{number}"
        versions = {image.get("data-webversion"), image.get("data-printversion")}
        if (
            str(image["src"]).rpartition("-thumb.")[0] != stem
            or image.parent["href"] not in versions
            or not str(image.parent["href"]).startswith((stem + ".", stem + "-web."))
        ):
            continue
        panels.append((kind, panel["id"].removeprefix("Ch1."), label))
        covered.add(id(image))
        for link in panel.select("p.downloads > a.table-download[href]"):
            if link["href"] == image.get("data-csvversion") == stem + ".xlsx":
                covered.add(id(link))
    checks.check("G1", panels == expected, "source_unclaimed", key, "landing_objects")
    return covered, copies


def _pnas_players(page: Tag, registered: set[int]) -> set[int]:
    """Bind the article and side-panel players to a registered movie control."""
    covered: set[int] = set()
    for original in page.select("article figure[id] .video-player[id] video[src]"):
        figure = original.find_parent("figure", id=True)
        key = str(figure["id"])
        caption = figure.find("figcaption")
        text = caption.get_text(" ", strip=True) if caption else ""
        player = original.find_parent(class_="video-player")["id"]
        for panel in page.select(".core-supplementary-material"):
            link = panel.select_one("a[download][aria-describedby][href]")
            if not link or id(link) not in registered:
                continue
            description = panel.find(id=link["aria-describedby"])
            widget = panel.find(class_="video-player", id=player)
            clip = widget.find("video") if widget else None
            if (
                not clip
                or not text
                or not description
                or not description.get_text(" ", strip=True).endswith(text)
                or key
                not in urlsplit(str(link["href"])).path.rsplit("/", 1)[-1].split(".")
            ):
                continue
            covered.update((id(original), id(clip)))
            mirror = page.find(id="collateral-" + key)
            if not mirror or not mirror.find_parent(id="core-collateral-media"):
                continue
            title = mirror.find(class_="figcaption")
            copy = mirror.find("video", recursive=False)
            if (
                title
                and title.get_text(" ", strip=True) == text
                and copy
                and copy.get("src") == original["src"]
            ):
                covered.add(id(copy))
    return covered


def _ams_placeholder(image: Tag) -> bool:
    return not any(
        image.get(k) for k in ("alt", "title", "srcset", "data-src", "data-image-src")
    ) and bool(
        re.fullmatch(r"/skin/[^/?#]+/img/Blank\.(?:svg|png)", str(image.get("src")))
    )


def _ams_gallery(page: Tag, nodes, registry, resource: Resource) -> set[int]:
    """Verify each native thumbnail and the two ordered sliders against the body."""

    def selected_image(obj):
        images = [
            r.source_locator
            for r in obj.representations
            if r.role == "image" and r.selected
        ]
        return images[0] if len(images) == 1 else None

    owners = {}
    for obj in registry.objects.values():
        if obj.kind != "figure":
            continue
        for origin in obj.origins:
            if (
                origin.role != "definition"
                or origin.source.resource_id != resource.resource_id
            ):
                continue
            figure = nodes.get(origin.source.node_path)
            if not figure or not figure.css.match("#articleBody .figure[id] > figure"):
                continue
            label = figure.find("figcaption")
            if not label:
                continue
            if rep := selected_image(obj):
                media = [(rep.get("full_size_url"), rep.get("preview_url"))]
            else:
                images = figure.select(".figure-image-wrapper > .image-wrapper > img")
                panels = [
                    child
                    for child in registry.objects.values()
                    if child.kind == "figure_panel"
                    and child.parent_role == "panel"
                    and child.parent_object_id == obj.object_id
                ]
                if (
                    len(images) < 2
                    or len(images) != len(panels)
                    or obj.label != " ".join(label.get_text().split())
                ):
                    continue
                media = []
                for image, child in zip(images, panels, strict=True):
                    copy = image.parent.select_one(
                        "pf-box.figure-popover img[data-image-src]"
                    )
                    if not copy or not (rep := selected_image(child)):
                        break
                    preview = urljoin(
                        resource.url,
                        str(image.get("data-image-src") or image.get("src")),
                    )
                    full = urljoin(resource.url, str(copy["data-image-src"]))
                    if not any(
                        source.role == "image"
                        and source.source.resource_id == resource.resource_id
                        and nodes.get(source.source.node_path) is image
                        for source in child.origins
                    ) or (
                        rep.get("url"),
                        rep.get("full_size_url"),
                        rep.get("preview_url"),
                    ) != (
                        full,
                        full,
                        preview,
                    ):
                        break
                    media.append((full, preview))
                if len(media) != len(images):
                    continue
            owners[figure.parent["id"]] = label.get_text(strip=True), media

    covered = set()
    pairs = set()
    for panel in page.select(".content-figures-figure[id] > figure"):
        owner = owners.get(panel.parent["id"].removesuffix("-thumb"))
        label = panel.find("figcaption")
        link = panel.select_one("a.gallery-link[href]")
        if not owner or not label or not link or label.get_text(strip=True) != owner[0]:
            continue
        full = urljoin(resource.url, str(link["href"]))
        media = owner[1]
        if full != media[-1][0]:
            continue
        thumbnails = panel.select(".figure-link > img.lazy-load")
        if len(media) > 1:
            # A shared thumbnail entry links to the last of its ordered panels.
            sources = [
                urljoin(resource.url, str(n.get("data-image-src") or n.get("src")))
                for n in thumbnails
            ]
            if sources == [preview for _, preview in media]:
                pairs.update((owner[0], *item) for item in media)
                covered.update(id(image) for image in thumbnails)
            continue
        preview = media[0][1]
        pairs.add((owner[0], full, preview))
        for image in thumbnails:
            src = image.get("data-image-src") or image.get("src")
            if _ams_placeholder(image) or urljoin(resource.url, str(src)) in {
                full,
                preview,
            }:
                covered.add(id(image))
    for gallery in page.select(".gallery-overlay"):
        slides = gallery.select(".full-slider-splide .figure.splide__slide")
        images = gallery.select(".thumb-slider-splide .splide__slide > img[src]")
        if len(slides) != len(images):
            continue
        for slide, image in zip(slides, images, strict=True):
            link = slide.select_one(".actions a.ico-image-file[href]")
            label = slide.find("b")
            if (
                label
                and link
                and (
                    label.get_text(strip=True),
                    urljoin(resource.url, str(link["href"])),
                    urljoin(resource.url, str(image["src"])),
                )
                in pairs
            ):
                covered.add(id(image))
    return covered


def tandf_bitmap(native: Tag) -> str:
    """The two //:0 controls precede a CHTML display, not a source formula."""
    if (
        "NLM_disp-formula" not in native.get("class", ())
        or not (alternate := native.find_previous_sibling())
        or "NLM_disp-formula-image" not in alternate.get("class", ())
        or [n.name for n in native.find_all(recursive=False)]
        != ["img", "mjx-container"]
        or not native.select_one(":scope > mjx-container.MathJax[jax=CHTML] > mjx-math")
        or native.find(["math", "script", "tex-math"])
        or alternate.get_text(strip=True)
        or any(t.strip() for t in native.find_all(string=True, recursive=False))
    ):
        return ""
    picture = alternate.select_one(
        ':scope > img.mml-formula[src="//:0"][data-formula-source]:only-child'
    )
    placeholder = native.select_one(':scope > img[src="//:0"][data-formula-source]')
    if not picture or not placeholder:
        return ""
    try:
        graphic = json.loads(str(picture["data-formula-source"]))
        display = json.loads(str(placeholder["data-formula-source"]))
    except ValueError:
        return ""
    if (
        display == {"type": "mathjax"}
        and isinstance(graphic, dict)
        and graphic.get("type") == "image"
    ):
        path = graphic.get("src")
        if isinstance(path, str) and path.startswith("/cms/asset/"):
            return path
    return ""


def _alternate_control(
    node: Tag,
    provider: str,
    images: Mapping[str, set[str]],
    registered: set[int],
    resource: Resource,
) -> bool:
    """Match mirrors to real source coordinates or to the exact published media."""
    if node.name == "source" and (picture := node.find_parent("picture")):
        return id(picture.find("img")) in registered
    if node.name != "img":
        return False
    if provider == "ams":
        if node.find_parent(class_="gallery-overlay"):
            return False
        if node.css.match(
            ".popover-body .display-table .image-wrapper > img.lazy-load"
        ):
            if _ams_placeholder(node):
                return True
        elif not node.css.match(".thumb-slider-splide .splide__slide > img"):
            return False
        return (
            urljoin(resource.url, str(node.get("data-image-src") or node.get("src")))
            in images
        )
    if provider == "innovation" and node.css.match(
        ".article-right-pic .article-imgs .atlas a > img, #miniImgs-wrapper #miniImgs li > a > img"
    ):
        preview = urljoin(resource.url, str(node.get("src")))
        if preview in images:
            return True
        if not preview.endswith("_online.jpg"):
            return False
        # The sidebar tile repeats the gallery's first preview. Only the
        # corresponding gallery control identifies its original figure.
        if node.find_parent(class_="atlas"):
            body = node.find_parent("body")
            node = (
                body.select_one("#miniImgs-wrapper #miniImgs li > a > img")
                if body
                else None
            )
            if not node or urljoin(resource.url, str(node.get("src"))) != preview:
                return False
        control = node.parent
        match = re.fullmatch(
            r"downloadImg\('([^']+)','[^']+'\)", str(control.parent.get("data-img"))
        )
        return bool(
            match
            and urljoin(resource.url, str(control.get("href"))) == preview
            and "#" + match[1]
            in images.get(preview.removesuffix("_online.jpg") + ".jpg", ())
        )
    if provider == "mdpi":
        anchors = images.get(
            urljoin(resource.url, str(node.get("data-original"))), set()
        )
        if node.css.match("section .html-fig-wrap .html-figpopup-link > img"):
            target = str(node.parent.get("href", "")).removeprefix("#fig_body_display_")
            return (
                "#" + target in anchors
                and node.find_parent(class_="html-fig-wrap").get("id")
                == "media_" + target
            )
        if node.css.match(".html-img > img, .html-img > a.html-img-zoom[href] > img"):
            viewer = node.find_parent(class_="html-fig_show")
            if not viewer or "mfp-hide" not in viewer.get("class", ()):
                return False
            prefix, marker, target = str(viewer.get("id", "")).partition(
                "fig_body_display_"
            )
            if prefix or not marker or "#" + target not in anchors:
                return False
            if node.parent.name == "a":
                # The old browser DOM wraps a published image in a zoom link.
                # Its destination must independently agree with the rendition.
                return urljoin(resource.url, str(node.parent["href"])) == urljoin(
                    resource.url, str(node.get("data-original"))
                )
            return True
    if provider == "tandf":
        if resource.parent:
            return urljoin(resource.url, str(node.get("src"))) in images
        if node.get("src") == "//:0" and node.has_attr("data-formula-source"):
            native = node.parent
            if "NLM_disp-formula-image" in native.get("class", ()):
                native = native.find_next_sibling()
            return bool(
                native
                and "NLM_disp-formula" in native.get("class", ())
                and native.find("math")
                and (id(native) in registered or native.find_parent(class_="hidden"))
            )
    return False


def wiley_manuscript_badge(node: Tag) -> bool:
    """The CHORUS logo is a sibling of the manuscript link, not its label."""
    if (
        node.name != "img"
        or "manuscript-img" not in node.get("class", ())
        or any(
            k in node.attrs for k in ("alt", "title", "aria-label", "aria-labelledby")
        )
        or not re.fullmatch(
            r"/products/pericles/releasedAssets/images/chorus-badge-[a-f0-9]+\.svg",
            str(node.get("src", "")),
        )
        or not node.parent.css.match(
            "#pane-pcw-details > .info-tab-wrapper > section.details > "
            "ul.cross-mark > li > div.manuscript"
        )
    ):
        return False
    link = node.find_next_sibling()
    doi = node.find_previous("meta", attrs={"name": "citation_doi"})
    return bool(
        doi
        and doi.get("content")
        and link
        and link.name == "a"
        and link.get_text(strip=True)
        and link.get("href") == "/doi/am-pdf/" + doi["content"]
    )


def _publisher_control(node: Tag, provider: str) -> bool:
    """Exclude only identified platform controls without an intervening paper owner."""
    if provider == "wiley" and wiley_manuscript_badge(node):
        return True
    for parent in node.parents:
        if parent.name in {"article", "table", "section", "figure", "aside", "main"}:
            break
        if parent.name in {"nav", "noscript", "button", "head"}:
            return True
        if parent.name in {"header", "footer"} and not parent.find_parent(
            ["article", "section", "figure", "aside", "main"]
        ):
            return True
    if provider == "acs" and node.css.match(
        "body > img[width='1'][height='1'][border='0'][alt=''][src]"
    ):
        source = urlsplit(node["src"])
        return source[:2] == ("https", "ipv4.d.adroll.com") and bool(
            re.fullmatch(r"/seg4/[a-zA-Z0-9]+/[a-zA-Z0-9]+", source.path)
        )
    if provider == "arxiv":
        from .observations import arxiv_resource_table

        if node.css.match(
            "body > .ds-announcement[role=region][data-banner-name] > "
            'img.ds-announcement-glyph[aria-hidden=true][alt=""]'
        ):
            return True
        table = node.find_parent("table")
        return bool(table and arxiv_resource_table(table))
    if provider == "cambridge":
        return node.css.match(
            ".journal-container > img.journal__image, .doi-data .crossmark-widget > img, "
            ".contributor-type__contributor__orcid > img.orcid.app-icon, "
            "#peer-review-tab .review__reviewer .review__author > "
            "a.review__author__orcid[href^='https://orcid.org/'] > img.orcid.app-icon, "
            ".contributors .collapse-link img.arrow-down.app-icon, "
            ".contributors .contributor-type > a.reverse[href='#']:has(> span.text) "
            "> img.arrow-down.app-icon[alt=''], "
            ".action-bar .pdf-buttons > a.dropdown-item[download]:has(> img.pdf-download), "
            ".action-bar .pdf-buttons > a.dropdown-item > img.pdf-download, "
            ".action-bar .rights-link > img.rights.app-icon, "
            ".creative-commons .creative-commons__icons > img.creative-commons__icon, "
            ".access-status :is(img.access.app-icon, img.open-access.app-icon), "
            ".materials-table__row > img.file.app-icon.materials-table__row__left-elem, "
            "#supplementary-materials-tab .materials-table__item > .materials-table__row"
            ":has(> a.materials-table__row__download-button[download][href]) "
            "> img.img.app-icon.materials-table__row__left-elem"
            "[alt='Supplementary material: Image'][src^='data:image/svg+xml,'], "
            ".citations .section-button > .citation > img[alt='Google Scholar logo']"
            "[data-src='https://upload.wikimedia.org/wikipedia/commons/a/a9/Google_Scholar_logo_2015.PNG'], "
            ".citations .citation > img[alt='Crossref logo'], .citation-container a > img[alt='Crossref logo'], "
            ".apl-footer__logo-link > img.apl-footer__logo-image, "
            ".reveal-modal .modal-outline .loader > img[alt='']"
        )
    if provider == "annualreviews" and node.css.match(
        "#html_fulltext > .itemFullTextLoading > "
        "img[src='/images/jp/spinner.gif'][alt='Loading full text...']"
    ):
        return True
    if provider == "annualreviews" and node.css.match(
        "#html-body .article-title-and-authors > .author-footnote > "
        "p:has(> a[href='http://creativecommons.org/licenses/by/4.0/']) "
        "+ p > span.capture-id > img.inline-formula[src]"
    ):
        return bool(
            re.fullmatch(
                r"/docserver/ahah/fulltext/[^/]+/\d+/\d+/combined_OA_CC_logo_XML\.png",
                urlsplit(node["src"]).path,
            )
            and not urlsplit(node["src"]).netloc
            and not node.parent.parent.get_text(strip=True)
        )
    if provider == "innovation":
        return node.css.match(
            ".header-nav .top-menu .journals-down a > img, "
            ".articleType .op-color > img, .graphicalAbstractBorder .figure_button > img, "
            "li#FullText.articleListBox.FullText-all.phone-htmlContent > img[alt='加载中'][src='/style/web/images/article/1.gif'], "
            ".article-right-share .shareBox .weixinCode > img, .modal-footer-copy .copy-citation > img.shu, "
            "#originalImgs-wrapper #downloadImgs > img, .common-bottom .ban-footer .footer-item img, "
            ".common-bottom .ban-footer .bottom-journals li > a > img"
        )
    if provider == "ams" and node.name == "img" and not node.get("title"):
        if node.css.match("h1.title > img[alt='']:first-child"):
            citation = node.find_previous("meta", attrs={"name": "citation_title"})
            return bool(
                citation and node.parent.get_text(strip=True) == citation.get("content")
            )
        if not node.get("alt") and not node.find_parent(
            ["article", "table", "section", "figure", "aside", "main"]
        ):
            return node.css.match(
                "#headerWrap #header.site-header a[href='/'] > "
                ":is(img[src='/fileasset/AMET-Journals-Logo-Mobile.png'], "
                "img[src='/fileasset/AMS-Logo-Lockup-Journals-01.png']), "
                "#footerWrap.c-Footer a[href='https://www.chorusaccess.org/'] > "
                "img[src='/fileasset/footer-logo.png']"
            )
    if provider == "mdpi" and node.name == "img":
        source = urlsplit(str(node.get("src", "")))
        if node.css.match(
            ".html-article-content > .art-authors > .inlineblock > "
            "a[href^='https://orcid.org/'] > img[title='ORCID']"
        ):
            return (
                source.hostname == "pub.mdpi-res.com"
                and source.path == "/img/design/orcid.png"
            )
        if node.css.match(
            ":is(.profile-card__title, .academic-editor-container) "
            ".sciprofiles-link > .sciprofiles-link__link > img.sciprofiles-link__image"
        ):
            return source.hostname in {None, "pub.mdpi-res.com"} and (
                source.path == "/bundles/mdpisciprofileslink/img/unknown-user.png"
                or bool(re.fullmatch(r"/profiles/\d+/thumb/[^/]+", source.path))
            )
        if not node.find_parent("article"):
            if node.css.match(
                "a[href^='/journal/'] > img[alt=''][width='32'][height='32'], "
                "li img[src='https://mdpi-res.com/data/open-access.svg'][alt='Open Access'], "
                "li img[width='14'][height='14'][alt='Open Access']"
                "[src='https://mdpi-res.com/cdn-cgi/image/width=14%2Cheight=14/https://mdpi-res.com/data/open-access.svg']"
            ):
                return True
            if source.hostname == "pub.mdpi-res.com":
                if node.css.match(
                    "header .full-size-menu a[href='/'] > img.full-size-menu__mdpi-logo[title='MDPI Open Access Journals']"
                ):
                    return source.path == "/img/design/mdpi-pub-logo-black-small1.svg"
                if node.css.match(
                    "#footer-subscribe > .footer-subscribe__container > img[alt='MDPI'][title='MDPI Open Access Journals']"
                ):
                    return source.path == "/img/design/mdpi-pub-logo-white-small.png"
            if node.css.match(
                "#left-column > .content__container > a[href^='/journal/'] > img"
            ):
                label = str(node.parent["href"]).removeprefix("/journal/") + "-logo"
                return (
                    node.get("alt") == label
                    and source.hostname == "pub.mdpi-res.com"
                    and source.path == f"/img/journals/{label}.png"
                )
            if node.css.match(
                "a[href][alt] > img[width='32'][height='32']"
            ) and node.get("alt") == node.parent.get("alt"):
                return True
    return node.css.match(
        "a[href^='https://orcid.org/'] > img.orchid-icon, "
        ".entryAuthor .overlay a.orcid-author[href^='https://orcid.org/'] > img, "
        "body > div[style='width: 1px; height: 1px; display: inline; position: absolute;'] > img[width='1'][height='1'][alt=''], "
        "body > img#db_lr_pixel_ad[width='0'][height='0'][alt=''], "
        "h1.wi-article-title.article-title-main > img.custom-icon-img, "
        ".header-sidebar-footer__logo img, .footer__logo-wrapper img.footer__logo, "
        ".side-menu__menu-footer .footer-logo > img, .footer__social-media a > i > img, "
        ".hub-footer-logo img, .logo-container > a.logo > img, "
        ".sidebar-pub2web-element .fr-view p > a > img, .altmetric-embed a img, "
        ".publication-name .publication-title > a[href^='/journal/'] > img, "
        ".wd-jnl-art-license > img.jnl-art-license__logo, "
        ".article-meta .wd-jnl-art-crossmark > a[href^='https://crossmark.crossref.org/'] > img, "
        ".publication-publisher .publication-publisher-images a.anchor img, "
        ".publication-details-area .publication-cover-image a.anchor img, "
        "#metrics .plumX-metrics .metrics > img.plumX-logo, "
        ".eds-c-footer__container a.eds-c-footer__link > img, "
        ".c-site-messages__form-container .grid > img:has(+ .c-site-messages--nature-briefing__strapline), "
        "article.recommended > a > img.recommended__image, "
        ".c-article-related-articles__title > a > img.c-article-related-articles__img, "
        ".ft-toc.previous-next-nav-ctrl .toc-container > a.toc-link > img, "
        ".literatumAd .pb-las > a[href^='/action/clickThrough'] > img, "
        ".scholix_box .scholix_footer > span > a > img, "
        "a[href='/'] > img[alt=\"Logo for the American Meteorological Society's Journals\"], "
        ".configurable-index-card-cover-image picture :is(source, img), "
        "a[href='https://www.chorusaccess.org/'] > img[alt=Chorus], "
        "a[href^='https://creativecommons.org/licenses/'] > img[alt=''], "
        ".al-orcid-url > img.orchid-icon, .license-icon-wrap img.license-icon, "
        ".article-top-widget .wi-crossmark-button > a.stats-crossmark-updates[data-target='crossmark'] "
        "> img[src^='https://crossmark-cdn.crossref.org/widget/'][alt='Crossmark: Check for Updates'], "
        ".cross_mark--link > img, .orcid-icon img, "
        ".header_logo img, .citation--logo img, .cover-image-wrapper img, "
        ".tab__spinner--box img, .coolBar__ctrl.pdf-download img, "
        ".c-pdf-download a.c-pdf-download__link, .main-header__secondary__logo img, "
        ".alert-donation__wrapper img, .issueSerialNavigation .cover img, "
        ".mathJaxLogo img, .cky-footer-wrapper img, .citingArticlesLoading"
    )
