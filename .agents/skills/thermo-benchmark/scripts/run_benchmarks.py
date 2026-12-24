#!/usr/bin/env python3
"""Golden thermodynamic benchmark & P0 accuracy probe runner for KASP."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

GOLDEN_FILE = Path(__file__).resolve().parents[1] / "references" / "golden_cases.json"


def _suppress_native_fds():
    """Redirect OS fd 1/2 to /dev/null while importing noisy native libs (e.g. ccp/REFPROP)."""
    devnull = os.open(os.devnull, os.O_WRONLY)
    saved_1 = os.dup(1)
    saved_2 = os.dup(2)
    os.dup2(devnull, 1)
    os.dup2(devnull, 2)
    os.close(devnull)
    return saved_1, saved_2


def _restore_native_fds(saved):
    saved_1, saved_2 = saved
    os.dup2(saved_1, 1)
    os.dup2(saved_2, 2)
    os.close(saved_1)
    os.close(saved_2)


def _rel_diff(a: float, b: float) -> float:
    denom = max(abs(a), abs(b), 1e-12)
    return abs(a - b) / denom


def _is_fallback(res: dict[str, Any], requested_eos: str) -> bool:
    used = str(res.get("effective_eos") or res.get("_effective_eos") or res.get("eos_used") or "").lower()
    if not used:
        return False
    req = requested_eos.lower()
    if req in ("coolprop", "heos") and "coolprop" not in used and "heos" not in used:
        return True
    if req == "aga8" and "aga8" not in used and "gerg" not in used:
        return True
    if req in ("pr", "srk") and req not in used:
        return True
    if "fallback" in used or "ideal" in used:
        return True
    return False


def _extract_head(res: dict[str, Any]) -> float | None:
    for key in ("head_kj_kg", "polytropic_head_kj_kg", "head_polytropic"):
        val = res.get(key)
        if isinstance(val, (int, float)) and math.isfinite(val):
            return float(val)
    return None


def _extract_t_out(res: dict[str, Any]) -> float | None:
    for key in ("t_out_c", "discharge_temp_c", "t_out"):
        val = res.get(key)
        if isinstance(val, (int, float)) and math.isfinite(val):
            return float(val)
    return None


def _run_thermo_case(case: dict[str, Any], engine) -> dict[str, Any]:
    gas = case["gas"]
    base_inputs = dict(case["inputs"])
    tol = case.get("tolerances", {})
    silent_fallbacks = 0
    checks: list[dict[str, Any]] = []
    eos_results: dict[str, dict[str, Any]] = {}
    method_results: dict[str, dict[str, Any]] = {}

    eos_list = case.get("eos_compare", ["coolprop"])
    for eos in eos_list:
        try:
            inp = dict(base_inputs, gas_comp=gas, eos_method=eos, method="Metot 6: Schultz 3-Üs (ASME PTC 10)")
            res = engine.calculate_design_performance(inp)
            head = _extract_head(res)
            t_out = _extract_t_out(res)
            fb = _is_fallback(res, eos)
            if fb:
                silent_fallbacks += 1
            eos_results[eos] = {
                "head_kj_kg": round(head, 4) if head is not None else None,
                "t_out_c": round(t_out, 3) if t_out is not None else None,
                "eos_used": res.get("effective_eos") or res.get("_effective_eos") or res.get("eos_used"),
                "thermo_health": res.get("thermo_health"),
                "phase": res.get("discharge_phase") or res.get("suction_phase"),
                "fallback": fb,
            }
        except Exception as exc:
            eos_results[eos] = {"error": f"{type(exc).__name__}: {exc}"}

    ref_eos = "coolprop" if eos_results.get("coolprop", {}).get("head_kj_kg") else None
    if ref_eos and "head_eos_rel" in tol:
        ref_head = eos_results[ref_eos]["head_kj_kg"]
        for eos, data in eos_results.items():
            if eos == ref_eos or "error" in data or data.get("head_kj_kg") is None:
                continue
            rd = _rel_diff(ref_head, data["head_kj_kg"])
            checks.append({
                "name": f"head_eos_{ref_eos}_vs_{eos}",
                "ok": rd <= tol["head_eos_rel"],
                "actual": round(rd, 5),
                "limit": tol["head_eos_rel"],
            })

    methods = case.get("methods_compare", [])
    for method in methods:
        try:
            inp = dict(base_inputs, gas_comp=gas, eos_method="coolprop", method=method)
            res = engine.calculate_design_performance(inp)
            head = _extract_head(res)
            t_out = _extract_t_out(res)
            method_results[method] = {
                "head_kj_kg": round(head, 4) if head is not None else None,
                "t_out_c": round(t_out, 3) if t_out is not None else None,
                "thermo_health": res.get("thermo_health"),
                "discharge_phase": res.get("discharge_phase"),
            }
        except Exception as exc:
            method_results[method] = {"error": f"{type(exc).__name__}: {exc}"}

    if len(methods) >= 2 and "head_method_rel" in tol:
        m0, m1 = methods[0], methods[1]
        h0 = method_results.get(m0, {}).get("head_kj_kg")
        h1 = method_results.get(m1, {}).get("head_kj_kg")
        if h0 is not None and h1 is not None:
            rd = _rel_diff(h0, h1)
            checks.append({
                "name": f"head_method_{m0}_vs_{m1}",
                "ok": rd <= tol["head_method_rel"],
                "actual": round(rd, 5),
                "limit": tol["head_method_rel"],
            })
        t0 = method_results.get(m0, {}).get("t_out_c")
        t1 = method_results.get(m1, {}).get("t_out_c")
        if t0 is not None and t1 is not None and "t_out_c_diff" in tol:
            td = abs(t0 - t1)
            checks.append({
                "name": f"t_out_method_{m0}_vs_{m1}",
                "ok": td <= tol["t_out_c_diff"],
                "actual": round(td, 3),
                "limit": tol["t_out_c_diff"],
            })

    if case.get("expect_not_critical_supercritical"):
        inp = dict(base_inputs, gas_comp=gas, eos_method="coolprop", method="Metot 6: Schultz 3-Üs (ASME PTC 10)")
        res = engine.calculate_design_performance(inp)
        health = str(res.get("thermo_health") or "").upper()
        gas_obj = engine._create_gas_object(gas, "coolprop")
        st = engine.thermo_solver.get_properties(180e5, 35.0 + 273.15, gas_obj, "coolprop")
        phase = str(getattr(st, "phase", "") or "").lower()
        checks.append({
            "name": "supercritical_not_critical",
            "ok": not (phase == "supercritical" and health == "CRITICAL"),
            "actual": {"phase": phase, "thermo_health": health},
            "expected": "supercritical phase must not escalate to CRITICAL",
        })

    if "std_density_max_kg_sm3" in tol or "wobbe_gross_min_mj_sm3" in tol:
        fp = engine.calculate_fuel_gas_properties(gas)
        z_std = float(fp.get("z_std") or 1.0)
        mw = float(fp.get("mw_g_mol") or fp.get("molecular_weight") or 16.04)
        rho_std = (101325.0 * (mw / 1000.0)) / (z_std * 8.314462618 * 288.15)
        if "std_density_max_kg_sm3" in tol:
            checks.append({
                "name": "iso6976_std_density",
                "ok": rho_std <= tol["std_density_max_kg_sm3"],
                "actual": round(rho_std, 4),
                "limit": tol["std_density_max_kg_sm3"],
            })
        if "wobbe_gross_min_mj_sm3" in tol:
            wobbe = float(fp.get("wobbe_gross_mj_sm3") or 0.0)
            checks.append({
                "name": "iso6976_wobbe_gross",
                "ok": wobbe >= tol["wobbe_gross_min_mj_sm3"],
                "actual": round(wobbe, 3),
                "limit": tol["wobbe_gross_min_mj_sm3"],
            })

    ok = all(c["ok"] for c in checks) if checks else False
    return {
        "id": case["id"],
        "kind": "thermo_case",
        "ok": ok,
        "status": "pass" if ok else "fail",
        "silent_fallbacks": silent_fallbacks,
        "eos_results": eos_results,
        "method_results": method_results,
        "checks": checks,
    }


def _probe_control_valve_nm3_sm3() -> dict[str, Any]:
    adapter_path = ROOT / "kasp" / "integrations" / "control_valve" / "adapter.py"
    src = adapter_path.read_text(encoding="utf-8")
    uses_273 = "273.15" in src
    uses_ks = "k_s" in src
    ok = uses_273 and uses_ks
    return {
        "id": "control_valve_nm3_sm3",
        "kind": "p0_probe",
        "ok": ok,
        "status": "pass" if ok else "fail",
        "detail": {
            "uses_normal_temp_273_15": uses_273,
            "uses_real_gas_ks": uses_ks,
            "expected": "Convert mass flow using 273.15 K (Nm3/h) and pass state.k_s",
        },
    }


def _probe_station_service_keys() -> dict[str, Any]:
    from kasp.services.station_service import calculate_station_process_model

    gas = {"METHANE": 85.0, "HYDROGEN": 15.0}
    res = calculate_station_process_model(
        {
            "p_in": 45.0,
            "p_out": 75.0,
            "t_in": 20.0,
            "flow": 80.0,
            "poly_eff": 82.0,
            "mech_eff": 98.0,
            "therm_eff": 36.0,
            "gas_comp": gas,
            "design_num_units": 3,
        }
    )
    fg = (res.get("equipment_sizing") or {}).get("fuel_gas") or {}
    wobbe = float(fg.get("wobbe_index_mj_sm3") or 0.0)
    rho_std = float(fg.get("standard_density_kg_sm3") or 0.0)
    src = (ROOT / "kasp" / "services" / "station_service.py").read_text(encoding="utf-8")
    uses_head_kj = 'get("head_kj_kg")' in src
    uses_raw_mu = "raw_props" in src and '"mu"' in src
    ok = wobbe > 0.0 and abs(rho_std - 0.772) > 1e-3 and uses_head_kj and uses_raw_mu
    return {
        "id": "station_service_keys",
        "kind": "p0_probe",
        "ok": ok,
        "status": "pass" if ok else "fail",
        "detail": {
            "wobbe_index_mj_sm3": wobbe,
            "standard_density_kg_sm3": rho_std,
            "uses_head_kj_kg": uses_head_kj,
            "reads_raw_props_mu": uses_raw_mu,
        },
    }


def _probe_turbine_altitude_hr() -> dict[str, Any]:
    from kasp.core.performance_corrections import calculate_site_correction_factors

    alt = calculate_site_correction_factors({
        "standard": "ISO 2314",
        "ambient_temp_c": 15.0,
        "ambient_pressure_kpa": 84.556,
    })
    hot = calculate_site_correction_factors({
        "standard": "ISO 2314",
        "ambient_temp_c": 45.0,
        "ambient_pressure_kpa": 101.325,
    })
    alt_hr = float(alt.get("heat_rate_factor", 1.0))
    hot_pf = float(hot.get("power_factor", 1.0))
    hr_dev_pct = abs(alt_hr - 1.0) * 100.0
    hot_drop_pct = (1.0 - hot_pf) * 100.0
    ok = hr_dev_pct < 2.0 and 15.0 <= hot_drop_pct <= 28.0
    return {
        "id": "turbine_altitude_hr",
        "kind": "p0_probe",
        "ok": ok,
        "status": "pass" if ok else "fail",
        "detail": {
            "altitude_1500m_hr_factor": round(alt_hr, 4),
            "altitude_1500m_hr_dev_pct": round(hr_dev_pct, 2),
            "hot_45c_power_drop_pct": round(hot_drop_pct, 2),
            "expected": "hr_dev_pct < 2.0 and 15.0 <= hot_drop_pct <= 28.0",
        },
    }


def _probe_ccp_poly_eff_honored() -> dict[str, Any]:
    try:
        from kasp.core.ccp_interface import CCPAdapter, is_ccp_available
    except Exception as exc:
        return {"id": "ccp_poly_eff_honored", "kind": "p0_probe", "ok": True, "status": "skipped", "detail": str(exc)}
    if not is_ccp_available():
        return {
            "id": "ccp_poly_eff_honored",
            "kind": "p0_probe",
            "ok": True,
            "status": "skipped",
            "detail": "ccp library not installed/available",
        }
    adapter = CCPAdapter()
    try:
        res = adapter.calculate_performance({
            "gas_comp": {"METHANE": 95.0, "ETHANE": 5.0},
            "p_in": 45.0,
            "p_in_unit": "bar",
            "p_out": 75.0,
            "p_out_unit": "bar",
            "t_in": 20.0,
            "t_in_unit": "degC",
            "flow": 80.0,
            "flow_unit": "kg/s",
            "poly_eff": 78.0,
        })
        eff = float(res.get("efficiency") or res.get("polytropic_efficiency") or 0.0)
        if eff > 1.5:
            eff /= 100.0
        ok = abs(eff - 0.78) <= 0.03
        return {
            "id": "ccp_poly_eff_honored",
            "kind": "p0_probe",
            "ok": ok,
            "status": "pass" if ok else "fail",
            "detail": {"requested_poly_eff": 0.78, "actual_eff": round(eff, 4)},
        }
    except Exception as exc:
        return {
            "id": "ccp_poly_eff_honored",
            "kind": "p0_probe",
            "ok": False,
            "status": "fail",
            "detail": f"{type(exc).__name__}: {exc}",
        }


def _probe_mech_loss_no_double_count(engine) -> dict[str, Any]:
    res = engine.calculate_design_performance(
        {
            "p_in": 45.0,
            "p_in_unit": "bar(a)",
            "p_out": 75.0,
            "p_out_unit": "bar(a)",
            "t_in": 20.0,
            "t_in_unit": "°C",
            "flow": 80.0,
            "flow_unit": "kg/s",
            "poly_eff": 82.0,
            "mech_eff": 98.0,
            "therm_eff": 36.0,
            "num_stages": 1,
            "num_units": 1,
            "eos_method": "coolprop",
            "method": "Metot 6: Schultz 3-Üs (ASME PTC 10)",
            "gas_comp": {"METHANE": 92.0, "ETHANE": 5.0, "PROPANE": 2.0, "NITROGEN": 1.0},
        }
    )
    gas_kw = float(res.get("power_gas_per_unit_kw") or res.get("gas_power_kw") or 0.0)
    shaft_kw = float(res.get("power_shaft_per_unit_kw") or res.get("shaft_power_kw") or 0.0)
    motor_kw = float(res.get("power_motor_per_unit_kw") or res.get("motor_power_kw") or 0.0)
    mech_loss_kw = float(res.get("mech_loss_per_unit_kw") or res.get("mech_loss_kw") or 0.0)
    has_mech_loss_added = gas_kw > 0 and shaft_kw > gas_kw + 0.5 * mech_loss_kw
    also_divided_by_mech_eff = shaft_kw > 0 and abs((motor_kw / shaft_kw) - (1.0 / 0.98)) < 0.005
    double_counted = has_mech_loss_added and also_divided_by_mech_eff
    return {
        "id": "mech_loss_no_double_count",
        "kind": "p0_probe",
        "ok": not double_counted,
        "status": "pass" if not double_counted else "fail",
        "detail": {
            "gas_power_kw": round(gas_kw, 2),
            "mech_loss_kw": round(mech_loss_kw, 2),
            "shaft_power_kw": round(shaft_kw, 2),
            "motor_power_kw": round(motor_kw, 2),
            "double_counted": double_counted,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run KASP golden thermodynamic benchmarks and P0 probes.")
    parser.add_argument("--report-only", action="store_true", help="Exit 0 even if probes/cases fail (baseline capture).")
    parser.add_argument("--case", help="Run only one case or probe ID.")
    args = parser.parse_args()

    spec = json.loads(GOLDEN_FILE.read_text(encoding="utf-8"))
    results: list[dict[str, Any]] = []
    silent_fallbacks = 0

    saved_fds = _suppress_native_fds()
    try:
        from kasp.core.thermo import ThermoEngine

        engine = ThermoEngine()

        for case in spec.get("cases", []):
            if args.case and case["id"] != args.case:
                continue
            r = _run_thermo_case(case, engine)
            silent_fallbacks += int(r.get("silent_fallbacks", 0))
            results.append(r)

        probes = {
            "control_valve_nm3_sm3": _probe_control_valve_nm3_sm3,
            "station_service_keys": _probe_station_service_keys,
            "turbine_altitude_hr": _probe_turbine_altitude_hr,
            "ccp_poly_eff_honored": _probe_ccp_poly_eff_honored,
            "mech_loss_no_double_count": lambda: _probe_mech_loss_no_double_count(engine),
        }

        for probe_id in spec.get("p0_probes", []):
            if args.case and probe_id != args.case:
                continue
            fn = probes.get(probe_id)
            if not fn:
                continue
            try:
                results.append(fn())
            except Exception as exc:
                results.append({
                    "id": probe_id,
                    "kind": "p0_probe",
                    "ok": False,
                    "status": "fail",
                    "detail": f"{type(exc).__name__}: {exc}",
                })
    finally:
        _restore_native_fds(saved_fds)

    passed = sum(1 for r in results if r["status"] == "pass")
    failed = sum(1 for r in results if r["status"] == "fail")
    skipped = sum(1 for r in results if r["status"] == "skipped")
    ok = failed == 0
    payload = {
        "command": "thermo-benchmark",
        "ok": ok,
        "report_only": args.report_only,
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "silent_fallbacks": silent_fallbacks,
        "cases": results,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return 0 if (args.report_only or ok) else 1


if __name__ == "__main__":
    raise SystemExit(main())
