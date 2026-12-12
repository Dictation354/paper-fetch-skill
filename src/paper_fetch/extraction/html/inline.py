"""Shared inline-token rendering for HTML-derived Markdown."""

from __future__ import annotations

import re
from typing import Any

from bs4 import Comment

from ...markdown.inline_tokens import (
    HTML_NO_SPACE_AFTER_CHARS as HTML_NO_SPACE_AFTER_CHARS,
)
from ...markdown.inline_tokens import (
    HTML_NO_SPACE_BEFORE_CHARS as HTML_NO_SPACE_BEFORE_CHARS,
)
from ...markdown.inline_tokens import (
    INLINE_CHEMICAL_BASE_PATTERN as INLINE_CHEMICAL_BASE_PATTERN,
)
from ...markdown.inline_tokens import (
    INLINE_COMPACT_UNIT_SYMBOL_PATTERN as INLINE_COMPACT_UNIT_SYMBOL_PATTERN,
)
from ...markdown.inline_tokens import (
    INLINE_EXPONENT_BODY_PATTERN as INLINE_EXPONENT_BODY_PATTERN,
)
from ...markdown.inline_tokens import (
    INLINE_MARKDOWN_TOKEN_PATTERN as INLINE_MARKDOWN_TOKEN_PATTERN,
)
from ...markdown.inline_tokens import (
    INLINE_MARKED_SINGLE_LETTER_PATTERN as INLINE_MARKED_SINGLE_LETTER_PATTERN,
)
from ...markdown.inline_tokens import (
    INLINE_SUBSCRIPT_BODY_PATTERN as INLINE_SUBSCRIPT_BODY_PATTERN,
)
from ...markdown.inline_tokens import INLINE_TOKEN_PATTERN as INLINE_TOKEN_PATTERN
from ...markdown.inline_tokens import (
    INLINE_UNSIGNED_INTEGER_BODY_PATTERN as INLINE_UNSIGNED_INTEGER_BODY_PATTERN,
)
from ...markdown.inline_tokens import (
    NUMERIC_CITATION_SENTINEL_PREFIX as NUMERIC_CITATION_SENTINEL_PREFIX,
)
from ...markdown.inline_tokens import BreakToken as BreakToken
from ...markdown.inline_tokens import CitationPayloadFn as CitationPayloadFn
from ...markdown.inline_tokens import CitationToken as CitationToken
from ...markdown.inline_tokens import DropNodeFn as DropNodeFn
from ...markdown.inline_tokens import InlineTextPolicy as InlineTextPolicy
from ...markdown.inline_tokens import InlineToken as InlineToken
from ...markdown.inline_tokens import RawMarkdownFn as RawMarkdownFn
from ...markdown.inline_tokens import RawMarkdownToken as RawMarkdownToken
from ...markdown.inline_tokens import SupSubTag as SupSubTag
from ...markdown.inline_tokens import SupSubToken as SupSubToken
from ...markdown.inline_tokens import TextToken as TextToken
from ...markdown.inline_tokens import (
    _sup_sub_token_from_body,
)
from ...markdown.inline_tokens import code_span as code_span
from ...markdown.inline_tokens import escape_markdown_text as escape_markdown_text
from ...markdown.inline_tokens import first_significant_char as first_significant_char
from ...markdown.inline_tokens import inline_markdown_tokens as inline_markdown_tokens
from ...markdown.inline_tokens import last_significant_char as last_significant_char
from ...markdown.inline_tokens import (
    needs_space_between_inline_text as needs_space_between_inline_text,
)
from ...markdown.inline_tokens import piece_is_image as piece_is_image
from ...markdown.inline_tokens import render_inline_tokens as render_inline_tokens
from ...markdown.inline_tokens import (
    wrap_html_inline_text_fragment as wrap_html_inline_text_fragment,
)
from ...markdown.math import protect_markdown_math


def _node_name(node: Any) -> str:
    return re.sub(r"\s+", " ", str(getattr(node, "name", "") or "")).strip().lower()


