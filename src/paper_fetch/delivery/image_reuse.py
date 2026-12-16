"""Verified image recovery from prior deliveries in the same output directory."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..publisher_identity import normalize_doi
from ..targeted_assets import asset_urls, image_index
from ._scoped_fs import read_scoped_file
from .archive import ArchiveIndex
from .batch_resume import _verified_json
from .lookup import accepted_reading


@dataclass
class ImageReuse:
    archive: ArchiveIndex
    require_full_size: bool
    sources: dict = field(default_factory=dict)
    reused: dict = field(default_factory=dict)

    def prepare(self, doi, provider, source, source_url):
        self.sources.clear()
        self.reused.clear()
        doi = normalize_doi(doi)
        if not doi:
            return
        records = self.archive.candidates(doi=doi)
        for record, manifest in sorted(
            records, key=lambda row: row[0].completed_at, reverse=True
        ):
            report = record.acceptance
            conflict = (
                record.error is not None
                and record.error.status == "output_conflict"
                and report.fetch.status == "ok"
                and report.content.has_fulltext
            )
            if (
                (not accepted_reading(record) and not conflict)
                or report.target != "paper"
                or report.identity.status != "resolved"
                or normalize_doi(report.identity.doi) != doi
                or (
                    report.identity.expected_doi
                    and normalize_doi(report.identity.expected_doi) != doi
                )
                or report.provenance.source != source
            ):
                continue
            files = {
                a.path: a
                for a in record.output_artifacts
                if a.kind == "local_asset"
                and a.verification_status == "verified"
                and a.size
                and a.sha256
            }
            for artifact in record.output_artifacts:
                if artifact.kind != "image_index":
                    continue
                try:
                    index = _verified_json(self.archive.root, artifact)
                except ValueError:
                    continue
                if (
                    index.get("provider") != provider
                    or index.get("source_url") != source_url
                    or normalize_doi(index.get("doi")) != doi
                ):
                    continue
                for image in index.get("assets", []):
                    local = files.get(image.get("path"))
                    if not local or not image.get("asset_id"):
                        continue
                    if image.get("download_tier") != "full_size" and (
                        self.require_full_size
                        or image.get("download_tier") != "preview"
                        or str(image.get("preview_accepted")).lower() != "true"
                    ):
                        continue
                    self.sources.setdefault(
                        (provider, doi, image["asset_id"]), []
                    ).append((image, local, manifest))

    def select(self, provider, doi, assets, directory: Path, store):
        pending, restored = [], []
        normalized_doi = normalize_doi(doi)
        for asset in assets:
            indexed = image_index([asset], article_identity=doi)
            matches = (
                self.sources.get((provider, normalized_doi, indexed[0]["asset_id"]), [])
                if indexed
                else []
            )
            urls = asset_urls(asset) if matches else set()
            for previous, artifact, manifest in matches:
                if (
                    previous["kind"] != asset.get("kind")
                    or previous.get("url") != asset.get("url")
                    or previous.get("anchor_key") != asset.get("anchor_key")
                    or not urls
                    or not urls <= asset_urls(previous)
                    or previous.get("download_url") not in urls
                ):
                    continue
                opened = read_scoped_file(
                    self.archive.root,
                    artifact.path,
                    expected_size=artifact.size,
                    expected_sha256=artifact.sha256,
                )
                if opened is None:
                    continue
                path = directory / artifact.sha256 / opened[0].name
                resolved = path.resolve()
                if resolved != path.absolute() or not resolved.is_relative_to(
                    self.archive.root.resolve()
                ):
                    continue
                store.write_bytes_file(path, opened[1])
                record = {
                    **asset,
                    "path": str(path),
                    "final_fetcher": "archive",
                    "downloaded_bytes": artifact.size,
                }
                for key in (
                    "download_url",
                    "original_url",
                    "source_url",
                    "download_tier",
                    "preview_accepted",
                    "width",
                    "height",
                    "content_type",
                ):
                    if key in previous:
                        record[key] = previous[key]
                restored.append(record)
                self.reused[str(path)] = {
                    "manifest_path": str(manifest),
                    "asset_id": previous["asset_id"],
                    "sha256": artifact.sha256,
                }
                break
            else:
                pending.append(asset)
        return pending, restored
