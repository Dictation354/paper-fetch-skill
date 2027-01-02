"""F01, F10, F14 and F18. Freeze the source before mutating inventory or files."""

from dataclasses import replace

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.attachment_ledger import discover_attachments
from paper_fetch.extraction.source_ledger import Resource, register
from paper_fetch.models.objects import ObjectOrigin, PaperObject, Representation
from paper_fetch.models.segments import SourceRef
from paper_fetch.xml_security import parse_xml
from tests.support.verification.attachment_fidelity import (
    check_attachment_sources,
    check_attachments,
)
from tests.support.verification.fidelity import Checks, summarize

URL = "https://publisher.example/study"
CSV = '<div data-test="supp-item" id="MOESM3"><a data-test="supp-info-link" href="/source.csv">Source Data Fig. 1</a></div>'
MOVIE = """<section id="supplementary-materials"><video poster="/poster.jpg"></video>
<a download="s1.mp4" href="/doi/suppl/10.1111/example/suppl_file/s1.mp4">Download</a>
<a href="https://repository.example/data.pdf">Supplementary references</a></section>"""


def entries(html, provider="springer"):
    return discover_attachments(
        BeautifulSoup(html, "html.parser"), provider=provider, source_url=URL
    )


def material(path, *, kind="attachment", resource_id="primary", **locator):
    # Handwritten origin and locator constraints from the unmodified fixture.
    ref = SourceRef(resource_id, path, kind)
    return PaperObject(
        path,
        kind,
        "supplementary",
        path,
        0,
        None,
        None,
        None,
        False,
        origins=(ObjectOrigin(ref, "supplementary", None, "definition"),),
        representations=[
            Representation(
                "file",
                "attachment_file",
                locator,
                "not_applicable",
                None,
                "not_requested",
            )
        ],
    )


def review(expected, registered, *, requested=True, **kw):
    checks = Checks()
    ledger = check_attachments(
        checks,
        expected,
        registered=registered,
        requested=requested,
        discovery_complete=True,
        **kw,
    )
    return checks, ledger


def test_springer_supplement_and_inline_link_keep_separate_source_positions():
    source = Resource(
        "primary",
        "html",
        b'<article><p><a href="/notes.txt">Related notes</a></p>'
        b'<h3 class="c-article-supplementary__title">'
        b'<a data-test="supp-info-link" href="/notes.txt">Supplementary notes</a>'
        b"</h3></article>",
        URL,
    )
    root = source.parse()
    first, second = register(source, root).entries
    assert first.source.role == second.source.role == "link"
    assert first.target == second.target == "https://publisher.example/notes.txt"
    assert first.source.node_path != second.source.node_path
    controls = discover_attachments(root, provider="springer", source_url=URL)
    (control,) = controls
    assert control.source.node_path == second.source.node_path
    assert control.source.role == "attachment"
    assert second.target in control.targets
    checks = Checks()
    assert not check_attachment_sources(
        checks, root=root, provider="springer", source_url=URL, entries=[]
    )
    assert checks.codes("G1") == ("source_entry_missing",)


@pytest.mark.parametrize(
    ("provider", "markup", "rule"),
    [
        (
            "science",
            '<div class="core-supplementary-material">'
            '<a href="/doi/suppl/10.1111/paper/suppl_file/data.zip">Data</a></div>',
            "atypon.supplementary",
        ),
        (
            "pnas",
            '<div class="core-supplementary-materials">'
            '<a href="/doi/suppl/10.1111/paper/suppl_file/data.zip">Data</a></div>',
            "atypon.supplementary",
        ),
        (
            "elsevier",
            '<div class="e-component"><a download href="/data.zip">Data</a></div>',
            "elsevier.component",
        ),
        (
            "oxfordacademic",
            '<div class="dataSuppLink"><a href="/data.zip">Data</a></div>',
            "silverchair.control",
        ),
    ],
)
def test_attachment_container_is_interpreted_only_by_its_template(
    provider, markup, rule
):
    (control,) = entries(markup, provider)
    assert control.rule == rule
    assert not entries(markup, "springer")


