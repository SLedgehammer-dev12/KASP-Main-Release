"""Regression tests for the engine review, pipe safety group (findings 20-24)."""

import pytest
from fastapi.testclient import TestClient

from kasp.api.server import app
from kasp.core.pipe_sizing import PIPE_MATERIALS, size_single_pipe
from kasp.integrations.api5l.vendor.database import (
    API_5L_SMYS_TABLE,
    b313_allowable_stress_mpa,
    get_smys_info,
)
from kasp.integrations.api5l.vendor.wall_thickness_engine import WallThicknessEngine
from kasp.integrations.registry import calculate_module
from kasp.services.pipe_sizing_service import PipeSizingService
from kasp.services.station_service import calculate_station_process_model

client = TestClient(app)

GAS = {"METHANE": 92, "ETHANE": 4, "PROPANE": 1, "NITROGEN": 2, "CARBONDIOXIDE": 1}
B318 = "ASME B31.8 / ASME B31.4"


def network(**overrides):
    return PipeSizingService.size_station_network(**{
        "mass_flow_kgs": 120.0, "p_in_bar": 45.0, "p_out_bar": 75.0,
        "t_in_c": 15.0, "t_discharge_c": 82.0, "t_cooled_c": 45.0,
        "comp_op_count": 4, "cyclone_op_count": 3, "filter_op_count": 3, "cooler_bays_count": 6,
        "pipe_material": "API 5L X70", "design_factor_F": 0.50,
        **overrides,
    })


# Valve flows below the AIV limit (finding 62): the overall result then depends on the walls only
QUIET_VALVES = {"recycle_flow_kgs": 60.0, "bdv_flow_kgs": 11.2}


def station(**overrides):
    return calculate_station_process_model({
        "flow": 120, "flow_unit": "kg/s", "p_in": 45, "p_in_unit": "bar(a)",
        "p_out": 75, "p_out_unit": "bar(a)", "t_in": 15, "gas_comp": GAS, "eos_method": "pr",
        **overrides,
    })


def api5l(grade, standard="B31.8", pressure=86.25, size="20"):
    return calculate_module("api5l", {
        "diameter_in": size, "material_grade": grade, "design_pressure_bar": pressure,
        "design_factor_f": 0.5, "standard_code": standard,
    })["results"]["recommendation"]


# --- Findings 20 / 22: one grade normaliser, unknown grade is an error ---------------------------

@pytest.mark.parametrize("name, grade", [
    ("API 5L Gr. B", "GRADE B"), ("API 5L Grade B", "GRADE B"), ("GRADE B", "GRADE B"), ("Gr.B", "GRADE B"),
    ("L245", "GRADE B"), ("ASTM A106 Grade B", "GRADE B"), ("ASTM A53 Gr. B", "GRADE B"),
    ("X42", "X42"), ("API 5L X42", "X42"), ("api 5l x-70", "X70"), ("API 5L X46", "X46"),
    ("ASTM A312 TP316L", "SS 316 / 316L"), ("SS 304", "SS 304 / 304L"),
    ("Duplex 2205", "Duplex 2205"), ("super duplex 2507", "Super Duplex 2507"),
])
def test_grade_spellings_resolve_to_one_grade(name, grade):
    assert get_smys_info(name)["grade"] == grade


def test_every_offered_material_is_accepted_by_both_engines():
    for name in [*PIPE_MATERIALS, *API_5L_SMYS_TABLE]:
        assert size_single_pipe(30.0, 45.0, 15.0, material=name)["smys_mpa"] <= get_smys_info(name)["yield_min_mpa"]


