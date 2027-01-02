from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from paper_fetch import config
from paper_fetch.http import diagnostic_url_payload
from paper_fetch.providers import wiley as wiley_provider
from paper_fetch.providers._pdf_common import PdfFetchFailure, PdfFetchResult
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.browser_runtime import api as browser_api
from paper_fetch.providers.browser_runtime import types as browser_types
from paper_fetch.providers.browser_workflow.bootstrap import bootstrap_browser_workflow
from paper_fetch.providers.browser_workflow.profile import (
    BrowserWorkflowBootstrapResult,
)
from paper_fetch.providers.browser_workflow.shared import default_browser_workflow_deps
from paper_fetch.runtime import RuntimeContext


def test_wiley_batch_tdm_preference_is_scoped_and_expires(monkeypatch, tmp_path):
    doi = "10.1029/2023jd040418"
    initial_host = "agupubs.onlinelibrary.wiley.com"
    alternate_host = "onlinelibrary.wiley.com"
    now = 500.0
    history = []
    html_works = False
    tdm_works = True

    def html(client, doi, metadata, *, runtime_config=None, **kwargs):
        history.append("html")
        candidates = client.html_candidates(doi, metadata)
        result = BrowserWorkflowBootstrapResult(
            doi,
            runtime_config
            or browser_api.load_runtime_config(client.env, provider="wiley", doi=doi),
            metadata["landing_page_url"],
            candidates,
            [],
        )
        if html_works:
            result.html_payload = RawFulltextPayload(
                "wiley",
                ProviderContent(
                    route_kind="html",
                    source_url=candidates[0],
                    content_type="text/html",
                    body=f'<meta name="citation_doi" content="{doi}">'.encode(),
                ),
            )
        else:
            result.html_failure_reason = "browser_connect_timeout"
            result.html_failure_diagnostics = {
                "trace": {
                    "candidates": [
                        {
                            **diagnostic_url_payload(candidates[0]),
                            "navigation_timed_out": True,
                        },
                    ]
                }
            }
        return result

    def tdm(_transport, *, api_url, **kwargs):
        history.append("tdm")
        if not tdm_works:
            raise PdfFetchFailure("pdf_download_failed", "TDM unavailable")
        return PdfFetchResult(api_url, api_url, b"%PDF-1.7", f"DOI: {doi}\n")

    def browser_pdf(**kwargs):
        history.append("browser_pdf")
        url = f"https://{initial_host}/doi/pdf/{doi}"
        return RawFulltextPayload(
            "wiley",
            ProviderContent(
                route_kind="pdf_fallback",
                source_url=url,
                content_type="application/pdf",
                body=b"%PDF-1.7",
                markdown_text=f"DOI: {doi}\n",
            ),
        )

    monkeypatch.setattr(wiley_provider, "_fetch_wiley_tdm_pdf_result", tdm)
    monkeypatch.setattr(wiley_provider, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(
        "paper_fetch.providers.browser_workflow.bootstrap.bootstrap_browser_workflow",
        html,
    )
    monkeypatch.setattr(
        "paper_fetch.providers.browser_workflow.pdf_fallback.fetch_seeded_browser_pdf_payload",
        browser_pdf,
    )
    env = {
        config.XDG_DATA_HOME_ENV_VAR: str(tmp_path),
        wiley_provider.WILEY_TDM_CLIENT_TOKEN_ENV_VAR: "test-token",
    }
    timeouts = {}

    def fetch(host=initial_host, *, assets="none", in_batch=True, **extra_env):
        history.clear()
        client = wiley_provider.WileyClient(transport=None, env={**env, **extra_env})
        with RuntimeContext(env=client.env, asset_profile=assets) as context:
            if in_batch:
                from paper_fetch.runtime import BatchProviderState

                context.batch_providers = BatchProviderState(timeouts)
            return client.fetch_raw_fulltext(
                doi,
                {"doi": doi, "landing_page_url": f"https://{host}/doi/full/{doi}"},
                context=context,
            )

    fetch()
    assert history == ["html", "tdm"]
    result = fetch()
    assert history == ["tdm"]
    assert not any(event.route in {"html", "browser_html"} for event in result.trace)
    fetch(alternate_host)
    assert history == ["html", "tdm"]
    fetch(**{config.BROWSER_PROFILE_DIR_ENV_VAR: str(tmp_path / "different-profile")})
    assert history == ["html", "tdm"]
    fetch(in_batch=False)
    assert history == ["html", "tdm"]
    fetch(assets="body")
    assert history == ["html", "tdm"]

    tdm_works = False
    html_works = True
    result = fetch()
    assert history == ["tdm", "html"]
    assert [
        (event.route, event.outcome) for event in result.trace if event.attempt_id
    ] == [
        ("tdm_pdf", "fail"),
        ("browser_html", "ok"),
    ]
    html_works = False
    fetch()
    assert history == ["tdm", "html", "browser_pdf"]
    now += 60
    html_works = True
    fetch()
    assert history == ["html"]


def test_wiley_browser_workflow_does_not_force_default_http_user_agent(
    tmp_path: Path,
) -> None:
    captured: dict[str, object] = {}

    def fake_fetch_html_with_browser(_candidate_urls, *, config, **_kwargs):
        captured["browser_user_agent"] = config.user_agent
        raise browser_types.BrowserRuntimeFailure("forced_stop", "stop")

    deps = replace(
        default_browser_workflow_deps(),
        ensure_runtime_ready=lambda _runtime: None,
        fetch_html_with_browser=fake_fetch_html_with_browser,
    )
    env = {
        config.XDG_DATA_HOME_ENV_VAR: str(tmp_path),
    }
    client = wiley_provider.WileyClient(transport=None, env=env, deps=deps)

    result = bootstrap_browser_workflow(
        client,
        "10.1029/2023JD040418",
        {
            "doi": "10.1029/2023JD040418",
            "landing_page_url": "https://agupubs.onlinelibrary.wiley.com/doi/full/10.1029/2023JD040418",
        },
        allow_runtime_failure=True,
        context=RuntimeContext(env=env),
    )

    assert result.html_failure_reason == "forced_stop"
    assert captured["browser_user_agent"] is None


def test_wiley_chromium_workflow_ignores_explicit_browser_user_agent(
    tmp_path: Path,
) -> None:
    captured: dict[str, object] = {}
    chrome_user_agent = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36"
    )

    def fake_fetch_html_with_browser(_candidate_urls, *, config, **_kwargs):
        captured["browser_user_agent"] = config.user_agent
        raise browser_types.BrowserRuntimeFailure("forced_stop", "stop")

    deps = replace(
        default_browser_workflow_deps(),
        ensure_runtime_ready=lambda _runtime: None,
        fetch_html_with_browser=fake_fetch_html_with_browser,
    )
    env = {
        config.XDG_DATA_HOME_ENV_VAR: str(tmp_path),
        config.BROWSER_USER_AGENT_ENV_VAR: chrome_user_agent,
    }
    client = wiley_provider.WileyClient(transport=None, env=env, deps=deps)

    bootstrap_browser_workflow(
        client,
        "10.1029/2023JD040418",
        {
            "doi": "10.1029/2023JD040418",
            "landing_page_url": "https://agupubs.onlinelibrary.wiley.com/doi/full/10.1029/2023JD040418",
        },
        allow_runtime_failure=True,
        context=RuntimeContext(env=env),
    )

    assert captured["browser_user_agent"] is None


