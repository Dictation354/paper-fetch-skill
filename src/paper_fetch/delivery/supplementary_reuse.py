"""Verify archived supplementary files against the current publisher inventory."""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

from .._scoped_fs import copy_verified_file
from ..artifacts import ArtifactStore
from ..http.cache import redact_url_for_cache
from ..publisher_identity import normalize_doi
from ..quality.media import verified_media
from .archive_reader import (
    asset_file_evidence,
    load_manifest,
    rejected_bindings,
    verified_json,
)


def _asset_key(asset):
    url = (
        asset.get("original_url")
        or asset.get("download_url")
        or asset.get("url")
        or asset.get("source_url")
    )
    if not url:
        return ""
    return hashlib.sha256(redact_url_for_cache(url).encode()).hexdigest()


def _article_files(assets, diagnostics):
    verified = {
        item["path"]: item
        for item in diagnostics
        if item.get("kind") == "supplement"
        and item.get("scope") != "external"
        and item.get("status") == "available"
        and item.get("path")
        and item.get("sha256")
    }
    return [
        {
            "source_url_sha256": key,
            "path": asset["path"],
            "sha256": verified[asset["path"]]["sha256"],
            "size": verified[asset["path"]].get("byte_count"),
        }
        for asset in assets
        if asset.get("kind") == "supplementary"
        and asset.get("scope") != "external"
        and asset.get("path") in verified
        and (key := _asset_key(asset))
    ]


def supplementary_file_details(envelope, root):
    if envelope.supplementary is None and envelope.article:
        summary = envelope.article.quality.asset_summary
        if summary.audited and summary.profile == "all":
            files = _article_files(
                [
                    asdict(a)
                    for a in envelope.article.assets
                    if a.kind == "supplementary"
                ],
                [asdict(d) for d in summary.diagnostics if d.kind == "supplement"],
            )
            return [
                {**detail, "size": file.stat.st_size}
                for detail in files
                if (
                    file := verified_media(
                        root, {**detail, "byte_count": detail["size"]}
                    )
                )
            ]
    files = []
    if envelope.supplementary and envelope.supplementary.identity_verified:
        for asset in envelope.supplementary.assets:
            key = _asset_key(asset)
            if not key or not asset.get("path"):
                continue
            if source := verified_media(root, asset):
                path, digest, size = source.path, source.sha256, source.stat.st_size
                if not size or asset.get("downloaded_bytes") not in (None, size):
                    continue
                files.append(
                    {
                        "source_url_sha256": key,
                        "path": str(path),
                        "sha256": digest,
                        "size": size,
                    }
                )
    return files


def supplementary_inventory(envelope, files):
    result = envelope.supplementary
    if result is None:
        assets = (
            [asdict(a) for a in envelope.article.assets if a.kind == "supplementary"]
            if envelope.article
            else []
        )
        requested = envelope.quality.asset_summary.profile == "all"
        discovery = "incomplete" if requested else "not_requested"
        failures = envelope.quality.asset_failures
    else:
        assets = result.assets
        discovery = result.discovery_status or (
            ("complete" if assets else "empty")
            if result.discovery_complete
            else "incomplete"
        )
        failures = result.asset_failures
    verified = {(f["source_url_sha256"], f["path"]): f for f in files}
    reasons: dict[str, set[str]] = {}
    for failure in failures:
        key = _asset_key(failure)
        if key and failure.get("reason"):
            reasons.setdefault(key, set()).add(failure["reason"])
    items = []
    structured = (
        result.structured_tables(
            envelope.article.object_registry if envelope.article else None
        )
        if result and result.operation == "download"
        else set()
    )
    for asset in assets:
        key = _asset_key(asset)
        item = {
            "name": asset.get("heading")
            or asset.get("filename_hint")
            or "Supplementary Material",
            "source_url_sha256": key or None,
        }
        path = asset.get("path")
        detail = verified.get((key, str(Path(path).resolve()))) if path else None
        if asset.get("object_id") in structured:
            item["status"] = "no_binary_required"
        elif detail:
            item.update(detail, status="verified")
        elif key in reasons:
            item.update(status="failed")
            if len(reasons[key]) == 1:
                item["reason"] = next(iter(reasons[key]))
        else:
            item["status"] = (
                "unverified"
                if path
                else "not_requested"
                if discovery == "not_requested"
                else "not_archived"
            )
            if asset.get("not_archived_reason"):
                item["reason"] = asset["not_archived_reason"]
        items.append(item)
    return {
        "discovery_status": discovery,
        "operation": result.operation if result else None,
        "identity_verified": result.identity_verified if result else None,
        "discovery_complete": result.discovery_complete if result else False,
        "discovered": len(items),
        "items": items,
    }


