"""Replay one verified source into an independent run."""

from __future__ import annotations

import json
import os
import shlex
import sys
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, NoReturn

from ..config import build_runtime_env
from ..delivery._scoped_fs import copy_verified_file
from ..delivery.archive_reader import load_manifest, reading_owner
from ..delivery.contracts import (
    FetchExecutionOptions,
    FetchOutputPlan,
    OutputDirectoryError,
)
from ..delivery.manifest_io import (
    CliManifestAttempt,
    CliManifestBuildContext,
    _build_cli_manifest_record,
    _error_payload,
    prepare_output_dir,
)
from ..delivery.output import deliver_output
from ..delivery.receipts import run_receipt_directory, target_satisfied
from ..delivery.source_snapshot import read_source_snapshot
from ..extraction.html.assets.figures import extract_full_size_figure_image_url
from ..extraction.html.assets.media import (
    image_tier,
    media_conflict,
    same_locator,
    same_media,
)
from ..formula.convert import formula_runtime_env
from ..formula.paths import formula_env
from ..formula.validation import formula_validation_session
from ..http import HttpTransport
from ..manifest import (
    DEFAULT_MANIFEST_BUILDER_DEPENDENCIES,
    ManifestRecord,
    ManifestReextractedFrom,
)
from ..models.codec import trace_from_payload
from ..models.schema import FetchEnvelope, SupplementaryResult
from ..providers._replay import extract_source_payload
from ..providers.base import ProviderClient, ProviderFetchResult
from ..quality.access_boundary import check_payload_paywall
from ..runtime import RuntimeContext
from ..source_snapshot import SourceSnapshotBundle, sanitized_source
from ..targeted_assets import asset_urls, capture_asset_context, discover_content_images
from ..version import package_version
from ..workflow.fulltext import _validate_provider_result
from ..workflow.rendering import (
    apply_formula_diagnostics,
    build_fetch_envelope,
    finalize_article,
)
from .commands import ReextractCommand


class OfflineGuardTransport(HttpTransport):
    """Reject direct requests and surface attempts even if a parser handled the error."""

    attempted = False

    def reject(self, *args: Any, **kwargs: Any) -> NoReturn:
        self.attempted = True
        raise RuntimeError(
            "Network, browser and external opener access is disabled during reextract."
        )

    request = reject
    stream_to_file = reject


# Worker threads need the same process-wide restriction as the CLI thread.
_guard: OfflineGuardTransport | None = None


def _local_worker(command: list[str]) -> bool:
    """Allow only the existing local PDF and formula conversions."""
    if command == ["tesseract", "--list-langs"] or command[:3] == [
        sys.executable,
        "-m",
        "paper_fetch.providers._pdf_worker",
    ]:
        return True
    executable = Path(command[0]).stem
    env = formula_env()
    if executable == "texmath" or command[0] == env.get("TEXMATH_BIN"):
        return command[1:5] == ["-f", "mathml", "-t", "tex"] and command[5:] in (
            [],
            ["--inline"],
        )
    if executable == "java" and len(command) == 7:
        return (
            command[1] == "-cp"
            and command[3] == "net.sf.saxon.Transform"
            and command[4].startswith("-catalog:")
            and command[5].startswith("-xsl:")
            and command[6].startswith("-s:")
        )
    if len(command) == 2 and (
        executable == "node" or command[0] == env.get("MATHML_TO_LATEX_NODE_BIN")
    ):
        from ..formula.paths import (
            formula_tools_subpaths,
            mathml_to_latex_script_candidates,
            mathml_to_latex_worker_script_candidates,
        )

        return Path(command[1]) in [
            *mathml_to_latex_script_candidates(),
            *mathml_to_latex_worker_script_candidates(),
            *formula_tools_subpaths("tex_validation_worker.mjs"),
            Path(__file__).parents[1] / "resources/formula/tex_validation_worker.mjs",
        ]
    return False


def _offline_audit(event: str, args: tuple[Any, ...]) -> None:
    guard = _guard
    if guard is None:
        return
    if event in {"subprocess.Popen", "os.posix_spawn", "os.exec"}:
        argv = args[1]
        # CPython on Windows audits the command line after list2cmdline().
        command = (
            [arg.strip('"') for arg in shlex.split(argv, posix=False)]
            if isinstance(argv, str)
            else [os.fsdecode(arg) for arg in argv]
        )
        if not command or not _local_worker(command):
            guard.reject()
    if (
        event.startswith(("socket.", "urllib.", "webbrowser.", "os.startfile"))
        or event == "os.system"
    ):
        guard.reject()


