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
