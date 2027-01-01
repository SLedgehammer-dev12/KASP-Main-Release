"""Regression tests for the engine review: remaining station and piping findings (55-63 and carried items)."""

import json
import re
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

def test_botas_table_does_not_bind_a_grade_it_does_not_list(base):
    # The table has no X70 row; its note lets such pipe be calculated.
    for line in lines_of(base).values():
        rec = line["standard_recommendation"]
        assert rec["is_below_botas_matrix"] is None and rec["botas_standard_thickness_mm"] is None
        assert rec["is_sufficient"] is True
    assert not [w for w in base["warnings"] if "BOTAŞ matrisi" in w]
    rec = calculate_module("api5l", {"diameter_in": "24", "material_grade": "X70", "design_pressure_bar": 75.0})
    assert "hesapla" in rec["results"]["recommendation"]["botas_standard_label"]
    assert not [w for w in rec["warnings"] if "matris" in w]


@pytest.mark.parametrize("grade", ["API 5L X65", "X60"])
def test_wall_below_the_botas_table_is_still_reported_up_to_the_listed_grade(grade):
    # The table lists X65 at 24": a weaker steel cannot justify a thinner wall than that
    rec = calculate_module("api5l", {"diameter_in": "24", "material_grade": grade, "design_pressure_bar": 50.0})
    assert rec["results"]["recommendation"]["is_below_botas_matrix"] is True
    assert any("BOTAŞ matrisi" in w for w in rec["warnings"])


def test_botas_table_rounding_is_not_a_thinner_wall():
    # 15.88 mm is the schedule wall that the table writes as 15.9
    rec = calculate_module("api5l", {"diameter_in": "34", "material_grade": "X65", "design_pressure_bar": 75.0})
    assert rec["results"]["recommendation"]["selected_nominal_thickness_mm"] == pytest.approx(15.88)
    assert rec["results"]["recommendation"]["is_below_botas_matrix"] is False


@pytest.mark.parametrize("grade, label", [("X70", "hesapla"), ("GRADE B", "")])
def test_no_botas_label_where_the_table_has_no_value(grade, label):
    rec = calculate_module("api5l", {
        "diameter_in": "2", "material_grade": grade, "design_pressure_bar": 50.0,
        "location_type": "Line", "design_factor_f": 0.72, "standard_code": "BOTAŞ",
    })["results"]["recommendation"]
    assert rec["botas_standard_thickness_mm"] is None
    assert "Şartnamesi" not in rec["botas_standard_label"] and label in rec["botas_standard_label"]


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
    # 60 kg/s keeps the recycle valve below the AIV limit, so only the walls decide here.
    assert station(flow=60.0)["station_piping"]["spec_4500_compliance"]["overall_compliant"] is True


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
    low_flow = station(flow=60.0, suction_design_pressure_bar=54.0)["station_piping"]["spec_4500_compliance"]
    assert low_flow["overall_compliant"] is False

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


@pytest.mark.parametrize("length_m, dp_bar", [(100, 0.0264), (50_000, 14.83), (100_000, 35.60)])
def test_long_line_pressure_drop_follows_the_falling_density(length_m, dp_bar):
    # References from a 4000-step integration (PR). Constant inlet density gave 12.83 and 25.65 bar.
    detail = calculate_module("pipe_hydraulics", {**LONG_LINE, "length_m": length_m})["results"]["detail"]
    assert detail["id_mm"] == pytest.approx(875.9, abs=0.1)
    assert detail["pressure_drop_bar_total"] == pytest.approx(dp_bar, rel=0.01)
    assert detail["outlet_pressure_bar"] == pytest.approx(75 - detail["pressure_drop_bar_total"], abs=0.01)


def test_line_near_choking_is_judged_at_its_outlet():
    # Inlet density per segment kept 130 km "Optimum" without a warning.
    result = calculate_module("pipe_hydraulics", {**LONG_LINE, "length_m": 130_000})
    detail = result["results"]["detail"]
    assert detail["actual_velocity_ms"] == pytest.approx(8.65, abs=0.05)
    assert detail["outlet_velocity_ms"] > 40 and detail["erosion_ratio_pct"] > 100
    assert "Erozyon" in detail["velocity_status"] and detail["meets_min_velocity_diameter"] is False
    assert any("hat sonunda" in w for w in result["warnings"])


