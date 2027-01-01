"""Shared HTML formula discovery rules."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any

from bs4 import Tag

from ...utils import normalize_text
from ...xml_security import XmlParseFailure, parse_mathml_fragment
from .asset_fields import (
    FULL_SIZE_IMAGE_ATTRS,
    PREVIEW_IMAGE_ATTRS,
    best_url_from_srcset,
)
from .provider_rules import (
    provider_html_rules,
)
from .shared import class_tokens as _class_tokens

FORMULA_IMAGE_URL_PATTERN = re.compile(
    r"(?:^|[-_/])(?:math|ieq|equ)[-_]?\d|_(?:IEq|Equ)\d|math-\d|equation",
    flags=re.IGNORECASE,
)
EXPLICIT_FORMULA_IMAGE_URL_PATTERN = re.compile(
    r"(?:^|[-_/])(?:math|ieq|equ)[-_]?\d|_(?:IEq|Equ)\d|math-\d",
    flags=re.IGNORECASE,
)
GENERIC_FORMULA_CONTAINER_TOKENS = (
    "inline-formula",
    "inline-equation",
    "inline-eqn",
    "display-equation",
    "display-eqn",
    "disp-formula",
    "display-formula",
)
FORMULA_IMAGE_ATTRS = (
    "data-altimg",
    "data-alt-image",
    *FULL_SIZE_IMAGE_ATTRS,
    *PREVIEW_IMAGE_ATTRS,
    "location",
)
FORMULA_IMAGE_SRCSET_ATTRS = ("srcset", "data-srcset")
GENERIC_DISPLAY_FORMULA_IDENTITY_TOKENS = tuple(
    token
    for token in GENERIC_FORMULA_CONTAINER_TOKENS
    if token not in {"inline-eqn", "inline-equation", "inline-formula"}
)
MATHML_SCRIPT_TYPES = frozenset(
    {
        "math/mml",
        "application/mathml+xml",
        "text/mml",
    }
)
TEX_SCRIPT_TYPES = frozenset(
    {
        "math/tex",
        "math/tex; mode=display",
        "text/tex",
        "application/x-tex",
    }
)
FORMULA_SCRIPT_TYPES = MATHML_SCRIPT_TYPES | TEX_SCRIPT_TYPES


def display_formula_identity_tokens_for_profile(
    noise_profile: str | None,
) -> tuple[str, ...]:
    return (
        *GENERIC_DISPLAY_FORMULA_IDENTITY_TOKENS,
        *(
            provider_html_rules(noise_profile).formula.container_tokens
            if noise_profile
            else ()
        ),
    )


def formula_container_tokens_for_profile(noise_profile: str | None) -> tuple[str, ...]:
    return (
        *GENERIC_FORMULA_CONTAINER_TOKENS,
        *(
            provider_html_rules(noise_profile).formula.container_tokens
            if noise_profile
            else ()
        ),
    )


def normalize_formula_script_type(value: Any) -> str:
    normalized = normalize_text(str(value or "")).lower()
    return re.sub(r"\s*;\s*", "; ", normalized)


def is_formula_script_node(node: Any) -> bool:
    return (
        isinstance(node, Tag)
        and normalize_text(node.name or "").lower() == "script"
        and normalize_formula_script_type(node.get("type")) in FORMULA_SCRIPT_TYPES
    )


def is_tex_formula_script_node(node: Any) -> bool:
    return (
        isinstance(node, Tag)
        and normalize_text(node.name or "").lower() == "script"
        and normalize_formula_script_type(node.get("type")) in TEX_SCRIPT_TYPES
    )


def _has_formula_container_identity(
    node: Any, *, noise_profile: str | None = None, max_depth: int = 6
) -> bool:
    current = node
    for _ in range(max_depth):
        if not isinstance(current, Tag):
            break
        if is_formula_container(current, noise_profile=noise_profile):
            return True
        current = current.parent
    return False


def _silverchair_content_id_looks_like_figure(node: Any) -> bool:
    if not isinstance(node, Tag):
        return False
    for key in ("data-content-id", "data-id", "content-id", "id"):
        value = normalize_text(str(node.get(key) or "")).lower()
        if "-f" in value:
            return True
    return False


def html_node_is_figure_asset_context(
    node: Any,
    *,
    noise_profile: str | None = None,
    max_depth: int = 8,
) -> bool:
    if not isinstance(node, Tag):
        return False
    if _has_formula_container_identity(
        node, noise_profile=noise_profile, max_depth=max_depth
    ):
        return False

    current: Any = node
    depth = 0
    while isinstance(current, Tag) and depth < max_depth:
        if normalize_text(current.name or "").lower() == "figure":
            return True
        classes = _class_tokens(current)
        if {"fig", "fig-section"} <= classes or "js-fig-section" in classes:
            return True
        if _silverchair_content_id_looks_like_figure(current):
            return True
        if "graphic-wrap" in classes and (
            current.select_one(".fig-label, .fig-caption, .caption") is not None
            or _silverchair_content_id_looks_like_figure(current.parent)
        ):
            return True
        current = (
            current.parent
            if isinstance(getattr(current, "parent", None), Tag)
            else None
        )
        depth += 1
    return False


def is_formula_reference(node: Any) -> bool:
    """References may share formula classes, but contain prose rather than math."""
    if not isinstance(node, Tag):
        return False
    attrs = node.attrs or {}
    if node.name in {"a", "xref"}:
        return True
    if _class_tokens(node) & {"ref-lnk", "xref", "cross-ref", "cross-reference"}:
        return True
    return any(
        normalize_text(str(attrs.get(key) or "")).lower()
        in {"equation", "disp-formula", "inline-formula", "eq", "eqn"}
        for key in ("ref-type", "data-ref-type", "data-label")
    )


def _formula_identity_tokens(node: Tag) -> set[str]:
    attrs = node.attrs or {}
    return _class_tokens(node) | {
        normalize_text(str(value or "")).lower()
        for value in (
            node.name,
            *(
                attrs.get(key)
                for key in ("role", "data-type", "data-test", "data-container-section")
            ),
        )
    }


def is_formula_container(node: Any, *, noise_profile: str | None = None) -> bool:
    if not isinstance(node, Tag) or is_formula_reference(node):
        return False
    tokens = _formula_identity_tokens(node)
    return "math" in tokens or bool(
        tokens & set(formula_container_tokens_for_profile(noise_profile))
    )


def is_display_formula_node(node: Any, *, noise_profile: str | None = None) -> bool:
    if not isinstance(node, Tag) or is_formula_reference(node):
        return False
    if (
        node.name == "script"
        and normalize_formula_script_type(node.get("type")) == "math/tex; mode=display"
    ):
        return True
    current: Any = node
    while isinstance(current, Tag):
        if is_formula_reference(current):
            return False
        tokens = _formula_identity_tokens(current)
        display = normalize_text(str(current.get("display") or "")).lower()
        if display == "inline" or tokens & {
            "inline-equation",
            "inline-eqn",
            "inline-formula",
        }:
            return False
        if display == "block" or tokens & set(
            display_formula_identity_tokens_for_profile(noise_profile)
        ):
            return True
        if current.name == "div" and current.get("role") == "math":
            return True
        current = current.parent
    return False


def _candidate_urls(tag: Any) -> list[str]:
    if not isinstance(tag, Tag):
        return []
    urls: list[str] = []
    for attr in FORMULA_IMAGE_ATTRS:
        candidate = normalize_text(str(tag.get(attr) or ""))
        if candidate and not candidate.lower().startswith("urn:"):
            urls.append(candidate)
    for attr in FORMULA_IMAGE_SRCSET_ATTRS:
        raw_srcset = normalize_text(str(tag.get(attr) or ""))
        if raw_srcset:
            candidate = best_url_from_srcset(raw_srcset)
            if candidate:
                urls.append(candidate)
    return urls


def formula_image_url_from_node(node: Any) -> str:
    if not isinstance(node, Tag):
        return ""
    tags_to_check: list[Tag] = [node]
    tags_to_check.extend(tag for tag in node.find_all(True) if isinstance(tag, Tag))

    for tag in tags_to_check:
        for candidate in _candidate_urls(tag):
            return candidate
    return ""


def looks_like_formula_image(
    node: Any, url: str | None = None, *, noise_profile: str | None = None
) -> bool:
    if not isinstance(node, Tag):
        return False
    if normalize_text(node.name or "").lower() != "img":
        return False
    candidate_url = normalize_text(url or formula_image_url_from_node(node))
    if not candidate_url:
        return False
    if html_node_is_figure_asset_context(node, noise_profile=noise_profile):
        return bool(EXPLICIT_FORMULA_IMAGE_URL_PATTERN.search(candidate_url))
    if FORMULA_IMAGE_URL_PATTERN.search(candidate_url):
        return True
    alt_blob = " ".join(
        normalize_text(str(node.get(attr) or "")).lower()
        for attr in ("alt", "title", "aria-label")
    )
    return bool(
        FORMULA_IMAGE_URL_PATTERN.search(alt_blob)
    ) or _has_formula_container_identity(node, noise_profile=noise_profile)


def mathml_element_from_html_node(node: Any) -> ET.Element | None:
    if not isinstance(node, Tag):
        return None
    if node.name == "script":
        return (
            _parse_mathml(str(node.string or ""))
            if normalize_formula_script_type(node.get("type")) in MATHML_SCRIPT_TYPES
            else None
        )
    math_nodes = (
        [node]
        if normalize_text(node.name or "").lower() == "math"
        else node.find_all("math")
    )
    scripts = [
        script
        for script in node.find_all("script")
        if normalize_formula_script_type(script.get("type")) in MATHML_SCRIPT_TYPES
    ]
    if len(math_nodes) + len(scripts) != 1:
        return None
    if math_nodes:
        return _parse_mathml(str(math_nodes[0]))
    script = scripts[0]
    return _parse_mathml(
        str(script.string if script.string is not None else script.decode_contents())
    )


def _parse_mathml(raw_mathml: str) -> ET.Element | None:
    raw_mathml = raw_mathml.strip()
    if not raw_mathml:
        return None
    for candidate in dict.fromkeys((raw_mathml, raw_mathml.replace("&nbsp;", " "))):
        try:
            return parse_mathml_fragment(candidate)
        except XmlParseFailure:
            continue
    return None


def formula_image_source(media: Tag, noise_profile: str | None = None) -> str:
    """Only an explicit formula object can establish a native bitmap."""
    owner = (
        next(
            (
                parent
                for parent in media.parents
                if is_formula_container(parent, noise_profile=noise_profile)
            ),
            media,
        )
        if media.name == "img"
        else media
    )
    expressions = (
        [owner]
        if owner.name == "math"
        else owner.select(
            "math, tex-math, script[type^='math/'], .mathjax-tex, [data-paper-fetch-mathml]"
        )
    )
    if expressions:
        populated = any(
            n.get_text(strip=True)
            or n.get("alttext")
            or n.get("data-paper-fetch-mathml")
            for n in expressions
        )
        return "structured" if populated else "unknown_image"
    if (
        media.name == "img"
        and is_formula_container(owner, noise_profile=noise_profile)
        and not owner.select_one("mjx-container, .MathJax")
        and not media.get("data-formula-source")
    ):
        return "native_image"
    return "unknown_image"
