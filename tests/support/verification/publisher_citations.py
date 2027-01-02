"""Check original HTML reference records against their own typed bibliography items."""

import re
from copy import deepcopy
from dataclasses import replace
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import NavigableString, Tag

from paper_fetch.models.segments import Paragraph, SourceRef, Text
from paper_fetch.workflow.acceptance.source_coverage import public_field

from .inline_fidelity import check_content, markdown_events, model_events, source_events
from .source_facts import Fact, check_identifier

_RECORDS = {
    "acs": ".ref-list .ref",
    "aip": (
        ".ref-list .ref, .ref-list ol.references > li, [role=doc-bibliography] ol.references > li, "
        ".backreferences-title + ol.references > li, ol.references > li:has(.mixed-citation,.citation,.ref-body)"
    ),
    "oxfordacademic": ".ref-list .ref",
    "royalsocietypublishing": ".ref-list .ref",
    "rsc": ".js-splitview-ref-list .ref",
    "cambridge": "#references-list .circle-list__item__grouped__content",
    "innovation": "#References tr.document-box td.td2",
    "annualreviews": "ol > li.refbody,ul > li.refbody",
    "iop": (
        ":is([role=doc-bibliography],#references-wrapper,#bibliography,.ref-list,section.article-references) > :is(ol,ul) > li,"
        ":is([role=doc-bibliography],#references-wrapper,#bibliography,.ref-list,section.article-references,.references,"
        "section[data-title=References i]) :is(.reference,.ref,li:has(.reference-links,.ref-links,.citation-links))"
    ),
}


def _records(root, provider):
    owners = root.select(_RECORDS[provider])
    if (
        provider == "cambridge"
        and owners
        and owners[0].css.match(
            "#references-list > div:first-of-type:has(> h4):not(.circle-list__item) "
            "> .circle-list__item__grouped "
            "> .circle-list__item__grouped__content:only-child:empty"
        )
    ):
        # The list heading uses the same layout as the records below it.
        owners = owners[1:]
    if provider == "royalsocietypublishing":
        # Some pages expose only the search toolbar in the list. In that
        # case their actual records remain in the article's citation metadata.
        owners = [
            owner
            for owner in owners
            if not (
                toolbar := owner.select_one(".ref-content > .citation-links:only-child")
            )
            or owner.get_text(strip=True) != toolbar.get_text(strip=True)
            or owner.find(["math", "img"])
        ]
    if provider == "iop":
        owners = [e for e in owners if not e.find_parent("li")]
    if provider == "annualreviews":
        primary = [e for e in owners if e.find_parent(id="html-body")]
        owners = primary or [
            e for e in owners if e.find_parent(id="referenceContainer")
        ]
    if not owners and provider in {
        "aip",
        "oxfordacademic",
        "iop",
        "royalsocietypublishing",
    }:
        for meta in root.select("meta[name=citation_reference i][content]"):
            if meta["content"].strip():
                yield meta, meta
        return
    for owner in owners:
        if provider == "acs" and (entries := owner.select(".mixed-citation")):
            for entry in entries:
                yield owner, entry
            continue
        if provider in {"oxfordacademic", "aip"}:
            content = owner.select_one(
                ".mixed-citation,.citation,.ref-body"
                if provider == "aip"
                else ".mixed-citation,.citation"
            )
            if content:
                yield owner, content
                continue
        if provider in {
            "acs",
            "aip",
            "royalsocietypublishing",
            "rsc",
            "oxfordacademic",
        }:
            yield (
                owner,
                owner.select_one(".ref-body")
                or owner.select_one(".ref-content")
                or owner,
            )
        else:
            yield owner, owner


def _doi(node, provider):
    if provider == "cambridge":
        for link in node.select("a.ref-link[href]"):
            location = urlsplit(link["href"])
            if location.hostname == "scholar.google.com":
                found = parse_qs(location.query).get("doi", [])
                if len(found) == 1:
                    return found[0]
    if raw := node.get("data-doi"):
        return raw
    for link in node.select("a[href]"):
        href = link["href"]
        location = urlsplit(href)
        if (
            location.hostname in {"doi.org", "dx.doi.org"}
            and "(issn)" not in href.casefold()
        ):
            return href