@pytest.mark.parametrize("length_m", [136_000, 140_000, 145_000])
def test_length_without_a_physical_solution_is_an_error(length_m):
    with pytest.raises(ValueError, match="yetmiyor"):
        calculate_module("pipe_hydraulics", {**LONG_LINE, "length_m": length_m})


@pytest.mark.parametrize("pressure_bar", [0.9, 1.0, 1.01325, 1.02])
def test_low_pressure_line_with_a_trivial_loss_is_calculated(pressure_bar):
    detail = calculate_module("pipe_hydraulics", {
        "flow_kgs": 0.1, "pressure_bar": pressure_bar, "temp_c": 20, "length_m": 10})["results"]["detail"]
    assert 0.0 < pressure_bar - detail["outlet_pressure_bar"] < 0.05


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
    assert [w for w in base["warnings"] if "AIV" in w and "BDV-HP" in w] == []


@pytest.mark.parametrize("changes", [{}, {"p_out": 68.0}])
def test_full_flow_recycle_valve_is_part_of_the_aiv_screening(changes):
    result = station(t_in=15.0, **changes)
    spec = result["station_piping"]["spec_4500_compliance"]
    aiv = spec["aiv_screening"]
    recycle = next(case for case in aiv["cases"] if case["tag"] == "PCV-101")
    assert recycle["mass_flow_kgs"] == 120.0
    if not changes:
        assert recycle["pwl_db"] == pytest.approx(169.2, abs=0.3)
    # One limit for the card, the warning, the AIV result and the overall badge (165-170 dB used to pass).
    assert aiv["limit_db"] == 165.0 and 165.0 <= aiv["max_pwl_db"] < 170.0
    assert aiv["compliant"] is False and spec["overall_compliant"] is False
    warning = next(w for w in result["warnings"] if "PCV-101" in w and "AIV" in w)
    assert "Tam debi" in warning and "ön kontrol" in warning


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
    from kasp.integrations.air_cooler.adapter import AirCoolerAdapter

    real = AirCoolerAdapter.calculate

    def without_pressure_drop(self, *args):
        rating = real(self, *args)
        return {**rating, "results": {**rating["results"], "gas_pressure_drop_bar": 0.0}}

    monkeypatch.setattr(AirCoolerAdapter, "calculate", without_pressure_drop)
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
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30)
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
                         cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30)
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


# --- Fix round 1 ---------------------------------------------------------------------------------------

def test_rejected_size_quotes_the_wall_of_the_selected_standard():
    # The text quoted 27.82 mm (plain B31.8) as needed and 31.75 mm as available, and still refused.
    with pytest.raises(ValueError) as error:
        PipeSizingService.size_station_network(
            comp_op_count=2, cyclone_op_count=2, filter_op_count=2, cooler_bays_count=4,
            mass_flow_kgs=120, p_in_bar=45, p_out_bar=91, t_in_c=15, t_discharge_c=82, t_cooled_c=45,
            pipe_material="API 5L X52", pipe_standard="ASME B31.3", common_header_nominal="48")
    text = str(error.value)
    needed, thickest = (float(v) for v in re.findall(r"([\d.]+) mm", text))
    assert needed > thickest
    assert "L-109A" in text and "ASME B31.3" in text and '48"' in text


def test_discharge_pressure_is_not_raised_to_five_percent_over_suction():
    lines = station(p_in=60.0, p_out=61.1)["station_piping"]["lines"]
    assert lines["comp_discharge_branch"]["pressure_bar"] == pytest.approx(61.1)


def test_layer_diagram_style_stays_inside_the_diagram():
    from kasp.ui.diagram_svg import generate_3layer_diagram_svg

    style = generate_3layer_diagram_svg({}).split("<style>")[1].split("</style>")[0]
    assert all(rule.strip().startswith(".kasp-architecture ") for rule in style.strip().splitlines())


STATION_STORE = """
  globalThis.fetch = async () => { throw new Error('offline'); };
  const s = await import('./kasp/web/src/store/projectStore.js');
  const st = await import('./kasp/web/src/store/stationInputs.js');
  const state = () => s.projectStore.getState();
"""


