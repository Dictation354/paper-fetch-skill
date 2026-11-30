"""Publish files crossing both former byte limits through the asset downloader."""

import hashlib
from pathlib import Path

from paper_fetch.asset_budget import AssetBudget
from paper_fetch.extraction.html.assets import (
    SUPPLEMENTARY_KIND,
    AssetDownloadOptions,
    download_assets,
)
from paper_fetch.http import HttpTransport
from tests.support.asset_budget import _FakeStreamResponse


def test_streams_all_files_past_former_limits(tmp_path, monkeypatch):
    large = b"x" * (33 * 1024 * 1024)
    tail = b"last attachment"
    files = [large] * 8 + [tail]
    urls = [f"https://assets.example/file-{i}.bin" for i in range(len(files))]
    transport = HttpTransport()
    budget = AssetBudget()

    def respond(request, *, timeout):
        index = urls.index(request.full_url)
        headers = {"content-type": "application/octet-stream"}
        if index % 2 == 0:
            headers["content-length"] = str(len(files[index]))
        response = _FakeStreamResponse(files[index], headers=headers)
        response._paper_fetch_final_url = urls[index]
        return response

    monkeypatch.setattr(transport, "_perform_request", respond)
    result = download_assets(
        SUPPLEMENTARY_KIND,
        transport,
        article_id="10.5555/large",
        assets=[{"kind": "supplementary", "url": url} for url in urls],
        output_dir=tmp_path,
        user_agent="test",
        asset_profile="all",
        options=AssetDownloadOptions(asset_budget=budget, asset_download_concurrency=1),
    )
    assert not result["asset_failures"], result
    assert len(result["assets"]) == len(files)
    for asset, expected in zip(result["assets"], files, strict=True):
        path = Path(asset["path"])
        assert path.stat().st_size == asset["downloaded_bytes"] == len(expected)
        with path.open("rb") as saved:
            assert (
                hashlib.file_digest(saved, "sha256").digest()
                == hashlib.sha256(expected).digest()
            )
    assert budget.snapshot()["retained_bytes"] == sum(map(len, files))
    assert not list(tmp_path.rglob("*.part"))
