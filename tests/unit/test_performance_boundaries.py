from unittest import mock

import pytest
from bs4 import BeautifulSoup

from paper_fetch.http import RequestCancelledError, RequestFailure
from paper_fetch.providers._payloads import build_provider_payload
from paper_fetch.providers.base import ProviderFailure
from paper_fetch.providers.browser_runtime import BrowserHtmlReadiness, html_fetcher
from paper_fetch.providers.browser_runtime import readiness as browser_readiness
from paper_fetch.providers.browser_workflow.fetchers import readiness
from paper_fetch.quality import access_boundary, html_availability
from paper_fetch.runtime import RuntimeContext
from tests.support._paper_fetch_support import RecordingTransport, http_response
from tests.support.arxiv_browser_replay import abstract_html, replay_client


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"html": "", "title": "", "url": "https://example.test"},
        {"html": "<html></html>", "title": 1, "url": "https://example.test"},
        {"html": "<html></html>", "title": "", "url": "https://other.test"},
    ],
)
def test_main_context_snapshot_invalid_result_uses_native_fallback(payload):
    page = mock.Mock(url="https://example.test")
    page.evaluate.return_value = payload
    assert html_fetcher._main_context_html_snapshot(page) is None


@pytest.mark.parametrize(
    "error", [RuntimeError("navigation"), RequestCancelledError("cancelled")]
)
def test_main_context_snapshot_capture_error_preserves_cancellation(error):
    page = mock.Mock(url="https://example.test")
    page.evaluate.side_effect = error
    if isinstance(error, RequestCancelledError):
        with pytest.raises(RequestCancelledError):
            html_fetcher._main_context_html_snapshot(page)
    else:
        assert html_fetcher._main_context_html_snapshot(page) is None


def test_aip_terminal_readiness_records_block_instead_of_timeout():
    page = mock.Mock()
    page.evaluate.return_value = {
        "ready": False,
        "blockingReason": "cloudflare_challenge",
    }
    trace = {}
    result = browser_readiness.wait_for_browser_html_readiness(
        page,
        publisher="aip",
        readiness=BrowserHtmlReadiness(wait_for_article_body=True),
        wait_seconds=5,
        timeout_ms=120000,
        request_started=readiness.time.monotonic(),
        runtime_context=None,
        candidate_trace=trace,
        readiness_timeout_seconds=90,
    )
    assert result.blocking_reason == "cloudflare_challenge"
    assert trace["dom_readiness_result"] == "blocked"
    page.wait_for_timeout.assert_not_called()


def test_transient_challenge_can_become_ready():
    page = mock.Mock()
    page.evaluate.side_effect = [
        {"ready": False},
        {"ready": True, "fingerprint": "body"},
        {"ready": True, "fingerprint": "body"},
    ]
    result = readiness.wait_for_atypon_body_dom_ready(page, "aip", timeout_seconds=90)
    assert result.ready and result.blocking_reason is None
    assert page.wait_for_timeout.call_count == 2


def test_readiness_propagates_cancellation():
    page = mock.Mock()
    with pytest.raises(RequestCancelledError):
        readiness.wait_for_atypon_body_dom_ready(
            page,
            "aip",
            timeout_seconds=90,
            cancel_check=mock.Mock(side_effect=RequestCancelledError("cancelled")),
        )
    page.evaluate.assert_not_called()


@pytest.mark.parametrize(
    "failure",
    [
        RequestCancelledError("cancelled"),
        RequestFailure(403, "Forbidden"),
        RequestFailure(402, "Payment Required"),
    ],
)
def test_abstract_metadata_propagates_cancellation_and_access_restriction(failure):
    version = "2605.06663v1"
    url = f"https://arxiv.org/abs/{version}"
    transport = RecordingTransport({("GET", url): failure})
    client = replay_client(transport, {})
    with pytest.raises(
        RequestCancelledError
        if isinstance(failure, RequestCancelledError)
        else ProviderFailure
    ):
        client.fetch_raw_fulltext(f"10.48550/arxiv.{version}", {})
    assert [call["url"] for call in transport.calls] == [url]


