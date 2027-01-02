from types import SimpleNamespace

from bs4 import BeautifulSoup

from paper_fetch.extraction.html.availability_policy import AvailabilityContainerRules
from paper_fetch.quality import _container_cleanup as cleanup


def test_equal_scores_keep_selector_priority_then_document_order(monkeypatch):
    soup = BeautifulSoup(
        "<body><article>A</article><article class='first'>B</article>"
        "<article class='first'>C</article></body>",
        "html.parser",
    )
    rules = AvailabilityContainerRules(candidate_selectors=(".first", "article"))
    monkeypatch.setattr(
        cleanup,
        "availability_rules_for_provider",
        lambda _: SimpleNamespace(container_rules=rules),
    )
    articles = soup.select("article")
    assert cleanup.select_container(soup, None) is articles[1]
    articles[2].append("More body text.")
    assert cleanup.select_container(soup, None) is articles[2]


def test_missing_candidates_fall_back_to_body(monkeypatch):
    monkeypatch.setattr(
        cleanup,
        "availability_rules_for_provider",
        lambda _: SimpleNamespace(container_rules=AvailabilityContainerRules()),
    )
    soup = BeautifulSoup("<body>Text</body>", "html.parser")
    assert cleanup.select_container(soup, None) is soup.body
    assert (
        cleanup.select_container(BeautifulSoup("<p>Text</p>", "html.parser"), None)
        is None
    )


def test_availability_cleanup_preserves_formula_scripts():
    soup = BeautifulSoup(
        '<article><script>controls()</script><script type="math/tex">x=1</script>'
        '<script type="application/mathml+xml"><math><mi>x</mi></math></script>'
        "<p>Results</p></article>",
        "html.parser",
    )
    result = cleanup.clean_container(soup.article, None)
    assert [node.string for node in result.find_all("script")] == [
        "x=1",
        "<math><mi>x</mi></math>",
    ]
    assert result.p.string == "Results"
