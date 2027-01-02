"""Compare Cambridge Core formula occurrences with their two source documents."""

import re
from collections import Counter, defaultdict
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import Tag

from paper_fetch.extraction.source_ledger import DocumentSources
from paper_fetch.models.schema import ArticleModel
from paper_fetch.models.segments import MathInline

from .fidelity import Checks
from .formula_fidelity import (
    check_expression_origin,
    check_formula,
    formula_occurrences,
)
from .source_coverage import _inspect


def matches_display(node: Tag, expression: str, latex: str) -> bool:
    """Read a display number and compare the unchanged inner source TeX."""
    body, tag, number = latex.rpartition(r"\tag{")
    label = node.select_one(":scope > .label, :scope > .disp-formula-label")
    if not tag or not number.endswith("}") or label is None:
        return False
    original = label.get_text(strip=True)
    if number[:-1] != (
        original[1:-1]
        if original.startswith("(") and original.endswith(")")
        else original
    ):
        return False
    source = expression.strip()
    body = body.strip()
    if environment := re.match(r"\\begin\{(equation|align|gather)\}", source):
        name = environment[1]
        end = r"\end{" + name + "}"
        if not source.endswith(end):
            return False
        source = source[environment.end() : -len(end)].strip()
        if name != "equation":
            layout = name + "ed"
            left, right = r"\begin{" + layout + "}", r"\end{" + layout + "}"
            if not (body.startswith(left) and body.endswith(right)):
                return False
            body = body[len(left) : -len(right)].strip()
    return body == source


def _graphic_key(image: Tag) -> str:
    return str(
        image.get("data-original-image")
        or image.get("data-src")
        or image.get("src")
        or ""
    )


def _image_key(url: str) -> str:
    # Cambridge's original, optimised image and thumbnail use distinct
    # version URNs, with one shared article and figure/table identifier.
    loc = urlsplit(url)
    if loc.netloc and loc.hostname != "static.cambridge.org":
        return ""
    path = unquote(loc.path)
    if not (
        path.startswith("/binary/version/id/urn:cambridge.org:id:")
        or loc.scheme == "urn"
        and path.startswith("cambridge.org:id:binary:")
    ):
        return ""
    match = re.search(r"[:-]([a-zA-Z0-9]+_(?:fig|tab)[a-zA-Z0-9]+)\.[\w]+$", path)
    return match[1] if match else ""


def citation_hints(caption: Tag) -> tuple[Tag, ...]:
    """Accessibility names precede the printed reference inside the same link."""
    return tuple(
        hint
        for hint in caption.select('a.xref.bibr[href^="#"] > span.show-for-sr')
        if any(node.get_text(strip=True) for node in hint.next_siblings)
    )


def check_gallery(
    checks: Checks, page: Tag, resource: str, registered: set[int] | None = None
) -> set[int]:
    # The separate media panel can contain the same caption with placeholder
    # URLs. Compare the whole caption (including TeX) within each document.
    def signature(caption):
        hidden = {id(s) for hint in citation_hints(caption) for s in hint.strings}
        visible = "".join(s for s in caption.strings if id(s) not in hidden)
        return "".join(visible.split()), len(caption.select("img.mathjax-alternative"))

    originals = defaultdict(list)
    for caption in page.select(".fig-ada > .caption, .table-wrap-ada > .caption"):
        originals[signature(caption)].append(caption.parent)
    covered = set()
    for item in page.select("#figures-tab .figures__item"):
        title = item.select_one(".caption")
        matches = originals.get(signature(title), []) if title else []
        mirror = item.select_one(".figures__item__image-box > img.graphic")
        original = (
            matches[0].select_one(".figure-thumb img") if len(matches) == 1 else None
        )
        identity = _image_key(_graphic_key(original)) if original else ""
        valid = bool(
            identity
            and original
            and (
                not original.get("data-src")
                or _image_key(str(original["data-src"])) == identity
            )
            and mirror
            and all(
                _image_key(str(mirror.get(k, ""))) == identity
                for k in ("data-src", "data-enlarged-image")
            )
            and (registered is None or id(original) in registered)
        )
        checks.check(
            "G4", valid, "object_binding_unresolved", resource, "figure.caption"
        )
        if not valid or not mirror:
            continue
        covered.add(id(mirror))
        covered.update(
            id(n)
            for n in item.select(".caption .alternatives > img.mathjax-alternative")
        )
    return covered


