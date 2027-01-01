from __future__ import annotations

import io
import tarfile
from html import escape
from pathlib import Path

from paper_fetch.acquisition import AcquisitionProvenance
from paper_fetch.models.schema import (
    ArticleModel,
    FetchEnvelope,
    Metadata,
    Quality,
    RenderOptions,
    Section,
    SupplementaryResult,
    TokenEstimateBreakdown,
)
from paper_fetch.resolve.query import ResolvedQuery
from paper_fetch.tracing import trace_event


def sample_article() -> ArticleModel:
    return ArticleModel(
        doi="10.1000/example",
        source="elsevier_xml",
        metadata=Metadata(
            title="Example Article",
            authors=["Alice Example"],
            abstract="Example abstract",
            journal="Example Journal",
            publication_dates=[
                {"kind": "unspecified", "value": "2026-01-01", "source": "test"}
            ],
        ),
        sections=[
            Section(heading="Introduction", level=2, kind="body", text="Example body.")
        ],
        references=[],
        assets=[],
        quality=Quality(
            has_fulltext=True,
            token_estimate=128,
            warnings=["example warning"],
            token_estimate_breakdown=TokenEstimateBreakdown(
                abstract=32, body=96, refs=24
            ),
        ),
        acquisition=AcquisitionProvenance(
            provider="elsevier",
            route="xml_api",
            representation="xml",
            transport="api",
            fallback_used=False,
        ),
    )


def sample_envelope(*, modes: set[str], doi: str = "10.1000/example") -> FetchEnvelope:
    article = sample_article()
    article.doi = doi
    article.metadata.title = (
        "Example Article" if doi == "10.1000/example" else f"Article for {doi}"
    )
    return FetchEnvelope(
        doi=doi,
        source="elsevier_xml",
        trace=[
            trace_event("resolve", "doi_selected", "ok"),
            trace_event(
                "metadata",
                "elsevier",
                "ok",
                provider="elsevier",
                route="metadata_api",
            ),
            trace_event(
                "fulltext",
                "elsevier_xml",
                "ok",
                provider="elsevier",
                route="xml_api",
            ),
        ],
        quality=article.quality,
        article=article if "article" in modes else None,
        markdown=(
            "# Example Article\n\nExample body.\n" if "markdown" in modes else None
        ),
        metadata=article.metadata if "metadata" in modes else None,
        acquisition=article.acquisition,
    )


