"""Reviewed NLM 2.3 Frontiers article with an internal id unlike its DOI suffix."""

import re

from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.support.canonical_content import source_reference_text
from tests.support.replay import build_article_from_fixture
from tests.support.reviewed_html_publisher_content import _table_cell
from tests.support.reviewed_publisher_content import _words

DOI = "10.3389/fpls.2020.01216"


def test_real_frontiers_nlm23_structure_prose_references_and_tables():
    fixture = golden_corpus_fixture_for_doi(DOI)
    raw = fixture.raw_path.read_text()
    soup = BeautifulSoup(raw, "xml")
    assert soup.article["dtd-version"] == "2.3"
    assert soup.select_one('article-id[pub-id-type="doi"]').text == DOI
    article = build_article_from_fixture(fixture)
    rendered = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )
    headings = [
        "Introduction",
        "Materials and Methods",
        "Results",
        "Discussion",
        "Conclusion",
        "Data Availability Statement",
        "Author Contributions",
        "Funding",
        "Conflict of Interest",
    ]
    assert [
        n.title.text for n in soup.body.find_all("sec", recursive=False)
    ] == headings
    cursor = 0
    for title in headings[:7]:
        cursor = rendered.index("## " + title, cursor) + len(title)
    for anchor in [
        "Leaf temperature changes with incident light",
        "Chazdon and Pearcy (1986a)",
        "we proposed an empirical method to sequentially correct",
        "concurrent increases in leaf temperature with light",
    ]:
        assert _words(anchor) in _words(rendered)
    refs = soup.select("ref-list ref")
    assert len(refs) == len(article.references) == 56
    for node, ref in zip(refs, article.references, strict=True):
        for label in node.select("label"):
            label.decompose()
        assert _words(source_reference_text(fixture, node)) == _words(
            re.sub(r"^\d+\.\s*", "", ref.raw)
        )
    # All body rows of all three tables, including the complete last table.
    assert len(soup.select("table-wrap")) == 3
    for table in soup.select("table-wrap"):
        for row in table.select("tbody tr"):
            cells = row.find_all(["td", "th"], recursive=False)
            if any(c.find("math") for c in cells):
                cells = [c for c in cells if not c.find("math")]
            values = [_table_cell(c.get_text(" ", strip=True)) for c in cells]
            assert any(
                all(value in _table_cell(line) for value in values)
                for line in rendered.splitlines()
                if line.startswith("|")
            )
    # Independently transcribed from the actual MathML (not the mechanism XML).
    assert len(soup.select("disp-formula")) == 8
    equations = re.sub(
        r"\s+", "", rendered.replace("∗", r"\ast").replace(r"\exp", "exp")
    )
    assert (
        re.sub(
            r"\s+",
            "",
            r"A(t) = \frac{a_{1} - a_{2}}{1 + e^{(t - t_{0})}/\Delta t_{A}} + a_{2}",
        )
        in equations
    )
    assert (
        re.sub(
            r"\s+",
            "",
            r"V_{c}(t) = V_{\text{c,f}} - (V_{\text{c,f}} - V_{\text{c,ini}}) \ast exp(- t/\tau_{\text{Rubisco}})",
        )
        in equations
    ), re.findall(r"\$\$(.*?)\$\$", rendered, re.S)[-1]


def test_frontiers_article_front_notes_and_attachment_owners_survive_model_roundtrip():
    from paper_fetch.models.codec import article_from_payload
    from tests.support.markdown_presentation import visible_markdown

    for doi in (DOI, "10.3389/fmars.2023.1101972"):
        fixture = golden_corpus_fixture_for_doi(doi)
        xml = BeautifulSoup(fixture.raw_path.read_bytes(), "xml")
        article = article_from_payload(build_article_from_fixture(fixture).to_dict())
        md = article.to_ai_markdown(
            include_refs="all", max_tokens="full_text", asset_profile="all"
        )
        notes = xml.select("article-meta > author-notes > fn")
        assert len(notes) == 4
        last = 0
        for index, note in enumerate(notes, 1):
            matches = [
                s
                for s in article.sections
                if s.source_selector
                == f"./front/article-meta/author-notes[1]/fn[{index}]"
            ]
            assert len(matches) == 1 and matches[0].kind == "back_matter"
            assert visible_markdown(matches[0].text) == " ".join(note.stripped_strings)
            last = md.index(matches[0].text, last) + len(matches[0].text)
        assert last < md.index("## Abstract")
        email = xml.select_one("article-meta author-notes email")
        email_href = email.get("xlink:href") or email.get("href")
        if email_href:
            assert email_href in md
        assert article.metadata.keywords == [
            k.get_text(strip=True) for k in xml.select("article-meta > kwd-group > kwd")
        ]
        owner = xml.select_one('back > sec[sec-type="supplementary-material"]')
        section = next(
            s for s in article.sections if s.heading == owner.title.get_text(strip=True)
        )
        assert section.kind == "supplementary"
        last = md.index(section.text)
        rendered_links = BeautifulSoup(MarkdownIt().render(md), "lxml").select(
            "a[href]"
        )
        for index, attachment in enumerate(
            owner.find_all("supplementary-material", recursive=False), 1
        ):
            asset = next(a for a in article.assets if a.anchor_key == attachment["id"])
            assert asset.source_href == (
                attachment.get("xlink:href") or attachment["href"]
            )
            line = f"[{asset.source_href}]({asset.original_url})"
            block = next(
                s
                for s in article.sections
                if s.source_selector
                == f"{section.source_selector}/supplementary-material[{index}]"
            )
            assert line in block.text and block.kind == "supplementary"
            assert md.count(line) == 1
            assert [
                a.get_text(strip=True)
                for a in rendered_links
                if a["href"] == asset.original_url
                and asset.source_href in a.get_text(strip=True)
            ] == [asset.source_href]
            last = md.index(line, last) + len(line)
        if doi == DOI:
            html_path = (
                fixture.raw_path.parent
                / "acquisition/regression-2026-09-16/landing-response.bin"
            )
            landing = BeautifulSoup(html_path.read_bytes(), "lxml")
            controls = landing.select_one("nav.Toolbar").get_text(" ", strip=True)
            assert "Download other format" in controls and "ReadCube" in controls
            assert "Download other format" not in md and "ReadCube" not in md
        else:
            note = xml.select_one('back sec[sec-type="disclaimer"]')
            declaration = next(
                s
                for s in article.sections
                if s.heading == note.title.get_text(strip=True)
            )
            assert declaration.kind == "back_matter"
            assert visible_markdown(declaration.text) == note.p.get_text(
                " ", strip=True
            )
