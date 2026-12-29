"""A representative real conversion, with opaque output across model/rendering."""

from pathlib import Path
from unittest import mock

import pymupdf
import pytest

from paper_fetch.models.builders import article_from_markdown
from paper_fetch.providers import _pdf_common
from tests.support._paper_fetch_support import fulltext_pdf_bytes


def test_converter_result_is_passed_through_to_model_and_render(tmp_path):
    original = _pdf_common._render_default_pdf_markdown
    with mock.patch.object(
        _pdf_common, "_render_default_pdf_markdown", wraps=original
    ) as converter:
        result = _pdf_common.pdf_fetch_result_from_bytes(
            artifact_dir=tmp_path,
            source_url="https://example.org/article.pdf",
            final_url="https://example.org/article.pdf",
            pdf_bytes=fulltext_pdf_bytes(),
        )
    converter.assert_called_once()
    article = article_from_markdown(
        source="plos_pdf",
        metadata={"title": "Conversion contract"},
        doi=None,
        markdown_text=result.markdown_text,
    )
    assert article.sections[0].text == result.markdown_text
    assert result.markdown_text in article.to_ai_markdown(max_tokens="full_text")
    assert article.to_dict()["sections"][0]["text"] == result.markdown_text
    assert article.references == []


def test_transparent_text_uses_helpers_output_verbatim(tmp_path):
    from pymupdf4llm.helpers import pymupdf_rag

    path = tmp_path / "transparent.pdf"
    with pymupdf.open() as document:
        page = document.new_page()
        for line in range(45):
            page.insert_text(
                (30, 30 + line * 15),
                "Transparent satellite observations across multiple seasons.",
                fontsize=9,
                fill_opacity=0,
            )
        document.save(path)
    expected = pymupdf_rag.to_markdown(str(path), ignore_alpha=True, hdr_info=False)
    actual = _pdf_common._render_transparent_pdf_markdown(path)
    assert actual == expected
    assert "Transparent satellite observations" in actual
    assert _pdf_common._pdf_text_layer_stats(path).transparent_words > 0


@pytest.fixture
def pdf_with_body_image():
    with pymupdf.open(stream=fulltext_pdf_bytes(), filetype="pdf") as document:
        samples = bytes(
            value
            for y in range(160)
            for x in range(160)
            for value in (x, y, (x + y) % 256)
        )
        image = pymupdf.Pixmap(pymupdf.csRGB, 160, 160, samples, False)
        page = document.new_page()
        page.insert_text((72, 72), "Figure 1. Satellite observations")
        page.insert_image(pymupdf.Rect(72, 120, 450, 498), pixmap=image)
        return document.tobytes()


@pytest.mark.parametrize("persist", [True, False], ids=["body-assets", "no-artifacts"])
def test_pdf_body_image_respects_artifact_mode(tmp_path, pdf_with_body_image, persist):
    source_url = "https://example.org/image-contract.pdf"
    assets_dir = tmp_path / "paper_assets" if persist else None
    original = _pdf_common._render_default_pdf_markdown
    rendered = []

    def capture(*args, **kwargs):
        text = original(*args, **kwargs)
        rendered.append(text)
        return text

    with mock.patch.object(_pdf_common, "_render_default_pdf_markdown", capture):
        result = _pdf_common.pdf_fetch_result_from_bytes(
            artifact_dir=tmp_path / "raw" if persist else None,
            asset_profile="body",
            asset_output_dir=assets_dir,
            source_url=source_url,
            final_url=source_url,
            pdf_bytes=pdf_with_body_image,
        )
    assert len(rendered) == 1
    if persist:
        assert result.assets
        assert list((tmp_path / "raw").glob("*.pdf"))
        expected = rendered[0]
        for asset in result.assets:
            path = Path(asset["path"])
            assert path.parent == assets_dir
            assert path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
            assert asset["source_url"] == source_url
            assert asset["section"] == "body"
            assert asset["url"] in result.markdown_text
            expected = expected.replace(str(path), asset["url"])
        assert result.markdown_text == expected
    else:
        assert result.markdown_text == rendered[0]
        assert result.assets == []
        assert list(tmp_path.iterdir()) == []


def test_concurrent_converter_processes_isolate_import_stdout_and_preserve_results(
    tmp_path,
):
    import json
    import os
    import subprocess
    import sys
    import textwrap

    # Deliberately noisy dependency, imported in two real converter processes.
    (tmp_path / "pymupdf4llm.py").write_text(
        textwrap.dedent("""
        import os
        import sys
        print("converter import noise")
        os.write(1, b"native converter noise\\n")
        print("converter import warning", file=sys.stderr)
        def to_markdown(path, **kwargs):
            print("conversion progress")
            return "# 原样😀\\n\\n  body with spaces  \\n"
    """),
        encoding="utf-8",
    )
    script = textwrap.dedent("""
        from concurrent.futures import ThreadPoolExecutor
        import json
        from pathlib import Path
        from paper_fetch.providers._pdf_common import _render_default_pdf_markdown
        with ThreadPoolExecutor(2) as executor:
            values = list(executor.map(lambda _: _render_default_pdf_markdown(Path("paper.pdf")), range(2)))
        print(json.dumps(values, ensure_ascii=False))
    """)
    process = subprocess.run(
        [sys.executable, "-c", script],
        env={
            **os.environ,
            "PYTHONPATH": str(tmp_path) + os.pathsep + os.environ.get("PYTHONPATH", ""),
        },
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(process.stdout) == ["# 原样😀\n\n  body with spaces  \n"] * 2
    assert process.stderr == ""


@pytest.mark.parametrize("mode", ["timeout", "cancel", "pdf_only"])
def test_blocked_pdf_worker_is_reaped(monkeypatch, mode):
    import subprocess
    import sys
    import time

    from paper_fetch.http import RequestCancelledError
    from paper_fetch.runtime import RuntimeContext

    real_popen = subprocess.Popen
    workers = []

    def delayed(command, **options):
        assert command[2] == "paper_fetch.providers._pdf_worker"
        worker = real_popen(
            [sys.executable, "-c", "import time; time.sleep(60)"], **options
        )
        workers.append(worker)
        if mode == "cancel":
            runtime.fence_commits()
        return worker

    _pdf_common._clear_pdf_markdown_render_cache()
    data = fulltext_pdf_bytes()
    with RuntimeContext(env={}) as runtime:
        monkeypatch.setattr(subprocess, "Popen", delayed)

        def render():
            return _pdf_common.pdf_fetch_result_from_bytes(
                artifact_dir=None,
                source_url="https://example.org/a.pdf",
                final_url="https://example.org/a.pdf",
                pdf_bytes=data,
                context=runtime,
                deadline=time.monotonic() + 0.5,
                allow_pdf_only=mode != "timeout",
            )

        if mode == "pdf_only":
            result = render()
            assert result.pdf_bytes == data
            assert (
                result.markdown_text == ""
                and _pdf_common.PDF_ONLY_MARKDOWN_WARNING in result.warnings
            )
        elif mode == "cancel":
            with pytest.raises(RequestCancelledError):
                render()
        else:
            with pytest.raises(_pdf_common.PdfFetchFailure) as caught:
                render()
            assert caught.value.kind == "pdf_fallback_timeout"
        (worker,) = workers
        assert worker.returncode is not None