def plos_envelope(
    *,
    modes: set[str],
    doi: str = "10.1000/example",
    render: RenderOptions | None = None,
    text: str = "Example body.",
    title: str | None = None,
    blocks: str = "",
    grade: str = "complete",
    figure: Path | None = None,
    preview: bool = False,
    materials: SupplementaryResult | None = None,
    expected_source_issues: tuple[str, ...] = (),
) -> FetchEnvelope:
    """Build source evidence and actual output for synthetic archive scenarios."""
    from paper_fetch.providers.plos import PlosClient
    from paper_fetch.workflow.acceptance.source_audit import audit_source
    from paper_fetch.workflow.rendering import build_fetch_envelope
    from tests.support._paper_fetch_support import FixtureHtmlTransport

    label = title or (
        "Example Article" if doi == "10.1000/example" else f"Article for {doi}"
    )
    illustration = (
        '<fig id="f1"><label>Figure 1</label><graphic href="https://example.test/figure.png"/></fig>'
        if figure
        else ""
    )
    supporting = ""
    if materials and materials.assets:
        links = "".join(
            f'<supplementary-material id="si{i}" href="{escape(asset["url"])}"><label>{escape(asset["heading"])}</label></supplementary-material>'
            for i, asset in enumerate(materials.assets)
        )
        supporting = f'<sec id="si"><title>Supporting information</title>{links}</sec>'
    prose = "Distinct measurements recorded before the final observation. " * 22
    xml = f"""<article><front><article-meta><article-id pub-id-type="doi">{escape(doi)}</article-id>
    <title-group><article-title>{escape(label)}</article-title></title-group>
    <contrib-group><contrib contrib-type="author"><name><surname>Example</surname><given-names>Alice</given-names></name></contrib></contrib-group>
    <pub-date pub-type="epub"><year>2026</year></pub-date><abstract><p>Example abstract.</p></abstract>
    </article-meta></front><body>
    <sec id="i"><title>Introduction</title><p>{escape(text)}</p><p>{prose}</p>{illustration}{blocks}</sec>
    <sec id="r"><title>Results</title><p>Last observation.</p></sec>
    {supporting}</body></article>""".encode()
    client = PlosClient(FixtureHtmlTransport({}), {})
    metadata = {"doi": doi}
    source_url = (
        "https://journals.plos.org/plosone/article/file?id=" + doi + "&type=manuscript"
    )
    raw = client._extract_xml_payload(
        doi,
        metadata,
        xml,
        source_url,
        "application/xml",
        "plosone",
        "versioned_mapping",
    )
    assets = []
    if figure:
        asset = dict(
            raw.content.extracted_assets[0],
            path=str(figure),
            download_url=raw.content.extracted_assets[0]["url"],
            source_url=raw.content.extracted_assets[0]["url"],
            downloaded_bytes=figure.stat().st_size,
        )
        if preview:
            asset.update(download_tier="preview", preview_accepted=True)
        assets.append(asset)
    if materials:
        rows = [a for a in raw.content.extracted_assets if a["kind"] == "supplementary"]
        for n, (item, row) in enumerate(zip(materials.assets, rows, strict=True)):
            item.update(
                source_order=n, object_id=row["object_id"], anchor_key=row["anchor_key"]
            )
            if path := item.get("path"):
                assets.append(
                    dict(
                        item,
                        download_url=item["url"],
                        source_url=item["url"],
                        binding_status="bound",
                        downloaded_bytes=Path(path).stat().st_size,
                    )
                )
    article = client.to_article_model(metadata, raw, downloaded_assets=assets)
    article.acquisition = AcquisitionProvenance("plos", "xml", "xml", "http")
    article.trace = [
        trace_event("resolve", "doi_selected", "ok"),
        trace_event("fulltext", "plos", "ok", provider="plos", route="xml"),
    ]
    article.source_evidence = audit_source(raw.content, article)
    assert (
        tuple(issue["code"] for issue in article.source_evidence["checks"]["issues"])
        == expected_source_issues
    )
    if grade == "degraded":
        article.quality.flags.append("weak_body_structure")
    elif grade == "abstract":
        article.quality.content_kind = "abstract_only"
        article.quality.has_fulltext = False
    envelope = build_fetch_envelope(
        article,
        modes=modes,
        render=render or RenderOptions(asset_profile="body" if figure else "none"),
    )
    envelope.supplementary = materials
    return envelope


def pnas_shared_preview(doi, directory, *, modes, render):
    """The first object owns this file. The second uses it only as a preview."""
    from paper_fetch.providers.pnas import PnasClient
    from paper_fetch.workflow.acceptance.source_audit import audit_source
    from paper_fetch.workflow.rendering import build_fetch_envelope
    from tests.support._paper_fetch_support import FixtureHtmlTransport
    from tests.support.asset_delivery_scenarios import PNG
    from tests.support.silverchair import build_html_payload

    page = f"https://www.pnas.org/doi/full/{doi}"
    folder = f"https://www.pnas.org/cms/{doi}/asset/key/assets/graphic/"
    preview = folder + "observed.png"
    html = f"""<article><h1>Measurements</h1><section id="bodymatter">
    <h2>Results</h2><p>{"The protocol recorded each observation before releasing the data. " * 20}</p>
    <figure id="f1"><img src="{preview}"><figcaption>Figure 1. First observation.</figcaption></figure>
    <figure id="f2"><img src="{preview}" data-full-size="{folder}right.png"><figcaption>Figure 2. Second observation.</figcaption></figure>
    </section></article>"""
    client = PnasClient(FixtureHtmlTransport({}), {})
    metadata = {"doi": doi, "title": "Measurements"}
    raw = build_html_payload(client, html, page, metadata)
    first, second = raw.content.source_inputs.sources.registry.asset_rows()
    assert first["url"] == second["url"] == preview
    assert second["full_size_url"] == folder + "right.png"
    path = directory / "first.png"
    path.write_bytes(PNG)
    held = dict(
        first,
        path=str(path),
        downloaded_bytes=len(PNG),
        download_tier="full_size",
        source_url=preview,
        download_url=preview,
    )
    article = client.to_article_model(metadata, raw, downloaded_assets=[held])
    article.source_evidence = audit_source(raw.content, article)
    assert not article.source_evidence["checks"]["issues"]
    return build_fetch_envelope(article, modes=modes, render=render)


