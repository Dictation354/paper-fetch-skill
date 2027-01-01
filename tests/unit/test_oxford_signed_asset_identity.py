"""OUP signed image identity is distinct from its unchanged request URL."""

import pytest

from paper_fetch.models.objects import ObjectRegistry

OLD = "https://oup.silverchair-cdn.com/oup/paper/2/figure.jpeg?Expires=1&Signature=old&Key-Pair-Id=key"
NEW = "https://oup.silverchair-cdn.com/oup/paper/2/figure.jpeg?Expires=2&Signature=new&Key-Pair-Id=key"


def inventory(*urls, viewer=None):
    result = ObjectRegistry(
        "10.1093/example",
        "oxfordacademic",
        "https://academic.oup.com/article/1",
        "html",
        True,
    )
    result.declare(
        [
            dict(
                kind="figure",
                anchor_key=f"#f{i}",
                caption=f"Caption {i}",
                url=url,
                figure_page_url=viewer,
            )
            for i, url in enumerate(urls, 1)
        ]
    )
    return result


def test_fresh_captured_figure_replaces_old_signature_without_changing_urls():
    source = inventory(OLD)
    old = source.asset_rows()[0]
    current = dict(old, url=NEW, download_url=NEW, path="/captured/figure.jpeg")
    article = source.for_article([], [current], [], "body")
    row = article.asset_rows()[0]
    assert row["object_id"] == old["object_id"] and row["caption"] == "Caption 1"
    assert row["path"] == current["path"]
    assert row["url"].endswith("figure.jpeg?Expires=1")
    assert row["download_url"].endswith("figure.jpeg?Expires=2")
    assert source.asset_rows()[0]["url"] == OLD
    assert current["url"] == NEW


@pytest.mark.parametrize(
    "other",
    [
        NEW.replace("figure.jpeg", "m_figure.jpeg"),
        NEW.replace("/paper/", "/other-paper/"),
        NEW + "&crop=left",
        NEW.replace("oup.silverchair-cdn.com", "elsewhere.example"),
    ],
)
def test_different_object_rendition_host_or_content_query_stays_separate(other):
    source = inventory(OLD, other)
    second = source.asset_rows()[1]
    result = source.for_article(
        [], [dict(second, path="/captured/figure.jpeg")], [], "body"
    )
    assert [r.get("path") for r in result.asset_rows()] == [
        None,
        "/captured/figure.jpeg",
    ]


def test_subpanels_share_viewer_but_keep_binary_object_identities():
    viewer = "https://academic.oup.com/article/figure/1"
    source = inventory(OLD, OLD.replace("figure.jpeg", "figure-b.jpeg"), viewer=viewer)
    acquired = [
        dict(
            r,
            url=r["url"].replace("Signature=old", "Signature=new"),
            path=f"/captured/{n}.jpeg",
        )
        for n, r in enumerate(source.asset_rows())
    ]
    result = source.for_article([], list(reversed(acquired)), [], "body")
    assert [r["path"] for r in result.asset_rows()] == [
        "/captured/0.jpeg",
        "/captured/1.jpeg",
    ]


def test_viewer_without_a_rendition_is_a_page_link():
    from paper_fetch.providers._oxfordacademic_html import extract_markdown

    url = "https://academic.oup.com/journal/article/1"
    viewer = "https://academic.oup.com/view-large/figure/123"
    html = f'<div class="widget-ArticleFulltext"><h2>Results</h2><div class="fig fig-section"><span class="fig-label">Fig. 1.</span><a href="{viewer}">View large</a></div></div>'
    result = extract_markdown(html, url, metadata={"doi": "10.1093/example"})
    assert f"[Fig. 1.]({viewer})" in result.markdown_text
    assert "![" not in result.markdown_text
    assert any(
        asset.get("figure_page_url") == viewer for asset in result.extracted_assets
    )
