"""Markdown normalization and inline text helpers."""

from __future__ import annotations

import html
import re
import urllib.parse
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from ..common_patterns import EXTENDED_DATA_LABEL, INLINE_WHITESPACE_PATTERN
from ..markdown.inline_tokens import MARKDOWN_ENTITY_PATTERN
from ..markdown.math import protect_markdown_math, restore_markdown_math
from ..utils import normalize_text, safe_text, strip_html_tags

MARKDOWN_FENCE_PATTERN = re.compile(r"^\s*(```+|~~~+)")


MARKDOWN_TABLE_RULE_PATTERN = re.compile(r"^\s*[-+:| ]{3,}\s*$")


MARKDOWN_LIST_MARKER_PATTERN = re.compile(r"^(\s{0,3}(?:[-*+]|\d+[.)])\s+)(.*)$")

ABSTRACT_PREFIX_VOCAB = ("Abstract", "Summary")
_ABSTRACT_PREFIX_TITLE_CASE_PATTERN = "|".join(
    f"[{token[0].upper()}{token[0].lower()}]{re.escape(token[1:])}"
    for token in ABSTRACT_PREFIX_VOCAB
)
_ABSTRACT_PREFIX_PATTERN = "|".join(re.escape(token) for token in ABSTRACT_PREFIX_VOCAB)

ABSTRACT_PREFIX_PATTERN = re.compile(
    rf"^(?:{_ABSTRACT_PREFIX_TITLE_CASE_PATTERN})\b[:.\-\s]+(?=[A-Z])"
)


INLINE_HTML_TAG_PATTERN = re.compile(r"</?(?:sub|sup|br)\b[^>]*>", flags=re.IGNORECASE)


INLINE_MARKDOWN_ABSTRACT_PREFIX_PATTERN = re.compile(
    rf"^\*\*(?:{_ABSTRACT_PREFIX_PATTERN})\.?\*\*\s*",
    re.IGNORECASE,
)


MARKDOWN_ABSTRACT_PREFIX_PATTERN = re.compile(
    rf"^(?:\*\*|__)(?:{_ABSTRACT_PREFIX_TITLE_CASE_PATTERN})\.?(?:\*\*|__)\s*"
)


@dataclass(frozen=True)
class MarkdownImageMatch:
    start: int
    end: int
    alt: str
    url: str
    title: str
    attrs: str
    text: str


_MARKDOWN_BLOCK_IMAGE_ALT_PATTERN = rf"fig(?:ure)?\.?|(?:{re.escape(EXTENDED_DATA_LABEL)}|supplementary)?\s*table|supplementary\s+fig(?:ure)?\.?"

MARKDOWN_BLOCK_IMAGE_ALT_PATTERN = re.compile(
    rf"^\s*(?:{_MARKDOWN_BLOCK_IMAGE_ALT_PATTERN})\b",
    flags=re.IGNORECASE,
)


MARKDOWN_STANDALONE_IMAGE_ALT_PATTERN = re.compile(
    rf"^\s*(?:{_MARKDOWN_BLOCK_IMAGE_ALT_PATTERN}|formula|equation)\b",
    flags=re.IGNORECASE,
)


TABLE_LIKE_FIGURE_ASSET_PATTERN = re.compile(
    r"^(?:supplementary\s+)?table\s+\d+[A-Za-z]?\b",
    flags=re.IGNORECASE,
)


NATURE_TABLE_LIKE_FIGURE_ASSET_PATTERN = re.compile(
    rf"^{re.escape(EXTENDED_DATA_LABEL)}\s+table\s+\d+[A-Za-z]?\b",
    flags=re.IGNORECASE,
)


NUMBERED_REFERENCE_PATTERN = re.compile(r"^\s*(?:\[\d+[A-Za-z]?\]|\d+[A-Za-z]?[.)])\s+")


SLASH_RUN_PATTERN = re.compile(r"/+")


CANONICAL_MATCH_NON_WORD_PATTERN = re.compile(r"[\W_]+", flags=re.UNICODE)


INLINE_HTML_NEWLINE_WHITESPACE_PATTERN = re.compile(r"\s*\n\s*")


