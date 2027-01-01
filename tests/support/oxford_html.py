"""Replay Oxford HTML through the production provider/model boundary."""

from paper_fetch.http import HttpTransport
from paper_fetch.providers import _oxfordacademic_html
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.oxfordacademic import OxfordAcademicClient
from paper_fetch.source_snapshot import SourceInputs
from paper_fetch.tracing import trace_event


def build_oxford_html_payload(
    html: str, source_url: str, doi: str = "", *, asset_profile="all", metadata=None
):
    extraction = _oxfordacademic_html.extract_markdown(
        html,
        source_url,
        metadata={**(metadata or {}), "doi": doi},
        asset_profile=asset_profile,
    )
    return RawFulltextPayload(
        provider="oxfordacademic",
        content=ProviderContent(
            route_kind="html",
            route_name="direct_html",
            source_url=source_url,
            content_type="text/html",
            body=html.encode(),
            source_inputs=SourceInputs(
                primary=html.encode(), sources=extraction.sources
            ),
            markdown_text=extraction.markdown_text,
            merged_metadata=extraction.metadata,
            extracted_assets=extraction.extracted_assets,
            body_sections=extraction.body_sections,
            diagnostics={
                "extraction": {
                    "abstract_sections": extraction.abstract_sections,
                    "semantic_losses": extraction.semantic_losses,
                    "source_mathml_error_count": extraction.source_mathml_error_count,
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
