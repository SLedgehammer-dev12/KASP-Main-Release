"""Regression tests for engine review findings 25, 26, 27, 32, 51 and 54 (silent substitutions)."""
import io
import json
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kasp.api.server import app
from kasp.core.performance_corrections import site_ambient_pressure_pa
from kasp.core.thermo import ThermoEngine
from kasp.services.calculation_service import execute_design_calculation
from kasp.services.station_service import calculate_station_process_model
from kasp.services.validation_service import validate_design_inputs

ROOT = Path(__file__).resolve().parent
client = TestClient(app)

BASE = {
    "p_in": 45.0, "p_in_unit": "bar(a)", "p_out": 75.0, "p_out_unit": "bar(a)",
    "t_in": 25.0, "t_in_unit": "°C", "flow": 120.0, "flow_unit": "kg/s",
    "gas_comp": {"METHANE": 95.0, "ETHANE": 3.0, "NITROGEN": 2.0},
    "eos_model": "gerg2008", "calc_method": "Metot 6: Schultz 3-Üslü Gerçek Gaz",
    "poly_eff": 80.0, "mech_eff": 98.0, "therm_eff": 35.0, "num_units": 2, "num_stages": 1,
    "ambient_temp": 15.0, "ambient_pressure": 101.325, "altitude": 0.0,
}
NG = {"METHANE": 85.0, "ETHANE": 7.0, "PROPANE": 4.0, "NITROGEN": 2.0, "CARBONDIOXIDE": 2.0}
TWO_STAGE = {
    **BASE, "p_in": 50.66, "p_out": 150.0, "t_in": 19.0, "flow": 100.0, "gas_comp": NG,
    "eos_model": "pr", "calc_method": "Metot 5: Huntington-RK45 Diferansiyel",
    "num_units": 1, "num_stages": 2, "intercooler_t": 40.0, "intercooler_dp_pct": 2.0,
}


def station(design=None, **changes):
    return calculate_station_process_model({**BASE, **changes}, design)


def power(result):
    return result["station_summary"]["total_power_kw"]


def reuse_warnings(result):
    return [w for w in result["warnings"] if "Tasarım sonuçları kullanılmadı" in w]


@pytest.fixture(scope="module")
def base_design():
    return execute_design_calculation(dict(BASE))


# --- Finding 25: stale design results -------------------------------------------------

def test_matching_design_result_is_reused_without_warning(base_design):
    result = station(base_design)
    # Finding 56: the station power includes the cyclone + filter loss; the design tab value is shown beside it.
    assert result["station_summary"]["design_basis_power_kw"] == pytest.approx(11448.6, rel=1e-4)
    assert power(result) == pytest.approx(11666, rel=2e-3)
    assert reuse_warnings(result) == []


@pytest.mark.parametrize("changes, fresh_kw, named", [
    ({"gas_comp": {"METHANE": 80.0, "HYDROGEN": 20.0}}, 15089.0, "gaz bileşimi"),
    ({"gas_comp": {"METHANE": 70.0, "CARBONDIOXIDE": 30.0}}, 7578.0, "gaz bileşimi"),
    ({"poly_eff": 70.0}, 13221.0, "politropik verim"),
])
def test_stale_design_result_is_not_reused(base_design, changes, fresh_kw, named):
    result = station(base_design, **changes)
    # The station solves at the compressor nozzle pressure (after filters), so up to 2 % above the design tab.
    assert power(result) == pytest.approx(fresh_kw, rel=0.021)
    assert power(result) == power(station(**changes))
    assert named in reuse_warnings(result)[0]