INLINE_HTML_BR_WHITESPACE_PATTERN = re.compile(
    r"\s*(<br\s*/?>)\s*", flags=re.IGNORECASE
)


INLINE_HTML_OPEN_SUBSUP_WHITESPACE_PATTERN = re.compile(
    r"\s*<(sub|sup)>\s*", flags=re.IGNORECASE
)


INLINE_HTML_CLOSE_SUBSUP_WHITESPACE_PATTERN = re.compile(
    r"\s+</(sub|sup)>", flags=re.IGNORECASE
)


INLINE_HTML_BEFORE_SUBSUP_PATTERN = re.compile(
    r"\s+(<(?:sub|sup)>)", flags=re.IGNORECASE
)


INLINE_HTML_AFTER_SUBSUP_NEWLINE_PATTERN = re.compile(
    r"(</(?:sub|sup)>)\s*\n\s*", flags=re.IGNORECASE
)


INLINE_HTML_AFTER_SUBSUP_PUNCT_PATTERN = re.compile(
    r"(</(?:sub|sup)>)\s+([,.;:%\]\}\+\)])", flags=re.IGNORECASE
)


def image_reference_candidates(value: str | None) -> set[str]:
    normalized = normalize_text(value).strip("<>")
    if not normalized:
        return set()

    parsed = urllib.parse.urlsplit(normalized)
    path = parsed.path or normalized
    candidates = {
        normalized,
        path,
        urllib.parse.unquote(normalized),
        urllib.parse.unquote(path),
    }
    cleaned: set[str] = set()
    for candidate in candidates:
        text = normalize_text(candidate).replace("\\", "/")
        text = SLASH_RUN_PATTERN.sub("/", text).strip()
        text = text.removeprefix("./")
        if text:
            cleaned.add(text)
            cleaned.add(text.lstrip("/"))
    return cleaned


def image_reference_basename(value: str) -> str:
    return value.rstrip("/").rsplit("/", 1)[-1]


def image_references_match(left: set[str], right: set[str]) -> bool:
    if left & right:
        return True
    for left_item in left:
        for right_item in right:
            if left_item.endswith(f"/{right_item}") or right_item.endswith(
                f"/{left_item}"
            ):
                return True
    left_basenames = {
        image_reference_basename(item)
        for item in left
        if image_reference_basename(item)
    }
    right_basenames = {
        image_reference_basename(item)
        for item in right
        if image_reference_basename(item)
    }
    return bool(left_basenames & right_basenames)


def _find_balanced_markdown_delimiter(
    text: str, start: int, opener: str, closer: str
) -> int:
    depth = 1
    index = start + 1
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return -1


def _split_markdown_image_destination(raw_destination: str) -> tuple[str, str]:
    destination = raw_destination.strip()
    if not destination:
        return "", ""
    if destination.startswith("<"):
        close_index = destination.find(">")
        if close_index > 0:
            url = destination[1:close_index]
            title = destination[close_index + 1 :].strip()
            return url, title
    match = re.match(
        r"(?P<url>\S+)(?:\s+(?P<title>.*))?\s*$", destination, flags=re.DOTALL
    )
    if match is None:
        return destination, ""
    return match.group("url") or "", (match.group("title") or "").strip()


def _parse_markdown_image_at(text: str, start: int) -> MarkdownImageMatch | None:
    if not text.startswith("![", start):
        return None

    alt_open = start + 1
    alt_close = _find_balanced_markdown_delimiter(text, alt_open, "[", "]")
    if alt_close < 0:
        return None
    if alt_close + 1 >= len(text) or text[alt_close + 1] != "(":
        return None

    destination_open = alt_close + 1
    destination_close = _find_balanced_markdown_delimiter(
        text, destination_open, "(", ")"
    )
    if destination_close < 0:
        return None

    attrs = ""
    end = destination_close + 1
    attr_probe = end
    while attr_probe < len(text) and text[attr_probe] in " \t":
        attr_probe += 1
    if attr_probe < len(text) and text[attr_probe] == "{":
        attr_close = text.find("}", attr_probe + 1)
        if attr_close >= 0 and "\n" not in text[attr_probe : attr_close + 1]:
            attrs = text[attr_probe : attr_close + 1]
            end = attr_close + 1

    url, title = _split_markdown_image_destination(
        text[destination_open + 1 : destination_close]
    )
    return MarkdownImageMatch(
        start=start,
        end=end,
        alt=text[alt_open + 1 : alt_close],
        url=url,
        title=title,
        attrs=attrs,
        text=text[start:end],
    )


