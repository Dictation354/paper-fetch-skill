"""Independent LaTeXML style checks with omissions injected into model facts."""

from bs4 import BeautifulSoup

from paper_fetch.models.segments import Link, SourceRef, Styled, Text
from tests.support.verification.fidelity import Checks
from tests.support.verification.inline_fidelity import (
    check_content,
    markdown_events,
    model_events,
    rendered_events,
    source_events,
)


def test_typewriter_loss_is_visible_even_when_text_and_links_are_unchanged():
    page = BeautifulSoup(
        """<article class="ltx_document"><p>Use <span class="ltx_text ltx_font_typewriter">DecoderModel</span>
        and <a href="https://example.org/model"><span class="ltx_text ltx_font_typewriter">Model Name</span></a>.</p></article>""",
        "lxml",
    )
    ref = SourceRef("primary", "/article[1]/p[1]", "paragraph")
    first = Styled(ref, "code", (Text(ref, "DecoderModel"),))
    second = Styled(ref, "code", (Text(ref, "Model Name"),))

    def compare(plain, linked):
        checks = Checks()
        content = (
            Text(ref, "Use "),
            plain,
            Text(ref, " and "),
            Link(ref, "https://example.org/model", (linked,)),
            Text(ref, "."),
        )
        check_content(
            checks, ref.node_path, "body", source_events(page.p), model_events(content)
        )
        return checks

    assert not compare(first, second).issues
    assert "inline_semantics_lost" in compare(first.children[0], second).codes("G2")
    assert "inline_semantics_lost" in compare(first, second.children[0]).codes("G2")


def test_inline_html_code_link_checks_the_actual_destination_and_label():
    ref = SourceRef("primary", "/p[1]/span[1]", "text")
    link = Link(ref, "https://example.org/model?v=1&size=7", (Text(ref, "Think"),))
    code = Styled(ref, "code", (Text(ref, "Model|"), link))
    value = '<code>Model&#124;<a href="https://example.org/model?v=1&amp;size=7">Think</a></code>'

    def compare(body):
        checks = Checks()
        check_content(
            checks,
            ref.node_path,
            "body.md",
            rendered_events((code,)),
            markdown_events(body),
            rendered=True,
        )
        return checks

    assert not compare(value).issues
    wrong_link = compare(value.replace("size=7", "size=8"))
    assert "reference_target_mismatch" in wrong_link.codes("G4")
    wrong_text = compare(value.replace("Think", "Code"))
    assert "artifact_semantics_mismatch" in wrong_text.codes("G5")


def test_serif_reset_ends_typewriter_but_preserves_bold_and_next_code_run():
    page = BeautifulSoup(
        """<article class="ltx_document"><p><span class="ltx_text ltx_font_typewriter ltx_font_bold">L1<span class="ltx_text ltx_font_serif">-Max</span>V2</span></p></article>""",
        "lxml",
    )
    assert list(source_events(page.p)) == [
        ("strong", ""),
        ("code", ""),
        ("text", "L1"),
        ("/code", ""),
        ("text", "-Max"),
        ("code", ""),
        ("text", "V2"),
        ("/code", ""),
        ("/strong", ""),
    ]


def test_typewriter_runs_stop_at_mathml_and_resume_after_it():
    page = BeautifulSoup(
        """<article class="ltx_document"><p><span class="ltx_text ltx_font_typewriter">CP<math><mi>μ</mi></math>MoE</span></p></article>""",
        "lxml",
    )
    assert list(source_events(page.p)) == [
        ("code", ""),
        ("text", "CP"),
        ("/code", ""),
        ("math", page.math),
        ("code", ""),
        ("text", "MoE"),
        ("/code", ""),
    ]


def test_typewriter_cell_keeps_explicit_break_separate_from_layout_whitespace():
    page = BeautifulSoup(
        """<article class="ltx_document"><table><tr><td><span class="ltx_text ltx_font_typewriter">Question
<br class="ltx_break">Answer</span></td></tr></table></article>""",
        "lxml",
    )
    ref = SourceRef("primary", "/td[1]/span[1]", "text")
    line = SourceRef("primary", "/td[1]/span[1]/br[1]", "br")
    for break_ref in (line, ref):
        cell = Styled(
            ref,
            "code",
            (Text(ref, "Question "), Text(break_ref, "\n"), Text(ref, "Answer")),
        )
        checks = Checks()
        check_content(
            checks,
            ref.node_path,
            "cell",
            source_events(page.td),
            model_events((cell,)),
            cell=True,
        )
        if break_ref == line:
            assert not checks.issues
        else:
            assert "cell_boundary_lost" in checks.codes("G4")


def test_url_and_listing_fonts_are_not_individual_inline_code_runs():
    page = BeautifulSoup(
        """<article class="ltx_document"><p><a class="ltx_ref ltx_url ltx_font_typewriter" href="/target">url</a></p>
        <div class="ltx_listing ltx_lstlisting"><div class="ltx_listingline"><span class="ltx_text ltx_font_typewriter">x</span></div></div>
        <svg><foreignObject><span class="ltx_text ltx_font_typewriter">y</span></foreignObject></svg></article>""",
        "lxml",
    )
    assert list(source_events(page.p)) == [
        ("a", "/target"),
        ("text", "url"),
        ("/a", ""),
    ]
    assert list(source_events(page.div)) == [("text", "x")]
    assert list(source_events(page.svg)) == [("text", "y")]


def test_nested_typewriter_text_preserves_a_terminal_printed_break():
    page = BeautifulSoup(
        '<article class="ltx_document"><p><span class="ltx_text ltx_font_typewriter">'
        '<span class="ltx_text">Alpha\n<br></span></span></p></article>',
        "lxml",
    )
    ref = SourceRef("primary", "/p[1]/span[1]", "span")
    line = SourceRef("primary", "/p[1]/span[1]/span[1]/br[1]", "br")
    code = Styled(ref, "code", (Text(ref, "Alpha "), Text(line, "\n")))
    checks = Checks()
    check_content(
        checks, "source", "model", source_events(page.p), model_events((code,))
    )
    assert not checks.issues
    for output in ("<code>Alpha <br></code>", "<code>Alpha </code>"):
        checks = Checks()
        check_content(
            checks,
            "model",
            "body.md",
            rendered_events((code,)),
            markdown_events(output),
            rendered=True,
        )
        assert bool(checks.issues) == ("<br>" not in output)
