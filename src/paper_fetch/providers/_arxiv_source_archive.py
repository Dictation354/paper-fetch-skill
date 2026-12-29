"""Budgeted arXiv source-archive decoding and figure reference parsing."""

from __future__ import annotations

import bz2
import contextlib
import gzip
import lzma
import os
import re
import tarfile
import tempfile
import urllib.parse
import uuid
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..asset_budget import AssetBudget, AssetBudgetExceeded, AssetReservation
from ..config import optional_resource_limit
from ..utils import normalize_text
from ._arxiv_figures import _match_source_figures_to_html_placeholders

_ARXIV_SOURCE_MAX_EXPANDED_BYTES = 512 * 1024 * 1024
_ARXIV_SOURCE_STREAM_CHUNK_BYTES = 64 * 1024
_ARXIV_SOURCE_IMAGE_SUFFIXES = {
    ".apng",
    ".avif",
    ".bmp",
    ".gif",
    ".heic",
    ".heif",
    ".ico",
    ".jpeg",
    ".jpg",
    ".png",
    ".svg",
    ".tif",
    ".tiff",
    ".webp",
}
_ARXIV_SOURCE_GRAPHIC_SUFFIXES = (*sorted(_ARXIV_SOURCE_IMAGE_SUFFIXES), ".pdf")
_ARXIV_LATEX_FIGURE_ENV_PATTERN = re.compile(
    r"\\begin\{(?P<env>(?:figure|extdatafigure)\*?)\}(?P<body>.*?)\\end\{(?P=env)\}",
    flags=re.DOTALL,
)
_ARXIV_LATEX_INCLUDEGRAPHICS_PATTERN = re.compile(
    r"\\includegraphics(?:\s*\[[^\]]*\])?\s*\{",
    flags=re.DOTALL,
)
_ARXIV_LATEX_TEXT_COMMAND_PATTERN = re.compile(
    r"\\(?:textbf|textit|emph|textrm|textsc|texttt|textsuperscript|textsubscript)\s*\{([^{}]*)\}"
)
_ARXIV_LATEX_DROP_COMMAND_PATTERN = re.compile(
    r"\\(?:label|ref|autoref|cref|Cref|cite|citet|citep|citealp|url)\*?"
    r"(?:\s*\[[^\]]*\])*\s*\{[^{}]*\}"
)


def _arxiv_source_url(arxiv_id: str) -> str:
    normalized = normalize_text(arxiv_id).strip("/")
    return f"https://arxiv.org/e-print/{urllib.parse.quote(normalized, safe='/.')}"


def _safe_arxiv_source_member_name(name: Any) -> str:
    normalized = normalize_text(str(name or "")).replace("\\", "/").lstrip("/")
    if not normalized:
        return ""
    parts = [part for part in normalized.split("/") if part and part != "."]
    if not parts or any(part == ".." for part in parts):
        return ""
    return "/".join(parts)


@dataclass
class _ArxivSourceMember:
    """One decoded archive member retained as a budgeted staging file."""

    path: Path
    reservation: AssetReservation
    size: int

    def cleanup(self) -> None:
        self.reservation.rollback()
        with contextlib.suppress(OSError):
            self.path.unlink(missing_ok=True)


def _cleanup_arxiv_source_members(
    files: Mapping[str, _ArxivSourceMember],
    *,
    keep_ids: set[int] | None = None,
) -> None:
    retained_ids = keep_ids or set()
    for member in files.values():
        if id(member) not in retained_ids:
            member.cleanup()


def _read_bounded_stream(
    handle: Any,
    *,
    reservation: AssetReservation,
    destination: Path,
    expansion: _ExpansionBudget | None,
) -> int:
    """Copy one decoded member to disk with chunk-level budget accounting."""

    destination.parent.mkdir(parents=True, exist_ok=True)
    reservation.register_staging(destination)
    written = 0
    try:
        with destination.open("xb") as output:
            while True:
                chunk = (
                    expansion.read(handle, _ARXIV_SOURCE_STREAM_CHUNK_BYTES)
                    if expansion
                    else handle.read(_ARXIV_SOURCE_STREAM_CHUNK_BYTES)
                )
                if not chunk:
                    break
                payload = bytes(chunk)
                reservation.consume(len(payload))
                output.write(payload)
                written += len(payload)
            output.flush()
            os.fsync(output.fileno())
        reservation.reconcile_actual()
        return written
    except BaseException:
        reservation.rollback()
        with contextlib.suppress(OSError):
            destination.unlink(missing_ok=True)
        raise