def supplementary_items(index, *, transfers=None, rejected=()):
    """Match each inventory claim to its own representation and file."""
    from ..models.objects import descriptors

    images = {a["object_id"]: a for a in descriptors(index)}
    files = {f["media_id"]: f for f in index["media_files"]}
    for obj in index["objects"]:
        item = obj.get("supplementary")
        if not item:
            continue
        if item.get("status") == "verified":
            reps = [
                r
                for r in obj["representations"]
                if r["selected"] and r["role"] in {"image", "attachment_file"}
            ]
            if len(reps) != 1 or obj["object_id"] in rejected:
                yield dict(
                    item, status="unverified", reason="object_binding_unverified"
                )
                continue
            rep = reps[0]
            file = files.get(rep["media_id"])
            image = images.get(obj["object_id"])
            if (
                obj["kind"] == "attachment"
                and file
                and (file.get("real_mime") or "").startswith("image/")
            ):
                from ..extraction.html.assets.media import verify_image_record

                image = dict(
                    rep["source_locator"], binding_status=rep["binding_status"]
                )
                verify_image_record(image, index.get("doi") or "")
            if (
                not file
                or item.get("object_id") != obj["object_id"]
                or rep["binding_status"] != "verified"
                or rep["suspected_reasons"]
                or (image and image["binding_status"] != "verified")
                or file["verification_status"] != "verified"
                or (file["path"], file["sha256"], file["byte_count"])
                != (item.get("path"), item.get("sha256"), item.get("size"))
            ):
                item = dict(
                    item, status="unverified", reason="object_binding_unverified"
                )
            elif transfers is not None and image:
                transfers[obj["object_id"]] = {
                    k: image[k]
                    for k in ("source_url", "download_url", "download_tier")
                    if image.get(k)
                }
                if file.get("real_mime"):
                    transfers[obj["object_id"]]["content_type"] = file["real_mime"]
        yield item


@dataclass
class SupplementaryArchive:
    root: Path
    files: dict[str, dict]

    @classmethod
    def load(cls, manifest, doi):
        manifest = manifest.expanduser().absolute()
        root, record = load_manifest(manifest)
        identity = record.acceptance.identity
        doi = normalize_doi(doi)
        if identity.status != "resolved" or normalize_doi(identity.doi) != doi:
            raise ValueError("Reuse manifest must identify the requested DOI.")
        if record.acceptance.target != "supplementary" and not (
            record.acceptance.asset.profile == "all" and record.acceptance.asset.audited
        ):
            raise ValueError(
                "Reuse requires a supplementary manifest or an audited all-assets paper manifest."
            )
        artifact = next(a for a in record.output_artifacts if a.kind == "object_index")
        index = verified_json(root, record, artifact)
        # Keep actual transfer evidence separate from the new source node.
        transfers: dict[str, dict] = {}
        files = [
            item
            for item in supplementary_items(
                index,
                transfers=transfers,
                rejected=rejected_bindings(root, record, index),
            )
            if item["status"] == "verified" and item.get("sha256") and item.get("size")
        ]
        proofs = asset_file_evidence(record, index)
        # A key associated with conflicting files is unsuitable for reuse.
        unique = {
            (f["source_url_sha256"], f["path"], f["sha256"]): dict(
                f, transfer=transfers.get(f["object_id"], {})
            )
            for f in files
            if f.get("scope") != "external"
            and f.get("source_url_sha256")
            and f.get("path")
            and proofs.get(f["path"]) == (f["size"], f["sha256"])
        }
        counts = Counter(k for k, _, _ in unique)
        return cls(root, {k: f for (k, _, _), f in unique.items() if counts[k] == 1})

    def select(self, assets, output_dir, store: ArtifactStore):
        keys = [_asset_key(asset) for asset in assets]
        counts = Counter(keys)
        pending, reused = [], []
        for asset, key in zip(assets, keys, strict=True):
            detail = self.files.get(key) if counts[key] == 1 else None
            if detail:
                candidate = {**asset, **detail.get("transfer", {})}
                if asset.get("kind") in {"figure", "table"} or (
                    candidate.get("content_type") or ""
                ).startswith("image/"):
                    from ..extraction.html.assets.media import image_binding

                    if image_binding(candidate) != "verified":
                        pending.append(asset)
                        continue
                target = self._publish(detail, output_dir, store)
                if target is not None:
                    reused.append({**candidate, "path": str(target)})
                    continue
            pending.append(asset)
        return pending, reused

    def _publish(self, detail, output_dir, store):
        digest = detail["sha256"]
        source = self.root / detail["path"]
        verified = verified_media(self.root, {**detail, "byte_count": detail["size"]})
        if verified is None:
            return None
        if source.is_relative_to(output_dir.resolve()):
            return verified.path
        directory = output_dir / "supplementary-reused" / digest
        if (
            directory.resolve()
            != output_dir.resolve() / "supplementary-reused" / digest
        ):
            return None
        try:
            return copy_verified_file(
                self.root,
                detail["path"],
                directory / source.name,
                size=detail.get("size"),
                sha256=digest,
                store=store,
            )
        except FileExistsError:
            return None
