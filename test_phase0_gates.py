"""Phase 0 ecosystem & automated verification gate contract tests."""

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
SKILLS_DIR = ROOT / ".agents" / "skills"
VERIFY_SCRIPT = SKILLS_DIR / "kasp-verify" / "scripts" / "kasp_verify.py"
GRAPHIFY_SCRIPT = SKILLS_DIR / "graphify" / "scripts" / "graphify.py"


def _load_verify():
    spec = importlib.util.spec_from_file_location("kasp_verify_p0", VERIFY_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_new_phase0_skills_valid():
    verify = _load_verify()
    results = {r["name"]: r for r in verify.lint_skills()}
    for name in ("thermo-benchmark", "station-3d-cad", "pid-isa51"):
        assert name in results, f"missing skill: {name}"
        assert results[name]["status"] == "ok", results[name]


def test_new_agents_registered_everywhere():
    agent_names = ("kasp-web-agent", "kasp-backend-agent")
    agents_md = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    for agent_name in agent_names:
        assert agent_name in agents_md, f"{agent_name} missing in AGENTS.md"

    opencode_config = ROOT / ".opencode" / "opencode.json"
    if not opencode_config.exists():
        pytest.skip(".opencode/ is gitignored; local OpenCode config not present")
    opencode = json.loads(opencode_config.read_text(encoding="utf-8"))
    for agent_name in agent_names:
        assert agent_name in opencode["agent"], f"{agent_name} missing in opencode.json"
        assert (ROOT / ".opencode" / "agents" / f"{agent_name}.md").exists()


def test_kasp_verify_doctor_and_js_check():
    for cmd in ("doctor", "js-check"):
        proc = subprocess.run(
            [sys.executable, str(VERIFY_SCRIPT), cmd],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert proc.returncode == 0, f"{cmd} failed: {proc.stdout}\n{proc.stderr}"
        payload = json.loads(proc.stdout)
        assert payload["ok"] is True


def test_graphify_indexes_web_js_modules():
    build = subprocess.run(
        [sys.executable, str(GRAPHIFY_SCRIPT), "build"],
        cwd=ROOT,
        capture_output=True,
        text=True, encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert build.returncode == 0, build.stdout + build.stderr

    for target in ("station3dView.js", "stationTab.js"):
        impact = subprocess.run(
            [sys.executable, str(GRAPHIFY_SCRIPT), "impact", target],
            cwd=ROOT,
            capture_output=True,
            text=True, encoding="utf-8",
            timeout=30,
            check=False,
        )
        assert impact.returncode == 0, impact.stdout + impact.stderr
        assert "test_web_3d_ui_regressions.py" in impact.stdout, impact.stdout


def test_thermo_benchmark_report_only_runs():
    script = SKILLS_DIR / "thermo-benchmark" / "scripts" / "run_benchmarks.py"
    proc = subprocess.run(
        [sys.executable, str(script), "--report-only"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    raw = proc.stdout.strip()
    start = raw.find("{")
    assert start >= 0, f"no JSON in stdout: {raw[:300]}"
    payload, _ = json.JSONDecoder().raw_decode(raw[start:])
    assert payload["command"] == "thermo-benchmark"
    assert payload["passed"] + payload["failed"] + payload["skipped"] >= 8


def test_headless_3d_and_pid_audits_report_only():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    pid_script = SKILLS_DIR / "pid-isa51" / "scripts" / "audit_pid_svg.mjs"
    pid_proc = subprocess.run(
        [node, str(pid_script), "--report-only"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert pid_proc.returncode == 0, pid_proc.stdout + pid_proc.stderr
    pid_payload = json.loads(pid_proc.stdout)
    assert pid_payload["command"] == "audit-pid"
    assert len(pid_payload["scenarios"]) == 3

    d3_script = SKILLS_DIR / "station-3d-cad" / "scripts" / "audit_3d_scene.mjs"
    d3_proc = subprocess.run(
        [node, str(d3_script), "--units", "2,3", "--report-only"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert d3_proc.returncode == 0, d3_proc.stdout + d3_proc.stderr
    d3_payload = json.loads(d3_proc.stdout)
    assert d3_payload["command"] == "audit-3d"
    assert len(d3_payload["configs"]) == 2
