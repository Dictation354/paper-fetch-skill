"""Read visible Markdown from the first byte, independently of reported ranges."""

from __future__ import annotations

import json
import re
from bisect import bisect_left, bisect_right
from collections import deque
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from html import unescape
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree import ElementTree

from paper_fetch.models.markdown import (
    _find_balanced_markdown_delimiter,
    _split_markdown_image_destination,
    markdown_lines,
)
from paper_fetch.models.objects import ObjectRegistry, PaperObject, Representation
from paper_fetch.models.render_map import RenderDecision
from paper_fetch.models.schema import ArticleModel, Reference, Section
from paper_fetch.models.segments import (
    CodeBlock,
    ColoredCodeBlock,
    Inline,
    Link,
    ListBlock,
    MathInline,
    ObjectEmbed,
    Paragraph,
    Segment,
    Text,
    walk_content,
)

from .fidelity import Checks
from .inline_fidelity import (
    attachment_origin,
    attachment_url,
    check_content,
    markdown_characters,
    markdown_events,
    normalized,
    rendered_events,
    source_link_destination,
    table_vector_label,
)

_PIPE = re.compile(
    rb"^(?P<indent> *)(?P<body>\|[^\n]*\|\n(?P=indent)\|(?:[ \t]*:?-+:?[ \t]*\|)+"
    rb"(?:\n(?P=indent)\|[^\n]*\|)*)$",
    re.M,
)
_TABLE_TAG = re.compile(rb"</?table\b[^>]*>", re.I)
_HEADING = re.compile(rb"^#{1,6}[ \t]+[^\n]*$", re.M)
_FRONT = re.compile(rb"\A---\n.*?\n---\n\n", re.S)
# Whitespace within a JSON string belongs to the original field. Outside it,
# only the single spaces after field, array and mapping separators are legal.
_FIELD_STRING = re.compile(r'"(?:[^"\\]|\\(?:["\\bfnrt]|u00(?:0[0-7bef]|1[0-9a-f])))*"')
_ANCHOR = re.compile(r'<a id="([^"]+)"></a>')
_HTML_IMAGE = re.compile(rb'<img\b[^>]*?\bsrc="([^"]+)"[^>]*>', re.I)
_TABLE_VECTOR_LABEL = re.compile(
    rb'<span style="background-color:(#[0-9a-fA-F]{6})">([^<\n]+)</span>'
)
_HTML_LINK = re.compile(rb'<a\b[^>]*?\bhref="([^"]+)"[^>]*>.*?</a>', re.I | re.S)
_CODE = re.compile(r"(?<!\\)(`+)(.+?)\1")
_LINK = re.compile(r"!?\[")
_LIST_START = re.compile(rb"(?:[-*+]|\d+[.)]|[a-zA-Z][.)]) ")
Span = tuple[int, int]


def _links(line: str, offset: int):
    """Read balanced Markdown links, including encoded DOI destinations."""
    for match in _LINK.finditer(line):
        start = match.start()
        if (start - len(line[:start].rstrip("\\"))) % 2:
            continue
        close = _find_balanced_markdown_delimiter(line, match.end() - 1, "[", "]")
        if close < 0 or not line.startswith("(", close + 1):
            continue
        end = _find_balanced_markdown_delimiter(line, close + 1, "(", ")")
        if end < 0:
            continue
        url, _ = _split_markdown_image_destination(line[close + 2 : end])
        end += 1
        image = match[0].startswith("!")
        if image and (attrs := re.match(r"[ \t]*\{[^}\n]*\}", line[end:])):
            end += attrs.end()
        yield (
            (offset + len(line[:start].encode()), offset + len(line[:end].encode())),
            url,
            image,
        )


class MarkdownEvidence:
    """Enumerate from the beginning of the file before opening its index."""

    def __init__(self, raw: bytes):
        self.raw = raw
        lines = raw.decode("utf-8").split("\n")
        self.starts = [0, *(m.end() for m in re.finditer(b"\n", raw))]
        self.body_start = front.end() if (front := _FRONT.match(raw)) else 0
        self.links: dict[Span, str] = {}
        self.images: dict[Span, str] = {}
        self.code: list[Span] = []
        masked = bytearray(raw)
        for n, line in markdown_lines(lines):
            start = self.starts[n - 1]
            end = self.starts[n] - 1 if n < len(self.starts) else len(raw)
            if line is None or start < self.body_start:
                if line is None:
                    self.code.append((start, end))
                masked[start:end] = b" " * (end - start)
                continue
            if "`" in line:
                for token in _CODE.finditer(line):
                    a = start + len(line[: token.start()].encode())
                    b = a + len(token[0].encode())
                    self.code.append((a, b))
                    masked[a:b] = b" " * (b - a)
                line = masked[start:end].decode()
            if "](" in line:
                for span, destination, image in _links(line, start):
                    targets = self.images if image else self.links
                    targets[span] = destination
        # A literal angle bracket escaped in prose must not start an HTML node.
        for marker in re.finditer(rb"(?<!\\)(?:\\\\)*\\<", masked):
            masked[marker.end() - 1] = 32
        for image_tag in _HTML_IMAGE.finditer(masked):
            self.images[image_tag.span()] = unescape(image_tag[1].decode())
        for link in _HTML_LINK.finditer(masked):
            self.links[link.span()] = unescape(link[1].decode())
        self.anchors = [unescape(hit[1]) for hit in _ANCHOR.finditer(masked.decode())]
        self.tables = [m.span("body") for m in _PIPE.finditer(masked)]
        self.outer_tables = self.tables.copy()
        stack: list[int] = []
        for tag in _TABLE_TAG.finditer(masked):
            if tag[0].startswith(b"</"):
                if stack:
                    start = stack.pop()
                    self.tables.append((start, tag.end()))
                    if not stack:
                        self.outer_tables.append((start, tag.end()))
            else:
                stack.append(tag.start())
        self.tables.sort()
        self.outer_tables.sort()
        self.link_spans = sorted(self.links)
        self.vector_labels = {
            m.span(): (m[1].decode(), unescape(m[2].decode()))
            for m in _TABLE_VECTOR_LABEL.finditer(masked)
        }
        self.image_spans = sorted((*self.images, *self.vector_labels))
        self.headings = [
            raw[a:b].decode() for a, b in (m.span() for m in _HEADING.finditer(masked))
        ]

    def inside_code(self, start: int) -> bool:
        pos = bisect_right(self.code, start, key=lambda span: span[0]) - 1
        return pos >= 0 and self.code[pos][1] > start

    def formulas(self, span: Span) -> list[Span]:
        """Locate each formula, excluding currency, code and link destinations."""
        start, end = span
        text = self.raw[start:end].decode()
        spans: list[Span] = []
        deque(markdown_events(text, formula_spans=spans), maxlen=0)
        return [
            (start + len(text[:a].encode()), start + len(text[:b].encode()))
            for a, b in spans
        ]

    def blocks(self) -> Iterator[Span]:
        """Read paragraphs, preserving empty lines in fences, tables and lists."""
        start = self.body_start
        for separator in re.finditer(rb"\n(?:\n+|>\n(?=> ))", self.raw):
            left = separator.start()
            if left < start:
                continue
            if self.raw.startswith(b"  ", separator.end()) and _LIST_START.match(
                self.raw, start
            ):
                continue
            table = bisect_right(self.outer_tables, left, key=lambda span: span[0]) - 1
            if table >= 0 and self.outer_tables[table][1] > left:
                continue
            # markdown_lines marks even a blank physical line inside a fence.
            blank = left + 1
            row = bisect_right(self.code, blank, key=lambda span: span[0]) - 1
            if row >= 0 and self.code[row][0] == blank:
                continue
            if start < left:
                yield start, left
            start = separator.end()
        end = len(self.raw.removesuffix(b"\n"))
        if start < end:
            yield start, end

    def metadata(self) -> dict[str, Any] | None:
        """Read the project's front matter subset, including acquisition facts."""
        if not self.body_start:
            return None
        fields: dict[str, Any] = {}
        owner = fields
        for line in self.raw[: self.body_start].decode().split("\n")[1:-3]:
            if line == "acquisition:" and "acquisition" not in fields:
                owner = fields["acquisition"] = {}
                continue
            if not line.startswith("  "):
                owner = fields
            key, sep, value = (line if owner is fields else line[2:]).partition(": ")
            if not sep or not re.fullmatch("[a-z_]+", key) or key in owner:
                return None
            syntax = _FIELD_STRING.sub("S", value)
            if re.search(r'"|(?<![:,])\s|[:,](?! )', syntax):
                return None
            try:
                owner[key] = json.loads(value)
            except ValueError:
                return None
            if key == "publication_dates" and (
                not isinstance(owner[key], list)
                or not all(isinstance(row, dict) for row in owner[key])
                or syntax.count(":") != sum(map(len, owner[key]))
            ):
                return None
        return fields

    def range(self, span: Span) -> dict[str, int]:
        lo, hi = span
        return {
            "start_byte": lo,
            "end_byte": hi,
            "start_line": bisect_right(self.starts, lo),
            "end_line": bisect_right(self.starts, hi - 1),
        }

    def valid(self, item: Mapping[str, Any], *, with_column: bool) -> bool:
        lo, hi = item.get("start_byte"), item.get("end_byte")
        if (
            type(lo) is not int
            or type(hi) is not int
            or not 0 <= lo < hi <= len(self.raw)
        ):
            return False
        # The complete stream already decoded. A UTF-8 continuation byte
        # cannot be either boundary of a half-open slice.
        if self.raw[lo] & 0xC0 == 0x80 or (
            hi < len(self.raw) and self.raw[hi] & 0xC0 == 0x80
        ):
            return False
        facts = self.range((lo, hi))
        if with_column:
            start = self.starts[facts["start_line"] - 1]
            facts["column"] = len(self.raw[start:lo].decode()) + 1
        return all(type(item.get(k)) is int and item[k] == v for k, v in facts.items())


