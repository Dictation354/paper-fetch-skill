"""Original PNAS research-article DOM and final source-backed sections."""

from urllib.parse import parse_qs, urljoin, urlsplit

import pytest
from bs4 import BeautifulSoup

from paper_fetch.models.codec import article_from_payload
from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.support.markdown_presentation import visible_markdown
from tests.support.replay import build_article_from_fixture, freeze_reading_artifacts


def test_pnas_contributor_notes_supplement_and_alert_in_final_output():
    fixture = golden_corpus_fixture_for_doi("10.1073/pnas.2406303121")
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    article = build_article_from_fixture(fixture)
    article = article_from_payload(article.to_dict())
    md = article.to_ai_markdown(
        include_refs="all", max_tokens="full_text", asset_profile="all"
    )
    assert article.metadata.keywords == [
        k.get_text(" ", strip=True)
        for k in source.select("#tab-information [property=keywords] li")
    ]
    classifications = source.select_one("#tab-information .core-classifications")
    [section] = [
        s
        for s in article.sections
        if s.heading == classifications.h4.get_text(strip=True)
    ]
    assert section.kind == "back_matter"
    entries = [
        f"{i}. [{link.get_text(strip=True)}]({urljoin(fixture.source_url, link['href'])})"
        for i, link in enumerate(classifications.select("ol > li > a"), 1)
    ]
    assert len(entries) == 4 and section.text.splitlines() == entries
    assert md.count(section.text) == 1
    notes = source.select_one("#tab-contributors .core-authors-notes [role=paragraph]")
    email = notes.a["href"]
    assert [s.kind for s in article.sections if email in s.text] == ["back_matter"]
    linked = source.select_one(
        f'#tab-contributors .core-authors a[href="#{notes["id"]}"]'
    )
    author = " ".join(
        part.get_text(strip=True)
        for part in linked.find_parent(class_="heading").select(
            "[property=givenName], [property=familyName]"
        )
    )
    assert f"**{author}** {notes.contents[0]}" in md
    assert md.count(email) == 1
    ad = source.select_one("#abstracts .signup-alert-ad .signup-alert-ad__title")
    assert ad.get_text(" ", strip=True) not in visible_markdown(md)
    notice = source.select_one("#tab-information .core-copyright [role=paragraph]")
    assert "creativecommons.org/licenses/by-nc-nd/" in notice.a["href"]
    assert notice.get_text() not in visible_markdown(md)
    assert notice.a["href"] not in md
    supplement = source.select_one("#supplementary-materials .core-link a[download]")
    assert supplement["href"] in md and supplement["download"] in md
    assert [s.heading for s in article.sections if s.kind == "abstract"] == [
        n.get_text(" ", strip=True)
        for n in source.select('#abstracts [role="doc-abstract"] > h2')
    ]


def test_pnas_lookup_doi_follows_the_citation_with_its_printed_label(tmp_path):
    fixture = golden_corpus_fixture_for_doi("10.1073/pnas.1915921117")
    soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    model = article_from_payload(build_article_from_fixture(fixture).to_dict())
    files, _ = freeze_reading_artifacts(model, tmp_path, "all", root=tmp_path)
    notice = soup.select_one("#tab-information .core-copyright [role=paragraph]")
    [copyright_section] = [s for s in model.sections if s.heading == "Copyright"]
    assert copyright_section.kind == "back_matter"
    assert notice.get_text() in visible_markdown(copyright_section.text)
    assert notice.get_text() in visible_markdown(files["body.md"].decode())
    previous = 0
    for key, printed in (("r19", "19"), ("r48", "49")):
        node = soup.select_one("#bibliography #" + key)
        assert node.parent.select_one(".label").get_text(strip=True) == printed
        link = node.select_one(".core-xlink-google-scholar a")
        [doi] = parse_qs(urlsplit(link["href"]).query)["doi"]
        [reference] = [r for r in model.references if r.label == printed]
        prefix = printed + ". "
        assert reference.raw.startswith(prefix)
        assert (
            visible_markdown(reference.raw.removeprefix(prefix))
            == node.select_one(".citation-content").get_text()
        )
        assert (
            reference.doi == reference.raw_identifier == reference.canonical_doi == doi
        )
        target = "https://doi.org/" + doi
        assert reference.rendered_target == target
        line = f"{reference.raw} [DOI]({target})".encode()
        assert files["body.md"].count(line) == 1
        previous = files["body.md"].index(line, previous) + len(line)


