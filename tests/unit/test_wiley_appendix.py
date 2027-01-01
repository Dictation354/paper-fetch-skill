"""Source scopes and their visible order in Wiley HTML."""

from paper_fetch.models.codec import article_from_payload
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.wiley import WileyClient


def article_from_source(html):
    url = "https://onlinelibrary.wiley.com/doi/10.1111/example"
    metadata = {"doi": "10.1111/example"}
    client = WileyClient(None, {})
    markdown, extraction = client.extract_markdown(html, url, metadata=metadata)
    payload = RawFulltextPayload(
        provider="wiley",
        content=ProviderContent(
            route_kind="html",
            source_url=url,
            content_type="text/html",
            body=html.encode(),
            markdown_text=markdown,
            body_sections=extraction.pop("body_sections"),
            diagnostics={"extraction": extraction},
        ),
    )
    article = client.to_article_model(metadata, payload)
    return article_from_payload(article.to_dict())


def test_full_section_mixed_content_retains_boundaries_links_and_duplicates():
    repeated = "Metrics and permissions appear in the study questionnaire."
    html = f"""<article><h1>Questionnaire</h1>
        <div><p>Before the full section.</p></div>
        <section class="article-section__full">
          <section id="survey"><h2>Permissions</h2>
          <p class="metrics-download">{repeated}</p>
          <div><section id="nested"><h3>Permissions</h3>
          <blockquote>Statements about references and open access are part of this study.</blockquote>
          </section></div><div><p>{repeated}</p></div>
          <p>Measurements continued after the nested subsection. Participants answered each question independently before the study coordinator recorded their responses.</p></section>
          <section class="article-section__supporting"><h2>File</h2>
          <a href="/study.zip">study.zip</a></section><p>After the file.</p>
          <div class="article-section__sub-content" id="paper-app-0001" hidden>
          <h2>Appendix 1</h2><section class="article-section__content">
          <p>Supplementary measurements in the appendix.</p></section></div>
          <section class="article-section__references"><h2>References</h2>
          <ul><li data-bib-id="r1"><span class="bullet">1</span>
          <a href="/citation">Metrics and download</a>
          <div class="extra-links"><a href="/search">Search references</a></div>
          </li></ul><p>Reference selection note.</p></section>
        </section><p>After the full section.</p></article>"""
    article = article_from_source(html)
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert article.quality.has_fulltext
    assert [s.heading for s in article.sections if s.heading == "Permissions"] == [
        "Permissions",
        "Permissions",
    ]
    assert markdown.count(repeated) == 2
    assert (
        markdown.index("Before the full section")
        < markdown.index(repeated)
        < markdown.index("Statements about references")
        < markdown.rindex(repeated)
    )
    assert (
        markdown.index("After the file")
        < markdown.index("Appendix 1")
        < markdown.index("Reference selection note")
        < markdown.index("After the full section")
    )
    assert "Search references" not in markdown
    assert len(article.references) == 1
    assert (
        "[Metrics and download](https://onlinelibrary.wiley.com/citation)"
        in article.references[0].raw
    )
    assert [
        (s.kind, s.source_selector) for s in article.sections if repeated in s.text
    ] == [("body", "#survey > h2:nth-of-type(1)")] * 2
    assert (
        next(s for s in article.sections if "After the file" in s.text).kind == "body"
    )
    assert (
        next(s for s in article.sections if "Supplementary measurements" in s.text).kind
        == "back_matter"
    )
