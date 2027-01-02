import json
from dataclasses import asdict

import pytest

from paper_fetch.extraction.html._metadata import parse_html_metadata
from paper_fetch.metadata.crossref import CrossrefLookupClient
from paper_fetch.metadata.types import merge_primary_secondary_metadata
from paper_fetch.models.builders import build_metadata
from paper_fetch.models.codec import metadata_from_payload
from paper_fetch.publication_dates import citation_date, publication_years
from paper_fetch.resolve.query import (
    StructuredResolveRequest,
    _author_match_score,
    score_candidates,
)
from paper_fetch.source_snapshot import source_metadata


@pytest.mark.parametrize(
    "requested,candidate,score",
    [
        (["Yong Hu"], ["Yong Hu"], 1.0),
        (["Hu, Yong"], ["Yong Hu"], 1.0),
        (["Y. Hu"], ["Yong Hu"], 0.8),
        (["Hu"], ["Yong Hu"], 0.5),
        (["Yong Hu"], ["Yang Hu"], 0.0),
        (["Y. Hu", "Yong Hu"], ["Yong Hu"], 0.5),
        (["Y. Hu", "Yong Hu"], ["Yong Hu", "Yang Hu"], 0.9),
    ],
)
def test_author_evidence_is_weighted_and_one_to_one(requested, candidate, score):
    assert _author_match_score(tuple(requested), {"authors": candidate}) == score


def test_multiple_upstream_dates_and_relations_survive_merge_codec_and_scoring():
    metadata = CrossrefLookupClient(None, {}).normalize_message(
        {
            "DOI": "10.1000/correction",
            "title": ["Satellite response"],
            "type": "correction",
            "published-online": {"date-parts": [[2024, 12, 1]]},
            "published-print": {"date-parts": [[2025, 1]]},
            "issued": {"date-parts": [[2025]]},
            "created": {"date-parts": [[2023, 9, 1]]},
            "relation": {
                "is-correction-of": [{"id-type": "doi", "id": "10.1000/ORIGINAL"}]
            },
            "update-to": [
                {
                    "DOI": "10.1000/ORIGINAL",
                    "type": "correction",
                    "updated": {"date-parts": [[2025]]},
                }
            ],
        },
        source_url="https://api.crossref.org/works/10.1000/correction",
    )
    html = parse_html_metadata(
        '<meta name="citation_online_date" content="2024-12-02">',
        "https://example.org/paper",
    )
    merged = merge_primary_secondary_metadata(html, metadata)
    assert len(merged["publication_dates"]) == 5
    assert citation_date(merged["publication_dates"]) == "2025-1"
    assert publication_years(merged["publication_dates"]) == {2024, 2025}
    model = build_metadata(merged)
    assert metadata_from_payload(asdict(model)) == model
    assert "published" not in asdict(model)
    assert model.relations[0]["kind"] == "is-correction-of"
    saved = json.loads(json.dumps(source_metadata(metadata), sort_keys=True))
    assert json.dumps(build_metadata(saved).relations) == json.dumps(model.relations)
    old = [{"doi": "10.1000/original"}]
    assert build_metadata({"relations": old}).relations == old
    candidates = score_candidates(
        StructuredResolveRequest(title="Satellite response", year=2025), [metadata]
    )
    assert candidates[0]["article_type"] == "correction"
    assert candidates[0]["relations"] == metadata["relations"]
    assert candidates[0]["update_to"] == metadata["update_to"]
    assert candidates[0]["year_score"] == 1.0
    assert (
        score_candidates(
            StructuredResolveRequest(title="Satellite response", year=2023), [metadata]
        )[0]["year_score"]
        == 0.5
    )


def test_created_alone_is_not_a_publication_year_and_unknown_dates_stay_empty():
    assert (
        publication_years(
            [{"kind": "created", "value": "2025", "source": "crossref:created"}]
        )
        == set()
    )
    assert build_metadata({}).publication_dates == []


def test_html_keeps_multiple_actual_dates_without_guessing_print_kind():
    from paper_fetch.extraction.html._metadata import merge_html_metadata

    metadata = parse_html_metadata(
        """
        <meta name="citation_publication_date" content="2025-01-01">
        <meta name="citation_online_date" content="2024-12-01">
        <meta name="citation_online_date" content="2024-12-02">
        <meta name="dc.date.created" content="2023-11-01">
    """,
        "https://example.org/paper",
    )
    assert {item["value"] for item in metadata["publication_dates"]} == {
        "2025-01-01",
        "2024-12-01",
        "2024-12-02",
        "2023-11-01",
    }
    assert all(item["kind"] != "print" for item in metadata["publication_dates"])
    merged = merge_html_metadata(metadata, metadata)
    assert merged["publication_dates"] == metadata["publication_dates"]