def _check_boundary(checks: Checks, ok: bool, source: str, target: str) -> None:
    checks.check("G4", ok, "block_boundary_lost", source, target)
    checks.check("G5", ok, "artifact_semantics_mismatch", source, target)


def check_header(
    checks: Checks, article: ArticleModel, doc: MarkdownEvidence, *, target: str
) -> str:
    fields = doc.metadata()
    metadata = article.metadata
    quality = article.quality
    title = (metadata.title or "").strip()
    required: dict[str, Any] = {
        "source": article.source,
        "has_fulltext": quality.has_fulltext,
        "content_kind": quality.content_kind,
        "has_abstract": quality.has_abstract,
        "token_estimate": quality.token_estimate,
    }
    if metadata.publication_dates:
        required["publication_dates"] = metadata.publication_dates
    if article.acquisition:
        required["acquisition"] = asdict(article.acquisition)
    for label, value in (
        ("title", metadata.title),
        ("authors", ", ".join(metadata.authors)),
        ("journal", metadata.journal),
        ("doi", article.doi),
    ):
        if original := (value or "").strip():
            required[label] = original
    for name, original in required.items():
        same = bool(
            fields
            and type(fields.get(name)) is type(original)
            and fields[name] == original
        )
        checks.check("G2", same, "metadata_mismatch", f"metadata.{name}", target)
        checks.check("G5", same, "artifact_semantics_mismatch", name, target)
    title_line = doc.raw[doc.body_start :].split(b"\n", 1)[0].decode()
    # Only the actual Markdown is entity-encoded. The model and the
    # JSON-valued fields above must still contain the literal spelling.
    heading = title_line[2:]
    visible = markdown_characters(heading)
    valid = title_line.startswith("# ") and visible == (title or "Untitled Article")
    tags = re.findall(r"(?<!\\)</?[a-zA-Z][^<>]*>", heading)
    source_tags = re.findall(r"(?<!\\)</?[a-zA-Z][^<>]*>", title)
    expected_tags = [
        tag
        for tag in source_tags
        if tag.strip("</> ").lower()
        in {"sub", "sup", "i", "b", "em", "strong", "code", "br"}
    ]
    valid &= tags == expected_tags
    # Compare the charged width independently of the visible value. Each
    # literal entity needs a protected ampersand, and non-markup tag-shaped
    # text needs two protected angle brackets. Other expansions cost extra.
    literal_entities = sum(
        markdown_characters(token) != token
        for token in re.findall(r"&[^&;\s]+;", title)
    )
    extra = 4 * literal_entities + 6 * (len(source_tags) - len(expected_tags))
    checks.check("G2", valid, "metadata_mismatch", "title", target)
    checks.check(
        "G5",
        valid and fields == required and len(heading) == len(visible) + extra,
        "artifact_semantics_mismatch",
        "header",
        target,
    )
    return heading


def _links_doi(reference: Reference) -> bool:
    identifier = unquote(reference.canonical_doi or "").casefold()
    for item in walk_content(reference.segments):
        if isinstance(item, Link):
            address = urlsplit(source_link_destination(item.destination))
            if (
                address.scheme == "doi"
                and not (address.netloc or address.query or address.fragment)
                and identifier
                and unquote(address.path).casefold() == identifier
            ):
                return True
            if (
                address.scheme in {"http", "https"}
                and address.hostname in {"doi.org", "dx.doi.org"}
                and "".join(unquote(address.path.lstrip("/")).split()).casefold()
                == identifier
            ):
                return True
    return False


