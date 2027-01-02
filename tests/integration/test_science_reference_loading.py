"""Offline browser contract for the publisher's bibliography readiness."""

import pytest
from bs4 import BeautifulSoup

from paper_fetch.providers._science_html import (
    prepare_browser_page,
    reference_payload,
)


@pytest.fixture
def science_page(monkeypatch):
    from tests.support.offline_chromium import prepared_browser

    with prepared_browser(monkeypatch) as browser:
        context = browser.new_context()
        yield context.new_page()
        context.close()


@pytest.mark.browser
def test_science_reads_clamped_bibliography_without_clicking(science_page):
    from tests.golden_criteria import golden_criteria_asset

    doi = "10.1126/science.adp0212"
    source = golden_criteria_asset(doi, "original.html")
    bibliography = BeautifulSoup(source.read_bytes(), "lxml").select_one(
        "#bibliography"
    )
    entries = bibliography.select(
        '#bibliography-collapsible-text[data-method="clamp"] .citations[id]'
    )
    assert [entry["id"] for entry in entries] == [f"R{i}" for i in range(1, 62)]
    science_page.set_content(str(bibliography))
    button = science_page.locator(
        'button[aria-controls="bibliography-collapsible-text"]'
    )
    assert button.is_visible()
    button.evaluate("""node => {
        window.referenceClicks = 0;
        node.addEventListener('click', () => window.referenceClicks++);
    }""")

    result = prepare_browser_page(science_page, timeout_ms=1000)
    assert not result["timed_out"]
    assert science_page.evaluate("window.referenceClicks") == 0
    assert result["extractable_references_after"] == len(entries)
    extracted = reference_payload(
        BeautifulSoup(science_page.content(), "lxml"),
        f"https://www.science.org/doi/{doi}",
    )
    assert len(extracted["references"]) == len(entries)


@pytest.mark.browser
@pytest.mark.parametrize("bibliography_delay", [0, 300])
def test_science_waits_for_growing_unstable_bibliography(
    science_page, bibliography_delay
):
    # The list moves continuously, so Playwright's stable-position scroll cannot
    # finish. Reference batches start only after the native scroll is requested.
    html = """
        <style>
            @keyframes moving { from { transform: translateY(0); }
                                to { transform: translateY(100px); } }
            #bibliography { animation: moving 0.5s infinite alternate linear; }
            .citations { height: 150px; }
        </style>
        <article><p>Ready body <a role="doc-biblioref" href="#R3">3</a>
        <a data-xml-rid="R4" href="#ignored">4</a>
        <a data-xml-rid="fig1">Figure</a>.</p></article>
        <div style="height: 3000px"></div>
        <script>
            window.scrollRequests = 0;
            const nativeScroll = Element.prototype.scrollIntoView;
            Element.prototype.scrollIntoView = function() {
                window.scrollRequests++;
                nativeScroll.call(this);
                let nextReference = 2;
                const timer = setInterval(() => {
                    this.insertAdjacentHTML('beforeend',
                        `<div class="biblioentry"><div class="citations" id="R${nextReference}">
                            <div class="citation-content">Study ${nextReference}</div>
                        </div></div>`);
                    if (++nextReference > 4) clearInterval(timer);
                }, 200);
            };
            function insertBibliography() {
                document.body.insertAdjacentHTML('beforeend',
                    '<section id="bibliography"><div class="biblioentry"><div class="citations" id="R1">'
                    + '<div class="citation-content">Study 1</div></div></div></section>');
            }
        </script>
    """
    page = science_page
    markup, script = html.split("<script>", 1)
    page.set_content(markup)
    setup = script.split("</script>", 1)[0]
    page.evaluate(
        "delay => {"
        + setup
        + "if (delay) setTimeout(insertBibliography, delay); else insertBibliography();}",
        bibliography_delay,
    )
    preparation = prepare_browser_page(page, timeout_ms=3000)
    assert {
        key: preparation[key]
        for key in (
            "references_before",
            "references_after",
            "missing_reference_targets",
            "timed_out",
        )
    } == {
        "references_before": 0 if bibliography_delay else 1,
        "references_after": 4,
        "missing_reference_targets": [],
        "timed_out": False,
    }
    assert page.evaluate("window.scrollRequests") == 1


@pytest.mark.browser
@pytest.mark.parametrize("load_text", [True, False])
def test_science_ids_and_noise_links_arrive_before_reference_text(
    science_page, load_text
):
    page = science_page
    page.set_content(
        '<p><a role="doc-biblioref" href="#R71">71</a></p><section id="bibliography"><div class="biblioentry"><div class="citations" id="R71"><div class="citation-content"><span class="citation-links">Crossref</span></div></div></div></section>'
    )
    if load_text:
        page.evaluate(
            """() => { setTimeout(() => document.querySelector('.citation-content').textContent = 'Actual study (2026)', 400); }"""
        )
    result = prepare_browser_page(page, timeout_ms=5000 if load_text else 500)
    extraction = reference_payload(
        BeautifulSoup(page.content(), "lxml"), "https://www.science.org/doi/example"
    )
    assert result["references_before"] == 1
    assert result["extractable_references_before"] == 0
    assert result["extractable_references_after"] == int(load_text)
    assert result["empty_reference_ids"] == ([] if load_text else ["R71"])
    assert result["missing_reference_targets"] == ([] if load_text else ["R71"])
    assert result["timed_out"] is (not load_text)
    assert len(extraction.get("references", [])) == int(load_text)


@pytest.mark.browser
def test_browser_extracts_mixed_templates_and_skips_empty_leading_citation(
    science_page,
):
    science_page.set_content("""
        <a role="doc-biblioref" href="#R1">1</a>
        <a role="doc-biblioref" href="#R2">2</a>
        <section id="bibliography">
          <div class="biblioentry"><div class="citations" id="R1">
            <div class="citation-content"></div><div class="citation-content">First study</div>
          </div></div>
          <div role="listitem" data-has="label"><div class="citations" id="R2">
            <div class="citation-content">Second study</div>
          </div></div>
        </section>""")
    result = prepare_browser_page(science_page, timeout_ms=0)
    extraction = reference_payload(
        BeautifulSoup(science_page.content(), "lxml"), science_page.url
    )
    assert result["extractable_references_after"] == len(extraction["references"]) == 2
    assert not result["timed_out"]
    assert not result["missing_reference_targets"]
