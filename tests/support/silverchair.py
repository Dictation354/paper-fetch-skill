"""Run a publisher HTML fragment through the normal document and payload boundary."""

from paper_fetch.extraction.source_ledger import html_document
from paper_fetch.providers.browser_runtime.types import BrowserFetchedHtml
from paper_fetch.providers.browser_workflow.html_extraction import (
    _browser_workflow_html_payload,
)
from paper_fetch.source_snapshot import SourceInputs


def build_html_payload(client, html, source_url, metadata, *, allow_partial=False):
    from paper_fetch.extraction.html.signals import HtmlExtractionFailure

    response = BrowserFetchedHtml(
        source_url,
        source_url,
        html,
        200,
        {},
        None,
        "",
        {"browser_final_url": source_url},
    )
    with html_document(
        client.name, html, source_url, article_id=metadata.get("doi") or ""
    ) as sources:
        try:
            markdown, extraction = client.extract_markdown(
                html, source_url, metadata=metadata
            )
        except HtmlExtractionFailure as failure:
            if not allow_partial or not failure.partial_extraction:
                raise
            markdown, extraction = failure.partial_extraction
        return _browser_workflow_html_payload(
            client,
            response,
            markdown_text=markdown,
            extraction=extraction,
            fetcher="browser",
            inputs=SourceInputs(primary=html.encode(), sources=sources),
        )


def html_inventory(client, html, source_url, *, asset_profile):
    """Inspect the inventory from the publisher's normal full-text entry point."""
    payload = build_html_payload(client, html, source_url, {}, allow_partial=True)
    return client.inventory_for_profile(payload.content, asset_profile)


def public_cdn_link(source_url: str) -> str:
    """The captured articles expose a public path and expiry plus two private query fields."""
    from urllib.parse import parse_qsl, urlsplit

    url = urlsplit(source_url)
    assert url.scheme == "https" and url.hostname.endswith(".silverchair-cdn.com")
    fields = parse_qsl(url.query, keep_blank_values=True)
    assert [k for k, v in fields] == ["Expires", "Signature", "Key-Pair-Id"]
    assert all(value for _, value in fields) and fields[0][1].isdecimal()
    return url._replace(query="Expires=" + fields[0][1]).geturl()
