"""ESS Open Archive versioned landing pages and browser-delivered preprint PDFs."""

from dataclasses import replace
from urllib.parse import quote, urlsplit

from ..extraction.html import parse_html_metadata
from ..extraction.html.provider_rules import ProviderHtmlRules
from ..failure import FailureDiagnostics
from ..publisher_identity import (
    extract_doi_from_url,
    infer_provider_from_url,
    normalize_doi,
)
from ..quality.access_boundary import propagate_paywall
from ..reason_codes import IDENTITY_MISMATCH, NO_RESULT, PDF_FALLBACK
from ..tracing import fulltext_event
from ._definitions import PROVIDER_DEFINITIONS
from ._pdf_common import PdfFetchFailure
from ._registry import ProviderBundle
from .base import ProviderFailure
from .browser_runtime.types import (
    BrowserHtmlReadiness,
    BrowserRuntimeFailure,
    fulltext_browser_config,
)
from .browser_workflow import pdf_fallback as browser_pdf_fallback
from .browser_workflow.client import BrowserWorkflowClient
from .browser_workflow.profile import ProviderBrowserProfile

_DEFINITION = PROVIDER_DEFINITIONS["essoar"]


class EssoarClient(BrowserWorkflowClient):
    name = _DEFINITION.catalog.name
    profile = ProviderBrowserProfile(
        catalog=_DEFINITION.catalog,
        fallback_author_extractor=None,
        html_readiness=BrowserHtmlReadiness(
            wait_for_article_body=False, selector="article h1", require_selector=True
        ),
    )

    def probe_landing(self, doi, context):
        _, _, title, pdf = self.read_landing(doi, context, stage="landing_probe")
        return title or "", pdf

    def read_landing(self, doi, context, *, stage="fulltext"):
        doi = normalize_doi(doi)
        url = "https://essopenarchive.org/doi/full/" + quote(doi, safe="/")
        runtime = self.deps.load_runtime_config(self.env, provider=self.name, doi=doi)
        if stage == "fulltext":
            runtime = fulltext_browser_config(runtime)
        try:
            self.deps.ensure_runtime_ready(runtime)
            page = self.deps.fetch_html_with_browser(
                [url],
                publisher=self.name,
                config=runtime,
                runtime_context=context,
                readiness=self.profile.html_readiness,
            )
        except BrowserRuntimeFailure as exc:
            raise self._failure(exc, "browser_landing", stage) from exc
        metadata = parse_html_metadata(page.html, page.final_url)
        if (
            infer_provider_from_url(page.final_url) != self.name
            or extract_doi_from_url(page.final_url) != doi
            or normalize_doi(metadata.get("doi")) != doi
        ):
            raise ProviderFailure(
                IDENTITY_MISMATCH,
                "ESS landing page does not identify the requested preprint version.",
            )
        links = (metadata.get("raw_meta") or {}).get("citation_pdf_url", [])
        for link in links:
            parsed = urlsplit(link)
            if (
                parsed.scheme == "https"
                and infer_provider_from_url(link) == self.name
                and parsed.path.startswith("/doi/pdf/")
                and extract_doi_from_url(link) == doi
            ):
                # The publisher's View PDF control pins the version explicitly.
                return (
                    runtime,
                    page,
                    metadata.get("title"),
                    parsed._replace(
                        query="redirectToLatest=false", fragment=""
                    ).geturl(),
                )
        raise ProviderFailure(
            NO_RESULT, "ESS landing page has no PDF for the requested preprint version."
        )

    def _failure(self, error, route, stage="fulltext"):
        propagate_paywall(error)
        return ProviderFailure(
            IDENTITY_MISMATCH
            if error.kind == IDENTITY_MISMATCH
            else self._html_failure_code(error.kind),
            error.message,
            diagnostics=FailureDiagnostics(
                provider=self.name,
                route=route,
                stage=stage,
                error_category=error.kind,
                details=error.details,
            ),
        )

    def fetch_raw_fulltext(self, doi, metadata, *, context=None):
        context = self._runtime_context(context)
        runtime, page, title, pdf = self.read_landing(doi, context)
        try:
            result = browser_pdf_fallback.fetch_seeded_browser_pdf_payload(
                provider=self.name,
                doi=doi,
                expected_title=title or metadata.get("title"),
                runtime=runtime,
                pdf_candidates=[pdf],
                html_candidates=[page.final_url],
                landing_page_url=page.final_url,
                browser_context_seed=page.browser_context_seed,
                html_failure_reason=None,
                html_failure_message=None,
                success_warning="",
                success_events=[fulltext_event(self.name, "ok", route=PDF_FALLBACK)],
                context=context,
                deps=self.deps,
            )
        except PdfFetchFailure as exc:
            raise self._failure(exc, "browser_pdf") from exc
        final_doi = extract_doi_from_url(result.content.source_url)
        if final_doi and final_doi != normalize_doi(doi):
            raise ProviderFailure(
                IDENTITY_MISMATCH, "ESS PDF redirected to a different preprint version."
            )
        result.content = replace(
            result.content,
            route_name="browser_pdf",
            diagnostics={
                **result.content.diagnostics,
                **({"response_doi": final_doi} if final_doi else {}),
            },
        )
        return result


PROVIDER_BUNDLE = ProviderBundle(
    catalog=_DEFINITION.catalog,
    client_factory=EssoarClient,
    html_rules=ProviderHtmlRules(name=_DEFINITION.rules_name),
    browser_pdf_mode="browser",
)
