"""Reconcile rendered formula objects with their article-local file audit."""

from __future__ import annotations

from ..acquisition import is_pdf_article
from ..models.markdown import iter_markdown_images, source_image_matches
from ..models.quality import update_formula_fallback_quality
from ..models.schema import ArticleModel


def audit_formula_images(article: ArticleModel) -> None:
    from ..targeted_assets import asset_urls

    if "image_index" not in article.diagnostics or is_pdf_article(article):
        return
    images = [a for a in article.diagnostics["image_index"] if a["kind"] == "formula"]
    text = "\n".join(field for s in article.sections for field in (s.heading, s.text))
    missing = text.count("[Formula unavailable")
    if not images and not missing:
        return
    matches = source_image_matches(
        iter_markdown_images(text),
        (
            (
                a["kind"],
                a.get("heading"),
                a.get("anchor_key"),
                asset_urls(a) | ({a["path"]} if a.get("path") else set()),
            )
            for a in images
        ),
    )
    quality = article.quality
    losses = quality.semantic_losses
    files = {
        (a.anchor_key, d.path)
        for a, d in zip(article.assets, quality.asset_summary.diagnostics, strict=False)
        if d.kind == "formula"
        and d.status == "available"
        and d.path
        and d.sha256
        and not d.suspected_reasons
        and (d.download_tier != "preview" or d.preview_accepted)
    }
    diagnostics = [d for d in losses.formula_diagnostics if "asset_id" not in d]
    used = set()
    for index in matches.values():
        if index is None or index in used:
            continue
        used.add(index)
        asset = images[index]
        source = asset.get("formula_source", "unknown_image")
        if source == "structured":
            source = "conversion_fallback"
        asset["formula_source"] = source
        local = (asset.get("anchor_key"), asset.get("path")) in files
        asset["formula_local"] = local
        diagnostics.append(
            dict(
                node_id=asset.get("anchor_key") or asset["asset_id"],
                asset_id=asset["asset_id"],
                formula_source=source,
                formula_local=local,
            )
        )
    losses.formula_diagnostics = diagnostics
    losses.formula_missing_count = max(losses.formula_missing_count, missing)
    if not used and not missing:
        return
    # Conversion of rejected source TeX is independent of rendered bitmaps.
    losses.formula_fallback_count = max(
        losses.formula_fallback_count, len(used) + losses.rejected_tex_count
    )
    update_formula_fallback_quality(article)
