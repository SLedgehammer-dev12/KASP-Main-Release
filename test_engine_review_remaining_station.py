"""Regression tests for the engine review: remaining station and piping findings (55-63 and carried items)."""

import json
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kasp.api.server import app
from kasp.core.pipe_sizing import size_single_pipe
from kasp.core.station_piping_compliance import evaluate_b313_b318_stress
from kasp.integrations.api5l.vendor.wall_thickness_engine import WallThicknessEngine
from kasp.integrations.registry import calculate_module
from kasp.services.calculation_service import execute_design_calculation
from kasp.services.pipe_sizing_service import PipeSizingService
from kasp.services.station_service import calculate_station_process_model

ROOT = Path(__file__).parent
client = TestClient(app)

BASE = {
    "p_in": 45.0, "p_in_unit": "bar(a)", "p_out": 75.0, "p_out_unit": "bar(a)",
    "t_in": 25.0, "t_in_unit": "°C", "flow": 120.0, "flow_unit": "kg/s",
    "gas_comp": {"METHANE": 95.0, "ETHANE": 3.0, "NITROGEN": 2.0},
    "eos_model": "pr", "calc_method": "Metot 6: Schultz 3-Üslü Gerçek Gaz",
    "poly_eff": 80.0, "mech_eff": 98.0, "therm_eff": 35.0, "num_units": 2, "num_stages": 1,
    "ambient_temp": 15.0, "ambient_pressure": 101.325, "altitude": 0.0,
}


def station(design=None, **changes):
    return calculate_station_process_model({**BASE, **changes}, design)


def lines_of(result):
    return result["station_piping"]["lines"]


def node(result, number):
    return result["nodes"][number - 1]


@pytest.fixture(scope="module")
def design():
    return execute_design_calculation(dict(BASE))


@pytest.fixture(scope="module")
def base(design):
    return station(design)


# --- Finding 55: blowdown from a cold, shut-in section ------------------------------------------------

def test_cold_blowdown_case_follows_the_ambient_temperature():
    # The check only started at the cooler outlet (45 °C) and gave the same answer at any ambient temperature.
    cold = station(ambient_temp=-20.0)
    case = cold["station_summary"]["jt_cooling_screening"]["cold_blowdown"]
    assert case["t_in_c"] == pytest.approx(-20.0)
    assert case["p_in_bar"] == pytest.approx((75 * 50 + 45 * 40) / 90, abs=0.01)  # settle-out pressure
    assert case["mdmt_risk"] is True and case["t_out_c"] < -60.0
    warning = next(w for w in cold["warnings"] if "soğuk" in w.lower() and "MDMT" in w)
    assert "geçici rejim" in warning  # not a transient analysis
    warm = station(ambient_temp=35.0)["station_summary"]["jt_cooling_screening"]["cold_blowdown"]
    assert warm["t_in_c"] == pytest.approx(35.0) and warm["mdmt_risk"] is False


# --- Finding 56 and carried item (b): one power basis, fuel leaves the gas stream -----------------------

@pytest.mark.parametrize("pressures", [(45.0, 75.0), (60.0, 61.1), (3.0, 8.0)])
def test_station_power_is_solved_at_the_compressor_inlet_with_and_without_a_design(pressures):
    # 45 -> 75: 11,448 kW with a design result and 11,666 without; 60 -> 61.1: 401 and 503 kW.
    p = {"p_in": pressures[0], "p_out": pressures[1]}
    design = execute_design_calculation({**BASE, **p})
    reused, fresh = station(design, **p)["station_summary"], station(**p)["station_summary"]
    assert reused["total_power_kw"] == pytest.approx(fresh["total_power_kw"], rel=1e-6)
    assert reused["total_power_kw"] > design["power_shaft_total_kw"] * 1.01
    assert reused["design_basis_power_kw"] == pytest.approx(design["power_shaft_total_kw"], rel=1e-4)
    assert fresh["design_basis_power_kw"] is None
    assert reused["compressor_inlet_pressure_bar"] < pressures[0]
    assert "filtre" in reused["power_basis"]


