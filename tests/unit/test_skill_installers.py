from __future__ import annotations

import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


class SkillInstallerTests(unittest.TestCase):
    def test_active_host_installers_are_shipped(self) -> None:
        self.assertTrue((REPO_ROOT / "scripts" / "install-codex-skill.sh").is_file())
        self.assertTrue((REPO_ROOT / "scripts" / "install-claude-skill.sh").is_file())


if __name__ == "__main__":
    unittest.main()
