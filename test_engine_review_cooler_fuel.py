"""Regression tests for engine review findings 28, 33, 34 and 50 (air cooler, fuel, consistency mode, intercooler)."""
import json
import math
import re
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kasp.api.server import app, require_auth
from kasp.core.thermo import ThermoEngine
from kasp.integrations.air_cooler.adapter import AirFinnedGasCooler
from kasp.integrations.registry import calculate_module
from kasp.services.calculation_service import (
    build_input_signature,
    execute_design_calculation,
    input_signature_differences,
)
from kasp.services.design_input_service import ENGINEERING_PRESETS
from kasp.services.performance_service import evaluate_ptc10_performance
from kasp.services.station_service import calculate_station_process_model

ROOT = Path(__file__).resolve().parent
client = TestClient(app)

NG = {"METHANE": 85.0, "ETHANE": 7.0, "PROPANE": 4.0, "NITROGEN": 2.0, "CARBONDIOXIDE": 2.0}
CO2 = {"CARBONDIOXIDE": 95.0, "METHANE": 3.0, "NITROGEN": 2.0}
METHODS = [
    "Metot 1: Ortalama Özellikler", "Metot 2: Endpoint Yaklaşımı", "Metot 3: Artımlı Basınç",
    "Metot 4: Doğrudan H-S", "Metot 5: Huntington-RK45 Diferansiyel", "Metot 6: Schultz 3-Üslü Gerçek Gaz",
]
# 2.md F1: PR EOS, 100 kg/s, 19 °C, target 80 %, one stage.
F1 = {
    "p_in": 50.66, "p_in_unit": "bar(a)", "p_out": 150.0, "p_out_unit": "bar(a)", "t_in": 19.0, "t_in_unit": "°C",
    "flow": 100.0, "flow_unit": "kg/s", "gas_comp": NG, "eos_method": "pr", "poly_eff": 80.0, "num_stages": 1,
    "method": METHODS[5],
}
CO2_CASE = {**F1, "p_in": 16.0, "p_out": 40.0, "gas_comp": CO2, "num_stages": 2, "intercooler_t": 35.0}
STATION = {
    "p_in": 45.0, "p_in_unit": "bar(a)", "p_out": 75.0, "p_out_unit": "bar(a)", "t_in": 25.0, "t_in_unit": "°C",
    "flow": 120.0, "flow_unit": "kg/s", "gas_comp": {"METHANE": 95.0, "ETHANE": 3.0, "NITROGEN": 2.0},
    "eos_model": "gerg2008", "calc_method": METHODS[5], "poly_eff": 80.0, "mech_eff": 98.0, "therm_eff": 35.0,
    "num_units": 2, "num_stages": 1, "ambient_temp": 15.0, "ambient_pressure": 101.325, "altitude": 0.0,
}
COOLER = {
    "composition": {"METHANE": 92.0, "ETHANE": 4.0, "PROPANE": 1.0, "NITROGEN": 2.0, "CARBONDIOXIDE": 1.0},
    "mass_flow_kgs": 12.0, "p_in_bar": 75.0, "p_out_bar": 74.6, "t_in_c": 84.4, "t_out_c": 45.0,
    "air_in_c": 15.0, "air_out_c": 35.0,
}


@pytest.fixture(scope="module")
def engine():
    return ThermoEngine()


def consistency(engine, **changes):
    return engine.calculate_design_performance_with_mode({**F1, "use_consistency_iteration": True, **changes})


def cooler(**changes):
    result = calculate_station_process_model({**STATION, **changes})
    return result, result["equipment_sizing"]["air_coolers"]


# --- Finding 33: consistency mode ---------------------------------------------------------

@pytest.mark.parametrize("method, p_in, p_out, gas_power_kw", [
    (METHODS[5], 50.66, 150.0, 17724.0),
    (METHODS[2], 50.66, 150.0, 17767.0),
    (METHODS[5], 20.0, 80.0, 25293.0),
])
def test_consistency_mode_solves_for_the_target(engine, method, p_in, p_out, gas_power_kw):
    result = consistency(engine, method=method, p_in=p_in, p_out=p_out)
    assert result["power_gas_total_kw"] == pytest.approx(gas_power_kw, rel=3e-3)
    assert result["actual_poly_efficiency"] * 100.0 == pytest.approx(80.0, abs=0.1)
    assert result["consistency_converged"] is True


@pytest.mark.parametrize("target", [55.0, 80.0, 96.0])
@pytest.mark.parametrize("method", METHODS)
def test_consistency_mode_converges_for_every_method(engine, method, target):
    result = consistency(engine, method=method, poly_eff=target)
    assert result["consistency_converged"] is True
    assert result["actual_poly_efficiency"] * 100.0 == pytest.approx(target, abs=0.1)
    assert result["design_poly_efficiency"] == pytest.approx(target / 100.0)
    note = [w for w in result["warnings"] if "Tutarlılık" in w]
    assert len(note) == 1 and f"%{target:.2f}" in note[0] and "yakınsamadı" not in note[0]


def test_consistency_mode_reports_failure(engine):
    # One pass cannot reach the target with method 3, and the closest pass is returned.
    result = consistency(engine, method=METHODS[2], max_consistency_iter=1)
    assert result["consistency_converged"] is False
    note = [w for w in result["warnings"] if "Tutarlılık" in w]
    assert "yakınsamadı" in note[0] and "%80.00" in note[0] and "%79.18" in note[0]


def test_consistency_note_reaches_api_and_station():
    inputs = {**STATION, "eos_model": "pr", "use_consistency_iteration": True}
    design = client.post("/api/v1/calculations/design", json=inputs).json()
    assert any("Tutarlılık" in str(w) for w in design["warnings"])
    assert any("Tutarlılık" in w for w in calculate_station_process_model(inputs)["warnings"])


# --- Finding 34: fuel ----------------------------------------------------------------------

