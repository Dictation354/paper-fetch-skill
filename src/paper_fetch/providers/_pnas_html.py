"""PNAS provider-owned browser-workflow rules."""

from __future__ import annotations

import re
from dataclasses import asdict
from functools import partial
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from ..extraction.html.assets.assembly import (
    extract_scoped_html_assets as assemble_assets,
)
from ..extraction.html.formula_rules import (
    FORMULA_IMAGE_ATTRS,
    FORMULA_IMAGE_SRCSET_ATTRS,
)
from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.markdown_render.sections import (
    contributor_card_fields,
    link_contributor_footnotes,
    mark_source_selectors,
    render_retained_text_from_html,
    render_source_sections,
    source_section_payload,
    source_selector,
)
from ..formula.validation import capture_formula_diagnostics
from ..markdown.images import render_markdown_image
from ..models.markdown import normalize_markdown_text
from ..models.schema import Section, SemanticLosses
from ..publisher_identity import extract_doi
from ..quality.html_availability import (
    assess_html_fulltext_availability,
    require_source_html_fulltext,
)
from ._html_authors import (
    ATYPON_AUTHOR_COLLAPSE_UI_TEXT,
    ATYPON_AUTHOR_COUNT_PATTERN,
    ATYPON_AUTHOR_NOISE_TEXT,
    AuthorExtractionPipeline,
    AuthorStep,
    extract_meta_authors,
    extract_property_authors,
)
from ._html_references import _reference_doi, _reference_label, _reference_year
from .atypon_browser_workflow.asset_scopes import extract_supplementary_assets
from .atypon_browser_workflow.formulas import (
    _normalize_display_formula_blocks,
    _normalize_inline_formula_image_nodes,
    _normalize_inline_math_nodes,
)

PNAS_AUTHOR_COUNT_PATTERN = ATYPON_AUTHOR_COUNT_PATTERN
PNAS_IGNORED_AUTHOR_TEXT = {
    *ATYPON_AUTHOR_NOISE_TEXT,
    *ATYPON_AUTHOR_COLLAPSE_UI_TEXT,
}


def _extract_dom_authors(html_text: str) -> list[str]:
    return extract_property_authors(
        html_text,
        selectors=".contributors [property='author'], #tab-contributors [property='author']",
        ignored_text=PNAS_IGNORED_AUTHOR_TEXT,
        count_pattern=PNAS_AUTHOR_COUNT_PATTERN,
        reject_email=True,
    )


_AUTHOR_PIPELINE = AuthorExtractionPipeline(
    AuthorStep("dom", _extract_dom_authors),
    AuthorStep(
        "meta",
        partial(extract_meta_authors, keys={"citation_author", "dc.creator"}),
    ),
)


def extract_authors(html_text: str) -> list[str]:
    return _AUTHOR_PIPELINE(html_text)


def _normalize_lists(container: Tag) -> None:
    def is_list(node: Tag) -> bool:
        return node.name in {"ol", "ul"} or node.get("role") == "list"

    for listing in container.select('[role="list"]'):
        items = [
            item
            for item in listing.select('[role="listitem"]')
            if item.find_parent(is_list) is listing
        ]
        labels = [item.find(class_="label", recursive=False) for item in items]
        ordered = bool(items) and all(
            label and re.fullmatch(r"\(?\d+[.)]?", label.get_text(strip=True))
            for label in labels
        )
        listing.name = "ol" if ordered else "ul"
        listing.attrs.pop("role", None)
        for item, label in zip(items, labels, strict=True):
            item.name = "li"
            item.attrs.pop("role", None)
            if ordered:
                label_match = re.search(r"\d+", label.get_text())
                assert label_match is not None
                item["value"] = label_match[0]
                label.decompose()


BODY = (
    '#bodymatter, [property="articleBody"], .article__body, [data-extent="bodymatter"]'
)
SUPPLEMENTS = "#supplementary-materials, .core-supplementary-materials, .widget-ArticleDataSupplements"
ARTICLE_INFORMATION = (
    "#tab-information .core-article-notes, #tab-information .core-classifications"
)
ZONES = {
    "abstract": '#abstracts, section[role="doc-abstract"], section.abstract, #abstract',
    "back_matter": f'#backmatter, #acknowledgments, #acknowledgements, [role="doc-acknowledgments"], #bibliography, [role="doc-bibliography"], #tab-contributors .core-authors-notes, #tab-contributors .core-conflict, #tab-contributors .author-notes, #tab-contributors .core-authors [property=author] .content > .affiliations, {ARTICLE_INFORMATION}, header .core-editor-notes, [data-type="appendix"]',
    "data_availability": "#data-availability, .core-data-availability, .data-availability",
    "code_availability": "#code-availability, .code-availability",
    "supplementary": SUPPLEMENTS,
}


