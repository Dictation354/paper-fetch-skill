"""Record exact component boundaries when joining emitted Markdown fragments."""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .schema import RenderOptions, Section


@dataclass
class RenderComponent:
    start: int
    end: int
    object_id: str
    role: str
    section_id: str
    representation_id: str | None = None
    part_id: str | None = None


@dataclass(frozen=True)
class RenderDecision:
    group: str
    source: str
    cost: int
    selected: bool
    reason: str
    text: str
    heading: str = ""


@dataclass
class LocalDestination:
    start: int
    end: int
    path: str
    html: bool = False


@dataclass
class LocalLink:
    """Only generated wrappers participate in in-document navigation."""

    start: int
    end: int
    key: str
    prefix: int = 0
    suffix: int = 0


@dataclass
class Fragment:
    """A rendered piece and the positions owned by that piece, before layout."""

    text: str
    components: list[RenderComponent] = field(default_factory=list)
    destinations: list[LocalDestination] = field(default_factory=list)
    navigation: list[LocalLink] = field(default_factory=list)
    quote_path: str = ""

    @classmethod
    def join(cls, separator: str, pieces: Iterable[str | Fragment]) -> Fragment:
        text: list[str] = []
        components: list[RenderComponent] = []
        destinations: list[LocalDestination] = []
        navigation: list[LocalLink] = []
        offset = 0
        previous_quote = ""
        for item in pieces:
            quote = item.quote_path if isinstance(item, Fragment) else ""
            if text and separator:
                boundary = (
                    "\n>\n"
                    if separator == "\n\n" and quote and quote == previous_quote
                    else separator
                )
                text.append(boundary)
                offset += len(boundary)
            previous_quote = quote
            if isinstance(item, Fragment):
                components.extend(
                    replace(c, start=c.start + offset, end=c.end + offset)
                    for c in item.components
                )
                destinations.extend(
                    replace(d, start=d.start + offset, end=d.end + offset)
                    for d in item.destinations
                )
                navigation.extend(
                    replace(link, start=link.start + offset, end=link.end + offset)
                    for link in item.navigation
                )
                item = item.text
            text.append(item)
            offset += len(item)
        return cls("".join(text), components, destinations, navigation)

    def wrap(self, prefix: str, suffix: str) -> Fragment:
        return self.join("", (prefix, self, suffix))

    def mark(
        self,
        object_id: str,
        role: str,
        representation_id: str | None = None,
        part_id: str | None = None,
    ) -> Fragment:
        if self.text:
            self.components.append(
                RenderComponent(
                    0, len(self.text), object_id, role, "", representation_id, part_id
                )
            )
        return self

    def indent(self, prefix: str) -> Fragment:
        positions: list[RenderComponent | LocalDestination | LocalLink] = [
            *self.components,
            *self.destinations,
            *self.navigation,
        ]
        # A blank line between list paragraphs needs no indentation.
        pattern = r"\n(?=[^\n])" if prefix.isspace() else r"\n"
        starts = [match.end() for match in re.finditer(pattern, self.text)]
        for c in positions:
            c.start += bisect_right(starts, c.start) * len(prefix)
            c.end += bisect_right(starts, c.end) * len(prefix)
        self.text = re.sub(pattern, "\n" + prefix, self.text)
        return self

    @classmethod
    def local(cls, text: str, path: str, *, html: bool = False) -> Fragment:
        return cls(text, destinations=[LocalDestination(0, len(text), path, html)])


@dataclass
class RenderMap:
    # Starts are line-list indices until join(), then Unicode character offsets.
    sections: list[tuple[int, Section]] = field(default_factory=list)
    occurrences: list[tuple[int, int, int, str]] = field(default_factory=list)
    components: list[RenderComponent] = field(default_factory=list)
    frozen_decisions: tuple[RenderDecision, ...] = ()
    body_digest: bytes = b""
    decisions: list[RenderDecision] = field(default_factory=list)
    destinations: list[LocalDestination] = field(default_factory=list)

    request: RenderOptions | None = None

    # A viewer link may show the viewer entry. It never delivers the object itself.
    definitions: dict[tuple[str, str | None], set[str]] = field(default_factory=dict)

    def record_definition(self, piece: Fragment, reason: str) -> None:
        for component in piece.components:
            if component.role != "cross_reference":
                self.definitions.setdefault((component.object_id, None), set()).add(
                    reason
                )
            for target in (component.part_id, component.representation_id):
                if target:
                    self.definitions.setdefault(
                        (component.object_id, target), set()
                    ).add(reason)

    def visibility(self, object_id: str, target_id: str | None = None) -> str:
        """A caption, bitmap and table body can cross the budget independently."""
        states = self.definitions.get((object_id, target_id), set())
        if "selected" in states:
            return "fully_rendered" if len(states) == 1 else "partially_rendered"
        for state in (
            "extraction_failed",
            "omitted_by_budget",
            "omitted_by_profile",
            "omitted_by_request",
        ):
            if state in states:
                return state
        return "extraction_failed"

    def join(self, lines: list[str]) -> None:
        offsets = [0]
        for line in lines:
            offsets.append(offsets[-1] + len(line) + 1)
        self.sections = [(offsets[i], s) for i, s in self.sections]

    def keep_local_targets(self, document: Fragment) -> str:
        """Resolve forward references after selection, before rebasing local files."""
        if not document.navigation:
            return document.text
        targets = set()
        edits = []
        for link in document.navigation:
            if not link.prefix:
                if link.key in targets:
                    edits.append((link.start, link.end, 0))
                targets.add(link.key)
        missing = set()
        for link in document.navigation:
            if link.prefix and link.key not in targets:
                missing.add((link.start, link.end))
                edits.extend(
                    (
                        (link.start, link.start + link.prefix, 0),
                        (link.end - link.suffix, link.end, 0),
                    )
                )
        if not edits:
            return document.text
        self.components = [
            c
            for c in self.components
            if c.role != "cross_reference" or (c.start, c.end) not in missing
        ]
        edits.sort()
        self.apply(edits)
        output = []
        start = 0
        for left, right, _ in edits:
            output.append(document.text[start:left])
            start = right
        return "".join((*output, document.text[start:]))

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
        marks: list[RenderComponent | LocalDestination] = [
            *self.components,
            *self.destinations,
        ]
        for mark in marks:
            mark.start, mark.end = mapped(mark.start), mapped(mark.end)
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
