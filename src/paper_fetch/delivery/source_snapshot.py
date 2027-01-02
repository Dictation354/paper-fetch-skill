"""Publish and verify the manifest-bound inputs to a local extraction."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .._scoped_fs import inspect_scoped_file
from ..archive_paths import archive_path, stored_path
from ..artifacts import ArtifactStore
from ..manifest import ManifestOutputArtifactSpec, ManifestRecord
from ..models.schema import FetchEnvelope
from ..publisher_identity import doi_matches_expected, normalize_doi
from ..source_snapshot import SourceSnapshotBundle, public_data
from ..targeted_assets import URL_FIELDS, asset_urls, context_from_envelope
from .archive_reader import owner_directory, read_artifact

_ASSET_FIELDS = {
    *URL_FIELDS,
    "asset_id",
    "key",
    "kind",
    "heading",
    "caption",
    "section",
    "anchor_key",
    "download_tier",
    "source_path",
    "source_href",
    "source_ref",
    "source_kind",
    "source_page_url",
    "filename_hint",
    "archive_state",
    "content_type",
    "downloaded_bytes",
    "width",
    "height",
    "preview_accepted",
    "final_fetcher",
    "source_url_sha256",
    "filename",
    "render_state",
    "figure_page_url",
    "object_id",
    "representation_id",
    "asset_kind",
    "parent_object_id",
    "image_id",
    "dom_id",
    "asset_order",
    "source_anchor",
    "parent_anchor",
    "parent_role",
    "capture_kind",
    "binding_status",
    "conversion",
    "source_alt",
    "export_order",
    "caption_bound",
    "label",
}


def _asset_bindings(
    root: Path, envelope: FetchEnvelope, bundle: SourceSnapshotBundle
) -> list[dict[str, Any]]:
    assets = list(context_from_envelope(envelope).assets)
    if bundle.recovered_images:
        recovered = {a["path"] for a in bundle.recovered_images}
        indexed = {a["path"]: a for a in assets if a.get("path") in recovered}
        assets = [a for a in assets if a.get("path") not in recovered]
        assets.extend(
            {**indexed.get(a["path"], {}), **a} for a in bundle.recovered_images
        )
    materials = envelope.supplementary.assets if envelope.supplementary else ()
    seen = {
        (item.get("object_id"), item["path"])
        for item in (*assets, *materials)
        if item.get("path")
    }
    if envelope.article:
        assets.extend(
            asdict(asset)
            for asset in envelope.article.assets
            if asset.path and (asset.object_id, asset.path) not in seen
        )
    # An attached listing is another role of the same source object. A shared
    # file, by itself, does not establish an identity between two controls.
    positions = {
        (item["object_id"], item.get("path")): i
        for i, item in enumerate(assets)
        if item.get("object_id")
    }
    for item in materials:
        key = item.get("object_id"), item.get("path")
        if (index := positions.get(key)) is not None:
            assets[index] = {**item, **assets[index], "attached": True}
        else:
            assets.append(dict(item, attached=True))
    from ..providers._registry import browser_asset_policy

    bindings = []
    for item in assets:
        binding = public_data(
            {k: v for k, v in item.items() if k in _ASSET_FIELDS or k == "attached"}
        )
        if item.get("download_tier") == "preview":
            binding["recovery_attempts"] = [
                {"stage": "preview_fallback", "provider": attempt["provider"]}
                for attempt in item.get("recovery_attempts") or []
                if attempt.get("stage") == "preview_fallback"
                and browser_asset_policy(
                    attempt.get("provider")
                ).degrade_figure_preview_fallback
            ]
        binding["urls"] = sorted(asset_urls(binding))
        if item.get("path"):
            path, scope = stored_path(root, item["path"])
            if scope == "archive" and (opened := inspect_scoped_file(root, path)):
                binding.update(
                    path=path,
                    scope=scope,
                    size=opened.stat.st_size,
                    sha256=opened.sha256,
                )
        bindings.append(binding)
    return bindings


def save_source_snapshot(
    directory: Path,
    root: Path,
    bundle: SourceSnapshotBundle,
    envelope: FetchEnvelope,
) -> tuple[ManifestOutputArtifactSpec, ...]:
    folder = directory / "source_snapshot"
    store = ArtifactStore.from_download_dir(folder)
    info: dict[str, Any] = dict(bundle.info, schema_version=2)
    info["asset_bindings"] = _asset_bindings(root, envelope, bundle)
    if envelope.supplementary:
        materials = envelope.supplementary
        info["supplementary"] = public_data(
            {
                "discovery_complete": materials.discovery_complete,
                "identity_verified": materials.identity_verified,
                "discovery_status": materials.discovery_status,
                "source_urls": materials.source_urls,
                "operation": materials.operation,
                "discovery_failures": [
                    {
                        k: v
                        for k, v in failure.items()
                        if k in ("kind", "reason", "source_href", "source_url")
                    }
                    for failure in materials.discovery_failures
                ],
                "asset_failures": [
                    {
                        k: v
                        for k, v in failure.items()
                        if k in ("kind", "reason", "source_href", "source_url")
                    }
                    for failure in materials.asset_failures
                ],
            }
        )
        if info["replay_capabilities"].get("supplementary") is False:
            info["supplementary"].update(
                discovery_complete=False, discovery_status="incomplete"
            )
    specs = []
    members: dict[str, str] = {}

    def write(path: str, body: bytes, kind: str) -> None:
        destination = folder / archive_path(path)
        digest = hashlib.sha256(body).hexdigest()
        store.write_bytes_file(destination, body, overwrite=False)
        specs.append(
            ManifestOutputArtifactSpec(
                path=destination, kind=kind, expected_sha256=digest
            )
        )
        members[path] = digest

    if bundle.primary is not None:
        write(
            f"primary/article.{info['representation']}",
            bundle.primary,
            "source_primary",
        )
    write(
        "metadata.json",
        json.dumps(
            bundle.metadata, ensure_ascii=False, indent=2, sort_keys=True
        ).encode(),
        "source_metadata",
    )
    for name, body in sorted(bundle.resources.items()):
        write(f"subresources/{name}", body, "source_subresource")
    info["members"] = members
    write(
        "snapshot.json",
        json.dumps(info, ensure_ascii=False, indent=2, sort_keys=True).encode(),
        "source_snapshot",
    )
    return tuple(specs)


def read_source_snapshot(
    root: Path, record: ManifestRecord, *, allow_legacy: bool = False
) -> tuple[SourceSnapshotBundle, str]:
    """Only source members are required. Exports and reading views are independent."""
    sources = [a for a in record.output_artifacts if a.kind.startswith("source_")]
    snapshots = [a for a in sources if a.kind == "source_snapshot"]
    if len(snapshots) != 1:
        raise ValueError("Expected one source snapshot in the manifest.")
    snapshot = snapshots[0]
    owner = owner_directory(record)
    if record.resumed_from or record.archive_fallback:
        reading = next(
            (a for a in record.output_artifacts if a.kind == "reading_markdown"), None
        )
        if not reading:
            raise ValueError("Missing source authority.")
        owner = Path(reading.path).parent
    folder = owner / "source_snapshot"
    if Path(snapshot.path) != folder / "snapshot.json" or not snapshot.sha256:
        raise ValueError("Invalid source snapshot owner.")
    opened = read_artifact(root, snapshot)
    if not opened:
        raise ValueError("Source snapshot verification failed.")
    info = json.loads(opened[1])
    if (
        not isinstance(info, dict)
        or info.get("schema_version") not in ({1, 2} if allow_legacy else {2})
        or not doi_matches_expected(
            normalize_doi(info.get("doi")),
            normalize_doi(record.acceptance.identity.doi),
        )
        or record.acceptance.identity.status != "resolved"
        or record.acceptance.target != "paper"
    ):
        raise ValueError("Source snapshot identity mismatch.")
    acquisition = record.acceptance.provenance.acquisition
    binding = getattr(record, "fidelity_binding", None)
    if (
        acquisition
        and (
            info["provider"] != acquisition.provider
            or info["route_name"] != acquisition.route
            or info["representation"] != acquisition.representation
        )
    ) or (
        binding
        and binding.source_digest
        and (
            info["provider"] != binding.provider or info["route_name"] != binding.route
        )
    ):
        raise ValueError("fidelity_evidence_incompatible")
    if not info.get("replay_capabilities", {}).get("body"):
        raise ValueError("Source snapshot does not support safe offline extraction.")
    representation = info["representation"]
    primary = f"primary/article.{representation}"
    if representation not in {"html", "pdf", "xml", "text"}:
        raise ValueError("Unsupported source representation.")
    members = info.pop("members")
    if not {"metadata.json", primary} <= members.keys() or len(members) + 1 != len(
        sources
    ):
        raise ValueError("Incomplete source snapshot.")
    artifacts = {a.path: a for a in sources}
    from ..providers._registry import provider_bundle

    prefix = provider_bundle(info["provider"]).optional_page_prefix
    optional_pages = {
        "subresources/" + p["name"]
        for p in info["parameters"].get("supplementary_pages", [])
        if prefix and p["name"].startswith(prefix)
    }
    files = {}
    for name, digest in members.items():
        path = (folder / archive_path(name)).as_posix()
        artifact = artifacts.get(path)
        kind = (
            "source_primary"
            if name == primary
            else "source_metadata"
            if name == "metadata.json"
            else "source_subresource"
        )
        if kind == "source_subresource" and Path(name).parent != Path("subresources"):
            raise ValueError("Invalid subresource path.")
        if (
            not artifact
            or artifact.kind != kind
            or artifact.sha256 != digest
            or not (opened := read_artifact(root, artifact))
        ):
            if name in optional_pages:
                info["replay_capabilities"]["supplementary"] = False
                if "supplementary" in info:
                    info["supplementary"].update(
                        discovery_complete=False, discovery_status="incomplete"
                    )
                continue
            raise ValueError(f"Source snapshot verification failed for {name}.")
        files[name] = opened[1]
    metadata = json.loads(files.pop("metadata.json"))
    body = files.pop(primary)
    resources = {Path(k).name: v for k, v in files.items()}
    return SourceSnapshotBundle(info, metadata, body, resources), snapshot.sha256
