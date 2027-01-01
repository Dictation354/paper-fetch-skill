"""AMS full-text tab selection and source-ordered section rendering."""

from __future__ import annotations

import re

from ._ams_authors import affiliation_sections, extract_authors
from ._ams_references import take_references
from ._html_references import meta_references


def mark_unavailable_formulas(article, failures):
    """Keep the formula object, and mark it missing only for a complete 404/410 set."""
    from ..models.quality import apply_quality_assessment

    if not article.object_registry:
        return
    count = 0
    for failure in failures:
        if failure.get("kind") != "formula":
            continue
        replies = [*failure.get("candidate_failures", []), failure]
        if not all(
            attempt.get("status") in (404, 410)
            for reply in replies
            for attempt in [reply, *reply.get("recovery_attempts", ())]
        ):
            continue
        urls = {reply.get("source_url") for reply in replies}
        for obj in article.object_registry.objects.values():
            if obj.kind != "formula" or obj.source_anchor != failure.get("anchor_key"):
                continue
            for rep in obj.representations:
                loc = rep.source_locator
                if (
                    rep.selected
                    and not rep.media_id
                    and urls == set(loc.get("formula_urls") or [loc.get("url")])
                ):
                    rep.evidence["unavailable"] = True
                    count += 1
    if count:
        losses = article.quality.semantic_losses
        losses.formula_missing_count += count
        losses.formula_fallback_count = max(
            losses.rejected_tex_count, losses.formula_fallback_count - count
        )
        apply_quality_assessment(
            article, semantic_losses=losses, extra_flags=article.quality.flags
        )


def extract_source_markdown(soup, source_url, *, title, metadata, html_text):

    from ..extraction.markdown_render.sections import (
        BodyEvidence,
        mark_source_selectors,
        render_source_sections,
        source_section_payload,
    )
    from ..extraction.source_ledger import current_sources
    from ..quality.html_availability import (
        assess_html_fulltext_availability,
        require_source_html_fulltext,
    )
    from ._ams_assets import prepare_objects
    from ._ams_dom import (
        _normalize_ams_dom,
        recover_ams_gallery,
        remove_ams_license_icon,
        take_ams_keywords,
    )
    from ._ams_snapshot import restore_article_math

    display = soup.select_one(".container-fulltext-display")
    scope = display if display is not None else soup
    restore_article_math(scope)
    remove_ams_license_icon(soup, scope, source_url)
    body = (
        scope.select_one("#contentRoot")
        or scope.select_one("#articleBody")
        or scope.select_one(".component-content-html")
    )
    regions = scope.select(
        "section.abstract, section[role=doc-abstract], #abstracts, .abstractSection, .NLM_abstract, contributor-notes"
    )
    if body:
        recover_ams_gallery(soup, body, source_url)
        regions.append(body)
    chosen = {id(n) for n in regions}
    roots = [
        n
        for n in scope.find_all()
        if id(n) in chosen and not any(id(p) in chosen for p in n.parents)
    ]
    references: list[dict[str, str | None]] = []
    keywords = take_ams_keywords(scope, source_url)
    evidence: list[BodyEvidence] = []
    sections, byline = affiliation_sections(soup, scope, source_url)
    formula_fallbacks = 0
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
        formula_fallbacks += _normalize_ams_dom(root, source_url=source_url)
        prepare_objects(root, source_url)
        sections.extend(
            render_source_sections(
                root, source_url=source_url, evidence=evidence if root is body else None
            )
        )
    sources = current_sources.get()
    assert sources and sources.registry is not None
    markdown, payload = source_section_payload(sections, title=title)
    payload["semantic_losses"]["formula_fallback_count"] += formula_fallbacks + sum(
        obj.kind == "formula" for obj in sources.registry.objects.values()
    )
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
    selected = extract_authors(html_text)
    cards = byline.get("author_records", ())
    if len(selected) == len(cards) and soup.select_one('meta[name="citation_author"]'):
        conflicts = [
            {
                "field": f"authors[{i}]",
                "selected": name,
                "selected_source": "meta[citation_author]",
                "alternative": card["display_name"],
                "alternative_source": card["source_selector"],
                "reason": "citation_author_priority",
            }
            for i, (name, card) in enumerate(zip(selected, cards, strict=True))
            if name != card["display_name"]
        ]
        if conflicts:
            byline["field_conflicts"] = conflicts
    payload.update(
        extracted_authors=selected,
        attribution=byline,
        keywords=keywords,
        references=references or meta_references(soup),
        availability_diagnostics=diagnostics.to_dict(),
        container_scope="article",
        container_tag="article",
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload
