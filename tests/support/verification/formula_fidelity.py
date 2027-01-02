"""Independent comparisons of explicit TeX or observable MathML facts.

For presentation MathML compare the ordered symbols and the positions of
scripts, fractions and roots. This is not a mathematical equivalence test.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import asdict
from urllib.parse import urljoin, urlsplit
from xml.etree.ElementTree import Element

from bs4 import Tag

from paper_fetch.models.segments import (
    MathInline,
    ObjectEmbed,
    SourceRef,
    Text,
    walk_content,
)
from paper_fetch.xml_security import MATHML_FRAGMENT_LIMITS, XmlParseFailure, parse_xml

from .fidelity import Checks


def _name(node: Tag | Element) -> str:
    return node.name if isinstance(node, Tag) else node.tag.rsplit("}", 1)[-1]


def _text(node: Tag | Element) -> str:
    return (
        node.get_text() if isinstance(node, Tag) else "".join(node.itertext())
    ).strip()


def formula_script(node: Tag) -> str:
    """Identify a native formula script by its explicit MIME type."""
    mime = re.sub(r"\s*;\s*", ";", str(node.get("type", "")).strip().casefold())
    if mime in {"math/mml", "text/mml", "application/mathml+xml"}:
        return "mathml"
    if mime in {"math/tex", "math/tex;mode=display", "text/tex", "application/x-tex"}:
        return "tex"
    return ""


def is_source_display(node: Tag) -> bool:
    """Native display with a separately placed expression and publisher label."""
    classes = node.get("class", ())
    if "display-formula" in classes:
        return True
    if "disp-formula" in classes and node.css.match(".formula-wrap > .disp-formula"):
        # Silverchair places the printed label after this expression. Its
        # sibling text is checked in place within the enclosing paragraph.
        return True
    if node.name in {"math", "mjx-container"} and node.css.match(
        ".html-disp-formula-info > .f > :only-child,"
        ".html-disp-formula-info > .f > .MathJax_Preview > math[display=block]"
    ):
        return True
    if "formula" in classes and (
        node.css.match("div.p > div.formula")
        or node.find_parent(class_=["display", "equation"])
    ):
        return True
    if "NLM_disp-formula" in classes:
        return not node.find_parent(class_="hidden") and (
            "disp-formula" in classes or node.find("mtable") is not None
        )
    return (
        "inline-equation" in classes
        and node.find(class_="inline-equation__label") is not None
    )


def _tex(nodes: list[Tag | Element]) -> str:
    for node in nodes:
        name = _name(node)
        if name == "tex-math" and isinstance(node, Tag):
            # The rendered Xplore DOM puts the publisher TeX in a script
            # alongside the MathJax glyph tree. The latter has lost structure.
            if node.select_one(':scope > script[type^="math/tex"]'):
                continue
        if (
            name == "img"
            and node.get("role") == "math"
            and not any(_name(n) == "math" for n in nodes)
        ):
            alt = str(node.get("alt", "")).strip()
            if alt.startswith("$") and alt.endswith("$") and alt[1:-1].strip():
                return alt[1:-1]
        if (
            name == "tex-math"
            or (name == "annotation" and "tex" in str(node.get("encoding", "")).lower())
            or (
                name == "script"
                and isinstance(node, Tag)
                and formula_script(node) == "tex"
            )
            or (
                name in {"span", "div"}
                and isinstance(node, Tag)
                and (
                    {"mathjax-tex", "tex-math"}.intersection(node.get("class", ()))
                    or "inline-formula" in node.get("class", ())
                    and _text(node).strip("\u2060\u200b\ufeff").startswith("|$")
                    and _text(node).strip("\u2060\u200b\ufeff").endswith("$|")
                )
            )
        ):
            value = _text(node).strip("\u2060\u200b\ufeff")
            if value.startswith("|$") and value.endswith("$|"):
                value = value[1:-1]
            for left, right in (
                ("$$", "$$"),
                ("$", "$"),
                (r"\(", r"\)"),
                (r"\[", r"\]"),
            ):
                if value.startswith(left) and value.endswith(right):
                    value = value[len(left) : -len(right)]
                    break
            if value.strip():
                return value
    for node in nodes:
        if (
            _name(node) == "math"
            and node.get("alttext")
            and (
                re.search(r"\\[A-Za-z]+", str(node.get("alttext", "")))
                or isinstance(node, Tag)
                and {"ltx_Math", "ltx_math_unparsed"}.intersection(
                    node.get("class", ())
                )
            )
        ):
            return str(node.get("alttext"))
    return ""


_GREEK = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma tau upsilon phi chi psi omega".split()
_MACROS = dict(zip(_GREEK, "αβγδεζηθικλμνξοπρστυφχψω", strict=True))
_MACROS.update({k.title(): v.upper() for k, v in _MACROS.items()})
_MACROS.update(
    {
        "varrho": "ϱ",
        "epsilon": "ϵ",
        "varepsilon": "ε",
        "textbackslash": "\\",
        "backslash": "\\",
        "varphi": "ϕ",
        "vartheta": "ϑ",
        "sum": "∑",
        "prod": "∏",
        "infty": "∞",
        "partial": "∂",
        "cdot": "⋅",
        "circ": "∘",
        "ast": "∗",
        "star": "⋆",
        "exists": "∃",
        "sim": "∼",
        "cong": "≅",
        "mapsto": "↦",
        "wp": "℘",
        "Leftarrow": "⇐",
        "rightleftharpoons": "⇌",
        "rightleftarrows": "⇄",
        "longmapsto": "⟼",
        "imath": "ı",
        "jmath": "ȷ",
        "lessgtr": "≶",
        "gtrapprox": "⪆",
        "tilde": "∼",
        "widetilde": "∼",
        "otimes": "⊗",
        "odot": "⊙",
        "top": "⊤",
        "bot": "⊥",
        "notin": "∉",
        "lfloor": "⌊",
        "rfloor": "⌋",
        "lceil": "⌈",
        "rceil": "⌉",
        "triangleq": "≜",
        "bigtriangleup": "△",
        "uparrow": "↑",
        "downarrow": "↓",
        "longrightarrow": "⟶",
        "Longrightarrow": "⟹",
        "leftrightarrow": "↔",
        "longleftrightarrow": "⟷",
        "Leftrightarrow": "⇔",
        "asymp": "≍",
        "uplus": "⊎",
        "lbrack": "[",
        "rbrack": "]",
        "langle": "⟨",
        "rangle": "⟩",
        "prime": "′",
        "dagger": "†",
        "ddagger": "‡",
        "bullet": "∙",
        "forall": "∀",
        "in": "∈",
        "parallel": "∥",
        "|": "∥",
        "mid": "|",
        "oplus": "⊕",
        "Rightarrow": "⇒",
        "varnothing": "∅",
        "vdots": "⋮",
        "ddots": "⋱",
        "underset": "under",
        "hat": "ˆ",
        "widehat": "ˆ",
        "bar": "¯",
        "overline": "¯",
        "smile": "⌣",
        "times": "×",
        "div": "÷",
        "pm": "±",
        "mp": "∓",
        "le": "≤",
        "ge": "≥",
        "leq": "≤",
        "leqslant": "⩽",
        "geq": "≥",
        "neq": "≠",
        "cap": "∩",
        "cup": "∪",
        "approx": "≈",
        "simeq": "≃",
        "gtrsim": "≳",
        "lesssim": "≲",
        "propto": "∝",
        "equiv": "≡",
        "hbar": "ℏ",
        "hslash": "ℏ",
        "check": "ˇ",
        "ll": "≪",
        "gg": "≫",
        "ell": "ℓ",
        "subset": "⊂",
        "subseteq": "⊆",
        "vee": "∨",
        "wedge": "∧",
        "land": "∧",
        "lor": "∨",
        "ldots": "…",
        "dots": "…",
        "cdots": "⋯",
        "to": "→",
        "rightarrow": "→",
        "leftarrow": "←",
        "nabla": "∇",
        "int": "∫",
        "oint": "∮",
        "frac": "fraction",
        "dfrac": "fraction",
        "tfrac": "fraction",
        "sqrt": "root",
    }
)
_FORMAT = set(
    "text textnormal textrm textit textbf mathrm mathsf mathit mathbf boldsymbol bm mathcal mathbb mathop mathord operatorname left middle right displaystyle limits nolimits quad qquad thinspace overset vec dot ddot underline".split()
)


_ALIASES = str.maketrans("−·〈〉'〈〉∆•‾°∣‖", "-⋅⟨⟩′⟨⟩Δ∙¯∘|∥")


def _symbols(value: str) -> Iterator[str]:
    for char in value.translate(_ALIASES).replace("″", "′′").replace("‴", "′′′"):
        if (
            char
            in "+-=<>:.,/\\^_!%$±∓×÷⋅∑∏∞∩∪≈≃≳≲∝≅≤⩽≥≠≡∫∮∂∇←→↦⟼∘∼⟨⟩′⌣¯ˆ()[]{}∗⋆*⚫∥|∀∃∈⊕⇒∅⋮⋱…⋯∙︸;ˇ≪≫≶⪆⊂⊆∨∧⊎⊗⟦⟧⊤⊥⊙∉⌊⌋⌈⌉≜⟶⟹✓†‡↔⟷⇔≍℘⇐⇌⇄⌀√∊△↑↓"
        ):
            yield char
        else:
            yield from (v for v in unicodedata.normalize("NFKC", char) if v.isalnum())


def _mathml(node: Tag | Element) -> Iterator[str]:
    name = _name(node)
    if name == "mo" and _text(node) == "~":
        yield "∼"
        return
    if name == "mo" and node.get("mathvariant") == "bold" and _text(node) in {"↑", "↓"}:
        yield "bold:" + _text(node)
        return
    if name == "mtext":
        if (
            isinstance(node, Tag)
            and "ltx_mathvariant_bold" in node.get("class", ())
            and (size := node.get("mathsize"))
        ):
            # LaTeXML table headings use sized bold labels, including a
            # non-breaking space at the start of a subscript.
            yield f"mtext:bold:{size}:{node.get_text()}"
            return
        # Elsevier carries the TeX escape for literal underscores in mtext.
        yield from _symbols(_text(node).replace(r"\_", "_"))
        return
    if name in {"mi", "mn", "mo", "ms"}:
        if name in {"mi", "mo"} and _text(node) in {"⌀", "√", "∊"}:
            yield name + ":" + _text(node)
            return
        if name == "mi" and node.get("mathvariant") == "monospace":
            yield "monospace"
        if name == "mi" and node.get("mathvariant") == "bold-fraktur":
            yield "bold-fraktur"
        elif name in {"mi", "mn"} and (
            node.get("mathvariant") == "fraktur"
            or len(_text(node)) == 1
            and unicodedata.name(_text(node), "").startswith(
                ("MATHEMATICAL FRAKTUR ", "BLACK-LETTER CAPITAL ")
            )
        ):
            yield "fraktur"
        yield from _symbols(_text(node))
        return
    if name in {"annotation", "annotation-xml", "mphantom"}:
        return
    if name == "mfrac":
        yield "fraction"
    if name in {"msqrt", "mroot"}:
        yield "root"
    children = node.find_all(recursive=False) if isinstance(node, Tag) else list(node)
    if name == "menclose" and node.get("notation") == "updiagonalstrike":
        yield "cancel"
        for child in children:
            yield from _mathml(child)
        yield "/cancel"
        return
    if (
        name == "mmultiscripts"
        and [_name(child) for child in children]
        in (["mo", "mprescripts", "mrow", "mrow"], ["mi", "mprescripts", "none", "mo"])
        and not _text(children[2]).strip()
        and _text(children[3]).strip()
    ):
        # A left script in MathML follows the base in the tree. The converter
        # writes its explicit empty subscript and superscript before the base.
        yield "subscript"
        yield "^"
        yield from _mathml(children[3])
        yield from _mathml(children[0])
        return
    if name == "mroot" and len(children) == 2:
        yield "["
        yield from _mathml(children[1])
        yield "]"
        yield from _mathml(children[0])
        return
    if name == "mfenced":
        yield from _symbols(str(node.get("open", "(")))
        separators = str(node.get("separators", ",")).replace(" ", "")
        for i, child in enumerate(children):
            if i and separators:
                yield from _symbols(separators[min(i, len(separators)) - 1])
            yield from _mathml(child)
        yield from _symbols(str(node.get("close", ")")))
        return
    if name == "munderover" and len(children) == 3 and _text(children[0]) in {"⇌", "⇄"}:
        # texmath nests the over-script inside the under-script.
        yield "under"
        yield from _mathml(children[1])
        yield from _mathml(children[2])
        yield _text(children[0])
        return
    if name == "mover" and len(children) == 2:
        accent = _text(children[1])
        accents = {
            "^": "ˆ",
            "\u0302": "ˆ",
            "¯": "¯",
            "\u0304": "¯",
            "‾": "¯",
            "⌣": "⌣",
            "ˇ": "ˇ",
            "∼": "∼",
            "~": "∼",
            "˜": "∼",
            "ˆ": "ˆ",
            "\u0303": "∼",
        }
        if accent in accents:
            yield accents[accent]
        else:
            yield from _mathml(children[1])
        yield from _mathml(children[0])
        return
    if (
        name == "munder"
        and len(children) == 2
        and _text(children[0]).removesuffix("\u2061") not in {"∑", "∏", "lim"}
    ):
        if _text(children[1]) == "⏟":
            yield "underbrace"
            yield from _mathml(children[0])
            return
        yield "under"
        yield from _mathml(children[1])
        yield from _mathml(children[0])
        return
    # A parenthesized, unruled stack includes its own delimiters in \binom.
    # Keep it distinct from a parenthesized fraction with a visible bar.
    binomials = {
        i
        for i, item in enumerate(children)
        if _name(item) == "mfrac"
        and item.get("linethickness") == "0pt"
        and 0 < i < len(children) - 1
        and _name(children[i - 1]) == _name(children[i + 1]) == "mo"
        and (_text(children[i - 1]), _text(children[i + 1])) == ("(", ")")
    }
    for index, child in enumerate(children):
        if index - 1 in binomials or index + 1 in binomials:
            continue
        if index in binomials:
            yield "binom"
            yield from _mathml(child)
            continue
        if index and name == "mtable" and _name(child) in {"mtr", "mlabeledtr"}:
            yield "row"
        if name == "mlabeledtr" and index == 0:
            continue
        if index == 1 and name == "mfrac":
            yield "denominator"
        # A degree sign in a sequence of units or after a number is raised
        # intrinsically. A lone degree inside msup already has that position.
        if (
            name == "mrow"
            and len(children) > 1
            and _name(child) == "mo"
            and _text(child) == "°"
        ):
            yield "^"
        if index == 1 and name in {"msub", "msubsup", "munderover", "munder"}:
            yield "subscript"
        if (index == 1 and name == "msup") or (
            index == 2 and name in {"msubsup", "munderover"}
        ):
            if not re.fullmatch("[′″‴\x27]+", "".join(_text(child).split())):
                yield "^"
        yield from _mathml(child)


def _latex_symbols(value: str) -> Iterator[str]:
    # Compare MathML operators as glyphs, keeping their exact position.
    # Fixed delimiters have equal minimum and maximum sizes.
    value = re.sub(
        r'\\mmlToken\{mo\}(?:\[stretchy="false"\]|\[minsize="([0-9.]+em)" maxsize="\1"\])?'
        r"\{([⊤′()\[\]]|\\U007[BD])\}",
        lambda m: {r"\U007B": r"\{", r"\U007D": r"\}", "′": r"\prime"}.get(m[2], m[2]),
        value,
    )
    # Keep the sequence, including multiple instances of the same identifier.
    # A prime is superscript by definition. A separate caret for the same
    # prime group is optional in TeX and presentation MathML.
    value = re.sub(r"\^\{(?:\{\})?((?:'|\\prime\s*|\\mathrm\{′\})+)\}", r"\1", value)
    value = re.sub(r"\\begin\{array\}\s*\{[rlc| ]+\}", "", value)
    value = value.replace(r"\begin{pmatrix}", "(").replace(r"\end{pmatrix}", ")")
    value = value.replace(r"\begin{bmatrix}", "[").replace(r"\end{bmatrix}", "]")
    value = value.replace(r"\begin{Bmatrix}", r"\{").replace(r"\end{Bmatrix}", r"\}")
    value = value.replace(r"\begin{cases}", r"\{")
    value = value.replace(r"\phantom{}", " ")
    value = re.sub(r"\\mkern\s*[+-]?[.0-9]+mu", "", value)
    value = re.sub(r"\\(?:begin|end)\{[^}]*\}", "", value)
    value = re.sub(r"\\hspace\{[+-]?[.0-9]+[a-z]+\}", " ", value)
    value = re.sub(r"\\(?:left|right)\s*\.", "", value)
    # MathML munder with a limit operator represents a lower limit.
    value = re.sub(
        r"\\underset\{((?:[^{}]|\{[^{}]*\})+)\}\{\\lim\s*\}", r"\\lim_{\1}", value
    )
    value = value.replace(r'\mmlToken{mi}[mathvariant="normal"]{…}', "…")
    groups: list[str] = []
    numerator = False
    for match in re.finditer(
        r"\\mmlToken\{(mi|mo)\}\{([⌀√∊])\}|"
        r'\\mmlToken\{mtext\}\[mathvariant="bold" mathsize="([0-9.]+em)"\]\{([^{}]*)\}|'
        r"\\boldsymbol\{\\(up|down)arrow\}|"
        r"\\[A-Za-z]+|\\.|\S",
        value,
    ):
        term = match.group()
        if match[1]:
            yield match[1] + ":" + match[2]
            continue
        if match[3]:
            yield "mtext:bold:" + match[3] + ":" + match[4].replace(r"\U00A0", "\xa0")
            continue
        if match[5]:
            yield "bold:↑" if match[5] == "up" else "bold:↓"
            continue
        # Bare TeX dollars delimit math. Only \$ supplies a literal symbol.
        if term == "$":
            continue
        if term == r"\\":
            yield "row"
            continue
        if term == "_":
            yield "subscript"
            continue
        if term == "'":
            yield "′"
            continue
        if term == "{":
            groups.append(
                "denominator"
                if numerator
                else "/cancel"
                if value.endswith(r"\cancel", 0, match.start())
                else ""
            )
            numerator = False
            continue
        if term == "}":
            if groups and (end := groups.pop()):
                yield end
            continue
        if term.startswith("\\"):
            macro = term[1:]
            if macro == "cancel":
                yield "cancel"
                continue
            if macro in _FORMAT or macro in {",", ";", ":", "!"}:
                continue
            if macro == "mathtt":
                yield "monospace"
                continue
            if macro == "mathfrak":
                yield (
                    "bold-fraktur"
                    if value.endswith(r"\boldsymbol{", 0, match.start())
                    else "fraktur"
                )
                continue
            if macro == "Re":
                yield "fraktur"
                yield "R"
                continue
            term = _MACROS.get(macro, macro)
        if term == "binom":
            yield "binom"
            term = "fraction"
        if term in {"fraction", "root", "under", "underbrace"}:
            yield term
            numerator = term == "fraction"
        else:
            yield from _symbols(term)


def display_units(node: Element) -> Iterator[tuple[Element, str]]:
    """Read equation numbers where the source actually places them."""
    math = next((c for c in node.iter() if _name(c) == "math"), None)
    if math is not None and not _tex(list(node.iter())):
        rows = [row for row in math.iter() if _name(row) == "mlabeledtr"]
        if rows:
            for row in rows:
                yield row, _text(row[0]) if len(row) else ""
            return
    yield node, next((_text(c) for c in node if _name(c) == "label"), "")


def formula_occurrences(article):
    """Index formula occurrences in their containing article fields."""

    def fields():
        for section in article.sections:
            yield section.section_id, (*section.rich_heading, *section.segments)
        for reference in article.references:
            yield None, reference.segments
        if article.object_registry:
            for obj in article.object_registry.objects.values():
                yield obj.section_id, (*obj.rich_title, *obj.rich_caption, *obj.notes)
                for part in obj.parts:
                    for group in part.groups:
                        for row in group.rows:
                            for cell in row:
                                yield obj.section_id, cell.content

    for sid, content in fields():
        for item in walk_content(content):
            if (
                isinstance(item, MathInline)
                or isinstance(item, ObjectEmbed)
                and item.role == "formula"
            ):
                yield item, sid


def check_expression_origin(checks: Checks, obj, expected_path: str | None) -> None:
    """A recovered expression must point at the exact node in the navigation response."""
    resource = "subresources/main-document.html"
    recovered = [o.source for o in obj.origins if o.role == "expression"]
    parsed = [r for r in obj.representations if r.role == "structured_markdown"]
    if (
        expected_path is None
        and not recovered
        and not any(r.source_locator.get("resource_id") == resource for r in parsed)
    ):
        return
    original = SourceRef(resource, expected_path or "", "expression")
    checks.check(
        "G4",
        bool(original.node_path)
        and recovered == [original]
        and len(parsed) == 1
        and parsed[0].source_locator == asdict(original),
        "object_binding_unresolved",
        resource + original.node_path,
        obj.object_id,
    )


def check_wiley_alternatives(
    checks: Checks, sources, root: Tag, nodes, article
) -> None:
    """Match the adjacent bitmap to its native expression, including a saved main document."""
    registry = article.object_registry
    if not registry:
        return
    base = sources.resources["primary"].url

    def pairs(page):
        for image in page.select(".fallback__mathEquation[data-altimg]"):
            sibling = image.find_next_sibling()
            if sibling is None or sibling.name not in {"math", "mjx-container"}:
                continue
            if any(
                str(t).strip()
                for t in image.next_siblings
                if not isinstance(t, Tag) and t.find_previous_sibling() is image
            ):
                continue
            native = sibling if sibling.name == "math" else sibling.find("math")
            if not native:
                continue
            url = urljoin(base, image["data-altimg"])
            if (location := native.get("location")) and urlsplit(url).path.split("/")[
                -1
            ] != urlsplit(str(location)).path.split("/")[-1]:
                continue
            yield image, native, url

    primary = list(pairs(root))
    if not primary:
        return
    from .source_coverage import source_elements

    resource_id = "subresources/main-document.html"
    raw = sources.roots.get(resource_id)
    raw_paths = (
        {
            id(e): path
            for path, e in source_elements(raw)
            if isinstance(e, Tag) and e.name == "math"
        }
        if isinstance(raw, Tag)
        else {}
    )
    alternative = defaultdict(list)
    if isinstance(raw, Tag):
        page_dois = [
            doc.select_one('meta[name="citation_doi"][content]') for doc in (raw, root)
        ]
        if all(
            tag and tag["content"].strip().casefold() == (article.doi or "").casefold()
            for tag in page_dois
        ):
            for _, native, url in pairs(raw):
                alternative[url].append(native)
    counts = Counter(url for _, _, url in primary)
    paths = {id(n): k for k, n in nodes.items()}
    expressions = defaultdict(list)
    for item, sid in formula_occurrences(article):
        if item.source.resource_id == "primary":
            expressions[item.source.node_path].append((item, sid))
    for image, native, url in primary:
        where = paths[id(image)]
        witness = native
        if (
            not native.get_text(strip=True)
            and counts[url] == 1
            and len(alternative[url]) == 1
            and alternative[url][0].get_text(strip=True)
        ):
            witness = alternative[url][0]
            checks.recovered_math[id(native)] = witness
        wrapper = native.find_parent("mjx-container")
        captured = wrapper.get("data-paper-fetch-mathml") if wrapper else None
        structured = bool(witness.get_text(strip=True) or captured)
        candidates = [
            pair
            for ancestor in (native, *native.parents)
            for pair in expressions.get(paths.get(id(ancestor)), ())
        ]
        location = "primary" + where
        if len(candidates) != 1:
            checks.issue("G3", "object_missing", location)
            continue
        actual, sid = candidates[0]
        oid = (
            actual.formula_object_id
            if isinstance(actual, MathInline)
            else actual.object_id
        )
        obj = registry.objects.get(oid)
        if not obj:
            checks.issue("G3", "object_missing", location)
            continue
        if structured:
            check_formula(
                checks,
                wrapper if captured else witness,
                actual,
                source=location,
                target=obj.object_id,
            )
        else:
            # The lazy MathJax shell is empty. At this precise source position
            # only the publisher's adjoining bitmap supplies the expression.
            checks.recovered_math[id(native)] = image
        bitmaps = [r for r in obj.representations if r.role == "image"]
        parsed = [r for r in obj.representations if r.role == "structured_markdown"]
        check_expression_origin(
            checks,
            obj,
            raw_paths.get(id(witness), "") if witness is not native else None,
        )
        checks.check(
            "G3",
            len(bitmaps) == 1
            and bitmaps[0].selected != structured
            and len(parsed) == int(structured)
            and all(r.selected for r in parsed),
            "representation_missing",
            location,
            obj.object_id,
        )
        checks.check(
            "G4",
            obj.kind == "formula"
            and obj.section_id == sid
            and any(r.source_locator.get("url") == url for r in bitmaps)
            and (
                not structured
                or any(
                    o.source.node_path == where and o.role == "image"
                    for o in obj.origins
                )
            ),
            "object_binding_unresolved",
            location,
            obj.object_id,
        )


def _tex_diagnostic(
    checks: Checks,
    node: Tag | Element,
    actual: MathInline,
    expression: str,
    original: bool,
) -> bool:
    """Compare the immutable TeX and compiler response to the exported diagnosis."""
    if checks.tex_validations is None:
        # Isolated field comparisons can check a literal but have no document
        # compiler scope. The article audit always supplies a response map.
        return original and not actual.degraded
    # An equation row may present several native inline cells as one display.
    display = node.get("display") == "block" if node.get("display") else actual.display
    responses = checks.tex_validations.get((expression, display), ())
    if not responses or len({r.valid for r in responses}) != 1:
        return False
    rejected = not responses[0].valid
    converted = not original
    if (not converted and actual.degraded != rejected) or (converted and not rejected):
        return False
    value = actual.latex if converted else expression
    if converted:
        fallback = checks.tex_validations.get((value, display), ())
        if not fallback or not all(r.valid for r in fallback):
            return False
    for d in checks.formula_diagnostics:
        if (
            d.get("source_tex") != expression
            or d.get("final_latex") != value
            or (node.get("id") and d.get("node_id") != node.get("id"))
            or d.get("valid") is not (converted or not rejected)
            or bool(d.get("backend")) != converted
        ):
            continue
        errors = d.get("validation_errors")
        if not rejected:
            return not errors
        if not errors or not all(not r.error or r.error in errors for r in responses):
            continue
        if converted:
            styles = d.get("style_degradations")
            if not actual.degraded:
                proof = d.get("equivalence") or {}
                return bool(
                    not styles
                    and proof.get("status") == "equivalent"
                    and proof.get("structure_sha256")
                    and any(
                        v.mathml
                        and v.node_id == node.get("id")
                        and v.source_tex == expression
                        and v.backend == d["backend"]
                        for v in fallback
                    )
                )
            if not styles or (
                re.search(r"\\sc(?![A-Za-z])", expression)
                and "small-caps" not in styles
            ):
                continue
        return True
    return False


def _mathml_diagnostic(checks: Checks, math: Tag | Element, actual: MathInline) -> bool:
    """Match successful compiler inputs to diagnoses after checking native symbols."""
    if checks.tex_validations is None:
        return True
    # Identical anonymous nodes can share one conversion. Distinct native IDs
    # remain distinct even if they produce the same LaTeX. Public diagnoses do
    # not carry display mode, so count the successful inputs across both modes.
    native_id = math.get("id")
    compiled: Counter[tuple[str, str]] = Counter()
    current = False
    for display in (True, False):
        for result in checks.tex_validations.get((actual.latex, display), ()):
            if (
                result.valid
                and not result.source_tex
                and result.backend
                and (not native_id or result.node_id == native_id)
            ):
                current |= actual.display == display
                compiled[result.node_id, result.backend] += 1
    if not current or actual.degraded:
        return False
    recorded = Counter(
        (entry.get("node_id"), entry.get("backend"))
        for entry in checks.formula_diagnostics
        if entry.get("source_tex") == ""
        and entry.get("final_latex") == actual.latex
        and entry.get("valid") is True
        and (not native_id or entry.get("node_id") == native_id)
    )
    return recorded == compiled


def check_formula(
    checks: Checks,
    node: Tag | Element,
    actual: MathInline | ObjectEmbed | Text | None,
    *,
    source: str,
    target: str,
) -> bool:
    """Check a single source formula against its model occurrence."""
    nodes = [node, *node.find_all(True)] if isinstance(node, Tag) else list(node.iter())
    if isinstance(node, Tag):
        original = next(
            (
                n.get("data-paper-fetch-mathml")
                for n in nodes
                if n.get("data-paper-fetch-mathml")
            ),
            None,
        )
        if original:
            try:
                nodes = list(
                    parse_xml(str(original), limits=MATHML_FRAGMENT_LIMITS).iter()
                )
            except XmlParseFailure:
                checks.fail("G2", "formula_evidence_missing", source, target)
                return False
    math = next((n for n in nodes if _name(n) in {"math", "mlabeledtr"}), None)
    witness = checks.recovered_math.get(id(node))
    if isinstance(witness, Tag) and witness.name == "math":
        math = witness
    if isinstance(witness, Tag) and "tex-math" in witness.get("class", ()):
        nodes.append(witness)
    if (
        math is not None
        and (alternate := checks.recovered_math.get(id(math))) is not None
    ):
        if alternate.name == "math":
            math = alternate
        else:
            nodes.append(alternate)
    if math is None and isinstance(node, Tag):
        for embedded in nodes:
            if (
                isinstance(embedded, Tag)
                and embedded.name == "script"
                and formula_script(embedded) == "mathml"
            ):
                try:
                    # Raw HTML script text can still carry named HTML spaces.
                    raw = str(embedded.string).replace("&nbsp;", "&#160;")
                    math = parse_xml(raw, limits=MATHML_FRAGMENT_LIMITS)
                except XmlParseFailure:
                    checks.issue("G2", "formula_evidence_missing", source, target)
                break
    if (
        isinstance(node, Tag)
        and node.name == "script"
        and isinstance(actual, MathInline)
    ):
        display = (
            math is not None and math.get("display") == "block"
        ) or "mode=display" in node.get("type", "").lower()
        checks.check(
            "G2", actual.display == display, "inline_semantics_lost", source, target
        )
    bitmap = any(
        isinstance(n, Tag)
        and "fallback__mathEquation" in n.get("class", ())
        and n.get("data-altimg")
        for n in nodes
    )
    if bitmap and math is not None and not _text(math).strip():
        math = None
    expression = _tex(nodes)
    image = bitmap or any(
        _name(n) in {"graphic", "inline-graphic", "img"}
        or (_name(n) == "link" and bool(n.get("locator")))
        for n in nodes
    )
    degraded = isinstance(actual, MathInline) and actual.degraded
    latex = actual.latex if isinstance(actual, MathInline) else ""
    # In TeX, spaces delimit control words and a newline terminates a comment.
    original = bool(expression and latex.strip() == expression.strip())
    if (
        isinstance(witness, Tag)
        and "tex-math" in witness.get("class", ())
        and isinstance(node, Tag)
        and node.name == "div"
        and node.select_one(":scope > .label, :scope > .disp-formula-label")
    ):
        from .cambridge import matches_display

        original = matches_display(node, expression, latex)
        if original:
            # Cambridge displays use an independently checked source label
            # and alignment envelope. The worker receives this tagged form.
            expression = latex
    if degraded:
        checks.issue("G2", "formula_degraded", source, target)
    if expression:
        diagnosed = isinstance(actual, MathInline) and _tex_diagnostic(
            checks, node, actual, expression.strip(), original
        )
        checks.check("G4", diagnosed, "formula_diagnostic_missing", source, target)
    if original:
        same = True
    elif math is not None:
        tokens = tuple(_mathml(math))
        if not tokens:
            checks.fail("G2", "formula_evidence_missing", source, target)
            return False
        same = tokens == tuple(_latex_symbols(latex))
        if not expression and isinstance(actual, MathInline):
            checks.check(
                "G4",
                _mathml_diagnostic(checks, math, actual),
                "formula_diagnostic_missing",
                source,
                target,
            )
    elif expression:
        same = False
    else:
        diagnosed = isinstance(actual, MathInline) and actual.degraded
        if image:
            diagnosed = isinstance(actual, ObjectEmbed) and actual.role == "formula"
        missing = (
            isinstance(actual, Text)
            and not image
            and actual.value
            == (
                "[Formula unavailable: " + label + "]"
                if (
                    label := next(
                        (
                            _text(n).strip()
                            for n in nodes
                            if _name(n) == "label" and _text(n).strip()
                        ),
                        "",
                    )
                )
                else "[Formula unavailable]"
            )
        )
        diagnosed |= missing
        checks.check("G4", diagnosed, "formula_diagnostic_missing", source, target)
        if not image and not (isinstance(actual, MathInline) and actual.degraded):
            checks.issue("G2", "formula_degraded", source, target)
        same = diagnosed and (
            image or missing or bool(latex and latex.strip() == _text(node))
        )
    checks.check("G2", same, "inline_semantics_lost", source, target)
    return same