def test_constructed_wiley_file_rows_keep_their_own_descriptions():
    """Constructed fallback panels use the same boundaries as the full section."""
    from paper_fetch.providers.supplementary import _html_assets, _material_inputs
    from tests.support.browser_assets import asset_fragment_page

    url = "https://onlinelibrary.wiley.com/doi/10.1111/example"
    source = asset_fragment_page(
        "wiley",
        """<article>
        <p><a href="/action/downloadSupplement?file=article.csv">Article link</a></p>
        <section data-suppl="/doi/suppl/10.1111/example"><h2>Supporting Information</h2>
          <table class="support-info__table"><tbody>
            <tr><td headers="article-filename">
              <a href="/action/downloadSupplement?file=first.docx">First</a></td>
              <td headers="article-description"><p><b>Fig S1.</b></p><p>CO<sub>2</sub></p></td></tr>
            <tr><td headers="article-filename">
              <a href="/action/downloadSupplement?filename=second.pdf">Second</a></td>
              <td headers="article-description">Data S1</td></tr>
          </tbody></table>
        </section>
        <div class="accordion__content" role="region" aria-labelledby="support-information-section">
          <a href="/cms/asset/files/example-sup-0003-data.zip">Third</a>
          <p><a href="/cms/asset/files/example-fig-0003.png">Figure link</a></p>
        </div>
        </article>""",
    )
    index, failures = _html_assets(_material_inputs(source, url), "wiley")
    assert not failures
    _, extracted = wiley_provider.WileyClient(None, {}).extract_markdown(
        source, url, metadata={"doi": "10.1111/example"}
    )
    for assets in (index, extracted["extracted_assets"]):
        assert [row["kind"] for row in assets] == ["supplementary"] * 3
        assert [row["heading"] for row in assets] == ["First", "Second", "Third"]
        assert [row["filename_hint"] for row in assets[:2]] == [
            "first.docx",
            "second.pdf",
        ]
        assert [row["caption"] for row in assets[:2]] == [
            "**Fig S1.**\nCO<sub>2</sub>",
            "Data S1",
        ]
    sections = extracted["body_sections"]
    supplements = "\n".join(s.text for s in sections if s.kind == "supplementary")
    assert (
        supplements.index("First")
        < supplements.index("Second")
        < supplements.index("Third")
    )
    assert "Figure link" in supplements
    assert any("Article link" in s.text for s in sections if s.kind == "body")


