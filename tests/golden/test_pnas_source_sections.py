"""Original PNAS research-article DOM and final source-backed sections."""

from urllib.parse import urljoin

from bs4 import BeautifulSoup

from paper_fetch.models.codec import article_from_payload
from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.support.markdown_presentation import visible_markdown
from tests.support.replay import build_article_from_fixture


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
    supplement = source.select_one("#supplementary-materials .core-link a[download]")
    assert supplement["href"] in md and supplement["download"] in md
    assert [s.heading for s in article.sections if s.kind == "abstract"] == [
        n.get_text(" ", strip=True)
        for n in source.select('#abstracts [role="doc-abstract"] > h2')
    ]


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
    assert [a.anchor_key for a in model.assets] == [
        "#fig01",
        "#fig02",
        "#fig03",
        "#fig04",
    ]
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


def test_legacy_graphics_in_source_order_and_retained_body(tmp_path):
    """Source objects come from the saved response. Image downloads are controlled."""
    import hashlib
    import json
    from pathlib import Path

    from paper_fetch.delivery.receipts import save_reading_artifacts
    from paper_fetch.models.schema import FetchEnvelope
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
    orders = {
        id(node): str(i)
        for i, node in enumerate(soup.article.select("figure,img,a[href]"))
    }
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
            assert [a.kind for a in model.assets] == kinds
            assert [a.original_url for a in model.assets] == urls
            capture_asset_context(
                model, content, provider="pnas", client=client, context=context
            )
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
            md = model.to_ai_markdown(max_tokens="full_text", asset_profile="body")
            save_reading_artifacts(
                directory,
                envelope=FetchEnvelope(
                    doi=doi, source=model.source, article=model, markdown=md
                ),
            )
            from paper_fetch.models.objects import descriptors

            rows = list(
                descriptors(json.loads((directory / "objects.json").read_text()))
            )
            assert [a["full_size_url"] for a in rows] == urls
            assert [a["source_order"] for a in rows] == [
                orders[id(img)] for img in images
            ]
            assert [a["anchor_key"] for a in rows] == [
                a.anchor_key for a in model.assets
            ]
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
                    path = Path(row["path"])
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

    from paper_fetch.delivery.receipts import save_reading_artifacts
    from paper_fetch.models.schema import FetchEnvelope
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
        capture_asset_context(
            article, content, provider="pnas", client=client, context=context
        )
        restored = article_from_payload(article.to_dict())
        md = restored.to_ai_markdown(max_tokens="full_text", asset_profile="body")
        envelope = FetchEnvelope(
            doi=fixture.doi, source="pnas", article=restored, markdown=md
        )
        save_reading_artifacts(tmp_path, envelope=envelope, error=None)
    from paper_fetch.models.objects import descriptors

    index = json.loads((tmp_path / "objects.json").read_bytes())
    images = list(descriptors(index))
    table = soup.select_one("#bodymatter figure.table:has(table)")
    assert table["id"] == "t01" and len(table.select("table tr")) == 13
    original = index["objects"][-2]
    assert original["label"] == table.parent.select_one("header .label").get_text(
        strip=True
    )
    assert original["caption"] == table.figcaption.get_text(" ", strip=True)
    assert images[-2]["no_binary_required"]
    [occurrence] = [r for r in original["occurrences"] if r["role"] == "table_body"]
    saved = (tmp_path / "body.md").read_bytes()
    assert b"467.7 (16.7)" in saved[occurrence["start_byte"] : occurrence["end_byte"]]
    assert [i["anchor_key"] for i in images] == [
        "#fig01",
        "#fig02",
        "#fig03",
        "#fig04",
        "#t01",
        "#tv",
    ]
    assert images[-1]["download_url"] == urljoin(fixture.source_url, url)
    assert images[-1]["kind"] == "table" and images[-1]["body_positions"]
    assert (
        md.index("Movie S1.")
        < md.index("Video of the laser beam")
        < md.index("Source table")
    )
    assert "Video could not be loaded" not in md and "segment.jpg" not in md
