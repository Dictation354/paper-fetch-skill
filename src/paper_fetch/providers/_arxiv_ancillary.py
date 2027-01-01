"""arXiv ancillary."""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import asdict, replace
from typing import Any

from bs4 import BeautifulSoup, Tag

from ..arxiv_id import canonical_arxiv_abs_url
from ..extraction.attachment_ledger import AttachmentEntry
from ..extraction.source_ledger import DocumentSources, Resource
from ..http import (
    HttpTransport,
    RequestFailure,
    provider_request_policy,
)
from ..models.objects import ObjectOrigin
from ..runtime import RuntimeContext
from ..source_snapshot import SourceInputs
from ..timeouts import DEFAULT_ARTICLE_AUXILIARY_TIMEOUT_SECONDS
from ..utils import empty_asset_results, normalize_text
from ._arxiv_parsing import ARXIV_HTML_PARSER
from .base import ProviderFailure


def arxiv_attachment_role(link: Tag, source_url: str) -> tuple[str, str] | None:
    """Identify candidate controls before verifying the fixed version and file list."""
    if link.find_parent(class_="ancillary"):
        target = urllib.parse.urljoin(source_url, str(link.get("href") or ""))
        if urllib.parse.unquote(urllib.parse.urlsplit(target).path).endswith("/anc"):
            return "index", "arxiv.ancillary"
    if "anc-file-name" in link.get("class", ()) and link.find_parent(id="content"):
        return "attachment", "arxiv.file"
    return None


def _official_arxiv_ancillary_url(url: str) -> str:
    """Normalize untrusted listing links before testing paper/version ownership."""
    parsed = urllib.parse.urlsplit(url)
    path = urllib.parse.unquote(parsed.path)
    if (
        parsed.scheme != "https"
        or parsed.netloc.lower() != "arxiv.org"
        or any(part in {".", "..", ""} for part in path.split("/")[1:])
        or any(ord(char) < 32 or ord(char) == 127 for char in path)
        or "\\" in path
        or "%" in path
    ):
        return ""
    return "https://arxiv.org" + urllib.parse.quote(path, safe="/-._~")


def _ancillary_file(entry: AttachmentEntry, prefix: str) -> dict[str, Any] | None:
    if entry.source.role != "attachment" or not entry.targets:
        return None
    link = entry.control
    assert isinstance(link, Tag)
    href = str(link.get("href") or "")
    # Reject traversal before urljoin can erase dot segments.
    if any(
        part in {".", ".."}
        for part in urllib.parse.unquote(urllib.parse.urlsplit(href).path).split("/")
    ):
        return None
    url = _official_arxiv_ancillary_url(entry.targets[0])
    if not url.startswith(prefix):
        return None
    source_path = urllib.parse.unquote(url[len(prefix) :])
    return {
        "kind": "supplementary",
        "section": "supplementary",
        "heading": normalize_text(link.get_text(" ", strip=True)) or source_path,
        "url": url,
        "binding_status": "bound",
        "anchor_key": source_path,
        "origins": [
            asdict(ObjectOrigin(entry.source, "supplementary", None, "definition"))
        ],
        "source_ref": url,
        "source_path": source_path,
        "filename_hint": source_path.rsplit("/", 1)[-1],
    }


def abstract_ancillary_files(
    sources: DocumentSources, arxiv_id: str, resource: str
) -> dict[str, tuple[AttachmentEntry, dict[str, Any]]]:
    """Only the file links actually present on this version's abstract."""
    prefix = f"https://arxiv.org/src/{arxiv_id}/anc/"
    files = {}
    for entry in sources.attachment_entries("arxiv", resource):
        row = _ancillary_file(entry, prefix)
        if not row:
            continue
        link = entry.control
        assert isinstance(link, Tag)
        if (
            link.find_parent(class_="ancillary")
            and entry.targets[0] == row["url"]
            and link.get_text(strip=True) == row["source_path"]
        ):
            files[row["url"]] = (entry, row)
    return files