UI = (
    "#abstracts > .core-container > .core-first-page-image, "
    ".signup-alert-ad, #bodymatter > .core-container > .denial-block, "
    "#bibliography .truncation-wrapper > button[aria-controls], "
    ".figure-wrap > button.figure-pop-btn[data-open=viewer], "
    ".collapsible-figure-btn__wrapper > button.collapsible-figure-btn[aria-expanded]"
)


def _remove_controls(scope):
    # The player is embedded inside the paper object. Its caption, author
    # text and publisher download links live outside these generated widgets.
    for player in scope.select(".video-player.atypon-player"):
        for widget in player.select(
            ":scope > .video-playback, :scope > .transcript-panel, "
            ":scope > .mini-player, :scope > .video-player__mini-overlay, "
            ":scope > .video-player__status-live-region"
        ):
            widget.decompose()
    for node in scope.select(UI):
        if node.parent:
            node.decompose()


def _roots(container, selector):
    nodes = container.select(selector)
    if container.name != "[document]" and container.css.match(selector):
        return [container]
    ids = {id(n) for n in nodes}
    return [n for n in nodes if not any(id(p) in ids for p in n.parents)]


def _content_roots(article):
    roots = _roots(
        article, ", ".join([BODY, "[data-paper-fetch-section-kind]", *ZONES.values()])
    )
    return [
        r
        for r in roots
        if not r.find_parent(class_="core-collateral")
        or r.find_parent(id="tab-contributors")
        or r.css.match(ARTICLE_INFORMATION)
    ]


def _asset_body_roots(root):
    body = _roots(root, BODY)
    if body:
        return body
    # Asset replay can supply an isolated article with direct figure children.
    if root.name == "article":
        return root.find_all("figure", recursive=False)
    return root.select("article > figure")


def extract_asset_html_scopes(root: Tag, *, source_url: str) -> tuple[str, str]:
    from ..extraction.html.shared import mark_asset_sources

    mark_asset_sources(root)
    _remove_controls(root)
    body = _asset_body_roots(root)
    supplements = [
        n
        for n in _roots(root, SUPPLEMENTS)
        if not n.find_parent(class_="core-collateral")
    ]
    return "\n".join(map(str, body)), "\n".join(map(str, supplements))


def _bibliography(article, source_url):
    refs: list[dict[str, str | None]] = []
    for bib in _roots(article, '#bibliography, [role="doc-bibliography"]'):
        for entry in _roots(
            bib,
            '.biblioentry, [role="listitem"][data-has="label"], .citations:has(.citation-content)',
        ):
            content = entry.select(".citation-content")
            for c in content:
                cite = c.find_parent(class_="citation") or entry
                raw = render_retained_text_from_html(c, source_url=source_url)
                if raw:
                    refs.append(
                        dict(
                            label=_reference_label(entry, fallback_index=len(refs) + 1),
                            raw=raw,
                            doi=_reference_doi(cite, include_text=False)
                            or _reference_doi(c),
                            year=_reference_year(c, raw),
                        )
                    )
                c.decompose()
            if content:
                for label in entry.select(":scope > .label"):
                    label.decompose()
            for ctl in entry.select(".external-links, .to-citation__wrapper"):
                ctl.decompose()
        for lst in bib.select('[role="list"]'):
            del lst["role"]
        heading = bib.find(["h2", "h3"], recursive=False)
        if heading and bib.get_text(strip=True) == heading.get_text(strip=True):
            heading.decompose()
    return refs


def _figure_label(figure):
    wrapper = figure.find_parent(class_="figure-wrap")
    label = wrapper.select_one(":scope > header > .label") if wrapper else None
    return label or figure.select_one(":scope > figcaption > .label")


