"""Original publisher links remain usable without changing body discovery."""

import json
from urllib.parse import parse_qs, urljoin, urlsplit

import pytest
from bs4 import BeautifulSoup

from paper_fetch.providers import (
    _elsevier_html,
    _iop_html,
    royalsocietypublishing,
)
from paper_fetch.providers._definitions import PROVIDER_DEFINITIONS
from paper_fetch.providers._ieee_supplementary import (
    _supplementary_assets_from_ieee_multimedia_payload,
)
from paper_fetch.providers._registry import browser_asset_policy
from paper_fetch.providers.browser_workflow.asset_download import (
    plan_browser_asset_download,
)
from paper_fetch.runtime import RuntimeContext
from tests.golden_criteria import golden_criteria_asset, golden_criteria_sample_for_doi
from tests.provider_benchmark_samples import provider_benchmark_sample
from tests.support.acquired_article_assets import CLIENTS


@pytest.mark.parametrize(
    "provider",
    sorted(
        provider
        for provider in PROVIDER_DEFINITIONS
        if provider not in {"ieee", "iop"}
        and browser_asset_policy(provider).click_supplements
    ),
)
def test_real_article_supplement_href_and_body_scope(provider, tmp_path):
    sample = provider_benchmark_sample(provider)
    doi, source_url = sample.doi, sample.landing_url
    if provider == "cambridge":
        doi = "10.1017/s030500092400045x"
        source_url = golden_criteria_sample_for_doi(doi)["source_url"]
    elif provider == "science":
        doi = "10.1126/sciadv.adl6155"
        source_url = "https://www.science.org/doi/full/" + doi
    elif provider == "mdpi":
        doi = "10.3390/s23010001"
        source_url = "https://www.mdpi.com/1424-8220/23/1/1"
    elif provider == "elsevier":
        doi = "10.1016/j.ecolind.2024.112140"
        source_url = (
            "https://www.sciencedirect.com/science/article/pii/S1470160X24005971"
        )
    elif provider == "annualreviews":
        doi = "10.1146/annurev-neuro-062111-150343"
        source_url = "https://www.annualreviews.org/content/journals/" + doi
    raw = golden_criteria_asset(
        doi, "sciencedirect.html" if provider == "elsevier" else "original.html"
    ).read_text()
    if provider == "elsevier":
        from paper_fetch.extraction.html.assets import filter_assets_for_profile

        _, extraction = _elsevier_html.extract_markdown(
            raw, source_url, metadata={"doi": doi}
        )
        all_assets = extraction["extracted_assets"]
        body_assets = filter_assets_for_profile(all_assets, asset_profile="body")
    else:
        client_class = (
            royalsocietypublishing.RoyalsocietypublishingClient
            if provider == "royalsocietypublishing"
            else CLIENTS[provider]
        )
        client = client_class(None, {})
        _, extraction = client.extract_markdown(raw, source_url, metadata={"doi": doi})

        def plan(profile):
            return plan_browser_asset_download(
                article_id=doi,
                output_dir=tmp_path,
                client=client,
                asset_profile=profile,
                assets=extraction["extracted_assets"],
            )

        all_plan, body_plan = plan("all"), plan("body")
        all_assets = all_plan.body_assets + all_plan.supplementary_assets
        body_assets = body_plan.body_assets
        assert not body_plan.supplementary_assets
    supplements = [asset for asset in all_assets if asset["kind"] == "supplementary"]
    assert body_assets == [
        asset for asset in all_assets if asset["kind"] != "supplementary"
    ]
    hrefs = {node.get("href") for node in BeautifulSoup(raw, "lxml").select("a[href]")}
    for asset in supplements:
        assert asset["source_href"] in hrefs
        assert asset["source_page_url"] == source_url
        if provider == "mdpi":
            assert urlsplit(urljoin(source_url, asset["source_href"])).path == (
                urlsplit(source_url).path + "/s1"
            )
        elif provider == "ams":
            control = urlsplit(urljoin(source_url, asset["source_href"]))
            stable = {
                urljoin(source_url, href)
                for href in hrefs
                if not urlsplit(href).query
                and urlsplit(urljoin(source_url, href)).netloc == control.netloc
                and urlsplit(urljoin(source_url, href)).path.replace("//", "/")
                == control.path.replace("//", "/")
            }
            assert stable == {asset["url"]}
        else:
            assert urljoin(source_url, asset["source_href"]) == asset["url"]
    if provider in {
        "mdpi",
        "annualreviews",
        "rsc",
        "science",
        "wiley",
        "elsevier",
        "cambridge",
    }:
        assert supplements, "Known captured article must retain its attachments"


