"""Springer tables."""

from __future__ import annotations

import re
import urllib.parse
from collections import Counter
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from time import perf_counter
from typing import TYPE_CHECKING, Any

from bs4 import BeautifulSoup, Tag

from ..common_patterns import (
    EXTENDED_DATA_TABLE_PREFIX_PATTERN,
    TABLE_LABEL_PREFIX_PATTERN,
    table_label_prefix_for_match,
)
from ..extraction.html.assets.media import limited_image, media_article
from ..extraction.html.parsing import choose_parser, decode_html
from ..extraction.html.shared import short_text
from ..extraction.rich_text import read_blocks, read_heading, read_inline, source_ref
from ..extraction.source_ledger import (
    Resource,
    SourceRef,
    current_sources,
    editable_html,
    mark_paths,
)
from ..extraction.source_objects import read_table_fields
from ..http import (
    DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
)
from ..http.transport import request_cancel_check, request_timeout_limit
from ..models.objects import ObjectOrigin, source_anchor
from ..models.schema import AssetProfile
from ..models.segments import Inline, Paragraph, Text, inline_text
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


def _numbered_label(match: re.Match[str]) -> str:
    prefix = table_label_prefix_for_match(match.group("prefix"))
    return f"{prefix} {match.group('number')}."


def _springer_table_label(node: Tag | BeautifulSoup, *, fallback: str = "Table") -> str:
    for selector in SPRINGER_TABLE_CAPTION_SELECTORS:
        candidate = node.select_one(selector)
        if isinstance(candidate, Tag):
            text = short_text(candidate)
            match = SPRINGER_TABLE_LABEL_PATTERN.search(text)
            if match:
                return _numbered_label(match)
    if isinstance(node, BeautifulSoup) and isinstance(node.title, Tag):
        match = SPRINGER_TABLE_LABEL_PATTERN.search(short_text(node.title))
        if match:
            return _numbered_label(match)
    match = SPRINGER_TABLE_LABEL_PATTERN.search(short_text(node))
    if match:
        return _numbered_label(match)
    return fallback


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
        "binding_status": "bound",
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
    if page_url and page_url != image_url:
        asset["figure_page_url"] = page_url
    return asset


def _springer_inline_table_nodes(soup: Tag) -> list[Tag]:
    selector = ", ".join(SPRINGER_INLINE_TABLE_SELECTORS)
    bare = "figure:has(> figcaption.c-article-table__figcaption):has(> a[data-test='table-link'])"
    nodes = list(soup.select(f"{selector}, {bare}"))
    if soup.css.match(selector) or soup.css.match(bare):
        nodes.insert(0, soup)
    seen = {id(n) for n in nodes}
    return [node for node in nodes if not any(id(p) in seen for p in node.parents)]


def _springer_table_article(url: str) -> tuple[str, str]:
    page = urllib.parse.urlsplit(url)
    path = urllib.parse.unquote(page.path.rsplit("/tables/", 1)[0]).rstrip("/")
    host = page.netloc.lower()
    if host in {"nature.com", "www.nature.com"}:
        host = "www.nature.com"
        path = path.replace("/articles/10.1038/", "/articles/", 1)
    return host, path


def _table_links(node: Tag, source_url: str) -> list[tuple[Tag, str]]:
    article = _springer_table_article(source_url)
    controls = []
    primary, fallback = SPRINGER_TABLE_LINK_SELECTORS
    for link in node.select(primary) or node.select(fallback):
        href = str(link.get("href") or "").strip()
        url, _fragment = urllib.parse.urldefrag(urllib.parse.urljoin(source_url, href))
        if (
            urllib.parse.urlsplit(url).scheme in {"http", "https"}
            and _springer_table_article(url) == article
            and _springer_table_page_number(url)
        ):
            controls.append((link, url))
    return controls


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


def _table_title(
    node: Tag,
    label: str,
    source_url: str,
    *,
    resource: str = "primary",
) -> tuple[Inline, ...]:
    """Retain every scientific inline after the label, including citation links."""
    for selector in SPRINGER_TABLE_CAPTION_SELECTORS:
        candidate = node.select_one(selector)
        if not candidate:
            continue
        if resource == "primary":
            # A bold tag envelops the whole title in Nature's article template.
            content = read_heading(candidate, source_url=source_url)
        else:
            content = read_inline(
                candidate,
                source_ref(candidate, "table_title", resource),
                source_url=source_url,
            )
        if content and isinstance(content[0], Text):
            first = content[0]
            match = SPRINGER_TABLE_LABEL_PATTERN.match(first.value)
            if match and _numbered_label(match) == label:
                value = re.sub(r"^[.:]?\s*", "", first.value[match.end() :])
                head = (replace(first, value=value),) if value else ()
                content = head + content[1:]
        if content:
            return content
    return ()