@pytest.mark.parametrize(
    ("provider", "source", "asset"),
    [
        (
            "springer",
            CSV,
            material(
                "/div[1]/a[1]",
                kind="source_data",
                url=URL.removesuffix("study") + "source.csv",
            ),
        ),
        (
            "pnas",
            MOVIE,
            material(
                "/section[1]/a[1]",
                source_href="/doi/suppl/10.1111/example/suppl_file/s1.mp4",
            ),
        ),
    ],
)
def test_f14_dropped_file_entry_blocks_even_if_remaining_list_is_empty(
    provider, source, asset
):
    expected = entries(
        '<article><p>Data availability <a href="/else.csv">Dataset</a></p></article>'
        + source,
        provider,
    )
    assert len(expected) == 1
    checks, ledger = review(expected, [asset])
    assert ledger.discovery_complete and not checks.issues
    result = summarize(checks, scope="supplementary")
    # A verified inventory has no frozen delivery evidence yet.
    assert (result.status, result.coverage_level) == ("degraded", "partial")
    assert result.gates["G1"].status == result.gates["G3"].status == "passed"
    assert result.gates["G5"].status == "failed_to_run" and not checks.checked["G5"]
    assert result.gates["G2"].status == result.gates["G4"].status == "not_applicable"
    checks, ledger = review(expected, [], discovery_status="empty")
    assert not ledger.discovery_complete
    assert "source_entry_missing" in checks.codes("G1")
    assert checks.codes("G3") == ("object_missing",)
    assert checks.codes("G6") == ("discovery_incomplete",)


def test_f18_legacy_bindings_missing_four_assets_do_not_determine_discovery():
    html = (
        "<section><h2>Supplementary information</h2>"
        + "".join(
            f'<a data-test="supp-info-link" href="/item{i}.csv">Source Data Fig. {i}</a>'
            for i in range(1, 6)
        )
        + "</section>"
    )
    expected = entries(html)
    assets = [
        material(f"/section[1]/a[{i}]", kind="source_data", source_href=f"/item{i}.csv")
        for i in range(1, 6)
    ]
    assert not review(expected, assets)[0].issues
    checks, ledger = review(expected, assets[-1:], discovery_status="complete")
    assert [e.state for e in ledger.entries] == ["unresolved_entry"] * 4 + [
        "registered"
    ]
    assert [i.source for i in checks.issues if i.code == "source_entry_missing"] == [
        f"primary:/section[1]/a[{i}]" for i in range(1, 5)
    ]
    assert checks.codes("G6") == ("discovery_incomplete",)


def test_f01_missing_index_is_not_an_empty_file_list():
    index = entries(
        '<a id="supplDataLink" href="/article/10.1111/paper/data">Data</a>', "iop"
    )
    checks, ledger = review(index, [], discovery_status="empty")
    assert (
        "source_entry_missing" in checks.codes("G1") and not ledger.discovery_complete
    )
    details = entries(
        '<div id="supplementarydata"><a id="SM0001" href="/data.pdf">File</a></div>',
        "iop",
    )
    checks, ledger = review(
        index + details,
        [material("/div[1]/a[1]", url="https://publisher.example/data.pdf")],
        available_indices=["https://publisher.example/article/10.1111/paper/data"],
    )
    assert ledger.discovery_complete and not checks.issues
    assert not review(index, [], requested=False)[0].issues


@pytest.mark.parametrize(
    "status,source",
    [
        ("empty", '<p><a href="/repository.zip">Data repository</a></p>'),
        (
            "peer_review_only",
            '<a data-test="supp-info-link" href="/peer.pdf">Peer reviewer reports</a>',
        ),
    ],
)
def test_f14_confirmed_absence_and_peer_review_exclusions(status, source):
    checks, ledger = review(entries(source), [], discovery_status=status)
    assert not checks.issues and ledger.discovery_complete
    if status == "peer_review_only":
        assert ledger.entries[0].state == "excluded_with_evidence"
        assert ledger.entries[0].rule == "springer.peer_review"


def test_f10_independent_same_target_instances_consume_distinct_objects():
    src = entries(CSV + CSV.replace("MOESM3", "MOESM4"))
    assets = [
        material(f"/div[{i}]/a[1]", kind="source_data", source_href="/source.csv")
        for i in (1, 2)
    ]
    assert not review(src, assets)[0].issues
    assert review(src, assets[:1])[0].codes("G3") == ("object_missing",)
    assert "object_binding_unresolved" in review(src, assets[:1] * 2)[0].codes("G3")


