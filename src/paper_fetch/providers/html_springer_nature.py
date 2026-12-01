"""Shared Springer Nature HTML extraction helpers."""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

from bs4 import BeautifulSoup, NavigableString, Tag

from ..common_patterns import EXTENDED_DATA_PREFIX_PATTERN
from ..extraction.html._runtime import clean_markdown, count_words
from ..extraction.html.cleanup_policy import classify_dom_cleanup_node
from ..extraction.html.parsing import choose_parser
from ..extraction.html.provider_rules import (
    cleanup_policy_for_profile,
    normalize_provider_heading,
)
from ..extraction.html.semantics import (
    ANCILLARY_HEADINGS,
    BACK_MATTER_HEADINGS,
    heading_category,
    identity_category,
    node_identity_text,
    normalize_section_title,
)
from ..extraction.html.ui_tokens import SPRINGER_NATURE_SOURCE_DATA_LABEL
from ..markdown.citations import (
    COMMON_FIGURE_LINE_PATTERN,
    COMMON_LABEL_PATTERN,
    clean_citation_markers,
    normalize_inline_citation_markdown,
)
from ..models import normalize_text
from ..provider_catalog import matching_provider_domain, provider_domain_matches
from ._html_section_markdown import (
    FIGURE_ACTION_TRAILING_LINK_PATTERN,
    extract_section_title,
    render_container_markdown,
    render_heading_text_from_html,
    render_retained_text_from_html,
    render_section_markdown,
    section_has_direct_renderable_content,
)

NATURE_NEWS_BODY = ".c-article-main-column > div.c-article-body.main-content"
SPRINGER_NATURE_ROOT_SELECTORS = (
    "article",
    "main article",
    "main",
    '[data-test="article-body"]',
    "div.c-article-body",
)
SPRINGER_NATURE_SECTION_CONTENT_SELECTORS = ("div.c-article-section__content",)
SPRINGER_NATURE_SCIENTIFIC_BACK_MATTER_TITLES = (
    (
        BACK_MATTER_HEADINGS
        & {
            "acknowledgements",
            "acknowledgments",
            "author contributions",
            "competing interests",
            "funding",
            "supplementary information",
        }
    )
    | (ANCILLARY_HEADINGS & {"additional information"})
    | {
        "ethics declarations",
        "contributions",
        "funding",
        "author contributions",
        "supplementary materials",
    }
)
SPRINGER_NATURE_INLINE_ARTICLE_LINK_PATTERN = re.compile(
    r"\[([^\]]+)\]\((?:/(?:article|articles)/[^)]+|#[^)]+)\)"
)
SPRINGER_NATURE_INLINE_LINK_UNWRAP_PATTERNS = (
    SPRINGER_NATURE_INLINE_ARTICLE_LINK_PATTERN,
)
# Springer/Nature citation cleanup accepts abbreviated Extended Data figure and
# table labels, so it keeps a provider-owned regex derived from the shared prefix.
SPRINGER_NATURE_EXTENDED_DATA_LABEL_PATTERN = re.compile(
    rf"\b((?:{EXTENDED_DATA_PREFIX_PATTERN}\s+(?:Fig|Figs|Tab|Tabs)|{EXTENDED_DATA_PREFIX_PATTERN}))"
    r"\.?\s+(\d+[A-Za-z]?)\b",
    flags=re.IGNORECASE,
)
SPRINGER_NATURE_CITATION_LABEL_PATTERNS = (
    SPRINGER_NATURE_EXTENDED_DATA_LABEL_PATTERN,
    COMMON_LABEL_PATTERN,
)
SPRINGER_NATURE_EXTENDED_DATA_FIGURE_LINE_PATTERN = re.compile(
    rf"(?im)^{EXTENDED_DATA_PREFIX_PATTERN}\s+fig\.\s*[a-z0-9.-]+:.*$"
)
SPRINGER_NATURE_SOURCE_DATA_LINE_PATTERN = re.compile(
    rf"(?im)^\s*{re.escape(SPRINGER_NATURE_SOURCE_DATA_LABEL)}\s*$"
)
SPRINGER_NATURE_FIGURE_LINE_PATTERNS = (
    COMMON_FIGURE_LINE_PATTERN,
    SPRINGER_NATURE_EXTENDED_DATA_FIGURE_LINE_PATTERN,
    SPRINGER_NATURE_SOURCE_DATA_LINE_PATTERN,
)
SPRINGER_NATURE_CLEANUP_CONTEXT = "extraction"