@pytest.mark.parametrize("successful", [True, False])
def test_fulltext_optional_metadata_preserves_content_and_records_fallback(
    monkeypatch, successful
):
    arxiv_id = "2605.06663v1"
    url = f"https://arxiv.org/abs/{arxiv_id}"
    response = (
        http_response(url, abstract_html(arxiv_id, title="API title"), "text/html")
        if successful
        else RequestFailure(None, "Timed out", error_category="timeout")
    )
    client = replay_client(RecordingTransport({("GET", url): response}), {})
    payload = build_provider_payload(
        provider="arxiv",
        route_kind="html",
        route_name="browser_html",
        source_url=f"https://arxiv.org/html/{arxiv_id}",
        content_type="text/html",
        body=b"<article>Original HTML</article>",
        markdown_text="Original body and references",
        diagnostics={"availability_diagnostics": {"accepted": True}},
        merged_metadata={
            "title": "HTML title",
            "arxiv_id": arxiv_id,
            "references": [{"text": "Reference"}],
        },
        extracted_assets=[{"url": "https://arxiv.org/html/figure.png"}],
    )
    monkeypatch.setattr(
        client, "_fetch_html_payload", lambda _metadata, browser: payload
    )
    with RuntimeContext(env={}) as context:
        result = client.fetch_raw_fulltext(
            f"10.48550/arxiv.{arxiv_id}", {}, context=context
        )
    assert result.content.body == b"<article>Original HTML</article>"
    assert result.content.markdown_text == "Original body and references"
    assert result.content.extracted_assets == [
        {"url": "https://arxiv.org/html/figure.png"}
    ]
    assert result.content.merged_metadata["title"] == (
        "API title" if successful else "HTML title"
    )
    assert result.content.merged_metadata["references"] == [{"text": "Reference"}]
    assert result.content.merged_metadata["arxiv_id"] == arxiv_id
    diagnostic = result.content.diagnostics["arxiv_optional_metadata"]
    assert diagnostic["result"] == ("merged" if successful else "fallback")
    assert diagnostic["elapsed_seconds"] >= 0
    assert bool(diagnostic["fallback_reason"]) is (not successful)


def test_paywall_analysis_cache_is_fetch_local_and_identity_sensitive(monkeypatch):
    html = '<meta name="citation_doi" content="10.1000/test"><div class="paywall"><p>Purchase access to this article</p></div>'
    detector = mock.Mock(wraps=access_boundary._html_paywall_diagnostics)
    monkeypatch.setattr(access_boundary, "_html_paywall_diagnostics", detector)
    kwargs = dict(
        metadata={"doi": "10.1000/test"},
        source_url="https://example.test/10.1000/test",
        provider="aip",
    )
    with RuntimeContext(env={}) as context:
        first = access_boundary.html_paywall_diagnostics(
            html, context=context, **kwargs
        )
        with access_boundary.use_html_analysis_context(context):
            second = access_boundary.html_paywall_diagnostics(html.encode(), **kwargs)
        assert first == second and detector.call_count == 1
        first["received_metadata"]["title"] = "mutated"
        assert (
            "title"
            not in access_boundary.html_paywall_diagnostics(
                html, context=context, **kwargs
            )["received_metadata"]
        )
        for changed in [
            {**kwargs, "provider": "iop"},
            {**kwargs, "source_url": kwargs["source_url"] + "?different=1"},
            {**kwargs, "metadata": {"doi": "10.1000/other"}},
            {**kwargs, "metadata": {"doi": "10.1000/test", "abstract": "abstract"}},
        ]:
            access_boundary.html_paywall_diagnostics(html, context=context, **changed)
        access_boundary.html_paywall_diagnostics(html + " ", context=context, **kwargs)
        assert detector.call_count == 6
    with RuntimeContext(env={}) as context:
        access_boundary.html_paywall_diagnostics(html, context=context, **kwargs)
    assert detector.call_count == 7


@pytest.mark.parametrize(
    "html",
    [
        '<article><section property="articleBody"><h2>Results</h2><p>'
        + "Research results. " * 100
        + "</p><p>"
        + "Further evidence. " * 100
        + "</p></section></article>",
        "<article><h2>Abstract</h2><p>A short abstract.</p></article>",
        "<article><section hidden><h2>Results</h2><p>"
        + "Hidden text. " * 200
        + "</p></section></article>",
        '<article><div class="paywall"><p>Purchase access to this article</p></div></article>',
        "<article><h1>Empty shell</h1></article>",
    ],
)
def test_structure_dom_entry_matches_string_entry_and_preserves_input(html):
    soup = BeautifulSoup(html, html_availability.choose_parser())
    kwargs = dict(
        provider="aip",
        title="Paper",
        metadata={"doi": "10.1000/test"},
        final_url="https://example.test/10.1000/test",
    )
    original = str(soup)
    with mock.patch.object(
        html_availability, "BeautifulSoup", wraps=BeautifulSoup
    ) as parser:
        dom = html_availability.assess_html_fulltext_availability(
            "", kwargs.pop("metadata"), html_text=html, structure_dom=soup, **kwargs
        )
        assert parser.call_count == 1
    with mock.patch.object(
        html_availability, "BeautifulSoup", wraps=BeautifulSoup
    ) as parser:
        string = html_availability.assess_html_fulltext_availability(
            "",
            {"doi": "10.1000/test"},
            html_text=html,
            structure_html_text=html,
            **kwargs,
        )
        assert parser.call_count == 1
    assert dom.to_dict() == string.to_dict()
    assert str(soup) == original


