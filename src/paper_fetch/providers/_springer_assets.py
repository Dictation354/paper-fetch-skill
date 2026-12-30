"""Springer asset extraction helpers."""

from __future__ import annotations

import hashlib
import re
import urllib.parse
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup, Tag

from ..config import resolve_asset_download_concurrency
from ..extraction.html._runtime import decode_html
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
from ..extraction.html.assets import (
    extract_figure_assets as extract_generic_figure_assets,
)
from ..extraction.html.assets import (
    extract_formula_assets as extract_generic_formula_assets,
)
from ..extraction.html.assets import (
    extract_supplementary_assets as extract_generic_supplementary_assets,
)
from ..extraction.html.assets.assembly import (
    extract_scoped_html_assets as assemble_assets,
)
from ..extraction.html.assets.figures import (
    _direct_image_link,
    extract_full_size_figure_image_url,
)
from ..extraction.html.parsing import choose_parser
from ..extraction.html.semantics import normalize_section_title
from ..extraction.html.shared import ordered_image_scope, source_selector
from ..extraction.html.ui_tokens import SPRINGER_NATURE_SOURCE_DATA_LABEL
from ..http.headers import header_value
from ..http.ranges import RangeDownloads
from ..http.transport import HttpTransport
from ..utils import normalize_text
from ._springer_dom import (
    SPRINGER_EXTENDED_DATA_SECTION_TITLES,
    SPRINGER_FIGURE_TITLE_SELECTOR,
    SPRINGER_PEER_REVIEW_TOKENS,
    SPRINGER_TABLE_LABEL_PATTERN,
    _clean_springer_asset_caption,
    _springer_collect_asset_sections,
    _springer_expected_table_number,
    _springer_figure_caption,
    _springer_figure_contexts,
    _springer_figure_heading,
    _springer_figure_page_url,
    _springer_section_title_key,
    _springer_table_image_candidate_score,
    _springer_table_image_candidate_urls,
    _springer_table_image_roots,
    promote_springer_media_url_to_full_size,
)


def extract_springer_table_image_url(
    html_text: str,
    source_url: str,
    *,
    label: str = "",
    table_url: str = "",
) -> str | None:
    """Return a trusted image fallback for a Springer/Nature table page."""
    soup = BeautifulSoup(html_text, choose_parser())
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
    scored_candidates: list[tuple[int, int, str]] = []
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
                scored_candidates.append((score, order, candidate_url))
                order += 1

    if not scored_candidates:
        return None
    scored_candidates.sort(key=lambda item: (-item[0], item[1]))
    return scored_candidates[0][2]


def extract_formula_assets(html_text: str, source_url: str) -> list[dict[str, str]]:
    # In old Nature prose the publisher's MediaObjects key identifies
    # the inline image. Keep the enclosing formula's MathML authoritative.
    if "_IEq" in html_text:
        soup = BeautifulSoup(html_text, choose_parser())
        article = urllib.parse.urlsplit(source_url).path.rstrip("/").rsplit("/", 1)[-1]
        for image in soup.select('img[src*="_IEq"]'):
            url = urllib.parse.urlsplit(image["src"])
            if url.hostname == "media.springernature.com" and re.search(
                rf"/springer-static/image/art%3A10\.\d+%2F{re.escape(article)}/MediaObjects/[^/]+_IEq\d+_HTML\.(?:jpg|png|gif)$",
                url.path,
                re.I,
            ):
                image["class"] = [*image.get("class", []), "inline-formula"]
        html_text = str(soup)
    return extract_generic_formula_assets(
        html_text, source_url, noise_profile="springer_nature"
    )


