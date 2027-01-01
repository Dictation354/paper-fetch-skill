"""Verify MDPI's page-local state against explicit article and equation identities."""

from __future__ import annotations

import json
import re
import unicodedata
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Comment, Tag

from paper_fetch.models.segments import walk_content

from .fidelity import Checks


def projected_fields(checks: Checks, sources, root: Tag, nodes, targets):
    """Use only the bytes paired with this script-free article and its controls."""
    key = "subresources/article-fields.json"
    if not (resource := sources.resources.get(key)):
        return []
    fields = json.loads(resource.body)
    citation = root.select_one("meta[name=citation_doi][content]")
    if (
        not citation
        or citation["content"] != fields["doi"]
        or resource.url != sources.resources["primary"].url
        or urlsplit(targets.canonical).path != fields["canonical"]
        or not resource.parent
        or resource.parent.resource_id != "primary"
    ):
        checks.issue("G1", "source_unclaimed", key, "article_id")
        return []
    for path, (counter, source) in fields.get("math", {}).items():
        slot = nodes.get(path)
        math = BeautifulSoup(source, "html.parser").math
        if (
            not isinstance(slot, Tag)
            or slot.name != "mjx-container"
            or slot.get("ctxtmenu_counter") != counter
            or not math
            or counter in targets.lazy_math
        ):
            checks.issue("G2", "formula_degraded", key, path)
            continue
        if lazy := slot.find("mjx-lazy", recursive=False):
            matches = lazy.get("data-mjx-lazy") == counter
        else:
            matches = _typeset_matches(slot, math)
        checks.check("G2", matches, "formula_degraded", key, path)
        if matches:
            targets.lazy_math[counter] = math
    for name, source in fields.get("frames", {}).items():
        frame = root.find(id=name)
        if frame and "MathJax_Display" in frame.parent.get("class", ()):
            frame = frame.parent
        preview = frame.find_previous_sibling() if frame else None
        if (
            frame
            and preview
            and "MathJax_Preview" in preview.get("class", ())
            and (original := preview.find("math", recursive=False))
            and BeautifulSoup(source, "html.parser").contents == [original]
        ):
            targets.projected_frames[id(frame)] = original
        else:
            checks.issue("G2", "formula_degraded", key, name)
    return [
        (index, label, name) for label, name, index in fields.get("affiliations", ())
    ]


def _caption_shape(node: Tag) -> list:
    # Match all the other children directly, including labels, styles and hrefs.
    children = []
    for child in node.children:
        if isinstance(child, Tag):
            children.append(None if child.name in {"math", "mjx-container"} else child)
        elif not isinstance(child, Comment) and child.strip():
            children.append(" ".join(child.split()))
    return children


def caption_events(checks: Checks, part: Tag, events, field, paths, target: str):
    """Check each empty control and the linked dialog's native formula in place."""
    events = tuple(events)
    holes = [n for kind, n in events if kind == "math"]
    if not holes or not all(isinstance(n, Tag) and n.name == "mjx-lazy" for n in holes):
        return events

    owner = part.parent
    article = owner.find_parent(id="article-contents")
    if not article or not (key := owner.get("id")):
        return events
    if owner.css.match(".html-fig-wrap"):
        kind, control = "fig", ":scope > .html-fig_img > .html-figpopup[href]"
    else:
        kind, control = "table", ":scope > .html-table_wrap_td > .html-tablepopup[href]"
    dialog = f"{kind}_body_display_{key}"
    page = article.find_parent("html")
    popup = page and page.find(id=dialog, class_=f"html-{kind}_show")
    if not popup or not (native := popup.select_one(":scope > .html-caption")):
        return events
    originals = native.find_all("math", recursive=False)
    if len(originals) != len(holes):
        return events

    views = [owner]
    if gallery := article.find(id="media_" + key):
        if not gallery.find_parent(attrs={"type": "display-objects"}):
            return events
        views.append(gallery)

    copies = []
    shape = _caption_shape(native)
    for view in views:
        if [n["href"] for n in view.select(control)] != ["#" + dialog]:
            return events
        title = view.select_one(
            ":scope > .html-fig_description, :scope > .html-table_wrap_discription"
        )
        if not title or _caption_shape(title) != shape:
            return events
        slots = title.find_all("mjx-container", recursive=False)
        if len(slots) != len(holes) or not all(
            (lazy := slot.select_one(":scope > mjx-lazy:only-child"))
            and slot.has_attr("ctxtmenu_counter")
            and lazy.get("data-mjx-lazy") == slot["ctxtmenu_counter"]
            and not slot.get_text(strip=True)
            for slot in slots
        ):
            return events
        copies.append(slots)

    # At each position the article and any gallery control precede the dialog.
    groups = list(zip(*copies, originals, strict=True))
    positions = [("primary", paths[id(n)]) for group in groups for n in group]
    actual = [
        (item.source.resource_id, item.source.node_path)
        for item in walk_content(field)
        if item.source.role == "formula"
    ]
    checks.check(
        "G4",
        positions == actual,
        "object_binding_unresolved",
        "primary" + paths[id(part)],
        target,
    )
    by_slot = {id(n): group for n, group in zip(holes, groups, strict=True)}
    return tuple(
        (kind, node)
        for kind, value in events
        for node in by_slot.get(id(value), (value,))
    )