def test_real_ieee_multimedia_retains_filename_and_click_page():
    doi = "10.1109/RITA.2026.3668995"
    payload = json.loads(golden_criteria_asset(doi, "multimedia.json").read_text())
    source = "https://ieeexplore.ieee.org/document/11417163/"
    assets = _supplementary_assets_from_ieee_multimedia_payload(payload, source)
    assert assets
    for asset in assets:
        assert asset["source_page_url"] == source
        assert asset["source_href"] == asset["url"]
        assert any(
            item.get("fileName") == asset.get("filename_hint")
            for item in payload["multimedia"]
        )


def test_real_iop_directory_retains_attachment_id_and_original_link():
    doi = "10.1088/1748-9326/ab7d02"
    source = "https://iopscience.iop.org/article/" + doi + "/data"
    raw = golden_criteria_asset(
        doi, "acquisition/network-repair/supplementary-index.html"
    ).read_text()
    assets = _iop_html.extract_supplementary_data_assets(raw, source, expected_doi=doi)
    assert assets
    soup = BeautifulSoup(raw, "lxml")
    for asset in assets:
        anchor = soup.find(id=asset["source_ref"])
        assert anchor is not None
        assert anchor.get("href") == asset["source_href"]
        assert asset["source_page_url"] == source


@pytest.mark.parametrize(
    ("provider", "files"),
    [
        ("science", ["sciadv.adl6155_sm.pdf"]),
        ("wiley", ["gcb16414-sup-0001-FigureS1.docx"]),
        ("mdpi", ["s1"]),
        ("pnas", ["pnas.2322622121.sapp.pdf", "pnas.2322622121.sd01.xlsx"]),
        (
            "annualreviews",
            [
                "ne36_schiller_supmat.pdf",
                *(f"schiller_video{i}.mpg" for i in range(1, 5)),
            ],
        ),
        ("acs", ["ao4c03987_si_001"]),
        ("aip", ["125205_1_epaps"]),
        ("royalsocietypublishing", ["rsos150470supp1"]),
        ("rsc", ["d5gc03562g1_suppl"]),
        ("cambridge", ["S030500092400045Xsup001.docx"]),
        ("tandf", ["tgrs_a_2667034_sm1980.docx"]),
        ("ams", ["10.1175_JCLI-D-23-0738.s1.pdf"]),
    ],
)
def test_independent_supplementary_scope_replays_publisher_material_links(
    provider, files
):
    from paper_fetch.extraction.html._metadata import parse_html_metadata
    from paper_fetch.providers.supplementary import _html_assets, _material_inputs

    sample = provider_benchmark_sample(provider)
    doi, url = sample.doi, sample.landing_url
    if provider == "cambridge":
        doi = "10.1017/s030500092400045x"
        url = golden_criteria_sample_for_doi(doi)["source_url"]
    elif provider == "science":
        doi, url = (
            "10.1126/sciadv.adl6155",
            "https://www.science.org/doi/full/10.1126/sciadv.adl6155",
        )
    elif provider == "mdpi":
        doi, url = "10.3390/s23010001", "https://www.mdpi.com/1424-8220/23/1/1"
    elif provider == "pnas":
        doi = "10.1073/pnas.2322622121"
        url = "https://www.pnas.org/doi/full/" + doi
    elif provider == "annualreviews":
        doi = "10.1146/annurev-neuro-062111-150343"
        url = "https://www.annualreviews.org/content/journals/" + doi
    elif provider == "royalsocietypublishing":
        doi = "10.1098/rsos.150470"
        url = "https://royalsocietypublishing.org/doi/" + doi
    html = golden_criteria_asset(doi, "original.html").read_text()
    assets, failures = _html_assets(_material_inputs(html, url), provider)
    assert not failures
    names = []
    for asset in assets:
        target = urlsplit(asset["url"])
        names.append(
            parse_qs(target.query).get(
                "file", [target.path.rstrip("/").rsplit("/", 1)[-1]]
            )[0]
        )
    assert sorted(names) == sorted(files)
    if provider == "pnas":
        assert sorted(asset["filename_hint"] for asset in assets) == sorted(files)
    assert all(
        asset.get("kind") == "supplementary" or asset.get("section") == "supplementary"
        for asset in assets
    )
    pdf_url = parse_html_metadata(html, url).get("citation_pdf_url")
    assert not pdf_url or all(asset.get("url") != pdf_url for asset in assets)
    source_links = {
        urljoin(url, str(a.get("href")))
        for a in BeautifulSoup(html, "lxml").select("a[href]")
    }
    for asset in assets:
        assert any(
            asset.get(field) in source_links
            for field in ("url", "download_url", "original_url")
        )


