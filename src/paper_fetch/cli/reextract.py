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

from .._scoped_fs import copy_verified_file
from ..config import build_runtime_env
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
from ..source_snapshot import SourceInputs, SourceSnapshotBundle
from ..targeted_assets import asset_urls, capture_asset_context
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
            if viewer.get("name") in bundle.resources and same_locator(
                viewer["requested_url"], page
            ):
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


def _candidate_binding(bundle, source, item):
    """Historical locators are candidates, never new object declarations."""
    requested = item.get("download_url") or item.get("source_url")
    if not requested or item.get("binding_status") in {"ambiguous", "rejected"}:
        return None
    if bundle.info["provider"] == "arxiv" and item.get("source_kind") in {
        "arxiv_source",
        "arxiv_inline_svg",
    }:
        from ..providers._arxiv_source_assets import replay_graphic

        return replay_graphic(bundle.info, source, item)
    if source.get("kind") not in {"supplementary", "source_data"}:
        return _replay_image(bundle, source, item)
    if not any(same_locator(requested, ref) for ref in asset_urls(source)):
        return None
    return dict(
        source,
        download_url=requested,
        source_url=item.get("source_url") or requested,
        content_type=item.get("content_type"),
        binding_status="verified",
    )


def _rediscover_materials(bundle, client, payload, operation):
    """Rebuild the requested inventory using the current source controls."""
    from ..provider_catalog import provider_supports_supplementary

    if not operation or not provider_supports_supplementary(client.name):
        return None
    inputs = payload.content.source_inputs
    result = SupplementaryResult(
        operation=operation,
        identity_verified=True,
        source_urls=[payload.content.source_url],
    )
    registry = inputs.sources.registry if inputs else None
    params = bundle.info["parameters"]
    if client.name == "iop" and params.get("supplementary_pages"):
        from ..providers.iop import replay_supplementary_pages

        replay_supplementary_pages(bundle, result, inputs=inputs)
        if registry:
            registry.declare(result.assets)
    if client.name == "arxiv" and inputs is not None:
        from ..providers._arxiv_ancillary import discover_arxiv_ancillary_assets

        _, discovery = discover_arxiv_ancillary_assets(
            None,
            params["arxiv_id"],
            user_agent="",
            context=None,
            inputs=inputs,
            abstract=inputs.sources.roots.get("subresources/arxiv-abstract.html"),
            retained=bundle.resources,
        )
        result.discovery_failures.extend(discovery["asset_failures"])
        if registry:
            registry.declare(discovery["assets"])
    if registry is None or not inputs or not inputs.sources.ledgers:
        result.discovery_failures.append(
            {"kind": "supplementary", "reason": "source_unavailable"}
        )
    else:
        entries = [e for group in inputs.sources.attachments.values() for e in group]
        result.assets = [
            row
            for row in registry.asset_rows()
            if row.get("section") == "supplementary"
            and not row.get("parent_role")
            and row.get("kind") in {"supplementary", "source_data", "figure", "table"}
            and not any(
                o["source"]["role"] == "accepted_manuscript"
                for o in row.get("origins", ())
            )
        ]
        if client.name == "frontiers" and bundle.info["representation"] == "xml":
            from ..providers._frontiers_assets import replay_frontiers_supplementary

            result.assets, failures = replay_frontiers_supplementary(
                result.assets, bundle.info["doi"], bundle.resources
            )
            result.discovery_failures.extend(failures)
        if (
            any(not e.targets for e in entries)
            or any(
                e.source.role == "index"
                and not any(
                    r.parent == e.source for r in inputs.sources.resources.values()
                )
                for e in entries
            )
            or (
                client.name == "ieee"
                and params.get("multimedia_url")
                and not bundle.resources.get("multimedia.json")
            )
        ):
            result.discovery_failures.append(
                {"kind": "supplementary", "reason": "source_entry_missing"}
            )
        if entries and all(e.source.role == "peer_review" for e in entries):
            result.discovery_status = "peer_review_only"
        for row in result.assets:
            if row["kind"] == "source_data":
                row["kind"] = "supplementary"
            elif (
                client.name == "springer"
                and row["kind"] == "table"
                and row.get("figure_page_url")
                and not row.get("url")
            ):
                # The viewer identifies the material even without a binary.
                row["source_url"] = row["figure_page_url"]
    result.discovery_complete = not result.discovery_failures
    if not result.discovery_complete:
        result.discovery_status = "incomplete"
    elif not result.discovery_status:
        result.discovery_status = "complete" if result.assets else "empty"
    return result