def extract_figure_assets(html_text: str, source_url: str) -> list[dict[str, str]]:
    soup = BeautifulSoup(html_text, choose_parser())

    order = {
        id(item): i
        for i, item in enumerate(
            soup.select("figure, img, .c-article-section__figure-item")
        )
    }
    controls: dict[str, list[Tag]] = {}
    for anchor in soup.select("a[href][aria-controls]"):
        for target in str(anchor["aria-controls"]).split():
            controls.setdefault(target, []).append(anchor)
    assets = []
    for node in soup.select("figure, .c-article-section__figure-item"):
        if node.name != "figure" and (
            node.find_parent("figure") or node.find("figure")
        ):
            continue
        images = [
            img
            for img in node.find_all("img")
            if img.find_parent("figure") is (node if node.name == "figure" else None)
            and not img.find_parent("figcaption")
            and not img.find_parent(class_="c-article-section__figure-description")
        ]
        if not images and node.find("figure"):
            continue
        for image in images or [None]:
            source = image.find_parent("picture") if image else node
            source = source.find("source") if source else None
            asset = _springer_media_asset(
                node, image, source, soup, source_url, single_image=len(images) <= 1
            )
            if asset:
                asset["anchor_key"] = source_selector(
                    image if image and (image.get("id") or len(images) > 1) else node
                )
                targets = [image.get("id")] if image else []
                if len(images) <= 1:
                    targets.append(node.get("id"))
                for target in targets:
                    for control in controls.get(target, []):
                        href = urllib.parse.urljoin(source_url, str(control["href"]))
                        if _direct_image_link(href):
                            asset["url"] = asset["full_size_url"] = href
                        elif "/figures/" in urllib.parse.urlsplit(href).path:
                            asset["figure_page_url"] = href
                if image and image.has_attr("data-paper-fetch-order"):
                    asset["source_order"] = str(image["data-paper-fetch-order"])
                assets.append((order[id(image or node)], asset))
    return [
        asset for _, asset in sorted(assets, key=lambda item: item[0])
    ] or extract_generic_figure_assets(html_text, source_url)


def _figure_title(text: str) -> str:
    return re.sub(
        r"^(?:(?:Extended Data|Supplementary) )?Fig(?:ure)?\.?\s*[A-Za-z]?\d+[a-z]?\b[.:]?\s*",
        "",
        text,
        flags=re.I,
    ).lstrip(": ")


def _springer_media_asset(node, image, source, soup, source_url, *, single_image):
    preview_url = _soup_attr_url(image, *PREVIEW_IMAGE_ATTRS) if image else ""
    if not preview_url:
        preview_url = _soup_attr_url(source, "srcset", "data-srcset") if source else ""
    full_size_url = _soup_attr_url(image, *FULL_SIZE_IMAGE_ATTRS) if image else ""
    if not full_size_url:
        full_size_url = _soup_attr_url(source, *FULL_SIZE_IMAGE_ATTRS) if source else ""
    absolute_preview = (
        urllib.parse.urljoin(source_url, preview_url) if preview_url else ""
    )
    absolute_full = (
        urllib.parse.urljoin(source_url, full_size_url) if full_size_url else ""
    )
    promoted_preview = promote_springer_media_url_to_full_size(absolute_preview)
    figure_page_url = _springer_figure_page_url(
        node, image, source_url, single_image=single_image
    )
    figcaption = node.find("figcaption", recursive=False)
    title_node = (
        figcaption.select_one(SPRINGER_FIGURE_TITLE_SELECTOR) if figcaption else None
    )
    title = normalize_text(title_node.get_text()) if title_node else ""
    caption = _springer_figure_caption(node, image, soup, source_url)
    if not caption and figcaption:
        caption = _clean_springer_asset_caption(figcaption, source_url)
    alt_text = (
        normalize_text(str(image.get("alt") or "")) if isinstance(image, Tag) else ""
    )
    heading = _springer_figure_heading(
        figure_page_url,
        caption=title or caption,
        alt_text=alt_text,
    )
    if (
        not absolute_preview
        and not absolute_full
        and not figure_page_url
        and not caption
        and not title
    ):
        return None
    asset: dict[str, Any] = {
        "kind": "figure",
        "heading": heading,
        "caption": caption if title else caption or alt_text,
        "url": absolute_full or promoted_preview or absolute_preview,
        "section": "body",
    }
    if title:
        asset["title"] = _figure_title(title) or None
    asset["caption_bound"] = bool(caption)
    asset["reference_targets"] = list(
        dict.fromkeys(
            str(target["id"])
            for target in (
                image,
                *_springer_figure_contexts(node),
                figcaption,
                title_node,
            )
            if target and target.get("id")
        )
    )
    if absolute_preview:
        asset["preview_url"] = absolute_preview
    if absolute_full:
        asset["full_size_url"] = absolute_full
    elif promoted_preview:
        asset["full_size_url"] = promoted_preview
    if figure_page_url:
        asset["figure_page_url"] = figure_page_url
    return asset


