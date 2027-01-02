"""One session-local canonical result per source, route and adapter options."""

import pytest

from tests.support.formula_runtime import captured_formula_environment
from tests.support.replay import PDF_MARKDOWN


@pytest.fixture(scope="module", autouse=True)
def pdf_converter_boundary():
    """Validate the original bytes and identity before injecting opaque output."""

    # Wait for pytest_configure to isolate the worker's user directories.
    from paper_fetch.providers import _pdf_common

    def render(pdf_path, **kwargs):
        return _pdf_common.PdfMarkdownRenderResult(
            markdown_text=PDF_MARKDOWN, assets=[]
        )

    def reject_conversion(*args, **kwargs):
        pytest.fail("Golden must not launch the PDF converter")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(_pdf_common, "render_pdf_markdown_result", render)
        patch.setattr(_pdf_common, "_render_pdf_in_subprocess", reject_conversion)
        yield


@pytest.fixture(autouse=True)
def prepared_formula_tools():
    from paper_fetch.formula.convert import formula_runtime_env

    with formula_runtime_env(captured_formula_environment()):
        yield


@pytest.fixture(scope="session", autouse=True)
def canonical_builds(tmp_path_factory):
    from tests.support import replay

    # xdist worker base directories have a shared parent owned by this invocation.
    base = tmp_path_factory.getbasetemp()
    if base.name.startswith("popen-gw"):
        base = base.parent
    replay.ROOT = base / "canonical-builds"
    replay.ROOT.mkdir(exist_ok=True)
    yield
    replay._build.cache_clear()
    replay.ROOT = None
