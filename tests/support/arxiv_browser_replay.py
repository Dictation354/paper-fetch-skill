"""Replay page and file responses at the arXiv browser boundary."""

from html import escape
from types import SimpleNamespace
from unittest.mock import Mock

from paper_fetch.arxiv_id import canonical_arxiv_abs_url
from paper_fetch.http import HttpTransport, RequestFailure
from paper_fetch.providers.arxiv import ArxivClient


def abstract_html(
    version,
    *,
    title="Abstract page title",
    authors=(),
    summary="",
    subjects=(),
    external_doi="",
):
    author_links = "".join(f'<a href="/search">{escape(name)}</a>' for name in authors)
    categories = "; ".join(f"Subject ({escape(code)})" for code in subjects)
    return f"""<meta name="citation_arxiv_id" content="{version.rsplit("v", 1)[0]}">
    <meta name="citation_date" content="2026/05/11">
    <div id="abs"><h1 class="title">{escape(title)}</h1>
    <div class="authors">{author_links}</div><blockquote class="abstract">{escape(summary)}</blockquote>
    <div class="subjects">{categories}</div>
    <div class="arxividv"><a href="{canonical_arxiv_abs_url(version)}">{version}</a></div>
    <div class="doi"><a href="https://doi.org/{escape(external_doi)}">{escape(external_doi)}</a></div></div>""".encode()


def replay_client(responses, env):
    http = Mock(spec=HttpTransport)
    http.stream_to_file.side_effect = responses.stream_to_file
    http.request.side_effect = AssertionError("Unexpected ordinary arXiv HTTP request")
    client = ArxivClient(http, env)

    def read(url, **kwargs):
        response = responses.request("GET", url)
        status = response.get("status", response.get("status_code", 200))
        if status >= 400:
            raise RequestFailure(status, f"HTTP {status} for {url}", url=url)
        return response

    browser = SimpleNamespace(
        config=SimpleNamespace(backend="replay"),
        read_page=read,
        read_file=read,
        request=responses.request,
        stream_to_file=lambda *args, **kwargs: responses.stream_to_file(
            *args, **kwargs
        ),
    )
    client.browser = Mock(return_value=browser)
    return client
