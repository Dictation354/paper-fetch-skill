"""Schema dataclasses and public model type aliases."""

from __future__ import annotations

import json
from copy import copy
from dataclasses import InitVar, dataclass, field
from typing import Any, Literal

from ..acquisition import (
    AcquisitionProvenance,
    AcquisitionRepresentation,
    AcquisitionTransport,
    coerce_acquisition_provenance,
    is_pdf_article,
)
from ..publication_dates import PublicationDate
from ..tracing import TraceEvent
from .attribution import (
    AffiliationRecord,
    AuthorNoteRecord,
    AuthorRecord,
    ContributionRecord,
    FundingRecord,
)
from .render_map import RenderMap

SourceKind = Literal[
    "elsevier_xml",
    "elsevier_html",
    "elsevier_pdf",
    "springer_html",
    "springer_pdf",
    "wiley_browser",
    "essoar_pdf",
    "innovation_html",
    "cambridge_html",
    "cambridge_pdf",
    "science",
    "pnas",
    "mdpi_html",
    "mdpi_pdf",
    "royalsocietypublishing_html",
    "royalsocietypublishing_pdf",
    "rsc_html",
    "rsc_pdf",
    "annualreviews_html",
    "annualreviews_pdf",
    "oxfordacademic_html",
    "oxfordacademic_pdf",
    "plos_xml",
    "plos_pdf",
    "frontiers_xml",
    "frontiers_pdf",
    "ieee_html",
    "ieee_pdf",
    "arxiv_html",
    "arxiv_pdf",
    "copernicus_xml",
    "copernicus_pdf",
    "ams_html",
    "ams_pdf",
    "acs",
    "iop_html",
    "iop_pdf",
    "aip_html",
    "aip_pdf",
    "tandf_html",
    "tandf_pdf",
    "crossref_meta",
]


OutputMode = Literal["article", "markdown", "metadata"]


AssetProfile = Literal["none", "body", "all"]
SupplementaryDiscoveryStatus = Literal[
    "complete", "empty", "peer_review_only", "incomplete"
]


AssetLogicalKind = Literal[
    "figure",
    "formula",
    "table",
    "supplement",
    "decoration",
]


AssetDiagnosticStatus = Literal[
    "available",
    "not_requested",
    "not_archived",
    "failed",
    "placeholder_suspected",
]


MaxTokensMode = int | Literal["full_text"]


# Public wire/schema contract: keep these Literal values explicit for static
# typing and generated schemas; do not derive them from runtime reason-code
# constants even though the string values intentionally match.
ContentKind = Literal["fulltext", "abstract_only", "metadata_only"]


QualityConfidence = Literal["high", "medium", "low"]


TRUNCATION_WARNING = "Output truncated to satisfy token budget."
# Identifies the extraction rules used for recorded quality evidence.
EXTRACTION_REVISION = 52


@dataclass
class Metadata:
    title: str | None = None
    authors: list[str] = field(default_factory=list)
    abstract: str | None = None
    journal: str | None = None
    article_type: str | None = None
    publication_dates: list[PublicationDate] = field(default_factory=list)
    relations: list[dict[str, Any]] = field(default_factory=list)
    update_to: list[dict[str, Any]] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    license_urls: list[str] = field(default_factory=list)
    landing_page_url: str | None = None
    author_records: list[AuthorRecord] = field(default_factory=list)
    affiliations: list[AffiliationRecord] = field(default_factory=list)
    author_notes: list[AuthorNoteRecord] = field(default_factory=list)
    contributions: list[ContributionRecord] = field(default_factory=list)
    funding: list[FundingRecord] = field(default_factory=list)


@dataclass
class Section:
    heading: str
    level: int
    kind: str
    text: str
    source_selector: str | None = None
    language: str | None = None
    section_id: str | None = None
    parent_id: str | None = None
    continuation_of: str | None = None
    region: str = ""
    source_scope_id: str = ""
    source_heading_level: int | None = None
    source_order: int = 0


@dataclass(frozen=True)
class SectionHint:
    heading: str
    level: int
    kind: str
    order: int = 0
    language: str | None = None
    source_selector: str | None = None


@dataclass(frozen=True)
class ExtractedAbstractBlock:
    heading: str
    text: str
    language: str | None = None
    kind: str = "abstract"
    order: int = 0


@dataclass
class Reference:
    raw: str
    doi: str | None = None
    title: str | None = None
    year: str | None = None
    group_intro: str | None = None