@pytest.mark.parametrize("gas", [CO2, {"CARBONDIOXIDE": 100.0}])
def test_non_combustible_process_gas_gives_no_fuel_figure(engine, gas):
    result = engine.calculate_design_performance({**CO2_CASE, "gas_comp": gas})
    assert result["fuel_unit_kgh"] is None and result["fuel_total_kgh"] is None
    assert any("Yakıt tüketimi hesaplanmadı" in w for w in result["warnings"])
    assert result["heat_rate"] == pytest.approx(3600.0 / 0.35, rel=1e-6)


def test_separate_fuel_gas_is_used(engine):
    result = engine.calculate_design_performance({**CO2_CASE, "fuel_gas_comp": {"METHANE": 100.0}})
    expected = result["power_motor_per_unit_kw"] / 0.35 * 3600.0 / result["lhv"]
    assert result["lhv"] == pytest.approx(50000.0, rel=5e-3)
    assert result["fuel_unit_kgh"] == pytest.approx(expected, rel=1e-6)
    assert not any("Yakıt" in w for w in result["warnings"])


def test_natural_gas_default_is_unchanged(engine):
    default = engine.calculate_design_performance(dict(F1))
    for empty in ({}, None):
        assert engine.calculate_design_performance({**F1, "fuel_gas_comp": empty})["fuel_unit_kgh"] == default["fuel_unit_kgh"]
    assert default["fuel_unit_kgh"] == pytest.approx(4000.0, rel=0.1)
    assert not any("Yakıt" in w for w in default["warnings"])


@pytest.mark.parametrize("url, eos_key", [
    ("/api/v1/calculations/design", "eos_model"), ("/api/calculate/design", "eos_method"),
])
def test_api_takes_and_checks_the_fuel_gas(url, eos_key, monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, require_auth, lambda: None)
    body = {**CO2_CASE, eos_key: "pr"}

    def post(**changes):
        return client.post(url, json={**body, **changes})

    data = post(fuel_gas_comp={"CH4": 100.0}).json()
    assert (data.get("results") or data)["fuel_unit_kgh"] > 0
    for bad in ({"METHANE": -5.0}, {"KEROSENE": 100.0}, {"METHANE": 0.0}):
        response = post(fuel_gas_comp=bad)
        assert response.status_code == 422 and "Yakıt gazı" in response.text


def test_station_fuel(engine):
    inputs = {**STATION, "eos_model": "pr", "gas_comp": CO2, "p_in": 16.0, "p_out": 40.0}
    result = calculate_station_process_model(inputs)
    fuel = result["equipment_sizing"]["fuel_gas"]
    assert all(fuel[k] is None for k in (
        "fuel_per_unit_kgh", "fuel_per_unit_sm3h", "total_fuel_kgh", "total_fuel_sm3h",
        "design_fuel_per_unit_kgh", "design_total_fuel_kgh"))
    assert any("Yakıt tüketimi hesaplanmadı" in w for w in result["warnings"])
    own = calculate_station_process_model({**inputs, "fuel_gas_comp": {"METHANE": 100.0}})
    assert own["equipment_sizing"]["fuel_gas"]["total_fuel_kgh"] > 0
    assert not any("Yakıt tüketimi" in w for w in own["warnings"])
    with pytest.raises(ValueError, match="Yakıt gazı"):
        calculate_station_process_model({**inputs, "fuel_gas_comp": {"METHANE": -1.0}})


def test_station_does_not_reuse_a_design_made_with_another_fuel():
    inputs = {**STATION, "eos_model": "pr", "gas_comp": CO2, "p_in": 16.0, "p_out": 40.0}
    design = execute_design_calculation({**inputs, "fuel_gas_comp": {"CH4": 50.0}})

    def reused(**changes):
        warnings = calculate_station_process_model({**inputs, **changes}, design_results=design)["warnings"]
        return not any("yakıt gazı bileşimi" in w for w in warnings)

    assert reused(fuel_gas_comp={"METHANE": 100.0})
    assert not reused(fuel_gas_comp={"METHANE": 60.0, "NITROGEN": 40.0})
    assert not reused()


def test_signature_without_fuel_matches_an_old_project():
    current = build_input_signature({"gas_comp": NG, "fuel_gas_comp": {}}, eos="pr")
    missing = build_input_signature({"gas_comp": NG}, eos="pr")
    old = {k: v for k, v in current.items() if k != "fuel_gas_comp"}
    assert input_signature_differences(old, current) == input_signature_differences(old, missing) == []
    assert input_signature_differences(current, missing) == input_signature_differences(missing, current) == []


def test_measured_flow_of_a_lean_fuel_gives_an_efficiency():
    field = {"p1_pa": 16e5, "t1_k": 293.15, "p2_pa": 40e5, "t2_k": 383.15, "flow_kgs": 50.0, "gas_comp": CO2,
             "eos_method": "pr", "mech_eff": 98.0, "driver_mode": "fuel_flow", "driver_val": 9000.0}
    lean = ThermoEngine().evaluate_performance({**field, "fuel_gas_comp": {"NITROGEN": 85.0, "METHANE": 15.0}})
    lhv = 0.15 * 16.043 * 50035.0 / (0.15 * 16.043 + 0.85 * 28.014)
    expected = lean["motor_power_kw"] / (9000.0 * lhv / 3600.0) * 100.0
    assert lean["turb_eff"] == pytest.approx(expected, rel=5e-3) and lean["actual_heat_rate"] > 0
    assert any("ön kontrol" in w for w in lean["warnings"])
    assert not any("hesaplanmadı" in w or "hesaplanamadı" in w for w in lean["warnings"])


