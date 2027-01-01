"""Exercise a small HTML region through ordinary section and object rendering."""

from bs4 import Tag

from paper_fetch.extraction.markdown_render.sections import (
    mark_source_selectors,
    render_source_sections,
)
from paper_fetch.extraction.source_ledger import html_document
from paper_fetch.models.builders import article_from_markdown


def fragment_article(root: Tag, *, source_url: str = ""):
    with html_document("example", str(root), source_url) as sources:
        mark_source_selectors(root)
        sections = render_source_sections(root, source_url=source_url)
        return article_from_markdown(
            source="example_html",
            metadata={"title": "Test fragment"},
            doi=None,
            markdown_text="",
            body_sections=sections,
            registry=sources.registry,
            assets=sources.registry.asset_rows(),
            asset_profile="all",
        )


def render_fragment(root: Tag, *, source_url: str = "") -> str:
    article = fragment_article(root, source_url=source_url)
    body = article.to_ai_markdown(asset_profile="all").split("---", 2)[-1].strip()
    return body.removeprefix("# Test fragment\n\n")
