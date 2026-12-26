"""Run policy probes in isolated pytest sessions using the project configuration."""

import os
import subprocess
import sys
import xml.etree.ElementTree as ET

from tests.paths import REPO_ROOT


def run_pytest_probe(root, layer, *args, timeout):
    # Two workers exercise xdist handoff without starting a full pool per outer test.
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-c",
            str(REPO_ROOT / "pyproject.toml"),
            "--maxprocesses=2",
            str(layer),
            "-q",
            *args,
        ],
        cwd=root,
        env=dict(
            os.environ,
            PYTHONPATH=os.pathsep.join((str(REPO_ROOT), str(REPO_ROOT / "src"))),
        ),
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def assert_probe_cases(report, expected):
    """Check each child result. A None expectation requires a passing case."""
    cases = ET.parse(report).findall(".//testcase")
    assert len(cases) == len(expected)
    assert {case.attrib["name"] for case in cases} == set(expected)
    for case in cases:
        reason = expected[case.attrib["name"]]
        if reason is None:
            assert len(case) == 0, ET.tostring(case, encoding="unicode")
        else:
            assert reason in case.findtext("failure", ""), ET.tostring(
                case, encoding="unicode"
            )