def _prepare_objects(root, soup, source_url, losses):
    # Formula normalization replaces images with Markdown before section rendering.
    for image in root.select("img[src]"):
        if image["src"]:
            image["src"] = urljoin(source_url, image["src"])
    _normalize_display_formula_blocks(root, losses)
    _normalize_inline_math_nodes(root, losses)
    _normalize_inline_formula_image_nodes(root, losses)
    captions = []
    for figure in root.select("figure"):
        label = _figure_label(figure)
        caption = figure.find("figcaption", recursive=False)
        label_text = label.get_text(" ", strip=True) if label else ""
        if label and caption:
            label.decompose()
        label_text = re.sub(r"^Fig\.\s*", "Figure ", label_text)
        image = figure.select_one("img[src]")
        if (
            not label_text
            and image
            and re.fullmatch(
                r"(?:Fig\.|Figure)\s+\d+[A-Za-z]?\.?", image.get("alt", ""), re.I
            )
        ):
            label_text = image["alt"]
        if caption:
            caption.name = "div"
            if label_text:
                prefix = soup.new_tag("strong")
                prefix.string = label_text
                caption.insert(0, " ")
                caption.insert(0, prefix)
            if image:
                captions.append(
                    dict(
                        caption=render_retained_text_from_html(
                            caption, source_url=source_url
                        ),
                        dom_id=figure.get("id", ""),
                        url=urljoin(source_url, image["src"]),
                    )
                )
        is_table = figure.css.match("figure.table") and not figure.find("table")
        figure.name = "div"
        figure["data-paper-fetch-nonprose"] = "1"
        for img in figure.select("img[src]"):
            block = soup.new_tag("div", attrs={"data-paper-fetch-markdown": "1"})
            block.string = render_markdown_image(
                "table" if is_table else "figure",
                (label_text if is_table else "")
                or img.get("alt")
                or label_text.rstrip("."),
                urljoin(source_url, img["src"]),
            )
            img.replace_with(block)
    return captions


def _article_root(soup):
    return soup.select_one(
        'article:has(#bodymatter), article:has(.article__body), article:has([property="articleBody"])'
    ) or soup.select_one("article, main.article__fulltext")