def replace_markdown_image_url(image: MarkdownImageMatch, url: str) -> str:
    """Replace only the destination, retaining verbatim alt/title/attributes."""
    destination_start = len(image.alt) + 4  # ![alt](
    start = image.text.index(image.url, destination_start)
    return image.text[:start] + url + image.text[start + len(image.url) :]


_CODE_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")


def markdown_lines(
    lines: list[str], *, offset: int = 0
) -> Iterator[tuple[int, str | None]]:
    fence = ""
    in_pre = False
    for line_number, raw_line in enumerate(lines, offset + 1):
        line = raw_line.removesuffix("\r")
        if in_pre or (not fence and line.lstrip().startswith("<pre><code>")):
            in_pre = "</code></pre>" not in line
            yield line_number, None
            continue
        marker = _CODE_FENCE.fullmatch(line)
        if fence:
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = ""
            yield line_number, None
        elif marker and (marker[1][0] == "~" or "`" not in marker[2]):
            fence = marker[1]
            yield line_number, None
        else:
            yield line_number, line


def iter_markdown_images(markdown_text: str) -> Iterator[MarkdownImageMatch]:
    text = str(markdown_text or "")
    index = 0
    while index < len(text):
        start = text.find("![", index)
        if start < 0:
            return
        match = _parse_markdown_image_at(text, start)
        if match is None:
            index = start + 2
            continue
        yield match
        index = match.end


def replace_markdown_images(
    markdown_text: str,
    replace: Callable[[MarkdownImageMatch], str],
) -> str:
    text = str(markdown_text or "")
    pieces: list[str] = []
    cursor = 0
    for image in iter_markdown_images(text):
        pieces.append(text[cursor : image.start])
        pieces.append(replace(image))
        cursor = image.end
    if cursor == 0:
        return text
    pieces.append(text[cursor:])
    return "".join(pieces)


def markdown_image_fullmatch(markdown_text: str) -> MarkdownImageMatch | None:
    text = str(markdown_text or "")
    image = _parse_markdown_image_at(text, 0)
    if image is not None and image.end == len(text):
        return image
    return None


def source_image_matches(
    images: Iterable[MarkdownImageMatch],
    descriptors: Iterable[tuple[str | None, str | None, str | None, set[str]]],
) -> dict[int, int | None]:
    """Map exact rendered destinations to objects, disambiguating labels and source order."""
    from collections import defaultdict

    from ..markdown.images import short_image_alt

    by_reference = defaultdict(list)
    labels = []
    keys = []
    for index, (kind, heading, key, references) in enumerate(descriptors):
        labels.append({short_image_alt(kind, heading), heading})
        keys.append(key)
        for reference in references:
            by_reference[reference].append(index)

    occurrences: dict[int, list[int]] = defaultdict(list)
    ambiguous = set()
    allowed: dict[int, list[int]] = {}
    matches: dict[int, int | None] = {}
    for image in images:
        candidates = by_reference.get(image.url, [])
        if not candidates:
            continue
        named = [i for i in candidates if image.alt in labels[i]]
        allowed[image.start] = named or candidates
        matches[image.start] = (
            allowed[image.start][0] if len(allowed[image.start]) == 1 else None
        )
        for i in candidates:
            occurrences[i].append(image.start)
        if len(candidates) > 1:
            ambiguous.add(tuple(candidates))

    for indices in ambiguous:
        if not all(keys[i] for i in indices):
            continue
        # A sibling may already have its own local path in the persisted body.
        starts = sorted({start for i in indices for start in occurrences[i]})
        if len(indices) == len(starts) and all(
            i in allowed[start] for i, start in zip(indices, starts, strict=True)
        ):
            matches.update(zip(starts, indices, strict=True))
    return matches