def is_springer_nature_url(url: str) -> bool:
    hostname = urllib.parse.urlparse(url).hostname
    return provider_domain_matches("springer", hostname)


def is_nature_url(url: str) -> bool:
    hostname = urllib.parse.urlparse(url).hostname
    return matching_provider_domain("springer", hostname) == "nature.com"


def is_springerlink_url(url: str) -> bool:
    return urllib.parse.urlsplit(url).hostname == "link.springer.com"


def strip_supplement_download_controls(article: Tag) -> None:
    for icon in article.select(
        "[data-test='supplementary-info'] .c-article-supplementary__title > "
        "a[data-test='supp-info-link'][href] > svg[aria-hidden='true']:last-of-type"
    ):
        use = icon.find("use", recursive=False)
        if use is None or use.get("xlink:href") != "#icon-eds-i-download-medium":
            continue
        label, closing = icon.previous_sibling, icon.next_sibling
        path = urllib.parse.urlsplit(icon.parent["href"]).path
        suffix = f" (download {path.rpartition('.')[2].upper()} "
        if (
            isinstance(label, NavigableString)
            and label.endswith(suffix)
            and closing == ")"
            and closing.next_sibling is None
        ):
            label.replace_with(label.removesuffix(suffix))
            icon.decompose()
            closing.extract()


def prepare_nature_news_content(article: Tag) -> None:
    for link in article.select(
        f"{NATURE_NEWS_BODY} article.recommended > a[data-track-action='view recommended article']"
    ):
        link.decompose()
    # The published magazine caption uses a CSS margin before the credit.
    for caption in article.select("figcaption .figure__caption > .u-mr-8"):
        following = caption.next_sibling
        if (
            following is not None
            and not str(following).startswith((" ", "\n", "\t"))
            and not caption.get_text().endswith((" ", "\n", "\t"))
        ):
            caption.insert_after(" ")


def structured_article_roots(
    soup: Tag, source_url: str
) -> tuple[Tag, Tag | None] | None:
    """An article template may be recognized even when its main body is absent."""
    if is_springerlink_url(source_url):
        body = soup.select_one("article#main div.c-article-body")
        if body is None:
            return None
        return body.find_parent("article"), body.select_one(":scope > div.main-content")
    if not is_nature_url(source_url):
        return None
    body = soup.select_one("article div.c-article-body")
    if body is None:
        return None
    article = body.find_parent("article")
    main = (
        body
        if "main-content" in body.get("class", [])
        else body.select_one("div.main-content")
    )
    if (
        main is body
        and not body.css.match(NATURE_NEWS_BODY)
        and body.select_one(":scope > section[data-title]") is None
    ):
        return None
    return article, main


def _candidate_score(node: Any) -> int:
    if node is None:
        return 0
    text = normalize_text(node.get_text(" ", strip=True))
    if not text:
        return 0
    score = count_words(text)
    if (
        isinstance(node, Tag)
        and node.select_one("div.c-article-body div.main-content") is not None
    ):
        score += 1000
    if isinstance(node, Tag) and node.find("h1") is not None:
        score += 100
    return score


def select_springer_nature_article_root(root: Any):

    best_candidate = None
    best_score = 0
    seen: set[int] = set()

    def consider(candidate: Any) -> None:
        nonlocal best_candidate, best_score
        if not isinstance(candidate, Tag):
            return
        candidate_id = id(candidate)
        if candidate_id in seen:
            return
        seen.add(candidate_id)
        score = _candidate_score(candidate)
        if score > best_score:
            best_candidate = candidate
            best_score = score

    if isinstance(root, Tag) and not isinstance(root, BeautifulSoup):
        consider(root)
    for selector in SPRINGER_NATURE_ROOT_SELECTORS:
        try:
            matches = root.select(selector)
        except Exception:
            continue
        for match in matches:
            consider(match)
    return best_candidate


def _section_title_key(node: Any) -> str:
    if not isinstance(node, Tag):
        return ""
    attrs = getattr(node, "attrs", None) or {}
    for key in ("data-title", "aria-label"):
        value = normalize_text(str(attrs.get(key) or ""))
        if value:
            return normalize_section_title(value)
    for child in node.find_all(re.compile(r"^h[1-6]$"), recursive=False):
        if isinstance(child, Tag):
            return normalize_section_title(render_heading_text_from_html(child))
    if normalize_text(node.name or "").lower() == "section":
        return normalize_section_title(extract_section_title(node))
    return ""