def test_station_inputs_are_saved_and_restored_with_the_project():
    out = run_node(STATION_STORE + """
      s.hydrateProjectSnapshot({ inputs: { ...state().inputs }, results: { a: 1 } });
      const tab = st.restoreStationInputs(state().inputs);
      st.saveStationInputs(tab);
      const cleanAfterOpen = state().hasUnsavedChanges;
      Object.assign(tab, { discharge_design_pressure_bar: 120, psv_set_pressure_bar: 115, p_out: 80, pipe_material: 'API 5L X60' });
      st.saveStationInputs(tab);
      const dirty = state().hasUnsavedChanges, stale = state().isResultsStale;
      const signature = s.computeInputsSignature(state().inputs) === state().lastCalculatedSignature;
      const savedA = JSON.parse(JSON.stringify({ inputs: state().inputs, results: state().results }));
      const epoch = state().projectEpoch;

      const { station_inputs, ...plain } = savedA.inputs;
      s.hydrateProjectSnapshot({ inputs: { ...plain, p_out: 90 }, results: null });       // project B, saved before this key
      const b = st.restoreStationInputs(state().inputs);

      s.hydrateProjectSnapshot(savedA);
      const a = st.restoreStationInputs(state().inputs);
      st.saveStationInputs(a);
      const reopened = [state().hasUnsavedChanges, state().isResultsStale];

      s.hydrateProjectSnapshot({ ...savedA, inputs: { ...savedA.inputs, p_out: 95 } });   // p_out edited in the desktop app
      const edited = st.restoreStationInputs(state().inputs);
      s.resetDesignInputs();
      const fresh = st.restoreStationInputs(state().inputs);
      console.log(JSON.stringify({ cleanAfterOpen, dirty, stale, signature, a, b, edited, fresh, reopened,
                                   epochs: state().projectEpoch - epoch, same: JSON.stringify(a) === JSON.stringify(tab) }));
      process.exit(0);
    """)
    assert out["cleanAfterOpen"] is False and out["dirty"] is True
    assert out["stale"] is False and out["signature"] is True
    assert out["same"] and out["a"]["discharge_design_pressure_bar"] == 120 and out["a"]["p_out"] == 80
    assert out["reopened"] == [False, False]
    assert out["b"]["discharge_design_pressure_bar"] == "" and out["b"]["pipe_material"] == "API 5L X70"
    assert out["b"]["p_out"] == 90
    assert out["edited"]["p_out"] == 95 and out["edited"]["psv_set_pressure_bar"] == 115
    assert out["fresh"]["psv_set_pressure_bar"] == ""
    assert out["epochs"] == 4


def test_restored_station_inputs_reject_markup_and_wrong_types():
    out = run_node(STATION_STORE + """
      console.log(JSON.stringify(st.restoreStationInputs({ ...state().inputs, station_inputs: {
        psv_set_pressure_bar: '"><img src=x onerror=alert(1)>', psv_count: 'two', common_header_pipe_size: '24', extra: 1 } })));
      process.exit(0);
    """)
    assert out["psv_set_pressure_bar"] == "" and out["psv_count"] == 2
    assert out["common_header_pipe_size"] == "24" and "extra" not in out


TAB = STATION_STORE + """
  const { renderStationTab } = await import('./kasp/web/src/components/stationTab.js');
  const container = { innerHTML: '', classList: { toggle() {} }, setAttribute() {}, addEventListener() {},
                      querySelector: () => null, querySelectorAll: () => [] };
  const wait = (ms) => new Promise((done) => setTimeout(done, ms));
  const reply = (data) => new Response(JSON.stringify(data), { status: 200, headers: { 'content-type': 'application/json' } });
"""