def panel_copies(root: Tag, nodes, registry, url: str) -> set[int]:
    """Verify each panel's source, parent and order before recognizing another view."""
    paths = {id(node): path for path, node in nodes.items()}
    copies = set()
    for group in root.select("#article-contents .html-fig-wrap[id]"):
        images = group.select(".html-figpopup-link > button.html-media-button > img")
        if len(images) < 2:
            continue
        owner = next(
            (
                o
                for o in registry.objects.values()
                if o.source_anchor == "#" + group["id"]
            ),
            None,
        )
        if not owner:
            continue
        panels = [
            obj
            for obj in registry.objects.values()
            if obj.parent_role == "panel" and obj.parent_object_id == owner.object_id
        ]
        actual = [
            (origin.source.node_path, rep.source_locator.get("url"))
            for obj in sorted([owner, *panels], key=lambda o: o.source_order)
            for origin in obj.origins
            if origin.role == "image"
            for rep in obj.representations
            if rep.role == "image" and rep.selected
        ]
        urls = [urljoin(url, image["data-original"]) for image in images]
        if actual != [(paths[id(i)], u) for i, u in zip(images, urls, strict=True)]:
            continue
        dialog = "fig_body_display_" + group["id"]
        button = group.select_one(".html-figpopup-link[href]")
        if not button or button["href"] != "#" + dialog:
            continue
        gallery = root.find(id="media_" + group["id"])
        popup = root.find(id=dialog, class_="html-fig_show")
        for mirror in (
            gallery.select(f'.html-figpopup-link[href="#{dialog}"] > img')
            if gallery
            else [],
            popup.select(".html-img > img")
            if popup and "mfp-hide" in popup["class"]
            else [],
        ):
            if [urljoin(url, i.get("data-original", "")) for i in mirror] == urls:
                copies.update(id(i) for i in mirror)
    return copies


def preview_for_script(script: Tag) -> Tag | None:
    """A ready frame can be absent while MathJax is still typesetting the page."""
    key = str(script.get("id", ""))
    if (
        not re.fullmatch(r"MathJax-Element-\d+", key)
        or script.get("type") != "math/mml"
    ):
        return None
    siblings = (n for n in script.previous_siblings if isinstance(n, Tag) or n.strip())
    previous = next(siblings, None)
    if not isinstance(previous, Tag):
        return None
    if "MathJax_Preview" not in previous.get("class", ()):
        frame = previous.find(class_="MathJax") or previous
        if frame.get("id") != key + "-Frame":
            return None
        previous = next(siblings, None)
    if isinstance(previous, Tag) and "MathJax_Preview" in previous.get("class", ()):
        math = previous.select_one(":scope > math:only-child")
        if math and math.get_text(strip=True):
            return math
    return None


def check_preview(checks: Checks, location: str, script: Tag, preview: Tag) -> None:
    """Compare a script to its visible MathML tree, including attributes and order."""
    original = BeautifulSoup(str(script.string or "").strip(), "html.parser")
    checks.check(
        "G2",
        original.contents == [preview],
        "formula_degraded",
        location,
        str(script["id"]),
    )


def _article(state: list, canonical: str, *, guest: bool = False) -> dict:
    key = urlsplit(canonical).path.strip("/").replace("/", "-")
    page = state[0]
    if isinstance(page, list):
        page = state[page[1]]
    records = state[state[page["data"]][1]]
    return state[records[f"article-{key}-guest" if guest else key]]


def affiliations(script: Tag, canonical: str) -> list[tuple[int, str, str]]:
    state = json.loads(script.string or "")
    article = _article(state, canonical, guest=True)
    return [
        (row, str(state[state[row]["identifier"]]), state[state[row]["name"]])
        for row in state[article["affiliations"]]
    ]


def _typeset_matches(slot: Tag, math: Tag) -> bool:
    symbols = re.sub("[\u2061\u2062]", "", slot.get_text(strip=True))
    return (
        "MathJax" in slot.get("class", ())
        and [n.name for n in slot.find_all(recursive=False)]
        == ["mjx-math", "mjx-speech"]
        and unicodedata.normalize("NFKC", symbols) == math.get_text(strip=True)
    )


def lazy_equations(
    script: Tag, canonical: str, owners: dict[str, Tag]
) -> dict[str, Tag]:
    """Within the same identified section, compare each MathJax slot to its original equation."""
    try:
        state = json.loads(script.string or "")
        contents = state[_article(state, canonical)["contents"]]
        original = BeautifulSoup(contents, "lxml")
    except (TypeError, ValueError, KeyError, IndexError):
        return {}
    equations = {}
    for section in original.find_all(id=True):
        if not (owner := owners.get(str(section["id"]))):
            continue
        slots = owner.find_all("mjx-container")
        maths = section.find_all("math")
        if len(slots) != len(maths):
            continue
        for slot, math in zip(slots, maths, strict=True):
            lazy = slot.find("mjx-lazy")
            if (
                lazy
                and (key := lazy.get("data-mjx-lazy"))
                and slot.get("ctxtmenu_counter") == key
            ):
                equations[str(key)] = math
            elif (key := slot.get("ctxtmenu_counter")) and _typeset_matches(slot, math):
                equations[str(key)] = math
    return equations
