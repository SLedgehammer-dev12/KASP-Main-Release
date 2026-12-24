#!/usr/bin/env python3
"""
Superpowers TDD Runner & Quality Verification Gate for KASP.
Enforces the Red-Green-Refactor cycle and validates test outcomes before merge.
"""

import os
import subprocess
import sys
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[4]

def run_pytest(test_files: list[str], verbose: bool = True) -> int:
    cmd = [sys.executable, "-m", "pytest"]
    if verbose:
        cmd.extend(["-v", "--tb=short"])
    cmd.extend(test_files)
    
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"  # Safe for GUI test runs in headless mode
    
    print(f"🚀 [Superpowers TDD] Running: {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=WORKSPACE_ROOT, env=env)
    return result.returncode

def main():
    if len(sys.argv) < 2:
    print("Usage:")
    print("  python3 superpowers_tdd.py run <test_file_or_pattern>...")
    print("  python3 superpowers_tdd.py quick-check [--scope core|station|web|harness|all]")
    print("  python3 superpowers_tdd.py full-suite")
        sys.exit(1)

    action = sys.argv[1].lower()
    if action == "run":
        targets = sys.argv[2:]
        if not targets:
            print("Error: Specify at least one test file or pattern.")
            sys.exit(1)
        code = run_pytest(targets)
        if code == 0:
            print("\n✅ [Superpowers TDD] GREEN: All specified tests passed cleanly.")
        else:
            print(f"\n❌ [Superpowers TDD] RED: Tests failed with exit code {code}.")
        sys.exit(code)

    elif action == "quick-check":
        scope = "core"
        if "--scope" in sys.argv:
            idx = sys.argv.index("--scope")
            if idx + 1 < len(sys.argv):
                scope = sys.argv[idx + 1].lower()
        scopes = {
            "core": ["test_thermo_limits.py", "test_p2_security.py", "test_p4_reference.py"],
            "station": [
                "test_station_service.py",
                "test_pipe_sizing.py",
                "test_konu7_station_piping_boundaries.py",
                "test_station_3d_user_inputs_and_provenance.py",
            ],
            "web": ["test_web_3d_ui_regressions.py", "test_web_ui_polish_regressions.py"],
            "harness": ["test_harness_contracts.py", "test_phase0_gates.py"],
        }
        if scope == "all":
            tests = []
            for v in scopes.values():
                tests.extend(v)
        else:
            tests = scopes.get(scope, scopes["core"])
        if scope in ("web", "all"):
            verify_cli = WORKSPACE_ROOT / ".agents" / "skills" / "kasp-verify" / "scripts" / "kasp_verify.py"
            js_rc = subprocess.run([sys.executable, str(verify_cli), "js-check"], cwd=WORKSPACE_ROOT).returncode
            if js_rc != 0:
                sys.exit(js_rc)
        code = run_pytest(tests)
        sys.exit(code)

    elif action == "full-suite":
        code = run_pytest(["test_*.py"])
        sys.exit(code)

    else:
        print(f"Unknown command: {action}")
        sys.exit(1)

if __name__ == "__main__":
    main()
