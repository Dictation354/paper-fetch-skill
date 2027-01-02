"""Real worker protocol, offline font layout and per-document macro lifecycle."""

import shutil

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.rich_text import read_inline
from paper_fetch.extraction.source_ledger import html_document
from paper_fetch.formula.convert import formula_runtime_env
from paper_fetch.formula.validation import (
    TexValidationSession,
    formula_diagnostics,
    formula_validation_session,
    select_formula_latex,
)
from paper_fetch.models.segments import inline_text
from tests.paths import REPO_ROOT


@pytest.fixture
def validator():
    if not (REPO_ROOT / ".formula-tools/node_modules/@mathjax/src").exists():
        pytest.skip("requires prepared formula-tools MathJax dependencies")
    with (
        formula_runtime_env(
            {
                "PAPER_FETCH_FORMULA_TOOLS_DIR": str(REPO_ROOT / ".formula-tools"),
                "MATHML_TO_LATEX_NODE_BIN": shutil.which("node"),
                "TEXMATH_BIN": shutil.which("texmath") or "texmath",
            }
        ),
        formula_validation_session() as session,
    ):
        yield session


def test_mathjax_worker_reuses_process_but_isolates_document_macros(validator):
    assert validator.validate(r"\newcommand{\isolated}{x}", False).valid
    assert validator.validate(r"\isolated", False).valid
    process = validator.worker._process
    assert validator.validate(r"\mathbbm{1}+\textdegree+\ce{H2O}", True).valid
    assert validator.worker._process is process
    other = TexValidationSession()
    try:
        result = other.validate(r"\isolated", False)
        assert not result.valid and "Undefined control sequence" in result.error
        assert other.worker._process is process
    finally:
        other.close()


def test_html_fallback_compiles_and_original_failure_stays_visible(validator):
    payload = r'<span id="eq1" class="inline-formula"><tex-math>\bm{x}</tex-math><math alttext="\bm{x}"><mi mathvariant="bold">x</mi><annotation encoding="application/x-tex">\bm{x}</annotation></math></span>'
    node = BeautifulSoup(payload, "html.parser").span
    before = str(node)
    rendered = inline_text(read_inline(node))
    assert r"\bm" not in rendered
    assert str(node) == before
    selection = next(iter(validator.selections.values()))
    assert selection.valid and selection.backend and selection.style_degradations
    failed = BeautifulSoup(
        r'<span class="inline-formula"><tex-math>\unavailableMacro{x}</tex-math></span>',
        "html.parser",
    ).span
    assert inline_text(read_inline(failed)) == r"$\unavailableMacro{x}$"
    assert not validator.validate(r"\unavailableMacro{x}", False).valid


def test_extraction_documents_isolate_macros_inside_one_fetch_session(validator):
    def extract(expression):
        with html_document(
            "annualreviews", "<article/>", "https://example.org/document"
        ) as source:
            first = select_formula_latex(expression, None, display_mode=False)
            with html_document(
                "annualreviews", "<article/>", "https://example.org/document"
            ) as nested:
                assert nested is source
                assert (
                    select_formula_latex(expression, None, display_mode=False) is first
                )
            assert [item["source_tex"] for item in formula_diagnostics()] == [
                expression
            ]
            return first

    assert extract(r"\newcommand{\documentOnly}{x}").valid
    assert not extract(r"\documentOnly").valid
    assert [item["source_tex"] for item in formula_diagnostics()] == [r"\documentOnly"]
    assert validator.worker is None  # Parent fetch only collects diagnostics.


def test_arxiv_same_compilation_verifies_conversion_but_retains_failure(validator):
    from paper_fetch.formula.validation import capture_formula_diagnostics
    from paper_fetch.models.schema import SemanticLosses

    html = r'<math id="m1" class="ltx_Math" alttext="\mathds{1}"><semantics><mn>𝟙</mn><annotation encoding="application/x-tex">\mathds{1}</annotation></semantics></math>'
    with html_document("arxiv", html, "https://arxiv.org/html/2412.19437v2"):
        [inline] = read_inline(BeautifulSoup(html, "lxml").math)
        losses = SemanticLosses()
        capture_formula_diagnostics(losses, count_fallbacks=True)
    [entry] = losses.formula_diagnostics
    assert entry["backend"] and entry["validation_errors"]
    assert entry["final_latex"] == inline.latex and entry["source_tex"] == r"\mathds{1}"
    assert entry["equivalence"]["status"] == "equivalent"
    assert losses.formula_fallback_count == losses.rejected_tex_count == 1
    assert not losses.degraded_formulas and not inline.degraded
    entry.pop("equivalence")
    assert losses.degraded_formulas