def test_station_tab_follows_project_switches():
    # A request for project A that ended after B was opened stored the station of A in B.
    out = run_node(TAB + """
      const sent = [], answers = [];
      globalThis.fetch = (url, options) => new Promise((answer) => {
        if (!String(url).endsWith('/calculations/station')) return;
        sent.push(JSON.parse(options.body).inputs);
        answers.push(answer);
      });
      const { station_inputs, ...plain } = state().inputs;
      s.hydrateProjectSnapshot({ inputs: { ...plain, p_out: 80 }, results: null });
      renderStationTab(container);
      await wait(20);
      s.hydrateProjectSnapshot({ inputs: { ...plain, p_out: 90, station_inputs: { discharge_design_pressure_bar: 130 } }, results: null });
      answers[0](reply({ from: 'A' }));
      await wait(20);
      const afterA = state().stationData ?? null;
      await wait(500);
      console.log(JSON.stringify({ sent: sent.map((i) => [i.p_out, 'station_inputs' in i, i.discharge_design_pressure_bar ?? null]), afterA }));
      process.exit(0);
    """)
    assert out["afterA"] is None
    assert [rest for _, *rest in out["sent"]] == [[False, None], [False, 130]]  # the entries of B, not of A
    assert out["sent"][1][0] - out["sent"][0][0] == pytest.approx(10.0)  # the second request belongs to B


def test_preset_drops_the_station_entries_of_the_open_tab():
    # The mounted tab keeps its own copy and wrote the previous case's entries back after a preset.
    out = run_node(TAB + """
      const sent = [];
      globalThis.fetch = async (url, options) => {
        if (!String(url).endsWith('/calculations/station')) throw new Error('offline');
        sent.push(JSON.parse(options.body).inputs);
        throw new Error('no server'); // the request ends, so the next one can start
      };
      const { station_inputs, ...plain } = state().inputs;
      s.hydrateProjectSnapshot({ inputs: { ...plain, station_inputs: { psv_set_pressure_bar: 115, discharge_design_pressure_bar: 130 } }, results: null });
      s.projectStore.setState({ presets: [{ id: 'x', title: 'x', inputs: { p_out: 65 } }] });
      renderStationTab(container);
      await wait(20);
      s.applyPreset('x');
      await wait(700);
      const entries = (i) => [i.psv_set_pressure_bar || null, i.discharge_design_pressure_bar || null];
      console.log(JSON.stringify({ sent: sent.map(entries), stored: entries(state().inputs.station_inputs ?? {}) }));
      process.exit(0);
    """)
    assert out["sent"][0] == [115, 130] and len(out["sent"]) > 1
    assert out["sent"][-1] == [None, None] and out["stored"] == [None, None]


# --- Fix round 2: a choked line has no pressure loss to show ------------------------------------------

CHOKED = "bu debiyi taşıyamaz (boğulma)"


@pytest.fixture(scope="module")
def choked_station():
    return station(common_header_pipe_size="4")


@pytest.mark.parametrize("p_in, p_out, size, discharge_choked", [
    (45.0, 75.0, "4", True), (10.0, 25.0, "4", True), (10.0, 25.0, "6", True), (10.0, 25.0, "8", True), (10.0, 25.0, "10", False),
])
def test_choked_line_reports_no_pressure_loss(p_in, p_out, size, discharge_choked):
    # The loss up to the choking point was shown as the loss of the line: 0.000 bar and 0 % utilisation.
    result = station(p_in=p_in, p_out=p_out, common_header_pipe_size=size)
    report = result["station_piping"]["spec_4500_compliance"]
    suction, discharge = report["suction_piping"], report["discharge_piping"]
    assert suction["choked"] is True and discharge["choked"] is discharge_choked
    for side, total in ((suction, "dp_total_with_scrubber_bar"), (discharge, "dp_total_with_cooler_bar")):
        assert side["compliant"] is False
        assert [side[key] is None for key in ("dp_piping_bar", "utilization_pct", total)] == [side["choked"]] * 3
    assert suction["velocity_out_ms"] is None and suction["empirical_dp_bar"] is None
    assert report["overall_compliant"] is False
    assert "L-102" in report["choked_lines"] and bool(report["choked_lines"][1:]) is discharge_choked
    warning = next(w for w in result["warnings"] if "Emiş hattı" in w and "§5.1" in w)
    assert CHOKED in warning and "L-102" in warning and "bar >" not in warning
    assert any(CHOKED in w for w in result["warnings"] if "Basma hattı" in w) is discharge_choked
    json.dumps(result, allow_nan=False)


