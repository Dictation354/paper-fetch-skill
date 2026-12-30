"""Carry render cursors through whole-document replacements."""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from urllib.parse import unquote, urljoin, urlsplit

if TYPE_CHECKING:
    from .schema import Section


@dataclass
class RenderMap:
    # Starts are line-list indices until join(), then Unicode character offsets.
    sections: list[tuple[int, Section]] = field(default_factory=list)
    images: list[tuple[int, int]] = field(default_factory=list)
    occurrences: list[tuple[int, int, int, str]] = field(default_factory=list)

    def mark_objects(self, markdown, assets, *, source_url=""):
        """Carry only matches for known source labels or explicit reference targets."""
        from collections import defaultdict

        labels = defaultdict(list)
        references = defaultdict(list)
        pages = defaultdict(list)
        boxes = {}
        for i, asset in enumerate(assets):
            key = asset.get("source_anchor") or asset.get("anchor_key")
            if "reference_targets" in asset:
                for target in asset["reference_targets"]:
                    references[target].append(i)
                if asset.get("figure_page_url"):
                    pages[asset["figure_page_url"]].append(i)
            elif key and key.startswith("#"):
                references[key[1:]].append(i)
            if asset["kind"] not in {"figure", "table", "box"} or asset.get(
                "parent_role"
            ) in {"panel", "table_cell"}:
                continue
            if asset["kind"] == "box" and key:
                boxes[key] = i
            if label := asset.get("heading"):
                labels[label.rstrip(".: ")].append(i)
        for link in re.finditer(r"(?<!!)\[[^\]\n]+\]\(([^()\n]*#[^()\n]+)\)", markdown):
            owners = references.get(unquote(link[1].rsplit("#", 1)[1]), [])
            if len(owners) != 1:
                continue
            index = owners[0]
            if "reference_targets" in assets[index]:
                target = urlsplit(urljoin(source_url, link[1]))
                if target[:3] != urlsplit(source_url)[:3]:
                    continue
            self.occurrences.append((*link.span(), index, "cross_reference"))
        for heading in re.finditer(r"^#{1,6} \[.+?\]\(([^()\n]+)\)$", markdown, re.M):
            owners = pages.get(heading[1], [])
            if len(owners) == 1:
                index = owners[0]
                self.occurrences.append((*heading.span(), index, "caption"))
                self._mark_description(markdown, heading.end(), index, assets[index])
        for line in re.finditer(r"^\*\*([^\n*]+)\*\*[^\n]*", markdown, re.M):
            owners = labels.get(line[1].rstrip(".: "), [])
            if len(owners) != 1:
                continue
            index = owners[0]
            self.occurrences.append((*line.span(), index, "caption"))
            end = line.end()
            if assets[index]["kind"] == "table" and assets[index].get(
                "no_binary_required"
            ):
                rows = r"(?:\|[^\n]*\|(?:\n|$))+"
                if "reference_targets" in assets[index]:
                    # A token budget can cut through the last visible row.
                    rows = r"\|[^\n]*(?:\n\|[^\n]*)*"
                table = re.compile(
                    rf"\s*(<table\b[^>]*>.*?</table>|{rows})", re.S
                ).match(markdown, line.end())
                if table:
                    self.occurrences.append((*table.span(1), index, "table_body"))
                    end = table.end(1)
            if "reference_targets" in assets[index]:
                self._mark_description(markdown, end, index, assets[index])
        for start, section in self.sections:
            owners = (
                [boxes[section.source_selector]]
                if section.source_selector in boxes and section.heading
                else labels.get(section.heading, [])
            )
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

    def _mark_description(self, markdown, end, index, asset):
        # The publisher may place an image between the title and description.
        # Only consume text rendered from the object's own description or notes.
        if not (caption := asset.get("caption")) or not asset.get(
            "caption_bound", True
        ):
            return
        gap = re.compile(r"\s*(?:!\[[^\n]*?\]\([^\n]+\)\s*)?").match(markdown, end)
        assert gap is not None
        start = gap.end()
        if markdown.startswith(caption, start):
            self.occurrences.append((start, start + len(caption), index, "caption"))
        elif (
            cut := markdown.find("...\n", start, start + len(caption) + 4)
        ) > start and caption.startswith(markdown[start:cut]):
            self.occurrences.append((start, cut, index, "caption"))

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