def test_f14_xml_fields_and_multimedia_api_keep_independent_source_positions():
    jats = parse_xml("""<article xmlns:xlink="http://www.w3.org/1999/xlink"><back>
    <supplementary-material><caption><ext-link xlink:href="article.pdf"/></caption>
    <media xlink:href="data.xlsx"/><media xlink:href="code.zip"/></supplementary-material></back></article>""")
    source = discover_attachments(jats, provider="plos", source_url=URL)
    assert [s.targets[0] for s in source] == ["data.xlsx", "code.zip"]
    payload = {"multimedia": [{"filePath": "/movie.mp4"}, {"title": "pending"}]}
    assert not discover_attachments(
        payload, provider="innovation", source_url=URL, resource_id="response.json"
    )
    fields = discover_attachments(
        payload,
        provider="ieee",
        source_url=URL,
        resource_id="multimedia.json",
    )
    checks, ledger = review(
        fields,
        [
            material(
                "/multimedia/0",
                resource_id="multimedia.json",
                url="https://publisher.example/movie.mp4",
            )
        ],
    )
    assert "unsupported_media" in checks.codes("G1")
    assert ledger.entries[-1].source.node_path == "/multimedia/1"
    assert not ledger.discovery_complete


def test_f14_multiple_official_elsevier_locators_require_same_source_key():
    root = parse_xml("""<article><object ref="mmc1">https://publisher.example/support.pdf</object>
    <e-component><link locator="mmc1"/></e-component></article>""")
    entries = discover_attachments(root, provider="elsevier", source_url=URL)
    objects = [material("/article[1]/object[1]", source_ref="mmc1")]
    checks, ledger = review(entries, objects)
    assert not checks.issues
    assert [r.state for r in ledger.entries] == ["registered", "merged_duplicate"]
    forged = [entries[0], replace(entries[1], targets=("mmc2",))]
    assert "source_entry_missing" in review(forged, objects)[0].codes("G1")


def test_f14_elsevier_alternative_images_and_accepted_manuscript_are_not_files():
    root = parse_xml("""<article><objects>
      <object ref="si1" type="ALTIMG" category="thumbnail">alt.svg</object>
      <object ref="am" type="AAM-PDF">accepted.pdf</object></objects>
      <attachment><attachment-type>ALTIMG</attachment-type><file-basename>si1</file-basename></attachment>
      <attachment><attachment-type>AAM-PDF</attachment-type><file-basename>am</file-basename></attachment>
      <object ref="si2" type="APPLICATION">si2.pdf</object>
    </article>""")
    materials = discover_attachments(root, provider="elsevier", source_url=URL)
    assert [e.targets[0] for e in materials] == ["si2"]


@pytest.mark.parametrize(
    "provider", ["acs", "aip", "oxfordacademic", "royalsocietypublishing", "rsc"]
)
def test_file_link_without_a_widget_is_a_standalone_control_only_on_its_own_page(
    provider,
):
    landing = '<a href="/article-supplement/1/extra.pdf">Download</a>'
    embedded = (
        '<div class="widget-ArticleDataSupplements"><div class="dataSuppLink">'
        '<a href="/article-supplement/1/data.csv">Dataset</a></div></div>'
    )
    (file,) = entries(landing, provider)
    assert file.rule == "silverchair.standalone"
    assert file.targets[1] == "/article-supplement/1/extra.pdf"
    (control,) = entries(f"<article>{landing}{embedded}</article>", provider)
    assert control.rule == "silverchair.control"
    assert control.targets[1] == "/article-supplement/1/data.csv"


