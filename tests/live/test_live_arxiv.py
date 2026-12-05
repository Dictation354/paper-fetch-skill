"""Serial CLI acceptance for official arXiv browser pages and files."""

import json
import os
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from paper_fetch.browser_runtime_policy import selected_backend
from paper_fetch.cli import main
from paper_fetch.http import HttpTransport
from paper_fetch.providers._arxiv_browser import ArxivBrowser

pytestmark = [
    pytest.mark.browser,
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("PAPER_FETCH_RUN_LIVE") != "1",
        reason="explicit live acceptance only",
    ),
]


@pytest.mark.parametrize(
    "version,profile", [("2605.06663v1", "body"), ("2606.00587v2", "all")]
)
def test_arxiv_pages_and_local_files(version, profile, tmp_path, monkeypatch, capsys):
    output = Path(os.environ.get("PAPER_FETCH_LIVE_ARTIFACT_DIR", tmp_path)) / version
    output.mkdir(parents=True, exist_ok=False)
    ordinary = []
    browser_urls = []
    original_page = ArxivBrowser._page

    def observe_page(self, url, *, config):
        browser_urls.append(url)
        return original_page(self, url, config=config)

    monkeypatch.setattr(ArxivBrowser, "_page", observe_page)

    def guard(original):
        def guarded(self, method, url, *args, **kwargs):
            host = urlsplit(url).hostname or ""
            if host == "arxiv.org" or host.endswith(".arxiv.org"):
                ordinary.append(url)
            return original(self, method, url, *args, **kwargs)

        return guarded

    for method in ("request", "stream_to_file"):
        monkeypatch.setattr(
            HttpTransport, method, guard(getattr(HttpTransport, method))
        )
    started = time.monotonic()
    status = main(
        [
            "fetch",
            "--query",
            version,
            "--asset-profile",
            profile,
            "--artifact-mode",
            "all",
            "--require-local-body-assets",
            "--format",
            "both",
            "--output-dir",
            str(output),
        ]
    )
    elapsed = time.monotonic() - started
    receipt = json.loads(capsys.readouterr().out)
    (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False))
    paths = [urlsplit(url).path for url in browser_urls]
    http_paths = [urlsplit(url).path for url in ordinary]
    assert not any(
        urlsplit(url).path == "/api/query" for url in ordinary + browser_urls
    )
    assert paths.count(f"/abs/{version}") == 1
    assert f"/html/{version}" in paths
    assert f"/e-print/{version}" in paths + http_paths
    assert (f"/src/{version}/anc" in paths) == (profile == "all")
    assert (f"/src/{version}/anc/supplementary_material.pdf" in paths) == (
        profile == "all"
    )
    assert all(
        path == f"/e-print/{version}" or path.startswith(f"/html/{version}/")
        for path in http_paths
    ), http_paths
    assert (
        status == 0
        and receipt["target_satisfied"]
        and receipt["acceptance"]["has_fulltext"]
    )
    assert (
        receipt["acquisition"]["route"] == "browser_html"
        and receipt["source"] == "arxiv_html"
    )
    article = json.loads(Path(receipt["output_paths"][0]).read_text())["article"]
    assets = article["assets"]
    assert assets and all(
        Path(asset["path"]).is_file() and Path(asset["path"]).stat().st_size
        for asset in assets
    )
    assert "Introduction" in Path(receipt["body_path"]).read_text()
    supplements = [
        asset["source_path"] for asset in assets if asset["kind"] == "supplementary"
    ]
    assert supplements == (["supplementary_material.pdf"] if profile == "all" else [])
    backend = selected_backend(os.environ, provider="arxiv")
    diagnostics = json.loads(Path(receipt["diagnostic_paths"][0]).read_text())
    metadata = diagnostics["diagnostics"]["arxiv_optional_metadata"]
    assert metadata["browser_backend"] == backend and metadata["result"] == "merged"
    report = dict(
        backend=backend,
        route=receipt["acquisition"]["route"],
        status=receipt["status"],
        overall=receipt["acceptance"]["overall"],
        elapsed_seconds=round(elapsed, 3),
        local=len(assets),
        supplements=supplements,
        atom_requests=0,
        browser_paths=paths,
        http_paths=http_paths,
    )
    (output / "live-acceptance.json").write_text(json.dumps(report, indent=2))
