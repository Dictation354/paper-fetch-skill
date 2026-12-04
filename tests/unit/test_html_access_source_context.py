from html import escape

import pytest

from paper_fetch.quality.access_boundary import (
    confirmed_paywall,
    html_paywall_diagnostics,
)
from paper_fetch.quality.html_availability import assess_html_fulltext_availability
from paper_fetch.quality.html_signals import looks_like_abstract_redirect

DOI = "10.1000/target"
URL = "https://example.test/doi/full/" + DOI
HEAD = f'<meta name="citation_doi" content="{DOI}">'
BODY = (
    "<article><h1>How participants get access</h1>"
    '<section class="abstract"><p>We evaluate how patients check access.</p></section>'
    '<section itemprop="articleBody"><h2>Institutional access in the study</h2>'
    "<p>"
    + "Participants reported how they purchase access for the study. "
    * 18
    + "</p>"
    "<blockquote><p>You do not have access to this article.</p></blockquote>"
    "<figure><figcaption>Check access in each group.</figcaption></figure></section></article>"
)
GATE = '<div class="paywall" aria-modal="true"><p>You do not have access to this article.</p></div>'


def _assess(html, provider="generic", url=URL):
    return assess_html_fulltext_availability(
        "",
        {"doi": DOI},
        html_text=HEAD + html,
        provider=provider,
        requested_url=URL,
        final_url=url,
    )


@pytest.mark.parametrize(
    "extra",
    [
        f"<div hidden>{GATE}</div>",
        f'<div style="visibility: hidden">{GATE}</div>',
        f'<div data-doi="10.1000/other">{GATE}</div>',
        '<div data-doi="10.1000/other"><div class="accessDenialWidget"></div></div>',
        '<div class="accessDenialWidget" aria-hidden="true"></div>',
        "<article><p>The test showed respondents <span>You do not have access to this article.</span> and collected their responses.</p></article>",
        '<div data-article-access="unrestricted" data-article-access-type="limited-edition"></div>',
        '<div class="paywall" aria-modal="true"><span hidden>Get access</span></div>',
    ],
)
def test_fulltext_ignores_unowned_or_hidden_access_evidence(extra):
    diagnostics = _assess(BODY + extra)
    assert diagnostics.accepted
    assert not diagnostics.confirmed_article_paywall


def test_visible_overlay_confirms_paywall_even_with_body():
    diagnostics = _assess(BODY + GATE)
    assert not diagnostics.accepted
    assert diagnostics.confirmed_article_paywall["doi"] == DOI


def test_complete_independent_refusal_identifies_the_article_gate():
    html = HEAD + "<h1>Example</h1><p>You do not have access to this article.</p>"
    assert confirmed_paywall(
        html_paywall_diagnostics(html, metadata={"doi": DOI}, source_url=URL)
    )


@pytest.mark.parametrize(
    "url",
    [
        URL + "?target=/doi/abs/10.1000/target#access",
        URL + "/access",
        URL + "/abstract",
        URL.replace("/full/", "/full/") + "?link=/article/access",
    ],
)
def test_access_url_words_outside_route_do_not_block(url):
    assert _assess(BODY, url=url).accepted


def test_abstract_redirect_requires_real_route_path():
    assert looks_like_abstract_redirect(
        URL, URL.replace("/full/", "/abs/") + "?target=/full/"
    )
    assert not looks_like_abstract_redirect(URL, URL + "?target=/doi/abs/")
    assert not looks_like_abstract_redirect(URL + "/doi/abs/", URL + "#/doi/abs/")
    assert not looks_like_abstract_redirect(URL + "?from=/doi/full/", URL + "/abs/")


@pytest.mark.parametrize(
    "provider,script",
    [
        (
            "science",
            'AAASdataLayer={"page":{"pageInfo":{"DOI":"%s","pageType":"journal-article-denial"}}};',
        ),
        (
            "pnas",
            'PNASdataLayer={"page":{"pageInfo":{"DOI":"%s"},"attributes":{"accessType":"Paywall","freeAccess":"no"}},"user":{"access":"no"}};',
        ),
        (
            "wiley",
            'window.adobeDataLayer.push({"content":{"item":{"doi":"%s","access":"no"}}});',
        ),
    ],
)
def test_data_layer_requires_executable_visible_script_for_requested_article(
    provider, script
):
    valid = script % DOI
    decoys = (
        f"<template><script>{valid}</script></template>"
        f"<div hidden><script>{valid}</script></div>"
        f'<script type="text/plain">{valid}</script>'
        f"<script>/* {valid} */ const example = `{valid}`;</script>"
        f"<script>{script % '10.1000/other'}</script>"
        f"<article><pre>{escape(valid)}<script>{valid}</script></pre></article>"
    )
    assert _assess(decoys + BODY, provider).accepted
    assert _assess(
        decoys + f"<script>{valid}</script>" + BODY, provider
    ).blocking_fallback_signals
