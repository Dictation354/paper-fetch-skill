"""PLOS publication fields and literal MathML leaves in captured JATS fragments."""

from xml.etree import ElementTree as ET

import pytest

from paper_fetch.providers.plos import PlosClient, _plos_journal_path
from tests.paths import FIXTURE_DIR
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
from tests.support.replay import freeze_reading_artifacts
from tests.support.verification.source_audit import audit_source


def _read(tmp_path, name):
    raw = (
        FIXTURE_DIR / "golden_criteria/_scenarios/revision58/plos" / (name + ".xml")
    ).read_text()
    doi = "10.1371/journal." + name
    body, back = raw, ""
    if raw.startswith("<ref "):
        body, back = "", f"<back><ref-list>{raw}</ref-list></back>"
    elif raw.startswith("<list-item>"):
        body = f'<list list-type="bullet">{raw}</list>'
    elif raw.startswith("<inline-formula"):
        body = f"<p>{raw}</p>"
    xml = f"""<article xmlns:mml="http://www.w3.org/1998/Math/MathML" xmlns:xlink="http://www.w3.org/1999/xlink"><front><article-meta>
    <article-id pub-id-type="doi">{doi}</article-id></article-meta></front>
    <body><sec><title>Results</title><p>Study.</p>{body}</sec></body>{back}</article>"""
    url = f"https://journals.plos.org/{_plos_journal_path(doi)}/article/file?id={doi}&type=manuscript"
    client = PlosClient(
        FixtureHtmlTransport(
            {url: http_response(url, xml.encode(), "application/xml")}
        ),
        {},
    )
    payload = client.fetch_raw_fulltext(doi, {"doi": doi})
    article = client.to_article_model({"doi": doi}, payload)
    saved, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "none", root=tmp_path
    )
    assert not checks.issues and not checks.publication.issues
    issues = audit_source(payload.content, article)["checks"]["issues"]
    assert not [
        issue
        for issue in issues
        if issue["code"] in ("reference_target_mismatch", "inline_semantics_lost")
    ]
    return ET.fromstring(xml), article, saved["body.md"].decode()


@pytest.mark.parametrize(
    "name,year",
    [
        ("pone.0064618", "2011"),
        ("pone.0096992", "2013"),
        ("pone.0241890", "2012"),
        ("pclm.0000338", "2023"),
        ("pone.0064789", "1999"),
    ],
)
def test_printed_year_belongs_to_the_original_citation(name, year, tmp_path):
    native, article, body = _read(tmp_path, name)
    [citation] = native.findall(".//mixed-citation")
    assert citation.find("year") is None and year in "".join(citation.itertext())
    [record] = article.references
    assert record.year == year and record.label == native.findtext(".//ref/label")
    assert year in record.raw and body.count(record.raw) == 1


@pytest.mark.parametrize(
    "name", ["pone.0258091", "pcbi.1006740", "pcbi.1008248", "pone.0162366"]
)
def test_native_mathml_is_checked_at_the_same_position(name, tmp_path):
    native, article, body = _read(tmp_path, name)
    [math] = native.findall(".//{*}math")
    [entry] = [
        e
        for e in article.quality.semantic_losses.formula_diagnostics
        if e["node_id"] == math.get("id")
    ]
    assert not entry.get("source_tex") and entry["valid"]
    tex = entry["final_latex"]
    assert body.count(tex) == 1
    if name == "pone.0258091":
        assert (
            len(math.findall(".//{*}mi[.='√']"))
            == tex.count(r"\mmlToken{mi}{√}}2")
            == 2
        )
        assert r"\sqrt" not in tex
    elif name == "pcbi.1006740":
        assert math.find(".//{*}mo[.='⌀']") is not None
        assert r"\mmlToken{mo}{⌀}" in tex and r"\varnothing" not in tex
    elif name == "pcbi.1008248":
        assert (
            len(math.findall(".//{*}menclose[@notation='updiagonalstrike']"))
            == tex.count(r"\cancel{")
            == 4
        )
    else:
        assert math.findtext(".//{*}munderover/{*}mo") == "⇌"
        assert r"\underset{k_{-}}{\overset{k_{+}}{\rightleftharpoons}}" in tex


def test_trailing_list_keeps_all_children_and_emphasis(tmp_path):
    native, _, body = _read(tmp_path, "pone.0144717")
    intro = native.find(".//list-item/p")
    [first, second] = intro.findall("list/list-item/p")
    assert (
        body.index(intro.text.strip())
        < body.index(first.text)
        < body.index(second.text)
    )
    assert "*" + first.findtext("italic") + "*" in body
