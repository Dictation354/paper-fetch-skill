"""arXiv author extraction and LaTeXML cleanup helpers."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Iterator, Sequence
from importlib import resources
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from ..extraction.html import assets as html_assets
from ..extraction.html.semantics import SECTION_HEADING_PATTERN
from ..extraction.html.shared import class_tokens
from ..extraction.markdown_render.sections import (
    source_selector,
)
from ..models.attribution import (
    AffiliationRecord,
    AuthorNoteRecord,
    AuthorRecord,
    ContributionRecord,
    FundingRecord,
)
from ..utils import dedupe_authors, normalize_text
from ._arxiv_html import (
    _arxiv_ar5iv_selectors,
    _arxiv_select,
    _arxiv_select_one,
    _clean_arxiv_frontmatter_text,
    _mark_arxiv_math,
)
from ._arxiv_parsing import ARXIV_HTML_PARSER
from ._attribution import byline_payload

_ARXIV_AUTHOR_LABEL_PATTERN = re.compile(
    r"(?P<name>[^\d,;]+?)\s+(?:\d+(?:\s*,\s*\d+)*)\b"
)
_ARXIV_AUTHOR_BOUNDARY_PACKAGE = "paper_fetch.resources.arxiv"
_ARXIV_AUTHOR_BOUNDARY_RESOURCE = "author_boundaries.json"


def _load_arxiv_author_boundary_tokens(
    key: str, *, resource_name: str = _ARXIV_AUTHOR_BOUNDARY_RESOURCE
) -> tuple[str, ...]:
    """Load ar5iv/plain-text author-affiliation fallback boundaries.

    These are not a general country or institution knowledge base; they only
    mark common author/frontmatter boundary strings when arXiv HTML lacks clean
    person/affiliation structure.
    """

    try:
        payload = json.loads(
            resources.files(_ARXIV_AUTHOR_BOUNDARY_PACKAGE)
            .joinpath(resource_name)
            .read_text(encoding="utf-8")
        )
    except (
        AttributeError,
        FileNotFoundError,
        ModuleNotFoundError,
        OSError,
        json.JSONDecodeError,
    ):
        return ()
    if not isinstance(payload, dict):
        return ()
    values = payload.get(key)
    if not isinstance(values, list):
        return ()
    return tuple(token for item in values if (token := str(item).strip()))


def _compile_arxiv_author_boundary_pattern(
    tokens: Sequence[str], *, prefix: str, suffix: str
) -> re.Pattern[str]:
    if not tokens:
        return re.compile(r"a\A")
    return re.compile(prefix + "|".join(tokens) + suffix, flags=re.IGNORECASE)


def _compile_arxiv_author_country_boundary_pattern(
    tokens: Sequence[str],
) -> re.Pattern[str]:
    return _compile_arxiv_author_boundary_pattern(
        tokens, prefix=r"[,;]\s*(?:", suffix=r")(?![A-Za-z])"
    )


def _compile_arxiv_author_institution_boundary_pattern(
    tokens: Sequence[str],
) -> re.Pattern[str]:
    return _compile_arxiv_author_boundary_pattern(
        tokens, prefix=r"(?<![A-Za-z])(?:", suffix=r")(?![A-Za-z])"
    )


_ARXIV_AUTHOR_INSTITUTION_BOUNDARY_TOKENS = _load_arxiv_author_boundary_tokens(
    "institution_boundary_patterns"
)
_ARXIV_AUTHOR_COUNTRY_BOUNDARY_TOKENS = _load_arxiv_author_boundary_tokens(
    "country_boundary_patterns"
)
_ARXIV_AUTHOR_INSTITUTION_BOUNDARY_PATTERN = (
    _compile_arxiv_author_institution_boundary_pattern(
        _ARXIV_AUTHOR_INSTITUTION_BOUNDARY_TOKENS
    )
)
_ARXIV_AUTHOR_COUNTRY_BOUNDARY_PATTERN = _compile_arxiv_author_country_boundary_pattern(
    _ARXIV_AUTHOR_COUNTRY_BOUNDARY_TOKENS
)
_ARXIV_AUTHOR_ADDRESS_BOUNDARY_PATTERN = re.compile(
    r"[,;]\s*(?:[A-Z]{1,3}[- ]?)?\d{3,}\b"
)
_ARXIV_AUTHOR_COUNTRY_CODE_BOUNDARY_PATTERN = re.compile(r"[,;]\s*[A-Z]{2,3}\.?\s*$")
_ARXIV_EMAIL_PATTERN = re.compile(r"\b\S+@\S+\b")
_ARXIV_ORCID_PATTERN = re.compile(
    r"\b\d{4}-\d{4}-\d{4}-\d{3}[\dX]\b", flags=re.IGNORECASE
)
_ARXIV_INITIAL_TOKEN_PATTERN = re.compile(r"^[A-Z]\.?$")


def _arxiv_author_boundary_start(text: str) -> int | None:
    normalized = normalize_text(text)
    if not normalized:
        return None
    matches = [
        match
        for match in (
            _ARXIV_AUTHOR_INSTITUTION_BOUNDARY_PATTERN.search(normalized),
            _ARXIV_AUTHOR_COUNTRY_BOUNDARY_PATTERN.search(normalized),
            _ARXIV_AUTHOR_ADDRESS_BOUNDARY_PATTERN.search(normalized),
            _ARXIV_AUTHOR_COUNTRY_CODE_BOUNDARY_PATTERN.search(normalized),
        )
        if match is not None
    ]
    if not matches:
        return None
    return min(match.start() for match in matches)


def _arxiv_author_text_has_boundary(text: str) -> bool:
    return _arxiv_author_boundary_start(text) is not None


def _trim_arxiv_author_text_at_boundary(text: str) -> str:
    boundary_start = _arxiv_author_boundary_start(text)
    if boundary_start is None:
        return normalize_text(text)
    return normalize_text(text[:boundary_start])


def _candidate_arxiv_author_text_from_person_node(node: Any) -> str:
    if not isinstance(node, Tag):
        return ""
    clone = copy.deepcopy(node)
    if not isinstance(clone, Tag):
        return ""
    for selector in (*_arxiv_ar5iv_selectors("frontmatter_noise"), "math", "tex-math"):
        for match in clone.select(selector):
            match.decompose()

    pieces: list[str] = []
    for child in list(clone.children):
        if isinstance(child, Tag):
            child_name = normalize_text(child.name or "").lower()
            if child_name == "sup":
                break
            child_text = normalize_text(child.get_text(" ", strip=True))
            if child_name == "br":
                pieces.append(";")
                continue
            if pieces and _arxiv_author_text_has_boundary(child_text):
                break
            if child_text:
                pieces.append(child_text)
        else:
            child_text = normalize_text(str(child))
            if pieces and _arxiv_author_text_has_boundary(child_text):
                break
            if child_text:
                pieces.append(child_text)

    text = normalize_text(" ".join(pieces).replace("\u200b", " "))
    text = _ARXIV_EMAIL_PATTERN.sub(" ", text)
    text = _ARXIV_ORCID_PATTERN.sub(" ", text)
    text = _trim_arxiv_author_text_at_boundary(text)
    text = re.sub(r"\s*;\s*", " ; ", text)
    return normalize_text(text)


def _looks_like_arxiv_author_name(text: str) -> bool:
    normalized = normalize_text(text).strip(" ,;")
    if not normalized or "@" in normalized:
        return False
    if _arxiv_author_text_has_boundary(normalized):
        return False
    tokens = [token for token in normalized.split() if token]
    if not tokens or len(tokens) > 6:
        return False
    return any(any(character.isalpha() for character in token) for token in tokens)


def _split_compact_arxiv_author_sequence(text: str) -> list[str]:
    normalized = normalize_text(re.sub(r"\b\d+(?:\s*,\s*\d+)*\b", " ", text))
    tokens = [token.strip(" ,;") for token in normalized.split() if token.strip(" ,;")]
    if len(tokens) <= 4:
        return [normalized] if _looks_like_arxiv_author_name(normalized) else []
    authors: list[str] = []
    current: list[str] = []
    substantive_tokens = 0
    for token in tokens:
        current.append(token)
        if not _ARXIV_INITIAL_TOKEN_PATTERN.fullmatch(token):
            substantive_tokens += 1
        if substantive_tokens >= 2:
            candidate = normalize_text(" ".join(current))
            if _looks_like_arxiv_author_name(candidate):
                authors.append(candidate)
            current = []
            substantive_tokens = 0
    remainder = normalize_text(" ".join(current))
    if remainder and authors:
        authors[-1] = normalize_text(f"{authors[-1]} {remainder}")
    elif remainder and _looks_like_arxiv_author_name(remainder):
        authors.append(remainder)
    return authors


def _split_arxiv_author_text(text: str) -> list[str]:
    normalized = normalize_text(text)
    if not normalized:
        return []

    labeled_authors = [
        normalize_text(match.group("name").strip(" ,;"))
        for match in _ARXIV_AUTHOR_LABEL_PATTERN.finditer(normalized)
        if _looks_like_arxiv_author_name(match.group("name"))
    ]
    if len(labeled_authors) >= 2:
        return dedupe_authors(labeled_authors)

    parts = [
        normalize_text(part.strip(" ,;"))
        for part in re.split(r"\s+(?:and|&)\s+|;|\n", normalized)
        if normalize_text(part.strip(" ,;"))
    ]
    authors: list[str] = []
    for part in parts or [normalized]:
        if _looks_like_arxiv_author_name(part) and len(part.split()) <= 4:
            authors.append(part)
            continue
        authors.extend(_split_compact_arxiv_author_sequence(part))
    return dedupe_authors(authors)


def _markers(field: Tag) -> tuple[str, ...]:
    if field.name == "math":
        return tuple(v.get_text(strip=True) for v in field.select("mi, mn"))
    return tuple(field.get_text(strip=True).split(","))


def tabular_author_cells(person: Tag) -> list[Tag]:
    """Identify names printed in separate cells above labelled unit lines."""
    box = person.select_one(":scope > span.ltx_parbox")
    if not box:
        return []
    labels = {
        label.get_text(strip=True)
        for label in box.select(":scope > span.ltx_p > sup.ltx_sup:first-child")
        if isinstance(label.next_sibling, str) and label.next_sibling.strip()
    }
    cells = box.select(
        ":scope > span.ltx_p .ltx_tabular > .ltx_tbody > .ltx_tr > .ltx_td"
    )
    if not cells or not all(
        (label := cell.select_one(":scope > sup.ltx_sup:first-child"))
        and len(cell.find_all("sup", class_="ltx_sup", recursive=False)) == 1
        and label.get_text(strip=True) in labels
        and isinstance(label.previous_sibling, str)
        and label.previous_sibling.strip()
        for cell in cells
    ):
        return []
    return cells


def _people(person: Tag, *, individual: bool) -> list[tuple[str, tuple[str, ...]]]:
    # A failed footnote macro can leave its argument in the name. Require
    # the matching declaration in the paragraph preceding the document title.
    command = person.select_one(":scope > .ltx_ERROR.undefined:only-child")
    if (
        command
        and command.get_text(strip=True) == r"\authfootnotemark"
        and isinstance(command.previous_sibling, str)
        and command.previous_sibling.strip()
        and isinstance(command.next_sibling, str)
        and (number := command.next_sibling.strip()).isdigit()
        and (article := person.find_parent("article"))
        and (title := article.select_one(":scope > h1.ltx_title_document"))
        and (declaration := title.find_previous_sibling())
        and declaration.css.match(".ltx_para")
        and (
            macro := declaration.select_one(":scope > .ltx_ERROR.undefined:first-child")
        )
        and macro.get_text(strip=True) == r"\authfootnotetext"
        and (paragraph := macro.find_next_sibling("p", class_="ltx_p"))
        and re.match(number + r"(?!\d)", paragraph.get_text(strip=True))
    ):
        return [(normalize_text(command.previous_sibling), ())]
    # A single collective byline can include a literal, spaced @.
    if (
        not individual
        and not person.find(True)
        and person.css.match(".ltx_authors > .ltx_creator:only-child > .ltx_personname")
        and " @ " in (name := normalize_text(person.get_text()))
    ):
        return [(name, ())]
    # Compact versions put each marker immediately after the corresponding name.
    # A later line beginning with a marker instead defines an affiliation.
    marked = []
    for marker in person.select("sup, math"):
        before = marker.previous_sibling
        if not isinstance(before, str) or not before.strip():
            break
        name = " ".join(before.split()).lstrip(", ").removeprefix("and ")
        marked.append((name, _markers(marker)))
    if marked:
        return marked
    if individual:
        value = _clean_arxiv_frontmatter_text(person)
        # A discrete creator line can itself be an institution. A trailing
        # institutional term alone cannot establish a second field.
        if _looks_like_arxiv_author_name(value) or (
            not person.find(True)
            and (boundary := _ARXIV_AUTHOR_INSTITUTION_BOUNDARY_PATTERN.search(value))
            and boundary.end() == len(value)
            and not re.search(r"[,;@]", value)
        ):
            return [(value, ())]
    candidate = _candidate_arxiv_author_text_from_person_node(person)
    return [(name, ()) for name in _split_arxiv_author_text(candidate)]


def _field_text(field: Tag) -> str:
    # LaTeXML frontmatter contacts have a label followed by one or more values.
    ignored = [
        "ltx_contact_name",
        "ltx_note_mark",
        "ltx_note_name",
        "ltx_note_type",
        "ltx_tag_note",
    ]
    if "ltx_role_affiliation" in field.get("class", ()):
        # A second byline printed in this field can contain its own footnotes.
        ignored.append("ltx_role_footnote")
    return normalize_text(
        " ".join(t for t in field.strings if not t.find_parent(class_=ignored))
    ).replace(" ,", ",")


def _units(person: Tag, creator: Tag) -> Iterator[tuple[Tag, str | None, str]]:
    # Unit declarations may follow the byline on the next line of the same
    # person span, or live in a contact with multiple labelled addresses.
    fields = creator.select(".ltx_role_affiliation, .ltx_role_address")
    if person.find("br"):
        fields.append(person)
    for field in fields:
        labelled = False
        for marker in field.find_all(["sup", "math"], recursive=False):
            if (
                not labelled
                and field is person
                and isinstance(marker.previous_sibling, str)
                and marker.previous_sibling.strip()
            ):
                continue
            if not isinstance(marker.next_sibling, str):
                continue
            value = normalize_text(marker.next_sibling)
            if not value:
                continue
            labelled = True
            yield marker, "".join(_markers(marker)), value
        if not labelled and field is not person and (value := _field_text(field)):
            yield field, None, value


def _wrapped_units(
    person: Tag, entries: list[tuple[str, tuple[str, ...]]], catalogue: Sequence[str]
) -> list[Tag]:
    """Match a single marked byline and its following, separately labelled lines."""
    if len(entries) < 2 or [name for name, _ in entries] != list(catalogue):
        return []
    if not person.css.match(".ltx_authors > .ltx_creator:only-child > .ltx_personname"):
        return []
    line = person.select_one(":scope > span.ltx_text:only-child")
    if not line:
        return []
    markers = line.select(":scope > sup.ltx_sup")
    units = markers[len(entries) :]
    if not units or not all(
        isinstance(unit.previous_sibling, Tag)
        and unit.previous_sibling.css.match("br.ltx_break")
        and isinstance(unit.next_sibling, str)
        and unit.next_sibling.strip()
        and (end := unit.find_next_sibling())
        and end.css.match("br.ltx_break")
        and unit.get_text(strip=True).isdigit()
        for unit in units
    ):
        return []
    labels = {unit.get_text(strip=True) for unit in units}
    # The star is printed with the number. It has no labelled unit of its own.
    printed = {value.removeprefix("∗") for _, group in entries for value in group}
    return units if len(labels) == len(units) and labels == printed else []


def _continued_byline(
    creator: Tag, authors: list[AuthorRecord], catalogue: Sequence[str]
) -> bool:
    """A comma-continued author list can occupy the final creator's unit lines."""
    notes = creator.select_one(":scope > .ltx_author_notes")
    content = notes and notes.select_one(
        ":scope > .ltx_author_notes_content:only-child"
    )
    if not content:
        return False
    rows = content.find_all(recursive=False)
    if len(rows) < 2 or not all(
        row.css.match(".ltx_contact.ltx_role_affiliation")
        and row.select_one(
            ":scope > .ltx_contact_name:first-child + .ltx_text.ltx_font_bold:last-child"
        )
        and not row.select_one(".ltx_text *")
        for row in rows
    ):
        return False
    values = [_field_text(row) for row in rows]
    suffix = catalogue[len(authors) :]
    if (
        [a.display_name for a in authors] != list(catalogue[: len(authors)])
        or not all(value.endswith(",") for value in values[:-1])
        or " ".join(values) != ", ".join(suffix)
    ):
        return False
    groups = [value.removesuffix(",").split(", ") for value in values]
    if [name for group in groups for name in group] != list(suffix):
        return False
    for row, names in zip(rows, groups, strict=True):
        selector = source_selector(row)
        for name in names:
            authors.append(
                AuthorRecord(
                    f"author-{len(authors) + 1}",
                    name,
                    len(authors),
                    source_selector=selector,
                )
            )
    # Resolution of all sibling selectors must precede changing the tags.
    for row in rows:
        row.find(class_="ltx_contact_name").decompose()
        row.name = "p"
    content.name = "div"
    notes.name = "section"
    notes["data-paper-fetch-section-kind"] = "front_matter"
    creator.find_parent(class_="ltx_authors").insert_before(notes.extract())
    return True