@dataclass
class Asset:
    kind: str
    heading: str
    caption: str | None = None
    url: str | None = None
    path: str | None = None
    section: str | None = None
    render_state: str | None = None
    anchor_key: str | None = None
    download_tier: str | None = None
    download_url: str | None = None
    original_url: str | None = None
    preview_url: str | None = None
    full_size_url: str | None = None
    source_url: str | None = None
    source_path: str | None = None
    source_href: str | None = None
    content_type: str | None = None
    downloaded_bytes: int | None = None
    width: int | None = None
    height: int | None = None
    preview_accepted: bool = False
    browser_backend: str | None = None
    final_fetcher: str | None = None
    recovery_attempts: list[dict[str, Any]] = field(default_factory=list)
    provenance: list[str] = field(default_factory=list)
    asset_timing: dict[str, Any] = field(default_factory=dict)
    object_id: str | None = None
    parent_anchor: str | None = None
    parent_role: str | None = None
    title: str | None = None
    source_kind: str | None = None
    capture_kind: str | None = None
    conversion: dict[str, Any] | None = None
    source_alt: str | None = None
    export_order: int | None = None
    caption_bound: bool = False
    binding_status: str | None = None


@dataclass
class AssetDiagnostic:
    """Serializable, conservative facts for one logical asset."""

    object_id: str | None = None
    region: str = "body"
    request_profile: AssetProfile = "none"
    kind: AssetLogicalKind = "decoration"
    status: AssetDiagnosticStatus = "not_requested"
    download_tier: str | None = None
    path: str | None = None
    real_mime: str | None = None
    byte_count: int | None = None
    width: int | None = None
    height: int | None = None
    preview_accepted: bool = False
    sha256: str | None = None
    failure_code: str | None = None
    provenance: list[str] = field(default_factory=list)
    suspected_reasons: list[str] = field(default_factory=list)


@dataclass
class AssetKindSummary:
    """Machine-readable counts for one canonical logical asset kind."""

    total: int = 0
    requested: int = 0
    full_size: int = 0
    accepted_preview: int = 0
    fallback_preview: int = 0
    failed: int = 0
    placeholder_suspected: int = 0
    not_requested: int = 0
    not_archived: int = 0

    @property
    def preview(self) -> int:
        return self.accepted_preview + self.fallback_preview


def _empty_asset_kind_summaries() -> dict[AssetLogicalKind, AssetKindSummary]:
    return {
        "figure": AssetKindSummary(),
        "formula": AssetKindSummary(),
        "table": AssetKindSummary(),
        "supplement": AssetKindSummary(),
        "decoration": AssetKindSummary(),
    }


@dataclass
class AssetQualitySummary:
    """Structured asset-quality facet kept separate from text quality."""

    audited: bool = False
    requested: bool = False
    profile: AssetProfile = "none"
    expected: int | None = None
    discovered: int = 0
    attempted: int = 0
    local: int = 0
    full_size: int = 0
    accepted_preview: int = 0
    fallback_preview: int = 0
    failed: int = 0
    placeholder_suspected: int = 0
    not_requested: int = 0
    not_archived: int = 0
    remote_link_count: int = 0
    remote_only_count: int = 0
    failure_codes: list[str] = field(default_factory=list)
    issue_codes: list[str] = field(default_factory=list)
    by_kind: dict[AssetLogicalKind, AssetKindSummary] = field(
        default_factory=_empty_asset_kind_summaries
    )
    diagnostics: list[AssetDiagnostic] = field(default_factory=list)

    @property
    def preview(self) -> int:
        return self.accepted_preview + self.fallback_preview


@dataclass
class TokenEstimateBreakdown:
    abstract: int = 0
    body: int = 0
    refs: int = 0


@dataclass
class BodyQualityMetrics:
    char_count: int = 0
    word_count: int = 0
    body_block_count: int = 0
    body_heading_count: int = 0
    body_to_abstract_ratio: float = 0.0
    explicit_body_container: bool = False
    post_abstract_body_run: bool = False
    figure_count: int = 0