def _check_identifier_markup(
    checks: Checks, reference: Reference, value: str, source: str, target: str
) -> None:
    # Decode the identifier separately. Decoding the Markdown first would
    # make a half-escaped angle pair indistinguishable from a correct pair.
    for inner in re.findall(r"<([^<>]+)>", unquote(reference.canonical_doi or "")):
        for pair in re.finditer(
            r"(<|&lt;)" + re.escape(inner) + r"(>|&gt;)", value, re.I
        ):
            valid = pair[1] == "&lt;" and pair[2] == "&gt;"
            checks.check("G2", valid, "inline_semantics_lost", source, target)
            checks.check("G5", valid, "artifact_semantics_mismatch", source, target)


def check_reference_fields(checks: Checks, article: ArticleModel) -> None:
    """Check the public raw field before any references can be excluded."""
    for index, ref in enumerate(article.references):
        target = f"references[{index}].raw"
        location = (
            ref.segments[0].source.resource_id + ref.segments[0].source.node_path
            if ref.segments
            else "primary"
        )
        probe = Checks()
        _check_identifier_markup(probe, ref, ref.raw, location, target)
        check_blocks(
            probe,
            ref.segments,
            ref.raw,
            target=target,
            registry=article.object_registry,
        )
        consistent = bool(ref.segments) and not probe.issues
        checks.check("G2", consistent, "inline_semantics_lost", location, target)
        checks.check("G4", consistent, "reference_target_mismatch", location, target)


def check_reference(
    checks: Checks,
    reference: Reference,
    value: str,
    *,
    source: str,
    target: str,
    registry: ObjectRegistry | None = None,
    target_path: Path | None = None,
    anchors: set[str] | None = None,
) -> None:
    """The reference text and any appended DOI are distinct facts."""
    _check_identifier_markup(checks, reference, value, source, target)
    if reference.group_intro:
        intro, separator, value = value.partition("\n\n")
        _check_boundary(
            checks, bool(separator) and intro == reference.group_intro, source, target
        )
    bullet = value.startswith("- ")
    value = value.removeprefix("- ")
    marker = re.match(r"\s*(?:\[\d+[a-zA-Z]?\]|\d+[a-zA-Z]?[.)])\s", value)
    _check_boundary(checks, bullet != bool(marker), source, target)
    if reference.segments:
        if reference.rendered_target and not _links_doi(reference):
            body, separator, suffix = value.rpartition(" [DOI](")
            appended = (
                list(markdown_events(separator[1:] + suffix)) if separator else []
            )
            match = appended == [
                ("a", unquote(reference.rendered_target)),
                ("text", "DOI"),
                ("/a", ""),
            ]
            checks.check("G4", match, "reference_target_mismatch", source, target)
            checks.check("G5", match, "artifact_semantics_mismatch", source, target)
            if separator:
                value = body
        check_blocks(
            checks,
            reference.segments,
            value,
            target=target,
            registry=registry,
            target_path=target_path,
            anchors=anchors,
        )
        return
    raw = unquote(reference.raw)
    observed = unquote(value)
    if reference.doi:
        doi = unquote(reference.doi)
        if doi.casefold() not in re.sub(r"\\([^\w\s]|_)", r"\1", raw).casefold():
            observed, separator, link = observed.rpartition(" https://doi.org/")
            match = bool(separator) and link.casefold() == doi.casefold()
            checks.check("G4", match, "reference_target_mismatch", source, target)
            checks.check("G5", match, "artifact_semantics_mismatch", source, target)
    checks.check("G2", observed == raw, "inline_semantics_lost", source, target)
    checks.check("G5", observed == raw, "artifact_semantics_mismatch", source, target)


def _check_list(
    checks: Checks,
    expected: ListBlock,
    text: str,
    target: str,
    registry: ObjectRegistry | None,
    target_path: Path | None,
    anchors: set[str] | None,
) -> list[tuple[Segment, Span]]:
    """Read actual list rows and map indented child blocks to their own bytes."""
    source = expected.source.node_path
    rows: list[list[str]] = []
    for line in text.split("\n"):
        if rows and (not line or line[:1].isspace()):
            rows[-1].append(line)
        else:
            rows.append([line])
    _check_boundary(checks, len(rows) == len(expected.items), source, target)
    plain = not expected.ordered and all(
        label in (None, "•") for label in expected.explicit_markers
    )
    bullet = "+" if text.startswith("+ ") else "-"
    offset = 0
    positions: list[tuple[Segment, Span]] = []
    for n, (row, items) in enumerate(zip(rows, expected.items, strict=False)):
        marker = (
            expected.explicit_markers[n]
            if not plain and expected.explicit_markers
            else None
        )
        prefix = (marker or (f"{n + 1}." if expected.ordered else bullet)) + " "
        indent = len(prefix)
        number = marker and re.fullmatch(r"[0-9]{1,9}[.)]", marker)
        if marker and number and not expected.ordered:
            prefix = bullet + " " + marker[:-1] + "\\" + marker[-1] + " "
            indent = 2
        elif marker and not number and marker not in {"-", "+", "*"}:
            prefix = bullet + " " + prefix
            indent = 2
        valid = row[0].startswith(prefix) and all(
            not line or line.startswith(" " * indent) for line in row[1:]
        )
        _check_boundary(checks, valid, source, target)
        if valid:
            content = "\n".join(
                [row[0][len(prefix) :], *(line[indent:] for line in row[1:])]
            )
            child_spans = check_blocks(
                checks,
                items,
                content,
                target=f"{target}/item-{n + 1}",
                registry=registry,
                target_path=target_path,
                anchors=anchors,
            )
            # Count only indentation bytes actually present in the source file.
            starts = [
                m.end()
                for m, original in zip(
                    re.finditer(b"\n", content.encode()), row[1:], strict=True
                )
                if original
            ]
            base = offset + len(prefix.encode())
            positions.extend(
                (
                    item,
                    (
                        base + lo + indent * bisect_right(starts, lo),
                        base + hi + indent * bisect_right(starts, hi),
                    ),
                )
                for item, (lo, hi) in child_spans
            )
        offset += sum(len(line.encode()) + 1 for line in row)
    return positions


_FENCE = re.compile(
    r"(?P<mark>`{3,}|~{3,})(?P<language>[^\n]*)\n(?P<body>.*?)\n(?P=mark)", re.S
)
_EQUATION_ROW = re.compile(
    r"\$\$\n\\begin\{aligned\}\n(?P<cells>.+?)\n\\end\{aligned\}"
    r"(?:\\tag\{(?P<number>[^{}\n]+)\})?\n\$\$",
    re.S,
)