def html_inline_tokens(
    node: Any,
    *,
    text_style: str | None = None,
    citation_payload_from_node: CitationPayloadFn | None = None,
    raw_markdown_from_node: RawMarkdownFn | None = None,
    drop_node: DropNodeFn | None = None,
    render_text_styles: bool = True,
) -> list[InlineToken]:
    """Render an HTML inline node to structured tokens."""

    if isinstance(node, Comment):
        return []
    if _is_navigable_string(node):
        fragment = wrap_html_inline_text_fragment(
            escape_markdown_text(str(node)), text_style
        )
        return [TextToken(fragment)] if fragment else []
    if node is None or not hasattr(node, "children"):
        return []
    if drop_node is not None and drop_node(node):
        return []

    linked = (
        (name := _node_name(node)) == "a"
        and node.get("href")
        and node.get("href") != "#"
        and not str(node["href"]).startswith("javascript:")
    )
    linked = linked or any(
        a.get("href") != "#" and not str(a["href"]).startswith("javascript:")
        for a in node.find_all("a", href=True)
    )
    if citation_payload_from_node is not None and not linked:
        payload = citation_payload_from_node(node)
        if payload is not None:
            return [CitationToken(payload)]

    if raw_markdown_from_node is not None:
        raw_markdown = raw_markdown_from_node(node)
        if raw_markdown:
            return [RawMarkdownToken(raw_markdown)]

    name = _node_name(node)
    if node.get("data-paper-fetch-markdown") is not None:
        return [RawMarkdownToken(node.get_text("\n\n", strip=False))]
    if name in {"code", "monospace"}:
        return [RawMarkdownToken(code_span(node.get_text("", strip=False)))]
    if name == "br":
        return [BreakToken()]
    if render_text_styles and name in {"i", "em", "b", "strong"}:
        if any(_node_name(parent) in {"sub", "sup"} for parent in node.parents):
            tag = "em" if name in {"i", "em"} else "strong"
            body = render_inline_tokens(
                html_inline_child_tokens(
                    node, raw_markdown_from_node=raw_markdown_from_node
                ),
                strip=False,
            )
            return [RawMarkdownToken(f"<{tag}>{body}</{tag}>")]
        children = html_inline_child_tokens(
            node,
            citation_payload_from_node=citation_payload_from_node,
            raw_markdown_from_node=raw_markdown_from_node,
            drop_node=drop_node,
            render_text_styles=render_text_styles,
        )
        body = render_inline_tokens(children, strip=False)
        if not body.strip():
            return [TextToken(body)] if body else []
        marker = "*" if name in {"i", "em"} else "**"
        content = [child for child in node.children if str(child).strip()]
        equivalents = {"i", "em"} if marker == "*" else {"b", "strong"}
        if len(content) == 1 and _node_name(content[0]) in equivalents:
            return [RawMarkdownToken(body)] if body.strip() else []
        neighbors = [
            getattr(node, "previous_sibling", None),
            getattr(node, "next_sibling", None),
        ]
        ambiguous = (
            "![" in body
            or (
                "*" in body
                and any("*" in tex for tex in protect_markdown_math(body)[1].values())
            )
            or _node_name(node.parent) in {"em", "i", "strong", "b"}
            or node.find(["em", "i", "strong", "b"]) is not None
            or any(
                _node_name(other) in {"em", "i", "strong", "b"}
                or (
                    _is_navigable_string(other)
                    and str(other)
                    and (
                        str(other)[-1:].isalnum()
                        if index == 0
                        else str(other)[:1].isalnum()
                    )
                )
                for index, other in enumerate(neighbors)
                if other is not None
            )
        )
        if ambiguous:
            tag = "em" if marker == "*" else "strong"
            return [RawMarkdownToken(f"<{tag}>{body}</{tag}>")] if body.strip() else []
        return (
            [RawMarkdownToken(wrap_html_inline_text_fragment(body, marker))]
            if body.strip()
            else []
        )
    if name in {"sub", "sup"}:
        body = render_inline_tokens(
            html_inline_child_tokens(
                node,
                citation_payload_from_node=citation_payload_from_node,
                raw_markdown_from_node=raw_markdown_from_node,
                drop_node=drop_node,
                render_text_styles=render_text_styles,
            ),
            policy="body",
            collapse_newlines=True,
            break_render="<br>",
            strip=False,
        )
        token = _sup_sub_token_from_body(name, body)
        return [token] if token is not None else []
    return html_inline_child_tokens(
        node,
        text_style=text_style,
        citation_payload_from_node=citation_payload_from_node,
        raw_markdown_from_node=raw_markdown_from_node,
        drop_node=drop_node,
        render_text_styles=render_text_styles,
    )


def html_inline_child_tokens(
    node: Any,
    *,
    text_style: str | None = None,
    citation_payload_from_node: CitationPayloadFn | None = None,
    raw_markdown_from_node: RawMarkdownFn | None = None,
    drop_node: DropNodeFn | None = None,
    render_text_styles: bool = True,
) -> list[InlineToken]:
    tokens: list[InlineToken] = []
    for child in getattr(node, "children", ()):
        tokens.extend(
            html_inline_tokens(
                child,
                text_style=text_style,
                citation_payload_from_node=citation_payload_from_node,
                raw_markdown_from_node=raw_markdown_from_node,
                drop_node=drop_node,
                render_text_styles=render_text_styles,
            )
        )
    return tokens


def render_html_inline_node(
    node: Any,
    *,
    policy: InlineTextPolicy = "body",
    text_style: str | None = None,
    citation_payload_from_node: CitationPayloadFn | None = None,
    raw_markdown_from_node: RawMarkdownFn | None = None,
    drop_node: DropNodeFn | None = None,
    render_text_styles: bool = True,
    break_render: str = "<br>",
) -> str:
    return render_inline_tokens(
        html_inline_tokens(
            node,
            text_style=text_style,
            citation_payload_from_node=citation_payload_from_node,
            raw_markdown_from_node=raw_markdown_from_node,
            drop_node=drop_node,
            render_text_styles=render_text_styles,
        ),
        policy=policy,
        collapse_newlines=True,
        break_render=break_render,
    )


def _is_navigable_string(node: Any) -> bool:
    return node.__class__.__name__ == "NavigableString"
