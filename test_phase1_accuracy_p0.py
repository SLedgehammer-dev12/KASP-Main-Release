"""Phase 1 P0 calculation accuracy regression tests."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from kasp.core.aerodynamics import CompressorAerodynamics
from kasp.core.performance_corrections import calculate_site_correction_factors
from kasp.core.properties import ThermodynamicSolver
from kasp.core.selection import TurbineSelector
from kasp.core.thermo import ThermoEngine
from kasp.services.station_service import calculate_station_process_model

ROOT = Path(__file__).resolve().parent
LEAN_GAS = {"METHANE": 92.0, "ETHANE": 5.0, "PROPANE": 2.0, "NITROGEN": 1.0}


def test_isentropic_solver_entropy_accuracy_and_schultz_vs_rk45():
    engine = ThermoEngine()
    gas_obj = engine._create_gas_object(LEAN_GAS, "coolprop")
    s1 = engine.thermo_solver.get_properties(45e5, 293.15, gas_obj, "coolprop")

    t2_aj, _, res_aj = CompressorAerodynamics.calculate_isentropic_temp_aj_nr(
        s1, 75e5, engine.thermo_solver, gas_obj, "coolprop"
    )
    t2_fd, _, res_fd = CompressorAerodynamics.calculate_isentropic_temp_fd_nr(
        s1, 75e5, engine.thermo_solver, gas_obj, "coolprop"
    )
    assert res_aj < 0.05, f"AJ-NR entropy residual too high: {res_aj}"
    assert res_fd < 0.05, f"FD-NR entropy residual too high: {res_fd}"
    assert abs(t2_aj - t2_fd) < 0.05

    _, h_m6, _, _ = engine.method_suite.method_schultz_3exp(45e5, 293.15, 75e5, 0.82, gas_obj, "coolprop")
    _, h_m5, _, _ = engine.method_suite.method_huntington_rk45(45e5, 293.15, 75e5, 0.82, gas_obj, "coolprop")
    rel_diff = abs(h_m6 - h_m5) / max(abs(h_m6), abs(h_m5))
    assert rel_diff < 0.005, f"Schultz vs RK45 diverged by {rel_diff:.4%}"


def test_control_valve_uses_normal_273k_and_real_gas_ks():
    adapter_src = (ROOT / "kasp" / "integrations" / "control_valve" / "adapter.py").read_text(encoding="utf-8")
    assert "_NORMAL_T_K = 273.15" in adapter_src
    assert "k_s" in adapter_src

    from kasp.integrations.control_valve.adapter import ControlValveAdapter
    adapter = ControlValveAdapter()
    state, norm_state, _ = adapter._gas_properties(LEAN_GAS, 45.0, 20.0, "coolprop")
    assert norm_state.T == pytest.approx(273.15, abs=1e-2)
    assert state.k_s > 1.0


def test_station_service_fuel_wobbe_density_head_and_viscosity():
    gas = {"METHANE": 85.0, "HYDROGEN": 15.0}
    res = calculate_station_process_model({
        "p_in": 45.0,
        "p_out": 75.0,
        "t_in": 20.0,
        "flow": 80.0,
        "poly_eff": 82.0,
        "mech_eff": 98.0,
        "therm_eff": 36.0,
        "gas_comp": gas,
        "design_num_units": 3,
    })
    fg = res["equipment_sizing"]["fuel_gas"]
    assert fg["wobbe_index_mj_sm3"] > 40.0
    assert fg["standard_density_kg_sm3"] < 0.70

    src = (ROOT / "kasp" / "services" / "station_service.py").read_text(encoding="utf-8")
    assert 'get("head_kj_kg")' in src
    assert 'st.raw_props.get("mu")' in src


def test_turbine_altitude_invariant_heat_rate_and_hot_ambient_derating():
    alt = calculate_site_correction_factors({
        "standard": "ISO 2314",
        "ambient_temp_c": 15.0,
        "ambient_pressure_kpa": 84.556,
    })
    assert alt["heat_rate_factor"] == pytest.approx(1.0, abs=0.02)

    hot = calculate_site_correction_factors({
        "standard": "ISO 2314",
        "ambient_temp_c": 45.0,
        "ambient_pressure_kpa": 101.325,
    })
    drop_pct = (1.0 - hot["power_factor"]) * 100.0
    assert 15.0 <= drop_pct <= 28.0

    # TurbineSelector generic formula matches realistic ambient sensitivity
    corr_p, corr_hr, src = TurbineSelector._correct_performance(
        iso_power=10000.0,
        iso_hr=10000.0,
        t_amb=45.0,
        p_amb=101.325,
        alt=0.0,
        turbine_data={},
    )
    assert src == "generic_formula"
    assert 0.72 <= (corr_p / 10000.0) <= 0.85
    assert 1.0 <= (corr_hr / 10000.0) <= 1.10


def test_supercritical_phase_warning_not_critical():
    engine = ThermoEngine()
    g_co2 = engine._create_gas_object({"CARBONDIOXIDE": 100.0}, "coolprop")
    st_sc = engine.thermo_solver.get_properties(90e5, 308.15, g_co2, "coolprop")
    assert st_sc.phase == "supercritical"
    assert st_sc.raw_props.get("thermo_health") == "WARNING"

    g_prop = engine._create_gas_object({"PROPANE": 100.0}, "coolprop")
    st_liq = engine.thermo_solver.get_properties(20e5, 293.15, g_prop, "coolprop")
    assert st_liq.phase == "liquid"
    assert st_liq.raw_props.get("thermo_health") == "CRITICAL"


def test_mech_loss_not_double_counted():
    engine = ThermoEngine()
    res = engine.calculate_design_performance({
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
        "gas_comp": LEAN_GAS,
    })
    gas_kw = float(res["power_gas_per_unit_kw"])
    shaft_kw = float(res["power_shaft_per_unit_kw"])
    motor_kw = float(res["power_motor_per_unit_kw"])
    assert motor_kw >= shaft_kw >= gas_kw
    assert motor_kw == pytest.approx(max(shaft_kw, gas_kw / 0.98), rel=1e-4)


def test_ccp_adapter_honors_poly_eff_and_logger_defined():
    pytest.importorskip("ccp", reason="petrobras/ccp library required")
    from kasp.core import ccp_interface

    assert hasattr(ccp_interface, "logger")
    adapter = ccp_interface.CCPAdapter()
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
    eff = float(res["efficiency"])
    if eff > 1.5:
        eff /= 100.0
    assert abs(eff - 0.78) <= 0.03


def test_thermo_benchmark_strict_gate_passes():
    script = ROOT / ".agents" / "skills" / "thermo-benchmark" / "scripts" / "run_benchmarks.py"
    proc = subprocess.run([sys.executable, str(script)], cwd=ROOT, capture_output=True, text=True, timeout=120, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    raw = proc.stdout.strip()
    payload, _ = json.JSONDecoder().raw_decode(raw[raw.find("{"):])
    assert payload["ok"] is True
    assert payload["failed"] == 0