def _split_name_lines(article: Tag, catalogue: Sequence[str]) -> dict[int, list[str]]:
    """Only split a shared, unannotated name when the whole list agrees."""
    people = _arxiv_select(article, "author_person_names")
    if not catalogue or len(people) >= len(catalogue):
        return {}
    # The first paragraph box prints the whole author list. Preserve both
    # boxes as front matter, without treating the following block as a person.
    if len(people) == 2 and all(
        p.select_one(":scope > .ltx_parbox:only-child > .ltx_p") for p in people
    ):
        names = [
            name.strip().removesuffix("*")
            for name in people[0].get_text(" ", strip=True).split(",")
        ]
        if names == list(catalogue):
            for person in people:
                person["data-paper-fetch-byline"] = ""
            return {id(people[0]): names, id(people[1]): []}
    groups = {}
    ordered: list[str] = []
    for person in people:
        if person.select_one(".ltx_parbox"):
            return {}
        # A printed row can carry several separately typeset names. Keep
        # the row boundaries and accept only a complete ordered match.
        parts = []
        if not person.find(True) and re.search("[\u2002\u200a]", person.get_text()):
            parts = [
                part.strip()
                for part in re.split("[\u2002\u2003\u200a]+", person.get_text())
                if part.strip()
            ]
        elif (
            len(bold_names := person.select(":scope > span.ltx_text.ltx_font_bold")) > 2
            and len(bold_names) == len(person.find_all(recursive=False))
            and not any(
                s.strip() for s in person.find_all(string=True, recursive=False)
            )
        ):
            parts = [
                "".join(s for s in name.strings if not s.find_parent("sup"))
                .strip()
                .lstrip("\u200b")
                for name in bold_names
            ]
        if len(parts) > 1:
            groups[id(person)] = parts
            ordered.extend(parts)
            continue
        # Some lines contain a pair of names separated by an ampersand,
        # neighbouring bold spans, or no intervening text at all.
        if not person.find(True) or all(
            t.css.match(".ltx_text.ltx_font_bold, .ltx_role_footnotemark")
            for t in person.find_all(recursive=False)
        ):
            text = " ".join(
                "".join(
                    str(s)
                    for s in person.strings
                    if not s.find_parent(class_="ltx_role_footnotemark")
                ).split()
            )
            pair = list(catalogue[len(ordered) : len(ordered) + 2])
            bold = person.select(":scope > .ltx_text.ltx_font_bold")
            if len(pair) == 2 and (
                not person.find(True)
                and text in {"".join(pair), " & ".join(pair)}
                or [node.get_text(strip=True) for node in bold] == pair
                and text == " ".join(pair)
            ):
                groups[id(person)] = pair
                ordered.extend(pair)
                continue
            if text in catalogue:
                ordered.append(text)
                continue
        names = [part.strip() for part in person.get_text().split("\u2003\n")]
        if len(names) > 1:
            if not person.css.match(
                ".ltx_creator > .ltx_personname:only-child"
            ) or person.find(True):
                return {}
            groups[id(person)] = names
        ordered.extend(names)
    return groups if ordered == list(catalogue) else {}