def test_measured_flow_of_an_inert_fuel_gives_none_not_zero(tmp_path):
    from pypdf import PdfReader
    from kasp.ui.performance_workflow import build_performance_report_payload
    from kasp.utils.reporting import ReportGenerator

    field = {"p_in": 16.0, "p_in_unit": "bar(a)", "p_out": 40.0, "p_out_unit": "bar(a)", "t_in": 20.0, "t_out": 110.0,
             "flow": 50.0, "flow_unit": "kg/s", "gas_comp": CO2, "eos_method": "pr", "therm_eff": 35.0,
             "fuel_flow_kgh": 2000.0, "fuel_gas_comp": {"NITROGEN": 100.0}}
    result = evaluate_ptc10_performance(field)
    for key in ("turb_eff", "actual_therm_eff", "actual_heat_rate", "corrected_heat_rate",
                "deviation_therm_eff", "deviation_heat_rate"):
        assert result[key] is None, key
    assert any("Türbin verimi hesaplanamadı" in w for w in result["warnings"])
    _, desktop = build_performance_report_payload({}, result, design_inputs={"therm_eff": 35.0}, design_results={"heat_rate": 10000.0})
    for key in ("actual_therm_eff", "deviation_therm_eff", "deviation_heat_rate", "deviation_corrected_heat_rate"):
        assert desktop[key] is None, key
    for name, results in (("web", result), ("desktop", desktop)):
        path = tmp_path / f"{name}.pdf"
        ReportGenerator(str(path), ThermoEngine()).generate_performance_report(field, results)
        text = " ".join(" ".join(page.extract_text() for page in PdfReader(str(path)).pages).split())
        assert "Hesaplanamadı" in text and "0 kJ/kWh" not in text


def test_sankey_uses_the_heat_rate_when_fuel_is_missing():
    from kasp.utils.graphs import GraphGenerator
    canvas = GraphGenerator(ThermoEngine()).create_power_sankey({
        "fuel_unit_kgh": None, "lhv": 0.0, "heat_rate": 12000.0, "power_motor_per_unit_kw": 3000.0,
        "power_shaft_per_unit_kw": 2900.0, "power_gas_per_unit_kw": 2800.0})
    texts = " ".join(t.get_text() for t in canvas.fig.axes[0].texts)
    assert "10000 kW" in texts and "35%" not in texts


def test_excel_names_a_missing_fuel_figure():
    from openpyxl import load_workbook
    from kasp.services.module_report_service import build_module_workbook
    book = load_workbook(build_module_workbook({}, {"fuel_unit_kgh": None, "fuel_total_kgh": None}, {}, {}))
    rows = [row for ws in book for row in ws.iter_rows(max_col=2, values_only=True) if "Yakıt" in str(row[0])]
    fuel = [value for label, value in rows if "kg/h" in label]
    assert fuel == ["Hesaplanamadı"] * 3


def test_performance_evaluation_gives_no_absurd_fuel():
    field = {"p_in": 16.0, "p_in_unit": "bar(a)", "p_out": 40.0, "p_out_unit": "bar(a)", "t_in": 20.0, "t_out": 110.0,
             "flow": 50.0, "flow_unit": "kg/s", "gas_comp": CO2, "eos_method": "pr", "therm_eff": 35.0}
    result = evaluate_ptc10_performance(field)
    assert result["fuel_cons_kg_h"] is None
    assert any("Yakıt tüketimi hesaplanmadı" in str(w) for w in result["warnings"])
    # A measured fuel flow is not combined with the heating value of a CO2 process gas.
    measured = evaluate_ptc10_performance({**field, "fuel_flow_kgh": 2000.0})
    assert measured["fuel_cons_kg_h"] == 2000.0
    assert any("50000 kJ/kg" in str(w) for w in measured["warnings"])


def test_reports_print_a_missing_fuel_figure(tmp_path):
    from pypdf import PdfReader
    from kasp.services.module_report_service import build_module_workbook
    from kasp.utils.reporting import ReportGenerator

    inputs = {**CO2_CASE, "project_name": "CO2"}
    results = execute_design_calculation(inputs)
    build_module_workbook(inputs, results, {}, {})
    path = tmp_path / "co2.pdf"
    ReportGenerator(str(path), ThermoEngine()).generate_design_report(inputs, results, [])
    text = " ".join(page.extract_text() for page in PdfReader(str(path)).pages)
    assert "Hesaplanamadı" in text and "Yakıt tüketimi hesaplanmadı" in " ".join(text.split())


# --- Finding 50: intercooler ---------------------------------------------------------------

def test_intercooler_never_heats_the_gas(engine):
    # LNG preset path of 2.md F6: stage 1 leaves at 7.2 °C, the "cooler" delivered 25 °C.
    result = engine.calculate_design_performance({
        **F1, "p_in": 31.0, "t_in": -20.0, "p_out": 80.0, "gas_comp": {"METHANE": 98.0, "ETHANE": 1.5, "NITROGEN": 0.5},
        "num_stages": 3, "intercooler_t": 25.0, "intercooler_dp_pct": 2.0, "poly_eff": 78.0,
    })
    first, second, third = result["stages"]
    assert second["t_in"] == pytest.approx(first["t_out"])
    assert third["t_in"] == pytest.approx(298.15)
    notes = [w for w in result["warnings"] if "ara soğutucu" in w and "ısıtılmadı" in w]
    assert len(notes) == 1 and "Kademe 1" in notes[0]


@pytest.mark.parametrize("preset", ENGINEERING_PRESETS, ids=lambda p: p["id"])
def test_shipped_presets_do_not_ask_the_intercooler_to_heat(engine, preset):
    inputs = {**preset["inputs"], "eos_method": "pr", "method": METHODS[5]}
    assert not any("ısıtılmadı" in w for w in engine.calculate_design_performance(inputs)["warnings"])


# --- Finding 28: air cooler ----------------------------------------------------------------

def test_undersized_cooler_reports_the_achievable_outlet():
    # 3.md finding 5, in warm air: at 15 °C two bays with 6 tube rows do have the area.
    result, ac = cooler(cooler_bays_count=2, ambient_temp=35.0)
    assert 45.0 < ac["outlet_temp_c"] < ac["inlet_temp_c"]
    assert ac["capacity_limited"] is True
    assert any("Hava Soğutucu" in w and "kapasite" in w for w in result["warnings"])
    outlet = {n["id"]: n for n in result["nodes"]}["N07_COOLER_OUTLET"]
    assert outlet["temp_c"] == pytest.approx(ac["outlet_temp_c"], abs=0.05)


