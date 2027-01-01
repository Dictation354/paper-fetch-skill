"""Exercise the cookie-aware Springer table requests over local HTTP."""

from threading import Barrier, Lock
from urllib.parse import urlsplit

from paper_fetch.extraction.html.assets import requester
from paper_fetch.extraction.source_ledger import Resource
from paper_fetch.http import HttpTransport
from paper_fetch.providers import html_springer_nature
from paper_fetch.providers._springer_markdown import extract_html_payload
from paper_fetch.providers.springer import SpringerClient
from paper_fetch.runtime import RuntimeContext
from paper_fetch.source_snapshot import SourceInputs
from tests.support.local_http import local_responses as local_responses


def test_table_pages_overlap_and_duplicate_links_reuse_the_response(
    local_responses, monkeypatch
):
    barrier = Barrier(2, timeout=3)
    lock = Lock()
    started = []

    def publish(path, _headers):
        number = path.rsplit("/", 1)[-1]
        with lock:
            started.append(number)
            attempt = started.count(number)
        if attempt == 1:
            barrier.wait()
        return (
            200,
            {"Content-Type": "text/html"},
            f"<table><tr><th>Column</th></tr><tr><td>Value {number}</td></tr></table>"
            f'<div class="c-article-table-footer">Note {number}</div>'.encode(),
        )

    site = local_responses(publish)
    original_validate = requester._validated_http_url

    def validate(url, **kwargs):
        if url.startswith(site + "/"):
            return urlsplit(url)
        return original_validate(url, **kwargs)

    monkeypatch.setattr(requester, "_validated_http_url", validate)
    monkeypatch.setattr(
        html_springer_nature,
        "is_springer_nature_url",
        lambda url: url.startswith(site + "/"),
    )
    transport = HttpTransport(per_host_concurrency=2)
    article = "/article/10.1007/example"
    html = f"""
    <article><div class="c-article-body"><div class="main-content">
      <section data-title="Results"><h2>Results</h2>
        <div class="c-article-section__content">
          <div class="c-article-table"><figure><figcaption>Table 1. First</figcaption>
            <a href="{article}/tables/1">Full size table</a></figure></div>
          <p>Between the tables</p>
          <div data-test="inline-table"><figure><figcaption>Table 2. Second</figcaption>
            <a data-test="table-link" href="{article}/tables/2">Full size table</a></figure></div>
          <div data-test="inline-table"><figure><figcaption>Table 3. Repeated</figcaption>
            <a data-test="table-link" href="{article}/tables/1#caption">Full size table</a></figure></div>
          <div data-test="inline-table"><figure><figcaption>Table 4. Foreign</figcaption>
            <a data-test="table-link" href="/article/10.1007/foreign/tables/4">Full size table</a></figure></div>
        </div>
      </section>
    </div></div></article>
    """
    url = site + article
    inputs = SourceInputs(primary=html.encode())
    inputs.sources.add(Resource("primary", "html", inputs.primary, url))
    try:
        with (
            RuntimeContext(transport=transport, env={}) as context,
            inputs.sources.extract("springer", "10.1007/example", "direct_html"),
        ):
            prepared, warnings, _ = SpringerClient(
                transport, {}
            )._prepare_html_with_inline_tables(
                html, url, context=context, inputs=inputs
            )
            output = extract_html_payload(html, url, prepared=prepared)["markdown_text"]
    finally:
        transport.close()

    assert sorted(started) == ["1", "2"]
    assert len(inputs.resources) == 2
    assert len(warnings) == 1 and "Table 4." in warnings[0]
    assert (
        output.index("Note 1")
        < output.index("Between the tables")
        < output.index("Note 2")
    )
    assert output.count("Value 1") == 2 and output.count("Note 1") == 2
