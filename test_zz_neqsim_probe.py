"""Temporary: ideal-gas Cp per component and design power on CI, where Java is installed."""

import json
import subprocess
import sys
import warnings

SCRIPT = '''
import json
from kasp.core.properties import ThermodynamicSolver
from kasp.core.mixture import GasMixtureBuilder as G
from test_engine_review_gas_engine import design
s = ThermodynamicSolver()
out = {}
if s._load_neqsim():
    for name in G.NEQSIM_COMPONENT_MAP:
        row = []
        for eos in ("neqsim", "srk"):
            try:
                gas = {name: 1.0}
                x = s.get_properties(1e3, 400.0, G.build_neqsim_input(gas) if eos == "neqsim" else G.build_thermo_data(gas), eos)
                row.append([round(x.Cp * x.MW / 1000, 3), round(x.MW, 3), x.phase])
            except Exception as error:
                row.append(repr(error)[:90])
        out[name] = row
    for gas in ({"METHANE": 100}, {"METHANE": 95, "NITROGEN": 5}, {"METHANE": 90, "ETHANE": 10}, {"METHANE": 90, "CARBONDIOXIDE": 10}, {"METHANE": 90, "CARBONDIOXIDE": 5, "HYDROGENSULFIDE": 5}, {"METHANE": 95, "NEON": 5}, {"METHANE": 80, "HYDROGEN": 20}):
        for eos in ("neqsim", "srk", "pr", "gerg2008"):
            r = design(gas, eos)
            out[f"{gas}/{eos}"] = [r["effective_eos"], round(r["power_gas_per_unit_kw"], 1)]
print("RESULT" + json.dumps(out))
'''


def test_probe():
    run = subprocess.run([sys.executable, "-c", SCRIPT], capture_output=True, text=True, timeout=300)
    lines = [line for line in run.stdout.splitlines() if line.startswith("RESULT")]
    warnings.warn("PROBE " + (lines[0] if lines else run.stderr[-3000:]))
