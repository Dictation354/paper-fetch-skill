from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest
from bs4 import BeautifulSoup

from paper_fetch import cli
from paper_fetch.http import HttpTransport
from paper_fetch.manifest import parse_manifest_record
from paper_fetch.models.codec import envelope_from_payload
from paper_fetch.providers import _springer_html, springer, supplementary
from paper_fetch.providers.base import ProviderFailure
from paper_fetch.providers.browser_runtime.types import BrowserRuntimeFailure
from paper_fetch.resolve.query import ResolvedQuery
from paper_fetch.runtime import RuntimeContext
from paper_fetch.workflow import resolution
from paper_fetch.workflow import supplementary as supplementary_workflow
from tests.golden_criteria import golden_criteria_asset

BRIEFING_DOI = "10.1038/s41561-022-00983-6"

BRIEFING_URL = f"https://www.nature.com/articles/{BRIEFING_DOI}"

BRIEFING_HTML = golden_criteria_asset(BRIEFING_DOI, "original.html").read_bytes()

BRIEFING_HTML_WITH_TYPE = BRIEFING_HTML.replace(
    b"</head>",
    b'<meta name="citation_article_type" content="Research Briefing"></head>',
)


def _response(*, url: str, body: bytes) -> dict[str, object]:
    return {
        "status_code": 200,
        "headers": {"content-type": "text/html; charset=utf-8"},
        "body": body,
        "url": url,
    }


def test_springer_cookie_recovery_stays_on_html_and_preserves_article_type() -> None:
    transport = HttpTransport()
    context = RuntimeContext(env={}, transport=transport)
    client = springer.SpringerClient(transport=transport, env={})
    metadata = {
        "doi": BRIEFING_DOI,
        "title": "Research Briefing",
        "landing_page_url": BRIEFING_URL,
        "authors": [],
        "fulltext_links": [],
    }
    try:
        with (
            mock.patch.object(
                _springer_html,
                "build_cookie_seeded_opener",
                return_value=object(),
            ),
            mock.patch.object(
                _springer_html,
                "request_with_opener",
                return_value=_response(
                    url=BRIEFING_URL,
                    body=BRIEFING_HTML_WITH_TYPE,
                ),
            ),
            mock.patch.object(
                client,
                "_fetch_pdf_payload_from_html_attempt",
            ) as pdf_fallback,
        ):
            prepared = client.prepare_fetch_result_payload(
                BRIEFING_DOI,
                metadata,
                asset_profile="none",
                context=context,
            )
            article = client.to_article_model(
                metadata,
                prepared.raw_payload,
                context=context,
            )
    finally:
        context.close()
        transport.close()

    assert prepared.raw_payload.content is not None
    assert prepared.raw_payload.content.route_kind == "html"
    assert article.source == "springer_html"
    assert article.metadata.article_type == "Research Briefing"
    assert "empty_authors" not in article.quality.flags
    pdf_fallback.assert_not_called()


