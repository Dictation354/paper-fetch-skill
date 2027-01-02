"""Article rendering and asset block helpers."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any
from urllib.parse import unquote, urljoin

from ..acquisition import is_pdf_article
from ..common_patterns import EXTENDED_DATA_FIGURE_LABEL
from ..markdown.images import render_markdown_image, short_image_alt
from ..utils import normalize_reference_raw, normalize_text, safe_text
from .markdown import (
    NATURE_TABLE_LIKE_FIGURE_ASSET_PATTERN,
    NUMBERED_REFERENCE_PATTERN,
    TABLE_LIKE_FIGURE_ASSET_PATTERN,
    image_reference_candidates,
    image_references_match,
    iter_markdown_images,
    normalize_inline_html_text,
    normalize_markdown_text,
    replace_markdown_images,
    strip_markdown_images,
)
from .render_map import Fragment, RenderDecision, RenderMap
from .schema import (
    ArticleModel,
    Asset,
    AssetProfile,
    MaxTokensMode,
    Reference,
    RenderContext,
    RenderedBlock,
    RenderOptions,
    Section,
    _MarkdownRenderPlan,
)
from .sections import (
    BODY_SECTION_EXCLUDED_KINDS,
    RETAINED_NON_BODY_SECTION_KINDS,
    first_abstract_text,
    renderable_body_sections,
    section_priority,
    split_leading_abstract_context_sections,
)
from .segments import (
    Link,
    ObjectEmbed,
    RenderEmbed,
    literal_segments,
    render_inline,
    render_section_segments,
    render_segment,
    walk_content,
)
from .tokens import (
    estimate_normalized_tokens,
    estimate_tokens,
    normalize_token_budget,
    truncate_text_to_tokens,
)

MARKDOWN_DECORATION_PATTERN = re.compile(r"[*_`$]+")
# Rendering strips only already-rendered caption prefixes; this is narrower
# than provider extraction because it must not reinterpret arbitrary body text.
FIGURE_CAPTION_LABEL_PREFIX_PATTERN = re.compile(
    rf"^\s*(?:figure|fig\.?|{re.escape(EXTENDED_DATA_FIGURE_LABEL)}\.?)\s+\d+[A-Za-z]?\s*[:.]?\s*",
    flags=re.IGNORECASE,
)


def asset_link(asset: Asset) -> str:
    return normalize_text(
        asset.path
        or asset.url
        or (
            (asset.original_url or asset.source_url)
            if asset.kind == "supplementary"
            else ""
        )
    )


def _supplementary_destinations(article: ArticleModel) -> dict[str, str]:
    paths: dict[str, set[str]] = {}
    for asset in article.assets:
        if asset.kind != "supplementary":
            continue
        link = asset_link(asset)
        if link and (asset.path or asset.url):
            resolved_href = (
                urljoin(article.metadata.landing_page_url or "", asset.source_href)
                if asset.source_href
                else None
            )
            for url in (
                asset.url,
                asset.download_url,
                asset.original_url,
                asset.source_href,
                resolved_href,
                asset.source_url,
            ):
                if url:
                    paths.setdefault(url, set()).add(link)
    return {
        url: next(iter(matches))
        for url, matches in paths.items()
        if len(matches) == 1 and url not in matches
    }


def _rewrite_supplementary_destinations(text: str, targets: Mapping[str, str]) -> str:
    if not targets:
        return text

    def rewrite(fragment: str) -> str:
        for url, path in targets.items():
            fragment = fragment.replace(f"]({url})", f"]({path})")
            fragment = fragment.replace(f"](<{url}>)", f"](<{path}>)")
        return fragment

    # Source code is literal, including examples containing attachment URLs.
    pieces: list[str] = []
    cursor = 0
    for code in re.finditer(r"(`+)(.*?)\1", text, flags=re.S):
        pieces.extend((rewrite(text[cursor : code.start()]), code[0]))
        cursor = code.end()
    pieces.append(rewrite(text[cursor:]))
    return "".join(pieces)


def is_table_like_figure_asset(asset: Asset) -> bool:
    for candidate in (asset.heading, asset.caption):
        normalized = normalize_text(candidate)
        if TABLE_LIKE_FIGURE_ASSET_PATTERN.match(
            normalized
        ) or NATURE_TABLE_LIKE_FIGURE_ASSET_PATTERN.match(normalized):
            return True
    return False


def resolve_reference_limit(include_refs: str, total: int) -> int:
    if include_refs == "none" or total <= 0:
        return 0
    if include_refs == "all":
        return total
    if include_refs.startswith("top"):
        suffix = include_refs[3:] or "10"
        try:
            return min(total, int(suffix))
        except ValueError:
            return min(total, 10)
    return min(total, 10)


def resolve_reference_mode(
    include_refs: str | None, *, full_text_requested: bool
) -> str:
    if include_refs is not None:
        return include_refs
    if full_text_requested:
        return "all"
    return "top10"


def resolve_figure_mode(*, asset_profile: AssetProfile) -> str:
    return "captions_only" if asset_profile == "none" else "inline"


def resolve_supplementary_mode(*, asset_profile: AssetProfile) -> bool:
    return asset_profile == "all"


def _build_article_header_block(article: ArticleModel) -> RenderedBlock:
    from ..markdown.inline_tokens import protect_literal_entities

    lines = ["---"]
    # Structured metadata has already consumed the source's HTML/XML entities.
    native = article.object_registry is not None and not is_pdf_article(article)
    display_title = "Untitled Article"
    front_matter_fields = (
        ("title", article.metadata.title),
        (
            "authors",
            ", ".join(article.metadata.authors) if article.metadata.authors else None,
        ),
        ("journal", article.metadata.journal),
        ("doi", article.doi),
    )
    for key, value in front_matter_fields:
        normalized_value = (
            (value or "").strip() if native else normalize_inline_html_text(value)
        )
        if normalized_value:
            if key == "title":
                display_title = normalized_value
            lines.append(f"{key}: {json.dumps(normalized_value, ensure_ascii=False)}")
    if article.metadata.publication_dates:
        lines.append(
            "publication_dates: "
            + json.dumps(article.metadata.publication_dates, ensure_ascii=False)
        )
    if native:
        # Keep scientific inline markup, but protect literal entity spellings
        # and angle-bracketed text that a Markdown reader would treat as HTML.
        display_title = re.sub(
            r"(?<!\\)<(?!/?(?:sub|sup|i|b|em|strong|code|br)\s*/?>)(/?[A-Za-z][^<>]*)>",
            r"&lt;\1&gt;",
            protect_literal_entities(display_title),
            flags=re.I,
        )
    lines.append(f'source: "{article.source}"')
    if article.acquisition is not None:
        lines.extend(
            [
                "acquisition:",
                f'  provider: "{article.acquisition.provider}"',
                f'  route: "{article.acquisition.route}"',
                f'  representation: "{article.acquisition.representation}"',
                f'  transport: "{article.acquisition.transport}"',
                f"  fallback_used: {str(article.acquisition.fallback_used).lower()}",
            ]
        )
    lines.extend(
        [
            f"has_fulltext: {str(article.quality.has_fulltext).lower()}",
            f'content_kind: "{article.quality.content_kind}"',
            f"has_abstract: {str(article.quality.has_abstract).lower()}",
            f"token_estimate: {article.quality.token_estimate}",
            "---",
            "",
            f"# {display_title}",
            "",
        ]
    )
    return build_rendered_block(
        lines, normalized_text="\n".join(lines) if native else None
    )


def render_document(
    article: ArticleModel,
    *,
    include_refs: str | None,
    asset_profile: AssetProfile,
    max_tokens: MaxTokensMode,
    cursors: RenderMap,
) -> tuple[str, bool]:
    """Select whole source units, then emit them once in original reading order."""
    cursors.request = RenderOptions(include_refs, asset_profile, max_tokens)
    remaining, full = normalize_token_budget(max_tokens)
    refs = resolve_reference_mode(include_refs, full_text_requested=full)
    total = len(article.references)
    limit = resolve_reference_limit(refs, total)
    registry = article.object_registry
    assert registry is not None
    resolve = registry.render
    selected: dict[str, list[Fragment]] = {}
    stopped: set[str] = set()
    headings: dict[str, Fragment] = {}
    boxes = {
        obj.section_id: obj for obj in registry.objects.values() if obj.kind == "box"
    }

    def choose(
        group: str,
        source: str,
        piece: Fragment,
        cost: int,
        *,
        excluded: str = "",
        heading: str = "",
    ) -> None:
        nonlocal remaining
        if excluded:
            reason, cost = excluded, 0
        elif group != "header" and (group in stopped or cost > remaining):
            reason = "omitted_by_budget"
            stopped.add(group)
        else:
            reason = "selected"
            remaining -= cost
            if piece.text or heading or group in headings:
                blocks = selected.setdefault(group, [])
                if piece.text:
                    blocks.append(piece)
        cursors.record_definition(piece, reason)
        cursors.decisions.append(
            RenderDecision(
                group, source, cost, reason == "selected", reason, piece.text, heading
            )
        )

    header = _build_article_header_block(article).lines
    first = Fragment("\n".join(header[:-1]))
    choose("header", "article", first, estimate_normalized_tokens(first.text))
    if article.metadata.abstract and not any(
        s.kind == "abstract" for s in article.sections
    ):
        abstract = Fragment(article.metadata.abstract)
        choose(
            "abstract",
            "abstract/0",
            abstract,
            estimate_normalized_tokens("## Abstract\n\n" + abstract.text),
        )
    for section in sorted(article.sections, key=section_priority):
        sid = section.section_id or ""
        exclude = (
            "omitted_by_profile"
            if section.kind == "supplementary" and asset_profile != "all"
            else ""
        )
        size = 0
        if section.heading or section.rich_heading:
            heading = (
                render_inline(section.rich_heading, resolve)
                if section.rich_heading
                else Fragment(section.heading)
            )
            heading = heading.wrap("#" * section.level + " ", "")
            if box := boxes.get(sid):
                rep = box.representation("structured_markdown")
                heading.mark(box.object_id, "definition", rep.representation_id)
            size = len(heading.text)
            if not section.segments:
                choose(
                    sid,
                    sid + "/heading",
                    heading,
                    estimate_normalized_tokens(heading.text),
                    excluded=exclude,
                )
            else:
                headings[sid] = heading
        billed = 0
        previous_quote = ""
        for n, piece in enumerate(render_section_segments(section.segments, resolve)):
            if piece.text:
                size += (2 if size else 0) + len(piece.text)
                if piece.quote_path and piece.quote_path == previous_quote:
                    size += 1
                previous_quote = piece.quote_path
            cost = (size + 3) // 4
            choose(
                sid,
                f"{sid}/{n}",
                piece,
                cost - billed,
                excluded=exclude,
                heading=headings[sid].text if not n and section.rich_heading else "",
            )
            if (not n or sid in boxes) and sid in headings:
                cursors.record_definition(headings[sid], cursors.decisions[-1].reason)
            billed = cost

    inline_materials = {
        item.object_id if isinstance(item, ObjectEmbed) else item.target_object_id
        for section in article.sections
        for item in walk_content((*section.rich_heading, *section.segments))
        if (isinstance(item, ObjectEmbed) and item.role == "attachment")
        or (isinstance(item, Link) and item.source.role == "attachment")
    }
    materials = (
        obj
        for obj in registry.objects.values()
        if obj.kind in {"attachment", "source_data"}
        and obj.object_id not in inline_materials
    )
    for n, material in enumerate(materials):
        source = material.origins[0].source
        piece = resolve(ObjectEmbed(source, material.object_id, "attachment")).wrap(
            "- ", ""
        )
        if material.caption:
            from ..markdown.inline_tokens import escape_markdown_text

            piece = piece.wrap("", ": " + escape_markdown_text(material.caption))
        cost = estimate_normalized_tokens(piece.text)
        if not n:
            cost += estimate_normalized_tokens("## Supplementary Materials")
        choose(
            "supplementary",
            f"supplementary/{n}",
            piece,
            cost,
            excluded="omitted_by_profile" if asset_profile != "all" else "",
        )
    for n, reference in enumerate(article.references):
        piece = _reference_fragment(reference, resolve)
        cost = estimate_normalized_tokens(piece.text)
        if not n:
            cost += estimate_normalized_tokens(
                f"## References ({total} total, showing {limit})"
            )
        choose(
            "references",
            f"references/{n}",
            piece,
            cost,
            excluded="omitted_by_request" if n >= limit else "",
        )

    owners: dict[str, str] = {}
    title = Section(
        header[-2][2:], 1, "title", section_id="article", region="front_matter"
    )
    cursors.sections.append((len(first.text) - len(header[-2]), title))
    chunks = [first]
    offset = len(first.text)

    def emit(section: Section, body: list[Fragment]) -> None:
        nonlocal offset
        key = section.section_id or ""
        source = section.continuation_of or key
        parent = owners.get(section.parent_id or "")
        owner = owners.setdefault(source, key)
        owners[key] = owner
        block = Fragment.join("\n\n", body)
        for component in block.components:
            component.section_id = owner
        active = replace(
            section,
            continuation_of=owner if owner != key else None,
            parent_id=parent if parent != owner else None,
        )
        cursors.sections.append((offset + 2, active))
        offset += len(block.text) + 2
        chunks.append(block)

    def generated(kind: str, label: str) -> None:
        if kind in selected:
            synthetic = Section(
                label, 2, kind, section_id="generated-" + kind, region=kind
            )
            emit(synthetic, [Fragment("## " + label), *selected[kind]])

    generated("abstract", "Abstract")
    for section in article.sections:
        sid = section.section_id or ""
        if sid in selected:
            blocks = selected[sid]
            if sid in headings:
                blocks.insert(0, headings[sid])
            emit(section, blocks)
    generated("supplementary", "Supplementary Materials")
    generated(
        "references",
        f"References ({total} total, showing {len(selected.get('references', ()))})",
    )
    document = Fragment.join("\n\n", chunks)
    cursors.components = document.components
    cursors.destinations = document.destinations
    for obj in registry.objects.values():
        if obj.parent_object_id and (
            obj.kind == "figure_panel" or obj.parent_role == "table_body"
        ):
            states = cursors.definitions.get((obj.object_id, None), set())
            cursors.definitions.setdefault((obj.parent_object_id, None), set()).update(
                states
            )
    from hashlib import sha256

    text = cursors.keep_local_targets(document) + "\n"
    cursors.frozen_decisions = tuple(cursors.decisions)
    cursors.body_digest = sha256(text.encode()).digest()
    return text, bool(stopped)


def _build_markdown_render_plan(
    article: ArticleModel,
    *,
    include_refs: str | None,
    asset_profile: AssetProfile,
    max_tokens: MaxTokensMode,
) -> _MarkdownRenderPlan:
    token_budget, full_text_requested = normalize_token_budget(max_tokens)
    effective_include_refs = resolve_reference_mode(
        include_refs, full_text_requested=full_text_requested
    )
    effective_include_figures = resolve_figure_mode(asset_profile=asset_profile)
    effective_include_supplementary = resolve_supplementary_mode(
        asset_profile=asset_profile
    )
    body_sections = tuple(renderable_body_sections(article.sections))
    # Explicit abstract sections can consist entirely of a graphical abstract.
    # Text-only filtering belongs to metadata/metrics, not document rendering.
    rendered_abstract_sections = tuple(
        section
        for section in article.sections
        if normalize_text(section.kind).lower() == "abstract"
        and (section.source_selector or section.text.strip())
    )
    lead_sections, remaining_body_sections = split_leading_abstract_context_sections(
        body_sections
    )
    retained_sections = tuple(
        section
        for section in article.sections
        if (section.source_selector or strip_markdown_images(section.text))
        and normalize_text(section.kind).lower() in RETAINED_NON_BODY_SECTION_KINDS
    )
    supplementary_sections = tuple(
        section
        for index, section in enumerate(article.sections)
        if section.kind == "supplementary"
        and effective_include_supplementary
        and asset_profile == "all"
        and (
            section.source_selector
            or section.text.strip()
            or "](" in section.heading
            or (
                index + 1 < len(article.sections)
                and article.sections[index + 1].kind == "supplementary"
                and article.sections[index + 1].level > section.level
            )
        )
    )
    remaining_ids = {id(section) for section in remaining_body_sections}
    retained_ids = {
        id(section) for section in (*retained_sections, *supplementary_sections)
    }
    source_abstracts = {id(s) for s in rendered_abstract_sections if s.source_selector}
    retained_ids.update(source_abstracts)
    source_ordered_main_sections = tuple(
        section
        for section in article.sections
        if id(section) in remaining_ids or id(section) in retained_ids
    )
    merged_main: list[Section] = []
    by_kind: dict[Any, int] = {}
    supplementary_targets = (
        _supplementary_destinations(article)
        if effective_include_supplementary and not is_pdf_article(article)
        else {}
    )
    for section in source_ordered_main_sections:
        if supplementary_targets and ("](" in section.heading or "](" in section.text):
            section = replace(
                section,
                heading=_rewrite_supplementary_destinations(
                    section.heading, supplementary_targets
                ),
                segments=literal_segments(
                    _rewrite_supplementary_destinations(
                        section.text, supplementary_targets
                    ),
                    section.source_selector,
                ),
            )
        key = (
            section.kind
            if section.kind in RETAINED_NON_BODY_SECTION_KINDS
            else (
                (section.kind, section.heading.casefold())
                if section.kind == "supplementary"
                else None
            )
        )
        if section.source_selector:
            key = None
        if key is not None and key in by_kind:
            index = by_kind[key]
            previous = merged_main[index]
            merged_main[index] = replace(
                previous,
                segments=literal_segments(
                    previous.text + "\n\n" + section.text, previous.source_selector
                ),
            )
        else:
            if key is not None:
                by_kind[key] = len(merged_main)
            merged_main.append(section)
    source_ordered_main_sections = tuple(merged_main)
    supplementary_assets = selected_supplementary_assets(
        article.assets,
        asset_profile=asset_profile,
    )
    source_ordered = any(s.source_selector for s in article.sections)
    filtered_supplementary = []
    if supplementary_assets:
        rendered_text = "\n".join(
            render_section(section) for section in source_ordered_main_sections
        )
        source_supplements = "\n".join(
            render_section(s) for s in supplementary_sections if s.source_selector
        )
        source_supplements = _rewrite_supplementary_destinations(
            source_supplements, supplementary_targets
        )
        source_keys: dict[str, set[str]] = {}
        for asset in supplementary_assets:
            if asset.anchor_key:
                link = asset_link(asset)
                destination = supplementary_targets.get(link, link)
                source_keys.setdefault(destination, set()).add(asset.anchor_key)
        represented_links: dict[tuple[str, str], int] = {}
        seen_supplementary = set()
        for asset in supplementary_assets:
            link = asset_link(asset)
            if link in supplementary_targets:
                link = supplementary_targets[link]
                asset = replace(asset, path=link)
            key = (
                asset.path
                or asset.download_url
                or asset.url
                or asset.original_url
                or asset.anchor_key
                or asset.heading
            )
            if source_ordered and asset.anchor_key:
                # An ordinary prose link may point to the same file. Only an
                # attachment representation in a supplementary region consumes it.
                if link:
                    # Several distinct attachments can share a publisher's landing
                    # page. Match its link label before consuming a representation.
                    label = f"[{asset.heading}" if len(source_keys[link]) > 1 else ""
                    identity = (label, link)
                    if identity not in represented_links:
                        represented_links[identity] = source_supplements.count(
                            f"{label}]({link})"
                        ) + source_supplements.count(f"{label}](<{link}>)")
                    if represented_links[identity]:
                        represented_links[identity] -= 1
                        continue
                key = ("source", asset.anchor_key)
            elif link and (
                f"]({link})" in rendered_text or f"](<{link}>)" in rendered_text
            ):
                continue
            if key in seen_supplementary:
                continue
            seen_supplementary.add(key)
            filtered_supplementary.append(asset)
    candidates = [
        *selected_figure_assets(article.assets, asset_profile=asset_profile),
        *selected_table_assets(article.assets, asset_profile=asset_profile),
    ]
    if not effective_include_supplementary:
        candidates = [
            asset
            for asset in candidates
            if normalize_asset_section(asset) != "supplementary"
        ]
    remaining = filter_inline_body_assets(
        candidates,
        sections=(
            *lead_sections,
            *rendered_abstract_sections,
            *remaining_body_sections,
            *retained_sections,
            *supplementary_sections,
        ),
    )
    figure_assets = suppress_repeated_body_figure_captions(
        [asset for asset in remaining if asset.kind == "figure"],
        sections=(*rendered_abstract_sections, *body_sections, *retained_sections),
    )
    table_assets = [asset for asset in remaining if asset.kind == "table"]
    return _MarkdownRenderPlan(
        token_budget=token_budget,
        abstract_text=""
        if source_abstracts
        else first_abstract_text(
            abstract_text=article.metadata.abstract, sections=article.sections
        ),
        abstract_sections=tuple(
            s for s in rendered_abstract_sections if id(s) not in source_abstracts
        ),
        level_shift=0
        if source_ordered
        else compute_level_shift(body_sections or retained_sections),
        include_figures=effective_include_figures,
        reference_count=resolve_reference_limit(
            effective_include_refs, len(article.references)
        ),
        lead_sections=lead_sections,
        body_sections=source_ordered_main_sections,
        figure_assets=tuple(figure_assets),
        table_assets=tuple(table_assets),
        supplementary_assets=tuple(filtered_supplementary),
    )


def render_abstract_section_block(abstract_text: str) -> RenderedBlock:
    return render_section_block(
        Section(heading="Abstract", level=2, kind="abstract", text=abstract_text)
    )


def _append_abstract_with_budget(
    lines: list[str],
    *,
    abstract_text: str,
    context: RenderContext,
    as_section: bool = False,
) -> None:
    if not abstract_text:
        return
    abstract_block = (
        render_abstract_section_block(abstract_text)
        if as_section
        else render_abstract_block(abstract_text)
    )
    start = len(lines)
    if context.append_if_fits(lines, abstract_block):
        context.mark_section(start, "Abstract", "abstract")
        return
    truncated_text = truncate_text_to_tokens(
        abstract_text, max(int(context.remaining_budget - 8), 0)
    )
    if truncated_text:
        context.append_if_fits(
            lines,
            render_abstract_section_block(truncated_text)
            if as_section
            else render_abstract_block(truncated_text),
        )
    if len(lines) > start:
        context.mark_section(start, "Abstract", "abstract")
    context.mark_truncated()


def _append_sections_with_budget(
    lines: list[str],
    *,
    sections: tuple[Section, ...],
    level_shift: int,
    context: RenderContext,
    preserve_source_order: bool = False,
    preserve_text: bool = False,
) -> None:
    selected_sections: list[tuple[int, RenderedBlock]] = []
    indexed_sections = list(enumerate(sections))
    ordered_sections = (
        indexed_sections
        if preserve_source_order
        else sorted(
            indexed_sections,
            key=lambda item: (section_priority(item[1]), item[0]),
        )
    )
    for index, section in ordered_sections:
        section_block = (
            build_rendered_block([section.text, ""], normalized_text=section.text)
            if preserve_text
            else render_section_block(section, level_shift=level_shift)
        )
        if section_block.token_estimate <= context.remaining_budget:
            selected_sections.append((index, section_block))
            context.remaining_budget -= section_block.token_estimate
            continue
        if preserve_text:
            if context.remaining_budget > 0:
                clipped = section.text[: int(context.remaining_budget) * 4]
                selected_sections.append(
                    (
                        index,
                        build_rendered_block([clipped, ""], normalized_text=clipped),
                    )
                )
                context.remaining_budget = 0
            context.mark_truncated()
            break
        if not math.isinf(context.remaining_budget) and context.remaining_budget > 64:
            truncated_text = truncate_text_to_tokens(
                section.text,
                max(
                    int(
                        context.remaining_budget - estimate_tokens(section.heading) - 4
                    ),
                    0,
                ),
            )
            if truncated_text:
                truncated_section = replace(
                    section,
                    segments=literal_segments(truncated_text, section.source_selector),
                )
                selected_sections.append(
                    (
                        index,
                        render_section_block(
                            truncated_section, level_shift=level_shift
                        ),
                    )
                )
                context.remaining_budget = 0
        context.mark_truncated()
        break

    for index, section_block in sorted(selected_sections, key=lambda item: item[0]):
        section = sections[index]
        if not preserve_text:
            context.cursors.sections.append(
                (
                    len(lines),
                    replace(section, level=max(2, min(section.level - level_shift, 6))),
                )
            )
        lines.extend(section_block.lines)


def normalize_asset_section(asset: Asset) -> str:
    normalized = normalize_text(asset.section).lower()
    return normalized or "body"


def normalize_asset_render_state(asset: Asset) -> str:
    return normalize_text(asset.render_state).lower()


def asset_is_appendable(asset: Asset) -> bool:
    return normalize_asset_render_state(asset) not in {"inline", "suppressed"}


def asset_in_body(asset: Asset) -> bool:
    return normalize_asset_section(asset) not in {"appendix", "supplementary"}


def selected_figure_assets(
    assets: list[Asset], *, asset_profile: AssetProfile
) -> list[Asset]:
    figure_assets = [
        asset
        for asset in assets
        if asset.kind == "figure" and asset_is_appendable(asset)
    ]
    if asset_profile == "body":
        return [asset for asset in figure_assets if asset_in_body(asset)]
    return figure_assets


def _inline_markdown_image_urls(sections: Sequence[Section]) -> set[str]:
    urls: set[str] = set()
    for section in sections:
        for image in iter_markdown_images(section.text or ""):
            candidate = normalize_text(image.url).strip("<>")
            if candidate:
                urls.add(candidate)
    return urls


def _asset_link_field(asset: Asset | Mapping[str, Any], field: str) -> str | None:
    if isinstance(asset, Asset):
        return getattr(asset, field, None)
    return safe_text(asset.get(field)) or None


def asset_markdown_reference_candidates(asset: Asset | Mapping[str, Any]) -> set[str]:
    from ..extraction.html.asset_fields import MARKDOWN_ASSET_REFERENCE_FIELDS

    candidates: set[str] = set()
    for asset_field in MARKDOWN_ASSET_REFERENCE_FIELDS:
        candidates |= image_reference_candidates(_asset_link_field(asset, asset_field))
    return candidates


def _asset_image_markdown(
    asset: Asset | Mapping[str, Any],
    *,
    image_alt: str,
    replacement_path: str,
) -> str:
    kind = _asset_link_field(asset, "kind") or ""
    # A file can occur under different figure numbers in the same article.
    heading = short_image_alt(kind, image_alt, _asset_link_field(asset, "heading"))
    return render_markdown_image(kind, heading, replacement_path)


def rewrite_markdown_asset_links(
    markdown_text: str,
    assets: Sequence[Asset | Mapping[str, Any]] | None,
) -> str:
    """Localize existing Markdown images without inventing definitions."""
    if not assets or "![" not in markdown_text:
        return markdown_text

    from ..extraction.html.asset_fields import MARKDOWN_ASSET_REFERENCE_FIELDS

    indexed_assets: list[tuple[Asset | Mapping[str, Any], str, set[str]]] = []
    for asset in assets:
        replacement_path = safe_text(_asset_link_field(asset, "path"))
        if not replacement_path:
            continue
        candidates = asset_markdown_reference_candidates(asset)
        if candidates:
            entry = (asset, replacement_path, candidates)
            indexed_assets.append(entry)

    if not indexed_assets:
        return markdown_text

    from .markdown import source_image_matches

    source_matches = source_image_matches(
        iter_markdown_images(markdown_text),
        (
            (
                _asset_link_field(asset, "kind"),
                _asset_link_field(asset, "heading"),
                _asset_link_field(asset, "anchor_key"),
                {
                    value
                    for key in MARKDOWN_ASSET_REFERENCE_FIELDS
                    if (value := _asset_link_field(asset, key))
                },
            )
            for asset in assets
        ),
    )

    def replace_image(image) -> str:
        if image.start in source_matches:
            index = source_matches[image.start]
            if index is None:
                return image.text
            asset = assets[index]
            path = _asset_link_field(asset, "path")
            return (
                _asset_image_markdown(asset, image_alt=image.alt, replacement_path=path)
                if path
                else image.text
            )
        inline_url = normalize_text(image.url).strip("<>")
        inline_candidates = image_reference_candidates(inline_url)
        if not inline_candidates:
            return image.text
        exact = [item for item in indexed_assets if item[2] & inline_candidates]
        matches = exact or [
            item
            for item in indexed_assets
            if image_references_match(item[2], inline_candidates)
        ]
        if matches and len({item[1] for item in matches}) == 1:
            asset, replacement_path, _ = matches[0]
            return _asset_image_markdown(
                asset, image_alt=image.alt, replacement_path=replacement_path
            )
        return image.text

    return replace_markdown_images(markdown_text, replace_image)


def filter_inline_body_assets(
    assets: Sequence[Asset],
    *,
    sections: Sequence[Section],
) -> list[Asset]:
    if not assets:
        return []
    # Source-associated inline objects have already been selected out by
    # render_state. An explicitly separate asset can reuse an image or caption.
    has_sources = any(s.source_selector for s in sections)
    body_text = _caption_match_text("\n".join(s.text for s in sections))
    inline_candidates = [
        image_reference_candidates(url) for url in _inline_markdown_image_urls(sections)
    ]
    remaining: list[Asset] = []
    for asset in assets:
        if (
            has_sources
            and asset.anchor_key
            and normalize_asset_render_state(asset) == "appendix"
        ):
            remaining.append(asset)
            continue
        asset_candidates = asset_markdown_reference_candidates(asset)
        if (
            not asset_link(asset)
            and asset.caption
            and _caption_match_text(asset.caption) in body_text
        ):
            continue
        if asset_candidates and any(
            image_references_match(asset_candidates, inline_candidate)
            for inline_candidate in inline_candidates
            if inline_candidate
        ):
            continue
        remaining.append(asset)
    return remaining


def _caption_match_text(value: str | None) -> str:
    text = strip_markdown_images(normalize_markdown_text(value or ""))
    text = re.sub(r"</?[A-Za-z][^>]*>", "", text)
    text = MARKDOWN_DECORATION_PATTERN.sub("", text)
    return re.sub(r"[\W_]+", "", normalize_text(text).lower(), flags=re.UNICODE)


def _caption_has_meaningful_body(value: str | None) -> bool:
    text = FIGURE_CAPTION_LABEL_PREFIX_PATTERN.sub("", normalize_text(value or ""))
    return len(_caption_match_text(text)) >= 8


def _figure_caption_candidates(asset: Asset) -> list[str]:
    caption = normalize_text(asset.caption)
    heading = normalize_text(asset.heading)
    candidates: list[str] = []
    if caption:
        candidates.append(caption)
    if (
        heading
        and caption
        and not normalize_text(caption).lower().startswith(heading.lower())
    ):
        candidates.append(f"{heading}. {caption}")
    return candidates


def suppress_repeated_body_figure_captions(
    assets: Sequence[Asset],
    *,
    sections: Sequence[Section],
) -> list[Asset]:
    if not assets or not sections:
        return list(assets)
    body_match_text = _caption_match_text(
        "\n\n".join(section.text for section in sections)
    )
    if not body_match_text:
        return list(assets)

    has_sources = any(s.source_selector for s in sections)
    suppressed: list[Asset] = []
    for asset in assets:
        if (
            (asset.anchor_key and has_sources)
            or not asset_in_body(asset)
            or not normalize_text(asset.caption)
        ):
            suppressed.append(asset)
            continue
        repeated = any(
            _caption_has_meaningful_body(candidate)
            and _caption_match_text(candidate) in body_match_text
            for candidate in _figure_caption_candidates(asset)
        )
        suppressed.append(replace(asset, caption=None) if repeated else asset)
    return suppressed


def selected_table_assets(
    assets: list[Asset], *, asset_profile: AssetProfile
) -> list[Asset]:
    table_assets = [
        asset
        for asset in assets
        if asset.kind == "table" and asset_is_appendable(asset)
    ]
    if asset_profile == "none":
        return []
    if asset_profile == "body":
        return [asset for asset in table_assets if asset_in_body(asset)]
    return table_assets


def selected_supplementary_assets(
    assets: list[Asset],
    *,
    asset_profile: AssetProfile,
) -> list[Asset]:
    if asset_profile != "all":
        return []
    return [asset for asset in assets if asset.kind == "supplementary"]


def build_rendered_block(
    lines: list[str], *, normalized_text: str | None = None
) -> RenderedBlock:
    normalized = (
        normalized_text
        if normalized_text is not None
        else normalize_markdown_text("\n".join(lines))
    )
    return RenderedBlock(
        lines=tuple(lines),
        token_estimate=estimate_normalized_tokens(normalized),
    )


def render_abstract_block(abstract_text: str) -> RenderedBlock:
    return build_rendered_block([f"**Abstract.** {abstract_text}", ""])


def append_asset_block_with_budget(
    lines: list[str],
    *,
    heading: str,
    item_groups: list[RenderedBlock],
    item_groups_kind: str = "assets",
    context: RenderContext,
) -> None:
    if not item_groups:
        return

    header_block = build_rendered_block([f"## {heading}", ""])
    if header_block.token_estimate > context.remaining_budget:
        context.mark_truncated()
        return

    selected_groups: list[RenderedBlock] = []
    remaining_after_header = context.remaining_budget - header_block.token_estimate
    for group in item_groups:
        if group.token_estimate <= remaining_after_header:
            selected_groups.append(group)
            remaining_after_header -= group.token_estimate
            continue
        context.mark_truncated()
        break

    if not selected_groups:
        return

    context.mark_section(len(lines), heading, item_groups_kind)
    lines.extend(header_block.lines)
    for group in selected_groups:
        lines.extend(group.lines)
    lines.append("")
    context.remaining_budget = remaining_after_header


def asset_block_heading(default_heading: str, assets: Sequence[Asset]) -> str:
    if assets and all(
        normalize_asset_render_state(asset) == "appendix" for asset in assets
    ):
        return f"Additional {default_heading}"
    return default_heading


def _reference_fragment(reference: Reference, resolve: RenderEmbed | None) -> Fragment:
    if reference.segments:
        from ..publisher_identity import normalize_doi

        body = Fragment.join(
            "\n\n", (render_segment(item, resolve) for item in reference.segments)
        )
        if reference.rendered_target and not any(
            isinstance(item, Link)
            and normalize_doi(item.destination) == reference.canonical_doi
            for item in walk_content(reference.segments)
        ):
            body = body.wrap("", f" [DOI]({reference.rendered_target})")
    else:
        text = normalize_reference_raw(reference.raw)
        doi = normalize_text(reference.doi)
        comparable = re.sub(r"\\([^\w\s]|_)", r"\1", unquote(text)).casefold()
        if doi and unquote(doi).casefold() not in comparable:
            text += " " + (reference.rendered_target or f"https://doi.org/{doi}")
        body = Fragment(text)
    if not NUMBERED_REFERENCE_PATTERN.match(body.text):
        body = body.wrap("- ", "")
    if reference.group_intro:
        body = body.wrap(reference.group_intro + "\n\n", "")
    return body


def _render_reference_line(reference: Reference) -> str:
    return _reference_fragment(reference, None).text


def append_reference_block_with_budget(
    lines: list[str],
    *,
    references: list[Reference],
    total_references: int,
    context: RenderContext,
) -> None:
    if not references:
        return

    header_block = build_rendered_block(
        [f"## References ({total_references} total, showing {len(references)})", ""]
    )
    if header_block.token_estimate > context.remaining_budget:
        context.mark_truncated()
        return

    selected_references: list[RenderedBlock] = []
    remaining_after_header = context.remaining_budget - header_block.token_estimate
    for reference in references:
        candidate_block = build_rendered_block([_render_reference_line(reference), ""])
        if candidate_block.token_estimate <= remaining_after_header:
            selected_references.append(candidate_block)
            remaining_after_header -= candidate_block.token_estimate
            continue
        if not math.isinf(remaining_after_header) and remaining_after_header > 16:
            budget = int(remaining_after_header) - 2
            if reference.group_intro:
                budget -= estimate_tokens(reference.group_intro + "\n\n")
            if reference.doi:
                # Reserve the complete identifier before shortening the citation.
                budget -= estimate_tokens(f" https://doi.org/{reference.doi}")
            if budget >= 8:
                raw = truncate_text_to_tokens(reference.raw, budget)
                if reference.doi and raw.endswith("..."):
                    # Cut at a word boundary so a partial DOI cannot survive.
                    raw = raw[:-3].rpartition(" ")[0] + "..."
                truncated_block = build_rendered_block(
                    [_render_reference_line(replace(reference, raw=raw))]
                )
                if truncated_block.token_estimate <= remaining_after_header:
                    selected_references.append(truncated_block)
                    remaining_after_header -= truncated_block.token_estimate
        context.mark_truncated()
        break

    if not selected_references:
        return

    heading = (
        f"References ({total_references} total, showing {len(selected_references)})"
    )
    context.mark_section(len(lines), heading, "references")
    lines.extend(
        build_rendered_block(
            [
                f"## {heading}",
                "",
            ]
        ).lines
    )
    for block in selected_references:
        lines.extend(block.lines)
    lines.append("")
    context.remaining_budget = remaining_after_header


def render_figure_asset_groups(
    assets: list[Asset], *, include_figures: str
) -> list[RenderedBlock]:
    if include_figures not in {"captions_only", "inline"}:
        return []

    item_groups: list[RenderedBlock] = []
    for asset in assets:
        if is_table_like_figure_asset(asset):
            continue
        heading = normalize_text(asset.heading) or "Figure"
        caption = normalize_text(asset.caption)
        link = asset_link(asset)
        if include_figures == "inline" and link:
            group = [render_markdown_image("figure", heading, link), ""]
            if caption:
                group.extend([caption, ""])
            item_groups.append(build_rendered_block(group))
            continue
        if caption:
            item_groups.append(build_rendered_block([f"- {heading}: {caption}"]))
        elif heading:
            item_groups.append(build_rendered_block([f"- {heading}"]))
    return item_groups


def render_table_asset_groups(assets: list[Asset]) -> list[RenderedBlock]:
    item_groups: list[RenderedBlock] = []
    for asset in assets:
        heading = normalize_text(asset.heading) or "Table"
        caption = normalize_text(asset.caption)
        link = asset_link(asset)
        if link:
            group = [render_markdown_image("table", heading, link), ""]
            if caption:
                group.extend([caption, ""])
            item_groups.append(build_rendered_block(group))
            continue
        if caption:
            item_groups.append(build_rendered_block([f"- {heading}: {caption}"]))
        elif heading:
            item_groups.append(build_rendered_block([f"- {heading}"]))
    return item_groups


def render_supplementary_asset_groups(assets: list[Asset]) -> list[RenderedBlock]:
    item_groups: list[RenderedBlock] = []
    for asset in assets:
        heading = normalize_text(asset.heading) or "Supplementary Material"
        caption = normalize_text(asset.caption)
        link = asset_link(asset)
        bullet = f"- [{heading}]({link})" if link else f"- {heading}"
        if caption:
            bullet += f": {caption}"
        item_groups.append(build_rendered_block([bullet]))
    return item_groups


def render_heading(section: Section, *, level_shift: int = 0) -> str:
    heading = section.rendered_heading
    if not normalize_text(heading):
        return ""
    level = max(2, min(section.level - level_shift, 6))
    return f"{'#' * level} {heading}"


def render_provider_preview(
    sections: Sequence[Section],
    *,
    title: str | None = None,
    references: Sequence[Reference] = (),
    resolve: RenderEmbed | None = None,
) -> str:
    """Render a provider preview from the same fragments used for delivery."""
    blocks = [Fragment("# " + title)] if title else []
    for section in sections:
        renderer = resolve or section.__dict__["resolver"]
        if section.rich_heading:
            blocks.append(
                render_inline(section.rich_heading, renderer).wrap(
                    "#" * section.level + " ", ""
                )
            )
        elif section.heading:
            blocks.append(Fragment(render_heading(section)))
        blocks.extend(render_section_segments(section.segments, renderer))
    if references:
        blocks.append(Fragment("## References"))
        blocks.extend(_reference_fragment(ref, resolve) for ref in references)
    return RenderMap().keep_local_targets(Fragment.join("\n\n", blocks))


def render_section(section: Section) -> str:
    heading = render_heading(section)
    if not heading:
        return section.text.strip()
    return f"{heading}\n\n{section.text}".strip()


def render_section_block(section: Section, *, level_shift: int = 0) -> RenderedBlock:
    heading = render_heading(section, level_shift=level_shift)
    if not heading:
        normalized_text = normalize_markdown_text(section.text)
        return build_rendered_block(
            [*normalized_text.splitlines(), ""],
            normalized_text=normalized_text,
        )
    if not normalize_text(section.text):
        normalized_text = normalize_markdown_text(heading)
        return build_rendered_block(
            [*normalized_text.splitlines(), ""],
            normalized_text=normalized_text,
        )
    normalized_text = normalize_markdown_text(f"{heading}\n\n{section.text}".strip())
    return build_rendered_block(
        [*normalized_text.splitlines(), ""],
        normalized_text=normalized_text,
    )


def compute_level_shift(sections: Sequence[Section]) -> int:
    """Return how many heading levels to subtract so the shallowest body
    section renders at level 2 (right under the article title at level 1).

    Diagnostics / hardcoded level=2 sections are excluded so we don't anchor
    on them.
    """
    body_levels = [
        section.level
        for section in sections
        if normalize_text(section.kind).lower() not in BODY_SECTION_EXCLUDED_KINDS
        and section.level > 0
    ]
    if not body_levels:
        return 0
    return max(0, min(body_levels) - 2)


__all__ = [
    "append_asset_block_with_budget",
    "append_reference_block_with_budget",
    "asset_block_heading",
    "asset_in_body",
    "asset_is_appendable",
    "asset_link",
    "build_rendered_block",
    "compute_level_shift",
    "filter_inline_body_assets",
    "is_table_like_figure_asset",
    "normalize_asset_render_state",
    "normalize_asset_section",
    "render_abstract_block",
    "render_abstract_section_block",
    "render_figure_asset_groups",
    "render_heading",
    "render_section",
    "render_section_block",
    "render_supplementary_asset_groups",
    "render_table_asset_groups",
    "resolve_figure_mode",
    "resolve_reference_limit",
    "resolve_reference_mode",
    "resolve_supplementary_mode",
    "rewrite_markdown_asset_links",
    "selected_figure_assets",
    "selected_supplementary_assets",
    "selected_table_assets",
    "suppress_repeated_body_figure_captions",
]
