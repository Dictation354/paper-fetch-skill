"""Carry render cursors through whole-document replacements."""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .schema import Section


@dataclass
class RenderMap:
    # Starts are line-list indices until join(), then Unicode character offsets.
    sections: list[tuple[int, Section]] = field(default_factory=list)
    images: list[tuple[int, int]] = field(default_factory=list)
    occurrences: list[tuple[int, int, int, str]] = field(default_factory=list)

    def mark_objects(self, markdown, assets):
        """Carry only matches for known source labels or explicit reference targets."""
        from collections import defaultdict

        labels = defaultdict(list)
        references = defaultdict(list)
        for i, asset in enumerate(assets):
            key = asset.get("source_anchor") or asset.get("anchor_key")
            if key and key.startswith("#"):
                references[key[1:]].append(i)
            if asset["kind"] not in {"figure", "table", "box"} or asset.get(
                "parent_role"
            ) in {"panel", "table_cell"}:
                continue
            if label := asset.get("heading"):
                labels[label.rstrip(".: ")].append(i)
        for link in re.finditer(r"(?<!!)\[[^\]\n]+\]\(([^()\n]*#[^()\n]+)\)", markdown):
            owners = references.get(link[1].rsplit("#", 1)[1], [])
            if len(owners) == 1:
                self.occurrences.append((*link.span(), owners[0], "cross_reference"))
        for line in re.finditer(r"^\*\*([^\n*]+)\*\*[^\n]*", markdown, re.M):
            owners = labels.get(line[1].rstrip(".: "), [])
            if len(owners) != 1:
                continue
            index = owners[0]
            self.occurrences.append((*line.span(), index, "caption"))
            if assets[index]["kind"] == "table" and assets[index].get(
                "no_binary_required"
            ):
                table = re.compile(
                    r"\s*(<table\b[^>]*>.*?</table>|(?:\|[^\n]*\|(?:\n|$))+)", re.S
                ).match(markdown, line.end())
                if table:
                    self.occurrences.append((*table.span(1), index, "table_body"))
        for start, section in self.sections:
            owners = labels.get(section.heading, [])
            if section.region == "floating_box" and len(owners) == 1:
                self.occurrences.append(
                    (
                        start,
                        markdown.index("\n", start)
                        if "\n" in markdown[start:]
                        else len(markdown),
                        owners[0],
                        "definition",
                    )
                )

    def join(self, lines: list[str]) -> None:
        offsets = [0]
        for line in lines:
            offsets.append(offsets[-1] + len(line) + 1)
        self.sections = [(offsets[i], s) for i, s in self.sections]

    def apply(self, edits: list[tuple[int, int, int]]) -> None:
        """Map starts through disjoint (start, end, replacement length) edits."""
        if not edits:
            return
        ends = []
        shifts = [0]
        for start, end, length in edits:
            ends.append(end)
            shifts.append(shifts[-1] + length - (end - start))

        def mapped(pos: int) -> int:
            i = bisect_right(ends, pos)
            if i < len(edits) and edits[i][0] < pos:
                pos = edits[i][0]
            return pos + shifts[i]

        self.sections = [(mapped(pos), s) for pos, s in self.sections]
        self.images = [(mapped(pos), i) for pos, i in self.images]
        self.occurrences = [
            (mapped(start), mapped(end), i, role)
            for start, end, i, role in self.occurrences
        ]

    def sub(
        self,
        pattern: re.Pattern[str],
        replace: Callable[[re.Match[str]], str],
        text: str,
    ) -> str:
        edits = []

        def capture(match: re.Match[str]) -> str:
            value = replace(match)
            if len(value) != len(match[0]):
                edits.append((match.start(), match.end(), len(value)))
            return value

        result = pattern.sub(capture, text)
        self.apply(edits)
        return result