def _retain_arxiv_source_member(
    files: dict[str, _ArxivSourceMember],
    *,
    name: str,
    declared_size: int | None,
    handle: Any,
    staging_dir: Path,
    asset_budget: AssetBudget,
    expansion: _ExpansionBudget | None = None,
) -> None:
    if not name or name in files:
        return
    reservation = asset_budget.reserve_transient(declared_bytes=declared_size)
    staging_path = staging_dir / f".paper-fetch-arxiv-member-{uuid.uuid4().hex}.part"
    size = _read_bounded_stream(
        handle,
        reservation=reservation,
        destination=staging_path,
        expansion=expansion,
    )
    if size <= 0:
        reservation.rollback()
        staging_path.unlink(missing_ok=True)
        return
    files[name] = _ArxivSourceMember(staging_path, reservation, size)


class _ExpansionBudget:
    def __init__(self, budget: AssetBudget, env: Mapping[str, str] | None):
        self.limit = (
            optional_resource_limit("PAPER_FETCH_ARXIV_SOURCE_MAX_EXPANDED_BYTES", env)
            or _ARXIV_SOURCE_MAX_EXPANDED_BYTES
        )
        self.used = 0
        self.budget = budget

    def check(self, count: int) -> None:
        self.budget.raise_if_cancelled()
        if self.used + count > self.limit:
            raise AssetBudgetExceeded(
                "arxiv_source_archive_too_large",
                diagnostic={
                    "max_expanded_bytes": self.limit,
                    "expanded_bytes": self.used,
                },
            )

    def read(self, stream: Any, size: int) -> bytes:
        self.budget.raise_if_cancelled()
        chunk = stream.read(min(size, self.limit - self.used + 1))
        self.check(len(chunk))
        self.used += len(chunk)
        return chunk


def _seekable_tar_input(
    stack: contextlib.ExitStack,
    path: Path,
    staging_dir: Path,
    expansion: _ExpansionBudget,
) -> tuple[Any, bool]:
    # A graphic can precede its TeX reference. Keep one seekable TAR
    # so that visiting a late member never restarts decompression.
    raw: Any = stack.enter_context(path.open("rb"))
    magic = raw.read(6)
    raw.seek(0)
    opener = next(
        (
            op
            for marker, op in (
                (b"\x1f\x8b", gzip.open),
                (b"BZh", bz2.open),
                (b"\xfd7zXZ", lzma.open),
            )
            if magic.startswith(marker)
        ),
        None,
    )
    if opener is not None:
        raw = stack.enter_context(tempfile.TemporaryFile(dir=staging_dir))
        with opener(path, "rb") as decoded:
            while chunk := expansion.read(decoded, _ARXIV_SOURCE_STREAM_CHUNK_BYTES):
                raw.write(chunk)
        raw.seek(0)
    else:
        expansion.check(path.stat().st_size)
    return raw, opener is gzip.open


