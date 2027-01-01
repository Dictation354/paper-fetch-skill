from __future__ import annotations

import io
import json
import os
import re
import tarfile
import tempfile
import unittest
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from unittest import mock

import pytest
from bs4 import BeautifulSoup

from paper_fetch import service as paper_fetch
from paper_fetch.artifacts import ArtifactStore
from paper_fetch.arxiv_id import (
    canonical_arxiv_abs_url,
    canonical_arxiv_html_url,
    canonical_arxiv_pdf_url,
)
from paper_fetch.extraction.html import assets as html_assets
from paper_fetch.http import RequestErrorCategory, RequestFailure
from paper_fetch.models.schema import RenderOptions
from paper_fetch.providers import (
    _arxiv_ancillary,
    _arxiv_asset_strategy,
    _arxiv_html,
    arxiv,
)
from paper_fetch.providers.base import ProviderFailure
from paper_fetch.runtime import RuntimeContext
from paper_fetch.tracing import trace_event
from paper_fetch.workflow.rendering import build_fetch_envelope
from paper_fetch.workflow.types import FetchStrategy
from tests.golden_criteria import (
    golden_criteria_asset,
    golden_criteria_dir_for_doi,
    golden_criteria_sample_for_doi,
)
from tests.support._paper_fetch_support import (
    FixtureProvider,
    RecordingTransport,
    http_response,
)
from tests.support.acquired_publisher_inputs import _record, _response
from tests.support.arxiv_browser_replay import abstract_html, replay_client
from tests.support.fetch_fixtures import source_tar
from tests.support.markdown_presentation import visible_markdown
from tests.support.object_content import assert_svg_content, svg_content_signature
from tests.support.replay import freeze_reading_artifacts
from tests.support.trace import trace_facts
from tests.support.verification.source_coverage import source_elements

PDF_FALLBACK_IDS = ("2006.11239v2", "1406.2661v1")
HTML_ROUTE_IDS = (
    "2605.06556v1",
    "2605.06598v1",
    "2605.06653v1",
    "2605.06659v1",
    "2605.06663v1",
    "2605.06665v1",
    "2605.06666v1",
    "2605.06667v1",
)
PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xff\xff?"
    b"\x00\x05\xfe\x02\xfeA\xe2%\xb8\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _doi(arxiv_id: str) -> str:
    return f"10.48550/arxiv.{arxiv_id}"


def _fixture_dir(arxiv_id: str) -> Path:
    return golden_criteria_dir_for_doi(_doi(arxiv_id))


def _api_payload(arxiv_id: str) -> dict:
    return json.loads(
        golden_criteria_asset(_doi(arxiv_id), "api.json").read_text(encoding="utf-8")
    )


def _metadata(arxiv_id: str) -> dict:
    return dict(_api_payload(arxiv_id)["provider_metadata"])


def _fixture_html(arxiv_id: str) -> bytes:
    return golden_criteria_asset(_doi(arxiv_id), "original.html").read_bytes()


def _fixture_pdf(arxiv_id: str) -> bytes:
    return golden_criteria_asset(_doi(arxiv_id), "original.pdf").read_bytes()


@pytest.mark.parametrize(
    "source",
    [
        "acquisition/source-completion-2026-09-18/001-http_response_entity.html",
        "acquisition/primary-refresh-2026-11-29/original.html",
    ],
)
def test_only_unarchived_images_are_missing_when_native_vectors_are_saved(
    source, tmp_path
):
    version = "2006.11239v2"
    doi = _doi(version)
    page = canonical_arxiv_html_url(version)
    record, raw = _record(doi, source)
    assert record["final_url"] == page
    doc = BeautifulSoup(raw.decode(), "lxml")
    paths = {id(node): path for path, node in source_elements(doc)}
    images = doc.select("article img, article svg")
    vectors = [n for n in images if n.name == "svg"]
    assert len(images) == 25 and len(vectors) == 5
    transport = RecordingTransport(
        {("GET", page): http_response(page, raw, "text/html")}
    )
    env = {
        k: os.environ[k]
        for k in ("MATHML_TO_LATEX_NODE_BIN", "PAPER_FETCH_FORMULA_TOOLS_DIR")
        if k in os.environ
    }
    client = replay_client(transport, env)
    meta = {"doi": doi, "arxiv_id": version}
    with RuntimeContext(env=env, asset_profile="body") as ctx:
        payload = client.fetch_image_source(doi, meta, context=ctx)
        selected = [
            a
            for a in payload.content.extracted_assets
            if a.get("source_kind") == "arxiv_inline_svg"
        ]
        assert [a["image_id"] for a in selected] == [n["id"] for n in vectors]
        result = client.download_related_assets(
            doi,
            meta,
            replace(
                payload, content=replace(payload.content, extracted_assets=selected)
            ),
            tmp_path,
            asset_profile="body",
            context=ctx,
        )
        assert len(result["assets"]) == 5 and not result["asset_failures"]
        article = client.to_article_model(
            meta, payload, downloaded_assets=result["assets"], context=ctx
        )
    assert [call["url"] for call in transport.calls] == [page]
    ArtifactStore.from_download_dir(tmp_path).audit_article_assets(
        article, asset_profile="body", archive_enabled=True
    )
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "body", root=tmp_path
    )
    index = json.loads(files["objects.json"])
    media = {m["media_id"]: m for m in index["media_files"]}
    assert len(media) == 5
    delivered = [
        (obj, rep)
        for obj in index["objects"]
        for rep in obj["representations"]
        if rep["role"] == "image"
    ]
    missing = set()
    for src, (obj, rep) in zip(images, delivered, strict=True):
        origin = rep["source_locator"]
        assert origin["image_id"] == src["id"]
        assert origin["source"]["node_path"] == paths[id(src)]
        if src.name == "img":
            assert not rep.get("media_id")
            missing.add(
                ("media_evidence_missing", obj["object_id"], rep["representation_id"])
            )
            continue
        assert (
            rep["acquisition_status"] == "available"
            and rep["binding_status"] == "verified"
        )
        assert rep["evidence"]["source_url"] == page + "#" + src["id"]
        item = media.pop(rep["media_id"])
        path = tmp_path / item["path"]
        data = path.read_bytes()
        assert item["verification_status"] == "verified"
        assert item["sha256"] == sha256(data).hexdigest()
        assert_svg_content(svg_content_signature(src), data)
        (use,) = [u for u in obj["occurrences"] if u["role"] == "inline_media"]
        assert (
            path.name.encode() in files["body.md"][use["start_byte"] : use["end_byte"]]
        )
    assert not media and len(missing) == 20
    for report in (checks.publication, checks):
        assert {(i.code, i.source, i.target) for i in report.issues} == missing
        assert len(report.issues) == len(missing)


def _abstract_from_raw_result(raw):
    return abstract_html(
        raw["short_id"],
        title=raw["title"],
        authors=raw["authors"],
        summary=raw["summary"],
        subjects=raw["categories"],
        external_doi=raw.get("doi") or "",
    )


def _abstract_response(arxiv_id, *, body=None):
    return http_response(
        canonical_arxiv_abs_url(arxiv_id),
        body
        if body is not None
        else _abstract_from_raw_result(_api_payload(arxiv_id)["raw_result"]),
        "text/html",
    )


# Official arXiv page fragments retrieved 2026-09-08; retained DOM and full
# ancillary lists (not the source archives or the 103 binary attachments).
ARXIV_ANCILLARY_PAGES = {
    arxiv_id: tuple(
        golden_criteria_asset(_doi(arxiv_id), name).read_text(encoding="utf-8")
        for name in ("abstract-excerpt.html", "ancillary-excerpt.html")
    )
    for arxiv_id in ("0811.2625v2", "2606.00587v2", "0905.2326v2")
}


def _html_transport(
    arxiv_id: str,
    *,
    html_body: bytes | None = None,
    html_content_type: str = "text/html; charset=utf-8",
    api_body: bytes | None = None,
    extra_responses: dict[tuple[str, str], object] | None = None,
) -> RecordingTransport:
    html_url = canonical_arxiv_html_url(arxiv_id)
    responses: dict[tuple[str, str], object] = {
        ("GET", html_url): http_response(
            html_url,
            html_body if html_body is not None else _fixture_html(arxiv_id),
            html_content_type,
        ),
        ("GET", canonical_arxiv_abs_url(arxiv_id)): _abstract_response(
            arxiv_id, body=api_body
        ),
    }
    responses.update(extra_responses or {})
    return RecordingTransport(responses)


def _html_then_pdf_transport(
    arxiv_id: str,
    *,
    html_response: object | None = None,
    html_body: bytes | None = None,
    html_content_type: str = "text/html; charset=utf-8",
) -> RecordingTransport:
    metadata = _metadata(arxiv_id)
    html_url = canonical_arxiv_html_url(arxiv_id)
    pdf_url = metadata.get("pdf_url") or canonical_arxiv_pdf_url(arxiv_id)
    return RecordingTransport(
        {
            ("GET", html_url): (
                html_response
                if html_response is not None
                else http_response(
                    html_url,
                    html_body if html_body is not None else b"not an html document",
                    html_content_type,
                )
            ),
            ("GET", pdf_url): http_response(
                pdf_url, _fixture_pdf(arxiv_id), "application/pdf"
            ),
            ("GET", canonical_arxiv_abs_url(arxiv_id)): _abstract_response(arxiv_id),
        }
    )


def _html_404_then_pdf_transport(arxiv_id: str) -> RecordingTransport:
    html_url = canonical_arxiv_html_url(arxiv_id)
    return _html_then_pdf_transport(
        arxiv_id,
        html_response=ProviderFailure(
            "no_result", f"HTTP 404 for {html_url}", trace=[]
        ),
    )


def _downloaded_html_assets(
    raw_payload, *, limit: int | None = None
) -> list[dict[str, str]]:
    downloaded_assets: list[dict[str, str]] = []
    source_assets = [
        r
        for r in raw_payload.content.extracted_assets
        if r["kind"] == "figure" and r.get("url")
    ]
    if limit is not None:
        source_assets = source_assets[:limit]
    for asset in source_assets:
        downloaded = dict(asset)
        downloaded["path"] = f"body_assets/{str(asset['url']).rsplit('/', 1)[-1]}"
        downloaded["download_url"] = str(asset["url"])
        downloaded_assets.append(downloaded)
    return downloaded_assets


def _check_figure_origins(arxiv_id, article, markdown):
    from bs4 import BeautifulSoup

    from paper_fetch.models.markdown import iter_markdown_images

    root = BeautifulSoup(_fixture_html(arxiv_id), "lxml")
    native = root.select("article figure img[src],article figure object[data]")
    images = [
        obj
        for obj in article.object_registry.objects.values()
        if obj.kind in {"figure", "figure_panel"}
        and any(origin.role == "image" for origin in obj.origins)
    ]
    assert [node["id"] for node in native] == [
        next(
            r.source_locator["image_id"]
            for r in obj.representations
            if r.role == "image"
        )
        for obj in images
    ]
    assert len(list(iter_markdown_images(markdown))) == len(native)


def _multiline_plain_prose_blocks(markdown_text: str) -> list[str]:
    multiline_blocks: list[str] = []
    for block in re.split(r"\n\s*\n", markdown_text):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if len(lines) <= 1:
            continue
        if any(
            line.startswith(("##", "#", "|", "$", "```", "~~~", "![", "<table>"))
            or re.match(r"^(?:[-*+]|\d+[.)])\s+", line)
            for line in lines
        ):
            continue
        multiline_blocks.append(block)
    return multiline_blocks