def _metadata(checks, meta, ref, source, target):
    fields = re.findall(
        r"(?:^|;)\s*citation_([a-z_]+)\s*=\s*(.*?)(?=;\s*citation_|;?\s*$)",
        meta["content"],
        re.I,
    )
    doi = None
    printed = " ".join(
        value for kind, value in model_events(ref.segments) if kind == "text"
    )
    visible = "".join(
        value for kind, value in markdown_events(ref.raw) if kind == "text"
    )
    for key, raw in fields:
        key = key.casefold()
        if key == "doi":
            doi = raw
        if key in {
            "author",
            "title",
            "journal_title",
            "publication_date",
            "year",
            "pages",
            "volume",
            "publisher",
            "conference_title",
            "dissertation_institution",
            "firstpage",
            "lastpage",
        }:
            checks.check(
                "G2",
                all(
                    " ".join(raw.split()) in " ".join(field.split())
                    for field in (printed, visible)
                ),
                "inline_semantics_lost",
                source,
                target,
            )
    return doi


def _numbered_slots(root, url):
    """A numeric link refers to the original slot, including intervening empty ones."""
    numbered = set()
    page = urlsplit(url)
    for anchor in root.select("a[href]"):
        link = urlsplit(urljoin(url, anchor["href"]))
        number = anchor.get_text(strip=True)
        if (
            number.isdecimal()
            and link[:3] == page[:3]
            and link.fragment.endswith("bib" + number)
        ):
            numbered.add(number)
    return {
        id(meta): str(i)
        for i, meta in enumerate(root.select("meta[name=citation_reference i]"), 1)
        if str(i) in numbered
    }


def _acs_lookup(anchor: Tag) -> bool:
    label = anchor.get_text(strip=True)
    target = urlsplit(anchor.get("href", ""))
    if label == "Crossref":
        return anchor.css.match(".crossref-doi > a") and (
            not anchor.has_attr("href") or target.hostname == "dx.doi.org"
        )
    if label == "Search ADS":
        return (
            anchor.css.match(".adsDoiReference > a")
            and target.hostname == "adsabs.harvard.edu"
            and "qsearch" in parse_qs(target.query)
        )
    return (
        label == "OpenURL"
        and anchor.css.match(".xslopenurl .inst-open-url-holders > a")
        and "rft_id" in parse_qs(target.query)
    )


def _events(node, url, provider, targets):
    # Check printed content independently of search widgets. DOI targets are
    # read from the untouched entry before excluding those widget labels.
    # Keep original nodes (including formula identities) unless a source layout
    # supplies adjoining fields with a separator visible only through its CSS.
    visible = (
        deepcopy(node)
        if provider in {"annualreviews", "oxfordacademic", "rsc"}
        else node
    )
    if provider == "cambridge":
        controls = "a.ref-link[aria-label]"
    elif provider == "annualreviews":
        controls = ".citation-label,.js-references"
        for field in visible.select(
            ".reference-fpage,.reference-lpage,"
            ".ref-content > :is(.reference-fpage,.reference-lpage) + .reference-pub-id"
        ):
            previous = field.previous_sibling
            if (
                previous
                and previous.get_text()[-1:].isalnum()
                and field.get_text()[:1].isalnum()
            ):
                field.insert_before(" ")
        for link in visible.select(":scope > a[href]"):
            if (
                link.get_text(strip=True).casefold() == "[crossref]"
                and urlsplit(link["href"]).hostname == "doi.org"
            ):
                link.decompose()
    elif provider == "acs":
        excluded = list(
            visible.select(
                ".citation-links,.refLink-parent,.ref-links,.cit-extra,script,noscript,style"
            )
        )
        if visible.select_one(".pub-id-doi a[href]"):
            excluded.extend(
                anchor
                for anchor in visible.select(":scope > div a")
                if _acs_lookup(anchor)
            )
        yield from source_events(visible, url, targets=targets, omit=tuple(excluded))
        return
    elif provider == "oxfordacademic":
        for fragment in visible.select("p.mixed-citation-compatibility"):
            fragment.unwrap()
        for alias in visible.select(".pub-id > a[href]"):
            printed = alias.parent.previous_sibling
            doi = alias.get_text(strip=True)
            if not isinstance(printed, NavigableString) or not alias["href"].endswith(
                "/" + doi
            ):
                continue
            if match := re.search(r"10\.\s*\d{4,9}/\S+(?=\.$)", printed):
                if "".join(match[0].split()) == doi:
                    printed.replace_with(printed[: match.start()] + doi + ".")
                    alias.decompose()
        controls = ".citation-links,.refLink-parent,script,noscript,style"
    elif provider == "innovation":
        controls = ".ref-btn"
    elif provider == "iop":
        controls = ".reference-links,.ref-links,.citation-links"
    elif provider == "rsc":
        for note in visible.select(":scope > .ref-note"):
            note.insert_before(" ")
            note.insert_after(" ")
        tools = tuple(
            a
            for a in visible.select(
                ".citation-links > :is(.google-scholar-ref-link,.crossref-doi,.adsDoiReference,.ref-web-of-science,.pub-id) > a[href]"
            )
            if a.get_text(strip=True)
            in {"Google Scholar", "Crossref", "Search ADS", "Web of Science", "PubMed"}
        )
        yield from source_events(visible, url, targets=targets, omit=tools)
        return
    else:
        controls = ".citation-links,.refLink-parent,.ref-links,.cit-extra,script,noscript,style"
        if provider == "royalsocietypublishing" and visible.css.match(".ref-content"):
            # Older pages put the number directly beside the citation, without
            # a ref-body. It is checked against both the label and printed marker.
            controls += ",:scope > .label"
    yield from source_events(
        visible, url, targets=targets, omit=tuple(visible.select(controls))
    )