def test_eos_failure_at_a_trial_outlet_restarts_the_whole_cooler(monkeypatch):
    from kasp.core.properties import ThermodynamicSolver
    solve = ThermodynamicSolver._dispatch
    failed = []

    def breaking_above(t_min_k):
        def dispatch(self, p_pa, t_k, gas_obj, eos):
            if eos == "gerg2008" and 74.5e5 < p_pa < 74.7e5 and t_k > t_min_k:  # cooler outlet only
                failed.append(t_k)
                raise ValueError("No density solutions")
            return solve(self, p_pa, t_k, gas_obj, eos)
        return dispatch

    monkeypatch.setattr(ThermodynamicSolver, "_dispatch", breaking_above(0.0))
    _, first = cooler(cooler_bays_count=2, ambient_temp=35.0)
    failed.clear()
    # The 45 °C target still works; the first trial outlet above it fails.
    monkeypatch.setattr(ThermodynamicSolver, "_dispatch", breaking_above(45.5 + 273.15))
    _, trial = cooler(cooler_bays_count=2, ambient_temp=35.0)
    assert failed
    for key in ("outlet_temp_c", "total_heat_duty_mw", "pressure_drop_bar", "design_warnings"):
        assert trial[key] == first[key], key
    for text in ("İstenen EOS", "kapasitesi yetersiz"):
        assert sum(text in w for w in trial["design_warnings"]) == 1, text


def test_large_station_at_the_bay_limit_is_not_reported_at_45_c():
    _, ac = cooler(p_in=40.0, p_out=100.0, flow=600.0, num_units=6, ambient_temp=40.0)
    assert ac["bay_count"] == 16 and ac["outlet_temp_c"] > 45.0


def test_sufficient_cooler_keeps_the_target_without_warning():
    result, ac = cooler()
    assert ac["outlet_temp_c"] == 45.0 and ac["capacity_limited"] is False
    assert not any("kapasite" in w for w in ac["design_warnings"])


def test_cooler_outlet_is_never_above_the_inlet():
    # 3.md finding 5: gas entered at 34.1 °C and left at 43.0 °C.
    _, ac = cooler(p_in=60.0, p_out=66.0, cooler_air_temp_c=38.0, cooler_max_outlet_temp_c=35.0)
    assert ac["outlet_temp_c"] <= ac["inlet_temp_c"]
    assert ac["total_heat_duty_mw"] == 0.0
    assert not any("43.0" in w for w in ac["design_warnings"])


def test_fin_efficiency_is_applied_once():
    # 6.md finding 11. The outside film coefficient already contains the fin efficiency.
    result = calculate_module("air_cooler", {**COOLER, "auto_size": False, "geometry": {"tubes_per_row": 60}})["results"]
    detail, g = result["detail"], result["geometry"]
    d_out, d_in = g["tube_od"], g["tube_od"] - 2.0 * g["tube_thickness"]
    tubes = g["tubes_per_row"] * g["tube_rows"]
    increase = result["actual_area_m2"] / (math.pi * d_out * g["tube_length"] * tubes)
    resistance = (
        1.0 / detail["h_outside_actual_W_m2K"] + g["fouling_out"]
        + increase * d_out / d_in * (1.0 / detail["h_inside_W_m2K"] + g["fouling_in"])
        + increase * d_out * math.log(d_out / d_in) / (2.0 * g["tube_k"])
    )
    assert detail["surface_efficiency"] < 0.95
    assert result["u_value_w_m2k"] == pytest.approx(1.0 / resistance, rel=0.02)


def test_fan_power_follows_site_pressure():
    one = {**COOLER, "auto_size": False, "geometry": {"tubes_per_row": 60}}
    sea = calculate_module("air_cooler", one)["results"]
    high = calculate_module("air_cooler", {**one, "ambient_pressure": 80.0})["results"]
    altitude = calculate_module("air_cooler", {**one, "altitude": 1950.0, "ambient_pressure": 101.325})["results"]
    assert high["fan_power_kw"] / sea["fan_power_kw"] == pytest.approx((101.325 / 80.0) ** 2, rel=0.03)
    assert altitude["fan_power_kw"] == pytest.approx(high["fan_power_kw"], rel=0.02)
    assert high["air_mass_flow_kgs"] == pytest.approx(sea["air_mass_flow_kgs"])


def test_cooler_bays_share_the_flow_and_report_totals():
    geometry = {"tubes_per_row": 60, "n_fans": 2}
    one = calculate_module("air_cooler", {**COOLER, "auto_size": False, "geometry": geometry})["results"]
    three = calculate_module("air_cooler", {
        **COOLER, "mass_flow_kgs": 36.0, "bay_count": 3, "auto_size": False, "geometry": geometry})["results"]
    assert three["gas_velocity_ms"] == pytest.approx(one["gas_velocity_ms"])
    assert three["overdesign_pct"] == pytest.approx(one["overdesign_pct"])
    for total in ("heat_duty_kw", "required_area_m2", "actual_area_m2", "air_mass_flow_kgs", "air_volume_m3h", "fan_power_kw"):
        assert three[total] == pytest.approx(3.0 * one[total]), total
    assert three["bay_count"] == 3


def test_cooler_design_at_its_limit_is_reported_as_failed():
    failed = calculate_module("air_cooler", {**COOLER, "mass_flow_kgs": 50.0, "geometry": {"tubes_per_row": 110}})
    assert failed["success"] is False and failed["results"]["design_ok"] is False
    assert "başarısız" in failed["warnings"][0]
    good = calculate_module("air_cooler", {**COOLER, "geometry": {"tubes_per_row": 80}})
    assert good["success"] is True and good["results"]["design_ok"] is True


@pytest.mark.parametrize("bays", [0, -1, 2.5, "x"])
def test_invalid_bay_count_is_rejected(bays):
    with pytest.raises(ValueError, match="bay"):
        calculate_module("air_cooler", {**COOLER, "bay_count": bays})


