"""Immutable source-local prose, style, links and references to document objects."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from html import escape
from typing import Any, Literal, TypeAlias

from ..redaction import redact_url_parameters
from .render_map import Fragment, LocalLink


@dataclass(frozen=True, slots=True)
class SourceRef:
    resource_id: str
    node_path: str
    role: str
    ordinal: int = 0


@dataclass(frozen=True, slots=True)
class Text:
    source: SourceRef
    value: str
    type: Literal["text"] = field(default="text", init=False)


@dataclass(frozen=True, slots=True)
class MathInline:
    source: SourceRef
    latex: str
    display: bool = False
    formula_object_id: str | None = None
    degraded: bool = False
    type: Literal["math_inline"] = field(default="math_inline", init=False)


@dataclass(frozen=True, slots=True)
class Styled:
    source: SourceRef
    style: Literal[
        "sup", "sub", "strong", "em", "code", "u", "double_underline", "span", "mark"
    ]
    children: tuple[Inline, ...]
    type: Literal["styled"] = field(default="styled", init=False)

    def __post_init__(self) -> None:
        if self.style not in {
            "sup",
            "sub",
            "strong",
            "em",
            "code",
            "u",
            "double_underline",
        }:
            raise ValueError("Unknown inline style")

    def wrap_html(self, body: Fragment) -> Fragment:
        if self.style == "double_underline":
            return body.wrap('<u style="text-decoration-style:double">', "</u>")
        return body.wrap(f"<{self.style}>", f"</{self.style}>")


@dataclass(frozen=True, slots=True)
class ColoredText(Styled):
    """A keyed colour in the article. Only these runs store a colour field."""

    color: str

    def __post_init__(self) -> None:
        if self.style not in {"span", "u", "mark"} or not re.fullmatch(
            r"#[0-9A-Fa-f]{6}", self.color
        ):
            raise ValueError("Invalid inline colour or style")

    def wrap_html(self, body: Fragment) -> Fragment:
        css = "background-color" if self.style == "mark" else "color"
        return body.wrap(
            f'<{self.style} style="{css}:{self.color}">', f"</{self.style}>"
        )


@dataclass(frozen=True, slots=True)
class Link:
    source: SourceRef
    destination: str
    children: tuple[Inline, ...]
    target_object_id: str | None = None
    target_ids: tuple[str, ...] = ()
    type: Literal["link"] = field(default="link", init=False)

    def __post_init__(self) -> None:
        # Link is the public reading target. A provider may still need the
        # unchanged anchor in the source document to transfer a signed file.
        object.__setattr__(self, "destination", redact_url_parameters(self.destination))


@dataclass(frozen=True, slots=True)
class ObjectEmbed:
    source: SourceRef
    object_id: str
    role: Literal[
        "figure",
        "table",
        "table_body",
        "box",
        "formula",
        "image",
        "caption",
        "note",
        "attachment",
    ]
    part_id: str | None = None
    type: Literal["object_embed"] = field(default="object_embed", init=False)


Inline: TypeAlias = Text | MathInline | Styled | Link | ObjectEmbed


@dataclass(frozen=True, slots=True)
class Paragraph:
    source: SourceRef
    content: tuple[Inline, ...]
    type: Literal["paragraph"] = field(default="paragraph", init=False)


@dataclass(frozen=True, slots=True)
class ListBlock:
    source: SourceRef
    ordered: bool
    items: tuple[tuple[Segment, ...], ...]
    explicit_markers: tuple[str | None, ...] = ()
    type: Literal["list_block"] = field(default="list_block", init=False)

    def __post_init__(self) -> None:
        if self.explicit_markers and len(self.explicit_markers) != len(self.items):
            raise ValueError("List markers must cover every item")


@dataclass(frozen=True, slots=True)
class CodeBlock:
    source: SourceRef
    text: str
    language: str | None = None
    continuations: tuple[SourceRef, ...] = ()
    type: Literal["code_block"] = field(default="code_block", init=False)

    def as_html(self) -> str:
        return f"<pre><code>{escape(self.text)}</code></pre>"


@dataclass(frozen=True, slots=True)
class CodeColor:
    """Half-open character range in the enclosing block's unescaped text."""

    source: SourceRef
    start: int
    end: int
    color: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ColoredCodeBlock(CodeBlock):
    colors: tuple[CodeColor, ...]

    def __post_init__(self) -> None:
        cursor = 0
        for run in self.colors:
            if not (
                cursor <= run.start < run.end <= len(self.text)
                and re.fullmatch(r"#[0-9A-Fa-f]{6}", run.color)
            ):
                raise ValueError("Invalid code colour or range")
            cursor = run.end

    def as_html(self) -> str:
        parts = ["<pre><code>"]
        cursor = 0
        for run in self.colors:
            parts.append(escape(self.text[cursor : run.start], quote=False))
            value = escape(self.text[run.start : run.end], quote=False)
            parts.append(f'<span style="color:{run.color}">{value}</span>')
            cursor = run.end
        parts.extend((escape(self.text[cursor:], quote=False), "</code></pre>"))
        return "".join(parts)


