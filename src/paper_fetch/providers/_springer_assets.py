"""Springer asset extraction helpers."""

from __future__ import annotations

import hashlib
import re
import urllib.parse
from collections import Counter
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup, Tag

from ..config import resolve_asset_download_concurrency
from ..extraction.attachment_ledger import AttachmentEntry, attachment_scope
from ..extraction.html.assets import (
    FIGURE_KIND,
    FULL_SIZE_IMAGE_ATTRS,
    PREVIEW_IMAGE_ATTRS,
    SUPPLEMENTARY_KIND,
    AssetDownloadOptions,
    _soup_attr_url,
    download_assets,
    looks_like_full_size_asset_url,
    split_body_and_supplementary_assets,
)
from ..extraction.html.assets.figures import (
    _direct_image_link,
    extract_full_size_figure_image_url,
)
from ..extraction.html.assets.supplementary import material_asset
from ..extraction.html.parsing import choose_parser, decode_html
from ..extraction.rich_text import read_blocks, read_heading, read_inline, source_ref
from ..http.headers import header_value
from ..http.ranges import RangeDownloads
from ..http.transport import HttpTransport
from ..models.objects import source_kind
from ..models.segments import Inline, Link, Segment, Text
from ..utils import normalize_text
from ._springer_dom import (
    SPRINGER_FIGURE_TITLE_SELECTOR,
    SPRINGER_TABLE_LABEL_PATTERN,
    _springer_expected_table_number,
    _springer_table_image_candidate_score,
    _springer_table_image_candidate_urls,
    _springer_table_image_roots,
    promote_springer_media_url_to_full_size,
    strip_figure_controls,
)
from .html_springer_nature import (
    _normalize_springer_nature_inline_mathjax,
    supplement_download_suffix,
)


def springer_attachment_role(link: Tag, source_url: str) -> tuple[str, str] | None:
    """Classify Nature and SpringerLink controls before the profile filters assets."""
    url = urllib.parse.urljoin(source_url, str(link.get("href") or "").strip())
    path = urllib.parse.unquote(urllib.parse.urlsplit(url).path)
    item = link.find_parent(class_="c-article-supplementary__item")
    marker = link.get("data-test")
    explicit = (
        marker == "supp-info-link"
        or link.find_parent(class_="c-article-supplementary__title")
        or (item and link.has_attr("data-supp-info-image"))
    )
    if not explicit and not (
        marker == "table-link" and (item or attachment_scope(link))
    ):
        if not (
            "/MediaObjects/" in path
            or link.has_attr("download")
            or path.lower().endswith((".csv", ".zip", ".pdf", ".xlsx", ".mp4"))
        ):
            return None
        if not attachment_scope(link):
            return None
    if re.search(r"/tables/\d+$", path):
        return "table", "springer.extended_table"
    if re.search(r"/figures/\d+$", path):
        return "figure", "springer.extended_figure"
    label = " ".join(link.get_text(" ", strip=True).casefold().split())
    if re.match(
        r"^(?:transparent )?peer review(?:er)?(?: file| information| reports?)?(?:$| \()",
        label,
    ):
        return "peer_review", "springer.peer_review"
    if label.startswith("source data") or attachment_scope(link) == "source data":
        return "source_data", "springer.source_data"
    return "attachment", "springer.supplementary"


