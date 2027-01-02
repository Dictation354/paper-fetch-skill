"""Replay the seven archived sources from the original MathJax failure report."""

import hashlib
import json
import os
import re
import subprocess

import pytest
from bs4 import BeautifulSoup

from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.paths import REPO_ROOT
from tests.support.full_read_assertions import assert_equation_rows
from tests.support.replay import build_article_from_fixture

CONTRACTS = json.loads(
    (
        REPO_ROOT
        / "tests/fixtures/golden_criteria/_scenarios/review_contracts/expected.json"
    ).read_text()
)


def html_cell_formulas(source, markdown, expected):
    """Read actual Tier 2 table cells. Remark treats raw HTML as an opaque block."""
    native = source.select("table.ltx_tabular")
    tables = list(re.finditer(r"<table\b.*?</table>", markdown, re.S))
    expressions = []
    for table, (index, count) in zip(tables, expected, strict=True):
        cells = BeautifulSoup(table[0], "html.parser").select("td,th")
        line = markdown.count("\n", 0, table.start()) + 1
        before = len(expressions)
        for original, final in zip(native[index].select("td,th"), cells, strict=True):
            assert final.get("colspan", "1") == original.get("colspan", "1")
            actual = re.findall(r"\$([^$]+)\$", final.get_text())
            assert actual == [m["alttext"] for m in original.select("math")]
            expressions.extend((line, value) for value in actual)
        assert len(expressions) - before == count
    return expressions


@pytest.mark.parametrize("sample_id", CONTRACTS["samples"])
def test_archived_formula_fallbacks_match_persisted_latex_and_original_containers(
    sample_id, tmp_path
):
    reader = os.environ.get("PAPER_FETCH_REVIEW_READER_ROOT")
    if not reader:
        pytest.skip("requires an explicitly selected installed LitRoot")
    expected = CONTRACTS["samples"][sample_id]
    current = expected["current"]
    archived_path = current.get("baseline_path")
    fixture = golden_corpus_fixture_for_doi(
        sample_id.replace("_", "/", 1), historical=bool(archived_path)
    )
    article = build_article_from_fixture(fixture)
    actual = tmp_path / "replay.md"
    actual.write_text(
        article.to_ai_markdown(
            include_refs="all", max_tokens="full_text", asset_profile="all"
        )
    )
    baseline = (
        REPO_ROOT / archived_path
        if archived_path
        else REPO_ROOT / "tests/fixtures/golden_criteria" / sample_id / "extracted.md"
    )
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml", from_encoding="utf-8")
    body = actual.read_text()
    html = html_cell_formulas(source, body, current.get("html_tables", []))
    cells = tmp_path / "cell-expressions.md"
    # Exercise the reader's actual engine on the HTML text separately.
    cells.write_text(
        "\n\n".join(f"Cell {index} ${value}$." for index, (_, value) in enumerate(html))
    )
    reviewed = subprocess.run(
        [
            "node",
            str(REPO_ROOT / "scripts/review_markdown_math.mjs"),
            "--modules-root",
            reader,
            "--include-formulas",
            str(actual),
            str(baseline),
            str(cells),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert reviewed.returncode == 0, reviewed.stderr or reviewed.stdout[-1000:]
    replay, persisted, cell_render = json.loads(reviewed.stdout)["files"]
    assert not replay["errors"] and not cell_render["errors"]
    assert [n["expression"] for n in cell_render["formulaNodes"]] == [
        value for _, value in html
    ]
    assert cell_render["inline"] == len(html)
    assert persisted["sha256"] == current["baseline_sha256"]
    assert (replay["formulas"], replay["inline"], replay["display"]) == (
        current["formulas"],
        current["inline"],
        current["display"],
    )

    def expected_latex(expression):
        if sample_id != "10.1098_rsos.201188":
            return expression
        # The October snapshot predates texmath 0.13.4. The six source
        # mtables specify right/left alignment; mtext contains a literal
        # backslash followed by a non-breaking space.
        return (
            expression.replace(r"\begin{matrix}", r"\begin{aligned}")
            .replace(r"\end{matrix}", r"\end{aligned}")
            .replace(r"\text{and\textbackslash~}", r"\text{and\textbackslash{}~}")
        )

    def container_sha256(row):
        containers = [(n["displayMode"], n["context"]) for n in row["formulaNodes"]]
        return hashlib.sha256(
            json.dumps(containers, separators=(",", ":")).encode()
        ).hexdigest()

    observed = [
        (n["line"], n["expression"], n["displayMode"]) for n in replay["formulaNodes"]
    ]
    if "arxiv" in sample_id:
        assert_equation_rows(source, article, body)
    if archived_path:
        # The October reader saw pipe tables. Their formulas now reside in
        # semantic HTML, in the original order relative to the surrounding text.
        observed.extend((line, value, False) for line, value in html)
        observed.sort(key=lambda row: row[0])
    previous = persisted["formulaNodes"]
    if sample_id == "10.1098_rsos.201188":
        containers = source.select(".disp-formula, .inline-formula")
        modes = ["disp-formula" in m["class"] for m in containers]
    else:
        modes = [n["displayMode"] for n in previous]
    # These positions belong to the October captures, whose node IDs differ
    # from the refreshed papers. Keep the archived Markdown unchanged.
    corrected = {
        "10.48550_arxiv.2605.06556v1": {
            365: "S4.Thmtheorem10.p1.2.m2",
            366: "S4.Ex26.m1",
            367: "S4.Thmtheorem11.p1.1.1.m1",
            370: "S4.Thmtheorem12.p1.1.1.m1",
            374: "S4.Thmtheorem13.p1.2.2.m2",
        },
        "10.48550_arxiv.2605.06659v1": {
            6: "S1.p1.4.m4",
            19: "S2.p3.1.m1",
            20: "S2.p3.2.m2",
            36: "S3.F1.5.m2",
            40: "S3.p1.3.m3",
            45: "S3.p2.1.m1",
        },
    }.get(sample_id, {})
    for position, ((_, expression, mode), n, expected_mode) in enumerate(
        zip(observed, previous, modes, strict=True)
    ):
        assert mode == expected_mode
        prior = expected_latex(n["expression"])
        if position in corrected:
            node = source.find("math", id=corrected[position])
            tokens = [t.text for t in node.select("mi")]
            if "𝒈" in tokens:
                prior = prior.replace(r"\mathbf{g}", r"\boldsymbol{g}")
            if "𝝉" in tokens:
                prior = prior.replace(r"\mathbf{τ}", r"\boldsymbol{τ}")
            if "…" in tokens:
                prior = prior.replace(
                    r"\mathrm{…}", r'\mmlToken{mi}[mathvariant="normal"]{…}'
                )
            assert prior != n["expression"]
        if archived_path and prior.startswith(r"\begin{aligned}"):
            # The old delivery omitted empty alignment cells. The source and
            # every slot were independently checked in assert_equation_rows.
            expression = expression.replace("\n & ", "\n")
        assert expression == prior
    # Some archives predate recovery of emphasis and strong from LaTeXML.
    assert container_sha256(persisted) == current.get(
        "baseline_container_sha256", current["container_sha256"]
    )
    assert container_sha256(replay) == current["container_sha256"]
    diagnostics = article.quality.semantic_losses.formula_diagnostics
    fallbacks = [d for d in diagnostics if d["source_tex"] and d["backend"]]
    assert len(fallbacks) == expected["mathml_fallbacks"]
    assert all(d["valid"] and d["validation_errors"] for d in fallbacks)
    assert article.quality.semantic_losses.formula_fallback_count >= len(fallbacks)
    if sample_id.endswith("0811.2625v2"):
        assert any("small-caps" in d["style_degradations"] for d in fallbacks)
    errors = expected["original_errors"]
    assert len(errors) == expected["previous_errors"]
    for path, digest in expected["source_hashes"].items():
        assert hashlib.sha256((REPO_ROOT / path).read_bytes()).hexdigest() == digest
    for error in errors:
        assert any(
            d["valid"]
            and (
                d["source_tex"] == error["expression"]
                or (
                    not d["source_tex"]
                    and " ".join(d["final_latex"].split())
                    == " ".join(expected_latex(error["expression"]).split())
                )
            )
            for d in diagnostics
        ), error
