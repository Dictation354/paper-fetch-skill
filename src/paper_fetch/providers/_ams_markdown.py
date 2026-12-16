"""AMS full-text tab selection and source-ordered section rendering."""

from __future__ import annotations

import re

from ..common_patterns import FIGURE_LABEL_PATTERN, TABLE_LABEL_PATTERN
from ..utils import normalize_text
from ._ams_authors import affiliation_sections, extract_authors
from ._ams_references import meta_references, take_references

AMS_PROSE_PARENTHESIS_PATTERN = re.compile(
    r"(</(?:sub|sup)>)(\((?P<inner>[^()\n]{1,120})\))",
    flags=re.IGNORECASE,
)


def _ams_parenthetical_looks_like_math_argument(value: str) -> bool:
    normalized = normalize_text(value)
    if not normalized:
        return True
    token_match = re.fullmatch(
        r"[\w\u0370-\u03ffµμ]+\s*(?:[,;]\s*[\w\u0370-\u03ffµμ]+)*",
        normalized,
        flags=re.IGNORECASE,
    )
    if token_match:
        tokens = re.findall(r"[\w\u0370-\u03ffµμ]+", normalized)
        return bool(tokens) and all(
            len(token) == 1 or token.isdigit() for token in tokens
        )
    return bool(re.fullmatch(r"[0-9\s,.;:+\-−*/=<>^_{}\[\]\\|]+", normalized))


def _restore_ams_prose_parenthesis_match(match: re.Match[str]) -> str:
    inner = match.group("inner")
    if _ams_parenthetical_looks_like_math_argument(inner):
        return match.group(0)
    if re.search(r"[A-Za-z\u0370-\u03ffµμ]{2,}", normalize_text(inner)):
        return f"{match.group(1)} {match.group(2)}"
    return match.group(0)


def _normalize_ams_markdown_text(markdown_text: str) -> str:
    text = re.sub(r"\bFig\s+\.\s+", "Fig. ", markdown_text)
    text = re.sub(r"\bFigure\s+\.\s+", "Figure ", text)
    text = re.sub(r"\bTable\s+\.\s+", "Table ", text)
    for pattern, replacement in (
        (r"<(sup|sub)>\s*<\1>(.*?)</\1>\s*</\1>", r"<\1>\2</\1>"),
        (
            r"<sub>\s*([^<>]*?)\s*</sub>\s*<sub>\s*([,;])\s*</sub>\s*<sub>\s*([^<>]*?)\s*</sub>",
            r"<sub>\1\2\3</sub>",
        ),
        (
            r"<sub>\s*([^<>]*?)\s*</sub>\s*<sub>\s*([,;][^<>]*?)\s*</sub>",
            r"<sub>\1\2</sub>",
        ),
        (r"</sup>\s*<sup>\s*([,;])\s*</sup>\s*<sup>", r"</sup>\1<sup>"),
        (r"(\*[\w\u0370-\u03ffµμ]+\*)\s+<(sub|sup)>", r"\1<\2>"),
    ):
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    text = AMS_PROSE_PARENTHESIS_PATTERN.sub(_restore_ams_prose_parenthesis_match, text)
    return text


def _normalize_ams_label_text(text: str, *, kind: str | None = None) -> str:
    normalized = normalize_text(text)
    if not normalized:
        return ""
    if kind in {None, "figure"}:
        normalized = FIGURE_LABEL_PATTERN.sub(
            lambda m: (
                f"{'Figure' if m.group(0).lower().startswith('figure') else 'Fig.'} {m.group(1)}."
            ),
            normalized,
        )
    if kind in {None, "table"}:
        normalized = TABLE_LABEL_PATTERN.sub(
            lambda m: f"Table {m.group(1)}.", normalized
        )
    return normalized