@pytest.mark.parametrize("changes", [
    {"eos_model": "srk"}, {"calc_method": "Metot 1: Ortalama Özellikler"}, {"mech_eff": 90.0},
    {"therm_eff": 30.0}, {"p_in": 90.0, "p_out": 150.0}, {"t_in": 25.3}, {"flow": 130.0},
    {"num_stages": 2}, {"num_units": 3}, {"ambient_temp": 30.0}, {"ambient_pressure": 95.0},
    {"intercooler_t": 45.0}, {"intercooler_dp_pct": 3.0}, {"custom_kij": {"METHANE-ETHANE": 0.01}},
    {"use_consistency_iteration": True},
])
def test_every_signature_input_is_compared(base_design, changes):
    assert len(reuse_warnings(station(base_design, **changes))) == 1


def test_design_result_without_signature_is_not_trusted(base_design):
    old = {k: v for k, v in base_design.items() if k != "input_signature"}
    assert "girdi kaydı yok" in reuse_warnings(station(old))[0]


def test_web_default_project_does_not_raise_a_false_alarm():
    # The web client sends the station flow converted with ideal gas density and rounded pressure/temperature.
    web = {
        **BASE, "p_in": 49.65, "p_in_unit": "bar(g)", "t_in": 66.2, "t_in_unit": "°F",
        "flow": 1985000.0, "flow_unit": "Sm³/h", "gas_comp": NG, "num_units": 1,
        "altitude": 1000.0, "ambient_pressure": 89.875,
    }
    design = client.post("/api/v1/calculations/design", json=web).json()["results"]
    sent = {**web, "mass_flow": 441.8, "flow": 441.8, "flow_unit": "kg/s", "p_in": 50.5488,
            "p_in_unit": "bar(a)", "t_in": 19.0, "t_in_unit": "°C", "comp_op_count": 1}
    response = client.post("/api/v1/calculations/station", json={"inputs": sent, "design_results": design})
    assert response.status_code == 200
    assert reuse_warnings(response.json()) == []


