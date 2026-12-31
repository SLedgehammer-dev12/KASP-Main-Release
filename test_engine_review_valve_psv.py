"""Regression tests for the control valve and PSV findings (41-44, 69-72) of the engine review.

Reference values are hand calculations or the review's own isentropic nozzle integral, not standard text.
"""

import math

import pytest

from kasp.integrations.registry import calculate_module

NG = {"METHANE": 92.0, "ETHANE": 4.0, "PROPANE": 1.0, "NITROGEN": 2.0, "CARBONDIOXIDE": 1.0}
ATM = 1.01325
BAR_TO_PSI = 14.5037738


def valve(**changes):
    payload = {
        "service": "gas", "composition": NG, "mass_flow_kgs": 20.0, "p_in_bar": 75.0,
        "p_out_bar": 50.0, "t_c": 60.0, "eos_model": "gerg2008",
    }
    return calculate_module("control_valve", {**payload, **changes})


def psv(**changes):
    payload = {
        "service": "gas", "mass_flow_kgs": 50.0, "t_c": 60.0, "set_pressure_bar": 80.0,
        "z": 0.9, "mw": 17.6, "k": 1.3,
    }
    return calculate_module("psv", {**payload, **changes})


def area(response):
    return response["results"]["Required_Area_sqin"]


def has(response, *words):
    return any(all(w in text for w in words) for text in response["warnings"])


# --- 41 ---------------------------------------------------------------------
@pytest.mark.parametrize("flow, p_out, expected", [(20, 50, 99.2), (20, 30, 110.8), (50, 50, 108.5), (100, 40, 120.5)])
def test_gas_noise_uses_the_real_mass_flow(flow, p_out, expected):
    response = valve(mass_flow_kgs=flow, p_out_bar=p_out)
    assert response["results"]["noise_db"] == pytest.approx(expected, abs=0.5)
    assert has(response, "85 dB(A)")


# --- 42 ---------------------------------------------------------------------
def test_vent_exit_is_continuity_below_sonic_and_choked_above():
    from kasp.integrations.psv.adapter import vent_exit_state

    r = 8.314462618 / 0.0176
    sonic = math.sqrt(1.3 * r * 288.15)
    rho_atm = ATM * 1e5 / (r * 288.15)
    slow = vent_exit_state(1.0, 0.05, ATM, 288.15, 17.6, 1.3)
    assert slow["vent_exit_velocity_ms"] == pytest.approx(1.0 / (rho_atm * 0.05), abs=0.01)
    assert not slow["vent_exit_choked"] and slow["vent_outlet_pressure_bar"] == pytest.approx(ATM, abs=1e-3)
    fast = vent_exit_state(50.0, 0.0186, ATM, 288.15, 17.6, 1.3)
    assert fast["vent_exit_velocity_ms"] == pytest.approx(sonic, abs=0.01)
    # Mass balance at the choked outlet: rho * c * A = W.
    rho = fast["vent_outlet_pressure_bar"] * 1e5 / (r * 288.15)
    assert fast["vent_exit_choked"] and rho * sonic * 0.0186 == pytest.approx(50.0, rel=1e-3)


def test_psv_vent_uses_resolved_mw_and_reports_choking():
    response = calculate_module("psv", {
        "service": "gas", "composition": {"CARBONDIOXIDE": 100}, "mass_flow_kgs": 5, "t_c": 60, "set_pressure_bar": 20,
    })
    assert response["results"]["atm_gas_density_kgm3"] == pytest.approx(1.86, abs=0.01)
    assert response["results"]["vent_exit_choked"] is True
    assert has(response, "ses hızı")


def test_psv_too_large_for_one_orifice_splits_the_outlet_flow():
    one = psv(mass_flow_kgs=250.0)["results"]
    two = psv(mass_flow_kgs=500.0)["results"]
    assert one["Selected_Orifice_Letter"] == "T" and two["Selected_Orifice_Letter"] == "Multiple Valves Required"
    assert two["vent_outlet_pressure_bar"] == pytest.approx(one["vent_outlet_pressure_bar"], rel=1e-3)


@pytest.fixture(scope="module")
def station():
    from kasp.services.station_service import calculate_station_process_model

    return calculate_station_process_model({
        "flow": 1_985_000.0, "flow_unit": "Sm³/h", "p_in": 49.65, "p_in_unit": "bar(g)",
        "p_out": 75.0, "p_out_unit": "bar(a)", "t_in": 19.0, "eos_model": "pr",
        "gas_comp": {"METHANE": 85.0, "ETHANE": 7.0, "PROPANE": 4.0, "NITROGEN": 2.0, "CARBONDIOXIDE": 2.0},
    })