def test_constructed_wiley_citation_pairs_title_and_printed_year():
    """Constructed citation fields model different Wiley bibliography entries."""
    from tests.support.browser_assets import asset_fragment_page

    source = asset_fragment_page(
        "wiley",
        """<article><section class="article-section__references"><ul>
        <li data-bib-id="r1"><span class="bullet">7</span>
          <span class="chapterTitle">Ocean CO<sub>2</sub></span> in
          <i class="bookTitle">Climate</i> <span class="pubYear">2015b</span>
          <div class="extra-links">Find articles (2025)</div></li>
        <li data-bib-id="r2"><span class="otherTitle">Record 1</span>
          <span class="otherTitle">Record 2</span> (2017)</li>
        </ul></section></article>""",
    )
    _, fields = wiley_provider.WileyClient(None, {}).extract_markdown(
        source,
        "https://onlinelibrary.wiley.com/doi/10.1111/example",
        metadata={"doi": "10.1111/example"},
    )
    first, second = fields["references"]
    assert (first["title"], first["year"], first["label"]) == (
        "Ocean CO2",
        "2015b",
        "7",
    )
    assert "CO<sub>2</sub>" in first["raw"] and "*Climate*" in first["raw"]
    assert "Find articles" not in first["raw"]
    assert (second["title"], second["year"]) == (None, "2017")
    assert "Record 1" in second["raw"] and "Record 2" in second["raw"]


def test_constructed_wiley_manuscript_icon_requires_its_own_article_link():
    """Constructed variants of the Information tab's author manuscript control."""
    from tests.support.browser_assets import asset_fragment_page

    base = "https://onlinelibrary.wiley.com"
    src = "/products/pericles/releasedAssets/images/chorus-badge-"
    source = asset_fragment_page(
        "wiley",
        f"""<article><section class="article-section__full"></section>
        <div id="pane-pcw-details"><section class="info-tab-wrapper">
          <section class="details"><h3>Details</h3>
          <ul class="cross-mark">
            <li><div class="manuscript">
              <img class="manuscript-img" src="{src}1.svg">
              <a href="/doi/am-pdf/10.1111/example">This manuscript</a>
            </div></li>
            <li><div class="manuscript">
              <img class="manuscript-img" src="{src}2.svg" alt="Manuscript diagram">
              <a href="/doi/am-pdf/10.1111/example">Annotated manuscript</a>
            </div></li>
            <li><div class="manuscript">
              <img class="manuscript-img" src="{src}3.svg">
              <a href="/doi/am-pdf/10.1111/other">Related manuscript</a>
            </div></li>
          </ul>
          </section>
        </section></div></article>""",
    )
    markdown, extracted = wiley_provider.WileyClient(None, {}).extract_markdown(
        source, f"{base}/doi/10.1111/example", metadata={"doi": "10.1111/example"}
    )
    assert [a["url"] for a in extracted["extracted_assets"]] == [
        f"{base}{src}2.svg",
        f"{base}{src}3.svg",
    ]
    assert f"{src}1.svg" not in markdown
    assert extracted["extracted_assets"][0]["source_alt"] == "Manuscript diagram"
    assert f"{base}{src}2.svg" in markdown and f"{base}{src}3.svg" in markdown
    assert f"[This manuscript]({base}/doi/am-pdf/10.1111/example)" in markdown
    assert f"[Related manuscript]({base}/doi/am-pdf/10.1111/other)" in markdown


