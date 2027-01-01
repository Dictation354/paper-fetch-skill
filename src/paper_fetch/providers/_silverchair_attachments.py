"""Supplement widgets and inline references shared by Silverchair templates."""

from __future__ import annotations

from urllib.parse import unquote, urljoin, urlsplit

from bs4 import Tag

_WIDGET = ".dataSuppLink a[href], .widget-ArticleDataSupplements > a[href]"


def attachment_role(
    link: Tag, source_url: str, *, standalone_control: bool = False
) -> tuple[str, str] | None:
    url = urlsplit(urljoin(source_url, str(link.get("href") or "").strip()))
    path = unquote(url.path)
    file_path = any(
        k in path
        for k in ("/article-supplement/", "/suppl_file/", "/article/supplement/")
    )
    official = url.hostname == urlsplit(source_url).hostname
    if (
        official
        and link.find_parent(class_="dataSuppLink")
        and (
            standalone_control
            or link.find_parent(class_="widget-ArticleDataSupplements")
        )
    ):
        return "attachment", "silverchair.control"
    if (
        file_path
        and official
        and (
            link.find_parent(class_="widget-ArticleDataSupplements")
            or link.find_parent(class_="dataSuppLink")
            or "supplementary-material-link" in link.get("class", [])
            or "js-download-file-gtm-datalayer-event" in link.get("class", [])
            or link.get("data-doctype") == "dataSupplementDoc"
        )
    ):
        return "attachment", "silverchair.control"
    if file_path and (official or not link.find_parent("article")):
        # A landing page may expose its file controls without a widget.
        page = link
        while page.parent is not None:
            page = page.parent
        if page.select_one(_WIDGET) is None:
            return "attachment", "silverchair.standalone"
    return None


def attachment_alias(link: Tag, absolute: str, rule: str) -> tuple[str, bool] | None:
    if rule != "silverchair.control":
        return None
    return absolute, bool(
        {"inline-supplement", "supplementary-material-link"}.intersection(
            link.get("class", [])
        )
    )
