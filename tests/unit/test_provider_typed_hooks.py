from __future__ import annotations

from dataclasses import replace

from bs4 import BeautifulSoup

from paper_fetch.extraction.html.provider_rules import (
    provider_html_rules,
)


def test_provider_specific_hooks_have_neutral_defaults() -> None:
    from paper_fetch.extraction.html.provider_rules import DomHooks

    assert DomHooks().before_inline_formula_normalization is None
    assert DomHooks().render_table is None
    for provider in ("pnas", "ams", "aip", "wiley"):
        rules = provider_html_rules(provider)
        assert rules.dom_hooks.before_inline_formula_normalization is None
        assert rules.dom_hooks.render_table is None
    from paper_fetch.providers import _acs_html
    from paper_fetch.providers._atypon_browser_workflow_profiles import (
        publisher_profile,
    )

    assert (
        publisher_profile("acs").extract_source_markdown
        is _acs_html.extract_source_markdown
    )
    assert provider_html_rules("acs").dom_hooks.render_table is None
    assert provider_html_rules("science").dom_hooks.render_table is not None
    assert (
        provider_html_rules("iop").dom_hooks.before_inline_formula_normalization
        is not None
    )


def test_inline_and_table_hooks_run_at_existing_normalization_stages(
    monkeypatch,
) -> None:
    from paper_fetch.providers.atypon_browser_workflow import normalization

    profile = normalization._publisher_profile("pnas")
    events = []
    soup = BeautifulSoup(
        '<article><div class="display-eqn"><script type="math/tex">y=1</script></div>'
        '<table><tr><th>Value</th></tr><tr><td><math alttext="x"><mi>x</mi></math></td></tr></table></article>',
        "html.parser",
    )

    def before_inline(container):
        assert container.select_one(".display-eqn") is None
        assert "$$" in container.get_text()
        assert container.find("math") is not None
        events.append("before_inline")

    def render_table(node, *, label, caption):
        assert node.find("math") is None
        assert "$x$" in node.get_text()
        assert label == "Table"
        assert caption == ""
        events.append("table")
        return "Custom table"

    profile = replace(
        profile,
        dom_hooks=replace(
            profile.dom_hooks,
            before_inline_formula_normalization=before_inline,
            render_table=render_table,
        ),
    )
    monkeypatch.setattr(normalization, "_publisher_profile", lambda _: profile)
    entries = normalization._normalize_special_blocks(soup.article, "pnas")
    assert events == ["before_inline", "table"]
    assert soup.article.find("table") is None
    assert entries[0]["markdown"] == "Custom table"


def test_table_hook_none_uses_shared_rendering(monkeypatch) -> None:
    from paper_fetch.providers.atypon_browser_workflow import normalization

    profile = normalization._publisher_profile("pnas")
    calls = []

    def decline(node, *, label, caption):
        calls.append(label)
        return None

    def source():
        return BeautifulSoup(
            "<article><table><tr><th>Parameter</th></tr><tr><td>42</td></tr></table></article>",
            "html.parser",
        ).article

    expected = normalization._normalize_table_blocks(source(), "pnas")
    profile = replace(
        profile, dom_hooks=replace(profile.dom_hooks, render_table=decline)
    )
    monkeypatch.setattr(normalization, "_publisher_profile", lambda _: profile)
    assert normalization._normalize_table_blocks(source(), "pnas") == expected
    assert calls == ["Table"]


def test_iop_inline_hook_keeps_tex_precedence_and_formula_order() -> None:
    from paper_fetch.providers.atypon_browser_workflow.normalization import (
        _normalize_special_blocks,
    )

    soup = BeautifulSoup(
        '<article><p>First <span class="inline-eqn"><script type="math/tex">a+b</script>'
        '<math alttext="wrong"><mi>z</mi></math><img src="formula.gif"/></span> then '
        '<span class="inline-eqn"><script type="math/tex">c+d</script></span>.</p>'
        '<div class="display-eqn"><script type="math/tex">e=f</script></div></article>',
        "html.parser",
    )
    _normalize_special_blocks(soup.article, "iop")
    text = soup.get_text()
    assert "$a+b$" in text and "$c+d$" in text
    assert text.index("$a+b$") < text.index("$c+d$") < text.index("e=f")
    assert "wrong" not in text
    assert soup.find(["math", "script", "img"]) is None


def test_post_content_policy_injects_provider_tokens_once() -> None:
    from paper_fetch.providers.atypon_browser_workflow.profile import (
        POST_CONTENT_BREAK_TOKENS,
        _cleanup_policy_for_publisher,
        _post_content_cleanup_policy,
    )

    for publisher in ("science", "ams", "acs", "iop", "aip"):
        policy = _post_content_cleanup_policy(publisher)
        assert policy.post_content_cutoff_tokens == (
            *_cleanup_policy_for_publisher(publisher).post_content_cutoff_tokens,
            *POST_CONTENT_BREAK_TOKENS,
        )
        for token in provider_html_rules(publisher).cleanup.post_content_break_tokens:
            assert policy.post_content_cutoff_tokens.count(token) == 1


def test_iop_formula_registration_only_extends_shared_defaults() -> None:
    from paper_fetch.extraction.html.formula_rules import (
        GENERIC_DISPLAY_FORMULA_SELECTORS,
        GENERIC_FORMULA_CONTAINER_TOKENS,
        display_formula_nodes,
        display_formula_selectors_for_profile,
        formula_container_tokens_for_profile,
    )

    assert formula_container_tokens_for_profile("iop") == (
        *GENERIC_FORMULA_CONTAINER_TOKENS,
        "tex",
    )
    assert (
        display_formula_selectors_for_profile("iop")
        == GENERIC_DISPLAY_FORMULA_SELECTORS
    )
    soup = BeautifulSoup(
        '<article><div class="display-eqn" id="a"></div>'
        '<div class="disp-formula" id="b"></div><div class="display-eqn" id="c"></div></article>',
        "html.parser",
    )
    assert [n["id"] for n in display_formula_nodes(soup, noise_profile="iop")] == [
        "a",
        "c",
        "b",
    ]
