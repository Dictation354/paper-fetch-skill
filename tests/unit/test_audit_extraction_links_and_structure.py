"""Minimal mechanisms from the November extraction audit."""

from bs4 import BeautifulSoup

from paper_fetch.extraction.html.object_links import prepare_retained_object_links
from paper_fetch.markdown.images import short_image_alt
from paper_fetch.models.render import render_provider_preview
from paper_fetch.providers._article_markdown_jats import parse_jats_xml
from paper_fetch.providers.acs import AcsClient
from tests.support.html_fragment import render_fragment


def test_explicit_footnote_alias_and_unresolved_script_controls():
    soup = BeautifulSoup(
        '<article><a href="javascript:;" reveal-id="note"><sup>a</sup></a>'
        '<a href="javascript:;"><sub>b</sub></a><span id="fn-note"></span></article>',
        "lxml",
    )
    prepare_retained_object_links(
        soup, "https://example.org/paper", aliases={"note": "fn-note"}
    )
    first, second = soup.select("a")
    assert first["href"] == "https://example.org/paper#fn-note"
    assert not second.get("href")
    assert second.sub.get_text() == "b"


def test_explicit_reference_alias_and_root_relative_links():
    soup = BeautifulSoup(
        '<article><a href="#core-R1">1</a><div id="R1"></div>'
        '<a href="/articles/p#ref">source</a></article>',
        "lxml",
    )
    prepare_retained_object_links(
        soup, "https://example.org/paper", aliases={"core-R1": "R1"}
    )
    assert [a["href"] for a in soup.select("a")] == [
        "https://example.org/paper#R1",
        "https://example.org/articles/p#ref",
    ]


def test_source_figure_language_and_roman_table_number():
    assert short_image_alt("figure", "Figura 3. Full caption") == "Figura 3"
    assert short_image_alt("table", "TABLE II Full caption") == "Table II"
    soup = BeautifulSoup(
        '<section><figure data-paper-fetch-object-kind="table">'
        '<img data-paper-fetch-inline-src="table.png" data-paper-fetch-inline-alt="Table II">'
        '<b class="fig-label">TABLE II</b><figcaption>Full caption</figcaption>'
        "</figure></section>",
        "lxml",
    )
    markdown = render_fragment(soup.section)
    assert "![Table II](table.png)" in markdown
    assert markdown.count("Full caption") == 1


def test_blockquote_retains_nested_paragraph_structure():
    soup = BeautifulSoup(
        "<section><blockquote><p>First <i>quote</i>.</p><p>Second.</p></blockquote></section>",
        "lxml",
    )
    lines = render_fragment(soup.section).splitlines()
    assert "> First *quote*.\n>\n> Second." in "\n".join(lines)


def test_consecutive_pure_code_joins_and_stops_at_prose_list_and_section():
    source = b"""<article><body><sec><title>Code</title>
      <p><monospace>&gt; command(</monospace></p><p><monospace>+   x = 1)</monospace></p>
      <p>Explanation.</p><p><monospace>&gt; next()</monospace></p>
      <list><list-item><p><monospace>  child()</monospace></p></list-item></list>
      <sec><title>Next</title><p><monospace>&gt; final()</monospace></p></sec>
    </sec></body></article>"""
    result = parse_jats_xml(source, source_url="https://example.org/paper")
    markdown = render_provider_preview(result.body_sections)
    assert "```\n> command(\n+   x = 1)\n```" in markdown
    assert "```\n> next()\n```" in markdown
    assert markdown.index("Explanation.") < markdown.index("## Next")


def test_styled_monospace_paragraph_breaks_the_plain_code_run():
    source = b"""<article><body><sec><title>Code</title>
      <p><monospace>plain</monospace></p>
      <p><monospace>a  <bold>B<sub>1</sub></bold>*</monospace></p>
      <p><monospace>end</monospace></p>
    </sec></body></article>"""
    result = parse_jats_xml(source, source_url="https://example.org/paper")
    markdown = render_provider_preview(result.body_sections)
    assert "```\nplain\n```" in markdown
    assert "<code>a  <strong>B<sub>1</sub></strong>&#42;</code>" in markdown
    assert "```\nend\n```" in markdown


