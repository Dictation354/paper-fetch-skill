"""Read AMS MathML from the retained page and its same-page projection."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Tag

from paper_fetch.extraction.source_ledger import DocumentSources
from paper_fetch.models.schema import ArticleModel
from paper_fetch.models.segments import MathInline, SourceRef, walk_content

from .fidelity import Checks
from .formula_fidelity import _symbols


def _matches_frame(owner: Tag, frame_id: str, math: Tag) -> bool:
    frames = owner.find_all("span", class_="MathJax_CHTML")
    if len(frames) != 1 or frames[0].get("id") != frame_id:
        return False
    frame = frames[0]
    if frame.parent is not owner and not (
        frame.parent.parent is owner and "MJXc-display" in frame.parent.get("class", ())
    ):
        return False
    expressions = frame.find_all("span", class_="mjx-math", recursive=False)
    if (
        len(expressions) != 1
        or not math.get("id")
        or expressions[0].get("id") != math["id"]
    ):
        return False

    # CHTML can put a superscript before its subscript and stretch operators
    # into several glyphs. Compare the identifiers, numbers and text by type
    # here. check_formula independently checks ordered MathML against the model.
    for kind in ("mi", "mn", "mtext"):
        original = Counter(tuple(_symbols(n.get_text())) for n in math.find_all(kind))
        visible = Counter(
            tuple(_symbols(n.get_text())) for n in frame.find_all(class_="mjx-" + kind)
        )
        if original != visible:
            return False
    return True


def check_ams_projection(
    checks: Checks, sources: DocumentSources, root: Tag, nodes, article: ArticleModel
) -> None:
    key = "subresources/article-math.json"
    if not (resource := sources.resources.get(key)):
        return
    fields = json.loads(resource.body)
    citation = root.select_one("meta[name=citation_doi][content]")
    canonical = root.select_one("link[rel=canonical][href]")
    url = urlsplit(resource.url)
    doi = fields["doi"]
    parent = SourceRef("primary", "@request/article-math.json", "request")
    if not (
        citation
        and canonical
        and url.hostname == "journals.ametsoc.org"
        and urlsplit(canonical["href"])[:3] == url[:3]
        and resource.url == sources.resources["primary"].url
        and resource.parent == parent
        and doi == citation["content"].casefold() == (article.doi or "").casefold()
        and url.path.rsplit("/", 1)[-1].casefold() == doi.partition("/")[2] + ".xml"
    ):
        checks.issue("G1", "source_unclaimed", key, "article_id")
        return

    rows = fields["math"]
    scope = root.select_one(".container-fulltext-display") or root
    figures = {id(node): path for path, node in nodes.items() if node.name == "figure"}
    expected = defaultdict(list)
    for path, owner in nodes.items():
        if path not in rows:
            continue
        owner_id, frame_id, xml = rows[path]
        math = BeautifulSoup(xml, "html.parser").math
        if not (
            owner.css.match("inline-formula[id], div.formula[id]")
            and owner["id"] == owner_id
            and any(parent is scope for parent in owner.parents)
            and not owner.find(["math", "script", "img"])
            and math
            and _matches_frame(owner, frame_id, math)
        ):
            checks.issue("G2", "formula_degraded", key, path)
            continue
        checks.recovered_math[id(owner)] = math
        figure = figures.get(id(owner.find_parent("figure")))
        expected[figure].append(
            (SourceRef("primary", path, "formula"), owner.name == "div")
        )
    for path in rows.keys() - nodes.keys():
        checks.issue("G1", "source_entry_missing", key, path)

    # Equal expressions at distinct positions must keep their own source,
    # including those in the caption of a particular figure.
    actual = defaultdict(list)
    for section in article.sections:
        for item in walk_content(section.segments):
            if isinstance(item, MathInline) and item.source.node_path in rows:
                actual[None].append((item.source, item.display))
    for obj in article.object_registry.objects.values():
        for item in walk_content(obj.rich_caption):
            if isinstance(item, MathInline) and item.source.node_path in rows:
                for origin in obj.origins:
                    if (
                        origin.role == "definition"
                        and origin.source.resource_id == "primary"
                    ):
                        actual[origin.source.node_path].append(
                            (item.source, item.display)
                        )
    checks.check("G2", expected == actual, "inline_source_mismatch", key, "formula")
