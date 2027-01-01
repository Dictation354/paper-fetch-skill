"""File controls shared by the Atypon article templates."""

from __future__ import annotations

import re
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

from bs4 import Tag

from ...extraction.attachment_ledger import attachment_scope


def supporting_filename(url: str) -> str:
    """Read the filename from a downloadSupplement control."""
    query = parse_qs(urlsplit(url).query)
    for param in ("file", "filename", "attachment", "download"):
        names = query.get(param, ())
        if len(names) == 1 and (
            "." in names[0] or re.search(r"\bsup(?:p|pl|porting)?[-_]", names[0], re.I)
        ):
            return names[0].rsplit("/", 1)[-1]
    return ""


def _in_supplement(link: Tag) -> bool:
    return bool(
        link.find_parent(
            class_=["core-supplementary-material", "core-supplementary-materials"]
        )
        or attachment_scope(link)
    )


def atypon_attachment_role(link: Tag, source_url: str) -> tuple[str, str] | None:
    href = str(link.get("href") or "").strip()
    url = urlsplit(urljoin(source_url, href))
    path = unquote(url.path)
    if not href and link.has_attr("download") and _in_supplement(link):
        return "attachment", "atypon.supplementary"
    if (
        re.search(r"/doi/suppl/[^/]+/.+/suppl_file/[^/]+$", path)
        and (link.has_attr("download") or _in_supplement(link))
    ) or (
        (
            link.find_parent(id="supplementary")
            or (link.has_attr("download") and _in_supplement(link))
        )
        and url.netloc == urlsplit(source_url).netloc
        and re.search(r"\.[a-z0-9]+$", path, re.I)
    ):
        return "attachment", "atypon.supplementary"
    return None