def test_station_vent_velocities_do_not_exceed_the_speed_of_sound(station):
    sizing = station["equipment_sizing"]
    items = [sizing["safety_relief_and_blowdown"]["psv_sizing"], sizing["esd_sizing"]["suction"], sizing["esd_sizing"]["discharge"]]
    for item in items:
        assert 100 < item["vent_exit_velocity_ms"] <= math.sqrt(1.31 * 8.314462618 / 0.0189 * 288.15)
        assert item["vent_exit_choked"] is True
        assert item["vent_outlet_pressure_bar"] > ATM
    # Physically impossible Mach numbers must not reach the user either.
    assert not any("Mach sayisi 1" in w and "Mach sayisi 1.0" not in w for w in station["warnings"])


def test_station_valve_and_psv_warnings_reach_station_pdf_and_excel(station, tmp_path):
    from openpyxl import load_workbook

    from kasp.services.module_report_service import build_module_workbook
    from kasp.utils.reporting import ReportGenerator

    wanted = [w for w in station["warnings"] if w.startswith(("PSV:", "ESD:", "ASV:")) and ("ses hızı" in w or "85 dB(A)" in w)]
    assert {w[:3] for w in wanted} == {"PSV", "ESD", "ASV"}
    workbook = load_workbook(build_module_workbook({}, {}, {}, station))
    cells = {str(c.value) for row in workbook["Uyarılar"].iter_rows() for c in row}
    assert set(wanted) <= cells

    from reportlab.lib.styles import getSampleStyleSheet

    story = []
    ReportGenerator(str(tmp_path / "r.pdf"), None)._append_module_results_section(
        story, {"station_data": station}, getSampleStyleSheet()
    )
    text = " ".join(getattr(p, "text", "") for p in story)
    assert all(w in text for w in wanted)


# --- 43 ---------------------------------------------------------------------
@pytest.mark.parametrize("t_c, z_ref", [(60, 0.982), (90, 0.996)])
def test_mixture_that_coolprop_cannot_flash_is_solved_as_gas_not_air(t_c, z_ref):
    response = calculate_module("psv", {
        "service": "gas", "composition": {"METHANE": 70, "HYDROGEN": 30}, "mass_flow_kgs": 50, "t_c": t_c, "set_pressure_bar": 80,
    })
    results = response["results"]
    assert results["mw_used"] == pytest.approx(11.834, abs=0.01)
    assert results["z_used"] == pytest.approx(z_ref, abs=0.01)
    assert 6.1 < area(response) < 6.8


def test_property_failure_is_an_error(monkeypatch):
    from kasp.integrations.psv.vendor.core import thermo_props

    def broken(*args, **kwargs):
        raise RuntimeError("no solution")

    monkeypatch.setattr(thermo_props.CP, "AbstractState", broken)
    with pytest.raises(ValueError, match="gaz özellikleri"):
        calculate_module("psv", {"service": "gas", "composition": NG, "mass_flow_kgs": 50, "t_c": 60, "set_pressure_bar": 80})


@pytest.mark.parametrize("changes", [{"p2_bar": float("nan")}, {"p2_bar": -1}, {"p2_bar": "abc"}, {"p_atm_bar": 0}, {"mass_flow_kgs": float("nan")}])
def test_bad_psv_input_is_rejected(changes):
    with pytest.raises(ValueError):
        psv(**changes)


# --- 44 ---------------------------------------------------------------------
def test_conventional_back_pressure_warning():
    assert not has(psv(), "ayar basıncının")
    assert not has(psv(p2_bar=ATM + 7.9), "%10")
    response = psv(p2_bar=ATM + 8.1)
    assert has(response, "%10", "built-up", "superimposed", "ön kontrol")


@pytest.mark.parametrize("valve_type", ["conventional", "balanced_bellows", "pilot"])
@pytest.mark.parametrize("overpressure", [10, 16, 21])
def test_required_area_never_falls_as_back_pressure_rises(valve_type, overpressure):
    areas = [area(psv(valve_type=valve_type, overpressure_pct=overpressure, p2_bar=p)) for p in range(1, 87)]
    assert all(b >= a * (1 - 1e-3) for a, b in zip(areas, areas[1:]))


