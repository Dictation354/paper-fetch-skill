"""Source-object links for publisher text whose IDs are not rendered locally."""

from __future__ import annotations

from collections.abc import Mapping
from urllib.parse import quote, unquote, urljoin

from bs4 import Tag


def prepare_retained_object_links(
    root, source_url: str, *, aliases: Mapping[str, str] | None = None
) -> None:
    """Resolve HTML cross references using source IDs and explicit popup aliases.

    Run before publisher cleanup removes dialogs, bibliography or formula owners.
    Source-page links remain usable when the output omits an object by budget.
    """
    if not isinstance(root, Tag):
        return
    targets: dict[str, str] = {}
    nodes = [root, *root.find_all(True)]
    for node in nodes:
        identity = str(
            node.get("id") or node.get("name") or node.get("data-content-id") or ""
        )
        if not identity:
            continue
        if identity.startswith("jumplink-") and "disp-formula" in node.get("class", ()):
            targets.setdefault(identity.removeprefix("jumplink-"), identity)
        for attr in (
            "id",
            "name",
            "data-legacyid",
            "data-legacy-id",
            "content-id",
            "data-content-id",
            "data-bib-id",
        ):
            alias = str(node.get(attr) or "")
            if alias:
                targets[alias] = identity
        # The image/viewer and its visible owner share an explicit data-target.
        if node.name not in {"figure", "table"}:
            continue
        for viewer in node.select("[data-target]:not(a)"):
            if viewer.find_parent(["figure", "table"]) is node:
                targets[str(viewer["data-target"]).lstrip("#")] = identity
    for viewer in root.select("[data-target]"):
        if viewer.name == "a":
            continue
        owner = viewer.find_parent(["figure", "table"], id=True)
        if owner is None and (wrapper := viewer.find_parent(class_="figure-wrap")):
            owner = wrapper.find(["figure", "table"], id=True, recursive=False)
        if owner is not None:
            targets.setdefault(str(viewer["data-target"]).lstrip("#"), str(owner["id"]))
    targets.update(aliases or {})
    folded = {key.casefold(): value for key, value in targets.items()}
    for anchor in root.find_all("a"):
        href = str(anchor.get("href") or "")
        candidates = [
            str(anchor.get(attr) or "").lstrip("#")
            for attr in (
                "data-rid",
                "data-modal-source-id",
                "ref-data-modal-source-id",
                "reveal-id",
                "data-open",
                "data-target",
            )
        ]
        if href.startswith("#"):
            candidates.append(unquote(href[1:]))
        target = next(
            (
                targets.get(key) or folded.get(key.casefold())
                for key in candidates
                if key and (key in targets or key.casefold() in folded)
            ),
            None,
        )
        if target:
            anchor["href"] = (
                urljoin(source_url, "#" + quote(target))
                if source_url
                else "#" + quote(target)
            )
        elif href.lower().startswith("javascript:"):
            anchor.attrs.pop("href", None)
        elif href.startswith(("/", "./", "../")):
            anchor["href"] = urljoin(source_url, href)