@dataclass
class SemanticLosses:
    table_fallback_count: int = 0
    table_layout_degraded_count: int = 0
    table_semantic_loss_count: int = 0
    formula_fallback_count: int = 0
    formula_missing_count: int = 0
    formula_diagnostics: list[dict[str, Any]] = field(default_factory=list)

    @property
    def rejected_tex_count(self) -> int:
        return sum(
            bool(d.get("source_tex")) and (bool(d.get("backend")) or not d["valid"])
            for d in self.formula_diagnostics
        )

    @property
    def degraded_formulas(self) -> bool:
        accepted = {
            d["asset_id"]
            for d in self.formula_diagnostics
            if d.get("asset_id")
            and d.get("formula_source") == "native_image"
            and d.get("formula_local")
        }
        return self.formula_fallback_count > len(accepted)


@dataclass
class Quality:
    has_fulltext: bool = False
    token_estimate: int = 0
    content_kind: ContentKind = "metadata_only"
    has_abstract: bool = False
    warnings: list[str] = field(default_factory=list)
    token_estimate_breakdown: TokenEstimateBreakdown = field(
        default_factory=TokenEstimateBreakdown
    )
    confidence: QualityConfidence = "low"
    flags: list[str] = field(default_factory=list)
    body_metrics: BodyQualityMetrics = field(default_factory=BodyQualityMetrics)
    semantic_losses: SemanticLosses = field(default_factory=SemanticLosses)
    asset_failures: list[dict[str, Any]] = field(default_factory=list)
    asset_summary: AssetQualitySummary = field(default_factory=AssetQualitySummary)
    extraction_revision: int | None = EXTRACTION_REVISION

    def __post_init__(self) -> None:
        from .quality import (
            _dedupe_strings,
            coerce_asset_failure_diagnostics,
            coerce_asset_quality_summary,
            coerce_body_quality_metrics,
            coerce_semantic_losses,
        )
        from .tokens import coerce_token_estimate_breakdown

        self.warnings = _dedupe_strings(self.warnings)
        self.flags = _dedupe_strings(self.flags)
        self.body_metrics = coerce_body_quality_metrics(self.body_metrics)
        self.semantic_losses = coerce_semantic_losses(self.semantic_losses)
        self.asset_failures = coerce_asset_failure_diagnostics(self.asset_failures)
        self.asset_summary = coerce_asset_quality_summary(self.asset_summary)
        self.token_estimate_breakdown = coerce_token_estimate_breakdown(
            self.token_estimate_breakdown
        )
        if self.extraction_revision is not None:
            self.extraction_revision = int(self.extraction_revision)
        if self.content_kind == "fulltext":
            self.has_fulltext = True
        elif self.content_kind == "abstract_only":
            self.has_fulltext = False
            self.has_abstract = True
        elif self.has_fulltext:
            self.content_kind = "fulltext"
        elif self.has_abstract:
            self.content_kind = "abstract_only"
        if self.content_kind != "fulltext" and self.confidence == "high":
            self.confidence = "low"


@dataclass(frozen=True)
class RenderOptions:
    include_refs: str | None = None
    asset_profile: AssetProfile | None = None
    max_tokens: MaxTokensMode = "full_text"


@dataclass(frozen=True)
class RenderedBlock:
    lines: tuple[str, ...]
    token_estimate: int


@dataclass(frozen=True)
class _MarkdownRenderPlan:
    token_budget: float
    abstract_text: str
    abstract_sections: tuple[Section, ...]
    level_shift: int
    include_figures: str
    reference_count: int
    lead_sections: tuple[Section, ...]
    body_sections: tuple[Section, ...]
    figure_assets: tuple[Asset, ...]
    table_assets: tuple[Asset, ...]
    supplementary_assets: tuple[Asset, ...]


@dataclass
class RenderContext:
    remaining_budget: float
    truncated_any: bool = False
    cursors: RenderMap = field(default_factory=RenderMap)

    def mark_section(self, start: int, heading: str, kind: str) -> None:
        self.cursors.sections.append(
            (start, Section(heading, 2, kind, "", section_id=f"generated-{kind}"))
        )

    def append_if_fits(self, lines: list[str], block: RenderedBlock) -> bool:
        if block.token_estimate > self.remaining_budget:
            return False
        lines.extend(block.lines)
        self.remaining_budget -= block.token_estimate
        return True

    def mark_truncated(self) -> None:
        self.truncated_any = True


