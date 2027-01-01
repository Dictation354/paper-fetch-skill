"""Real HTML extraction, candidate selection, bytes and final article assembly.

One captured figure is selected per article. Other candidate responses are
injected as missing; this is neither an all-assets nor a live-browser claim.
"""

import hashlib
import re
from pathlib import Path

import pytest

from paper_fetch.extraction.html._metadata import parse_html_metadata
from paper_fetch.extraction.html.assets import (
    FIGURE_KIND,
    AssetDownloadOptions,
    download_assets,
)
from paper_fetch.extraction.image_payloads import image_mime_type_from_bytes
from paper_fetch.providers.browser_workflow.asset_download import (
    plan_browser_asset_download,
)
from tests.golden_criteria import golden_criteria_asset, golden_criteria_sample_for_doi
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
from tests.support.acquired_article_assets import CLIENTS
from tests.support.acquired_publisher_inputs import _record, _response
from tests.support.representative_asset_bytes import NEW, OLD
from tests.support.silverchair import build_html_payload

CASES = [row for row in OLD + NEW if row[0] in CLIENTS] + [
    ("mdpi", "10.3390/math11030657", "figure-1.png")
]
CAPTION_ANCHORS = {
    "ams": "The boundary of the domain of interest is colored in red",
    "iop": "Core optical circuit for QT made up of three beam splitters",
    "pnas": "SARS-CoV-2 human challenge study",
    "aip": "Image of the ion pump with the adapter",
    "annualreviews": "Illustration of the vision of general shape-changing robots",
    "science": "Sensitivity of AGR to tropical MAT",
    "tandf": "Study region and data",
    "wiley": "emission and atmospheric",
    "acs": "Ideal QSPR model",
    "mdpi": "Trends of technical efficiency change of enterprises",
}


@pytest.mark.parametrize("case", CASES, ids=lambda row: row[0])
def test_original_article_figure_candidates_download_and_assembly(case, tmp_path):
    provider, doi, filename, *tokens = case
    sample = golden_criteria_sample_for_doi(doi)
    source_url = sample["source_url"]
    html = golden_criteria_asset(doi, "original.html").read_text()
    if not tokens:
        record, _ = _record(doi, "acquisition/" + filename)
        if record.get("source_input"):
            html = (
                Path(record["source_input"])
                if record["source_input"].startswith("tests/")
                else golden_criteria_asset(doi, record["source_input"])
            ).read_text()
    metadata = {
        "doi": doi,
        "title": parse_html_metadata(html, source_url)["title"],
        "landing_page_url": source_url,
    }
    transport = FixtureHtmlTransport({})
    client = CLIENTS[provider](transport, {})
    payload = build_html_payload(client, html, source_url, metadata)
    plan = plan_browser_asset_download(
        article_id=doi,
        output_dir=tmp_path,
        client=client,
        asset_profile="body",
        assets=payload.content.extracted_assets,
    )
    if tokens:
        token = tokens[0]
        selected = [asset for asset in plan.body_assets if token in str(asset)]
        assert len(selected) == 1
        asset = selected[0]
        url = next(
            str(asset[key])
            for key in (
                "url",
                "source_url",
                "original_url",
                "download_url",
                "preview_url",
            )
            if token in str(asset.get(key) or "")
        )
        body = golden_criteria_asset(doi, "body_assets/" + filename).read_bytes()
        response = http_response(url, body, image_mime_type_from_bytes(body))
    else:
        record, body = _record(doi, "acquisition/" + filename)
        url = record["requested_url"]
        selected = [asset for asset in plan.body_assets if url in asset.values()]
        assert len(selected) == 1
        asset = selected[0]
        response = _response(record, body)
    transport.responses[url] = response
    result = download_assets(
        FIGURE_KIND,
        transport,
        article_id=doi,
        assets=selected,
        output_dir=tmp_path,
        user_agent="offline replay",
        asset_profile="body",
        options=AssetDownloadOptions(
            candidate_builder=plan.candidate_builder,
            asset_download_concurrency=1,
            provider_name=provider,
        ),
    )
    assert not result["asset_failures"], result
    assert len(result["assets"]) == 1
    downloaded = result["assets"][0]
    path = Path(downloaded["path"])
    assert hashlib.sha256(path.read_bytes()).digest() == hashlib.sha256(body).digest()
    article = client.to_article_model(
        metadata, payload, downloaded_assets=result["assets"]
    )
    rendered = article.to_ai_markdown(
        include_refs="all", max_tokens="full_text", asset_profile="body"
    )
    assert article.quality.has_fulltext
    assert str(path) in rendered
    assert f"]({url})" not in rendered
    final = [item for item in article.assets if item.path == str(path)]
    assert len(final) == 1
    assert final[0].caption
    if provider in {"acs", "tandf"}:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "lxml")
        if provider == "acs":
            caption = soup.select_one(".fig-section .graphic-bottom")
            label = caption.select_one(".fig-label").get_text()
            first = f"**{label}**"
            second = caption.select_one(".fig-caption p").get_text()
        else:
            figure = soup.select_one(".figureView")
            legend = figure.select_one(".short-legend")
            label = legend.select_one(".captionLabel").get_text()
            # The label and the following text each own a space in this source.
            assert label.endswith(" ") and legend.get_text().startswith(label + " ")
            first = f"**{label.strip()}**" + legend.get_text().removeprefix(
                label.strip()
            )
            second = figure.select_one(".long-desc-content").get_text()
        assert downloaded["caption"] == first + "\n" + second
        assert final[0].caption == " ".join(first.split()) + "\n" + second
        assert rendered.count(first + "\n\n" + second) == 1
        assert rendered.count(second) == 1
    else:
        assert final[0].caption == downloaded.get("caption")
    anchor = CAPTION_ANCHORS[provider]
    if provider == "science":
        from bs4 import BeautifulSoup

        figure = BeautifulSoup(html, "lxml").select_one("figure figcaption")
        title = figure.select_one(".caption").get_text()
        assert (
            title
            == final[0].heading + " " + BeautifulSoup(final[0].title, "lxml").get_text()
        )
        assert "<sup>T</sup>" in str(figure.select_one(".caption"))
        assert "<sup>T</sup>" in final[0].title
        assert final[0].title == downloaded["title"]
        assert anchor in final[0].title
        assert rendered.count(f"**{final[0].heading}** {final[0].title}") == 1
    else:
        assert anchor in final[0].caption
    plain = re.sub(r"[\s*_]+", " ", rendered)
    assert anchor in plain
    assert any(call["url"] == url for call in transport.calls)
