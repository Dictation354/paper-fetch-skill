"""Springer tables."""

from __future__ import annotations

import re
import urllib.parse
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from time import perf_counter
from typing import TYPE_CHECKING, Any

from bs4 import BeautifulSoup, Tag

from ..common_patterns import (
    EXTENDED_DATA_TABLE_PREFIX_PATTERN,
    TABLE_LABEL_PREFIX_PATTERN,
    table_label_prefix_for_match,
)
from ..extraction.html._runtime import decode_html
from ..extraction.html.assets.media import limited_image, media_article
from ..extraction.html.parsing import choose_parser
from ..extraction.html.shared import short_text
from ..extraction.html.tables import (
    render_table_markdown,
)
from ..http import (
    DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
)
from ..http.transport import request_cancel_check, request_timeout_limit
from ..markdown.images import render_markdown_image
from ..models.schema import AssetProfile
from ..quality.access_boundary import propagate_paywall
from ..runtime import RuntimeContext
from ..source_snapshot import SourceInputs, mime_charset
from ..tracing import (
    TraceEvent,
)
from ..utils import (
    normalize_text,
)
from . import _springer_assets, _springer_dom, html_springer_nature
from ._springer_attempt import (
    _raise_for_springer_paywall,
    _springer_html_timing,
    _springer_response_content_type,
)
from ._springer_sections import (
    article_asset_sections,
    article_content_roots,
    mark_article_sources,
    prepare_article_scope,
)
from .base import (
    ProviderFailure,
)

if TYPE_CHECKING:
    from .springer import SpringerClient


SPRINGER_TABLE_LABEL_PATTERN = re.compile(
    rf"\b(?P<prefix>{EXTENDED_DATA_TABLE_PREFIX_PATTERN}|{TABLE_LABEL_PREFIX_PATTERN})"
    r"\.?\s*(?P<number>\d+[A-Za-z]?)\b",
    flags=re.IGNORECASE,
)
SPRINGER_IMAGE_URL_PATTERN = re.compile(
    r"\.(?:avif|gif|jpe?g|png|tiff?|webp)(?:[?#]|$)", flags=re.IGNORECASE
)
SPRINGER_INLINE_TABLE_SELECTORS = (
    "[data-test='inline-table']",
    ".c-article-table",
)
SPRINGER_TABLE_LINK_SELECTORS = (
    "a[data-test='table-link']",
    "a[href*='/tables/']",
)
SPRINGER_TABLE_CAPTION_SELECTORS = (
    "[data-test='table-caption'], [data-paper-fetch-table-caption]",
    ".c-article-table__figcaption",
    ".c-article-satellite-title",
    "figcaption",
)


def _springer_strip_table_label(text: str, label: str) -> str:
    label_text = normalize_text(label).rstrip(".")
    if not label_text:
        return normalize_text(text)
    stripped = re.sub(rf"^{re.escape(label_text)}\.?\s*", "", text, flags=re.IGNORECASE)
    return normalize_text(stripped).lstrip(".:;,-) ]")


def _springer_table_label(node: Tag | BeautifulSoup, *, fallback: str = "Table") -> str:
    for selector in SPRINGER_TABLE_CAPTION_SELECTORS:
        candidate = node.select_one(selector)
        if isinstance(candidate, Tag):
            text = short_text(candidate)
            match = SPRINGER_TABLE_LABEL_PATTERN.search(text)
            if match:
                return f"{table_label_prefix_for_match(match.group('prefix'))} {match.group('number')}."
    if isinstance(node, BeautifulSoup) and isinstance(node.title, Tag):
        match = SPRINGER_TABLE_LABEL_PATTERN.search(short_text(node.title))
        if match:
            return f"{table_label_prefix_for_match(match.group('prefix'))} {match.group('number')}."
    match = SPRINGER_TABLE_LABEL_PATTERN.search(short_text(node))
    if match:
        return f"{table_label_prefix_for_match(match.group('prefix'))} {match.group('number')}."
    return fallback


def _springer_table_caption(node: Tag | BeautifulSoup, label: str) -> str:
    for selector in SPRINGER_TABLE_CAPTION_SELECTORS:
        candidate = node.select_one(selector)
        if isinstance(candidate, Tag):
            text = _springer_strip_table_label(short_text(candidate), label)
            if text:
                return text
    if isinstance(node, BeautifulSoup) and isinstance(node.title, Tag):
        text = _springer_strip_table_label(short_text(node.title), label)
        if text:
            return text
    return ""