def test_independent_iop_index_expands_only_declared_directory_files(monkeypatch):
    from types import SimpleNamespace

    from paper_fetch.providers import supplementary
    from tests.support.iop_provider import (
        _FakeIopSupplementaryIndexFetcher,
        _iop_supplementary_test_deps,
    )

    doi = "10.1088/1748-9326/ab7d02"
    page = "https://iopscience.iop.org/article/" + doi
    directory = page + "/data"
    index = _FakeIopSupplementaryIndexFetcher(
        {
            "body": golden_criteria_asset(
                doi, "acquisition/network-repair/supplementary-index.html"
            ).read_bytes(),
            "url": directory,
            "status_code": 200,
            "headers": {"content-type": "text/html"},
        }
    )
    client = CLIENTS["iop"](None, {}, deps=_iop_supplementary_test_deps(index))
    monkeypatch.setattr(
        supplementary,
        "_fetch_browser_index",
        lambda *args, **kwargs: SimpleNamespace(
            html=golden_criteria_asset(doi, "original.html").read_text(),
            browser_context_seed={},
            final_url=page,
        ),
    )
    with RuntimeContext(env={}) as context:
        raw = supplementary._browser_index(client, doi, {"doi": doi}, context)
    assert [call[0] for call in index.calls] == [directory]
    assert not raw.content.diagnostics["supplementary_discovery_failures"]
    assert [
        (a["source_page_url"], a["source_ref"], a["filename_hint"])
        for a in raw.content.extracted_assets
    ] == [(directory, "supp1", "ERL_15_5_054014_suppdata.pdf")]


def test_independent_springer_scope_keeps_extended_and_source_data():
    from paper_fetch.extraction.html.landing import build_landing_html_result
    from paper_fetch.providers._springer_supplementary import inspect_springer_landing
    from paper_fetch.providers.springer import SpringerClient

    doi = "10.1038/s41561-022-00912-7"
    url = "https://www.nature.com/articles/s41561-022-00912-7"
    landing = build_landing_html_result(
        dict(
            url=url,
            body=golden_criteria_asset(doi, "original.html").read_bytes(),
            status_code=200,
            headers={"content-type": "text/html"},
        ),
        current_url=url,
    )
    with RuntimeContext(env={}) as context:
        payload = inspect_springer_landing(
            SpringerClient(None, {}), {"doi": doi}, landing, context
        )
    assets = payload.content.extracted_assets
    assert any(asset.get("asset_kind") == "source_data" for asset in assets)
    assert any("Extended Data" in asset.get("heading", "") for asset in assets)
    assert all(
        asset.get("kind") == "supplementary" or asset.get("section") == "supplementary"
        for asset in assets
    )