def test_fuel_gas_is_removed_from_the_stream_upstream_of_the_cooler(base):
    # All nodes showed 120.0 kg/s although the turbines burn about 0.7 kg/s of it.
    fuel_kgs = base["equipment_sizing"]["turbo_compressors"]["fuel_gas_system"]["total_fuel_kgh"] / 3600.0
    assert 0.6 < fuel_kgs < 0.8
    assert [node(base, n)["flow_kgs"] for n in range(1, 6)] == [120.0] * 5
    assert [node(base, n)["flow_kgs"] for n in (6, 7, 8)] == [pytest.approx(120.0 - fuel_kgs, abs=0.01)] * 3
    summary = base["station_summary"]
    assert summary["export_mass_flow_kgs"] == pytest.approx(120.0 - summary["fuel_flow_kgs"], abs=0.01)
    assert base["equipment_sizing"]["ultrasonic_meter"]["mass_flow_kgs"] == node(base, 8)["flow_kgs"]


def test_separate_or_unburnable_fuel_does_not_leave_the_process_stream():
    # Guard for the new fuel takeoff (passes on the old code, which removed nothing).
    separate = station(fuel_gas_comp={"METHANE": 100.0})
    assert node(separate, 8)["flow_kgs"] == 120.0
    unburnable = station(gas_comp={"CARBONDIOXIDE": 100.0}, p_in=20.0, p_out=30.0)
    assert node(unburnable, 8)["flow_kgs"] == 120.0


def test_station_fuel_follows_the_mechanical_efficiency():
    # 3.md finding 10: the station gave 2,489 kg/h at any mechanical efficiency; the design engine 2,698 at 90 %.
    def fuel(mech_eff):
        return station(mech_eff=mech_eff)["equipment_sizing"]["turbo_compressors"]["fuel_gas_system"]["total_fuel_kgh"]

    assert fuel(90.0) == pytest.approx(fuel(98.0) * 98.0 / 90.0, rel=0.01)


# --- Finding 58 and carried item (c): user header size, one wall table --------------------------------

def test_user_header_size_is_applied_to_every_header_when_a_wall_exists():
    # 36" X52 at 115 bar needs 29.3 mm; the sizing table stopped at 25.4 mm and gave 18" discharge headers.
    result = station(p_in=60.0, p_out=100.0, pipe_material="API 5L X52", common_header_pipe_size="36")
    lines = lines_of(result)
    for key in ("suction_header", "comp_suction_header", "unit_discharge_header", "discharge_header"):
        assert lines[key]["nominal_key"] == "36", key
    assert lines["unit_discharge_header"]["wall_thickness_mm"] >= 29.27


def test_infeasible_user_size_is_rejected_with_the_reason():
    inputs = {**BASE, "p_in": 60.0, "p_out": 150.0, "pipe_material": "API 5L X52", "common_header_pipe_size": "48"}
    response = client.post("/api/v1/calculations/station", json={"inputs": inputs})
    assert response.status_code == 422
    assert '48"' in response.json()["detail"] and "mm" in response.json()["detail"]
    with pytest.raises(ValueError, match='47"'):
        station(cyclone_inlet_pipe_size="47")


def test_both_wall_tables_end_at_the_same_thickness():
    for size in ("4", "36", "40", "72", "80"):
        engine = WallThicknessEngine.calculate_wall_thickness(size, "X52", 20.0, 0.5, location_type="Station")
        thickest = max(engine["calculation_results"]["available_schedule_thicknesses"])
        od_mm = engine["input_parameters"]["diameter_mm"]
        p_bar = 20.0 * 359.0 * 0.5 * (thickest - 0.03) / od_mm
        pipe = size_single_pipe(100.0, 10.0, 15.0, p_design_bar=p_bar, material="API 5L X52",
                                preferred_nominal=size, enforce_preferred_nominal=True)
        assert pipe["nominal_key"] == size and pipe["wall_thickness_mm"] == pytest.approx(thickest, abs=0.02)