def _read_viewer(
    client: SpringerClient,
    request: TableRequest,
    row: dict[str, Any],
    fetched: TableResponse,
    inputs: SourceInputs,
    resource_id: str,
    viewer_paths: set[str],
) -> str | None:
    """Attach a verified child source to its original table, regardless of retrieval outcome."""
    label, url = request.label, request.url
    if isinstance(fetched, ProviderFailure):
        propagate_paywall(fetched)
        return f"Springer inline table supplement for {label} could not be fetched ({fetched.code}: {fetched.message})."
    response, final_url = fetched
    direct_image = _springer_looks_like_image_response(response, final_url)
    sources = inputs.sources
    if resource_id not in sources.resources:
        controls = tuple(
            entry.source
            for entry in sources.ledgers["primary"].entries
            if entry.source.role == "table_page"
            and entry.source.node_path in viewer_paths
            and entry.target.split("#", 1)[0] == url
        )
        raw = response["body"]
        if direct_image:
            sources.add(
                Resource(
                    resource_id,
                    "image",
                    raw,
                    final_url,
                    parent=controls[0],
                    request_url=url,
                    aliases=controls[1:],
                )
            )
        else:
            html = decode_html(
                raw, content_type=_springer_response_content_type(response)
            )
            sources.add(
                Resource(
                    resource_id,
                    "html",
                    raw,
                    final_url,
                    parent=controls[0],
                    request_url=url,
                    aliases=controls[1:],
                ),
                root=BeautifulSoup(html, choose_parser()),
            )
            sources.attachment_entries(client.name, resource_id)
            _raise_for_springer_paywall(
                html, source_url=final_url, provider=client.name
            )
    allow_image = _springer_allows_extended_data_table_image_fallback(label, url)
    if direct_image:
        from ..extraction.image_payloads import image_dimensions_from_bytes

        if not image_dimensions_from_bytes(response["body"]):
            return f"Springer table page for {label} did not provide a valid image."
        expected = _springer_dom._springer_expected_table_number(label, url)
        if (
            not allow_image
            or (
                media_article(final_url)
                and media_article(final_url) != media_article(url)
            )
            or not _springer_dom._springer_table_image_url_has_expected_number(
                final_url, expected
            )
        ):
            return f"Springer image does not identify the requested {label}."
        row["origins"].append(
            asdict(
                ObjectOrigin(
                    SourceRef(resource_id, "/image[1]", "image"),
                    row["section"],
                    None,
                    "image",
                )
            )
        )
        row.update(
            _springer_table_image_asset(
                label=label, caption=row["title"], image_url=final_url, page_url=url
            ),
            table_body_status="no_structured_source",
        )
        return None

    if _springer_table_article(final_url) != _springer_table_article(
        url
    ) or _springer_table_page_number(final_url) != _springer_table_page_number(url):
        return f"Springer inline table supplement for {label} did not return the requested table page."

    viewer = deepcopy(sources.roots[resource_id])
    mark_paths(viewer)
    _springer_assets.mark_inline_formula_images(viewer, _springer_table_article(url)[1])
    viewer_title = _table_title(viewer, label, final_url, resource=resource_id)
    title = inline_text(
        viewer_title, sources.registry.resolve if sources.registry else None
    )
    if not row["rich_title"]:
        row["rich_title"] = viewer_title
        row["title"] = title
    elif viewer_title and normalize_text(title) != normalize_text(row["title"]):
        row["rich_caption"] = (
            Paragraph(replace(viewer_title[0].source, role="caption"), viewer_title),
        )
    footers = viewer.select(
        ".c-article-table-footer, .c-article-table__footer, .c-article-table-footnote, .c-article-table__footnote"
    )
    footer_ids = {id(node) for node in footers}
    row["notes"] = tuple(
        segment
        for footer in footers
        if not any(id(parent) in footer_ids for parent in footer.parents)
        for segment in read_blocks(
            footer, source_ref(footer, "table_note", resource_id), source_url=final_url
        )
    )
    container = viewer.select_one(".c-article-table-container") or viewer
    if container.find("table") is not None:
        read_table_fields(
            container, source_ref(container, "table", resource_id), final_url, row=row
        )
        if row["table_body_status"] == "missing":
            return f"Springer inline table supplement for {label} did not include table cells."
        return None
    if allow_image:
        bitmap = _springer_assets.extract_springer_table_image(
            viewer, final_url, label=label, table_url=url
        )
        if bitmap:
            image_url, image = bitmap
            row["origins"].append(
                asdict(
                    ObjectOrigin(
                        source_ref(image, "image", resource_id),
                        row["section"],
                        None,
                        "image",
                    )
                )
            )
            row.update(
                _springer_table_image_asset(
                    label=label,
                    caption=row["title"],
                    image_url=image_url,
                    page_url=url,
                ),
                table_body_status="no_structured_source",
            )
            return None
    return (
        f"Springer inline table supplement for {label} did not include a table element."
    )


