"""Saha basıncı, debi birimi, API 617 sürücü marjı ve boyutsuz katsayı regresyonları."""

import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kasp.api.server import app
from kasp.core.selection import TurbineSelector
from kasp.core.thermo import ThermoEngine
from kasp.services.calculation_service import execute_design_calculation
from kasp.services.chart_data_builder import build_all_chart_payloads
from kasp.services.performance_service import evaluate_field_performance
from kasp.services.station_service import _fallback_convert_flow_with_mw
from kasp.services.validation_service import validate_design_inputs

ROOT = Path(__file__).resolve().parent
GAUGE = {
    "p_in": 20.0, "p_in_unit": "bar(g)", "p_out": 50.0, "p_out_unit": "bar(g)",
    "t_in": 20.0, "t_in_unit": "°C", "flow": 50.0, "flow_unit": "kg/s",
    "gas_comp": {"METHANE": 100.0}, "eos_method": "coolprop",
    "method": "Metot 1: Ortalama Ozellikler", "poly_eff": 82.0,
}
FIELD = {**GAUGE, "t_out": 105.0, "t_out_unit": "°C"}
CURVES = {"performance_correction_data": {
    "temperature_correction": {"points": [0, 15, 30], "power_factor": [1.08, 1.0, 0.91], "hr_factor": [0.98, 1.0, 1.02]},
    "altitude_correction": {"points": [0, 2000], "power_factor": [1.0, 0.8]},
}}


@pytest.mark.parametrize("site", [{"ambient_pressure": 85.0}, {"altitude": 1457.0}, {"ambient_pressure": 850.0}])
def test_design_gauge_pressure_uses_site_atmosphere(site):
    res = execute_design_calculation({**GAUGE, **site})
    assert res["p_in_bar"] == pytest.approx(20.85, abs=0.002)
    assert res["compression_ratio"] == pytest.approx(50.85 / 20.85, rel=1e-3)


def test_engine_reads_site_pressure_without_the_service():
    res = ThermoEngine().calculate_design_performance({**GAUGE, "ambient_pressure": 85.0, "altitude": 0})
    assert res["compression_ratio"] == pytest.approx(50.85 / 20.85, rel=1e-3)


def test_validation_uses_the_same_site_pressure_as_the_calculation():
    report = validate_design_inputs({**GAUGE, "ambient_pressure": 101.325, "altitude": 1457.0})
    assert report["metrics"]["pressure_ratio"] == pytest.approx(50.85 / 20.85, abs=0.002)


def test_field_performance_gauge_pressure_uses_site_atmosphere():
    gauge = evaluate_field_performance({**FIELD, "ambient_pressure": 85.0})
    absolute = evaluate_field_performance({
        **FIELD, "ambient_pressure": 85.0,
        "p_in": 20.85, "p_in_unit": "bar(a)", "p_out": 50.85, "p_out_unit": "bar(a)",
    })
    assert gauge["comparison"] == absolute["comparison"]


def test_chart_pressures_use_site_atmosphere():
    inputs = {**GAUGE, "ambient_pressure": 85.0}
    low = build_all_chart_payloads(inputs=inputs, results={}, selected_units=[])
    absolute = build_all_chart_payloads(
        inputs={**inputs, "p_in": 20.85, "p_in_unit": "bar(a)", "p_out": 50.85, "p_out_unit": "bar(a)"},
        results={}, selected_units=[],
    )
    assert low["stage_overview"] == absolute["stage_overview"]


def test_oem_curve_turbine_is_derated_by_manual_ambient_pressure():
    low, _, source = TurbineSelector._correct_performance(1000.0, 10000.0, 15.0, 85.0, 0, CURVES)
    assert source == "oem_curve"
    assert low == pytest.approx(1000 * (1 - 0.2 * 1457 / 2000), rel=1e-3)
    by_altitude, _, _ = TurbineSelector._correct_performance(1000.0, 10000.0, 15.0, 101.325, 1500, CURVES)
    both, _, _ = TurbineSelector._correct_performance(1000.0, 10000.0, 15.0, 84.556, 1500, CURVES)
    assert both == pytest.approx(by_altitude, rel=1e-3)


@pytest.mark.parametrize("iso_kw,selected", [(10300.0, False), (10400.0, True)])
def test_turbine_must_cover_the_api617_driver_margin(iso_kw, selected):
    turbine = {"manufacturer": "X", "model": "T", "type": "Industrial", "iso_power_kw": iso_kw, "iso_heat_rate_kj_kwh": 10000.0}
    assert bool(TurbineSelector.select_units(10000.0, {}, [turbine])) is selected


def test_field_performance_rejects_unknown_flow_unit():
    with pytest.raises(ValueError, match="lb/h"):
        evaluate_field_performance({**FIELD, "flow_unit": "lb/h"})


def test_station_rejects_unknown_flow_unit():
    with pytest.raises(ValueError, match="lb/h"):
        _fallback_convert_flow_with_mw(10.0, "lb/h", 18.0)
    resp = TestClient(app).post("/api/v1/calculations/station", json={"inputs": {**GAUGE, "flow_unit": "lb/h"}})
    assert resp.status_code == 422


def _pipe(flow, unit):
    return TestClient(app).post(
        "/api/v1/calculations/pipe-sizing", json={"flow": flow, "flow_unit": unit, "pressure_bar": 50.0}
    )


@pytest.mark.parametrize("flow,unit", [(180000.0, "kg/h"), (180.0, "t/h"), (233820.0, "Sm³/h")])
def test_pipe_sizing_converts_flow_units(flow, unit):
    assert _pipe(flow, unit).json()["actual_velocity_ms"] == pytest.approx(_pipe(50.0, "kg/s").json()["actual_velocity_ms"], rel=2e-3)


@pytest.mark.parametrize("unit", ["lb/h", "m³/h"])
def test_pipe_sizing_rejects_unsupported_flow_unit(unit):
    resp = _pipe(100.0, unit)
    assert resp.status_code == 422
    assert unit in resp.json()["detail"]


def test_results_view_shows_no_invented_coefficients_or_uncertainties():
    probe = r"""
globalThis.localStorage = { getItem: () => "", setItem: () => {}, removeItem: () => {} };
const m = await import("./kasp/web/src/components/resultsView.js");
const empty = m.dimensionlessTabHtml({}, "tr");
for (const fake of ["0.0450", "0.520", "85.0", "2.50"]) {
  if (empty.includes(`<td>${fake}</td>`)) throw new Error("invented value " + fake);
}
const real = m.dimensionlessTabHtml({ flow_coefficient: 0.031, v_in: 0.07, v_out: 0.035 }, "tr");
if (!real.includes("<td>0.0310</td>") || !real.includes("<td>2.00</td>")) throw new Error(real);
const unc = m.uncertaintyTabHtml({ polyEff: 82, powerShaftTotalKw: 1000, totalHead: 100 }, "tr");
if (unc.includes("±") || !unc.includes("1000.0 kW")) throw new Error(unc);
"""
    res = subprocess.run(["node", "--input-type=module", "-e", probe], cwd=ROOT, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
