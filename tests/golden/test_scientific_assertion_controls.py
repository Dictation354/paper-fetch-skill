"""Real-source coverage plus explicitly classified mutation controls."""

import re
from collections import Counter

import pytest

from tests.golden_corpus import (
    golden_corpus_fixture_for_doi,
    iter_golden_corpus_fixtures,
)
from tests.support.canonical_content import formula_route, source_formulas, source_soup
from tests.support.replay import build_article_from_fixture
from tests.support.scientific_content import assert_mathml_formulas


def test_placeholder_mathml_is_checked_in_every_captured_paper():
    counts = Counter()
    papers = Counter()
    for fixture in iter_golden_corpus_fixtures():
        if (
            fixture.provider not in {"science", "pnas"}
            or fixture.raw_path.suffix == ".pdf"
        ):
            continue
        nodes = [
            n
            for n in source_formulas(fixture, source_soup(fixture))
            if n.get("alttext") == "No alternative text available"
        ]
        if not nodes:
            continue
        assert all(formula_route(n) == "mathml" for n in nodes)
        article = build_article_from_fixture(fixture)
        markdown = article.to_ai_markdown(
            include_refs="all", asset_profile="all", max_tokens="full_text"
        )
        assert assert_mathml_formulas(nodes, markdown) == len(nodes)
        counts[fixture.provider] += len(nodes)
        papers[fixture.provider] += 1
    assert counts == {"pnas": 338, "science": 55}
    assert papers == {"pnas": 7, "science": 6}


@pytest.mark.parametrize("doi", ["10.1126/science.adp0212", "10.1073/pnas.2406303121"])
def test_real_formula_assertions_reject_empty_or_formula_deleted_output(doi):
    fixture = golden_corpus_fixture_for_doi(doi)
    nodes = [
        n
        for n in source_formulas(fixture, source_soup(fixture))
        if n.get("alttext") == "No alternative text available"
    ]
    assert nodes
    article = build_article_from_fixture(fixture)
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    damaged = re.sub(r"\$\$.*?\$\$|\$[^$\n]+\$", "", markdown, flags=re.S)
    for text in ["", damaged]:
        with pytest.raises(AssertionError):
            assert_mathml_formulas(nodes, text)


def test_real_figure_bindings_reject_swapped_assets():
    from tests.support.object_content import assert_figure_bindings

    fixture = golden_corpus_fixture_for_doi("10.5194/acp-24-1-2024")
    soup = source_soup(fixture)
    article = build_article_from_fixture(fixture)
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert assert_figure_bindings(fixture, soup, article, markdown) >= 2
    images = list(re.finditer(r"!\[[^\]]*\]\(([^\s)]+)\)", markdown))
    first = images[0][1]
    second = next(m[1] for m in images if m[1] != first)
    damaged = (
        markdown.replace(first, "SWAPPEDFIGURETOKEN")
        .replace(second, first)
        .replace("SWAPPEDFIGURETOKEN", second)
    )
    with pytest.raises(AssertionError):
        assert_figure_bindings(fixture, soup, article, damaged)


def test_real_table_checks_reject_row_loss_and_whole_table_relocation():
    from tests.support.canonical_content import source_prose_blocks, source_tables
    from tests.support.object_content import assert_source_tables, rendered_tables

    fixture = golden_corpus_fixture_for_doi("10.5194/bg-21-1-2024")
    soup = source_soup(fixture)
    article = build_article_from_fixture(fixture)
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    tables = source_tables(fixture, soup)
    prose = [r for _, runs in source_prose_blocks(fixture, soup) for r in runs]
    assert_source_tables(tables, markdown, prose_runs=prose, provider=fixture.provider)
    group = rendered_tables(markdown)[0]
    without = markdown[: group.start] + markdown[group.end :]
    rows = markdown[group.start : group.end].splitlines()
    assert len(rows) >= 3
    changed, changes = re.subn(
        r"(?<=\d)\.\d+", ".98765", markdown[group.start : group.end], count=1
    )
    assert changes == 1
    wrong_value = markdown[: group.start] + changed + markdown[group.end :]
    del rows[2]
    row_loss = markdown[: group.start] + "\n".join(rows) + markdown[group.end :]
    for damaged in [
        wrong_value,
        row_loss,
        without,
        without + "\n\n" + markdown[group.start : group.end],
    ]:
        with pytest.raises(AssertionError):
            assert_source_tables(
                tables, damaged, prose_runs=prose, provider=fixture.provider
            )


def test_oxford_argmax_requires_theta_beneath_the_operator():
    fixture = golden_corpus_fixture_for_doi("10.1093/bioinformatics/btaa153")
    node = next(
        n
        for n in source_formulas(fixture, source_soup(fixture))
        if any(
            [c.get_text(strip=True) for c in u.find_all(recursive=False)]
            == ["argmax", "Θ"]
            for u in n.select("munder")
        )
    )
    markdown = build_article_from_fixture(fixture).to_ai_markdown(
        max_tokens="full_text"
    )
    (expression,) = [
        s
        for s in re.findall(r"\$\$(.*?)\$\$", markdown, re.S)
        if r"\underset{\Theta}" in s
    ]
    assert assert_mathml_formulas([node], "$$\n" + expression.strip() + "\n$$") == 1
    for changed in (
        expression.replace(r"\underset{\Theta}", r"\underset{\Phi}"),
        expression.replace(r"\underset", r"\overset"),
    ):
        with pytest.raises(AssertionError):
            assert_mathml_formulas([node], "$$\n" + changed.strip() + "\n$$")


@pytest.mark.parametrize(
    "suffix,symbol,command",
    [
        ("sciadv.abf8021", "∫", r"\int"),
        ("sciadv.adl6155", "∑", r"\sum"),
    ],
)
def test_deleting_source_operator_fails_formula_check(suffix, symbol, command):
    fixture = golden_corpus_fixture_for_doi("10.1126/" + suffix)
    nodes = [
        n
        for n in source_formulas(fixture, source_soup(fixture))
        if formula_route(n) == "mathml"
        and any(m.get_text(strip=True) == symbol for m in n.select("mo"))
    ]
    assert len(nodes) == 1
    markdown = build_article_from_fixture(fixture).to_ai_markdown(
        max_tokens="full_text"
    )
    assert assert_mathml_formulas(nodes, markdown) == 1
    damaged, count = re.subn(re.escape(command) + r"(?![A-Za-z])", "", markdown)
    assert count
    with pytest.raises(AssertionError):
        assert_mathml_formulas(nodes, damaged)
