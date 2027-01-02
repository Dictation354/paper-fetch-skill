"""Check that hydration kept the same article and identify its formula sources."""

from __future__ import annotations

from copy import deepcopy
from urllib.parse import urljoin

from bs4 import Tag

from paper_fetch.extraction.source_ledger import DocumentSources
from paper_fetch.models.schema import ArticleModel

from .fidelity import Checks
from .fidelity_templates import Template


def _observations(page: Tag, template: Template, url: str):
    regions = page.select(template.selector)
    roots = {id(r) for r in regions}
    for region in regions:
        if any(id(p) in roots for p in region.parents):
            continue
        part = deepcopy(region)
        if template.provider == "cambridge":
            # Hydration can add a zoom button after the equation bitmap.
            # Keep the bitmap itself in the image comparison.
            for icon in part.select(
                ".disp-formula > .alternatives > img.mathjax-alternative "
                "+ button.enlarge-image-icon > img.app-icon.enlarge-image"
                "[alt=''][src^='data:image/svg+xml,']:not([data-src]):only-child"
            ):
                icon.decompose()
        # Structured formulae and their hydrated alternatives are checked
        # separately at each source position. Compare all other content here.
        for formula in part.select(
            "mjx-container, .fallback__mathEquation + math, "
            ".alternatives:has(> img.mathjax-alternative) .tex-math, "
            ".figure-thumb > button.enlarge-image-icon > img.app-icon[alt='']"
        ):
            formula.decompose()
        for node in part.select(
            "p, .paragraph-element, h1, h2, h3, h4, h5, h6, li, figure, table, tr, td, th, strong, em, sub, sup, a[href], img"
        ):
            yield (
                node.name,
                node.get("id") if node.name in {"table", "figure"} else "",
                " ".join(node.get_text().split()),
                node.get("rowspan"),
                node.get("colspan"),
                urljoin(
                    url,
                    str(
                        node.get("href")
                        or node.get("data-src")
                        or node.get("src")
                        or ""
                    ),
                ),
            )


def check_linked_document(
    checks: Checks,
    sources: DocumentSources,
    root: Tag,
    template: Template,
    article: ArticleModel,
) -> None:
    primary = sources.roots["primary"]
    rid = template.resource_id
    url = sources.resources[rid].url
    for doc in (primary, root):
        doi = doc.select_one(
            'meta[name="citation_doi"][content], meta[name="dc.identifier"][content^="10."]'
        )
        checks.check(
            "G1",
            bool(
                doi
                and doi["content"].strip().casefold() == (article.doi or "").casefold()
                and url == sources.resources["primary"].url
            ),
            "source_entry_missing",
            rid,
            "primary",
        )
    before = list(_observations(root, template, url))
    after = list(_observations(primary, template, url))
    checks.check(
        "G1", bool(before) and before == after, "source_unclaimed", rid, "primary"
    )

    def attachments(key: str):
        return [
            (entry.source.role, entry.targets) for entry in sources.attachments[key]
        ]

    checks.check(
        "G1",
        attachments(rid) == attachments("primary"),
        "source_entry_missing",
        rid,
        "attachments",
    )
    for role in ("table", "figure", "img"):
        checks.check(
            "G3",
            [x for x in before if x[0] == role] == [x for x in after if x[0] == role],
            "object_binding_unresolved",
            rid,
            role,
        )