def extract_springer_table_image(
    html_text: str | BeautifulSoup,
    source_url: str,
    *,
    label: str = "",
    table_url: str = "",
) -> tuple[str, Tag] | None:
    """Identify a trusted bitmap and its original node on a table page."""
    soup = (
        html_text
        if isinstance(html_text, BeautifulSoup)
        else BeautifulSoup(html_text, choose_parser())
    )
    table_number = _springer_expected_table_number(label, table_url or source_url)
    requested = urllib.parse.urlparse(table_url or source_url)
    final = urllib.parse.urlparse(source_url)
    if table_url and (
        requested.hostname != final.hostname or requested.path != final.path
    ):
        return None
    expected_label = SPRINGER_TABLE_LABEL_PATTERN.search(label)
    expected_label_text = (
        expected_label.group(0).lower().replace(".", "") if expected_label else ""
    )
    page_labels = [
        match.group(0).lower().replace(".", "")
        for node in soup.select("h1, title")
        if (
            match := SPRINGER_TABLE_LABEL_PATTERN.search(node.get_text(" ", strip=True))
        )
    ]
    label_matches = bool(expected_label and page_labels) and all(
        value == expected_label_text for value in page_labels
    )
    if expected_label and page_labels and not label_matches:
        return None
    article_path = requested.path.rsplit("/tables/", 1)[0]
    nature_article = requested.hostname in {
        "www.nature.com",
        "nature.com",
    } and article_path.startswith("/articles/")
    article_doi = (
        "10.1038/" + article_path.removeprefix("/articles/") if nature_article else ""
    )
    from ..extraction.html.assets.media import media_article

    article_doi = article_doi or media_article(table_url or source_url)
    if article_doi and any(
        str(meta["content"]).lower() != article_doi.lower()
        for meta in soup.select('meta[name="citation_doi"][content]')
    ):
        return None
    article_link_matches = any(
        urllib.parse.urlparse(
            urllib.parse.urljoin(source_url, str(a.get("href") or ""))
        ).path
        == article_path
        for a in soup.select(".c-article-satellite-subtitle a[href]")
    )
    if (
        soup.select_one(".c-article-satellite-subtitle a[href]")
        and not article_link_matches
    ):
        return None
    scored_candidates: list[tuple[int, int, str, Tag]] = []
    order = 0

    seen_roots: set[int] = set()
    for root in _springer_table_image_roots(soup):
        if id(root) in seen_roots:
            continue
        seen_roots.add(id(root))
        for candidate_url, tag in _springer_table_image_candidate_urls(
            root,
            source_url,
        ):
            candidate_path = urllib.parse.unquote(
                urllib.parse.urlparse(candidate_url).path
            )
            media_doi = re.search(
                r"/art:(10\.[^/]+/.+?)/MediaObjects/", candidate_path, re.IGNORECASE
            )
            if (
                article_doi
                and media_doi
                and media_doi.group(1).lower() != article_doi.lower()
            ):
                continue
            score = _springer_table_image_candidate_score(
                candidate_url,
                node=tag,
                table_number=table_number,
                verified_legacy_table_image=bool(
                    label_matches
                    and article_link_matches
                    and article_doi
                    and media_doi
                    and media_doi.group(1).lower() == article_doi.lower()
                    and urllib.parse.urlparse(candidate_url).hostname
                    == "media.springernature.com"
                    and re.search(
                        r"_Fig[a-z]+_ESM\.(?:jpe?g|png)$", candidate_path, re.IGNORECASE
                    )
                ),
            )
            if score >= 0:
                scored_candidates.append((score, order, candidate_url, tag))
                order += 1

    if not scored_candidates:
        return None
    scored_candidates.sort(key=lambda item: (-item[0], item[1]))
    return scored_candidates[0][2:]


def mark_inline_formula_images(article: Tag, source_url: str) -> None:
    slug = urllib.parse.urlsplit(source_url).path.rstrip("/").rsplit("/", 1)[-1]
    for image in article.select("img[src]"):
        target = urllib.parse.urlsplit(image["src"])
        if target.hostname == "media.springernature.com" and re.search(
            rf"/springer-static/image/art%3A10\.\d+%2F{re.escape(slug)}/MediaObjects/[^/]+_IEq\d+_HTML\.(?:jpg|png|gif)$",
            target.path,
            re.I,
        ):
            image["class"] = [*image.get("class", []), "inline-formula"]