def _springer_table_label_heading(label: str) -> str:
    return normalize_text(label).rstrip(".") or "Table"


def _springer_extended_data_table_number(label: str) -> str:
    normalized_label = normalize_text(label).lower().rstrip(".")
    match = re.match(
        rf"^{EXTENDED_DATA_TABLE_PREFIX_PATTERN}\s+(\d+[a-z]?)\b", normalized_label
    )
    return match.group(1) if match else ""


def _springer_table_page_number(table_url: str) -> str:
    path = urllib.parse.urlparse(table_url).path
    match = re.search(r"/tables/(\d+[A-Za-z]?)(?:/)?$", path)
    return match.group(1).lower() if match else ""


def _springer_allows_extended_data_table_image_fallback(
    label: str, table_url: str
) -> bool:
    label_number = _springer_extended_data_table_number(label)
    table_page_number = _springer_table_page_number(table_url)
    # The URL numbers pages, while the label numbers Extended Data tables.
    return bool(label_number and table_page_number)


def _springer_looks_like_image_response(
    response: Mapping[str, Any], response_url: str
) -> bool:
    content_type = _springer_response_content_type(response).lower()
    if content_type.startswith("image/"):
        return True
    return bool(SPRINGER_IMAGE_URL_PATTERN.search(normalize_text(response_url)))


def _springer_table_image_asset(
    *,
    label: str,
    caption: str,
    image_url: str,
    page_url: str,
) -> dict[str, Any]:
    heading = _springer_table_label_heading(label)
    asset = {
        "kind": "table",
        "heading": heading,
        "title": normalize_text(caption),
        "url": image_url,
        "section": "supplementary"
        if _springer_extended_data_table_number(label)
        else "body",
    }
    if image_url:
        if limited_image(image_url):
            asset["preview_url"] = image_url
            if full := _springer_dom.promote_springer_media_url_to_full_size(image_url):
                asset["full_size_url"] = full
        elif "/full/" in image_url:
            asset["full_size_url"] = image_url
        asset["anchor_key"] = page_url
    if page_url and page_url != image_url:
        asset["figure_page_url"] = page_url
    return asset


def _springer_table_image_markdown(asset: Mapping[str, Any], *, label: str) -> str:
    heading = normalize_text(
        str(asset.get("heading") or "")
    ) or _springer_table_label_heading(label)
    image_url = normalize_text(
        str(asset.get("url") or asset.get("full_size_url") or "")
    )
    caption = normalize_text(str(asset.get("title") or ""))
    if not image_url:
        return ""
    lines = [render_markdown_image("table", heading, image_url)]
    label_text = normalize_text(label) or f"{heading}."
    caption_line = f"**{label_text}** {caption}".strip()
    if caption_line:
        lines.extend(["", caption_line])
    return "\n".join(lines)


def _springer_degraded_table_placeholder(
    label: str, reason: str, caption: str, table_url: str
) -> str:
    label_text = normalize_text(label) or "Table"
    source = " ".join(filter(None, (caption, f"[Full table]({table_url})")))
    return (
        f"**{label_text}** {source} [Table body unavailable: {normalize_text(reason)}]"
    )


def _springer_inline_table_nodes(soup: Tag) -> list[Tag]:
    selector = ", ".join(SPRINGER_INLINE_TABLE_SELECTORS)
    nodes = list(soup.select(selector))
    if soup.css.match(selector):
        nodes.insert(0, soup)
    return nodes


def _springer_table_article(url: str) -> tuple[str, str]:
    page = urllib.parse.urlsplit(url)
    path = urllib.parse.unquote(page.path.rsplit("/tables/", 1)[0]).rstrip("/")
    host = page.netloc.lower()
    if host in {"nature.com", "www.nature.com"}:
        host = "www.nature.com"
        path = path.replace("/articles/10.1038/", "/articles/", 1)
    return host, path


