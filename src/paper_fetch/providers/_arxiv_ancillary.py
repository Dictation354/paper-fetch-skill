"""arXiv ancillary."""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

from ..arxiv_id import canonical_arxiv_abs_url
from ..http import (
    HttpTransport,
    RequestFailure,
    provider_request_policy,
)
from ..runtime import RuntimeContext
from ..timeouts import DEFAULT_ARTICLE_AUXILIARY_TIMEOUT_SECONDS
from ..utils import empty_asset_results, normalize_text
from ._arxiv_html import BeautifulSoup
from ._arxiv_parsing import ARXIV_HTML_PARSER
from .base import ProviderFailure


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


def discover_arxiv_ancillary_assets(
    transport: HttpTransport,
    arxiv_id: str,
    *,
    user_agent: str,
    context: RuntimeContext,
    abstract: BeautifulSoup | None = None,
) -> tuple[str, dict[str, list[dict[str, Any]]]]:
    """Pin the abstract-page version and read its complete official file list."""
    result = empty_asset_results()
    page_url = canonical_arxiv_abs_url(arxiv_id)

    def read_page(url: str) -> BeautifulSoup:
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
        return BeautifulSoup(bytes(response.get("body") or b""), ARXIV_HTML_PARSER)

    try:
        from ._arxiv_metadata import abstract_page_version

        if abstract is None:
            abstract = read_page(page_url)
        try:
            arxiv_id = abstract_page_version(abstract, arxiv_id)
        except ProviderFailure as exc:
            raise ValueError(exc.message) from exc
        ancillary = abstract.select_one(".ancillary")
        if ancillary is None:
            return arxiv_id, result
        details_url = f"https://arxiv.org/src/{arxiv_id}/anc"
        if not any(
            _official_arxiv_ancillary_url(
                urllib.parse.urljoin(page_url, str(link.get("href") or ""))
            )
            == details_url
            for link in ancillary.select("a[href]")
        ):
            raise ValueError(
                "arXiv Ancillary files section has no matching details link."
            )
        page_url = details_url
        details = read_page(page_url)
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
        seen: set[str] = set()
        for link in details.select("#content a.anc-file-name[href]"):
            href = str(link.get("href") or "")
            # Reject traversal before urljoin can erase dot segments.
            if any(
                part in {".", ".."}
                for part in urllib.parse.unquote(
                    urllib.parse.urlsplit(href).path
                ).split("/")
            ):
                continue
            url = _official_arxiv_ancillary_url(urllib.parse.urljoin(page_url, href))
            if not url.startswith(prefix) or url in seen:
                continue
            seen.add(url)
            source_path = urllib.parse.unquote(url[len(prefix) :])
            result["assets"].append(
                {
                    "kind": "supplementary",
                    "section": "supplementary",
                    "heading": normalize_text(link.get_text(" ", strip=True))
                    or source_path,
                    "url": url,
                    "source_ref": url,
                    "source_path": source_path,
                    "filename_hint": source_path.rsplit("/", 1)[-1],
                }
            )
        if count is None or int(count.group(1)) != len(seen) or not seen:
            raise ValueError("arXiv ancillary details list is missing or incomplete.")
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