def test_web_store_and_station_tab_do_not_send_stale_results():
    script = """
      const store = await import('./kasp/web/src/store/projectStore.js');
      const { projectStore: s } = store;
      const fresh = () => s.setState({ results: {a: 1}, stationData: {old: 1}, isResultsStale: false,
        lastCalculatedSignature: store.computeInputsSignature(s.getState().inputs) });
      fresh(); store.updateGasComponent('ETHANE', 9); store.balanceGasComponent('METHANE');
      const balanced = s.getState().isResultsStale;
      fresh(); store.setCustomKijOverride('METHANE-ETHANE', 0.01);
      console.log(JSON.stringify([balanced, s.getState().isResultsStale]));
      process.exit(0);
    """
    out = subprocess.run(
        ["node", "--input-type=module", "-e", "globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} }; globalThis.fetch = async () => { throw new Error('offline'); };" + script],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert out.stdout.strip().endswith("[true,true]"), out.stderr
    tab = (ROOT / "kasp/web/src/components/stationTab.js").read_text(encoding="utf-8")
    assert "design_results: proj.isResultsStale ? null : proj.results" in tab


def test_gauge_pressures_at_altitude_still_match_the_design():
    """The web tab converts gauge pressures with the site pressure, as the design does."""
    site = {"ambient_pressure": 90.0}
    gauge = {**BASE, **site, "p_in": 44.0, "p_in_unit": "bar(g)", "p_out": 74.0, "p_out_unit": "bar(g)"}
    design = execute_design_calculation(gauge)
    result = station(design, **site, p_in=44.9, p_out=74.9)
    assert not [w for w in result["warnings"] if "Tasarım sonuçları kullanılmadı" in w]
    tab = (ROOT / "kasp/web/src/components/stationTab.js").read_text(encoding="utf-8")
    calls = [line for line in tab.splitlines() if "convertPressureToBarA(" in line or "convertPressureUnit(" in line]
    assert calls and all("siteAmbientPressureKpa(" in line for line in calls)


def test_small_pressure_changes_at_low_ratio_are_not_reused():
    design = execute_design_calculation({**BASE, "p_in": 60.0, "p_out": 61.1})
    assert reuse_warnings(station(design, p_in=60.0, p_out=61.1)) == []
    for p_in, p_out in ((60.0, 61.16), (60.05, 61.05)):
        assert len(reuse_warnings(station(design, p_in=p_in, p_out=p_out))) == 1


def test_default_ambient_pressure_yields_to_altitude_in_the_web():
    """At 1500 m with the 101.325 kPa default the server uses the altitude pressure; the web must too."""
    script = """
      const s = await import('./kasp/web/src/store/projectStore.js');
      const bar = i => s.convertPressureToBarA(50, 'bar(g)', s.siteAmbientPressureKpa(i));
      console.log(JSON.stringify([bar({altitude: 1500, ambient_pressure: 101.325}), bar({altitude: 1500, ambient_pressure: 90}),
        bar({altitude: 0, ambient_pressure: 101.325}), bar({altitude: 1500})]));
      process.exit(0);
    """
    out = subprocess.run(
        ["node", "--input-type=module", "-e", "globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };" + script],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert out.returncode == 0, out.stderr
    web = json.loads(out.stdout.strip().splitlines()[-1])
    site = {"altitude": 1500.0, "ambient_pressure": 101.325}
    server = [50 + site_ambient_pressure_pa(i) / 1e5 for i in (
        site, {**site, "ambient_pressure": 90}, {**site, "altitude": 0}, {"altitude": 1500.0})]
    assert web == pytest.approx(server, abs=1e-6)
    design = execute_design_calculation({**BASE, **site, "p_in": 50.0, "p_in_unit": "bar(g)"})
    assert reuse_warnings(station(design, **site, p_in=round(web[0], 4))) == []


def test_design_eos_is_used_when_the_client_omits_it(base_design):
    inputs = {k: v for k, v in BASE.items() if k != "eos_model"}
    design = {"input_signature": base_design["input_signature"], **{k: v for k, v in base_design.items() if k != "eos_method"}}
    result = calculate_station_process_model(inputs, design)
    assert reuse_warnings(result) == []
    assert result["station_summary"]["eos_model"] == "gerg2008"


def test_reused_design_warnings_are_carried_over(base_design):
    result = station({**base_design, "warnings": ["TASARIM UYARISI"]})
    assert any("TASARIM UYARISI" in w for w in result["warnings"])
    stale = station({**base_design, "warnings": ["TASARIM UYARISI"]}, poly_eff=70.0)
    assert not any("TASARIM UYARISI" in w for w in stale["warnings"])


def test_v1_design_honours_the_consistency_setting_of_a_project():
    inputs = {**BASE, "eos_model": "pr", "use_consistency_iteration": True}
    design = client.post("/api/v1/calculations/design", json=inputs).json()["results"]
    assert design["input_signature"]["consistency"] is True
    assert reuse_warnings(calculate_station_process_model(inputs, design)) == []


def test_pdf_prints_the_station_warning(base_design):
    from kasp.utils.reporting import ReportGenerator
    from reportlab.lib.styles import getSampleStyleSheet

    result = station(base_design, poly_eff=70.0)
    story = []
    ReportGenerator(io.BytesIO(), ThermoEngine())._append_module_results_section(
        story, {"station_data": result}, getSampleStyleSheet())
    text = " ".join(getattr(item, "text", "") for item in story)
    assert "Tasarım sonuçları kullanılmadı" in text


# --- Finding 26: discharge pressure ---------------------------------------------------

def test_low_pressure_ratio_is_calculated_as_entered():
    result = station(p_in=60.0, p_out=61.1)
    assert result["station_summary"]["discharge_pressure_bar"] == pytest.approx(61.1)
    assert 0 < power(result) < 614


@pytest.mark.parametrize("p_out", [45.0, 75.0])
def test_discharge_not_above_suction_is_422(p_out):
    response = client.post("/api/v1/calculations/station", json={"inputs": {**BASE, "p_in": 75.0, "p_out": p_out}})
    assert response.status_code == 422
    assert "Çıkış basıncı" in response.json()["detail"]


# --- Finding 27: zero is a value ------------------------------------------------------

def test_zero_suction_temperature_is_zero():
    zero, near = station(t_in=0), station(t_in=0.1)
    assert zero["station_summary"]["suction_temp_c"] == 0
    assert power(zero) == pytest.approx(power(near), rel=0.002)
    assert zero["station_summary"]["compressor_outlet_temp_c"] == pytest.approx(45.4, abs=0.2)


def test_zero_actual_volume_flow_uses_zero_celsius():
    zero, near = (station(t_in=t, flow=10000.0, flow_unit="m³/h") for t in (0, 0.1))
    assert zero["station_summary"]["total_mass_flow_kgs"] == pytest.approx(
        near["station_summary"]["total_mass_flow_kgs"], rel=0.002)


@pytest.mark.parametrize("field, near", [("intercooler_t", 0.1), ("intercooler_dp_pct", 0.01)])
def test_zero_intercooler_values_are_used(field, near):
    two_stage = {"num_stages": 2, "p_out": 135.0}
    assert power(station(**two_stage, **{field: 0})) == pytest.approx(
        power(station(**two_stage, **{field: near})), rel=0.002)


def test_zero_gauge_suction_pressure_is_atmospheric():
    result = station(p_in=0, p_in_unit="bar(g)", p_out=3.0, flow=5.0)
    assert result["station_summary"]["suction_pressure_bar"] == pytest.approx(1.01, abs=0.01)


# --- Finding 32: intercooler temperature unit -----------------------------------------

@pytest.mark.parametrize("t_in, unit", [(66.2, "°F"), (292.15, "K")])
def test_intercooler_temperature_is_celsius_whatever_the_inlet_unit(t_in, unit):
    reference = execute_design_calculation(dict(TWO_STAGE))
    other = execute_design_calculation({**TWO_STAGE, "t_in": t_in, "t_in_unit": unit})
    assert other["power_shaft_total_kw"] == pytest.approx(reference["power_shaft_total_kw"], rel=1e-4)
    assert reference["power_shaft_total_kw"] == pytest.approx(16990, rel=0.001)


def test_v1_api_carries_the_intercooler_unit():
    results = [
        client.post("/api/v1/calculations/design", json={**TWO_STAGE, **change}).json()["results"]
        for change in ({}, {"intercooler_t": 104.0, "intercooler_t_unit": "°F"})
    ]
    assert results[1]["power_shaft_total_kw"] == pytest.approx(results[0]["power_shaft_total_kw"], rel=1e-6)


def test_kelvin_looking_intercooler_temperature_is_rejected():
    assert not validate_design_inputs({**TWO_STAGE, "intercooler_t": 313.15})["is_valid"]
    assert validate_design_inputs({**TWO_STAGE, "intercooler_t": 313.15, "intercooler_t_unit": "K"})["is_valid"]


@pytest.mark.parametrize("changes, text", [
    ({"intercooler_t": 313.15, "intercooler_t_unit": "C"}, "Ara soğutucu"),
    ({"intercooler_t": 40.0, "intercooler_t_unit": "foo"}, "Ara soğutucu"),
    ({"intercooler_t": -300.0}, "Ara soğutucu"),
    ({"intercooler_t": 600.0, "intercooler_t_unit": "K"}, "Ara soğutucu"),
    ({"flow_unit": "foo"}, "foo"),
])
def test_bad_intercooler_and_flow_units_are_422(changes, text):
    inputs = {**TWO_STAGE, **changes}
    for path, body in (("design", inputs), ("station", {"inputs": inputs})):
        response = client.post(f"/api/v1/calculations/{path}", json=body)
        assert response.status_code == 422, path
        assert text in response.text or "ntercooler" in response.text


@pytest.fixture
def legacy_design():
    from kasp.api import server

    app.dependency_overrides[server.require_auth] = lambda: {"username": "test"}
    base = {k: v for k, v in TWO_STAGE.items() if k not in ("eos_model", "calc_method")}
    yield lambda path="design", **changes: client.post(
        f"/api/calculate/{path}", json={**base, "eos_method": "pr", "consistency_check": False, **changes})
    app.dependency_overrides.pop(server.require_auth)


def test_legacy_api_carries_the_intercooler_unit(legacy_design):
    celsius, fahrenheit = legacy_design(), legacy_design(intercooler_t=104.0, intercooler_t_unit="°F")
    assert celsius.status_code == fahrenheit.status_code == 200
    assert fahrenheit.json()["power_shaft_total_kw"] == pytest.approx(celsius.json()["power_shaft_total_kw"], rel=1e-6)


@pytest.mark.parametrize("changes, text", [
    ({"poly_eff": 0.8}, "yüzde olarak"), ({"mech_eff": 101.0}, "yüzde olarak"), ({"intercooler_dp_pct": 60.0}, "%50"),
    ({"intercooler_t_unit": "foo"}, "Ara soğutucu"), ({"flow_unit": "foo"}, "foo"), ({"p_out": 40.0}, "basinci"),
])
def test_legacy_api_returns_the_reason_as_422(legacy_design, changes, text):
    response = legacy_design(**changes)
    assert response.status_code == 422
    assert text in response.json()["detail"]


def test_legacy_benchmark_rejects_bad_ranges(legacy_design):
    assert "yüzde olarak" in legacy_design("benchmark", poly_eff=0.8).json()["detail"]


# --- Finding 51: efficiency and intercooler loss ranges --------------------------------

@pytest.mark.parametrize("field, value", [
    ("poly_eff", 0.8), ("poly_eff", 1.0), ("poly_eff", 101), ("mech_eff", 0.98), ("therm_eff", 0.35),
    ("intercooler_dp_pct", 60.0), ("intercooler_dp_pct", -5.0),
])
def test_out_of_range_percentages_are_errors(field, value):
    report = validate_design_inputs({**BASE, field: value})
    assert [e["field"] for e in report["errors"]] == [field]
    assert "%" in report["errors"][0]["message"]
    for path, body in (("design", {**BASE, field: value}), ("station", {"inputs": {**BASE, field: value}})):
        assert client.post(f"/api/v1/calculations/{path}", json=body).status_code == 422
    # The desktop calls the engine without the validation service.
    with pytest.raises(Exception, match="%"):
        ThermoEngine().calculate_design_performance({**BASE, "eos_method": "gerg2008", field: value})


def test_efficiency_beyond_method_limit_is_reported():
    result = execute_design_calculation({**BASE, "poly_eff": 100.0})
    assert any("%99" in w for w in result["warnings"])
    assert not any("%99" in w for w in execute_design_calculation(dict(BASE))["warnings"])


def test_station_uses_a_high_efficiency_as_entered():
    assert power(station(poly_eff=98.0)) < power(station(poly_eff=95.0)) * 0.98


def test_presets_and_defaults_pass_the_range_check():
    from kasp.core.contracts import get_design_input_defaults
    from kasp.services.design_input_service import ENGINEERING_PRESETS

    for inputs in [get_design_input_defaults()] + [
        {**get_design_input_defaults(), **p["inputs"]} for p in ENGINEERING_PRESETS
    ]:
        assert validate_design_inputs(inputs)["errors"] == []


# --- Finding 54: invalid station inputs ------------------------------------------------

@pytest.mark.parametrize("changes, text", [
    ({"gas_comp": {}}, "gaz bileşeni"),
    ({"gas_comp": {"METHANE": -5}}, "negatif"),
    ({"gas_comp": {"METHANE": 105, "ETHANE": -5}}, "negatif"),
    ({"gas_comp": {"UNOBTAINIUM": 100}}, "UNOBTAINIUM"),
    ({"flow": -10}, "Debi"), ({"flow": 0}, "Debi"), ({"flow": "abc"}, "Debi"),
    ({"mass_flow": 0}, "Debi"),
    ({"eos_model": "foo"}, "foo"),
    ({"num_units": 12, "flow": 600.0}, "8"),
    ({"psv_set_pressure_bar": 70.0}, "PSV"),
    ({"psv_count": 6}, "PSV"), ({"psv_count": 0}, "PSV"), ({"psv_count": 1, "psv_duty_count": 2}, "PSV"),
    ({"p_in": "x"}, "Emiş basıncı"), ({"t_in": -300}, "Emiş sıcaklığı"),
    ({"ambient_temp": "x"}, "Ortam sıcaklığı"), ({"p_in_unit": "foo"}, "foo"),
    ({"num_stages": 2.5}, "Kademe"), ({"num_stages": 0}, "Kademe"),
])
def test_invalid_station_input_is_422(changes, text):
    response = client.post("/api/v1/calculations/station", json={"inputs": {**BASE, **changes}})
    assert response.status_code == 422
    assert text in response.json()["detail"]


@pytest.mark.parametrize("changes", [
    {"gas_comp": {"METHANE": 105, "ETHANE": -5}}, {"gas_comp": {"UNOBTAINIUM": 100}}, {"eos_model": "foo"},
])
def test_invalid_design_gas_and_eos_are_422(changes):
    assert client.post("/api/v1/calculations/design", json={**BASE, **changes}).status_code == 422


def test_absent_inputs_keep_their_default_and_are_named():
    result = calculate_station_process_model({"flow": None})
    text = " ".join(result["warnings"])
    for name in ("gaz bileşimi", "debi", "emiş basıncı", "basma basıncı", "emiş sıcaklığı",
                 "politropik verim", "mekanik verim", "ısıl verim", "kademe sayısı"):
        assert name in text
    assert not any("varsayılan" in w for w in station()["warnings"])


def test_reused_design_supplies_omitted_efficiencies(base_design):
    inputs = {k: v for k, v in BASE.items() if k not in ("poly_eff", "mech_eff", "therm_eff", "num_stages")}
    result = calculate_station_process_model(inputs, base_design)
    assert not any("varsayılan" in w or "Tasarım sonuçları kullanılmadı" in w for w in result["warnings"])


def test_empty_ambient_alias_does_not_hide_the_entered_value():
    result = station(ambient_temp=30.0, ambient_temp_c=None, altitude=1500.0, altitude_m=None,
                     ambient_pressure=90.0, ambient_pressure_kpa=None)["station_summary"]
    assert (result["ambient_temp_c"], result["altitude_m"], result["ambient_pressure_kpa"]) == (30.0, 1500.0, 90.0)


def test_validation_service_rejects_fractional_stages():
    assert [e["field"] for e in validate_design_inputs({**BASE, "num_stages": 2.5})["errors"]] == ["num_stages"]


def test_user_psv_set_pressure_keeps_user_label():
    contract = station(psv_set_pressure_bar=85.0)["equipment_sizing"]["safety_relief_and_blowdown"]["input_contract"]
    assert contract[0]["source"] == "user" and contract[0]["value"] == 85.0


def test_small_flow_is_not_raised():
    assert station(flow=0.2, num_units=1)["station_summary"]["total_mass_flow_kgs"] == pytest.approx(0.2)


# --- 2.md F5: consistency mode ---------------------------------------------------------

def test_consistency_mode_raises_when_nothing_was_calculated():
    inputs = {**BASE, "eos_method": "gerg2008", "flow_unit": "m³/h", "use_consistency_iteration": True}
    with pytest.raises(Exception):
        ThermoEngine().calculate_design_performance_with_mode(inputs)