def extract_source_markdown(soup, source_url, *, title, metadata, html_text):
    from ._attribution import html_attribution

    article = _article_root(soup)
    attribution = html_attribution(article, source_url) if article else {}
    if article is None:
        raise HtmlExtractionFailure(
            "article_container_not_found", "PNAS article container is missing."
        )
    mark_source_selectors(article)
    # The archived legacy preview has one unmarked direct article section.
    # Its heading identifies the abstract; it supplies no main-body evidence.
    direct_sections = article.find_all("section", recursive=False)
    if len(direct_sections) == 1 and not article.select_one(BODY):
        candidate = direct_sections[0]
        heading = candidate.find(["h2", "h3"], recursive=False)
        if heading and heading.get_text(" ", strip=True).casefold() == "abstract":
            candidate["data-paper-fetch-section-kind"] = "abstract"
    link_contributor_footnotes(article, source_url)
    contributor_card_fields(article, ".author-notes, .content > .affiliations")
    _remove_controls(article)
    refs = _bibliography(article, source_url)
    for link in article.select(
        ".core-supplementary-material > .core-link > a[download]"
    ):
        label = link.select_one(":scope > .core-text")
        if (
            label
            and label.get_text(strip=True).casefold() == "download"
            and link["download"]
        ):
            label.string = link["download"]
    for kind, selector in ZONES.items():
        for node in article.select(selector):
            node["data-paper-fetch-section-kind"] = kind
    for body in _roots(article, BODY):
        root = body.select_one(":scope > .core-container") or body
        first = root.find(recursive=False)
        if (
            article.select_one("#abstracts")
            and first
            and (first.name == "p" or first.get("role") == "paragraph")
        ):
            heading = soup.new_tag("h2")
            heading["data-paper-fetch-source"] = source_selector(root)
            heading.string = "Main Text"
            root.insert(0, heading)
    evidence: list[Section] = []
    sections = []
    captions = []
    losses = SemanticLosses()
    for root in _content_roots(article):
        _normalize_lists(root)
        captions.extend(_prepare_objects(root, soup, source_url, losses))
        sections.extend(
            render_source_sections(
                root,
                source_url=source_url,
                evidence=evidence if root.css.match(BODY) else None,
            )
        )
    for section in sections:
        section.text = normalize_markdown_text(section.text)
    markdown, payload = source_section_payload(sections, title=title)
    payload["attribution"] = attribution
    metadata = dict(metadata or {})
    if payload["abstract_text"]:
        metadata["abstract"] = payload["abstract_text"]
    container_tag = "main" if article.find_parent("main") else article.name
    diagnostics = assess_html_fulltext_availability(
        markdown,
        metadata,
        provider="pnas",
        title=title,
        final_url=source_url,
        html_text=html_text,
        container_tag=container_tag,
        confirmed_body_sections=evidence,
    )
    capture_formula_diagnostics(losses, count_fallbacks=True)
    payload.update(
        references=refs,
        extracted_authors=extract_authors(html_text),
        keywords=[
            n.get_text(" ", strip=True)
            for n in article.select(
                "#tab-information section[property=keywords] > ol > li"
            )
        ],
        container_tag=container_tag,
        container_selector=article.get("data-paper-fetch-source"),
        container_scope="article",
        container_synthetic=False,
        container_text_length=len(article.get_text(" ", strip=True)),
        availability_diagnostics=diagnostics.to_dict(),
        semantic_losses=asdict(losses),
        rendered_figure_captions=captions,
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload


def _supplementary_files(scope: str, source_url: str) -> list[dict[str, str]]:
    assets = extract_supplementary_assets(scope, source_url)
    for asset in assets:
        # The final /action/downloadSupplement endpoint has no file extension.
        path = urlsplit(asset["source_href"]).path
        if "/suppl_file/" in path:
            asset["filename_hint"] = path.rsplit("/", 1)[-1]
    return assets


def extract_supplementary_index(
    html_text: str, source_url: str
) -> list[dict[str, str]]:
    from ..extraction.html.shared import mark_asset_sources

    soup = BeautifulSoup(html_text, "lxml")
    mark_asset_sources(soup)
    _remove_controls(soup)
    sections = _roots(soup, SUPPLEMENTS)
    return _supplementary_files("\n".join(map(str, sections)), source_url)


def _figure_assets(html_text, source_url):
    from ..extraction.html.assets import extract_figure_assets

    assets = extract_figure_assets(html_text, source_url)
    soup = BeautifulSoup(html_text, "lxml")
    by_anchor = {a["anchor_key"]: a for a in assets if a.get("anchor_key")}
    for figure in soup.select("figure.table"):
        images = figure.select("img[src]")
        for image in images:
            key = source_selector(
                figure if len(images) == 1 and not image.get("id") else image
            )
            asset = by_anchor.get(key)
            if not asset or image.find_parent("figure") is not figure:
                continue
            if image.find_parent(["th", "td"]) and image.find_parent("table"):
                asset.update(
                    kind="table",
                    anchor_key=source_selector(image),
                    parent_anchor=source_selector(figure),
                    parent_role="table_cell",
                )
            elif image.parent is figure and not figure.find("table"):
                asset["kind"] = "table"
                if label := _figure_label(figure):
                    asset["heading"] = label.get_text(" ", strip=True)

    # A standalone inline graphic in prose has no figure wrapper. Keep
    # equation and table children with their existing source objects.
    from ..extraction.html.assets.figures import _figure_assets_from_soup_node

    for node in _roots(soup, ".inline-graphic"):
        if (
            node.find_parent("figure")
            or node.find_parent(attrs={"role": "math"})
            or node.find_parent(class_="display-formula")
        ):
            continue
        if node.select_one("img[src]"):
            assets.extend(_figure_assets_from_soup_node(node, soup, source_url))
    non_image_anchors = {
        source_selector(figure)
        for figure in soup.select(
            "figure.table, figure:has(.video-player.atypon-player)"
        )
        if figure.select_one(".video-player.atypon-player")
        or any(
            table.find_parent("figure") is figure for table in figure.find_all("table")
        )
    }
    return [
        asset
        for asset in assets
        if asset.get("url") or asset.get("anchor_key") not in non_image_anchors
    ]


def register_structured_tables(soup, assets):
    from ..extraction.html.shared import mark_asset_sources

    article = _article_root(soup)
    if article is None:
        return
    mark_asset_sources(article)
    for body in _asset_body_roots(article):
        for figure in _roots(body, "figure.table"):
            if not any(
                t.find_parent("figure") is figure and t.find("tr")
                for t in figure.find_all("table")
            ):
                continue
            anchor = source_selector(figure)
            label = _figure_label(figure)
            caption = figure.find("figcaption", recursive=False)
            order = int(figure["data-paper-fetch-order"])
            pos = next(
                (
                    i
                    for i, a in enumerate(assets)
                    if a.get("parent_anchor") == anchor
                    or int(a.get("source_order", order)) > order
                ),
                len(assets),
            )
            assets.insert(
                pos,
                dict(
                    kind="table",
                    section="body",
                    anchor_key=anchor,
                    heading=label.get_text(" ", strip=True) if label else "",
                    caption=caption.get_text(" ", strip=True) if caption else "",
                    no_binary_required=True,
                    source_order=str(order),
                ),
            )


def _register_single_renditions(body_html_text, source_url, assets):
    """Use an unambiguous CMS image on its existing source object."""
    if (
        "/assets/graphic/" not in body_html_text
        and "/assets/images/medium/" not in body_html_text
    ):
        return
    page = urlsplit(source_url)
    doi = extract_doi(page.path.rstrip("/"))
    hosts = {"pnas.org", "www.pnas.org"}
    if page.hostname not in hosts or not doi:
        return

    by_anchor = {
        (asset["kind"], asset["anchor_key"]): asset
        for asset in assets
        if asset.get("anchor_key") and asset.get("section") == "body"
    }
    soup = BeautifulSoup(body_html_text, "lxml")
    preview = ".preview, .thumbnail, .thumb, [data-preview], [data-thumbnail]"
    for owner in _roots(
        soup,
        'figure.graphic, figure.table:has(> img), [role="math"], .display-formula, .inline-graphic',
    ):
        images = owner.select("img")
        if len(images) != 1 or not images[0].get("src"):
            continue
        image = images[0]
        figure = owner.name == "figure" or (
            owner.css.match(".inline-graphic") and not owner.find_parent("figure")
        )
        anchor = source_selector(owner if figure and not image.get("id") else image)
        asset = by_anchor.get(("figure" if figure else "formula", anchor))
        inline = owner.css.match(".inline-graphic, figure.table")
        if inline and image.find_parent("figure", class_="table"):
            asset = by_anchor.get(("table", anchor)) or asset
        if (
            not asset
            or asset.get("full_size_url")
            or asset.get("figure_page_url")
            or asset.get("download_url")
        ):
            continue

        url = urljoin(source_url, image["src"])
        parsed = urlsplit(url)
        if (
            url != asset["url"]
            or parsed.scheme not in {"https", "http"}
            or parsed.hostname not in hosts
            or parsed.query
            or parsed.fragment
            or not re.fullmatch(
                rf"/cms/{re.escape(doi)}/asset/[^/]+/assets/(graphic|images/medium)/[^/]+",
                parsed.path,
                re.I,
            )
            or re.search(r"preview|thumb|small|low[-_]?res", url, re.I)
            or owner.css.match(preview)
            or owner.select_one(f"source, {preview}")
            or image.find_parent("a", href=True)
        ):
            continue
        if any(
            node.get(attr) and urljoin(source_url, node[attr]) != url
            for node in (owner, *owner.find_all(True))
            for attr in (*FORMULA_IMAGE_ATTRS, *FORMULA_IMAGE_SRCSET_ATTRS)
        ):
            continue
        if "/assets/images/medium/" in parsed.path:
            if not (inline or owner.css.match('[role="math"], .display-formula')):
                continue
            # This is the only published rendition of this inline object.
            # Keep preview_url so the downloader records its actual tier.
            asset["download_url"] = url
            continue
        asset["full_size_url"] = url
        asset.pop("preview_accepted", None)


def scoped_asset_extractor(
    body_html_text, source_url, *, asset_profile, supplementary_html_text=None
):
    assets = assemble_assets(
        body_html_text,
        source_url,
        asset_profile=asset_profile,
        supplementary_html_text=supplementary_html_text,
        figure_extractor=_figure_assets,
        supplementary_extractor=_supplementary_files,
    )
    _register_single_renditions(body_html_text, source_url, assets)
    return assets