def test_grade_b_discharge_header_wall():
    # Base case: 20" at 86.25 bar needs 17.88 mm (S = 245) / 18.18 mm (S = 241); it was sized 9.52 mm.
    res = network(pipe_material="API 5L Gr. B", **QUIET_VALVES)
    header = res["lines"]["unit_discharge_header"]
    assert header["nominal_key"] == "20"
    assert header["design_pressure_bar"] == pytest.approx(86.25)
    assert header["smys_mpa"] == res["smys_mpa"] == 241.0
    assert header["min_required_thickness_mm"] == pytest.approx(18.18, abs=0.01)
    assert header["wall_thickness_mm"] >= 17.88
    assert res["spec_4500_compliance"]["stress_b313_b318"]["smys_mpa"] == 241.0
    assert res["spec_4500_compliance"]["overall_compliant"] is True


def test_api5l_module_accepts_kasp_grade_names():
    assert api5l("X42")["required_thickness_mm"] == pytest.approx(15.11, abs=0.01)
    assert api5l("API 5L X42")["required_thickness_mm"] == pytest.approx(15.11, abs=0.01)
    assert api5l("API 5L Gr. B", pressure=75.0, size="48")["required_thickness_mm"] == pytest.approx(37.32, abs=0.01)


@pytest.mark.parametrize("url, payload", [
    ("/api/v1/calculations/pipe-sizing", {"flow": 100, "pressure_bar": 75, "pipe_material": "X999"}),
    ("/api/v1/calculations/station", {"inputs": {
        "flow": 120, "flow_unit": "kg/s", "p_in": 45, "p_out": 75, "t_in": 15,
        "gas_comp": GAS, "eos_method": "pr", "pipe_material": "X999"}}),
    ("/api/v1/modules/api5l/calculate", {"payload": {"diameter_in": "20", "material_grade": "X999"}}),
    ("/api/v1/modules/pipe_hydraulics/calculate", {"payload": {"flow_kgs": 100, "material": "X999"}}),
])
def test_unknown_grade_is_a_422_naming_the_grade(url, payload):
    resp = client.post(url, json=payload)
    assert resp.status_code == 422
    assert "X999" in resp.json()["detail"]


# --- Finding 21: B31.3 allowable = min(2/3 SMYS, SMTS/3) ----------------------------------------

def test_b313_allowable_limited_by_tensile_strength():
    assert b313_allowable_stress_mpa(get_smys_info("X70")) == pytest.approx(190.0)
    assert b313_allowable_stress_mpa(get_smys_info("Duplex 2205")) == 175.0  # tabulated value governs
    rec = api5l("X70", standard="B31.3")
    assert rec["required_thickness_mm"] == pytest.approx(11.33, abs=0.05)
    assert rec["selected_nominal_thickness_mm"] * 0.875 >= rec["required_thickness_mm"]


# --- Finding 23: the checks evaluate the selected wall, on every line ----------------------------

@pytest.mark.parametrize("material", ["API 5L X70", "API 5L X52", "API 5L Gr. B"])
@pytest.mark.parametrize("standard, tolerance", [("BOTAŞ", 0.0), (B318, 0.0), ("ASME B31.3", 0.125)])
def test_selected_walls_satisfy_the_selected_standard(material, standard, tolerance):
    res = network(pipe_material=material, pipe_standard=standard, **QUIET_VALVES)
    stress = res["spec_4500_compliance"]["stress_b313_b318"]
    assert {s["key"] for s in stress["segments"]} == set(res["lines"])
    for line in res["lines"].values():
        rec = line["standard_recommendation"]
        assert rec["selected_nominal_thickness_mm"] == line["wall_thickness_mm"]
        assert rec["is_sufficient"] is True
        assert line["wall_thickness_mm"] * (1 - tolerance) >= rec["required_thickness_mm"] - 0.01
        assert rec["minimum_standard_thickness_mm"] >= line["min_required_thickness_mm"] - 0.01
    assert not [w for w in res["warnings"] if "yetersiz" in w or "başarısız" in w]
    assert res["spec_4500_compliance"]["overall_compliant"] is True