@dataclass
class SupplementaryResult:
    assets: list[dict[str, Any]] = field(default_factory=list)
    asset_failures: list[dict[str, Any]] = field(default_factory=list)
    discovery_complete: bool = False
    identity_verified: bool = False
    source_urls: list[str] = field(default_factory=list)
    discovery_status: SupplementaryDiscoveryStatus | None = None
    discovery_failures: list[dict[str, Any]] = field(default_factory=list)
    operation: Literal["index", "download"] | None = None
    transfers: list[dict[str, Any]] = field(default_factory=list)
    discovery_ms: float | None = None

    @property
    def status(self) -> str:
        if self.discovery_complete and not self.assets and not self.asset_failures:
            return "no_result"
        local = sum(bool(asset.get("path")) for asset in self.assets)
        if (
            self.discovery_complete
            and local == len(self.assets)
            and not self.asset_failures
        ):
            return "complete"
        if local or (self.assets and not self.asset_failures):
            return "degraded"
        return str(
            next(
                (
                    item.get("reason")
                    for item in [*self.asset_failures, *self.discovery_failures]
                    if item.get("reason")
                ),
                "error",
            )
        )


@dataclass(kw_only=True)
class FetchEnvelope:
    doi: str | None
    source: str
    target: Literal["paper", "supplementary"] = "paper"
    supplementary: SupplementaryResult | None = None
    trace: list[TraceEvent] = field(default_factory=list)
    quality: Quality = field(default_factory=Quality)
    article: ArticleModel | None = None
    markdown: str | None = None
    metadata: Metadata | None = None
    diagnostic_artifacts: list[dict[str, Any]] = field(default_factory=list)
    acquisition: AcquisitionProvenance | None = None
    diagnostics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        from .codec import model_to_payload

        return model_to_payload(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)

    def __post_init__(self) -> None:
        self.acquisition = coerce_acquisition_provenance(self.acquisition)
        if self.article is not None:
            self.article = copy(self.article)
            self.quality = self.article.quality
            if self.acquisition is None:
                self.acquisition = self.article.acquisition
            elif self.article.acquisition is None:
                self.article.acquisition = self.acquisition
            elif self.article.acquisition != self.acquisition:
                raise ValueError(
                    "FetchEnvelope and ArticleModel acquisition provenance must match."
                )
            self.article.trace = self.trace
        self.diagnostics = dict(
            self.diagnostics or (self.article.diagnostics if self.article else {})
        )
        inventory = self.diagnostics.pop("attached_supplementary", None)
        springer = self.diagnostics.pop("springer_supplementary", None)
        if inventory is None:
            inventory = springer
        if self.supplementary is None and inventory is not None:
            self.supplementary = SupplementaryResult(**inventory)
        if self.article is not None:
            self.article.diagnostics = self.diagnostics