def _restore_assets(root, record, bundle, client, payload, context):
    from ..quality.media import verified_media

    profile = context.asset_profile
    if profile == "none":
        return [], None, []
    materials = _rediscover_materials(
        bundle,
        client,
        payload,
        record.request.supplementary_operation if profile == "all" else None,
    )
    if context.download_profile == "none":
        return [], materials, []
    supplement = {a["object_id"]: a for a in materials.assets} if materials else {}
    files = {
        a.path: a
        for a in record.output_artifacts
        if a.kind == "local_asset"
        and a.scope == "archive"
        and a.verification_status == "verified"
    }
    old = [row for row in bundle.info.get("asset_bindings", ()) if row.get("path")]
    inputs = payload.content.source_inputs
    registry = inputs.sources.registry if inputs else None
    current = registry.asset_rows() if registry is not None else []
    restored, failures = [], []
    copied = {}
    for source in current:
        if source.get("section") in {"supplementary", "appendix"} and profile != "all":
            continue
        attached = supplement.get(source.get("object_id"))
        if attached is not None and materials.operation == "index":
            continue
        if source.get("no_binary_required") and not source.get("url"):
            if attached is not None:
                attached["archive_state"] = "structured"
            continue
        if (
            not asset_urls(source)
            and source.get("viewer_status") != "failed"
            and source.get("source_kind") != "arxiv_source"
        ):
            continue
        candidates = {}
        reason = (
            "viewer_unavailable"
            if source.get("viewer_status") == "failed"
            else "asset_not_archived"
        )
        for item in old:
            expected = source["kind"]
            actual = item.get("kind")
            if actual != expected and not (
                expected == "source_data"
                and actual == "supplementary"
                or client.name == "pnas"
                and expected == "table"
                and item.get("parent_role") == "table_cell"
            ):
                continue
            if not (asset := _candidate_binding(bundle, source, item)):
                if source.get("object_id") and source["object_id"] == item.get(
                    "object_id"
                ):
                    reason = "media_identity_mismatch"
                continue
            proof = files.get(item["path"])
            if (
                not proof
                or (proof.size, proof.sha256) != (item.get("size"), item.get("sha256"))
                or not proof.sha256
            ):
                reason = "asset_verification_failed"
                continue
            evidence = dict(item, kind=source["kind"], downloaded_bytes=proof.size)
            if asset.get("source_kind") == "arxiv_inline_svg":
                evidence["url"] = asset["url"]
            if not verified_media(root, evidence):
                reason = "asset_verification_failed"
                continue
            # The source locator and the file were already verified above.
            # Prefer the object's own filename among identical copies only.
            # Different digests at the same locator remain a conflict.
            if proof.sha256 not in candidates or (
                source.get("object_id") and source["object_id"] == item.get("object_id")
            ):
                candidates[proof.sha256] = (proof, asset)
        if len(candidates) == 1:
            digest, (proof, asset) = next(iter(candidates.items()))
            if proof.path not in copied:
                copied[proof.path] = copy_verified_file(
                    root,
                    proof.path,
                    context.download_dir / "assets" / digest / Path(proof.path).name,
                    size=proof.size,
                    sha256=digest,
                    store=context.artifact_store,
                )
            if target := copied[proof.path]:
                asset.update(
                    path=str(target), downloaded_bytes=proof.size, sha256=digest
                )
                restored.append(asset)
                if attached is not None:
                    attached.update(asset, kind=attached["kind"])
                continue
            reason = "asset_verification_failed"
        if len(candidates) > 1:
            reason = "media_identity_mismatch"
        failure = dict(
            kind=source["kind"],
            section=source.get("section"),
            object_id=source.get("object_id"),
            source_anchor=source.get("source_anchor"),
            reason=reason,
        )
        if attached is not None:
            if reason == "viewer_unavailable" and attached.get("source_url"):
                failure["source_url"] = attached["source_url"]
            attached.update(archive_state="not_archived", not_archived_reason=reason)
            materials.asset_failures.append(failure)
        failures.append(failure)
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
    from ..workflow.acceptance.source_audit import verify_article_sources

    if materials is not None:
        materials.strip_transfer_credentials()
    verify_article_sources(payload.content, article, materials)
    capture_asset_context(article, payload.content, provider=client.name)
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
    # Sanitize every verified imported resource with the current rules. Historical
    # reports and asset bindings cannot grant current replay capabilities.
    retained = payload.content.source_inputs or SourceInputs()
    replay_input = replace(
        payload.content,
        source_inputs=SourceInputs(
            primary=bundle.primary,
            parameters={**info["parameters"], **retained.parameters},
            resources=bundle.resources,
            sources=retained.sources,
        ),
    )
    from ..workflow.acceptance.source_coverage import bind_snapshot

    saved = SourceSnapshotBundle.capture(
        client.name, info["doi"], metadata, replay_input
    )
    bind_snapshot(
        replay_input,
        saved.with_recovered_images(restored),
        target=envelope,
        evidence=article.source_evidence,
    )
    return envelope


def _options(source: ManifestRecord, directory: Path) -> FetchExecutionOptions:
    parameters = source.request.parameters
    binding = source.delivery_binding
    # An index has no binary audit scope. Its discovery/display scope is still
    # the requested strategy, including an explicit --asset-profile all.
    profile = parameters["strategy"]["asset_profile"]
    if profile not in {"none", "body", "all"}:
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
