"""Elsevier assets."""

from __future__ import annotations

import mimetypes
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..config import resolve_asset_download_concurrency
from ..extraction.attachment_ledger import AttachmentEntry
from ..extraction.html.assets import (
    FIGURE_KIND,
    SUPPLEMENTARY_KIND,
    AssetDownloadOptions,
    download_assets,
)
from ..extraction.html.signals import ASSET_BLOCKING_REASON_TOKENS
from ..extraction.source_ledger import local_name, walk_elements
from ..extraction.xml_nodes import xml_local_name
from ..http import (
    HttpTransport,
    is_xml_content_type,
)
from ..models.objects import ObjectOrigin
from ..models.schema import (
    AssetProfile,
)
from ..models.segments import SourceRef
from ..publisher_identity import normalize_doi
from ..runtime import RuntimeContext
from ..source_snapshot import SourceInputs
from ..utils import (
    empty_asset_results,
    normalize_text,
)
from ._asset_retry import (
    assets_for_network_retry,
    is_retryable_asset_failure,
    merge_asset_failures,
    merge_asset_retry_results,
)
from ._elsevier_objects import (
    elsevier_asset_priority,
    iter_elsevier_objects,
    resolve_elsevier_formula_locator,
)
from ._elsevier_xml import elsevier_xml_root_from_payload, first_xml_child_text
from ._elsevier_xml_rules import (
    _SUPPLEMENTARY_ASSET_PATTERN,
    classify_elsevier_asset_kind,
    infer_elsevier_asset_group_key,
)
from .base import (
    RawFulltextPayload,
)

if TYPE_CHECKING:
    from .elsevier import ElsevierClient


_ELSEVIER_RETRYABLE_BODY_ASSET_TYPES = frozenset({"image", "table_asset"})
_ELSEVIER_NON_RETRYABLE_ASSET_REASON_TOKENS = (
    "unsupported asset url scheme",
    "non-http",
    "non http",
    *ASSET_BLOCKING_REASON_TOKENS,
)


def build_elsevier_object_url(attachment_eid: str) -> str:
    encoded_eid = urllib.parse.quote(attachment_eid.strip(), safe="")
    return f"https://api.elsevier.com/content/object/eid/{encoded_eid}?httpAccept=%2A%2F%2A"


def xml_attachments(
    root: ET.Element, url: str, resource: str
) -> Iterator[AttachmentEntry]:
    """Match native e-component links, object locators and API attachment records."""
    owners: dict[str, SourceRef] = {}
    for path, node in walk_elements(root):
        name = local_name(node)
        if name == "attachment":
            ident = first_xml_child_text(node, "attachment-eid")
            basename = first_xml_child_text(node, "file-basename")
            key = basename or ident
            kind = first_xml_child_text(node, "attachment-type")
            targets = (ident, basename)
        elif name in {"object", "link"}:
            key = node.get("ref") or node.get("locator")
            kind = node.get("type")
            href = node.get("{http://www.w3.org/1999/xlink}href") or node.get("href")
            targets = (key, href or node.text)
        else:
            continue
        if kind in {"ALTIMG", "AAM-PDF"} or not key:
            continue
        if not (
            _SUPPLEMENTARY_ASSET_PATTERN.fullmatch(key)
            or "/e-component[" in path
            or (name == "attachment" and kind == "Supplementary")
        ):
            continue
        ref = SourceRef(resource, path, "attachment")
        owner = owners.setdefault(key, ref)
        yield AttachmentEntry(
            ref,
            "elsevier.locator",
            tuple(target for target in targets if target),
            owner if owner != ref else None,
            control=node,
        )