def check_cambridge_alternatives(
    checks: Checks,
    sources: DocumentSources,
    root: Tag,
    nodes: dict[str, Tag],
    article: ArticleModel,
) -> None:
    registry = article.object_registry
    if not registry:
        return
    paths = {id(node): path for path, node in nodes.items()}
    selector = ".alternatives > img.mathjax-alternative"
    candidates = defaultdict(list)
    secondary = "subresources/main-document.html"
    document = sources.roots.get(secondary)
    raw_paths: dict[int, str] = {}
    if isinstance(document, Tag):
        check_gallery(checks, document, secondary)
        raw_paths = {
            id(n): path
            for path, _, n in _inspect(document, "html")
            if "tex-math" in n.get("class", ())
        }
        for image in document.select(selector):
            candidates[_graphic_key(image)].append(image.parent)

    occurrences = defaultdict(list)
    for item, _ in formula_occurrences(article):
        if item.source.resource_id == "primary":
            occurrences[item.source.node_path].append(item)

    base = sources.resources["primary"].url
    images = root.select(selector)
    counts = Counter(_graphic_key(i) for i in images)
    for image in images:
        group = image.parent
        wrapper = group.parent
        if not {"inlineFormula", "inline-formula", "disp-formula"} & set(
            wrapper.get("class", ())
        ):
            continue
        where = paths[id(wrapper)]
        key = _graphic_key(image)
        local_tex = group.select_one(".tex-math")
        expression_path = None
        if not local_tex and candidates[key]:
            matches = candidates[key]
            eligible = key not in {"", "undefined"} and not key.startswith("data:")
            if not eligible or counts[key] != 1 or len(matches) != 1:
                checks.issue("G3", "object_binding_unresolved", where, secondary)
                continue
            expressions = matches[0].select(".tex-math")
            if len(expressions) > 1:
                checks.issue("G3", "object_binding_unresolved", where, secondary)
                continue
            if expressions and expressions[0].get_text(strip=True):
                local_tex = expressions[0]
                expression_path = raw_paths.get(id(local_tex), "")
        if local_tex:
            checks.recovered_math[id(wrapper)] = local_tex
        if wrapper.name == "div" and local_tex and (paired := candidates.get(key)):
            if len(paired) == 1:
                labels = [
                    owner.select_one(":scope > .label, :scope > .disp-formula-label")
                    for owner in (wrapper, paired[0].parent)
                ]
                checks.check(
                    "G4",
                    len({n.get_text(strip=True) if n else "" for n in labels}) == 1,
                    "object_binding_unresolved",
                    where,
                    secondary,
                )
        if len(occurrences[where]) != 1:
            checks.issue("G3", "object_missing", where)
            continue
        (actual,) = occurrences[where]
        check_formula(checks, wrapper, actual, source=where, target="formula")
        oid = (
            actual.formula_object_id
            if isinstance(actual, MathInline)
            else actual.object_id
        )
        obj = registry.objects.get(oid or "")
        if not obj or obj.kind != "formula":
            checks.issue("G3", "object_missing", where)
            continue
        check_expression_origin(checks, obj, expression_path)
        pictures = [r for r in obj.representations if r.role == "image"]
        tex = [r for r in obj.representations if r.role == "structured_markdown"]
        checks.check(
            "G3",
            len(pictures) == 1
            and pictures[0].selected == (local_tex is None)
            and len(tex) == int(local_tex is not None)
            and all(r.selected for r in tex),
            "representation_missing",
            where,
            obj.object_id,
        )
        url = str(image.get("data-src") or key)
        field = "source_href" if url.startswith("${staticDomain}") else "url"
        expected = url if field == "source_href" else urljoin(base, url)
        checks.check(
            "G4",
            any(rep.source_locator.get(field) == expected for rep in pictures)
            and any(
                o.source.node_path == (paths[id(image)] if local_tex else where)
                and o.role == "image"
                for o in obj.origins
            ),
            "object_binding_unresolved",
            where,
            obj.object_id,
        )