def sample_resolved_query(query: str) -> ResolvedQuery:
    return ResolvedQuery(
        query=query,
        query_kind="doi",
        doi=query if query.startswith("10.") else "10.1000/example",
        landing_url="https://example.test/article",
        provider_hint="crossref",
        confidence=1.0,
        candidates=[],
        title="Example Article",
    )


def source_tar(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, body in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(body)
            archive.addfile(info, io.BytesIO(body))
    return buffer.getvalue()


def stage_arxiv_members(tmp_path, contents):
    from io import BytesIO

    from paper_fetch.asset_budget import AssetBudget
    from paper_fetch.providers._arxiv_source_archive import _retain_arxiv_source_member

    budget = AssetBudget()
    members = {}
    for name, data in contents.items():
        _retain_arxiv_source_member(
            members,
            name=name,
            declared_size=len(data),
            handle=BytesIO(data),
            staging_dir=tmp_path,
            asset_budget=budget,
        )
    return members


def image_article(
    sections: list[tuple[str, str]],
    files: dict[str, Path],
    *,
    provider: str = "rsc",
):
    """Build typed HTML sections with native image identities before applying transfers."""
    from paper_fetch.extraction.rich_text import read_blocks
    from paper_fetch.extraction.source_ledger import DocumentSources, Resource

    article = sample_article()
    article.source = provider + "_html"
    article.route_kind = "html"
    article.acquisition = AcquisitionProvenance(provider, "direct_html", "html", "http")
    url = "https://example.test/article"
    html = (
        "<article>"
        + "".join(
            f'<section id="s{n}">{markup}</section>'
            for n, (_, markup) in enumerate(sections)
        )
        + "</article>"
    )
    sources = DocumentSources()
    sources.add(Resource("primary", "html", html.encode(), url))
    with sources.extract(provider, article.doi, "direct_html") as registry:
        article.sections = [
            Section(
                title,
                2,
                "body",
                segments=read_blocks(node, source_url=url),
                section_id=node["id"],
                source_selector="#" + node["id"],
            )
            for (title, _), node in zip(
                sections, sources.roots["primary"].select("section"), strict=True
            )
        ]
        transfers = [
            dict(
                row,
                path=str(files[row["anchor_key"]]),
                source_url=row["url"],
                download_url=row["url"],
                binding_status="bound",
            )
            for row in registry.asset_rows()
            if row["anchor_key"] in files
        ]
        article.bind_registry(
            registry.for_article(article.sections, transfers, [], "body")
        )
    return article


def published_reading(root, article, *, profile, content=None):
    """Publish the checked reading used by targeted-asset contract scenarios."""
    from paper_fetch.delivery.archive_reader import owner_directory
    from paper_fetch.delivery.contracts import FetchExecutionOptions
    from paper_fetch.delivery.manifest_io import (
        CliManifestAttempt,
        CliManifestBuildContext,
        SingleFetchResult,
        _build_cli_manifest_record,
    )
    from paper_fetch.manifest import ManifestBuilderDependencies
    from paper_fetch.version import __version__
    from paper_fetch.workflow.acceptance.source_audit import audit_source
    from paper_fetch.workflow.rendering import build_fetch_envelope

    if content is not None:
        article.source_evidence = audit_source(content, article)
    options = FetchExecutionOptions(
        asset_profile=profile, artifact_mode="markdown-assets"
    )
    envelope = build_fetch_envelope(
        article, modes={"article", "markdown"}, render=options.render
    )
    deps = ManifestBuilderDependencies()
    record = _build_cli_manifest_record(
        CliManifestBuildContext(
            options=options,
            output_dir=root,
            run_id=deps.uuid_factory(),
            tool_version=__version__,
            deps=deps,
        ),
        CliManifestAttempt(
            index=1,
            query=article.doi,
            started_at=deps.clock(),
            completed_at=deps.clock(),
        ),
        result=SingleFetchResult(envelope),
    )
    return record, root / owner_directory(record) / "manifest.json"