def _equation(items: tuple[Inline, ...], value: str) -> bool:
    # Formula graphics follow the display in source order. _inspect_uses checks
    # the individual destinations and byte ranges against the selected images.
    fields_only = tuple(
        item
        for item in items
        if not (isinstance(item, ObjectEmbed) and item.role == "formula")
    )
    if count := len(items) - len(fields_only):
        value, *lines = value.rsplit("\n", count)
        if len(lines) != count:
            return False
        for line in lines:
            doc = MarkdownEvidence(line.encode())
            if (
                not line.startswith("![Formula](")
                or (0, len(doc.raw)) not in doc.images
            ):
                return False
        items = fields_only
    match = _EQUATION_ROW.fullmatch(value)
    if not match:
        return False
    number = None
    if (
        items
        and isinstance(items[-1], Text)
        and items[-1].source.role == "formula_label"
    ):
        number = items[-1].value.strip()
        if number.startswith("(") and number.endswith(")"):
            number = number[1:-1]
        items = items[:-1]
    if not items or number != match["number"]:
        return False
    # Consume whole source cells before interpreting separators. A matrix
    # inside one cell may legitimately contain its own alignment ampersands.
    body = match["cells"]
    start = True
    fields = iter(items)
    for item in fields:
        if isinstance(item, Text) and item.source.role == "equation_break":
            if start or not body.startswith(" \\\\\n"):
                return False
            body = body[4:]
            start = True
            continue
        role = item.source.role
        if role in {"equation_join", "equation_suffix"}:
            if start:
                return False
        elif not start:
            if not body.startswith(" & "):
                return False
            body = body[3:]
        start = False
        if isinstance(item, Text) and role == "equation_slot":
            continue
        if isinstance(item, Text) and role in {
            "equation_prefix",
            "equation_join",
            "equation_suffix",
        }:
            prefix = item.value.translate(
                str.maketrans(
                    {
                        **{ch: "\\" + ch for ch in "#$%&_{}"},
                        "\\": r"\textbackslash{}",
                        "~": r"\textasciitilde{}",
                        "^": r"\textasciicircum{}",
                    }
                )
            )
            literal = r"\text{" + prefix + "}"
            if not body.startswith(literal):
                return False
            body = body[len(literal) :]
            if role == "equation_suffix":
                continue
            item = next(fields, None)
        if not isinstance(item, MathInline) or not item.latex.strip():
            return False
        latex = item.latex.strip()
        if not body.startswith(latex):
            return False
        body = body[len(latex) :]
    return not body and not start


def _code_colours(expected: ColoredCodeBlock, value: str) -> bool:
    try:
        root = ElementTree.fromstring(value)
    except ElementTree.ParseError:
        return False
    if root.tag != "pre" or root.attrib or root.text or len(root) != 1:
        return False
    code = root[0]
    if (
        code.tag != "code"
        or code.attrib
        or code.tail
        or len(code) != len(expected.colors)
    ):
        return False
    cursor = len(code.text or "")
    for span, run in zip(code, expected.colors, strict=True):
        if (
            span.tag != "span"
            or len(span)
            or span.attrib != {"style": f"color:{run.color}"}
            or cursor != run.start
            or span.text != expected.text[run.start : run.end]
        ):
            return False
        cursor += len(span.text) + len(span.tail or "")
    return "".join(code.itertext()) == expected.text


def check_block(
    checks: Checks,
    expected: Segment,
    value: str,
    *,
    target: str,
    registry: ObjectRegistry | None = None,
    target_path: Path | None = None,
    anchors: set[str] | None = None,
) -> list[tuple[Segment, Span]]:
    """Compare one visible unit and locate its leaves within the supplied bytes."""
    source = expected.source.node_path
    length = len(value.encode())
    if isinstance(expected, ObjectEmbed):
        _check_object(
            checks,
            registry,
            expected,
            value,
            target=target,
            target_path=target_path,
            anchors=anchors,
        )
    elif isinstance(expected, ColoredCodeBlock):
        valid = _code_colours(expected, value)
        checks.check("G2", valid, "inline_semantics_lost", source, target)
        checks.check("G5", valid, "artifact_semantics_mismatch", source, target)
    elif isinstance(expected, CodeBlock):
        match = _FENCE.fullmatch(value)
        valid = bool(
            match
            and match["language"] == (expected.language or "")
            and match["body"] == expected.text
            and not re.search(rf"^ {{0,3}}{match['mark']}[ \t]*$", match["body"], re.M)
        )
        checks.check("G2", valid, "inline_semantics_lost", source, target)
        checks.check("G5", valid, "artifact_semantics_mismatch", source, target)
    elif isinstance(expected, ListBlock):
        return _check_list(
            checks, expected, value, target, registry, target_path, anchors
        )
    elif expected.source.role == "equation":
        valid = _equation(expected.content, value)
        checks.check("G2", valid, "inline_semantics_lost", source, target)
        _check_boundary(checks, valid, source, target)
    else:
        if expected.source.role == "quote":
            lines = value.split("\n")
            _check_boundary(
                checks, all(line.startswith("> ") for line in lines), source, target
            )
            value = "\n".join(line.removeprefix("> ") for line in lines)
        check_content(
            checks,
            source,
            target,
            rendered_events(expected.content, registry, target_path, anchors),
            markdown_events(value),
            rendered=True,
            preserve_spaces=True,
        )
    return [(expected, (0, length))]


def quote_owner(item: Segment) -> tuple[str, str] | None:
    """Distinguish consecutive paragraphs in one quotation from adjacent quotations."""
    if isinstance(item, Paragraph) and item.source.role == "quote":
        path = re.match(
            r"(.*/(?:blockquote|disp-quote)\[\d+\])(?:/|$)", item.source.node_path
        )
        if path:
            return item.source.resource_id, path[1]
    return None


def _check_quote_join(
    checks: Checks,
    raw: bytes,
    start: int,
    previous: tuple[str, str] | None,
    item: Segment,
    target: str,
) -> tuple[str, str] | None:
    owner = quote_owner(item)
    joined = start >= 3 and raw[start - 3 : start] == b"\n>\n"
    if owner or joined:
        same = owner is not None and owner == previous
        _check_boundary(checks, joined == same, item.source.node_path, target)
    return owner


def _check_list_boundary(checks, item, text, previous, target):
    if isinstance(item, ListBlock) and text.startswith(("- ", "+ ", "* ")):
        # Blank lines alone do not end a CommonMark list with the same marker.
        marker = text[:1]
        _check_boundary(checks, marker != previous, item.source.node_path, target)
        return marker
    return None


def check_blocks(
    checks: Checks,
    expected: Sequence[Segment],
    text: str,
    *,
    target: str,
    registry: ObjectRegistry | None = None,
    target_path: Path | None = None,
    anchors: set[str] | None = None,
) -> list[tuple[Segment, Span]]:
    """Check independent block boundaries in a caption, note or list entry."""
    doc = MarkdownEvidence(text.encode())
    spans = list(doc.blocks())
    source = expected[0].source.node_path if expected else "document"
    positions: list[tuple[Segment, Span]] = []
    cursor = 0
    previous_quote = None
    previous_bullet = None
    for item in expected:
        count = _visible_count(registry, item)
        if cursor + count > len(spans):
            _check_boundary(checks, False, source, target)
            return positions
        start, end = spans[cursor][0], spans[cursor + count - 1][1]
        cursor += count
        previous_quote = _check_quote_join(
            checks, doc.raw, start, previous_quote, item, target
        )
        value = doc.raw[start:end].decode()
        previous_bullet = _check_list_boundary(
            checks, item, value, previous_bullet, target
        )
        children = check_block(
            checks,
            item,
            value,
            target=f"{target}:{start}",
            registry=registry,
            target_path=target_path,
            anchors=anchors,
        )
        positions.extend(
            (child, (start + lo, start + hi)) for child, (lo, hi) in children
        )
    _check_boundary(checks, cursor == len(spans), source, target)
    return positions


