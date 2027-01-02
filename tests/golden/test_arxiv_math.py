"""Recompile exact LaTeXML math elements with their original alttext."""

import pytest
from bs4 import BeautifulSoup

from paper_fetch.models.segments import MathInline, walk_content
from tests.paths import FIXTURE_DIR
from tests.support.arxiv_graphic_replay import arxiv_html_payload, graphic_article
from tests.support.replay import freeze_reading_artifacts

# Each pair ties visible source characters to the corresponding converted TeX.
SAMPLES = {
    "2401.10165v4": [
        (
            "Tr𝔤\u2061(",
            (
                r"\mathrm{Tr}",
                r"\mathfrak{g}",
                "\u2061",
                r'[minsize="1.200em" maxsize="1.200em"]{(}',
                r'[minsize="1.200em" maxsize="1.200em"]{)}',
            ),
        )
    ],
    "2401.10241v1": [
        (
            "∇𝒙",
            (
                r"\mmlToken{mo}{∇}",
                r"\boldsymbol{x}",
                r"\mmlToken{mo}{⊤}",
                r'[mathvariant="normal"]{ℓ}',
            ),
        )
    ],
    "2402.12550v4": [
        (
            "‖𝐝",
            (
                r'[stretchy="false"]{‖}',
                r"\mathbf{d}",
                r"\mathbb{1}",
                r'[stretchy="false"]{‖}',
            ),
        )
    ],
    "2405.04434v5": [("𝟙", (r"\phantom{}", r"\mathbb{1}"))],
    "2407.21783v3": [("5\xa0,", (r"\text{~},",)), ("↑", (r"\boldsymbol{\uparrow}",))],
    "2408.15664v1": [("𝒊=𝟏", (r"\boldsymbol{i}", r"\boldsymbol{=}", r"\mathbf{1}"))],
    "2410.12881v2": [
        ("𝒮′∪ℛ", (r"\mathcal{S}", r"^{\mmlToken{mo}{′}}", r"\cup", r"\mathcal{R}"))
    ],
    "2410.23771v5": [
        (
            "|𝒙<i",
            (
                r"\mmlToken{mo}{\U007C}",
                r"\boldsymbol{x}",
                r"\phantom{} < i",
                r'[stretchy="false"]{[}',
                r'[stretchy="false"]{]}',
            ),
        ),
        ("𝒙′", (r"\boldsymbol{x}", r'^{\mmlToken{mo}[mathvariant="bold"]{′}}')),
    ],
    "2502.10341v3": [
        (
            "𝒒~←𝒑",
            (
                r"\tilde{",
                r'[mathvariant="bold-italic" mathsize="0.900em"]{q}',
                r'[mathsize="0.900em" stretchy="false"]{←}',
                r'[mathvariant="bold-italic" mathsize="0.900em"]{p}',
            ),
        ),
        (
            "π(j)←",
            (
                r'[mathsize="0.900em"]{π}',
                r'[minsize="0.900em" maxsize="0.900em"]{(}',
                r'[mathsize="0.900em"]{j}',
                r'[minsize="0.900em" maxsize="0.900em"]{)}',
                r'[mathsize="0.900em" stretchy="false"]{←}',
                r'[mathsize="0.900em"]{500}',
            ),
        ),
        ("𝒘~", (r'\overset{\mmlToken{mo}[mathsize="1.110em"]{~}', r"\boldsymbol{w}")),
    ],
    "2504.06792v3": [
        (
            "∀𝒉",
            (
                r"\U007B",
                r"\boldsymbol{h}",
                r"\U007D",
                r"\mmlToken{mo}{∀}",
                r"\mathbb{R}",
            ),
        ),
        ("∥𝒆", (r'[fence="true"]{∥}', r"\boldsymbol{e}", r'[fence="true"]{∥}')),
    ],
    "2504.13161v2": [
        (
            "minα∈A\u2061ℓ",
            (
                r"\mmlToken{mi}{min}",
                "\u2061",
                r'[mathvariant="normal"]{ℓ}',
                r"\mmlToken{mi}{min}",
                "\u2061",
                r'[mathvariant="normal"]{ℓ}',
            ),
        ),
        ("minα∈A\u2061f", (r"\mmlToken{mi}{min}", "\u2061f", r"\mmlToken{mo}{\U007C}")),
    ],
    "2512.13961v2": [
        (
            "MC\xa0Non-STEM",
            (
                r'[mathvariant="bold" mathsize="0.900em"]{MC}',
                r'[mathvariant="bold" mathsize="0.900em"]{\U00A0Non-STEM}',
            ),
        )
    ],
}


@pytest.mark.parametrize("version", list(SAMPLES))
def test_mathml_evidence_survives_model_and_delivery(version, tmp_path):
    folder = FIXTURE_DIR / "golden_criteria/_scenarios/revision58/math"
    excerpt = (folder / (version + ".html")).read_text()
    nodes = BeautifulSoup(excerpt, "lxml").select("math")
    document = (
        f'<article class="ltx_document"><section><p>{excerpt}</p></section></article>'
    )
    client, content, payload = arxiv_html_payload(
        version, "https://arxiv.org/html/" + version, document.encode()
    )
    article, _ = graphic_article(client, content, payload)
    saved, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "none", root=tmp_path
    )
    assert not checks.issues and not checks.publication.issues
    body = saved["body.md"].decode()
    terms = [
        item
        for item in walk_content(article.sections[0].segments)
        if isinstance(item, MathInline)
    ]
    entries = article.quality.semantic_losses.formula_diagnostics
    for node, term, entry, (glyphs, expected) in zip(
        nodes, terms, entries, SAMPLES[version], strict=True
    ):
        assert glyphs in node.semantics.find().get_text()
        assert node["id"] == entry["node_id"] and node["alttext"] == entry["source_tex"]
        assert entry["validation_errors"] and entry["backend"] and entry["valid"]
        assert not entry["style_degradations"] and not term.degraded
        assert entry["equivalence"]["status"] == "equivalent"
        assert len(entry["equivalence"]["structure_sha256"]) == 64
        assert term.latex == entry["final_latex"] and body.count(term.latex) == 1
        body = body.partition(term.latex)[2]
        tail = term.latex
        for token in expected:
            assert token in tail
            tail = tail.partition(token)[2]