def prepare_image_sources(article: Tag, source_url: str) -> None:
    """Describe acquisition tiers on the nodes read by the shared object reader."""

    def renditions(image: Tag, preview: str, full: str) -> None:
        if preview:
            image["data-paper-fetch-preview-url"] = urllib.parse.urljoin(
                source_url, preview
            )
            full = full or promote_springer_media_url_to_full_size(preview) or ""
        if full:
            image["data-paper-fetch-full-size-url"] = urllib.parse.urljoin(
                source_url, full
            )
        if full or preview:
            image["data-paper-fetch-inline-src"] = urllib.parse.urljoin(
                source_url, full or preview
            )

    for image in article.select(".c-article-box__content > img[src]"):
        renditions(image, str(image["src"]), "")

    mark_inline_formula_images(article, source_url)
    for equation in article.select(".c-article-equation, .c-article-equation__content"):
        if equation.select_one("img, math, tex-math"):
            equation["class"] = [*equation.get("class", []), "disp-formula"]
            if equation.get("id"):
                equation["data-paper-fetch-label"] = equation["id"]
    controls: dict[str, list[Tag]] = {}
    for anchor in article.select("a[href][aria-controls]"):
        for target_id in str(anchor["aria-controls"]).split():
            controls.setdefault(target_id, []).append(anchor)
    for figure in article.select("figure"):
        caption = figure.find("figcaption", recursive=False)
        title = caption.select_one(SPRINGER_FIGURE_TITLE_SELECTOR) if caption else None
        if title:
            from ..extraction.source_objects import mark_figure_title

            mark_figure_title(title)
        images = [
            i
            for i in figure.select("img")
            if i.find_parent("figure") is figure
            and not i.find_parent("figcaption")
            and not i.find_parent(class_="c-article-section__figure-description")
        ]
        for image in images:
            picture = image.find_parent("picture")
            source = picture.find("source") if picture else None
            preview = _soup_attr_url(image, *PREVIEW_IMAGE_ATTRS)
            full = _soup_attr_url(image, *FULL_SIZE_IMAGE_ATTRS)
            if source:
                preview = preview or _soup_attr_url(source, "srcset", "data-srcset")
                full = full or _soup_attr_url(source, *FULL_SIZE_IMAGE_ATTRS)
            for owner in (image, figure) if len(images) == 1 else (image,):
                for control in controls.get(owner.get("id"), ()):
                    url = urllib.parse.urljoin(source_url, str(control["href"]))
                    if _direct_image_link(url):
                        full = url
                    elif "/figures/" in urllib.parse.urlsplit(url).path:
                        figure["data-paper-fetch-viewer-url"] = url
                        figure["data-paper-fetch-viewer-path"] = control.get(
                            "data-paper-fetch-path", ""
                        )
            renditions(image, preview, full)


def extended_figure_caption(node: Tag, source_url: str) -> tuple[Segment, ...]:
    caption = deepcopy(node)
    strip_figure_controls(caption)
    prepare_image_sources(caption, source_url)
    _normalize_springer_nature_inline_mathjax(caption)
    return read_blocks(caption, source_ref(node, "caption"), source_url=source_url)


def _extended_title(
    link: Tag,
    source_url: str,
    source_path: str,
    headings: dict[str, tuple[Inline, ...]],
) -> tuple[str | None, tuple[Inline, ...]]:
    """The viewer link and its article heading share a single rich source."""
    if link.parent.name in {"h2", "h3", "h4", "h5", "h6"}:
        path = source_path.rsplit("/", 1)[0]
        if path not in headings:
            title = deepcopy(link.parent)
            title["data-paper-fetch-path"] = path
            prepare_image_sources(title, source_url)
            _normalize_springer_nature_inline_mathjax(title)
            headings[path] = read_heading(title, source_url=source_url)
        items = headings[path]
    else:
        items = read_inline(link, source_ref(link, "link"), source_url=source_url)
    for part in items:
        if isinstance(part, Link) and part.source.node_path == source_path:
            children = part.children
            if (
                children
                and isinstance(first := children[0], Text)
                and (
                    number := re.match(
                        r"^(?:(?:Extended Data|Supplementary) )?Fig(?:ure)?\.?\s*[A-Za-z]?\d+[a-z]?\b[.:]?",
                        first.value,
                        re.I,
                    )
                )
            ):
                rest = first.value[number.end() :].lstrip()
                content = children[1:]
                if rest:
                    content = (replace(first, value=rest), *content)
                return number[0], content
            return None, children
    return None, items


def project_material_fields(assets: Sequence[dict], rows: Sequence[dict]) -> None:
    """Bind transfer rows to their declarations, including viewer-backed tables."""
    by_source = {(source_kind(row), row["source_anchor"]): row for row in rows}
    for item in assets:
        projection = by_source[source_kind(item), item["source_anchor"]]
        for key in ("object_id", "asset_id", "representation_id"):
            if key in projection:
                item[key] = projection[key]
        if item["kind"] == "figure":
            for key in ("title", "caption"):
                item.pop("rich_" + key, None)
                item[key] = projection.get(key)