def _numbered_units(creators: list[Tag], catalogue: Sequence[str]) -> dict[str, Tag]:
    """Last creator rows can be a key for the superscripts on preceding names."""
    if not catalogue or len(creators) <= len(catalogue):
        return {}
    units = {}
    used = set()
    for i, creator in enumerate(creators):
        marker = creator.select_one(
            ":scope > .ltx_personname:only-child > sup.ltx_sup:only-child"
        )
        if not marker or not (key := marker.get_text(strip=True)).isdigit():
            return {}
        before = str(marker.previous_sibling or "").strip()
        after = str(marker.next_sibling or "").strip()
        if i < len(catalogue):
            if before != catalogue[i] or after:
                return {}
            used.add(key)
        elif before or not after or key in units:
            return {}
        else:
            units[key] = marker
    return units if used == set(units) else {}


def _marked_lines(person: Tag, catalogue: Sequence[str]) -> list[str]:
    """Only the first lines of a shared, version-confirmed byline carry stars."""
    if not catalogue or not person.css.match(
        ".ltx_authors > .ltx_creator:only-child > .ltx_personname"
    ):
        return []
    marks = person.find_all(recursive=False)
    if not marks or len(marks) >= len(catalogue):
        return []
    lines = "".join(person.find_all(string=True, recursive=False)).split("\n\u2003 ")
    names = [s.strip() for s in lines]
    if names != list(catalogue):
        return []
    for i, mark in enumerate(marks):
        if not (
            mark.css.match("sup.ltx_sup")
            and mark.get_text(strip=True) == "*"
            and isinstance(mark.previous_sibling, str)
            and mark.previous_sibling.strip() == names[i]
            and isinstance(mark.next_sibling, str)
            and mark.next_sibling.startswith("\n\u2003 ")
        ):
            return []
    return names