def test_same_title_original_and_correction_still_require_the_existing_margin():
    from paper_fetch.resolve.query import CONFIDENT_MARGIN_MIN

    title = "Reconciling the optimal and empirical approaches to modelling stomatal conductance"
    candidates = [
        {
            "doi": "10.1111/j.1365-2486.2010.02375.x",
            "title": title,
            "authors": ["BELINDA E. MEDLYN"],
            "publication_dates": [
                {"kind": "online", "value": "2011", "source": "test"}
            ],
        },
        {
            "doi": "10.1111/j.1365-2486.2012.02790.x",
            "title": title,
            "authors": ["BELINDA E. MEDLYN"],
            "publication_dates": [
                {"kind": "online", "value": "2012", "source": "test"}
            ],
            "article_type": "correction",
        },
    ]
    scored = score_candidates(
        StructuredResolveRequest(title=title, authors=("Medlyn",), year=2011),
        candidates,
    )
    assert scored[0]["author_score"] == scored[1]["author_score"] == 0.5
    assert scored[0]["score"] - scored[1]["score"] < CONFIDENT_MARGIN_MIN
    assert [item["doi"] for item in scored] == [item["doi"] for item in candidates]


@pytest.mark.parametrize("case", ["matched", "wrong_author", "wrong_year", "tie"])
def test_mixed_title_requires_joint_evidence_and_existing_margin(monkeypatch, case):
    from paper_fetch.resolve.query import resolve_query

    title = "Wind increases leaf water use efficiency"
    candidate = {
        "doi": "10.1111/pce.12700",
        "title": title,
        "authors": ["Other"]
        if case == "wrong_author"
        else ["Stanislaus J. Schymanski"],
        "publication_dates": [
            {
                "kind": "published_online",
                "value": "2015" if case == "wrong_year" else "2016",
                "source": "crossref",
            }
        ],
    }
    candidates = [candidate]
    if case == "tie":
        candidates.append({**candidate, "doi": "10.1111/pce.12701"})
    monkeypatch.setattr(
        CrossrefLookupClient,
        "search_bibliographic_candidates",
        lambda *a, **kw: candidates,
    )
    result = resolve_query(title + " Schymanski 2016")
    assert result.doi == (candidate["doi"] if case == "matched" else None)
    if case == "tie":
        assert len(result.candidates) == 2


def test_article_metadata_provenance_survives_round_trip_and_is_checked_against_source():
    import json
    from copy import deepcopy

    from paper_fetch.http import HttpTransport
    from paper_fetch.models.codec import article_from_payload, model_to_payload
    from paper_fetch.providers.pnas import PnasClient
    from tests.support.browser_assets import browser_payload
    from tests.support.verification.source_audit import audit_source

    resolver = {
        "title": "A north-south gradient",
        "doi": "10.1073/example",
        "article_type": "journal-article",
        "keywords": ["terrain"],
        "relations": [{"kind": "is-related-to", "doi": "10.1073/prior"}],
        "field_conflicts": [],
    }
    original = deepcopy(resolver)
    url = "https://www.pnas.org/doi/full/10.1073/example"
    license_url = "https://creativecommons.org/licenses/by/4.0/"
    html = f"""
    <meta name="citation_title" content="A north–south gradient">
    <meta name="citation_online_date" content="2025/03/01">
    <meta name="citation_publication_date" content="2025/03/01">
    <meta name="citation_article_type" content="Research Article">
    <meta name="keywords" content="hydrology, rain">
    <meta name="DC.relation" content="10.1073/compare">
    <meta name="DC.relation" content="10.1073/example">
    <article><h1 property="name">A north–south gradient</h1>
    <section id="bodymatter"><h2>Results</h2>
    <p>{"The full distribution was mapped year by year for all monitoring stations. " * 7}</p></section>
    <div id="tab-information"><section class="core-copyright">
    <p><a href="{license_url}">Terms of reuse</a></p></section></div></article>"""
    client = PnasClient(HttpTransport(), {})
    raw = browser_payload(client, html, url, resolver)
    model = client.to_article_model(resolver, raw)
    assert resolver == original
    encoded = json.loads(json.dumps(model_to_payload(model)))
    restored = article_from_payload(encoded)
    data = restored.metadata
    assert data.title == "A north–south gradient"
    assert {
        tuple(d[k] for k in ("kind", "source", "value")) for d in data.publication_dates
    } == {
        ("online", "citation_online_date", "2025/03/01"),
        ("unspecified", "citation_publication_date", "2025/03/01"),
    }
    assert data.keywords == ["terrain", "hydrology", "rain"]
    assert data.article_type == "journal-article"
    assert data.license_urls == [license_url]
    assert [r["doi"] for r in data.relations] == ["10.1073/prior", "10.1073/compare"]
    assert [c["field"] for c in data.field_conflicts] == ["title", "article_type"]

    def mismatches(article):
        return [
            issue["target"]
            for issue in audit_source(raw.content, article)["checks"]["issues"]
            if issue["code"] == "metadata_mismatch"
        ]

    assert not mismatches(restored)
    for field, row, key, replacement, target in (
        ("publication_dates", 0, "kind", "online", "publication_dates"),
        ("publication_dates", 1, "source", "citation_date", "publication_dates"),
        ("publication_dates", 1, "value", "2025/04/01", "publication_dates"),
        ("relations", 1, "doi", "10.1073/other", "relations"),
        ("field_conflicts", 0, "selected_source", "#other", "field_conflicts"),
        ("field_conflicts", 1, "alternative", "Review", "article_type"),
    ):
        changed = article_from_payload(deepcopy(encoded))
        getattr(changed.metadata, field)[row][key] = replacement
        assert mismatches(changed) == ["metadata." + target]
    for field in ("license_urls", "keywords"):
        changed = article_from_payload(deepcopy(encoded))
        getattr(changed.metadata, field).pop()
        assert mismatches(changed) == ["metadata." + field]


