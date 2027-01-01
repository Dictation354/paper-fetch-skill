"""Child pytest probes demonstrate that evidence policy fails closed."""

import json

import pytest

from tests.fixture_catalog import fixture_catalog
from tests.golden_criteria import golden_criteria_manifest
from tests.paths import REPO_ROOT
from tests.support.pytest_probe import assert_probe_cases, run_pytest_probe

CONTENT = {"kind": "content", "scope": "original paragraph", "primary": ["source"]}


def _probe(tmp_path, source, *, overrides=None, conftest="", integrity=False):
    root = tmp_path / "probe"
    tests = root / "tests"
    layer = tests / "golden"
    layer.mkdir(parents=True)
    if integrity:
        conftest += """
def pytest_sessionstart(session):
    import json
    from pathlib import Path
    from tests.support.test_evidence import validate_ledger
    ledger_path = Path(session.config.getoption("--test-evidence-manifest"))
    validate_ledger(json.loads(ledger_path.read_text()), ledger_path.parent.parent)
"""
    (root / "conftest.py").write_text(
        'pytest_plugins = ["tests.support.test_evidence"]\n' + conftest
    )
    (layer / "test_probe.py").write_text(source)
    ledger = {
        "version": 2,
        "modules": {
            "tests/golden/test_probe.py": {
                "default": CONTENT,
                "overrides": overrides or {},
            }
        },
    }
    path = tests / "test-evidence.json"
    path.write_text(json.dumps(ledger))
    result = run_pytest_probe(
        root,
        layer,
        "--test-evidence-manifest",
        str(path),
        "--junitxml",
        str(tmp_path / "report.xml"),
        timeout=90,
    )
    return result.returncode, result.stdout + result.stderr


def _source_path(origin):
    return next(
        r.absolute_path
        for r in fixture_catalog().values()
        if r.origin_kind == origin and r.absolute_path.suffix == ".html"
    )


def test_only_module_mechanisms_may_omit_the_reason():
    from tests.support.test_evidence import validate_entry

    entry = {"kind": "mechanism", "scope": "Injected failure"}
    validate_entry(entry, "module", module_default=True)
    with pytest.raises(ValueError, match="missing mechanism reason"):
        validate_entry(entry, "override")
    for default in (True, False):
        with pytest.raises(ValueError, match="missing mechanism reason"):
            validate_entry(dict(entry, reason=""), "empty", module_default=default)


def _reviewed_entry(test_name):
    return dict(
        CONTENT,
        template_gap=True,
        template_review={
            "status": "covered",
            "scope": "Same captured paragraph",
            "evidence_tests": [f"tests/golden/test_probe.py::{test_name}"],
            "remaining": [],
        },
    )


def test_evidence_rules_apply_independently_in_child_pytest(tmp_path):
    real = _source_path("real_replay")
    fake = _source_path("synthetic")
    scenario = _source_path("contract_scenario")
    missing = REPO_ROOT / "tests/fixtures/unregistered.html"
    image = next(
        r.absolute_path
        for r in fixture_catalog().values()
        if r.origin_kind == "synthetic" and r.absolute_path.suffix == ".png"
    )
    source = f"""
from pathlib import Path

def test_synthetic():
    Path({str(fake)!r}).read_text()

def test_contract_scenario():
    Path({str(scenario)!r}).read_text()

def test_missing():
    try:
        Path({str(missing)!r}).read_text()
    except FileNotFoundError:
        pass

def test_no_input():
    assert "fabricated"

def test_mixed_sources():
    Path({str(real)!r}).read_text()
    Path({str(fake)!r}).read_text()

def test_synthetic_asset():
    Path({str(real)!r}).read_text()
    Path({str(image)!r}).read_bytes()

def test_inline_asset():
    Path({str(real)!r}).read_text()
    assert b"placeholder image"

def test_reviewed_synthetic():
    assert Path({str(fake)!r}).read_text()

def test_reviewed_real():
    assert Path({str(real)!r}).read_text()

def test_new():
    assert Path({str(real)!r}).read_text()
"""
    with_asset = dict(CONTENT, primary=["source", "asset"])
    status, output = _probe(
        tmp_path,
        source,
        overrides={
            "test_synthetic_asset": with_asset,
            "test_inline_asset": with_asset,
            "test_reviewed_synthetic": _reviewed_entry("test_reviewed_synthetic"),
            "test_reviewed_real": _reviewed_entry("test_reviewed_real"),
        },
        integrity=True,
    )
    assert status == 1, output
    expected = {
        "test_synthetic": "content primary evidence is synthetic",
        "test_contract_scenario": "content primary evidence is contract_scenario",
        "test_missing": "unregistered fixture input",
        "test_no_input": "did not read its declared primary evidence: source",
        "test_mixed_sources": "content primary evidence is synthetic",
        "test_synthetic_asset": "content primary evidence is synthetic",
        "test_inline_asset": "did not read its declared primary evidence: asset",
        "test_reviewed_synthetic": "content primary evidence is synthetic",
        "test_reviewed_real": None,
        "test_new": None,
    }
    assert_probe_cases(tmp_path / "report.xml", expected)


