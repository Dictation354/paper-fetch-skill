"""Read author-owned fields from the Silverchair article-header dialogs."""

from collections import defaultdict
from copy import deepcopy

from bs4 import Tag

from ..extraction.markdown_render.sections import (
    render_retained_text_from_html,
    source_selector,
)
from ..models.schema import Section


def author_card_sections(page: Tag, source_url: str) -> list[Section]:
    sections = []
    for header in page.select(".widget-ArticleTopInfo"):
        correspondence: dict[str, set[str]] = defaultdict(set)
        for dialog in header.select(
            ".wi-authors .al-author-name > .al-author-info-wrap"
        ):
            card = dialog.select_one(":scope > .info-card-author")
            if card is None:
                continue
            name = card.select_one(":scope > .name-role-wrap > .info-card-name")
            if name is None:
                continue
            fields = []
            for field in card.select(
                ":scope > .name-role-wrap > .info-card-role, "
                ":scope > .info-card-affilitation .aff, "
                ":scope > .info-author-correspondence > [content-id], "
                ":scope > .info-card-location"
            ):
                fragment = deepcopy(field)
                if field.css.match(".aff"):
                    # Institutions and address components use inline-styled divs.
                    for part in fragment.select("div"):
                        part.name = "span"
                        if isinstance(part.previous_sibling, Tag):
                            part.insert_before(" ")
                        if isinstance(part.next_sibling, Tag):
                            part.insert_after(" ")
                for icon in fragment.select(
                    'a[href^="https://orcid.org/"] > img.orchid-icon'
                ):
                    icon.decompose()
                text = render_retained_text_from_html(fragment, source_url=source_url)
                if text:
                    fields.append(text)
                    if field.has_attr("content-id"):
                        correspondence[text].add(str(field["content-id"]))
            identifiers = {
                link.get("href") for link in card.select(".info-card-location a[href]")
            }
            for link in dialog.parent.select(
                ":scope > .al-orcid-info-wrap .al-orcid-id > a[href]"
            ):
                if link["href"] not in identifiers:
                    fields.append(
                        render_retained_text_from_html(link, source_url=source_url)
                    )
            if fields:
                fields.insert(
                    0, render_retained_text_from_html(name, source_url=source_url)
                )
                sections.append(
                    Section(
                        "",
                        2,
                        "front_matter",
                        "\n\n".join(fields),
                        source_selector(dialog),
                    )
                )
        # The header repeats the correspondence field in its footnote list. An
        # unlabelled copy must carry the same mail link as one identified record.
        for note in header.select(".wi-footnotes .article-footnote"):
            text = render_retained_text_from_html(note, source_url=source_url)
            candidates = correspondence.get(text, set())
            ids = {
                str(n[attr])
                for n in [note, *note.select("[id], [content-id]")]
                for attr in ("id", "content-id")
                if n.get(attr)
            }
            if len(candidates) == 1 and (
                ids == candidates or (not ids and note.select_one('a[href^="mailto:"]'))
            ):
                note.decompose()
    return sections
