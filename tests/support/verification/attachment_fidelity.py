"""Check original material controls against registered objects before delivery."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree.ElementTree import Element

from bs4 import Tag

from paper_fetch.extraction.attachment_ledger import AttachmentEntry
from paper_fetch.extraction.source_ledger import DocumentSources

from .fidelity import Checks
from .source_coverage import _inspect


def _formal_control(link: Tag, provider: str, base: str) -> bool:
    """Explicit controls that must survive, regardless of text and file suffix."""
    href = str(link.get("href") or "")
    if provider == "iop" and link.find_parent(id="supplementarydata"):
        control = str(link.get("id") or "")
        if re.fullmatch(r"(?:sm|supp)\d+", control, re.I):
            return True
        # Inspect the publisher's row and article code independently of
        # candidate URL validation. A missing address still needs a decision.
        page_path = unquote(urlsplit(base).path).rstrip("/")
        article = re.fullmatch(r"/article/10\.1088/.+/([^/]+)/data\d*", page_path)
        return bool(
            article
            and link.css.match("#supplementarydata > .reveal-content > p > a")
            and re.fullmatch(
                r"[a-z]+" + re.escape(article[1]) + r"supp\d+", control, re.I
            )
        )
    if not href:
        return link.get("data-test") == "supp-info-link" or bool(
            link.has_attr("download") and link.find_parent(id="supplementary")
        )
    url = urlsplit(urljoin(base, href))
    page = urlsplit(base)
    if url.fragment and url.path == page.path and url.netloc == page.netloc:
        return False
    if link.get("data-test") == "supp-info-link":
        return True
    if (
        provider == "arxiv"
        and url.scheme == "javascript"
        and link.css.match(
            ".ancillary > ul.no-bullet > li > a#toggle.anc-additional-file:not(.anc-file-name)"
        )
        and link.find_parent(class_="ancillary").select_one(
            ":scope > #long-anc-list > ul > li > a.anc-file-name[href]"
        )
    ):
        # This button opens the existing rows. Each hidden file link still
        # needs its own original position and registered attachment.
        return False
    if provider == "springer":
        return bool(
            link.find_parent(class_="c-article-supplementary__title")
            or (
                link.has_attr("data-supp-info-image")
                and link.find_parent(class_="c-article-supplementary__item")
            )
            or (
                link.get("data-test") == "table-link"
                and link.find_parent(attrs={"data-test": "supp-item"})
            )
        )
    if provider in {"science", "pnas"}:
        return (link.has_attr("download") and "/suppl_file/" in url.path) or bool(
            link.find_parent(id="supplementary") and url.hostname == page.hostname
        )
    if provider == "iop":
        return link.get("id") == "supplDataLink" or bool(link.find(id="supplDataLink"))
    if provider == "ams":
        article = page.path.removeprefix("/view/").strip("/")
        return bool(
            article.endswith(".xml")
            and url.hostname == page.hostname == "journals.ametsoc.org"
            and re.sub("/+", "/", url.path).startswith("/supplemental/" + article + "/")
            and not url.path.endswith("/")
        )
    if "supplementary-material-link" in link.get("class", ()):
        return url.hostname == page.hostname and "/article-supplement/" in url.path
    return link.css.match(
        ".dataSuppLink a, .ancillary a, #content a.anc-file-name, "
        ".e-component a[download], .support-info__table a, "
        ".supplement-box a, #supplementary-materials-tab a[download], "
        "#supplementary_data_contents a[href^='/deliver/fulltext/'], "
        "a[ref-type=supplementary-material]"
    )


def _arxiv_abstract_controls(
    sources: DocumentSources, details: Tag, url: str
) -> dict[str, AttachmentEntry]:
    """Recover aliases from the two original versioned lists, in physical order."""
    resource = "subresources/arxiv-abstract.html"
    if resource not in sources.roots:
        resource = "primary"
    summary = sources.roots[resource]
    version = summary.select_one("#abs .arxividv a[href]")
    heading = details.select_one("#content h2 a[href]")
    match = re.fullmatch(r"https://arxiv\.org/src/(.+v\d+)/anc", url)
    if not match or not version or not heading:
        return {}
    identity = "https://arxiv.org/abs/" + match[1]
    if not (
        urljoin(url, heading["href"]) == identity
        and urljoin(sources.resources[resource].url, version["href"]) == identity
    ):
        return {}
    declared = {e.source.node_path: e for e in sources.attachments[resource]}
    controls = {}
    for path, _, node in _inspect(summary, "html"):
        if node.name != "a" or not node.css.match(".ancillary a.anc-file-name[href]"):
            continue
        link = urljoin(identity, node["href"])
        if (
            link.startswith(url + "/")
            and node.get_text(strip=True) == unquote(link[len(url) + 1 :])
            and path in declared
        ):
            controls[link] = declared[path]
    order = [
        urljoin(url, a["href"])
        for a in details.select("#content a.anc-file-name[href]")
    ]
    return (
        controls
        if list(controls) == [href for href in order if href in controls]
        else {}
    )


def check_attachment_sources(
    checks: Checks,
    *,
    root: Tag | Element | Mapping[str, Any] | bytes,
    provider: str,
    source_url: str,
    entries: Sequence[AttachmentEntry],
    resource_id: str = "primary",
    sources: DocumentSources | None = None,
) -> bool:
    """Check raw controls before comparing the inventory to registered objects."""
    if isinstance(root, bytes):
        checks.check("G1", not entries, "source_unclaimed", resource_id)
        return not entries
    kind = (
        "html"
        if isinstance(root, Tag)
        else "xml"
        if isinstance(root, Element)
        else "json"
    )
    by_path = {entry.source.node_path: entry for entry in entries}
    catalogue = (
        _arxiv_abstract_controls(sources, root, source_url)
        if provider == "arxiv"
        and resource_id == "subresources/arxiv-files.html"
        and sources is not None
        and isinstance(root, Tag)
        else {}
    )
    article = None
    if provider == "copernicus" and resource_id == "primary" and isinstance(root, Tag):
        doi = root.select_one('meta[name="citation_doi"][content]')
        if doi:
            article = str(doi["content"]).strip().split("/")[-1]
    order = []
    complete = True
    for path, _, node in _inspect(root, kind):
        entry = by_path.get(path)
        required = alias = False
        label = href = ""
        if kind == "html":
            if node.name != "a":
                continue
            required = _formal_control(node, provider, source_url)
            if article and node.find_parent("ul", class_="additional_info"):
                target = urlsplit(urljoin(source_url, str(node.get("href") or "")))
                page = urlsplit(source_url)
                required |= target.hostname == page.hostname and target.path in {
                    page.path + article + "-supplement.pdf",
                    page.path + article + "-supplement.zip",
                }
            if entry is None and not required:
                continue
            href = str(node.get("href") or "").strip()
            if (
                provider == "innovation"
                and href in ("", "javascript:void(0);")
                and node.css.match(
                    ".right-sup > ul > li > a.download_supplementary[data]"
                )
                and node.parent.select_one(".sup-mark")
                and re.fullmatch("[0-9]+", str(node["data"]))
            ):
                required = True
                href = (
                    "https://www.the-innovation.org/data/article/export-supplementary?id="
                    + node["data"]
                )
            label = node.get_text(" ", strip=True).casefold()
            alias = bool(
                {"supplementary-material-link", "inline-supplement"}.intersection(
                    node.get("class", ())
                )
            )
        elif kind == "xml":
            tag = node.tag.split("}")[-1]
            href = (
                node.get("{http://www.w3.org/1999/xlink}href") or node.get("href") or ""
            )
            if tag in {"object", "link", "attachment"}:
                key = (
                    node.get("ref")
                    or node.get("locator")
                    or node.findtext("{*}file-basename")
                    or node.findtext("{*}attachment-eid")
                    or ""
                )
                media = node.get("type") or node.findtext("{*}attachment-type")
                required = bool(
                    media not in {"ALTIMG", "AAM-PDF"}
                    and (
                        re.fullmatch(r"(?:mmc|sup|si|am)\d+", key, re.I)
                        or "/e-component[" in path
                        or (tag == "attachment" and media == "Supplementary")
                    )
                )
                href, alias = key, True
            elif href and tag in {
                "supplementary-material",
                "inline-supplementary-material",
                "media",
                "graphic",
                "ext-link",
            }:
                required = "supplementary-material[" in path and not re.search(
                    r"/(?:caption|attrib|permissions|long-desc|alt-text)\[", path
                )
        elif re.fullmatch(r"/multimedia/\d+", path):
            if not isinstance(node, Mapping):
                checks.issue("G1", "unsupported_media", f"{resource_id}:{path}")
                complete = False
                continue
            required = True
            href = next(
                (
                    node[k]
                    for k in ("filePath", "fileUrl", "downloadUrl", "url")
                    if node.get(k)
                ),
                "",
            )
        if entry is None and not required:
            continue
        location = f"{resource_id}:{path}"
        if entry is None:
            checks.issue("G1", "source_entry_missing", location, "attachment_entries")
            complete = False
            continue
        order.append(path)
        valid = (
            (
                entry.source.resource_id == resource_id
                and (
                    href in entry.targets or urljoin(source_url, href) in entry.targets
                )
            )
            if href
            else not entry.targets
        )
        if entry.source.role == "peer_review":
            valid &= (
                required
                and provider == "springer"
                and bool(re.match(r"(?:transparent )?peer review(?:er)?\b", label))
            )
        if entry.equivalent_to:
            owner = by_path.get(entry.equivalent_to.node_path)
            if (
                provider in {"cambridge", "wiley"}
                and resource_id == "subresources/main-document.html"
                and sources
            ):
                matches = [
                    e
                    for e in sources.attachments["primary"]
                    if isinstance(e.control, Tag) and e.control.get("href") == href
                ]
                owner = matches[0] if len(matches) == 1 else None

                def material_row(link):
                    if provider == "wiley":
                        return link.find_parent("tr") or link
                    return link.find_parent(class_="materials-table__item")

                row = material_row(node)
                rendered = (
                    material_row(owner.control)
                    if owner and isinstance(owner.control, Tag)
                    else None
                )
                alias = bool(
                    row
                    and rendered
                    and row.get_text(" ", strip=True).split()
                    == rendered.get_text(" ", strip=True).split()
                )
            elif provider == "arxiv":
                url = urljoin(source_url, href)
                owner = catalogue.get(url)
                alias = bool(
                    owner
                    and node.get_text(strip=True) == unquote(url[len(source_url) + 1 :])
                )
            elif (
                provider == "oxfordacademic"
                and owner
                and isinstance(owner.control, Tag)
            ):
                alias = bool(
                    owner.control.find_parent(class_="dataSuppLink")
                    and not node.find_parent(class_="dataSuppLink")
                )
            if provider == "iop" and owner and isinstance(owner.control, Tag):
                alias = bool(node.get("id") and node["id"] == owner.control.get("id"))
            if provider == "copernicus" and owner and isinstance(owner.control, Tag):
                row = node.find_parent("li")
                original = owner.control.find_parent("li")
                alias = bool(
                    required
                    and node.find_parent(
                        id=["oldMobileDownloadBox", "downloadBoxOneColumn"]
                    )
                    and owner.control.find_parent(id="leftColumnExtras")
                    and row
                    and original
                    and row.get_text(" ", strip=True).split()
                    == original.get_text(" ", strip=True).split()
                )
            if (
                provider == "mdpi"
                and isinstance(root, Tag)
                and owner
                and isinstance(owner.control, Tag)
            ):
                parent = node.find_parent("li")
                ordinal = (
                    parent.find(
                        "a", attrs={"name": re.compile(r"^supplementary_file\d+$")}
                    )
                    if parent
                    else None
                )
                doi = root.select_one('meta[name="citation_doi"][content]')
                landing = urlsplit(source_url)
                candidate = urlsplit(urljoin(source_url, href))
                alias = bool(
                    node.find_parent(id="supplementaryModal")
                    and ordinal
                    and doi
                    and candidate.hostname == landing.hostname
                    and candidate.path
                    == landing.path.rstrip("/")
                    + "/s"
                    + ordinal["name"].removeprefix("supplementary_file")
                    and owner.control.get("href")
                    == f"{landing.scheme}://{landing.netloc}/article/{doi['content']}/{candidate.path.rsplit('/', 1)[-1]}"
                )
            valid &= bool(
                alias
                and owner
                and owner.source == entry.equivalent_to
                and owner.equivalent_to is None
                and set(entry.targets).intersection(owner.targets)
            )
        checks.check("G1", valid, "source_unclaimed", location)
        complete &= valid
    ordered = order == [entry.source.node_path for entry in entries]
    checks.check("G1", ordered, "source_entry_missing", resource_id)
    return complete and ordered