def extract_elsevier_asset_references(
    xml_body: bytes,
    *,
    context: RuntimeContext | None = None,
    source_url: str | None = None,
    xml_root: ET.Element | None = None,
) -> list[dict[str, Any]]:
    root = (
        xml_root
        if xml_root is not None
        else elsevier_xml_root_from_payload(
            xml_body,
            context=context,
            source_url=source_url,
        )
    )
    if root is None:
        return []

    from ..extraction.xml_formulas import xml_formula_image_source

    formula_sources = {
        key: xml_formula_image_source(node)
        for node in root.iter()
        if local_name(node) in {"formula", "inline-formula"}
        and (key := resolve_elsevier_formula_locator(node))
    }
    mathml_alt_images = {
        infer_elsevier_asset_group_key(str(element.get("altimg")))
        for element in root.iter()
        if element.tag == "{http://www.w3.org/1998/Math/MathML}math"
        and element.get("altimg")
    }
    references_by_key: dict[tuple[str, str], tuple[int, dict[str, Any]]] = {}

    def register(reference: dict[str, Any]) -> None:
        # MathML already supplies these formula images' semantic content.
        # Apply this to both object and attachment representations; the object
        # index used by formula fallback remains intact.
        ref = reference["source_ref"]
        group = infer_elsevier_asset_group_key(ref)
        if group in mathml_alt_images:
            return
        variant = reference.get("object_type") or reference.get("attachment_type") or ""
        category = reference.get("category")
        if group in formula_sources:
            # Attachments may classify the same fx object as appendix artwork.
            kind = "image"
            reference.update(
                kind="formula",
                anchor_key=group,
                formula_source=formula_sources[group],
            )
        else:
            kind = classify_elsevier_asset_kind(ref, variant, category)
        reference["asset_type"] = kind
        key = (kind, group)
        priority = elsevier_asset_priority(kind, variant, category)
        existing = references_by_key.get(key)
        if existing is None or priority < existing[0]:
            references_by_key[key] = (priority, reference)

    for reference in iter_elsevier_objects(root):
        register(reference)

    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        if xml_local_name(element.tag) != "attachment":
            continue

        attachment_type = (
            first_xml_child_text(element, "attachment-type") or ""
        ).strip()
        attachment_eid = (first_xml_child_text(element, "attachment-eid") or "").strip()
        filename = (first_xml_child_text(element, "filename") or "").strip()
        attachment_mimetype: str | None = None
        extension = (first_xml_child_text(element, "extension") or "").strip().lower()
        if extension:
            clean_extension = extension.lstrip(".")
            filename_for_guess = (
                filename
                if filename.lower().endswith(f".{clean_extension}")
                else f"attachment.{clean_extension}"
            )
            attachment_mimetype = mimetypes.guess_type(filename_for_guess)[0]

        if not attachment_eid:
            continue
        reference = {
            "source_kind": "attachment",
            "source_ref": attachment_eid,
            "source_url": build_elsevier_object_url(attachment_eid),
            "content_type": attachment_mimetype,
            "filename_hint": filename or attachment_eid,
            "attachment_type": attachment_type or None,
        }
        register(reference)

    return [item[1] for item in references_by_key.values()]


def elsevier_materials(
    inputs: SourceInputs,
    refs: Sequence[Mapping[str, Any]] | None = None,
    *,
    include_manuscript: bool = False,
) -> list[dict[str, Any]]:
    """Formal materials follow the source anchors, including unavailable files."""
    sources = inputs.sources
    root = sources.roots["primary"]
    if refs is None:
        refs = extract_elsevier_asset_references(inputs.primary or b"", xml_root=root)
    by_id = {
        r["source_ref"]: r
        for r in refs
        if r.get("asset_type") == "supplementary" and r.get("source_ref")
    }
    owners: dict[SourceRef, list[SourceRef]] = {}
    locators: dict[SourceRef, list[str]] = {}
    for entry in sources.attachment_entries("elsevier"):
        owner = entry.equivalent_to or entry.source
        owners.setdefault(owner, []).append(entry.source)
        locators.setdefault(owner, []).extend(entry.targets)

    # Author accepted manuscripts belong to an all-assets archive only.  They
    # have separate evidence and no formal supplementary-material obligation.
    if include_manuscript and any(
        (r.get("object_type") or r.get("attachment_type")) == "AAM-PDF"
        for r in by_id.values()
    ):
        manuscripts: dict[str, SourceRef] = {}
        for node in root.iter():
            if not isinstance(node.tag, str):
                continue
            name = xml_local_name(node.tag)
            if name == "object" and node.get("type") == "AAM-PDF":
                ident = key = node.get("ref")
            elif (
                name == "attachment"
                and first_xml_child_text(node, "attachment-type") == "AAM-PDF"
            ):
                ident = first_xml_child_text(node, "attachment-eid")
                key = first_xml_child_text(node, "file-basename") or ident
            else:
                continue
            if not key or not ident:
                continue
            ref = SourceRef("primary", sources.xml_paths[node], "accepted_manuscript")
            owner = manuscripts.setdefault(key, ref)
            owners.setdefault(owner, []).append(ref)
            locators.setdefault(owner, []).extend((ident, key))

    materials = []
    for owner, group in owners.items():
        targets = locators[owner]
        file = next((by_id[t] for t in targets if t in by_id), {})
        row = dict(
            file,
            kind="supplementary",
            asset_type="supplementary",
            source_ref=file.get("source_ref") or targets[0],
            section="supplementary",
            heading=file.get("filename_hint") or targets[0],
            url=file.get("source_url"),
            download_url=file.get("source_url"),
            binding_status="bound",
            anchor_key=owner.node_path,
            origins=[
                asdict(
                    ObjectOrigin(
                        ref,
                        "supplementary",
                        None,
                        "definition" if ref == owner else "reference",
                    )
                )
                for ref in group
            ],
        )
        if owner.role == "accepted_manuscript":
            row["source_kind"] = owner.role
        materials.append(row)
    return materials


