from __future__ import annotations

import copy
import unittest
from unittest.mock import patch

from scripts import validate_macos_adaptation as validator


class MacosAdaptationValidatorTests(unittest.TestCase):
    def test_current_contract_is_valid(self) -> None:
        self.assertEqual(validator.validate_repository(), [])

    def test_offline_matrix_must_not_filter_out_macos(self) -> None:
        original = validator._workflow
        workflow = validator._workflow("offline.yml", repo_root=validator.REPO_ROOT)
        step = next(
            s for s in workflow["jobs"]["plan"]["steps"] if s.get("id") == "matrix"
        )
        step["run"] = step["run"].replace("--posix", "")
        with patch.object(
            validator,
            "_workflow",
            side_effect=lambda name, **kw: (
                workflow if name == "offline.yml" else original(name, **kw)
            ),
        ):
            self.assertIn(
                "excluding only Windows", " ".join(validator.validate_repository())
            )

    def test_generated_posix_matrix_cannot_drop_a_platform(self):
        from scripts import prepare_release_assets as assets

        def matrix(*, posix=False):
            result = assets.release_matrix(posix=posix)
            if posix:
                result["include"] = [
                    row
                    for row in result["include"]
                    if row["target"].startswith("macos-")
                ]
            return result

        original = validator.runpy.run_path

        def load(path):
            owner = original(path)
            if "release_matrix" in owner:
                owner["release_matrix"] = matrix
            return owner

        with patch.object(validator.runpy, "run_path", side_effect=load):
            self.assertIn(
                "excluding only Windows", " ".join(validator.validate_repository())
            )

    def test_matrix_output_and_wiring_drift(self) -> None:
        workflow = validator._workflow("offline.yml", repo_root=validator.REPO_ROOT)
        step = next(
            s for s in workflow["jobs"]["plan"]["steps"] if s.get("id") == "matrix"
        )
        script = step["run"]
        self.assertTrue(validator._offline_matrix_is_connected(workflow))
        step["run"] = "\n  " + script.replace("python3 ", "python3    ").replace(
            "\n", "\n\n  "
        ).replace(" >> ", ">>")
        self.assertTrue(validator._offline_matrix_is_connected(workflow))
        for modified in (
            script.replace("prepare_release_assets.py", "other.py"),
            script.replace("posix_matrix=", "other="),
            script.replace("GITHUB_OUTPUT", "GITHUB_ENV"),
            script.replace(
                'echo "posix_matrix', 'printf -v matrix "{}"\necho "posix_matrix'
            ),
            script + '\necho "posix_matrix={}" >> "$GITHUB_OUTPUT"',
            script.replace('echo "posix_matrix', 'matrix="{}"\necho "posix_matrix'),
            script.replace("--posix", "--posix | head -1"),
        ):
            step["run"] = modified
            self.assertFalse(validator._offline_matrix_is_connected(workflow))
        step["run"] = script
        workflow["jobs"]["posix"]["needs"] = "other"
        self.assertFalse(validator._offline_matrix_is_connected(workflow))

    def test_missing_update_repository_fails_validation(self):
        original = validator.Path.read_text

        def read(path, *args, **kwargs):
            return "" if path.name == "update.py" else original(path, *args, **kwargs)

        with patch.object(validator.Path, "read_text", read):
            self.assertIn(
                "Cannot read REPOSITORY", " ".join(validator.validate_repository())
            )

    def test_node_runtime_contract_drift_is_rejected(self) -> None:
        contract = validator.load_contract()
        for key, value in contract["node_runtime"].items():
            contract["node_runtime"][key] = False if value is True else "other"
        diagnostics = "\n".join(validator.validate_contract(contract))
        for key in contract["node_runtime"]:
            self.assertIn(f"node_runtime.{key} must be", diagnostics)

    def test_interpreter_selection_contract_drift_is_rejected(self) -> None:
        contract = validator.load_contract()
        keys = ("python_default", "python_override_option", "python_override_env")
        for key in keys:
            contract["support"]["offline"][key] = "other"
        diagnostics = "\n".join(validator.validate_contract(contract))
        for key in keys:
            self.assertIn(f"support.offline.{key} must be", diagnostics)

    def test_browser_lifecycle_worker_count_matches_native_workflow(self) -> None:
        contract = validator.load_contract()
        contract["evidence"]["native"]["browser_lifecycle_workers"] = 2
        self.assertIn(
            "evidence.native.browser_lifecycle_workers",
            "\n".join(validator.validate_contract(contract)),
        )

    def test_native_python_version_comes_from_setup_step(self) -> None:
        workflow = validator._workflow("verify.yml", repo_root=validator.REPO_ROOT)
        steps = workflow["jobs"]["macos-native"]["steps"]
        setup = next(
            s for s in steps if s.get("uses") == "./.github/actions/setup-python-deps"
        )
        setup["with"]["python-version"] = "3.11"
        with patch.object(validator, "_workflow", return_value=workflow):
            self.assertIn(
                "evidence.native.python_version must match verify workflow",
                validator.validate_repository(),
            )

    def test_native_evidence_workflow_path_drift_is_rejected(self) -> None:
        contract = validator.load_contract()
        contract["evidence"]["native"]["release_matrix_workflow"] = (
            ".github/workflows/missing.yml"
        )
        diagnostics = "\n".join(validator.validate_contract(contract))
        self.assertIn(
            "evidence.native.release_matrix_workflow must point to .github/workflows/offline.yml",
            diagnostics,
        )

    def test_update_entry_preserves_installer_boundaries(self) -> None:
        contract = validator.load_contract()
        for key, value in contract["update"].items():
            contract["update"][key] = False if value is True else "other"
        diagnostics = "\n".join(validator.validate_contract(contract))
        for key in contract["update"]:
            self.assertIn(f"update.{key} must be", diagnostics)

    def test_support_matrix_drift_is_rejected(self) -> None:
        contract = validator.load_contract()
        contract["support"]["offline"]["python_versions"] = ["3.14"]
        contract["support"]["offline"]["architectures"] = ["x86_64"]

        diagnostic = "\n".join(validator.validate_contract(contract))

        self.assertIn("python_versions must match", diagnostic)
        self.assertIn("architectures must match", diagnostic)

    def test_safety_invariants_fail_closed(self) -> None:
        contract = copy.deepcopy(validator.load_contract())
        contract["safety"]["reject_symlinks"] = False

        self.assertIn(
            "safety.reject_symlinks must be true",
            validator.validate_contract(contract),
        )

    def test_browser_boundary_drift_is_rejected(self) -> None:
        contract = validator.load_contract()
        contract["browser"]["native_engine"] = "invisible"
        contract["browser"]["default_backend"] = "other"
        contract["browser"]["system_chrome_required"] = True
        contract["browser"]["runtime_bundle_built_in"] = True
        contract["browser"]["python_requirements"] = ["solverr>=0"]
        contract["browser"]["executable_env"] = "PLAYWRIGHT_BROWSERS_PATH"
        contract["browser"]["controller_lifetime"] = "marker"
        contract["browser"]["article_page_handoff"] = "shared"
        contract["browser"]["article_navigation"] = "playwright"
        contract["browser"]["batch_context_lifetime"] = "shared"
        contract["browser"]["fulltext_default_seconds"] = 120
        contract["browser"]["supplement_direct_result"] = "first_response"
        contract["browser"]["supplement_attempt_seconds"] = 60
        contract["browser"]["shutdown_grace_seconds"] = 60
        contract["browser"]["forced_cleanup_scope"] = "shared"

        diagnostic = "\n".join(validator.validate_contract(contract))

        self.assertIn(
            "browser.native_engine must match browser_runtime_policy on darwin",
            diagnostic,
        )
        self.assertIn("browser.default_backend must be solverr", diagnostic)
        self.assertIn("browser.python_requirements must match the pinned", diagnostic)
        self.assertIn("browser.system_chrome_required must be false", diagnostic)
        self.assertIn("browser.runtime_bundle_built_in must be false", diagnostic)
        self.assertIn(
            "browser.executable_env must be 'PAPER_FETCH_BROWSER_BINARY_PATH'",
            diagnostic,
        )
        self.assertIn("browser.controller_lifetime must be 'private_pipe'", diagnostic)
        self.assertIn(
            "browser.article_navigation must be 'solverr_native_v1'", diagnostic
        )
        self.assertIn(
            "browser.article_page_handoff must be 'native_service_loop'", diagnostic
        )
        self.assertIn(
            "browser.batch_context_lifetime must be 'per_request_owner_thread'",
            diagnostic,
        )
        self.assertIn("browser.supplement_direct_result must be", diagnostic)
        self.assertIn("browser.supplement_attempt_seconds must be 300", diagnostic)
        self.assertIn("browser.fulltext_default_seconds must be 240", diagnostic)
        self.assertIn("browser.shutdown_grace_seconds must be 5", diagnostic)
        self.assertIn(
            "browser.forced_cleanup_scope must be 'owned_process_groups'", diagnostic
        )

    def test_codex_discovery_contract_drift_is_rejected(self) -> None:
        contract = validator.load_contract()
        contract["skills"]["codex"]["user_directory"] = (
            "~/.codex/skills/paper-fetch-skill"
        )
        contract["skills"]["codex"]["project_directory"] = (
            ".codex/skills/paper-fetch-skill"
        )
        contract["skills"]["codex"]["current_skill_path_only"] = False
        contract["skills"]["codex"]["check_is_read_only"] = False
        diagnostics = "\n".join(validator.validate_contract(contract))
        for key in contract["skills"]["codex"]:
            self.assertIn(f"skills.codex.{key} must be", diagnostics)

    def test_release_policy_keeps_build_evidence_private_and_single_revision(
        self,
    ) -> None:
        contract = validator.load_contract()
        contract["release"]["build_evidence_is_not_public"] = False
        contract["release"]["single_source_revision"] = False

        diagnostics = validator.validate_contract(contract)
        self.assertIn(
            "release.build_evidence_is_not_public must be true",
            diagnostics,
        )
        self.assertIn(
            "release.single_source_revision must be true",
            diagnostics,
        )
