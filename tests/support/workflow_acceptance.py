"""Shared test support; contains no collected tests."""

from __future__ import annotations

from paper_fetch.acquisition import AcquisitionProvenance
from paper_fetch.models.quality import apply_quality_assessment
from paper_fetch.models.schema import (
    ArticleModel,
    Asset,
    FetchEnvelope,
    Metadata,
    Quality,
    RenderOptions,
    SemanticLosses,
)
from paper_fetch.tracing import (
    acquisition_fallback_used,
    trace_event,
)


def _source_article():
    from paper_fetch.providers._payloads import build_provider_payload
    from paper_fetch.providers.elsevier import ElsevierClient
    from paper_fetch.workflow.acceptance.source_audit import audit_source

    doi = "10.1000/acceptance"
    xml = f"""<full-text-retrieval-response>
    <coredata><doi>{doi}</doi><title>Acceptance Article</title></coredata>
    <originalText><doc><article><body><sections>
    <section><section-title>Introduction</section-title><para>{"Accepted body text. " * 20}</para></section>
    <section><section-title>Results</section-title><para>{"Accepted result text. " * 20}</para></section>
    </sections></body></article></doc></originalText></full-text-retrieval-response>"""
    raw = build_provider_payload(
        provider="elsevier",
        route_kind="xml",
        route_name="xml_api",
        source_url="https://api.elsevier.com/content/article/doi/" + doi,
        content_type="text/xml",
        body=xml.encode(),
    )
    article = ElsevierClient(None, {}).to_article_model(
        dict(doi=doi, title="Acceptance Article", abstract="Accepted abstract."), raw
    )
    article.source_evidence = audit_source(raw.content, article)
    assert not article.source_evidence["checks"]["issues"]
    return article


def checked_export(envelope, *, asset_profile, **options):
    """Run the output checks on the actual in-memory Markdown export."""
    from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance
    from paper_fetch.workflow.acceptance.delivery_fidelity import (
        DeliveryInput,
        check_export,
    )
    from paper_fetch.workflow.acceptance.fidelity import Checks
    from paper_fetch.workflow.rendering import build_fetch_envelope

    render = RenderOptions(max_tokens="full_text", asset_profile=asset_profile)
    actual = build_fetch_envelope(
        envelope.article, modes={"article", "markdown"}, render=render
    )
    request = DeliveryInput(actual, render)
    frozen = actual.markdown.encode()
    checks = Checks()
    from tests.support.verification.delivery_fidelity import check_decisions
    from tests.support.verification.fidelity import Checks as Comparison

    comparison = Comparison()
    check_decisions(
        comparison,
        article=actual.article,
        request=render,
        decisions=request.decisions(),
        truncated=False,
    )
    assert not comparison.issues
    check_export(
        checks,
        request=request,
        payload=frozen,
        output_format="markdown",
        target="stdout",
    )
    assert not checks.issues
    actual.trace = envelope.trace
    return evaluate_fetch_acceptance(
        actual, asset_profile=asset_profile, delivery_checks=checks, **options
    )


def _envelope(
    content_kind: str = "fulltext",
    *,
    assets: list[Asset] | None = None,
    asset_failures: list[dict[str, object]] | None = None,
    losses: SemanticLosses | None = None,
    flags: list[str] | None = None,
    warnings: list[str] | None = None,
    trace: list | None = None,
    include_article: bool = True,
    include_markdown: bool = True,
    include_metadata: bool = False,
) -> FetchEnvelope:
    abstract = None if content_kind == "metadata_only" else "Accepted abstract."
    if content_kind == "fulltext":
        article = _source_article()
    else:
        article = ArticleModel(
            doi="10.1000/acceptance",
            source="elsevier_xml",
            metadata=Metadata(title="Acceptance Article", abstract=abstract),
            sections=[],
            quality=Quality(),
        )
    article.assets = list(assets or [])
    events = list(
        [
            trace_event("resolve", "doi_selected", "ok"),
            trace_event(
                "fulltext",
                "elsevier",
                "ok",
                provider="elsevier",
                route="xml",
            ),
        ]
        if trace is None
        else trace
    )
    article.acquisition = AcquisitionProvenance(
        provider="elsevier",
        route="xml_api",
        representation="xml",
        transport="api",
        fallback_used=acquisition_fallback_used(events),
    )
    article.quality.asset_failures = list(asset_failures or [])
    article.trace = events
    apply_quality_assessment(
        article,
        semantic_losses=losses or SemanticLosses(),
        extra_flags=flags,
        recompute_tokens=False,
    )
    article.quality.warnings.extend(warnings or [])
    from paper_fetch.workflow.rendering import build_fetch_envelope

    modes = set()
    if include_article:
        modes.add("article")
    if include_markdown:
        modes.add("markdown")
    if include_metadata:
        modes.add("metadata")
    return build_fetch_envelope(
        article,
        modes=modes,
        render=RenderOptions(max_tokens="full_text", asset_profile="none"),
    )