Segment: TypeAlias = Paragraph | ListBlock | CodeBlock | ObjectEmbed
Resolve: TypeAlias = Callable[[ObjectEmbed | Link | MathInline], str]


def walk_content(items: Iterable[Inline | Segment]) -> Iterator[Inline | Segment]:
    """Visit nested items without following object references."""
    for item in items:
        yield item
        if isinstance(item, Paragraph):
            yield from walk_content(item.content)
        elif isinstance(item, (Link, Styled)):
            yield from walk_content(item.children)
        elif isinstance(item, ListBlock):
            for line in item.items:
                yield from walk_content(line)


def literal_segments(value: str, selector: str | None = None) -> tuple[Segment, ...]:
    """Keep legacy input and converter text opaque, without inferring any markup."""
    if not value:
        return ()
    source = SourceRef("literal", selector or "", "text")
    return (Paragraph(source, (Text(source, value),)),)


def _fields(value: Mapping[str, Any]) -> dict[str, Any]:
    data = dict(value)
    del data["type"]
    data["source"] = SourceRef(**data["source"])
    return data


def inline_from_payload(value: Mapping[str, Any]) -> Inline:
    data = _fields(value)
    match value["type"]:
        case "text":
            return Text(**data)
        case "math_inline":
            return MathInline(**data)
        case "styled" | "link":
            data["children"] = tuple(inline_from_payload(c) for c in data["children"])
            if value["type"] == "styled":
                if "color" in data:
                    return ColoredText(**data)
                return Styled(**data)
            data["target_ids"] = tuple(data["target_ids"])
            return Link(**data)
        case "object_embed":
            return ObjectEmbed(**data)
    raise ValueError("Unknown inline type")


def segment_from_payload(value: Mapping[str, Any]) -> Segment:
    data = _fields(value)
    match value["type"]:
        case "paragraph":
            data["content"] = tuple(inline_from_payload(c) for c in data["content"])
            return Paragraph(**data)
        case "list_block":
            data["items"] = tuple(
                tuple(segment_from_payload(b) for b in item) for item in data["items"]
            )
            data["explicit_markers"] = tuple(data["explicit_markers"])
            return ListBlock(**data)
        case "code_block":
            data["continuations"] = tuple(
                SourceRef(**s) for s in data.get("continuations", ())
            )
            if "colors" in data:
                data["colors"] = tuple(
                    CodeColor(**{**run, "source": SourceRef(**run["source"])})
                    for run in data["colors"]
                )
                return ColoredCodeBlock(**data)
            return CodeBlock(**data)
        case "object_embed":
            return ObjectEmbed(**data)
    raise ValueError("Unknown segment type")


RenderEmbed: TypeAlias = Callable[[ObjectEmbed | Link | MathInline], str | Fragment]


def render_link(
    item: Link, body: Fragment, resolve: RenderEmbed | None, *, html: bool = False
) -> Fragment:
    from ..markdown.inline_tokens import link_destination
    from ..publisher_identity import doi_resolver_target

    reference = resolve(item) if item.target_object_id and resolve else None
    url = (
        reference.text if isinstance(reference, Fragment) else reference
    ) or item.destination
    url = doi_resolver_target(url)
    local = isinstance(reference, Fragment) and reference.destinations
    encoded = escape(url.replace(" ", "%20")) if html else link_destination(url)
    dest = Fragment.local(encoded, url, html=html) if local else Fragment(encoded)
    if html:
        result = Fragment.join("", ('<a href="', dest, '">', body, "</a>"))
    else:
        result = Fragment.join("", ("[", body, "](", dest, ")"))
    if item.source.role == "document_link":
        prefix = len(dest.text) + len('<a href="">') if html else 1
        suffix = len(result.text) - len(body.text) - prefix
        result.navigation.append(
            LocalLink(0, len(result.text), item.destination, prefix, suffix)
        )
    if item.target_object_id:
        if (
            isinstance(reference, Fragment)
            and reference.components
            and (
                item.source.role == "attachment"
                or reference.components[0].role == "cross_reference"
            )
        ):
            target = reference.components[0]
            result.mark(item.target_object_id, target.role, target.representation_id)
        else:
            result.mark(item.target_object_id, "cross_reference")
    return result