def normalize_markdown_text(value: str | None) -> str:
    text, protected = protect_markdown_math(value or "")
    protected = {
        key: _collapse_display_math_padding(math) for key, math in protected.items()
    }
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    normalized_lines: list[str] = []
    in_fence = False
    blank_run = 0
    for raw_line in text.split("\n"):
        line = raw_line.rstrip()
        if MARKDOWN_FENCE_PATTERN.match(line):
            normalized_lines.append(line.strip())
            in_fence = not in_fence
            blank_run = 0
            continue

        if in_fence or should_preserve_markdown_line(line):
            normalized_line = line
        else:
            normalized_line = normalize_markdown_prose_line(line)

        if normalized_line:
            normalized_lines.append(normalized_line)
            blank_run = 0
            continue

        if in_fence or blank_run < 2:
            normalized_lines.append("")
        blank_run += 1

    normalized = "\n".join(normalized_lines).strip()
    normalized = _collapse_display_math_padding(normalized)
    normalized = _normalize_markdown_image_block_boundaries(normalized)
    return restore_markdown_math(normalized, protected)


def _is_block_markdown_image_alt(alt_text: str) -> bool:
    return bool(MARKDOWN_BLOCK_IMAGE_ALT_PATTERN.match(normalize_text(alt_text)))


def _is_standalone_markdown_image_alt(alt_text: str) -> bool:
    return bool(MARKDOWN_STANDALONE_IMAGE_ALT_PATTERN.match(normalize_text(alt_text)))


def _is_standalone_markdown_image_line(line: str) -> bool:
    match = markdown_image_fullmatch(line.strip())
    return bool(match and _is_standalone_markdown_image_alt(match.alt))


def _split_markdown_image_adjacency_line(line: str) -> list[str]:
    # Images inside pipe table cells are inline content; splitting them into
    # blocks destroys both the row and its panel/column coordinates.
    if line.strip().startswith("|") and line.strip().endswith("|"):
        return [line]
    matches = list(iter_markdown_images(line))
    if not matches:
        return [line]

    stripped = line.strip()
    if markdown_image_fullmatch(stripped):
        return [line]

    split_required = False
    for match in matches:
        prefix = line[: match.start]
        suffix = line[match.end :]
        if _is_block_markdown_image_alt(match.alt):
            split_required = True
            break
        if (
            _is_standalone_markdown_image_alt(match.alt)
            and re.search(
                r"\b(?:equation|formula)\b", normalize_text(prefix), flags=re.IGNORECASE
            )
            and not normalize_text(suffix)
        ):
            split_required = True
            break
        if normalize_text(prefix).endswith("$$") or normalize_text(suffix).startswith(
            "$$"
        ):
            split_required = True
            break
    if not split_required:
        return [line]

    pieces: list[str] = []
    list_match = re.match(r"^([ \t]*(?:[-*+]|\d+[.)])[ \t]+)", line)
    if list_match:
        indent = " " * len(list_match[1])
    else:
        indent = line[: len(line) - len(line.lstrip())]
    cursor = 0
    for match in matches:
        prefix = line[cursor : match.start]
        if normalize_text(prefix):
            pieces.append(prefix.rstrip() if cursor == 0 else indent + prefix.strip())
        if (
            list_match
            and cursor == 0
            and not line[len(list_match[1]) : match.start].strip()
        ):
            # An image can itself be the first block of a list item.
            pieces[-1] = list_match[1] + match.text
        else:
            pieces.append(indent + match.text)
        cursor = match.end
    suffix = line[cursor:]
    if normalize_text(suffix):
        pieces.append(indent + suffix.strip())
    return pieces or [line]


def _normalize_markdown_image_block_boundaries(text: str) -> str:
    if not text:
        return ""

    split_lines: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if MARKDOWN_FENCE_PATTERN.match(line):
            split_lines.append(line.strip())
            in_fence = not in_fence
            continue
        if in_fence:
            split_lines.append(line)
            continue
        split_lines.extend(_split_markdown_image_adjacency_line(line))

    bounded_lines: list[str] = []
    for index, line in enumerate(split_lines):
        if _is_standalone_markdown_image_line(line):
            if bounded_lines and bounded_lines[-1].strip():
                bounded_lines.append("")
            bounded_lines.append(line.rstrip())
            next_line = split_lines[index + 1] if index + 1 < len(split_lines) else ""
            if normalize_text(next_line):
                bounded_lines.append("")
            continue
        bounded_lines.append(line)

    return "\n".join(bounded_lines).strip()