def extract_supplementary_assets(
    html_text: str, source_url: str
) -> list[dict[str, str]]:
    assets: list[dict[str, str]] = []
    soup = BeautifulSoup(html_text, choose_parser())
    extended_figures: dict[str, Tag] = {}
    for link in soup.select(".c-article-supplementary__title a[href]"):
        if re.match(
            r"Extended Data Fig(?:ure)?\.?\s+\d",
            link.get_text(" ", strip=True),
            re.IGNORECASE,
        ):
            page_url = urllib.parse.urljoin(source_url, str(link.get("href") or ""))
            if re.search(r"/figures/\d+$", urllib.parse.urlparse(page_url).path):
                extended_figures[page_url] = link
    for asset in extract_generic_supplementary_assets(
        html_text, source_url, noise_profile="springer_nature"
    ):
        heading = normalize_text(str(asset.get("heading") or ""))
        if _springer_asset_is_source_data(heading) or _springer_asset_is_peer_review(
            heading
        ):
            continue
        item: dict[str, Any] = dict(asset)
        url = item.get("url", "")
        parsed_url = urllib.parse.urlparse(url)
        if (
            parsed_url.fragment
            and url.split("#", 1)[0] == source_url.split("#", 1)[0]
            and re.match(r"Extended Data Fig", heading, re.IGNORECASE)
        ):
            continue
        link = extended_figures.get(url)
        if link is not None:
            preview = str(link.get("data-supp-info-image") or "").strip()
            preview_url = urllib.parse.urljoin(source_url, preview) if preview else ""
            owner = link.find_parent(class_="c-article-supplementary__item")
            title = normalize_text(link.get_text())
            descriptions = (
                owner.select(
                    ":scope > .c-article-supplementary__description, :scope > p"
                )
                if owner
                else []
            )
            caption = "\n\n".join(
                _clean_springer_asset_caption(d, source_url) for d in descriptions
            )
            item.update(
                kind="figure",
                anchor_key=url,
                figure_page_url=url,
                url=preview_url,
                heading=_springer_figure_heading(url, caption=title, alt_text=""),
                title=_figure_title(title) or None,
                caption=caption,
                caption_bound=bool(caption),
                reference_targets=[str(owner["id"])]
                if owner and owner.get("id")
                else [],
            )
            if preview_url:
                item["preview_url"] = preview_url
                promoted_url = promote_springer_media_url_to_full_size(preview_url)
                if promoted_url:
                    item["full_size_url"] = promoted_url
                    item["url"] = promoted_url
        assets.append(item)
    return _dedupe_springer_supplementary_assets(assets)


def _springer_asset_is_source_data(text: str) -> bool:
    normalized = normalize_section_title(text)
    return bool(normalized) and normalized.startswith(SPRINGER_NATURE_SOURCE_DATA_LABEL)


def _springer_asset_is_peer_review(text: str) -> bool:
    normalized = normalize_section_title(text)
    return any(token in normalized for token in SPRINGER_PEER_REVIEW_TOKENS)


def _mark_source_data_assets(
    assets: list[dict[str, str]],
) -> list[dict[str, str]]:
    marked_assets: list[dict[str, str]] = []
    for asset in assets:
        heading = normalize_text(str(asset.get("heading") or ""))
        if _springer_asset_is_peer_review(heading):
            continue
        marked_asset = dict(asset)
        marked_asset["kind"] = "supplementary"
        marked_asset["section"] = "supplementary"
        marked_asset["asset_kind"] = "source_data"
        marked_assets.append(marked_asset)
    return marked_assets


def _anchor_text_candidates(anchor: Any) -> list[str]:
    if not isinstance(anchor, Tag):
        return []
    candidates = [
        normalize_text(anchor.get_text(" ", strip=True)),
        normalize_text(str(anchor.get("aria-label") or "")),
        normalize_text(str(anchor.get("title") or "")),
        normalize_text(str(anchor.get("data-track-label") or "")),
    ]
    return [candidate for candidate in candidates if candidate]


def _anchor_mentions_source_data(anchor: Any) -> bool:
    return any(
        _springer_asset_is_source_data(candidate)
        for candidate in _anchor_text_candidates(anchor)
    )


def _anchor_target_id(anchor: Any) -> str:
    if not isinstance(anchor, Tag):
        return ""
    href = normalize_text(str(anchor.get("href") or ""))
    if not href:
        return ""
    parsed = urllib.parse.urlparse(href)
    return normalize_text(urllib.parse.unquote(parsed.fragment or ""))