def test_bellows_keeps_kb_in_subcritical_flow_and_says_when_it_is_clamped():
    response = psv(valve_type="balanced_bellows", p2_bar=60)
    assert response["results"]["Flow_Type"] == "SUBCRITICAL"
    assert area(response) == pytest.approx(5.239 / 0.685, rel=1e-3)
    assert has(response, "%50", "Kb")
    # The set pressure is derived from P1 when it is missing, so Kb is not dropped.
    derived = psv(valve_type="balanced_bellows", p2_bar=40, set_pressure_bar=None, p1_bar=80 * 1.1 + ATM)
    assert area(derived) == pytest.approx(area(psv(valve_type="balanced_bellows", p2_bar=40)), rel=1e-6)


# --- 70, 69 -----------------------------------------------------------------
def test_unwetted_fire_formula_includes_the_gas_coefficient():
    from kasp.integrations.psv.vendor.core.fire_scenarios import calculate_fire_unwetted_area

    required, _ = calculate_fire_unwetted_area(100, 100, 660, 1560, 1.3)
    # W = 0.1406 sqrt(M P1) A (Tw-T1)^1.25 / T1^1.1506 through the gas equation, by hand.
    assert required == pytest.approx(0.300, abs=0.001)


def test_fire_unwetted_service():
    response = calculate_module("psv", {
        "service": "fire_unwetted", "set_pressure_bar": 20, "overpressure_pct": 21,
        "a_exposed_sqft": 500, "t_gas_c": 100, "t_wall_c": 593, "k": 1.3, "mw": 17.6,
    })
    p1 = (20 * 1.21 + ATM) * BAR_TO_PSI
    t1, tw = 373.15 * 1.8, 866.15 * 1.8
    c = 520 * math.sqrt(1.3 * (2 / 2.3) ** (2.3 / 0.3))
    w = 0.1406 * math.sqrt(17.6 * p1) * 500 * (tw - t1) ** 1.25 / t1 ** 1.1506
    by_hand = w / (c * 0.975 * p1) * math.sqrt(t1 / 17.6)
    assert area(response) == pytest.approx(by_hand, rel=1e-3)
    assert response["results"]["Relief_Load_lb_h"] == pytest.approx(w, rel=1e-3)
    assert response["results"]["Result_Meta"]["Service"] == "fire_unwetted"
    # Unknown k gives the smallest C, i.e. a larger valve, and says so.
    unknown = calculate_module("psv", {
        "service": "fire_unwetted", "set_pressure_bar": 20, "overpressure_pct": 21, "a_exposed_sqft": 500, "t_gas_c": 100,
    })
    assert area(unknown) == pytest.approx(by_hand * c / 315.3, rel=2e-3)
    assert has(unknown, "k ") and has(unknown, "593")


@pytest.mark.parametrize("drainage, coefficient", [(True, 21000), (False, 34500), ("false", 34500)])
def test_fire_wetted_service(drainage, coefficient):
    response = calculate_module("psv", {
        "service": "fire_wetted", "set_pressure_bar": 20, "overpressure_pct": 21, "a_wetted_sqft": 500,
        "heat_of_vap_btu_lb": 150, "t_c": 60, "mw": 44, "k": 1.1, "adequate_drainage": drainage,
    })
    w = coefficient * 500 ** 0.82 / 150
    p1 = (20 * 1.21 + ATM) * BAR_TO_PSI
    c = 520 * math.sqrt(1.1 * (2 / 2.1) ** (2.1 / 0.1))
    assert response["results"]["Relief_Load_lb_h"] == pytest.approx(w, rel=1e-6)
    assert area(response) == pytest.approx(w / (c * 0.975 * p1) * math.sqrt(333.15 * 1.8 / 44), rel=1e-3)


def test_thermal_expansion_service():
    base = {"service": "thermal_expansion", "set_pressure_bar": 20, "g": 0.8}
    # q = B H / (500 G c) = 0.0005 * 1e6 / (500 * 0.8 * 0.5) = 2.5 gpm
    response = calculate_module("psv", {**base, "expansion_coeff_per_f": 0.0005, "heat_input_btu_h": 1e6, "cp_btu_lb_f": 0.5})
    dp = 20 * 1.1 * BAR_TO_PSI
    assert response["results"]["Relief_Load_gpm"] == pytest.approx(2.5)
    assert area(response) == pytest.approx(2.5 / (38 * 0.65) * math.sqrt(0.8 / dp), rel=1e-3)
    assert area(calculate_module("psv", {**base, "q_gpm": 2.5})) == pytest.approx(area(response))