def test_automatic_header_sizes_do_not_blame_the_user():
    # Automatic mode said "İstenen 80" çap" although nobody asked for that size, and labelled the pipe 80".
    network = PipeSizingService.size_station_network(
        mass_flow_kgs=2500.0, p_in_bar=40.0, p_out_bar=130.0, t_in_c=15.0, t_discharge_c=110.0, t_cooled_c=45.0,
        comp_op_count=6, cyclone_op_count=6, filter_op_count=6, cooler_bays_count=16, pipe_material="API 5L X52",
    )
    assert not [w for w in network["warnings"] if "İstenen" in w or "Kullanıcı seçimi" in w]
    headers = [ln for ln in network["lines"].values() if ln.get("header_pair")]
    assert len({ln["nominal_key"] for ln in headers}) > 1  # the case is only useful while the sizes differ
    for line in headers:
        assert line["diameter_equalized_to"] in (None, line["nominal_size_in"])
    assert any("eşitlenemedi" in w for w in network["warnings"])


# --- Finding 59: comparison with KASP's BOTAŞ matrix ---------------------------------------------------

def test_walls_below_the_botas_matrix_are_reported_and_not_changed(base):
    suction = lines_of(base)["suction_header"]["standard_recommendation"]
    assert suction["botas_standard_thickness_mm"] == pytest.approx(10.3)
    assert suction["is_below_botas_matrix"] is True and suction["is_sufficient"] is True
    warnings = [w for w in base["warnings"] if "BOTAŞ matrisi" in w]
    assert len(warnings) == 1 and "L-102" in warnings[0] and "X70" in warnings[0]
    other = station(pipe_standard="b31.8")
    assert not [w for w in other["warnings"] if "BOTAŞ matrisi" in w]


@pytest.mark.parametrize("grade, pressure", [("GRADE B", 75.0), ("X65", 100.0)])
def test_botas_matrix_value_is_hidden_outside_its_basis(grade, pressure):
    # 48" GRADE B at 75 bar needs 37.32 mm (matrix 22.2); 48" X65 at 100 bar needs 27.09 mm (matrix 23.8).
    rec = calculate_module("api5l", {"diameter_in": "48", "material_grade": grade, "design_pressure_bar": pressure})
    assert rec["results"]["recommendation"]["botas_standard_thickness_mm"] is None
    assert any("kapsam" in w for w in rec["warnings"])


# --- Finding 60 and carried item (e): design pressure per side -----------------------------------------

def test_default_design_pressures_cover_relief_and_settle_out(base):
    # Settle-out 61.7 bar(a) gave 51.4 % SMYS on the 55 bar suction walls while the report read compliant.
    pressures = base["station_piping"]["design_pressures"]
    assert pressures["suction"]["value_bar_a"] == pytest.approx(61.67, abs=0.01)
    assert pressures["discharge"]["value_bar_a"] == pytest.approx(86.25)
    assert pressures["suction"]["source"] == pressures["discharge"]["source"] == "derived"
    lines = lines_of(base)
    for key in ("suction_header", "comp_suction_header", "cyclone_branch"):
        assert lines[key]["design_pressure_bar"] == pytest.approx(61.67, abs=0.01)
    assert lines["mainline_inlet"]["design_pressure_bar"] == pytest.approx(55.0)  # outside the isolation valve
    assert not [w for w in base["warnings"] if "sınırını aşıyor" in w]
    assert base["station_piping"]["spec_4500_compliance"]["overall_compliant"] is True