class ArxivProviderTests(unittest.TestCase):
    def test_metadata_from_archived_versioned_abstract(self):
        version = "2606.00587v2"
        url = canonical_arxiv_abs_url(version)
        page = golden_criteria_asset(
            _doi(version), "acquisition/abstract-page.html"
        ).read_bytes()
        browser = RecordingTransport(
            {("GET", url): http_response(url, page, "text/html")}
        )
        metadata = replay_client(browser, {}).fetch_metadata({"doi": _doi(version)})
        self.assertEqual(metadata["arxiv_id"], version)
        self.assertEqual(metadata["authors"], ["Subir Majumder"])
        self.assertEqual(
            metadata["title"],
            "Hashprice moderates the electricity demand response of Bitcoin miners",
        )
        self.assertTrue(metadata["abstract"].startswith("Large controllable loads"))
        self.assertEqual(metadata["categories"], ["econ.EM", "cs.ET", "eess.SY"])
        self.assertEqual(metadata["publication_dates"][0]["value"], "2026-05-30")
        self.assertEqual(metadata["updated"], "2026-06-03")
        self.assertEqual(metadata["doi"], _doi(version))
        self.assertEqual(
            metadata["license_urls"], ["http://creativecommons.org/licenses/by/4.0/"]
        )
        self.assertIsNone(metadata["external_doi"])
        self.assertEqual([call["url"] for call in browser.calls], [url])

    def test_arxiv_route_fixtures_have_expected_html_or_pdf_assets(self) -> None:
        for arxiv_id in HTML_ROUTE_IDS:
            with self.subTest(arxiv_id=arxiv_id):
                self.assertTrue((_fixture_dir(arxiv_id) / "api.json").is_file())
                self.assertTrue((_fixture_dir(arxiv_id) / "original.html").is_file())
                self.assertFalse((_fixture_dir(arxiv_id) / "original.pdf").exists())

        for arxiv_id in PDF_FALLBACK_IDS:
            with self.subTest(arxiv_id=arxiv_id):
                self.assertTrue((_fixture_dir(arxiv_id) / "api.json").is_file())
                self.assertTrue((_fixture_dir(arxiv_id) / "original.pdf").is_file())
                self.assertFalse((_fixture_dir(arxiv_id) / "original.html").exists())

        for arxiv_id in HTML_ROUTE_IDS:
            with self.subTest(arxiv_id=arxiv_id):
                sample = golden_criteria_sample_for_doi(_doi(arxiv_id))
                self.assertEqual(sample["route_kind"], "html")
                assets = set(sample["assets"])
                self.assertTrue({"api.json", "original.html"} <= assets)
                # Exact contracts replay original HTML against expected.json.
                # A derived Markdown snapshot is optional, not source evidence.
                if "expected.json" in assets:
                    self.assertTrue(
                        (_fixture_dir(arxiv_id) / "expected.json").is_file()
                    )
        for arxiv_id in PDF_FALLBACK_IDS:
            with self.subTest(arxiv_id=arxiv_id):
                sample = golden_criteria_sample_for_doi(_doi(arxiv_id))
                # DDPM retains its captured PDF while its canonical replay
                # now uses the complete official HTML capture.
                self.assertEqual(
                    sample["route_kind"],
                    "html" if arxiv_id == "2006.11239v2" else "pdf_fallback",
                )
                if sample["route_kind"] == "html":
                    self.assertTrue(
                        golden_criteria_asset(_doi(arxiv_id), "original.html").is_file()
                    )
                assets = set(sample["assets"])
                self.assertTrue({"api.json", "original.pdf"} <= assets)
                # Exact contracts replay original HTML against expected.json.
                # A derived Markdown snapshot is optional, not source evidence.
                if "expected.json" in assets:
                    self.assertTrue(
                        (_fixture_dir(arxiv_id) / "expected.json").is_file()
                    )

    def test_abstract_then_official_html(
        self,
    ) -> None:
        arxiv_id = "2605.06663v1"
        metadata = _metadata(arxiv_id)
        transport = _html_transport(arxiv_id)
        client = replay_client(transport, {})

        raw_payload = client.fetch_raw_fulltext(metadata["doi"], metadata)
        article = client.to_article_model(metadata, raw_payload)

        self.assertEqual(raw_payload.content.route_kind, "html")
        self.assertEqual(article.source, "arxiv_html")
        self.assertEqual(article.quality.content_kind, "fulltext")
        self.assertIn(
            trace_facts(trace_event("fulltext", "arxiv_html", "ok")),
            trace_facts(article.trace),
        )
        self.assertNotIn("source_url", raw_payload.content.merged_metadata)
        self.assertEqual(raw_payload.warnings, [])
        self.assertEqual(
            [call["url"] for call in transport.calls],
            [canonical_arxiv_abs_url(arxiv_id), canonical_arxiv_html_url(arxiv_id)],
        )

    def test_html_404_directly_requests_pdf_fallback(self) -> None:
        for arxiv_id in PDF_FALLBACK_IDS:
            with self.subTest(arxiv_id=arxiv_id):
                metadata = _metadata(arxiv_id)
                transport = _html_404_then_pdf_transport(arxiv_id)
                client = replay_client(transport, {})

                raw_payload = client.fetch_raw_fulltext(metadata["doi"], metadata)
                article = client.to_article_model(metadata, raw_payload)

                self.assertEqual(raw_payload.content.route_name, "browser_pdf")
                self.assertEqual(raw_payload.content.route_kind, "pdf_fallback")
                self.assertEqual(article.source, "arxiv_pdf")
                self.assertEqual(article.quality.content_kind, "fulltext")
                self.assertIn(
                    trace_facts(trace_event("fulltext", "arxiv_html", "fail")),
                    trace_facts(article.trace),
                )
                self.assertIn(
                    trace_facts(trace_event("fulltext", "arxiv_pdf_fallback", "ok")),
                    trace_facts(article.trace),
                )
                self.assertFalse(
                    any("latex" in item.lower() for item in raw_payload.warnings)
                )
                self.assertEqual(
                    [call["url"] for call in transport.calls],
                    [
                        canonical_arxiv_abs_url(arxiv_id),
                        metadata["html_url"],
                        metadata["pdf_url"],
                    ],
                )
                self.assertIn(
                    "html:",
                    raw_payload.content.diagnostics["pdf_fallback"][
                        "previous_failure_message"
                    ],
                )

                result = client.fetch_result(
                    metadata["doi"], metadata, None, asset_profile="body"
                )
                self.assertTrue(result.artifacts.text_only)
                self.assertFalse(result.artifacts.allow_related_assets)
                self.assertIn(
                    trace_facts(
                        trace_event(
                            "download", "arxiv_assets_skipped_text_only", "info"
                        )
                    ),
                    trace_facts(
                        [
                            trace_event(event.stage, event.component, event.outcome)
                            for event in result.artifacts.skip_trace
                        ]
                    ),
                )

    def test_non_html_candidate_directly_requests_pdf_fallback(self) -> None:
        arxiv_id = "2006.11239v2"
        metadata = _metadata(arxiv_id)
        transport = _html_then_pdf_transport(
            arxiv_id,
            html_body=b"not an html document",
            html_content_type="application/octet-stream",
        )
        client = replay_client(transport, {})

        raw_payload = client.fetch_raw_fulltext(metadata["doi"], metadata)
        article = client.to_article_model(metadata, raw_payload)

        self.assertEqual(raw_payload.content.route_kind, "pdf_fallback")
        self.assertEqual(article.source, "arxiv_pdf")
        self.assertIn(
            trace_facts(trace_event("fulltext", "arxiv_html", "fail")),
            trace_facts(article.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "arxiv_pdf_fallback", "ok")),
            trace_facts(article.trace),
        )
        self.assertEqual(
            [call["url"] for call in transport.calls],
            [
                canonical_arxiv_abs_url(arxiv_id),
                metadata["html_url"],
                metadata["pdf_url"],
            ],
        )

    def test_insufficient_html_body_directly_requests_pdf_fallback(self) -> None:
        arxiv_id = "2006.11239v2"
        metadata = _metadata(arxiv_id)
        short_html = (
            b"<html><body><article class='ltx_document'><h2>Introduction</h2>"
            b"<p>Too short.</p></article></body></html>"
        )
        transport = _html_then_pdf_transport(arxiv_id, html_body=short_html)
        client = replay_client(transport, {})

        raw_payload = client.fetch_raw_fulltext(metadata["doi"], metadata)
        article = client.to_article_model(metadata, raw_payload)

        self.assertEqual(raw_payload.content.route_kind, "pdf_fallback")
        self.assertEqual(article.source, "arxiv_pdf")
        self.assertTrue(
            any(
                "did not expose enough body text" in item
                for item in raw_payload.warnings
            )
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "arxiv_html", "fail")),
            trace_facts(article.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "arxiv_pdf_fallback", "ok")),
            trace_facts(article.trace),
        )
        self.assertEqual(
            [call["url"] for call in transport.calls],
            [
                canonical_arxiv_abs_url(arxiv_id),
                metadata["html_url"],
                metadata["pdf_url"],
            ],
        )

    def test_polluted_html_body_directly_requests_pdf_fallback(self) -> None:
        arxiv_id = "2006.11239v2"
        metadata = _metadata(arxiv_id)
        repeated_body = " ".join(
            ["This synthetic body has enough words for the full text quality gate."]
            * 100
        )
        polluted_html = f"""
        <html><body><article class="ltx_document">
          <section><h2>Introduction</h2>
          <p class="ltx_ERROR">An error in the conversion from LaTeX to XML has occurred here.</p>
          <p>{repeated_body}</p></section>
        </article></body></html>
        """.encode()
        transport = _html_then_pdf_transport(arxiv_id, html_body=polluted_html)
        client = replay_client(transport, {})

        raw_payload = client.fetch_raw_fulltext(metadata["doi"], metadata)
        article = client.to_article_model(metadata, raw_payload)

        self.assertEqual(raw_payload.content.route_kind, "pdf_fallback")
        self.assertEqual(article.source, "arxiv_pdf")
        self.assertTrue(
            any(
                "not classified as usable full text" in item
                for item in raw_payload.warnings
            )
        )
        self.assertEqual(
            [call["url"] for call in transport.calls],
            [
                canonical_arxiv_abs_url(arxiv_id),
                metadata["html_url"],
                metadata["pdf_url"],
            ],
        )

    def test_abstract_transient_failure_with_arxiv_doi_uses_derived_html_url(
        self,
    ) -> None:
        arxiv_id = "2605.06663v1"
        transport = _html_transport(arxiv_id)
        transport.responses[("GET", canonical_arxiv_abs_url(arxiv_id))] = (
            RequestFailure(429, "Unavailable")
        )
        client = replay_client(transport, {})

        raw_payload = client.fetch_raw_fulltext(_doi(arxiv_id), {})

        self.assertEqual(raw_payload.content.route_kind, "html")
        self.assertEqual(raw_payload.content.merged_metadata["arxiv_id"], arxiv_id)
        self.assertEqual(raw_payload.content.merged_metadata["provider"], "arxiv")
        self.assertEqual(
            raw_payload.content.merged_metadata["html_url"],
            canonical_arxiv_html_url(arxiv_id),
        )
        self.assertNotIn("source_url", raw_payload.content.merged_metadata)
        self.assertTrue(
            any(
                "arXiv abstract metadata unavailable" in warning
                for warning in raw_payload.warnings
            )
        )
        self.assertEqual(
            [call["url"] for call in transport.calls],
            [canonical_arxiv_abs_url(arxiv_id), canonical_arxiv_html_url(arxiv_id)],
        )

    def test_abstract_failure_uses_html_frontmatter_metadata_without_untitled_article(
        self,
    ) -> None:
        arxiv_id = "2605.06663v1"
        transport = _html_transport(arxiv_id)
        transport.responses[("GET", canonical_arxiv_abs_url(arxiv_id))] = (
            RequestFailure(429, "Unavailable")
        )
        client = replay_client(transport, {})

        raw_payload = client.fetch_raw_fulltext(_doi(arxiv_id), {})
        article = client.to_article_model({}, raw_payload)
        markdown = article.to_ai_markdown(asset_profile="none", max_tokens="full_text")

        self.assertEqual(raw_payload.content.route_kind, "html")
        self.assertEqual(article.source, "arxiv_html")
        self.assertEqual(
            article.metadata.title,
            "Emo: Pretraining Mixture of Experts<br>for Emergent Modularity",
        )
        self.assertEqual(
            article.metadata.authors[:3], ["Ryan Wang", "Akshita Bhagia", "Sewon Min"]
        )
        self.assertNotIn("# Untitled Article", markdown)
        self.assertTrue(
            any(
                "arXiv abstract metadata unavailable" in warning
                for warning in raw_payload.warnings
            )
        )
        self.assertEqual(
            [call["url"] for call in transport.calls],
            [canonical_arxiv_abs_url(arxiv_id), canonical_arxiv_html_url(arxiv_id)],
        )

    def test_abstract_metadata_success_takes_priority_over_html_frontmatter_metadata(
        self,
    ) -> None:
        arxiv_id = "2605.06663v1"
        payload = json.loads(json.dumps(_api_payload(arxiv_id)))
        payload["raw_result"]["title"] = "API Preferred Title"
        payload["raw_result"]["authors"] = ["API Author", "HTML Merge Author"]
        transport = _html_transport(
            arxiv_id, api_body=_abstract_from_raw_result(payload["raw_result"])
        )
        client = replay_client(transport, {})

        raw_payload = client.fetch_raw_fulltext(_doi(arxiv_id), {})
        article = client.to_article_model({}, raw_payload)

        self.assertEqual(raw_payload.content.route_kind, "html")
        self.assertEqual(article.metadata.title, "API Preferred Title")
        self.assertEqual(
            article.metadata.authors, ["Ryan Wang", "Akshita Bhagia", "Sewon Min"]
        )
        self.assertNotEqual(
            raw_payload.content.merged_metadata["title"],
            "Emo: Pretraining Mixture of Experts<br>for Emergent Modularity",
        )

    def test_abstract_enrichment_fills_authors_when_html_has_no_author_dom(
        self,
    ) -> None:
        arxiv_id = "2605.05255v1"
        repeated_body = " ".join(
            [
                "This synthetic arXiv article describes storm-scale machine learning experiments, reproducible evaluation protocols, and measured forecasting outcomes."
                for _ in range(80)
            ]
        )
        html_body = f"""
        <html><body><article class="ltx_document">
          <h1 class="ltx_title ltx_title_document">HTML Title Without Author Nodes</h1>
          <div id="abstract" class="ltx_abstract">
            <h6 class="ltx_title ltx_title_abstract">Abstract.</h6>
            <p>This abstract intentionally has no author-bearing DOM nearby.</p>
          </div>
          <section id="S1" class="ltx_section">
            <h2 class="ltx_title ltx_title_section">1 Introduction</h2>
            <p>{repeated_body}</p>
          </section>
          <section id="S2" class="ltx_section">
            <h2 class="ltx_title ltx_title_section">2 Experiments</h2>
            <p>{repeated_body}</p>
          </section>
          <section id="bib" class="ltx_bibliography">
            <h2 class="ltx_title ltx_title_bibliography">References</h2>
            <ul><li class="ltx_bibitem">Example Author. Example reference. 2026.</li></ul>
          </section>
        </article></body></html>
        """.encode()
        api_raw = {
            "entry_id": f"http://arxiv.org/abs/{arxiv_id}",
            "updated": "2026-05-08T12:00:00+00:00",
            "published": "2026-05-08T12:00:00+00:00",
            "title": "API Title With Complete Authors",
            "authors": ["Stuart Edris", "Amy McGovern", "Jason Hickey"],
            "summary": "API abstract for the synthetic arXiv author enrichment replay.",
            "comment": None,
            "journal_ref": None,
            "doi": None,
            "primary_category": "cs.LG",
            "categories": ["cs.LG", "physics.ao-ph"],
            "pdf_url": canonical_arxiv_pdf_url(arxiv_id),
            "short_id": arxiv_id,
        }
        transport = _html_transport(
            arxiv_id,
            html_body=html_body,
            api_body=_abstract_from_raw_result(api_raw),
        )
        client = replay_client(transport, {})

        raw_payload = client.fetch_raw_fulltext(_doi(arxiv_id), {})
        article = client.to_article_model({}, raw_payload)

        self.assertEqual(raw_payload.content.route_kind, "html")
        self.assertEqual(
            article.metadata.authors,
            ["Stuart Edris", "Amy McGovern", "Jason Hickey"],
        )
        self.assertEqual(article.metadata.title, "API Title With Complete Authors")
        self.assertEqual(raw_payload.warnings, [])
        self.assertEqual(
            [call["url"] for call in transport.calls],
            [canonical_arxiv_abs_url(arxiv_id), canonical_arxiv_html_url(arxiv_id)],
        )

    def test_pdf_without_verified_metadata_rejected(
        self,
    ) -> None:
        arxiv_id = "2006.11239v2"
        transport = _html_404_then_pdf_transport(arxiv_id)
        transport.responses[("GET", canonical_arxiv_abs_url(arxiv_id))] = (
            RequestFailure(429, "Unavailable")
        )
        client = replay_client(transport, {})

        with self.assertRaises(ProviderFailure) as failure:
            client.fetch_raw_fulltext(_doi(arxiv_id), {})
        self.assertIn(
            "does not establish the requested article DOI or title",
            str(failure.exception),
        )
        self.assertEqual(
            [call["url"] for call in transport.calls],
            [
                canonical_arxiv_abs_url(arxiv_id),
                canonical_arxiv_html_url(arxiv_id),
                canonical_arxiv_pdf_url(arxiv_id),
            ],
        )

    def test_abstract_parse_failure_keeps_html_fulltext_payload(self) -> None:
        arxiv_id = "2605.06663v1"
        transport = _html_transport(
            arxiv_id,
            extra_responses={
                ("GET", canonical_arxiv_abs_url(arxiv_id)): http_response(
                    canonical_arxiv_abs_url(arxiv_id),
                    b"<feed",
                    "text/html",
                )
            },
        )
        client = replay_client(transport, {})

        raw_payload = client.fetch_raw_fulltext(_doi(arxiv_id), {})

        self.assertEqual(raw_payload.content.route_kind, "html")
        self.assertEqual(raw_payload.content.merged_metadata["arxiv_id"], arxiv_id)
        self.assertTrue(
            any(
                "arXiv abstract metadata unavailable" in warning
                for warning in raw_payload.warnings
            )
        )
        self.assertEqual(
            [call["url"] for call in transport.calls],
            [canonical_arxiv_abs_url(arxiv_id), canonical_arxiv_html_url(arxiv_id)],
        )

    def test_html_route_extracts_sections_abstract_formulas_and_citations_from_fixture(
        self,
    ) -> None:
        arxiv_id = "2605.06663v1"
        metadata = _metadata(arxiv_id)
        transport = _html_transport(arxiv_id)
        client = replay_client(transport, {})

        raw_payload = client.fetch_raw_fulltext(metadata["doi"], metadata)
        article = client.to_article_model(metadata, raw_payload)
        markdown = raw_payload.content.markdown_text

        self.assertEqual(raw_payload.content.route_kind, "html")
        self.assertEqual(
            raw_payload.content.source_url, canonical_arxiv_html_url(arxiv_id)
        )
        self.assertEqual(article.source, "arxiv_html")
        self.assertEqual(article.quality.content_kind, "fulltext")
        self.assertIn(
            trace_facts(trace_event("fulltext", "arxiv_html", "ok")),
            trace_facts(article.trace),
        )
        self.assertIn("## Abstract", markdown)
        self.assertIn("## 1 Introduction", markdown)
        self.assertIn(
            "## References (",
            article.to_ai_markdown(include_refs="all", max_tokens="full_text"),
        )
        self.assertIn("$$", markdown)
        self.assertIn("](" + canonical_arxiv_html_url(arxiv_id) + "#bib.", markdown)
        self.assertGreaterEqual(len(article.sections), 5)
        self.assertGreater(len(article.references), 0)
        self.assertGreater(len(raw_payload.content.extracted_assets), 0)
        self.assertEqual(
            raw_payload.content.merged_metadata["references"][0]["year"], "2020"
        )
        self.assertIn(
            "PIQA", raw_payload.content.merged_metadata["references"][0]["raw"]
        )
        self.assertTrue(
            raw_payload.content.extracted_assets[0]["url"].startswith(
                "https://arxiv.org/html/"
            )
        )
        self.assertEqual(
            [call["url"] for call in transport.calls],
            [canonical_arxiv_abs_url(arxiv_id), canonical_arxiv_html_url(arxiv_id)],
        )
        diagnostics = raw_payload.content.diagnostics["extraction"]
        self.assertEqual(diagnostics["parser"], "latexml_html")
        self.assertGreaterEqual(diagnostics["word_count"], 500)
        self.assertGreaterEqual(diagnostics["formula_block_count"], 1)
        self.assertEqual(diagnostics["reference_count"], len(article.references))
        self.assertEqual(
            diagnostics["asset_count"], len(raw_payload.content.extracted_assets)
        )
        self.assertGreaterEqual(diagnostics["table_block_rendered_count"], 1)
        self.assertEqual(diagnostics["semantic_block_loss_count"], 0)

    def test_html_route_preserves_tables_and_cleans_error_and_alt_noise(self) -> None:
        table_cases = {
            "2605.06598v1": (
                "**Table 1:** Parameter values used for analysis and simulations.",
                "<tr><td>$c_{1}=0.002$</td><td>$c_{5}=0.02$</td>",
            ),
            "2605.06667v1": (
                "**Table 1.** **Joint camera and character control.**",
                "| Uni3C",
            ),
        }
        for arxiv_id, expected_fragments in table_cases.items():
            with self.subTest(arxiv_id=arxiv_id):
                extraction = _arxiv_html._extract_arxiv_html_markdown(
                    _fixture_html(arxiv_id).decode("utf-8"),
                    canonical_arxiv_html_url(arxiv_id),
                    metadata=_metadata(arxiv_id),
                )
                for expected in expected_fragments:
                    self.assertIn(expected, extraction.markdown_text)
                self.assertNotIn("Refer to caption", extraction.markdown_text)
                diagnostics = extraction.diagnostics["extraction"]
                self.assertGreaterEqual(diagnostics["table_block_rendered_count"], 1)
                self.assertEqual(diagnostics["semantic_block_loss_count"], 0)

        error_extraction = _arxiv_html._extract_arxiv_html_markdown(
            _fixture_html("2605.06653v1").decode("utf-8"),
            canonical_arxiv_html_url("2605.06653v1"),
            metadata=_metadata("2605.06653v1"),
        )
        self.assertNotIn(r"\addsec", error_extraction.markdown_text)
        self.assertGreaterEqual(
            error_extraction.diagnostics["extraction"]["latexml_error_nodes_removed"], 1
        )
        self.assertEqual(
            error_extraction.diagnostics["extraction"]["reference_count"], 0
        )

    def test_html_route_normalizes_math_without_duplicate_fallback_text(self) -> None:
        for arxiv_id in HTML_ROUTE_IDS:
            with self.subTest(arxiv_id=arxiv_id):
                extraction = _arxiv_html._extract_arxiv_html_markdown(
                    _fixture_html(arxiv_id).decode("utf-8"),
                    canonical_arxiv_html_url(arxiv_id),
                    metadata=_metadata(arxiv_id),
                )
                self.assertNotIn("[Formula unavailable]", extraction.markdown_text)
                self.assertGreater(
                    extraction.diagnostics["extraction"]["math_nodes_normalized"], 0
                )

        extraction = _arxiv_html._extract_arxiv_html_markdown(
            _fixture_html("2605.06667v1").decode("utf-8"),
            canonical_arxiv_html_url("2605.06667v1"),
            metadata=_metadata("2605.06667v1"),
        )
        all_asset_captions = "\n".join(
            str(asset.get("caption") or "") for asset in extraction.extracted_assets
        )
        self.assertIn("$N_{D}$", extraction.markdown_text)
        self.assertIn("$N_{D}$", all_asset_captions)
        self.assertNotIn("N D N_{D}", extraction.markdown_text)
        self.assertNotIn("N D N_{D}", all_asset_captions)

    def test_html_route_renders_ordered_lists_as_markdown_numbers(self) -> None:
        extraction = _arxiv_html._extract_arxiv_html_markdown(
            _fixture_html("2605.06556v1").decode("utf-8"),
            canonical_arxiv_html_url("2605.06556v1"),
            metadata=_metadata("2605.06556v1"),
        )

        self.assertIn("1. Assign each state zero seats", extraction.markdown_text)
        self.assertIn(
            "2. Calculate each state’s priority value", extraction.markdown_text
        )
        self.assertNotIn("- 1.\nAssign each state", extraction.markdown_text)
        self.assertNotIn("- 1. Assign each state", extraction.markdown_text)

    def test_html_route_strips_visible_unordered_list_markers_once(self) -> None:
        for arxiv_id in ("2605.06556v1", "2605.06665v1", "2605.06667v1"):
            with self.subTest(arxiv_id=arxiv_id):
                extraction = _arxiv_html._extract_arxiv_html_markdown(
                    _fixture_html(arxiv_id).decode("utf-8"),
                    canonical_arxiv_html_url(arxiv_id),
                    metadata=_metadata(arxiv_id),
                )
                self.assertNotIn("- •", extraction.markdown_text)

        extraction = _arxiv_html._extract_arxiv_html_markdown(
            _fixture_html("2605.06667v1").decode("utf-8"),
            canonical_arxiv_html_url("2605.06667v1"),
            metadata=_metadata("2605.06667v1"),
        )
        self.assertIn("- **Zero-shot joint control.**", extraction.markdown_text)

    def test_html_route_inlines_single_official_html_figure_without_trailing_figures(
        self,
    ) -> None:
        arxiv_id = "2605.06556v1"
        metadata = _metadata(arxiv_id)
        client = replay_client(_html_transport(arxiv_id), {})
        raw_payload = client.fetch_raw_fulltext(metadata["doi"], metadata)
        downloaded_assets = _downloaded_html_assets(raw_payload)

        article = client.to_article_model(
            metadata, raw_payload, downloaded_assets=downloaded_assets
        )
        markdown = article.to_ai_markdown(asset_profile="body", max_tokens="full_text")

        self.assertIn("![Figure 1](body_assets/fig_1_tau_picture.png)", markdown)
        self.assertLess(
            markdown.index("![Figure 1](body_assets/fig_1_tau_picture.png)"),
            markdown.index("**Figure 1:**"),
        )
        self.assertNotIn("\n## Figures\n", markdown)
        from paper_fetch.models.markdown import iter_markdown_images

        self.assertTrue(
            all(
                not image.url.startswith("https://arxiv.org/html/")
                for image in iter_markdown_images(markdown)
            )
        )
        _check_figure_origins(arxiv_id, article, markdown)

    def test_html_route_uses_dom_id_labels_for_captionless_panel_figures(self) -> None:
        arxiv_id = "2605.06598v1"
        metadata = _metadata(arxiv_id)
        client = replay_client(_html_transport(arxiv_id), {})
        raw_payload = client.fetch_raw_fulltext(metadata["doi"], metadata)
        downloaded_assets = _downloaded_html_assets(raw_payload)

        article = client.to_article_model(
            metadata, raw_payload, downloaded_assets=downloaded_assets
        )
        markdown = article.to_ai_markdown(asset_profile="body", max_tokens="full_text")
        asset_captions = "\n".join(
            str(asset.get("caption") or "")
            for asset in raw_payload.content.extracted_assets
        )

        self.assertNotIn("\n## Figures\n", markdown)
        self.assertIn("![Figure 2.2](body_assets/gc0oo4.png)", markdown)
        self.assertLess(
            markdown.index("![Figure 2.2](body_assets/gc0oo4.png)"),
            markdown.index("**Figure 2:** Phase portraits projected"),
        )
        self.assertIn(
            "Figure 2.2",
            [asset.get("heading") for asset in raw_payload.content.extracted_assets],
        )
        self.assertNotIn("Refer to caption", markdown)
        self.assertNotIn("Refer to caption", asset_captions)
        _check_figure_origins(arxiv_id, article, markdown)

    def test_html_route_extracts_multi_image_multi_caption_figures(self) -> None:
        arxiv_id = "2605.06667v1"
        extraction = _arxiv_html._extract_arxiv_html_markdown(
            _fixture_html(arxiv_id).decode("utf-8"),
            canonical_arxiv_html_url(arxiv_id),
            metadata=_metadata(arxiv_id),
        )
        assets_by_basename = {
            str(asset.get("url") or "").rsplit("/", 1)[-1]: asset
            for asset in extraction.extracted_assets
        }

        self.assertEqual(assets_by_basename["x8.png"]["heading"], "Figure 9")
        self.assertEqual(assets_by_basename["x9.png"]["heading"], "Figure 10")
        self.assertEqual(
            assets_by_basename["diff_scenes_1.jpg"]["heading"], "Figure 11"
        )
        self.assertEqual(
            assets_by_basename["diff_scenes_2.jpg"]["heading"], "Figure 12"
        )
        self.assertEqual(assets_by_basename["x10.png"]["heading"], "Figure 13")
        self.assertIn("**Figure 10.** **Different cameras.**", extraction.markdown_text)
        self.assertIn(
            "**Figure 12.** **Different scenes and different cameras.**",
            extraction.markdown_text,
        )
        self.assertIn(
            "**Figure 13.** **Multi-character results.**", extraction.markdown_text
        )

    def test_html_route_keeps_all_images_from_shared_caption_figures(self) -> None:
        arxiv_id = "2605.06665v1"
        extraction = _arxiv_html._extract_arxiv_html_markdown(
            _fixture_html(arxiv_id).decode("utf-8"),
            canonical_arxiv_html_url(arxiv_id),
            metadata=_metadata(arxiv_id),
        )
        basenames = {
            str(asset.get("url") or "").rsplit("/", 1)[-1]
            for asset in extraction.extracted_assets
        }

        self.assertIn("x2.png", basenames)
        self.assertIn("x3.png", basenames)
        self.assertEqual(
            [
                asset.get("heading")
                for asset in extraction.extracted_assets
                if str(asset.get("url") or "").endswith(("x2.png", "x3.png"))
            ],
            ["Figure 2", "Figure 2"],
        )

    def test_html_route_inlines_all_images_from_shared_caption_figures_once(
        self,
    ) -> None:
        arxiv_id = "2605.06665v1"
        metadata = _metadata(arxiv_id)
        client = replay_client(_html_transport(arxiv_id), {})
        raw_payload = client.fetch_raw_fulltext(metadata["doi"], metadata)
        downloaded_assets = _downloaded_html_assets(raw_payload)

        article = client.to_article_model(
            metadata, raw_payload, downloaded_assets=downloaded_assets
        )
        markdown = article.to_ai_markdown(asset_profile="body", max_tokens="full_text")
        caption = "**Figure 2:** Efficiency and granularity sweeps for UniPool."

        self.assertIn("![Figure 2](body_assets/x2.png)", markdown)
        self.assertIn("![Figure 2](body_assets/x3.png)", markdown)
        self.assertEqual(markdown.count(caption), 1)
        self.assertLess(
            markdown.index("![Figure 2](body_assets/x2.png)"), markdown.index(caption)
        )
        self.assertLess(
            markdown.index("![Figure 2](body_assets/x3.png)"), markdown.index(caption)
        )
        self.assertNotRegex(markdown, r"!\[[^\]]*Efficiency and granularity")
        self.assertNotIn("\n## Figures\n", markdown)
        _check_figure_origins(arxiv_id, article, markdown)

    def test_html_route_normalizes_footnotes_tables_and_image_alt_noise(self) -> None:
        arxiv_id = "2605.06665v1"
        metadata = _metadata(arxiv_id)
        client = replay_client(_html_transport(arxiv_id), {})
        raw_payload = client.fetch_raw_fulltext(metadata["doi"], metadata)
        downloaded_assets = _downloaded_html_assets(raw_payload)

        article = client.to_article_model(
            metadata, raw_payload, downloaded_assets=downloaded_assets
        )
        markdown = article.to_ai_markdown(asset_profile="body", max_tokens="full_text")
        image_alts = [
            match.group(1)
            for match in re.finditer(r"!\[([^\]]*)\]\(([^)]+)\)", markdown)
        ]

        self.assertNotIn("****", raw_payload.content.markdown_text)
        self.assertNotIn("Column 1", raw_payload.content.markdown_text)
        self.assertNotIn("Column 2", raw_payload.content.markdown_text)
        self.assertNotIn("<sup>1</sup><sup>1</sup>1", raw_payload.content.markdown_text)
        self.assertIn(
            visible_markdown("<sup>1</sup> Appendix Table 6 reports"),
            visible_markdown(raw_payload.content.markdown_text),
        )
        self.assertIn(
            '<tr><td colspan="11"><em>Main scales (default 8E / top-1 MoE)</em></td></tr>',
            raw_payload.content.markdown_text,
        )
        self.assertNotIn(
            "Main scales (default 8E / top-1 MoE) | Main scales",
            raw_payload.content.markdown_text,
        )
        self.assertTrue(image_alts)
        self.assertTrue(all("$" not in alt for alt in image_alts))
        self.assertTrue(all(alt != "Figure" for alt in image_alts))
        self.assertTrue(all(len(alt) <= 40 for alt in image_alts))
        from paper_fetch.models.markdown import iter_markdown_images

        self.assertTrue(
            all(
                not image.url.startswith("https://arxiv.org/html/")
                for image in iter_markdown_images(markdown)
            )
        )
        self.assertNotIn("Refer to caption", markdown)

    def test_html_route_omits_bare_table_heading_for_unnumbered_tables(self) -> None:
        extraction = _arxiv_html._extract_arxiv_html_markdown(
            _fixture_html("2605.06556v1").decode("utf-8"),
            canonical_arxiv_html_url("2605.06556v1"),
            metadata=_metadata("2605.06556v1"),
        )

        self.assertNotIn("**Table**", extraction.markdown_text)
        self.assertNotIn("****", extraction.markdown_text)
        self.assertIn("| Method", extraction.markdown_text)
        self.assertIn(
            "**Table 1:** Approximate probabilities", extraction.markdown_text
        )

    def test_html_route_retains_cross_column_table_titles_and_keeps_pipe_tables_valid(
        self,
    ) -> None:
        extraction = _arxiv_html._extract_arxiv_html_markdown(
            _fixture_html("2605.06556v1").decode("utf-8"),
            canonical_arxiv_html_url("2605.06556v1"),
            metadata=_metadata("2605.06556v1"),
        )
        markdown = extraction.markdown_text

        self.assertIn(
            r'<th colspan="5"><strong>Probability of Quota Violations Caused by Nonzero Allocation with $(1,x,y)$ uniform on $\{1&lt;x&lt;y\}$</strong></th>',
            markdown,
        )
        self.assertNotIn(
            "| Probability of Quota Violations Caused by Nonzero Allocation\nwith",
            markdown,
        )
        for block in re.split(r"\n\s*\n", markdown):
            pipe_lines = [line for line in block.splitlines() if line.startswith("|")]
            if len(pipe_lines) < 2:
                continue
            self.assertEqual(
                {line.count("|") for line in pipe_lines}, {pipe_lines[0].count("|")}
            )

    def test_html_route_collapses_plain_prose_hard_linebreaks_in_real_arxiv_fixtures(
        self,
    ) -> None:
        for arxiv_id in ("2605.06598v1", "2605.06653v1", "2605.06659v1"):
            with self.subTest(arxiv_id=arxiv_id):
                extraction = _arxiv_html._extract_arxiv_html_markdown(
                    _fixture_html(arxiv_id).decode("utf-8"),
                    canonical_arxiv_html_url(arxiv_id),
                    metadata=_metadata(arxiv_id),
                )

                self.assertEqual(
                    _multiline_plain_prose_blocks(extraction.markdown_text), []
                )

    def test_html_route_keeps_images_but_suppresses_repeated_appendix_captions(
        self,
    ) -> None:
        arxiv_id = "2605.06667v1"
        metadata = _metadata(arxiv_id)
        client = replay_client(_html_transport(arxiv_id), {})
        raw_payload = client.fetch_raw_fulltext(metadata["doi"], metadata)
        downloaded_assets = _downloaded_html_assets(raw_payload, limit=5)

        article = client.to_article_model(
            metadata, raw_payload, downloaded_assets=downloaded_assets
        )
        markdown = article.to_ai_markdown(asset_profile="body", max_tokens="full_text")

        self.assertNotIn("\n## Figures\n", markdown)
        self.assertIn("![Figure 4](body_assets/x4.png)", markdown)
        self.assertIn("![Figure 5](body_assets/x5.png)", markdown)
        self.assertLess(
            markdown.index("![Figure 4](body_assets/x4.png)"),
            markdown.index("**Figure 4.**"),
        )
        self.assertLess(
            markdown.index("![Figure 5](body_assets/x5.png)"),
            markdown.index("**Figure 5.**"),
        )
        self.assertEqual(
            visible_markdown(markdown).count(
                "Overview. ActCam enables zero-shot joint control"
            ),
            1,
        )
        self.assertEqual(markdown.count("Effect of $N_{D}$ on VBench score"), 1)
        self.assertNotIn("N D N_{D}", markdown)

    def test_html_route_preserves_algorithm_listing_from_fixture(self) -> None:
        arxiv_id = "2605.06665v1"
        extraction = _arxiv_html._extract_arxiv_html_markdown(
            _fixture_html(arxiv_id).decode("utf-8"),
            canonical_arxiv_html_url(arxiv_id),
            metadata=_metadata(arxiv_id),
        )
        markdown = extraction.markdown_text

        self.assertIn(
            "**Algorithm 1** Monte Carlo estimation of NormRouter scale constant",
            markdown,
        )
        from bs4 import BeautifulSoup
        from markdown_it import MarkdownIt

        rendered = BeautifulSoup(
            MarkdownIt("commonmark", {"html": True}).render(markdown), "lxml"
        )
        self.assertTrue(
            any("return" in paragraph.get_text() for paragraph in rendered.select("p"))
        )
        self.assertFalse(
            any("$" in code.get_text() for code in rendered.select("pre code"))
        )
        self.assertIn("**Input:** Number of experts", markdown)
        self.assertIn("return", markdown)
        diagnostics = extraction.diagnostics["extraction"]
        self.assertEqual(diagnostics["listing_block_count"], 1)
        self.assertEqual(markdown.count("**Algorithm 1**"), 1)
        algorithm = BeautifulSoup(_fixture_html(arxiv_id), "lxml").find(id="algorithm1")
        assert algorithm.select_one(":scope > .ltx_listing + figcaption")
        self.assertLess(
            markdown.index("**Input:** Number of experts"), markdown.index("**return**")
        )
        self.assertLess(markdown.index("**return**"), markdown.index("**Algorithm 1**"))
        self.assertEqual(extraction.warnings, [])

    def test_arxiv_html_metrics_section_remains_renderable_body_content(self) -> None:
        arxiv_id = "2605.06667v1"
        metadata = _metadata(arxiv_id)
        client = replay_client(_html_transport(arxiv_id), {})

        raw_payload = client.fetch_raw_fulltext(metadata["doi"], metadata)
        article = client.to_article_model(metadata, raw_payload)
        markdown = article.to_ai_markdown(asset_profile="none")

        metrics_sections = [
            section for section in article.sections if section.heading == "Metrics."
        ]
        extracted = [
            s for s in raw_payload.content.body_sections if s.heading == "Metrics."
        ]
        self.assertTrue(metrics_sections)
        self.assertTrue(all(section.kind == "body" for section in metrics_sections))
        self.assertTrue(extracted)
        self.assertEqual(
            [(s.kind, s.source_selector) for s in extracted],
            [(s.kind, s.source_selector) for s in metrics_sections],
        )
        self.assertIn("**Table 1.** **Joint camera and character control.**", markdown)
        self.assertIn("| Uni3C", markdown)
        self.assertIn("| **ActCam (Ours)**", markdown)

    def test_arxiv_html_sections_are_limited_to_article_dom(self) -> None:
        repeated_body = " ".join(
            [
                "This synthetic arXiv article sentence describes reproducible experiments, controlled baselines, measured outcomes, and detailed analysis."
                for _ in range(70)
            ]
        )
        html = f"""
        <html>
          <body>
            <aside>
              <h2>Metrics</h2>
              <p>Article views, download counts, and citation widgets belong to page chrome.</p>
            </aside>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">Synthetic arXiv DOM Rule</h1>
              <div id="abstract1" class="ltx_abstract">
                <h6 class="ltx_title ltx_title_abstract">Abstract.</h6>
                <p>This abstract summarizes the synthetic replay.</p>
              </div>
              <section id="S1" class="ltx_section">
                <h2 class="ltx_title ltx_title_section">1 Introduction</h2>
                <p>{repeated_body}</p>
              </section>
              <section id="S2" class="ltx_section">
                <h2 class="ltx_title ltx_title_section">2 Experiments</h2>
                <section id="S2.SS1" class="ltx_subsection">
                  <h3 class="ltx_title ltx_title_subsection">2.1 Setup</h3>
                  <p>{repeated_body}</p>
                  <h5 class="ltx_title ltx_title_paragraph">Metrics.</h5>
                  <p>{repeated_body}</p>
                  <figure class="ltx_table" id="S2.T1">
                    <figcaption><span class="ltx_tag ltx_tag_table">Table 1. </span>Synthetic metric scores.</figcaption>
                    <table class="ltx_tabular">
                      <tr><th>Method</th><th>Score</th></tr>
                      <tr><td>Baseline</td><td>0.51</td></tr>
                      <tr><td>ActCam</td><td>0.74</td></tr>
                    </table>
                  </figure>
                </section>
              </section>
              <section id="bib" class="ltx_bibliography">
                <h2 class="ltx_title ltx_title_bibliography">References</h2>
                <ul><li class="ltx_bibitem">Example Author. Example reference. 2026.</li></ul>
              </section>
            </article>
          </body>
        </html>
        """
        metadata = {**_metadata("2605.06667v1"), "title": "Synthetic arXiv DOM Rule"}

        extraction = _arxiv_html._extract_arxiv_html_markdown(
            html,
            canonical_arxiv_html_url("2605.06667v1"),
            metadata=metadata,
        )

        sections = extraction.body_sections
        self.assertEqual(
            [s.kind for s in sections if s.heading == "Metrics."], ["body"]
        )
        self.assertFalse(any(s.heading == "Metrics" for s in sections))
        self.assertIn("#### Metrics.", extraction.markdown_text)
        self.assertIn("**Table 1.** Synthetic metric scores.", extraction.markdown_text)
        self.assertIn("| ActCam", extraction.markdown_text)
        self.assertIn("0.74", extraction.markdown_text)
        self.assertNotIn("Article views", extraction.markdown_text)

    def test_html_route_downloads_body_figure_assets_for_body_profile(self) -> None:
        arxiv_id = "2605.06663v1"
        metadata = _metadata(arxiv_id)
        transport = _html_transport(arxiv_id)
        client = replay_client(transport, {})

        raw_payload = client.fetch_raw_fulltext(metadata["doi"], metadata)
        source_url = f"https://arxiv.org/e-print/{arxiv_id}"
        transport.responses[("GET", source_url)] = http_response(
            source_url,
            source_tar(
                {
                    "main.tex": (
                        rb"\documentclass{article}"
                        rb"\begin{document}\end{document}"
                    )
                }
            ),
            "application/gzip",
        )
        for asset in raw_payload.content.extracted_assets:
            for field in ("url", "full_size_url", "preview_url"):
                url = str(asset.get(field) or "")
                if url:
                    transport.responses[("GET", url)] = http_response(
                        url, PNG_1X1, "image/png"
                    )

        with (
            tempfile.TemporaryDirectory() as tmpdir,
        ):
            result = client.fetch_result(
                metadata["doi"], metadata, Path(tmpdir), asset_profile="body"
            )
            self.assertEqual(result.content.route_kind, "html")
            self.assertGreater(len(result.article.assets), 0)
            self.assertTrue(
                all(
                    asset.path and Path(asset.path).is_file()
                    for asset in result.article.assets
                )
            )
            markdown = result.article.to_ai_markdown(asset_profile="body")
            self.assertGreater(markdown.count("!["), 0)
            non_asset_urls = {
                canonical_arxiv_html_url(arxiv_id),
                canonical_arxiv_abs_url(arxiv_id),
                source_url,
            }
            asset_calls = [
                call for call in transport.calls if call["url"] not in non_asset_urls
            ]
            self.assertGreater(len(asset_calls), 0)
            self.assertTrue(
                all(
                    call["headers"]["Accept"] == arxiv.ARXIV_IMAGE_ACCEPT
                    for call in asset_calls
                )
            )
            self.assertTrue(
                all(
                    "text/html" not in call["headers"]["Accept"] for call in asset_calls
                )
            )

    def test_html_route_asset_download_limits_concurrency_and_retries_network_failures(
        self,
    ) -> None:
        arxiv_id = "2605.06663v1"
        metadata = _metadata(arxiv_id)
        transport = _html_transport(arxiv_id)
        client = replay_client(transport, {})
        raw_payload = client.fetch_raw_fulltext(metadata["doi"], metadata)
        extracted_assets = [
            dict(item) for item in raw_payload.content.extracted_assets[:3]
        ]
        self.assertGreaterEqual(len(extracted_assets), 3)
        raw_payload.content = replace(
            raw_payload.content, extracted_assets=extracted_assets
        )
        first_asset, retried_asset, non_image_asset = extracted_assets

        def identity(asset):
            return {field: asset[field] for field in ("object_id", "representation_id")}

        retryable_failure = {
            **identity(retried_asset),
            "kind": "figure",
            "heading": retried_asset.get("heading", "Figure"),
            "caption": retried_asset.get("caption", ""),
            "source_url": retried_asset.get("url", ""),
            "reason": "transport failed before a response",
            "error_category": RequestErrorCategory.TLS_ERROR.value,
            "section": "body",
        }
        non_retryable_failure = {
            **identity(first_asset),
            "kind": "figure",
            "heading": first_asset.get("heading", "Figure"),
            "caption": first_asset.get("caption", ""),
            "source_url": first_asset.get("url", ""),
            "status": 404,
            "reason": "HTTP 404 for arXiv image",
            "section": "body",
        }
        non_image_failure = {
            **identity(non_image_asset),
            "kind": "figure",
            "heading": non_image_asset.get("heading", "Figure"),
            "caption": non_image_asset.get("caption", ""),
            "source_url": non_image_asset.get("url", ""),
            "status": 200,
            "content_type": "text/html; charset=utf-8",
            "reason": "Asset candidate did not return image content (content-type: text/html; charset=utf-8).",
            "section": "body",
        }
        initial_download = {
            **identity(first_asset),
            "kind": "figure",
            "heading": first_asset.get("heading", "Figure"),
            "path": "/tmp/first.png",
            "download_url": first_asset.get("url", ""),
        }
        retry_download = {
            **identity(retried_asset),
            "kind": "figure",
            "heading": retried_asset.get("heading", "Figure"),
            "path": "/tmp/retried.png",
            "download_url": retried_asset.get("url", ""),
        }

        context = RuntimeContext(env={"PAPER_FETCH_ASSET_DOWNLOAD_CONCURRENCY": "8"})
        try:
            with (
                tempfile.TemporaryDirectory() as tmpdir,
                mock.patch.object(
                    _arxiv_asset_strategy,
                    "download_arxiv_source_figure_assets",
                    return_value={
                        "assets": [],
                        "asset_failures": [
                            {
                                **identity(item),
                                "kind": "figure",
                                "heading": item.get("heading", "Figure"),
                                "caption": item.get("caption", ""),
                                "reason": "arxiv_source_figure_not_matched",
                                "source_url": f"https://arxiv.org/e-print/{arxiv_id}",
                            }
                            for item in extracted_assets
                        ],
                    },
                ),
                mock.patch.object(
                    html_assets,
                    "download_assets",
                    side_effect=[
                        {
                            "assets": [initial_download],
                            "asset_failures": [
                                retryable_failure,
                                non_retryable_failure,
                                non_image_failure,
                            ],
                        },
                        {"assets": [retry_download], "asset_failures": []},
                    ],
                ) as downloader,
            ):
                result = client.download_related_assets(
                    metadata["doi"],
                    metadata,
                    raw_payload,
                    Path(tmpdir),
                    asset_profile="body",
                    context=context,
                )
        finally:
            context.close()

        source_attempt = {
            "stage": "arxiv_source",
            "reason": "arxiv_source_figure_not_matched",
            "source_url": f"https://arxiv.org/e-print/{arxiv_id}",
        }
        self.assertEqual(
            result["assets"],
            [
                {**download, "recovery_attempts": [source_attempt]}
                for download in (initial_download, retry_download)
            ],
        )
        self.assertEqual(
            result["asset_failures"],
            [
                {**failure, "recovery_attempts": [source_attempt]}
                for failure in (non_retryable_failure, non_image_failure)
            ],
        )
        for call in downloader.call_args_list:
            self.assertEqual(call.kwargs["options"].asset_download_concurrency, 8)
            self.assertEqual(call.kwargs["options"].route_name, "source_assets")
            self.assertIs(call.args[1], client.transport)
        retried_request = downloader.call_args_list[1].kwargs["assets"]
        self.assertEqual(len(retried_request), 1)
        self.assertEqual(retried_request[0]["url"], retried_asset["url"])
        self.assertEqual(identity(retried_request[0]), identity(retried_asset))
        self.assertIn(
            "official_full_size_not_exposed",
            retried_request[0]["provenance"],
        )
        for call in downloader.call_args_list:
            self.assertEqual(
                call.kwargs["options"].headers["Accept"],
                arxiv.ARXIV_IMAGE_ACCEPT,
            )
            self.assertNotIn("text/html", call.kwargs["options"].headers["Accept"])

    def test_html_route_asset_partial_failure_surfaces_quality_diagnostics(
        self,
    ) -> None:
        arxiv_id = "2605.06663v1"
        metadata = _metadata(arxiv_id)
        client = replay_client(_html_transport(arxiv_id), {})
        raw_payload = client.fetch_raw_fulltext(metadata["doi"], metadata)
        failure = {
            "kind": "figure",
            "heading": "Figure 1",
            "source_url": "https://arxiv.org/html/2605.06663v1/x1.png",
            "reason": "Network error for arXiv image: timed out",
            "section": "body",
        }

        article = client.to_article_model(
            metadata, raw_payload, asset_failures=[failure]
        )

        self.assertTrue(
            any(
                "arXiv related assets were only partially downloaded" in warning
                for warning in article.quality.warnings
            )
        )
        self.assertEqual(article.quality.asset_failures, [failure])

    def test_html_route_asset_profile_none_skips_asset_downloads(self) -> None:
        arxiv_id = "2605.06663v1"
        metadata = _metadata(arxiv_id)
        transport = _html_transport(arxiv_id)
        client = replay_client(transport, {})

        with tempfile.TemporaryDirectory() as tmpdir:
            result = client.fetch_result(
                metadata["doi"], metadata, Path(tmpdir), asset_profile="none"
            )

        self.assertEqual(result.content.route_kind, "html")
        self.assertGreater(len(result.content.extracted_assets), 0)
        self.assertTrue(result.article.assets)
        self.assertTrue(all(asset.path is None for asset in result.article.assets))
        self.assertEqual(result.artifacts.assets, [])
        self.assertEqual(
            [call["url"] for call in transport.calls],
            [canonical_arxiv_abs_url(arxiv_id), canonical_arxiv_html_url(arxiv_id)],
        )

    def test_html_route_recovers_missing_official_html_images_from_source_archive(
        self,
    ) -> None:
        """asset-download-contract: provider=arxiv"""

        arxiv_id = "2605.06556v1"
        metadata = _metadata(arxiv_id)
        html_body = _fixture_html(arxiv_id).replace(
            b'src="2605.06556v1/fig_1_tau_picture.png"',
            b'src=""',
        )
        source_url = f"https://arxiv.org/e-print/{arxiv_id}"
        source_record, source_archive = _record(
            metadata["doi"],
            "acquisition/template-gaps-2026-09-16/source-response.tar.gz",
        )
        with tarfile.open(fileobj=io.BytesIO(source_archive)) as archive:
            original_image = archive.extractfile("fig_1_tau_picture.png").read()
        self.assertEqual(len(original_image), 40866)
        transport = _html_transport(
            arxiv_id,
            html_body=html_body,
            extra_responses={
                ("GET", source_url): _response(source_record, source_archive)
            },
        )
        client = replay_client(transport, {})

        with tempfile.TemporaryDirectory() as tmpdir:
            result = client.fetch_result(
                metadata["doi"], metadata, Path(tmpdir), asset_profile="body"
            )
            self.assertEqual(result.content.route_kind, "html")
            self.assertTrue(result.artifacts.assets)
            self.assertEqual(len(result.article.assets), 1)
            asset = result.article.assets[0]
            self.assertEqual(asset.download_tier, "full_size")
            self.assertEqual(asset.source_kind, "arxiv_source")
            self.assertEqual(asset.final_fetcher, "direct_http")
            self.assertEqual(asset.source_path, "fig_1_tau_picture.png")
            self.assertTrue(asset.path and Path(asset.path).is_file())
            self.assertEqual(Path(asset.path).read_bytes(), original_image)
            markdown = result.article.to_ai_markdown(asset_profile="body")
            self.assertIn("![Figure 1]", markdown)
            self.assertIn("fig_1_tau_picture.png", markdown)
            self.assertLess(
                markdown.index("![Figure 1]"),
                markdown.index("**Figure 1:**"),
            )
            self.assertNotIn("\n## Figures\n", markdown)
            self._check_recovered_image_replay(
                Path(tmpdir), metadata, result, original_image
            )
        self.assertIn(source_url, [call["url"] for call in transport.calls])

    def _check_recovered_image_replay(self, root, metadata, result, original_image):
        from uuid import uuid4

        from paper_fetch.cli.reextract import _extract, offline_context
        from paper_fetch.delivery.contracts import FetchExecutionOptions
        from paper_fetch.delivery.source_snapshot import (
            read_source_snapshot,
            save_source_snapshot,
        )
        from paper_fetch.manifest import (
            ManifestOutputArtifactSpec,
            build_manifest_record,
        )
        from paper_fetch.source_snapshot import SourceSnapshotBundle

        options = FetchExecutionOptions(
            asset_profile="body",
            artifact_mode="markdown-assets",
            save_source_snapshot=True,
        )
        envelope = build_fetch_envelope(
            result.article, modes={"article", "markdown"}, render=options.render
        )
        bundle = SourceSnapshotBundle.capture(
            "arxiv", metadata["doi"], metadata, result.content
        ).with_recovered_images(result.artifacts.assets)
        run_id = uuid4()
        directory = root / ".paper-fetch-results" / str(run_id) / "1"
        specs = save_source_snapshot(directory, root, bundle, envelope)
        record = build_manifest_record(
            tool_version="test",
            index=1,
            attempt=1,
            query=metadata["doi"],
            request_parameters={},
            envelope=envelope,
            asset_profile="body",
            run_id=run_id,
            archive_root=root,
            output_artifacts=(
                *specs,
                ManifestOutputArtifactSpec(
                    kind="local_asset", path=result.article.assets[0].path
                ),
            ),
        )
        verified, _ = read_source_snapshot(root, record)
        (binding,) = [
            a
            for a in verified.info["asset_bindings"]
            if a.get("source_kind") == "arxiv_source"
        ]
        self.assertTrue(binding["dom_id"])
        self.assertEqual(binding["asset_order"], "0")
        self.assertEqual(binding["source_path"], "fig_1_tau_picture.png")
        self.assertTrue(binding["sha256"])
        with offline_context(root / "new", options) as context:
            replay = _extract(root, record, verified, context, options)
        self.assertTrue(replay.quality.has_fulltext)
        self.assertEqual(replay.markdown.count("![Figure 1]"), 1)
        self.assertLess(
            replay.markdown.index("![Figure 1]"), replay.markdown.index("**Figure 1:**")
        )
        self.assertNotIn("\n## Figures\n", replay.markdown)
        (restored,) = replay.article.assets
        self.assertEqual(Path(restored.path).read_bytes(), original_image)
        self.assertTrue(Path(restored.path).is_relative_to(root / "new"))

    def test_html_route_upgrades_existing_preview_from_official_source_archive(
        self,
    ) -> None:
        arxiv_id = "2605.06556v1"
        metadata = _metadata(arxiv_id)
        source_url = f"https://arxiv.org/e-print/{arxiv_id}"
        source_record, source_archive = _record(
            metadata["doi"],
            "acquisition/template-gaps-2026-09-16/source-response.tar.gz",
        )
        with tarfile.open(fileobj=io.BytesIO(source_archive)) as archive:
            original_image = archive.extractfile("fig_1_tau_picture.png").read()
        self.assertEqual(len(original_image), 40866)
        transport = _html_transport(
            arxiv_id,
            extra_responses={
                ("GET", source_url): _response(source_record, source_archive)
            },
        )
        client = replay_client(transport, {})
        raw_payload = client.fetch_raw_fulltext(metadata["doi"], metadata)
        preview = next(
            asset
            for asset in raw_payload.content.extracted_assets
            if "fig_1_tau_picture.png" in str(asset.get("url") or "")
        )
        raw_payload.content = replace(
            raw_payload.content,
            extracted_assets=[preview],
        )

        def interrupted_stream(method, url, path, *, options, **kwargs):
            self.assertEqual(url, source_url)
            options.on_chunk(5)
            path.write_bytes(b"short")
            raise RequestFailure(
                None, "connection reset", error_category="connection_reset"
            )

        client.transport.stream_to_file.side_effect = interrupted_stream
        with (
            tempfile.TemporaryDirectory() as tmpdir,
            RuntimeContext(env={}) as context,
        ):
            browser = client.browser.return_value

            def recover(method, url, path, **kwargs):
                self.assertFalse(path.exists())
                self.assertEqual(context.asset_budget.snapshot()["reserved_bytes"], 0)
                return transport.stream_to_file(method, url, path, **kwargs)

            browser.stream_to_file = recover
            result = client.download_related_assets(
                metadata["doi"],
                metadata,
                raw_payload,
                Path(tmpdir),
                asset_profile="body",
                context=context,
            )

            self.assertFalse(list(Path(tmpdir).rglob("*.part")))
            self.assertEqual(
                Path(result["assets"][0]["path"]).read_bytes(), original_image
            )

        self.assertEqual(result["asset_failures"], [])
        self.assertEqual(len(result["assets"]), 1)
        self.assertEqual(result["assets"][0]["download_tier"], "full_size")
        self.assertEqual(result["assets"][0]["source_kind"], "arxiv_source")
        recovered = result["assets"][0]
        self.assertEqual(recovered["final_fetcher"], "replay")
        self.assertEqual(
            [a["stage"] for a in recovered["recovery_attempts"]], ["direct", "browser"]
        )
        self.assertGreater(recovered["asset_timing"]["browser_recovery_ms"], 0)
        self.assertEqual(result["assets"][0]["source_path"], "fig_1_tau_picture.png")
        requested_urls = [call["url"] for call in transport.calls]
        self.assertIn(source_url, requested_urls)
        self.assertNotIn(preview["url"], requested_urls)

    def test_fetch_paper_uses_arxiv_provider_for_resolved_arxiv_id(self) -> None:
        arxiv_id = "2605.06663v1"
        arxiv_client = replay_client(_html_transport(arxiv_id), {})
        context = RuntimeContext(
            env={},
            clients={
                "arxiv": arxiv_client,
                "crossref": FixtureProvider(
                    metadata=ProviderFailure("no_result", "Crossref not used.")
                ),
            },
        )

        envelope = paper_fetch.fetch_paper(
            arxiv_id,
            modes={"article", "markdown"},
            strategy=FetchStrategy(preferred_providers=["arxiv"]),
            context=context,
        )

        assert envelope.article is not None
        self.assertEqual(envelope.article.source, "arxiv_html")
        self.assertEqual(envelope.article.quality.content_kind, "fulltext")
        self.assertIn(
            trace_facts(trace_event("route", "provider_selected_arxiv", "info")),
            trace_facts(envelope.article.trace),
        )
        self.assertIn(
            trace_facts(trace_event("metadata", "arxiv", "ok")),
            trace_facts(envelope.article.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "arxiv", "article_ok")),
            trace_facts(envelope.article.trace),
        )
        self.assertTrue(envelope.markdown)

    def test_crossref_only_preferred_providers_skip_arxiv_fulltext(self) -> None:
        arxiv_id = "2605.06663v1"
        metadata = _metadata(arxiv_id)
        arxiv_client = replay_client(_html_transport(arxiv_id), {})
        context = RuntimeContext(
            env={},
            clients={
                "arxiv": arxiv_client,
                "crossref": FixtureProvider(
                    metadata={
                        **metadata,
                        "provider": "crossref",
                        "official_provider": False,
                    }
                ),
            },
        )

        envelope = paper_fetch.fetch_paper(
            arxiv_id,
            modes={"article"},
            strategy=FetchStrategy(preferred_providers=["crossref"]),
            context=context,
        )

        assert envelope.article is not None
        self.assertEqual(envelope.article.source, "crossref_meta")
        self.assertEqual(envelope.article.quality.content_kind, "abstract_only")
        self.assertNotIn(
            trace_facts(trace_event("fulltext", "arxiv", "attempt")),
            trace_facts(envelope.article.trace),
        )
        arxiv_client.browser.assert_not_called()

    def test_no_download_returns_markdown_without_payload_artifacts(self) -> None:
        arxiv_id = "2605.06663v1"
        with tempfile.TemporaryDirectory() as tmpdir:
            context = RuntimeContext(
                env={},
                clients={
                    "arxiv": replay_client(
                        _html_transport(arxiv_id),
                        {},
                    ),
                    "crossref": FixtureProvider(
                        metadata=ProviderFailure("no_result", "Crossref not used.")
                    ),
                },
                download_dir=None,
            )
            envelope = paper_fetch.fetch_paper(
                arxiv_id,
                modes={"article", "markdown"},
                strategy=FetchStrategy(preferred_providers=["arxiv"]),
                context=context,
            )

            self.assertTrue(envelope.markdown)
            self.assertEqual(list(Path(tmpdir).iterdir()), [])

    def test_download_dir_saves_arxiv_html_payload_only(self) -> None:
        arxiv_id = "2605.06663v1"
        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir)
            context = RuntimeContext(
                env={},
                clients={
                    "arxiv": replay_client(
                        _html_transport(arxiv_id),
                        {},
                    ),
                    "crossref": FixtureProvider(
                        metadata=ProviderFailure("no_result", "Crossref not used.")
                    ),
                },
                download_dir=output_dir,
            )
            envelope = paper_fetch.fetch_paper(
                arxiv_id,
                modes={"article"},
                strategy=FetchStrategy(
                    preferred_providers=["arxiv"], asset_profile="none"
                ),
                context=context,
            )

            self.assertEqual(envelope.source, "arxiv_html")
            saved_files = list(output_dir.iterdir())
            self.assertTrue(
                any(path.name.endswith("_original.html") for path in saved_files)
            )
            self.assertFalse(
                any(path.suffix in {".gz", ".tar"} for path in saved_files)
            )


