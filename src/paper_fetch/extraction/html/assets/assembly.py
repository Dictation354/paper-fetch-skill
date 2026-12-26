"""Assemble body and supplementary assets from their selected HTML scopes."""

from collections.abc import Callable

from ....models.schema import AssetProfile
from .figures import extract_figure_assets
from .formulas import extract_formula_assets
from .supplementary import extract_supplementary_assets

AssetExtractor = Callable[[str, str], list[dict[str, str]]]


def extract_html_assets(
    html_text: str,
    source_url: str,
    *,
    asset_profile: AssetProfile,
    noise_profile: str | None = None,
) -> list[dict[str, str]]:
    return extract_scoped_html_assets(
        html_text,
        source_url,
        asset_profile=asset_profile,
        supplementary_html_text=html_text,
        noise_profile=noise_profile,
    )


def extract_scoped_html_assets(
    body_html_text: str,
    source_url: str,
    *,
    asset_profile: AssetProfile,
    supplementary_html_text: str | None = None,
    noise_profile: str | None = None,
    figure_extractor: AssetExtractor = extract_figure_assets,
    formula_extractor: AssetExtractor | None = None,
    supplementary_extractor: AssetExtractor | None = None,
) -> list[dict[str, str]]:
    assets = figure_extractor(body_html_text, source_url)
    assets.extend(
        formula_extractor(body_html_text, source_url)
        if formula_extractor
        else extract_formula_assets(
            body_html_text, source_url, noise_profile=noise_profile
        )
    )
    if any("source_order" in asset for asset in assets):
        assets.sort(
            key=lambda asset: int(asset.get("source_order", len(body_html_text)))
        )
    if asset_profile == "all":
        scope = (
            body_html_text
            if supplementary_html_text is None
            else supplementary_html_text
        )
        if scope:
            assets.extend(
                supplementary_extractor(scope, source_url)
                if supplementary_extractor
                else extract_supplementary_assets(
                    scope, source_url, noise_profile=noise_profile
                )
            )
    return assets