def _is_descendant_of(node: Any, ancestor: Any) -> bool:
    current = node
    while isinstance(current, Tag):
        if current is ancestor:
            return True
        current = (
            current.parent
            if isinstance(getattr(current, "parent", None), Tag)
            else None
        )
    return False


def _is_availability_section_title(title_key: str) -> bool:
    return heading_category("h2", title_key) in {
        "data_availability",
        "code_availability",
    }


def _is_scientific_back_matter_title(title_key: str) -> bool:
    return (
        title_key in SPRINGER_NATURE_SCIENTIFIC_BACK_MATTER_TITLES
        or _is_availability_section_title(title_key)
    )


def _has_policy_license_link(node: Any, cleanup_policy: Any) -> bool:
    if not isinstance(node, Tag):
        return False
    hosts = tuple(host.lower() for host in cleanup_policy.license_link_hosts)
    path_prefixes = tuple(
        prefix.lower() for prefix in cleanup_policy.license_link_path_prefixes
    )
    if not hosts or not path_prefixes:
        return False
    for anchor in node.find_all("a", href=True, recursive=False):
        if not isinstance(anchor, Tag):
            continue
        href = normalize_text(str(anchor.get("href") or ""))
        parsed = urllib.parse.urlparse(href)
        hostname = (parsed.hostname or parsed.netloc).lower()
        path = parsed.path.lower()
        if any(
            hostname == host or hostname.endswith(f".{host}") for host in hosts
        ) and any(path.startswith(prefix) for prefix in path_prefixes):
            return True
    return False


def _prune_springer_nature_chrome(root: Any) -> None:
    if not isinstance(root, Tag):
        return
    cleanup_policy = cleanup_policy_for_profile("springer_nature")
    for section in root.select('section[data-title="Author information"]'):
        heading = section.select_one("#contributions")
        if heading:
            contribution = Tag(
                name="section", attrs={"data-title": heading.get_text(" ", strip=True)}
            )
            for sibling in list(heading.next_siblings):
                if isinstance(sibling, Tag) and re.fullmatch(r"h[1-3]", sibling.name):
                    break
                contribution.append(sibling.extract())
            section.insert_before(contribution)
    for heading in root.select("h3, h4"):
        if normalize_section_title(heading.get_text(" ", strip=True)) == "open access":
            for sibling in list(heading.next_siblings):
                if isinstance(sibling, Tag) and sibling.name in {
                    "h2",
                    "h3",
                    heading.name,
                }:
                    break
                sibling.extract()
            heading.decompose()
    for node in list(root.find_all(True)):
        if not isinstance(node, Tag):
            continue
        title_key = _section_title_key(node)
        if title_key in cleanup_policy.chrome_section_headings:
            node.decompose()
            continue
        text = normalize_text(node.get_text(" ", strip=True))
        if (
            classify_dom_cleanup_node(
                node,
                policy=cleanup_policy,
                stage=SPRINGER_NATURE_CLEANUP_CONTEXT,
                text=text,
            ).action
            == "drop"
        ):
            node.decompose()
            continue
        if (
            "open access" in cleanup_policy.chrome_section_headings
            and normalize_section_title(extract_section_title(node)) == "open access"
        ):
            node.decompose()
            continue
        node_name = normalize_text(getattr(node, "name", "") or "").lower()
        if (
            node_name not in {"html", "body", "main", "article"}
            and cleanup_policy.license_word_limit > 0
            and _has_policy_license_link(node, cleanup_policy)
            and count_words(text) <= cleanup_policy.license_word_limit
        ):
            node.decompose()
            continue
        attrs = getattr(node, "attrs", None) or {}
        attr_parts: list[str] = []
        for value in attrs.values():
            if isinstance(value, (list, tuple, set)):
                attr_parts.extend(normalize_text(str(item)).lower() for item in value)
            else:
                attr_parts.append(normalize_text(str(value)).lower())
        attr_blob = " ".join(part for part in attr_parts if part)
        if (
            any(token in attr_blob for token in cleanup_policy.chrome_attr_tokens)
            and count_words(text) <= 80
        ):
            node.decompose()