def test_choked_line_is_named_in_the_station_texts(choked_station):
    check = choked_station["parameter_sources"]["coupling_checks"]["spec_4500_piping_compliance"]
    assert check["suction_dp_bar"] is None and check["verified"] is False
    assert "None" not in check["summary_tr"] and check["summary_tr"].count(CHOKED) == 2
    values = {
        p["param"]: p for group in choked_station["parameter_sources"]["equipment"] for p in group["parameters"]
    }
    for key in ("suction_dp_piping_bar", "discharge_dp_piping_bar"):
        assert CHOKED in values[key]["value"] and values[key]["unit"] == ""


def test_choked_line_is_named_in_pdf_and_excel(choked_station, base, tmp_path):
    from openpyxl import load_workbook
    from pypdf import PdfReader

    from kasp.core.thermo import ThermoEngine
    from kasp.services.module_report_service import build_module_workbook
    from kasp.utils.reporting import ReportGenerator

    def texts(data):
        path = tmp_path / "station.pdf"
        results = {**execute_design_calculation(dict(BASE)), "station_data": data}
        ReportGenerator(str(path), ThermoEngine()).generate_design_report(dict(BASE), results, [])
        pdf = " ".join(" ".join(page.extract_text() for page in PdfReader(str(path)).pages).split())
        sheet = load_workbook(build_module_workbook({}, {}, {}, data))["Istasyon"]
        return pdf, " ".join(str(cell) for row in sheet.iter_rows(values_only=True) for cell in row if cell is not None)

    pdf, sheet = texts(choked_station)
    assert "L-102" in sheet and CHOKED in sheet
    assert pdf.count(CHOKED) >= 3  # summary row and the two warnings
    pdf, sheet = texts(base)
    assert "boğulma)" not in pdf and "boğulma)" not in sheet


@pytest.mark.parametrize("lang, text", [("tr", CHOKED), ("en", "cannot carry this flow (choked)")])
def test_choked_line_is_named_on_the_station_card_and_3d_panel(choked_station, base, tmp_path, lang, text):
    for name, data in (("choked", choked_station), ("base", base)):
        (tmp_path / name).write_text(json.dumps(data), encoding="utf-8")
    out = run_node(TAB + f"""
      const fs = await import('fs');
      const ui = await import('./kasp/web/src/store/uiStore.js');
      ui.uiStore.setState({{ lang: '{lang}' }});
      const v = await import('./kasp/web/src/components/station3dView.js');
      const out = {{}};
      for (const name of ['choked', 'base']) {{
        const data = JSON.parse(fs.readFileSync('{tmp_path.as_posix()}/' + name));
        globalThis.fetch = async () => reply(data);
        renderStationTab(container);
        await wait(100);
        const from = container.innerHTML.indexOf('spec-4500-compliance-panel');
        out[name] = [container.innerHTML.slice(from, from + 4500)];
        globalThis.window = {{ THREE: {{}} }};
        const scene = {{ innerHTML: '' }};
        try {{ v.createStation3dView(scene, data, () => {{}}); }} catch {{ /* no WebGL: the panel text is written first */ }}
        delete globalThis.window;
        out[name].push(scene.innerHTML);
      }}
      console.log(JSON.stringify(out));
      process.exit(0);
    """)
    card, scene = out["choked"]
    assert card.count(text) == 2 and "0.000 bar" not in card and "Weymouth:" not in card
    assert text in scene and "L-102" in scene
    card, scene = out["base"]
    assert text not in card and "Weymouth:" in card and len(scene) > 1000 and text not in scene


def test_refused_size_names_the_rule_that_failed():
    # 48" Gr. B at 55 bar(a): B31.3 accepts the thickest wall, the B31.8 hoop rule does not (net 27.78 of 27.82 mm).
    with pytest.raises(ValueError) as error:
        station(pipe_material="API 5L Gr. B", pipe_standard="B31.3", common_header_pipe_size="48",
                discharge_design_pressure_bar=80.0, psv_set_pressure_bar=79.0)
    assert "ASME B31.8 çember gerilmesi" in str(error.value) and "B31.3" not in str(error.value)

    with pytest.raises(ValueError) as error:  # here the selected standard is the stricter one
        size_single_pipe(flow_kgs=120.0, p_bar=45.0, t_c=25.0, p_design_bar=200.0, preferred_nominal="48",
                         enforce_preferred_nominal=True, wall_standard="ASME B31.3",
                         wall_ok=lambda _p, size, wall_mm, t_mm: size != "48" or (wall_mm >= 100.0 and 0.875 * wall_mm >= t_mm))
    assert "ASME B31.3 en az 100." in str(error.value) and "B31.8" not in str(error.value)


