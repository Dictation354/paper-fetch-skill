"""Shared proof of attachment and image payload integrity in the archive."""

from __future__ import annotations

import mimetypes
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .._scoped_fs import ScopedFile, inspect_scoped_file
from ..extraction.image_payloads import (
    image_dimensions_from_bytes,
    is_placeholder_image_url,
    payload_mime_type_from_bytes,
)
from .assets import (
    PLACEHOLDER_SUSPECT_MAX_AREA,
    PLACEHOLDER_SUSPECT_MAX_BYTES,
    PLACEHOLDER_SUSPECT_MAX_DIMENSION,
)

_OLE = bytes.fromhex("D0 CF 11 E0 A1 B1 1A E1")
_TEXT = frozenset((".csv", ".tsv", ".txt", ".r", ".xml", ".json"))
_HTML = re.compile(rb"(?:<!doctype\s+html|<(?:html|head|body|form|script)\b)", re.I)


@dataclass(frozen=True)
class VerifiedMedia(ScopedFile):
    mime_type: str


def _legacy_excel(root: Path, file: ScopedFile) -> bool:
    # Excel 5 uses the stream name 'Book'. filetype only recognizes 'Workbook'.
    # Check the directory, not a coincidental string in cell contents.
    raw = file.body
    shift = int.from_bytes(raw[30:32], "little")
    if shift not in (9, 12):
        return False
    sector = 1 << shift
    start = (1 + int.from_bytes(raw[48:52], "little")) * sector
    if start + sector > file.stat.st_size:
        return False
    directory = inspect_scoped_file(
        root,
        str(file.path),
        expected_size=file.stat.st_size,
        expected_sha256=file.sha256,
        sample_bytes=sector,
        sample_offset=start,
    )
    if directory is None:
        return False
    for position in range(0, sector, 128):
        entry = directory.body[position : position + 128]
        size = int.from_bytes(entry[64:66], "little")
        if entry[66] == 2 and entry[:size] in (
            "Book\0".encode("utf-16le"),
            "Workbook\0".encode("utf-16le"),
        ):
            return True
    return False


def verified_media(
    root: Path, asset: Mapping[str, Any], *, collect: bool = False, article: str = ""
) -> VerifiedMedia | None:
    """Verify one physical file without relying on its extension or path string."""
    path = asset.get("path")
    if (
        not path
        or asset.get("scope") == "external"
        or asset.get("binding_status") in ("ambiguous", "rejected")
        or asset.get("suspected_reasons")
    ):
        return None
    file = inspect_scoped_file(
        root,
        str(path),
        expected_size=asset.get("downloaded_bytes", asset.get("byte_count")),
        expected_sha256=asset.get("sha256"),
        sample_bytes=8192,
        collect=collect,
    )
    if not file or not file.stat.st_size:
        return None
    if asset.get("source_kind") == "arxiv_inline_svg":
        from ..extraction.html.assets.media import inline_svg_matches

        if not inline_svg_matches(asset, file.sha256, article=article):
            return None
    suffix = file.path.suffix.lower()
    expected = mimetypes.guess_type(file.path.name)[0]
    if expected == "application/octet-stream":
        # Raw captured response files carry a generic suffix. The signature and
        # any specific recorded MIME still have to agree.
        expected = None
    declared = (asset.get("content_type") or "").split(";", 1)[0].lower()
    observed = payload_mime_type_from_bytes(file.body)
    if (
        not observed
        and suffix == ".xls"
        and file.body.startswith(_OLE)
        and _legacy_excel(root, file)
    ):
        observed = "application/vnd.ms-excel"
    if (
        not observed
        and suffix == ".nb"
        and file.body.startswith(
            b"(* Content-type: application/vnd.wolfram.mathematica *)"
        )
        and b"Notebook[" in file.body
    ):
        observed = "application/vnd.wolfram.mathematica"
    if not observed:
        if suffix not in _TEXT or b"\0" in file.body or _HTML.match(file.body.lstrip()):
            return None
        observed = expected or "text/plain"
    if (
        (expected and observed != expected)
        or (
            asset.get("kind")
            in {
                "figure",
                "figure_panel",
                "formula",
                "table",
                "table_graphic",
                "decoration",
            }
            and not observed.startswith("image/")
        )
        or (asset.get("real_mime") and observed != asset["real_mime"])
        or (not expected and declared not in ("", "application/octet-stream", observed))
    ):
        return None
    if observed.startswith("image/"):
        dims = image_dimensions_from_bytes(file.body)
        recorded = asset.get("width"), asset.get("height")
        if (
            any(
                is_placeholder_image_url(asset.get(k))
                for k in ("url", "source_url", "download_url", "path")
            )
            or file.stat.st_size < PLACEHOLDER_SUSPECT_MAX_BYTES
            or (dims and recorded != (None, None) and recorded != dims)
            or (
                asset.get("kind") != "formula"
                and dims
                and (
                    min(dims) <= PLACEHOLDER_SUSPECT_MAX_DIMENSION
                    or dims[0] * dims[1] <= PLACEHOLDER_SUSPECT_MAX_AREA
                )
            )
        ):
            return None
    return VerifiedMedia(file.path, file.stat, file.sha256, file.body, observed)


def local_material(asset: Mapping[str, Any], root: Path | None = None) -> bool:
    """File evidence for both independent and article-attached material."""
    path = asset.get("path")
    if not path:
        return False
    if asset.get("kind", "supplementary") in {
        "supplementary",
        "supplement",
        "attachment",
        "source_data",
    }:
        href = asset.get("source_href") or asset.get("url") or ""
        expected = mimetypes.guess_type(urlsplit(href).path)[0]
        if expected and expected != mimetypes.guess_type(str(path))[0]:
            return False
    return verified_media(root or Path(path).parent, asset) is not None