def _render_nature_extended_data(
    section: Tag, lines: list[str], source_url: str
) -> None:
    content = section.select_one(".c-article-section__content") or section
    extended_lines = []
    for item in content.select(".c-article-supplementary__item"):
        heading = item.select_one(".c-article-supplementary__title")
        if heading is None:
            continue
        link = heading.find("a", href=True)
        label = render_heading_text_from_html(heading)
        extended_lines.extend([f"**{label}**", ""])
        if link and link.get("data-supp-info-image"):
            src = urllib.parse.urljoin(source_url, str(link["data-supp-info-image"]))
            from ..markdown.images import render_markdown_image

            extended_lines.extend([render_markdown_image("figure", label, src), ""])
        description = item.select_one(".c-article-supplementary__description")
        if description is not None:
            render_container_markdown(description, extended_lines, level=3)
        if link and not link.get("data-supp-info-image"):
            extended_lines.extend([f"[{label}]({link['href']})", ""])
    if not extended_lines:
        for caption in content.select(".c-article-table__figcaption"):
            figure = caption.find_parent("figure")
            link = (
                figure.select_one("a[data-test='table-link'][href]") if figure else None
            )
            if link:
                label = caption.get_text(" ", strip=True)
                extended_lines.extend([f"[{label}]({link['href']})", ""])
    if extended_lines:
        lines.extend(["## Extended Data", "", *extended_lines])


def _render_scientific_back_matter_sections(
    article: Any,
    main: Any,
    lines: list[str],
    *,
    nature_url: str = "",
) -> None:
    if not isinstance(article, Tag) or not isinstance(main, Tag):
        return
    for section in article.find_all("section"):
        title_key = _section_title_key(section)
        if nature_url and title_key.startswith("extended data"):
            _render_nature_extended_data(section, lines, nature_url)
            continue
        if _is_descendant_of(section, main):
            continue
        if not _is_scientific_back_matter_title(title_key):
            continue
        render_section_markdown(
            section,
            lines,
            level=2,
            force_heading=extract_section_title(section)
            or normalize_text(str(section.get("data-title") or ""))
            or None,
            section_content_selectors=SPRINGER_NATURE_SECTION_CONTENT_SELECTORS,
        )


def select_nature_abstract_section(body: Any):
    if body is None:
        return None
    direct_children = [
        child
        for child in body.find_all(["section", "div"], recursive=False)
        if isinstance(child, Tag)
    ]
    for section in direct_children:
        if identity_category(node_identity_text(section)) == "abstract":
            return section
    for section in direct_children:
        if any(
            section.select_one(selector) is not None
            for selector in SPRINGER_NATURE_SECTION_CONTENT_SELECTORS
        ):
            if identity_category(node_identity_text(section)) == "abstract":
                return section
            label_text = normalize_text(
                str(
                    (getattr(section, "attrs", None) or {}).get("data-title")
                    or (getattr(section, "attrs", None) or {}).get("aria-labelledby")
                    or ""
                )
            )
            if "abstract" in label_text.lower():
                return section
    for section in direct_children:
        if normalize_section_title(extract_section_title(section)) == "abstract":
            return section
    return None


def clean_springer_nature_text_fragment(text: str) -> str:
    cleaned = clean_citation_markers(normalize_text(text))
    return normalize_text(cleaned)


def _normalized_nature_section_heading(section: Any) -> str:
    title = extract_section_title(section)
    return normalize_provider_heading("springer_nature", title)


def _is_renderable_nature_body_div(node: Any) -> bool:
    if not isinstance(node, Tag) or normalize_text(node.name or "").lower() != "div":
        return False
    classes = getattr(node, "attrs", {}).get("class") or []
    if isinstance(classes, str):
        class_values = classes.split()
    else:
        class_values = [str(value) for value in classes]
    if "c-article-section__content" in class_values:
        return True
    return section_has_direct_renderable_content(
        node,
        section_content_selectors=SPRINGER_NATURE_SECTION_CONTENT_SELECTORS,
    )


