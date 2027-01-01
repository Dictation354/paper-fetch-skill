"""Offline acquisition replay; real source parsing and final model assembly."""

import json
from dataclasses import replace
from types import MethodType
from unittest.mock import Mock

from paper_fetch.providers._payloads import build_provider_payload
from paper_fetch.providers.browser_runtime.types import (
    BrowserFetchedHtml,
    BrowserRuntimeConfig,
)
from paper_fetch.providers.crossref import CrossrefClient
from paper_fetch.providers.elsevier import ElsevierClient
from paper_fetch.runtime import RuntimeContext
from paper_fetch.workflow.session_cache import CROSSREF_METADATA_KEY
from tests.support.transport import RecordedStreamTransport


def build_elsevier_article(xml_body, *, assets=None, metadata=None):
    article_metadata = {
        "doi": "10.1016/test",
        "title": "Elsevier Markdown Example",
        **(metadata or {}),
    }
    raw = build_provider_payload(
        provider="elsevier",
        route_kind="xml",
        source_url="https://api.elsevier.com/content/article/doi/"
        + article_metadata["doi"],
        content_type="text/xml",
        body=xml_body,
    )
    client = ElsevierClient(None, {})
    if assets:
        # Simulated transfer responses carry the identities of the requested rows.
        client._ensure_xml_structure(article_metadata, raw, None)
        requests = raw.content.extracted_assets
        assets = [
            {
                **next(
                    (
                        row
                        for row in requests
                        if row.get("source_ref") == asset["source_ref"]
                    ),
                    {},
                ),
                **asset,
            }
            for asset in assets
        ]
    return client.to_article_model(article_metadata, raw, downloaded_assets=assets)


def build_elsevier_markdown(xml_body, *, assets=None, metadata=None):
    article = build_elsevier_article(xml_body, assets=assets, metadata=metadata)
    return article.to_ai_markdown(max_tokens="full_text", asset_profile="all")


class ReplayTransport(RecordedStreamTransport):
    def __init__(self, xml_body):
        self.xml_body = xml_body

    def request(self, method, url, **kwargs):
        if url.startswith("https://api.elsevier.com/content/article/"):
            return {
                "url": url,
                "body": self.xml_body,
                "headers": {"content-type": "text/xml"},
                "status_code": 200,
            }
        if url == "https://api.crossref.org/works":
            message = {"items": []}
        elif url.startswith("https://api.crossref.org/works/"):
            from urllib.parse import unquote

            message = {"DOI": unquote(url.split("/works/", 1)[1])}
        else:
            raise AssertionError(f"Unexpected replay request: {url}")
        return {
            "url": url,
            "body": json.dumps({"message": message}).encode(),
            "headers": {"content-type": "application/json"},
            "status_code": 200,
        }


def replay_route(
    *, route, metadata, html_text, xml_body, output_dir, parent_crossref=None
):
    transport = ReplayTransport(xml_body)
    env = {"ELSEVIER_API_KEY": "replay"} if route == "xml" else {}
    client = ElsevierClient(transport, env)
    context = RuntimeContext(
        env={},
        transport=transport,
        download_dir=output_dir,
        clients={"crossref": CrossrefClient(transport, {})},
    )
    context.initialize_deadline(120)
    if parent_crossref is not None:
        context.set_session_cache(
            (CROSSREF_METADATA_KEY, metadata["doi"]), parent_crossref
        )
    url = metadata["landing_page_url"]
    browser = Mock(
        return_value=BrowserFetchedHtml(
            url, url, html_text, 200, {}, metadata["title"], "", {}
        )
    )
    client.deps = replace(
        client.deps,
        load_runtime_config=lambda *a, **k: BrowserRuntimeConfig(
            provider="elsevier",
            doi=metadata["doi"],
            artifact_dir=output_dir,
            headless=True,
            user_agent=None,
        ),
        ensure_runtime_ready=lambda config: None,
        fetch_html_with_browser=browser,
    )

    def discover(
        self, doi, metadata, raw_payload, output_dir, *, asset_profile, context
    ):
        assets = self.inventory_for_profile(raw_payload.content, asset_profile)
        return {"assets": assets, "asset_failures": []}

    client.download_related_assets = MethodType(discover, client)
    try:
        result = client.fetch_result(
            metadata["doi"], metadata, output_dir, asset_profile="all", context=context
        )
        assert browser.call_count == (1 if route == "html" else 0)
        return result
    finally:
        context.close()