def _springer_inline_table_url(node: Tag, source_url: str) -> str:
    article = _springer_table_article(source_url)
    for selector in SPRINGER_TABLE_LINK_SELECTORS:
        for link in node.select(selector):
            href = str(link.get("href") or "").strip()
            url, _fragment = urllib.parse.urldefrag(
                urllib.parse.urljoin(source_url, href)
            )
            if (
                urllib.parse.urlsplit(url).scheme in {"http", "https"}
                and _springer_table_article(url) == article
                and _springer_table_page_number(url)
            ):
                return url
    return ""


def _fetch_table_page(
    self: SpringerClient, table_url: str, context: RuntimeContext
) -> tuple[tuple[Mapping[str, Any], str] | ProviderFailure, TraceEvent]:
    started = perf_counter()
    cancel_token = request_cancel_check.set(context.cancel_check)
    timeout_token = request_timeout_limit.set(context.remaining_seconds)
    try:
        try:
            result = self._fetch_html_response(
                table_url, context=context, table_page=True
            )
        except ProviderFailure as exc:
            return exc, _springer_html_timing("springer_table_page", started, "fail")
        return result, _springer_html_timing("springer_table_page", started, "ok")
    finally:
        request_timeout_limit.reset(timeout_token)
        request_cancel_check.reset(cancel_token)


def _render_table_page_markdown(
    self: SpringerClient,
    table_url: str,
    *,
    fallback_label: str,
    fallback_caption: str,
    allow_image_asset: bool,
    fetched: tuple[Mapping[str, Any], str] | ProviderFailure,
) -> tuple[str, str | None, dict[str, Any] | None]:
    if isinstance(fetched, ProviderFailure):
        propagate_paywall(fetched)
        reason = f"Springer inline table supplement for {fallback_label} could not be fetched ({fetched.code}: {fetched.message})."
        return (
            _springer_degraded_table_placeholder(
                fallback_label, reason, fallback_caption, table_url
            ),
            reason,
            None,
        )
    response, response_url = fetched

    if allow_image_asset and _springer_looks_like_image_response(
        response, response_url
    ):
        expected = _springer_dom._springer_expected_table_number(
            fallback_label, table_url
        )
        if (
            media_article(response_url)
            and media_article(response_url) != media_article(table_url)
        ) or not _springer_dom._springer_table_image_url_has_expected_number(
            response_url, expected
        ):
            reason = f"Springer image does not identify the requested {fallback_label}."
            return (
                _springer_degraded_table_placeholder(
                    fallback_label, reason, fallback_caption, table_url
                ),
                reason,
                None,
            )

        asset = _springer_table_image_asset(
            label=fallback_label,
            caption=fallback_caption,
            image_url=response_url,
            page_url=table_url,
        )
        return (
            _springer_table_image_markdown(asset, label=fallback_label),
            None,
            asset,
        )

    table_html = decode_html(
        response["body"],
        content_type=_springer_response_content_type(response),
    )
    _raise_for_springer_paywall(table_html, source_url=response_url, provider=self.name)
    if _springer_table_article(response_url) != _springer_table_article(
        table_url
    ) or _springer_table_page_number(response_url) != _springer_table_page_number(
        table_url
    ):
        reason = f"Springer inline table supplement for {fallback_label} did not return the requested table page."
        return (
            _springer_degraded_table_placeholder(
                fallback_label, reason, fallback_caption, table_url
            ),
            reason,
            None,
        )
    soup = BeautifulSoup(table_html, choose_parser())
    from ..extraction.html.object_links import prepare_retained_object_links

    prepare_retained_object_links(soup, response_url)
    from ..extraction.markdown_render.sections import render_retained_text_from_html

    footers = soup.select(
        ".c-article-table-footer, .c-article-table__footer, .c-article-table-footnote, .c-article-table__footnote"
    )
    notes = "".join(
        "\n\n" + render_retained_text_from_html(footer, source_url=response_url)
        for footer in footers
        if not any(parent in footers for parent in footer.parents)
    )
    table = soup.select_one(".c-article-table-container table, table")
    if isinstance(table, Tag):
        container = table.find_parent("figure")
        if not isinstance(container, Tag):
            container = table.find_parent(
                "div", attrs={"data-container-section": "table"}
            )
        label = _springer_table_label(container or soup, fallback=fallback_label)
        caption = _springer_table_caption(container or soup, label) or fallback_caption
        markdown = render_table_markdown(table, label=label, caption=caption)
        if not normalize_text(markdown):
            reason = f"Springer inline table supplement for {label} did not produce Markdown content."
            return (
                _springer_degraded_table_placeholder(label, reason, caption, table_url),
                reason,
                None,
            )
        return (
            markdown + notes,
            None,
            dict(
                kind="table",
                section="body",
                heading=_springer_table_label_heading(label),
                title=caption,
                caption=notes.strip(),
                anchor_key=table_url,
                no_binary_required=True,
            ),
        )

    if allow_image_asset:
        image_url = _springer_assets.extract_springer_table_image_url(
            table_html,
            response_url,
            label=fallback_label,
            table_url=table_url,
        )
        if image_url:
            asset = _springer_table_image_asset(
                label=fallback_label,
                caption=(
                    _springer_table_caption(soup, fallback_label) or fallback_caption
                ),
                image_url=image_url,
                page_url=response_url,
            )
            asset["caption"] = notes.strip()
            return (
                _springer_table_image_markdown(asset, label=fallback_label) + notes,
                None,
                asset,
            )

    reason = f"Springer inline table supplement for {fallback_label} did not include a table element."
    return (
        _springer_degraded_table_placeholder(
            fallback_label, reason, fallback_caption, table_url
        ),
        reason,
        None,
    )


