"""Merge matched source-object renditions without dropping distinct children."""

from copy import deepcopy
from difflib import SequenceMatcher

from bs4 import Tag


def _comparison_copy(node):
    copy = deepcopy(node)
    if isinstance(copy, Tag):
        for element in (copy, *copy.find_all(True)):
            element.attrs.pop("data-paper-fetch-path", None)
        # MathJax assigns menu counters and viewport-specific font sizes to
        # each display of the same source formula.
        for display in copy.select("mjx-container.MathJax"):
            display.attrs.pop("ctxtmenu_counter", None)
            display.attrs.pop("style", None)
    return copy


def merge_viewer_children(
    owner: Tag, viewer: Tag, *, comparison_key=_comparison_copy
) -> None:
    original, alternate = list(owner.contents), list(viewer.contents)
    # Each matching run anchors the preceding viewer-only nodes. Matching by
    # occurrence preserves deliberate repetitions in either rendition.
    matches = SequenceMatcher(
        a=[comparison_key(child) for child in original],
        b=[comparison_key(child) for child in alternate],
        autojunk=False,
    )
    previous_end = 0
    for start, alt_start, size in matches.get_matching_blocks():
        for child in alternate[previous_end:alt_start]:
            if start < len(original):
                original[start].insert_before(child.extract())
            else:
                owner.append(child.extract())
        previous_end = alt_start + size