def inline_text(items: tuple[Inline, ...], resolve: Resolve | None = None) -> str:
    return render_inline(items, resolve).text


def segment_text(block: Segment, resolve: Resolve | None = None) -> str:
    return render_segment(block, resolve).text


def tighten_sup_sub(
    parts: list[str | Fragment],
    style: Literal["sup", "sub"],
    body: Fragment,
    following: tuple[Inline, ...],
) -> None:
    from ..markdown.inline_tokens import SupSubToken, should_tighten_before_sup_sub

    if not parts or not isinstance(parts[-1], str) or not parts[-1].endswith(" "):
        return
    if should_tighten_before_sup_sub(
        "".join(t if isinstance(t, str) else t.text for t in parts[-3:]),
        SupSubToken(style, body.text),
        [t.value for t in following if isinstance(t, Text)],
    ):
        parts[-1] = parts[-1].rstrip(" ")


def render_math(item: MathInline) -> Fragment:
    from ..markdown.math import render_inline_latex_markdown

    return Fragment(
        f"$$\n{item.latex}\n$$"
        if item.display
        else render_inline_latex_markdown(item.latex)
    )


def emphasis_in_word(parts: list[str | Fragment], following: Inline | None) -> bool:
    """Asterisks around punctuation can be literal next to letters or digits."""
    previous = parts[-1] if parts else ""
    before = previous if isinstance(previous, str) else previous.text
    return before[-1:].isalnum() or (
        isinstance(following, Text) and following.value[:1].isalnum()
    )


def render_inline(
    items: tuple[Inline, ...],
    resolve: RenderEmbed | None = None,
    *,
    in_code: bool = False,
) -> Fragment:
    from ..markdown.inline_tokens import (
        code_span,
        escape_markdown_text,
    )

    pieces: list[str | Fragment] = []
    for index, item in enumerate(items):
        if isinstance(item, Text):
            if in_code:
                # HTML tags in Markdown do not protect their children from
                # Markdown delimiters. Entities also survive HTML table cells.
                pieces.append(
                    re.sub(
                        r"[\\`*_$|\[\]]",
                        lambda m: f"&#{ord(m[0])};",
                        escape(item.value, quote=False),
                    ).replace("\n", "<br>")
                )
                continue
            # Flattened equation text is character data. Adjacent brackets
            # and parentheses must not form a Markdown link.
            if (
                item.source.resource_id == "literal"
                or item.source.role == "unavailable"
                or (
                    item.source.role == "formula"
                    and item.value.startswith("[Formula unavailable")
                )
            ):
                pieces.append(item.value)
            elif item.source.role in {"br", "break", "line-break"}:
                pieces.append("<br>")
            else:
                pieces.append(escape_markdown_text(item.value))
        elif isinstance(item, MathInline):
            if index and isinstance(items[index - 1], MathInline):
                pieces.append(" ")
            if item.formula_object_id and resolve is not None:
                pieces.append(resolve(item))
            else:
                pieces.append(render_math(item))
        elif isinstance(item, Link):
            if item.source.role == "anchor":
                anchor = f'<a id="{escape(item.destination.removeprefix("#"))}"></a>'
                pieces.append(
                    Fragment(
                        anchor, navigation=[LocalLink(0, len(anchor), item.destination)]
                    )
                )
                continue
            label = render_inline(item.children, resolve, in_code=in_code)
            if item.destination and label.text:
                label = render_link(item, label, resolve, html=in_code)
            pieces.append(label)
        elif isinstance(item, Styled):
            if in_code:
                pieces.append(
                    item.wrap_html(render_inline(item.children, resolve, in_code=True))
                )
                continue
            if item.style == "code" and not all(
                isinstance(t, Text)
                and t.source.role not in {"br", "break", "line-break"}
                for t in item.children
            ):
                content = render_inline(item.children, resolve, in_code=True)
                pieces.append(item.wrap_html(content))
                continue
            if item.style == "code":
                pieces.append(
                    code_span(
                        "".join(t.value for t in item.children if isinstance(t, Text))
                    )
                )
                continue
            content = render_inline(item.children, resolve)
            if item.style in ("sup", "sub"):
                tighten_sup_sub(
                    pieces, item.style, content, items[index + 1 : index + 3]
                )
            elif item.style in {"strong", "em"}:
                following = items[index + 1] if index + 1 < len(items) else None
                adjacent = isinstance(following, Styled) and following.style in {
                    "em",
                    "strong",
                }
                nested = any(
                    isinstance(t, Styled) and t.style in {"em", "strong"}
                    for t in walk_content(item.children)
                )
                if not (adjacent or nested or emphasis_in_word(pieces, following)):
                    mark = "**" if item.style == "strong" else "*"
                    pieces.append(content.wrap(mark, mark))
                    continue
            pieces.append(item.wrap_html(content))
        elif resolve is not None:
            pieces.append(resolve(item))
        else:
            raise ValueError("Missing object registry for embedded content")
    return Fragment.join("", pieces)