def _image_matches(
    registry: ObjectRegistry,
    rep: Representation,
    address: str,
    target_path: Path | None,
) -> bool:
    destination = unquote(address)
    if rep.media_id and rep.media_id in registry.media_files:
        file = Path(registry.media_files[rep.media_id].path)
        if target_path:
            link_path = (target_path.parent / destination).resolve()
            return not Path(destination).is_absolute() and file.resolve() == link_path
        return file == Path(destination)
    location = rep.source_locator
    return any(
        destination == unquote(location[key])
        for key in (
            "url",
            "source_url",
            "download_url",
            "original_url",
            "full_size_url",
            "preview_url",
        )
        if location.get(key)
    )


def check_index_text(
    checks: Checks,
    registry: ObjectRegistry,
    source: PaperObject,
    row: Mapping[str, Any],
    *,
    root: Path,
    include_notes: bool,
) -> None:
    """Match visible object fields and their image links in the root-relative index."""
    target_path = root / "objects.json"
    fields = (
        ("title", source.rich_title),
        ("caption", source.rich_caption),
        ("notes", source.notes if include_notes else ()),
    )
    for key, rich in fields:
        target = "objects.json/" + key
        value = row.get(key)
        if not rich:
            checks.check(
                "G5",
                "notes" not in row
                if key == "notes"
                else key in row and value == getattr(source, key),
                "artifact_semantics_mismatch",
                source.object_id,
                target,
            )
            continue
        if (
            key == "notes"
            and isinstance(value, list)
            and all(isinstance(v, str) for v in value)
        ):
            paragraphs = value
            text = "\n".join(value)
        elif key != "notes" and isinstance(value, str):
            text = value
            paragraphs = [text] if len(rich) == 1 else text.split("\n")
        else:
            checks.issue("G5", "artifact_semantics_mismatch", source.object_id, target)
            continue
        if key == "title":
            check_content(
                checks,
                source.object_id,
                target,
                rendered_events(source.rich_title, registry, target_path, None),
                markdown_events(text),
                rendered=True,
            )
        else:
            segments = source.notes if key == "notes" else source.rich_caption
            _check_boundary(
                checks, len(paragraphs) == len(segments), source.object_id, target
            )
            for segment, paragraph in zip(segments, paragraphs, strict=False):
                check_block(
                    checks,
                    segment,
                    paragraph,
                    registry=registry,
                    target=target,
                    target_path=target_path,
                )
        images = [
            item
            for item in walk_content(rich)
            if isinstance(item, ObjectEmbed)
            and item.role in {"formula", "image", "figure"}
        ]
        if not images:
            continue
        urls = MarkdownEvidence(text.encode()).images.values()
        checks.check(
            "G5",
            len(urls) == len(images),
            "media_evidence_missing",
            source.object_id,
            target,
        )
        for embed, url in zip(images, urls, strict=False):
            child = registry.objects.get(embed.object_id)
            checks.check(
                "G5",
                child is not None
                and any(
                    rep.selected
                    and rep.role == "image"
                    and _image_matches(registry, rep, url, target_path)
                    for rep in child.representations
                ),
                "media_evidence_missing",
                embed.object_id,
                target,
            )


def _caption_heading(item: ObjectEmbed) -> bool:
    return item.role == "table" or (
        item.role == "caption" and item.source.role == "figure_title"
    )


def _check_object(
    checks: Checks,
    registry: ObjectRegistry | None,
    embed: ObjectEmbed,
    value: str,
    *,
    target: str,
    target_path: Path | None = None,
    anchors: set[str] | None = None,
) -> None:
    """Compare one emitted definition with the checked registry, never its offsets."""
    source = embed.source.node_path
    obj = registry.objects.get(embed.object_id) if registry else None
    if obj is None:
        checks.issue("G3", "object_missing", source, target)
        return
    if embed.role == "attachment":
        check_content(
            checks,
            source,
            target,
            rendered_events((embed,), registry, target_path, anchors),
            markdown_events(value),
            rendered=True,
        )
        return
    if embed.role == "table_body":
        from .table_fidelity import check_rendered_table

        part = next((p for p in obj.parts if p.part_id == embed.part_id), None)
        if part is None:
            checks.issue("G3", "table_part_missing", source, target)
        elif not value:
            checks.issue("G3", "table_body_missing", source, target)
        else:
            check_rendered_table(
                checks,
                part,
                value,
                target=target,
                registry=registry,
                anchors=anchors,
                target_path=target_path,
            )
        return
    if embed.role == "note":
        ordinal = embed.source.ordinal
        check_blocks(
            checks,
            obj.notes[ordinal : ordinal + 1]
            if embed.source.role == "table_note"
            else obj.notes,
            value,
            target=target,
            registry=registry,
            target_path=target_path,
            anchors=anchors,
        )
        return
    if _caption_heading(embed):
        events = list(markdown_events(value))
        if obj.label and embed.source.role != "table_title":
            label = [("strong", ""), ("text", obj.label), ("/strong", "")]
            valid = events[:3] == label
            checks.check("G2", valid, "inline_semantics_lost", source, target)
            checks.check("G5", valid, "artifact_semantics_mismatch", source, target)
            events = events[3:]
        title = (
            rendered_events(obj.rich_title, registry, target_path, anchors)
            if obj.rich_title
            else [("text", obj.title or "")]
        )
        check_content(checks, source, target, title, events, rendered=True)
        return
    if embed.role == "caption":
        if embed.source.role == "figure_caption":
            n = embed.source.ordinal
            check_blocks(
                checks,
                obj.rich_caption[n : n + 1],
                value,
                target=target,
                registry=registry,
                target_path=target_path,
                anchors=anchors,
            )
            return
        title = []
        if obj.kind != "table":
            if obj.rich_title:
                title.extend(
                    rendered_events(obj.rich_title, registry, target_path, anchors)
                )
            elif obj.title:
                title.append(("text", obj.title))
        if not title and obj.rich_caption:
            check_blocks(
                checks,
                obj.rich_caption,
                value,
                target=target,
                registry=registry,
                target_path=target_path,
                anchors=anchors,
            )
            return
        if obj.rich_caption and isinstance(obj.rich_caption[0], Paragraph):
            doc = MarkdownEvidence(value.encode())
            first = next(doc.blocks(), (0, 0))
            text = doc.raw[first[0] : first[1]].decode()
            title.append(("text", " "))
            title.extend(
                rendered_events(
                    obj.rich_caption[0].content, registry, target_path, anchors
                )
            )
            remainder = doc.raw[first[1] :].decode().lstrip("\n")
            check_blocks(
                checks,
                obj.rich_caption[1:],
                remainder,
                target=target,
                registry=registry,
                target_path=target_path,
                anchors=anchors,
            )
        else:
            text = value
            if obj.caption:
                title.append(("text", " " + obj.caption))
            if not title:
                title.append(("text", obj.label or ""))
        check_content(
            checks, source, target, title, markdown_events(text), rendered=True
        )
        return
    if embed.role in {"image", "figure", "formula"}:
        doc = MarkdownEvidence(value.encode())
        valid = (0, len(doc.raw)) in doc.images
        checks.check("G3", valid, "representation_missing", source, target)
    else:
        valid = value == (obj.label or obj.title)
    checks.check("G5", valid, "artifact_semantics_mismatch", source, target)