@pytest.mark.parametrize("legacy", [False, True])
def test_pnas_basin_material_labels_and_saved_downloads(legacy, tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
    from paper_fetch.providers.pnas import PnasClient
    from paper_fetch.providers.supplementary import fetch_provider_supplementary
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.targeted_assets import capture_asset_context
    from tests.golden_criteria import golden_criteria_asset
    from tests.support._paper_fetch_support import FixtureHtmlTransport

    fixture = golden_corpus_fixture_for_doi("10.1073/pnas.2322622121")
    path = (
        golden_criteria_asset(fixture.doi, "original.html")
        if legacy
        else fixture.raw_path
    )
    html = path.read_bytes()
    soup = BeautifulSoup(html, "lxml")
    cards = soup.select("#supplementary-materials .core-supplementary-material")
    assert len(cards) == 2
    content = ProviderContent(
        route_kind="html",
        source_url=fixture.source_url,
        content_type="text/html",
        body=html,
    )
    page = SimpleNamespace(
        html=html.decode(), final_url=fixture.source_url, browser_context_seed=None
    )
    monkeypatch.setattr(
        "paper_fetch.providers.supplementary._fetch_browser_index",
        lambda *args, **kwargs: page,
    )
    with RuntimeContext(
        env={}, asset_profile="none", transport=FixtureHtmlTransport({})
    ) as ctx:
        client = PnasClient(ctx.transport, {})
        metadata = {"doi": fixture.doi}
        result, _ = fetch_provider_supplementary(
            client, fixture.doi, metadata, None, context=ctx
        )
        model = client.to_article_model(
            metadata, RawFulltextPayload(provider="pnas", content=content), context=ctx
        )
        assert not ctx.transport.calls
    capture_asset_context(model, content, provider="pnas")
    files, _ = freeze_reading_artifacts(model, tmp_path, "all", root=tmp_path)
    entries = [
        obj
        for obj in json.loads(files["objects.json"])["objects"]
        if obj["kind"] == "attachment"
    ]
    for card, item, obj in zip(cards, result.assets, entries, strict=True):
        [link] = card.select("a[download]")
        field = card.select_one(".core-description")
        if legacy:
            assert link.parent.name == "li" and "aria-describedby" not in link.attrs
        else:
            assert link["aria-describedby"] == field["id"]
        assert item["heading"] == obj["label"] == field.get_text(strip=True)
        assert item["object_id"] == obj["object_id"]
        assert item["archive_state"] == "not_archived"
        assert item["url"] == urljoin(fixture.source_url, link["href"])
        [span] = obj["occurrences"]
        assert span["role"] == "attachment"
        saved = files["body.md"][span["start_byte"] : span["end_byte"]].decode()
        assert saved.startswith("[" + link["download"]) and item["url"] in saved


def test_pnas_legacy_attachment_keeps_the_preview_abstract_only():
    from paper_fetch.extraction.html.signals import HtmlExtractionFailure
    from paper_fetch.providers.pnas import PnasClient
    from paper_fetch.runtime import RuntimeContext
    from tests.golden_criteria import golden_criteria_asset

    doi = "10.1073/pnas.2406303121"
    html = golden_criteria_asset(doi, "abstract.html").read_text()
    soup = BeautifulSoup(html, "lxml")
    page = soup.select_one('link[rel="canonical"]')["href"]
    with RuntimeContext(env={}, asset_profile="none") as ctx:
        client = PnasClient(ctx.transport, {})
        with pytest.raises(HtmlExtractionFailure) as exc:
            client.html_to_markdown(html, page, metadata={"doi": doi}, context=ctx)
    assert exc.value.reason == "abstract_only"
    md, info = exc.value.partial_extraction
    assert not info["availability_diagnostics"]["accepted"]
    assert info["abstract_sections"]
    assert not any(s.kind == "body" for s in info["body_sections"])
    [asset] = [a for a in info["extracted_assets"] if a["kind"] == "supplementary"]
    card = soup.select_one("#supplementary-materials .core-supplementary-material")
    assert asset["heading"] == card.select_one(".core-description").get_text(strip=True)
    assert card.select_one("a[download]")["download"] in md


def test_body_assets_and_table_one_from_original_html():
    from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
    from paper_fetch.providers.pnas import PnasClient
    from paper_fetch.runtime import RuntimeContext

    fixture = golden_corpus_fixture_for_doi("10.1073/pnas.2406303121")
    html = fixture.raw_path.read_bytes()
    source = BeautifulSoup(html, "lxml")
    with RuntimeContext(env={}, asset_profile="body") as context:
        client = PnasClient(context.transport, {})
        model = client.to_article_model(
            {"doi": fixture.doi},
            RawFulltextPayload(
                provider="pnas",
                content=ProviderContent(
                    route_kind="html",
                    source_url=fixture.source_url,
                    content_type="text/html",
                    body=html,
                ),
            ),
            context=context,
        )
    *body, supplement = model.assets
    assert [a.anchor_key for a in body] == [
        "#" + figure["id"] for figure in source.select("#bodymatter figure")
    ]
    assert body[-1].kind == "table" and body[-1].anchor_key == "#t01"
    assert supplement.kind == "supplementary" and not supplement.path
    assert source.select_one(supplement.anchor_key) is source.select_one(
        "#supplementary-materials a[download]"
    )
    rendered = model.to_ai_markdown(max_tokens="full_text", asset_profile="body")
    table = source.select_one("#bodymatter figure.table")
    assert (
        table.figcaption.get_text(" ", strip=True) in rendered
        and "**Table 1.**" in rendered
    )
    assert "| Parameter" in rendered and "467.7 (16.7)" in rendered
    assert (
        table.select_one('[role="doc-footnote"]').get_text(" ", strip=True) in rendered
    )


def test_pnas_basin_grid_retains_empty_corner_and_distinct_unit_groups(tmp_path):
    import json

    fixture = golden_corpus_fixture_for_doi("10.1073/pnas.2322622121")
    soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    original = soup.select_one("#bodymatter figure.table")
    table = original.table
    assert [len(tr.select("th,td")) for tr in table.thead.select("tr")] == [3, 7]
    assert not table.thead.td.get_text(strip=True)
    assert [n.get_text() for n in table.thead.select("sup")] == ["−1", "−2"]
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    files, _ = freeze_reading_artifacts(article, tmp_path, "body", root=tmp_path)
    [entry] = [
        o
        for o in json.loads(files["objects.json"])["objects"]
        if o["source_anchor"] == "#" + original["id"]
    ]
    [part] = article.object_registry.objects[entry["object_id"]].parts
    assert [g.role for g in part.groups] == ["thead", "tbody"]
    assert [slot.type for slot in part.grid[0]] == [
        "explicit_empty",
        "occupied",
        "covered",
        "covered",
        "occupied",
        "covered",
        "covered",
    ]
    for column in (1, 4):
        owner = part.grid[0][column].cell_id
        assert all(
            part.grid[0][c].owner_cell_id == owner for c in (column + 1, column + 2)
        )
    [body] = [r for r in entry["occurrences"] if r["role"] == "table_body"]
    assert body["part_id"] == part.part_id
    fragment = files["body.md"][body["start_byte"] : body["end_byte"]].decode()
    saved = BeautifulSoup(fragment, "lxml").table
    for raw_row, row in zip(table.select("tr"), saved.select("tr"), strict=True):
        for raw, cell in zip(raw_row.select("td,th"), row.select("td,th"), strict=True):
            assert cell.name == raw.name
            assert cell.get("colspan") == raw.get("colspan")
            assert cell.get_text(strip=True) == raw.get_text(strip=True)
            assert [s.get_text() for s in cell.select("sup")] == [
                s.get_text() for s in raw.select("sup")
            ]


def test_legacy_graphics_in_source_order_and_retained_body(tmp_path):
    """Source objects come from the saved response. Image downloads are controlled."""
    import hashlib
    import json

    from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
    from paper_fetch.providers.pnas import PnasClient
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.targeted_assets import capture_asset_context
    from tests.golden_criteria import golden_criteria_scenario_dir
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
    from tests.support.wiley_page_assets import png_bytes

    folder = golden_criteria_scenario_dir("pnas_1222477110")
    source = json.loads((folder / "source.json").read_text())
    html = (folder / source["file"]).read_bytes()
    assert hashlib.sha256(html).hexdigest() == source["sha256"]
    doi, page = source["doi"], source["source_url"]
    soup = BeautifulSoup(html, "lxml")
    assert soup.select_one('meta[name="citation_doi"]')["content"] == doi
    images = soup.select("#bodymatter img")
    assert len(images) == 32
    assert len(soup.select("#bodymatter figure.graphic > img")) == 4
    assert len(soup.select('#bodymatter span[role="math"] .inline-graphic img')) == 27
    assert soup.select('#bodymatter #eq1 [role="math"] .inner img') == [images[17]]
    urls = [urljoin(page, img["src"]) for img in images]
    kinds = ["figure" if img.parent.name == "figure" else "formula" for img in images]
    transport = FixtureHtmlTransport(
        {
            url: http_response(
                url, png_bytes(int(img["width"]), int(img["height"])), "image/png"
            )
            for url, img in zip(urls, images, strict=True)
        }
    )
    content = ProviderContent(
        route_kind="html", source_url=page, content_type="text/html", body=html
    )
    raw = RawFulltextPayload(provider="pnas", content=content)
    client = PnasClient(transport, {})
    metadata = {"doi": doi}
    with RuntimeContext(env={}, asset_profile="body", transport=transport) as context:
        identities = []
        for local in (False, True):
            directory = tmp_path / ("local" if local else "remote")
            downloaded = None
            if local:
                result = client.download_related_assets(
                    doi, metadata, raw, tmp_path, asset_profile="body", context=context
                )
                assert not result["asset_failures"]
                downloaded = result["assets"]
                assert sorted(c["url"] for c in transport.calls) == sorted(urls)
                assert all(item["download_tier"] == "full_size" for item in downloaded)
            model = client.to_article_model(
                metadata, raw, downloaded_assets=downloaded, context=context
            )
            model = article_from_payload(model.to_dict())
            assert model.quality.semantic_losses.formula_fallback_count == 28
            *body, attachment = model.assets
            assert [a.kind for a in body] == kinds
            assert [a.original_url for a in body] == urls
            assert attachment.kind == "supplementary" and not attachment.path
            capture_asset_context(model, content, provider="pnas")
            from paper_fetch.artifacts import ArtifactStore

            ArtifactStore.from_download_dir(tmp_path).audit_article_assets(
                model, asset_profile="body"
            )
            evidence = [
                d
                for d in model.quality.semantic_losses.formula_diagnostics
                if d.get("asset_id")
            ]
            assert len(evidence) == 28
            assert {d["formula_source"] for d in evidence} == {"native_image"}
            assert {d["formula_local"] for d in evidence} == {local}
            from paper_fetch.models.objects import descriptors

            files, checks = freeze_reading_artifacts(
                model, directory, "body", root=tmp_path
            )
            index = json.loads(files["objects.json"])
            rows = list(descriptors(index))
            assert [a["full_size_url"] for a in rows] == urls
            # The requested body profile still describes the following attachment.
            *media, supplement = index["objects"]
            assert [o["source_order"] for o in index["objects"]] == list(
                range(len(images) + 1)
            )
            assert [o["object_id"] for o in media] == [a["object_id"] for a in rows]
            assert supplement["kind"] == "attachment"
            assert supplement["object_id"] == attachment.object_id
            heading, caption = soup.select(
                "#supplementary-materials .core-description > div"
            )
            assert supplement["label"] == heading.get_text(strip=True)
            assert supplement["caption"] == caption.get_text(strip=True)
            assert soup.select_one(supplement["source_anchor"]) is soup.select_one(
                "#supplementary-materials a[href]"
            )
            if local:
                assert not checks.issues
            assert [a["anchor_key"] for a in rows] == [a.anchor_key for a in body]
            assert len({a["asset_id"] for a in rows}) == 32
            identities.append([(a["anchor_key"], a["asset_id"]) for a in rows])
            lines = (directory / "body.md").read_text().splitlines()
            positions = []
            for img, row, kind, url in zip(images, rows, kinds, urls, strict=True):
                assert row["kind"] == kind and row["section"] == "body"
                label = "Formula"
                if kind == "figure":
                    assert row["anchor_key"] == "#" + img.parent["id"]
                    label = "Figure " + str(int(img.parent["id"][3:]))
                if local:
                    path = tmp_path / row["path"]
                    assert path.read_bytes() == transport.responses[url]["body"]
                    url = "../" + path.relative_to(tmp_path).as_posix()
                (point,) = row["body_positions"]
                line, column = point["line"], point["column"]
                positions.append((line, column))
                assert lines[line - 1][column - 1 :].startswith(f"![{label}]({url})")
            assert positions == sorted(positions)
        assert identities[0] == identities[1]


def test_pnas_movie_and_table_variant_through_provider_and_index(tmp_path):
    """Constructed variant on archived 2406303121, using the 2505421122 player structure."""
    import json

    from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
    from paper_fetch.providers.pnas import PnasClient
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.targeted_assets import capture_asset_context

    fixture = golden_corpus_fixture_for_doi("10.1073/pnas.2406303121")
    soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    url = f"/cms/{fixture.doi}/asset/variant/assets/images/medium/table.gif"
    example = BeautifulSoup(
        f"""
    <div class="figure-wrap"><header><div class="label">Movie S1.</div></header>
    <figure id="sm01"><div role="paragraph"><div class="video-player atypon-player">
    <section class="video-playback"><p role="alert">Video could not be loaded.</p></section>
    <aside class="transcript-panel"><ol class="segments-list"><li class="segment-item">
    <button class="segment-item__link"><img class="segment-item__thumb" src="/segment.jpg">Seek</button>
    </li></ol></aside></div></div>
    <figcaption><div role="paragraph">Video of the laser beam viewed from the side during the experiment.</div></figcaption>
    </figure></div><figure class="table" id="tv"><img src="{url}"><figcaption>Source table</figcaption></figure>""",
        "lxml",
    )
    body = soup.select_one("#bodymatter .core-container")
    body.extend(list(example.body.children))
    content = ProviderContent(
        route_kind="html",
        source_url=fixture.source_url,
        content_type="text/html",
        body=str(soup).encode(),
    )
    with RuntimeContext(env={}, asset_profile="body") as context:
        client = PnasClient(context.transport, {})
        article = client.to_article_model(
            {"doi": fixture.doi},
            RawFulltextPayload(provider="pnas", content=content),
            context=context,
        )
        capture_asset_context(article, content, provider="pnas")
        files, checks = freeze_reading_artifacts(
            article, tmp_path, "body", root=tmp_path
        )
        md = files["body.md"].decode("utf-8")
    from paper_fetch.models.objects import descriptors

    index = json.loads((tmp_path / "objects.json").read_bytes())
    images = list(descriptors(index))
    table = soup.select_one("#bodymatter figure.table:has(table)")
    assert table["id"] == "t01" and len(table.select("table tr")) == 13
    original = next(o for o in index["objects"] if o["source_anchor"] == "#t01")
    assert original["label"] == table.parent.select_one("header .label").get_text(
        strip=True
    )
    assert original["caption"] == table.figcaption.get_text(" ", strip=True)
    assert original["table_body_status"] == "exact" and len(original["parts"]) == 1
    assert not any(rep["binary_required"] for rep in original["representations"])
    [occurrence] = [r for r in original["occurrences"] if r["role"] == "table_body"]
    saved = (tmp_path / "body.md").read_bytes()
    assert b"467.7 (16.7)" in saved[occurrence["start_byte"] : occurrence["end_byte"]]
    assert [i["anchor_key"] for i in images] == [
        "#fig01",
        "#fig02",
        "#fig03",
        "#fig04",
        "#t01",
        "#sm01",
        "#tv",
    ]
    movie = next(o for o in index["objects"] if o["source_anchor"] == "#sm01")
    assert movie["label"] == "Movie S1."
    assert images[-2]["no_binary_required"]
    for text, occurrence in zip(
        ("**Movie S1.**", soup.select_one("#sm01 figcaption").get_text(strip=True)),
        movie["occurrences"],
        strict=True,
    ):
        assert occurrence["role"] == "description"
        assert saved[occurrence["start_byte"] : occurrence["end_byte"]].decode() == text
    assert images[-1]["download_url"] == urljoin(fixture.source_url, url)
    assert images[-1]["kind"] == "table" and images[-1]["body_positions"]
    assert (
        md.index("Movie S1.")
        < md.index("Video of the laser beam")
        < md.index("Source table")
    )
    assert "Video could not be loaded" not in md and "segment.jpg" not in md
