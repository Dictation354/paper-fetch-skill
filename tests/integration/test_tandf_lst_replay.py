"""Replay the publisher HTML through provider, service, CLI outputs."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from paper_fetch import cli, service
from paper_fetch.cli import fetch_runner
from paper_fetch.extraction.html._metadata import parse_html_metadata
from paper_fetch.extraction.html.assets import (
    FIGURE_KIND,
    AssetDownloadOptions,
    download_assets,
)
from paper_fetch.models.schema import EXTRACTION_REVISION, RenderOptions
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.browser_workflow.asset_download import (
    plan_browser_asset_download,
)
from paper_fetch.providers.tandf import TandfClient
from paper_fetch.resolve.query import ResolvedQuery
from paper_fetch.runtime import RuntimeContext
from paper_fetch.tracing import trace_event
from paper_fetch.workflow import resolution
from paper_fetch.workflow.types import FetchStrategy
from tests.support._paper_fetch_support import RecordingTransport
from tests.support.acquired_publisher_inputs import _record, _response
from tests.support.tandf_lst_render import DOI, URL, source_html
from tests.support.verification.comparisons import comparison as comparison


def representative_html():
    """Keep source metadata, abstract, prose, one equation and one figure.

    Full formula/reference/asset oracles live in golden/test_tandf_lst_render.py
    and golden/test_acquired_article_assets.py.
    """
    soup = BeautifulSoup(source_html(), "lxml")
    container = soup.select_one(".hlFld-Fulltext")
    abstract = str(container.select_one(".hlFld-Abstract"))
    paragraphs = [str(p) for p in container.select(".NLM_sec p")[:4]]
    formula = str(container.select_one(".NLM_disp-formula"))
    figure = str(container.select_one(".figureView"))
    container.clear()
    # Keep several source section boundaries so cache rehydration can assess
    # structure from the model without relying on transient DOM diagnostics.
    sections = "".join(
        '<div class="NLM_sec"><h2>' + heading + "</h2>" + prose + "</div>"
        for heading, prose in zip(
            ("Introduction", "Materials and methods", "Results"),
            (paragraphs[0], paragraphs[1], "".join(paragraphs[2:]) + formula + figure),
            strict=True,
        )
    )
    container.append(BeautifulSoup(abstract + sections, "html.parser"))
    return str(soup)


@pytest.fixture
def replay(monkeypatch):
    from tests.support.formula_runtime import captured_formula_environment

    class ReplayClient(TandfClient):
        html = representative_html()

        def fetch_metadata(self, query):
            return {
                **parse_html_metadata(self.html, URL),
                "doi": DOI,
                "provider": "tandf",
                "official_provider": True,
                "landing_page_url": URL,
                "fulltext_links": [],
                "references": [],
            }

        def fetch_raw_fulltext(self, doi, metadata, *, context=None):
            assert doi == DOI
            raw = RawFulltextPayload(
                provider="tandf",
                content=ProviderContent(
                    route_kind="html",
                    route_name="browser_html",
                    source_url=URL,
                    content_type="text/html",
                    body=self.html.encode(),
                ),
                trace=[trace_event("fulltext", "tandf_html", "ok")],
            )
            return self.ensure_html_markdown(raw, metadata, context=context)

        def download_related_assets(
            self,
            doi,
            metadata,
            raw_payload,
            output_dir,
            *,
            asset_profile=None,
            context=None,
        ):
            # Replay the original JPEG bodies and HTTP wrappers captured by
            # normal image navigation. Only the browser operation is injected.
            plan = plan_browser_asset_download(
                article_id=doi,
                output_dir=output_dir,
                client=self,
                asset_profile="body",
                assets=raw_payload.content.source_inputs.sources.registry.asset_rows(),
            )
            captured = {}
            for index in range(1, 2):
                record, body = _record(
                    DOI,
                    "acquisition/network-repair/raw-body-assets/"
                    f"tjde_a_2137254_f{index:04d}_oc.jpg",
                )
                assert record["capture_kind"] == "http_response_entity"
                assert record["status_code"] == 200
                captured[record["requested_url"]] = (record, body)
            calls = []

            def recovered_image(url, asset):
                calls.append(url)
                record, body = captured[url]
                return {
                    **_response(record, body),
                    "dimensions": {key: record[key] for key in ("width", "height")},
                }

            result = download_assets(
                FIGURE_KIND,
                RecordingTransport({}),
                article_id=doi,
                assets=plan.body_assets,
                output_dir=output_dir,
                user_agent="offline replay",
                asset_profile="body",
                options=AssetDownloadOptions(
                    candidate_builder=plan.candidate_builder,
                    document_fetcher=recovered_image,
                    fetch_policy="browser_first",
                    asset_download_concurrency=2,
                    provider_name="tandf",
                ),
            )
            assert not result["asset_failures"], result
            assert len(result["assets"]) == 1
            assert set(calls) == set(captured)
            for asset in result["assets"]:
                assert (
                    Path(asset["path"]).read_bytes()
                    == captured[asset["download_url"]][1]
                )
                assert asset["download_tier"] == "full_size"
            return result

    client = ReplayClient(None, captured_formula_environment())
    monkeypatch.setattr(RuntimeContext, "get_clients", lambda self: {"tandf": client})
    monkeypatch.setattr(
        resolution,
        "resolve_paper",
        lambda *a, **k: ResolvedQuery(
            query=DOI,
            query_kind="doi",
            doi=DOI,
            landing_url=URL,
            provider_hint="tandf",
            confidence=1.0,
        ),
    )
    monkeypatch.setattr(fetch_runner, "build_runtime_env", lambda *a, **k: client.env)
    return client


def test_python_cli_core_saved_semantics(replay, tmp_path, capsys):
    with RuntimeContext(env=replay.env, download_dir=tmp_path / "api") as context:
        envelope = service.fetch_paper(
            DOI,
            modes={"article", "markdown"},
            strategy=FetchStrategy(
                asset_profile="body", require_full_size_body_assets=True
            ),
            render=RenderOptions(
                include_refs="all", max_tokens="full_text", asset_profile="body"
            ),
            context=context,
        )
    assert envelope.article.quality.semantic_losses.formula_missing_count == 0
    wire = json.loads(envelope.to_json())
    assert wire["quality"]["extraction_revision"] == EXTRACTION_REVISION
    out = tmp_path / "cli" / "paper.md"
    manifest = out.with_suffix(".json")
    assert (
        cli.main(
            [
                "fetch",
                "--query",
                DOI,
                "--output",
                str(out),
                "--output-dir",
                str(out.parent),
                "--artifact-mode",
                "markdown-assets",
                "--asset-profile",
                "body",
                "--require-full-size-body-assets",
                "--include-refs",
                "all",
                "--max-tokens",
                "full_text",
                "--manifest",
                str(manifest),
            ]
        )
        == 0
    )
    record = json.loads(manifest.read_text())
    assert record["acceptance"]["overall"] == "complete", json.dumps(
        {
            "asset": record["acceptance"]["asset"],
            "losses": record["acceptance"]["content"]["semantic_losses"],
            "warnings": record["acceptance"]["provenance"]["warning_codes"],
            "failures": record["acceptance"]["provenance"]["failure_codes"],
        }
    )
    assert (
        record["output_artifacts"][0]["sha256"]
        == hashlib.sha256(out.read_bytes()).hexdigest()
    )
    receipt = json.loads(capsys.readouterr().out)
    texts = [envelope.markdown, out.read_text(), Path(receipt["body_path"]).read_text()]
    source = BeautifulSoup(replay.html, "lxml")
    declared = source.select_one('meta[name="dc.Title"]')["content"]
    assert source.h1 is None and source.title.get_text(strip=True) != declared
    assert envelope.article.metadata.title == declared
    for text in texts:
        assert f"# {declared}" in text.splitlines()
        images = re.findall(r"!\[Figure \d+\]\(([^)]+)\)", text)
        assert len(images) == 1
        assert all(not url.startswith("https:") for url in images)

    def body(text):
        text = text[text.index("## ABSTRACT") :]
        return re.sub(r"!\[Figure (\d+)\]\([^)]+\)", r"Figure \1", text).strip()

    assert len({body(text) for text in texts}) == 1


@pytest.mark.parametrize("fallback", [False, True])
def test_real_formula_loss_cannot_report_complete(replay, tmp_path, fallback):
    soup = BeautifulSoup(replay.html, "lxml")
    formula = next(
        n
        for n in soup.select(".NLM_disp-formula.disp-formula")
        if not n.find_parent(class_="hidden")
    )
    formula.math.clear()
    if fallback:
        image = formula.find("img")
        image["src"] = "https://www.tandfonline.com/math-0001.gif"
    replay.html = str(soup)
    from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance

    with RuntimeContext(env=replay.env, download_dir=tmp_path) as context:
        envelope = service.fetch_paper(
            DOI,
            modes={"article", "markdown"},
            strategy=FetchStrategy(asset_profile="none"),
            context=context,
        )
    report = evaluate_fetch_acceptance(envelope, asset_profile="none")
    assert report.overall.value == "degraded"
    losses = envelope.to_dict()["quality"]["semantic_losses"]
    assert (
        losses["formula_fallback_count" if fallback else "formula_missing_count"] == 1
    )
    if not fallback:
        assert envelope.markdown.count("[Formula unavailable]") == 1


@pytest.mark.parametrize("fault", [None, "data_table", "drop_layout", "drop_row"])
def test_f08_list_table_keeps_labeled_payload_in_source_order(
    comparison, replay, tmp_path, capsys, monkeypatch, fault
):
    """A controlled list in a captured T&F article must remain an ordered list of rows."""
    from paper_fetch.providers import _tandf_html
    from tests.support.jats_delivery import history, lookup

    doc = BeautifulSoup(replay.html, "lxml")
    scope = doc.select_one(".hlFld-Fulltext")
    for unrelated in scope.select(".figureView, .NLM_disp-formula"):
        unrelated.decompose()
    raw_list = """<table class="listgroup"><tbody>
    <tr><td>(1)</td><td><p>Calibrate the <em>thermal</em> sensor.</p></td></tr>
    <tr><td>(2)</td><td><p>Cross-check the reference station.</p></td></tr>
    </tbody></table>"""
    scope.select(".NLM_sec")[-1].append(BeautifulSoup(raw_list, "html.parser"))
    replay.html = str(doc)
    normalize = _tandf_html.tandf_before_block_normalization

    def damage(root, source_url):
        # Alter only the parser's working copy. The ledger still sees both rows.
        layout = root.select_one("table.listgroup")
        if fault == "data_table":
            del layout["class"]
        elif fault == "drop_layout":
            layout.decompose()
        else:
            layout.select("tr")[1].decompose()
        normalize(root, source_url)

    if fault:
        monkeypatch.setattr(_tandf_html, "tandf_before_block_normalization", damage)
    assert (
        cli.main(
            ["fetch", DOI, "--asset-profile", "none", "--output-dir", str(tmp_path)]
        )
        == 0
    )
    receipt = json.loads(capsys.readouterr().out)
    assert (
        receipt["target_satisfied"] and raw_list.splitlines()[1].strip() in replay.html
    )
    report = history(receipt)["acceptance"]
    archived = lookup(receipt, capsys, doi=DOI)
    assert archived["acceptance"]["fidelity"] == receipt["acceptance"]["fidelity"]
    folder = Path(receipt["manifest_path"]).parent
    objects = json.loads((folder / "objects.json").read_text())["objects"]
    assert sum(obj["kind"] == "table" for obj in objects) == int(fault == "data_table")
    body = Path(receipt["body_path"]).read_text()
    first = "(1) Calibrate the *thermal* sensor."
    second = "(2) Cross-check the reference station."
    if not fault:
        assert report["overall"] == "complete"
        assert body.count(first) == body.count(second) == 1
        assert body.index(first) < body.index(second)
        return
    assert "block_boundary_lost" in comparison.codes("G4")
    if fault == "data_table":
        assert "object_binding_unresolved" in comparison.codes("G3")
    else:
        assert body.count(first) == int(fault == "drop_row") and second not in body