STATION_INPUTS = {"discharge_design_pressure_bar": 120, "psv_set_pressure_bar": 115, "design_signature": "x"}


def test_station_inputs_survive_api_export_import_and_desktop_save(tmp_path, monkeypatch):
    from kasp.api.v1.projects import _hydrate_project_record
    from kasp.ui.document_workflows import DocumentWorkflowController
    from kasp.utils.project_manager import ProjectManager

    record = _hydrate_project_record({"inputs_json": json.dumps({"p_in": 45, "station_inputs": STATION_INPUTS})})
    assert record["inputs"]["station_inputs"] == STATION_INPUTS

    from kasp.api.auth import require_active_user

    monkeypatch.setitem(app.dependency_overrides, require_active_user, lambda: {"id": 1, "role": "admin"})
    exported = client.post("/api/v1/projects/export-kasp", json={"inputs": {"p_in": 45, "station_inputs": STATION_INPUTS}})
    imported = client.post("/api/v1/projects/import-kasp", files={"file": ("a.kasp", exported.content)})
    assert imported.json()["inputs"]["station_inputs"] == STATION_INPUTS

    manager = ProjectManager()
    web_file, desktop_file = tmp_path / "web.kasp", tmp_path / "desktop.kasp"
    assert manager.save_project(web_file, {"p_in": 45, "station_inputs": STATION_INPUTS})[0]

    class Window:
        last_design_results_raw = {}
        def _populate_ui_from_inputs(self, inputs): pass
        def _get_design_inputs(self): return {"p_in": 50}  # the desktop form has no station fields

    class Files:
        getOpenFileName = staticmethod(lambda *args: (str(web_file), ""))
        getSaveFileName = staticmethod(lambda *args: (str(desktop_file), ""))

    class Box:
        Yes = No = 1
        question = information = critical = staticmethod(lambda *args: 1)

    controller = DocumentWorkflowController(Window(), engine=None, project_manager=manager, reportlab_loaded=False)
    monkeypatch.setattr(controller, "_authorize", lambda *args: True)
    monkeypatch.setattr(controller, "_qt_widgets", lambda: (Files, Box))
    controller.load_project()
    controller.save_project()
    saved = json.loads(desktop_file.read_text(encoding="utf-8"))["inputs"]
    assert saved["station_inputs"] == STATION_INPUTS and saved["p_in"] == 50
    controller.new_project()
    controller.save_project()
    assert "station_inputs" not in json.loads(desktop_file.read_text(encoding="utf-8"))["inputs"]


# Final wave 2: a suction below 1 bar(a) was raised to 1 bar(a) without a word
LOW_SUCTION = {
    "p_in": 0.65, "p_in_unit": "bar(a)", "p_out": 5.0, "p_out_unit": "bar(a)", "t_in": 20.0, "t_in_unit": "°C",
    "flow": 5.0, "flow_unit": "kg/s", "poly_eff": 80.0, "mech_eff": 98.0, "therm_eff": 35.0,
    "num_units": 1, "num_stages": 1, "eos_model": "pr", "gas_comp": {"METHANE": 100.0},
    "calc_method": "Metot 6: Schultz 3-Üslü Gerçek Gaz",
}