TableRequest = tuple[Tag, str, bool, str, str]
TableResponse = tuple[Mapping[str, Any], str] | ProviderFailure


def discover_table_requests(
    html_text: str, source_url: str, asset_profile: AssetProfile
) -> tuple[BeautifulSoup | None, list[TableRequest], list[str]]:
    soup = BeautifulSoup(html_text, choose_parser())
    roots = html_springer_nature.structured_article_roots(soup, source_url)
    if roots is None:
        return None, [], []
    article, _main = roots
    mark_article_sources(article)
    scope = prepare_article_scope(article)
    skipped = []
    content_roots = article_content_roots(article, scope)
    supplementary_sections, source_data_sections = article_asset_sections(content_roots)
    tables: list[tuple[Tag, str, bool, str, str]] = []
    for node in (
        n for root in content_roots for n in _springer_inline_table_nodes(root)
    ):
        label = _springer_table_label(node)
        supplementary = bool(_springer_extended_data_table_number(label)) or any(
            node is section or _springer_dom._springer_is_descendant_of(node, section)
            for section in [*supplementary_sections, *source_data_sections]
        )
        if supplementary and asset_profile != "all":
            # Preserve the caption and official entry without downloading
            # excluded supplementary content. Nature may place it outside
            # main-content, so mark it for the provider renderer as well.
            node["data-paper-fetch-table-mention"] = "true"
            skipped.append(_springer_inline_table_url(node, source_url))
            continue
        if node.find("table") is not None:
            continue
        caption = _springer_table_caption(node, label)
        tables.append(
            (
                node,
                label,
                supplementary,
                caption,
                _springer_inline_table_url(node, source_url),
            )
        )

    return soup, tables, skipped


def acquire_table_responses(
    self: SpringerClient,
    tables: list[TableRequest],
    context: RuntimeContext,
    trace: list[TraceEvent] | None,
) -> dict[str, TableResponse]:
    table_urls = iter(dict.fromkeys(url for _, _, _, _, url in tables if url))
    responses = {}
    executor = ThreadPoolExecutor(max_workers=2)
    fetched_pages = {}

    def schedule_next() -> None:
        if (url := next(table_urls, None)) is not None:
            fetched_pages[url] = executor.submit(
                copy_context().run, self._fetch_table_page, url, context
            )

    try:
        context.initialize_deadline(DEFAULT_FULLTEXT_TIMEOUT_SECONDS)
        schedule_next()
        schedule_next()
        for _, _, _, _, table_url in tables:
            if not table_url or table_url in responses:
                continue
            context.raise_if_cancelled()
            fetched, timing = fetched_pages[table_url].result()
            if trace is not None:
                trace.append(timing)
            if isinstance(fetched, ProviderFailure):
                propagate_paywall(fetched)
            responses[table_url] = fetched
            schedule_next()
    finally:
        executor.shutdown(cancel_futures=True)
    return responses


