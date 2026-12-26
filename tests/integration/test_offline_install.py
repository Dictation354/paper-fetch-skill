from __future__ import annotations

import hashlib
import json
import os
import platform
import shlex
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import pytest
from scripts.skill_integrity import build_skill_bundle_manifest

from tests.support._installer_support import write_executable as _write_executable
from tests.support._installer_support import write_posix_command_wrappers

REPO_ROOT = Path(__file__).resolve().parents[2]
LINUX_INSTALLER = REPO_ROOT / "install-offline.sh"
WINDOWS_INSTALLER_HELPER = REPO_ROOT / "scripts" / "windows-installer-helper.ps1"
LINUX_OFFLINE_BUILD = REPO_ROOT / "scripts" / "build-offline-package.sh"
WINDOWS_OFFLINE_BUILD = REPO_ROOT / "scripts" / "build-offline-package-windows.ps1"
WINDOWS_INNO_INSTALLER = REPO_ROOT / "installer" / "paper-fetch-skill.iss"


def _write_file(path: Path, content: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _write_recording_cli(path: Path, log_path: Path, *, exit_code: int = 0) -> None:
    _write_executable(
        path,
        f"""\
        #!/usr/bin/env bash
        {{
          printf '%s' "$(basename "$0")"
          for arg in "$@"; do
            printf '\\t%s' "$arg"
          done
          printf '\\n'
        }} >> "{log_path}"
        exit {exit_code}
        """,
    )


def _python_tag(version: str) -> str:
    major, minor, _micro = version.split(".")
    return f"cp{major}{minor}"


def _fake_python_script(
    version: str,
    *,
    machine: str = "x86_64",
    soabi: str | None = None,
    abi_flags: str = "",
    gil_disabled: bool = False,
) -> str:
    tag = _python_tag(version)
    soabi = soabi or f"cpython-{tag.removeprefix('cp')}-test"
    real_python = shlex.quote(sys.executable)
    return f"""\
    #!/usr/bin/env bash
    set -euo pipefail
    VERSION="{version}"
    TAG="{tag}"
    MACHINE="{machine}"
    SOABI="{soabi}"
    ABI_FLAGS="{abi_flags or "-"}"
    GIL_DISABLED="{int(gil_disabled)}"
    REAL_PYTHON={real_python}

    if [[ "${{1:-}}" == "-I" && "${{2:-}}" == "-" ]]; then
      shift
      code="$(cat)"
      exec "$REAL_PYTHON" -I "$@" <<< "$code"
    fi

    if [[ "${{1:-}}" == "-I" && "${{2:-}}" == "-c" ]]; then
      shift
    fi

    while [[ "${{1:-}}" == "-X" ]]; do
      shift 2
    done

    if [[ "${{1:-}}" == "-m" && "${{2:-}}" == "paper_fetch.offline_setup" ]]; then
      printf 'POST_INSTALL_SETUP %s\\n' "$*"
      if [[ "$*" == *'--prepare-browsers'* ]]; then
        result_path=""
        while (( $# )); do
          if [[ "$1" == '--result' ]]; then result_path="$2"; break; fi
          shift
        done
        state="${{PAPER_FETCH_TEST_PREPARATION_STATE:-ready}}"
        if [[ "$state" != 'missing' ]]; then
          printf 'Browser preparation: %s\\n' "$state" > "$result_path"
          printf 'Chromium: ready\\n' >> "$result_path"
        fi
        exit "${{PAPER_FETCH_TEST_PREPARATION_EXIT:-0}}"
      fi
      exit 0
    fi

    if [[ "${{1:-}}" == */scripts/skill_integrity.py ]]; then
      export PYTHONDONTWRITEBYTECODE=1
      exec "$REAL_PYTHON" "$@"
    fi

    if [[ "${{1:-}}" == "-c" ]]; then
      code="${{2:-}}"
      if [[ "$code" == *'PAPER_FETCH_INTERPRETER_PROBE'* ]]; then
        printf '%s|cpython|%s|%s|%s|%s|%s\\n' \
          "$VERSION" "$TAG" "$MACHINE" "$SOABI" "$ABI_FLAGS" "$GIL_DISABLED"
        exit 0
      fi
      if [[ "$code" == *'join(map(str, sys.version_info[:3]))'* ]]; then
        echo "$VERSION"
        exit 0
      fi
      if [[ "$code" == *'cp{{sys.version_info.major}}{{sys.version_info.minor}}'* ]]; then
        echo "$TAG"
        exit 0
      fi
      if [[ "$code" == *'json.load'* && "$code" == *'python_tag'* ]]; then
        manifest="${{3:-}}"
        if [[ -f "$manifest" ]]; then
          grep -oE '"python_tag"[[:space:]]*:[[:space:]]*"[^"]+"' "$manifest" | head -n 1 | sed -E 's/.*"python_tag"[[:space:]]*:[[:space:]]*"([^"]+)".*/\\1/'
        fi
        exit 0
      fi
      if [[ "$code" == *'sys.argv[2].split'* ]]; then
        manifest="${{3:-}}"
        key="${{4:-}}"
        if [[ -f "$manifest" ]]; then
          case "$key" in
            target.platform)
              grep -oE '"platform"[[:space:]]*:[[:space:]]*"[^"]+"' "$manifest" | head -n 1 | sed -E 's/.*"platform"[[:space:]]*:[[:space:]]*"([^"]+)".*/\\1/'
              ;;
            target.arch)
              grep -oE '"arch"[[:space:]]*:[[:space:]]*"[^"]+"' "$manifest" | head -n 1 | sed -E 's/.*"arch"[[:space:]]*:[[:space:]]*"([^"]+)".*/\\1/'
              ;;
            target.minimum_os_version)
              grep -oE '"minimum_os_version"[[:space:]]*:[[:space:]]*"[^"]+"' "$manifest" | head -n 1 | sed -E 's/.*"minimum_os_version"[[:space:]]*:[[:space:]]*"([^"]+)".*/\\1/'
              ;;
          esac
        fi
        exit 0
      fi
      if [[ "$code" == *'installer_manifest_values'* ]]; then
        exec "$REAL_PYTHON" -I "$@"
      fi
      if [[ "$code" == *'verify_runtime_package_installation'* ]]; then
        exit 0
      fi
      exit 0
    fi

    if [[ "${{1:-}}" == "-" ]]; then
      code="$(cat)"
      "$REAL_PYTHON" "$@" <<< "$code"
      exit $?
    fi

    if [[ "${{1:-}}" == "-m" && "${{2:-}}" == "venv" ]]; then
      venv_dir="$3"
      mkdir -p "$venv_dir/bin"
      cp "$0" "$venv_dir/bin/python"
      chmod +x "$venv_dir/bin/python"
      cat > "$venv_dir/bin/paper-fetch" <<'SH'
    #!/usr/bin/env bash
    if [[ "${1:-}" == "--help" ]]; then
      exit 0
    fi
    exit 0
    SH
      chmod +x "$venv_dir/bin/paper-fetch"
      exit 0
    fi

    if [[ "${{1:-}}" == "-m" && "${{2:-}}" == "pip" ]]; then
      exit 0
    fi

    exit 0
    """


def _fake_uname_script(kernel: str, machine: str) -> str:
    return f"""\
    #!/usr/bin/env bash
    case "${{1:-}}" in
      -s) echo "{kernel}" ;;
      -m) echo "{machine}" ;;
      *) echo "{kernel}" ;;
    esac
    """


def _fake_sw_vers_script(product_version: str) -> str:
    return f"""\
    #!/usr/bin/env bash
    case "${{1:-}}" in
      -productVersion) printf '%s\\n' "{product_version}" ;;
      *) printf 'ProductVersion:\\t%s\\n' "{product_version}" ;;
    esac
    """


def _fake_xattr_script() -> str:
    return """\
    #!/usr/bin/env bash
    if [[ "${PAPER_FETCH_TEST_XATTR_ERROR:-0}" == "1" ]]; then
      printf 'xattr: simulated permission denied\\n' >&2
      exit 77
    fi
    if [[ "${1:-}" == "-r" && "${2:-}" == "-s" && "${3:-}" == "-v" ]]; then
      root="${4:-}"
      candidate="${PAPER_FETCH_TEST_QUARANTINED_PATH:-}"
      if [[ -n "$candidate" && "$candidate" == "$root"/* ]]; then
        printf '%s: com.apple.quarantine\\n' "$candidate"
      fi
      noise_lines="${PAPER_FETCH_TEST_XATTR_NOISE_LINES:-0}"
      for ((index = 0; index < noise_lines; index += 1)); do
        printf '%s/noise-%08d: com.apple.provenance\\n' "$root" "$index"
      done
      exit 0
    fi
    exit 1
    """


def _write_checksums(root: Path) -> None:
    lines: list[str] = []
    for path in sorted(
        item
        for item in root.rglob("*")
        if item.is_file() and item.name != "sha256sums.txt"
    ):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        relative = path.relative_to(root).as_posix()
        lines.append(f"{digest}  ./{relative}\n")
    (root / "sha256sums.txt").write_text("".join(lines), encoding="utf-8")


@pytest.mark.allow_subprocess
class OfflineInstallTests(unittest.TestCase):
    def _create_bundle(
        self,
        root: Path,
        *,
        python_version: str = "3.11.9",
        manifest_python_tag: str | None = None,
        target_platform: str = "linux",
        target_arch: str = "x86_64",
        uname_kernel: str = "Linux",
        uname_machine: str = "x86_64",
        minimum_macos_version: str | None = "15.0",
        host_macos_version: str = "15.0",
        python_machine: str | None = None,
        python_soabi: str | None = None,
        python_abi_flags: str = "",
        python_gil_disabled: bool = False,
    ) -> tuple[Path, Path, Path]:
        bundle = root / "bundle"
        bundle.mkdir()
        shutil.copy2(REPO_ROOT / "install-offline.sh", bundle / "install-offline.sh")
        (bundle / "install-offline.sh").chmod(0o755)
        shutil.copytree(REPO_ROOT / "installer", bundle / "installer")

        manifest_python_tag = manifest_python_tag or _python_tag(python_version)
        python_machine = python_machine or target_arch
        _write_file(bundle / ".env.example", 'ELSEVIER_API_KEY=""\n')
        _write_file(
            bundle / "runtime" / "site-packages" / "paper_fetch" / "__init__.py", "\n"
        )
        (bundle / "scripts").mkdir()
        shutil.copy2(
            REPO_ROOT / "scripts" / "skill_integrity.py",
            bundle / "scripts" / "skill_integrity.py",
        )
        _write_file(
            bundle / "runtime" / "site-packages" / "scrapling" / "__init__.py", "\n"
        )
        _write_executable(
            bundle / "runtime" / "node" / "bin" / "node",
            "#!/usr/bin/env bash\nexit 0\n",
        )
        _write_executable(
            bundle / "runtime" / "paper-fetch-python",
            _fake_python_script(
                python_version,
                machine=python_machine,
                soabi=python_soabi,
                abi_flags=python_abi_flags,
                gil_disabled=python_gil_disabled,
            ),
        )
        _write_executable(
            bundle / "bin" / "paper-fetch",
            '#!/usr/bin/env bash\nif [[ "${1:-}" == "--help" ]]; then exit 0; fi\nexit 0\n',
        )
        _write_executable(
            bundle / "bin" / "paper-fetch-install-formula-tools",
            "#!/usr/bin/env bash\nexit 0\n",
        )
        _write_executable(
            bundle / "bin" / "paper-fetch-install-image-tools",
            "#!/usr/bin/env bash\nexit 0\n",
        )
        _write_file(
            bundle / "skills" / "paper-fetch-skill" / "SKILL.md",
            "# Paper fetch skill\n",
        )
        _write_file(
            bundle / "skills" / "paper-fetch-skill" / "references" / "tool-contract.md",
            "Tool contract\n",
        )
        _write_executable(
            bundle / "formula-tools" / "bin" / "texmath",
            "#!/usr/bin/env bash\nexit 0\n",
        )
        (bundle / "image-tools" / "bin").mkdir(parents=True, exist_ok=True)

        skill_dir = bundle / "skills" / "paper-fetch-skill"
        target = {
            "platform": target_platform,
            "arch": target_arch,
            "python_tag": manifest_python_tag,
        }
        if target_platform == "macos" and minimum_macos_version is not None:
            target["minimum_os_version"] = minimum_macos_version

        manifest = {
            "schema_version": 3,
            "name": "paper-fetch-skill-offline-linux-x86_64",
            "project": "paper-fetch-skill",
            "version": "3.1.3",
            "built_at_utc": "2026-07-15T00:00:00Z",
            "git_revision": "test-revision",
            "target": target,
            "entrypoint": "install-offline.sh",
            "skill_bundle": build_skill_bundle_manifest(
                skill_dir,
                name="paper-fetch-skill",
                root="skills/paper-fetch-skill",
            ),
        }
        _write_file(
            bundle / "offline-manifest.json",
            json.dumps(manifest, indent=2) + "\n",
        )

        fake_bin = root / "fake-bin"
        _write_executable(
            fake_bin / "python3",
            _fake_python_script(
                python_version,
                machine=python_machine,
                soabi=python_soabi,
                abi_flags=python_abi_flags,
                gil_disabled=python_gil_disabled,
            ),
        )
        _write_executable(
            fake_bin / "uname", _fake_uname_script(uname_kernel, uname_machine)
        )
        if uname_kernel == "Darwin":
            _write_executable(
                fake_bin / "sw_vers", _fake_sw_vers_script(host_macos_version)
            )
            _write_executable(fake_bin / "xattr", _fake_xattr_script())

        _write_checksums(bundle)
        home = root / "home"
        home.mkdir()
        return bundle, fake_bin, home

    def _run_installer(
        self,
        bundle: Path,
        fake_bin: Path,
        home: Path,
        *args: str,
        shell: str | None = "/bin/bash",
        extra_env: dict[str, str] | None = None,
        install_dir: Path | str | None = None,
        use_default_install_dir: bool = False,
        skip_smoke: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["HOME"] = str(home)
        env["PATH"] = f"{fake_bin}{os.pathsep}/usr/bin{os.pathsep}/bin"
        env["PAPER_FETCH_OFFLINE_PYTHON_BIN"] = str(fake_bin / "python3")
        if shell is None:
            env.pop("SHELL", None)
        else:
            env["SHELL"] = shell
        if extra_env:
            env.update(extra_env)
        command = [str(bundle / "install-offline.sh")]
        if skip_smoke:
            command.append("--skip-smoke")
        if not use_default_install_dir:
            command.extend(["--install-dir", str(install_dir or bundle)])
        command.extend(args)
        return subprocess.run(
            command,
            cwd=bundle,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_browser_preparation_failure_does_not_stop_upgrade(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bundle, fake_bin, home = self._create_bundle(Path(tmpdir))
            install_root = Path(tmpdir) / "existing"
            initial = self._run_installer(
                bundle, fake_bin, home, "--non-interactive", install_dir=install_root
            )
            self.assertEqual(initial.returncode, 0, initial.stderr)
            marker = install_root / "old-runtime"
            marker.write_text("keep")
            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                "--non-interactive",
                install_dir=install_root,
                extra_env={
                    "PAPER_FETCH_BROWSER_BINARY_PATH": str(
                        Path(tmpdir) / "missing-chromium"
                    )
                },
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("--prepare-browsers", result.stdout)
            self.assertIn("--non-interactive", result.stdout)
            self.assertEqual(marker.read_text(), "keep")
            self.assertTrue((install_root / "offline.env").exists())
            self.assertTrue((home / ".agents").exists())

    def test_preparation_cancellation_preserves_complete_core_install(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bundle, fake_bin, home = self._create_bundle(Path(tmpdir))
            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                "--non-interactive",
                extra_env={"PAPER_FETCH_TEST_PREPARATION_EXIT": "130"},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Browser preparation is not ready", result.stderr)
            self.assertIn("Offline installation complete", result.stdout)
            self.assertTrue((bundle / "offline.env").exists())
            self.assertTrue((home / ".agents/skills/paper-fetch-skill").is_dir())

    def test_default_install_writes_browser_runtime_env_hint(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bundle, fake_bin, home = self._create_bundle(Path(tmpdir))
            user_env = home / ".config" / "paper-fetch" / ".env"
            _write_file(user_env, 'ELSEVIER_API_KEY="secret"\n')

            result = self._run_installer(bundle, fake_bin, home)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                user_env.read_text(encoding="utf-8"), 'ELSEVIER_API_KEY="secret"\n'
            )
            offline_env = (bundle / "offline.env").read_text(encoding="utf-8")
            self.assertNotIn("PAPER_FETCH_BROWSER_USER_AGENT", offline_env)
            self.assertNotIn("CLOAKBROWSER_", offline_env)
            self.assertIn('PAPER_FETCH_BROWSER_HEADLESS="true"', offline_env)
            self.assertIn(
                f'PAPER_FETCH_IMAGE_TOOLS_DIR="{bundle / "image-tools"}"', offline_env
            )
            self.assertIn(
                f'MATHML_TO_LATEX_NODE_BIN="{bundle / "runtime" / "node" / "bin" / "node"}"',
                offline_env,
            )
            self.assertIn('PYTHONUTF8="1"', offline_env)
            self.assertIn('PYTHONIOENCODING="utf-8"', offline_env)
            self.assertNotIn("PLAYWRIGHT_BROWSERS_PATH", offline_env)
            self.assertEqual(
                (bundle / "runtime" / "python-bin").read_text(encoding="utf-8"),
                f"{fake_bin / 'python3'}\n",
            )
            self.assertIn(
                "Default browser backend: Scrapling Chromium (headless: true)",
                result.stdout,
            )

    def test_installer_uses_manifest_runtime_keys_for_all_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bundle, fake_bin, home = self._create_bundle(Path(tmpdir))
            manifest_path = bundle / "installer" / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            keys = manifest["runtime"]["env_keys"]
            keys.remove("PYTHONIOENCODING")
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            _write_checksums(bundle)
            result = self._run_installer(bundle, fake_bin, home)
            self.assertEqual(result.returncode, 0, result.stderr)

            marker = manifest["managed_blocks"]["offline"]

            def managed_lines(path):
                return (
                    path.read_text()
                    .split(marker["begin"])[1]
                    .split(marker["end"])[0]
                    .splitlines()
                )

            self.assertEqual(
                [
                    line.split("=")[0]
                    for line in managed_lines(bundle / "offline.env")
                    if line
                ],
                [key for key in keys if key != "PAPER_FETCH_ENV_FILE"],
            )
            shell = managed_lines(home / ".bashrc")
            self.assertEqual(
                [
                    line.split("=")[0].removeprefix("export ")
                    for line in shell
                    if line.startswith("export ")
                ],
                ["PATH", *keys],
            )
            activated = subprocess.run(
                [
                    "bash",
                    "-c",
                    'source "$1" && env',
                    "test",
                    str(bundle / "activate-offline.sh"),
                ],
                env={"HOME": str(home), "PATH": os.environ["PATH"]},
                capture_output=True,
                text=True,
                check=True,
            )
            exported = dict(
                line.split("=", 1)
                for line in activated.stdout.splitlines()
                if "=" in line
            )
            self.assertTrue(set(keys) <= exported.keys())
            self.assertNotIn("PYTHONIOENCODING", exported)

    def test_default_install_copies_runtime_to_user_data_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bundle, fake_bin, home = self._create_bundle(Path(tmpdir))
            install_root = home / ".local" / "share" / "paper-fetch-skill"

            result = self._run_installer(
                bundle, fake_bin, home, use_default_install_dir=True
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(
                (
                    install_root
                    / "runtime"
                    / "site-packages"
                    / "paper_fetch"
                    / "__init__.py"
                ).exists()
            )
            self.assertTrue((install_root / "bin" / "paper-fetch").exists())
            self.assertTrue((install_root / "runtime" / "paper-fetch-python").exists())
            self.assertFalse((install_root / "bin" / "python").exists())
            self.assertTrue((install_root / "install-offline.sh").exists())
            self.assertTrue((install_root / "activate-offline.sh").exists())
            self.assertTrue((install_root / "offline.env").exists())
            bashrc = (home / ".bashrc").read_text(encoding="utf-8")
            self.assertIn(
                f'export PAPER_FETCH_ENV_FILE="{install_root / "offline.env"}"', bashrc
            )
            self.assertIn(f"{install_root / 'bin'}", bashrc)
            self.assertIn(f"{install_root / 'image-tools' / 'bin'}", bashrc)
            self.assertIn(
                f'export PAPER_FETCH_IMAGE_TOOLS_DIR="{install_root / "image-tools"}"',
                bashrc,
            )
            self.assertFalse((bundle / "offline.env").exists())
            self.assertIn(f"Install directory: {install_root}", result.stdout)

    def test_codex_skill_migration_verifies_upgrades_and_uninstalls(self) -> None:
        for platform_name in ("linux", "macos"):
            with (
                self.subTest(platform=platform_name),
                tempfile.TemporaryDirectory() as tmpdir,
            ):
                root = Path(tmpdir)
                options = (
                    {}
                    if platform_name == "linux"
                    else {
                        "target_platform": "macos",
                        "target_arch": "arm64",
                        "uname_kernel": "Darwin",
                        "uname_machine": "arm64",
                    }
                )
                bundle, fake_bin, home = self._create_bundle(root, **options)
                install_root = root / "installed"
                target = home / ".agents/skills/paper-fetch-skill"
                legacy = home / ".codex/skills/paper-fetch-skill"
                _write_file(legacy / "SKILL.md", "old\n")
                # Invalid new bundle must not remove the previous discovery entry.
                skill = bundle / "skills/paper-fetch-skill/SKILL.md"
                original = skill.read_bytes()
                skill.write_text("corrupt\n")
                rejected = self._run_installer(
                    bundle, fake_bin, home, install_dir=install_root
                )
                self.assertNotEqual(rejected.returncode, 0)
                self.assertEqual((legacy / "SKILL.md").read_text(), "old\n")
                skill.write_bytes(original)
                for _ in range(2):
                    _write_file(target / "stale.md", "stale\n")
                    installed = self._run_installer(
                        bundle, fake_bin, home, install_dir=install_root
                    )
                    self.assertEqual(installed.returncode, 0, installed.stderr)
                    self.assertEqual((target / "SKILL.md").read_bytes(), original)
                    self.assertFalse((target / "stale.md").exists())
                    self.assertTrue(legacy.exists())
                _write_file(legacy / "SKILL.md", "legacy\n")
                removed = self._run_installer(
                    bundle, fake_bin, home, "--uninstall", install_dir=install_root
                )
                self.assertEqual(removed.returncode, 0, removed.stderr)
                self.assertFalse(target.exists())
                self.assertTrue(legacy.exists())

    def test_managed_user_launcher_runs_without_activation_and_is_uninstalled(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir).resolve()
            bundle, fake_bin, home = self._create_bundle(root)
            write_posix_command_wrappers(bundle)
            _write_checksums(bundle)
            install_root = root / 'runtime $HOME `test` "quoted"'
            launcher = home / ".local/bin/paper-fetch"
            interpreter = root / "recording-interpreter"
            _write_executable(interpreter, '#!/bin/sh\nprintf "%s\\n" "$PATH" "$@"\n')

            installed = self._run_installer(
                bundle,
                fake_bin,
                home,
                "--skip-browser-prepare",
                install_dir=install_root,
            )
            self.assertEqual(installed.returncode, 0, installed.stderr)
            self.assertTrue(launcher.is_file())
            self.assertFalse(launcher.is_symlink())
            self.assertEqual(launcher.stat().st_mode & 0o777, 0o755)
            self.assertEqual(
                launcher.read_text(encoding="utf-8").splitlines()[:3],
                [
                    "#!/usr/bin/env bash",
                    "# BEGIN paper-fetch offline managed",
                    "# paper-fetch-user-launcher-v1",
                ],
            )
            for entrypoint in (launcher, install_root / "bin/paper-fetch"):
                with self.subTest(entrypoint=entrypoint):
                    result = subprocess.run(
                        [str(entrypoint), "--query", "two words"],
                        env={
                            "HOME": str(home),
                            "PATH": "/usr/bin:/bin",
                            "PAPER_FETCH_OFFLINE_PYTHON_BIN": str(interpreter),
                        },
                        text=True,
                        capture_output=True,
                        check=False,
                        timeout=10,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    bundled_path = ":".join(
                        str(install_root / part)
                        for part in ("bin", "formula-tools/bin", "image-tools/bin")
                    )
                    path, *args = result.stdout.splitlines()
                    self.assertEqual(path, f"{bundled_path}:/usr/bin:/bin")
                    self.assertEqual(args[-2:], ["--query", "two words"])

            removed = self._run_installer(
                bundle,
                fake_bin,
                home,
                "--uninstall",
                "--python",
                str(root / "missing-python"),
                install_dir=install_root,
            )
            self.assertEqual(removed.returncode, 0, removed.stderr)
            self.assertFalse(launcher.exists())
            self.assertFalse(launcher.is_symlink())

    def test_launcher_management_preserves_unowned_files_and_symlinks(self) -> None:
        for component in (None, ".local/bin/paper-fetch", ".local/bin", ".local"):
            with (
                self.subTest(component=component),
                tempfile.TemporaryDirectory() as tmpdir,
            ):
                root = Path(tmpdir)
                bundle, fake_bin, home = self._create_bundle(root)
                launcher = home / ".local/bin/paper-fetch"
                symlink = home / component if component else None
                outside = root / "outside"
                if symlink is not None:
                    symlink.parent.mkdir(parents=True, exist_ok=True)
                    is_directory = symlink != launcher
                    if is_directory:
                        outside.mkdir()
                    symlink.symlink_to(outside, target_is_directory=is_directory)

                marker = "# BEGIN paper-fetch offline managed"
                content = (
                    f"#!/usr/bin/env bash\n{marker}\n"
                    '# paper-fetch-user-launcher-v1\nexec "/custom/bin/paper-fetch" "$@"\n'
                    "# END paper-fetch offline managed\necho user-owned\n"
                    if symlink is None
                    else f"{marker}\n"
                )
                _write_file(outside if symlink == launcher else launcher, content)

                installed = self._run_installer(
                    bundle, fake_bin, home, "--skip-browser-prepare"
                )
                self.assertEqual(installed.returncode, 0, installed.stderr)
                self.assertIn(f"Skipping {launcher}", installed.stderr)
                self.assertEqual(launcher.read_text(encoding="utf-8"), content)
                if symlink is not None:
                    self.assertEqual(symlink.readlink(), outside)

                removed = self._run_installer(bundle, fake_bin, home, "--uninstall")
                self.assertEqual(removed.returncode, 0, removed.stderr)
                self.assertEqual(launcher.read_text(encoding="utf-8"), content)
                if symlink is not None:
                    self.assertEqual(symlink.readlink(), outside)

    def test_install_dir_upgrade_cleans_old_payload_and_preserves_offline_env(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            install_root = root / "fixed-install"
            initial = self._run_installer(
                bundle, fake_bin, home, install_dir=install_root
            )
            self.assertEqual(initial.returncode, 0, initial.stderr)

            for stale in ("src", "tests", "wheelhouse", "dist", ".github"):
                _write_file(install_root / stale / "old.txt", "old\n")
            _write_file(install_root / "pyproject.toml", "[project]\n")
            _write_file(
                install_root / "offline.env",
                textwrap.dedent(
                    """
                    ELSEVIER_API_KEY="secret"
                    USER_NOTE="keep"

                    # BEGIN paper-fetch offline managed
                    PAPER_FETCH_DOWNLOAD_DIR="/old/downloads"
                    MATHML_TO_LATEX_NODE_BIN="/old/runtime/site-packages/playwright/driver/node"
                    # END paper-fetch offline managed
                    """
                ).lstrip(),
            )

            _write_file(install_root / "scripts" / "obsolete.py", "old")
            _write_file(install_root / "downloads" / "paper.md", "keep paper")
            _write_file(install_root / "user-file.txt", "keep user file")
            _write_executable(
                bundle / "bin" / "paper-fetch", "#!/usr/bin/env bash\necho upgraded\n"
            )
            _write_checksums(bundle)
            result = self._run_installer(
                bundle, fake_bin, home, install_dir=install_root
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                subprocess.check_output(
                    [str(install_root / "bin" / "paper-fetch"), "--help"], text=True
                ).strip(),
                "upgraded",
            )
            self.assertFalse((install_root / "scripts" / "obsolete.py").exists())
            self.assertEqual(
                (install_root / "downloads" / "paper.md").read_text(), "keep paper"
            )
            self.assertEqual(
                (install_root / "user-file.txt").read_text(), "keep user file"
            )
            self.assertEqual(list(install_root.glob(".paper-fetch-update.*")), [])
            for stale in (
                "src",
                "tests",
                "wheelhouse",
                "dist",
                ".github",
                "pyproject.toml",
            ):
                self.assertFalse((install_root / stale).exists(), stale)
            self.assertTrue(
                (
                    install_root
                    / "runtime"
                    / "site-packages"
                    / "paper_fetch"
                    / "__init__.py"
                ).exists()
            )
            offline_env = (install_root / "offline.env").read_text(encoding="utf-8")
            self.assertIn('ELSEVIER_API_KEY="secret"', offline_env)
            self.assertIn('USER_NOTE="keep"', offline_env)
            self.assertNotIn("/old/downloads", offline_env)
            self.assertNotIn(
                "/old/runtime/site-packages/playwright/driver/node", offline_env
            )
            for key in ("MATHML_TO_LATEX_NODE_BIN", "PLAYWRIGHT_NODEJS_PATH"):
                self.assertIn(
                    f'{key}="{install_root / "runtime/node/bin/node"}"', offline_env
                )
            self.assertIn(
                f'PAPER_FETCH_DOWNLOAD_DIR="{install_root / "downloads"}"', offline_env
            )
            self.assertIn(
                f'PAPER_FETCH_IMAGE_TOOLS_DIR="{install_root / "image-tools"}"',
                offline_env,
            )

    def test_runtime_upgrade_rolls_back_before_config_changes(self) -> None:
        cases = (
            "copy_start",
            "copy_partial",
            "staged_checksum",
            "staged_entry",
            "replace",
            "rollback_restore",
            "installed_skill",
            "marker",
            "smoke",
        )
        for fault in cases:
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmpdir:
                root = Path(tmpdir)
                bundle, fake_bin, home = self._create_bundle(root)
                install_root = root / "installed"
                initial = self._run_installer(
                    bundle, fake_bin, home, install_dir=install_root
                )
                self.assertEqual(initial.returncode, 0, initial.stderr)
                _write_file(install_root / "downloads" / "paper.md", "keep paper")
                _write_file(install_root / "user-file.txt", "keep user file")
                _write_file(install_root / "src" / "old.txt", "old source")
                _write_file(install_root / "scripts" / "old-managed.py", "old script")
                _write_file(install_root / "offline.env", 'ELSEVIER_API_KEY="keep"\n')
                preserved = {
                    path: path.read_bytes()
                    for directory in (install_root, home)
                    for path in directory.rglob("*")
                    if path.is_file()
                }
                # A new launcher makes a partially applied update observable.
                _write_executable(
                    bundle / "bin" / "paper-fetch",
                    "#!/usr/bin/env bash\necho new-launcher\n",
                )
                if fault == "smoke":
                    _write_executable(
                        bundle / "bin" / "paper-fetch",
                        "#!/usr/bin/env bash\necho injected-smoke >&2\nexit 76\n",
                    )
                _write_checksums(bundle)
                expected_code = 1
                if fault.startswith(("copy", "staged")):
                    expected_code = (
                        71
                        if fault == "copy_start"
                        else 72
                        if fault == "copy_partial"
                        else 1
                    )
                    action = {
                        "copy_start": 'echo "injected copy start" >&2; exit 71',
                        "copy_partial": '/bin/cp -a "$2/runtime" "$3/runtime"; echo "injected partial copy" >&2; exit 72',
                        "staged_checksum": '/bin/cp "$@"; echo corrupt >> "$3/runtime/site-packages/paper_fetch/__init__.py"; exit 0',
                        "staged_entry": '/bin/cp "$@"; chmod -x "$3/bin/paper-fetch"; exit 0',
                    }[fault]
                    _write_executable(
                        fake_bin / "cp",
                        f"""#!/usr/bin/env bash
if [[ "$1" == "-a" && "$3" == *"/.paper-fetch-update."*/staged/ ]]; then
  {action}
fi
exec /bin/cp "$@"
""",
                    )
                elif fault in {"replace", "installed_skill", "rollback_restore"}:
                    expected_code = 2 if fault == "installed_skill" else 73
                    action = (
                        'echo "injected replace" >&2; exit 73'
                        if fault != "installed_skill"
                        else '/bin/mv "$@"; echo corrupt >> "$2/paper-fetch-skill/references/tool-contract.md"; exit 0'
                    )
                    component = "skills" if fault == "installed_skill" else "runtime"
                    restore_fault = (
                        'if [[ "$1" == *"/.paper-fetch-update."*/backup/bin ]]; then exit 74; fi'
                        if fault == "rollback_restore"
                        else ""
                    )
                    _write_executable(
                        fake_bin / "mv",
                        f"""#!/usr/bin/env bash
{restore_fault}
if [[ "$1" == *"/.paper-fetch-update."*/staged/{component} ]]; then
  {action}
fi
exec /bin/mv "$@"
""",
                    )
                elif fault == "marker":
                    expected_code = 1
                    _write_executable(
                        fake_bin / "mv",
                        """#!/usr/bin/env bash
if [[ "$1" == *"/.paper-fetch-update."*/staged/runtime ]]; then
  /bin/mv "$@"
  mkdir "$2/python-bin"
  exit 0
fi
exec /bin/mv "$@"
""",
                    )
                else:
                    expected_code = 76
                result = self._run_installer(
                    bundle,
                    fake_bin,
                    home,
                    install_dir=install_root,
                    skip_smoke=fault != "smoke",
                )
                self.assertEqual(
                    result.returncode, expected_code, result.stdout + result.stderr
                )
                self.assertIn("restoring previous payload", result.stderr)
                transactions = list(install_root.glob(".paper-fetch-update.*"))
                if fault == "rollback_restore":
                    self.assertEqual(len(transactions), 1)
                    backup = transactions[0] / "backup"
                    self.assertIn(str(backup), result.stderr)
                    self.assertIn("Runtime rollback failed", result.stderr)
                else:
                    self.assertEqual(transactions, [])
                for path, content in preserved.items():
                    actual_path = path
                    if fault == "rollback_restore" and path.is_relative_to(
                        install_root / "bin"
                    ):
                        actual_path = backup / path.relative_to(install_root)
                    self.assertEqual(actual_path.read_bytes(), content, str(path))
                for launcher in (
                    install_root / "bin" / "paper-fetch",
                    install_root / "runtime" / "paper-fetch-python",
                ):
                    if fault == "rollback_restore" and launcher.parent.name == "bin":
                        launcher = backup / launcher.relative_to(install_root)
                    probe = subprocess.run(
                        [str(launcher), "--help"], capture_output=True
                    )
                    self.assertEqual(probe.returncode, 0)

    def test_install_rejects_home_before_removing_existing_content(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            sentinel = home / "src" / "keep.txt"
            _write_file(sentinel, "keep\n")

            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                install_dir=home,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Refusing to install into HOME", result.stderr)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep\n")
            self.assertFalse((home / ".bashrc").exists())
            self.assertFalse((home / ".codex").exists())
            self.assertFalse((home / ".agents").exists())

    def test_install_rejects_nonempty_unowned_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            install_root = root / "unowned"
            sentinel = install_root / "src" / "keep.txt"
            _write_file(sentinel, "keep\n")

            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                install_dir=install_root,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("non-empty unowned install directory", result.stderr)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep\n")
            self.assertFalse((home / ".bashrc").exists())
            self.assertFalse((home / ".codex").exists())
            self.assertFalse((home / ".agents").exists())

    def test_install_rejects_home_ancestor_before_removing_existing_content(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            sentinel = root / "keep.txt"
            _write_file(sentinel, "keep\n")

            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                install_dir=root,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("ancestor of HOME", result.stderr)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep\n")
            self.assertTrue(bundle.is_dir())
            self.assertFalse((home / ".bashrc").exists())
            self.assertFalse((home / ".codex").exists())
            self.assertFalse((home / ".agents").exists())

    def test_install_rejects_symlink_to_nonempty_unowned_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            actual_target = root / "actual-unowned"
            sentinel = actual_target / "src" / "keep.txt"
            _write_file(sentinel, "keep\n")
            install_link = root / "install-link"
            install_link.symlink_to(actual_target, target_is_directory=True)

            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                install_dir=install_link,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("non-empty unowned install directory", result.stderr)
            self.assertTrue(install_link.is_symlink())
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep\n")
            self.assertFalse((home / ".bashrc").exists())

    def test_install_allows_existing_empty_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            install_root = root / "empty"
            install_root.mkdir()

            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                install_dir=install_root,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((install_root / "runtime" / "python-bin").is_file())

    def test_shell_startup_blocks_set_headless_without_legacy_browser_paths(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            bash_install = root / "bash-install"
            fish_install = root / "fish-install"

            bash_result = self._run_installer(
                bundle,
                fake_bin,
                home,
                shell="/bin/bash",
                install_dir=bash_install,
            )
            fish_result = self._run_installer(
                bundle,
                fake_bin,
                home,
                shell="/usr/bin/fish",
                install_dir=fish_install,
            )

            self.assertEqual(bash_result.returncode, 0, bash_result.stderr)
            self.assertEqual(fish_result.returncode, 0, fish_result.stderr)
            bashrc = (home / ".bashrc").read_text(encoding="utf-8")
            fish_config = (
                home / ".config" / "fish" / "conf.d" / "paper-fetch-offline.fish"
            ).read_text(encoding="utf-8")
            self.assertIn(
                f'export PAPER_FETCH_ENV_FILE="{bash_install / "offline.env"}"',
                bashrc,
            )
            self.assertIn(
                f'set -gx PAPER_FETCH_ENV_FILE "{fish_install / "offline.env"}"',
                fish_config,
            )
            self.assertIn(
                f'export PAPER_FETCH_IMAGE_TOOLS_DIR="{bash_install / "image-tools"}"',
                bashrc,
            )
            self.assertIn(
                f'set -gx PAPER_FETCH_IMAGE_TOOLS_DIR "{fish_install / "image-tools"}"',
                fish_config,
            )
            self.assertIn('export PAPER_FETCH_BROWSER_HEADLESS="true"', bashrc)
            self.assertIn('set -gx PAPER_FETCH_BROWSER_HEADLESS "true"', fish_config)
            self.assertIn("export MATHML_TO_LATEX_NODE_BIN=", bashrc)
            self.assertIn("set -gx MATHML_TO_LATEX_NODE_BIN ", fish_config)
            self.assertIn('export PYTHONUTF8="1"', bashrc)
            self.assertIn('set -gx PYTHONUTF8 "1"', fish_config)
            self.assertIn('export PYTHONIOENCODING="utf-8"', bashrc)
            self.assertIn('set -gx PYTHONIOENCODING "utf-8"', fish_config)
            self.assertNotIn("PLAYWRIGHT_BROWSERS_PATH", bashrc + fish_config)

    def test_unknown_preset_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bundle, fake_bin, home = self._create_bundle(Path(tmpdir))

            result = self._run_installer(bundle, fake_bin, home, "--preset=desktop")

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("--preset must be headless or headful", result.stderr)

    def test_macos_bundle_headful_preset_sets_headless_false(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bundle, fake_bin, home = self._create_bundle(
                Path(tmpdir),
                target_platform="macos",
                target_arch="arm64",
                uname_kernel="Darwin",
                uname_machine="arm64",
            )

            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                "--preset=headful",
                extra_env={"DISPLAY": "", "WAYLAND_DISPLAY": ""},
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            offline_env = (bundle / "offline.env").read_text(encoding="utf-8")
            self.assertNotIn("CLOAKBROWSER_", offline_env)
            self.assertIn('PAPER_FETCH_BROWSER_HEADLESS="false"', offline_env)
            self.assertIn(
                "Default browser backend: Scrapling Chromium (headless: false)",
                result.stdout,
            )
            self.assertIn("--prepare-browsers", result.stdout)

    def test_macos_host_below_manifest_minimum_is_rejected_before_writes(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(
                root,
                python_version="3.14.0",
                target_platform="macos",
                target_arch="arm64",
                uname_kernel="Darwin",
                uname_machine="arm64",
                minimum_macos_version="15.0",
                host_macos_version="14.7.5",
            )
            install_root = root / "installed"

            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                install_dir=install_root,
                shell="/bin/zsh",
            )

            self.assertNotEqual(result.returncode, 0)
            diagnostic = result.stdout + result.stderr
            self.assertIn("requires macOS 15.0 or newer", diagnostic)
            self.assertIn("detected macOS 14.7.5", diagnostic)
            self.assertFalse(install_root.exists())
            self.assertFalse((home / ".zshrc").exists())
            self.assertFalse((home / ".codex").exists())
            self.assertFalse((home / ".agents").exists())

    def test_macos_rejects_rosetta_python_before_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(
                root,
                python_version="3.14.0",
                target_platform="macos",
                target_arch="arm64",
                uname_kernel="Darwin",
                uname_machine="arm64",
                python_machine="x86_64",
                python_soabi="cpython-314-darwin",
            )
            install_root = root / "installed"

            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                install_dir=install_root,
                shell="/bin/zsh",
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn(
                "requires Python interpreter architecture arm64", result.stderr
            )
            self.assertIn("detected x86_64", result.stderr)
            self.assertFalse(install_root.exists())
            self.assertFalse((home / ".zshrc").exists())
            self.assertFalse((home / ".codex").exists())
            self.assertFalse((home / ".agents").exists())

    def test_macos_rejects_nonstandard_cpython_abi_before_writes(self) -> None:
        cases = (
            {
                "name": "free-threaded",
                "python_soabi": "cpython-314t-darwin",
                "python_abi_flags": "t",
                "python_gil_disabled": True,
                "diagnostic": "standard GIL CPython",
            },
            {
                "name": "debug",
                "python_soabi": "cpython-314d-darwin",
                "python_abi_flags": "d",
                "python_gil_disabled": False,
                "diagnostic": "standard GIL CPython",
            },
            {
                "name": "nonstandard-soabi",
                "python_soabi": "custom-314-darwin",
                "python_abi_flags": "",
                "python_gil_disabled": False,
                "diagnostic": "standard SOABI cpython-314-*",
            },
        )
        for case in cases:
            with (
                self.subTest(case=case["name"]),
                tempfile.TemporaryDirectory() as tmpdir,
            ):
                root = Path(tmpdir)
                bundle, fake_bin, home = self._create_bundle(
                    root,
                    python_version="3.14.0",
                    target_platform="macos",
                    target_arch="arm64",
                    uname_kernel="Darwin",
                    uname_machine="arm64",
                    python_machine="arm64",
                    python_soabi=case["python_soabi"],
                    python_abi_flags=case["python_abi_flags"],
                    python_gil_disabled=case["python_gil_disabled"],
                )
                install_root = root / "installed"

                result = self._run_installer(
                    bundle,
                    fake_bin,
                    home,
                    install_dir=install_root,
                    shell="/bin/zsh",
                )

                self.assertNotEqual(result.returncode, 0)
                self.assertIn(case["diagnostic"], result.stderr)
                self.assertFalse(install_root.exists())
                self.assertFalse((home / ".zshrc").exists())
                self.assertFalse((home / ".codex").exists())
                self.assertFalse((home / ".agents").exists())

    def test_macos_quarantine_fails_before_user_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(
                root,
                target_platform="macos",
                target_arch="arm64",
                uname_kernel="Darwin",
                uname_machine="arm64",
            )
            install_root = root / "installed"
            quarantined_library = bundle / "formula-tools" / "lib" / "libgmp.dylib"
            _write_file(quarantined_library, "fake dylib\n")
            _write_checksums(bundle)

            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                install_dir=install_root,
                shell="/bin/zsh",
                extra_env={
                    "PAPER_FETCH_TEST_QUARANTINED_PATH": str(quarantined_library),
                    # A real bundle can emit megabytes of provenance attributes.
                    # The quarantine match must not be lost to pipefail/SIGPIPE
                    # when grep exits after an early match.
                    "PAPER_FETCH_TEST_XATTR_NOISE_LINES": "20000",
                },
            )

            self.assertNotEqual(result.returncode, 0)
            diagnostic = result.stdout + result.stderr
            self.assertIn("macOS quarantine is present", diagnostic)
            self.assertIn("within the offline bundle", diagnostic)
            self.assertIn("xattr -dr com.apple.quarantine", diagnostic)
            self.assertFalse(install_root.exists())
            self.assertFalse((home / ".zshrc").exists())
            self.assertFalse((home / ".codex").exists())
            self.assertFalse((home / ".agents").exists())
            self.assertFalse((home / ".local/bin").exists())
            self.assertFalse((home / ".local/bin").is_symlink())

    def test_macos_checksum_failure_precedes_quarantine_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(
                root,
                target_platform="macos",
                target_arch="arm64",
                uname_kernel="Darwin",
                uname_machine="arm64",
            )
            quarantined_node = bundle / "runtime" / "node" / "bin" / "node"
            quarantined_node.write_text("tampered\n", encoding="utf-8")
            install_root = root / "installed"

            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                install_dir=install_root,
                shell="/bin/zsh",
                extra_env={"PAPER_FETCH_TEST_QUARANTINED_PATH": str(quarantined_node)},
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Verifying bundled file checksums", result.stdout)
            self.assertNotIn("macOS quarantine is present", result.stderr)
            self.assertFalse(install_root.exists())
            self.assertFalse((home / ".zshrc").exists())

    def test_unlisted_runtime_payload_is_rejected_before_bundled_python_runs(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            install_root = root / "installed"
            execution_sentinel = root / "sitecustomize-ran"
            injected = bundle / "runtime" / "site-packages" / "sitecustomize.py"
            _write_file(
                injected,
                "from pathlib import Path\n"
                f"Path({str(execution_sentinel)!r}).write_text('ran', encoding='utf-8')\n",
            )

            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                install_dir=install_root,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("unlisted payload file(s)", result.stderr)
            self.assertIn("runtime/site-packages/sitecustomize.py", result.stderr)
            self.assertFalse(execution_sentinel.exists())
            self.assertFalse(install_root.exists())
            self.assertFalse((home / ".bashrc").exists())
            self.assertFalse((home / ".codex").exists())
            self.assertFalse((home / ".agents").exists())

    @unittest.skipUnless(
        sys.platform.startswith(("linux", "darwin")),
        "POSIX installer regression",
    )
    def test_unlisted_top_level_sitecustomize_is_rejected_before_host_python_import(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            machine = platform.machine().lower()
            target_arch = {"amd64": "x86_64", "aarch64": "arm64"}.get(machine, machine)
            target_platform = "macos" if sys.platform == "darwin" else "linux"
            uname_kernel = "Darwin" if target_platform == "macos" else "Linux"
            bundle, fake_bin, home = self._create_bundle(
                root,
                target_platform=target_platform,
                target_arch=target_arch,
                manifest_python_tag=_python_tag(platform.python_version()),
                uname_kernel=uname_kernel,
                uname_machine=target_arch,
            )
            install_root = root / "installed"
            execution_sentinel = root / "sitecustomize-ran"
            _write_file(
                bundle / "sitecustomize.py",
                "from pathlib import Path\n"
                f"Path({str(execution_sentinel)!r}).write_text('ran', encoding='utf-8')\n",
            )

            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                install_dir=install_root,
                extra_env={
                    "PAPER_FETCH_OFFLINE_PYTHON_BIN": sys.executable,
                    "PYTHONPATH": str(bundle),
                },
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("unlisted payload file(s)", result.stderr)
            self.assertIn("sitecustomize.py", result.stderr)
            self.assertFalse(execution_sentinel.exists())
            self.assertFalse(install_root.exists())
            self.assertFalse((home / ".bashrc").exists())
            self.assertFalse((home / ".codex").exists())
            self.assertFalse((home / ".agents").exists())

    def test_macos_xattr_inspection_error_fails_closed_before_user_writes(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(
                root,
                target_platform="macos",
                target_arch="arm64",
                uname_kernel="Darwin",
                uname_machine="arm64",
            )
            install_root = root / "installed"

            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                install_dir=install_root,
                shell="/bin/zsh",
                extra_env={"PAPER_FETCH_TEST_XATTR_ERROR": "1"},
            )

            self.assertNotEqual(result.returncode, 0)
            diagnostic = result.stdout + result.stderr
            self.assertIn(
                "Could not recursively inspect macOS quarantine attributes",
                diagnostic,
            )
            self.assertIn("simulated permission denied", diagnostic)
            self.assertFalse(install_root.exists())
            self.assertFalse((home / ".zshrc").exists())
            self.assertFalse((home / ".codex").exists())
            self.assertFalse((home / ".agents").exists())

    def test_macos_user_config_uses_application_support(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bundle, fake_bin, home = self._create_bundle(
                Path(tmpdir),
                target_platform="macos",
                target_arch="arm64",
                uname_kernel="Darwin",
                uname_machine="arm64",
            )
            macos_env = (
                home / "Library" / "Application Support" / "paper-fetch" / ".env"
            )
            _write_file(macos_env, 'USER_NOTE="keep"\n')

            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                "--user-config",
                shell="/bin/zsh",
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(macos_env.is_file())
            self.assertIn(
                f'PAPER_FETCH_DOWNLOAD_DIR="{bundle / "downloads"}"',
                macos_env.read_text(encoding="utf-8"),
            )
            self.assertFalse((home / ".config" / "paper-fetch" / ".env").exists())

            uninstall = self._run_installer(
                bundle,
                fake_bin,
                home,
                "--uninstall",
                shell="/bin/zsh",
            )

            self.assertEqual(uninstall.returncode, 0, uninstall.stderr)
            uninstalled_env = macos_env.read_text(encoding="utf-8")
            self.assertIn('USER_NOTE="keep"', uninstalled_env)
            self.assertNotIn("# BEGIN paper-fetch offline managed", uninstalled_env)

    def test_cli_skill_install_does_not_register_protocol_services(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            cli_log = root / "cli.log"
            _write_recording_cli(fake_bin / "codex", cli_log)
            _write_recording_cli(fake_bin / "claude", cli_log)

            result = self._run_installer(bundle, fake_bin, home)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(cli_log.exists())
            self.assertTrue(
                (home / ".agents/skills/paper-fetch-skill/SKILL.md").is_file()
            )

    def test_install_and_uninstall_preserve_codex_config_files_untouched(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            default = home / ".codex" / "config.toml"
            _write_file(default, "# untouched default config\n")
            active_home = root / "active codex"
            active = active_home / "config.toml"
            active_content = (
                '# keep active content\n[mcp_servers.custom]\ncommand="keep"\n'
            )
            _write_file(active, active_content)
            env = {"CODEX_HOME": str(active_home)}
            installed = self._run_installer(bundle, fake_bin, home, extra_env=env)
            self.assertEqual(installed.returncode, 0, installed.stderr)
            self.assertEqual(active.read_text(), active_content)
            self.assertEqual(default.read_text(), "# untouched default config\n")
            removed = self._run_installer(
                bundle, fake_bin, home, "--uninstall", extra_env=env
            )
            self.assertEqual(removed.returncode, 0, removed.stderr)
            self.assertEqual(active.read_text(), active_content)
            self.assertEqual(default.read_text(), "# untouched default config\n")

    def test_missing_codex_cli_writes_config_toml_with_headless_without_browser_paths(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bundle, fake_bin, home = self._create_bundle(Path(tmpdir))

            result = self._run_installer(bundle, fake_bin, home)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((home / ".codex/config.toml").exists())
            self.assertTrue(
                (home / ".agents/skills/paper-fetch-skill/SKILL.md").is_file()
            )

    def test_reused_env_is_the_unactivated_default_until_normal_upgrade(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir).resolve()
            bundle, fake_bin, home = self._create_bundle(root)
            write_posix_command_wrappers(bundle)
            _write_checksums(bundle)
            reused_env = root / 'shared $USER `test` "quoted" }' / "offline.env"
            _write_file(reused_env, "ELSEVIER_API_KEY=existing\n")
            install_root = root / "installed"
            interpreter = root / "recording-interpreter"
            _write_executable(
                interpreter, '#!/bin/sh\nprintf "%s\\n" "$PAPER_FETCH_ENV_FILE"\n'
            )
            marker = install_root / "runtime/default-env-file"
            launchers = (
                home / ".local/bin/paper-fetch",
                install_root / "bin/paper-fetch",
            )

            def assert_launchers(expected, **overrides):
                for launcher in launchers:
                    with self.subTest(launcher=launcher, expected=expected):
                        result = subprocess.run(
                            [str(launcher), "--help"],
                            env={
                                "HOME": str(home),
                                "PATH": "/usr/bin:/bin",
                                "PAPER_FETCH_OFFLINE_PYTHON_BIN": str(interpreter),
                                **overrides,
                            },
                            capture_output=True,
                            text=True,
                            timeout=10,
                            check=False,
                        )
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(result.stdout, f"{expected}\n")

            reused = self._run_installer(
                bundle,
                fake_bin,
                home,
                "--skip-browser-prepare",
                "--reuse-env-file",
                str(reused_env),
                install_dir=install_root,
            )
            self.assertEqual(reused.returncode, 0, reused.stderr)
            self.assertEqual(marker.read_text(), f"{reused_env}\n")
            assert_launchers(reused_env)
            override = str(root / "override.env")
            assert_launchers(override, PAPER_FETCH_ENV_FILE=override)

            upgraded = self._run_installer(
                bundle,
                fake_bin,
                home,
                "--skip-browser-prepare",
                install_dir=install_root,
            )
            self.assertEqual(upgraded.returncode, 0, upgraded.stderr)
            self.assertFalse(marker.exists())
            assert_launchers(install_root / "offline.env")
            self.assertEqual(reused_env.read_text(), "ELSEVIER_API_KEY=existing\n")

    def test_reuse_env_file_keeps_file_untouched_and_activate_script_sets_runtime_dirs(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            reused_env = root / "shared" / "offline.env"
            marker = root / "activate-command-ran"
            sentinel = f"$(touch {marker})"
            reused_payload = (
                'ELSEVIER_API_KEY="secret"\n'
                f'PAPER_FETCH_ACTIVATE_SENTINEL="{sentinel}"\n'
            )
            _write_file(reused_env, reused_payload)

            result = self._run_installer(
                bundle, fake_bin, home, "--reuse-env-file", str(reused_env)
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(reused_env.read_text(encoding="utf-8"), reused_payload)
            self.assertFalse((bundle / "offline.env").exists())

            probe = subprocess.run(
                [
                    "bash",
                    "-lc",
                    (
                        f'source "{bundle / "activate-offline.sh"}"; '
                        'printf "%s\\n%s\\n%s\\n%s\\n%s\\n%s\\n%s\\n" '
                        '"$PAPER_FETCH_ENV_FILE" '
                        '"$PAPER_FETCH_DOWNLOAD_DIR" '
                        '"$PAPER_FETCH_IMAGE_TOOLS_DIR" '
                        '"$MATHML_TO_LATEX_NODE_BIN" '
                        '"$PYTHONUTF8" '
                        '"$PYTHONIOENCODING" '
                        '"$PAPER_FETCH_ACTIVATE_SENTINEL"'
                    ),
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(probe.returncode, 0, probe.stderr)
            self.assertFalse(marker.exists())
            self.assertEqual(
                probe.stdout.splitlines(),
                [
                    str(reused_env),
                    str(bundle / "downloads"),
                    str(bundle / "image-tools"),
                    str(bundle / "runtime" / "node" / "bin" / "node"),
                    "1",
                    "utf-8",
                    sentinel,
                ],
            )

            zsh = shutil.which("zsh")
            if zsh:
                zsh_probe = subprocess.run(
                    [
                        zsh,
                        "-lc",
                        (
                            f'source "{bundle / "activate-offline.sh"}"; '
                            'printf "%s\\n%s\\n%s\\n%s\\n%s\\n%s\\n%s\\n" '
                            '"$PAPER_FETCH_ENV_FILE" '
                            '"$PAPER_FETCH_DOWNLOAD_DIR" '
                            '"$PAPER_FETCH_IMAGE_TOOLS_DIR" '
                            '"$MATHML_TO_LATEX_NODE_BIN" '
                            '"$PYTHONUTF8" '
                            '"$PYTHONIOENCODING" '
                            '"$PAPER_FETCH_ACTIVATE_SENTINEL"'
                        ),
                    ],
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(zsh_probe.returncode, 0, zsh_probe.stderr)
                self.assertEqual(
                    zsh_probe.stdout.splitlines(),
                    [
                        str(reused_env),
                        str(bundle / "downloads"),
                        str(bundle / "image-tools"),
                        str(bundle / "runtime" / "node" / "bin" / "node"),
                        "1",
                        "utf-8",
                        sentinel,
                    ],
                )

    def test_activate_script_parses_dotenv_without_executing_shell_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            marker = root / "default-activate-command-ran"
            sentinel = f"$(touch {marker})"

            result = self._run_installer(bundle, fake_bin, home)

            self.assertEqual(result.returncode, 0, result.stderr)
            offline_env = bundle / "offline.env"
            offline_env.write_text(
                offline_env.read_text(encoding="utf-8")
                + "\n"
                + 'export PAPER_FETCH_SPACED="hello world"\n'
                + f'PAPER_FETCH_ACTIVATE_SENTINEL="{sentinel}"\n',
                encoding="utf-8",
            )

            probe = subprocess.run(
                [
                    "bash",
                    "-lc",
                    (
                        f'source "{bundle / "activate-offline.sh"}"; '
                        'printf "%s\\n%s\\n%s\\n%s\\n%s\\n" '
                        '"$PAPER_FETCH_SPACED" '
                        '"$PAPER_FETCH_ACTIVATE_SENTINEL" '
                        '"$MATHML_TO_LATEX_NODE_BIN" '
                        '"$PYTHONUTF8" '
                        '"$PYTHONIOENCODING"'
                    ),
                ],
                text=True,
                capture_output=True,
                check=False,
            )

            self.assertEqual(probe.returncode, 0, probe.stderr)
            self.assertFalse(marker.exists())
            self.assertEqual(
                probe.stdout.splitlines(),
                [
                    "hello world",
                    sentinel,
                    str(bundle / "runtime" / "node" / "bin" / "node"),
                    "1",
                    "utf-8",
                ],
            )

    def test_activate_script_is_sourceable_from_macos_default_zsh(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bundle, fake_bin, home = self._create_bundle(Path(tmpdir))

            result = self._run_installer(bundle, fake_bin, home)

            self.assertEqual(result.returncode, 0, result.stderr)
            activate_script = (bundle / "activate-offline.sh").read_text(
                encoding="utf-8"
            )
            self.assertIn("${BASH_SOURCE:-}", activate_script)
            self.assertIn("${ZSH_VERSION:-}", activate_script)
            self.assertIn("${(%):-%x}", activate_script)

            zsh = shutil.which("zsh")
            if not zsh:
                self.skipTest("zsh is not installed in this test environment")
            probe = subprocess.run(
                [
                    zsh,
                    "-lc",
                    (
                        f'source "{bundle / "activate-offline.sh"}"; '
                        'printf "%s\\n%s\\n%s\\n" '
                        '"$PAPER_FETCH_ENV_FILE" "$PAPER_FETCH_DOWNLOAD_DIR" "$PAPER_FETCH_IMAGE_TOOLS_DIR"'
                    ),
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(probe.returncode, 0, probe.stderr)
            self.assertEqual(
                probe.stdout.splitlines(),
                [
                    str(bundle / "offline.env"),
                    str(bundle / "downloads"),
                    str(bundle / "image-tools"),
                ],
            )

    def test_zsh_startup_symlink_is_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            zsh_target = home / "config" / "zshrc"
            _write_file(zsh_target, "keep zsh setting\n")
            zsh_link = home / ".zshrc"
            zsh_link.symlink_to(Path("config") / "zshrc")

            result = self._run_installer(bundle, fake_bin, home, shell="/bin/zsh")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(zsh_link.is_symlink())
            installed_content = zsh_target.read_text(encoding="utf-8")
            self.assertIn("keep zsh setting", installed_content)
            self.assertIn("# BEGIN paper-fetch offline managed", installed_content)

            uninstall = self._run_installer(
                bundle, fake_bin, home, "--uninstall", shell="/bin/zsh"
            )

            self.assertEqual(uninstall.returncode, 0, uninstall.stderr)
            self.assertTrue(zsh_link.is_symlink())
            uninstalled_content = zsh_target.read_text(encoding="utf-8")
            self.assertIn("keep zsh setting", uninstalled_content)
            self.assertNotIn("# BEGIN paper-fetch offline managed", uninstalled_content)

    def test_uninstall_removes_user_level_integrations_without_deleting_bundle_data(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            cli_log = root / "cli.log"
            _write_recording_cli(fake_bin / "codex", cli_log)
            _write_recording_cli(fake_bin / "claude", cli_log)

            _write_file(bundle / "offline.env", 'ELSEVIER_API_KEY="secret"\n')
            _write_file(bundle / "bin" / "paper-fetch", "installed\n")
            _write_file(
                home / ".agents" / "skills" / "paper-fetch-skill" / "SKILL.md",
                "codex\n",
            )
            _write_file(
                home
                / ".gemini"
                / "antigravity-cli"
                / "skills"
                / "paper-fetch-skill"
                / "SKILL.md",
                "antigravity\n",
            )
            _write_file(
                home / ".gemini" / "antigravity-cli" / "mcp_config.json",
                json.dumps(
                    {
                        "mcpServers": {
                            "keep-server": {"command": "keep"},
                        }
                    }
                )
                + "\n",
            )
            managed = textwrap.dedent(
                """
                # BEGIN paper-fetch offline managed
                export PAPER_FETCH_ENV_FILE="/old/offline.env"
                # END paper-fetch offline managed
                """
            ).lstrip()
            _write_file(
                home / ".bashrc", f"keep bash before\n{managed}keep bash after\n"
            )
            linux_user_env = home / ".config" / "paper-fetch" / ".env"
            _write_file(
                linux_user_env,
                f'USER_NOTE="keep"\n{managed}',
            )

            result = self._run_installer(bundle, fake_bin, home, "--uninstall")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(bundle.exists())
            self.assertEqual(
                (bundle / "offline.env").read_text(encoding="utf-8"),
                'ELSEVIER_API_KEY="secret"\n',
            )
            self.assertFalse(
                (home / ".agents" / "skills" / "paper-fetch-skill").exists()
            )
            self.assertFalse(
                (
                    home
                    / ".gemini"
                    / "antigravity-cli"
                    / "skills"
                    / "paper-fetch-skill"
                ).exists()
            )
            antigravity_config = json.loads(
                (home / ".gemini" / "antigravity-cli" / "mcp_config.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertIn("keep-server", antigravity_config["mcpServers"])
            self.assertNotIn("paper-fetch", antigravity_config["mcpServers"])
            self.assertEqual(
                (home / ".bashrc").read_text(encoding="utf-8"),
                "keep bash before\nkeep bash after\n",
            )
            self.assertEqual(
                linux_user_env.read_text(encoding="utf-8"),
                'USER_NOTE="keep"\n',
            )
            calls = [
                line.split("\t")
                for line in (
                    cli_log.read_text(encoding="utf-8").splitlines()
                    if cli_log.exists()
                    else []
                )
            ]
            self.assertFalse(any(call[:2] == ["codex", "mcp"] for call in calls))
            self.assertFalse(any(call[:3] == ["codex", "mcp", "add"] for call in calls))
            self.assertIn("Install directory was left in place", result.stdout)

    def test_uninstall_without_installer_manifest_keeps_default_markers(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bundle, fake_bin, home = self._create_bundle(Path(tmpdir))
            managed = textwrap.dedent(
                """
                keep before
                # BEGIN paper-fetch offline managed
                export PAPER_FETCH_ENV_FILE="/old/offline.env"
                # END paper-fetch offline managed
                keep after
                """
            ).lstrip()
            _write_file(home / ".bashrc", managed)
            (bundle / "installer" / "manifest.json").unlink()

            result = self._run_installer(bundle, fake_bin, home, "--uninstall")

            self.assertEqual(result.returncode, 0, result.stderr)
            startup = (home / ".bashrc").read_text(encoding="utf-8")
            self.assertIn("keep before", startup)
            self.assertIn("keep after", startup)
            self.assertNotIn("# BEGIN paper-fetch offline managed", startup)

    def test_purge_removes_install_directory_after_user_level_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            install_root = root / "installed"
            result = self._run_installer(
                bundle, fake_bin, home, install_dir=install_root
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(install_root.exists())

            purge = self._run_installer(
                bundle, fake_bin, home, "--purge", install_dir=install_root
            )

            self.assertEqual(purge.returncode, 0, purge.stderr)
            self.assertFalse(install_root.exists())
            self.assertIn("Install directory deleted", purge.stdout)

    def test_purge_from_installed_copy_allows_owned_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            install_root = root / "installed"
            result = self._run_installer(
                bundle, fake_bin, home, install_dir=install_root
            )
            self.assertEqual(result.returncode, 0, result.stderr)

            purge = self._run_installer(
                install_root,
                fake_bin,
                home,
                "--purge",
                install_dir=install_root,
            )

            self.assertEqual(purge.returncode, 0, purge.stderr)
            self.assertFalse(install_root.exists())
            self.assertIn("Install directory deleted", purge.stdout)

    def test_purge_normalizes_owned_dot_path_before_deletion(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            install_root = root / "installed"
            result = self._run_installer(
                bundle, fake_bin, home, install_dir=install_root
            )
            self.assertEqual(result.returncode, 0, result.stderr)

            purge = self._run_installer(
                bundle,
                fake_bin,
                home,
                "--purge",
                install_dir=f"{install_root}/.",
            )

            self.assertEqual(purge.returncode, 0, purge.stderr)
            self.assertFalse(install_root.exists())
            self.assertIn(f"Install directory deleted: {install_root}", purge.stdout)

    def test_purge_rejects_owned_symlink_before_removing_integrations(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            install_root = root / "installed"
            initial = self._run_installer(
                bundle,
                fake_bin,
                home,
                install_dir=install_root,
            )
            self.assertEqual(initial.returncode, 0, initial.stderr)
            sentinel = install_root / "keep.txt"
            _write_file(sentinel, "keep\n")
            install_link = root / "installed-link"
            install_link.symlink_to(install_root, target_is_directory=True)
            installed_skill = (
                home / ".agents" / "skills" / "paper-fetch-skill" / "SKILL.md"
            )
            self.assertTrue(installed_skill.is_file())

            purge = self._run_installer(
                bundle,
                fake_bin,
                home,
                "--purge",
                install_dir=f"{install_link}/.",
            )

            self.assertNotEqual(purge.returncode, 0)
            self.assertIn("symbolic-link install directory", purge.stderr)
            self.assertTrue(install_link.is_symlink())
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep\n")
            self.assertTrue(installed_skill.is_file())

    def test_purge_rejects_uninstalled_bundle_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bundle, fake_bin, home = self._create_bundle(Path(tmpdir))

            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                "--purge",
                install_dir=bundle,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn(
                "without the runtime/python-bin installer marker", result.stderr
            )
            self.assertTrue(bundle.is_dir())

    def test_purge_requires_install_marker_for_every_owned_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            uninstalled_target = root / "other-unpacked-bundle"
            uninstalled_target.mkdir()
            shutil.copy2(
                bundle / "offline-manifest.json",
                uninstalled_target / "offline-manifest.json",
            )
            sentinel = uninstalled_target / "keep.txt"
            _write_file(sentinel, "keep\n")
            skill = home / ".agents" / "skills" / "paper-fetch-skill" / "SKILL.md"
            _write_file(skill, "owned user skill\n")

            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                "--purge",
                install_dir=uninstalled_target,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn(
                "without the runtime/python-bin installer marker",
                result.stderr,
            )
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep\n")
            self.assertTrue(skill.is_file())

    def test_purge_rejects_home_before_removing_integrations(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            managed = textwrap.dedent(
                """
                keep setting
                # BEGIN paper-fetch offline managed
                export PAPER_FETCH_ENV_FILE="/old/offline.env"
                # END paper-fetch offline managed
                """
            ).lstrip()
            _write_file(home / ".zshrc", managed)
            skill = home / ".agents" / "skills" / "paper-fetch-skill" / "SKILL.md"
            _write_file(skill, "owned user skill\n")

            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                "--purge",
                install_dir=home,
                shell="/bin/zsh",
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Refusing to purge HOME", result.stderr)
            self.assertTrue(home.is_dir())
            self.assertTrue(skill.is_file())
            self.assertEqual((home / ".zshrc").read_text(encoding="utf-8"), managed)

    def test_purge_rejects_home_ancestor_before_removing_integrations(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            skill = home / ".agents" / "skills" / "paper-fetch-skill" / "SKILL.md"
            _write_file(skill, "owned user skill\n")

            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                "--purge",
                install_dir=root,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("ancestor of HOME", result.stderr)
            self.assertTrue(root.is_dir())
            self.assertTrue(skill.is_file())

    def test_purge_requires_owned_target_manifest_before_removing_integrations(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle, fake_bin, home = self._create_bundle(root)
            unowned_target = root / "unowned"
            _write_file(unowned_target / "keep.txt", "keep\n")
            skill = home / ".agents" / "skills" / "paper-fetch-skill" / "SKILL.md"
            _write_file(skill, "owned user skill\n")

            result = self._run_installer(
                bundle,
                fake_bin,
                home,
                "--purge",
                install_dir=unowned_target,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("without an owned offline-manifest.json", result.stderr)
            self.assertTrue((unowned_target / "keep.txt").is_file())
            self.assertTrue(skill.is_file())

    def test_matching_manifest_and_interpreter_tags_are_accepted(self) -> None:
        for python_version, python_tag in (
            ("3.11.9", "cp311"),
            ("3.12.7", "cp312"),
            ("3.13.3", "cp313"),
            ("3.14.0", "cp314"),
        ):
            with (
                self.subTest(python_tag=python_tag),
                tempfile.TemporaryDirectory() as tmpdir,
            ):
                bundle, fake_bin, home = self._create_bundle(
                    Path(tmpdir),
                    python_version=python_version,
                    manifest_python_tag=python_tag,
                )

                result = self._run_installer(bundle, fake_bin, home)

            self.assertEqual(result.returncode, 0, result.stderr)

    def test_skill_hash_drift_is_rejected_after_bundle_checksum_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bundle, fake_bin, home = self._create_bundle(Path(tmpdir))
            reference = (
                bundle
                / "skills"
                / "paper-fetch-skill"
                / "references"
                / "tool-contract.md"
            )
            reference.write_text("changed after manifest\n", encoding="utf-8")
            _write_checksums(bundle)

            result = self._run_installer(bundle, fake_bin, home)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("skill bundle integrity check failed", result.stderr)
            self.assertIn("references/tool-contract.md", result.stderr)

    def test_missing_skill_reference_is_rejected_after_checksum_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bundle, fake_bin, home = self._create_bundle(Path(tmpdir))
            reference = (
                bundle
                / "skills"
                / "paper-fetch-skill"
                / "references"
                / "tool-contract.md"
            )
            reference.unlink()
            _write_checksums(bundle)

            result = self._run_installer(bundle, fake_bin, home)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("skill bundle integrity check failed", result.stderr)
            self.assertIn("references/tool-contract.md", result.stderr)

    def test_mismatched_manifest_and_interpreter_tag_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bundle, fake_bin, home = self._create_bundle(
                Path(tmpdir),
                python_version="3.12.1",
                manifest_python_tag="cp313",
            )

            result = self._run_installer(bundle, fake_bin, home)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("bundle requires CPython cp313", result.stderr)
            self.assertIn("detected Python 3.12.1 (cp312)", result.stderr)


if __name__ == "__main__":
    unittest.main()


@pytest.mark.parametrize("target", ["linux", "macos"])
@pytest.mark.parametrize(
    "mode,expected",
    [
        ("ready", "ready"),
        ("not ready", "not ready"),
        ("missing", "not ready"),
        ("cancelled", "not ready"),
        ("error", "not ready"),
        ("skip", "skipped"),
    ],
)
def test_installer_browser_results_follow_current_run(tmp_path, target, mode, expected):
    harness = OfflineInstallTests()
    host = (
        {}
        if target == "linux"
        else {
            "target_platform": "macos",
            "target_arch": "arm64",
            "uname_kernel": "Darwin",
            "uname_machine": "arm64",
        }
    )
    bundle, fake_bin, home = harness._create_bundle(tmp_path, **host)
    install_root = tmp_path / "installed"
    # An owned prior install may contain results from a different run.
    initial = harness._run_installer(
        bundle, fake_bin, home, "--non-interactive", install_dir=install_root
    )
    assert initial.returncode == 0, initial.stderr
    result_path = install_root / "browser-setup-results.txt"
    result_path.write_text("Browser preparation: ready\nSTALE_RESULT\n")
    args = ["--non-interactive"]
    if mode == "skip":
        args.append("--skip-browser-prepare")
    result = harness._run_installer(
        bundle,
        fake_bin,
        home,
        *args,
        install_dir=install_root,
        extra_env={
            "PAPER_FETCH_TEST_PREPARATION_STATE": mode
            if mode in {"ready", "not ready", "missing"}
            else "ready",
            "PAPER_FETCH_TEST_PREPARATION_EXIT": "130"
            if mode == "cancelled"
            else "17"
            if mode == "error"
            else "0",
        },
    )
    assert result.returncode == 0, result.stderr
    assert "Offline installation complete" in result.stdout
    assert f"Browser preparation: {expected}" in result.stdout
    assert ("Retry:" in result.stdout) == (expected == "not ready")
    assert "STALE_RESULT" not in result.stdout
    if mode == "skip":
        assert "Prepare manually:" in result.stdout
        assert "Browser preparation results:" not in result.stdout
        assert not result_path.exists()
        assert "POST_INSTALL_SETUP" not in result.stdout
    else:
        assert (
            result_path.read_text().splitlines()[0]
            == f"Browser preparation: {expected}"
        )
        assert "STALE_RESULT" not in result_path.read_text()
        assert result.stdout.count("POST_INSTALL_SETUP") == 1
        assert "Browser preparation results:" in result.stdout
    if expected == "not ready":
        assert "--prepare-browsers" in result.stdout.split("Retry:", 1)[1]


@pytest.mark.parametrize("exit_code", [0, 7])
def test_texmath_smoke_captures_version_and_only_prints_failures(tmp_path, exit_code):
    harness = OfflineInstallTests()
    bundle, fake_bin, home = harness._create_bundle(tmp_path)
    _write_executable(
        bundle / "formula-tools/bin/texmath",
        f"""\
        #!/usr/bin/env bash
        [ "$1" = "--version" ] || exit 91
        echo TEXMATH_STDOUT
        echo TEXMATH_STDERR >&2
        exit {exit_code}
    """,
    )
    _write_checksums(bundle)
    result = harness._run_installer(
        bundle,
        fake_bin,
        home,
        "--non-interactive",
        "--skip-browser-prepare",
        skip_smoke=False,
    )
    if exit_code:
        assert result.returncode != 0
        assert "texmath smoke check failed" in result.stderr
        assert "TEXMATH_STDOUT" in result.stderr and "TEXMATH_STDERR" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert "TEXMATH_STDOUT" not in result.stdout + result.stderr
        assert "TEXMATH_STDERR" not in result.stdout + result.stderr


@pytest.mark.parametrize("exit_code", [0, 7])
def test_windows_texmath_python_smoke_captures_both_streams(tmp_path, exit_code):
    script = WINDOWS_INSTALLER_HELPER.read_text()
    smoke = script.split(
        "Invoke-RuntimePythonScript -Arguments @($texmath) -Script @'\n", 1
    )[1].split("\n'@", 1)[0]
    binary = tmp_path / "texmath"
    _write_executable(
        binary,
        f"""\
        #!/usr/bin/env bash
        [ "$1" = "--version" ] || exit 91
        echo TEXMATH_STDOUT
        echo TEXMATH_STDERR >&2
        exit {exit_code}
    """,
    )
    result = subprocess.run(
        [sys.executable, "-c", smoke, str(binary)], capture_output=True, text=True
    )
    assert result.returncode == exit_code
    if exit_code:
        assert "texmath smoke check failed" in result.stderr
        assert "TEXMATH_STDOUT" in result.stderr and "TEXMATH_STDERR" in result.stderr
    else:
        assert result.stdout == result.stderr == ""


def test_linux_default_ignores_path_python(tmp_path):
    harness = OfflineInstallTests()
    system_python = Path("/usr/bin/python3")
    if not system_python.is_file() or platform.system() != "Linux":
        pytest.skip("Linux system Python required")
    version = subprocess.check_output(
        [
            str(system_python),
            "-I",
            "-c",
            'import sys; print(".".join(map(str, sys.version_info[:3])))',
        ],
        text=True,
    ).strip()
    if not (3, 11) <= tuple(map(int, version.split(".")[:2])) <= (3, 14):
        pytest.skip("System Python outside offline support range")
    bundle, fake_bin, home = harness._create_bundle(tmp_path, python_version=version)
    _write_executable(fake_bin / "python3", "#!/usr/bin/env bash\nexit 91\n")
    result = harness._run_installer(
        bundle,
        fake_bin,
        home,
        "--non-interactive",
        "--skip-browser-prepare",
        extra_env={"PAPER_FETCH_OFFLINE_PYTHON_BIN": ""},
    )
    assert result.returncode == 0, result.stderr
    assert (bundle / "runtime/python-bin").read_text() == "/usr/bin/python3\n"


def test_macos_default_uses_path_python(tmp_path):
    harness = OfflineInstallTests()
    bundle, fake_bin, home = harness._create_bundle(
        tmp_path,
        target_platform="macos",
        target_arch="arm64",
        uname_kernel="Darwin",
        uname_machine="arm64",
    )
    result = harness._run_installer(
        bundle,
        fake_bin,
        home,
        "--non-interactive",
        "--skip-browser-prepare",
        extra_env={"PAPER_FETCH_OFFLINE_PYTHON_BIN": ""},
    )
    assert result.returncode == 0, result.stderr
    assert (bundle / "runtime/python-bin").read_text() == f"{fake_bin / 'python3'}\n"


@pytest.mark.parametrize(
    "args, message",
    [
        (["--python"], "--python requires an interpreter"),
        (["--python="], "--python requires an interpreter"),
        (["--python", "--non-interactive"], "--python requires an interpreter"),
        (["--python", "/missing/python"], "Python executable not found"),
    ],
)
def test_invalid_python_option_does_not_install(tmp_path, args, message):
    harness = OfflineInstallTests()
    bundle, fake_bin, home = harness._create_bundle(tmp_path)
    destination = tmp_path / "installed"
    result = harness._run_installer(
        bundle, fake_bin, home, *args, install_dir=destination
    )
    assert result.returncode != 0
    assert message in result.stderr
    assert not destination.exists()


def test_explicit_python_command_mismatch_does_not_install(tmp_path):
    harness = OfflineInstallTests()
    bundle, fake_bin, home = harness._create_bundle(
        tmp_path, manifest_python_tag="cp314"
    )
    destination = tmp_path / "installed"
    result = harness._run_installer(
        bundle,
        fake_bin,
        home,
        "--python",
        "python3",
        install_dir=destination,
    )
    assert result.returncode != 0
    assert "bundle requires CPython cp314" in result.stderr
    assert "--python" in result.stderr
    assert str(fake_bin / "python3") in result.stderr
    assert not destination.exists()


@pytest.mark.parametrize(("version", "exit_code"), [("3.11.4", 1), ("3.11.5", 0)])
def test_cp311_installer_enforces_minimum_patch_version(tmp_path, version, exit_code):
    harness = OfflineInstallTests()
    bundle, fake_bin, home = harness._create_bundle(tmp_path, python_version=version)
    destination = tmp_path / "installed"

    result = harness._run_installer(
        bundle,
        fake_bin,
        home,
        "--non-interactive",
        "--skip-browser-prepare",
        install_dir=destination,
    )

    assert result.returncode == exit_code, result.stderr
    assert destination.exists() == (exit_code == 0)
    if exit_code:
        assert "require CPython 3.11.5 or newer" in result.stderr


def test_non_executable_python_does_not_install(tmp_path):
    harness = OfflineInstallTests()
    bundle, fake_bin, home = harness._create_bundle(tmp_path)
    interpreter = tmp_path / "not executable"
    interpreter.write_text("not a Python executable\n")
    destination = tmp_path / "installed"
    result = harness._run_installer(
        bundle,
        fake_bin,
        home,
        "--python",
        str(interpreter),
        install_dir=destination,
    )
    assert result.returncode != 0
    assert str(interpreter) in result.stderr
    assert "--python" in result.stderr
    assert not destination.exists()