@dataclass(frozen=True, slots=True)
class SectionStart:
    start: int
    section: Section
    owner: str
    parent: str | None


@dataclass(frozen=True, slots=True)
class ObservedUse:
    span: Span
    object_id: str
    role: str
    section_id: str | None
    representation_id: str | None = None
    part_id: str | None = None
    artifact: str = "body.md"
    container_id: str | None = None
    entire_caption: bool = False

    def key(self) -> tuple:
        return (
            self.artifact,
            self.object_id,
            self.role,
            self.representation_id,
            self.part_id,
        )


def _generated(name: str, title: str) -> Section:
    if name == "title":
        return Section(title, 1, name, section_id="article", region="front_matter")
    return Section(title, 2, name, section_id="generated-" + name, region=name)


def _visible_count(registry: ObjectRegistry | None, item: Segment) -> int:
    if isinstance(item, ObjectEmbed) and registry:
        obj = registry.objects.get(item.object_id)
        if obj and item.role == "caption":
            return (
                1
                if item.source.role in {"figure_caption", "figure_title"}
                else max(1, len(obj.rich_caption))
            )
        if obj and item.role == "note":
            return 1 if item.source.role == "table_note" else max(1, len(obj.notes))
    return 1


def only_empty_links(item: Segment) -> bool:
    """An empty citation anchor has identity but contributes no visible block."""
    return (
        isinstance(item, Paragraph)
        and bool(item.content)
        and all(
            isinstance(link, Link)
            and not link.children
            and link.source.role != "anchor"
            for link in item.content
        )
    )


def check_heading(
    checks: Checks,
    section: Section,
    value: str,
    target: str,
    *,
    anchors: set[str] | None = None,
    registry: ObjectRegistry | None = None,
    target_path: Path | None = None,
) -> None:
    source = section.section_id or "section"
    marker, separator, title = value.partition(" ")
    valid = bool(separator) and marker == "#" * section.level
    if section.rich_heading:
        check_content(
            checks,
            source,
            target,
            rendered_events(section.rich_heading, registry, target_path, anchors),
            markdown_events(title),
            rendered=True,
            preserve_spaces=True,
        )
    else:
        valid &= title == section.heading
    checks.check("G4", valid, "section_owner_mismatch", source, target)
    checks.check("G5", valid, "artifact_semantics_mismatch", source, target)


def additional_materials(article: ArticleModel) -> list[PaperObject]:
    """Only attachments without an in-text definition need a generated body bullet."""
    embedded = set()
    for section in article.sections:
        for item in walk_content((*section.rich_heading, *section.segments)):
            if isinstance(item, ObjectEmbed) and item.role == "attachment":
                embedded.add(item.object_id)
            if isinstance(item, Link) and item.target_object_id:
                origin = attachment_origin(item, article.object_registry)
                if origin and origin[0] == "definition":
                    embedded.add(item.target_object_id)
    registry = article.object_registry
    if registry is None:
        return []
    # The binary download list may be empty even for a full reading.
    return [
        obj
        for obj in registry.objects.values()
        if obj.kind in {"attachment", "source_data"} and obj.object_id not in embedded
    ]


def _material_file(
    obj: PaperObject, registry: ObjectRegistry | None, target_path: Path | None
) -> tuple[str, str] | None:
    if registry:
        for rep in obj.representations:
            if rep.role == "attachment_file" and rep.selected:
                if href := attachment_url(registry, rep, target_path):
                    return rep.representation_id, href
    return None


def material_matches(
    text: str,
    obj: PaperObject,
    registry: ObjectRegistry | None,
    *,
    target_path: Path | None = None,
) -> bool:
    """Compare one body bullet with its label, caption and destination."""
    if not text.startswith("- "):
        return False
    if dest := _material_file(obj, registry, target_path):
        label = obj.label or "Supplementary material"
        events = [("a", dest[1]), ("text", label), ("/a", "")]
    else:
        events = [("text", obj.label or obj.title or "")]
    if obj.caption:
        events.append(("text", ": " + obj.caption))
    return normalized(markdown_events(text[2:]), preserve_spaces=True) == normalized(
        events, preserve_spaces=True
    )


