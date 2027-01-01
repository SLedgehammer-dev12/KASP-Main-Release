"""Temporary: collects NeqSim values on CI, where Java is installed. Removed once the cause is known."""

import json
import subprocess
import sys
import warnings

SCRIPT = '''
import json, jpype
from kasp.core.properties import ThermodynamicSolver
from kasp.core.mixture import GasMixtureBuilder as G
s = ThermodynamicSolver()
out = {}
if s._load_neqsim():
    Ops = jpype.JClass("neqsim.thermodynamicoperations.ThermodynamicOperations")
    for name, gas in (("CH4", {"METHANE": 100}), ("N2", {"METHANE": 95, "NITROGEN": 5}), ("C2", {"METHANE": 90, "ETHANE": 10})):
        comp = G.validate_and_normalize(gas)
        for p, t in ((1e5, 293.15), (40e5, 293.15), (80e5, 355.6)):
            key = f"{name}/{p/1e5:g}"
            for eos, obj in (("gerg2008", G.build_thermo_data(comp)), ("srk", G.build_thermo_data(comp)), ("neqsim", G.build_neqsim_input(comp))):
                x = s.get_properties(p, t, obj, eos)
                out[f"{key}/{eos}"] = [round(float(v), 5) for v in (x.Z, x.density, x.Cp, x.Cv, x.k, x.H, x.S, x.MW)]
            for cls in ("SystemSrkCPA", "SystemSrkCPAstatoil", "SystemSrkEos", "SystemPrEos", "SystemGERG2004Eos", "SystemGERG2008Eos"):
                for rule in (2, 10):
                    if rule == 10 and "CPA" not in cls:
                        continue
                    try:
                        y = jpype.JClass("neqsim.thermo.system." + cls)(t, p / 1e5)
                        for c, z in G.build_neqsim_input(comp).items():
                            y.addComponent(c, z)
                        y.setMixingRule(rule)
                        y.init(0)
                        Ops(y).TPflash()
                        row = []
                        for step in ("flash", "init3", "phys"):
                            if step == "init3":
                                y.init(3)
                            if step == "phys":
                                y.initPhysicalProperties()
                            f = y.getPhase(0)
                            m = f.getNumberOfMolesInPhase() * f.getMolarMass()
                            row.append([round(float(v), 5) for v in (f.getZ(), f.getDensity(), f.getCp() / m, f.getCv() / m, f.getEnthalpy() / m, f.getEntropy() / m)])
                        row.append([int(y.getNumberOfPhases()), str(f.getPhaseTypeName()), float(f.getMolarVolume()), str(y.getModelName())])
                        out[f"{key}/{cls}/{rule}"] = row
                    except Exception as error:
                        out[f"{key}/{cls}/{rule}"] = repr(error)[:120]
print("RESULT" + json.dumps(out))
'''


def test_probe():
    run = subprocess.run([sys.executable, "-c", SCRIPT], capture_output=True, text=True, timeout=300)
    lines = [line for line in run.stdout.splitlines() if line.startswith("RESULT")]
    warnings.warn("PROBE " + (lines[0] if lines else run.stderr[-3000:]))
