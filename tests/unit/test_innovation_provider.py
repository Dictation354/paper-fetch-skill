import json
from unittest.mock import Mock

import pytest

from paper_fetch.http import RequestFailure
from paper_fetch.provider_catalog import acquisition_for_provider_route
from paper_fetch.providers.base import ProviderFailure
from paper_fetch.providers.innovation import InnovationClient
from paper_fetch.publisher_identity import ordered_provider_candidate_evidence

DOI = "10.59717/j.xinn-geo.2024.100058"
URL = "https://www.the-innovation.org/article/doi/" + DOI


def landing(doi=DOI):
    return {
        "url": URL,
        "headers": {},
        "body": (
            f'<input id="articleDoi" value="{doi}"><input id="articleId" value="abc">'
            '<div id="Abstract"><div class="article-abstract">Publisher abstract.</div></div>'
            '<div id="FullText"><img src="loading.gif"></div>'
        ).encode(),
    }


def test_local_requirements():
    result = InnovationClient(Mock(), {}).probe_status()
    assert result.available and result.status == "ready"
    assert [check.to_dict()["name"] for check in result.checks] == [
        "local_requirements"
    ]


def test_official_routes_and_elsevier_journal():
    assert [
        (item.provider, item.signal)
        for item in ordered_provider_candidate_evidence(doi=DOI, landing_urls=[URL])
    ] == [("innovation", "domain")]
    legacy = "10.1016/j.xinn.2020.100001"
    assert [
        (item.provider, item.signal)
        for item in ordered_provider_candidate_evidence(
            doi=legacy, publishers=["The Innovation"]
        )
    ] == [("elsevier", "doi")]
    assert [
        (item.provider, item.signal)
        for item in ordered_provider_candidate_evidence(
            doi=legacy, landing_urls=[URL.replace(DOI, legacy)]
        )
    ] == [("elsevier", "domain")]
    route = acquisition_for_provider_route("innovation", "official_html")
    assert (route.transport, route.representation) == ("http", "html")


def test_mismatched_doi_stops_before_post():
    transport = Mock()
    transport.request.return_value = landing("10.59717/j.xinn-other.123")
    with pytest.raises(ProviderFailure) as failure:
        InnovationClient(transport, {}).fetch_result(DOI, {}, None)
    assert failure.value.code == "identity_mismatch"
    assert transport.request.call_count == 1


def test_explicit_denial_takes_precedence_over_html():
    transport = Mock()
    transport.request.side_effect = [
        landing(),
        {
            "body": json.dumps(
                {"access": False, "htmlContent": "<section>private</section>"}
            ).encode()
        },
    ]
    result = InnovationClient(transport, {}).fetch_result(DOI, {}, None)
    assert not result.article.quality.has_fulltext
    assert result.article.metadata.abstract == "Publisher abstract."
    assert (
        result.content.diagnostics["confirmed_article_paywall"]["basis"]
        == "access=false"
    )
    request = transport.request.call_args
    assert request.args == (
        "POST",
        "https://www.the-innovation.org/data/article/html-content",
    )
    assert request.kwargs["query"] == {"articleId": "abc"}
    assert transport.request.call_count == 2


def test_http_denial_uses_existing_failure_code():
    transport = Mock()
    transport.request.side_effect = [landing(), RequestFailure(403, "Forbidden")]
    with pytest.raises(ProviderFailure) as failure:
        InnovationClient(transport, {}).fetch_result(DOI, {}, None)
    assert failure.value.code == "no_access"


def test_mathjax_source_text_and_currency_survive_rendering():
    text = r"Change in production ($ \overline{{\Delta NEP}_{(F-NF)}} $) costs $8.22 million."
    transport = Mock()
    transport.request.side_effect = [
        landing(),
        {
            "url": URL,
            "body": json.dumps(
                {"htmlContent": f'<section class="section1"><p>{text}</p></section>'}
            ).encode(),
        },
    ]
    result = InnovationClient(transport, {}).fetch_raw_fulltext(DOI, {})
    section = result.content.body_sections[0].text
    assert r"$\overline{{\Delta NEP}_{(F-NF)}}$" in section
    assert "8.22 million." in section