@dataclass(kw_only=True)
class ArticleModel:
    doi: str | None
    source: SourceKind
    metadata: Metadata
    sections: list[Section] = field(default_factory=list)
    references: list[Reference] = field(default_factory=list)
    assets: list[Asset] = field(default_factory=list)
    quality: Quality = field(
        default_factory=lambda: Quality(has_fulltext=False, token_estimate=0)
    )
    trace: list[TraceEvent] = field(default_factory=list)
    acquisition: AcquisitionProvenance | None = None
    diagnostics: dict[str, Any] = field(default_factory=dict)
    # Builders supply provider evidence later. Decoding keeps the recorded evidence.
    _assess_quality: InitVar[bool] = True

    def to_dict(self) -> dict[str, Any]:
        from .codec import model_to_payload

        return model_to_payload(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)

    def __post_init__(self, _assess_quality: bool) -> None:
        from .quality import _refresh_article_quality, apply_quality_assessment

        self.acquisition = coerce_acquisition_provenance(self.acquisition)
        if not is_pdf_article(self) and any(
            not s.source_scope_id or not s.region for s in self.sections
        ):
            from .sections import bind_section_scopes

            bind_section_scopes(self.sections)
        _refresh_article_quality(self, recompute_tokens=False)
        if not _assess_quality:
            return
        apply_quality_assessment(
            self,
            semantic_losses=self.quality.semantic_losses,
            extra_flags=self.quality.flags,
            recompute_tokens=False,
        )

    def to_ai_markdown(
        self,
        *,
        include_refs: str | None = None,
        asset_profile: AssetProfile = "none",
        max_tokens: MaxTokensMode = "full_text",
    ) -> str:
        markdown, _ = self._render_markdown(
            include_refs=include_refs,
            asset_profile=asset_profile,
            max_tokens=max_tokens,
        )
        return markdown

    def _render_markdown(
        self,
        *,
        include_refs: str | None,
        asset_profile: AssetProfile,
        max_tokens: MaxTokensMode,
        cursors: RenderMap | None = None,
    ) -> tuple[str, bool]:
        from ..provider_catalog import provider_render_policy_for_source
        from .render import (
            _append_abstract_with_budget,
            _append_sections_with_budget,
            _build_article_header_block,
            _build_markdown_render_plan,
            append_asset_block_with_budget,
            append_reference_block_with_budget,
            asset_block_heading,
            render_figure_asset_groups,
            render_supplementary_asset_groups,
            render_table_asset_groups,
        )

        preserve_pdf = is_pdf_article(self)
        render_plan = _build_markdown_render_plan(
            self,
            include_refs=include_refs,
            asset_profile=asset_profile,
            max_tokens=max_tokens,
        )
        front_matter_block = _build_article_header_block(self)
        lines = list(front_matter_block.lines)
        context = RenderContext(
            remaining_budget=render_plan.token_budget
            - front_matter_block.token_estimate,
            cursors=cursors or RenderMap(),
        )
        if not preserve_pdf:
            context.cursors.sections.append(
                (
                    len(lines) - 2,
                    Section(lines[-2][2:], 1, "title", "", section_id="article"),
                )
            )
        if context.remaining_budget <= 0 and (
            render_plan.lead_sections or render_plan.body_sections
        ):
            context.cursors.join(lines)
            return "\n".join(lines).strip() + "\n", True

        _append_sections_with_budget(
            lines,
            sections=render_plan.lead_sections,
            level_shift=render_plan.level_shift,
            context=context,
            preserve_source_order=True,
        )
        if preserve_pdf:
            pass
        elif render_plan.abstract_sections:
            _append_sections_with_budget(
                lines,
                sections=render_plan.abstract_sections,
                level_shift=render_plan.level_shift,
                context=context,
                preserve_source_order=True,
            )
        else:
            _append_abstract_with_budget(
                lines,
                abstract_text=render_plan.abstract_text,
                context=context,
                as_section=bool(render_plan.lead_sections),
            )
        _append_sections_with_budget(
            lines,
            sections=render_plan.body_sections,
            level_shift=render_plan.level_shift,
            context=context,
            preserve_text=preserve_pdf,
        )

        append_asset_block_with_budget(
            lines,
            heading=asset_block_heading("Figures", render_plan.figure_assets),
            item_groups_kind="figures",
            item_groups=render_figure_asset_groups(
                list(render_plan.figure_assets),
                include_figures=render_plan.include_figures,
            ),
            context=context,
        )
        append_asset_block_with_budget(
            lines,
            heading=asset_block_heading("Tables", render_plan.table_assets),
            item_groups_kind="tables",
            item_groups=render_table_asset_groups(list(render_plan.table_assets)),
            context=context,
        )
        append_asset_block_with_budget(
            lines,
            heading="Supplementary Materials",
            item_groups_kind="supplementary",
            item_groups=render_supplementary_asset_groups(
                list(render_plan.supplementary_assets)
            ),
            context=context,
        )

        append_reference_block_with_budget(
            lines,
            references=self.references[: render_plan.reference_count],
            total_references=len(self.references),
            context=context,
        )

        if preserve_pdf:
            return "\n".join(lines) + "\n", context.truncated_any
        context.cursors.join(lines)
        markdown = "\n".join(lines).strip() + "\n"
        policy = provider_render_policy_for_source(self.source)
        if policy is not None and policy.finalize_markdown is not None:
            markdown = policy.finalize_markdown(markdown, context.cursors)
        return markdown, context.truncated_any


__all__ = [
    "EXTRACTION_REVISION",
    "TRUNCATION_WARNING",
    "AcquisitionProvenance",
    "AcquisitionRepresentation",
    "AcquisitionTransport",
    "ArticleModel",
    "Asset",
    "AssetDiagnostic",
    "AssetDiagnosticStatus",
    "AssetKindSummary",
    "AssetLogicalKind",
    "AssetProfile",
    "AssetQualitySummary",
    "BodyQualityMetrics",
    "ContentKind",
    "ExtractedAbstractBlock",
    "FetchEnvelope",
    "MaxTokensMode",
    "Metadata",
    "OutputMode",
    "PublicationDate",
    "Quality",
    "QualityConfidence",
    "Reference",
    "RenderContext",
    "RenderOptions",
    "RenderedBlock",
    "Section",
    "SectionHint",
    "SemanticLosses",
    "SourceKind",
    "SupplementaryResult",
    "TokenEstimateBreakdown",
    "coerce_acquisition_provenance",
]