def inspect_body(
    checks: Checks,
    article: ArticleModel,
    entries: Mapping[str, RenderDecision],
    doc: MarkdownEvidence,
    *,
    target: str,
    target_path: Path | None = None,
) -> tuple[list[SectionStart], list[ObservedUse]]:
    """Consume the file once in source order. No section or object offsets are inputs."""
    title = check_header(checks, article, doc, target=target)
    anchors = set(doc.anchors)
    blocks = list(doc.blocks())
    sections: list[SectionStart] = []
    uses: list[ObservedUse] = []
    cursor = 0

    def take(source: str, count: int = 1) -> tuple[Span, str]:
        nonlocal cursor
        if cursor + count > len(blocks):
            checks.issue("G2", "block_missing", source, target)
            checks.issue("G5", "artifact_semantics_mismatch", source, target)
            cursor = len(blocks)
            return (len(doc.raw), len(doc.raw)), ""
        span = blocks[cursor][0], blocks[cursor + count - 1][1]
        cursor += count
        return span, doc.raw[span[0] : span[1]].decode()

    def visible_owner(source_id: str | None) -> str | None:
        # A missing first section can be represented by an earlier visible
        # continuation. Only sections encountered in this file count.
        if source_id:
            for mark in reversed(sections):
                if source_id in (mark.section.section_id, mark.section.continuation_of):
                    return mark.owner
        return None

    def begin(section: Section) -> str:
        key = section.section_id or ""
        owner = visible_owner(section.continuation_of) or key
        parent = visible_owner(section.parent_id)
        if parent == owner:
            parent = None
        start = blocks[cursor][0] if cursor < len(blocks) else len(doc.raw)
        sections.append(SectionStart(start, section, owner, parent))
        if section.heading or section.rich_heading:
            span, text = take(key)
            check_heading(
                checks,
                section,
                text,
                target,
                anchors=anchors,
                registry=article.object_registry,
                target_path=target_path,
            )
            if section.kind == "floating_box" and article.object_registry:
                for box in article.object_registry.objects.values():
                    if (
                        box.kind != "box"
                        or box.source_anchor != section.source_selector
                    ):
                        continue
                    for rep in box.representations:
                        if rep.role == "structured_markdown":
                            uses.append(
                                ObservedUse(
                                    span,
                                    box.object_id,
                                    "definition",
                                    owner,
                                    rep.representation_id,
                                )
                            )
            if section.rich_heading:
                uses.extend(
                    _inspect_uses(
                        checks,
                        article,
                        tuple(section.rich_heading),
                        doc,
                        span,
                        owner,
                        target,
                        target_path,
                    )
                )
        return owner

    def selected(source: str) -> bool:
        decision = entries.get(source)
        return bool(decision and decision.selected)

    begin(_generated("title", title))
    if selected("abstract/0"):
        begin(_generated("abstract", "Abstract"))
        abstract = article.metadata.abstract or ""
        _, text = take("abstract/0", len(abstract.split("\n\n")))
        checks.check("G2", text == abstract, "metadata_mismatch", "abstract", target)
        checks.check(
            "G5", text == abstract, "artifact_semantics_mismatch", "abstract", target
        )
    for section in article.sections:
        sid = section.section_id
        retained = [
            (f"{sid}/{n}", item)
            for n, item in enumerate(section.segments)
            if selected(f"{sid}/{n}")
        ]
        visible = [
            (source, item) for source, item in retained if not only_empty_links(item)
        ]
        heading_kept = (section.heading or section.rich_heading) and (
            retained or selected(f"{sid}/heading")
        )
        if not visible and not heading_kept:
            continue
        owner = begin(section)
        previous_quote = None
        previous_bullet = None
        for source, item in visible:
            span, text = take(source, _visible_count(article.object_registry, item))
            location = f"{target}:{span[0]}"
            previous_quote = _check_quote_join(
                checks, doc.raw, span[0], previous_quote, item, location
            )
            previous_bullet = _check_list_boundary(
                checks, item, text, previous_bullet, location
            )
            children = check_block(
                checks,
                item,
                text,
                target=location,
                registry=article.object_registry,
                target_path=target_path,
                anchors=anchors,
            )
            for child, (lo, hi) in children:
                uses.extend(
                    _inspect_uses(
                        checks,
                        article,
                        child,
                        doc,
                        (span[0] + lo, span[0] + hi),
                        owner,
                        location,
                        target_path,
                    )
                )

    materials = [
        row for row in entries.values() if row.group == "supplementary" and row.selected
    ]
    if materials:
        owner = begin(_generated("supplementary", "Supplementary Materials"))
        objects = additional_materials(article)
        for material in materials:
            index = int(material.source.rsplit("/", 1)[1])
            span, text = take(material.source)
            if not 0 <= index < len(objects):
                checks.issue(
                    "G5", "artifact_semantics_mismatch", material.source, target
                )
                continue
            obj = objects[index]
            checks.check(
                "G5",
                material_matches(
                    text, obj, article.object_registry, target_path=target_path
                ),
                "artifact_semantics_mismatch",
                obj.object_id,
                target,
            )
            if dest := _material_file(obj, article.object_registry, target_path):
                mark = next(_within(doc.link_spans, span), None)
                if mark is None or mark[0] != span[0] + 2:
                    checks.issue("G5", "occurrence_missing", obj.object_id, target)
                else:
                    uses.append(
                        ObservedUse(mark, obj.object_id, "attachment", owner, dest[0])
                    )
    references = [
        (f"references/{n}", ref)
        for n, ref in enumerate(article.references)
        if selected(f"references/{n}")
    ]
    if references:
        description = (
            f"References ({len(article.references)} total, showing {len(references)})"
        )
        owner = begin(_generated("references", description))
        for source, ref in references:
            count = len(ref.segments) or len(ref.raw.split("\n\n"))
            first = cursor + int(bool(ref.group_intro))
            _, text = take(source, count + int(bool(ref.group_intro)))
            check_reference(
                checks,
                ref,
                text,
                source=source,
                target=target,
                registry=article.object_registry,
                target_path=target_path,
                anchors=anchors,
            )
            for item, span in zip(ref.segments, blocks[first:cursor], strict=False):
                uses.extend(
                    _inspect_uses(
                        checks, article, item, doc, span, owner, target, target_path
                    )
                )
    if doc.anchors or any(link.startswith("#elsevier-") for link in doc.links.values()):
        valid = len(anchors) == len(doc.anchors) and all(
            unquote(link[1:]) in anchors
            for link in doc.links.values()
            if link.startswith("#elsevier-")
        )
        checks.check("G4", valid, "reference_target_mismatch", "anchors", target)
        checks.check("G5", valid, "artifact_semantics_mismatch", "anchors", target)
    if cursor < len(blocks):
        checks.issue(
            "G2", "block_duplicated", "unexpected", f"{target}:{blocks[cursor][0]}"
        )
        checks.issue("G5", "artifact_semantics_mismatch", "unexpected", target)
    return sections, uses


def _within(spans: Sequence[Span], block: Span) -> Iterator[Span]:
    start = bisect_left(spans, (block[0], 0))
    end = bisect_left(spans, (block[1], 0))
    yield from spans[start:end]


def _embedded_items(article: ArticleModel, item: ObjectEmbed):
    registry = article.object_registry
    obj = registry.objects.get(item.object_id) if registry else None
    if not obj:
        return
    if item.role == "table_body":
        for part in obj.parts:
            if part.part_id == item.part_id:
                for group in part.groups:
                    for row in group.rows:
                        for cell in row:
                            yield from walk_content(cell.content)
    elif _caption_heading(item):
        yield from walk_content(obj.rich_title)
    elif item.role == "note":
        n = item.source.ordinal
        yield from walk_content(
            obj.notes[n : n + 1] if item.source.role == "table_note" else obj.notes
        )
    elif item.role == "caption":
        if item.source.role == "figure_caption":
            n = item.source.ordinal
            yield from walk_content(obj.rich_caption[n : n + 1])
            return
        if obj.kind != "table":
            yield from walk_content(obj.rich_title)
        yield from walk_content(obj.rich_caption)


def component_items(
    article: ArticleModel,
    item: Segment | tuple[Inline, ...],
    parents: tuple[str, ...] = (),
) -> Iterator[tuple[Segment | Inline, str | None]]:
    """Follow definitions inside source fields without following cross-references."""
    for child in walk_content(item if isinstance(item, tuple) else (item,)):
        yield child, parents[-1] if parents else None
        if isinstance(child, ObjectEmbed) and child.object_id not in parents:
            owners = (*parents, child.object_id)
            for nested in _embedded_items(article, child):
                if isinstance(nested, ObjectEmbed):
                    yield from component_items(article, nested, owners)
                else:
                    yield nested, child.object_id


