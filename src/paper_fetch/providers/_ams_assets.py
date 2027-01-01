"""AMS asset extraction helpers."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import Tag

from ..extraction.attachment_ledger import AttachmentEntry
from ..extraction.rich_text import read_blocks, source_ref
from ..extraction.source_ledger import current_sources
from ..extraction.source_objects import image_targets, read_table_fields
from ..models.objects import ObjectOrigin
from ..utils import normalize_text
from ._ams_dom import _ams_inline_image
from .atypon_browser_workflow.article_objects import _slot
from .atypon_browser_workflow.attachments import atypon_attachment_role


def attachment_role(link: Tag, source_url: str) -> tuple[str, str] | None:
    if match := atypon_attachment_role(link, source_url):
        return match
    page = urlsplit(source_url)
    url = urlsplit(urljoin(source_url, str(link.get("href") or "").strip()))
    article = page.path.removeprefix("/view/").strip("/")
    path = re.sub(r"/+", "/", unquote(url.path))
    if (
        url.hostname == page.hostname == "journals.ametsoc.org"
        and article.endswith(".xml")
        and path.startswith(f"/supplemental/{article}/")
        and not path.endswith("/")
    ):
        return "attachment", "ams.supplemental"
    return None


def attachment_alias(link: Tag, absolute: str, rule: str) -> tuple[str, bool] | None:
    if rule != "ams.supplemental":
        return None
    # Inline references use a double slash. The list control adds a session query.
    url = urlsplit(absolute)
    key = url._replace(path=re.sub(r"/+", "/", url.path), query="").geturl()
    return key, bool(
        {"inline-supplement", "supplementary-material-link"}.intersection(
            link.get("class", ())
        )
    )


def material_fields(entry: AttachmentEntry, asset: dict[str, Any]) -> None:
    if entry.rule == "ams.supplemental":
        # The snapshot strips session queries from the list control. Use its
        # paired inline address for both the live page and the stored page.
        for href in entry.alias_hrefs:
            target = urljoin(asset["source_page_url"], href)
            if target.startswith("https://") and not urlsplit(target).query:
                asset["url"] = target
                break


def prepare_objects(scope: Tag, source_url: str) -> None:
    """Use the positions of the original label, notes, image and table grid."""
    sources = current_sources.get()
    assert sources is not None
    for figure in scope.select("figure"):
        figure["data-paper-fetch-nonprose"] = "1"
        if wrapper := figure.select_one(".figure-text-wrapper"):
            label = wrapper.find("figcaption", recursive=False)
            if label:
                figure["data-paper-fetch-label"] = normalize_text(label.get_text())
            for paragraph in wrapper.find_all("p", recursive=False):
                paragraph.name = "figcaption"
    for table in scope.select(".tableWrap"):
        ref = source_ref(table, "definition")
        origins = [ObjectOrigin(ref, "body", None, "definition")]
        native = table.get("id")
        key = "#" + str(native) if native else "primary:" + ref.node_path
        row: dict[str, Any] = dict(
            kind="table",
            section="body",
            origins=origins,
            anchor_key=key,
            table_body_status="no_structured_source",
        )
        if native:
            row.update(dom_id=native, reference_targets=[native])
        if label := table.select_one(".tableWrapLabel"):
            row["heading"] = normalize_text(label.get_text())
            origins.append(
                ObjectOrigin(source_ref(label, "label"), "body", None, "label")
            )
            label.replace_with(_slot(key, "table"))
        if caption := table.select_one(".tableWrapCaption"):
            caption_ref = source_ref(caption, "caption")
            row["rich_caption"] = read_blocks(
                caption, caption_ref, source_url=source_url
            )
            row["caption_bound"] = bool(row["rich_caption"])
            origins.append(ObjectOrigin(caption_ref, "body", None, "caption"))
            caption.replace_with(_slot(key, "caption"))
        if image := _ams_inline_image(table):
            if target := image.get("data-paper-fetch-inline-src"):
                origins.append(
                    ObjectOrigin(source_ref(image, "image"), "body", None, "image")
                )
                row.update(
                    url=target, source_alt=image.get("alt"), binding_status="bound"
                )
                row.update(image_targets(image, source_url))
            else:
                row["table_body_status"] = "missing"
            image.replace_with(_slot(key, "image"))
        if grids := table.find_all("table"):
            read_table_fields(table, ref, source_url, row=row)
            for grid, part in zip(grids, row["parts"], strict=True):
                grid.replace_with(_slot(key, "table_body:" + part.part_id))
        table["data-paper-fetch-nonprose"] = "1"
        sources.objects.append(row)
