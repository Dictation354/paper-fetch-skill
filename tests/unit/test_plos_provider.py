from __future__ import annotations

import pytest

from paper_fetch.providers.base import ProviderFailure
from paper_fetch.providers.plos import (
    PLOS_JOURNAL_PATHS,
    PlosClient,
    _fetch_plos_redirected_response,
)
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response

STRUCTURE_DOI = "10.1371/journal.pone.0263725"
TABLE_DOI = "10.1371/journal.pone.0304873"
FORMULA_DOI = "10.1371/journal.pone.0126635"
FIGURE_DOI = "10.1371/journal.pone.0015338"
SUPPLEMENTARY_DOI = "10.1371/journal.pone.0218513"
REFERENCES_DOI = "10.1371/journal.pone.0026949"
PDF_FALLBACK_DOI = "10.1371/journal.pbio.0040298"
STRUCTURE_XML_URL = "https://journals.plos.org/plosone/article/file?id=10.1371/journal.pone.0263725&type=manuscript"
FIGURE_XML_URL = "https://journals.plos.org/plosone/article/file?id=10.1371/journal.pone.0015338&type=manuscript"
PDF_FALLBACK_XML_URL = "https://journals.plos.org/plosbiology/article/file?id=10.1371/journal.pbio.0040298&type=manuscript"
PDF_FALLBACK_URL = "https://journals.plos.org/plosbiology/article/file?id=10.1371/journal.pbio.0040298&type=printable"


def test_unknown_plos_journal_code_uses_canonical_metadata_route() -> None:
    doi = "10.1371/journal.pnew.0000001"
    client = PlosClient(FixtureHtmlTransport({}), {})

    journal_path, reason = client._resolve_journal_path(
        doi,
        {
            "doi": doi,
            "landing_page_url": (f"https://journals.plos.org/plosnew/article?id={doi}"),
        },
    )

    assert journal_path == "plosnew"
    assert reason == "metadata_landing"


def test_unknown_plos_journal_code_uses_doi_resolver_without_persisting_rule() -> None:
    doi = "10.1371/journal.pnew.0000002"
    resolver_url = f"https://doi.org/{doi}"
    canonical_url = f"https://journals.plos.org/plosnew/article?id={doi}"
    resolver_response = http_response(resolver_url, b"", "text/html")
    resolver_response["url"] = canonical_url
    client = PlosClient(
        FixtureHtmlTransport({resolver_url: resolver_response}),
        {},
    )

    journal_path, reason = client._resolve_journal_path(doi, {"doi": doi})

    assert journal_path == "plosnew"
    assert reason == "doi_resolver"
    assert "pnew" not in PLOS_JOURNAL_PATHS


def test_unknown_plos_journal_code_rejects_non_plos_resolver_target() -> None:
    doi = "10.1371/journal.pwrong.0000001"
    resolver_url = f"https://doi.org/{doi}"
    resolver_response = http_response(resolver_url, b"", "text/html")
    resolver_response["url"] = "https://example.org/article"
    client = PlosClient(
        FixtureHtmlTransport({resolver_url: resolver_response}),
        {},
    )

    with pytest.raises(ProviderFailure, match="safe journal route"):
        client._resolve_journal_path(doi, {"doi": doi})


def test_plos_redirect_helper_rejects_invalid_redirect_chains() -> None:
    start_url = "https://journals.plos.org/plosone/article/file?id=test"
    loop_url = "https://journals.plos.org/plosone/article/file?id=loop"
    loop_transport = FixtureHtmlTransport(
        {
            start_url: http_response(
                start_url,
                b"",
                "text/html",
                status_code=302,
                headers={"location": loop_url},
            ),
            loop_url: http_response(
                loop_url,
                b"",
                "text/html",
                status_code=302,
                headers={"location": start_url},
            ),
        }
    )
    missing_location_transport = FixtureHtmlTransport(
        {
            start_url: http_response(
                start_url,
                b"",
                "text/html",
                status_code=302,
            )
        }
    )
    invalid_scheme_transport = FixtureHtmlTransport(
        {
            start_url: http_response(
                start_url,
                b"",
                "text/html",
                status_code=302,
                headers={"location": "file:///tmp/plos.xml"},
            )
        }
    )
    redirect_urls = [
        f"https://journals.plos.org/plosone/article/file?id=hop-{index}"
        for index in range(5)
    ]
    redirect_limit_transport = FixtureHtmlTransport(
        {
            redirect_urls[index]: http_response(
                redirect_urls[index],
                b"",
                "text/html",
                status_code=302,
                headers={
                    "location": (
                        redirect_urls[index + 1]
                        if index + 1 < len(redirect_urls)
                        else f"{redirect_urls[index]}-next"
                    )
                },
            )
            for index in range(len(redirect_urls))
        }
    )

    assert (
        _fetch_plos_redirected_response(loop_transport, start_url, headers={}) is None
    )
    assert (
        _fetch_plos_redirected_response(
            missing_location_transport, start_url, headers={}
        )
        is None
    )
    assert (
        _fetch_plos_redirected_response(invalid_scheme_transport, start_url, headers={})
        is None
    )
    assert (
        _fetch_plos_redirected_response(
            redirect_limit_transport, redirect_urls[0], headers={}
        )
        is None
    )