def test_discharge_walls_follow_the_psv_set_pressure():
    # PSV set 120 bar(g): the discharge walls stayed at 86.25 bar.
    lines = lines_of(station(psv_set_pressure_bar=120.0))
    for key in ("unit_discharge_header", "discharge_header", "mainline_outlet", "anti_surge_loop"):
        assert lines[key]["design_pressure_bar"] == pytest.approx(121.01, abs=0.01)
        assert lines[key]["wall_thickness_mm"] >= 121.01 * lines[key]["od_mm"] / (20 * 483 * 0.5)


def test_entered_design_pressures_are_used_and_checked():
    result = station(suction_design_pressure_bar=80.0, discharge_design_pressure_bar=100.0)
    lines = lines_of(result)
    assert lines["suction_header"]["design_pressure_bar"] == pytest.approx(81.01, abs=0.01)
    assert lines["mainline_inlet"]["design_pressure_bar"] == pytest.approx(81.01, abs=0.01)
    assert lines["discharge_header"]["design_pressure_bar"] == pytest.approx(101.01, abs=0.01)
    assert result["station_piping"]["design_pressures"]["suction"]["source"] == "user"

    low = station(suction_design_pressure_bar=50.0, discharge_design_pressure_bar=78.0)
    assert any("PSV ayar basıncı" in w and "78.0" in w for w in low["warnings"])
    assert any("settle-out" in w and "50.0" in w for w in low["warnings"])
    assert low["station_piping"]["spec_4500_compliance"]["overall_compliant"] is False

    for field, value in (("suction_design_pressure_bar", 40), ("discharge_design_pressure_bar", 70),
                         ("discharge_design_pressure_bar", "abc")):
        response = client.post("/api/v1/calculations/station", json={"inputs": {**BASE, field: value}})
        assert response.status_code == 422, field
        assert "tasarım basıncı" in response.json()["detail"]


def test_a_design_pressure_below_operation_is_an_error():
    with pytest.raises(ValueError, match="tasarım basıncı"):
        size_single_pipe(100.0, 75.0, 30.0, p_design_bar=60.0)


# --- Finding 61: long lines ---------------------------------------------------------------------------

LONG_LINE = {
    "flow_kgs": 300, "pressure_bar": 75, "temp_c": 30, "preferred_nominal": "36", "max_velocity_ms": 20,
    "composition": {"METHANE": 95, "ETHANE": 3, "NITROGEN": 2}, "eos": "pr",
}


@pytest.mark.parametrize("length_m, dp_bar", [(100, 0.0256), (50_000, 14.32), (100_000, 33.96)])
def test_long_line_pressure_drop_follows_the_falling_density(length_m, dp_bar):
    # Constant inlet density gave 12.83 and 25.65 bar.
    detail = calculate_module("pipe_hydraulics", {**LONG_LINE, "length_m": length_m})["results"]["detail"]
    assert detail["id_mm"] == pytest.approx(875.9, abs=6.0)
    # The reference pipe has ID 875.9 mm; the loss follows ID^-5.
    assert detail["pressure_drop_bar_total"] == pytest.approx(dp_bar * (875.9 / detail["id_mm"]) ** 5, rel=0.06)
    assert detail["outlet_pressure_bar"] == pytest.approx(75 - detail["pressure_drop_bar_total"], abs=0.01)


def test_line_that_runs_out_of_pressure_is_an_error():
    response = client.post(
        "/api/v1/modules/pipe_hydraulics/calculate", json={"payload": {**LONG_LINE, "length_m": 400_000}})
    assert response.status_code == 422
    assert "yetmiyor" in response.json()["detail"]


# --- Finding 62: acoustic induced vibration -----------------------------------------------------------

def test_aiv_uses_the_calculated_valve_flows(base):
    report = base["station_piping"]["spec_4500_compliance"]["aiv_screening"]
    cases = {case["tag"]: case for case in report["cases"]}
    esd = base["equipment_sizing"]["esd_sizing"]["discharge"]
    assert cases["BDV-HP"]["mass_flow_kgs"] == pytest.approx(esd["flow_per_valve_kgs"], abs=0.01)  # was 24 kg/s
    assert cases["BDV-HP"]["pwl_db"] == pytest.approx(161.6, abs=0.2)  # 168.3 dB with 24 kg/s
    assert cases["ASV-RECYCLE"]["mass_flow_kgs"] == pytest.approx(0.68 * 60.0, abs=0.01)
    assert not [w for w in base["warnings"] if "AIV" in w]


