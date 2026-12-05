"""Replay Oxford's direct and browser asset requests through a local server."""

from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

import pytest
from filelock import FileLock

from paper_fetch.http import HttpTransport
from paper_fetch.http.url_policy import SafeRemoteUrlPolicy, ValidatedRemoteUrl
from paper_fetch.providers.browser_runtime.profile import PROFILE_LOCK_FILENAME
from paper_fetch.providers.oxfordacademic import OxfordAcademicClient
from tests.support._atypon_browser_workflow_provider_support import png_header
from tests.support.offline_chromium import prepared_executable
from tests.support.oxford_html import build_oxford_html_payload

DOI = "10.1093/example"
SIGNATURE = "Expires=42&Signature=A%2FB%2B%3D&Key-Pair-Id=official"
PNG = png_header(640, 480) + b"Oxford replay figure"
SUPPLEMENT = b"PK\x03\x04Oxford replay attachment"


@pytest.mark.browser
@pytest.mark.usefixtures("chromium_policy")
def test_oxford_browser_asset_recovery_follows_only_official_hops(tmp_path):
    env = {
        "PAPER_FETCH_BROWSER_BINARY_PATH": str(prepared_executable()),
        "PAPER_FETCH_BROWSER_PROFILE_DIR": str(tmp_path / "profile"),
    }
    requests = Counter()
    checked_hosts = []

    class Publisher(BaseHTTPRequestHandler):
        def do_GET(self):
            browser = self.headers["User-Agent"] != client.user_agent
            requests[self.path, browser] += 1
            path = urlsplit(self.path).path
            if path == "/direct.png" or path == "/figure.png" and browser:
                status, mime, body = 200, "image/png", PNG
            elif path == "/supplement.zip" and browser:
                status, mime, body = 302, "text/plain", b""
            elif path == "/official.zip" and browser:
                status, mime, body = 200, "application/zip", SUPPLEMENT
            elif path == "/external.zip" and browser:
                status, mime, body = 302, "text/plain", b""
            elif path == "/denied.zip":
                status, mime, body = 403, "text/html", b"<title>403 Forbidden</title>"
            elif path == "/limited.zip":
                status, mime, body = 429, "text/plain", b"Rate limit"
            else:
                status, mime, body = (
                    403,
                    "text/html",
                    b"<title>Just a moment...</title>",
                )
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            if path == "/supplement.zip" and browser:
                self.send_header(
                    "Location",
                    f"https://oup.silverchair-cdn.com/official.zip?{SIGNATURE}",
                )
            if path == "/external.zip" and browser:
                self.send_header("Location", "https://external.example/unowned.zip")
            if status == 429:
                self.send_header("Retry-After", "60")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Publisher) as server:
        base = f"http://127.0.0.1:{server.server_port}"

        class ReplayPolicy(SafeRemoteUrlPolicy):
            def validate(
                self, url, *, allowed_hosts=None, previous_url=None, resolve_dns=True
            ):
                if allowed_hosts:
                    logical = url.replace(base, "https://academic.oup.com", 1)
                    validated = super().validate(
                        logical, allowed_hosts=allowed_hosts, resolve_dns=False
                    )
                    checked_hosts.append(validated.host)
                    link = urlsplit(logical)
                    url = f"{base}{link.path}" + (
                        f"?{link.query}" if link.query else ""
                    )
                assert url.startswith(base + "/")
                return ValidatedRemoteUrl(url, "http", "127.0.0.1", server.server_port)

        from paper_fetch.http.transport import HttpTransportOptions

        transport = HttpTransport(
            options=HttpTransportOptions(remote_url_policy=ReplayPolicy())
        )
        client = OxfordAcademicClient(transport, env)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            figures = "".join(
                f'<div class="fig fig-section" id="f{i}"><figure>'
                f'<div class="graphic-wrap"><img src="/{name}"></div>'
                f"<figcaption>Figure {i}. Caption {i}.</figcaption></figure></div>"
                for i, name in enumerate(
                    ("direct.png", f"figure.png?{SIGNATURE.replace('&', '&amp;')}"), 1
                )
            )
            supplements = "".join(
                f'<div class="dataSuppLink"><a href="/{name}.zip">'
                f"Supplementary {name}</a></div>"
                for name in ("supplement", "external", "denied", "limited")
            )
            payload = build_oxford_html_payload(
                f"<article><h2>Results</h2><p>{'Body evidence. ' * 50}</p>"
                f"{figures}{supplements}<p>Closing evidence.</p></article>",
                base + "/article",
                DOI,
            )
            result = client.download_related_assets(
                DOI, {}, payload, tmp_path, asset_profile="all"
            )
        finally:
            server.shutdown()
            thread.join(5)

    expected_figure = f"/figure.png?{SIGNATURE}"
    assert requests["/direct.png", False] == 1
    assert requests["/direct.png", True] == 0
    assert requests[expected_figure, False] == requests[expected_figure, True] == 1
    assert requests["/supplement.zip", False] == requests["/supplement.zip", True] == 1
    assert requests[f"/official.zip?{SIGNATURE}", True] == 1
    assert requests["/external.zip", True] == 1
    assert requests["/unowned.zip", True] == 0
    assert requests["/denied.zip", True] == requests["/limited.zip", True] == 0
    assert "oup.silverchair-cdn.com" in checked_hosts
    lock_path = tmp_path / "profile" / "chromium" / PROFILE_LOCK_FILENAME
    with FileLock(str(lock_path)).acquire(timeout=0):
        pass
    article = client.to_article_model(
        {"doi": DOI},
        payload,
        downloaded_assets=result["assets"],
        asset_failures=result["asset_failures"],
    )
    files = [
        (asset.anchor_key, Path(asset.path).read_bytes())
        for asset in article.assets
        if asset.path
    ]
    assert len(files) == 3
    assert [body for _, body in files] == [PNG, PNG, SUPPLEMENT]
    assert files[0][0] != files[1][0]
    failed = {urlsplit(row["source_url"]).path: row for row in result["asset_failures"]}
    assert "outside the route allowlist" in failed["/external.zip"]["reason"]
    assert failed["/denied.zip"]["status"] == 403
    assert failed["/limited.zip"]["status"] == 429