def test_acs_segments_share_label_and_lift_spanning_model_once():
    soup = BeautifulSoup(
        """<article><div class="article-body">
      <div class="table-wrap"><div class="table-wrap-title">
      <span class="label">Table 2</span><div class="caption">Source caption</div></div>
      <table><thead><tr><th></th><th colspan="2">y = a + bx</th></tr>
      <tr><th>no.</th><th>a</th><th>b</th></tr></thead>
      <tbody><tr><td>1</td><td>0.5</td><td>0.7</td></tr></tbody></table>
      <table><tr><th>no.</th><th>a</th><th>b</th></tr><tr><td>2</td><td>0.8</td><td>0.9</td></tr></table>
    </div></div></article>""",
        "lxml",
    )
    paper = soup.new_tag("p")
    paper.string = " ".join(
        f"Run {i} measures the catalyst response at a specific concentration."
        for i in range(65)
    )
    soup.select_one(".article-body").append(paper)
    markdown, _ = AcsClient(None, {}).extract_markdown(
        str(soup), "https://pubs.acs.org/article", metadata={"title": "Test"}
    )
    assert markdown.count("Source caption") == 1
    assert (
        BeautifulSoup(markdown, "lxml").select_one('th[colspan="2"]').text
        == "y = a + bx"
    )
    assert markdown.count("**Table 2**") == 1
    assert markdown.count("y = a + bx") == 1
    assert "| no. | a" in markdown
    assert (
        "0.5" in markdown
        and "0.7" in markdown
        and "0.8" in markdown
        and "0.9" in markdown
    )


def test_frontiers_shared_entry_preserves_six_filename_identities():
    from paper_fetch.models.builders import article_from_markdown
    from paper_fetch.providers._frontiers_xml import parse_frontiers_xml

    links = "".join(
        f'<supplementary-material id="SM{i}" xlink:href="Table_{i}.docx"/>'
        for i in range(1, 7)
    )
    xml = f"""<article xmlns:xlink="http://www.w3.org/1999/xlink"><body>
    <sec sec-type="supplementary-material"><title>Supplementary Material</title>
    <p>Author statement. <ext-link xlink:href="https://example.org/data">Source dataset</ext-link></p>
    {links}</sec></body></article>""".encode()
    extraction = parse_frontiers_xml(xml, source_url="https://example.org/p")
    assert extraction is not None
    article = article_from_markdown(
        source="frontiers_xml",
        doi=None,
        metadata={"title": "Paper"},
        body_sections=extraction.body_sections,
        assets=extraction.assets,
    )
    markdown = article.to_ai_markdown(asset_profile="all", max_tokens="full_text")
    assert markdown.count("## Supplementary") == 1
    assert "[Source dataset](https://example.org/data)" in markdown
    for i in range(1, 7):
        assert markdown.count(rf"[Table\_{i}.docx]") == 1


def test_arxiv_frontmatter_resource_icons_keep_links_and_scientific_images():
    from paper_fetch.providers._arxiv_graphics import prepare_arxiv_graphics

    soup = BeautifulSoup(
        '<article><table><tr><td><img class="ltx_img_square" src="badge.png"/></td><td><a href="https://example.org/code">Code</a></td></tr></table><figure><img class="ltx_img_square" src="panel.png"/></figure></article>',
        "lxml",
    )
    prepare_arxiv_graphics(soup.article, "https://arxiv.org/html/v1/")
    assert soup.a["href"] == "https://example.org/code"
    assert [image["src"] for image in soup.select("img")] == [
        "https://arxiv.org/html/v1/panel.png"
    ]
