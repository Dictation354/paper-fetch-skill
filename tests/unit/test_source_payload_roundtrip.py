from paper_fetch.models.codec import envelope_from_payload
from paper_fetch.runtime import RuntimeContext
from tests.support.fetch_fixtures import sample_envelope

DOI = "10.1000/example"


def test_serialized_source_sections_retain_languages_order_and_parent_continuation(
    tmp_path,
):
    from paper_fetch.models.schema import RenderOptions
    from paper_fetch.provider_catalog import acquisition_for_provider_route
    from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
    from paper_fetch.providers.wiley import WileyClient
    from paper_fetch.tracing import fulltext_event, trace_event
    from paper_fetch.workflow.rendering import build_fetch_envelope

    doi = "10.1111/source-cache"
    url = "https://onlinelibrary.wiley.com/doi/full/" + doi
    prose = (
        "The study compared the measurements in the two groups under controlled conditions. "
        * 8
    )
    html = f"""<article><h1>Measurements</h1>
    <section class="article-section__abstract" lang="en"><h2>Summary</h2><p>Same.</p></section>
    <section class="article-section__abstract" lang="de"><h2>Summary</h2><p>Same.</p></section>
    <section class="article-section__full" id="study"><h2 id="metrics">Metrics</h2><p>{prose}</p>
    <section><h3 id="detail">Permissions</h3><p>Download.</p></section><p>Download.</p></section></article>"""
    client = WileyClient(None, {})
    with RuntimeContext(env={}, download_dir=tmp_path) as context:
        article = client.to_article_model(
            {"title": "Measurements", "doi": doi},
            RawFulltextPayload(
                provider="wiley",
                content=ProviderContent(
                    route_kind="html",
                    route_name="browser_html",
                    source_url=url,
                    content_type="text/html",
                    body=html.encode(),
                ),
                trace=[
                    trace_event("resolve", "doi_selected", "ok"),
                    fulltext_event("wiley", "ok", route="html"),
                ],
            ),
            context=context,
        )
        markdown = article.to_ai_markdown(max_tokens="full_text")
        article.acquisition = acquisition_for_provider_route("wiley", "browser_html")
        envelope = build_fetch_envelope(
            article,
            modes={"markdown", "article"},
            render=RenderOptions(max_tokens="full_text"),
        )
    restored = envelope_from_payload(envelope.to_dict())
    assert restored.article.sections == article.sections
    assert [(s.heading, s.language) for s in restored.article.sections[:2]] == [
        ("Summary", "en"),
        ("Summary", "de"),
    ]
    assert [s.source_selector for s in restored.article.sections[-3:]] == [
        "#metrics",
        "#detail",
        "#metrics",
    ]
    assert (
        restored.article.to_ai_markdown(max_tokens="full_text")
        == restored.markdown
        == markdown
    )
    assert markdown.count("Same.") == markdown.count("Download.") == 2
    assert (
        markdown.index("## Metrics")
        < markdown.index("### Permissions")
        < markdown.index("Download.")
    )


def test_structured_doi_retains_terminal_punctuation():
    from paper_fetch.models.builders import build_references

    envelope = sample_envelope(modes={"article"}, doi=DOI)
    envelope.article.references = build_references(
        [
            {"raw": "First citation.", "doi": "10.1000/A(12)"},
            {"raw": "Second citation.", "doi": "10.1000/B)"},
        ]
    )
    restored = envelope_from_payload(envelope.to_dict())
    assert [r.doi for r in restored.article.references] == [
        "10.1000/a(12)",
        "10.1000/b)",
    ]
    markdown = restored.article.to_ai_markdown(
        include_refs="all", max_tokens="full_text"
    )
    assert "https://doi.org/10.1000/a(12)" in markdown
    assert "https://doi.org/10.1000/b%29" in markdown


def test_resolver_url_strips_only_publisher_path_padding():
    from paper_fetch.publisher_identity import doi_resolver_target

    root = "https://doi.org/10.1029/2023JD038966"
    assert doi_resolver_target(root + "%20") == root
    assert doi_resolver_target(root + "%20?x=%20") == root + "?x=%20"
    original = "https://example.com/entry%20"
    assert doi_resolver_target(original) == original


def test_serialized_bibliography_introduction_stays_with_its_first_citation():
    from paper_fetch.models.builders import build_references

    envelope = sample_envelope(modes={"article"}, doi=DOI)
    intro = "Work on [permissions](https://example.test/reviews):"
    entries = [
        {"raw": "1. Earlier citation."},
        {"raw": "2. Group member.", "group_intro": intro},
    ]
    envelope.article.references = build_references(entries)
    restored = envelope_from_payload(envelope.to_dict())
    assert restored.article.references == envelope.article.references
    wire_refs = restored.article.to_dict()["references"]
    assert "group_intro" not in wire_refs[0]
    assert wire_refs[1]["group_intro"] == intro
    render = restored.article.to_ai_markdown
    for budget in ("full_text", 4000):
        markdown = render(include_refs="all", max_tokens=budget)
        assert f"1. Earlier citation.\n\n{intro}\n\n2. Group member." in markdown
    assert intro not in render(include_refs="top1")
    assert intro not in render(include_refs="none")
