"""Verified image recovery from prior deliveries in the same output directory."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..extraction.html.assets.media import image_binding, same_locator
from ..publisher_identity import normalize_doi
from ..quality.assets import is_full_size, preview_asset_is_accepted
from ..quality.media import verified_media
from ..targeted_assets import asset_urls
from .archive import ArchiveIndex, reuse_order
from .archive_reader import rejected_bindings, verified_json, verify_reading_contract
from .lookup import accepted_reading


@dataclass
class ImageReuse:
    archive: ArchiveIndex
    require_full_size: bool
    sources: dict = field(default_factory=dict)

    def prepare(self, doi, provider, source, source_url):
        self.sources.clear()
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
                    if conflict:
                        verify_reading_contract(self.archive.root, record)
                    index = verified_json(self.archive.root, record, artifact)
                    rejected = rejected_bindings(self.archive.root, record, index)
                except (ValueError, KeyError, TypeError, AttributeError):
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
                        or not image.get("object_id")
                        or not image.get("representation_id")
                        or image["object_id"] in rejected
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
                    key = (
                        provider,
                        doi,
                        image["object_id"],
                        image["representation_id"],
                    )
                    self.sources.setdefault(key, []).append(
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
            registered = (
                provider,
                normalized_doi,
                asset.get("object_id"),
                asset.get("representation_id"),
            )
            matches = self.sources.get(registered, ())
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
                opened = verified_media(
                    self.archive.root,
                    {
                        **previous,
                        "path": artifact.path,
                        "downloaded_bytes": artifact.size,
                        "sha256": artifact.sha256,
                    },
                    collect=True,
                )
                if opened is None:
                    continue
                path = directory / artifact.sha256 / opened.path.name
                resolved = path.resolve()
                if resolved != path.absolute() or not resolved.is_relative_to(
                    self.archive.root.resolve()
                ):
                    continue
                store.write_bytes_file(path, opened.body)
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
                record["reused_from"] = {
                    **manifest,
                    "asset_id": previous["object_id"],
                    "sha256": artifact.sha256,
                }
                restored.append(record)
                break
            else:
                pending.append(asset)
        return pending, restored