@pytest.mark.parametrize(
    ("scenario", "discovery_status", "expected_assets"),
    [
        ("archived", "complete", 1),
        ("peer_review", "peer_review_only", 0),
        ("empty", "empty", 0),
        ("retry", "complete", 1),
        ("verified_cookie_section", "complete", 1),
        ("browser_recovery", "complete", 1),
        ("browser_verified_link", "complete", 1),
        ("browser_missing_control", "incomplete", 1),
        ("browser_extra_control", "incomplete", 1),
        ("browser_unsupported_control", "incomplete", 0),
        ("missing_scope", "incomplete", 0),
        ("verified_link", "incomplete", 1),
    ],
)
def test_springer_supplementary_cli_discovery_replays_official_scope(
    scenario, discovery_status, expected_assets, monkeypatch, capsys, tmp_path
):
    doi = "10.1038/s43247-024-01295-w"
    url = f"https://www.nature.com/articles/{doi}"
    cookie_url = f"{url}?error=cookies_not_supported&code=fixture-cookie-token"
    archived = golden_criteria_asset(doi, "original.html").read_bytes()
    soup = BeautifulSoup(archived, "lxml")
    peer = soup.select_one(
        '[data-test="supp-info-link"][data-track-label="peer review file"]'
    )
    material = soup.select_one(
        '[data-test="supp-info-link"][data-track-label="supplementary information"]'
    )
    assert peer is not None and material is not None
    peer_url = str(peer["href"])
    assert peer_url.endswith("43247_2024_1295_MOESM1_ESM.pdf")
    material_url = str(material["href"])
    assert material_url.endswith("43247_2024_1295_MOESM2_ESM.pdf")
    title = soup.select_one('meta[name="citation_title"]')["content"]
    metadata = {"doi": doi, "title": title, "landing_page_url": url}
    browser_body = archived.decode()
    alternate_url = material_url.replace("MOESM2", "MOESM3")
    if scenario in {"browser_missing_control", "browser_extra_control"}:
        alternate = BeautifulSoup(archived, "lxml")
        link = alternate.select_one(
            '[data-test="supp-info-link"][data-track-label="supplementary information"]'
        )
        if scenario == "browser_extra_control":
            link["href"] = alternate_url + "?token=fixture-browser-secret"
            link.string = "Additional methods"
        else:
            link.find_parent(class_="c-article-supplementary__item").decompose()
        browser_body = str(alternate)
    selected_browser = scenario in {"browser_recovery", "browser_verified_link"}
    conflict = scenario in {
        "browser_missing_control",
        "browser_extra_control",
        "browser_unsupported_control",
    }
    attempts_browser = (
        selected_browser or conflict or scenario in {"missing_scope", "verified_link"}
    )
    # The variants change only the captured source's attachment region.
    if attempts_browser or scenario in {"peer_review", "empty"}:
        if scenario in {"peer_review", "empty"}:
            material.find_parent(class_="c-article-supplementary__item").decompose()
            if scenario == "empty":
                peer.find_parent(class_="c-article-supplementary__item").decompose()
        else:
            if conflict or scenario in {"verified_link", "browser_verified_link"}:
                # Keep the original attachment control under the article as a
                # standalone link while removing the surrounding official inventory.
                if scenario == "browser_unsupported_control":
                    del material["href"]
                    material.string = "Other unavailable material"
                soup.select_one("article").append(material.extract())
            elif scenario == "missing_scope":
                soup.body.append(material.extract())
            soup.select_one('[data-test="supplementary-info"]').find_parent(
                "section"
            ).decompose()
        variant = str(soup).encode()
    else:
        variant = archived

    retry = attempts_browser or scenario in {"retry", "verified_cookie_section"}
    first = _response(url=cookie_url, body=variant)
    final = _response(
        url=cookie_url if retry and scenario != "retry" else url,
        body=variant,
    )
    opener = mock.Mock(return_value=object())
    request = mock.Mock(side_effect=[first, final] if retry else [final])
    monkeypatch.setattr(_springer_html, "build_cookie_seeded_opener", opener)
    monkeypatch.setattr(_springer_html, "request_with_opener", request)

    browser = mock.Mock(
        return_value=SimpleNamespace(
            final_url=url,
            html=browser_body,
            response_status=200,
            response_headers={"content-type": "text/html"},
            browser_context_seed={},
        ),
        side_effect=None
        if selected_browser or conflict
        else BrowserRuntimeFailure("not_configured", "Browser unavailable in replay.")
        if scenario == "missing_scope"
        else ProviderFailure("no_access", "Browser unavailable in replay."),
    )
    monkeypatch.setattr(supplementary, "_fetch_browser_index", browser)

    def resolver(query, **_):
        return ResolvedQuery(
            query=query, query_kind="doi", doi=doi, provider_hint="springer"
        )

    monkeypatch.setattr(resolution, "resolve_paper", resolver)
    monkeypatch.setattr(
        supplementary_workflow,
        "fetch_metadata_for_resolved_query",
        lambda *args, **kwargs: (metadata, "springer", []),
    )

    assert cli.main(
        [
            "fetch",
            "--query",
            doi,
            "--target",
            "supplementary",
            "--asset-profile",
            "none",
            "--format",
            "json",
            "--output-dir",
            str(tmp_path),
        ]
    ) == (0 if discovery_status == "complete" and expected_assets else 1)
    receipt = json.loads(capsys.readouterr().out)
    manifest = parse_manifest_record(
        json.loads(Path(receipt["manifest_path"]).read_text())
    )
    assert manifest.acceptance.asset.discovery_status == discovery_status
    assert (
        receipt["acceptance"]["asset_summary"]["discovery_status"] == discovery_status
    )
    assert manifest.acceptance.asset.discovered == expected_assets
    assert manifest.acceptance.asset.local == manifest.acceptance.asset.failed == 0
    assert manifest.acceptance.asset.audited is (discovery_status != "incomplete")
    assert receipt["acquisition"]["fallback_used"] is selected_browser
    assert receipt["acquisition"]["transport"] == (
        "browser" if selected_browser else "http"
    )
    if discovery_status in {"empty", "peer_review_only"}:
        assert receipt["error"]["status"] == "no_result"
    if discovery_status == "incomplete":
        assert "cookies_not_supported" in receipt["failure_codes"]
    assert opener.call_count == request.call_count == (2 if retry else 1)
    assert all(0 < call.kwargs["timeout"] <= 20 for call in request.call_args_list)
    assert browser.call_count == int(attempts_browser)

    output = json.loads(Path(receipt["output_paths"][0]).read_text())
    assert (
        json.loads(json.dumps(envelope_from_payload(output).to_dict()["supplementary"]))
        == output["supplementary"]
    )
    for payload in (output, receipt, manifest.model_dump(mode="json")):
        exported = json.dumps(payload)
        assert "fixture-cookie-token" not in exported
        assert "fixture-browser-secret" not in exported
    assert [asset["url"] for asset in output["supplementary"]["assets"]] == (
        [material_url] if expected_assets else []
    )
    if conflict:
        conflicts = [
            f
            for f in output["supplementary"]["discovery_failures"]
            if f["reason"] == "supplementary_response_conflict"
        ]
        assert [f["transport"] for f in conflicts] == (
            ["http"] if scenario == "browser_missing_control" else ["http", "browser"]
        )
        if scenario == "browser_unsupported_control":
            assert conflicts[0]["heading"] == "Other unavailable material"
            assert conflicts[1]["source_href"] == material_url
            assert "unsupported_media" in receipt["failure_codes"]
        else:
            assert conflicts[0]["source_href"] == material_url
        assert all(f["source"].endswith("]") for f in conflicts)
        if scenario == "browser_extra_control":
            assert conflicts[1]["source_href"] == alternate_url
            assert conflicts[1]["heading"] == "Additional methods"
    assert receipt["body_path"] is None
    index = Path(receipt["supplementary_index_path"]).read_text()
    assert (material_url in index) is bool(expected_assets)
    assert peer_url not in index
    del output["supplementary"]["discovery_status"]
    assert envelope_from_payload(output).supplementary.discovery_status is None
    old_manifest = manifest.model_dump(mode="json")
    del old_manifest["acceptance"]["asset"]["discovery_status"]
    # Current manifests bind the full acceptance to their retained evidence.
    with pytest.raises(ValueError, match="fidelity_evidence_incompatible"):
        parse_manifest_record(old_manifest)