def springer_material_assets(
    entries: Sequence[AttachmentEntry],
    source_url: str,
    *,
    tables: Sequence[Mapping[str, Any]] = (),
    headings: dict[str, tuple[Inline, ...]],
) -> list[dict[str, Any]]:
    """Bind pre-profile material controls to tables and extended figures in order."""
    viewers = {
        origin["source"]["node_path"]: table
        for table in tables
        if table.get("section") == "supplementary"
        for origin in table.get("origins", ())
        if origin["role"] == "viewer_entry"
    }
    counts = Counter(
        entry.targets[0]
        for entry in entries
        if entry.source.role == "figure" and entry.targets
    )
    emitted = set()
    assets = []
    for entry in entries:
        role = entry.source.role
        if role == "peer_review" or not entry.targets:
            continue
        if role == "table":
            table = viewers.get(entry.source.node_path)
            if table and table["anchor_key"] not in emitted:
                emitted.add(table["anchor_key"])
                assets.append(dict(table))
            continue
        asset = material_asset(entry, source_url)
        link = entry.control
        assert isinstance(link, Tag)
        if suffix := supplement_download_suffix(link):
            asset["heading"] = normalize_text(
                link.get_text().removesuffix(suffix + ")")
            )
        if role == "figure":
            url = entry.targets[0]
            owner = link.find_parent(class_="c-article-supplementary__item")
            preview = str(link.get("data-supp-info-image") or "").strip()
            preview_url = urllib.parse.urljoin(source_url, preview) if preview else ""
            label, title = _extended_title(
                link, source_url, entry.source.node_path, headings
            )
            descriptions = (
                owner.select(
                    ":scope > .c-article-supplementary__description, :scope > p"
                )
                if owner
                else []
            )
            caption = tuple(
                block
                for d in descriptions
                for block in extended_figure_caption(d, source_url)
            )
            asset.update(
                kind="figure",
                anchor_key=url
                if counts[url] == 1
                else f"primary:{entry.source.node_path}",
                figure_page_url=url,
                url=preview_url,
                heading=label,
                rich_title=title,
                rich_caption=caption,
                caption_bound=bool(caption),
                reference_targets=[str(owner["id"])]
                if owner and owner.get("id")
                else [],
            )
            if preview_url:
                asset["preview_url"] = preview_url
                if promoted := promote_springer_media_url_to_full_size(preview_url):
                    asset.update(full_size_url=promoted, url=promoted)
        assets.append(asset)
    # A table with a missing or untrusted control remains an explicit failed object.
    assets.extend(
        dict(table)
        for table in tables
        if table.get("section") == "supplementary"
        and table["anchor_key"] not in emitted
    )
    return assets


def _known_figure_candidates(asset: Mapping[str, Any]) -> list[str]:
    direct_full_size_url = normalize_text(str(asset.get("full_size_url") or ""))
    primary_url = normalize_text(str(asset.get("url") or ""))
    candidates: list[str] = []
    if direct_full_size_url:
        candidates.append(direct_full_size_url)
    promoted_preview = promote_springer_media_url_to_full_size(primary_url)
    if promoted_preview:
        candidates.append(promoted_preview)
    if primary_url and looks_like_full_size_asset_url(primary_url):
        candidates.append(primary_url)
    return list(dict.fromkeys(candidates))


def figure_download_candidates(
    transport,
    *,
    asset: Mapping[str, Any],
    user_agent: str,
    **_kwargs,
) -> list[str]:
    candidates = _known_figure_candidates(asset)
    preview_url = normalize_text(
        str(asset.get("preview_url") or asset.get("url") or "")
    )

    figure_page_url = normalize_text(str(asset.get("figure_page_url") or ""))
    if figure_page_url:
        try:
            response = transport.request(
                "GET",
                figure_page_url,
                headers={
                    "User-Agent": user_agent,
                    "Accept": "text/html,application/xhtml+xml",
                },
                timeout=20,
                retry_on_rate_limit=True,
                retry_on_transient=True,
            )
            page_html = decode_html(
                response["body"],
                content_type=header_value(response.get("headers"), "content-type"),
            )
            page_url = str(response["url"] or figure_page_url)
            context = _kwargs.get("snapshot_context")
            if context and context.retain_source_snapshot:
                context.viewer_pages[figure_page_url] = (page_url, page_html)
            full_size_url = extract_full_size_figure_image_url(
                page_html,
                page_url,
                asset=asset,
                promote=promote_springer_media_url_to_full_size,
            )
            if full_size_url:
                candidates.append(full_size_url)
        except Exception:
            pass
    if preview_url:
        candidates.append(preview_url)

    return list(dict.fromkeys(candidates))


