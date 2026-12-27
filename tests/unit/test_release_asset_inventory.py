from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from scripts.prepare_release_assets import (
    _fsync_directory_best_effort,
    prepare_stable_release,
)

VERSION = "5.6.1"


def _write_stable_inputs(root: Path, version: str = VERSION) -> None:
    paths = {
        Path(f"python/paper_fetch_skill-{version}-py3-none-any.whl"),
        Path(f"python/paper_fetch_skill-{version}.tar.gz"),
        Path("dependencies/dependency-manifest.json"),
    }
    for platform, arch, suffix in (
        ("Linux", "x86_64", ".sh"),
        ("macOS", "arm64", ".tar.gz"),
        ("Windows", "x86_64", ".exe"),
    ):
        for minor in [14] if platform == "Windows" else range(11, 15):
            directory = Path(f"offline/offline-{platform}-3.{minor}")
            target = f"{platform.lower()}-{arch}-cp3{minor}"
            installer = (
                "paper-fetch-skill-windows-x86_64-setup.exe"
                if platform == "Windows"
                else f"paper-fetch-skill-offline-{target}{suffix}"
            )
            paths.add(directory / installer)
            paths.add(
                directory / f"paper-fetch-evidence-{target}.dependency-manifest.json"
            )
            paths.add(directory / f"paper-fetch-evidence-{target}.sbom.cdx.json")
    assert len(paths) == 30
    for relative in paths:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f"payload:{relative.as_posix()}\n".encode())


def _read_checksum_manifest(path: Path) -> dict[str, str]:
    checksums: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        digest, separator, name = line.partition("  ")
        assert separator
        assert name not in checksums
        checksums[name] = digest
    return checksums


@pytest.mark.parametrize("version", [VERSION, "8.0.0"])
def test_stable_assets_are_exactly_flattened_and_checksums_use_basenames(
    tmp_path: Path,
    version: str,
) -> None:
    input_root = tmp_path / "inputs"
    output_dir = tmp_path / "release-assets"
    _write_stable_inputs(input_root, version)

    expected = prepare_stable_release(
        input_root=input_root,
        output_dir=output_dir,
        version=version,
    )

    installers = {
        path.name: path
        for path in (input_root / "offline").glob("*/*")
        if path.suffix != ".json"
    }
    assert expected == installers.keys()
    assert len(expected) == 9
    assert sum("macos" in name for name in expected) == 4
    assert {path.name for path in output_dir.iterdir()} == {
        *expected,
        "SHA256SUMS",
    }
    assert all(path.is_file() for path in output_dir.iterdir())
    checksums = _read_checksum_manifest(output_dir / "SHA256SUMS")
    assert set(checksums) == set(expected)
    assert all("/" not in name and "\\" not in name for name in checksums)
    for name, digest in checksums.items():
        assert digest == hashlib.sha256(installers[name].read_bytes()).hexdigest()


def test_directory_fsync_is_best_effort_when_platform_rejects_directory_open(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def reject_directory_open(*_args: object, **_kwargs: object) -> int:
        raise PermissionError("directory descriptors are unavailable")

    monkeypatch.setattr("scripts.prepare_release_assets.os.open", reject_directory_open)

    assert _fsync_directory_best_effort(tmp_path) is False


@pytest.mark.parametrize(
    "mutation, expected_fragment",
    [
        ("missing", "missing="),
        ("extra", "extra="),
        ("collision", "basename collision"),
    ],
)
def test_stable_asset_input_rejects_missing_extra_and_basename_collision(
    tmp_path: Path,
    mutation: str,
    expected_fragment: str,
) -> None:
    input_root = tmp_path / "inputs"
    output_dir = tmp_path / "release-assets"
    _write_stable_inputs(input_root)
    if mutation == "missing":
        next(iter(input_root.glob("python/*.whl"))).unlink()
    elif mutation == "extra":
        extra = input_root / "offline/unexpected.bin"
        extra.write_bytes(b"extra")
    else:
        collision = input_root / "unexpected/dependency-manifest.json"
        collision.parent.mkdir()
        collision.write_bytes(b"collision")

    with pytest.raises(ValueError, match=expected_fragment):
        prepare_stable_release(
            input_root=input_root,
            output_dir=output_dir,
            version=VERSION,
        )

    assert not output_dir.exists()


@pytest.mark.parametrize("version", [" ", "../bad", r"bad\version"])
def test_release_rejects_invalid_version(tmp_path, version):
    with pytest.raises(ValueError, match="Invalid project version"):
        prepare_stable_release(
            input_root=tmp_path, output_dir=tmp_path / "release", version=version
        )
