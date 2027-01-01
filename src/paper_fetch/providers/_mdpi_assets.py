"""MDPI asset extraction helpers."""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import asdict
from typing import Any

from bs4 import Tag

from ..extraction.attachment_ledger import AttachmentEntry, attachment_scope
from ..extraction.html.shared import short_text, soup_root
from ..extraction.rich_text import source_ref
from ..mdpi_url import is_mdpi_url
from ..models.objects import ObjectOrigin
from ..redaction import redact_prose
from ..utils import normalize_text


def attachment_role(link: Tag, source_url: str) -> tuple[str, str] | None:
    href = str(link.get("href") or "").strip()
    url = urllib.parse.urlsplit(urllib.parse.urljoin(source_url, href))
    page = urllib.parse.urlsplit(source_url)
    if not href or url.hostname != page.hostname:
        return None
    path = urllib.parse.unquote(url.path)
    if item := re.fullmatch(r"(.+)/s(\d+)", path):
        if link.find_parent(id="supplementaryModal"):
            if item[1] != page.path.rstrip("/"):
                return None
            row = link.find_parent("li")
            if row and row.find(
                "a", attrs={"name": "supplementary_file" + item[2]}, recursive=False
            ):
                return "attachment", "mdpi.modal"
            return "attachment", "mdpi.material"
        if not attachment_scope(link):
            return None
        root = soup_root(link)
        doi = root and root.select_one('meta[name="citation_doi"][content]')
        if doi and item[1] == "/article/" + str(doi["content"]):
            return "attachment", "mdpi.article"
        if item[1] == page.path.rstrip("/"):
            return "attachment", "mdpi.material"
        return None
    if (link.has_attr("download") or re.search(r"\.[a-z0-9]{1,8}$", path, re.I)) and (
        attachment_scope(link) or link.find_parent(id="supplementaryModal")
    ):
        return "attachment", "mdpi.material"
    return None


def attachment_alias(link: Tag, absolute: str, rule: str) -> tuple[str, bool] | None:
    """The on-page DOI link and the numbered file in its modal are one entry."""
    if rule in {"mdpi.article", "mdpi.modal"}:
        key = urllib.parse.urlsplit(absolute).path.rsplit("/", 1)[1]
        return key, rule == "mdpi.modal"
    return None


def material_fields(entry: AttachmentEntry, asset: dict[str, Any]) -> None:
    link = entry.control
    assert isinstance(link, Tag)
    if paragraph := link.find_parent(class_="html-p"):
        asset["caption"] = redact_prose(short_text(paragraph))
        asset["caption_bound"] = True
        ref = source_ref(paragraph, "caption", entry.source.resource_id)
        asset["origins"].append(
            asdict(ObjectOrigin(ref, "supplementary", None, "caption"))
        )
    if len(entry.alias_hrefs) == 1:
        asset["source_href"] = entry.alias_hrefs[0]


def mdpi_pdf_url_from_landing_url(url: str | None) -> str | None:
    candidate = normalize_text(url)
    if not candidate:
        return None
    parsed = urllib.parse.urlparse(candidate)
    if not is_mdpi_url(candidate):
        return None
    path = parsed.path.rstrip("/")
    if not path:
        return None
    if path.endswith("/pdf") or "/pdf/" in path:
        return candidate
    if re.fullmatch(r"/[0-9]{4}-[0-9Xx]{3,4}/[0-9]+/[0-9]+/[0-9]+", path):
        return urllib.parse.urlunparse(parsed._replace(path=f"{path}/pdf", query=""))
    return None


def cdn_targets(soup: Tag) -> dict[str, str]:
    """Bind relative body images to same-path CDN links in the figure gallery.

    Keep the body URL for inline matching. Only URLs actually present in this
    article are candidates; do not invent a CDN host or strip its query string.
    """
    by_path: dict[str, str] = {}
    for node in soup.select("a[href], img[src]"):
        value = normalize_text(str(node.get("href") or node.get("src") or ""))
        parsed = urllib.parse.urlparse(value)
        if (
            parsed.scheme == "https"
            and parsed.hostname == "pub.mdpi-res.com"
            and "/article_deploy/html/images/" in parsed.path
        ):
            by_path.setdefault(parsed.path, value)
    return by_path
