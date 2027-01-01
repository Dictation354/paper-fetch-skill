"""The article's methods hierarchy survives the public model and its projections."""

from bs4 import BeautifulSoup

from paper_fetch.models.codec import article_from_payload
from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.support.replay import replay_with_content
from tests.support.verification.source_audit import audit_source


def test_original_methods_summary_and_online_methods_remain_separate():
    fixture = golden_corpus_fixture_for_doi("10.1038/nature12915", historical=True)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    headings = source.select("article h2#Sec2, article h2#Sec3")
    names = [h.get_text(strip=True) for h in headings]
    assert names == ["Methods Summary", "Online Methods"]
    child = headings[1].find_next("h3")
    assert child is not None and child.find("sub").get_text() == "2"
    content, article = replay_with_content(fixture, asset_profile="none")
    restored = article_from_payload(article.to_dict())
    assert not audit_source(content, restored)["checks"]["issues"]
    for model in (article, restored):
        methods = [s for s in model.sections if s.heading in (*names, "Methods")]
        assert [section.heading for section in methods] == names
        assert methods[0].text and not methods[1].text
        markdown = model.to_ai_markdown(max_tokens="full_text", asset_profile="none")
        assert markdown.count("## Methods Summary\n") == 1
        assert markdown.count("## Online Methods\n") == 1
        assert "\n## Methods\n" not in markdown
        assert (
            markdown.index("## Methods Summary\n")
            < markdown.index("## Online Methods\n")
            < markdown.index("### Atmospheric CO<sub>2</sub> concentration")
        )