def check_publisher_citations(
    checks, provider, nodes, article, resource, targets
) -> set[str]:
    covered: set[str] = set()
    if provider not in _RECORDS or not nodes:
        return covered
    first = next(iter(nodes.values()))
    if not isinstance(first, Tag):
        return covered
    records = list(_records(first, provider))
    if not records:
        return covered
    positions = {id(n): p for p, n in nodes.items()}
    slots = _numbered_slots(first, resource.url) if provider == "iop" else {}
    checks.check(
        "G2",
        len(records) == len(article.references),
        "reference_target_mismatch",
        resource.resource_id,
        "references",
    )
    for i, ((owner, entry), ref) in enumerate(
        zip(records, article.references, strict=False)
    ):
        target = f"references[{i}]"
        path = positions[id(entry)]
        source = resource.resource_id + path
        if entry.name != "meta":
            covered.add(path)
            covered.update(
                positions[id(item)] for item in entry.select("p,li,pre,blockquote")
            )
        checks.check(
            "G4",
            bool(ref.segments)
            and all(
                segment.source.resource_id == resource.resource_id
                and (
                    segment.source.node_path == path
                    or segment.source.node_path.startswith(path + "/")
                )
                for segment in ref.segments
            ),
            "reference_target_mismatch",
            source,
            target,
        )
        blocks = list(ref.segments)
        if ref.label:
            marker = None
            if blocks and isinstance(blocks[0], Paragraph) and blocks[0].content:
                marker = blocks[0].content[0]
                blocks[0] = replace(blocks[0], content=blocks[0].content[1:])
            checks.check(
                "G2",
                isinstance(marker, Text)
                and marker.source.role == "reference_label"
                and marker.value.strip().rstrip(".") == ref.label.rstrip("."),
                "reference_target_mismatch",
                source,
                target,
            )
        if entry.name == "meta":
            if label := slots.get(id(entry)):
                checks.check(
                    "G4",
                    ref.label == label,
                    "reference_target_mismatch",
                    source,
                    target,
                )
            raw = _metadata(checks, entry, ref, source, target)
        else:
            marker = owner.select_one(
                ".ref-content > .label,.ref-content > .ref-label,.citation-label"
            )
            if provider == "innovation":
                marker = owner.find_previous_sibling("td", class_="td1")
            label = (
                owner.get("data-counter")
                or owner.get("value")
                or (marker.get_text(strip=True) if marker else "")
            )
            if label:
                checks.check(
                    "G4",
                    ref.label == label,
                    "reference_target_mismatch",
                    source,
                    target,
                )
            if provider == "aip":
                selector = '.mixed-citation > a.link-doi.link[href="https://doi.org/"]'
                if entry.select_one(selector):
                    entry = deepcopy(entry)
                    for link in entry.select(selector):
                        address = link.get_text().strip()
                        if re.fullmatch(
                            r"""https://doi\.org/10\.\d{4,9}/[^\s?#"'<>]+""", address
                        ):
                            link["href"] = address
            raw = _doi(entry, provider)
            events = tuple(_events(entry, resource.url, provider, targets))
            fields = (
                blocks[0].content
                if len(blocks) == 1
                and isinstance(blocks[0], Paragraph)
                and all(kind != "p" for kind, _ in events)
                else blocks
            )
            check_content(
                checks,
                source,
                target,
                events,
                model_events(fields),
                source_url=resource.url,
            )
        if raw:
            raw = public_field(raw)
            checks.check(
                "G4",
                ref.raw_identifier == raw and ref.doi == ref.canonical_doi,
                "reference_target_mismatch",
                source,
                target,
            )
            check_identifier(
                checks,
                Fact(SourceRef(resource.resource_id, path, "doi", i), raw),
                canonical=ref.canonical_doi,
                destination=ref.rendered_target,
                visible=None,
                target=target,
            )
    return covered
