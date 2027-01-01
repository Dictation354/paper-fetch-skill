"""Rebuild only the derived Elsevier outputs from the saved source captures.

PYTHONPATH=src:. .venv/bin/python scripts/refresh_elsevier_baselines.py
Original sources, assets, acquisition facts and historical api-fetch files remain
unchanged. Existing final HTML articles retain their asset request and options.
"""

import hashlib
import json
import os
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from scripts.refresh_full_read_baselines import refresh

from paper_fetch.tracing import fulltext_event

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "tests/fixtures/golden_criteria"


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def refresh_html(path):
    from tests.support.formula_runtime import captured_formula_environment
    from tests.support.replay import freeze_request_artifacts

    from paper_fetch.delivery.output import serialize_envelope
    from paper_fetch.formula.convert import formula_runtime_env
    from paper_fetch.models.schema import RenderOptions, coerce_acquisition_provenance
    from paper_fetch.providers._payloads import build_provider_payload
    from paper_fetch.providers.elsevier import ElsevierClient
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance
    from paper_fetch.workflow.acceptance.delivery_fidelity import (
        DeliveryInput,
        check_export,
    )
    from paper_fetch.workflow.acceptance.source_audit import verify_article_sources
    from paper_fetch.workflow.rendering import build_fetch_envelope

    path = Path(path)
    provenance_path = path.with_name("provenance.json")
    provenance = json.loads(provenance_path.read_text())
    article_path = path.with_name("article.json")
    url = provenance["final_url"]
    body = path.with_name("original.html").read_bytes()
    assert hashlib.sha256(body).hexdigest() == provenance["sha256"]
    # Recover the DOI and fields from the page, without feeding back a previous extraction.
    metadata = {"landing_page_url": url}
    client = ElsevierClient(None, {})
    payload = build_provider_payload(
        provider="elsevier",
        route_kind="html",
        route_name="browser_html",
        source_url=url,
        content_type="text/html; charset=utf-8",
        body=body,
        trace_events=[fulltext_event("elsevier", "ok", route="html")],
    )
    with (
        formula_runtime_env(captured_formula_environment()),
        RuntimeContext(asset_profile="none") as context,
    ):
        client.ensure_html_markdown(payload, metadata, context=context)
        assert payload.content.body_sections and payload.content.markdown_text
        outputs = {path: (payload.content.markdown_text + "\n").encode()}
        if article_path.exists():
            old = json.loads(article_path.read_text())
            assert old["quality"]["asset_summary"]["profile"] == "none"
            article = client.to_article_model(metadata, payload, context=context)
            article.acquisition = coerce_acquisition_provenance(old["acquisition"])
            verify_article_sources(payload.content, article)
            render = RenderOptions(
                include_refs="all", max_tokens="full_text", asset_profile="none"
            )
            modes = {"article", "markdown"}
            envelope = build_fetch_envelope(article, modes=modes, render=render)
            request = DeliveryInput(envelope, render)
            with tempfile.TemporaryDirectory() as tmp:
                _, checks = freeze_request_artifacts(
                    request, Path(tmp) / "read", root=Path(tmp)
                )
            for kind, target in (
                ("json", article_path),
                ("markdown", path.with_name("article.md")),
            ):
                data = serialize_envelope(envelope, output_format=kind).encode()
                if kind == "json":
                    data += b"\n"
                outputs[target] = data
                check_export(
                    checks,
                    request=request,
                    payload=data,
                    output_format=kind,
                    target=target.name,
                    target_path=target,
                )
            acceptance = evaluate_fetch_acceptance(
                envelope,
                asset_profile="none",
                expected_doi=provenance["doi"],
                requested_outputs=modes,
                delivery_checks=checks,
            )
            outputs[path.with_name("acceptance.json")] = json_bytes(
                acceptance.model_dump(mode="json")
            )
    for record in provenance.get("outputs", []):
        target = ROOT / record["path"]
        if target in {path, path.with_name("article.md")}:
            data = outputs[target]
            record["size"] = len(data)
            record["sha256"] = hashlib.sha256(data).hexdigest()
    # Only the output records change; timings, response status and source hashes
    # describe the original acquisition and remain historical facts.
    outputs[provenance_path] = json_bytes(provenance)
    for target, data in outputs.items():
        target.write_bytes(data)
    return str(path.relative_to(ROOT))


def main():
    from tests.golden_criteria import iter_manifest_samples

    samples = [
        {"doi": s["doi"], "sample_id": s["doi"], "path": s["assets"]["extracted.md"]}
        for s in iter_manifest_samples(fixture_family="golden")
        if "sciencedirect.html" in s.get("assets", {})
    ]
    html_paths = sorted(CORPUS.glob("10.1016*/acquisition/sciencedirect*/extracted.md"))
    with tempfile.TemporaryDirectory(prefix="elsevier-refresh-") as temporary:
        os.environ["XDG_DATA_HOME"] = temporary
        os.environ["XDG_CACHE_HOME"] = temporary
        with ProcessPoolExecutor(max_workers=8) as pool:
            for result in pool.map(refresh, samples):
                print("XML", result["sample_id"], flush=True)
            for result in pool.map(refresh_html, html_paths):
                print("HTML", result, flush=True)
    print(f"Refreshed {len(samples)} XML and {len(html_paths)} HTML captures.")


if __name__ == "__main__":
    main()
