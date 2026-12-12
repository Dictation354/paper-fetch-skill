from __future__ import annotations

from dataclasses import replace
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from paper_fetch import config
from paper_fetch.http import diagnostic_url_payload
from paper_fetch.providers import browser_runtime
from paper_fetch.providers import wiley as wiley_provider
from paper_fetch.providers._pdf_common import PdfFetchFailure, PdfFetchResult
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.browser_workflow.profile import (
    BrowserWorkflowBootstrapResult,
)
from paper_fetch.providers.browser_workflow.shared import default_browser_workflow_deps
from paper_fetch.runtime import RuntimeContext
from tests.golden_criteria import golden_criteria_asset

MARKDOWN_REVIEWED_FIXTURES = {
    "structure": "10.1111_gcb.16414",
    "table": "10.1111_cas.16395",
    "formula": "10.1111_gcb.15322",
    "figure": "10.1111_gcb.16414",
    "supplementary": "10.1111_gcb.16414",
    "references": "10.1111_gcb.16998",
    "pdf_fallback": "10.1111_cas.16395",
    "abstract_only": "10.1111_gcb.16998",
}


def test_wiley_batch_tdm_preference_is_scoped_and_expires(monkeypatch, tmp_path):
    doi = "10.1029/2023jd040418"
    initial_host = "agupubs.onlinelibrary.wiley.com"
    alternate_host = "onlinelibrary.wiley.com"
    now = 500.0
    history = []
    html_works = False
    tdm_works = True

    def html(client, doi, metadata, *, runtime_config=None, **kwargs):
        history.append("html")
        candidates = client.html_candidates(doi, metadata)
        result = BrowserWorkflowBootstrapResult(
            doi,
            runtime_config
            or browser_runtime.load_runtime_config(
                client.env, provider="wiley", doi=doi
            ),
            metadata["landing_page_url"],
            candidates,
            [],
        )
        if html_works:
            result.html_payload = RawFulltextPayload(
                "wiley",
                ProviderContent(
                    route_kind="html",
                    source_url=candidates[0],
                    content_type="text/html",
                    body=f'<meta name="citation_doi" content="{doi}">'.encode(),
                ),
            )
        else:
            result.html_failure_reason = "browser_connect_timeout"
            result.html_failure_diagnostics = {
                "trace": {
                    "candidates": [
                        {
                            **diagnostic_url_payload(candidates[0]),
                            "navigation_timed_out": True,
                        },
                    ]
                }
            }
        return result

    def tdm(_transport, *, api_url, **kwargs):
        history.append("tdm")
        if not tdm_works:
            raise PdfFetchFailure("pdf_download_failed", "TDM unavailable")
        return PdfFetchResult(api_url, api_url, b"%PDF-1.7", f"DOI: {doi}\n")

    def browser_pdf(**kwargs):
        history.append("browser_pdf")
        url = f"https://{initial_host}/doi/pdf/{doi}"
        return RawFulltextPayload(
            "wiley",
            ProviderContent(
                route_kind="pdf_fallback",
                source_url=url,
                content_type="application/pdf",
                body=b"%PDF-1.7",
                markdown_text=f"DOI: {doi}\n",
            ),
        )

    monkeypatch.setattr(wiley_provider, "_fetch_wiley_tdm_pdf_result", tdm)
    monkeypatch.setattr(wiley_provider, "time", SimpleNamespace(monotonic=lambda: now))
    deps = replace(
        default_browser_workflow_deps(),
        bootstrap_browser_workflow=html,
        fetch_seeded_browser_pdf_payload=browser_pdf,
    )
    env = {
        config.XDG_DATA_HOME_ENV_VAR: str(tmp_path),
        wiley_provider.WILEY_TDM_CLIENT_TOKEN_ENV_VAR: "test-token",
    }
    timeouts = {}

    def fetch(host=initial_host, *, assets="none", in_batch=True, **extra_env):
        history.clear()
        client = wiley_provider.WileyClient(
            transport=None, env={**env, **extra_env}, deps=deps
        )
        with RuntimeContext(env=client.env, asset_profile=assets) as context:
            if in_batch:
                from paper_fetch.runtime import BatchProviderState

                context.batch_providers = BatchProviderState(timeouts)
            return client.fetch_raw_fulltext(
                doi,
                {"doi": doi, "landing_page_url": f"https://{host}/doi/full/{doi}"},
                context=context,
            )

    fetch()
    assert history == ["html", "tdm"]
    result = fetch()
    assert history == ["tdm"]
    assert not any(event.route in {"html", "browser_html"} for event in result.trace)
    fetch(alternate_host)
    assert history == ["html", "tdm"]
    fetch(**{config.BROWSER_PROFILE_DIR_ENV_VAR: str(tmp_path / "different-profile")})
    assert history == ["html", "tdm"]
    fetch(in_batch=False)
    assert history == ["html", "tdm"]
    fetch(assets="body")
    assert history == ["html", "tdm"]

    tdm_works = False
    html_works = True
    result = fetch()
    assert history == ["tdm", "html"]
    assert [
        (event.route, event.outcome) for event in result.trace if event.attempt_id
    ] == [
        ("tdm_pdf", "fail"),
        ("browser_html", "ok"),
    ]
    html_works = False
    fetch()
    assert history == ["tdm", "html", "browser_pdf"]
    now += 60
    html_works = True
    fetch()
    assert history == ["html"]


