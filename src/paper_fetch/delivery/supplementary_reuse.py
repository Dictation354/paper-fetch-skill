"""Verify archived supplementary files against the current publisher inventory."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..artifacts import ArtifactStore
from ..http.cache import redact_url_for_cache
from ..manifest import parse_manifest_record
from ..publisher_identity import normalize_doi
from ._scoped_fs import _scoped_file, read_scoped_file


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
        item["path"]: item["sha256"]
        for item in diagnostics
        if item.get("kind") == "supplement"
        and item.get("status") == "available"
        and item.get("path")
        and item.get("sha256")
    }
    return [
        {
            "source_url_sha256": key,
            "path": asset["path"],
            "sha256": verified[asset["path"]],
        }
        for asset in assets
        if asset.get("kind") == "supplementary"
        and asset.get("path") in verified
        and (key := _asset_key(asset))
    ]


def supplementary_file_details(envelope, root):
    if envelope.supplementary is None and envelope.article:
        summary = envelope.article.quality.asset_summary
        if summary.audited and summary.profile == "all":
            return _article_files(
                [
                    asdict(a)
                    for a in envelope.article.assets
                    if a.kind == "supplementary"
                ],
                [asdict(d) for d in summary.diagnostics if d.kind == "supplement"],
            )
    files = []
    if envelope.supplementary and envelope.supplementary.identity_verified:
        for asset in envelope.supplementary.assets:
            key = _asset_key(asset)
            if not key or not asset.get("path"):
                continue
            path = _scoped_file(root, asset["path"])
            if path is not None:
                with path.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                files.append(
                    {"source_url_sha256": key, "path": str(path), "sha256": digest}
                )
    return files


@dataclass
class SupplementaryArchive:
    root: Path
    files: dict[str, dict]

    @classmethod
    def load(cls, manifest, doi):
        manifest = manifest.expanduser().absolute()
        payload = json.loads(manifest.read_bytes())
        record = parse_manifest_record(payload)
        identity = record.acceptance.identity
        if identity.status != "resolved" or normalize_doi(
            identity.doi
        ) != normalize_doi(doi):
            raise ValueError("Reuse manifest must identify the requested DOI.")
        if record.acceptance.target != "supplementary" and not (
            record.acceptance.asset.profile == "all" and record.acceptance.asset.audited
        ):
            raise ValueError(
                "Reuse requires a supplementary manifest or an audited all-assets paper manifest."
            )
        root = next(
            (p.parent for p in manifest.parents if p.name == ".paper-fetch-results"),
            manifest.parent,
        )
        # --manifest can write an additional copy outside the output directory.
        recorded_dir = record.request.parameters.get("output_dir")
        if root == manifest.parent and isinstance(recorded_dir, str):
            canonical = (
                Path(".paper-fetch-results")
                / str(record.run_id)
                / str(record.index)
                / "manifest.json"
            )
            saved = read_scoped_file(Path(recorded_dir), str(canonical))
            if saved and json.loads(saved[1]) == payload:
                root = Path(recorded_dir)
        files = []
        for artifact in record.output_artifacts:
            if (
                artifact.kind not in {"diagnostic", "primary_json", "primary_both"}
                or artifact.verification_status != "verified"
            ):
                continue
            if (
                artifact.kind == "diagnostic"
                and Path(artifact.path).name != "diagnostics.json"
            ):
                continue
            data = read_scoped_file(
                root,
                artifact.path,
                expected_size=artifact.size,
                expected_sha256=artifact.sha256,
            )
            if data is None:
                continue
            payload = json.loads(data[1])
            if artifact.kind == "diagnostic":
                files.extend(
                    payload.get("diagnostics", {}).get("supplementary_files", [])
                )
            elif record.acceptance.target == "paper":
                article = payload.get("article", payload)
                summary = article.get("quality", {}).get("asset_summary", {})
                if normalize_doi(article.get("doi")) == normalize_doi(
                    doi
                ) and summary.get("audited"):
                    files.extend(
                        _article_files(
                            article.get("assets", []), summary.get("diagnostics", [])
                        )
                    )
        # A key associated with conflicting files is unsuitable for reuse.
        unique = {
            (f["source_url_sha256"], f["path"], f["sha256"]): f
            for f in files
            if f.get("source_url_sha256") and f.get("path") and f.get("sha256")
        }
        counts = Counter(k for k, _, _ in unique)
        return cls(root, {k: f for (k, _, _), f in unique.items() if counts[k] == 1})

    def select(self, assets, output_dir, store: ArtifactStore):
        keys = [_asset_key(asset) for asset in assets]
        counts = Counter(keys)
        pending, reused = [], []
        for asset, key in zip(assets, keys, strict=True):
            detail = self.files.get(key) if counts[key] == 1 else None
            source = _scoped_file(self.root, detail["path"]) if detail else None
            if source is not None and detail is not None:
                target = self._verify_file(source, detail["sha256"], output_dir, store)
                if target is not None:
                    reused.append({**asset, "path": str(target)})
                    continue
            pending.append(asset)
        return pending, reused

    @staticmethod
    def _verify_file(source, digest, output_dir, store):
        if source.is_relative_to(output_dir.resolve()):
            with source.open("rb") as stream:
                return (
                    source
                    if hashlib.file_digest(stream, "sha256").hexdigest() == digest
                    else None
                )
        # Verify the staged bytes before publishing a copy into the new archive.
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            return None
        directory = output_dir / "supplementary-reused" / digest
        if (
            directory.resolve()
            != output_dir.resolve() / "supplementary-reused" / digest
        ):
            return None
        directory.mkdir(parents=True, exist_ok=True)
        staged = None
        try:
            with (
                source.open("rb") as src,
                NamedTemporaryFile(dir=directory, delete=False) as dst,
            ):
                staged = Path(dst.name)
                checksum = hashlib.sha256()
                while chunk := src.read(1024 * 1024):
                    checksum.update(chunk)
                    dst.write(chunk)
            if checksum.hexdigest() != digest:
                return None
            target = directory / source.name
            if target.is_symlink():
                return None
            try:
                return store.publish_staged_file(staged, target, overwrite=False)
            except FileExistsError:
                return None
        finally:
            if staged is not None:
                staged.unlink(missing_ok=True)
