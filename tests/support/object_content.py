"""Object-scoped assertions against original publisher content."""

import re
from dataclasses import dataclass

from tests.support.canonical_content import comparable_cell


@dataclass
class RenderedTable:
    start: int
    end: int
    rows: list[list[str]]


def rendered_tables(markdown):
    from bs4 import BeautifulSoup

    from tests.support.verification.markdown_evidence import MarkdownEvidence

    evidence = MarkdownEvidence(markdown.encode())
    result = []
    previous_byte = previous_char = 0
    for first, last in sorted(evidence.tables):
        start = previous_char + len(evidence.raw[previous_byte:first].decode())
        block = evidence.raw[first:last].decode()
        previous_char = start
        previous_byte = first
        if block.startswith("<table"):
            table = BeautifulSoup(block, "html.parser").table
            rows = [
                [
                    comparable_cell(cell.get_text(" ", strip=True))
                    for cell in row.find_all(["th", "td"], recursive=False)
                ]
                for row in table.find_all("tr")
                if row.find_parent("table") is table
            ]
        else:
            rows = [
                [comparable_cell(c) for c in re.split(r"(?<!\\)\|", line.strip()[1:-1])]
                for line in block.splitlines()
            ]
        result.append(RenderedTable(start, start + len(block), rows))
    return result


def table_reading(article):
    """Run a complete reading once so fault controls can damage only its bytes."""
    from paper_fetch.models.schema import RenderOptions
    from paper_fetch.workflow.acceptance.delivery_fidelity import DeliveryInput
    from paper_fetch.workflow.rendering import build_fetch_envelope

    request = RenderOptions(
        asset_profile="all", include_refs="all", max_tokens="full_text"
    )
    envelope = build_fetch_envelope(
        article, modes={"article", "markdown"}, render=request
    )
    return DeliveryInput(envelope, request)


def assert_source_tables(sources, reading, *, markdown=None):
    """Compare raw source declarations to the registry, then consume the reading in order."""
    from xml.etree.ElementTree import Element

    from bs4 import Tag

    from tests.support.verification.delivery_fidelity import check_decisions
    from tests.support.verification.fidelity import Checks
    from tests.support.verification.markdown_evidence import (
        MarkdownEvidence,
        inspect_body,
    )
    from tests.support.verification.observations import (
        check_tandf_viewers,
        observe,
    )
    from tests.support.verification.source_audit import _native_objects
    from tests.support.verification.source_coverage import _inspect

    article = reading.envelope.article
    registry = article.object_registry
    assert registry is not None
    checks = Checks(
        formula_diagnostics=article.quality.semantic_losses.formula_diagnostics
    )
    mirrors = (
        check_tandf_viewers(checks, sources) if registry.provider == "tandf" else {}
    )
    for key, resource in sources.resources.items():
        raw = sources.roots[key]
        if not isinstance(raw, (Tag, Element)):
            continue
        nodes = {path: node for path, _, node in _inspect(raw, resource.kind)}
        facts = observe(resource, raw, table_mirrors=mirrors)
        _native_objects(checks, resource, nodes, facts, registry, article)
    assert not checks.issues, checks.issues[:5]

    # A moved table can preserve every cell. Consume the surrounding blocks too.
    entries = check_decisions(
        checks,
        article=article,
        request=reading.render,
        decisions=reading.decisions(),
        truncated=False,
    )
    raw = reading.envelope.markdown if markdown is None else markdown
    inspect_body(
        checks, article, entries, MarkdownEvidence(raw.encode()), target="body.md"
    )
    assert not checks.issues, checks.issues[:5]


