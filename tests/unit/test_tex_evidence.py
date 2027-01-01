"""Source TeX is literal except for enclosing delimiters and outer padding."""

from dataclasses import replace

import pytest

from paper_fetch.models.codec import article_from_payload
from paper_fetch.models.schema import RenderOptions
from paper_fetch.models.segments import MathInline, Paragraph
from paper_fetch.providers.plos import PlosClient
from paper_fetch.workflow.acceptance.delivery_fidelity import DeliveryInput
from paper_fetch.workflow.rendering import build_fetch_envelope
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
from tests.support.verification.delivery_fidelity import check_export
from tests.support.verification.fidelity import Checks
from tests.support.verification.source_audit import audit_source


def _plos_formula(xml):
    doi = "10.1371/journal.pone.0012345"
    url = f"https://journals.plos.org/plosone/article/file?id={doi}&type=manuscript"
    raw = f"""<article><front><article-meta><article-id pub-id-type="doi">{doi}</article-id>
    <title-group><article-title>Test</article-title></title-group></article-meta></front>
    <body><sec><title>Results</title><p>Before.</p>
    <disp-formula id="m1">{xml}</disp-formula>
    <p>After.</p></sec></body></article>""".encode()
    client = PlosClient(
        FixtureHtmlTransport({url: http_response(url, raw, "application/xml")}), {}
    )
    payload = client.fetch_raw_fulltext(doi, {"doi": doi})
    article = article_from_payload(
        client.to_article_model({"doi": doi}, payload).to_dict()
    )
    assert payload.content.source_inputs.sources.resources["primary"].body == raw
    return payload.content, article


@pytest.mark.parametrize(
    ("source", "corrupted"),
    [
        (r"\text{A B}", r"\text{AB}"),
        (r"\alpha x", r"\alphax"),
        ("x %annotation\n+y", "x %annotation+y"),
        ("  a  + b  ", "a + b"),
    ],
)
def test_tex_internal_spacing_survives_xml_assembly_and_frozen_output(
    source, corrupted
):
    content, article = _plos_formula(f"<tex-math>{source}</tex-math>")
    assert not audit_source(content, article)["checks"]["issues"]
    (section,) = article.sections
    before, block, after = section.segments
    assert isinstance(block, Paragraph)
    (formula,) = block.content
    assert isinstance(formula, MathInline) and formula.latex == source.strip()
    options = RenderOptions(max_tokens="full_text", asset_profile="none")
    envelope = build_fetch_envelope(
        article, modes={"article", "markdown"}, render=options
    )
    expected = "$$\n" + source.strip() + "\n$$"
    assert expected in envelope.markdown
    for value in (source.strip(), corrupted):
        checks = Checks()
        body = envelope.markdown.replace(expected, "$$\n" + value + "\n$$")
        check_export(
            checks,
            request=DeliveryInput(envelope, options),
            payload=body.encode(),
            output_format="markdown",
            target="saved_markdown",
        )
        if value == corrupted:
            assert "artifact_semantics_mismatch" in checks.codes("G5")
        else:
            assert not checks.issues
    section.segments = (
        before,
        replace(block, content=(replace(formula, latex=corrupted),)),
        after,
    )
    issues = audit_source(content, article)["checks"]["issues"]
    assert ("G2", "inline_semantics_lost") in {(i["gate"], i["code"]) for i in issues}


@pytest.mark.parametrize("fallback", [False, True])
def test_rejected_tex_cannot_be_made_valid_by_hiding_the_compiler_response(
    monkeypatch,
    fallback,
):
    from paper_fetch.formula import convert
    from paper_fetch.formula.validation import TexValidation, TexValidationSession

    expression = r"\badcmd{x}"
    monkeypatch.setattr(
        TexValidationSession,
        "_validate",
        lambda self, value, display_mode: (
            TexValidation(False, "unknown command")
            if value == expression
            else TexValidation(True)
        ),
    )
    monkeypatch.setattr(
        convert,
        "convert_mathml_element_to_latex",
        lambda node, *, backend, display_mode: convert.FormulaConversionResult(
            backend, "ok", "x", "", None, 0, display_mode
        ),
    )
    tex = f"<tex-math>{expression}</tex-math>"
    if fallback:
        tex = f"<alternatives>{tex}<math><mi>x</mi></math></alternatives>"
    content, article = _plos_formula(tex)
    (section,) = article.sections
    before, block, after = section.segments
    (formula,) = block.content
    assert formula.degraded and formula.latex == ("x" if fallback else expression)
    result = content.source_inputs.sources.tex_validations[expression, True]
    assert result and all(not response.valid for response in result)

    def codes():
        return {
            issue["code"]
            for issue in audit_source(content, article)["checks"]["issues"]
        }

    assert codes() == {"formula_degraded"}
    section.segments = (
        before,
        replace(block, content=(replace(formula, degraded=False, latex=expression),)),
        after,
    )
    assert "formula_diagnostic_missing" in codes()
    section.segments = before, block, after
    (diagnosis,) = article.quality.semantic_losses.formula_diagnostics
    if fallback:
        assert diagnosis["valid"] and diagnosis["backend"]
        assert content.source_inputs.sources.tex_validations["x", True][0].valid
        styles = diagnosis.pop("style_degradations")
        assert "formula_diagnostic_missing" in codes()
        diagnosis["style_degradations"] = styles
        section.segments = (
            before,
            replace(block, content=(replace(formula, latex="y"),)),
            after,
        )
        assert {"formula_diagnostic_missing", "inline_semantics_lost"} <= codes()
        section.segments = before, block, after
    else:
        assert not diagnosis["valid"] and not diagnosis["backend"]
    assert codes() == {"formula_degraded"}
    article.quality.semantic_losses.formula_diagnostics.clear()
    assert "formula_diagnostic_missing" in codes()