def _group_address(creator: Tag) -> Tag | None:
    """A braced mailbox group can end the unit list or precede a linked email."""
    contact = creator.select_one(
        ".ltx_contact.ltx_role_affiliation:has(+ .ltx_contact.ltx_role_email), "
        ".ltx_contact.ltx_role_affiliation:last-child"
    )
    if contact and (
        not (sibling := contact.find_next_sibling())
        or sibling.select_one(':scope > a[href^="mailto:"]')
    ):
        address = contact.select_one(
            ":scope > .ltx_contact_name:first-child + .ltx_text.ltx_font_typewriter:last-child"
        )
        if address and re.fullmatch(
            r"\{[^\s{},@]+(?:,\s*[^\s{},@]+)+\}@[^\s{},@]+",
            _field_text(contact),
        ):
            return contact
    return None


def _author_macros(
    creator: Tag, catalogue: Sequence[str]
) -> list[tuple[Tag, Tag, Tag]]:
    """Read an alternating name/email and address block before macro cleanup."""
    if not catalogue or not creator.css.match(".ltx_authors > .ltx_creator:only-child"):
        return []
    first = creator.select_one(":scope > .ltx_personname:first-child")
    rest = creator.select_one(
        ":scope > .ltx_author_notes:last-child > .ltx_author_notes_content"
    )
    if not first or not rest:
        return []
    lines = [first, *rest.find_all(recursive=False)]
    if len(lines) != 2 * len(catalogue) or not all(
        row.css.match(".ltx_contact.ltx_role_affiliation")
        and row.select_one(":scope > .ltx_contact_name:first-child")
        for row in lines[1:]
    ):
        return []
    records = []
    for name, byline, address in zip(catalogue, lines[::2], lines[1::2], strict=True):
        markers = [
            *byline.select(":scope > .ltx_ERROR.undefined"),
            *address.select(":scope > .ltx_ERROR.undefined"),
        ]
        if (
            [t.get_text(strip=True) for t in markers] != [r"\name", r"\email", r"\addr"]
            or markers[1].parent is not byline
            or markers[2].parent is not address
            or not all(
                isinstance(t.next_sibling, str) and t.next_sibling.strip()
                for t in markers
            )
            or str(markers[0].next_sibling).strip() != name
        ):
            return []
        records.append((markers[0], markers[1], markers[2]))
    return records