def image_matches_source(url, asset, original, provider):
    import html
    from urllib.parse import parse_qs, unquote, urlsplit

    scope = unquote(html.unescape(original)).lower()
    origins = [url]
    if provider == "royalsocietypublishing":
        from bs4 import BeautifulSoup

        source_image = BeautifulSoup(original, "lxml").select_one("img.content-image")

        def stem(value):
            return (
                re.sub(
                    r"^(?:m_|f_)",
                    "",
                    urlsplit(str(value or "")).path.rsplit("/", 1)[-1],
                )
                .rsplit(".", 1)[0]
                .lower()
            )

        if source_image is not None and asset is not None:
            expected = stem(source_image.get("data-src") or source_image.get("src"))
            actual = stem(asset.original_url or asset.download_url or url)
            if expected and actual != expected:
                return False
    if asset is not None:
        origins += [
            asset.original_url or "",
            asset.source_href or "",
            asset.download_url or "",
        ]
    for origin in origins:
        origin = unquote(html.unescape(str(origin))).lower()
        filename = urlsplit(origin).path.rsplit("/", 1)[-1]
        if origin and (
            origin in scope
            or (
                re.search(r"\.(?:png|jpe?g|gif|webp|svg|tiff?)$", filename)
                and filename in scope
            )
        ):
            return True
        if provider == "frontiers" and filename and filename.rsplit(".", 1)[0] in scope:
            return True
        if provider == "plos":
            from bs4 import BeautifulSoup

            parts = urlsplit(origin)
            query = parse_qs(parts.query)
            source = BeautifulSoup(scope, "lxml")
            formula_ids = {
                str(node.get("xlink:href") or node.get("href") or "").removeprefix(
                    "info:doi/"
                )
                for node in source.find_all(["inline-graphic", "graphic"])
                if node.find_parent(["inline-formula", "disp-formula"]) is not None
            }
            graphic_ids = {
                str(node.get("xlink:href") or node.get("href") or "").removeprefix(
                    "info:doi/"
                )
                for node in source.find_all("graphic")
            }
            asset_id = (query.get("id") or [""])[0]
            journal = asset_id.split("journal.", 1)[-1].split(".", 1)[0]
            route = {
                "pcbi": "ploscompbiol",
                "pbio": "plosbiology",
                "pone": "plosone",
                "pgen": "plosgenetics",
                "ppat": "plospathogens",
                "pntd": "plosntds",
                "pmed": "plosmedicine",
            }.get(journal)
            if (
                parts.scheme != "https"
                or parts.hostname != "journals.plos.org"
                or not route
            ):
                continue
            if (
                parts.path == f"/{route}/article/file"
                and query.get("type") == ["thumbnail"]
                and asset_id in formula_ids
            ) or (
                parts.path == f"/{route}/article/figure/image"
                and query.get("size") == ["large"]
                and asset_id in graphic_ids
            ):
                return True
    return False