def test_station_detailed_cooler_uses_its_own_bays(monkeypatch):
    from kasp.integrations.air_cooler.adapter import AirCoolerAdapter
    seen = {}
    calculate = AirCoolerAdapter.calculate
    monkeypatch.setattr(AirCoolerAdapter, "calculate", lambda self, payload, *a: seen.update(payload) or calculate(self, payload, *a))
    _, ac = cooler(include_air_cooler_design=True, altitude=1000.0)
    assert seen["bay_count"] == ac["bay_count"] and seen["geometry"]["n_fans"] == ac["fans_per_bay"]
    assert seen["ambient_pressure"] == pytest.approx(89.87, abs=0.1)


# Startup form of the web sidebar (DEFAULT_DESIGN_INPUTS): 443 kg/s, short duty, dP decides the bays.
WEB_DEFAULT = {**STATION, "p_in": 50.66, "t_in": 19.0, "flow": 443.0, "gas_comp": NG, "eos_model": "coolprop",
               "poly_eff": 90.0, "num_units": 1}


def test_automatic_bays_meet_duty_and_pressure_drop():
    _, ac = cooler(**WEB_DEFAULT)
    bundle = ac["tube_bundle"]
    assert bundle["tubes_per_row"] <= 120
    assert ac["pressure_drop_bar"] <= bundle["allowable_dp_bar"] and ac["capacity_limited"] is False
    assert ac["design_warnings"] == []
    # One bay less fails on ΔP or needs more tubes in total (more rows).
    _, fewer = cooler(**WEB_DEFAULT, cooler_bays_count=ac["bay_count"] - 1)
    assert (fewer["pressure_drop_bar"] > bundle["allowable_dp_bar"]
            or fewer["bay_count"] * fewer["tube_bundle"]["tube_rows"] > ac["bay_count"] * bundle["tube_rows"])


def test_more_bays_advice_is_true_for_the_shown_pressure_drop():
    _, ac = cooler(**WEB_DEFAULT, cooler_bays_count=4)
    notes = [w for w in ac["design_warnings"] if "basınç kaybı" in w]
    assert len(notes) == 1 and "ön kontrol" in notes[0]
    assert ac["pressure_drop_bar"] > 0.85 and f"{ac['pressure_drop_bar']:.3f} bar" in notes[0]
    needed = int(re.search(r"en az (\d+) bay", notes[0]).group(1))
    assert cooler(**WEB_DEFAULT, cooler_bays_count=needed)[1]["pressure_drop_bar"] <= 0.50
    assert cooler(**WEB_DEFAULT, cooler_bays_count=needed - 1)[1]["pressure_drop_bar"] > 0.50


def test_bay_limit_does_not_advise_more_bays():
    _, ac = cooler(**{**WEB_DEFAULT, "flow": 2500.0})
    notes = [w for w in ac["design_warnings"] if "basınç kaybı" in w]
    assert ac["bay_count"] == 16 and len(notes) == 1
    assert "artırın" not in notes[0] and "16 bay" in notes[0]


@pytest.mark.parametrize("bays", [None, 6])
def test_cooler_estimate_agrees_with_the_detailed_model(bays):
    changes = {**WEB_DEFAULT, **({"cooler_bays_count": bays} if bays else {})}
    _, quick = cooler(**changes)
    result, ac = cooler(**changes, include_air_cooler_design=True)
    detail = ac["detailed_design"]
    assert detail["design_ok"] is (bays is None)
    assert quick["pressure_drop_bar"] == pytest.approx(detail["gas_pressure_drop_bar"], rel=0.1)
    # The detailed result governs downstream.
    assert ac["pressure_drop_bar"] == pytest.approx(detail["gas_pressure_drop_bar"], abs=1e-3)
    outlet = {n["id"]: n for n in result["nodes"]}["N07_COOLER_OUTLET"]
    assert outlet["pressure_bar"] == pytest.approx(75.0 - ac["pressure_drop_bar"], abs=0.01)
    assert outlet["temp_c"] == pytest.approx(detail["gas_outlet_temp_c"], abs=0.05)
    # The web sends its stored detailed result back: same case is used, another case is not.
    resent, again = cooler(**changes, air_cooler_design=detail)
    assert again["pressure_drop_bar"] == ac["pressure_drop_bar"] and again["detailed_design"] == detail
    _, other = cooler(**{**changes, "flow": 300.0}, air_cooler_design=detail)
    assert other["detailed_design"] is None


def test_dense_co2_preset_passes_the_detailed_model():
    # The mean density hid the lower density at the hot end: estimate 0.496 bar, detailed model 0.511 bar (failed).
    preset = next(p for p in ENGINEERING_PRESETS if p["id"] == "co2_injection")["inputs"]
    result = calculate_station_process_model({**preset, "ambient_temp": 15.0, "include_air_cooler_design": True})
    ac = result["equipment_sizing"]["air_coolers"]
    assert ac["detailed_design"]["design_ok"] is True and ac["design_warnings"] == []


def test_altitude_reduces_the_estimated_bay_capacity():
    _, sea = cooler(cooler_bays_count=2, ambient_temp=35.0)
    _, high = cooler(cooler_bays_count=2, ambient_temp=35.0, ambient_pressure=80.0)
    assert high["outlet_temp_c"] > sea["outlet_temp_c"]


# --- Fix round 2: the bay count follows the heat transfer area of the detailed model -------

CASES = {"120 kg/s": STATION, **{p["id"]: p["inputs"] for p in ENGINEERING_PRESETS}}


@pytest.mark.parametrize("air_c", [15.0, 25.0, 35.0, 40.0])
@pytest.mark.parametrize("case", CASES)
def test_station_cooler_passes_the_detailed_model_or_shows_the_achievable_outlet(case, air_c):
    result = calculate_station_process_model({**CASES[case], "ambient_temp": air_c, "include_air_cooler_design": True})
    ac = result["equipment_sizing"]["air_coolers"]
    detail = ac["detailed_design"]
    assert detail["design_ok"] is True, (ac["bay_count"], detail["overdesign_pct"], detail["gas_pressure_drop_bar"])
    assert detail["geometry"]["tube_rows"] == ac["tube_bundle"]["tube_rows"] <= 6
    assert ac["pressure_drop_bar"] == pytest.approx(detail["gas_pressure_drop_bar"], abs=1e-3)
    limited = [w for w in ac["design_warnings"] if "kapasitesi yetersiz" in w]
    assert ac["capacity_limited"] is bool(limited) is (ac["outlet_temp_c"] > 45.0)