@dataclass(frozen=True, slots=True)
class TableRequest:
    node: Tag
    label: str
    rich_title: tuple[Inline, ...]
    url: str
    requested: bool
    declaration: dict[str, Any]


TableResponse = tuple[Mapping[str, Any], str] | ProviderFailure


def discover_table_requests(
    html_text: str, source_url: str, asset_profile: AssetProfile
) -> tuple[BeautifulSoup, list[TableRequest]]:
    soup = editable_html(html_text)
    roots = html_springer_nature.structured_article_roots(soup, source_url)
    if roots is None:
        return soup, []
    article, _main = roots
    original = _springer_inline_table_nodes(article)
    ids = Counter(n["id"] for n in article.select("[id]")) if original else Counter()
    controls = {id(n): _table_links(n, source_url) for n in original}
    # Viewer pages identify one object only when the source has a single owner.
    pages = Counter(
        urllib.parse.urlsplit(links[0][1])._replace(query="").geturl()
        for links in controls.values()
        if links
    )
    mark_article_sources(article)
    scope = prepare_article_scope(article)
    content_roots = article_content_roots(article, scope)
    supplementary_sections, source_data_sections = article_asset_sections(content_roots)
    sources = current_sources.get()
    resolve = sources.registry.resolve if sources and sources.registry else None
    tables = []
    for node in (
        n for root in content_roots for n in _springer_inline_table_nodes(root)
    ):
        if node.find("table") is not None:
            continue
        label = _springer_table_label(node)
        rich_title = _table_title(node, label, source_url)
        supplementary = bool(_springer_extended_data_table_number(label)) or any(
            node is section or _springer_dom._springer_is_descendant_of(node, section)
            for section in [*supplementary_sections, *source_data_sections]
        )
        region = "supplementary" if supplementary else "body"
        links = controls[id(node)]
        url = links[0][1] if links else ""
        viewer = urllib.parse.urlsplit(url)._replace(query="").geturl()
        if ids[node.get("id")] == 1:
            anchor = "#" + node.css.escape(str(node["id"]))
        elif viewer and pages[viewer] == 1:
            anchor = viewer
        else:
            anchor = "primary:" + node["data-paper-fetch-path"]
        origins = [
            asdict(
                ObjectOrigin(
                    SourceRef("primary", target["data-paper-fetch-path"], role),
                    region,
                    None,
                    role,
                )
            )
            for target, role in [
                (node, "definition"),
                *((control, "viewer_entry") for control, _ in links),
            ]
        ]
        requested = not supplementary or asset_profile == "all"
        declaration = dict(
            kind="table",
            section=region,
            heading=_springer_table_label_heading(label),
            title=inline_text(rich_title, resolve),
            anchor_key=anchor,
            origins=origins,
            source_url=url or source_url,
            figure_page_url=url,
            table_body_status="no_structured_source",
            viewer_status="not_requested",
            reference_targets=[
                str(target["id"])
                for target in [
                    node,
                    *node.select(
                        "figure[id], figcaption[id], [data-test='table-caption'][id]"
                    ),
                ]
                if target.get("id")
            ],
        )
        declaration["source_anchor"] = source_anchor(declaration)
        tables.append(
            TableRequest(node, label, rich_title, url, requested, declaration)
        )
    return soup, tables