def _render_nature_main_child_markdown(child: Any, lines: list[str]) -> bool:
    if not isinstance(child, Tag):
        return False
    if child.name == "section":
        heading = _normalized_nature_section_heading(child)
        if normalize_section_title(
            heading
        ) == "main" and not section_has_direct_renderable_content(
            child,
            section_content_selectors=SPRINGER_NATURE_SECTION_CONTENT_SELECTORS,
        ):
            content_root = child.select_one("div.c-article-section__content") or child
            render_container_markdown(
                content_root,
                lines,
                level=2,
                skip_first_heading=extract_section_title(child) or None,
                section_content_selectors=SPRINGER_NATURE_SECTION_CONTENT_SELECTORS,
            )
            return True
        render_section_markdown(
            child,
            lines,
            level=2,
            force_heading=heading or None,
            section_content_selectors=SPRINGER_NATURE_SECTION_CONTENT_SELECTORS,
        )
        return True
    if _is_renderable_nature_body_div(child):
        render_container_markdown(
            child,
            lines,
            level=2,
            section_content_selectors=SPRINGER_NATURE_SECTION_CONTENT_SELECTORS,
        )
        return True
    return False


def _remove_duplicate_title_headings(markdown_text: str, title_text: str) -> str:
    title = normalize_text(title_text)
    if not markdown_text or not title:
        return markdown_text
    lines: list[str] = []
    title_key = normalize_section_title(title)
    for line in markdown_text.splitlines():
        match = re.match(r"^(#{2,6})\s+(.+?)\s*$", line)
        if match and normalize_section_title(match.group(2)) == title_key:
            continue
        lines.append(line)
    return "\n".join(lines)


def _normalize_springer_nature_inline_mathjax(root: Any) -> None:
    if not isinstance(root, Tag):
        return
    for node in root.select(".mathjax-tex"):
        if not isinstance(node, Tag):
            continue
        value = node.get_text("", strip=False).strip()
        if value.startswith("$$") and value.endswith("$$"):
            node["class"] = [*node.get("class", []), "display-equation"]
        if value.startswith(r"\(") and value.endswith(r"\)") and len(value) > 4:
            node.string = f"${value[2:-2]}$"


def _separate_springer_caption_images(article: Tag) -> None:
    # Inline formula images belong to the bottom caption, not the figure's
    # image list. Render that caption immediately after its figure so generic
    # figure rendering cannot duplicate it or bind it to the next figure.
    for description in article.select(".c-article-section__figure-description"):
        figure = description.find_parent("figure")
        if figure is not None and description.find("img") is not None:
            for link in description.select("a"):
                if FIGURE_ACTION_TRAILING_LINK_PATTERN.fullmatch(
                    normalize_text(link.get_text(" ", strip=True))
                ):
                    link.decompose()
            figure.insert_after(description.extract())