def filter_elsevier_asset_references(
    references: list[dict[str, Any]],
    *,
    asset_profile: AssetProfile,
) -> list[dict[str, Any]]:
    if asset_profile == "none":
        return []
    if asset_profile == "body":
        allowed_asset_types = {"image", "table_asset"}
        return [
            reference
            for reference in references
            if str(reference.get("asset_type") or "") in allowed_asset_types
        ]
    return list(references)


def _elsevier_retryable_body_asset_failure(failure: Mapping[str, Any]) -> bool:
    asset_type = normalize_text(str(failure.get("asset_type") or "")).lower()
    if asset_type not in _ELSEVIER_RETRYABLE_BODY_ASSET_TYPES:
        return False
    if normalize_text(str(failure.get("section") or "")).lower() not in {"", "body"}:
        return False

    failure_url = normalize_text(
        str(
            failure.get("source_url")
            or failure.get("url")
            or failure.get("download_url")
            or ""
        )
    )
    if failure_url:
        parsed_url = urllib.parse.urlparse(failure_url)
        if parsed_url.scheme and parsed_url.scheme.lower() not in {"http", "https"}:
            return False

    reason = normalize_text(str(failure.get("reason") or "")).lower()
    if reason and any(
        token in reason for token in _ELSEVIER_NON_RETRYABLE_ASSET_REASON_TOKENS
    ):
        return False

    return is_retryable_asset_failure(failure)