def _collapse_display_math_padding(text: str) -> str:
    if not text:
        return ""

    collapsed_lines: list[str] = []
    math_lines: list[str] = []
    in_fence = False
    in_display_math = False

    for raw_line in text.split("\n"):
        line = raw_line
        if MARKDOWN_FENCE_PATTERN.match(line):
            if in_display_math:
                math_lines.append(line)
                continue
            collapsed_lines.append(line.strip())
            in_fence = not in_fence
            continue

        if not in_fence and line.strip() == "$$":
            if in_display_math:
                while math_lines and not math_lines[-1].strip():
                    math_lines.pop()
                collapsed_lines.extend(math_lines)
                collapsed_lines.append(line)
                math_lines = []
                in_display_math = False
            else:
                collapsed_lines.append(line)
                math_lines = []
                in_display_math = True
            continue

        if in_display_math:
            if not math_lines and not line.strip():
                continue
            math_lines.append(line)
            continue

        collapsed_lines.append(line)

    if in_display_math:
        collapsed_lines.extend(math_lines)

    return "\n".join(collapsed_lines).strip("\r\n")


def should_preserve_markdown_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if line.startswith(("    ", "\t")):
        return True
    if stripped.startswith("|") or stripped.endswith("|"):
        return True
    return bool(MARKDOWN_TABLE_RULE_PATTERN.match(stripped))


def normalize_markdown_prose_line(line: str) -> str:
    expanded = line.replace("\xa0", " ")
    list_match = MARKDOWN_LIST_MARKER_PATTERN.match(expanded)
    if list_match:
        marker, body = list_match.groups()
        body = INLINE_WHITESPACE_PATTERN.sub(" ", body).strip()
        return f"{marker}{body}" if body else marker.rstrip()

    leading_match = re.match(r"^\s*", expanded)
    leading = leading_match.group(0) if leading_match else ""
    body = INLINE_WHITESPACE_PATTERN.sub(" ", expanded[len(leading) :]).strip()
    if not body:
        return ""
    return f"{leading}{body}" if leading else body


def strip_markdown_images(text: str) -> str:
    stripped = replace_markdown_images(text, lambda _image: "")
    return normalize_markdown_text(stripped)


def _canonical_match_text(value: str) -> str:
    return CANONICAL_MATCH_NON_WORD_PATTERN.sub("", normalize_text(value).lower())


def normalize_authors(value: Any, *, decoded: bool = False) -> list[str]:
    if isinstance(value, str):
        value = re.split(r"\s*;\s*|\s*,\s*", value)
    if not isinstance(value, list):
        return []
    name = safe_text if decoded else normalize_inline_html_text
    return [author for item in value if (author := name(item))]


def normalize_abstract_text(value: Any) -> str:
    text = normalize_inline_html_text(value)
    if not text:
        return ""
    text = MARKDOWN_ABSTRACT_PREFIX_PATTERN.sub("", text, count=1).lstrip()
    return ABSTRACT_PREFIX_PATTERN.sub("", text, count=1).lstrip()


def normalize_inline_html_text(value: Any) -> str:
    return _inline_html_spacing(html.unescape(safe_text(value)))


def normalize_document_title(value: Any) -> str:
    """The inline reader preserves literal tags and entity names in titles."""
    text = re.sub(
        r"&lt;(/?(?:sub|sup|i|b|em|strong|code|br)\s*/?)&gt;",
        r"\\<\1\\>",
        safe_text(value),
        flags=re.I,
    )
    # HTML's permissive decoder also treats the start of e.g. '&notin' as
    # a symbol. Only complete references can originate from the inline writer.
    text = MARKDOWN_ENTITY_PATTERN.sub(
        lambda m: (
            html.unescape(m[0])
            if m[1].startswith("#") or m[1] in html.entities.html5
            else m[0]
        ),
        text,
    )
    return _inline_html_spacing(text)