def extract_springer_nature_markdown(html_text: str, source_url: str) -> str:
    if not is_springer_nature_url(source_url):
        return ""

    soup = BeautifulSoup(html_text, choose_parser())
    article = (
        select_springer_nature_article_root(soup)
        or soup.select_one("article")
        or soup.select_one("main")
    )
    if article is None:
        return ""
    for wrapper in article.select(".c-article-table"):
        link = wrapper.select_one("a[data-test='table-link'][href]")
        caption = wrapper.select_one("figcaption")
        if wrapper.find("table") is not None or link is None:
            continue
        if caption is not None and caption.get_text(strip=True).casefold().startswith(
            "extended data table"
        ):
            continue
        paragraph = soup.new_tag("p")
        target = urllib.parse.urljoin(source_url, str(link["href"]))
        paragraph.string = f"[Full table]({target})"
        wrapper.append(paragraph)
    from ._springer_assets import _springer_asset_is_peer_review

    for item in article.select(
        'section[data-title="Supplementary information" i] .c-article-supplementary__item'
    ):
        heading = item.select_one("h3.c-article-supplementary__title")
        if heading and _springer_asset_is_peer_review(
            heading.get_text(" ", strip=True)
        ):
            item.decompose()
            continue
    _prune_springer_nature_chrome(article)
    for anchor in article.select("figure a[href]"):
        if normalize_text(anchor.get_text(" ", strip=True)).casefold() == "source data":
            target = urllib.parse.urljoin(source_url, str(anchor["href"]))
            anchor["href"] = target
    # Bare Box/news images may have no numbered asset for link injection.
    # Resolve their source URLs before rendering, preserving the rendition.
    for anchor in article.select("a[href]"):
        anchor["href"] = urllib.parse.urljoin(source_url, str(anchor["href"]))
    for image in article.find_all("img", src=True):
        src = str(image["src"])
        if src.startswith("//"):
            image["src"] = urllib.parse.urljoin(source_url, src)
    _normalize_springer_nature_inline_mathjax(article)
    _separate_springer_caption_images(article)

    extended_tables = []
    for placeholder in list(article.select("[data-paper-fetch-supplementary]")):
        extended_tables.append(placeholder.get_text())
        placeholder.decompose()
    for caption in list(article.select(".c-article-table__figcaption")):
        label = caption.get_text(" ", strip=True)
        if not label.casefold().startswith("extended data table"):
            continue
        figure = caption.find_parent("figure")
        link = figure.select_one("a[data-test='table-link'][href]") if figure else None
        if link:
            extended_tables.append(f"[{label}]({link['href']})")
            figure.decompose()
    for mention in list(article.select("[data-paper-fetch-table-mention]")):
        if "extended data table" in mention.get_text().casefold():
            extended_tables.append(
                render_retained_text_from_html(mention, source_url=source_url)
            )
            mention.decompose()
    lines: list[str] = []
    title_node = article.select_one("h1")
    title_text = render_heading_text_from_html(title_node)
    if title_text:
        lines.extend([f"# {title_text}", ""])

    if is_nature_url(source_url):
        body = article.select_one("div.c-article-body") or article
        main = body.select_one("div.main-content") or body
        news_column = main.find_parent(class_="c-article-main-column")
        if news_column and (
            teaser := news_column.select_one(
                ":scope > .c-article-header header .c-article-teaser-text"
            )
        ):
            lines.extend(
                [render_retained_text_from_html(teaser, source_url=source_url), ""]
            )
        retained_table_mentions = article.select("[data-paper-fetch-table-mention]")
        for mention in retained_table_mentions:
            mention.string = render_retained_text_from_html(
                mention, source_url=source_url
            )
            mention["data-paper-fetch-markdown"] = "1"
        abstract_section = select_nature_abstract_section(body)
        if abstract_section is not None:
            render_section_markdown(
                abstract_section,
                lines,
                level=2,
                force_heading="Abstract",
                section_content_selectors=SPRINGER_NATURE_SECTION_CONTENT_SELECTORS,
            )
        rendered_main_children = 0
        if main is not None:
            for child in main.children:
                if abstract_section is not None and child is abstract_section:
                    continue
                if _render_nature_main_child_markdown(child, lines):
                    rendered_main_children += 1
        if main is not None and rendered_main_children == 0:
            render_container_markdown(
                main,
                lines,
                level=2,
                section_content_selectors=SPRINGER_NATURE_SECTION_CONTENT_SELECTORS,
            )
        _render_scientific_back_matter_sections(
            article, main, lines, nature_url=source_url
        )
        if news_column and (
            corrections := news_column.select_one(
                ":scope > .c-article-corrections__container"
            )
        ):
            render_container_markdown(corrections, lines, level=2, retained=True)
        for mention in retained_table_mentions:
            if main not in mention.parents:
                lines.extend([mention.get_text(), ""])

    else:
        body = article.select_one("div.c-article-body") or article
        main = body.select_one("div.main-content") or body
        render_container_markdown(
            main,
            lines,
            level=2,
            skip_first_heading=title_text or None,
            section_content_selectors=SPRINGER_NATURE_SECTION_CONTENT_SELECTORS,
        )
        _render_scientific_back_matter_sections(article, main, lines)

    if extended_tables:
        lines.extend(["## Extended Data", ""])
        for table in dict.fromkeys(extended_tables):
            lines.extend([table, ""])
    rendered = clean_markdown(
        _remove_duplicate_title_headings("\n".join(lines), title_text),
        noise_profile="springer_nature",
    )
    return postprocess_springer_nature_markdown(rendered)


def postprocess_springer_nature_markdown(markdown_text: str) -> str:
    if not markdown_text:
        return ""
    cleaned = clean_citation_markers(
        markdown_text,
        unwrap_inline_links=True,
        inline_link_patterns=SPRINGER_NATURE_INLINE_LINK_UNWRAP_PATTERNS,
        normalize_labels=False,
        label_patterns=SPRINGER_NATURE_CITATION_LABEL_PATTERNS,
        drop_figure_lines=False,
    )
    cleaned = re.sub(r"(?m)^\s*[-*]\s*$", "", cleaned)
    cleaned = normalize_inline_citation_markdown(cleaned)
    return clean_markdown(cleaned, noise_profile="springer_nature")