def test_wiley_original_document_pairs_only_identical_supporting_rows():
    from paper_fetch.providers._wiley_html import _prepare_source_objects
    from paper_fetch.providers.supplementary import _material_inputs

    doi = "10.1111/example"
    url = "https://onlinelibrary.wiley.com/doi/" + doi
    page = f"""<meta name="citation_doi" content="{doi}"><article class="article__body">
    <table class="support-info__table">
      <tr><td headers="article-filename"><a href="/action/downloadSupplement?file=a.pdf">a.pdf</a></td>
        <td headers="article-description">Data</td></tr>
      <tr><td headers="article-filename"><a href="/action/downloadSupplement?file=b.pdf">b.pdf</a></td>
        <td headers="article-description">Notes</td></tr>
    </table></article>"""
    inputs = _material_inputs(page, url)
    inputs.add_resource(
        "main-document.html", page.replace("Notes", "Other").encode(), url, "html"
    )
    sources = inputs.sources
    with sources.extract("wiley", doi, "browser_html") as registry:
        from copy import deepcopy

        _prepare_source_objects(deepcopy(sources.roots["primary"].article), url)
    first, second = sources.attachments["subresources/main-document.html"]
    assert first.equivalent_to == sources.attachments["primary"][0].source
    assert second.equivalent_to is None
    assert [[o.role for o in obj.origins] for obj in registry.objects.values()] == [
        ["definition", "reference"],
        ["definition"],
    ]


def test_summary_list_markers_and_inline_content_survive_once():
    from tests.support.silverchair import build_html_payload
    from tests.support.verification.source_audit import audit_source

    doi = "10.1111/example"
    url = "https://onlinelibrary.wiley.com/doi/full/" + doi
    client = wiley_provider.WileyClient(None, {})
    meta = {"doi": doi, "title": "Plants"}
    prose = "We measured leaf water potential across the populations. " * 15

    def issues(payload, article):
        return [
            i
            for i in audit_source(payload.content, article)["checks"]["issues"]
            if i["target"] == "metadata.abstract" or "/list[" in i["target"]
        ]

    for tag, marker, expected in (
        ("ul", '<span class="number">•  </span>', "- Wood.\n- *Leaf*<sub>S</sub>."),
        ("ol", "", "1. Wood.\n2. *Leaf*<sub>S</sub>."),
    ):
        html = f"""<main><article class="article__body"><div class="abstract-group">
        <section class="article-section__abstract"><h2>Summary</h2>
        <div class="article-section__content"><{tag} class="rlist hanging">
        <li>{marker}<p>Wood.</p></li><li>{marker}<p><i>Leaf</i><sub>S</sub>.</p></li>
        </{tag}></div></section></div>
        <section class="article-section__full"><h2>Methods</h2><p>{prose}</p>
        <ul class="rlist hanging"><li><span class="number">b</span><p>Note.</p></li></ul>
        </section></article></main>"""
        payload = build_html_payload(client, html, url, meta)
        article = client.to_article_model(meta, payload)
        body = article.to_ai_markdown(max_tokens="full_text")
        assert article.metadata.abstract == expected and body.count(expected) == 1
        assert "- b" in body

        assert not issues(payload, article)
        article.metadata.abstract = expected.replace("Wood.", "• Wood.")
        assert issues(payload, article)