@pytest.mark.parametrize(
    ("provider", "base", "control", "pointer", "css"),
    [
        (
            "ams",
            "https://journals.ametsoc.org/view/journals/a.xml",
            "/supplemental/journals/a.xml/file.zip?state=abc",
            "/supplemental//journals/a.xml/file.zip",
            "inline-supplement",
        ),
        (
            "acs",
            URL,
            "/j/article-supplement/1/pdf/a/",
            "/j/article-supplement/1/pdf/a/",
            "supplementary-material-link",
        ),
    ],
)
def test_f10_explicit_reference_and_single_file_control_share_one_object(
    provider, base, control, pointer, css
):
    source = BeautifulSoup(
        f"""
    <p><a class="{css}" href="{pointer}">See Fig. S1</a></p>
    <p><a class="{css}" href="https://external.example{pointer}">External</a></p>
    <section id="supplementary-materials" class="widget-ArticleDataSupplements">
      <a href="{control}">Download</a>
    </section>""",
        "html.parser",
    )
    expected = discover_attachments(source, provider=provider, source_url=base)
    for href in (control, pointer):
        checks, ledger = review(
            expected, [material("/section[1]/a[1]", source_href=href)]
        )
        assert not checks.issues
        assert [r.state for r in ledger.entries] == ["merged_duplicate", "registered"]


@pytest.mark.parametrize(
    ("provider", "source"),
    [
        ("springer", CSV),
        ("pnas", MOVIE),
        ("science", MOVIE),
        ("iop", '<a id="supplDataLink" href="/article/10.1111/study/data">Data</a>'),
        (
            "wiley",
            '<table class="support-info__table"><tr><td><a href="/action/downloadSupplement?file=data.csv">Data</a></td></tr></table>',
        ),
        ("plos", '<article><supplementary-material href="table.xlsx"/></article>'),
        (
            "elsevier",
            '<document><e-component><link locator="mmc1"/></e-component></document>',
        ),
        ("ieee", {"multimedia": [{"filePath": "/movie.mp4"}]}),
    ],
)
def test_f01_f14_deleting_both_ledger_and_asset_is_detected(provider, source):
    from tests.support.verification.attachment_fidelity import (
        check_attachment_sources,
    )

    if provider in {"plos", "elsevier"}:
        root = parse_xml(source)
    elif isinstance(source, str):
        root = BeautifulSoup(source, "html.parser")
    else:
        root = source
    observed = discover_attachments(root, provider=provider, source_url=URL)
    [entry] = observed
    for items in (observed, ()):
        checks = Checks()
        covered = check_attachment_sources(
            checks, root=root, provider=provider, source_url=URL, entries=items
        )
        if items:
            assert covered and not checks.issues
        else:
            assert not covered and checks.codes("G1") == ("source_entry_missing",)
            assert checks.issues[0].source == "primary:" + entry.source.node_path


@pytest.mark.parametrize("fault", ["merge", "peer_review", "href", "reorder"])
def test_f14_entry_must_explain_target_and_disposition_from_raw_control(fault):
    from tests.support.verification.attachment_fidelity import (
        check_attachment_sources,
    )

    root = BeautifulSoup(CSV + CSV.replace("MOESM3", "MOESM4"), "html.parser")
    first, second = discover_attachments(root, provider="springer", source_url=URL)
    if fault == "merge":
        first = replace(first, equivalent_to=second.source)
    elif fault == "peer_review":
        first = replace(first, source=replace(first.source, role="peer_review"))
    elif fault == "href":
        first = replace(first, targets=("https://publisher.example/other.csv",))
    elif fault == "reorder":
        first, second = second, first
    checks = Checks()
    assert not check_attachment_sources(
        checks, root=root, provider="springer", source_url=URL, entries=[first, second]
    )
    assert checks.codes("G1") == (
        "source_entry_missing" if fault == "reorder" else "source_unclaimed",
    )


def test_f14_wiley_section_toggle_and_tandf_article_doi_are_not_files():
    assert not entries(
        '<section class="article-section__supporting"><a role="button" class="accordion__control">Supporting information</a></section>',
        "wiley",
    )
    source = BeautifulSoup(
        '<section><h2>Supplementary material</h2><a href="https://doi.org/10.1080/08839514.2024.2375110">Article</a></section>',
        "html.parser",
    )
    assert not discover_attachments(
        source,
        provider="tandf",
        source_url="https://www.tandfonline.com/doi/full/10.1080/08839514.2024.2375110",
    )


