"""arXiv HTML asset extraction and download retry helpers."""

from __future__ import annotations

from ._arxiv_ancillary import (
    discover_arxiv_ancillary_assets as discover_arxiv_ancillary_assets,
)
from ._arxiv_figures import ARXIV_ASSET_RETRY_POLICY as ARXIV_ASSET_RETRY_POLICY
from ._arxiv_figures import _arxiv_asset_matches_failure as _arxiv_asset_matches_failure
from ._arxiv_figures import (
    _arxiv_figure_label_from_dom_id as _arxiv_figure_label_from_dom_id,
)
from ._arxiv_figures import _asset_candidate_urls as _asset_candidate_urls
from ._arxiv_figures import (
    _asset_has_download_candidate as _asset_has_download_candidate,
)
from ._arxiv_figures import _extract_arxiv_html_assets as _extract_arxiv_html_assets
from ._arxiv_figures import (
    _match_source_figures_to_html_placeholders as _match_source_figures_to_html_placeholders,
)
from ._arxiv_figures import (
    _postprocess_arxiv_html_asset as _postprocess_arxiv_html_asset,
)
from ._arxiv_inline_images import (
    _annotate_arxiv_inline_figure_images as _annotate_arxiv_inline_figure_images,
)
from ._arxiv_inline_images import (
    _arxiv_image_url_candidates as _arxiv_image_url_candidates,
)
from ._arxiv_inline_images import arxiv_body_image_urls as arxiv_body_image_urls
from ._arxiv_inline_images import (
    inline_arxiv_source_assets_in_markdown as inline_arxiv_source_assets_in_markdown,
)
from ._arxiv_inline_images import (
    reconcile_arxiv_body_assets as reconcile_arxiv_body_assets,
)
from ._arxiv_source_archive import (
    _retain_arxiv_source_member as _retain_arxiv_source_member,
)
from ._arxiv_source_assets import ARXIV_SOURCE_ACCEPT as ARXIV_SOURCE_ACCEPT
from ._arxiv_source_assets import (
    _arxiv_source_downloaded_asset as _arxiv_source_downloaded_asset,
)
from ._arxiv_source_assets import (
    _render_pdf_source_figure_path_to_png as _render_pdf_source_figure_path_to_png,
)
from ._arxiv_source_assets import (
    _stage_arxiv_source_archive as _stage_arxiv_source_archive,
)
from ._arxiv_source_assets import (
    download_arxiv_source_figure_assets as download_arxiv_source_figure_assets,
)

ARXIV_IMAGE_ACCEPT = "image/avif,image/webp,image/*,*/*;q=0.8"