def _read_arxiv_source_files_from_path(
    path: Path,
    *,
    staging_dir: Path,
    asset_budget: AssetBudget,
    placeholders: Sequence[Mapping[str, Any]],
    env: Mapping[str, str] | None = None,
) -> tuple[
    dict[str, _ArxivSourceMember], list[tuple[dict[str, Any], dict[str, Any] | None]]
]:
    """Index first, then stage only TeX and distinct matched graphics."""
    files: dict[str, _ArxivSourceMember] = {}
    expansion = _ExpansionBudget(asset_budget, env)
    try:
        with contextlib.ExitStack() as stack:
            directory: dict[str, Any] = {}
            zipped = zipfile.is_zipfile(path)
            if zipped:
                archive = stack.enter_context(zipfile.ZipFile(path))
                for info in archive.infolist():
                    asset_budget.raise_if_cancelled()
                    name = _safe_arxiv_source_member_name(info.filename)
                    if name and not info.is_dir() and info.file_size:
                        directory.setdefault(name, info)
            else:
                raw, is_gzip = _seekable_tar_input(stack, path, staging_dir, expansion)
                try:
                    tar = stack.enter_context(tarfile.open(fileobj=raw, mode="r:"))
                except tarfile.ReadError:
                    if not is_gzip:
                        return {}, []
                    raw.seek(0)
                    prefix = raw.read(8192)
                    if (
                        b"\\documentclass" in prefix[:4096]
                        or b"\\begin{document}" in prefix
                    ):
                        raw.seek(0)
                        _retain_arxiv_source_member(
                            files,
                            name="source.tex",
                            declared_size=expansion.used,
                            handle=raw,
                            staging_dir=staging_dir,
                            asset_budget=asset_budget,
                        )
                    return files, []
                for member in tar:
                    asset_budget.raise_if_cancelled()
                    name = _safe_arxiv_source_member_name(member.name)
                    if name and member.isfile() and member.size:
                        directory.setdefault(name, member)

            errors: dict[str, AssetBudgetExceeded] = {}

            def stage_once(name: str) -> None:
                if name in files or name in errors:
                    return
                asset_budget.raise_if_cancelled()
                entry = directory[name]
                size = entry.file_size if zipped else entry.size
                # Ordinary TAR payloads were already counted during decompression.
                member_budget = expansion if zipped or entry.sparse else None
                if member_budget:
                    member_budget.check(size)
                handle = archive.open(entry) if zipped else tar.extractfile(entry)
                if handle is None:
                    return
                try:
                    with handle:
                        _retain_arxiv_source_member(
                            files,
                            name=name,
                            declared_size=size,
                            handle=handle,
                            staging_dir=staging_dir,
                            asset_budget=asset_budget,
                            expansion=member_budget,
                        )
                except AssetBudgetExceeded as exc:
                    if exc.fatal or exc.reason_code == "arxiv_source_archive_too_large":
                        raise
                    errors[name] = exc.with_traceback(None)

            for name in directory:
                if _tex_member(name):
                    stage_once(name)
            references = _extract_arxiv_source_figure_references(
                files, directory=directory
            )
            if not references:
                return files, []
            matches = _match_source_figures_to_html_placeholders(
                placeholders, references
            )
            for _, figure in matches:
                if figure is None:
                    continue
                name = figure["source_path"]
                stage_once(name)
                figure["source_member"] = files.get(name)
                if name in errors:
                    figure["budget_error"] = errors[name]
            return files, matches
    except (tarfile.TarError, zipfile.BadZipFile, OSError, EOFError, lzma.LZMAError):
        _cleanup_arxiv_source_members(files)
        return {}, []
    except BaseException:
        _cleanup_arxiv_source_members(files)
        raise


def _tex_member(name: str) -> bool:
    return Path(name).suffix.lower() in {"", ".tex"} and not Path(name).name.startswith(
        "."
    )


def _strip_latex_comments(text: str) -> str:
    lines: list[str] = []
    for line in text.splitlines():
        escaped = False
        cut_at = len(line)
        for index, char in enumerate(line):
            if escaped:
                escaped = False
                continue
            if char == "\\":
                escaped = True
                continue
            if char == "%":
                cut_at = index
                break
        lines.append(line[:cut_at])
    return "\n".join(lines)


def _balanced_latex_brace_content(text: str, open_index: int) -> str:
    if open_index < 0 or open_index >= len(text) or text[open_index] != "{":
        return ""
    depth = 0
    escaped = False
    start = open_index + 1
    for index in range(open_index, len(text)):
        char = text[index]
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        if char == "{":
            depth += 1
            continue
        if char != "}":
            continue
        depth -= 1
        if depth == 0:
            return text[start:index]
    return ""


def _latex_command_argument(text: str, command: str) -> str:
    pattern = re.compile(
        rf"\\{re.escape(command)}\*?(?:\s*\[[^\]]*\])?\s*\{{",
        flags=re.DOTALL,
    )
    match = pattern.search(text)
    if match is None:
        return ""
    return _balanced_latex_brace_content(text, match.end() - 1)


