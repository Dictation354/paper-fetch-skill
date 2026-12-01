"""Original PNAS research-article DOM and final source-backed sections."""

from bs4 import BeautifulSoup

from paper_fetch.models.codec import article_from_payload
from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.support.markdown_presentation import visible_markdown
from tests.support.replay import build_article_from_fixture


def test_pnas_contributor_notes_supplement_and_alert_in_final_output():
    fixture = golden_corpus_fixture_for_doi("10.1073/pnas.2406303121")
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    article = build_article_from_fixture(fixture)
    article = article_from_payload(article.to_dict())
    md = article.to_ai_markdown(
        include_refs="all", max_tokens="full_text", asset_profile="all"
    )
    assert article.metadata.keywords == [
        k.get_text(" ", strip=True)
        for k in source.select("#tab-information [property=keywords] li")
    ]
    notes = source.select_one("#tab-contributors .core-authors-notes [role=paragraph]")
    email = notes.a["href"]
    assert [s.kind for s in article.sections if email in s.text] == ["back_matter"]
    linked = source.select_one(
        f'#tab-contributors .core-authors a[href="#{notes["id"]}"]'
    )
    author = " ".join(
        part.get_text(strip=True)
        for part in linked.find_parent(class_="heading").select(
            "[property=givenName], [property=familyName]"
        )
    )
    assert f"**{author}** {notes.contents[0]}" in md
    assert md.count(email) == 1
    ad = source.select_one("#abstracts .signup-alert-ad .signup-alert-ad__title")
    assert ad.get_text(" ", strip=True) not in visible_markdown(md)
    supplement = source.select_one("#supplementary-materials .core-link a[download]")
    assert supplement["href"] in md and supplement["download"] in md
    assert [s.heading for s in article.sections if s.kind == "abstract"] == [
        n.get_text(" ", strip=True)
        for n in source.select('#abstracts [role="doc-abstract"] > h2')
    ]
