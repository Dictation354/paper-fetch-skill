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
STRUCTURE_XML_URL = "https://journals.plos.org/plosone/article/file?id=10.1371/journal.pone.0263725&type=manuscript"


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


def test_plos_reference_year_uses_publication_slot_after_structured_fields():
    """Constructed citations distinguish publication years from dates and titles."""
    from paper_fetch.models.codec import article_from_payload

    records = [
        "Period 2009–2019. Publisher; 2021 [Available from: https://example.org/",
        "Period 2009–2019. [Available from: https://example.org/2021/article]",
        "Chen Y (1998) Study period. New edition <year>2021</year>.",
        "Chen Y (1998) Study period.",
        "Drylands 1980–2019. Cardiff University; 2021.",
        'Rainfall 2000–2010. Agency; 2018. Available from: <ext-link href="https://example.org/2024">Dataset</ext-link>.',
        "Report 2016. 2017 [cited 2020 Jul 03]. Available from: https://example.org/",
        "Report 2016. [cited 2020 Jul 03]. Available from: https://example.org/",
    ]
    references = "".join(
        f"<ref><mixed-citation>{entry}</mixed-citation></ref>" for entry in records
    )
    xml = f"""<article><front><article-meta>
    <article-id pub-id-type="doi">{STRUCTURE_DOI}</article-id></article-meta></front>
    <body><sec><title>Measurements</title><p>{"The survey covers the entire monitoring period. " * 16}</p></sec></body>
    <back><ref-list>{references}</ref-list></back></article>""".encode()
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
    meta = {"doi": STRUCTURE_DOI}
    payload = client.fetch_raw_fulltext(STRUCTURE_DOI, meta)
    article = article_from_payload(client.to_article_model(meta, payload).to_dict())
    assert article is not None
    assert [r.year for r in article.references] == [
        "2021",
        None,
        "2021",
        "1998",
        "2021",
        "2018",
        "2017",
        None,
    ]
    markdown = article.to_ai_markdown(max_tokens="full_text", include_refs="all")
    assert markdown.count("2009–2019") == markdown.count("Chen Y (1998)") == 2
    assert markdown.count("Report 2016") == markdown.count("cited 2020 Jul 03") == 2


def test_plos_award_recipient_requires_a_unique_author_identifier():
    """Constructed JATS with a shared name, duplicate ORCID and explicit award xref."""
    from paper_fetch.models.codec import article_from_payload
    from tests.support.verification.source_audit import audit_source

    xml = f"""<article><front><article-meta>
    <article-id pub-id-type="doi">{STRUCTURE_DOI}</article-id><contrib-group>
    <contrib id="a"><name><surname>Li</surname></name><contrib-id contrib-id-type="orcid">0000-0002-1825-0097</contrib-id></contrib>
    <contrib id="b"><name><surname>Li</surname></name><contrib-id contrib-id-type="orcid">0000-0001-5109-3700</contrib-id></contrib>
    <contrib id="c"><name><surname>Yu</surname></name><contrib-id contrib-id-type="orcid">0000-0001-5109-3700</contrib-id></contrib>
    </contrib-group><funding-group>
    <award-group><principal-award-recipient><contrib-id contrib-id-type="orcid">https://orcid.org/0000-0002-1825-0097</contrib-id></principal-award-recipient></award-group>
    <award-group><principal-award-recipient><name><surname>Yu</surname></name></principal-award-recipient></award-group>
    <award-group><principal-award-recipient><contrib-id contrib-id-type="orcid">0000-0001-5109-3700</contrib-id></principal-award-recipient></award-group>
    <award-group><principal-award-recipient><xref rid="b">Li</xref></principal-award-recipient></award-group>
    </funding-group></article-meta></front>
    <body><sec><p>{"The survey covers the monitoring period. " * 32}</p></sec></body></article>""".encode()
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
    result = client.fetch_result(STRUCTURE_DOI, {"doi": STRUCTURE_DOI}, None)
    article = article_from_payload(result.article.to_dict())
    assert article is not None and result.content is not None
    assert [r.recipient_ids for r in article.metadata.funding] == [["a"], [], [], ["b"]]
    assert not audit_source(result.content, article)["checks"]["issues"]
    article.metadata.funding[0].recipient_ids = ["b"]
    assert any(
        issue["code"] == "attribution_mismatch"
        and issue["target"] == "metadata.funding[0]"
        for issue in audit_source(result.content, article)["checks"]["issues"]
    )


