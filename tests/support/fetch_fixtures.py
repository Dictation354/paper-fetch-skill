from __future__ import annotations

import io
import tarfile

from paper_fetch.acquisition import AcquisitionProvenance
from paper_fetch.models.schema import (
    ArticleModel,
    FetchEnvelope,
    Metadata,
    Quality,
    Section,
    TokenEstimateBreakdown,
)
from paper_fetch.resolve.query import ResolvedQuery
from paper_fetch.tracing import TraceContext, trace_event


def sample_article() -> ArticleModel:
    return ArticleModel(
        doi="10.1000/example",
        source="elsevier_xml",
        metadata=Metadata(
            title="Example Article",
            authors=["Alice Example"],
            abstract="Example abstract",
            journal="Example Journal",
            publication_dates=[
                {"kind": "unspecified", "value": "2026-01-01", "source": "test"}
            ],
        ),
        sections=[
            Section(heading="Introduction", level=2, kind="body", text="Example body.")
        ],
        references=[],
        assets=[],
        quality=Quality(
            has_fulltext=True,
            token_estimate=128,
            warnings=["example warning"],
            token_estimate_breakdown=TokenEstimateBreakdown(
                abstract=32, body=96, refs=24
            ),
        ),
        acquisition=AcquisitionProvenance(
            provider="elsevier",
            route="xml_api",
            representation="xml",
            transport="api",
            fallback_used=False,
        ),
    )


def sample_envelope(*, modes: set[str], doi: str = "10.1000/example") -> FetchEnvelope:
    article = sample_article()
    article.doi = doi
    article.metadata.title = (
        "Example Article" if doi == "10.1000/example" else f"Article for {doi}"
    )
    return FetchEnvelope(
        doi=doi,
        source="elsevier_xml",
        trace=[
            trace_event("resolve", "doi_selected", "ok"),
            trace_event(
                "metadata",
                "elsevier",
                "ok",
                context=TraceContext(provider="elsevier", route="metadata_api"),
            ),
            trace_event(
                "fulltext",
                "elsevier_xml",
                "ok",
                context=TraceContext(provider="elsevier", route="xml_api"),
            ),
        ],
        quality=article.quality,
        article=article if "article" in modes else None,
        markdown=(
            "# Example Article\n\nExample body.\n" if "markdown" in modes else None
        ),
        metadata=article.metadata if "metadata" in modes else None,
        acquisition=article.acquisition,
    )


def sample_resolved_query(query: str) -> ResolvedQuery:
    return ResolvedQuery(
        query=query,
        query_kind="doi",
        doi=query if query.startswith("10.") else "10.1000/example",
        landing_url="https://example.test/article",
        provider_hint="crossref",
        confidence=1.0,
        candidates=[],
        title="Example Article",
    )


def source_tar(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, body in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(body)
            archive.addfile(info, io.BytesIO(body))
    return buffer.getvalue()


def stage_arxiv_members(tmp_path, contents):
    from io import BytesIO

    from paper_fetch.asset_budget import AssetBudget
    from paper_fetch.providers._arxiv_source_archive import _retain_arxiv_source_member

    budget = AssetBudget()
    members = {}
    for name, data in contents.items():
        _retain_arxiv_source_member(
            members,
            name=name,
            declared_size=len(data),
            handle=BytesIO(data),
            staging_dir=tmp_path,
            asset_budget=budget,
        )
    return members