def _inline_html_spacing(text: str) -> str:
    if not text:
        return ""
    if not INLINE_HTML_TAG_PATTERN.search(text):
        return text
    text = INLINE_HTML_NEWLINE_WHITESPACE_PATTERN.sub(" ", text)
    text = INLINE_HTML_BR_WHITESPACE_PATTERN.sub(r"\1", text)
    text = INLINE_HTML_OPEN_SUBSUP_WHITESPACE_PATTERN.sub(r"<\1>", text)
    text = INLINE_HTML_CLOSE_SUBSUP_WHITESPACE_PATTERN.sub(r"</\1>", text)
    text = INLINE_HTML_BEFORE_SUBSUP_PATTERN.sub(r"\1", text)
    text = INLINE_HTML_AFTER_SUBSUP_NEWLINE_PATTERN.sub(r"\1 ", text)
    text = INLINE_HTML_AFTER_SUBSUP_PUNCT_PATTERN.sub(r"\1\2", text)
    return text.strip()


def strip_leading_markdown_title_heading(
    markdown_text: str, *, title: str | None
) -> str:
    normalized_markdown = normalize_markdown_text(markdown_text)
    normalized_title = normalize_text(title)
    if not normalized_markdown or not normalized_title:
        return normalized_markdown

    lines = normalized_markdown.splitlines()
    line_index = 0
    while line_index < len(lines) and not normalize_text(lines[line_index]):
        line_index += 1
    if line_index >= len(lines):
        return normalized_markdown

    match = re.match(r"^(#+)\s*(.*?)\s*$", lines[line_index].strip())
    if match is None or len(match.group(1)) != 1:
        return normalized_markdown
    heading_text = normalize_text(match.group(2))
    canonical_heading = _canonical_match_text(strip_html_tags(heading_text) or "")
    canonical_title = _canonical_match_text(strip_html_tags(normalized_title) or "")
    if canonical_heading != canonical_title:
        return normalized_markdown

    trimmed_lines = list(lines[:line_index]) + list(lines[line_index + 1 :])
    while line_index < len(trimmed_lines) and not normalize_text(
        trimmed_lines[line_index]
    ):
        trimmed_lines.pop(line_index)
    return normalize_markdown_text("\n".join(trimmed_lines))


__all__ = [
    "ABSTRACT_PREFIX_PATTERN",
    "CANONICAL_MATCH_NON_WORD_PATTERN",
    "INLINE_HTML_AFTER_SUBSUP_NEWLINE_PATTERN",
    "INLINE_HTML_AFTER_SUBSUP_PUNCT_PATTERN",
    "INLINE_HTML_BEFORE_SUBSUP_PATTERN",
    "INLINE_HTML_BR_WHITESPACE_PATTERN",
    "INLINE_HTML_CLOSE_SUBSUP_WHITESPACE_PATTERN",
    "INLINE_HTML_NEWLINE_WHITESPACE_PATTERN",
    "INLINE_HTML_OPEN_SUBSUP_WHITESPACE_PATTERN",
    "INLINE_HTML_TAG_PATTERN",
    "INLINE_MARKDOWN_ABSTRACT_PREFIX_PATTERN",
    "INLINE_WHITESPACE_PATTERN",
    "MARKDOWN_ABSTRACT_PREFIX_PATTERN",
    "MARKDOWN_BLOCK_IMAGE_ALT_PATTERN",
    "MARKDOWN_FENCE_PATTERN",
    "MARKDOWN_LIST_MARKER_PATTERN",
    "MARKDOWN_STANDALONE_IMAGE_ALT_PATTERN",
    "MARKDOWN_TABLE_RULE_PATTERN",
    "NATURE_TABLE_LIKE_FIGURE_ASSET_PATTERN",
    "NUMBERED_REFERENCE_PATTERN",
    "SLASH_RUN_PATTERN",
    "TABLE_LIKE_FIGURE_ASSET_PATTERN",
    "MarkdownImageMatch",
    "image_reference_basename",
    "image_reference_candidates",
    "image_references_match",
    "iter_markdown_images",
    "markdown_image_fullmatch",
    "normalize_abstract_text",
    "normalize_authors",
    "normalize_inline_html_text",
    "normalize_markdown_prose_line",
    "normalize_markdown_text",
    "replace_markdown_images",
    "should_preserve_markdown_line",
    "strip_leading_markdown_title_heading",
    "strip_markdown_images",
]
