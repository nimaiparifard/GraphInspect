import json
import subprocess
import sys
from pathlib import Path

import pytest

from graphinspect.extraction import extract
from graphinspect.reasoning import Reasoner
from graphinspect.simulation import simulate_removals

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
POLICIES = EXAMPLES / "policies.json"


def cli(command, *args):
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "graphinspect",
            command,
            "--engine",
            "python",
            *map(str, args),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def test_ci_gate_reports_new_violations_and_sarif_on_failure(tmp_path):
    report_file = tmp_path / "output" / "report.json"
    sarif_file = tmp_path / "output" / "report.sarif"
    result = cli(
        "check",
        "--repo",
        EXAMPLES / "before",
        "--baseline-repo",
        EXAMPLES / "after",
        "--policies",
        POLICIES,
        "--output",
        report_file,
        "--sarif",
        sarif_file,
    )
    assert result.returncode == 1, result.stderr
    report = json.loads(report_file.read_text())
    assert report["status"] == "failed"
    assert report["mode"] == "regression"
    assert report["blocking_violations"] == [
        ["api", "legacy"],
        ["orders", "legacy"],
        ["payment", "legacy"],
    ]
    sarif = json.loads(sarif_file.read_text())
    assert sarif["version"] == "2.1.0"
    findings = sarif["runs"][0]["results"]
    assert (
        len({row["partialFingerprints"]["graphinspectPairHash/v1"] for row in findings})
        == 3
    )
    steps = findings[-1]["codeFlows"][0]["threadFlows"][0]["locations"]
    assert [
        (
            step["location"]["physicalLocation"]["artifactLocation"]["uri"],
            step["location"]["physicalLocation"]["region"]["startLine"],
        )
        for step in steps
    ] == [("payment.py", 1), ("auth.py", 1)]


def test_ci_gate_tolerates_baseline_findings_and_lists_resolved_findings():
    for candidate in ("before", "after"):
        result = cli(
            "check",
            "--repo",
            EXAMPLES / candidate,
            "--baseline-repo",
            EXAMPLES / "before",
            "--policies",
            POLICIES,
        )
        assert result.returncode == 0, result.stderr
        report = json.loads(result.stdout)
        assert report["status"] == "passed"
        assert report["blocking_violations"] == []
        key = "existing_violations" if candidate == "before" else "resolved_violations"
        assert len(report[key]) == 3


def test_ci_gate_detects_policy_changes_against_prior_policy_file(tmp_path):
    baseline_policies = tmp_path / "policy.json"
    baseline_policies.write_text('{"forbidden_dependencies":[]}')
    result = cli(
        "check",
        "--repo",
        EXAMPLES / "before",
        "--baseline-repo",
        EXAMPLES / "before",
        "--baseline-policies",
        baseline_policies,
        "--policies",
        POLICIES,
    )
    assert result.returncode == 1, result.stderr
    assert len(json.loads(result.stdout)["blocking_violations"]) == 3


def test_ci_gate_flags_incomplete_candidate_and_baseline(tmp_path):
    (tmp_path / "payment.py").write_text("if:\n")
    (tmp_path / "legacy.py").write_text("")
    for candidate, baseline in (
        (tmp_path, EXAMPLES / "before"),
        (EXAMPLES / "before", tmp_path),
    ):
        result = cli(
            "check",
            "--repo",
            candidate,
            "--baseline-repo",
            baseline,
            "--policies",
            POLICIES,
        )
        assert result.returncode == 2, result.stderr
        report = json.loads(result.stdout)
        assert report["status"] == "incomplete"
        side = "candidate" if candidate == tmp_path else "baseline"
        assert any("invalid syntax" in event for event in report["diagnostics"][side])


def test_ci_gate_compares_git_ref_to_working_tree(tmp_path):
    def git(*args):
        subprocess.run(
            ["git", "-C", str(tmp_path), *args], check=True, capture_output=True
        )

    git("init", "--quiet")
    (tmp_path / "payment.py").write_text("")
    (tmp_path / "legacy.py").write_text("")
    git("add", ".")
    git(
        "-c",
        "user.name=GraphInspect",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-qm",
        "baseline",
    )
    (tmp_path / "payment.py").write_text("import legacy\n")
    result = cli(
        "check", "--repo", tmp_path, "--baseline-ref", "HEAD", "--policies", POLICIES
    )
    assert result.returncode == 1, result.stderr
    report = json.loads(result.stdout)
    assert report["blocking_violations"] == [["payment", "legacy"]]
    assert (tmp_path / "payment.py").read_text() == "import legacy\n"


def test_simulation_tracks_alternate_paths_and_combined_removals(tmp_path):
    source = "import b\nimport b\nimport c\n"
    for name, body in {
        "a": source,
        "b": "import d\n",
        "c": "import d\n",
        "d": "",
    }.items():
        (tmp_path / f"{name}.py").write_text(body)
    original = Reasoner(extract(tmp_path, {("a", "d"): "No dependency on d"}))
    one_cut = simulate_removals(original, {("a", "b")})
    assert one_cut["after"] != one_cut["before"]
    assert one_cut["remaining_violations"] == [["a", "d"]]
    assert one_cut["rerouted_violations"][0]["previous_path"] == ["a", "b", "d"]
    assert one_cut["rerouted_violations"][0]["evidence"]["path"] == ["a", "c", "d"]
    both_cuts = simulate_removals(original, {("a", "b"), ("a", "c")})
    assert both_cuts["violation_delta"]["removed"] == [["a", "d"]]
    assert both_cuts["removed_violation_evidence"][0]["imports"][0]["sites"] == [
        {"path": "a.py", "line": 1},
        {"path": "a.py", "line": 2},
    ]
    assert (tmp_path / "a.py").read_text() == source
    assert ("a", "b") in original.snapshot.edges
    with pytest.raises(ValueError, match="No extracted direct dependency"):
        simulate_removals(original, {("a", "d")})


def test_simulate_cli_uses_fixture_without_mutating_sources():
    path = EXAMPLES / "before" / "auth.py"
    original = path.read_bytes()
    result = cli(
        "simulate",
        "--repo",
        EXAMPLES / "before",
        "--policies",
        POLICIES,
        "--remove-import",
        "auth",
        "legacy",
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["hypothetical"] is True
    assert report["imports"]["removed"] == [["auth", "legacy"]]
    assert len(report["violation_delta"]["removed"]) == 3
    assert report["remaining_violations"] == []
    assert path.read_bytes() == original
