"""Opt-in serial publisher audit; only freshly archived attachments count as success."""

import hashlib
import json
import os
import shutil
import time
from dataclasses import asdict
from pathlib import Path
from urllib.parse import urljoin
from zipfile import ZipFile

import pytest

from paper_fetch.browser_preflight import static_browser_capabilities
from paper_fetch.http import HttpTransport
from paper_fetch.provider_catalog import provider_names
from paper_fetch.providers._registry import browser_asset_policy
from paper_fetch.providers.browser_workflow.client import BrowserWorkflowClient
from paper_fetch.runtime import RuntimeContext
from paper_fetch.service import fetch_paper, resolve_paper
from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance
from paper_fetch.workflow.types import FetchStrategy
from tests.live._runtime_env import build_isolated_live_env

# Baseline papers and the files declared by their publisher attachment controls.
SAMPLES = {
    "acs": ("10.1021/acsomega.4c03987", ["ao4c03987_si_001.pdf"]),
    "aip": ("10.1063/5.0129134", ["125205_1_epaps.zip"]),
    "ams": ("10.1175/jcli-d-23-0738.1", ["10.1175_JCLI-D-23-0738.s1.pdf"]),
    "annualreviews": (
        "10.1146/annurev-neuro-062111-150343",
        ["ne36_schiller_supmat.pdf", *(f"schiller_video{i}.mpg" for i in range(1, 5))],
    ),
    "elsevier": (
        "10.1016/j.ecolind.2024.112140",
        ["1-s2.0-S1470160X24005971-mmc1.docx"],
    ),
    "ieee": ("10.1109/RITA.2026.3668995", ["supp1-3668995.pdf"]),
    "iop": ("10.1088/1748-9326/ab7d02", ["ERL_15_5_054014_suppdata.pdf"]),
    "mdpi": ("10.3390/s23010001", ["sensors-2080372-supplementary.xlsx"]),
    "pnas": (
        "10.1073/pnas.2322622121",
        ["pnas.2322622121.sapp.pdf", "pnas.2322622121.sd01.xlsx"],
    ),
    "royalsocietypublishing": ("10.1098/rsos.150470", ["rsos150470supp1.pdf"]),
    "rsc": ("10.1039/d5gc03562g", ["d5gc03562g1_suppl.pdf"]),
    "science": ("10.1126/science.aei2575", ["science.aei2575_sm.pdf"]),
    "tandf": ("10.1080/15481603.2026.2667034", ["tgrs_a_2667034_sm1980.docx"]),
    "wiley": ("10.1111/gcb.16414", ["gcb16414-sup-0001-FigureS1.docx"]),
}