def test_high_aiv_level_reaches_the_warnings_and_the_result():
    result = station(esd_hp_volume_m3=500.0)  # ten times the volume, +20 dB
    assert any("AIV" in w and "BDV-HP" in w for w in result["warnings"])
    assert result["station_piping"]["spec_4500_compliance"]["aiv_screening"]["compliant"] is False
    assert result["station_piping"]["spec_4500_compliance"]["overall_compliant"] is False


# --- Finding 63: shared wall table --------------------------------------------------------------------

def test_wall_result_does_not_depend_on_earlier_requests():
    def x52():
        return WallThicknessEngine.calculate_wall_thickness(
            "48", "X52", 98.0, 0.5, standard_code="ASME B31.8", location_type="Station")["calculation_results"]

    before = x52()
    WallThicknessEngine.calculate_wall_thickness("48", "GRADE B", 75.0, 0.5, location_type="Station")
    assert x52() == before
    assert before["selected_nominal_thickness_asme_b36_10_mm"] == pytest.approx(33.5)


# --- Carried item (i): control valve without a pressure drop -------------------------------------------

def test_control_valve_without_pressure_drop_is_not_sized_with_an_invented_outlet(monkeypatch):
    import kasp.services.station_service as svc

    real = svc._estimate_cooler_bundle_and_specs
    monkeypatch.setattr(svc, "_estimate_cooler_bundle_and_specs",
                        lambda **kw: {**real(**kw), "dp_cooler_bar": 0.0})
    result = station()
    assert result["equipment_sizing"]["air_coolers"]["cooler_bypass_valve_sizing"] is None
    assert any(w.startswith("TCV") and "boyutlandırılmadı" in w for w in result["warnings"])


# --- 3.md finding 9: trap and P&ID valve sizes ---------------------------------------------------------

def test_trap_and_pid_sizes_follow_the_sized_lines_and_valves(base):
    lines, sizing = lines_of(base), base["equipment_sizing"]
    for trap, line in (("receiver", "mainline_inlet"), ("launcher", "mainline_outlet")):
        assert sizing["pigging"][trap].startswith(lines[line]["nominal_size_in"])  # was 48" on a 20" line
    valves = {v["tag"]: v["size_in"] for v in base["pid_topology"]["valves"]}
    psv = sizing["safety_relief_and_blowdown"]["psv_sizing"]
    assert valves["PSV-101A/B"] == f"{psv['inlet_flange_in']}x{psv['outlet_flange_in']}"
    assert valves["BDV-HP"] == f"{sizing['esd_sizing']['discharge']['calculated_size_in']:g}\""


# --- Small items of 5.md findings 10 and 12 ------------------------------------------------------------

def test_branch_momentum_uses_the_line_density(base):
    branch = lines_of(base)["comp_discharge_branch"]
    check = next(c for c in base["station_piping"]["spec_4500_compliance"]["acoustic_pulsation"]["lines"]
                 if c["tag"] == branch["tag"])
    # 35 kg/m3 was always used because the wrong key was read.
    assert check["momentum_flux_pa"] == pytest.approx(
        branch["gas_density_kgm3"] * branch["actual_velocity_ms"] ** 2, rel=0.01)


def test_hot_line_stress_check_applies_the_temperature_factor():
    segment = {"p_design_bar": 86.25, "od_mm": 508.0, "wall_thickness_mm": 9.52, "t_design_c": 200.0}
    cold = evaluate_b313_b318_stress([segment], "API 5L X70", 0.5)
    hot = evaluate_b313_b318_stress([{**segment, "temperature_factor_T": 0.9}], "API 5L X70", 0.5)
    assert cold["b318_compliant"] is True and hot["b318_compliant"] is False
    assert "ön kontrol" in cold["thermal_basis"]