def test_f17_public_attachment_needs_original_control_and_unchanged_query_fields():
    query = "?id=A%26token%3DB&Signature=PRIVATE&lang=en&Key-Pair-Id=PRIVATE"
    source = entries(CSV.replace("/source.csv", "/source.csv" + query))
    assert len(source) == 1
    public = "https://publisher.example/source.csv?id=A%26token%3DB&lang=en"
    path = "/div[1]/a[1]"
    asset = material(path, kind="source_data", url=public)
    assert not review(source, [asset])[0].issues
    for wrong in (
        material(path, kind="source_data", url=public.replace("%26token%3DB", "")),
        material(path, kind="source_data", url=public.replace("lang=en", "lang=fr")),
        material("/other[1]", kind="source_data", url=public),
        replace(asset, origins=()),
    ):
        # Even a later successful download cannot establish the missing source edge.
        wrong.representations[0].evidence["download_url"] = public
        checks, _ = review(source, [wrong])
        assert "source_entry_missing" in checks.codes("G1")
        assert "object_missing" in checks.codes("G3")


@pytest.mark.parametrize("href", ['href="/files/jnlxy19supp1.docx"', ""])
def test_iop_prefixed_file_controls_cannot_disappear_with_their_ledger(href):
    url = "https://iopscience.iop.org/article/10.1088/1111-2222/xy19/data"
    html = f"""<div id="supplementarydata"><div class="reveal-content">
      <p><a id="jnlxy19supp1" {href}>Supplementary data</a></p>
    </div></div>"""

    def missing(markup):
        checks = Checks()
        check_attachment_sources(
            checks,
            root=BeautifulSoup(markup, "lxml"),
            provider="iop",
            source_url=url,
            entries=(),
        )
        return checks.codes("G1")

    assert "source_entry_missing" in missing(html)
    assert not missing(html.replace("supplementarydata", "references"))
    assert not missing(html.replace("jnlxy19supp1", "jnlxx14supp1"))


def test_iop_control_identity_keeps_public_parameters_and_original_locations():
    """Constructed signed variants of an IOP supplementary-data control."""
    from paper_fetch.extraction.html.assets.supplementary import attachment_assets

    rows = [
        ("supp1", "1", "initial"),
        ("supp1", "1", "renewed"),
        ("supp2", "1", "initial"),
        ("supp1", "2", "initial"),
    ]
    links = "".join(
        f'<p><a id="{identifier}" href="/file.pdf?page={page}&amp;X-Amz-Signature={signature}">Data</a></p>'
        for identifier, page, signature in rows
    )
    markup = f'<div id="supplementarydata">{links}</div>'
    observed = entries(markup, "iop")
    assert len({entry.source for entry in observed}) == 4
    first, refreshed, other_control, other_page = observed
    assert [entry.equivalent_to for entry in observed] == [
        None,
        first.source,
        None,
        None,
    ]
    assert set(first.targets).intersection(refreshed.targets) == {
        "https://publisher.example/file.pdf?page=1&X-Amz-Signature=%2A%2A%2A"
    }
    assert first.targets[0] != refreshed.targets[0]
    assert other_control.targets[0] == first.targets[0]
    assert not set(first.targets).intersection(other_page.targets)
    assert len(attachment_assets(observed, URL)) == 3
    assert not entries(links, "iop")
    assert not entries(markup, "pnas")


@pytest.mark.parametrize(
    "control",
    [
        "<a>data.csv</a>",
        '<a href="#">data.csv</a>',
        '<a href="javascript:void(0)">data.csv</a>',
        "data.csv",
    ],
)
def test_wiley_unavailable_supporting_file_keeps_its_row(control):
    from paper_fetch.providers.supplementary import _html_assets, _material_inputs

    html = f"""<section class="article-section__supporting"><a role="button">Supporting information</a>
    <table class="support-info__table"><tbody><tr>
    <td headers="article-filename">{control}</td>
    <td headers="article-description"><p>Raw values.</p></td></tr></tbody></table></section>"""
    assets, failures = _html_assets(_material_inputs(html, URL), "wiley")
    assert not assets
    (failure,) = failures
    assert failure["reason"] == "unsupported_media"
    assert failure["filename_hint"] == "data.csv"
    assert failure["caption"] == "Raw values."
    assert "/td[1]" in failure["source_anchor"]
