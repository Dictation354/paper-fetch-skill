"""Verified image recovery from prior deliveries in the same output directory."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..extraction.html.assets.media import image_binding, same_locator
from ..publisher_identity import normalize_doi
from ..quality.assets import is_full_size, preview_asset_is_accepted
from ..targeted_assets import asset_urls, image_index
from ._scoped_fs import read_scoped_file
from .archive import ArchiveIndex, reuse_order
from .archive_reader import verified_json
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
        for record, _manifest in sorted(records, key=lambda row: reuse_order(row[0])):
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
                and a.scope == "archive"
                and a.verification_status == "verified"
                and a.size
                and a.sha256
            }
            for artifact in record.output_artifacts:
                if artifact.kind != "object_index":
                    continue
                try:
                    index = verified_json(self.archive.root, record, artifact)
                except ValueError:
                    continue
                if (
                    index.get("provider") != provider
                    or index.get("source_url") != source_url
                    or normalize_doi(index.get("doi")) != doi
                ):
                    continue
                from ..models.objects import descriptors

                for image in descriptors(index):
                    local = files.get(image.get("path"))
                    if (
                        not local
                        or not image.get("asset_id")
                        or image.get("binding_status") != "verified"
                        or image_binding(image, doi) != "verified"
                        or image.get("suspected_reasons")
                        or (image.get("downloaded_bytes"), image.get("sha256"))
                        != (local.size, local.sha256)
                    ):
                        continue
                    if not is_full_size(image.get("download_tier")) and (
                        self.require_full_size
                        or image.get("download_tier") != "preview"
                        or not preview_asset_is_accepted(image)
                    ):
                        continue
                    self.sources.setdefault(
                        (provider, doi, image["asset_id"]), []
                    ).append(
                        (
                            image,
                            local,
                            {
                                "run_id": str(record.run_id),
                                "record_id": str(record.record_id),
                                "index": record.index,
                                "object_index_sha256": artifact.sha256,
                            },
                        )
                    )

    def select(self, provider, doi, assets, directory: Path, store):
        pending, restored = [], []
        normalized_doi = normalize_doi(doi)
        for asset in assets:
            indexed = image_index([asset], article_identity=doi, provider=provider)
            matches = (
                self.sources.get((provider, normalized_doi, indexed[0]["asset_id"]), [])
                if indexed
                else []
            )
            urls = asset_urls(asset) if matches else set()
            for previous, artifact, manifest in matches:
                if (
                    previous["kind"] != asset.get("kind")
                    or not same_locator(previous.get("url"), asset.get("url"))
                    or previous.get("anchor_key") != asset.get("anchor_key")
                    or not urls
                    or not any(
                        same_locator(previous.get("download_url"), url) for url in urls
                    )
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
                    "binding_status": "verified",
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
                    **manifest,
                    "asset_id": previous["asset_id"],
                    "sha256": artifact.sha256,
                }
                break
            else:
                pending.append(asset)
        return pending, restored