def _byline_after_keywords(
    creator: Tag, catalogue: Sequence[str]
) -> tuple[list[Tag], list[Tag]]:
    """Match the printed names, labelled units and the creator's repeated address."""
    if not catalogue or not creator.css.match(
        "article.ltx_document > .ltx_authors > .ltx_creator:only-child"
    ):
        return [], []
    contact = creator.select_one(".ltx_role_email a[href^='mailto:']")
    paragraph = creator.parent.parent.select_one(
        ":scope > .ltx_abstract + .ltx_keywords + div.ltx_para > p.ltx_p:only-child"
    )
    if not contact or not paragraph:
        return [], []
    lines: list[list[Tag]] = [[]]
    for node in paragraph.find_all(recursive=False):
        if node.css.match("br.ltx_break"):
            lines.append([])
        else:
            lines[-1].append(node)
    if len(lines) != 4:
        return [], []
    names, units, address, project = lines
    if not (
        len(names) == len(catalogue)
        and all(
            n.css.match("span.ltx_font_bold")
            and len(n.contents) > 1
            and isinstance(n.contents[0], str)
            and normalize_text(n.contents[0]) == name
            and all(
                isinstance(s, Tag) and s.css.match("sup.ltx_sup")
                for s in n.contents[1:]
            )
            for n, name in zip(names, catalogue, strict=True)
        )
        and all(
            unit.css.match("sup.ltx_sup")
            and isinstance(unit.next_sibling, str)
            and unit.next_sibling.strip()
            for unit in units
        )
        and [s for s in paragraph.find_all(string=True, recursive=False) if s.strip()]
        == [unit.next_sibling for unit in units]
        and len(address) == 1
        and address[0].css.match("span.ltx_font_typewriter")
        and address[0].get_text(strip=True)
        == contact.get_text(strip=True)
        == contact["href"].removeprefix("mailto:")
        and len(project) == 1
        and project[0].css.match("a.ltx_ref.ltx_url[href]")
    ):
        return [], []
    labels = {unit.get_text(strip=True) for unit in units}
    markers = {
        mark.get_text(strip=True) for name in names for mark in name.select("sup")
    }
    if "" in labels or len(labels) != len(units) or labels != markers:
        return [], []
    block = paragraph.parent
    block["data-paper-fetch-source"] = source_selector(block)
    block["data-paper-fetch-section-kind"] = "front_matter"
    block["data-paper-fetch-independent"] = ""
    return names, units