class TestArxivAncillaryAssets(unittest.TestCase):
    def test_versioned_abstract_and_details_identify_the_same_complete_inventory(self):
        from urllib.parse import urljoin

        from paper_fetch.workflow.acceptance.source_audit import audit_supplementary
        from tests.support.verification.source_audit import (
            audit_supplementary as verify_files,
        )

        for version, count in (
            ("0811.2625v2", 2),
            ("0905.2326v2", 103),
            ("2606.00587v2", 1),
        ):
            with self.subTest(version=version):
                doi = _doi(version)
                records = [
                    _record(doi, f"acquisition/{name}-page.html")
                    for name in ("abstract", "ancillary")
                ]
                expected = []
                for record, body in records:
                    root = BeautifulSoup(body, "lxml")
                    expected.append(
                        [
                            (
                                a.get_text(strip=True),
                                urljoin(record["final_url"], a["href"]),
                            )
                            for a in root.select("#content a.anc-file-name[href]")
                        ]
                    )
                self.assertEqual(expected[0], expected[1])
                self.assertEqual(len(set(expected[0])), count)
                pages = RecordingTransport(
                    {("GET", r["final_url"]): _response(r, b) for r, b in records}
                )
                client = replay_client(pages, {})
                with RuntimeContext(env={}) as context:
                    result, _ = client.fetch_supplementary(
                        doi, {"arxiv_id": version}, None, context=context
                    )
                report = audit_supplementary(result, "arxiv")
                self.assertEqual(report["checks"]["issues"], [])
                self.assertEqual(verify_files(result, "arxiv")["checks"]["issues"], [])
                self.assertTrue(result.discovery_complete)
                self.assertEqual(
                    [(a["source_path"], a["url"]) for a in result.assets], expected[0]
                )
                objects = list(result.object_registry.objects.values())
                self.assertEqual(
                    [o.source_anchor for o in objects], [p for p, _ in expected[0]]
                )
                for obj in objects:
                    self.assertEqual(
                        [o.source.resource_id for o in obj.origins],
                        ["primary", "subresources/arxiv-files.html"],
                    )
                self.assertEqual(
                    [c["url"] for c in pages.calls],
                    [r["final_url"] for r, _ in records],
                )
                if count == 103:
                    # Remove one registered control from the collapsed list.
                    # Its original anchor remains present in the abstract.
                    entries = result._sources.attachments
                    hidden = BeautifulSoup(records[0][1], "lxml").select_one(
                        "#long-anc-list a.anc-file-name[href]"
                    )
                    target = urljoin(records[0][0]["final_url"], hidden["href"])
                    entries["primary"] = tuple(
                        entry
                        for entry in entries["primary"]
                        if target not in entry.targets
                    )
                    issues = verify_files(result, "arxiv")["checks"]["issues"]
                    self.assertTrue(
                        any(i["code"] == "source_entry_missing" for i in issues)
                    )

    def test_versioned_html_keeps_explicit_abstract_files_through_offline_replay(self):
        from paper_fetch.cli.reextract import _rediscover_materials
        from paper_fetch.models.codec import article_from_payload
        from paper_fetch.providers._replay import extract_source_payload
        from paper_fetch.providers.supplementary import attached_supplementary
        from paper_fetch.source_snapshot import SourceSnapshotBundle
        from paper_fetch.workflow.acceptance.source_audit import audit_source
        from tests.support.verification.source_audit import (
            audit_source as verify_source,
        )

        version = "0905.2326v2"
        doi = _doi(version)
        meta = {"doi": doi, "arxiv_id": version}
        records = [
            _record(doi, "acquisition/" + name)
            for name in (
                "abstract-page.html",
                "ancillary-page.html",
                "primary-refresh-2026-11-29/original.html",
            )
        ]
        abstract = BeautifulSoup(records[0][1], "lxml")
        names = [
            a.get_text(strip=True)
            for a in abstract.select(".ancillary a.anc-file-name")
        ]
        self.assertEqual(len(names), 103)
        self.assertEqual(sum("/" in n for n in names), 101)
        license_url = abstract.select_one(".full-text > .abs-license > a[href]")["href"]
        for profile in ("body", "all"):
            with (
                self.subTest(profile=profile),
                RuntimeContext(env={}, asset_profile=profile) as context,
            ):
                inputs = records if profile == "all" else records[::2]
                pages = RecordingTransport(
                    {("GET", r["final_url"]): _response(r, b) for r, b in inputs}
                )
                client = replay_client(pages, {})
                payload = client.fetch_raw_fulltext(doi, meta, context=context)
                client.validate_raw_payload_identity(doi, meta, payload)
                materials = (
                    attached_supplementary(client, doi, meta, payload, None, context)
                    if profile == "all"
                    else None
                )
                bundle = SourceSnapshotBundle.capture(
                    "arxiv", doi, meta, payload.content
                )
                offline = extract_source_payload(client, bundle, context)
                replayed = _rediscover_materials(
                    bundle, client, offline, "index" if materials else None
                )
                registries = []
                for raw, files in ((payload, materials), (offline, replayed)):
                    article = client.to_article_model(meta, raw, context=context)
                    restored = article_from_payload(json.loads(article.to_json()))
                    self.assertEqual(restored.metadata.license_urls, [license_url])
                    self.assertEqual(article.object_registry, restored.object_registry)
                    registries.append(restored.object_registry)
                    report = audit_source(raw.content, restored, materials=files)
                    self.assertEqual(report["checks"]["issues"], [])
                    self.assertEqual(
                        verify_source(raw.content, restored, materials=files)["checks"][
                            "issues"
                        ],
                        [],
                    )
                    attachments = [
                        o
                        for o in restored.object_registry.objects.values()
                        if o.kind == "attachment"
                    ]
                    self.assertEqual([o.source_anchor for o in attachments], names)
                    origins = ["subresources/arxiv-abstract.html"]
                    if profile == "all":
                        origins.append("subresources/arxiv-files.html")
                    for obj in attachments:
                        self.assertEqual(
                            [o.source.resource_id for o in obj.origins], origins
                        )
                self.assertEqual(registries[0], registries[1])
                self.assertEqual(
                    [c["url"] for c in pages.calls], [r["final_url"] for r, _ in inputs]
                )

    def _responses(self, arxiv_id, *, fixture_id="0811.2625v2", requested_id=None):
        abstract, details = ARXIV_ANCILLARY_PAGES[fixture_id]
        abstract = abstract.replace(fixture_id, arxiv_id).replace(
            fixture_id.rsplit("v", 1)[0], arxiv_id.rsplit("v", 1)[0]
        )
        if fixture_id != arxiv_id:
            # This mixed-fixture scenario borrows the ancillary links only.
            from bs4 import BeautifulSoup

            page = BeautifulSoup(abstract, "lxml")
            page.select_one("#abs h1.title").string = _metadata(arxiv_id)["title"]
            abstract = str(page)
        details = details.replace(fixture_id, arxiv_id)
        abs_url = f"https://arxiv.org/abs/{requested_id or arxiv_id}"
        details_url = f"https://arxiv.org/src/{arxiv_id}/anc"
        return {
            ("GET", abs_url): http_response(abs_url, abstract.encode(), "text/html"),
            ("GET", details_url): http_response(
                details_url, details.encode(), "text/html"
            ),
        }

    def _discover(self, arxiv_id, responses):
        transport = RecordingTransport(responses)
        with RuntimeContext(env={}) as context:
            fixed_id, result = _arxiv_ancillary.discover_arxiv_ancillary_assets(
                transport, arxiv_id, user_agent="test", context=context
            )
        return fixed_id, result, transport

    def test_unversioned_request_pins_body_and_enrichment_preserves_version(self):
        arxiv_id = "2605.06663v1"
        unversioned = arxiv_id.rsplit("v", 1)[0]
        for requested in (arxiv_id, unversioned):
            with (
                self.subTest(requested=requested),
                tempfile.TemporaryDirectory() as tmpdir,
            ):
                responses = self._responses(arxiv_id, requested_id=requested)
                transport = _html_transport(arxiv_id, extra_responses=responses)
                client = replay_client(transport, {})
                with RuntimeContext(
                    env={}, download_dir=Path(tmpdir), asset_profile="all"
                ) as context:
                    raw = client.fetch_raw_fulltext(
                        _doi(requested), {"arxiv_id": requested}, context=context
                    )
                self.assertEqual(raw.content.merged_metadata["arxiv_id"], arxiv_id)
                self.assertEqual(
                    raw.content.merged_metadata["pdf_url"],
                    canonical_arxiv_pdf_url(arxiv_id),
                )
                self.assertEqual(
                    raw.content.merged_metadata["html_url"],
                    canonical_arxiv_html_url(arxiv_id),
                )
                self.assertEqual(
                    transport.calls[2]["url"], canonical_arxiv_html_url(arxiv_id)
                )
                self.assertEqual(
                    sum(
                        call["url"] == canonical_arxiv_abs_url(requested)
                        for call in transport.calls
                    ),
                    1,
                )

    def test_no_extra_requests_without_all_and_asset_output(self):
        arxiv_id = "2605.06663v1"
        for profile, mode, output in (
            ("none", "all", True),
            ("body", "all", True),
            ("all", "none", True),
            ("all", "all", False),
        ):
            with (
                self.subTest(profile=profile, mode=mode, output=output),
                tempfile.TemporaryDirectory() as tmpdir,
            ):
                transport = _html_transport(arxiv_id)
                client = replay_client(transport, {})
                with RuntimeContext(
                    env={},
                    download_dir=Path(tmpdir) if output else None,
                    artifact_mode=mode,
                    asset_profile=profile,
                ) as context:
                    client.fetch_raw_fulltext(
                        _doi(arxiv_id), _metadata(arxiv_id), context=context
                    )
                self.assertEqual(
                    [call["url"] for call in transport.calls],
                    [
                        canonical_arxiv_abs_url(arxiv_id),
                        canonical_arxiv_html_url(arxiv_id),
                    ],
                )

    def test_html_downloads_notebooks_pdf_and_same_basename_paths(self):
        arxiv_id = "2605.06663v1"
        responses = self._responses(arxiv_id)
        details_url = f"https://arxiv.org/src/{arxiv_id}/anc"
        body = responses[("GET", details_url)]["body"]
        # Two nested .m paths exercise the existing flattened filename collision handling.
        body = body.replace(b"There are 2", b"There are 4").replace(
            b"</ul>",
            (
                f'<li><a class="anc-file-name" href="{details_url}/a/code.m">a/code.m</a></li><li><a class="anc-file-name" href="{details_url}/b/code.m">b/code.m</a></li></ul>'
            ).encode(),
        )
        responses[("GET", details_url)]["body"] = body
        contents = {
            "solve-sparse-opt-check-small.nb": b"Notebook[{Cell[1]}]",
            "solve-sparse-opt-check-small.pdf": b"%PDF-1.4\n%%EOF",
            "a/code.m": b"x=1;",
            "b/code.m": b"x=2;",
        }
        for path, content in contents.items():
            url = f"{details_url}/{path}"
            responses[("GET", url)] = http_response(
                url,
                content,
                "application/pdf" if path.endswith(".pdf") else "text/plain",
            )
        transport = _html_transport(arxiv_id, extra_responses=responses)
        client = replay_client(transport, {})
        with (
            tempfile.TemporaryDirectory() as tmpdir,
            mock.patch(
                "paper_fetch.providers.arxiv.download_arxiv_html_figure_assets",
                return_value={"assets": [], "asset_failures": []},
            ),
        ):
            result = client.fetch_result(
                _doi(arxiv_id), _metadata(arxiv_id), Path(tmpdir), asset_profile="all"
            )
            self.assertEqual(result.artifacts.asset_failures, [])
            supplementary = [
                a for a in result.article.assets if a.kind == "supplementary"
            ]
            self.assertEqual(len(supplementary), 4)
            self.assertEqual(len(result.artifacts.assets), 4)
            self.assertEqual(len({a.path for a in supplementary}), 4)
            markdown = result.article.to_ai_markdown(
                asset_profile="all", max_tokens="full_text"
            )
            self.assertIn("## Supplementary Materials", markdown)
            for asset in supplementary:
                self.assertEqual(
                    Path(asset.path).read_bytes(), contents[asset.source_path]
                )
                self.assertEqual(asset.heading, asset.source_path)
                self.assertEqual(markdown.count(f"]({asset.path})"), 1)
                self.assertEqual(
                    Path(asset.path).parent, Path(tmpdir) / f"{arxiv_id}_assets"
                )
        self.assertEqual(
            sum(
                c["url"] == canonical_arxiv_html_url(arxiv_id) for c in transport.calls
            ),
            1,
        )

    def test_pdf_figures_and_attachments_are_registered_once_and_keep_fallback(self):
        from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance

        arxiv_id = "1406.2661v1"
        for scenario in (
            "figure",
            "attachment_only",
            "download_failure",
            "discovery_failure",
        ):
            with (
                self.subTest(scenario=scenario),
                tempfile.TemporaryDirectory() as tmpdir,
            ):
                transport = _html_404_then_pdf_transport(arxiv_id)
                transport.responses.update(
                    self._responses(arxiv_id, fixture_id="2606.00587v2")
                )
                url = f"https://arxiv.org/src/{arxiv_id}/anc/supplementary_material.pdf"
                transport.responses[("GET", url)] = http_response(
                    url, _fixture_pdf(arxiv_id), "application/pdf"
                )
                if scenario == "download_failure":
                    transport.responses[("GET", url)] = http_response(
                        url, b"Access denied", "text/html"
                    )
                if scenario == "discovery_failure":
                    transport.responses[("GET", f"https://arxiv.org/abs/{arxiv_id}")][
                        "status"
                    ] = 503
                client = replay_client(transport, {})
                original_pdf = client._fetch_pdf_payload
                image = Path(tmpdir) / "body.png"
                image.write_bytes(PNG_1X1)

                def pdf_with_assets(
                    *args,
                    _fetch_pdf=original_pdf,
                    _image=image,
                    _scenario=scenario,
                    **kwargs,
                ):
                    payload = _fetch_pdf(*args, **kwargs)
                    payload.content = replace(
                        payload.content,
                        extracted_assets=[
                            {
                                "kind": "figure",
                                "heading": "Figure 1",
                                "path": str(_image),
                                "section": "body",
                            }
                        ]
                        if _scenario == "figure"
                        else [],
                    )
                    return payload

                with mock.patch.object(
                    client, "_fetch_pdf_payload", side_effect=pdf_with_assets
                ):
                    result = client.fetch_result(
                        _doi(arxiv_id),
                        _metadata(arxiv_id),
                        Path(tmpdir),
                        asset_profile="all",
                    )
                kinds = (
                    ["figure", "supplementary"]
                    if scenario == "figure"
                    else ["supplementary"]
                    if scenario == "attachment_only"
                    else []
                )
                self.assertEqual([a.kind for a in result.article.assets], kinds)
                self.assertEqual(len(result.artifacts.assets), len(kinds))
                self.assertEqual(result.artifacts.text_only, not kinds)
                self.assertEqual(
                    len(result.artifacts.asset_failures), int("failure" in scenario)
                )
                self.assertIn(
                    trace_facts(trace_event("fulltext", "arxiv_html", "fail")),
                    trace_facts(result.article.trace),
                )
                self.assertIn(
                    trace_facts(trace_event("fulltext", "arxiv_pdf_fallback", "ok")),
                    trace_facts(result.article.trace),
                )
                envelope = build_fetch_envelope(
                    result.article,
                    modes={"article", "markdown"},
                    render=RenderOptions(asset_profile="all", max_tokens="full_text"),
                )
                acceptance = evaluate_fetch_acceptance(envelope, asset_profile="all")
                self.assertEqual(acceptance.overall.value, "degraded")
                self.assertIn("no_result", acceptance.provenance.fallback_codes)
                self.assertEqual(
                    envelope.markdown.count("## Supplementary Materials"),
                    int(bool(kinds)),
                )
                self.assertEqual(
                    sum(
                        c["url"] == canonical_arxiv_pdf_url(arxiv_id)
                        for c in transport.calls
                    ),
                    1,
                )
                self.assertEqual(
                    sum(
                        c["url"] == canonical_arxiv_html_url(arxiv_id)
                        for c in transport.calls
                    ),
                    1,
                )

    def test_service_acceptance_and_asset_failures_preserve_successful_body(self):
        from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance

        arxiv_id = "2605.06663v1"
        for failure in (None, "discovery", "download"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as tmpdir:
                responses = self._responses(arxiv_id, fixture_id="2606.00587v2")
                url = f"https://arxiv.org/src/{arxiv_id}/anc/supplementary_material.pdf"
                responses[("GET", url)] = http_response(
                    url, _fixture_pdf("1406.2661v1"), "application/pdf"
                )
                if failure == "discovery":
                    responses[("GET", f"https://arxiv.org/abs/{arxiv_id}")][
                        "status"
                    ] = 503
                if failure == "download":
                    responses[("GET", url)] = http_response(
                        url, b"Access denied", "text/html"
                    )
                transport = _html_transport(arxiv_id, extra_responses=responses)
                # The established body fixture has figures; this test isolates supplementary
                # service assembly. Body image downloading has separate replay coverage.
                soup = BeautifulSoup(_fixture_html(arxiv_id), "html.parser")
                for node in soup.select("figure, img, svg.ltx_picture"):
                    node.decompose()
                transport.responses[("GET", canonical_arxiv_html_url(arxiv_id))][
                    "body"
                ] = str(soup).encode()
                client = replay_client(
                    transport,
                    {},
                )
                with (
                    RuntimeContext(
                        env={},
                        clients={"arxiv": client},
                        download_dir=Path(tmpdir),
                    ) as context,
                    mock.patch(
                        "paper_fetch.providers.arxiv.download_arxiv_html_figure_assets",
                        return_value={"assets": [], "asset_failures": []},
                    ),
                ):
                    envelope = paper_fetch.fetch_paper(
                        arxiv_id,
                        modes={"article", "markdown"},
                        strategy=FetchStrategy(
                            preferred_providers=["arxiv"],
                            asset_profile="all",
                            require_local_body_assets=True,
                        ),
                        context=context,
                    )
                    acceptance = evaluate_fetch_acceptance(
                        envelope,
                        asset_profile="all",
                        expected_doi=_doi(arxiv_id),
                        require_local_body_assets=True,
                    )
                self.assertTrue(envelope.quality.has_fulltext)
                self.assertTrue(envelope.markdown)
                self.assertEqual(
                    sum(
                        c["url"] == canonical_arxiv_html_url(arxiv_id)
                        for c in transport.calls
                    ),
                    1,
                )
                self.assertFalse(any("/pdf/" in c["url"] for c in transport.calls))
                if failure:
                    self.assertEqual(acceptance.overall.value, "degraded")
                    self.assertEqual(len(envelope.article.quality.asset_failures), 1)
                else:
                    self.assertEqual(
                        acceptance.overall.value,
                        "degraded"
                        if envelope.article.quality.semantic_losses.formula_fallback_count
                        else "complete",
                    )
                    self.assertEqual(acceptance.asset.local, 1)
                    self.assertEqual(len(envelope.article.assets), 1)
                    self.assertEqual(
                        envelope.markdown.count("## Supplementary Materials"), 1
                    )

    def test_attachments_obey_shared_bytes_and_file_budgets(self):
        from paper_fetch.asset_budget import AssetBudget
        from paper_fetch.http import HttpTransport
        from tests.support.transport import fake_pool_result, mock_pool_request

        arxiv_id = "2605.06663v1"
        for budget, code in (
            (AssetBudget(max_bytes_per_asset=8), "asset_bytes_per_asset_exceeded"),
            (AssetBudget(max_bytes_total=20), "asset_bytes_total_exceeded"),
            (AssetBudget(max_files=0), "asset_file_limit_exceeded"),
        ):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as tmpdir:
                # Simulate bytes already retained for the body in the same budget.
                if code == "asset_bytes_total_exceeded":
                    reservation = budget.reserve()
                    reservation.consume(10)
                    reservation.commit()
                responses = self._responses(arxiv_id, fixture_id="2606.00587v2")
                url = f"https://arxiv.org/src/{arxiv_id}/anc/supplementary_material.pdf"
                responses[("GET", url)] = http_response(
                    url, b"%PDF-1.4\n%%EOF", "application/pdf"
                )
                transport = _html_transport(arxiv_id, extra_responses=responses)
                client = replay_client(transport, {})
                streaming = HttpTransport()
                pdf = fake_pool_result(
                    b"%PDF-1.4\n%%EOF", url, headers={"content-type": "application/pdf"}
                )
                with (
                    RuntimeContext(
                        env={}, download_dir=Path(tmpdir), asset_budget=budget
                    ) as context,
                    mock.patch(
                        "paper_fetch.providers.arxiv.download_arxiv_html_figure_assets",
                        return_value={"assets": [], "asset_failures": []},
                    ),
                    mock_pool_request(streaming, return_value=pdf),
                    mock.patch.object(
                        transport,
                        "stream_to_file",
                        side_effect=streaming.stream_to_file,
                    ),
                ):
                    result = client.fetch_result(
                        _doi(arxiv_id),
                        _metadata(arxiv_id),
                        Path(tmpdir),
                        asset_profile="all",
                        context=context,
                    )
                self.assertEqual(result.article.quality.content_kind, "fulltext")
                self.assertEqual(result.artifacts.assets, [])
                self.assertEqual(result.artifacts.asset_failures[0]["reason"], code)
                self.assertFalse(list(Path(tmpdir).rglob("*.part")))
                self.assertEqual(
                    sum(
                        c["url"] == canonical_arxiv_html_url(arxiv_id)
                        for c in transport.calls
                    ),
                    1,
                )

    def test_real_complete_lists_and_nested_paths(self):
        for arxiv_id, count in (
            ("0811.2625v2", 2),
            ("2606.00587v2", 1),
            ("0905.2326v2", 103),
        ):
            with self.subTest(arxiv_id=arxiv_id):
                fixed_id, result, transport = self._discover(
                    arxiv_id, self._responses(arxiv_id, fixture_id=arxiv_id)
                )
                self.assertEqual(fixed_id, arxiv_id)
                self.assertEqual(result["asset_failures"], [])
                self.assertEqual(len(result["assets"]), count)
                self.assertEqual(len(transport.calls), 2)
                for item in result["assets"]:
                    self.assertEqual(item["heading"], item["source_path"])
                    self.assertEqual(
                        item["url"],
                        f"https://arxiv.org/src/{arxiv_id}/anc/{item['source_path']}",
                    )
                if count == 103:
                    self.assertEqual(result["assets"][2]["source_path"], "nb/SUGRA1.nb")
                    self.assertEqual(
                        result["assets"][-1]["source_path"], "rawData/Neq8FourLoops.m"
                    )
                if count == 2:
                    self.assertEqual(
                        [Path(a["source_path"]).suffix for a in result["assets"]],
                        [".nb", ".pdf"],
                    )
                if count == 1:
                    self.assertEqual(
                        result["assets"][0]["source_path"], "supplementary_material.pdf"
                    )


def test_registered_article_frontmatter_order_and_bibliography_controls():
    from bs4 import BeautifulSoup

    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import (
        build_article_from_fixture,
        golden_corpus_fixture_for_doi,
    )

    fixture = golden_corpus_fixture_for_doi("10.48550/arxiv.2605.06667v1")
    original = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    root = original.select_one("article.ltx_document")
    model = build_article_from_fixture(fixture)
    model = article_from_payload(model.to_dict())
    md = model.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert len(model.references) == len(root.select(".ltx_bibliography .ltx_bibitem"))
    assert (
        root.select_one(".ltx_bibitem .ltx_bib_cited")
        .get_text(" ", strip=True)
        .startswith("Cited by:")
    )
    assert all(
        "Cited by:" not in r.raw and "External Links:" not in r.raw
        for r in model.references
    )
    for field in root.select(".ltx_pubnotes_meta .ltx_role_ccs"):
        name = field.select_one(".ltx_note_name")
        name.decompose()
        assert (
            " ".join(field.get_text(" ", strip=True).split()) in model.metadata.keywords
        )
    journal = root.select_one(".ltx_pubnotes_meta .ltx_role_journal")
    assert "Journal: " + journal.get_text(" ", strip=True).split()[-1] in md
    note = root.select_one(".ltx_authors .ltx_author_notes")
    mail = note.select_one('a[href^="mailto:"]')["href"]
    assert any(s.kind == "back_matter" and mail in s.text for s in model.sections)
    abstract = root.select_one(".ltx_abstract")
    teaser = root.select_one("figure.ltx_teaserfigure")
    assert teaser in abstract.previous_siblings
    assert (
        md.index(mail)
        < md.index("**Figure 1.**")
        < md.index("## " + abstract.select_one("h6").get_text(strip=True))
        < md.index("## References (")
    )
    for figure in root.select("figure"):
        captions = figure.find_all("figcaption", recursive=False)
        if len(captions) > 1:
            images = figure.select("img")
            assert len(images) == len(captions)
            for caption in captions:
                label = (
                    caption.select_one(".ltx_tag_figure")
                    .get_text(strip=True)
                    .rstrip(".")
                )
                assert md.count(f"**{label}.**") == 1
    assert (
        root.select_one(".ltx_pubnotes_meta .ltx_role_submissionid").get_text(
            strip=True
        )
        not in md.split("## Abstract", 1)[0]
    )


def test_arxiv_equation_group_preserves_explanatory_row_between_numbered_formulas(
    tmp_path,
):
    from bs4 import BeautifulSoup

    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import (
        build_article_from_fixture,
        golden_corpus_fixture_for_doi,
    )

    fixture = golden_corpus_fixture_for_doi("10.48550/arxiv.2605.06665v1")
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    table = source.find("table", id="A7.EGx1")
    before = table.find_previous("p").get_text(strip=True)
    after = next(table.find_next("p").strings).strip()
    equations = []
    for row in table.select("tr"):
        cells = [
            cell.math["alttext"] if cell.math else ""
            for cell in row.select("td.ltx_td, td:has(math)")
        ]
        label = row.select_one(".ltx_eqn_eqno").get_text(strip=True).strip("()")
        equations.append(
            r"\begin{aligned}"
            + "\n"
            + " & ".join(cells)
            + "\n"
            + r"\end{aligned}\tag{"
            + label
            + "}"
        )
    assert len(equations) == 3
    explanation = source.new_tag("p")
    explanation.string = "The next equality expands the layer average."
    note = source.new_tag("tr")
    cell = source.new_tag("td", colspan="4")
    cell.append(explanation)
    note.append(cell)
    table.tbody.tr.insert_after(note)
    path = tmp_path / "original.html"
    path.write_text(str(source))
    binding = dict(fixture.baseline_input, path=str(path))
    variant = replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
    for sample in (fixture, variant):
        article = article_from_payload(build_article_from_fixture(sample).to_dict())
        output = article.to_ai_markdown(
            include_refs="all", asset_profile="all", max_tokens="full_text"
        )
        expected = [before, *equations, after]
        if sample is variant:
            expected.insert(2, explanation.string)
        else:
            assert explanation.string not in output
        cursor = 0
        for text in expected:
            assert output.count(text) == 1
            cursor = output.index(text, cursor) + len(text)