@pytest.mark.parametrize("origin", ["real_replay", "synthetic"])
def test_parametrized_cached_original_propagates_across_workers(tmp_path, origin):
    real = _source_path(origin)
    source = f"""
from pathlib import Path
import pytest
from tests.support import replay
from tests.golden_corpus import GoldenCorpusFixture

def build(fixture, *, asset_profile=None):
    assert asset_profile is None
    marker = replay.ROOT / "builder-was-called"
    assert not marker.exists(), "canonical builder ran twice across workers"
    marker.write_text("called")
    return Path({str(real)!r}).read_text()

@pytest.fixture(scope="session", autouse=True)
def setup(tmp_path_factory):
    import tests.golden_corpus
    tests.golden_corpus.build_article_from_fixture = build
    base = tmp_path_factory.getbasetemp().parent
    replay.ROOT = base / 'evidence-build'
    replay.ROOT.mkdir(exist_ok=True)

@pytest.mark.parametrize('value', range(48))
def test_probe(value):
    assert replay.build_article_from_fixture(GoldenCorpusFixture('probe', {{'sample_id':'probe'}}))
"""
    status, output = _probe(tmp_path, source)
    assert status == (0 if origin == "real_replay" else 1), output
    error = None if origin == "real_replay" else "content primary evidence is synthetic"
    assert_probe_cases(
        tmp_path / "report.xml", {f"test_probe[{i}]": error for i in range(48)}
    )


def test_module_loading_and_shared_fixture_cache_keep_evidence(tmp_path):
    real = _source_path("real_replay")
    source = f"""
from pathlib import Path
import pytest
RAW = Path({str(real)!r}).read_text()
@pytest.fixture(scope='session')
def shared(): return RAW
@pytest.mark.parametrize('value', range(4))
def test_probe(value, shared): assert shared
"""
    conftest = """
from pathlib import Path
import tests.fixture_catalog as catalog
original = catalog._iter_manifest_records

def checked_records(source_digest):
    Path("catalog-validated").touch(exist_ok=False)
    return original(source_digest)

catalog._iter_manifest_records = checked_records
"""
    status, output = _probe(tmp_path, source, conftest=conftest)
    assert status == 0, output
    assert (tmp_path / "probe/catalog-validated").is_file()


@pytest.mark.parametrize(
    "change,message",
    [
        ("unknown", "Unknown asset_origins"),
        ("conflict", "Conflicting asset origins"),
        ("spoof", "Unproven synthetic origin override"),
    ],
)
def test_bad_asset_override_rejected_by_child_pytest(tmp_path, change, message):
    manifest = json.loads(json.dumps(golden_criteria_manifest()))
    sample = next(iter(manifest["samples"].values()))
    if change == "unknown":
        sample["asset_origins"] = {"not-an-asset": "real_replay"}
    elif change == "spoof":
        sample = next(
            s
            for s in manifest["samples"].values()
            if s["origin_kind"] == "synthetic"
            and any(
                k.endswith(".html") and not k.startswith("acquisition/")
                for k in s["assets"]
            )
        )
        sample["asset_origins"] = {
            next(
                k
                for k in sample["assets"]
                if k.endswith(".html") and not k.startswith("acquisition/")
            ): "real_replay"
        }
    else:
        duplicate = dict(sample, origin_kind="synthetic", asset_origins={})
        manifest["samples"]["conflicting-alias"] = duplicate
    custom = tmp_path / "manifest.json"
    custom.write_text(json.dumps(manifest))
    conftest = f"""
import json
from pathlib import Path
import tests.fixture_catalog as catalog
catalog.golden_criteria_manifest = lambda: json.loads(Path({str(custom)!r}).read_text())
catalog.CATALOG.clear()
"""
    status, output = _probe(tmp_path, "def test_probe(): pass\n", conftest=conftest)
    assert status != 0 and message in output, output


@pytest.mark.parametrize(
    "case",
    [
        "unreviewed",
        "no_evidence",
        "stale",
        "mechanism_target",
        "empty_partial",
    ],
)
def test_template_gap_review_cannot_invent_content_coverage(tmp_path, case):
    from tests.support.test_evidence import validate_ledger

    entry = _reviewed_entry("test_probe")
    review = entry["template_review"]
    if case == "unreviewed":
        del entry["template_review"]
    elif case == "no_evidence":
        review["evidence_tests"] = []
    elif case == "stale":
        review["evidence_tests"] = ["tests/golden/test_probe.py::test_deleted"]
    elif case == "mechanism_target":
        entry.update(kind="mechanism", reason="Injected control")
    elif case == "empty_partial":
        review["status"] = "partial"

    probe = tmp_path / "tests/golden/test_probe.py"
    probe.parent.mkdir(parents=True)
    probe.write_text("def test_probe(): pass\n")
    ledger = {
        "version": 2,
        "modules": {"tests/golden/test_probe.py": {"default": entry}},
    }
    with pytest.raises(ValueError, match="template review"):
        validate_ledger(ledger, tmp_path)


def test_evidence_ledger_integrity():
    from tests.support.test_evidence import LEDGER, validate_ledger

    validate_ledger(json.loads(LEDGER.read_text()), REPO_ROOT)


@pytest.mark.parametrize("case", ["override", "module", "reference"])
def test_stale_ledger_entries_are_rejected(tmp_path, case):
    from tests.support.test_evidence import validate_ledger

    layer = tmp_path / "tests/golden"
    layer.mkdir(parents=True)
    (layer / "test_probe.py").write_text("def test_probe(): pass\n")
    entry = dict(CONTENT)
    module = {"default": entry}
    ledger = {"version": 2, "modules": {"tests/golden/test_probe.py": module}}
    if case == "override":
        module["overrides"] = {"test_deleted": CONTENT}
    elif case == "module":
        ledger["modules"]["tests/golden/test_deleted.py"] = module
    else:
        entry["template_review"] = {
            "status": "covered",
            "scope": "paragraph",
            "remaining": [],
            "evidence_tests": ["tests/golden/test_probe.py::test_deleted"],
        }
    with pytest.raises(ValueError, match="stale"):
        validate_ledger(ledger, tmp_path)
