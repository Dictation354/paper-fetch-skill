from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from paper_fetch.providers._registry import provider_bundle
from paper_fetch.providers.base import (
    ProviderContent,
    ProviderFailure,
    RawFulltextPayload,
)
from paper_fetch.providers.browser_runtime.types import BrowserRuntimeFailure
from paper_fetch.providers.browser_workflow.shared import default_browser_workflow_deps
from paper_fetch.providers.essoar import EssoarClient
from paper_fetch.publisher_identity import ordered_provider_candidate_evidence
from paper_fetch.runtime import RuntimeContext

DOI = "10.22541/essoar.15006320/v1"
LANDING = "https://essopenarchive.org/doi/full/" + DOI
PDF = LANDING.replace("/full/", "/pdf/")


@pytest.mark.parametrize("doi", [DOI, "10.1002/essoar.10501234.1"])
def test_essoar_precedes_publisher_metadata(doi):
    assert {
        item.provider
        for item in ordered_provider_candidate_evidence(doi=doi, publishers=["Wiley"])
    } == {"essoar"}
    assert (
        ordered_provider_candidate_evidence(
            doi="10.1002/example", publishers=["Wiley"]
        )[0].provider
        == "wiley"
    )


@pytest.mark.parametrize("case", ["versioned", "wrong_version", "challenge"])
def test_essoar_fetches_only_versioned_browser_pdf(monkeypatch, case):
    observed = DOI.replace("/v1", "/v2") if case == "wrong_version" else DOI
    landing = SimpleNamespace(
        final_url=LANDING,
        browser_context_seed={"browser_final_url": LANDING},
        html=f'<meta name="citation_doi" content="{observed}"><meta name="citation_pdf_url" content="{PDF}"><article><h1>Title</h1><a href="/supplement.pdf">Supplement</a></article>',
    )
    browser = Mock(return_value=landing)
    if case == "challenge":
        browser.side_effect = BrowserRuntimeFailure(
            "cloudflare_challenge", "Verification pending"
        )
    download = Mock(
        return_value=RawFulltextPayload(
            provider="essoar",
            content=ProviderContent(
                route_kind="pdf_fallback",
                source_url=PDF,
                content_type="application/pdf",
                body=b"%PDF-",
            ),
        )
    )
    monkeypatch.setattr(
        "paper_fetch.providers.browser_workflow.pdf_fallback.fetch_seeded_browser_pdf_payload",
        download,
    )
    deps = replace(
        default_browser_workflow_deps(),
        load_runtime_config=Mock(),
        ensure_runtime_ready=Mock(),
        fetch_html_with_browser=browser,
    )
    client = EssoarClient(None, {}, deps)
    with RuntimeContext(env={}) as context:
        if case == "versioned":
            raw = client.fetch_raw_fulltext(DOI, {}, context=context)
            assert raw.content.route_name == "browser_pdf"
            assert download.call_args.kwargs["pdf_candidates"] == [
                PDF + "?redirectToLatest=false"
            ]
            assert (
                download.call_args.kwargs["browser_context_seed"]
                == landing.browser_context_seed
            )
            assert provider_bundle("essoar").browser_pdf_mode == "browser"
        else:
            with pytest.raises(ProviderFailure) as failure:
                client.fetch_raw_fulltext(DOI, {}, context=context)
            assert failure.value.code == (
                "identity_mismatch" if case == "wrong_version" else "no_access"
            )
            if case == "challenge":
                assert (
                    failure.value.diagnostics.error_category == "cloudflare_challenge"
                )
            download.assert_not_called()