def test_mdpi_article_license_records_metadata_conflict_and_ignores_unrelated_credits():
    from paper_fetch.providers.mdpi import MdpiClient
    from tests.support.browser_assets import browser_payload
    from tests.support.verification.source_audit import audit_source

    url = "https://www.mdpi.com/0000-0000/1/1/1"
    current = "https://creativecommons.org/licenses/by/4.0/"
    old = "https://creativecommons.org/licenses/by/3.0/"
    html = f"""<head><meta name="DC.Rights" content="{old}"></head>
    <article id="article-contents"><h1>Energy emissions</h1><h2>Results</h2>
    <p>{"Measured emissions and energy demand were compared. " * 32}</p>
    <p>Input data are licensed under <a href="https://creativecommons.org/licenses/by-sa/3.0/">BY-SA</a>.</p>
    <section id="html-copyright"><p>Licensed under <a href="{current}">CC BY</a>.</p></section>
    </article>"""
    metadata = {"title": "Energy emissions", "doi": "10.3390/example"}
    client = MdpiClient(None, {})
    raw = browser_payload(client, html, url, metadata)
    article = client.to_article_model(metadata, raw)
    restored = metadata_from_payload(asdict(article.metadata))
    assert restored.license_urls == [current]
    assert restored.field_conflicts == [
        {
            "field": "license_urls",
            "selected": current,
            "selected_source": "#html-copyright",
            "alternative": old,
            "alternative_source": "meta[dc.rights]",
            "reason": "article_license_statement",
        }
    ]
    assert not any(
        i["code"] == "metadata_mismatch"
        for i in audit_source(raw.content, article)["checks"]["issues"]
    )
    article.metadata.field_conflicts.clear()
    assert any(
        i["target"] == "metadata.license_urls"
        for i in audit_source(raw.content, article)["checks"]["issues"]
    )


def test_aip_title_projection_distinguishes_access_controls_from_authored_words():
    from paper_fetch.providers.aip import AipClient
    from tests.support.browser_assets import browser_payload

    metadata = {"title": "Open Access x-ray astronomy", "doi": "10.1063/example"}
    published = "Open Access x‐ray astronomy"
    html = f"""<meta name="citation_title" content="{published}">
        <article><div class="widget-ArticleTopInfo"><h1 class="wi-article-title" id="heading">{published}
        <i class="icon-availability_open" title="Open Access"><span class="screenreader-text">Open Access</span></i>
        </h1></div><section property="articleBody"><h2>Observations</h2>
        <p>{"The observations of the extended sources were compared to their measured positions. " * 11}</p>
        </section></article>"""
    client = AipClient(None, {})
    raw = browser_payload(client, html, "https://pubs.aip.org/example", metadata)
    model = client.to_article_model(metadata, raw)
    assert model.metadata.title == published
    [conflict] = model.metadata.field_conflicts
    assert (conflict["selected_source"], conflict["alternative"]) == (
        "#heading",
        metadata["title"],
    )
    assert model.to_ai_markdown(max_tokens="full_text").count("# " + published) == 1


