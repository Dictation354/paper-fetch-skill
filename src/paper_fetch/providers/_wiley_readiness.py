"""Evidence for stopping Wiley's browser wait at an abstract view."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urldefrag, urlsplit

from ..publisher_identity import normalize_doi
from ..quality.html_signals import WILEY_DATALAYER_SCHEMA, load_provider_datalayer

WILEY_ABSTRACT_PROBE = """
  if (doi && !document.querySelector(
      ".article-section__full, [itemprop~='articleBody'], [property~='articleBody']"
  )) {
    const abstract = document.querySelector(
      ".article__body > .abstract-group .article-section__abstract"
    );
    const text = normalize(abstract?.textContent);
    if (text && abstract.querySelector("p")) {
      const scripts = Array.from(document.querySelectorAll("head script:not([src])"))
        .filter((script) => script.textContent.includes("adobeDataLayer"))
        .map((script) => script.outerHTML).join("");
      return {
        ready: false,
        wileyAbstract: {
          loaded: document.readyState !== "loading",
          url: location.href,
          citationDoi: document.querySelector("meta[name='citation_doi']")?.content,
          fullTextLinks: Array.from(document.querySelectorAll("a.go-to-full[href]"))
            .map((link) => link.href),
          scripts,
          text,
        },
      };
    }
  }
"""


def wiley_abstract_fingerprint(
    payload: Mapping[str, Any], *, doi: str, response_url: str | None
) -> tuple[str, str] | None:
    evidence = payload.get("wileyAbstract")
    if not isinstance(evidence, dict):
        return None
    url = urldefrag(evidence["url"]).url
    if (
        response_url is None
        or url != urldefrag(response_url).url
        or not evidence["loaded"]
        or normalize_doi(evidence.get("citationDoi")) != doi
    ):
        return None
    page = urlsplit(url)
    controls = (urlsplit(link) for link in evidence["fullTextLinks"])
    if not any(
        (link.scheme, link.netloc) == (page.scheme, page.netloc)
        and link.path.startswith("/doi/full/")
        and normalize_doi(link.path.removeprefix("/doi/full/")) == doi
        for link in controls
    ):
        return None
    datalayer = load_provider_datalayer(
        evidence["scripts"], WILEY_DATALAYER_SCHEMA, doi=doi
    )
    if (
        datalayer is not None
        and normalize_doi(datalayer.text("doi")) == doi
        and datalayer.lowered("item_access") == "no"
        and datalayer.lowered("format_viewed") == "abstract"
        and datalayer.lowered("page_tertiary_section") == "abs"
    ):
        return url, evidence["text"]
    return None