def test_warm_air_raises_the_tube_rows_and_keeps_45_c():
    # 8 bays with 4 rows showed 45 °C without a warning while the detailed area was 19 % short.
    _, ac = cooler(ambient_temp=35.0)
    assert ac["outlet_temp_c"] == 45.0 and ac["design_warnings"] == []
    assert ac["tube_bundle"]["tube_rows"] > 4 and ac["bay_count"] <= 16


@pytest.mark.parametrize("changes", [
    {"ambient_temp": 35.0, "cooler_bays_count": 4},
    {"ambient_temp": 41.0, "flow": 600.0, "num_units": 6},
])
def test_achievable_outlet_is_the_limit_of_the_detailed_model(changes):
    _, ac = cooler(**changes)
    assert ac["capacity_limited"] is True and ac["outlet_temp_c"] > 45.0
    assert ac["bay_count"] == changes.get("cooler_bays_count", 16) and ac["tube_bundle"]["tube_rows"] == 6
    payload = ac["design_payload"]
    assert calculate_module("air_cooler", payload)["results"]["design_ok"] is True
    # Half a degree colder is no longer possible: tolerance of the achievable outlet.
    colder = calculate_module("air_cooler", {**payload, "t_out_c": ac["outlet_temp_c"] - 0.5})["results"]
    assert colder["overdesign_pct"] < 5.0


def test_fan_motor_limit_counts_in_the_selection():
    # LNG preset at 25 °C air: 4 bays meet area and ΔP but need 38 kW per fan.
    preset = {**CASES["lng_boiloff"], "ambient_temp": 25.0, "include_air_cooler_design": True}

    def run(**changes):
        ac = calculate_station_process_model({**preset, **changes})["equipment_sizing"]["air_coolers"]
        notes = [w for w in ac["design_warnings"] if "motor sınırını" in w]
        return ac, ac["detailed_design"]["fan_power_kw"] / ac["total_fans"], notes

    ac, motor_kw, notes = run()
    assert motor_kw <= ac["fan_motor_max_kw"] and not notes
    _, motor_kw, notes = run(cooler_bays_count=4)
    assert motor_kw > ac["fan_motor_max_kw"] and len(notes) == 1
    needed = int(re.search(r"en az (\d+) bay", notes[0]).group(1))
    enough, motor_kw, notes = run(cooler_bays_count=needed)
    assert motor_kw <= ac["fan_motor_max_kw"] and not notes and enough["outlet_temp_c"] == 45.0


def test_fewer_tubes_do_not_break_the_fan_motor_limit():
    # 9 bays x 6 rows meet the limit with 120 tubes (27.9 kW); 105 tubes needed 32.3 kW and the advice was "en az 9 bay".
    lng = CASES["lng_boiloff"]
    result = calculate_station_process_model({
        **lng, "flow": 2.0 * lng["flow"], "eos_model": "pr", "ambient_temp": 25.0, "include_air_cooler_design": True})
    ac = result["equipment_sizing"]["air_coolers"]
    assert ac["detailed_design"]["design_ok"] is True and ac["outlet_temp_c"] == 45.0
    assert ac["detailed_design"]["fan_power_kw"] / ac["total_fans"] <= ac["fan_motor_max_kw"]
    assert not any("motor sınırını" in w for w in ac["design_warnings"])


def test_fan_warning_at_the_bay_limit_advises_a_second_group():
    _, ac = cooler(flow=900.0, eos_model="pr")
    notes = [w for w in ac["design_warnings"] if "motor sınırını" in w]
    assert ac["bay_count"] == 16 and len(notes) == 1
    assert "ikinci bir soğutucu grub" in notes[0] and "artırın" not in notes[0]


def test_duty_that_rounds_to_zero_has_no_detailed_design():
    # The payload carried air that is not heated, so the detailed design button failed on the air temperature.
    _, ac = cooler(flow=0.003, eos_model="pr", num_units=1)
    assert ac["total_heat_duty_mw"] == 0.0 and ac["design_payload"] is None


def test_gas_viscosity_does_not_use_the_liquid_mixing_rule():
    # HEOS labelled this 40 kg/m3 gas "liquid"; the cooler then got 8 bays where 10 are needed (40 °C air).
    from kasp.integrations.air_cooler.adapter import AirCoolerAdapter
    gas = {"HYDROGEN": 20.0, "METHANE": 75.0, "NITROGEN": 5.0}
    heos, pr = (AirCoolerAdapter.build_cooler({"composition": gas, "eos": eos}).get_mixture_transport_properties(50e5, 330.0)
                for eos in ("HEOS", "PR"))
    for key in ("viscosity", "conductivity"):
        assert heos[key] == pytest.approx(pr[key], rel=1e-6), key


def test_cooler_selection_needs_few_full_flashes(monkeypatch):
    # The station page recalculates on every input change. One mixture flash takes about 30 ms; there were 171 here.
    from kasp.integrations.air_cooler.adapter import AirCoolerAdapter, AirFinnedGasCooler
    calls = {"flash": 0, "rating": 0}

    def count(cls, name, key):
        original = getattr(cls, name)

        def counted(*args):
            calls[key] += 1
            return original(*args)

        monkeypatch.setattr(cls, name, counted)

    count(AirFinnedGasCooler, "_update_state_at_pt", "flash")
    count(AirCoolerAdapter, "calculate", "rating")
    result = calculate_station_process_model({**CASES["natural_gas"], "ambient_temp": 40.0})
    assert result["equipment_sizing"]["air_coolers"]["capacity_limited"] is True
    assert 0 < calls["flash"] <= 25 and 0 < calls["rating"] <= 35, calls