def download_elsevier_related_assets(
    transport: HttpTransport,
    *,
    doi: str,
    selected_references: list[dict[str, Any]],
    output_dir: Path | None,
    headers: Mapping[str, str],
    asset_profile: AssetProfile = "all",
    context: RuntimeContext | None = None,
) -> dict[str, list[dict[str, Any]]]:
    if output_dir is None:
        return empty_asset_results()

    references = filter_elsevier_asset_references(
        selected_references,
        asset_profile=asset_profile,
    )
    if not references:
        return empty_asset_results()
    body_references = [
        reference
        for reference in references
        if reference.get("asset_type") != "supplementary"
    ]
    supplementary_references = [
        reference
        for reference in references
        if reference.get("asset_type") == "supplementary"
    ]
    active_asset_download_concurrency = resolve_asset_download_concurrency(
        context.env if context is not None else None
    )

    downloads: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []

    def download_body_references(
        references_to_download: Sequence[Mapping[str, Any]],
        *,
        concurrency: int,
    ) -> dict[str, list[dict[str, Any]]]:
        if not references_to_download:
            return empty_asset_results()
        normalized_assets = [
            {
                **dict(reference),
                "url": reference.get("source_url"),
                "download_url": reference.get("source_url"),
            }
            for reference in references_to_download
        ]
        result = download_assets(
            FIGURE_KIND,
            transport,
            article_id=doi,
            assets=normalized_assets,
            output_dir=output_dir,
            user_agent=headers.get("User-Agent", ""),
            asset_profile=asset_profile,
            options=AssetDownloadOptions(
                headers=headers,
                candidate_headers_filter=_object_request_headers,
                sensitive_headers=("X-ELS-APIKey",),
                candidate_builder=lambda _transport, *, asset, **_kwargs: [
                    normalize_text(str(asset.get("source_url") or ""))
                ],
                asset_download_concurrency=concurrency,
                fetch_policy="direct_then_browser",
                provider_name="elsevier",
                route_name="object_assets",
                runtime_context=context,
            ),
        )
        for asset in result.get("assets") or []:
            asset["download_tier"] = "object_reference"
        return result

    body_result = download_body_references(
        body_references, concurrency=active_asset_download_concurrency
    )
    retry_references = assets_for_network_retry(
        body_references,
        body_result.get("asset_failures") or [],
        retryable=_elsevier_retryable_body_asset_failure,
    )
    if retry_references:
        retry_result = download_body_references(retry_references, concurrency=1)
        body_result = {
            "assets": merge_asset_retry_results(
                body_result.get("assets") or [],
                retry_result.get("assets") or [],
            ),
            "asset_failures": merge_asset_failures(
                body_result.get("asset_failures") or [],
                retry_result.get("asset_failures") or [],
                retryable=_elsevier_retryable_body_asset_failure,
                retried_assets=retry_references,
            ),
        }
    downloads.extend(list(body_result.get("assets") or []))
    failures.extend(list(body_result.get("asset_failures") or []))

    supplementary_result = download_assets(
        SUPPLEMENTARY_KIND,
        transport,
        article_id=doi,
        assets=[
            {
                **reference,
                "url": reference.get("source_url"),
                "download_url": reference.get("source_url"),
            }
            for reference in supplementary_references
        ],
        output_dir=output_dir,
        user_agent=headers.get("User-Agent", ""),
        asset_profile=asset_profile,
        options=AssetDownloadOptions(
            headers=headers,
            candidate_headers_filter=_object_request_headers,
            sensitive_headers=("X-ELS-APIKey",),
            asset_download_concurrency=active_asset_download_concurrency,
            provider_name="elsevier",
            runtime_context=context,
        ),
    )
    downloads.extend(list(supplementary_result.get("assets") or []))
    failures.extend(list(supplementary_result.get("asset_failures") or []))

    return {
        "assets": downloads,
        "asset_failures": failures,
    }


def _object_request_headers(url: str, headers: Mapping[str, str]) -> dict[str, str]:
    """Scope Object Retrieval credentials to the official HTTPS endpoint."""
    try:
        parsed = urllib.parse.urlsplit(url)
        official = (
            parsed.scheme == "https"
            and parsed.hostname == "api.elsevier.com"
            and parsed.port in {None, 443}
            and parsed.username is None
            and parsed.password is None
            and parsed.path.startswith("/content/object/")
        )
    except ValueError:
        official = False
    return {
        key: value
        for key, value in headers.items()
        if official or key.lower() != "x-els-apikey"
    }


def download_related_assets(
    self: ElsevierClient,
    doi: str,
    metadata: Mapping[str, Any],
    raw_payload: RawFulltextPayload,
    output_dir: Path | None,
    *,
    asset_profile: AssetProfile = "all",
    context: RuntimeContext | None = None,
) -> dict[str, list[dict[str, Any]]]:
    context = self._runtime_context(context, output_dir=output_dir)
    if "html" in raw_payload.content.content_type.lower():
        return self._download_browser_backed_related_assets(
            doi,
            metadata,
            raw_payload,
            output_dir,
            asset_profile=asset_profile,
            context=context,
        )
    normalized_doi = normalize_doi(doi)
    if not normalized_doi or not is_xml_content_type(raw_payload.content.content_type):
        return empty_asset_results()
    content = self._ensure_xml_structure(
        raw_payload.content.merged_metadata or metadata, raw_payload, context
    )
    return download_elsevier_related_assets(
        self.transport,
        doi=normalized_doi,
        output_dir=output_dir,
        headers=self._base_headers("*/*"),
        asset_profile=asset_profile,
        context=context,
        selected_references=[
            row
            for row in content.extracted_assets
            if not row.get("no_binary_required") and row.get("source_url")
        ],
    )