def mark_unavailable_formulas(article, failures):
    """Replace only rendered image fallbacks whose complete source set is gone."""
    from ..models.quality import apply_quality_assessment

    missing = set()
    for failure in failures:
        if failure.get("kind") != "formula":
            continue
        replies = [*failure.get("candidate_failures", []), failure]
        urls = set(failure.get("formula_urls") or [failure.get("source_url")])
        if urls == {r.get("source_url") for r in replies} and all(
            attempt.get("status") in (404, 410)
            for reply in replies
            for attempt in [reply, *reply.get("recovery_attempts", [])]
        ):
            missing.update(urls)
    if not missing:
        return
    count = 0
    for section in article.sections:
        for url in missing:
            token = f"![Formula]({url})"
            count += section.text.count(token) + section.heading.count(token)
            section.text = section.text.replace(token, "[Formula unavailable]")
            section.heading = section.heading.replace(token, "[Formula unavailable]")
    if count:
        losses = article.quality.semantic_losses
        losses.formula_missing_count += count
        losses.formula_fallback_count = max(
            losses.rejected_tex_count, losses.formula_fallback_count - count
        )
        apply_quality_assessment(
            article, semantic_losses=losses, extra_flags=article.quality.flags
        )


def _prepare_objects(scope, soup, source_url, losses):
    from urllib.parse import urljoin

    from ..markdown.images import render_markdown_image
    from ._ams_dom import _ams_inline_image
    from .atypon_browser_workflow.formulas import _normalize_display_formula_blocks

    _normalize_display_formula_blocks(scope, losses)
    for obj in scope.select("figure, .tableWrap"):
        kind = "figure" if obj.name == "figure" else "table"
        label_node = (
            obj.select_one(".figure-text-wrapper > figcaption")
            if kind == "figure"
            else obj.select_one(".tableWrapLabel")
        )
        image = _ams_inline_image(obj)
        label = normalize_text(str(image.get("alt") or "")) if image else ""
        if not label and label_node:
            label = label_node.get_text(" ", strip=True)
        label = _normalize_ams_label_text(label, kind=kind)
        if kind == "figure":
            label = re.sub(r"^Fig\.\s*", "Figure ", label, flags=re.I)
        if image:
            target = (
                image.get("data-full-size")
                or image.get("data-image-src")
                or image.get("data-src")
                or image.get("src")
            )
            if target:
                url = urljoin(source_url, target)
                block = soup.new_tag("div", attrs={"data-paper-fetch-markdown": "1"})
                block.string = render_markdown_image(kind, label or kind.title(), url)
                image.replace_with(block)
        if label_node:
            label_node.name = "div"
            if label:
                original = _normalize_ams_label_text(
                    label_node.get_text(" ", strip=True), kind=kind
                )
                if kind == "figure":
                    original = re.sub(r"^Fig\.\s*", "Figure ", original, flags=re.I)
                if original.rstrip(".") == label.rstrip("."):
                    prefix = soup.new_tag(
                        "span", attrs={"data-paper-fetch-markdown": "1"}
                    )
                    prefix.string = f"**{original.rstrip('.')}.**"
                    following = label_node.find_next_sibling()
                    if (
                        kind == "figure"
                        and following is not None
                        and following.name == "p"
                    ):
                        following.insert(0, " ")
                        following.insert(0, prefix)
                        label_node.decompose()
                    else:
                        label_node.clear()
                        label_node.append(prefix)
        obj.name = "div"
        obj["data-paper-fetch-nonprose"] = "1"