def test_plos_mathml_binomial_requires_the_original_stack_and_order():
    """Constructed MathML from the zero-width fraction inside the PLOS formula."""
    import xml.etree.ElementTree as ET

    from paper_fetch.models.segments import MathInline, SourceRef
    from tests.support.verification.fidelity import Checks
    from tests.support.verification.formula_fidelity import check_formula

    node = ET.fromstring(
        '<math><mrow><mo>(</mo><mfrac linethickness="0pt"><mi>n</mi><mi>k</mi>'
        "</mfrac><mo>)</mo></mrow></math>"
    )
    source = SourceRef("primary", "/math", "formula")

    def matches(latex):
        return check_formula(
            Checks(), node, MathInline(source, latex), source="/math", target="body"
        )

    assert matches(r"\binom{n}{k}")
    assert not matches(r"\binom{k}{n}")
    assert not matches(r"(\frac{n}{k})")
    node[0][1].set("linethickness", "1pt")
    assert not matches(r"\binom{n}{k}")
    assert matches(r"(\frac{n}{k})")


@pytest.mark.parametrize(
    ("child_doi", "relation", "parent", "included"),
    [
        (STRUCTURE_DOI + ".r002", "rebutted-decision-letter", STRUCTURE_DOI, False),
        ("", "rebutted-decision-letter", STRUCTURE_DOI, True),
        (STRUCTURE_DOI, "rebutted-decision-letter", STRUCTURE_DOI, True),
        (STRUCTURE_DOI + ".r002", "related-article", STRUCTURE_DOI, True),
        (STRUCTURE_DOI + ".r002", "rebutted-decision-letter", "10.1234/other", True),
    ],
)
def test_plos_review_files_require_a_separate_linked_work(
    child_doi, relation, parent, included
):
    """Constructed controls vary the external document identity and its relation."""
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.runtime import RuntimeContext
    from tests.support.verification.source_audit import audit_supplementary

    def material(number):
        key = f"{STRUCTURE_DOI}.s{number:03d}"
        return f'<supplementary-material id="s{number}" href="info:doi/{key}"><label>File {number}</label></supplementary-material>'

    xml = f"""<article><front><article-meta>
    <article-id pub-id-type="doi">{STRUCTURE_DOI}</article-id></article-meta></front>
    <body><sec><p>{"A section about peer reviews and author replies. " * 28}</p></sec>
    <sec><title>Supporting information</title>{material(1)}</sec></body>
    <back><ref-list><ref><mixed-citation>Main citation.</mixed-citation></ref></ref-list></back>
    <sub-article article-type="author-comment"><front-stub>
      <article-id pub-id-type="doi">{child_doi}</article-id>
      <related-object link-type="{relation}" document-id-type="doi" document-id="{parent}"/>
    </front-stub><body>{material(2)}</body>
    <back><ref-list><ref><mixed-citation>Secondary citation.</mixed-citation></ref></ref-list></back>
    </sub-article></article>""".encode()
    http = FixtureHtmlTransport(
        {STRUCTURE_XML_URL: http_response(STRUCTURE_XML_URL, xml, "application/xml")}
    )
    client = PlosClient(http, {})
    meta = {"doi": STRUCTURE_DOI}
    with RuntimeContext(
        env={}, transport=http, artifact_mode="none", asset_profile="all"
    ) as ctx:
        result = client.fetch_result(
            STRUCTURE_DOI,
            meta,
            None,
            asset_profile="all",
            context=ctx,
            artifact_store=ctx.artifact_store,
        )
        independent = client.fetch_supplementary(
            STRUCTURE_DOI, meta, None, context=ctx
        )[0]
    article = article_from_payload(result.article.to_dict())
    assert article is not None
    assert not audit_supplementary(independent, "plos")["checks"]["issues"]
    expected = ["s1", "s2"] if included else ["s1"]
    for assets in (
        independent.assets,
        article.diagnostics["attached_supplementary"]["assets"],
    ):
        assert [a["anchor_key"] for a in assets] == expected
    md = article.to_ai_markdown(
        asset_profile="all", include_refs="all", max_tokens="full_text"
    )
    assert md.count("A section about peer reviews and author replies.") == 28
    assert md.count("Main citation.") == md.count("File 1") == 1
    assert md.count("Secondary citation.") == md.count("File 2") == int(included)


def test_plos_formula_redirect_matches_bucket_article_and_object():
    from paper_fetch.extraction.html.assets.media import same_media

    requested = "https://journals.plos.org/plosone/article/file?id=10.1371/journal.pone.0293418.e012&type=thumbnail"
    host = "corpus-prod.f505aadad1e46610c8f8563037eb3c4b.r2.cloudflarestorage.com"
    final = f"https://{host}/10.1371/journal.pone.0293418/3/pone.0293418.e012.PNG"
    assert same_media(requested, final)
    assert not same_media(requested, final.replace("e012", "e013"))
    assert not same_media(
        requested, final.replace("journal.pone.0293418", "journal.pone.0293419")
    )
    assert not same_media(
        requested, final.replace(host, "other.r2.cloudflarestorage.com")
    )
    assert not same_media(requested, final.replace("/3/", "/"))