def test_ieee_html_assessment_parses_html_once_including_empty_shell_overrides():
    html = '<article id="article"></article>'
    with mock.patch.object(
        html_availability, "BeautifulSoup", wraps=BeautifulSoup
    ) as parser:
        diagnostics = html_availability.assess_html_fulltext_availability(
            "",
            {"doi": "10.1109/test"},
            provider="ieee",
            html_text=html,
            title="IEEE Shell",
            final_url="https://ieeexplore.ieee.org/document/1",
        )
        assert parser.call_count == 1
    assert not diagnostics.accepted
    assert "ieee_empty_article_shell" in diagnostics.blocking_fallback_signals


@pytest.mark.parametrize("provider", ["annualreviews", "wiley", "acs", "pnas", "tandf"])
def test_cleanup_scans_each_selector_once_and_keeps_independent_dom(
    monkeypatch, provider
):
    import copy

    from bs4 import Tag

    soup = BeautifulSoup(
        '<article><script>remove()</script><nav><a>Menu</a></nav><section><h2>Results</h2><p>Keep evidence.</p></section><div class="citation-links"><span>Crossref</span></div></article>',
        "html.parser",
    )
    original = str(soup)
    independent = copy.deepcopy(soup.article)
    queries = []
    select = Tag.select
    select_one = Tag.select_one

    def observed_select(node, selector, *args, **kwargs):
        queries.append(selector)
        return select(node, selector, *args, **kwargs)

    def no_descendant_scan(*args, **kwargs):
        raise AssertionError("local classification must not rescan descendants")

    monkeypatch.setattr(Tag, "select", observed_select)
    monkeypatch.setattr(Tag, "select_one", no_descendant_scan)
    result = html_availability.clean_container(independent, provider)
    assert queries == list(
        html_availability.availability_rules_for_provider(
            provider
        ).container_rules.remove_selectors
    )
    assert "Keep evidence." in result.get_text()
    assert "remove()" not in result.get_text()
    monkeypatch.setattr(Tag, "select_one", select_one)
    assert str(soup) == original


def test_runtime_environment_does_not_appear_in_default_repr(tmp_path):
    sentinel = "runtime-environment-sentinel-49275"
    with RuntimeContext(
        env={"CROSSREF_API_KEY": sentinel}, download_dir=tmp_path
    ) as context:
        assert context.env["CROSSREF_API_KEY"] == sentinel
        assert sentinel not in repr(context)
        assert "CROSSREF_API_KEY" not in repr(context)


def test_ieee_original_index_is_reused_invalidated_and_exact():
    from paper_fetch.providers._ieee_asset_recovery import _IeeeArticleImageFetcher

    page = mock.Mock()
    first = "https://ieeexplore.ieee.org/first.gif"
    second = "https://ieeexplore.ieee.org/second.gif"
    entries = [{"url": url, "href": url, "figure": True} for url in (first, second)]
    page.locator.return_value.evaluate_all.return_value = entries
    fetcher = _IeeeArticleImageFetcher(mock.Mock())
    assert fetcher._article_original_entry(page, 1, first)["url"] == first
    assert fetcher._article_original_entry(page, 1, second)["url"] == second
    assert page.locator.return_value.evaluate_all.call_count == 1
    assert fetcher._article_original_entry(page, 1, first + "?other") is None
    assert page.locator.return_value.evaluate_all.call_count == 2
    fetcher._article_original_entry(page, 2, first)
    assert page.locator.return_value.evaluate_all.call_count == 3
    page.on.call_args.args[1](page.main_frame)
    fetcher._article_original_entry(page, 2, first)
    assert page.locator.return_value.evaluate_all.call_count == 4
    fetcher.close()
    page.remove_listener.assert_called_once()


