from dataclasses import replace
from unittest.mock import Mock

from bs4 import BeautifulSoup

from paper_fetch.providers import _pdf_browser
from paper_fetch.providers._pdf_common import PdfFetchResult
from paper_fetch.providers.browser_runtime.types import BrowserRuntimeFailure
from paper_fetch.providers.browser_workflow.shared import default_browser_workflow_deps
from paper_fetch.providers.science import ScienceClient
from paper_fetch.reason_codes import BROWSER_PROFILE_EXTERNAL_OCCUPANCY


def test_occupied_profile_allows_independent_science_pdf(monkeypatch, tmp_path):
    doi = "10.1126/science.example"
    url = f"https://www.science.org/doi/pdf/{doi}"
    fetch_html = Mock(
        side_effect=BrowserRuntimeFailure(
            BROWSER_PROFILE_EXTERNAL_OCCUPANCY, "Native profile is occupied."
        )
    )
    warm = Mock(side_effect=AssertionError("occupied browser must not be opened again"))
    deps = replace(
        default_browser_workflow_deps(),
        ensure_runtime_ready=lambda runtime: None,
        fetch_html_with_browser=fetch_html,
        warm_browser_context=warm,
    )
    download = Mock(return_value=PdfFetchResult(url, url, b"%PDF-1.7", f"DOI: {doi}"))
    monkeypatch.setattr(_pdf_browser, "fetch_pdf_over_http", download)
    payload = ScienceClient(
        Mock(), {"XDG_DATA_HOME": str(tmp_path)}, deps=deps
    ).fetch_raw_fulltext(doi, {"doi": doi})
    assert payload.content.source_url == url
    assert any(
        event.code == BROWSER_PROFILE_EXTERNAL_OCCUPANCY for event in payload.trace
    )
    fetch_html.assert_called_once()
    download.assert_called_once()
    warm.assert_not_called()


def test_loaded_biblioentry_keeps_reference_and_external_doi():
    from paper_fetch.providers._science_html import reference_payload

    html = '<section id="bibliography"><div class="biblioentry"><div class="label">1</div><div class="citation-content">A. Author. Title (2024).</div><div class="external-links"><a href="https://doi.org/10.1234/example">Crossref</a></div></div></section>'
    result = reference_payload(
        BeautifulSoup(html, "lxml"), "https://www.science.org/doi/10.1126/example"
    )
    assert len(result["references"]) == 1
    assert result["references"][0]["doi"] == "10.1234/example"
    assert "A. Author. Title (2024)." in result["references"][0]["raw"]
