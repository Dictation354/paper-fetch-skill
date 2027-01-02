"""Compare a LaTeXML presentation tree with the same compilation's MathJax tree."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from xml.etree.ElementTree import Element

# Row boundaries are implicit in MathML operands. Keep one sequence per
# operand, including every matrix row and cell, when removing layout rows.
_ROWS = {"math", "semantics", "mstyle", "mrow"}
# These are the layout and provenance fields in the two representations.
# Unknown styling or structure is insufficient evidence for promotion.
_PRESENTATION_ATTRIBUTES = {
    "id",
    "class",
    "intent",
    "display",
    "displaystyle",
    "xmlns",
    "mathvariant",
    "accent",
    "accentunder",
    "stretchy",
    "movablelimits",
    "lspace",
    "rspace",
    "width",
    "data-paper-fetch-path",
    "data-latex",
    "data-mjx-texclass",
    "data-mjx-auto-op",
}
_TOKENS = {"mi", "mn", "mo", "mtext"}
_SLOTS = {
    "mfrac": 2,
    "msub": 2,
    "msup": 2,
    "msubsup": 3,
    "munder": 2,
    "mover": 2,
    "munderover": 3,
    "mroot": 2,
}
_VARIANTS = {
    "BOLD ITALIC": "bold-italic",
    "BOLD": "bold",
    "ITALIC": "italic",
    "DOUBLE-STRUCK": "double-struck",
    "FRAKTUR": "fraktur",
    "SCRIPT": "script",
}
_OPERATORS = {
    "∥": r"\parallel",
    "∀": r"\forall",
    "∇": r"\nabla",
    "⊤": r"\top",
    "‖": r"\|",
    "{": r"\{",
    "}": r"\}",
    "[": r"\lbrack",
    "]": r"\rbrack",
}
_EM = re.compile(r"[0-9]+(?:\.[0-9]+)?em")


def _glyph(char, variant):
    # Mathematical alphanumerics encode their variant in the codepoint.
    # Never apply NFKC to the expression (it collapses other symbols too).
    name = unicodedata.name(char, "")
    if name.startswith("MATHEMATICAL "):
        for prefix, style in _VARIANTS.items():
            if name.startswith("MATHEMATICAL " + prefix + " "):
                return unicodedata.normalize("NFKC", char), style
    if name.startswith("DOUBLE-STRUCK CAPITAL "):
        return unicodedata.normalize("NFKC", char), "double-struck"
    return char, variant


def _tree(node: Element | dict, variant=None, *, accent_command=""):
    if isinstance(node, Element):
        tag = node.tag.rsplit("}", 1)[-1]
        attrs, text, children = node.attrib, node.text or "", list(node)
        if any((child.tail or "").strip() for child in node):
            raise ValueError("mixed content")
    else:
        tag = node["tagName"]
        attrs = node["properties"]
        text = "".join(c["value"] for c in node["children"] if c["type"] == "text")
        children = [c for c in node["children"] if c["type"] == "element"]
    variant = attrs.get("mathvariant", variant)
    css = attrs.get("class", "")
    extra = attrs.keys() - _PRESENTATION_ATTRIBUTES
    if (
        css == "ltx_font_mathcaligraphic"
        and tag == "mi"
        and not variant
        and len(text) == 1
    ):
        if not unicodedata.name(text, "").startswith(
            ("MATHEMATICAL SCRIPT CAPITAL ", "SCRIPT CAPITAL ")
        ):
            raise ValueError("unsupported calligraphic glyph")
        text = unicodedata.normalize("NFKC", text)
        variant = "calligraphic"
    elif (
        css == "ltx_mathvariant_bold"
        and tag in ("mo", "mtext")
        and variant in (None, "bold")
    ):
        variant = "bold"
    elif css not in ("", "ltx_Math"):
        raise ValueError("unsupported style or structure")
    if (
        tag == "mi"
        and variant == "script"
        and attrs.get("data-mjx-variant") == "-tex-calligraphic"
    ):
        extra.discard("data-mjx-variant")
        variant = "calligraphic"
    if tag in _TOKENS and _EM.fullmatch(attrs.get("mathsize", "")):
        extra.discard("mathsize")
    if (
        tag == "mo"
        and _EM.fullmatch(attrs.get("minsize", ""))
        and attrs["minsize"] == attrs.get("maxsize")
    ):
        extra.difference_update(("minsize", "maxsize"))
    if tag == "mo" and attrs.get("fence") in ("true", "false"):
        extra.discard("fence")
    if extra or attrs.get("intent", ":literal") != ":literal":
        raise ValueError("unsupported style or structure")
    if tag in _TOKENS:
        if children or not text:
            raise ValueError("missing token")
        if tag == "mo" and text == "\u200b":
            return ()
        default = "italic" if tag == "mi" and len(text) == 1 else "normal"
        token: tuple = (tag, tuple(_glyph(c, variant or default) for c in text))
        if "mathsize" in attrs or "fence" in attrs or "minsize" in attrs:
            token += (attrs.get("mathsize"), attrs.get("fence"), attrs.get("minsize"))
        return (token,)
    if text.strip():
        raise ValueError("unexpected text")
    if tag == "mspace":
        return ()
    if tag == "mphantom" and not children:
        return ((tag, ()),)
    # MathJax emits the accent command on the enclosing row and leaves
    # mover's accent implicit. Require the actual operator as well.
    command = (
        attrs.get("data-latex", "") if tag == "mrow" and len(children) == 1 else ""
    )
    parts = tuple(_tree(c, variant, accent_command=command) for c in children)
    if tag in _ROWS or tag in ("msqrt", "mtd"):
        row = sum(parts, ())
        return row if tag in _ROWS else ((tag, row),)
    if tag in _SLOTS and len(parts) == _SLOTS[tag] and all(parts):
        accent = attrs.get("accent")
        if tag == "mover" and accent is None and isinstance(node, dict):
            for macro, symbol in ((r"\bar{", "¯"), (r"\tilde{", "~")):
                if accent_command.startswith(macro) and parts[1] == (
                    ("mo", ((symbol, "normal"),)),
                ):
                    accent = "true"
        return ((tag, accent, attrs.get("accentunder"), parts),)
    if tag in ("mtable", "mtr") and parts:
        return ((tag, parts),)
    raise ValueError("unsupported MathML")


def compare_mathml(source: Element, rendered: dict, tex: str) -> dict:
    if r"\includegraphics" in tex:
        return {"status": "graphic_dependency"}
    try:
        before, after = _tree(source), _tree(rendered)
    except ValueError as exc:
        return {"status": "unverified", "reason": str(exc)}
    if not before or before != after:
        return {"status": "mismatch"}
    return {
        "status": "equivalent",
        "structure_sha256": hashlib.sha256(json.dumps(before).encode()).hexdigest(),
    }


def reconcile_mathml(
    source: Element, rendered: dict, tex: str, latex: str, compile_candidate
) -> tuple[str, dict]:
    """Try a source-directed repair on converted TeX only, never on source TeX."""
    proof = compare_mathml(source, rendered, tex)
    if proof["status"] == "unverified":
        # The converted expression can add unsupported MathJax decorations
        # (e.g. empty fences around \middle). Never relax the source checks.
        try:
            _tree(source)
        except ValueError:
            return latex, proof
    elif proof["status"] != "mismatch":
        return latex, proof

    candidate = latex
    if any(node.text == "\u2061" for node in source.iter()):
        # texmath drops explicit function applications, but also uses
        # zero-width spacing for ordinary multiplication. Keep those distinct.
        candidate = re.sub(
            r"(?<!\\hspace\{0pt\})(?<!\u2061)(?<! )(?=\{\(|\\mathrm\{ℓ\}|\\left\(|\{\\mathrm\{[a-zA-Z]+\}\\left\()",
            "\u2061",
            candidate,
        )
        candidate = re.sub(
            r"(\\min \}_\{[^{}]+\})(?=[A-Za-z])", r"\1" + "\u2061", candidate
        )
    if any(node.get("mathsize") for node in source.iter()):
        candidate = _sized_tokens(source, rendered, candidate)
    for node in source.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        value = node.text or ""
        if tag == "mi" and value == "min":
            candidate = candidate.replace(r"\min ", r"\mmlToken{mi}{min}")
        elif tag == "mi" and len(value) == 1:
            char, style = _glyph(value, node.get("mathvariant"))
            if style == "bold-italic" and char.isalpha():
                candidate = candidate.replace(
                    r"\mathbf{" + char + "}", r"\boldsymbol{" + char + "}"
                )
            elif style == "normal" and char in ("…", "ℓ"):
                candidate = candidate.replace(
                    rf"\mathrm{{{char}}}",
                    rf'\mmlToken{{mi}}[mathvariant="normal"]{{{char}}}',
                )
            elif char == "ℜ":
                candidate = re.sub(r"\\Re(?![A-Za-z])", r"\\mmlToken{mi}{ℜ}", candidate)
        elif tag == "mtext" and value == "\xa0":
            candidate = candidate.replace("{}", r"\text{~}")
        elif tag == "mover" and node.get("accent") == "true" and len(node) == 2:
            if node[1].text == "¯":
                candidate = candidate.replace(r"\overline{", r"\bar{")
            elif node[1].text == "~":
                candidate = candidate.replace(r"\overset{\sim }{", r"\tilde{")
        elif tag == "mo":
            candidate = _operator(candidate, node, value)

    if candidate != latex:
        validation = compile_candidate(candidate)
        if validation.valid and validation.mathml:
            corrected = compare_mathml(source, validation.mathml, tex)
            if corrected["status"] == "equivalent":
                return candidate, corrected
    return latex, proof


def _operator(candidate: str, node: Element, value: str) -> str:
    if (size := node.get("minsize")) and value in ("(", ")", "[", "]"):
        command = (r"\left" if value in "([" else r"\right") + _OPERATORS.get(
            value, value
        )
        return candidate.replace(
            command, rf'\mmlToken{{mo}}[minsize="{size}" maxsize="{size}"]{{{value}}}'
        )
    if value == "|" and r"\middle|" in candidate:
        return (
            candidate.replace(r"\left. (", "(")
            .replace(r" \middle| ", r"\mmlToken{mo}{\U007C}")
            .replace(r") \right.", ")")
        )
    if value == "′":
        mark = (
            r'\mmlToken{mo}[mathvariant="bold"]{′}'
            if node.get("mathvariant") == "bold"
            else r"\mmlToken{mo}{′}"
        )
        return candidate.replace("'", "^{" + mark + "}")
    if value in ("↑", "↓", "=") and node.get("mathvariant") == "bold":
        macro = {"↑": r"\uparrow", "↓": r"\downarrow", "=": "="}[value]
        replacement = r"\boldsymbol{" + macro + "}"
    elif value in _OPERATORS:
        macro = _OPERATORS[value]
        attrs = f'fence="{node.get("fence")}"' if node.get("fence") else ""
        if node.get("stretchy") == "false":
            attrs = (attrs + ' stretchy="false"').strip()
        text = {"{": r"\U007B", "}": r"\U007D"}.get(value, value)
        replacement = (
            r"\mmlToken{mo}" + (f"[{attrs}]" if attrs else "") + "{" + text + "}"
        )
    else:
        return candidate
    pattern = re.escape(macro) + (r"(?![A-Za-z])" if macro[-1].isalpha() else "")
    if value in ("[", "]", "{", "}", "‖"):
        # Automatic delimiters already carry their role. A token macro after
        # \left or \right would make an otherwise valid candidate fail.
        pattern = r"(?<!\\left)(?<!\\right)" + pattern
    if macro == "=":
        pattern = r" = "
        replacement = " " + replacement + " "
    return re.sub(pattern, lambda _: replacement, candidate)


def _sized_tokens(source: Element, rendered: dict, latex: str) -> str:
    """Locate the converted tokens by MathJax provenance, keeping their slots."""

    def tokens(tree):
        if tree.get("tagName") in _TOKENS:
            yield tree
        for child in tree.get("children", []):
            yield from tokens(child)

    originals = [
        (n.tag.rsplit("}", 1)[-1], n)
        for n in source.iter()
        if n.tag.rsplit("}", 1)[-1] in _TOKENS and n.text != "\u200b"
    ]
    converted = list(tokens(rendered))
    if len(converted) != len(originals):
        return latex
    result = []
    tail = latex
    for (tag, node), output in zip(originals, converted, strict=True):
        if not (node.get("mathsize") or node.get("minsize")):
            continue
        attrs = output["properties"]
        command = attrs.get("data-latex")
        text = node.text or ""
        if not command or not all(
            c.isalnum() or c in "().,=←∼+−∈≤⊤~-\xa0" for c in text
        ):
            return latex
        if attrs.get("mathvariant") == "bold":
            command = r"\mathbf{" + command + "}"
        prefix, matched, tail = tail.partition(command)
        if not matched:
            return latex
        props = []
        if node.get("class") == "ltx_mathvariant_bold":
            props.append('mathvariant="bold"')
        elif tag == "mi" and len(text) == 1:
            text, variant = _glyph(text, None)
            if variant:
                props.append(f'mathvariant="{variant}"')
        glyphs = "".join(c["value"] for c in output["children"] if c["type"] == "text")
        if glyphs != text and (text, glyphs, command) != ("~", "∼", r"\sim"):
            return latex
        props.extend(
            f'{key}="{node.get(key)}"'
            for key in ("mathsize", "minsize", "maxsize")
            if node.get(key)
        )
        if node.get("stretchy") == "false":
            props.append('stretchy="false"')
        text = text.replace("\xa0", r"\U00A0")
        result.append(prefix + rf"\mmlToken{{{tag}}}[{' '.join(props)}]{{{text}}}")
    return "".join(result) + tail