@pytest.mark.parametrize("payload", [
    {"service": "fire_wetted", "a_wetted_sqft": 500, "t_c": 60, "mw": 44},
    {"service": "fire_wetted", "a_wetted_sqft": 500, "heat_of_vap_btu_lb": 150, "mw": 44},
    {"service": "fire_unwetted", "a_exposed_sqft": 500},
    {"service": "fire_unwetted", "t_gas_c": 100},
    {"service": "thermal_expansion", "g": 0.8},
])
def test_fire_services_reject_missing_inputs(payload):
    with pytest.raises(ValueError):
        calculate_module("psv", {"set_pressure_bar": 20, **payload})


def test_liquid_valve_service():
    response = calculate_module("control_valve", {
        "service": "liquid", "flow_m3h": 100, "p_in_bar": 10, "p_out_bar": 5, "t_c": 20, "vapor_pressure_bar_a": 0.023,
    })
    # Kv = Q sqrt(SG / dp) = 100 sqrt(1/5); the piping factor is close to 1.
    assert response["results"]["required_kv"] == pytest.approx(44.7, rel=0.02)
    assert has(response, "yoğunluk")


# --- 71 ---------------------------------------------------------------------
@pytest.mark.parametrize("p1, t_c, reference", [(60, 60, 7.596), (90, 60, 4.942), (120, 60, 3.616), (90, 20, 4.408)])
def test_psv_gas_area_is_not_below_the_isentropic_reference(p1, t_c, reference):
    response = calculate_module("psv", {"service": "gas", "composition": NG, "p1_bar": p1, "t_c": t_c, "mass_flow_kgs": 50})
    assert reference <= area(response) <= reference * 1.04
    assert not has(response, "faz")


def test_station_psv_uses_ideal_gas_k(station):
    sizing = station["equipment_sizing"]["safety_relief_and_blowdown"]["psv_sizing"]
    assert 1.2 < sizing["k_used"] < 1.31


# --- 72 ---------------------------------------------------------------------
def test_pressure_class_is_checked_at_the_inlet_temperature():
    response = valve(p_in_bar=95, t_c=180)
    spec = response["results"]["detail"]["valve_spec"]
    assert spec["pressure_class_recommended"] == "CL900"
    assert spec["temperature_c"] == 180
    cold = valve(p_in_bar=95, t_c=30)["results"]["detail"]["valve_spec"]
    assert cold["pressure_class_recommended"] == "CL600"
    assert has(valve(p_in_bar=95, t_c=445), "basınç sınıfı")


# --- 6.md finding 9 ---------------------------------------------------------
def test_valve_reports_actuator_and_assumed_coefficients():
    response = valve()
    results = response["results"]
    assert results["actuator"]["required_n"] == pytest.approx(37.7e3, rel=0.01)
    assert results["actuator"]["selected"] is False
    assert has(response, "aktüatör", "37.7 kN")
    assert results["assumed_coefficients"] == {"xt": 0.7, "fl": 0.9, "fd": 1.0}


def test_fixed_valve_without_capacity_for_the_margin_warns():
    response = valve(target_dn_mm=100, design_margin_pct=60, mass_flow_kgs=33)
    assert has(response, "tasarım payı", "180")
    assert not has(valve(target_dn_mm=100, design_margin_pct=0, mass_flow_kgs=25), "tasarım payı")
    assert has(valve(target_dn_mm=110), "DN110")


@pytest.mark.parametrize("changes", [
    {"mass_flow_kgs": float("nan")}, {"mass_flow_kgs": "abc"}, {"eos_model": "foo"}, {"p_in_bar": float("inf")},
])
def test_bad_valve_input_is_rejected(changes):
    with pytest.raises(ValueError):
        valve(**changes)


def test_valve_warns_about_two_phase_inlet_and_replaced_eos():
    assert has(valve(t_c=-150), "faz")
    assert not has(valve(), "faz")
    assert has(valve(eos_model="bwrs"), "GERG-2008")


# --- 6.md finding 12 --------------------------------------------------------
def test_liquid_psv_area_is_in_the_key_the_reports_read_and_pilot_kd_is_preliminary():
    base = {"service": "liquid", "set_pressure_bar": 250 / BAR_TO_PSI, "q_gpm": 1800, "g": 0.9}
    spring = calculate_module("psv", base)
    assert area(spring) == pytest.approx(1800 / (38 * 0.65) * math.sqrt(0.9 / 275), rel=1e-3)
    assert area(calculate_module("psv", {**base, "valve_type": "pilot"})) == pytest.approx(area(spring), rel=1e-3)
    assert area(psv(valve_type="pilot")) == pytest.approx(area(psv()), rel=1e-6)