def test_thin_branch_wall_fails_hoop_check_and_overall(monkeypatch):
    import kasp.services.pipe_sizing_service as svc

    real = svc.size_single_pipe

    def thin_branch(**kw):
        line = real(**kw)
        if kw["flow_kgs"] == 30.0 and kw["p_bar"] == 75.0:  # L-107, a branch
            line["wall_thickness_mm"] = 4.57
        return line

    monkeypatch.setattr(svc, "size_single_pipe", thin_branch)
    res = network(**QUIET_VALVES)
    comp = res["spec_4500_compliance"]
    assert res["lines"]["comp_discharge_branch"]["standard_recommendation"]["is_sufficient"] is False
    assert comp["wall_thickness_check"]["failing_lines"] == ["L-107"]
    segment = next(s for s in comp["stress_b313_b318"]["segments"] if s["key"] == "comp_discharge_branch")
    # BOTAŞ deducts 0.04 mm from 4.57 mm
    od_mm = res["lines"]["comp_discharge_branch"]["od_mm"]
    assert segment["b318_hoop_stress_mpa"] == pytest.approx(8.625 * od_mm / (2 * 4.53), abs=0.1)
    assert segment["b318_ok"] is False
    assert comp["overall_compliant"] is False
    assert any("L-107" in w and "yetersiz" in w for w in res["warnings"])


def test_requested_size_without_adequate_wall_is_reported():
    # Finding 58: 40" X70 needs 25.9 mm nominal under B31.3; the thicker catalogue walls now cover it.
    line = network(pipe_standard="ASME B31.3", common_header_nominal="40")["lines"]["unit_discharge_header"]
    assert line["nominal_key"] == "40" and line["wall_thickness_mm"] >= 25.9
    # Still no wall that thick: an error naming the line and size, not a silently smaller pipe.
    with pytest.raises(ValueError, match='40"'):
        network(pipe_standard="ASME B31.3", common_header_nominal="40", p_out_bar=250.0)


def test_impossible_design_factor_is_rejected():
    # The standard check used to fail silently inside the line record while the network stayed compliant.
    with pytest.raises(ValueError, match="0.0"):
        network(design_factor_F=0.0)


def test_rounding_does_not_flag_a_sufficient_wall():
    # 5.md finding 2: the net wall was rounded to 2 decimals before the comparison.
    for tenth_bar in range(400, 1100):
        cr = WallThicknessEngine.calculate_wall_thickness(
            "20", "X70", tenth_bar / 10, 0.5, standard_code="ASME B31.8", location_type="Station"
        )["calculation_results"]
        assert cr["is_nominal_sufficient"] is True, tenth_bar


# --- Finding 24: flange class from design pressure and temperature -------------------------------

def test_flange_classes_follow_line_design_pressure():
    res = station(p_in=60, p_out=100)
    lines = res["station_piping"]["lines"]
    classes = {ln["line_key"]: ln["pressure_class"] for ln in res["pid_topology"]["lines"]}
    # 115 bar design: above CL600 (102.1 bar), so every line at discharge pressure is CL900.
    for key, line in lines.items():
        if line["pressure_bar"] > 90:
            assert classes[key] == "CL900", key
    assert classes["suction_header"] == "CL600"
    assert res["pid_topology"]["pressure_classes"] == {"suction": "CL600", "discharge": "CL900"}
    assert "Class 900" in res["equipment_sizing"]["air_coolers"]["tube_bundle"]["nozzle_rating"]
    assert "Class 600" in res["equipment_sizing"]["pigging"]["receiver"]
    assert "Class 900" in res["equipment_sizing"]["pigging"]["launcher"]
    assert lines["station_recycle"]["flange_class"] == "CL900"