@pytest.mark.parametrize("gas, p_bar, t_out_c, fast", [(NG, 75.0, 45.0, True), (CO2, 65.0, 45.0, True), (CO2, 150.0, 45.0, False)])
def test_gas_path_gives_the_results_of_the_full_flash(monkeypatch, gas, p_bar, t_out_c, fast):
    # Dense CO2 is not confirmed as gas, so it keeps the full flash.
    from kasp.integrations.air_cooler.adapter import AirCoolerAdapter, AirFinnedGasCooler
    payload = {**COOLER, "composition": gas, "p_in_bar": p_bar, "p_out_bar": p_bar - 0.4, "t_out_c": t_out_c, "auto_size": False}
    model = AirCoolerAdapter.build_cooler(payload)
    quick = AirCoolerAdapter().calculate(payload, model)["results"]
    assert (model._gas_path is not None) is fast
    monkeypatch.setattr(AirFinnedGasCooler, "_start_gas_path", lambda *args: None)
    model = AirCoolerAdapter.build_cooler(payload)
    full = AirCoolerAdapter().calculate(payload, model)["results"]
    assert model._gas_path is None
    for key in ("overdesign_pct", "gas_pressure_drop_bar", "required_area_m2", "heat_duty_kw"):
        assert quick[key] == pytest.approx(full[key], rel=1e-9), key


def test_capacity_warning_names_a_bay_count_that_works():
    _, ac = cooler(ambient_temp=35.0, cooler_bays_count=4)
    note = next(w for w in ac["design_warnings"] if "kapasitesi yetersiz" in w)
    needed = int(re.search(r"en az (\d+) bay", note).group(1))
    assert cooler(ambient_temp=35.0, cooler_bays_count=needed)[1]["outlet_temp_c"] == 45.0
    assert cooler(ambient_temp=35.0, cooler_bays_count=needed - 1)[1]["outlet_temp_c"] > 45.0


@pytest.mark.parametrize("bays, text", [(2, "Bay veya tüp sırası sayısını artırın"), (16, "ikinci bir soğutucu grubu")])
def test_detailed_cooler_remedy_fits_the_bay_limit(bays, text):
    failed = calculate_module("air_cooler", {
        **COOLER, "mass_flow_kgs": 60.0 * bays, "bay_count": bays, "auto_size": False, "geometry": {"tubes_per_row": 120}})
    assert failed["success"] is False and text in failed["warnings"][0]
    assert ("artırın" in failed["warnings"][0]) is (bays < 16)


def test_cooler_without_heat_duty_gives_a_readable_error():
    # Expansion to 50 bar cools the gas below 45 °C by itself; the air flow was negative ("ufunc 'i1' not supported").
    with pytest.raises(ValueError, match="gazdan ısı çekilmiyor"):
        calculate_module("air_cooler", {**COOLER, "composition": NG, "p_out_bar": 45.0, "t_in_c": 50.5, "air_out_c": 30.0})
    _, ac = cooler(**WEB_DEFAULT, cooler_bays_count=2, include_air_cooler_design=True)
    assert ac["detailed_design"]["design_ok"] is False
    assert not any("ufunc" in w for w in ac["design_warnings"])


def test_failed_heat_transfer_model_is_reported(monkeypatch):
    from kasp.integrations.air_cooler.adapter import AirCoolerAdapter

    def broken(self, *args):
        raise TypeError("ufunc 'i1' not supported")

    monkeypatch.setattr(AirCoolerAdapter, "calculate", broken)
    _, ac = cooler(include_air_cooler_design=True)
    notes = [w for w in ac["design_warnings"] if "ısı transfer alanı hesaplanamadı" in w]
    assert len(notes) == 1 and "ufunc" not in notes[0] and ac["detailed_design"] is None


# --- Web -----------------------------------------------------------------------------------