def apply_table_responses(
    self: SpringerClient,
    soup: BeautifulSoup,
    source_url: str,
    tables: list[TableRequest],
    responses: dict[str, TableResponse],
) -> tuple[str, list[str], list[dict[str, Any]]]:
    warnings: list[str] = []
    table_assets: list[dict[str, Any]] = []
    for node, label, supplementary, caption, table_url in tables:
        if not table_url:
            warning = f"Springer inline table supplement for {label} was skipped because no table page link was found."
            warnings.append(warning)
            if supplementary:
                table_assets.append(
                    {
                        "kind": "table",
                        "section": "supplementary",
                        "heading": _springer_table_label_heading(label),
                        "caption": caption,
                        "source_url": source_url,
                    }
                )
            continue

        allow_image_fallback = _springer_allows_extended_data_table_image_fallback(
            label, table_url
        )
        if table_url not in responses:
            raise ValueError("Missing Springer table response in source snapshot.")
        fetched = responses[table_url]
        rendered_page_markdown, page_warning, asset = self._render_table_page_markdown(
            table_url,
            fallback_label=label,
            fallback_caption=caption,
            allow_image_asset=allow_image_fallback,
            fetched=fetched,
        )
        if page_warning:
            warnings.append(page_warning)
            if supplementary and asset is None:
                table_assets.append(
                    {
                        "kind": "table",
                        "section": "supplementary",
                        "heading": _springer_table_label_heading(label),
                        "caption": caption,
                        "source_url": table_url,
                        "figure_page_url": table_url,
                    }
                )

        if asset is not None:
            asset["reference_targets"] = [
                str(target["id"])
                for target in [
                    node,
                    *node.select(
                        "figure[id], figcaption[id], [data-test='table-caption'][id]"
                    ),
                ]
                if target.get("id")
            ]
            asset["render_state"] = "inline"
            if supplementary:
                asset["section"] = "supplementary"
            table_assets.append(asset)
        block = soup.new_tag("p")
        block.string = rendered_page_markdown
        block["data-paper-fetch-markdown"] = "1"
        if asset and asset.get("no_binary_required"):
            block["data-paper-fetch-table-url"] = table_url
        if supplementary:
            block["data-paper-fetch-supplementary"] = "1"
            if _springer_extended_data_table_number(label):
                block["data-paper-fetch-table-mention"] = "true"
                block["data-paper-fetch-source"] = node["data-paper-fetch-source"]
        # Only the object caption and its viewer control are replaced.
        # Independent notes and scientific siblings stay in DOM order.
        caption_node = node.select_one(
            "[data-test='table-caption'], [data-paper-fetch-table-caption]"
        ) or node.select_one("figcaption")
        if caption_node and (wrapper := caption_node.find_parent("figcaption")):
            wrapper.name = "div"
        if caption_node:
            caption_node.replace_with(block)
        else:
            node.insert(0, block)
        for control in node.select("a[data-test='table-link']"):
            control.decompose()
    return str(soup), warnings, table_assets


def _prepare_html_with_inline_tables(
    self: SpringerClient,
    html_text: str,
    source_url: str,
    *,
    context: RuntimeContext,
    asset_profile: AssetProfile = "all",
    trace: list[TraceEvent] | None = None,
    inputs: SourceInputs | None = None,
) -> tuple[str, list[str], list[dict[str, Any]]]:
    soup, tables, skipped = discover_table_requests(
        html_text, source_url, asset_profile
    )
    if soup is None:
        return html_text, [], []
    responses = acquire_table_responses(self, tables, context, trace)
    if inputs is not None:
        pages = []
        for i, (url, result) in enumerate(responses.items(), 1):
            if isinstance(result, ProviderFailure):
                pages.append(dict(url=url, status="failed", code=result.code))
                continue
            response, final_url = result
            mime, charset = mime_charset(
                _springer_response_content_type(response) or "text/html"
            )
            image = _springer_looks_like_image_response(response, final_url)
            name = f"table-{i:03d}." + ("image" if image else "html")
            body = response["body"]
            if not image and charset != "utf-8":
                body = decode_html(
                    body, content_type=_springer_response_content_type(response)
                ).encode()
            inputs.resources[name] = body
            pages.append(
                dict(
                    url=url,
                    final_url=final_url,
                    name=name,
                    content_type=mime,
                    status="acquired",
                )
            )
        pages.extend(dict(url=url, status="excluded_by_profile") for url in skipped)
        inputs.parameters["tables"] = pages
    return apply_table_responses(self, soup, source_url, tables, responses)