# Only the CLI reextract handler imports this module. The hook is inactive outside
# the replay context, including subsequent online CLI calls in an embedded process.
sys.addaudithook(_offline_audit)


class _OfflineContext(RuntimeContext):
    def new_browser_context_for_runtime_config(self, config: Any) -> NoReturn:
        assert isinstance(self.transport, OfflineGuardTransport)
        self.transport.reject()


@contextmanager
def offline_context(directory: Path, options: FetchExecutionOptions):
    global _guard
    guard = OfflineGuardTransport()
    previous, _guard = _guard, guard
    try:
        with _OfflineContext(
            env={},
            transport=guard,
            download_dir=directory,
            asset_profile=options.asset_profile,
            artifact_mode=options.artifact_mode,
        ) as context:
            with (
                formula_runtime_env(build_runtime_env(formula_env())),
                formula_validation_session(new_document=True),
            ):
                yield context
            if guard.attempted:
                guard.reject()
    finally:
        _guard = previous
        guard.close()


def _replay_image(bundle, source, item):
    """Prove the actual transfer against the newly extracted source object."""
    requested = item.get("download_url") or item.get("source_url")
    final = item.get("source_url") or requested
    if (
        not requested
        or not same_media(requested, final)
        or media_conflict(source, requested, bundle.info["doi"])
        or item.get("binding_status") in {"ambiguous", "rejected"}
    ):
        return None
    fresh = dict(source)
    page = fresh.get("figure_page_url")
    if page:
        promote = None
        if bundle.info["provider"] == "springer":
            from ..providers._springer_dom import (
                promote_springer_media_url_to_full_size,
            )

            promote = promote_springer_media_url_to_full_size
        for viewer in bundle.info["parameters"].get("viewer_pages", ()):
            if viewer.get("name") and same_locator(viewer["requested_url"], page):
                original = extract_full_size_figure_image_url(
                    bundle.resources[viewer["name"]].decode(),
                    viewer["final_url"],
                    asset=dict(fresh, doi=bundle.info["doi"]),
                    promote=promote,
                )
                if original:
                    fresh["full_size_url"] = original
    if not any(same_locator(requested, ref) for ref in asset_urls(fresh)):
        return None
    tier = image_tier(fresh, requested, final)
    fresh.update(
        download_tier=tier,
        download_url=requested,
        source_url=final,
        binding_status="verified",
    )
    for field in (
        "width",
        "height",
        "content_type",
        "conversion",
        "capture_kind",
        "recovery_attempts",
        "final_fetcher",
    ):
        if field in item:
            fresh[field] = item[field]
    if tier == "preview":
        from ..quality.assets import preview_asset_is_accepted

        fresh["preview_accepted"] = preview_asset_is_accepted(fresh)
    return fresh