def render_section_segments(
    blocks: Iterable[Segment], resolve: RenderEmbed | None
) -> Iterator[Fragment]:
    # CommonMark merges adjacent bullet lists even across a blank line.
    # Alternate markers among siblings, resetting at each nesting level.
    bullet = "-"
    for block in blocks:
        piece = render_segment(block, resolve, bullet=bullet)
        # A custom label such as "(3)" also uses a Markdown bullet.
        bullet = (
            "+" if isinstance(block, ListBlock) and piece.text.startswith("- ") else "-"
        )
        yield piece


def render_segment(
    block: Segment, resolve: RenderEmbed | None = None, *, bullet: str = "-"
) -> Fragment:
    if isinstance(block, Paragraph):
        if block.source.role == "equation":
            aligned: list[list[str]] = [[]]
            images: list[Fragment] = []
            number = ""
            same_cell = False
            for item in block.content:
                if isinstance(item, MathInline):
                    if same_cell:
                        aligned[-1][-1] += item.latex
                    else:
                        aligned[-1].append(item.latex)
                    same_cell = False
                elif isinstance(item, ObjectEmbed) and item.role == "formula":
                    images.append(render_inline((item,), resolve))
                elif isinstance(item, Text):
                    role = item.source.role
                    if role in {"equation_prefix", "equation_join", "equation_suffix"}:
                        from ..formula.semantics import escape_latex_text

                        literal = r"\text{" + escape_latex_text(item.value) + "}"
                        if role == "equation_prefix":
                            aligned[-1].append(literal)
                        else:
                            aligned[-1][-1] += literal
                        same_cell = role != "equation_suffix"
                    elif role == "equation_break":
                        aligned.append([])
                    elif role == "equation_slot":
                        aligned[-1].append("")
                    elif role == "formula_label":
                        number = item.value
            cells = " \\\\\n".join(" & ".join(line) for line in aligned)
            tex = "$$\n\\begin{aligned}\n" + cells + "\n\\end{aligned}"
            if number:
                if number.startswith("(") and number.endswith(")"):
                    number = number[1:-1]
                tex += r"\tag{" + number + "}"
            return Fragment.join("\n", (tex + "\n$$", *images))
        body = render_inline(block.content, resolve)
        if block.source.role == "quote":
            quote = body.indent("> ").wrap("> ", "")
            path = block.source.node_path
            owner = max(path.rfind("/blockquote["), path.rfind("/disp-quote["))
            if owner >= 0:
                quote.quote_path = (
                    block.source.resource_id + path[: path.index("]", owner) + 1]
                )
            return quote
        return body
    if isinstance(block, ObjectEmbed):
        return render_inline((block,), resolve)
    if isinstance(block, ColoredCodeBlock):
        return Fragment(block.as_html())
    if isinstance(block, CodeBlock):
        size = max((len(m[0]) for m in re.finditer(r"`+", block.text)), default=0)
        fence = "`" * max(3, size + 1)
        return Fragment(f"{fence}{block.language or ''}\n{block.text}\n{fence}")
    lines = []
    # A uniform bullet is already supplied by Markdown. Mixed labels carry
    # their own meaning and must stay attached to their original items.
    markers = block.explicit_markers
    if not block.ordered and all(marker in (None, "•") for marker in markers):
        markers = ()
    for i, children in enumerate(block.items):
        marker = markers[i] if markers else None
        prefix = (marker or (f"{i + 1}." if block.ordered else bullet)) + " "
        body = Fragment.join("\n\n", render_section_segments(children, resolve))
        if marker and not block.ordered and re.fullmatch(r"[0-9]{1,9}[.)]", marker):
            prefix = bullet + " "
            body = body.wrap(marker[:-1] + "\\" + marker[-1] + " ", "")
        elif marker and not re.fullmatch(r"(?:[0-9]{1,9}[.)]|[-+*])", marker):
            prefix = bullet + " "
            body = body.wrap(marker + " ", "")
        lines.append(body.indent(" " * len(prefix)).wrap(prefix, ""))
    return Fragment.join("\n", lines)
