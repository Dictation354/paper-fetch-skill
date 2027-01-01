"""Article-local image discovery and selective acquisition, independent of body reads."""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
import tempfile
import threading
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .acquisition import is_pdf_article
from .artifacts import ArtifactStore
from .config import resolve_asset_download_concurrency
from .extraction.html import decode_html
from .extraction.html.assets import (
    FIGURE_KIND,
    AssetDownloadOptions,
    download_assets,
)
from .http import RequestFailure
from .models.objects import missing_table_body
from .providers.base import ProviderContent, ProviderFailure, RawFulltextPayload
from .reason_codes import AUTH_REQUIRED, AWS_WAF_CHALLENGE, CLOUDFLARE_CHALLENGE
from .runtime import RuntimeContext
from .source_snapshot import public_data

if TYPE_CHECKING:
    from .models.objects import ObjectRegistry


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


def _pdf_images(article, article_id: str, provider: str) -> list[dict[str, Any]]:
    """Identify the converter's opaque exports without interpreting the body."""
    from .models.objects import identity

    images = []
    for asset in article.assets:
        if asset.kind != "pdf_extracted_image":
            continue
        row = asdict(asset)
        anchor = str(asset.export_order or asset.url)
        oid = identity(article_id, provider, asset.kind, anchor)
        row.update(source_anchor=anchor, object_id=oid, asset_id=oid)
        images.append(row)
    return images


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

    request_urls: dict[tuple[str, str], dict[str, str]] = field(
        default_factory=dict, repr=False
    )

    def remember_requests(self, rows) -> None:
        """Keep expiring URLs for this run only, separate from public image rows."""
        for row in rows:
            private = {
                name: value
                for name in (*URL_FIELDS, "figure_page_url", "source_href")
                if (value := row.get(name)) and value != public_data(value)
            }
            if private:
                key = row["object_id"], row.get("representation_id") or ""
                self.request_urls[key] = private

    def request_asset(self, asset: Mapping[str, Any]) -> dict[str, Any]:
        key = (
            asset.get("object_id") or asset.get("asset_id") or "",
            asset.get("representation_id") or "",
        )
        request = dict(asset)
        for field_name, url in self.request_urls.get(key, {}).items():
            if public_data(url) == asset.get(field_name):
                request[field_name] = url
        return request

    def fork(self):
        return AssetContext(
            doi=self.doi,
            provider=self.provider,
            source_url=self.source_url,
            assets=copy.deepcopy(self.assets),
            request_urls=copy.deepcopy(self.request_urls),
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
            self.request_urls.clear()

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
    """Read the same source registry as full-text extraction, without downloading files."""
    registry: ObjectRegistry | None
    if content.source_inputs and content.source_inputs.sources.registry is not None:
        registry = content.source_inputs.sources.registry
    elif _representation(content) == "xml":
        from .providers._article_markdown_copernicus import parse_copernicus_xml
        from .providers._article_markdown_jats import parse_jats_xml
        from .providers._frontiers_xml import parse_frontiers_xml
        from .providers.plos import parse_plos_xml

        if provider == "elsevier":
            from .providers._article_markdown_elsevier_document import (
                build_article_structure,
            )

            document = build_article_structure(
                metadata=content.merged_metadata or {},
                xml_body=content.body,
                source_url=content.source_url,
            )
            registry = document.inputs.sources.registry if document else None
        else:
            parser = {
                "plos": parse_plos_xml,
                "frontiers": parse_frontiers_xml,
                "copernicus": parse_copernicus_xml,
            }.get(provider, parse_jats_xml)
            article = parser(
                content.body,
                source_url=content.source_url,
                base_metadata=content.merged_metadata,
            )
            registry = article.sources.registry if article else None
    elif _representation(content) == "html":
        from .extraction.html.signals import HtmlExtractionFailure
        from .extraction.source_ledger import html_document

        html = decode_html(content.body, content_type=content.content_type)
        with html_document(
            provider, html, content.source_url, article_id=article_identity
        ) as inputs:
            if client is not None and context is not None:
                try:
                    client.html_to_markdown(
                        html,
                        content.source_url,
                        metadata={"doi": article_identity},
                        context=context,
                    )
                except HtmlExtractionFailure as exc:
                    if not exc.partial_extraction:
                        raise
            else:
                from .extraction.rich_text import read_blocks
                from .extraction.source_ledger import editable_html

                soup = editable_html(html)
                read_blocks(soup.find("article") or soup, source_url=content.source_url)
                return [
                    r for r in inputs.ordered_asset_rows() if r["kind"] in IMAGE_KINDS
                ]
        registry = inputs.registry
    else:
        return []
    if registry is None:
        raise ProviderFailure(
            "asset_index_unavailable",
            "The article source did not provide an object inventory.",
        )
    return [row for row in registry.asset_rows() if row["kind"] in IMAGE_KINDS]


def capture_asset_context(
    article: Any,
    content: ProviderContent | None,
    *,
    provider: str,
) -> None:
    """Keep the fetch inventory. Loading a source belongs to standalone queries."""
    if content is None or (route := _representation(content)) is None:
        return
    registry = article.object_registry
    if registry is not None:
        assets = registry.asset_rows()
        complete = registry.discovery_complete
    elif route == "pdf":
        assets = public_data(
            _pdf_images(article, article.doi or content.source_url, provider)
        )
        complete = True
    else:
        assets = []
        complete = False
    state = AssetContext(
        doi=article.doi,
        provider=provider,
        source_url=public_data(registry.source_url if registry else content.source_url),
        assets=assets,
        discovery_complete=complete,
        metadata=asdict(article.metadata),
        browser_context_seed=dict(content.browser_context_seed),
        route_kind=route,
    )
    if content.source_inputs and (original := content.source_inputs.sources.registry):
        state.remember_requests(original.transfer_rows())
    article.__dict__["_asset_context"] = state
    if route == "pdf":
        article.diagnostics.update(
            image_source_url=state.source_url,
            image_provider=provider,
            object_index=state.assets,
            image_discovery_complete=state.discovery_complete,
        )


def context_from_envelope(envelope: Any) -> AssetContext:
    state = getattr(envelope, "_asset_context", None)
    if state is not None:
        return state
    from .provider_catalog import provider_for_source

    metadata = envelope.article.metadata if envelope.article else envelope.metadata
    details = asdict(metadata) if metadata else {}
    registry = getattr(
        envelope.article or envelope.supplementary, "object_registry", None
    )
    if registry is not None:
        return AssetContext(
            doi=envelope.doi,
            provider=registry.provider,
            source_url=registry.source_url,
            metadata=details,
            route_kind=registry.route_kind,
            assets=registry.asset_rows(),
            discovery_complete=registry.discovery_complete,
        )
    pdf = is_pdf_article(envelope.article or envelope)
    route = getattr(envelope.article, "route_kind", None)
    acquisition = getattr(envelope, "acquisition", None)
    if acquisition is not None:
        route = acquisition.representation
    provider = (
        envelope.diagnostics.get("image_provider")
        or provider_for_source(envelope.source)
        or envelope.source
    )
    assets = []
    if pdf:
        if envelope.article:
            assets = _pdf_images(
                envelope.article,
                envelope.doi or envelope.diagnostics.get("image_source_url", ""),
                provider,
            )
        else:
            assets = envelope.diagnostics.get("object_index", [])
    elif envelope.article:
        # Explicit legacy reads retain recorded files, never discovery or
        # ownership inferred from URLs, parents or a cached diagnostic index.
        assets = [
            asdict(asset)
            for asset in envelope.article.assets
            if asset.kind in IMAGE_KINDS
        ]
    return AssetContext(
        doi=envelope.doi,
        provider=provider,
        source_url=envelope.diagnostics.get("image_source_url")
        or (assets[0].get("source_url") if pdf and assets else None)
        or details.get("landing_page_url")
        or "",
        metadata=details,
        route_kind="pdf" if pdf else route or "metadata",
        assets=assets,
        discovery_complete=bool(
            pdf and (envelope.diagnostics.get("image_discovery_complete") or assets)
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

    # Some publishers serve the actual document at an XML, fragment or browser
    # endpoint. Read it through the same adapter as the article, without PDF.
    if state.doi and (load := getattr(client, "fetch_image_source", None)):
        metadata = {
            **state.metadata,
            "doi": state.doi,
            "landing_page_url": state.source_url,
        }
        payload = load(state.doi, metadata, context=runtime)
        content = client.validate_raw_payload_identity(
            state.doi, metadata, payload
        ).content
        if not content.source_inputs or not (
            registry := content.source_inputs.sources.registry
        ):
            raise ProviderFailure(
                "asset_index_unavailable",
                "The article source did not provide an object inventory.",
            )
        rows = discover_content_images(content, provider=state.provider)
        state.remember_requests(rows)
        state.assets = public_data(rows)
        state.source_url = public_data(content.source_url)
        state.browser_context_seed = dict(content.browser_context_seed)
        state.route_kind = registry.route_kind
        state.discovery_complete = registry.discovery_complete
        return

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
        from .extraction.html.signals import detect_html_access_signals

        content_type = str(landing.headers.get("content-type") or "text/html")
        challenge = "html" in content_type.lower() and (
            observed_metadata.get("lookup_challenge_title")
            or {AWS_WAF_CHALLENGE, CLOUDFLARE_CHALLENGE}.intersection(
                detect_html_access_signals(
                    observed_metadata.get("title") or "",
                    "",
                    landing.status_code,
                    html_text=html,
                    response_headers=landing.headers,
                )
            )
        )
        if landing.status_code in {401, 403} or challenge:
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
            content_type = "text/html"
            state.browser_context_seed = dict(fetched.browser_context_seed)
        elif landing.status_code >= 400:
            raise ProviderFailure(
                "asset_index_unavailable",
                f"Source page returned HTTP {landing.status_code}.",
            )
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
    state.assets = discover_content_images(
        content,
        provider=state.provider,
        article_identity=state.doi or source_url,
        client=client,
        context=runtime,
    )
    state.remember_requests(state.assets)
    state.assets = public_data(state.assets)
    state.source_url = public_data(source_url)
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
    selected = [state.request_asset(a) for a in selected]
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
    from .manifest import public_diagnostics

    lookup = defaultdict(list)
    field = "kind" if kind is not None else "asset_id"
    images = [a for a in state.assets if a["kind"] in IMAGE_KINDS]
    for asset in images:
        keys = (
            asset_urls(asset) | asset_urls(state.request_asset(asset))
            if urls is not None
            else (asset[field],)
        )
        for key in keys:
            lookup[key].append(asset)
    selected = {}
    missing: list[dict[str, Any]] = []
    selectors = [kind] if kind is not None else asset_ids or urls or []
    for selector in dict.fromkeys(selectors):
        match = lookup.get(selector)
        if match is None and urls is not None:
            match = lookup.get(public_data(selector))
        if match is None:
            missing.append(
                {
                    "selector": public_diagnostics(selector),
                    "status": "failed",
                    "reason": "asset_not_found",
                }
            )
        else:
            for asset in match:
                children = [
                    a
                    for a in images
                    if a.get("parent_object_id") == asset["asset_id"]
                    and a.get("parent_role") in {"panel", "table_cell", "table_note"}
                    and a["kind"] != "formula"
                ]
                # A selected whole-table bitmap and an embedded cell graphic
                # are separate transfers. A structural parent needs no file.
                if (
                    not children
                    or missing_table_body(asset)
                    or (not asset.get("no_binary_required") and asset_urls(asset))
                ):
                    selected[asset["asset_id"]] = asset
                for child in children:
                    selected[child["asset_id"]] = child
    if urls is not None:
        return [asset for asset in images if asset["asset_id"] in selected], missing
    return list(selected.values()), missing


def _local_file(asset: Mapping[str, Any]) -> Path | None:
    path = Path(asset["path"]).expanduser() if asset.get("path") else None
    return path if path is not None and path.is_file() else None


def _selected_local_files(state: AssetContext, selected):
    from .extraction.html.assets.identity import concrete_image_file

    def identity(asset):
        return concrete_image_file(state.request_asset(asset), provider=state.provider)

    # Retain the file owner's proof. Sharing a public URL alone does not prove
    # that the private requests or previously verified bytes were identical.
    shared = {}
    for asset in state.assets:
        if (
            asset.get("binding_status") in {"rejected", "ambiguous"}
            or asset.get("suspected_reasons")
            or not asset.get("sha256")
        ):
            continue
        if (key := identity(asset)) and _local_file(asset):
            shared[key] = asset
    return {
        asset["asset_id"]: asset if _local_file(asset) else shared.get(identity(asset))
        for asset in selected
    }


def _download_missing(
    state: AssetContext, pending: list[dict[str, Any]], runtime: RuntimeContext
) -> dict[str, dict[str, Any]]:
    from .extraction.html.asset_fields import asset_key
    from .providers.browser_runtime.types import BrowserRuntimeFailure
    from .quality.assets import logical_asset_kind

    # A fresh transfer has its own physical facts. The archive proof continues
    # to describe the original file, even when it was missing or corrupt.
    for asset in pending:
        for name in (
            "path",
            "scope",
            "sha256",
            "downloaded_bytes",
            "width",
            "height",
            "real_mime",
        ):
            asset.pop(name, None)
    by_id = {asset["asset_id"]: asset for asset in pending}
    declared = {pair: key for key, asset in by_id.items() if (pair := asset_key(asset))}

    def matched_id(record: Mapping[str, Any]) -> str | None:
        if key := record.get("asset_id"):
            return key if key in by_id else None
        if pair := asset_key(record):
            return declared.get(pair)
        return None

    def agrees(source, record):
        return (
            (
                not record.get("kind")
                or logical_asset_kind(source) == logical_asset_kind(record)
            )
            and source.get("object_id") == record.get("object_id")
            and source.get("representation_id") == record.get("representation_id")
            and all(
                not record.get(key) or not source.get(key) or record[key] == source[key]
                for key in ("source_anchor", "anchor_key")
            )
        )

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
    for raw in downloaded.get("asset_failures") or []:
        failure = public_data(raw)
        if (key := matched_id(failure)) and agrees(by_id[key], failure):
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

    for raw in downloaded.get("assets") or []:
        record = public_data(raw)
        if raw.get("path"):
            record["path"] = raw["path"]
        key = matched_id(record)
        if key is None:
            # An unmatched transfer can explain a failure, never establish ownership.
            urls = asset_urls(record)
            for failure in failures.values():
                if urls & asset_urls(failure):
                    failure["reason"] = "object_binding_unverified"
            continue
        if key in failures and _local_file(record) is not None:
            source = by_id[key]
            if not agrees(source, record):
                failures[key]["reason"] = "object_binding_unverified"
                continue
            if (
                not Path(record["path"])
                .absolute()
                .is_relative_to(state.temporary_dir())
            ):
                failures[key]["reason"] = "asset_verification_failed"
                continue
            if source["kind"] in {
                "figure",
                "figure_panel",
                "table",
                "table_graphic",
                "formula",
            }:
                transfer = dict(
                    source,
                    binding_status=record.get("binding_status"),
                    download_url=record.get("download_url"),
                    source_url=record.get("source_url"),
                )
                if (
                    record.get("suspected_reasons")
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
            source.update(
                {
                    k: v
                    for k, v in record.items()
                    if k
                    not in {
                        "asset_id",
                        "object_id",
                        "representation_id",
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
    asset: dict[str, Any],
    local: Mapping[str, Any],
    store: ArtifactStore | None,
    overwrite: bool,
    state: AssetContext,
) -> dict[str, Any]:
    from ._scoped_fs import inspect_scoped_file
    from .quality.media import verified_media

    path = Path(local["path"]).expanduser().absolute()
    evidence: dict[str, Any] = dict(local, path=str(path))
    error = dict(
        asset_id=asset["asset_id"],
        status="failed",
        reason="asset_verification_failed",
    )
    if state._temporary and path.is_relative_to(state._temporary):
        root = state._temporary
    elif state.archive_root:
        root = state.archive_root
        proof = state.archive_files.get(str(path))
        if not proof:
            return error
        evidence.update(downloaded_bytes=proof[0], sha256=proof[1])
    else:
        root = path.parent
    if asset["kind"] == "pdf_extracted_image":
        file = inspect_scoped_file(
            root,
            str(path),
            expected_size=evidence.get("downloaded_bytes"),
            expected_sha256=evidence.get("sha256"),
            collect=store is not None,
        )
    else:
        file = verified_media(root, evidence, collect=store is not None)
    if file is None or any(
        target.get("sha256") not in (None, file.sha256)
        or target.get("downloaded_bytes") not in (None, file.stat.st_size)
        for target in (asset, local)
    ):
        return error
    asset.update(path=str(path), sha256=file.sha256, downloaded_bytes=file.stat.st_size)
    if store is not None:
        assert store.download_dir is not None
        destination = store.download_dir / f"{asset['asset_id']}{path.suffix}"
        if destination != path:
            try:
                store.write_bytes_file(
                    destination,
                    file.body,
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
    return {
        **asset,
        "path": str(path),
        "status": "ok",
        "source_page": state.source_url,
        "size": file.stat.st_size,
        "sha256": file.sha256,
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
                if missing_table_body(asset):
                    by_id[asset["asset_id"]] = dict(
                        asset, status="failed", reason="table_body_missing"
                    )
                elif asset.get("no_binary_required"):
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
                        asset, local, store, overwrite, state
                    )
            if pending:
                if before_network is not None:
                    before_network()
                failures = _download_missing(state, pending, runtime)
                for asset in pending:
                    key = asset["asset_id"]
                    by_id[key] = failures.get(key) or _deliver_image(
                        asset,
                        asset,
                        store,
                        overwrite,
                        state,
                    )
            results = list(missing)
            for asset in selected:
                result = by_id[asset["asset_id"]]
                item = public_data(result)
                if result.get("path"):
                    item["path"] = result["path"]
                item.setdefault(
                    "object_id", asset.get("object_id") or asset["asset_id"]
                )
                results.append(item)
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
                "source_url": public_data(state.source_url),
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