def test_sub_atmospheric_suction_is_calculated_at_its_own_pressure():
    station = calculate_station_process_model(LOW_SUCTION)
    p_inlet = next(n["pressure_bar"] for n in station["nodes"] if n["id"] == "N04_FILTER_OUTLET")
    assert 0.0 < p_inlet < 0.65
    design = execute_design_calculation({**LOW_SUCTION, "p_in": p_inlet, "eos_method": "pr", "method": LOW_SUCTION["calc_method"]})
    assert station["station_summary"]["total_power_kw"] == pytest.approx(design["power_shaft_total_kw"], rel=2e-3)

    # 257 °C is above 200, which the station took for kelvin and turned into the inlet temperature
    assert node(station, 5)["temp_c"] == pytest.approx(design["t_out"], abs=0.1)
    assert design["t_out"] > 200.0

    lines = station["station_piping"]["lines"]
    assert lines["suction_header"]["pressure_bar"] == 0.65
    assert lines["comp_suction_header"]["pressure_bar"] == pytest.approx(p_inlet, abs=0.02)
    # 0.65 bar(a), 293 K: 0.428 kg/m3
    assert lines["suction_header"]["gas_density_kgm3"] == pytest.approx(0.428, abs=0.01)
    # 0.128 K/bar over 4.5 bar
    assert station["station_summary"]["jt_cooling_screening"]["asv_recycle"]["jt_delta_t_c"] == pytest.approx(-0.58, abs=0.03)
    # There is nothing to vent to the atmosphere from a section below it
    assert any("ESD-LP-SUCTION" in w and "atmosfer" in w for w in station["warnings"])


def test_a_suction_that_the_filters_use_up_is_an_error():
    case = {**LOW_SUCTION, "p_in": 0.5, "flow": 200.0, "cyclone_op_count": 1, "filter_op_count": 1}
    with pytest.raises(ValueError, match="basınç kalmıyor"):
        calculate_station_process_model(case)
    response = client.post("/api/v1/calculations/station", json={"inputs": case})
    assert response.status_code == 422
    assert "basınç kalmıyor" in response.text


@pytest.mark.parametrize("p_in_bar", [0.65, 0.0])
def test_the_line_network_keeps_a_low_pressure(p_in_bar):
    def size():
        return PipeSizingService.size_station_network(
            mass_flow_kgs=5.0, p_in_bar=p_in_bar, p_out_bar=5.0, t_in_c=20.0, t_discharge_c=95.0, t_cooled_c=45.0,
            comp_op_count=1, cyclone_op_count=2, filter_op_count=2, cooler_bays_count=2,
        )

    if p_in_bar > 0:
        assert size()["lines"]["mainline_inlet"]["pressure_bar"] == p_in_bar
    else:
        with pytest.raises(ValueError, match="sıfırdan büyük"):
            size()


# Final wave, small items: one finding is one line in the warning list
def test_a_wet_suction_is_reported_once_with_a_reused_design():
    rich = {"METHANE": 70, "ETHANE": 12, "PROPANE": 9, "BUTANE": 4, "PENTANE": 2, "HEXANE": 1, "NITROGEN": 1, "CARBONDIOXIDE": 1}
    case = {**BASE, "p_in": 30.0, "p_out": 60.0, "t_in": 10.0, "gas_comp": rich, "eos_method": "pr"}
    warnings = calculate_station_process_model(case, execute_design_calculation(case))["warnings"]
    wet = [w for w in warnings if "Kompresör emişi" in w]
    assert len(wet) == 1
    assert "29.6 bar(a)" in wet[0]  # the pressure the station calculates with


def test_an_unusable_fuel_is_reported_once():
    case = {
        **BASE, "p_in": 16.0, "p_out": 40.0, "num_units": 1,
        "gas_comp": {"CARBONDIOXIDE": 95.0, "METHANE": 3.0, "NITROGEN": 2.0},
    }
    warnings = calculate_station_process_model(case)["warnings"]
    assert sum("Yakıt tüketimi hesaplanmadı" in w for w in warnings) == 1


def test_pdf_names_the_psv_standard_and_the_pressure_used(tmp_path):
    from pypdf import PdfReader

    from kasp.core.thermo import ThermoEngine
    from kasp.utils.reporting import ReportGenerator

    inputs = {**BASE, "altitude": 1500.0}
    results = {**execute_design_calculation(inputs), "station_data": calculate_station_process_model(inputs)}
    path = tmp_path / "design.pdf"
    ReportGenerator(str(path), ThermoEngine()).generate_design_report(inputs, results, [])
    pdf = " ".join(" ".join(page.extract_text() for page in PdfReader(str(path)).pages).split())
    assert "Standart None" not in pdf and "Standart API 520" in pdf
    assert "Ortam Basıncı 84.56 kPa" in pdf
