"""Import boundaries include nested imports and both forms of relative import."""

import ast
from importlib.util import resolve_name
from pathlib import Path

ROOT = Path(__file__).parents[2] / "src" / "paper_fetch"


def _dependencies(path):
    module = ".".join(path.relative_to(ROOT.parent).with_suffix("").parts)
    package = module.rpartition(".")[0]
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            base = resolve_name("." * node.level + (node.module or ""), package)
            yield base
            for alias in node.names:
                yield f"{base}.{alias.name}"


def test_dependency_direction():
    edges = {}
    for path in ROOT.rglob("*.py"):
        name = ".".join(path.relative_to(ROOT).with_suffix("").parts).removesuffix(
            ".__init__"
        )
        edges[name] = {
            dep.removeprefix("paper_fetch.")
            for dep in _dependencies(path)
            if dep.startswith("paper_fetch.")
        }
    for name, dependencies in edges.items():
        layer = name.partition(".")[0]
        for dep in dependencies:
            target = dep.partition(".")[0]
            if layer != "cli":
                assert target != "cli", (name, dep)
            if layer == "workflow":
                assert target != "delivery", (name, dep)
            if name in {
                "providers._definitions",
                "provider_catalog",
                "providers._registry",
            } and dep.startswith("providers."):
                assert dep.split(".")[1] in {
                    "_registry",
                    "_definitions",
                    "_ieee_routes",
                    "_asset_retry",
                    "base",
                }, (name, dep)
            if layer == "markdown" or name.startswith(
                (
                    "extraction.markdown_render.",
                    "extraction.xml_",
                    "extraction.mathml",
                    "formula.",
                )
            ):
                assert target != "providers", (name, dep)
            if layer == "providers":
                assert not dep.startswith("workflow.acceptance"), (name, dep)

    # Follow each shared rendering edge through the actual modules. A new
    # intermediate helper must not restore a reverse edge.
    for start in (
        "markdown.citations",
        "markdown.inline_tokens",
        "markdown.math",
        "extraction.html.inline",
        "extraction.html._runtime",
        "extraction.markdown_render.sections",
        "extraction.markdown_render.figures",
        "extraction.markdown_render.formulas",
        "extraction.xml_formulas",
        "formula.validation",
        "extraction.mathml",
    ):
        todo = [start]
        seen = set()
        while todo:
            source = todo.pop()
            if source in seen:
                continue
            seen.add(source)
            for dep in edges[source]:
                if dep not in edges or not dep.startswith(
                    ("extraction.", "markdown.", "formula.")
                ):
                    continue
                assert dep != start, (source, start)
                todo.append(dep)