def test_article_metadata_is_local_to_the_exact_response(monkeypatch):
    from paper_fetch.extraction.html import _metadata
    from paper_fetch.extraction.source_ledger import html_document

    url = "https://example.org/lookup"
    article = """<title>Study &amp;notin;</title>
      <meta name="citation_online_date" content="2025-02-03">
      <meta name="citation_keyword" content="Heat &amp;notin; mass">
      <link rel="canonical" href="https://example.org/article?x=1&amp;notin">
      <meta name="citation_fulltext_html_url" content="/full?x=1&amp;notin">
      <article><p>Measurements.</p></article>"""
    truncated = """<meta HTTP-EQUIV="refresh" content="0; URL=/redirect?q=1&amp;b=2">
      <meta name="citation_title" content="Redirected &amp;notin;">
      <meta name="citation_online_date" content="2022-04-05"><article"""
    # The standalone lookup and a different document inside an active
    # extraction use the lightweight reader. Only the captured input has a DOM.
    inputs = []
    feed = _metadata._MetaParser.feed

    def observe(self, html):
        inputs.append(html)
        feed(self, html)

    monkeypatch.setattr(_metadata._MetaParser, "feed", observe)
    early = parse_html_metadata(article, url)
    with html_document("iop", article, url) as sources:
        current = parse_html_metadata(article, url)
        redirect = parse_html_metadata(truncated, url)
        assert sources.roots["primary"].title.get_text() == "Study &notin;"
    assert inputs == [article, truncated]
    assert early == current
    assert current["title"] == "Study &notin;"
    assert current["keywords"] == ["Heat &notin; mass"]
    assert current["landing_page_url"] == "https://example.org/article?x=1&notin"
    assert current["citation_fulltext_html_url"] == "https://example.org/full?x=1&notin"
    assert current["publication_dates"][0]["value"] == "2025-02-03"
    assert redirect["title"] == "Redirected &notin;"
    assert redirect["publication_dates"][0]["value"] == "2022-04-05"
    assert redirect["lookup_redirect_url"] == "https://example.org/redirect?q=1&b=2"
    assert not redirect["keywords"]


@pytest.mark.parametrize(
    ("resolver", "page", "expected"),
    [
        ("A &amp; B", "A &amp; B", "A & B"),
        ("A &amp; B", "A &amp;amp; B", "A &amp; B"),
        ("A &amp; B", "A &amp; C", "A &amp; B"),
    ],
)
def test_escaped_journal_spelling_requires_the_same_parsed_citation(
    resolver, page, expected
):
    from bs4 import BeautifulSoup

    from paper_fetch.extraction.html._metadata import include_citation_fields

    root = BeautifulSoup(
        f'<meta name="citation_journal_title" content="{page}">', "lxml"
    )
    metadata = {"journal_title": resolver}
    include_citation_fields(metadata, root, provider="springer")
    assert build_metadata(metadata, document_title=True).journal == expected


def test_update_to_snapshot_preserves_precision_and_delivery_order():
    updates = [
        {
            "kind": "correction",
            "doi": "10.1000/original",
            "source": "crossref:update-to",
            "updated": {
                "date-parts": [[2021, 3, 19]],
                "date-time": "2021-03-19T00:00:00Z",
                "timestamp": 1616112000000,
            },
        },
        {"doi": "10.1000/month", "updated": {"date-parts": [[2020, 2]]}},
        {"doi": "10.1000/year", "updated": {"date-parts": [[2019]]}},
        {"doi": "10.1000/legacy"},
        {"updated": None},
    ]
    saved = source_metadata({"update_to": updates})
    assert saved["update_to"] == updates
    replay = build_metadata(json.loads(json.dumps(saved, sort_keys=True)))
    assert json.dumps(replay.update_to) == json.dumps(updates)
    updates[0]["updated"]["date-parts"][0].clear()
    assert saved["update_to"][0]["updated"]["date-parts"] == [[2021, 3, 19]]


def test_update_to_snapshot_only_projects_known_date_fields():
    saved = source_metadata(
        {
            "update_to": [
                {
                    "kind": "new_version",
                    "doi": "10.1000/example",
                    "token": "PRIVATE",
                    "unrecognized": "PRIVATE",
                    "updated": {
                        "date-parts": [[2020, {"secret": "PRIVATE"}]],
                        "date-time": {"cookie": "PRIVATE"},
                        "timestamp": 0,
                        "headers": {"authorization": "PRIVATE"},
                        "other": "PRIVATE",
                    },
                }
            ]
        }
    )
    assert saved["update_to"] == [
        {"kind": "new_version", "doi": "10.1000/example", "updated": {"timestamp": 0}}
    ]