def arxiv_byline(
    article: Tag, source_url: str, *, catalogue_authors: Sequence[str] = ()
) -> dict[str, Any]:
    """Bind the printed byline to its explicit note, unit and identifier owners."""
    creators = _arxiv_select(article, "author_creators")
    authors: list[AuthorRecord] = []
    affiliations: list[AffiliationRecord] = []
    notes: list[AuthorNoteRecord] = []
    contributions: list[ContributionRecord] = []
    funding: list[FundingRecord] = []
    owners: dict[int, list[AuthorRecord]] = {}
    lines = _split_name_lines(article, catalogue_authors)
    numbered = _numbered_units(creators, catalogue_authors)
    for number, unit in numbered.items():
        affiliations.append(
            AffiliationRecord(
                f"affiliation-{len(affiliations) + 1}",
                number,
                normalize_text(unit.next_sibling),
                source_selector(unit),
            )
        )
    starred: list[AuthorRecord] = []
    group_address = None
    if numbered:
        creators = creators[: len(catalogue_authors)]
    for creator in creators or _arxiv_select(article, "author_person_names"):
        person = _arxiv_select_one(creator, "author_person_names") or creator
        if rows := _author_macros(creator, catalogue_authors):
            owners[id(creator)] = []
            for index, (name, email, address) in enumerate(rows, 1):
                author = AuthorRecord(
                    f"author-{index}",
                    str(name.next_sibling).strip(),
                    index - 1,
                    source_selector=source_selector(name),
                )
                authors.append(author)
                aid = f"affiliation-{index}"
                affiliations.append(
                    AffiliationRecord(
                        aid,
                        None,
                        normalize_text(address.next_sibling),
                        source_selector(address),
                    )
                )
                author.affiliation_ids.append(aid)
                key = f"note-{index}"
                notes.append(
                    AuthorNoteRecord(
                        key,
                        "email",
                        [author.author_id],
                        normalize_text(email.next_sibling),
                        [],
                        source_selector(email),
                    )
                )
                author.note_ids.append(key)
                if name.parent is not person:
                    name.parent.find(class_="ltx_contact_name").decompose()
                name.parent.name = address.parent.name = "p"
            symbol = article.select_one(
                ":scope > .ltx_abstract + .ltx_role_footnote"
                " .ltx_note_content > .ltx_note_mark + sup.ltx_sup"
            )
            if (
                symbol
                and isinstance(symbol.next_sibling, str)
                and symbol.next_sibling.strip()
            ):
                marked = [
                    author
                    for author, (name, _, _) in zip(authors, rows, strict=True)
                    if (
                        sup := name.parent.find(
                            "sup", class_="ltx_sup", recursive=False
                        )
                    )
                    and sup.get_text(strip=True) == symbol.get_text(strip=True) != ""
                ]
                if len(marked) == 1:
                    key = f"note-{len(notes) + 1}"
                    notes.append(
                        AuthorNoteRecord(
                            key,
                            "author_note",
                            [marked[0].author_id],
                            normalize_text(symbol.next_sibling),
                            [],
                            source_selector(symbol),
                        )
                    )
                    marked[0].note_ids.append(key)
            creator["data-paper-fetch-source"] = source_selector(creator)
            creator["data-paper-fetch-section-kind"] = "front_matter"
            creator.name = "section"
            creator.find_parent(class_="ltx_authors").insert_before(creator.extract())
            continue
        cells = tabular_author_cells(person)
        detached_names, labelled_units = (
            _byline_after_keywords(creator, catalogue_authors)
            if person is creator
            else ([], [])
        )
        marked_names = _marked_lines(person, catalogue_authors)
        entries: list[tuple[str, tuple[str, ...]]]
        if detached_names:
            entries = [
                (name, tuple(m.get_text(strip=True) for m in field.select("sup")))
                for name, field in zip(catalogue_authors, detached_names, strict=True)
            ]
        elif marked_names:
            entries = [(name, ()) for name in marked_names]
        elif id(person) in lines:
            entries = [(name, ()) for name in lines[id(person)]]
        elif cells:
            entries = [
                (normalize_text(str(marker.previous_sibling)), _markers(marker))
                for cell in cells
                for marker in cell.find_all("sup", class_="ltx_sup", recursive=False)
            ]
        else:
            entries = _people(person, individual=len(creators) > 1)
        if len(creators) == 1 and person.find("br") and catalogue_authors:
            # A marker terminates the adjacent name, even where preceding
            # authors in that same text node have no marker of their own.
            split: list[tuple[str, tuple[str, ...]]] = []
            for name, labels in entries:
                names = name.removeprefix("&").strip().split(", ")
                split.extend((part, ()) for part in names[:-1])
                split.append((names[-1], labels))
            if [name for name, _ in split] == list(catalogue_authors):
                entries = split
        members = []
        locations = detached_names or cells
        for i, (name, _) in enumerate(entries):
            record = AuthorRecord(
                f"author-{len(authors) + 1}",
                name,
                len(authors),
                source_selector=source_selector(locations[i] if locations else person),
            )
            members.append(record)
            authors.append(record)
        if numbered:
            members[0].affiliation_ids = [
                a.affiliation_id
                for a in affiliations
                if a.source_label in entries[0][1]
            ]
        # A note following the whole grid does not identify one of its cells.
        owners[id(creator)] = [] if locations or marked_names else members
        if lines.get(id(person)) and person.select_one(".ltx_parbox"):
            # The two paragraph boxes have already been checked against the
            # complete catalogue. Only a literal star in the name box can
            # refer to the star in the separate contribution key.
            symbol = article.select_one(
                ":scope > .ltx_role_footnotetext:has(+ h1.ltx_title_document) "
                ".ltx_note_content > .ltx_note_type + math"
            )
            if (
                symbol
                and isinstance(symbol.previous_sibling, str)
                and symbol.previous_sibling.strip() == "*,"
                and symbol.get("alttext") == r"\dagger"
                and isinstance(symbol.next_sibling, str)
                and symbol.next_sibling.strip() == "denote equal contribution."
            ):
                marked = [
                    author
                    for author, printed in zip(
                        members,
                        person.get_text(" ", strip=True).split(","),
                        strict=True,
                    )
                    if printed.strip() == author.display_name + "*"
                ]
                if len(marked) > 1:
                    key = f"contribution-{len(contributions) + 1}"
                    contributions.append(
                        ContributionRecord(
                            key,
                            "equal_contribution",
                            [a.author_id for a in marked],
                            symbol.next_sibling.strip(),
                            [],
                            source_selector(symbol.parent),
                        )
                    )
                    for author in marked:
                        author.contribution_ids.append(key)
                        author.equal_contribution = True
        if (
            len(members) > 1
            and [a.display_name for a in members] == list(catalogue_authors)
            and (address := _group_address(creator))
        ):
            group_address = address
        if marked_names:
            starred = members[: len(person.find_all("sup", recursive=False))]
        if len(members) == 1:
            members[0].identifiers = [
                a["href"] for a in creator.select(".ltx_role_orcid a[href]")
            ]
        if (
            creators
            and creator is creators[-1]
            and len(catalogue_authors) > len(authors)
            and _continued_byline(creator, authors, catalogue_authors)
        ):
            continue
        units = list(_units(person, creator))
        if [a.display_name for a in members] == list(catalogue_authors):
            # A correspondent field can be a key for several different
            # author roles. Resolve each symbol in place, including two
            # symbols attached to the same name.
            keys = creator.select(".ltx_role_correspondent > .ltx_text > sup.ltx_sup")
            for marker in keys:
                symbol = marker.get_text(strip=True)
                value = normalize_text(str(marker.next_sibling)).removeprefix(": ")
                group = [
                    a
                    for a, (_, marks) in zip(members, entries, strict=True)
                    if symbol in marks
                ]
                if (
                    not group
                    or sum(key.get_text(strip=True) == symbol for key in keys) != 1
                    or not isinstance(marker.next_sibling, str)
                ):
                    continue
                linked = [a.author_id for a in group]
                position = source_selector(marker)
                if value.casefold() == "corresponding author.":
                    key = f"note-{len(notes) + 1}"
                    notes.append(
                        AuthorNoteRecord(
                            key, "correspondence", linked, value, [], position
                        )
                    )
                    for author in group:
                        author.corresponding = True
                        author.note_ids.append(key)
                elif value.casefold() in {"core contributors.", "project lead."}:
                    key = f"contribution-{len(contributions) + 1}"
                    contributions.append(
                        ContributionRecord(
                            key, "contribution", linked, value, [], position
                        )
                    )
                    for author in group:
                        author.contribution_ids.append(key)
        wrapped = (
            _wrapped_units(person, entries, catalogue_authors) if not units else []
        )
        if wrapped or labelled_units:
            units.extend(
                (unit, unit.get_text(strip=True), normalize_text(unit.next_sibling))
                for unit in wrapped or labelled_units
            )
        if cells:
            units.extend(
                (unit, unit.get_text(strip=True), normalize_text(unit.next_sibling))
                for unit in person.select(
                    ":scope > .ltx_parbox > .ltx_p > sup.ltx_sup:first-child"
                )
                if isinstance(unit.next_sibling, str) and unit.next_sibling.strip()
            )
        symbols = [label for _, label, _ in units if label]
        if (
            [a.display_name for a in members] == list(catalogue_authors)
            and symbols
            and all(len(s) == 1 for s in symbols)
            and len(set(symbols)) == len(symbols)
            and all(
                c in symbols for _, labels in entries for mark in labels for c in mark
            )
        ):
            entries = [(name, tuple("".join(labels))) for name, labels in entries]
        continued = False
        for field, label, value in units:
            # A layout argument precedes a bold continuation of the byline
            # in an affiliation row. Only the complete catalogue suffix can
            # identify it. The printed contact is left in the document.
            if (
                not label
                and (
                    line := field.select_one(
                        ":scope > .ltx_contact_name:first-child + .ltx_text.ltx_font_bold:last-child"
                    )
                )
                and isinstance(line.previous_sibling, str)
                and line.previous_sibling.strip() == "[1pt]"
            ):
                names_tail = ", ".join(catalogue_authors[len(authors) :])
                if (
                    names_tail
                    and line.get_text(strip=True) == names_tail
                    and [a.display_name for a in authors]
                    == list(catalogue_authors[: len(authors)])
                ):
                    value = names_tail
                    continued = True
            elif continued and not label and value.startswith("[1pt]"):
                # The remaining rows are shared with the continued byline.
                # Keep the printed layout argument in the reading copy only.
                value = value.removeprefix("[1pt]").strip()
                link = field.select_one(":scope > a.ltx_url[href]:last-child")
                mailbox = field.select_one(":scope > .ltx_font_typewriter:last-child")
                if (link and link["href"] == value) or (
                    mailbox and re.fullmatch(r"\{[^{}@]+\}@[^\s{}@]+", value)
                ):
                    notes.append(
                        AuthorNoteRecord(
                            f"note-{len(notes) + 1}",
                            "author_note" if link else "email",
                            [],
                            value,
                            [value] if link else [],
                            source_selector(field),
                        )
                    )
                    continue
            if (
                label
                and value.casefold() == "equal contribution."
                and symbols.count(label) == 1
            ):
                credited = [
                    a
                    for a, (_, labels) in zip(members, entries, strict=True)
                    if label in labels
                ]
                key = f"contribution-{len(contributions) + 1}"
                contributions.append(
                    ContributionRecord(
                        key,
                        "equal_contribution",
                        [a.author_id for a in credited],
                        value,
                        [],
                        source_selector(field),
                    )
                )
                for author in credited:
                    author.contribution_ids.append(key)
                    author.equal_contribution = True
                continue
            if field is group_address:
                continue
            uid = f"affiliation-{len(affiliations) + 1}"
            affiliations.append(
                AffiliationRecord(uid, label, value, source_selector(field))
            )
            for owner, (_, labels) in zip(members, entries, strict=True):
                if wrapped:
                    labels = tuple(mark.removeprefix("∗") for mark in labels)
                if (label and label in labels) or (
                    not label and len(members) == 1 and not continued
                ):
                    owner.affiliation_ids.append(uid)
        if wrapped:
            # Keep the complete front matter once. The adjoining creator note
            # must not repeat this entire byline and its contact links.
            person["data-paper-fetch-source"] = source_selector(person)
            person["data-paper-fetch-section-kind"] = "front_matter"
            person.name = "section"
            creator.find_parent(class_="ltx_authors").insert_before(person.extract())

    fields = article.select(
        ".ltx_authors .ltx_role_email, .ltx_authors .ltx_contact.ltx_role_thanks, "
        ".ltx_authors :is(.ltx_personname, .ltx_role_affiliation) .ltx_role_footnote .ltx_note_content, "
        ".ltx_role_thanks .ltx_note_content, "
        "h1.ltx_title_document .ltx_pubnote.ltx_role_thanks"
    )
    if group_address:
        fields.insert(0, group_address)
    # Detached definitions can repeat the same symbol or explicitly
    # identify the starred authors by position.
    detached = article.select_one(
        ":scope > .ltx_abstract + .ltx_note.ltx_role_footnotetext"
        if starred
        else ":scope > .ltx_abstract + .ltx_pagination.ltx_role_newpage:empty "
        "+ .ltx_note.ltx_role_footnotetext"
    )
    definition = None
    credited = []
    if detached and list(catalogue_authors) == [a.display_name for a in authors]:
        symbol = detached.select_one(":scope > sup.ltx_note_mark")
        content = detached.select_one(".ltx_note_content")
        repeated = content and content.select_one(":scope > sup.ltx_note_mark")
        if (
            symbol
            and repeated
            and symbol.get_text(strip=True) == repeated.get_text(strip=True) != ""
        ):
            marker = symbol.get_text(strip=True)
            statement = _field_text(content).casefold()
            if (
                starred
                and len(starred) == 2
                and re.fullmatch(
                    r"(?:the )?first two authors contributed equally\.", statement
                )
            ):
                credited = starred
            elif statement in {"equal contribution.", "equal contributions."}:
                credited = [
                    group[0]
                    for c in creators
                    if len(group := owners[id(c)]) == 1
                    and (
                        mark := c.select_one(
                            ":scope > .ltx_personname > sup.ltx_sup:only-child"
                        )
                    )
                    and mark.get_text(strip=True) == marker
                ]
            if len(credited) > 1 and all(
                a.source_label != marker for a in affiliations
            ):
                definition = content
                fields.append(definition)
    for field in fields:
        value = _field_text(field)
        creator = field.find_parent(class_="ltx_creator")
        group = owners.get(id(creator), [])
        if field is definition:
            group = credited
        elif field is group_address or field.find_parent(class_="ltx_role_affiliation"):
            # This note belongs to the printed row. Only the matching
            # versioned author list can establish the individual owner.
            group = []
        elif not creator:
            group = [a for a in authors if value.startswith(a.display_name + " ")]
        linked = [a.author_id for a in group]
        links = [urljoin(source_url, a["href"]) for a in field.select("a[href]")]
        position = source_selector(field)
        declaration = value
        if field.find_parent(class_="ltx_thanks_contribution") and (
            line := field.find("br", class_="ltx_break", recursive=False)
        ):
            # A code-availability sentence and URL can follow on a new line.
            if isinstance(line.previous_sibling, str):
                declaration = line.previous_sibling.strip()
        if (
            field is definition
            or "contributed equally" in value.casefold()
            or (
                field.find_parent(
                    class_=["ltx_thanks_contribution", "ltx_role_footnote"]
                )
                and declaration.casefold()
                in {"equal contribution.", "equal contributions."}
            )
        ):
            key = f"contribution-{len(contributions) + 1}"
            contributions.append(
                ContributionRecord(
                    key, "equal_contribution", linked, value, links, position
                )
            )
            for author in group:
                author.contribution_ids.append(key)
                author.equal_contribution = True
        else:
            key = f"note-{len(notes) + 1}"
            role = (
                "email"
                if field is group_address or "ltx_role_email" in field.get("class", ())
                else "thanks"
            )
            if field.find_parent(class_="ltx_thanks_correspondence") or (
                field.find_parent(class_="ltx_role_footnote")
                and value.casefold()
                in {"corresponding author.", "corresponding authors."}
            ):
                role = "correspondence"
                for author in group:
                    author.corresponding = True
            notes.append(AuthorNoteRecord(key, role, linked, value, links, position))
            for author in group:
                author.note_ids.append(key)
            if field.find_parent(class_="ltx_thanks_funding"):
                funding.append(
                    FundingRecord(
                        f"funding-{len(funding) + 1}", None, [], linked, value, position
                    )
                )
    for field in article.select(
        ':scope > .ltx_para[data-paper-fetch-section-kind="back_matter"]:has(+ .ltx_bibliography), '
        'section[data-paper-fetch-section-kind="back_matter"]:not(.ltx_appendix, .ltx_bibliography)'
    ):
        heading = field.select_one(":scope > .ltx_title")
        title = heading.get_text(strip=True).casefold() if heading else ""
        for paragraph in field.select(".ltx_p"):
            value = " ".join(paragraph.get_text().split())
            if title == "declarations" and paragraph.find_parent("li"):
                if value.startswith(("Author contribution:", "Author contributions:")):
                    # A statement using initials alone has no explicit author key.
                    contributions.append(
                        ContributionRecord(
                            f"contribution-{len(contributions) + 1}",
                            "contribution",
                            [],
                            value,
                            [
                                urljoin(source_url, a["href"])
                                for a in paragraph.select("a[href]")
                            ],
                            source_selector(paragraph),
                        )
                    )
                    continue
                if not value.startswith("Funding:"):
                    continue
            elif not (
                (not title or title.startswith("acknowledg"))
                and re.search(
                    r"\b(?:was supported|was partially supported by|is (?:also )?supported by|acknowledges support from)\b",
                    value,
                )
            ):
                continue
            recipients = [
                a.author_id
                for a in authors
                if re.search(
                    r"(?<!\w)"
                    + re.escape(a.display_name)
                    + r" (?:was|is) supported by\b",
                    value,
                )
            ]
            funding.append(
                FundingRecord(
                    f"funding-{len(funding) + 1}",
                    None,
                    [],
                    recipients,
                    value,
                    source_selector(paragraph),
                )
            )
    result = byline_payload(authors, affiliations, notes, contributions, funding)
    if authors:
        result["authors"] = [a.display_name for a in authors]
    return result


