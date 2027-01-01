"""Exercise media candidates through the same article entry as browser fetches."""

from bs4 import BeautifulSoup

from paper_fetch.extraction.html.assets import filter_assets_for_profile
from paper_fetch.providers.atypon_browser_workflow.markdown import (
    extract_atypon_browser_workflow_markdown,
)


def asset_fragment_page(provider: str, html: str) -> str:
    """Place a unit fragment in the provider's ordinary article column."""
    soup = BeautifulSoup(html, "lxml")
    selector = {
        "ams": "#contentRoot, #articleBody, .component-content-html",
        "pnas": "#bodymatter, .article__body",
        "science": "#bodymatter",
        "wiley": ".article-section__full",
        "tandf": ".hlFld-Fulltext",
    }[provider]
    root = soup.select_one(selector)
    if not root:
        root = soup.article or soup.body
        if provider == "ams":
            root["id"] = "articleBody"
        elif provider in {"science", "pnas", "wiley"}:
            region = soup.new_tag("section")
            if provider == "wiley":
                region["class"] = ["article-section__full"]
            else:
                region["id"] = "bodymatter"
            for n in list(root.contents):
                region.append(n.extract())
            root.append(region)
            root = region
        else:
            root["class"] = ["hlFld-Fulltext"]
    p = soup.new_tag("p")
    p.string = (
        "During the study, we measured atmospheric conditions at each station to quantify the seasonal cycle. "
        * 7
    )
    root.insert(0, p)
    return str(soup)


def fragment_assets(
    provider: str, html: str, source_url: str, *, asset_profile: str = "body"
):
    _, extraction = extract_atypon_browser_workflow_markdown(
        asset_fragment_page(provider, html),
        source_url,
        provider,
        metadata={"title": "Station observations"},
    )
    return filter_assets_for_profile(
        extraction["extracted_assets"], asset_profile=asset_profile
    )


def browser_payload(client, html: str, source_url: str, metadata):
    """Read the unmodified HTML before requesting downloads from the client."""
    from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
    from paper_fetch.runtime import RuntimeContext

    raw = RawFulltextPayload(
        provider=client.name,
        content=ProviderContent(
            route_kind="html",
            route_name="browser_html",
            source_url=source_url,
            content_type="text/html",
            body=html.encode(),
        ),
    )
    with RuntimeContext(env={}, asset_profile="body") as context:
        payload = client.ensure_html_markdown(raw, metadata, context=context)
    assert payload.content.markdown_text, payload.warnings
    return payload
