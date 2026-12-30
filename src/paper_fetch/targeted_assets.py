"""Article-local image discovery and selective acquisition, independent of body reads."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import tempfile
import threading
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from .acquisition import is_pdf_article
from .artifacts import ArtifactStore
from .config import resolve_asset_download_concurrency
from .extraction.html import decode_html
from .extraction.html.assets import (
    FIGURE_KIND,
    AssetDownloadOptions,
    download_assets,
    extract_scoped_html_assets,
)
from .extraction.html.shared import ordered_image_scope
from .http import RequestFailure
from .providers.base import ProviderContent, ProviderFailure, RawFulltextPayload
from .reason_codes import AUTH_REQUIRED
from .runtime import RuntimeContext
from .utils import normalize_text

URL_FIELDS = (
    "url",
    "original_url",
    "download_url",
    "full_size_url",
    "preview_url",
    "source_url",
)
IMAGE_KINDS = {
    "figure",
    "formula",
    "table",
    "pdf_extracted_image",
    "figure_panel",
    "table_graphic",
    "box",
    "decoration",
}


def asset_urls(asset: Mapping[str, Any]) -> set[str]:
    return {str(asset[key]) for key in URL_FIELDS if asset.get(key)}


def image_index(
    assets: Sequence[Mapping[str, Any]],
    *,
    article_identity: str = "",
    pdf: bool = False,
    provider: str = "",
) -> list[dict[str, Any]]:
    """Index source objects and attach uniquely identifiable model/file records."""
    from .models.objects import identity as make_id
    from .models.objects import source_kind

    result: list[dict[str, Any]] = []
    keyed: dict[tuple[str, str], int] = {}
    by_url: dict[tuple[str, str], set[int]] = defaultdict(set)
    for raw in assets:
        asset = dict(raw)
        if not asset.get("url") and asset.get("link"):
            asset["url"] = asset["link"]
        kind = str(asset.get("kind") or asset.get("asset_type") or "").lower()
        urls = {str(asset["url"])} if pdf and asset.get("url") else asset_urls(asset)
        if kind not in IMAGE_KINDS or (
            kind != "table"
            and not asset.get("no_binary_required")
            and not urls
            and not asset.get("path")
        ):
            continue
        asset["kind"] = kind
        if kind == "table" and not urls and not asset.get("path"):
            asset["no_binary_required"] = True
        anchor = (
            (str(asset.get("export_order") or asset.get("url")))
            if pdf
            else asset.get("anchor_key")
            or asset.get("key")
            or asset.get("dom_id")
            or asset.get("source_anchor")
        )
        index = keyed.get((kind, anchor)) if anchor else None
        if not anchor and ("render_state" in asset or asset.get("path")):
            candidates = [by_url[kind, url] for url in urls if (kind, url) in by_url]
            if candidates:
                matches = set.intersection(*candidates)
                if len(matches) != 1:
                    continue
                index = matches.pop()
        if index is None:
            index = len(result)
            source_anchor = anchor or asset.get("source_anchor") or f"source-{index}"
            asset["source_anchor"] = source_anchor
            asset["asset_id"] = asset["object_id"] = make_id(
                article_identity, provider, source_kind(asset), source_anchor
            )
            result.append(asset)
        else:
            existing = result[index]
            existing.update(
                {
                    key: value
                    for key, value in asset.items()
                    if value
                    and not existing.get(key)
                    and not (key == "heading" and existing.get(key, "") is None)
                }
            )
        if anchor:
            keyed[kind, anchor] = index
        for url in urls:
            by_url[kind, url].add(index)
    parents = {a["source_anchor"]: a for a in result}
    ordered_result = []
    for asset in result:
        if parent := asset.get("parent_anchor"):
            if parent not in parents and asset.get("parent_role") in {
                "panel",
                "table_cell",
            }:
                parent_kind = "figure" if asset["parent_role"] == "panel" else "table"
                oid = make_id(article_identity, provider, parent_kind, parent)
                parents[parent] = dict(
                    anchor_key=parent,
                    source_anchor=parent,
                    asset_id=oid,
                    object_id=oid,
                    kind=parent_kind,
                    heading=asset.get("heading"),
                    section=asset.get("section"),
                    no_binary_required=True,
                )
                ordered_result.append(parents[parent])
            if parent in parents:
                asset["parent_object_id"] = parents[parent]["asset_id"]
        ordered_result.append(asset)
    return ordered_result


@dataclass
class AssetContext:
    doi: str | None
    provider: str
    source_url: str
    assets: list[dict[str, Any]] = field(default_factory=list)
    discovery_complete: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)
    # A serializable seed only: no browser/page/client or credentials in public views.
    browser_context_seed: dict[str, Any] = field(default_factory=dict, repr=False)
    route_kind: str = "html"
    lock: Any = field(default_factory=threading.RLock, repr=False)
    source_manifest_path: str | None = None
    object_index_sha256: str | None = None
    source_identity: dict[str, Any] | None = None
    archive_root: Path | None = None
    archive_files: dict[str, tuple[int | None, str]] = field(
        default_factory=dict, repr=False
    )
    cleanup_temporary: bool = True
    _temporary: Path | None = field(default=None, repr=False)

    def fork(self):
        return AssetContext(
            doi=self.doi,
            provider=self.provider,
            source_url=self.source_url,
            assets=copy.deepcopy(self.assets),
            discovery_complete=self.discovery_complete,
            metadata=copy.deepcopy(self.metadata),
            browser_context_seed=copy.deepcopy(self.browser_context_seed),
            route_kind=self.route_kind,
            source_manifest_path=self.source_manifest_path,
            object_index_sha256=self.object_index_sha256,
            source_identity=self.source_identity,
            archive_root=self.archive_root,
            archive_files=self.archive_files,
        )

    def __deepcopy__(self, memo):
        return self.fork()

    def temporary_dir(self) -> Path:
        if self._temporary is None:
            self._temporary = Path(tempfile.mkdtemp(prefix="paper-fetch-images-"))
        return self._temporary

    def close(self) -> None:
        with self.lock:
            if self._temporary is not None and self.cleanup_temporary:
                shutil.rmtree(self._temporary, ignore_errors=True)
                self._temporary = None
            self.browser_context_seed.clear()

    def __del__(self):
        self.close()


def _representation(content: ProviderContent) -> str | None:
    if content.route_kind == "pdf_fallback" or "pdf" in content.content_type:
        return "pdf"
    if "html" in content.content_type or content.route_kind == "html":
        return "html"
    if "xml" in content.content_type or content.route_kind == "xml":
        return "xml"
    return None


def discover_content_images(
    content: ProviderContent,
    *,
    provider: str,
    article_identity: str = "",
    client: Any = None,
    context: RuntimeContext | None = None,
) -> list[dict[str, Any]]:
    assets = list(content.extracted_assets)
    representation = _representation(content)
    if representation == "xml" and not assets:
        assets = _xml_image_assets(content.body, content.source_url, provider, context)
    elif representation == "html" and not assets:
        html = decode_html(content.body, content_type=content.content_type)
        if provider == "springer":
            from .providers._springer_assets import extract_html_assets

            assets = extract_html_assets(html, content.source_url, asset_profile="body")
        elif provider == "elsevier":
            from .providers._elsevier_html import extract_assets

            assets = extract_assets(html, content.source_url, asset_profile="body")
        elif context is not None and hasattr(
            client, "_download_browser_backed_related_assets"
        ):
            from .providers.browser_workflow.assets import (
                _cached_browser_workflow_assets,
            )

            inventory = client.inventory_for_profile(
                content.diagnostics.get("extraction"), "body"
            )
            assets = (
                inventory
                if inventory is not None
                else _cached_browser_workflow_assets(
                    client,
                    html,
                    content.source_url,
                    asset_profile="body",
                    context=context,
                )
            )
        else:
            assets = extract_scoped_html_assets(
                ordered_image_scope(html),
                content.source_url,
                asset_profile="body",
                noise_profile=provider,
            )
    if provider == "springer" and representation == "html":
        extraction = content.diagnostics.get("extraction") or {}
        for table in extraction.get("inline_table_assets", ()):
            if not table.get("no_binary_required"):
                continue
            pos = len(assets)
            if "before_image" in table:
                pos = next(
                    (
                        i
                        for i, asset in enumerate(assets)
                        if asset.get("section") == "supplementary"
                        or int(asset.get("source_order", -1)) >= table["before_image"]
                    ),
                    pos,
                )
            assets.insert(pos, table)
    if representation == "html" and (
        b"<table" in content.body
        or b"c-article-box__container" in content.body
        or (provider == "pnas" and b"boxed-text" in content.body)
    ):
        from bs4 import BeautifulSoup

        from .extraction.html.parsing import choose_parser
        from .extraction.html.structural_objects import add_structural_objects

        soup = BeautifulSoup(
            decode_html(content.body, content_type=content.content_type),
            choose_parser(),
        )
        if provider == "pnas":
            from .providers._pnas_html import register_structural_objects

            register_structural_objects(soup, assets)
        add_structural_objects(assets, soup, content.source_url)
    indexed = image_index(
        assets,
        article_identity=article_identity or content.source_url,
        pdf=_representation(content) == "pdf",
        provider=provider,
    )
    if provider in {"science", "pnas"}:
        extraction = content.diagnostics.get("extraction") or {}
        captions = extraction.get("rendered_figure_captions") or []
        by_anchor = {}
        by_dom_id = defaultdict(list)
        by_url = defaultdict(list)
        for asset in indexed:
            if asset["kind"] == "figure":
                if asset.get("anchor_key"):
                    by_anchor[asset["anchor_key"]] = asset
                if asset.get("dom_id"):
                    by_dom_id[asset["dom_id"]].append(asset)
                for url in asset_urls(asset):
                    by_url[url].append(asset)
        for caption in captions:
            matches = by_dom_id.get(caption["dom_id"], [])
            if caption.get("anchor_key") in by_anchor:
                matches = [by_anchor[caption["anchor_key"]]]
            elif not caption["dom_id"] and caption["url"]:
                matches = by_url.get(urljoin(content.source_url, caption["url"]), [])
            if len(matches) == 1:
                for key in ("caption", "heading", "title"):
                    if key in caption:
                        matches[0][key] = caption[key]
    return indexed


def _xml_image_assets(
    body: bytes, source_url: str, provider: str, context: RuntimeContext | None
) -> list[dict[str, Any]]:
    from .extraction.xml_formulas import xml_formula_image_source
    from .providers._article_markdown_common import iter_children, render_inline_text
    from .providers._article_markdown_jats_blocks import (
        _figure_entries,
        _graphic_nodes,
        _object_text_nodes,
    )
    from .xml_security import parse_xml

    if provider == "elsevier":
        from .providers._elsevier_assets import (
            elsevier_asset_result_kind,
            extract_elsevier_asset_references,
        )

        return [
            {
                **item,
                "kind": item.get("kind")
                or elsevier_asset_result_kind(item.get("asset_type")),
                "url": item.get("source_url"),
                "heading": item.get("source_ref") or "Image",
            }
            for item in extract_elsevier_asset_references(
                body, source_url=source_url, context=context
            )
        ]

    root = parse_xml(body, source="image index", allow_external_doctype=True)

    if provider == "copernicus":
        from .providers._article_markdown_copernicus import _group_copernicus_renditions

        _group_copernicus_renditions(root)

    def local_name(node):
        return node.tag.rsplit("}", 1)[-1] if isinstance(node.tag, str) else ""

    assets = []
    parents = {child: parent for parent in root.iter() for child in parent}

    def image_fields(node):
        fields = {"kind": "figure", "section": "body"}
        while (node := parents.get(node)) is not None:
            name = local_name(node)
            if name in {"disp-formula", "inline-formula"}:
                fields.update(
                    kind="formula", formula_source=xml_formula_image_source(node)
                )
            if name in {"table-wrap", "table"} and fields["kind"] != "formula":
                fields["kind"] = "table"
            if name in {"supplementary-material", "inline-supplementary-material"} or (
                name == "sec" and node.get("sec-type") == "supplementary-material"
            ):
                fields["section"] = "supplementary"
        return fields

    figure_number = 0
    represented = set()
    panels = {}
    for ordinal, node in enumerate(root.iter()):
        name = local_name(node)
        if name == "table-wrap" and any(
            local_name(child) == "table" for child in node.iter()
        ):
            label = next(iter(iter_children(node, "label")), None)
            caption = next(iter(iter_children(node, "caption")), None)
            assets.append(
                dict(
                    kind="table",
                    anchor_key=node.get("id")
                    or next(
                        child.get("id")
                        for child in node.iter()
                        if local_name(child) == "table"
                    )
                    or f"jats:table:{ordinal}",
                    heading=render_inline_text(label) if label is not None else "",
                    caption=render_inline_text(caption) if caption is not None else "",
                    no_binary_required=True,
                    section="body",
                )
            )
        if name == "fig":
            figure_number += 1
            entries = _figure_entries(
                node, source_url, fallback_key=f"jats:fig:{figure_number}"
            )
            next(iter(entries.values()))["caption"] = normalize_text(
                "\n\n".join(
                    render_inline_text(part, source_url=source_url)
                    for caption in iter_children(node, "caption")
                    for part in _object_text_nodes(caption)
                )
            )
            for representation, entry in entries.items():
                if representation is not None:
                    entry.update(image_fields(node))
                    panels[representation] = entry
                    represented.update(_graphic_nodes(representation))
        elif node in panels:
            assets.append(panels[node])
        elif node not in represented and name in {"graphic", "inline-graphic"}:
            href = node.get("{http://www.w3.org/1999/xlink}href") or node.get("href")
            if not href:
                continue
            assets.append(
                {
                    **image_fields(node),
                    "heading": node.get("id") or name,
                    "anchor_key": node.get("id") or f"jats:{name}:{ordinal}",
                    "url": urljoin(source_url, href),
                }
            )
    if provider == "plos":
        from .providers.plos import _normalize_plos_asset_links
        from .publisher_identity import normalize_doi

        doi = next(
            (
                normalize_doi("".join(node.itertext()))
                for node in root.iter()
                if local_name(node) == "article-id" and node.get("pub-id-type") == "doi"
            ),
            "",
        )
        if doi:
            _normalize_plos_asset_links(assets, doi)
    return assets


def capture_asset_context(
    article: Any,
    content: ProviderContent | None,
    *,
    provider: str,
    client: Any,
    context: RuntimeContext,
    asset_failures: Sequence[Mapping[str, Any]] = (),
) -> None:
    if content is None or _representation(content) is None:
        return
    from .extraction.html.signals import HtmlExtractionFailure
    from .xml_security import XmlParseFailure

    complete = True
    try:
        assets = discover_content_images(
            content,
            provider=provider,
            article_identity=article.doi,
            client=client,
            context=context,
        )
    except (HtmlExtractionFailure, XmlParseFailure):
        assets = image_index(
            content.extracted_assets,
            article_identity=article.doi or content.source_url,
            pdf=_representation(content) == "pdf",
            provider=provider,
        )
        complete = False
    assets = image_index(
        [*assets, *(asdict(asset) for asset in article.assets)],
        article_identity=article.doi or content.source_url,
        pdf=_representation(content) == "pdf",
        provider=provider,
    )
    reuse = context.get_session_cache(("image-reuse",), copy_value=False)
    for image in assets:
        if reuse is not None and image.get("path") in reuse.reused:
            image["reused_from"] = reuse.reused[image["path"]]
        failures = [
            failure
            for failure in asset_failures or article.quality.asset_failures
            if failure.get("kind") == image["kind"]
            and (
                failure["anchor_key"] == image.get("anchor_key")
                if failure.get("anchor_key")
                else asset_urls(failure) & asset_urls(image)
            )
        ]
        if failures:
            image["failures"] = failures
    state = AssetContext(
        doi=article.doi,
        provider=provider,
        source_url=content.source_url,
        assets=assets,
        discovery_complete=complete,
        metadata=asdict(article.metadata),
        browser_context_seed=dict(content.browser_context_seed),
        route_kind=_representation(content) or "html",
    )
    article.__dict__["_asset_context"] = state
    article.diagnostics["image_source_url"] = state.source_url
    article.diagnostics["image_provider"] = provider
    article.diagnostics["object_index"] = state.assets
    article.diagnostics["image_discovery_complete"] = state.discovery_complete


def context_from_envelope(envelope: Any) -> AssetContext:
    state = getattr(envelope, "_asset_context", None)
    if state is not None:
        return state
    from .provider_catalog import provider_for_source

    metadata = envelope.article.metadata if envelope.article else envelope.metadata
    details = asdict(metadata) if metadata else {}
    pdf = is_pdf_article(envelope.article or envelope)
    assets = image_index(
        [
            *envelope.diagnostics.get("object_index", []),
            *(
                [asdict(asset) for asset in envelope.article.assets]
                if envelope.article
                else []
            ),
        ],
        article_identity=envelope.doi
        or envelope.diagnostics.get("image_source_url", ""),
        pdf=pdf,
        provider=envelope.diagnostics.get("image_provider")
        or provider_for_source(envelope.source)
        or envelope.source,
    )
    return AssetContext(
        doi=envelope.doi,
        provider=envelope.diagnostics.get("image_provider")
        or provider_for_source(envelope.source)
        or envelope.source,
        source_url=envelope.diagnostics.get("image_source_url")
        or (assets[0].get("source_url") if pdf and assets else None)
        or details.get("landing_page_url")
        or "",
        metadata=details,
        route_kind="pdf" if pdf else "html",
        assets=assets,
        discovery_complete=bool(
            envelope.diagnostics.get("image_discovery_complete")
            or (pdf and envelope.article and envelope.article.assets)
        ),
    )


def _load_source(state: AssetContext, runtime: RuntimeContext) -> None:
    """Read a source page/index only; never call fetch_paper or a PDF converter."""
    from .auth import require_ams_auth
    from .extraction.html.landing import fetch_landing_html
    from .publisher_identity import validate_extracted_identity
    from .quality.access_boundary import raise_for_paywall

    if not state.source_url:
        raise ProviderFailure(
            "asset_index_unavailable", "No recoverable article source URL is available."
        )
    require_ams_auth(runtime.env or {}, provider=state.provider)
    client: Any = runtime.get_clients().get(state.provider)
    from .config import build_publisher_user_agent

    assert runtime.transport is not None
    if state.provider == "ams":
        from urllib.parse import urlsplit

        from .extraction.html._metadata import parse_html_metadata
        from .provider_catalog import provider_domain_matches
        from .providers.browser_runtime.types import BrowserRuntimeFailure

        candidates = []
        for url in client.html_candidates(state.doi, state.metadata):
            parsed = urlsplit(url)
            if parsed.scheme in {"https", "http"} and provider_domain_matches(
                "ams", parsed.hostname or ""
            ):
                candidates.append(parsed._replace(scheme="https").geturl())
            elif parsed.scheme == "https" and parsed.hostname == "doi.org":
                candidates.append(url)
        if not candidates:
            raise ProviderFailure(
                "asset_index_unavailable", "No HTTPS AMS article candidate."
            )
        config = client.deps.load_runtime_config(
            client.env, provider="ams", doi=state.doi
        )
        try:
            client.deps.ensure_runtime_ready(config)
            fetched = client.deps.fetch_html_with_browser(
                candidates,
                publisher="ams",
                config=config,
                browser_context_seed=state.browser_context_seed,
                runtime_context=runtime,
            )
        except BrowserRuntimeFailure as exc:
            raise ProviderFailure(exc.kind, exc.message) from exc
        html, source_url = fetched.html, fetched.final_url
        if fetched.response_status and fetched.response_status >= 400:
            raise ProviderFailure(
                "asset_index_unavailable",
                f"Source page returned HTTP {fetched.response_status}.",
            )
        parsed = urlsplit(source_url)
        if parsed.scheme != "https" or not provider_domain_matches(
            "ams", parsed.hostname or ""
        ):
            raise ProviderFailure(
                "asset_index_unavailable", "Expected an official HTTPS AMS page."
            )
        observed_metadata = parse_html_metadata(html, source_url)
        state.browser_context_seed = dict(fetched.browser_context_seed or {})
        content_type = "text/html"
    else:
        landing = fetch_landing_html(
            state.source_url,
            transport=runtime.transport,
            max_redirects=5,
            headers={"User-Agent": build_publisher_user_agent(runtime.env or {})},
        )
        html, source_url = landing.html_text, landing.final_url
        observed_metadata = landing.metadata
        if landing.status_code in {401, 403} or "challenge" in html[:10000].lower():
            from .providers.browser_runtime.api import (
                fetch_html_with_browser,
                load_runtime_config,
            )

            config = load_runtime_config(
                runtime.env or {}, provider=state.provider, doi=state.doi or ""
            )
            fetched = fetch_html_with_browser(
                [state.source_url],
                publisher=state.provider,
                config=config,
                browser_context_seed=state.browser_context_seed,
                runtime_context=runtime,
            )
            html, source_url = fetched.html, fetched.final_url
            from .extraction.html._metadata import parse_html_metadata

            observed_metadata = parse_html_metadata(html, source_url)
            state.browser_context_seed = dict(fetched.browser_context_seed)
        elif landing.status_code >= 400:
            raise ProviderFailure(
                "asset_index_unavailable",
                f"Source page returned HTTP {landing.status_code}.",
            )
        content_type = str(landing.headers.get("content-type") or "text/html")
    raise_for_paywall(
        html,
        metadata={**state.metadata, "doi": state.doi},
        source_url=source_url,
        provider=state.provider,
        context=runtime,
    )
    identity = validate_extracted_identity(
        {**state.metadata, "doi": state.doi},
        {
            "response_doi": observed_metadata.get("doi"),
            "response_title": observed_metadata.get("title"),
        },
    )
    if identity.mismatch or (state.provider == "ams" and identity.status != "match"):
        raise ProviderFailure(
            "identity_mismatch", identity.reason or "Source identity mismatch."
        )
    if html.lstrip().startswith("%PDF"):
        raise ProviderFailure(
            "asset_index_unavailable", "PDF images must be read with the host reader."
        )
    route_kind = (
        "xml" if "xml" in content_type and "html" not in content_type else "html"
    )
    content = ProviderContent(
        route_kind=route_kind,
        source_url=source_url,
        content_type=content_type,
        body=html.encode(),
        browser_context_seed=state.browser_context_seed,
    )
    state.route_kind = route_kind
    state.assets = image_index(
        [
            *state.assets,
            *discover_content_images(
                content,
                provider=state.provider,
                article_identity=state.doi or source_url,
                client=client,
                context=runtime,
            ),
        ],
        article_identity=state.doi or source_url,
        provider=state.provider,
    )
    state.source_url = source_url
    state.discovery_complete = True


def context_from_query(query: str, runtime: RuntimeContext) -> AssetContext:
    from .service import resolve_paper

    resolved = resolve_paper(query, context=runtime)
    state = AssetContext(
        doi=resolved.doi,
        provider=resolved.provider_hint or "",
        source_url=resolved.landing_url
        or (f"https://doi.org/{resolved.doi}" if resolved.doi else ""),
        metadata={"title": resolved.title},
    )
    if state.provider == "ams":
        from .workflow.metadata import fetch_metadata_for_resolved_query
        from .workflow.types import FetchStrategy

        metadata, _, _ = fetch_metadata_for_resolved_query(
            resolved,
            strategy=FetchStrategy(),
            context=runtime,
        )
        state.metadata.update(metadata)
    _load_source(state, runtime)
    return state


def _download_selected(
    state: AssetContext,
    selected: list[dict[str, Any]],
    output: Path,
    runtime: RuntimeContext,
) -> dict[str, Any]:
    from .auth import require_ams_auth

    require_ams_auth(runtime.env or {}, provider=state.provider)
    client: Any = runtime.get_clients().get(state.provider)
    content = ProviderContent(
        route_kind=state.route_kind,
        source_url=state.source_url,
        content_type="application/xml" if state.route_kind == "xml" else "text/html",
        body=b"",
        extracted_assets=selected,
        browser_context_seed=state.browser_context_seed,
    )
    if (
        state.route_kind == "html"
        and client is not None
        and hasattr(client, "_download_browser_backed_related_assets")
    ):
        return client._download_browser_backed_related_assets(
            state.doi or "",
            state.metadata,
            RawFulltextPayload(provider=state.provider, content=content),
            output,
            asset_profile="body",
            context=runtime,
            assets=selected,
        )
    if (
        state.provider
        in {
            "springer",
            "plos",
            "copernicus",
            "arxiv",
            "frontiers",
            "oxfordacademic",
            "ieee",
        }
        and client is not None
    ):
        return client.download_related_assets(
            state.doi or "",
            state.metadata,
            RawFulltextPayload(provider=state.provider, content=content),
            output,
            asset_profile="all"
            if any(a.get("section") in {"appendix", "supplementary"} for a in selected)
            else "body",
            context=runtime,
            **({"discover_originals": False} if state.provider == "frontiers" else {}),
        )

    if (
        state.provider == "elsevier"
        and client is not None
        and state.route_kind == "xml"
    ):
        from .providers._elsevier_assets import download_elsevier_related_assets

        return download_elsevier_related_assets(
            client.transport,
            doi=state.doi or "",
            xml_body=b"",
            output_dir=output,
            headers=client._base_headers("*/*"),
            context=runtime,
            selected_references=[
                {
                    **item,
                    "asset_type": item.get("asset_type")
                    or ("table_asset" if item["kind"] == "table" else "image"),
                    "source_url": item.get("download_url")
                    or item.get("url")
                    or item.get("source_url"),
                }
                for item in selected
            ],
        )

    assert runtime.transport is not None
    return download_assets(
        FIGURE_KIND,
        runtime.transport,
        article_id=state.doi or state.source_url,
        assets=selected,
        output_dir=output,
        user_agent=getattr(client, "user_agent", "paper-fetch"),
        asset_profile="body",
        options=AssetDownloadOptions(
            browser_context_seed=state.browser_context_seed,
            asset_download_concurrency=resolve_asset_download_concurrency(runtime.env),
            provider_name=state.provider or None,
            runtime_context=runtime,
            fetch_policy="direct_then_browser",
        ),
    )


def _select_assets(
    state: AssetContext,
    asset_ids: list[str] | None,
    urls: list[str] | None,
    kind: str | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    lookup = defaultdict(list)
    field = "kind" if kind is not None else "asset_id"
    for asset in state.assets:
        keys = asset_urls(asset) if urls is not None else (asset[field],)
        for key in keys:
            lookup[key].append(asset)
    selected = {}
    missing: list[dict[str, Any]] = []
    selectors = [kind] if kind is not None else asset_ids or urls or []
    for selector in dict.fromkeys(selectors):
        match = lookup.get(selector)
        if match is None:
            missing.append(
                {"selector": selector, "status": "failed", "reason": "asset_not_found"}
            )
        else:
            for asset in match:
                children = [
                    a
                    for a in state.assets
                    if a.get("parent_object_id") == asset["asset_id"]
                    and a.get("parent_role") in {"panel", "table_cell", "table_note"}
                    and a["kind"] != "formula"
                ]
                for child in children or [asset]:
                    selected[child["asset_id"]] = child
    if urls is not None:
        return [
            asset for asset in state.assets if asset["asset_id"] in selected
        ], missing
    return list(selected.values()), missing


def _local_file(asset: Mapping[str, Any]) -> Path | None:
    path = Path(asset["path"]).expanduser() if asset.get("path") else None
    return path if path is not None and path.is_file() else None


def _selected_local_files(state: AssetContext, selected):
    from .extraction.html.assets.identity import concrete_image_file

    shared: dict[tuple[str, str] | None, Path] = {}
    for asset in state.assets:
        if asset.get("binding_status") in {"rejected", "ambiguous"} or asset.get(
            "suspected_reasons"
        ):
            continue
        if (key := concrete_image_file(asset, provider=state.provider)) and (
            local := _local_file(asset)
        ):
            shared[key] = local
    return {
        asset["asset_id"]: _local_file(asset)
        or shared.get(concrete_image_file(asset, provider=state.provider))
        for asset in selected
    }


def _download_missing(
    state: AssetContext, pending: list[dict[str, Any]], runtime: RuntimeContext
) -> dict[str, dict[str, Any]]:
    from .providers.browser_runtime.types import BrowserRuntimeFailure

    by_id = {asset["asset_id"]: asset for asset in pending}
    by_url = defaultdict(set)
    for asset in state.assets:
        for url in asset_urls(asset):
            by_url[url].add(asset["asset_id"])

    def matched_id(record: Mapping[str, Any]) -> str | None:
        if record.get("asset_id"):
            return record["asset_id"] if record["asset_id"] in by_id else None
        if anchor := record.get("anchor_key"):
            return next(
                (
                    key
                    for key, asset in by_id.items()
                    if asset.get("anchor_key") == anchor
                    and asset["kind"] == record.get("kind")
                ),
                None,
            )
        matches = {
            key
            for url in asset_urls(record)
            if len(by_url[url]) == 1
            for key in by_url[url]
        }
        if len(matches) == 1:
            key = next(iter(matches))
            if key in by_id:
                return key
        return None

    failures = {
        key: {
            **a,
            "status": "failed",
            "reason": "asset_download_failed",
            "failures": [],
        }
        for key, a in by_id.items()
    }
    try:
        downloaded = _download_selected(state, pending, state.temporary_dir(), runtime)
    except (ProviderFailure, RequestFailure, BrowserRuntimeFailure, OSError) as error:
        if isinstance(error, ProviderFailure) and error.code == AUTH_REQUIRED:
            raise
        for failure in failures.values():
            failure["reason"] = (
                error.kind
                if isinstance(error, BrowserRuntimeFailure)
                else getattr(error, "code", "asset_download_failed")
            )
        return failures
    for failure in downloaded.get("asset_failures") or []:
        if key := matched_id(failure):
            failures[key]["failures"].append(failure)
            if failure.get("reason") in {
                "no_download_candidate",
                "asset_pixel_limit_exceeded",
                "asset_bytes_per_asset_exceeded",
                "asset_file_limit_exceeded",
                "asset_bytes_total_exceeded",
            }:
                failures[key]["reason"] = failure["reason"]
                if failure.get("candidate_reason"):
                    failures[key]["candidate_reason"] = failure["candidate_reason"]
    from .extraction.html.assets.media import image_binding, image_tier

    for record in downloaded.get("assets") or []:
        if (key := matched_id(record)) and _local_file(record) is not None:
            source = by_id[key]
            if source["kind"] in {"figure", "figure_panel", "table", "table_graphic"}:
                transfer = dict(
                    source,
                    binding_status=record.get("binding_status"),
                    download_url=record.get("download_url"),
                    source_url=record.get("source_url"),
                )
                if (
                    record.get("anchor_key")
                    and source.get("anchor_key")
                    and record["anchor_key"] != source["anchor_key"]
                    or record.get("suspected_reasons")
                    or image_binding(transfer, state.doi or "") != "verified"
                ):
                    failures[key]["reason"] = "object_binding_unverified"
                    continue
                requested = transfer["download_url"] or transfer["source_url"]
                record = dict(
                    record,
                    binding_status="verified",
                    download_tier=image_tier(
                        transfer, requested, transfer["source_url"] or requested
                    ),
                )
            by_id[key].update(
                {
                    k: v
                    for k, v in record.items()
                    if k
                    not in {
                        "asset_id",
                        "object_id",
                        "kind",
                        "url",
                        "preview_url",
                        "body_positions",
                        "caption",
                        "title",
                        "parent_anchor",
                        "source_order",
                        "heading",
                        "source_anchor",
                        "anchor_key",
                        "parent_role",
                        "parent_object_id",
                        "section",
                    }
                }
            )
            failures.pop(key, None)
    return failures


def _deliver_image(
    asset: Mapping[str, Any],
    local: Path,
    source_page: str,
    store: ArtifactStore | None,
    overwrite: bool,
    state: AssetContext | None = None,
) -> dict[str, Any]:
    path = local.absolute()
    verified = None
    if state is not None and state.archive_root:
        from .delivery._scoped_fs import read_scoped_file

        proof = state.archive_files.get(str(path))
        opened = proof and read_scoped_file(
            state.archive_root,
            str(path),
            expected_size=proof[0],
            expected_sha256=proof[1],
        )
        if opened is None:
            return {
                "asset_id": asset["asset_id"],
                "status": "failed",
                "reason": "asset_verification_failed",
            }
        path, verified = opened
    if store is not None:
        assert store.download_dir is not None
        destination = store.download_dir / f"{asset['asset_id']}{path.suffix}"
        if destination != path:
            try:
                store.write_bytes_file(
                    destination,
                    verified if verified is not None else path.read_bytes(),
                    overwrite=overwrite,
                )
            except OSError as exc:
                return {
                    "asset_id": asset["asset_id"],
                    "status": "failed",
                    **(
                        {"body_positions": asset["body_positions"]}
                        if "body_positions" in asset
                        else {}
                    ),
                    "reason": "output_exists"
                    if isinstance(exc, FileExistsError)
                    else "output_write_failed",
                    "path": str(destination),
                }
        path = destination
    if verified is not None:
        digest = hashlib.sha256(verified).hexdigest()
        size = len(verified)
    else:
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            size = os.fstat(stream.fileno()).st_size
    return {
        **asset,
        "path": str(path),
        "status": "ok",
        "source_page": source_page,
        "size": size,
        "sha256": digest,
    }


def fetch_selected_assets(
    state: AssetContext,
    *,
    asset_ids: list[str] | None = None,
    urls: list[str] | None = None,
    kind: str | None = None,
    output_dir: str | None = None,
    overwrite: bool = False,
    runtime: RuntimeContext | None = None,
    before_network: Callable[[], None] | None = None,
) -> dict[str, Any]:
    if (
        sum(value is not None for value in (asset_ids, urls, kind)) != 1
        or (kind is not None and kind not in IMAGE_KINDS)
        or asset_ids == []
        or urls == []
    ):
        raise ValueError(
            "Choose exactly one nonempty selector: asset_ids, urls, or kind (formula, figure, table)."
        )
    owns_runtime = runtime is None
    runtime = runtime or RuntimeContext(artifact_mode="none")
    try:
        with state.lock:
            selected, missing = _select_assets(state, asset_ids, urls, kind)
            output = (
                Path(output_dir).expanduser().resolve()
                if output_dir
                else state.temporary_dir()
            )
            output.mkdir(parents=True, exist_ok=True)
            store = ArtifactStore.from_download_dir(output) if output_dir else None
            by_id = {}
            pending = []
            local_files = _selected_local_files(state, selected)
            for asset in selected:
                local = local_files[asset["asset_id"]]
                if asset.get("no_binary_required"):
                    by_id[asset["asset_id"]] = dict(asset, status="no_binary_required")
                elif (
                    asset.get("binding_status") == "rejected"
                    or asset.get("suspected_reasons")
                    or (local and asset.get("binding_status") == "ambiguous")
                ):
                    by_id[asset["asset_id"]] = dict(
                        asset, status="failed", reason="object_binding_unverified"
                    )
                elif local is None:
                    pending.append(asset)
                else:
                    by_id[asset["asset_id"]] = _deliver_image(
                        asset, local, state.source_url, store, overwrite, state
                    )
            if pending:
                if before_network is not None:
                    before_network()
                failures = _download_missing(state, pending, runtime)
                for asset in pending:
                    key = asset["asset_id"]
                    by_id[key] = failures.get(key) or _deliver_image(
                        asset, Path(asset["path"]), state.source_url, store, overwrite
                    )
            results = [*missing, *(by_id[asset["asset_id"]] for asset in selected)]
            for item in results:
                if "asset_id" in item:
                    item["object_id"] = item["asset_id"]
            successes = sum(
                result["status"] in {"ok", "no_binary_required"} for result in results
            )
            return {
                "status": "ok"
                if successes == len(results)
                else "partial"
                if successes
                else "error",
                "doi": state.doi,
                "provider": state.provider,
                "source_url": state.source_url,
                "discovery_complete": state.discovery_complete,
                "results": results,
                **(
                    {
                        "source_manifest_path": state.source_manifest_path,
                        "object_index_sha256": state.object_index_sha256,
                        "source_identity": state.source_identity,
                    }
                    if state.source_manifest_path
                    else {}
                ),
                "temporary": output_dir is None,
            }
    finally:
        if owns_runtime:
            runtime.close()


def context_from_manifest(path: Path) -> AssetContext:
    """Restore durable identity and image descriptors without resolving or fetching a body."""
    from .delivery.archive_reader import load_manifest
    from .delivery.asset_audit import verified_image_context

    path = path.expanduser().absolute()
    root, record = load_manifest(path)
    state = verified_image_context(record, path, root)
    if not state:
        raise ValueError("Image index verification failed.")
    for image in state.assets:
        if image.get("path") not in state.archive_files:
            image.pop("path", None)
    return state


def context_from_index(path: Path, doi: str | None, index_bytes: bytes) -> AssetContext:
    from .archive_paths import map_file_fields

    data = map_file_fields(json.loads(index_bytes))
    if data.get("doi") != doi:
        raise ValueError("Image index identity does not match manifest.")
    from .models.objects import descriptors

    indexed = list(descriptors(data))
    for asset in indexed:
        if not asset["asset_id"] or not all(
            c.isalnum() or c in "-_" for c in asset["asset_id"]
        ):
            raise ValueError("Invalid object ID")
    return AssetContext(
        doi=doi,
        source_manifest_path=str(path.absolute()),
        object_index_sha256=hashlib.sha256(index_bytes).hexdigest(),
        provider=data["provider"],
        source_url=data["source_url"],
        assets=indexed,
        metadata=data.get("metadata", {}),
        route_kind=data.get("route_kind", "html"),
        discovery_complete=data.get("discovery_complete") is True,
        cleanup_temporary=False,
    )