_ARXIV_UNDEFINED_MACRO_PATTERN = re.compile(r"^\\[A-Za-z@]+\*?$")


def _clean_official_html_latexml_noise(article: Any) -> dict[str, int]:
    if not isinstance(article, Tag):
        return {
            "latexml_error_nodes_removed": 0,
            "figure_alt_placeholders_removed": 0,
            "math_nodes_normalized": 0,
            "footnote_nodes_normalized": 0,
        }

    removed_error_nodes = 0
    # Extended-data figures can carry a caption as a text-only panel paragraph
    # rather than figcaption. Retain that original caption, including its math.
    for figure in article.select("figure.ltx_figure"):
        if figure.find("figcaption") is not None:
            continue
        for panel in figure.select("p.ltx_figure_panel"):
            if panel.find(["img", "object", "svg"]) is None and re.match(
                r"(?:Extended Data Figure|Figure|Fig\.?)\s+\d",
                normalize_text(panel.get_text(" ", strip=True)),
            ):
                panel.name = "figcaption"
                _mark_arxiv_math(panel)
    for node in list(_arxiv_select(article, "latexml_error_nodes")):
        if not isinstance(node, Tag) or node.find(True) or node.find_parent("math"):
            continue
        classes = class_tokens(node)
        text = normalize_text(node.get_text("", strip=True))
        if ("ltx_error" in classes or "undefined" in classes) and (
            not text or _ARXIV_UNDEFINED_MACRO_PATTERN.fullmatch(text)
        ):
            node.decompose()
            removed_error_nodes += 1

    removed_alt_placeholders = 0
    for image in article.find_all("img"):
        if not isinstance(image, Tag):
            continue
        alt_text = normalize_text(str(image.get("alt") or ""))
        if alt_text and not html_assets.clean_noisy_image_alt_text(alt_text):
            del image["alt"]
            removed_alt_placeholders += 1

    math_nodes_normalized = len(_arxiv_select(article, "math_nodes"))
    footnote_nodes_normalized = _normalize_official_html_latexml_notes(article)

    return {
        "latexml_error_nodes_removed": removed_error_nodes,
        "figure_alt_placeholders_removed": removed_alt_placeholders,
        "math_nodes_normalized": math_nodes_normalized,
        "footnote_nodes_normalized": footnote_nodes_normalized,
    }