def _restore_assets(root, record, bundle, client, payload, context):
    files = {
        a.path: a
        for a in record.output_artifacts
        if a.kind == "local_asset" and a.scope == "archive"
    }
    restored, failures = [], []
    materials = (
        SupplementaryResult(**bundle.info["supplementary"])
        if "supplementary" in bundle.info
        else None
    )
    stored = bundle.info["asset_bindings"]
    if bundle.info["schema_version"] == 1:
        # Bind only the actual response locator. An old preview or viewer URL
        # alone does not prove that a downloaded file depicts its object.
        fresh = (
            discover_content_images(
                payload.content,
                provider=client.name,
                article_identity=bundle.info["doi"],
                client=client,
                context=context,
            )
            if bundle.info["representation"] != "pdf"
            else []
        )
        if materials:
            supplements = [
                a
                for a in payload.content.extracted_assets
                if a.get("kind") == "supplementary"
                or a.get("section") == "supplementary"
            ]
            materials = SupplementaryResult(
                operation=record.request.supplementary_operation,
                source_urls=[payload.content.source_url],
                identity_verified=True,
                discovery_complete=bool(supplements),
                discovery_status="complete" if supplements else "incomplete",
            )
            fresh = [
                a for a in fresh if a.get("section") != "supplementary"
            ] + supplements
        verified = []
        for obj in fresh:
            urls = asset_urls(obj)
            matches = [
                a
                for a in stored
                if a.get("path")
                and (a.get("source_url") or a.get("download_url")) in urls
                and a.get("download_url") in urls
            ]
            attached = bool(
                materials
                and (
                    obj.get("section") == "supplementary"
                    or obj.get("kind") == "supplementary"
                )
            )
            entry = dict(obj, attached=attached, urls=sorted(urls))
            if len(matches) == 1:
                old = matches[0]
                url = old["download_url"]
                tier = (
                    "full_size"
                    if url == obj.get("full_size_url")
                    else "preview"
                    if url == obj.get("preview_url")
                    else "unknown"
                )
                entry.update(
                    {k: old[k] for k in ("path", "size", "sha256")},
                    download_url=url,
                    download_tier=tier,
                )
            elif not attached:
                continue
            verified.append(entry)
        stored = verified
    images = []
    if bundle.info["representation"] != "pdf" and any(
        (i.get("path") and not i.get("attached"))
        or (i.get("attached") and i.get("kind") in {"figure", "table"})
        for i in stored
    ):
        images = discover_content_images(
            payload.content,
            provider=client.name,
            article_identity=bundle.info["doi"],
            client=client,
            context=context,
        )
    for item in stored:
        attached = item.get("attached")
        matches = []
        if not attached and (
            not item.get("path") or bundle.info["representation"] == "pdf"
        ):
            continue
        if not attached or item.get("kind") in {"figure", "table"}:
            matches = [
                img
                for img in images
                if img.get("kind") == item.get("kind")
                and (
                    img.get("anchor_key") == item.get("anchor_key")
                    if item.get("anchor_key")
                    else True
                )
                and (
                    item.get("anchor_key")
                    or any(
                        same_locator(a, b)
                        for a in asset_urls(img)
                        for b in item["urls"]
                    )
                )
            ]
            # Revision 49 indexed a whole-table bitmap as a child of its
            # layout table. Require the same source figure and image locator.
            if (
                not matches
                and client.name == "pnas"
                and item.get("parent_role") == "table_cell"
                and item.get("dom_id")
            ):
                matches = [
                    img
                    for img in images
                    if img.get("kind") == "table"
                    and not img.get("parent_role")
                    and img.get("anchor_key") == item.get("parent_anchor")
                    and img.get("dom_id") == item["dom_id"]
                    and img.get("url") == item.get("url")
                    and item.get("download_url") in asset_urls(img)
                ]
            if len(matches) != 1 and item.get("source_kind") != "arxiv_source":
                if attached and materials:
                    materials.asset_failures.append(
                        dict(
                            kind=item.get("kind"),
                            anchor_key=item.get("anchor_key"),
                            reason="media_identity_mismatch",
                        )
                    )
                continue
        asset = {
            k: v
            for k, v in item.items()
            if k not in {"path", "scope", "attached", "urls", "size", "sha256"}
        }
        if len(matches) == 1:
            asset = dict(matches[0])
            if item.get("path"):
                verified_image = _replay_image(bundle, asset, item)
                if verified_image is None:
                    failure = dict(asset, reason="media_identity_mismatch")
                    if attached and materials:
                        materials.assets.append(asset)
                        materials.asset_failures.append(failure)
                    else:
                        failures.append(failure)
                    continue
                asset = verified_image
        if item.get("path"):
            proof = files.get(item["path"])
            target = None
            if (
                proof
                and proof.verification_status == "verified"
                and proof.sha256 == item["sha256"]
                and proof.size == item["size"]
            ):
                target = copy_verified_file(
                    root,
                    proof.path,
                    context.download_dir
                    / "assets"
                    / proof.sha256
                    / Path(proof.path).name,
                    size=proof.size,
                    sha256=proof.sha256,
                    store=context.artifact_store,
                )
            if target is None:
                failure = dict(asset, reason="asset_verification_failed")
                if attached and materials:
                    materials.asset_failures.append(failure)
                else:
                    failures.append(failure)
            else:
                asset["path"] = str(target)
                asset["downloaded_bytes"] = item["size"]
        if attached and materials:
            materials.assets.append(asset)
        elif asset.get("path"):
            restored.append(asset)
    if materials:
        if client.name == "iop" and bundle.info["parameters"].get(
            "supplementary_pages"
        ):
            from ..providers.iop import replay_supplementary_pages

            replay_supplementary_pages(bundle, materials)
        restored.extend(a for a in materials.assets if a.get("path"))
    return restored, materials, failures


