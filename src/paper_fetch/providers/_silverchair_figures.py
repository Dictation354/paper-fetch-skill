"""Reconcile the two HTML renditions of an identified Silverchair figure."""

from copy import deepcopy

from bs4 import Tag

from ..extraction.html.viewers import merge_viewer_children


def reconcile_figure_viewers(body: Tag) -> None:
    owners = {str(n["data-id"]): n for n in body.select(".fig-section[data-id]")}
    for viewer in body.select(".fig-modal[content-id], .fig-modal[id]"):
        owner = owners.get(str(viewer.get("content-id") or viewer.get("id")))
        if owner is None:
            continue
        figure = owner.find("figure", recursive=False) or owner
        for close in viewer.select(":scope > .close-reveal-modal"):
            close.decompose()
        for inner in viewer.select(":scope > figure"):
            inner.unwrap()
        for selector in (":scope > .fig-caption", ":scope > .graphic-wrap"):
            primary, alternate = figure.select(selector), viewer.select(selector)
            if len(primary) == len(alternate) == 1 and primary[0] != alternate[0]:
                merge_viewer_children(primary[0], alternate[0])
                alternate[0].replace_with(deepcopy(primary[0]))
        merge_viewer_children(figure, viewer)
        viewer.decompose()