def viewer_representation(
    registry: ObjectRegistry | None, object_id: str, destination: str
) -> str | None:
    """A link to a figure anchor cannot stand in for its separate viewer URL."""
    if registry is None or (obj := registry.objects.get(object_id)) is None:
        return None
    for rep in obj.representations:
        if rep.role == "viewer_entry" and (url := rep.source_locator.get("url")):
            expected = urljoin(registry.source_url, url).replace(" ", "%20")
            if (
                urljoin(registry.source_url, destination).replace(" ", "%20")
                == expected
            ):
                return rep.representation_id
    return None


def _inspect_uses(
    checks: Checks,
    article: ArticleModel,
    item: Segment | tuple[Inline, ...],
    doc: MarkdownEvidence,
    span: Span,
    owner: str,
    target: str,
    target_path: Path | None,
) -> Iterator[ObservedUse]:
    registry = article.object_registry
    if not registry:
        return
    # A figure caption can itself consist of a single child definition.
    # Other nested content must have a proper subrange of its parent field.
    sole = None
    if isinstance(item, ObjectEmbed) and item.role == "caption":
        parent = registry.objects.get(item.object_id)
        if parent and item.source.role == "figure_caption":
            n = item.source.ordinal
            part = parent.rich_caption[n : n + 1]
            if part and isinstance(part[0], ObjectEmbed):
                sole = part[0]
    tables = _within(doc.tables, span)
    links = _within(doc.link_spans, span)
    images = _within(doc.image_spans, span)
    formulas = None
    ordinal = 0
    for child, container in component_items(article, item):
        if isinstance(child, ObjectEmbed) and child.role == "table_body":
            obj = registry.objects.get(child.object_id)
            position = next(tables, None)
            rep = next(
                (
                    r
                    for r in (obj.representations if obj else ())
                    if r.part_id == child.part_id and r.role == "structured_markdown"
                ),
                None,
            )
            if not position or (container is None and position != span):
                checks.issue("G3", "table_body_missing", child.object_id, target)
            if not rep:
                checks.issue("G3", "representation_missing", child.object_id, target)
            elif position:
                yield ObservedUse(
                    position,
                    child.object_id,
                    "table_body",
                    owner,
                    rep.representation_id,
                    child.part_id,
                    container_id=container,
                )
        elif isinstance(child, ObjectEmbed) and child.role in {
            "caption",
            "table",
            "note",
            "box",
        }:
            role = (
                "caption"
                if _caption_heading(child)
                else {"caption": "description", "note": "note"}.get(
                    child.role, "definition"
                )
            )
            field = span
            if child.role == "table" and child.source.role == "table_title":
                # A source DOI is on the leading label. The object title
                # begins after its closed emphasis and separating space.
                label = next(_within(doc.link_spans, span), None)
                if (
                    not label
                    or doc.raw[span[0] : label[0]] != b"**"
                    or doc.raw[label[1] : label[1] + 3] != b"** "
                    or label[1] + 3 >= span[1]
                ):
                    checks.issue("G5", "occurrence_invalid", child.object_id, target)
                    continue
                field = label[1] + 3, span[1]
            representation_id = None
            obj = registry.objects.get(child.object_id)
            if obj and obj.kind == "figure" and child.source.role == "figure_caption":
                representation_id = next(
                    (
                        r.representation_id
                        for r in obj.representations
                        if r.role == "structured_markdown"
                    ),
                    None,
                )
            yield ObservedUse(
                field,
                child.object_id,
                role,
                owner,
                representation_id,
                container_id=container,
                entire_caption=child is sole,
            )
        elif isinstance(child, Link):
            if not child.children or not child.destination:
                continue
            origin = attachment_origin(child, registry)
            if (
                not origin
                and child.destination.startswith("#elsevier-")
                and unquote(child.destination[1:]) not in doc.anchors
            ):
                continue
            link = next(links, None)
            if child.target_object_id:
                if link is None:
                    checks.issue(
                        "G5", "occurrence_missing", child.target_object_id, target
                    )
                elif origin and origin[0] == "definition":
                    yield ObservedUse(
                        link,
                        child.target_object_id,
                        "attachment",
                        owner,
                        origin[1].representation_id,
                    )
                else:
                    yield ObservedUse(
                        link,
                        child.target_object_id,
                        "cross_reference",
                        owner,
                        viewer_representation(
                            registry, child.target_object_id, doc.links[link]
                        ),
                    )
        elif isinstance(child, MathInline):
            if child.formula_object_id:
                if formulas is None:
                    formulas = doc.formulas(span)
                obj = registry.objects.get(child.formula_object_id)
                expressions = [
                    rep.representation_id
                    for rep in (obj.representations if obj else ())
                    if rep.role == "structured_markdown" and rep.selected
                ]
                checks.check(
                    "G3",
                    len(expressions) == 1,
                    "representation_missing",
                    child.formula_object_id,
                    target,
                )
                if ordinal >= len(formulas):
                    checks.issue(
                        "G5", "occurrence_missing", child.formula_object_id, target
                    )
                elif len(expressions) == 1:
                    yield ObservedUse(
                        formulas[ordinal],
                        child.formula_object_id,
                        "definition",
                        owner,
                        expressions[0],
                        container_id=container,
                    )
            ordinal += 1
        elif isinstance(child, ObjectEmbed) and child.role in {
            "image",
            "figure",
            "formula",
            "attachment",
        }:
            attachment = child.role == "attachment"
            position = next(links if attachment else images, None)
            role = "attachment_file" if attachment else "image"
            obj = registry.objects.get(child.object_id)
            rep = (
                next(
                    (r for r in obj.representations if r.role == role and r.selected),
                    None,
                )
                if obj
                else None
            )
            if position is None or rep is None:
                checks.issue("G3", "representation_missing", child.object_id, target)
                checks.issue("G5", "occurrence_missing", child.object_id, target)
                continue
            if attachment:
                yield ObservedUse(
                    position,
                    child.object_id,
                    "attachment",
                    owner,
                    rep.representation_id,
                )
                continue
            label = table_vector_label(registry, child)
            if label:
                matched = doc.vector_labels.get(position) == label
            else:
                matched = position in doc.images and _image_matches(
                    registry, rep, doc.images[position], target_path
                )
                if rep.source_locator.get("background_color"):
                    alts = re.findall(rb'\salt="([^"]*)"', doc.raw[slice(*position)])
                    matched &= (
                        len(alts) == 1 and unescape(alts[0].decode()) == obj.source_alt
                    )
            checks.check(
                "G5",
                matched,
                "media_evidence_missing",
                child.object_id,
                target,
            )
            yield ObservedUse(
                position,
                child.object_id,
                "inline_media",
                owner,
                rep.representation_id,
                container_id=container,
                entire_caption=child is sole,
            )
