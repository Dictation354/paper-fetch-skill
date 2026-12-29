"""Argument parser construction and conversion to typed CLI commands."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path
from typing import Literal, cast
from uuid import UUID

from ..artifacts import ArtifactMode
from ..auth import browser_auth_provider_names
from ..catalog_payload import canonical_provider_hint
from ..delivery.contracts import (
    FetchExecutionOptions,
    FetchOutputPlan,
    FetchTarget,
    IncludeRefsMode,
    OutputFormat,
    PresetName,
    ProgressMode,
)
from ..diagnostics import provider_status_group_names
from ..models.schema import AssetProfile, MaxTokensMode
from ..provider_catalog import browser_preflight_provider_names, provider_names
from ..publisher_identity import DOI_PATTERN, SICI_DOI_PATTERN, normalize_doi
from ..version import package_version
from ..workflow.batch_runner import MAX_BATCH_WORKERS, MIN_BATCH_WORKERS
from .commands import (
    AuthCommand,
    BatchFetchCommand,
    BrowserPreflightCommand,
    CliCommand,
    CliUsageError,
    DoctorCommand,
    FetchAssetsCommand,
    LookupCommand,
    ReextractCommand,
    ResolutionCommand,
    ResolutionMode,
    SingleFetchCommand,
    UpdateCommand,
)

_FETCH_EXAMPLES = """
Examples:
  paper-fetch fetch 10.5194/gmd-15-1875-2022 --output-dir ./papers
  paper-fetch fetch --query-file dois.txt --output-dir ./papers
  paper-fetch fetch --query 10.5194/gmd-15-1875-2022 --output-dir ./papers"""

_BATCH_CONCURRENCY_HELP = (
    "Maximum concurrent papers for --query-file "
    f"({MIN_BATCH_WORKERS}-{MAX_BATCH_WORKERS}, default %(default)s)."
)


def parse_max_tokens(value: str) -> MaxTokensMode:
    normalized = value.strip().lower()
    if normalized == "full_text":
        return "full_text"
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "max_tokens must be a positive integer or 'full_text'."
        ) from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("max_tokens must be greater than 0.")
    return parsed


def parse_batch_concurrency(value: str) -> int:
    message = (
        f"batch-concurrency must be an integer from {MIN_BATCH_WORKERS} "
        f"to {MAX_BATCH_WORKERS}."
    )
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(message) from exc
    if not MIN_BATCH_WORKERS <= parsed <= MAX_BATCH_WORKERS:
        raise argparse.ArgumentTypeError(message)
    return parsed


def parse_positive_int_arg(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("value must be a positive integer.") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("value must be a positive integer.")
    return parsed


def _read_indexed_query_file(path: Path) -> list[tuple[int, str]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ValueError(f"could not read query file {path}: {exc}") from exc

    queries = []
    for index, line in enumerate(lines, 1):
        query = line.strip()
        if not query or query.startswith("#"):
            continue
        queries.append((index, query))
    if not queries:
        raise ValueError(
            "query file did not contain any queries after filtering blank lines and comments."
        )
    return queries


def read_query_file(path: Path) -> list[str]:
    return [query for _, query in _read_indexed_query_file(path)]


def load_query_file(path: str, *, command: str) -> tuple[str, ...]:
    try:
        return tuple(read_query_file(Path(path)))
    except ValueError as exc:
        raise CliUsageError(str(exc), command=command) from exc


def _doctor_provider(value: str) -> str:
    if value in provider_names():
        return value
    hint = canonical_provider_hint(value)
    raise argparse.ArgumentTypeError(
        f"unknown provider {value!r}."
        + (f" Use {hint!r}." if hint else " Use doctor --catalog.")
    )


def _is_doi(value: str) -> bool:
    return bool(DOI_PATTERN.fullmatch(value) or SICI_DOI_PATTERN.fullmatch(value))


def _positional_doi(value: str) -> str:
    if not _is_doi(value):
        raise argparse.ArgumentTypeError(
            "expected a DOI. Use --query for URLs or titles"
        )
    return value


class _SingleFetchQuery(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if option_string == "--doi":
            parser.error("use fetch --query <DOI> to fetch a paper by DOI")
        if getattr(namespace, self.dest, None) is not None:
            parser.error(
                f"fetch accepts {option_string} once. Use --query-file for multiple papers"
            )
        setattr(namespace, self.dest, values)


def _add_fetch_arguments(parser: argparse.ArgumentParser) -> None:
    """Register fetch flags directly on the fetch subparser."""

    parser.add_argument(
        "--progress",
        choices=("auto", "text", "jsonl", "none"),
        default="auto",
        help="Progress on stderr: auto shows text on a terminal; jsonl uses protocol 1.",
    )
    parser.add_argument(
        "--control-stdin",
        action="store_true",
        default=False,
        help="Read cooperative pause and cancellation commands from stdin (requires --progress jsonl).",
    )
    parser.add_argument(
        "--preset",
        choices=("temporary_read", "archive"),
        default="temporary_read",
        help="Fill omitted options for temporary reading or text archiving.",
    )
    query_group = parser.add_mutually_exclusive_group()
    query_group.add_argument(
        "positional_doi",
        metavar="DOI",
        nargs="?",
        type=_positional_doi,
        help="Single DOI shorthand for --query DOI.",
    )
    query_group.add_argument(
        "--query",
        action=_SingleFetchQuery,
        default=None,
        help="DOI, paper landing URL, or title query",
    )
    parser.add_argument("--doi", action=_SingleFetchQuery, help=argparse.SUPPRESS)
    parser.add_argument(
        "--reuse-existing",
        action="store_true",
        help=(
            "For single or batch papers, reuse a verified delivery in --output-dir "
            "when the DOI and output settings match. Fetch only missing items."
        ),
    )
    parser.add_argument(
        "--reuse-manifest",
        type=Path,
        help="Reuse verified supplementary files from a previous manifest for the same DOI.",
    )
    query_group.add_argument(
        "--query-file",
        action=_SingleFetchQuery,
        default=None,
        help="Batch mode: read one DOI, paper landing URL, or title query per line.",
    )
    parser.add_argument(
        "--batch-concurrency",
        type=parse_batch_concurrency,
        default=1,
        help=_BATCH_CONCURRENCY_HELP,
    )
    parser.add_argument(
        "--stop-after-denials",
        type=parse_positive_int_arg,
        metavar="N",
        help="Pause a publisher after N consecutive access denials.",
    )
    parser.add_argument(
        "--batch-summary",
        type=Path,
        help="Write final batch counts and repair paths as JSON.",
    )
    parser.add_argument(
        "--batch-results",
        default=None,
        help="JSONL summary path for --query-file batch mode. Defaults to <output-dir>/batch-results.<run_id>.jsonl.",
    )
    parser.add_argument(
        "--resume-run",
        type=UUID,
        metavar="UUID",
        help="Reuse verified results of this run from the same --output-dir in batch mode.",
    )
    parser.add_argument(
        "--manifest",
        default=None,
        help=(
            "Additional single-paper schema-v4 manifest path. Every result also has an independent manifest; batch mode uses --batch-results."
        ),
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        default=False,
        help="Allow replacement of existing final outputs and batch results.",
    )
    parser.add_argument(
        "--format",
        choices=("markdown", "json", "both"),
        default=None,
        help=(
            "Serialization format for stdout, --output, or the default file under --output-dir "
            "when --output is omitted (default: markdown)."
        ),
    )
    parser.add_argument(
        "--output",
        default=None,
        help=(
            "Export the paper in --format (default: markdown). Use - for body stdout. "
            "To save the JSON receipt, omit --output and redirect stdout to receipt.json."
        ),
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help=(
            "Persistent directory for results and assets. By default, paper fetches without --output try a fresh "
            "fetch before falling back to a verified, higher-grade delivery in this directory."
        ),
    )
    parser.add_argument(
        "--artifact-mode",
        choices=("markdown-assets", "all", "none"),
        default=None,
        help=(
            "Controls local artifact retention. markdown-assets saves Markdown plus assets from "
            "--asset-profile and keeps PDF fallback sources; all also saves a source snapshot and provider/cache "
            "artifacts; none disables provider artifacts and assets (preset default: none)."
        ),
    )
    parser.add_argument(
        "--save-source-snapshot",
        action="store_true",
        help="Retain the selected paper source for offline reextract. Does not enable image or supplementary downloads.",
    )
    parser.add_argument(
        "--save-markdown",
        action="store_true",
        default=False,
        help=(
            "Save a separate Markdown copy of the full text in the output directory. "
            "Default file delivery already includes readable Markdown at body_path."
        ),
    )
    parser.add_argument(
        "--include-refs",
        choices=("none", "top10", "all"),
        default=None,
        help="Reference rendering mode for Markdown output (default: all).",
    )
    parser.add_argument(
        "--target",
        choices=("paper", "supplementary"),
        default="paper",
        help=(
            "Fetch the paper (default) or independently retrieve supplementary materials. "
            "Only the supplementary target downloads attachments by default."
        ),
    )
    parser.add_argument(
        "--asset-profile",
        choices=("none", "body", "all"),
        default=None,
        help=(
            "Local content asset scope: none skips asset downloads, body saves body "
            "figures/tables/formula images. Use all to download supplementary materials "
            "alongside the paper (default for the paper target: none)."
        ),
    )
    parser.add_argument(
        "--require-local-body-assets",
        action="store_true",
        default=False,
        help=(
            "Degrade acceptance unless every discovered body asset is archived "
            "locally. Applies only to --asset-profile body or all."
        ),
    )
    parser.add_argument(
        "--require-full-size-body-assets",
        action="store_true",
        default=False,
        help=(
            "Degrade acceptance unless every discovered body asset is a local "
            "full-size file; this also implies --require-local-body-assets."
        ),
    )
    parser.add_argument(
        "--max-tokens",
        type=parse_max_tokens,
        default=None,
        help=(
            "Markdown rendering budget: a positive integer token budget or full_text "
            "for the complete article (default: full_text)."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"paper-fetch {package_version()}",
        help="Show the installed paper-fetch version and exit.",
    )


def _add_auth_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "provider",
        choices=browser_auth_provider_names(),
        help="Browser-backed provider to open for manual authentication.",
    )
    parser.add_argument(
        "--url",
        help="Publisher URL to open (default: the provider's built-in sample article).",
    )
    parser.add_argument(
        "--timeout-ms",
        type=parse_positive_int_arg,
        default=None,
        help="Browser navigation timeout in milliseconds (default: runtime configuration).",
    )


def _add_browser_preflight_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--provider",
        action="append",
        choices=browser_preflight_provider_names(),
        help=(
            "Browser-backed provider to preflight. May be repeated "
            "(default: all browser-backed providers)."
        ),
    )
    parser.add_argument(
        "--timeout-ms",
        type=parse_positive_int_arg,
        default=None,
        help="Browser navigation timeout in milliseconds (default: runtime configuration).",
    )
    parser.add_argument(
        "--download-dir",
        type=Path,
        default=None,
        help="Directory for privacy-sanitized failure diagnostics.",
    )
    parser.add_argument(
        "--artifact-mode",
        choices=("none", "all"),
        default="none",
        help="Use 'all' to persist sanitized page diagnostics (default: none).",
    )


def _add_doctor_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--catalog",
        action="store_true",
        help="Show the shared runtime provider catalog without network access.",
    )
    parser.add_argument(
        "--provider",
        type=_doctor_provider,
        help="Inspect one canonical provider ID; use --catalog to discover IDs.",
    )
    parser.add_argument(
        "--group",
        choices=provider_status_group_names(),
        help="Inspect a catalog-derived provider group.",
    )
    parser.add_argument(
        "--detail",
        choices=("full", "compact"),
        default="full",
        help="Diagnostic detail level (default: full).",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        help="Explicit dotenv file used only for source-aware static diagnostics.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="output_json",
        help="Write the machine-readable diagnostic report.",
    )


def _build_parser_bundle() -> tuple[
    argparse.ArgumentParser, dict[str, argparse.ArgumentParser]
]:
    parser = argparse.ArgumentParser(
        prog="paper-fetch",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            "Fetch AI-friendly paper full text and manage browser-backed provider access."
            + _FETCH_EXAMPLES
        ),
        epilog="Doctor performs static, network-free checks.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"paper-fetch {package_version()}",
        help="Show the installed paper-fetch version and exit.",
    )
    subparsers_action = parser.add_subparsers(
        dest="command",
        title="commands",
        description="Run `paper-fetch COMMAND --help` for command-specific options.",
    )
    subparsers_action.required = True
    subparsers: dict[str, argparse.ArgumentParser] = {}

    fetch_parser = subparsers_action.add_parser(
        "fetch",
        help="Fetch one paper or a query-file batch.",
        usage="%(prog)s (DOI | --query QUERY | --query-file PATH) [options]",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            "Fetch AI-friendly full text for a paper by DOI, URL, or title."
            "\nBrowser routes use the managed backend for this platform."
            + _FETCH_EXAMPLES
        ),
        epilog=(
            "For a retained paper, run paper-fetch lookup --doi DOI --output-dir DIR first.\n"
            "To fetch and save a receipt: paper-fetch fetch --query DOI --output-dir DIR > receipt.json.\n"
            "See `paper-fetch doctor --catalog` for the browser catalog."
        ),
    )
    _add_fetch_arguments(fetch_parser)
    subparsers["fetch"] = fetch_parser

    replay = subparsers_action.add_parser(
        "reextract",
        help="Run current extractors offline on a verified source snapshot.",
    )
    replay.add_argument(
        "--manifest", required=True, type=Path, help="Source manifest.json."
    )
    replay.add_argument(
        "--output-dir", required=True, type=Path, help="Destination for the new run."
    )
    subparsers["reextract"] = replay

    lookup_parser = subparsers_action.add_parser(
        "lookup",
        help="Find a retained, accepted full-text result by DOI in a project.",
        description=(
            "Only accepted full text with a retained manifest and verified body "
            "and section index can match. A not_found result does not rule out "
            "local copies. Check the project index and local files by DOI before "
            "fetching again. For long-term storage, keep .paper-fetch-results "
            "and associated files."
        ),
    )
    lookup_parser.add_argument("--evidence-dir", type=Path, action="append")
    lookup_queries = lookup_parser.add_mutually_exclusive_group(required=True)
    lookup_queries.add_argument("--doi", metavar="DOI", help="DOI of the paper.")
    lookup_queries.add_argument(
        "--query-file",
        metavar="PATH",
        help="UTF-8 text file with one DOI per line (blank lines and # comments ignored).",
    )
    location = lookup_parser.add_mutually_exclusive_group(required=True)
    location.add_argument(
        "--manifest",
        type=Path,
        help="Verify this retained manifest only (requires --doi).",
    )
    lookup_parser.add_argument(
        "--verify-assets",
        action="store_true",
        help="Also check local assets of --manifest.",
    )
    location.add_argument(
        "--output-dir",
        type=Path,
        action="append",
        help="Project directory to search. May be repeated.",
    )
    subparsers["lookup"] = lookup_parser

    for name in ("resolve", "check"):
        resolution_parser = subparsers_action.add_parser(
            name,
            help="Resolve paper identity."
            if name == "resolve"
            else "Probe full-text availability without fetching the body.",
        )
        queries = resolution_parser.add_mutually_exclusive_group(required=True)
        queries.add_argument("--query")
        queries.add_argument("--query-file")
        resolution_parser.add_argument(
            "--batch-concurrency",
            type=parse_batch_concurrency,
            default=4,
            help=_BATCH_CONCURRENCY_HELP,
        )
        resolution_parser.add_argument(
            "--progress", choices=("auto", "text", "jsonl", "none"), default="none"
        )
        subparsers[name] = resolution_parser

    assets_parser = subparsers_action.add_parser(
        "fetch-assets",
        help="Fetch selected paper images without fetching the full text.",
    )
    asset_source = assets_parser.add_mutually_exclusive_group(required=True)
    asset_source.add_argument("--query", help="Known paper DOI, URL, or title.")
    asset_source.add_argument(
        "--manifest",
        help="Existing per-paper manifest; use its identity and image index.",
    )
    selectors = assets_parser.add_mutually_exclusive_group(required=True)
    asset_source.add_argument(
        "--manifest-list", help="One retained paper manifest per line."
    )
    selectors.add_argument(
        "--missing",
        action="store_true",
        help="Verify, repair and recheck missing assets.",
    )
    assets_parser.add_argument("--evidence-dir", type=Path, action="append")
    assets_parser.add_argument("--asset-profile", choices=("body", "all"))
    assets_parser.add_argument("--batch-summary", type=Path)
    selectors.add_argument("--asset-id", action="append", dest="asset_ids")
    selectors.add_argument("--asset-url", action="append", dest="urls")
    selectors.add_argument("--kind", choices=("formula", "figure", "table"))
    assets_parser.add_argument(
        "--output-dir", help="Archive images; otherwise retain files in system temp."
    )
    assets_parser.add_argument(
        "--compact",
        action="store_true",
        help="Print a compact JSON receipt and save the full details separately.",
    )
    assets_parser.add_argument("--overwrite", action="store_true")
    subparsers["fetch-assets"] = assets_parser

    auth_parser = subparsers_action.add_parser(
        "auth",
        help="Open a headed browser and save provider authentication state.",
        description="Manage publisher browser authentication state.",
    )
    _add_auth_arguments(auth_parser)
    subparsers["auth"] = auth_parser

    preflight_parser = subparsers_action.add_parser(
        "browser-preflight",
        help="Live-check browser-backed providers using native profiles.",
        description=(
            "Open provider sample pages in sequence using native browser profiles "
            "and report providers that need manual authentication."
        ),
    )
    _add_browser_preflight_arguments(preflight_parser)
    subparsers["browser-preflight"] = preflight_parser

    doctor_parser = subparsers_action.add_parser(
        "doctor",
        help="Inspect static provider configuration and local dependencies.",
        description=(
            "Inspect provider configuration sources and local browser/image dependencies "
            "without network access. Use browser-preflight for real page health."
        ),
    )
    _add_doctor_arguments(doctor_parser)
    subparsers["doctor"] = doctor_parser

    update_parser = subparsers_action.add_parser(
        "update",
        help="Update an official installation to the latest stable GitHub Release.",
        description=(
            "Download and verify the latest stable Release from "
            "Dictation354/paper-fetch-skill. Linux/macOS upgrade automatically; "
            "Windows opens the setup wizard at the current installation directory. "
            "Source and pip installations receive their existing update commands."
        ),
    )
    subparsers["update"] = update_parser

    return parser, subparsers


def build_parser() -> argparse.ArgumentParser:
    """Build the discoverable command-oriented CLI."""

    parser, _subparsers = _build_parser_bundle()
    return parser


def resolve_fetch_options(ns: argparse.Namespace) -> FetchExecutionOptions:
    """Resolve preset defaults and explicit flags from a parsed fetch Namespace."""

    if ns.control_stdin and ns.progress != "jsonl":
        raise CliUsageError(
            "--control-stdin requires --progress jsonl.", command="fetch"
        )

    preset = cast(PresetName, ns.preset or "temporary_read")
    target = cast(FetchTarget, ns.target)

    default_asset_profile: AssetProfile = "none"
    default_artifact_mode: ArtifactMode = "none"
    if target == "supplementary":
        default_asset_profile = "all"
        default_artifact_mode = "markdown-assets"
    elif ns.asset_profile is not None and ns.asset_profile != "none":
        default_artifact_mode = "markdown-assets"

    explicit_format = ns.format is not None
    output_format = cast(OutputFormat, ns.format if explicit_format else "markdown")
    include_refs = cast(
        IncludeRefsMode, ns.include_refs if ns.include_refs is not None else "all"
    )
    max_tokens = cast(
        MaxTokensMode, ns.max_tokens if ns.max_tokens is not None else "full_text"
    )
    asset_profile = cast(
        AssetProfile,
        ns.asset_profile if ns.asset_profile is not None else default_asset_profile,
    )
    artifact_mode = cast(
        ArtifactMode,
        ns.artifact_mode if ns.artifact_mode is not None else default_artifact_mode,
    )

    output_is_explicit = ns.output is not None
    output = str(ns.output) if output_is_explicit else "-"
    output_dir = Path(ns.output_dir) if ns.output_dir else None
    batch_mode = ns.query_file is not None

    if ns.save_source_snapshot and target != "paper":
        raise CliUsageError(
            "--save-source-snapshot requires a paper fetch.", command="fetch"
        )
    if ns.reuse_existing and (
        target != "paper"
        or output_dir is None
        or output_is_explicit
        or ns.manifest
        or ns.resume_run is not None
    ):
        raise CliUsageError(
            "--reuse-existing requires a paper fetch with --output-dir and cannot "
            "be combined with --output, --manifest or --resume-run.",
            command="fetch",
        )

    if ns.reuse_manifest and (
        target != "supplementary"
        or batch_mode
        or not ns.query
        or not _is_doi(normalize_doi(ns.query))
        or artifact_mode == "none"
        or asset_profile == "none"
    ):
        raise CliUsageError(
            "--reuse-manifest requires --target supplementary --query <DOI> with downloads enabled.",
            command="fetch",
        )

    if batch_mode and output_is_explicit:
        raise CliUsageError(
            "--output cannot be used with --query-file; batch mode writes one primary output per query under --output-dir.",
            command="fetch",
        )
    if batch_mode and ns.manifest:
        raise CliUsageError(
            "--manifest is single-paper only; batch mode uses --batch-results.",
            command="fetch",
        )
    if not batch_mode and (ns.batch_summary or ns.stop_after_denials):
        raise CliUsageError(
            "--batch-summary and --stop-after-denials require --query-file.",
            command="fetch",
        )
    if (
        ns.batch_summary
        and ns.batch_results
        and ns.batch_summary.resolve() == Path(ns.batch_results).resolve()
    ):
        raise CliUsageError(
            "--batch-summary must differ from --batch-results.", command="fetch"
        )
    if not batch_mode and ns.batch_results:
        raise CliUsageError("--batch-results requires --query-file.", command="fetch")
    if ns.resume_run is not None and (not batch_mode or output_dir is None):
        raise CliUsageError(
            "--resume-run requires --query-file and --output-dir.", command="fetch"
        )
    save_output_copy = (
        explicit_format
        and output_is_explicit
        and output == "-"
        and output_dir is not None
        and (
            artifact_mode == "all"
            or (artifact_mode == "markdown-assets" and output_format == "markdown")
        )
    )
    if ns.save_markdown:
        save_markdown_to_disk = True
    elif artifact_mode != "markdown-assets":
        save_markdown_to_disk = False
    elif output != "-":
        save_markdown_to_disk = False
    else:
        save_markdown_to_disk = not (
            output_format == "markdown" and (save_output_copy or not output_is_explicit)
        )

    output_plan = FetchOutputPlan(
        output_format=output_format,
        output=output,
        output_is_explicit=output_is_explicit,
        output_dir=output_dir,
        save_output_copy=save_output_copy,
        save_markdown_to_disk=save_markdown_to_disk,
        overwrite=bool(ns.overwrite),
    )
    return FetchExecutionOptions(
        preset=preset,
        target=target,
        reuse_manifest=ns.reuse_manifest,
        reuse_existing=ns.reuse_existing,
        save_source_snapshot=target == "paper"
        and (ns.save_source_snapshot or artifact_mode == "all"),
        artifact_mode=artifact_mode,
        asset_profile=asset_profile,
        include_refs=include_refs,
        max_tokens=max_tokens,
        require_local_body_assets=bool(ns.require_local_body_assets),
        require_full_size_body_assets=bool(ns.require_full_size_body_assets),
        progress=cast(ProgressMode, ns.progress),
        control_stdin=bool(ns.control_stdin),
        output_plan=output_plan,
    )


def _command_from_namespace(ns: argparse.Namespace) -> CliCommand:
    command_name = str(ns.command)
    if command_name == "fetch":
        if ns.positional_doi is not None:
            ns.query = ns.positional_doi
        if ns.query is None and ns.query_file is None:
            raise CliUsageError(
                "provide a DOI, --query or --query-file",
                command="fetch",
            )
        options = resolve_fetch_options(ns)
        if ns.query_file is not None:
            queries = load_query_file(ns.query_file, command="fetch")
            return BatchFetchCommand(
                queries=queries,
                options=options,
                batch_concurrency=int(ns.batch_concurrency),
                batch_results=ns.batch_results,
                batch_summary=ns.batch_summary,
                stop_after_denials=ns.stop_after_denials,
                resume_run=ns.resume_run,
            )
        assert ns.query is not None
        return SingleFetchCommand(
            query=str(ns.query),
            options=options,
            manifest=ns.manifest,
        )

    if command_name == "reextract":
        return ReextractCommand(manifest=ns.manifest, output_dir=ns.output_dir)
    if command_name == "lookup":
        doi = normalize_doi(ns.doi) if ns.doi is not None else None
        if doi is not None and not _is_doi(doi):
            raise CliUsageError("--doi requires a valid DOI.", command="lookup")
        if ns.manifest is not None and doi is None:
            raise CliUsageError("--manifest requires --doi.", command="lookup")
        if ns.evidence_dir and not ns.verify_assets:
            raise CliUsageError(
                "--evidence-dir requires --verify-assets.", command="lookup"
            )
        if ns.verify_assets and ns.manifest is None:
            raise CliUsageError(
                "--verify-assets requires --manifest.", command="lookup"
            )
        output_dirs = tuple(path.expanduser() for path in ns.output_dir or ())
        if any(path.exists() and not path.is_dir() for path in output_dirs):
            raise CliUsageError("--output-dir must be a directory.", command="lookup")
        try:
            lookup_queries = (
                tuple(_read_indexed_query_file(Path(ns.query_file)))
                if ns.query_file is not None
                else ()
            )
        except ValueError as exc:
            raise CliUsageError(str(exc), command="lookup") from exc
        return LookupCommand(
            doi=doi,
            output_dirs=output_dirs,
            queries=lookup_queries,
            manifest=ns.manifest,
            verify_assets=ns.verify_assets,
            evidence_dirs=tuple(ns.evidence_dir or ()),
        )

    if command_name in {"resolve", "check"}:
        mode = cast(ResolutionMode, command_name)
        queries = (
            load_query_file(ns.query_file, command=mode)
            if ns.query_file is not None
            else (str(ns.query),)
        )
        return ResolutionCommand(
            mode=mode,
            queries=queries,
            batch_concurrency=int(ns.batch_concurrency),
        )

    if command_name == "fetch-assets":
        if ns.missing:
            if ns.query is not None or not ns.output_dir or ns.overwrite:
                raise CliUsageError(
                    "--missing requires --manifest or --manifest-list and --output-dir, without --overwrite.",
                    command=command_name,
                )
        elif (
            ns.manifest_list or ns.asset_profile or ns.evidence_dir or ns.batch_summary
        ):
            raise CliUsageError(
                "--manifest-list, --asset-profile, --evidence-dir and --batch-summary require --missing.",
                command=command_name,
            )
        manifests = (
            tuple(
                Path(p) for p in load_query_file(ns.manifest_list, command=command_name)
            )
            if ns.manifest_list
            else ()
        )
        return FetchAssetsCommand(
            missing=ns.missing,
            manifests=manifests,
            asset_profile=ns.asset_profile,
            evidence_dirs=tuple(ns.evidence_dir or ()),
            batch_summary=ns.batch_summary,
            query=ns.query,
            manifest=Path(ns.manifest) if ns.manifest else None,
            asset_ids=tuple(ns.asset_ids) if ns.asset_ids is not None else None,
            urls=tuple(ns.urls) if ns.urls is not None else None,
            kind=cast(Literal["formula", "figure", "table"] | None, ns.kind),
            output_dir=ns.output_dir or None,
            compact=bool(ns.compact),
            overwrite=bool(ns.overwrite),
        )

    if command_name == "auth":
        return AuthCommand(
            provider=str(ns.provider),
            url=ns.url,
            timeout_ms=ns.timeout_ms,
        )

    if command_name == "browser-preflight":
        return BrowserPreflightCommand(
            providers=tuple(ns.provider) if ns.provider is not None else None,
            timeout_ms=ns.timeout_ms,
            download_dir=ns.download_dir,
            artifact_mode=cast(Literal["none", "all"], ns.artifact_mode),
        )

    if command_name == "doctor":
        return DoctorCommand(
            catalog=bool(ns.catalog),
            provider=ns.provider,
            group=ns.group,
            detail=cast(Literal["full", "compact"], ns.detail),
            env_file=ns.env_file,
            output_json=bool(ns.output_json),
        )

    if command_name == "update":
        return UpdateCommand()

    raise CliUsageError(f"unknown command {command_name!r}")


def parse_cli_command(
    argv: Sequence[str],
    *,
    parser: argparse.ArgumentParser | None = None,
) -> CliCommand:
    """Parse CLI arguments into a strongly typed command object."""

    active_parser = parser if parser is not None else build_parser()
    if (
        not argv
        or _is_doi(argv[0])
        or argv[0] in {"--query", "--query-file", "--output-dir"}
    ):
        active_parser.error(
            "use paper-fetch fetch <DOI> or paper-fetch fetch --query QUERY"
        )
    ns, extras = active_parser.parse_known_args(list(argv))
    if extras:
        if ns.command == "fetch" and any(_is_doi(arg) for arg in extras):
            active_parser.error(
                "fetch accepts one DOI. Use --query-file for multiple papers"
            )
        active_parser.error("unrecognized arguments: " + " ".join(extras))
    return _command_from_namespace(ns)