def test_plos_structured_jats_retains_duplicate_runs_and_reference_note():
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers.plos import parse_plos_xml

    prose = "Download permissions and citation metrics. " * 16
    xml = f"""<article xml:lang="en"><front><article-meta>
    <article-id pub-id-type="doi">{STRUCTURE_DOI}</article-id>
    <abstract><p>Shared phrase.</p></abstract><trans-abstract xml:lang="fr"><p>Shared phrase.</p></trans-abstract>
    </article-meta></front><body><sec><title>Reference metrics</title>
    <p>Shared phrase.</p><wrap><p>{prose}</p><sec><title>Downloads</title><p>Child.</p></sec></wrap>
    <sec sec-type="data-availability"><title>Downloads</title><p>Data note.</p></sec>
    <p>Shared phrase.</p></sec></body><back><ref-list><title>References</title>
    <ref><mixed-citation>Permissions and metrics, 2009.</mixed-citation></ref>
    <p>Independent bibliographic note.</p></ref-list></back></article>""".encode()
    client = PlosClient(
        FixtureHtmlTransport(
            {
                STRUCTURE_XML_URL: http_response(
                    STRUCTURE_XML_URL, xml, "application/xml"
                ),
            }
        ),
        {},
    )
    raw = client.fetch_raw_fulltext(STRUCTURE_DOI, {"doi": STRUCTURE_DOI})
    article = client.to_article_model({"doi": STRUCTURE_DOI}, raw)
    restored = article_from_payload(article.to_dict())
    assert restored.sections == article.sections
    sections = restored.sections
    assert [(s.language, s.text) for s in sections if s.kind == "abstract"] == [
        ("en", "Shared phrase."),
        ("fr", "Shared phrase."),
    ]
    runs = [
        s
        for s in sections
        if s.heading == "Reference metrics"
        or s.text == "Shared phrase."
        and s.kind == "body"
    ]
    assert len(runs) == 2 and runs[0].source_selector == runs[1].source_selector
    assert [(s.kind, s.text) for s in sections if s.heading == "Downloads"] == [
        ("body", "Child."),
        ("data_availability", "Data note."),
    ]
    assert any(
        s.kind == "back_matter" and s.text == "Independent bibliographic note."
        for s in sections
    )
    assert [ref.raw for ref in restored.references] == [
        "1. Permissions and metrics, 2009."
    ]
    md = restored.to_ai_markdown(
        asset_profile="all", include_refs="all", max_tokens="full_text"
    )
    assert md.count("Shared phrase.") == 4 and md.count("Downloads") == 2
    assert (
        md.index("Child.")
        < md.index("Data note.")
        < md.rindex("Shared phrase.")
        < md.index("Independent bibliographic note.")
    )
    assert parse_plos_xml(xml, source_url=STRUCTURE_XML_URL).body_paragraph_count == 4


def test_plos_failed_pdf_preserves_partial_xml_with_only_caption_and_back_matter():
    from unittest.mock import patch

    caption = "Published figure caption and permissions. " * 20
    xml = f"""<article><front><article-meta>
    <article-id pub-id-type="doi">{STRUCTURE_DOI}</article-id>
    <abstract><p>Overview only.</p></abstract></article-meta></front>
    <body><sec><p><fig><label>Fig 1.</label><caption><p>{caption}</p></caption></fig></p></sec>
    <sec><title>Supporting information</title><supplementary-material><caption><p>Attachment note.</p></caption></supplementary-material></sec>
    </body><back><app><title>Appendix</title><p>{caption}</p></app></back></article>""".encode()
    client = PlosClient(
        FixtureHtmlTransport(
            {
                STRUCTURE_XML_URL: http_response(
                    STRUCTURE_XML_URL, xml, "application/xml"
                )
            }
        ),
        {},
    )
    with patch.object(
        client,
        "_fetch_pdf_payload",
        side_effect=ProviderFailure("no_result", "No printable PDF."),
    ) as pdf:
        payload = client.fetch_raw_fulltext(STRUCTURE_DOI, {"doi": STRUCTURE_DOI})
    pdf.assert_called_once()
    assert (
        payload.content.diagnostics["availability_diagnostics"]["body_metrics"][
            "body_char_count"
        ]
        == 0
    )
    article = client.to_article_model({"doi": STRUCTURE_DOI}, payload)
    assert not article.quality.has_fulltext
    assert article.metadata.abstract == "Overview only."
    assert any(
        s.heading == "Appendix"
        and s.kind == "back_matter"
        and caption.strip() in s.text
        for s in article.sections
    )
    assert any(
        s.kind == "supplementary" and "Attachment note." in s.text
        for s in article.sections
    )


def test_plos_owned_formula_with_unrecognized_id_keeps_doi_destination():
    from paper_fetch.providers.plos import _plos_figure_candidates

    asset_id = f"{STRUCTURE_DOI}.equation-A"
    target = f"https://doi.org/{asset_id}"
    xml = f"""<article xmlns:xlink="http://www.w3.org/1999/xlink"><front><article-meta>
    <article-id pub-id-type="doi">{STRUCTURE_DOI}</article-id></article-meta></front>
    <body><sec><title>Results</title><p>{"An observed equilibrium. " * 32}
    Before <inline-formula><inline-graphic xlink:href="info:doi/{asset_id}"/></inline-formula> after.</p></sec>
    </body></article>""".encode()
    client = PlosClient(
        FixtureHtmlTransport(
            {
                STRUCTURE_XML_URL: http_response(
                    STRUCTURE_XML_URL, xml, "application/xml"
                )
            }
        ),
        {},
    )
    payload = client.fetch_raw_fulltext(STRUCTURE_DOI, {"doi": STRUCTURE_DOI})
    assert _plos_figure_candidates(
        None, asset=payload.content.extracted_assets[0], user_agent="test"
    ) == [target]
    article = client.to_article_model({"doi": STRUCTURE_DOI}, payload)
    assert article.assets[0].original_url == f"info:doi/{asset_id}"
    assert f"Before ![Formula]({target}) after." in article.to_ai_markdown(
        asset_profile="all", max_tokens="full_text"
    )