@pytest.mark.parametrize("module, payload, text", [
    ("api5l", {"diameter_in": "20", "design_pressure_bar": "100,0"}, "100,0"),
    ("pipe_hydraulics", {"flow_kgs": 100, "pressure_bar": "75,5"}, "75,5"),
    ("pipe_hydraulics", {"flow_kgs": 100, "length_m": "1 km"}, "1 km"),
])
def test_unreadable_module_input_is_rejected(module, payload, text):
    response = client.post(f"/api/v1/modules/{module}/calculate", json={"payload": payload})
    assert response.status_code == 422
    assert text in response.json()["detail"]


def test_text_false_switches_the_mill_tolerance_off():
    def required(flag):
        rec = calculate_module("api5l", {"diameter_in": "20", "standard_code": "B31.3", "apply_negative_tolerance": flag})
        return rec["results"]["recommendation"]["tolerance_percent"]

    assert required("false") == required(False) == 0.0
    assert required(True) == 12.5


# --- Web: (a) site pressure, (d) spec break, (m) ISO 2314 ----------------------------------------------

def run_node(script):
    out = subprocess.run(
        ["node", "--input-type=module", "-e",
         "globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };" + script],
        cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_web_gauge_conversions_use_the_site_pressure():
    # At 1500 m with the 101.325 kPa default the server uses the altitude pressure; ratio 75/45 bar(g).
    ratio = run_node("""
      const s = await import('./kasp/web/src/store/projectStore.js');
      s.projectStore.setState({ inputs: { ...s.projectStore.getState().inputs, altitude: 1500, ambient_pressure: 101.325,
        p_in: 2, p_in_unit: 'bar(g)', p_out: 8, p_out_unit: 'bar(g)' } });
      s.recalculateLiveMetrics();
      console.log(JSON.stringify(s.projectStore.getState().liveMetrics.pr));
      process.exit(0);
    """)
    assert ratio == pytest.approx((8 + 0.8456) / (2 + 0.8456), rel=0.002)
    sidebar = (ROOT / "kasp/web/src/components/designSidebar.js").read_text(encoding="utf-8")
    calls = [line for line in sidebar.splitlines() if "convertPressureUnit(" in line]
    assert calls and all("siteAmbientPressureKpa(" in line for line in calls)


def test_pid_draws_a_spec_break_only_where_the_classes_differ():
    script = r"""
      import { readFileSync } from 'fs';
      const { renderStationSvg } = await import('./kasp/web/src/components/pid/renderer.js');
      const data = JSON.parse(readFileSync(0, 'utf8'));
      console.log(JSON.stringify(data.map(d => (renderStationSvg(d).match(/<g class="pid-spec-break">[\s\S]*?<\/g>/g) || []))));
      process.exit(0);
    """
    results = [station(), station(p_in=60.0, p_out=100.0)]
    out = subprocess.run(["node", "--input-type=module", "-e", script], input=json.dumps(results, default=str),
                         cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    same, different = json.loads(out.stdout.strip().splitlines()[-1])
    assert same == []
    assert different and all("CL600" in mark and "CL900" in mark for mark in different)


def test_derate_factors_do_not_claim_iso_2314():
    # The factors are generic KASP curves, not an ISO 2314 calculation.
    for name in ("kasp/web/src/components/resultsView.js", "kasp/web/src/components/chartsView.js",
                 "kasp/services/chart_data_builder.py", "kasp/services/module_report_service.py"):
        assert "ISO 2314" not in (ROOT / name).read_text(encoding="utf-8"), name
    assert "ISO 2314 /" not in (ROOT / "kasp/ui/tab_builders.py").read_text(encoding="utf-8")