# --- Review round 1 ---------------------------------------------------------
@pytest.mark.parametrize("service, t_c", [("steam", None), ("gas", None), ("gas", "")])
def test_psv_without_relieving_temperature_is_rejected(service, t_c):
    payload = {"service": service, "mass_flow_kgs": 10, "set_pressure_bar": 20, "mw": 17.6, "t_c": t_c}
    with pytest.raises(ValueError, match="t_c gerekli"):
        calculate_module("psv", payload)


def test_steam_uses_the_entered_temperature_and_rejects_one_below_saturation():
    steam = {"service": "steam", "mass_flow_kgs": 10, "set_pressure_bar": 20}
    assert area(calculate_module("psv", {**steam, "t_c": 400})) == pytest.approx(5.684, abs=0.01)
    # 23.01 bar(a) saturates at 219.6 °C.
    assert area(calculate_module("psv", {**steam, "t_c": 219.5})) == pytest.approx(4.736, abs=0.01)
    with pytest.raises(ValueError, match=r"doyma sıcaklığının \(219\.\d °C\) altında"):
        calculate_module("psv", {**steam, "t_c": 150})
    assert has(calculate_module("psv", {**steam, "t_c": 400, "p2_bar": 15}), "Karşı basınç", "%50")


def test_missing_psv_inputs_give_422_with_a_turkish_message():
    import asyncio

    from fastapi import HTTPException

    from kasp.api.v1 import modules

    route = next(r.endpoint for r in modules.router.routes if r.path.endswith("/calculate"))
    model = next(t for n, t in route.__annotations__.items() if n == "req")
    model = getattr(modules, model) if isinstance(model, str) else model
    for module_id, payload, text in (
        ("psv", {"service": "gas", "composition": NG, "mass_flow_kgs": 50, "set_pressure_bar": 80}, "t_c gerekli"),
        ("control_valve", {"service": "gas", "composition": NG, "mass_flow_kgs": 20}, "p_in_bar"),
    ):
        with pytest.raises(HTTPException) as error:
            asyncio.run(route(module_id=module_id, req=model(payload=payload)))
        assert error.value.status_code == 422 and text in error.value.detail


@pytest.mark.parametrize("set_pressure", [None, 0, -5])
def test_psv_without_pressure_is_rejected(set_pressure):
    with pytest.raises(ValueError, match="p1_bar veya set_pressure_bar"):
        psv(set_pressure_bar=set_pressure)


def test_relieving_pressure_that_contradicts_the_set_pressure_warns():
    assert not has(psv(p1_bar=80 * 1.1 + ATM), "p1_bar")
    assert has(psv(p1_bar=120), "p1_bar", "120.00", "89.01")


@pytest.mark.parametrize("bad", [-5, "abc", float("nan")])
def test_bad_composition_entry_is_rejected(bad):
    with pytest.raises(ValueError, match="PROPANE"):
        calculate_module("psv", {
            "service": "gas", "composition": {**NG, "PROPANE": bad}, "mass_flow_kgs": 50, "t_c": 60, "set_pressure_bar": 80,
        })


# References: isentropic nozzle integral with HEOS, Kd 0.975, computed outside the program.
HEAVY = [("PROPANE", 35, 95, 8.094), ("PROPANE", 20, 65, 14.370), ("ETHANE", 40, 40, 7.701)]


@pytest.mark.parametrize("gas, p1, t_c, reference", HEAVY)
def test_heavy_vapour_area_is_not_below_the_isentropic_reference(gas, p1, t_c, reference):
    payload = {"service": "gas", "composition": {gas: 100}, "p1_bar": p1, "t_c": t_c, "mass_flow_kgs": 50}
    response = calculate_module("psv", payload)
    assert area(response) == pytest.approx(reference, rel=2e-3)
    assert has(response, "izentropik")
    results = response["results"]
    assert results["Selected_Orifice_Area_sqin"] >= area(response)
    halves = calculate_module("psv", {**payload, "num_valves": 2})
    assert area(halves) == pytest.approx(area(response) / 2, rel=1e-6)
    assert area(calculate_module("psv", {**payload, "valve_type": "pilot"})) == pytest.approx(area(response), rel=1e-6)