@pytest.mark.parametrize("missing", ["compiler", "diagnosis"])
def test_source_tex_needs_both_compiler_evidence_and_persisted_diagnosis(missing):
    content, article = _plos_formula("<tex-math>x</tex-math>")
    assert not audit_source(content, article)["checks"]["issues"]
    if missing == "compiler":
        content.source_inputs.sources.tex_validations.clear()
    else:
        article.quality.semantic_losses.formula_diagnostics.clear()
    issues = audit_source(content, article)["checks"]["issues"]
    assert ("G4", "formula_diagnostic_missing") in {
        (x["gate"], x["code"]) for x in issues
    }


def test_native_mathml_node_survives_diagnostic_round_trip():
    content, article = _plos_formula('<math id="math-x"><mi>x</mi></math>')
    (entry,) = article.quality.semantic_losses.formula_diagnostics
    assert entry["node_id"] == "math-x" and entry["backend"]
    assert not audit_source(content, article)["checks"]["issues"]
    entry["node_id"] = "math-y"
    assert "formula_diagnostic_missing" in {
        issue["code"] for issue in audit_source(content, article)["checks"]["issues"]
    }


def test_cell_mathml_diagnostics_distinguish_ids_and_share_anonymous_conversion(
    tmp_path,
):
    from paper_fetch.providers.annualreviews import AnnualreviewsClient
    from tests.support.replay import freeze_reading_artifacts
    from tests.support.silverchair import build_html_payload

    client = AnnualreviewsClient(None, {})
    metadata = {"doi": "10.1146/test", "title": "Study"}
    html = f"""<article id="html-body"><div class="articleSection">
      <p>{"We repeated the observations. " * 31}</p>
      <table><thead><tr><th>A</th></tr></thead><tbody><tr><td>
        North <math id="north"><mi>x</mi></math> South
        <script type="math/mml"><math id="south"><mi>x</mi></math></script>
        <script type="math/mml"><math><mi>y</mi></math></script> and
        <script type="math/mml"><math><mi>y</mi></math></script>
        literal x and y
      </td></tr></tbody></table></div></article>"""
    payload = build_html_payload(
        client, html, "https://www.annualreviews.org/abc", metadata
    )
    article = article_from_payload(client.to_article_model(metadata, payload).to_dict())
    diagnoses = article.quality.semantic_losses.formula_diagnostics
    assert [d["final_latex"] for d in diagnoses] == ["x", "x", "y"]
    assert [d["node_id"] for d in diagnoses[:2]] == ["north", "south"]
    assert not audit_source(payload.content, article)["checks"]["issues"]
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "read", "none", root=tmp_path
    )
    assert not checks.issues
    assert files["body.md"].count(b"$x$") == files["body.md"].count(b"$y$") == 2
    assert b"literal x and y" in files["body.md"]

    def require_diagnostic():
        assert ("G4", "formula_diagnostic_missing") in {
            (i["gate"], i["code"])
            for i in audit_source(payload.content, article)["checks"]["issues"]
        }

    south = diagnoses.pop(1)
    require_diagnostic()
    diagnoses.insert(1, {**south, "node_id": "north"})
    require_diagnostic()
    diagnoses[1] = {**south, "backend": "wrong"}
    require_diagnostic()
    diagnoses[1] = south
    payload.content.source_inputs.sources.tex_validations["x", False].pop()
    require_diagnostic()
