"""Reconcile rendered formula objects with their article-local file audit."""

from __future__ import annotations

from ..acquisition import is_pdf_article
from ..models.quality import update_formula_fallback_quality
from ..models.schema import ArticleModel
from ..models.segments import Text, walk_content


def audit_formula_images(article: ArticleModel) -> None:
    registry = article.object_registry
    if registry is None or is_pdf_article(article):
        return
    images = [o for o in registry.objects.values() if o.kind == "formula"]
    quality = article.quality
    losses = quality.semantic_losses
    files = {
        (d.object_id, d.path)
        for d in quality.asset_summary.diagnostics
        if d.kind == "formula"
        and d.status == "available"
        and d.path
        and d.sha256
        and not d.suspected_reasons
        and (d.download_tier != "preview" or d.preview_accepted)
    }
    diagnostics = [d for d in losses.formula_diagnostics if "asset_id" not in d]
    missing = sum(
        1
        for section in article.sections
        for item in walk_content(section.segments)
        if isinstance(item, Text)
        and item.source.role == "formula"
        and item.value.startswith("[Formula unavailable")
    )
    used = 0
    for obj in images:
        image = next(
            (r for r in obj.representations if r.role == "image" and r.selected), None
        )
        if not image:
            continue
        if image.evidence.get("unavailable"):
            missing += 1
            continue
        used += 1
        if obj.formula_source == "structured":
            obj.formula_source = "conversion_fallback"
        file = registry.media_files.get(image.media_id or "")
        obj.formula_local = bool(file and (obj.object_id, file.path) in files)
        diagnostics.append(
            dict(
                node_id=obj.source_anchor,
                asset_id=obj.object_id,
                formula_source=obj.formula_source or "unknown_image",
                formula_local=obj.formula_local,
            )
        )
    losses.formula_diagnostics = diagnostics
    losses.formula_missing_count = max(losses.formula_missing_count, missing)
    if not used and not missing:
        return
    # Conversion of rejected source TeX is independent of rendered bitmaps.
    losses.formula_fallback_count = max(
        losses.formula_fallback_count, used + losses.rejected_tex_count
    )
    update_formula_fallback_quality(article)