def test_heavy_vapour_area_never_falls_as_back_pressure_rises():
    payload = {"service": "gas", "composition": {"PROPANE": 100}, "p1_bar": 35, "t_c": 95, "mass_flow_kgs": 50}
    areas = [area(calculate_module("psv", {**payload, "p2_bar": p})) for p in range(1, 34)]
    assert all(b >= a * (1 - 1e-3) for a, b in zip(areas, areas[1:]))
    assert areas[-1] > 1.5 * areas[0]


def test_real_gas_warning_only_when_the_integral_is_missing_and_z_is_far_from_one():
    assert has(psv(z=0.7), "0.8", "1.1")
    assert not has(psv(z=0.9), "izentropik")
    natural = calculate_module("psv", {"service": "gas", "composition": NG, "p1_bar": 90, "t_c": 60, "mass_flow_kgs": 50})
    assert not has(natural, "izentropik")


def test_vent_outlet_pressure_uses_the_rated_flow_of_the_selected_orifice():
    results = psv()["results"]
    rated = 50.0 * results["Selected_Orifice_Area_sqin"] / results["Required_Area_sqin"]
    r = 8.314462618 / 0.0176
    outlet_area = math.pi * (6.065 * 0.0254 / 2) ** 2
    assert results["Selected_Orifice_Letter"] == "P"
    expected = rated / (outlet_area * math.sqrt(1.3 / (r * 288.15))) / 1e5
    assert results["vent_outlet_pressure_bar"] == pytest.approx(expected, rel=1e-3)


@pytest.mark.parametrize("missing", ["p_in_bar", "p_out_bar", "t_c"])
def test_control_valve_without_process_condition_is_rejected(missing):
    with pytest.raises(ValueError, match=missing):
        valve(**{missing: None})
    with pytest.raises(ValueError, match=missing):
        calculate_module("control_valve", {
            "service": "liquid", "flow_m3h": 100, **{"p_in_bar": 10, "p_out_bar": 5, "t_c": 20, missing: ""},
        })


STATION_INPUT = {
    "flow": 1_985_000.0, "flow_unit": "Sm³/h", "p_in": 49.65, "p_in_unit": "bar(g)",
    "p_out": 75.0, "p_out_unit": "bar(a)", "t_in": 19.0, "eos_model": "pr",
    "gas_comp": {"METHANE": 85.0, "ETHANE": 7.0, "PROPANE": 4.0, "NITROGEN": 2.0, "CARBONDIOXIDE": 2.0},
}


def valve_and_psv_warnings(result):
    """The equipment's own lists, so a message is found whatever prefix it carries."""
    sizing = result["equipment_sizing"]
    return {
        "PSV": sizing["safety_relief_and_blowdown"]["psv_sizing_warnings"],
        "ESD": sizing["esd_sizing"]["warnings"],
        "ASV": sizing["turbo_compressors"]["anti_surge_valve_warnings"],
        "PCV": sizing["station_recycle"]["pcv_warnings"],
        "TCV": sizing["air_coolers"]["cooler_bypass_warnings"],
    }


def pdf_text(result, tmp_path):
    from reportlab.lib.styles import getSampleStyleSheet

    from kasp.utils.reporting import ReportGenerator

    story = []
    ReportGenerator(str(tmp_path / "r.pdf"), None)._append_module_results_section(
        story, {"station_data": result}, getSampleStyleSheet()
    )
    return " ".join(getattr(p, "text", "") for p in story)


def test_failed_psv_and_valve_sizing_reaches_the_pdf(tmp_path, monkeypatch):
    from xml.sax.saxutils import escape

    from kasp.integrations.control_valve.adapter import ControlValveAdapter
    from kasp.services.station_service import calculate_station_process_model

    def broken(self, payload):
        raise ValueError("deneme hatası")

    monkeypatch.setattr(ControlValveAdapter, "calculate", broken)
    result = calculate_station_process_model({**STATION_INPUT, "psv_back_pressure_bar": 100})
    lists = valve_and_psv_warnings(result)
    assert any("yapılamadı" in w for w in lists["PSV"])
    assert all(any("deneme hatası" in w for w in lists[key]) for key in ("ESD", "ASV", "PCV", "TCV"))
    text = pdf_text(result, tmp_path)
    assert [w for items in lists.values() for w in items if escape(w) not in text] == []


def test_every_valve_and_psv_warning_of_the_default_station_reaches_the_pdf(station, tmp_path):
    from xml.sax.saxutils import escape

    text = pdf_text(station, tmp_path)
    lists = valve_and_psv_warnings(station)
    assert all(lists.values())
    assert [w for items in lists.values() for w in items if escape(w) not in text] == []