def extract_source_markdown(soup, source_url, *, title, metadata, html_text):
    from dataclasses import asdict

    from ..extraction.markdown_render.sections import (
        mark_source_selectors,
        render_source_sections,
        source_section_payload,
    )
    from ..formula.validation import capture_formula_diagnostics
    from ..models.schema import Section, SemanticLosses
    from ..quality.html_availability import (
        assess_html_fulltext_availability,
        require_source_html_fulltext,
    )
    from ._ams_dom import _normalize_ams_dom, take_ams_keywords

    display = soup.select_one(".container-fulltext-display")
    scope = display if display is not None else soup
    body = (
        scope.select_one("#contentRoot")
        or scope.select_one("#articleBody")
        or scope.select_one(".component-content-html")
    )
    regions = scope.select(
        "section.abstract, section[role=doc-abstract], #abstracts, .abstractSection, .NLM_abstract, contributor-notes"
    )
    if body:
        regions.append(body)
    chosen = {id(n) for n in regions}
    roots = [
        n
        for n in scope.find_all()
        if id(n) in chosen and not any(id(p) in chosen for p in n.parents)
    ]
    references: list[dict[str, str | None]] = []
    keywords = take_ams_keywords(scope, source_url)
    evidence: list[Section] = []
    sections = affiliation_sections(soup, source_url)
    losses = SemanticLosses()
    for root in roots:
        for n in [
            root,
            *root.select(
                ".section, section, app, ack, .footnoteGroup, .refSection, #bibliography, [role=doc-bibliography]"
            ),
        ]:
            if (
                n.name == "contributor-notes"
                or n.name in {"app", "ack"}
                or set(n.get("class", [])) & {"footnoteGroup", "refSection"}
                or n.get("id") == "bibliography"
                or n.get("role") == "doc-bibliography"
            ):
                n["data-paper-fetch-section-kind"] = "back_matter"
            elif (
                n.name == "section"
                and (
                    "abstract" in n.get("class", []) or n.get("role") == "doc-abstract"
                )
                or set(n.get("class", [])) & {"abstractSection", "NLM_abstract"}
                or n.get("id") == "abstracts"
            ):
                n["data-paper-fetch-section-kind"] = "abstract"
            if n.name == "div" and "section" in n.get("class", []):
                n["data-paper-fetch-section-kind"] = n.get(
                    "data-paper-fetch-section-kind", ""
                )
                if (
                    n.find_previous_sibling()
                    and n.find_previous_sibling().name == "ack"
                    and (h := n.find("h2", recursive=False))
                    and h.get_text(strip=True).rstrip(".").casefold()
                    in {"data availability", "data availability statement"}
                ):
                    n["data-paper-fetch-section-kind"] = "data_availability"
        mark_source_selectors(root)
        if root.name == "contributor-notes":
            # The AMS license notice and author correspondence share a component.
            for p in root.select('div[id="n101"] > p'):
                if p.select_one(
                    'a[href="http://www.ametsoc.org/PUBSReuseLicenses"], a[href="https://creativecommons.org/licenses/by/4.0/"]'
                ) and re.fullmatch(
                    r"(?:© \d{4} American Meteorological Society\. )?This published article is licensed under the terms of (?:the default AMS reuse license\. For information regarding reuse of this content and general copyright information, consult the AMS Copyright Policy \(\s*www\.ametsoc\.org/PUBSReuseLicenses\s*\)\.|a Creative Commons Attribution 4\.0 International \(CC BY 4\.0\) License\s*\.)",
                    p.get_text(" ", strip=True),
                ):
                    p.decompose()
        references.extend(take_references(root, source_url=source_url))
        _normalize_ams_dom(root, source_sections=True, source_url=source_url)
        _prepare_objects(root, soup, source_url, losses)
        sections.extend(
            render_source_sections(
                root, source_url=source_url, evidence=evidence if root is body else None
            )
        )
    for section in sections:
        section.text = _normalize_ams_markdown_text(section.text)
    markdown, payload = source_section_payload(sections, title=title)
    meta = dict(metadata or {})
    if payload["abstract_text"]:
        meta["abstract"] = payload["abstract_text"]
    diagnostics = assess_html_fulltext_availability(
        markdown,
        meta,
        provider="ams",
        title=title,
        final_url=source_url,
        html_text=html_text,
        confirmed_body_sections=evidence,
        container_tag="article",
    )
    capture_formula_diagnostics(losses, count_fallbacks=True)
    payload.update(
        extracted_authors=extract_authors(html_text),
        keywords=keywords,
        references=references or meta_references(soup),
        availability_diagnostics=diagnostics.to_dict(),
        semantic_losses=asdict(losses),
        container_scope="article",
        container_tag="article",
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload
