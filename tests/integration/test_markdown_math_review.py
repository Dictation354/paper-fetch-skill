"""Exercise the review script with the explicitly selected reader's real parser."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.paths import REPO_ROOT


def test_reader_keeps_iop_nested_math_and_arxiv_currency_inline(tmp_path):
    reader = os.environ.get("PAPER_FETCH_REVIEW_READER_ROOT")
    if not reader or not shutil.which("node"):
        pytest.skip("requires the explicitly selected installed LitRoot reader")
    from bs4 import BeautifulSoup

    from paper_fetch.extraction.markdown_render.formulas import (
        render_html_formula_container,
        render_inline_latex_markdown,
    )
    from paper_fetch.providers._arxiv_authors import _arxiv_math_markdown

    nested = (
        r"m\overset{\lower0.2em\hbox{$\smash{\scriptscriptstyle\rightharpoonup}$}} {g}"
    )
    iop = BeautifulSoup(
        '<span class="inline-eqn"><script type="math/tex">'
        + nested
        + "</script></span>",
        "html.parser",
    )
    arxiv = BeautifulSoup(
        r'<math alttext="\$75"><annotation encoding="application/x-tex">\$75</annotation></math>',
        "html.parser",
    )
    expressions = [nested, r"\$75", r"\text{for $x>1$}", r"\$"]
    rendered = [
        render_html_formula_container(iop.span),
        _arxiv_math_markdown(arxiv.math),
        render_inline_latex_markdown(expressions[2]),
        render_inline_latex_markdown(expressions[3]),
    ]
    path = tmp_path / "dollars.md"
    path.write_text("\n\n".join("Before " + value + " after." for value in rendered))
    report = tmp_path / "report.json"
    result = subprocess.run(
        [
            "node",
            str(REPO_ROOT / "scripts/review_markdown_math.mjs"),
            "--modules-root",
            reader,
            "--output",
            str(report),
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    data = json.loads(report.read_text())
    assert data["mathjax"] == "4.1.3"
    assert "katex" not in data
    assert "mhchem" in data["extensions"]
    row = data["files"][0]
    assert (row["formulas"], row["inline"], row["display"]) == (3, 3, 0)
    assert row["errors"] == []
    assert row["warnings"] == []
    assert row["delimiterCandidates"] == [
        {"line": 3, "column": 1, "text": "Before $75 after."}
    ]
    assert rendered[1] == expressions[1]  # Currency remains ordinary escaped prose.
    assert [rendered[0], rendered[2]] == [
        "$$" + tex + "$$" for tex in [expressions[0], expressions[2]]
    ]
    assert rendered[3] == r"$$ \$ $$"


def test_reader_parses_tex_norms_in_gfm_table_cells(tmp_path):
    reader = os.environ.get("PAPER_FETCH_REVIEW_READER_ROOT")
    if not reader or not shutil.which("node"):
        pytest.skip("requires the explicitly selected installed LitRoot reader")
    from paper_fetch.extraction.markdown_render.table_format import (
        render_aligned_markdown_table,
    )

    path = tmp_path / "table.md"
    path.write_text(
        "\n".join(
            render_aligned_markdown_table(
                [
                    ["Objective", "Value"],
                    [r"$\|x-y\|^2$", "1"],
                ]
            )
        )
    )
    report = tmp_path / "report.json"
    result = subprocess.run(
        [
            "node",
            str(REPO_ROOT / "scripts/review_markdown_math.mjs"),
            "--modules-root",
            reader,
            "--output",
            str(report),
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    row = json.loads(report.read_text())["files"][0]
    assert row["formulas"] == 1
    assert row["delimiterCandidates"] == []


def test_reader_parser_covers_inline_display_lists_tables_and_rejects_glue(tmp_path):
    reader = os.environ.get("PAPER_FETCH_REVIEW_READER_ROOT")
    if not reader or not shutil.which("node"):
        pytest.skip(
            "requires an explicit existing Markdown reader installation and Node"
        )
    path = tmp_path / "article.md"
    report = tmp_path / "report.json"
    path.write_text(
        "Inline $\\int SMBdt$.\n\n"
        "$$\n\\begin{split}x&=1\\end{split}\n$$\n\n"
        "1. item\n\n   $$\n   \\sum x\n   $$\n\n"
        "| Formula |\n| --- |\n| $\\iint x$ |\n\n"
        "$\\infty x$\n\n"
        "Bad $\\intSMBdt$, $\\intDdt$, $\\sumx$, $\\iintx$, $\\inftyx$.\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [
            "node",
            str(REPO_ROOT / "scripts/review_markdown_math.mjs"),
            "--modules-root",
            reader,
            "--output",
            str(report),
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 1, result.stderr
    data = json.loads(report.read_text())
    assert data["totals"] == {"files": 1, "formulas": 10, "errors": 5, "warnings": 0}
    row = data["files"][0]
    assert row["display"] == 3
    assert [e["expression"] for e in row["errors"]] == [
        r"\intSMBdt",
        r"\intDdt",
        r"\sumx",
        r"\iintx",
        r"\inftyx",
    ]
    assert all(e["line"] == 19 for e in row["errors"])
    assert all("Undefined control sequence" in e["message"] for e in row["errors"])
    assert Path(row["path"]) == path


def test_mathjax_review_locates_errors_and_isolates_document_macros(tmp_path):
    reader = os.environ.get("PAPER_FETCH_REVIEW_READER_ROOT")
    if not reader or not shutil.which("node"):
        pytest.skip("requires the explicitly selected installed LitRoot reader")
    first = tmp_path / "first.md"
    second = tmp_path / "second.md"
    asset = tmp_path / "figure.svg"
    asset.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
    bad_line = r"Bad $\unknownFormula$, $\frac{1}{$."
    first.write_text(
        r"Define $\newcommand{\reviewmacro}{x}$."
        + "\n\n"
        + r"Use $\reviewmacro$, $\ce{H2O}$ and $\cancel{x}$."
        + "\n\n"
        + bad_line
        + "\n\nAfter $x^2$.\n\n"
        + "![Figure](figure.svg)\n\nCash $75\n"
    )
    second.write_text(r"Other $\reviewmacro$ and $y^2$." + "\n")
    result = subprocess.run(
        [
            "node",
            str(REPO_ROOT / "scripts/review_markdown_math.mjs"),
            "--modules-root",
            reader,
            str(first),
            str(second),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 1, result.stderr
    data = json.loads(result.stdout)
    assert data["mathjax"] == "4.1.3"
    assert data["totals"] == {"files": 2, "formulas": 9, "errors": 3, "warnings": 0}
    one, two = data["files"]
    assert len(one["sha256"]) == 64
    for error, expression in zip(
        one["errors"], [r"\unknownFormula", r"\frac{1}{"], strict=True
    ):
        assert error["expression"] == expression
        assert error["line"] == error["endLine"] == 5
        assert error["column"] == bad_line.index("$" + expression) + 1
        assert error["displayMode"] is False
        assert error["context"] == ["root", "paragraph"]
    assert "Undefined control sequence" in one["errors"][0]["message"]
    assert "brace" in one["errors"][1]["message"].lower()
    assert one["warnings"] == two["warnings"] == []
    assert one["assets"] == [{"line": 9, "url": "figure.svg", "exists": True}]
    assert one["delimiterCandidates"] == [{"line": 11, "column": 1, "text": "Cash $75"}]
    assert [error["expression"] for error in two["errors"]] == [r"\reviewmacro"]
    assert two["errors"][0]["line"] == 1
    assert two["errors"][0]["column"] == 7


def test_reader_renders_preserved_styles_code_symbols_and_links():
    """Render the article with the selected LitRoot checkout's MarkdownReader."""
    reader = os.environ.get("PAPER_FETCH_REVIEW_READER_ROOT")
    if not reader or not shutil.which("node"):
        pytest.skip("requires the explicitly selected installed LitRoot reader")
    from xml.etree import ElementTree as ET

    from bs4 import BeautifulSoup

    from paper_fetch.extraction.xml_formulas import render_mathml_expression
    from paper_fetch.markdown.inline_tokens import (
        RawMarkdownToken,
        render_inline_tokens,
    )
    from paper_fetch.providers._article_markdown_common import render_inline_text

    prose = render_inline_text(
        ET.fromstring(
            '<p>para<bold>form</bold>aldehyde; <italic>A</italic><italic>B</italic>; Herb*MAP*YSD; CO<inf>2</inf>; x<sup>3</sup>; <monospace>&lt;NA&gt;</monospace>; <ext-link href="https://example.org/data_file">data</ext-link>.</p>'
        )
    )
    formula = render_mathml_expression(
        ET.fromstring(
            '<math><mi mathvariant="script">N</mi><mo>~</mo><mi>ln</mi><mfenced separators=""><mn>2</mn><mi>π</mi><mi>t</mi></mfenced></math>'
        )
    )
    adjacent = render_inline_tokens([RawMarkdownToken("$x$"), RawMarkdownToken("$y$")])
    markdown = (
        f"{prose}\n\nAdjacent {adjacent}.\n\n"
        '<span style="color:red" data-unsafe="yes">filtered</span>\n\n'
        f"$$\n{formula}\n$$\n\n```\n> x <- NA\n+ y\n```\n"
    )
    script = """
import { readFileSync } from 'node:fs'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { runnerImport } from 'vite'

const { module: { MarkdownReader } } = await runnerImport('./src/renderer/src/MarkdownReader.tsx')
const markdown = readFileSync(0, 'utf8')
process.stdout.write(renderToStaticMarkup(createElement(MarkdownReader, {
  projectId: 'review', paperId: 'sample', title: 'Sample', markdown
})))
"""
    completed = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=reader,
        input=markdown,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert completed.returncode == 0, completed.stderr
    article = BeautifulSoup(completed.stdout, "lxml").select_one(
        "article.markdown-reader"
    )
    assert article is not None
    assert article.find("strong", string="form")
    assert [n.get_text() for n in article.select("em")] == ["A", "B"]
    assert any(
        "paraformaldehyde; AB; Herb*MAP*YSD;" in p.get_text()
        for p in article.select("p")
    )
    assert article.find("sub", string="2")
    assert article.find("sup", string="3")
    assert article.find("a", href="https://example.org/data_file", string="data")
    assert article.find("code", string="<NA>")
    assert article.find("code", string="> x <- NA\n+ y\n")
    span = article.find("span", string="filtered")
    assert (
        span is not None
        and "style" not in span.attrs
        and "data-unsafe" not in span.attrs
    )
    inline = article.select("p > mjx-container")
    assert len(inline) == 2
    assert [n.select_one("mjx-assistive-mml").get_text() for n in inline] == ["x", "y"]
    display = article.select_one('mjx-container[display="true"]')
    assert display.select_one("svg path")
    text = display.select_one("mjx-assistive-mml").get_text()
    assert "∼" in text and "ln" in text and "," not in text
