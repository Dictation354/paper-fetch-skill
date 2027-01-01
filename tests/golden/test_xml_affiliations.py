"""Resolve XML affiliations against the archive's contributor links."""

import pytest
from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from paper_fetch.models.codec import article_from_payload
from tests.golden_corpus import iter_golden_corpus_fixtures
from tests.support.canonical_content import source_soup
from tests.support.replay import build_article_from_fixture


def _visible(text):
    return " ".join(BeautifulSoup(text, "lxml").get_text().split())


@pytest.mark.parametrize(
    "fixture",
    [
        f
        for f in iter_golden_corpus_fixtures()
        if f.provider in {"copernicus", "frontiers", "plos", "elsevier"}
        and f.raw_path.suffix == ".xml"
    ],
    ids=lambda fixture: fixture.doi,
)
def test_affiliations_keep_addresses_and_only_source_linked_names(fixture):
    source = source_soup(fixture)
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    markdown = article.to_ai_markdown(
        include_refs="none", asset_profile="none", max_tokens="full_text"
    )
    parser = MarkdownIt("commonmark", {"html": True})
    paragraphs = [
        _visible(str(p))
        for p in BeautifulSoup(parser.render(markdown), "lxml").find_all("p")
    ]

    expected = []
    if fixture.provider == "elsevier":
        for aff in source.select("article > head author-group > affiliation"):
            names = []
            for author in aff.parent.find_all("author", recursive=False):
                if any(
                    aff["id"] in ref.get("refid", "").split()
                    for ref in author.find_all("cross-ref")
                ):
                    names.append(
                        " ".join(
                            author.find(tag).get_text(strip=True)
                            for tag in ("given-name", "surname")
                        )
                    )
            address = aff.find("textfn").get_text(strip=True)
            label = aff.find("label")
            expected.append(
                " ".join(
                    filter(
                        None,
                        [
                            ", ".join(names),
                            label.get_text(strip=True) if label else "",
                            address,
                        ],
                    )
                )
            )
        sections = [
            s for s in article.sections if "/affiliation[" in str(s.source_selector)
        ]
    else:
        for aff in source.select("article-meta > aff, contrib-group > aff"):
            names = []
            for author in source.select("article-meta contrib"):
                ids = author.get("rid", "").split()
                for ref in author.select('xref[ref-type="aff"]'):
                    ids.extend(ref["rid"].split())
                if aff["id"] in ids:
                    names.append(
                        " ".join(
                            author.find(tag).get_text(strip=True)
                            for tag in ("given-names", "surname")
                        )
                    )
            address = aff.get_text(" ", strip=True).replace(" ,", ",")
            expected.append((", ".join(names) + ": " if names else "") + address)
        sections = [s for s in article.sections if "/aff[" in str(s.source_selector)]

    expected = [" ".join(value.split()) for value in expected]
    assert sections and all(s.kind == "front_matter" for s in sections)
    assert [_visible(parser.renderInline(s.text)) for s in sections] == expected
    assert [p for p in paragraphs if p in expected] == expected


@pytest.mark.parametrize(
    "fixture",
    [
        f
        for f in iter_golden_corpus_fixtures()
        if f.provider in {"plos", "copernicus", "frontiers", "elsevier"}
        and f.raw_path.suffix == ".xml"
    ],
    ids=lambda fixture: fixture.doi,
)
def test_author_identifiers_joint_contributions_and_alternate_titles(fixture):
    source = source_soup(fixture)
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    final = article.to_ai_markdown(
        asset_profile="none", include_refs="none", max_tokens="full_text"
    )
    parser = MarkdownIt("commonmark", {"html": True})
    doc = BeautifulSoup(parser.render(final), "lxml")

    def author_name(node):
        fields = node.find_all(["given-name", "given-names", "surname", "suffix"])
        return " ".join(
            n.get_text(strip=True)
            for tag in ("given-name", "given-names", "surname", "suffix")
            for n in fields
            if n.name == tag
        )

    expected = []
    for node in source.select(
        'article > head author-group > author[orcid], article-meta contrib[contrib-type="author"] > contrib-id[contrib-id-type="orcid"], '
        'article-meta contrib[contrib-type="author"] > ext-link, article-meta > title-group > alt-title, article-meta contrib-group > author-comment'
    ):
        if node.name == "alt-title":
            text = node.get_text()
            heading = (
                "Running title"
                if node.get("alt-title-type") == "running-head"
                else "Alternative title"
            )
            expected.append((heading, text))
        elif node.name == "author-comment":
            people = [
                author_name(c)
                for c in node.parent.select(':scope > contrib[equal-contrib="yes"]')
            ]
            expected.append(
                ("Author notes", ", ".join(people) + ": " + node.get_text(strip=True))
            )
        else:
            person = node if node.name == "author" else node.parent
            raw = (
                node.get("orcid") or node.get("xlink:href") or node.get_text(strip=True)
            )
            url = raw if raw.startswith("http") else "https://orcid.org/" + raw
            links = doc.find_all("a", href=url)
            assert len(links) == 1
            expected.append(
                ("", f"{author_name(person)}: ORCID {url.rsplit('/', 1)[-1]}")
            )
    expected = [(heading, " ".join(text.split())) for heading, text in expected]
    actual = []
    for section in article.sections:
        if section.kind != "front_matter":
            continue
        text = _visible(parser.render(section.text))
        if (section.heading, text) in expected:
            assert section.source_selector
            actual.append((section.heading, text))
    assert actual == expected
    paragraphs = [" ".join(p.get_text().split()) for p in doc.select("p")]
    assert [p for p in paragraphs if p in {v for _, v in expected}] == [
        v for _, v in expected
    ]


@pytest.mark.parametrize(
    "fixture,counts",
    [
        (f, counts)
        for f in iter_golden_corpus_fixtures()
        for doi, counts in {
            "10.1016/j.edumed.2018.09.002": [4, 4],
            "10.1016/j.envres.2018.12.059": [5],
        }.items()
        if f.doi == doi and f.raw_path.suffix == ".xml"
    ],
    ids=lambda value: getattr(value, "doi", None),
)
def test_elsevier_abstract_retains_every_subsection_of_the_first_version(
    fixture, counts
):
    source = source_soup(fixture)
    versions = source.select("article > head > abstract")
    assert [len(v.find_all("abstract-sec")) for v in versions] == counts
    fields = [
        [
            " ".join(node.get_text().split())
            for node in version.select(
                "abstract-sec > section-title, abstract-sec > simple-para"
            )
        ]
        for version in versions
    ]
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    parser = MarkdownIt("commonmark", {"html": True})

    def visible_blocks(markdown):
        doc = BeautifulSoup(parser.render(markdown), "lxml")
        return [" ".join(node.get_text().split()) for node in doc.select("h3, p")]

    assert visible_blocks(article.metadata.abstract) == fields[0]
    expected = [field for version in fields for field in version]
    full = article.to_ai_markdown(
        include_refs="none", asset_profile="none", max_tokens="full_text"
    )
    blocks = visible_blocks(full)
    start = blocks.index(expected[0])
    assert blocks[start : start + len(expected)] == expected