def acquire_table_responses(
    self: SpringerClient,
    tables: list[TableRequest],
    context: RuntimeContext,
    trace: list[TraceEvent] | None,
) -> dict[str, TableResponse]:
    urls = dict.fromkeys(t.url for t in tables if t.requested and t.url)
    table_urls = iter(urls)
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
        for table_url in urls:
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


def install_table(
    soup: BeautifulSoup, request: TableRequest, row: dict[str, Any]
) -> None:
    """Replace only the viewer title with an object reference in its source region."""
    node, label = request.node, request.label
    block = soup.new_tag("div")
    block["data-paper-fetch-table-key"] = row["anchor_key"]
    block["data-paper-fetch-path"] = node["data-paper-fetch-path"]
    if row["section"] == "supplementary":
        block["data-paper-fetch-supplementary"] = "1"
        if _springer_extended_data_table_number(label):
            block["data-paper-fetch-table-mention"] = "true"
            block["data-paper-fetch-source"] = node["data-paper-fetch-source"]
    # Independent notes and siblings keep the original reading order.
    caption = node.select_one(
        "[data-test='table-caption'], [data-paper-fetch-table-caption]"
    ) or node.select_one("figcaption")
    if caption:
        caption.replace_with(block)
    else:
        node.insert(0, block)
    for control in node.select("a[data-test='table-link']"):
        control.decompose()
    for wrapper in block.parents:
        if wrapper.name in {"figure", "figcaption"}:
            wrapper.name = "div"
        if wrapper is node:
            break


def apply_table_responses(
    self: SpringerClient,
    soup: BeautifulSoup,
    tables: list[TableRequest],
    responses: dict[str, TableResponse],
    *,
    inputs: SourceInputs,
) -> tuple[BeautifulSoup, list[str], list[dict[str, Any]]]:
    """Place references in the editable DOM. Table data stays in the object registry."""
    warnings: list[str] = []
    media: list[dict[str, Any]] = []
    names = {
        page["url"]: "subresources/" + page["name"]
        for page in inputs.parameters.get("tables", ())
        if page["status"] == "acquired"
    }
    # A prose link to the same page is a reference, not a second table control.
    viewer_paths = {
        origin["source"]["node_path"]
        for table in tables
        for origin in table.declaration["origins"]
        if origin["role"] == "viewer_entry"
    }
    for request in tables:
        label, table_url = request.label, request.url
        row = {**request.declaration, "rich_title": request.rich_title}
        # An older snapshot can already include this page even when the current
        # display scope excludes its binary. Still account for every retained source.
        if request.requested or table_url in names and table_url in responses:
            row.update(table_body_status="missing", viewer_status="failed")
            issue: str | None
            if not table_url:
                issue = f"Springer inline table supplement for {label} was skipped because no table page link was found."
            elif table_url not in responses:
                issue = f"Springer table response for {label} is unavailable in the source snapshot."
            else:
                issue = _read_viewer(
                    self,
                    request,
                    row,
                    responses[table_url],
                    inputs,
                    names.get(table_url, ""),
                    viewer_paths,
                )
            if issue:
                warnings.append(issue)
            else:
                row.update(
                    section=request.declaration["section"],
                    render_state="inline",
                    viewer_status="acquired",
                )
        inputs.sources.objects.append(row)
        # Transfer and source snapshot metadata must not carry document internals.
        media.append(
            {
                key: value
                for key, value in row.items()
                if key not in {"parts", "rich_title", "rich_caption", "notes"}
            }
        )
        install_table(soup, request, row)
    return soup, warnings, media


def _prepare_html_with_inline_tables(
    self: SpringerClient,
    html_text: str,
    source_url: str,
    *,
    context: RuntimeContext,
    asset_profile: AssetProfile = "all",
    trace: list[TraceEvent] | None = None,
    inputs: SourceInputs,
    supplementary_only: bool = False,
) -> tuple[BeautifulSoup, list[str], list[dict[str, Any]]]:
    soup, tables = discover_table_requests(html_text, source_url, asset_profile)
    if supplementary_only:
        tables = [t for t in tables if t.declaration["section"] == "supplementary"]
    responses = acquire_table_responses(self, tables, context, trace)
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
    pages.extend(
        dict(url=t.url, status="excluded_by_profile")
        for t in tables
        if not t.requested and t.url
    )
    inputs.parameters["tables"] = pages
    return apply_table_responses(self, soup, tables, responses, inputs=inputs)