def assert_figure_bindings(fixture, soup, article, markdown):
    from tests.support.canonical_content import (
        source_caption_runs,
        source_figure_markup,
        source_figures,
        source_prose_blocks,
    )
    from tests.support.scientific_content import scientific_text_key

    figures = source_figures(fixture, soup)
    prose_runs = [r for _, runs in source_prose_blocks(fixture, soup) for r in runs]
    images = list(re.finditer(r"!\[([^\]]*)\]\(([^\s)]+)\)", markdown))
    blocks = list(re.finditer(r"\S[\s\S]*?(?=\n\s*\n|\Z)", markdown))
    owners = {}
    for index, (figure, _) in enumerate(figures):
        original = source_figure_markup(fixture, figure, soup)
        owned = []
        for image_index, image in enumerate(images):
            asset = next(
                (a for a in article.assets if str(a.path or a.url or "") == image[2]),
                None,
            )
            if asset is not None and asset.kind == "formula":
                continue
            if image_matches_source(image[2], asset, original, fixture.provider):
                owned.append(image_index)
        if owned:
            owners[index] = owned
    checked = 0
    for index, (figure, caption) in enumerate(figures):
        runs = [scientific_text_key(r) for r in source_caption_runs(caption)]
        runs = [r for r in runs if r]
        if not runs:
            continue
        own = owners.get(index, [])
        # LaTeXML panel figures share an outer figure's image/caption group.
        parent = figure.find_parent("figure")
        if parent is not None:
            parent_index = next(
                (i for i, (f, _) in enumerate(figures) if f is parent), None
            )
            if parent_index is not None:
                own = sorted(set(own) | set(owners.get(parent_index, [])))
        if figure.find(["img", "graphic"]) is not None:
            assert own, (fixture.doi, index + 1, "no own image")
        if not own:
            # Text-only figure objects retain the separate caption assertion.
            continue
        foreign = {
            i for owner, indices in owners.items() if owner != index for i in indices
        } - set(own)
        own_blocks = [
            i
            for i, b in enumerate(blocks)
            if any(b.start() <= images[j].start() < b.end() for j in own)
        ]
        foreign_blocks = {
            i
            for i, b in enumerate(blocks)
            if any(b.start() <= images[j].start() < b.end() for j in foreign)
        }
        assert own_blocks, (fixture.doi, index + 1, "unparsed image block")
        windows = []
        for block_index in own_blocks:
            # A caption may precede or follow a panel group, but cannot cross
            # an image belonging exclusively to another source figure.
            lower = max((i for i in foreign_blocks if i < block_index), default=-1) + 1
            upper = min(
                (i for i in foreign_blocks if i > block_index), default=len(blocks)
            )
            windows.append((lower, upper))
        matches = []
        for lower, upper in windows:
            rendered = scientific_text_key(
                "\n\n".join(b[0] for b in blocks[lower:upper])
            )
            cursor = 0
            for run in runs:
                pos = rendered.find(run, cursor)
                if pos < 0:
                    break
                cursor = pos + len(run)
            else:
                matches.append((lower, upper))
        assert matches, (
            fixture.doi,
            index + 1,
            "caption separated from its own asset",
            runs[:2],
        )
        source_label = figure.select_one(
            ".fig-label, label, .ltx_tag_figure, .html-fig_label"
        )
        label_text = (
            source_label.get_text(" ", strip=True)
            if source_label is not None
            else (caption.get_text(" ", strip=True) if caption is not None else "")
        )
        number_pattern = (
            r"(?:fig(?:ure)?\.?)[\s\u00a0]*([A-Z]?\d+[A-Za-z]?(?:\.\d+)?)(?!\w)"
        )
        label = re.match(number_pattern, label_text, re.I)
        if label:
            labels = [images[j][1] for j in own]
            longest = max(runs, key=len)
            labels += [
                b[0]
                for lower, upper in matches
                for b in blocks[lower:upper]
                if longest in scientific_text_key(b[0])
            ]
            assert any(
                m[1].casefold() == label[1].casefold()
                for text in labels
                for m in re.finditer(number_pattern, text, re.I)
            ), (fixture.doi, index + 1, "figure number lost or reassigned", label[1])
        inline_assets = [
            a
            for a in article.assets
            if a.render_state == "inline"
            and any(str(a.path or a.url or "") == images[j][2] for j in own)
        ]
        if inline_assets and not figure.find_parent("floats"):
            position_node = parent if parent is not None else figure
            assert_object_position(
                position_node,
                markdown,
                images[min(own)].start(),
                images[max(own)].end(),
                prose_runs,
            )
        checked += 1
    return checked


def source_object_neighbors(node, prose_runs):
    """Nearest retained paragraph text on either side of a DOM object."""
    from bs4 import Tag

    from tests.support.scientific_content import scientific_text_key

    retained = set(prose_runs)
    result = []
    for direction in ("previous_siblings", "next_siblings"):
        current = node
        found = None
        if direction == "previous_siblings" and node.name in {"para", "list"}:
            found = next(
                (
                    str(t).strip()
                    for t in reversed(list(node.strings))
                    if str(t).strip() in retained
                    and len(scientific_text_key(str(t))) >= 60
                ),
                None,
            )
        while isinstance(current, Tag) and found is None:
            for sibling in getattr(current, direction):
                strings = (
                    list(sibling.strings) if isinstance(sibling, Tag) else [sibling]
                )
                if direction == "previous_siblings":
                    strings.reverse()
                for text in strings:
                    value = str(text).strip()
                    if value in retained and len(scientific_text_key(value)) >= 60:
                        found = value
                        break
                if found is not None:
                    break
            current = current.parent
        result.append(found)
    return tuple(result)


