"""Start a packaged KASP Web build, open its page and run one design per main EOS.

Usage: python smoke_web_package.py <executable>
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

from release_metadata import WEB_RELEASE_VERSION
from run_web import find_available_port

DESIGN = {
    "p_in": 40, "p_out": 80, "t_in": 20, "flow": 50, "poly_eff": 80,
    "gas_comp": {"METHANE": 95, "NITROGEN": 5},
    "calc_method": "Metot 1: Ortalama Özellikler",
}


def main(executable: str) -> None:
    port = find_available_port()
    base = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
        # A home of its own: the packaged app keeps its database there
        env = {**os.environ, "HOME": home, "USERPROFILE": home, "APPDATA": home,
               "KASP_API_PORT": str(port), "KASP_WEB_NO_BROWSER": "1"}
        app = subprocess.Popen([os.path.abspath(executable)], env=env, cwd=home)
        try:
            deadline = time.monotonic() + 180
            while True:
                try:
                    with urllib.request.urlopen(f"{base}/api/health", timeout=5):
                        break
                except OSError:
                    if app.poll() is not None or time.monotonic() > deadline:
                        sys.exit(f"Paket açılmadı (çıkış kodu: {app.poll()})")
                    time.sleep(1)
            page = urllib.request.urlopen(f"{base}/static/src/components/header.js", timeout=30).read().decode()
            assert f"v{WEB_RELEASE_VERSION}" in page
            assert urllib.request.urlopen(f"{base}/", timeout=30).status == 200
            for eos in ("gerg2008", "thermopack", "coolprop", "aga8", "pr"):
                request = urllib.request.Request(
                    f"{base}/api/v1/calculations/design",
                    json.dumps({**DESIGN, "eos_model": eos}).encode(), {"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(request, timeout=180) as response:
                    result = json.load(response)
                result = result.get("results") or result
                power = result["power_gas_per_unit_kw"]
                print(eos, result["effective_eos"], round(power), flush=True)
                assert result["effective_eos"] == eos, result.get("warnings")
                assert 6300 < power < 6900  # GERG-2008: 6613 kW
        finally:
            if sys.platform == "win32":  # a one-file exe runs in a child process
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(app.pid)], check=False)
            app.terminate()
            app.wait(30)


if __name__ == "__main__":
    main(sys.argv[1])