def discover_arxiv_ancillary_assets(
    transport: HttpTransport | None,
    arxiv_id: str,
    *,
    user_agent: str,
    context: RuntimeContext | None,
    abstract: BeautifulSoup | None = None,
    inputs: SourceInputs | None = None,
    retained: dict[str, bytes] | None = None,
) -> tuple[str, dict[str, list[dict[str, Any]]]]:
    """Pin the abstract-page version and read its complete official file list."""
    result = empty_asset_results()
    page_url = canonical_arxiv_abs_url(arxiv_id)

    sources = inputs.sources if inputs is not None else DocumentSources()
    abstract_key = (
        "primary"
        if abstract is None and retained is None
        else "subresources/arxiv-abstract.html"
    )
    details_key = "subresources/arxiv-files.html"

    def read_page(url: str, key: str, parent=None) -> BeautifulSoup:
        if retained is not None:
            final_url = url
            body = retained.get(key.removeprefix("subresources/"), b"")
            if not body:
                raise ValueError("Missing verified arXiv ancillary resource.")
        else:
            assert context is not None and transport is not None
            context.raise_if_cancelled()
            response = transport.request(
                "GET",
                url,
                headers={"Accept": "text/html", "User-Agent": user_agent},
                timeout=DEFAULT_ARTICLE_AUXILIARY_TIMEOUT_SECONDS,
                request_policy=provider_request_policy("arxiv", "source_assets"),
            )
            final_url = urllib.parse.urljoin(url, str(response.get("url") or url))
            if _official_arxiv_ancillary_url(final_url) != url:
                raise ValueError(
                    "arXiv ancillary page redirected to a different identity or route."
                )
            if int(response.get("status_code") or response.get("status") or 200) != 200:
                raise ValueError("arXiv ancillary page did not return HTTP 200.")
            body = bytes(response.get("body") or b"")
        root = BeautifulSoup(body, ARXIV_HTML_PARSER)
        sources.add(
            Resource(key, "html", body, final_url, parent=parent, request_url=url),
            root=root,
        )
        if inputs is not None:
            if key == "primary":
                inputs.primary = body
            else:
                inputs.resources[key.removeprefix("subresources/")] = body
        return root

    try:
        from ._arxiv_metadata import abstract_page_version

        if abstract is None:
            abstract = read_page(page_url, abstract_key)
        try:
            arxiv_id = abstract_page_version(abstract, arxiv_id)
        except ProviderFailure as exc:
            raise ValueError(exc.message) from exc
        ancillary = abstract.select_one(".ancillary")
        if ancillary is None:
            return arxiv_id, result
        details_url = f"https://arxiv.org/src/{arxiv_id}/anc"
        index = next(
            (
                entry
                for entry in sources.attachment_entries("arxiv", abstract_key)
                if entry.source.role == "index"
                and entry.targets
                and _official_arxiv_ancillary_url(entry.targets[0]) == details_url
            ),
            None,
        )
        if index is None:
            raise ValueError(
                "arXiv Ancillary files section has no matching details link."
            )
        page_url = details_url
        details = read_page(page_url, details_key, index.source)
        heading = details.select_one("#content h2")
        heading_link = heading.select_one("a[href]") if heading else None
        if (
            heading is None
            or not heading.get_text(" ", strip=True).startswith("Ancillary files for ")
            or heading_link is None
            or _official_arxiv_ancillary_url(
                urllib.parse.urljoin(page_url, str(heading_link.get("href") or ""))
            )
            != canonical_arxiv_abs_url(arxiv_id)
        ):
            raise ValueError(
                "arXiv ancillary details identity/version could not be verified."
            )
        count = re.search(
            r"There are (\d+) ancillary files", details.get_text(" ", strip=True)
        )
        prefix = details_url + "/"
        entries = list(sources.attachment_entries("arxiv", details_key))
        files = {}
        for position, entry in enumerate(entries):
            row = _ancillary_file(entry, prefix)
            if not row or row["url"] in files:
                continue
            files[row["url"]] = (position, row)
            result["assets"].append(row)
        if count is None or int(count.group(1)) != len(files) or not files:
            raise ValueError("arXiv ancillary details list is missing or incomplete.")
        # The abstract repeats file controls, including nested paths. Bind
        # only corroborated entries, keeping the detail page's download order.
        listed = abstract_ancillary_files(sources, arxiv_id, abstract_key)
        if list(listed) == [url for url in files if url in listed]:
            for url, (owner, first) in listed.items():
                position, row = files[url]
                entry = entries[position]
                link = entry.control
                assert isinstance(link, Tag)
                if (
                    entry.targets[0] == url
                    and link.get_text(strip=True) == row["source_path"]
                ):
                    entries[position] = replace(entry, equivalent_to=owner.source)
                    row["origins"] = first["origins"] + row["origins"]
            sources.attachments[details_key] = tuple(entries)
    except (RequestFailure, ValueError) as exc:
        result = {
            "assets": [],
            "asset_failures": [
                {
                    "kind": "supplementary",
                    "section": "supplementary",
                    "heading": "Ancillary files",
                    "source_url": page_url,
                    "reason": "arxiv_ancillary_discovery_failed",
                    "message": str(exc),
                }
            ],
        }
    return arxiv_id, result