def extract_source_data_assets(html_text: str, source_url: str) -> list[dict[str, str]]:
    soup = BeautifulSoup(html_text, choose_parser())
    root = soup.body or soup
    supplementary_sections, source_data_sections = _springer_collect_asset_sections(
        root.find_all(["section", "div"])
    )
    assets: list[dict[str, str]] = []

    for section in source_data_sections:
        assets.extend(
            _mark_source_data_assets(
                extract_generic_supplementary_assets(
                    str(section), source_url, noise_profile="springer_nature"
                )
            )
        )

    for section in supplementary_sections:
        title_key = _springer_section_title_key(section)
        if (
            normalize_section_title(title_key)
            not in SPRINGER_EXTENDED_DATA_SECTION_TITLES
        ):
            continue
        for anchor in section.find_all("a", href=True):
            if not isinstance(anchor, Tag) or not _anchor_mentions_source_data(anchor):
                continue
            target_id = _anchor_target_id(anchor)
            if target_id:
                target = soup.find(id=target_id)
                if isinstance(target, Tag):
                    assets.extend(
                        _mark_source_data_assets(
                            extract_generic_supplementary_assets(
                                str(target),
                                source_url,
                                noise_profile="springer_nature",
                            )
                        )
                    )
                continue
            assets.extend(
                _mark_source_data_assets(
                    extract_generic_supplementary_assets(
                        str(anchor), source_url, noise_profile="springer_nature"
                    )
                )
            )

    return _dedupe_springer_supplementary_assets(assets)


def _springer_asset_identity(asset: Mapping[str, Any]) -> str:
    for field in (
        "figure_page_url",
        "full_size_url",
        "preview_url",
        "download_url",
        "url",
        "source_url",
    ):
        candidate = normalize_text(str(asset.get(field) or ""))
        if candidate:
            return candidate
    return normalize_text(str(asset.get("heading") or ""))


def _springer_asset_priority(asset: Mapping[str, Any]) -> int:
    if normalize_text(str(asset.get("asset_kind") or "")).lower() == "source_data":
        return 20
    if normalize_text(str(asset.get("kind") or "")).lower() == "supplementary":
        return 10
    return 0


def _dedupe_springer_supplementary_assets(
    assets: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    by_identity: dict[str | tuple[Any, str], int] = {}

    for item in assets:
        asset = dict(item)
        identity = (
            (asset.get("kind"), asset["anchor_key"])
            if asset.get("anchor_key") and asset.get("kind") != "supplementary"
            else _springer_asset_identity(asset)
        )
        if not identity:
            deduped.append(asset)
            continue
        existing_index = by_identity.get(identity)
        if existing_index is None:
            by_identity[identity] = len(deduped)
            deduped.append(asset)
            continue
        existing = deduped[existing_index]
        if _springer_asset_priority(asset) > _springer_asset_priority(existing):
            merged = dict(existing)
            merged.update(asset)
            deduped[existing_index] = merged
        else:
            for key, value in asset.items():
                if key not in existing or existing[key] in ("", None, [], {}):
                    existing[key] = value

    return deduped


def extract_html_assets(
    html_text: str,
    source_url: str,
    *,
    asset_profile,
) -> list[dict[str, str]]:
    from ._springer_markdown import extract_html_payload

    body_html, supplementary_html, source_data_html = extract_html_payload(
        html_text, source_url
    )["asset_scopes"]
    return extract_scoped_html_assets(
        body_html,
        source_url,
        asset_profile=asset_profile,
        supplementary_html_text=supplementary_html,
        source_data_html_text=source_data_html,
    )


def extract_scoped_html_assets(
    body_html_text: str,
    source_url: str,
    *,
    asset_profile,
    supplementary_html_text: str | None = None,
    source_data_html_text: str | None = None,
) -> list[dict[str, str]]:
    assets = assemble_assets(
        ordered_image_scope(body_html_text),
        source_url,
        asset_profile=asset_profile,
        supplementary_html_text=supplementary_html_text,
        figure_extractor=extract_figure_assets,
        formula_extractor=extract_formula_assets,
        supplementary_extractor=extract_supplementary_assets,
    )
    if asset_profile == "all" and source_data_html_text:
        assets.extend(extract_source_data_assets(source_data_html_text, source_url))
    return _dedupe_springer_supplementary_assets(assets)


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
    body_assets, supplementary_assets = split_body_and_supplementary_assets(assets)
    missing_tables = [
        asset
        for asset in supplementary_assets
        if asset_profile == "all"
        and asset.get("kind") == "table"
        and not asset.get("url")
    ]
    supplementary_assets = [
        asset for asset in supplementary_assets if asset not in missing_tables
    ]
    if asset_profile == "all":
        supplementary_images = [
            asset
            for asset in supplementary_assets
            if asset.get("kind") in {"figure", "table"}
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
                SUPPLEMENTARY_KIND.failure_template(
                    asset,
                    asset.get("source_url", ""),
                    reason="Springer extended table page did not provide a verified table image or table body.",
                )
                for asset in missing_tables
            ],
            *list(body_result.get("asset_failures") or []),
            *list(supplementary_result.get("asset_failures") or []),
        ],
    }


__all__ = [
    "download_assets_for_springer",
    "extract_html_assets",
    "extract_scoped_html_assets",
    "extract_springer_table_image_url",
    "figure_download_candidates",
]