def assert_object_position(node, markdown, start, end, prose_runs):
    from tests.support.scientific_content import scientific_text_key

    before, after = source_object_neighbors(node, prose_runs)
    if before:
        assert scientific_text_key(before) in scientific_text_key(markdown[:start]), (
            "object moved before preceding paragraph",
            node.get("id"),
            before,
        )
    if after:
        assert scientific_text_key(after) in scientific_text_key(markdown[end:]), (
            "object moved after following paragraph",
            node.get("id"),
            after,
        )
    return int(before is not None) + int(after is not None)


def assert_table_notes(table, markdown):
    from tests.support.canonical_content import source_caption_runs
    from tests.support.scientific_content import scientific_text_key

    scope = table
    notes = []
    while scope is not None:
        if len(scope.find_all("table")) > 1:
            break
        notes = scope.select(
            "table-wrap-foot, table-footnote, .table-wrap-foot, .NLM_table-wrap-foot, .tabFoot, .html-table_foot"
        )
        if notes:
            break
        scope = scope.parent
    rendered = scientific_text_key(markdown)
    cursor = 0
    for note in notes:
        for run in source_caption_runs(note):
            expected = scientific_text_key(run)
            if not expected:
                continue
            pos = rendered.find(expected, cursor)
            assert pos >= 0, ("note separated from its own table", table.get("id"), run)
            cursor = pos + len(expected)


def assert_source_object_link(source, markdown, *, source_url, target_id, label):
    """Require a source-registered target and every matching callout to reach it."""
    from urllib.parse import quote, urljoin

    assert source.find(id=target_id) is not None, ("unknown source target", target_id)
    urls = re.findall(r"(?<!!)\[" + re.escape(label) + r"\]\(([^\s)]+)\)", markdown)
    assert urls, ("missing object callout", target_id)
    expected = urljoin(source_url, "#" + quote(target_id))
    assert all(url == expected for url in urls), (
        "incorrect object target",
        urls,
        expected,
    )


def assert_image_occurrences(markdown, source_urls):
    """Compare source occurrences, preserving legal reuse of the same image URL."""
    from paper_fetch.models.markdown import iter_markdown_images

    urls = set(source_urls)
    actual = [image for image in iter_markdown_images(markdown) if image.url in urls]
    assert [image.url for image in actual] == list(source_urls), (
        "source image occurrences differ"
    )
    return actual


def svg_content_signature(node):
    """Independent source tree: tolerate XML name casing/namespaces, not content loss."""
    from bs4 import Comment, Tag

    attrs = tuple(
        sorted(
            (
                str(key).lower(),
                " ".join(value) if isinstance(value, list) else str(value),
            )
            for key, value in node.attrs.items()
            if not str(key).startswith("xmlns")
        )
    )
    children = tuple(
        svg_content_signature(child) if isinstance(child, Tag) else str(child)
        for child in node.contents
        if not isinstance(child, Comment)
    )
    return node.name.lower(), attrs, children


def assert_svg_content(expected_signature, body):
    """Require complete vector geometry and foreignObject/MathML source contents."""
    from xml.etree import ElementTree as ET

    from bs4 import BeautifulSoup

    root = ET.fromstring(body)
    assert root.tag == "{http://www.w3.org/2000/svg}svg", "wrong vector representation"
    actual = BeautifulSoup(body.decode("utf-8"), "xml").find("svg")
    assert actual is not None
    assert svg_content_signature(actual) == expected_signature, (
        "SVG source content changed"
    )
    for foreign in root.iter("{http://www.w3.org/2000/svg}foreignObject"):
        for child in foreign:
            assert child.tag.startswith("{http://www.w3.org/1999/xhtml}"), (
                "foreignObject HTML namespace lost"
            )
    for math in actual.find_all("math"):
        assert math.namespace == "http://www.w3.org/1998/Math/MathML", (
            "MathML namespace lost"
        )