def test_flange_class_above_fixed_labels_and_table_top():
    res = station(p_in=110, p_out=250, pipe_material="API 5L X80")
    lines = res["station_piping"]["lines"]
    assert lines["mainline_inlet"]["flange_class"] == "CL900"  # 126.5 bar, was CL600
    assert lines["suction_header"]["flange_class"] == "CL1500"  # settle-out 187.8 bar
    assert lines["unit_discharge_header"]["flange_class"] == "CL2500"  # 287.5 bar, was CL900

    res = station(p_in=200, p_out=420, pipe_material="API 5L X80")
    line = res["station_piping"]["lines"]["unit_discharge_header"]
    assert line["flange_class"] is None  # 483 bar > CL2500
    assert any("L-109A" in w and "CL2500" in w for w in res["warnings"])
    pid = next(ln for ln in res["pid_topology"]["lines"] if ln["line_key"] == "unit_discharge_header")
    assert "CL" not in pid["designation"]


def test_flange_class_covers_user_psv_set_pressure():
    lines = station(psv_set_pressure_bar=120)["station_piping"]["lines"]
    assert lines["discharge_header"]["flange_class"] == "CL900"
    assert lines["suction_header"]["flange_class"] == "CL600"


SUCTION_SIDE = {
    "suction_header", "cyclone_branch", "cyclone_outlet_branch", "filter_branch",
    "filter_outlet_branch", "comp_suction_header", "comp_suction_branch",
}


def test_suction_flanges_cover_settle_out_pressure():
    # 40 -> 75 bar: 50 bar design alone gives CL300 (51.1 bar); settle-out is (75*50 + 40*40)/90 = 59.4 bar.
    # Finding 60: settle-out is now the default design pressure of these lines.
    lines = station(p_in=40)["station_piping"]["lines"]
    assert lines["suction_header"]["design_pressure_bar"] == pytest.approx(59.44, abs=0.01)
    # A lower entered design pressure is kept, but the class still covers settle-out and says so.
    res = station(p_in=40, suction_design_pressure_bar=49)
    lines = res["station_piping"]["lines"]
    assert lines["suction_header"]["design_pressure_bar"] == pytest.approx(50.0, abs=0.02)
    assert {key: lines[key]["flange_class"] for key in SUCTION_SIDE} == dict.fromkeys(SUCTION_SIDE, "CL600")
    assert res["pid_topology"]["pressure_classes"]["suction"] == "CL600"
    # Upstream of the station isolation valve the trapped gas cannot reach the line.
    assert station(p_in=40)["station_piping"]["lines"]["mainline_inlet"]["flange_class"] == "CL300"
    notes = [w for w in res["warnings"] if w.startswith("Flanş Sınıfı")]
    assert len(notes) == 1
    assert "59.4 bar" in notes[0] and "tahmini" in notes[0] and "L-102" in notes[0]


def test_settle_out_uses_entered_volumes():
    # (75*5 + 40*200)/205 = 40.9 bar, below the design pressure: no change, no note.
    res = station(p_in=40, esd_hp_volume_m3=5, esd_lp_volume_m3=200)
    assert res["station_piping"]["lines"]["suction_header"]["flange_class"] == "CL300"
    assert not [w for w in res["warnings"] if "denge" in w]


def test_wall_that_cannot_hold_settle_out_is_warned_not_resized():
    # 45 -> 75 bar: 61.7 bar * 508 / (2 * 6.31) = 248 MPa on L-102, limit 0.5 * 483 = 241.5 MPa.
    # Finding 60: only reachable with an entered design pressure below settle-out (55 bar(a) here).
    res = station(suction_design_pressure_bar=54)
    warning = next(w for w in res["warnings"] if "denge" in w and "et kalınlığı" in w)
    assert "61.7 bar" in warning and "L-102" in warning
    assert "L-103" not in warning  # 14" line: 174 MPa
    assert res["station_piping"]["lines"]["suction_header"]["wall_thickness_mm"] == 6.35
    # Without that input the lines are sized for settle-out.
    default = station()
    assert default["station_piping"]["lines"]["suction_header"]["wall_thickness_mm"] == 9.52
    assert not [w for w in default["warnings"] if "denge" in w and "et kalınlığı" in w]