def _latex_includegraphics_paths(text: str) -> list[str]:
    paths: list[str] = []
    for match in _ARXIV_LATEX_INCLUDEGRAPHICS_PATTERN.finditer(text):
        value = normalize_text(_balanced_latex_brace_content(text, match.end() - 1))
        if value:
            paths.append(value.replace("\\", "/").strip())
    return paths


def _latex_caption_to_text(text: str) -> str:
    normalized = _strip_latex_comments(text).replace("\n", " ")
    for _ in range(6):
        updated = _ARXIV_LATEX_TEXT_COMMAND_PATTERN.sub(r"\1", normalized)
        if updated == normalized:
            break
        normalized = updated
    normalized = re.sub(r"\$([^$]*)\$", r"\1", normalized)
    normalized = _ARXIV_LATEX_DROP_COMMAND_PATTERN.sub("", normalized)
    normalized = re.sub(r"\\[a-zA-Z]+\*?(?:\s*\[[^\]]*\])?", "", normalized)
    normalized = normalized.replace("\\&", "&").replace("\\%", "%")
    normalized = normalized.replace("\\_", "_").replace("\\#", "#")
    normalized = normalized.replace("~", " ")
    normalized = normalized.replace("{", "").replace("}", "")
    return normalize_text(normalized)


def _source_candidate_paths(tex_name: str, graphic_path: str) -> list[str]:
    normalized = _safe_arxiv_source_member_name(graphic_path)
    if not normalized:
        return []
    tex_dir = Path(tex_name.replace("\\", "/")).parent.as_posix()
    base_candidates = [normalized]
    if tex_dir and tex_dir != ".":
        base_candidates.append(f"{tex_dir}/{normalized}")
    candidates: list[str] = []
    for candidate in base_candidates:
        if candidate not in candidates:
            candidates.append(candidate)
        if Path(candidate).suffix:
            continue
        for suffix in _ARXIV_SOURCE_GRAPHIC_SUFFIXES:
            with_suffix = f"{candidate}{suffix}"
            if with_suffix not in candidates:
                candidates.append(with_suffix)
    return candidates


def _extract_arxiv_source_figure_references(
    files: Mapping[str, _ArxivSourceMember],
    *,
    directory: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    names = files if directory is None else directory
    by_lower = {name.lower(): name for name in names}
    tex_names = sorted(
        (name for name in files if _tex_member(name)),
        key=lambda name: (Path(name).name.lower() != "main.tex", name.lower()),
    )
    figures: list[dict[str, Any]] = []
    for tex_name in tex_names:
        try:
            source = files[tex_name]
            with source.path.open("rb") as handle:
                tex_body = bytearray()
                while True:
                    chunk = handle.read(_ARXIV_SOURCE_STREAM_CHUNK_BYTES)
                    if not chunk:
                        break
                    tex_body.extend(chunk)
                    if len(tex_body) > source.size:
                        raise OSError("arXiv source member changed while reading")
            tex = tex_body.decode("utf-8", errors="replace")
        except Exception:
            continue
        tex = _strip_latex_comments(tex)
        for block_match in _ARXIV_LATEX_FIGURE_ENV_PATTERN.finditer(tex):
            block = block_match.group("body")
            caption_command = (
                "extdatacaption"
                if block_match.group("env").startswith("extdatafigure")
                else "caption"
            )
            caption = _latex_caption_to_text(
                _latex_command_argument(block, caption_command)
            )
            label = normalize_text(_latex_command_argument(block, "label"))
            for graphic_path in _latex_includegraphics_paths(block):
                source_path = next(
                    (
                        candidate if candidate in names else by_lower[candidate.lower()]
                        for candidate in _source_candidate_paths(tex_name, graphic_path)
                        if candidate.lower() in by_lower
                    ),
                    None,
                )
                if source_path is None:
                    continue
                source_member = files.get(source_path)
                figure: dict[str, Any] = {
                    "source_path": source_path,
                    "source_member": source_member,
                    "caption": caption,
                    "label": label,
                }
                figures.append(figure)
    return figures