def _extract(
    root: Path,
    source: ManifestRecord,
    bundle: SourceSnapshotBundle,
    context: RuntimeContext,
    options: FetchExecutionOptions,
) -> FetchEnvelope:
    info = bundle.info
    client = context.get_clients().get(info["provider"])
    if not isinstance(client, ProviderClient):
        raise ValueError("Source provider is unavailable.")
    metadata = bundle.metadata
    payload = extract_source_payload(client, bundle, context)
    check_payload_paywall(payload, {**metadata, "doi": info["doi"]}, context=context)
    payload = client.ensure_html_markdown(payload, metadata, context=context)
    payload = client.validate_raw_payload_identity(info["doi"], metadata, payload)
    restored, materials, failures = _restore_assets(
        root, source, bundle, client, payload, context
    )
    article = client.to_article_model(
        metadata,
        payload,
        downloaded_assets=restored,
        asset_failures=failures,
        context=context,
    )
    article = client.finalize_fetch_result_article(article, raw_payload=payload)
    capture_asset_context(
        article,
        payload.content,
        provider=client.name,
        client=client,
        context=context,
        asset_failures=failures,
    )
    _validate_provider_result(
        ProviderFetchResult(
            provider=client.name, article=article, content=payload.content
        ),
        client.name,
        info["doi"],
        metadata,
        options.strategy,
    )
    article.acquisition = source.acceptance.provenance.acquisition
    assert context.artifact_store is not None
    context.artifact_store.audit_article_assets(
        article, asset_profile=options.asset_profile, asset_failures=failures
    )
    article = finalize_article(
        article,
        warnings=payload.warnings,
        trace=trace_from_payload([event.model_dump() for event in source.trace]),
    )
    apply_formula_diagnostics(article)
    envelope = build_fetch_envelope(
        article, modes={"article", "markdown"}, render=options.render
    )
    envelope.supplementary = materials
    # Older PNAS captures retained signed playback paths in the player DOM.
    if client.name == "pnas" and info["representation"] == "html" and bundle.primary:
        bundle = replace(
            bundle,
            primary=sanitized_source(bundle.primary, "html", info["charset"]),
        )
    envelope.__dict__["_source_snapshot"] = bundle.with_recovered_images(restored)
    return envelope


def _options(source: ManifestRecord, directory: Path) -> FetchExecutionOptions:
    parameters = source.request.parameters
    binding = source.delivery_binding
    profile = source.acceptance.asset.profile
    if profile == "unknown":
        raise ValueError("Missing source asset profile.")
    return FetchExecutionOptions(
        asset_profile=profile,
        artifact_mode=binding["artifact_mode"],
        require_local_body_assets=source.acceptance.asset.require_local_body_assets,
        require_full_size_body_assets=source.acceptance.asset.require_full_size_body_assets,
        save_source_snapshot=True,
        **parameters["render"],
        output_plan=FetchOutputPlan(
            output_dir=directory, output_format=binding["format"]
        ),
    )


def run_reextract(command: ReextractCommand) -> int:
    deps = DEFAULT_MANIFEST_BUILDER_DEPENDENCIES
    started = deps.clock()
    try:
        root, source = load_manifest(command.manifest, source_only=True)
        bundle, digest = read_source_snapshot(root, source, allow_legacy=True)
        owner = reading_owner(root, source, source_only=True)
        directory = command.output_dir.expanduser().resolve()
        options = _options(source, directory)
        prepare_output_dir(directory)
        build = CliManifestBuildContext(
            options,
            directory,
            deps.uuid_factory(),
            package_version(),
            deps,
            lambda line: print(line, end=""),
        )
        destination = run_receipt_directory(directory, build.run_id) / "1"
        destination.mkdir(parents=True, exist_ok=False)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        OutputDirectoryError,
    ) as exc:
        sys.stderr.write(json.dumps(_error_payload(exc), ensure_ascii=False) + "\n")
        return 1
    query = source.request.query
    origin = ManifestReextractedFrom(
        run_id=owner.run_id,
        record_id=owner.record_id,
        snapshot_sha256=digest,
        extraction_revision=owner.extraction_revision,
        overall=owner.acceptance.overall,
    )
    result = error = None
    try:
        with offline_context(destination, options) as context:
            envelope = _extract(root, source, bundle, context, options)
            result = deliver_output(
                options,
                envelope,
                query=query,
                output_dir=directory,
                context=context,
                delivery_dir=destination,
                deps=deps,
                archive_index=None,
                emit=sys.stdout.write,
                reextract=True,
            )
    except Exception as exc:  # noqa: BLE001 - keep failed extraction attempts for comparison
        error = exc
        result = None
    record = _build_cli_manifest_record(
        build,
        CliManifestAttempt(1, query, started, deps.clock()),
        result=result,
        error=error,
        reextracted_from=origin,
        acquired_at=owner.acquired_at,
    )
    return int(not target_satisfied(record))