@pytest.mark.parametrize(
    "provider",
    sorted(
        name
        for name in provider_names()
        if browser_asset_policy(name).click_supplements
    ),
)
def test_live_supplement_click(provider, monkeypatch):
    if os.environ.get("PAPER_FETCH_RUN_SUPPLEMENT_CLICK") != "1":
        pytest.skip(
            "Set PAPER_FETCH_RUN_SUPPLEMENT_CLICK=1; shared browser state requires -n 0"
        )
    assert os.environ.get("PYTEST_XDIST_WORKER") is None, (
        "run live audit serially (-n 0)"
    )
    doi, expected_files = SAMPLES[provider]
    root = Path(
        os.environ.get(
            "PAPER_FETCH_LIVE_ARTIFACT_DIR", ".paper-fetch-runs/supplement-click-live"
        )
    )
    output = root / provider
    output.mkdir(parents=True, exist_ok=False)
    env, isolation = build_isolated_live_env()
    env["PAPER_FETCH_BROWSER_HEADLESS"] = "true"
    env.setdefault("PAPER_FETCH_BROWSER_TIMEOUT_MS", "600000")
    if provider == "elsevier":
        env["ELSEVIER_API_KEY"] = ""  # Exercise the ScienceDirect browser route.
    # An explicitly selected existing legal session may be copied into the
    # isolated profile; attachment files and HTTP/artifact caches stay fresh.
    from paper_fetch.providers.browser_runtime.api import load_runtime_config
    from paper_fetch.providers.browser_runtime.paths import backend_profile_dir
    from paper_fetch.providers.browser_runtime.profile import profile_path

    state_root = os.environ.get("PAPER_FETCH_LIVE_CHROMIUM_PROFILE_SOURCE")
    reused_state = False
    if state_root:
        config = load_runtime_config(env, provider=provider, doi=doi)
        target = profile_path(config)
        source = backend_profile_dir(Path(state_root) / provider, config.backend)
        if source.is_dir():
            shutil.copytree(
                source,
                target,
                ignore=shutil.ignore_patterns(
                    "Singleton*",
                    "lockfile",
                    "lock",
                    ".parentlock",
                    "chromium",
                    "DevToolsActivePort",
                    ".paper-fetch-*.lock",
                ),
            )
            reused_state = True
    started = time.monotonic()
    report = {
        "provider": provider,
        "doi": doi,
        "success": False,
        "asset_profile": "all",
        "fresh_output": str(output.resolve()),
        "storage_state_reused": reused_state,
        "files": [],
    }
    # Exercise browser assets even when AMS acquired its article over HTTP.
    monkeypatch.setattr(
        BrowserWorkflowClient, "_direct_http_asset_mode", lambda *_: False
    )
    try:
        report["static_browser_capabilities"] = static_browser_capabilities(
            env, provider=provider
        )
        with RuntimeContext(
            env=env,
            transport=HttpTransport(),
            download_dir=output,
            artifact_mode="all",
            asset_profile="all",
        ) as runtime:
            runtime.initialize_deadline(600)
            resolved = resolve_paper(doi, context=runtime)
            report["identity"] = resolved.to_dict()
            assert resolved.doi.lower() == doi.lower(), report["identity"]
            envelope = fetch_paper(
                doi,
                modes={"article"},
                context=runtime,
                strategy=FetchStrategy(
                    preferred_providers=[provider],
                    asset_profile="all",
                    allow_metadata_only_fallback=False,
                ),
            )
            report["acceptance"] = evaluate_fetch_acceptance(
                envelope, asset_profile="all", expected_doi=doi
            ).model_dump(mode="json")
            assert envelope.article is not None
            article = envelope.article
            report["source"] = article.source
            report["events"] = list(article.trace)
            report["asset_failures"] = list(article.quality.asset_failures)
            report["assets"] = [asdict(asset) for asset in article.assets]
            supplements = [
                asset for asset in article.assets if asset.kind == "supplementary"
            ]
            for asset in supplements:
                if not asset.path:
                    continue
                path = Path(asset.path)
                size = path.stat().st_size
                assert size == asset.downloaded_bytes > 0
                with path.open("rb") as stream:
                    signature = stream.read(8)
                    stream.seek(0)
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                attempts = [
                    attempt
                    for attempt in asset.recovery_attempts
                    if attempt.get("stage") in {"direct_url", "page_click"}
                ]
                assert attempts and attempts[-1]["result"] == "accepted", attempts
                assert len(attempts) == 1 or [a["stage"] for a in attempts] == [
                    "direct_url",
                    "page_click",
                ]
                record = {
                    "path": str(path.resolve()),
                    "size": size,
                    "sha256": digest,
                    "content_type": asset.content_type,
                    "attempts": attempts,
                    "route": attempts[-1],
                }
                if path.suffix.lower() == ".pdf" or provider == "science":
                    assert signature.startswith(b"%PDF-")
                    import pymupdf

                    with pymupdf.open(path) as document:
                        record["pages"] = len(document)
                        assert record["pages"] > 0
                        if provider == "science":
                            record["first_page_doi"] = doi
                            assert f"DOI: {doi}" in document[0].get_text()
                elif (
                    path.suffix.lower() in {".docx", ".xlsx", ".zip"}
                    or provider == "mdpi"
                ):
                    with ZipFile(path) as archive:
                        assert archive.namelist() and archive.testzip() is None
                        if path.suffix.lower() == ".docx":
                            assert "word/document.xml" in archive.namelist()
                        if path.suffix.lower() == ".xlsx":
                            assert "xl/workbook.xml" in archive.namelist()
                elif path.suffix.lower() == ".mpg":
                    assert signature.startswith(b"\x00\x00\x01")
                report["files"].append(record)
            assert supplements and len(report["files"]) == len(supplements), (
                "No complete freshly downloaded supplementary assets"
            )
            assert not any(
                failure.get("kind") == "supplementary"
                for failure in article.quality.asset_failures
            ), "Supplementary acceptance failed"
            names = []
            for record in report["files"]:
                path = Path(record["path"])
                if provider == "science":
                    expected_name = expected_files[0]
                    assert record["pages"] == 60
                    assert path.name == expected_name
                    assert urljoin(
                        "https://www.science.org", record["route"]["original_href"]
                    ) == (
                        f"https://www.science.org/doi/suppl/{doi}/suppl_file/"
                        f"{expected_name}"
                    )
                    names.append(path.name)
                elif provider == "mdpi":
                    with ZipFile(path) as archive:
                        names.extend(archive.namelist())
                elif provider == "pnas":
                    assert path.name == Path(record["route"]["original_href"]).name
                    names.append(path.name)
                else:
                    names.append(path.name)
            assert sorted(names) == sorted(expected_files)
            report["success"] = True
    except Exception as exc:
        report["error"] = {"type": type(exc).__name__, "message": str(exc)}
        raise
    finally:
        report["seconds"] = round(time.monotonic() - started, 3)
        (output / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n"
        )
        isolation.cleanup()
