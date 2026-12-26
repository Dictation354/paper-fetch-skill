"""Exercise unit policy in child pytest sessions with the project configuration."""

import subprocess

import pytest

from tests.paths import REPO_ROOT
from tests.support.pytest_probe import assert_probe_cases, run_pytest_probe


def _run_unit(tmp_path, source, *args):
    unit = tmp_path / "unit"
    unit.mkdir()
    (tmp_path / "conftest.py").write_text('pytest_plugins = ["tests.conftest"]\n')
    (unit / "test_probe.py").write_text(source)
    return run_pytest_probe(tmp_path, unit, *args, timeout=180)


def test_unit_real_boundaries_fail_before_external_work(tmp_path):
    source = """
import os
import subprocess
import sys
from tests.golden_corpus import build_article_from_fixture
from tests.golden_criteria import golden_criteria_asset

import pytest
import pymupdf
import pymupdf4llm
from pymupdf4llm import batch_converter
from pymupdf4llm.helpers import document_layout, pymupdf_rag

# Capture aliases during collection, before any per-test fixture can patch them.
converters = [
    getattr(owner, name)
    for owner in (pymupdf4llm, pymupdf_rag, pymupdf.Document)
    for name in ("to_markdown", "to_json", "to_text", "to_chunks")
] + [
    pymupdf.convert_batch,
    pymupdf4llm.convert_batch,
    batch_converter.convert_batch,
    document_layout.parse_document,
    pymupdf4llm._layout_to_markdown,
    pymupdf4llm._layout_to_json,
    pymupdf4llm._layout_to_text,
]

@pytest.mark.parametrize("converter", converters, ids=range(len(converters)))
def test_alias(converter):
    converter("unused.pdf")

def test_pdf_imports_and_core_api():
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((72, 72), "Minimal snippet")
        assert "Minimal snippet" in page.get_text()
    assert callable(pymupdf4llm.to_markdown)
    assert callable(document_layout.parse_document)
    assert callable(pymupdf_rag.to_markdown)

def test_mock_converter(monkeypatch):
    from paper_fetch.providers._pdf_common import _render_default_pdf_markdown_in_process
    monkeypatch.setattr(pymupdf4llm, "to_markdown", lambda *a, **kw: "mock output")
    assert _render_default_pdf_markdown_in_process("unused.pdf") == "mock output"

def test_process():
    subprocess.run([sys.executable, "-c", "raise SystemExit(99)"])

def test_shell():
    os.system("exit 99")

def test_conversion():
    pymupdf4llm.to_markdown("unused.pdf")

def test_replay():
    build_article_from_fixture(None)

def test_html_source():
    golden_criteria_asset("10.1038/nature12915", "original.html").read_text()
"""
    report_path = tmp_path / "unit-boundaries.xml"
    result = _run_unit(tmp_path, source, "--junitxml", str(report_path))
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert_probe_cases(
        report_path,
        {
            **{f"test_alias[{i}]": "real PDF conversion;" for i in range(19)},
            "test_process": "external process",
            "test_shell": "external process",
            "test_conversion": "real PDF conversion",
            "test_replay": "full-paper replay builder",
            "test_html_source": "canonical full-paper source read",
            "test_pdf_imports_and_core_api": None,
            "test_mock_converter": None,
        },
    )


def test_unit_converter_aliases_are_guarded_during_collection(tmp_path):
    result = _run_unit(
        tmp_path,
        "from pymupdf4llm.helpers.pymupdf_rag import to_markdown as convert\n"
        'convert("unused.pdf")\n',
        "--collect-only",
    )
    assert result.returncode == 2, result.stdout + result.stderr
    assert "real PDF conversion" in result.stdout + result.stderr


@pytest.mark.parametrize("marker", ["browser", "live", "allow_subprocess"])
def test_unit_cannot_bypass_boundaries_with_markers(tmp_path, marker):
    result = _run_unit(
        tmp_path,
        f"import pytest\n@pytest.mark.{marker}\ndef test_bad(): pass\n",
        "--collect-only",
    )
    assert result.returncode == 4
    assert f"forbidden marker {marker}" in result.stdout + result.stderr


def test_default_collection_excludes_golden_and_explicit_golden_is_complete():
    import ast
    import tomllib

    config = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())
    assert config["tool"]["pytest"]["ini_options"]["testpaths"] == [
        "tests/unit",
        "tests/integration",
    ]
    module = ast.parse((REPO_ROOT / "tests/golden/test_golden_corpus.py").read_text())
    inventory = next(
        n
        for n in module.body
        if isinstance(n, ast.Assign)
        and any(
            isinstance(t, ast.Name) and t.id == "GOLDEN_CORPUS_FIXTURES"
            for t in n.targets
        )
    )
    assert ast.unparse(inventory.value) == "iter_golden_corpus_fixtures()"
    assert not any(
        isinstance(n, ast.Attribute) and n.attr == "skipif" for n in ast.walk(module)
    )


@pytest.mark.parametrize(
    "args", [("--fast", "--with-golden"), ("--with-golden", "--skip-integration")]
)
def test_preflight_rejects_partial_golden_run(args):
    result = subprocess.run(
        ["bash", str(REPO_ROOT / "scripts/dev-preflight.sh"), *args],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 2
    assert "conflicts" in result.stderr
