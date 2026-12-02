from __future__ import annotations

import tomllib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from packaging.requirements import Requirement
from packaging.version import Version

from paper_fetch import utils
from paper_fetch.providers import _article_markdown_common as markdown_common
from tests.paths import REPO_ROOT


class FetchCommonTests(unittest.TestCase):
    def test_extract_year_from_publication_dates(self) -> None:
        cases = [
            ("20 October 2020", "2020"),
            ("October 20, 2020", "2020"),
            ("2020-10-20", "2020"),
            ("2020", "2020"),
            (" \t20 October 2020\n", "2020"),
            (" \t2020\n", "2020"),
            ("2020-10-20T12:34:56Z", "2020"),
            ("Published 2020; revised 2021", "2020"),
            (None, None),
            ("", None),
            (" \t\n", None),
            ("October twenty", None),
            ("20201", None),
            ("12020", None),
            ("1234567890", None),
            ("Published 120201", None),
        ]
        for published, expected in cases:
            with self.subTest(published=published):
                year = utils._extract_year(published)
                self.assertEqual(year, expected)
                if expected is None:
                    self.assertEqual(
                        utils.format_paper_stem(["Annu Panwar"], year, "Title"),
                        "Panwar_unknown_Title",
                    )

    def test_sanitize_filename_truncates_long_values_with_stable_hash_suffix(
        self,
    ) -> None:
        long_name = "10.1016/" + ("a" * 260)

        sanitized = utils.sanitize_filename(long_name)

        self.assertLessEqual(len(sanitized), 180)
        self.assertRegex(sanitized, r"_[0-9a-f]{8}$")

    def test_sanitize_filename_uses_hash_fallback_for_non_ascii_titles(self) -> None:
        sanitized = utils.sanitize_filename("这是一个非常长的中文标题" * 30)

        self.assertRegex(sanitized, r"^fulltext_[0-9a-f]{8}$")

    def test_dedupe_authors_uses_semantic_name_key(self) -> None:
        authors = utils.dedupe_authors(["Zhang, San", "San Zhang", "Alice Example"])

        self.assertEqual(authors, ["Zhang, San", "Alice Example"])

    def test_runtime_dependencies_are_declared_explicitly_and_not_patch_pinned(
        self,
    ) -> None:
        with (REPO_ROOT / "pyproject.toml").open("rb") as handle:
            pyproject = tomllib.load(handle)

        dependencies = list(pyproject["project"]["dependencies"])
        dev_dependencies = list(pyproject["project"]["optional-dependencies"]["dev"])

        self.assertIn("pydantic>=2,<3", dependencies)
        self.assertIn("urllib3>=2.2,<3", dependencies)
        self.assertNotIn("packaging>=24,<27", dependencies)
        self.assertIn("packaging>=24,<27", dev_dependencies)
        self.assertNotIn("build>=1.2,<2", dev_dependencies)
        self.assertTrue(all("==" not in dependency for dependency in dependencies))

    def test_runtime_dependencies_do_not_include_pypi_arxiv_package(self) -> None:
        with (REPO_ROOT / "pyproject.toml").open("rb") as handle:
            pyproject = tomllib.load(handle)

        dependency_names = {
            dependency.split(";", 1)[0]
            .split("[", 1)[0]
            .split("=", 1)[0]
            .split("<", 1)[0]
            .split(">", 1)[0]
            .strip()
            .lower()
            for dependency in pyproject["project"]["dependencies"]
        }

        self.assertNotIn("arxiv", dependency_names)

    def test_browser_extras_require_scrapling_fetchers(self) -> None:
        with (REPO_ROOT / "pyproject.toml").open("rb") as handle:
            pyproject = tomllib.load(handle)
        with (REPO_ROOT / "uv.lock").open("rb") as handle:
            uv_lock = tomllib.load(handle)

        optional_dependencies = pyproject["project"]["optional-dependencies"]

        for extra_name in ("browser", "full"):
            scrapling_requirements = [
                dependency
                for dependency in optional_dependencies[extra_name]
                if Requirement(dependency).name.casefold() == "scrapling"
            ]
            self.assertEqual(
                [str(Requirement(r).specifier) for r in scrapling_requirements],
                ["==0.5.2"],
            )
            self.assertIsNotNone(Requirement(scrapling_requirements[0]).marker)

        scrapling_packages = [
            package
            for package in uv_lock["package"]
            if package["name"].casefold() == "scrapling"
        ]
        self.assertEqual(len(scrapling_packages), 1)
        locked_version = Version(scrapling_packages[0]["version"])
        self.assertIn(
            locked_version,
            Requirement("scrapling==0.5.2").specifier,
        )

        project_package = next(
            package
            for package in uv_lock["package"]
            if package["name"] == "paper-fetch-skill"
        )
        locked_requirements = project_package["metadata"]["requires-dist"]
        for extra_name in ("browser", "full"):
            marker = f"extra == '{extra_name}'"
            scrapling_edges = [
                requirement
                for requirement in locked_requirements
                if requirement["name"].casefold() == "scrapling"
                and marker in requirement.get("marker", "")
            ]
            self.assertEqual(len(scrapling_edges), 1)
            self.assertEqual(
                scrapling_edges[0].get("specifier"),
                "==0.5.2",
            )

    def test_pdf_extras_require_coordinated_pymupdf_2_line(self) -> None:
        with (REPO_ROOT / "pyproject.toml").open("rb") as handle:
            pyproject = tomllib.load(handle)
        with (REPO_ROOT / "uv.lock").open("rb") as handle:
            uv_lock = tomllib.load(handle)

        optional_dependencies = pyproject["project"]["optional-dependencies"]
        for extra_name in ("pdf", "full"):
            requirements = {
                Requirement(dependency).name.casefold(): Requirement(dependency)
                for dependency in optional_dependencies[extra_name]
                if Requirement(dependency).name.casefold() in {"pymupdf", "pymupdf4llm"}
            }
            self.assertEqual(set(requirements), {"pymupdf", "pymupdf4llm"})
            for requirement in requirements.values():
                self.assertEqual(str(requirement.specifier), "<3,>=2")

        for name in ("pymupdf", "pymupdf4llm", "pymupdf-layout"):
            locked = [
                package["version"]
                for package in uv_lock["package"]
                if package["name"].casefold() == name
            ]
            self.assertEqual(locked, ["2.2"])

    def test_browser_engine_packages_use_exact_dependency_constraints(self) -> None:
        with (REPO_ROOT / "pyproject.toml").open("rb") as handle:
            pyproject = tomllib.load(handle)

        project = pyproject["project"]
        dependencies = list(project["dependencies"])
        dependencies.extend(
            dependency
            for extra in project["optional-dependencies"].values()
            for dependency in extra
        )

        pinned_versions = {
            "scrapling": "0.5.2",
            "patchright": "1.64.4",
            "playwright": "1.65.3",
            "invisible-playwright": "0.61.0",
            "invisible-core": "71.85.0",
        }
        for dependency in dependencies:
            requirement = Requirement(dependency)
            operators = {specifier.operator for specifier in requirement.specifier}
            self.assertTrue(requirement.specifier, dependency)
            if requirement.name.casefold() in pinned_versions:
                self.assertEqual(
                    str(requirement.specifier),
                    f"=={pinned_versions[requirement.name.casefold()]}",
                )
            else:
                self.assertTrue(operators.isdisjoint({"==", "==="}), dependency)

    def test_article_markdown_common_reexports_shared_normalize_text(self) -> None:
        self.assertIs(markdown_common.normalize_text, utils.normalize_text)

    def test_save_payload_is_atomic_when_replacing_existing_file(self) -> None:
        with TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "article.pdf"
            target.write_bytes(b"old")

            saved = utils.save_payload(target, b"new")

            self.assertEqual(saved, str(target))
            self.assertEqual(target.read_bytes(), b"new")
            self.assertFalse((Path(tmpdir) / "article.pdf.part").exists())

    def test_save_payload_preserves_existing_file_when_temp_write_fails(self) -> None:
        with TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "article.pdf"
            target.write_bytes(b"old")

            def fail_once(self: Path, data: bytes) -> int:
                if self.name.endswith(".part"):
                    raise OSError("disk full")
                return original_write_bytes(self, data)

            original_write_bytes = Path.write_bytes
            with mock.patch.object(
                Path, "write_bytes", autospec=True, side_effect=fail_once
            ):
                with self.assertRaises(OSError):
                    utils.save_payload(target, b"new")

            self.assertEqual(target.read_bytes(), b"old")
            self.assertFalse((Path(tmpdir) / "article.pdf.part").exists())

    def test_build_asset_output_path_prefers_content_type_over_url_suffix(self) -> None:
        with TemporaryDirectory() as tmpdir:
            output_path = utils.build_asset_output_path(
                Path(tmpdir),
                "https://example.test/figure.jpg",
                "image/webp",
                "https://example.test/figure.jpg",
                set(),
            )

        self.assertEqual(output_path.suffix, ".webp")
        self.assertEqual(output_path.name, "figure.webp")

    def test_extension_from_content_type_maps_web_image_formats(self) -> None:
        expected = {
            "image/bmp": ".bmp",
            "image/x-ms-bmp": ".bmp",
            "image/vnd.microsoft.icon": ".ico",
            "image/x-icon": ".ico",
            "image/apng": ".apng",
            "image/heic": ".heic",
            "image/heif": ".heif",
            "image/svg+xml; charset=utf-8": ".svg",
        }

        for content_type, suffix in expected.items():
            with self.subTest(content_type=content_type):
                self.assertEqual(
                    utils.extension_from_content_type(content_type), suffix
                )

    def test_build_asset_output_path_prefers_explicit_filename_before_url_path(
        self,
    ) -> None:
        with TemporaryDirectory() as tmpdir:
            output_path = utils.build_asset_output_path(
                Path(tmpdir),
                "https://onlinelibrary.wiley.com/action/downloadSupplement",
                "application/octet-stream",
                "https://onlinelibrary.wiley.com/action/downloadSupplement",
                set(),
                preferred_filename="gcb16414-sup-0001-FigureS1.docx",
            )

        self.assertEqual(output_path.name, "gcb16414-sup-0001-FigureS1.docx")


if __name__ == "__main__":
    unittest.main()
