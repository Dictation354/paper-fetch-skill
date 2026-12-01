"""Replay Oxford HTML through the production provider/model boundary."""

from paper_fetch.http import HttpTransport
from paper_fetch.providers import _oxfordacademic_html
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.oxfordacademic import OxfordAcademicClient
from paper_fetch.tracing import trace_event


def build_oxford_html_payload(
    html: str, source_url: str, doi: str = "", *, asset_profile="all"
):
    extraction = _oxfordacademic_html.extract_markdown(
        html, source_url, metadata={"doi": doi}, asset_profile=asset_profile
    )
    return RawFulltextPayload(
        provider="oxfordacademic",
        content=ProviderContent(
            route_kind="html",
            route_name="direct_html",
            source_url=source_url,
            content_type="text/html",
            body=extraction.html_text.encode(),
            markdown_text=extraction.markdown_text,
            merged_metadata=extraction.metadata,
            extracted_assets=extraction.extracted_assets,
            diagnostics={
                "extraction": {
                    "body_sections": extraction.body_sections,
                    "abstract_sections": extraction.abstract_sections,
                    "section_hints": extraction.section_hints,
                }
            },
        ),
        trace=[trace_event("fulltext", "oxfordacademic_html", "ok")],
    )


def build_oxford_html_article(html: str, source_url: str, doi: str = ""):
    payload = build_oxford_html_payload(html, source_url, doi, asset_profile="none")
    return OxfordAcademicClient(HttpTransport(), {}).to_article_model(
        {"doi": doi}, payload
    )