def test_tandf_batch_application_preserves_per_item_failures():
    from paper_fetch.providers import _tandf_html

    page = mock.Mock()
    page.evaluate.return_value = [True, False, True]
    result = {"tables_hydrated": 0, "csv_tables_hydrated": 0, "table_failures": 0}
    payloads = [{"tableId": f"t{i}", "rows": [["Column"], [str(i)]]} for i in range(3)]
    hydrated = _tandf_html._apply_tandf_table_batch(
        page, payloads, result, "csv_tables_hydrated"
    )
    assert hydrated == {"t0", "t2"}
    assert result == {
        "tables_hydrated": 2,
        "csv_tables_hydrated": 2,
        "table_failures": 1,
    }
    page.evaluate.assert_called_once_with(
        _tandf_html._TANDF_INJECT_TABLE_BATCH_SCRIPT, payloads
    )


def test_science_uses_one_normal_attempt_without_fast_timeout(monkeypatch):
    from paper_fetch.providers.browser_workflow import html_extraction
    from paper_fetch.providers.science import ScienceClient

    operation = mock.Mock(return_value=("html", "payload"))
    monkeypatch.setattr(html_extraction, "_fetch_browser_html_payload", operation)
    client = ScienceClient(None, {})
    with RuntimeContext(env={}) as context:
        result = html_extraction._fetch_browser_html_payload_with_fast_path(
            client,
            ["https://www.science.org/doi/full/example"],
            runtime=mock.Mock(),
            metadata={},
            context=context,
        )
    assert result == ("html", "payload")
    operation.assert_called_once()
    policy = operation.call_args.kwargs["policy"]
    assert policy.attempt == 1 and policy.max_timeout_ms is None


@pytest.mark.parametrize(
    ("asset_profile", "response_status", "retry"),
    [("body", 200, True), ("none", 200, False), ("body", 403, False)],
)
def test_browser_assets_retry_after_document_navigation_times_out(
    monkeypatch, asset_profile, response_status, retry
):
    from paper_fetch.providers.browser_runtime import BrowserRuntimeFailure
    from paper_fetch.providers.browser_workflow import html_extraction
    from paper_fetch.providers.wiley import WileyClient

    failure = BrowserRuntimeFailure(
        "browser_connect_timeout",
        "The fast browser attempt exhausted its deadline.",
        details={
            "trace": {
                "candidates": [
                    {
                        "navigation_timed_out": True,
                        "navigation_response_status": response_status,
                    }
                ]
            }
        },
    )
    operation = mock.Mock(side_effect=[failure, ("html", "payload")])
    monkeypatch.setattr(html_extraction, "_fetch_browser_html_payload", operation)
    with RuntimeContext(env={}, asset_profile=asset_profile) as context:
        args = (WileyClient(None, {}), ["https://onlinelibrary.wiley.com/doi/example"])
        kwargs = {"runtime": mock.Mock(), "metadata": {}, "context": context}
        if retry:
            assert html_extraction._fetch_browser_html_payload_with_fast_path(
                *args, **kwargs
            ) == ("html", "payload")
            policy = operation.call_args.kwargs["policy"]
            assert policy.attempt == 2 and policy.max_timeout_ms is None
        else:
            with pytest.raises(BrowserRuntimeFailure) as error:
                html_extraction._fetch_browser_html_payload_with_fast_path(
                    *args, **kwargs
                )
            assert error.value is failure
            operation.assert_called_once()


def test_annualreviews_assets_reuse_the_cleaned_body(monkeypatch):
    from paper_fetch.providers import _annualreviews_html as annual

    html = (
        '<html><head><meta name="citation_title" content="Example"></head><body><article id="itemFullTextId"><h2>Results</h2><p>'
        + "Observed result. " * 90
        + '</p><figure><img src="https://www.annualreviews.org/figure.png"><figcaption>Figure 1. Evidence</figcaption></figure></article></body></html>'
    )
    cleanup = mock.Mock(wraps=annual._article_dom)
    monkeypatch.setattr(annual, "_article_dom", cleanup)
    monkeypatch.setattr(
        annual.HtmlQualityAssessor,
        "assess",
        mock.Mock(return_value=mock.Mock(accepted=True, to_dict=lambda: {})),
    )
    _, extraction = annual.extract_markdown(
        html, "https://www.annualreviews.org/doi/example"
    )
    assert cleanup.call_count == 1
    assert extraction["extracted_assets"]