@cache
def _extract_fixture_markdown(doi: str) -> tuple[str, dict[str, Any]]:
    client = wiley_provider.WileyClient(transport=None, env={})
    html = golden_criteria_asset(doi, "original.html").read_text(
        encoding="utf-8",
        errors="ignore",
    )
    return client.extract_markdown(
        html,
        f"https://onlinelibrary.wiley.com/doi/full/{doi}",
        metadata={"doi": doi, "title": ""},
    )


def test_wiley_browser_workflow_does_not_force_default_http_user_agent(
    tmp_path: Path,
) -> None:
    captured: dict[str, object] = {}

    def fake_fetch_html_with_browser(_candidate_urls, *, config, **_kwargs):
        captured["browser_user_agent"] = config.user_agent
        raise browser_runtime.BrowserRuntimeFailure("forced_stop", "stop")

    deps = replace(
        default_browser_workflow_deps(),
        ensure_runtime_ready=lambda _runtime: None,
        fetch_html_with_browser=fake_fetch_html_with_browser,
    )
    env = {
        config.XDG_DATA_HOME_ENV_VAR: str(tmp_path),
    }
    client = wiley_provider.WileyClient(transport=None, env=env, deps=deps)

    result = deps.bootstrap_browser_workflow(
        client,
        "10.1029/2023JD040418",
        {
            "doi": "10.1029/2023JD040418",
            "landing_page_url": "https://agupubs.onlinelibrary.wiley.com/doi/full/10.1029/2023JD040418",
        },
        allow_runtime_failure=True,
        context=RuntimeContext(env=env),
        deps=deps,
    )

    assert result.html_failure_reason == "forced_stop"
    assert captured["browser_user_agent"] is None


def test_wiley_camoufox_workflow_ignores_explicit_browser_user_agent(
    tmp_path: Path,
) -> None:
    captured: dict[str, object] = {}
    chrome_user_agent = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36"
    )

    def fake_fetch_html_with_browser(_candidate_urls, *, config, **_kwargs):
        captured["browser_user_agent"] = config.user_agent
        raise browser_runtime.BrowserRuntimeFailure("forced_stop", "stop")

    deps = replace(
        default_browser_workflow_deps(),
        ensure_runtime_ready=lambda _runtime: None,
        fetch_html_with_browser=fake_fetch_html_with_browser,
    )
    env = {
        config.XDG_DATA_HOME_ENV_VAR: str(tmp_path),
        config.BROWSER_USER_AGENT_ENV_VAR: chrome_user_agent,
    }
    client = wiley_provider.WileyClient(transport=None, env=env, deps=deps)

    deps.bootstrap_browser_workflow(
        client,
        "10.1029/2023JD040418",
        {
            "doi": "10.1029/2023JD040418",
            "landing_page_url": "https://agupubs.onlinelibrary.wiley.com/doi/full/10.1029/2023JD040418",
        },
        allow_runtime_failure=True,
        context=RuntimeContext(env=env),
        deps=deps,
    )

    assert captured["browser_user_agent"] is None
