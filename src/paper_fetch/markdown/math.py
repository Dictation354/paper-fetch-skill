"""Keep opaque TeX payloads out of Markdown prose normalization."""

from __future__ import annotations

import re
from collections.abc import Callable

# Dollar fences are chosen by the formula renderer to exceed every internal
# dollar run, including escaped dollars and math embedded in text arguments.
_INLINE_DOLLAR_MATH_PATTERN = (
    r"(?<![\\$])(?P<math_dollars>\$+)(?!\$)(?:(?!\n[ \t]*\n).)*?"
    r"(?<![\\$])(?P=math_dollars)(?!\$)"
)
DOLLAR_MATH_MARKDOWN_PATTERN = (
    r"^[ \t]*(?P<display_dollars>\${2,})[ \t]*\r?\n.*?"
    r"^[ \t]*(?P=display_dollars)[ \t]*\r?$" + "|" + _INLINE_DOLLAR_MATH_PATTERN
)
MATH_MARKDOWN_PATTERN = (
    DOLLAR_MATH_MARKDOWN_PATTERN + r"|(?<!\\)\\\((?:(?!\n[ \t]*\n).)*?(?<!\\)\\\)"
    r"|(?<!\\)\\\[(?:(?!\n[ \t]*\n).)*?(?<!\\)\\\]"
)
_CODE_OR_MATH = re.compile(
    r"(?P<fence>`{3,}|~{3,})[^\n]*\n.*?^(?P=fence)[ \t]*$"
    r"|(?P<code>`+)(?:(?!(?P=code)).)*?(?P=code)"
    r"|(?P<math>" + MATH_MARKDOWN_PATTERN + ")",
    re.M | re.S,
)


def is_inline_dollar_math(text: str) -> bool:
    match = _CODE_OR_MATH.match(text)
    return bool(match and match.end() == len(text) and match["math_dollars"])


def protect_markdown_math(text: str) -> tuple[str, dict[str, str]]:
    protected: dict[str, str] = {}

    def replace(match: re.Match[str]) -> str:
        if match.group("math") is None:
            return match[0]
        marker = f"PAPERFETCHMATHTEX{len(protected)}TOKEN"
        while marker in text:
            marker += "X"
        protected[marker] = match[0]
        return marker

    return _CODE_OR_MATH.sub(replace, text), protected


def restore_markdown_math(text: str, protected: dict[str, str]) -> str:
    for marker, original in protected.items():
        text = text.replace(marker, original)
    return text


def normalize_prose_preserving_math(text: str, normalize: Callable[[str], str]) -> str:
    prose, protected = protect_markdown_math(text)
    return restore_markdown_math(normalize(prose), protected)


def _is_delimited_inline_latex(value: str) -> bool:
    text = str(value or "").strip()
    delimiter_pairs = (
        ("$$", "$$"),
        (r"\(", r"\)"),
        (r"\[", r"\]"),
        ("$", "$"),
    )
    return any(
        text.startswith(opener)
        and text.endswith(closer)
        and len(text) > len(opener) + len(closer)
        for opener, closer in delimiter_pairs
    )


def render_inline_latex_markdown(value: str | None) -> str:
    latex = str(value or "").strip()
    if not latex:
        return ""
    if re.fullmatch(r"\\\$[0-9.,]+", latex):
        return latex
    minimum_width = 1
    if _is_delimited_inline_latex(latex):
        if not latex.startswith("$"):
            return latex
        # Accept already wrapped input, then select fences for its payload.
        opener = re.match(r"\$+", latex)
        assert opener is not None
        fence = opener[0]
        if latex.endswith(fence) and len(latex) > 2 * len(fence):
            latex = latex[len(fence) : -len(fence)]
            minimum_width = len(fence)
    # remark-math matches dollar runs even inside TeX's \\$ or \\hbox{$…$}.
    # Longer fences preserve the TeX verbatim and keep the formula inline.
    width = max(
        minimum_width,
        max((len(m[0]) for m in re.finditer(r"\$+", latex)), default=0) + 1,
    )
    fence = "$" * width
    # Keep a payload's edge dollar from merging with the outer dollar run.
    padding = " " if latex.startswith("$") or latex.endswith("$") else ""
    return f"{fence}{padding}{latex}{padding}{fence}"