def run_js(script):
    storage = "globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };"
    done = subprocess.run(["node", "--input-type=module", "-e", storage + script], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_web_reads_a_fuel_composition():
    out = run_js("""
      const { parseFuelGas, formatFuelGas } = await import('./kasp/web/src/store/projectStore.js');
      console.log(JSON.stringify([parseFuelGas('CH4 95, Ethane: 5'), parseFuelGas(' '), parseFuelGas('CH4'),
        parseFuelGas('CH4 -5'), parseFuelGas('CH4 90,5; C2H6 9,5'), formatFuelGas({METHANE: 95, ETHANE: 5}), formatFuelGas({})]));
    """)
    assert out == [{"METHANE": 95, "ETHANE": 5}, {}, None, None, {"METHANE": 90.5, "ETHANE": 9.5}, "METHANE 95; ETHANE 5", ""]


def test_web_sends_the_station_payload_to_the_detailed_cooler():
    source = (ROOT / "kasp/web/src/components/stationTab.js").read_text(encoding="utf-8")
    assert "const payload = stationData.equipment_sizing?.air_coolers?.design_payload;" in source
    _, ac = cooler(altitude=1000.0)
    payload = ac["design_payload"]
    assert payload["bay_count"] == ac["bay_count"] and payload["ambient_pressure"] == pytest.approx(89.87, abs=0.1)
    results = calculate_module("air_cooler", payload)["results"]
    assert results["design_ok"] is True
    assert results["gas_pressure_drop_bar"] == pytest.approx(ac["pressure_drop_bar"], abs=1e-3)


def test_web_preset_clears_the_fuel_and_station_of_the_previous_case():
    out = run_js("""
      const store = await import('./kasp/web/src/store/projectStore.js');
      globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => ({}), text: async () => '{}', headers: { get: () => 'application/json' } });
      const s = store.projectStore;
      s.setState({ presets: [{ id: 'x', title: 'x', inputs: { p_in: 10, gas_comp: { METHANE: 100 } } }] });
      s.setState((p) => ({ inputs: { ...p.inputs, fuel_gas_comp: { ETHANE: 100 }, station_inputs: { p_in: 45, cooler_bays_count: 9 } } }));
      try { store.applyPreset('x'); } catch (_) {}
      console.log(JSON.stringify([store.DEFAULT_DESIGN_INPUTS.fuel_gas_comp, s.getState().inputs.fuel_gas_comp, s.getState().inputs.p_in, 'station_inputs' in s.getState().inputs]));
      process.exit(0);
    """)
    assert out == [{}, {}, 10, False]


def test_lng_preset_says_single_stage():
    preset = next(p for p in ENGINEERING_PRESETS if p["id"] == "lng_boiloff")
    assert preset["inputs"]["num_stages"] == 1 and "tek kademe" in preset["subtitle"]


def test_web_does_not_invent_heating_values_or_fuel():
    source = (ROOT / "kasp/web/src/components/resultsView.js").read_text(encoding="utf-8")
    assert "47000" not in source and "52000" not in source
    scene = (ROOT / "kasp/web/src/components/station3dView.js").read_text(encoding="utf-8")
    assert "* 195" not in scene


# --- Desktop -------------------------------------------------------------------------------

def test_desktop_reads_a_fuel_composition():
    from kasp.ui.design_input_binding import format_fuel_gas, parse_fuel_gas
    assert parse_fuel_gas("CH4 95; Ethane: 5") == {"METHANE": 95.0, "ETHANE": 5.0}
    assert parse_fuel_gas("CH4 90,5, C2H6 9,5") == {"METHANE": 90.5, "ETHANE": 9.5}
    assert parse_fuel_gas("  ") == {}
    assert format_fuel_gas({"METHANE": 95.0, "ETHANE": 5.0}) == "METHANE 95; ETHANE 5"
    for bad in ("CH4", "CH4 -5", "KEROSENE 100", "95"):
        with pytest.raises(ValueError, match="Yakıt gazı"):
            parse_fuel_gas(bad)


def _count_calls(monkeypatch, name):
    calls = []
    original = getattr(AirFinnedGasCooler, name)

    def counted(self, *args):
        calls.append(args)
        return original(self, *args)

    monkeypatch.setattr(AirFinnedGasCooler, name, counted)
    return calls


# Final wave 1: the CoolProp mixture flash finds no density for many H2 blends; the capacity check was skipped
H2_STATION = {**STATION, "p_in": 50.0, "t_in": 20.0, "flow": 50.0}
H2_CASES = [(h2, p_out, "gerg2008") for h2 in (25, 30, 40, 50) for p_out in (75.0, 100.0, 140.0)]


def _h2_cooler(h2, p_out, eos):
    result = calculate_station_process_model({
        **H2_STATION, "p_out": p_out, "eos_model": eos, "gas_comp": {"METHANE": 100.0 - h2, "HYDROGEN": float(h2)},
    })
    return result["equipment_sizing"]["air_coolers"]


@pytest.mark.parametrize("h2, p_out, eos", [*H2_CASES, (30, 75.0, "coolprop"), (50, 140.0, "pr")])
def test_the_cooler_of_a_hydrogen_blend_is_rated(h2, p_out, eos):
    result = _h2_cooler(h2, p_out, eos)
    assert result["design_payload"] is not None
    assert not any("doğrulanmadı" in w or "hesaplanamadı" in w for w in result["design_warnings"])


@pytest.mark.parametrize("h2, p_out", [(30, 75.0), (50, 140.0)])
def test_the_hydrogen_blend_cooler_agrees_with_pr(h2, p_out):
    helmholtz, pr = _h2_cooler(h2, p_out, "gerg2008"), _h2_cooler(h2, p_out, "pr")
    assert helmholtz["outlet_temp_c"] == pytest.approx(pr["outlet_temp_c"], abs=0.5)
    tubes = [c["bay_count"] * c["tube_bundle"]["tube_rows"] * c["tube_bundle"]["tubes_per_row"] for c in (helmholtz, pr)]
    assert tubes[0] == pytest.approx(tubes[1], rel=0.05)


def test_the_imposed_gas_phase_is_released_after_the_flash():
    # Whether a plain CoolProp flash fails at a given point depends on earlier calls, so the failure is imposed here
    class NoDensityWithoutPhase:
        def __init__(self, state):
            self.state, self.phase_calls = state, []

        def update(self, *args):
            if self.phase_calls != ["specify_phase"]:
                raise ValueError("No density solutions")
            self.state.update(*args)

        def __getattr__(self, name):
            if name.endswith("specify_phase"):
                self.phase_calls.append(name)
            return getattr(self.state, name)

    def update(p_pa, t_k, methane, other, share):
        composition = {"METHANE": {"yuzde": methane, "tip": "Molar"}, other: {"yuzde": share, "tip": "Molar"}}
        model = AirFinnedGasCooler(composition, engine="CoolProp", eos="HEOS")
        state = NoDensityWithoutPhase(model._init_abstract_state())
        model._flash_pt(state, p_pa, t_k)
        return state

    state = update(75e5, 318.15, 70.0, "HYDROGEN", 30.0)
    assert state.rhomass() == pytest.approx(75e5 * state.molar_mass() / (8.314463 * 318.15), rel=0.1)
    assert state.phase_calls == ["specify_phase", "unspecify_phase"]
    with pytest.raises(ValueError, match="No density"):  # condensing: gas is not imposed
        update(20e5, 290.0, 50.0, "BUTANE", 50.0)


# Final wave 3: one cooling profile per (P, T in, T out); the PQ flashes of a wet rich gas took 1.4-2.5 s per tube layout
def test_the_condensing_profile_is_built_once_per_condition(monkeypatch):
    calls = _count_calls(monkeypatch, "_solve_cooling_profile")
    result = calculate_station_process_model({
        **STATION, "p_in": 5.0, "p_out": 20.0, "t_in": 50.0, "flow": 50.0, "eos_model": "pr",
        "gas_comp": {"METHANE": 70, "ETHANE": 12, "PROPANE": 9, "BUTANE": 4, "PENTANE": 2, "HEXANE": 1,
                     "NITROGEN": 1, "CARBONDIOXIDE": 1, "WATER": 0.5},
    })
    assert result["equipment_sizing"]["air_coolers"]["design_payload"] is not None
    assert calls
    assert len(calls) == len(set(calls))