def _normalize_official_html_latexml_notes(article: Any) -> int:
    if not isinstance(article, Tag):
        return 0
    normalized_count = 0
    factory = BeautifulSoup("", ARXIV_HTML_PARSER)
    by_paragraph: dict[int, Tag] = {}
    for note in list(_arxiv_select(article, "note_nodes")):
        if not isinstance(note, Tag):
            continue
        classes = class_tokens(note)
        standalone = note.css.match(
            "article.ltx_document > span.ltx_role_footnotetext, "
            "article.ltx_document > .ltx_keywords + span.ltx_note.ltx_role_affiliationnotice"
        )
        if not standalone and not classes & {
            "ltx_role_footnote",
            "ltx_role_endnote",
            "ltx_role_footnotetext",
        }:
            continue
        marker_node = _arxiv_select_one(note, "note_markers")
        marker = normalize_text(
            marker_node.get_text(" ", strip=True)
            if isinstance(marker_node, Tag)
            else ""
        )
        content_node = _arxiv_select_one(note, "note_content")
        if not isinstance(content_node, Tag):
            continue

        content = copy.deepcopy(content_node)
        if not isinstance(content, Tag):
            continue
        for duplicate_marker in _arxiv_select(content, "note_markers"):
            duplicate_marker.decompose()
        for duplicate_marker in content.select(".ltx_tag_note, .ltx_note_type"):
            duplicate_marker.decompose()
        content.name = "p"
        if "ltx_role_footnotetext" in classes and not standalone:
            if note.find_parent("figcaption"):
                content["data-paper-fetch-table-note"] = ""
            note.replace_with(content)
            normalized_count += 1
            continue
        if not marker and not content.contents:
            continue

        note.clear()
        if marker:
            sup = factory.new_tag("sup")
            if marker_node and (path := marker_node.get("data-paper-fetch-path")):
                sup["data-paper-fetch-path"] = path
            sup.string = marker
            if not standalone:
                note.append(sup)
        if content.contents:
            paragraph = content
            if marker:
                paragraph.insert(0, " ")
                paragraph.insert(0, copy.deepcopy(sup))
            # A definition inside a grid is a note of that table. Keep the
            # callout in the cell and pass the definition to its own caption.
            cell = note.find_parent(["td", "th"])
            owner = cell.find_parent("figure") if cell else None
            if owner and (
                caption := owner.select_one(":scope > figcaption:has(.ltx_tag_table)")
            ):
                paragraph["data-paper-fetch-table-note"] = ""
                caption.append(paragraph)
                normalized_count += 1
                continue
            # The whole list is a single reading block. Inserting a Notes
            # section after an inner list would leave it in the parent item.
            lists = note.find_parents(["ol", "ul"])
            anchor = (
                (lists[-1] if lists else None)
                or note.find_parent(["p", "figcaption", "li"])
                or note.find_parent(SECTION_HEADING_PATTERN)
                or note
            )
            local = by_paragraph.get(id(anchor))
            if local is None:
                address = source_selector(note)
                local = factory.new_tag(
                    "section",
                    attrs={
                        "data-paper-fetch-section-kind": "back_matter",
                        "data-paper-fetch-source": address,
                        "data-paper-fetch-local-note": "",
                    },
                )
                title = factory.new_tag(
                    "h2", attrs={"data-paper-fetch-source": address}
                )
                if path := note.get("data-paper-fetch-path"):
                    local["data-paper-fetch-path"] = title["data-paper-fetch-path"] = (
                        path
                    )
                title["data-paper-fetch-generated-heading"] = ""
                if standalone:
                    local["data-paper-fetch-independent"] = ""
                title.string = "Notes"
                local.append(title)
                anchor.insert_after(local)
                by_paragraph[id(anchor)] = local
            local.append(paragraph)
        normalized_count += 1
    return normalized_count