def download_assets_for_springer(
    transport,
    *,
    article_id: str,
    assets: list[dict[str, str]],
    output_dir,
    user_agent: str,
    asset_profile="all",
    runtime_context: Any | None = None,
    transfer_diagnostics: list[dict[str, Any]] | None = None,
):
    asset_download_concurrency = resolve_asset_download_concurrency(
        getattr(runtime_context, "env", None)
    )
    missing_tables = [
        asset
        for asset in assets
        if asset.get("kind") == "table"
        and not asset.get("no_binary_required")
        and not asset.get("url")
        and (asset.get("section") != "supplementary" or asset_profile == "all")
    ]
    body_assets, supplementary_assets = split_body_and_supplementary_assets(
        [
            a
            for a in assets
            if not a.get("no_binary_required") and a not in missing_tables
        ]
    )
    if asset_profile == "all":
        supplementary_images = [
            asset
            for asset in supplementary_assets
            if asset.get("kind") in {"figure", "formula", "table"}
            and (asset.get("url") or asset.get("kind") == "figure")
        ]
        body_assets.extend(supplementary_images)
        supplementary_assets = [
            asset for asset in supplementary_assets if asset not in supplementary_images
        ]
    body_result = download_assets(
        FIGURE_KIND,
        transport,
        article_id=article_id,
        assets=body_assets,
        output_dir=output_dir,
        user_agent=user_agent,
        asset_profile=asset_profile,
        options=AssetDownloadOptions(
            candidate_builder=lambda _transport, *, asset, **_kwargs: (
                _known_figure_candidates(asset)
            ),
            fallback_candidate_builder=lambda transport, **kwargs: (
                figure_download_candidates(
                    transport, snapshot_context=runtime_context, **kwargs
                )
            ),
            asset_download_concurrency=asset_download_concurrency,
            provider_name="springer",
            runtime_context=runtime_context,
        ),
    )
    concurrency = (
        runtime_context.asset_budget.effective_concurrency(asset_download_concurrency)
        if runtime_context is not None
        else asset_download_concurrency
    )
    with (
        ThreadPoolExecutor(max_workers=concurrency)
        if supplementary_assets
        and concurrency > 1
        and isinstance(transport, HttpTransport)
        and runtime_context is not None
        else nullcontext()
    ) as executor:
        supplementary_result = download_assets(
            SUPPLEMENTARY_KIND,
            transport,
            article_id=article_id,
            assets=supplementary_assets,
            output_dir=output_dir,
            user_agent=user_agent,
            asset_profile=asset_profile,
            options=AssetDownloadOptions(
                asset_download_concurrency=asset_download_concurrency,
                provider_name="springer",
                runtime_context=runtime_context,
                range_downloads=RangeDownloads(
                    executor, concurrency, parallel_files=len(supplementary_assets)
                )
                if executor
                else None,
                transfer_diagnostics=transfer_diagnostics
                if transfer_diagnostics is not None
                else [],
            ),
        )
    if transfer_diagnostics is not None:
        verified = []
        for asset in supplementary_result["assets"]:
            try:
                with Path(asset["path"]).open("rb") as stream:
                    asset["sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
            except OSError:
                supplementary_result["asset_failures"].append(
                    SUPPLEMENTARY_KIND.failure_template(
                        asset,
                        asset["download_url"],
                        reason="The local supplementary file could not be verified.",
                    )
                )
            else:
                verified.append(asset)
        supplementary_result["assets"] = verified
    return {
        "assets": [
            *list(body_result.get("assets") or []),
            *list(supplementary_result.get("assets") or []),
        ],
        "asset_failures": [
            *[
                FIGURE_KIND.failure_template(
                    asset,
                    asset.get("source_url", ""),
                    reason="Springer table page did not provide a verified table image or table body.",
                )
                for asset in missing_tables
            ],
            *list(body_result.get("asset_failures") or []),
            *list(supplementary_result.get("asset_failures") or []),
        ],
    }


__all__ = [
    "download_assets_for_springer",
    "extract_springer_table_image",
    "figure_download_candidates",
    "springer_attachment_role",
]
