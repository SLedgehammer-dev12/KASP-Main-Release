"""Engine review, remaining core, API and desktop items (findings 47, 48, 49, 52 and low items)."""

import json
import math
import subprocess
import sys

import CoolProp.CoolProp as CP
import pytest
from fastapi.testclient import TestClient

import kasp.api.server as legacy_server
from kasp.core.mixture import GasMixtureBuilder
from kasp.core.properties import CCP_LOADED, ThermodynamicSolver, _build_kij_matrix
from kasp.core.thermo import ThermoEngine
from kasp.services.gas_service import get_kij_matrix_for_composition, get_smart_eos_recommendation
from kasp.services.job_manager import rank_shootout_results

NG = {"METHANE": 85, "ETHANE": 7, "PROPANE": 4, "NITROGEN": 2, "CARBONDIOXIDE": 2}
SOUR = {"METHANE": 80, "ETHANE": 5, "PROPANE": 3, "NITROGEN": 4, "HYDROGENSULFIDE": 4, "HYDROGEN": 4}
DESIGN = {
    "p_in": 40, "p_in_unit": "bar(a)", "t_in": 20, "t_in_unit": "°C", "p_out": 80, "p_out_unit": "bar(a)",
    "flow": 50, "flow_unit": "kg/s", "poly_eff": 80, "gas_comp": NG,
}

needs_ccp = pytest.mark.skipif(not CCP_LOADED, reason="ccp is not installed")


def thermo_gas(composition, custom_kij=None):
    return GasMixtureBuilder.build_thermo_data(
        GasMixtureBuilder.validate_and_normalize(composition), custom_kij=custom_kij
    )


def state(composition, eos, p_bar, t_k, custom_kij=None):
    return ThermodynamicSolver()._dispatch(p_bar * 1e5, t_k, thermo_gas(composition, custom_kij), eos)


def design(**changes):
    inputs = {**DESIGN, "eos_method": "gerg2008", "method": "Metot 1: Ortalama Özellikler", **changes}
    return ThermoEngine().calculate_design_performance(inputs)


# Finding 47: sqrt(Cp/Cv P/rho) gave 466.2 m/s and k_s 1.676 at 100 bar, 300 K (HEOS 444.5 and 1.486)
@needs_ccp
@pytest.mark.parametrize("p_bar, t_k", [(100, 300), (200, 253.15)])
def test_ccp_speed_of_sound_is_the_one_of_its_equation(p_bar, t_k):
    ccp, pr = (state({"METHANE": 100}, eos, p_bar, t_k) for eos in ("ccp", "pr"))
    assert ccp.speed_of_sound == pytest.approx(pr.speed_of_sound, rel=0.01)
    assert ccp.k_s == pytest.approx(pr.k_s, rel=0.02)


# Findings 47/48: ccp ran without any kij, Z was 0.3955 where PR gives 0.4639
@needs_ccp
def test_ccp_uses_the_shared_kij_table_and_the_user_values():
    # Unsorted on purpose: each value must reach its own pair, whatever the order of the gas
    gas = {"NITROGEN": 5, "METHANE": 55, "HYDROGENSULFIDE": 5, "CARBONDIOXIDE": 30, "ETHANE": 5}
    for kij in (None, {"METHANE:CARBONDIOXIDE": 0.2}):
        ccp, pr = (state(gas, eos, 100, 253.15, kij) for eos in ("ccp", "pr"))
        assert ccp.Z == pytest.approx(pr.Z, rel=0.005)


# Finding 48: the screen showed 0.000 for pairs the engine calculates with
def test_kij_matrix_on_screen_is_the_one_of_the_engine():
    shown = get_kij_matrix_for_composition(SOUR)
    assert shown["matrix"] == _build_kij_matrix(shown["components"])
    index = {name: i for i, name in enumerate(shown["components"])}
    for a, b, value in (
        ("METHANE", "NITROGEN", 0.031), ("METHANE", "HYDROGENSULFIDE", 0.080), ("ETHANE", "NITROGEN", 0.050),
        ("ETHANE", "HYDROGEN", 0.045), ("PROPANE", "HYDROGENSULFIDE", 0.070), ("NITROGEN", "HYDROGENSULFIDE", 0.170),
    ):
        assert shown["matrix"][index[a]][index[b]] == value
        assert shown["sources"][index[a]][index[b]] == "literature_pr_srk"
    assert not {"METHANE-HYDROGENSULFIDE", "NITROGEN-HYDROGENSULFIDE"} & set(shown["risky_missing_pairs"])
    user = {"CH4-N2": 0.05, "METHANE:ETHANE": float("nan")}
    shown = get_kij_matrix_for_composition(SOUR, user)
    assert shown["matrix"] == _build_kij_matrix(shown["components"], custom_kij=user)


# Finding 48: thermopack and the reference equations ignored the user's kij without a word
@pytest.mark.parametrize("eos, kij, warned", [
    ("gerg2008", {"METHANE:CARBONDIOXIDE": 0.2}, True),
    ("thermopack", {"METHANE:CARBONDIOXIDE": 0.2}, True),
    ("pr", {"METHANE:CARBONDIOXIDE": 0.2}, False),
    ("gerg2008", {}, False),
    ("gerg2008", {"METHANE:HYDROGENSULFIDE": 0.2}, False),  # not in this gas
])
def test_design_warns_when_the_eos_ignores_the_users_kij(eos, kij, warned):
    warnings = design(eos_method=eos, custom_kij=kij)["warnings"]
    assert any("k_ij" in w and eos in w for w in warnings) is warned


# Finding 49: Method 6 returned its first guess (+4.9 % head) when a point failed
def test_method_6_reports_a_failed_point():
    engine = ThermoEngine()
    solve = engine.thermo_solver.get_properties

    def get_properties(p_pa, t_k, gas_obj, eos):
        if p_pa > 45e5:
            raise ValueError("No density solutions")
        return solve(p_pa, t_k, gas_obj, eos)

    engine.thermo_solver.get_properties = get_properties
    with pytest.raises(RuntimeError, match="Metot 6.*No density solutions"):
        engine.method_suite.method_schultz_3exp(40e5, 293.15, 80e5, 0.8, thermo_gas(NG), "gerg2008")


def run(step, method_key, power, converged, eos="coolprop"):
    return {
        "step": step, "status": "success", "method_key": method_key, "requested_eos": eos, "effective_eos": eos,
        "eos": eos, "power_kw": power, "head_kj_kg": power / 100, "t_out_c": 110.0, "method_converged": converged,
    }


# Finding 49: the failed Method 6 run was the reference and the correct Method 5 showed -4.68 %
def test_shootout_reference_has_converged():
    rows, summary = rank_shootout_results([run(1, "schultz_3exp", 23673, False), run(2, "huntington_rk45", 22565, True)])
    assert summary["reference_step"] == 2
    assert rows[0]["step"] == 2 and rows[0]["is_best"] and rows[0]["power_diff_pct"] == 0

    rows, summary = rank_shootout_results([run(1, "schultz_3exp", 23673, False)])
    assert summary["reference_step"] is None and summary["best_step"] is None
    assert rows[0]["power_diff_pct"] is None and not rows[0]["is_best"]


@pytest.fixture(scope="module")
def client():
    return TestClient(legacy_server.app)


# Finding 52: ISO 6976 heating value and root solver choices were dropped by the v1 API
def test_v1_design_uses_heating_value_source_and_solver(client):
    body = {**DESIGN, "eos_model": "gerg2008", "calc_method": "Metot 4: Doğrudan H-S"}

    def post(**changes):
        return client.post("/api/v1/calculations/design", json={**body, **changes})

    kasp, iso = (post(lhv_source=source).json()["results"] for source in ("kasp", "iso6976"))
    expected = design(lhv_source="iso6976")
    assert iso["lhv"] == pytest.approx(expected["lhv"])
    assert iso["lhv"] != pytest.approx(kasp["lhv"], rel=1e-5)
    assert post().json()["results"]["lhv"] == pytest.approx(kasp["lhv"])
    # "benchmark" is the only solver choice that leaves the comparison of the root solvers in the result
    assert post(solver_method="benchmark").json()["results"]["fallback_comparison"]
    assert not post(solver_method="brent").json()["results"]["fallback_comparison"]
    # null means the default
    nulls = post(lhv_source=None, solver_method=None, max_consistency_iter=None).json()
    assert nulls["results"]["lhv"] == pytest.approx(kasp["lhv"])
    assert [nulls["inputs"][key] for key in ("lhv_source", "solver_method", "max_consistency_iter")] == ["kasp", "aj_nr", 20]
    assert post(lhv_source="unknown").status_code == post(solver_method="unknown").status_code == 422


# Item f: the legacy API answered 400 "Hesaplama sırasında bir hata oluştu" for these
@pytest.mark.parametrize("changes, reason", [
    ({"eos_method": "foo"}, "Desteklenmeyen EOS modeli: foo"),
    ({"gas_comp": {"METHANE": -5, "ETHANE": 105}}, "negatif olamaz: METHANE"),
    ({"gas_comp": {"FOO": 100}}, "Desteklenmeyen gaz bileşeni: FOO"),
])
def test_legacy_api_names_the_bad_input(client, monkeypatch, changes, reason):
    monkeypatch.setattr(legacy_server, "API_TOKEN", "test-token")
    response = client.post(
        "/api/calculate/design", json={**DESIGN, "eos_method": "pr", **changes},
        headers={"Authorization": "Bearer test-token"},
    )
    assert response.status_code == 422
    assert reason in response.json()["detail"]


# Item l: Cp(T) (T - Tref) gave +6 % enthalpy and +33 % entropy rise from 32 to 109 °C
@pytest.mark.parametrize("without_thermo", [False, True])
def test_ideal_gas_last_resort_integrates_cp(monkeypatch, without_thermo):
    solver = ThermodynamicSolver()
    gas = thermo_gas({"METHANE": 100})
    if without_thermo:
        monkeypatch.setattr("kasp.core.properties.THERMO_LOADED", False)
    t1, t2, steps = 305.15, 382.15, 200
    low, high = (solver._solve_fallback(40e5, t, gas, "pr", retry_eos=False) for t in (t1, t2))
    dt = (t2 - t1) / steps
    points = [t1 + (i + 0.5) * dt for i in range(steps)]
    if without_thermo:
        cp0 = [solver._solve_fallback(40e5, t, gas, "pr", retry_eos=False).Cp for t in points]
    else:
        cp0 = [CP.PropsSI("CP0MASS", "T", t, "P", 1e5, "Methane") for t in points]
    assert high.H - low.H == pytest.approx(sum(cp * dt for cp in cp0), rel=0.01)
    assert high.S - low.S == pytest.approx(sum(cp * dt / t for cp, t in zip(cp0, points)), rel=0.01)


# 2.md F11: the one-sided derivative gave 43.65 kJ/kg of work where the reference is 44.26
def test_method_5_near_critical_co2():
    engine = ThermoEngine()
    _, head, _, _ = engine.method_suite.method_huntington_rk45(90e5, 330.0, 200e5, 0.78, "CarbonDioxide", "coolprop")
    assert head / 0.78 == pytest.approx(44.26, rel=0.002)


# Fix round 1: a 0.5 K step read liquid density for an inlet 0.2 K above the dew point (+1.75 % work).
# Reference: 1000 RK4 steps on the gas branch of the CoolProp equation, with its analytic expansion coefficient.
def test_method_5_just_above_the_dew_point():
    import CoolProp
    from CoolProp.CoolProp import PropsSI

    p1, p2, eta = 30e5, 60e5, 0.8
    t1 = PropsSI("T", "P", p1, "Q", 1, "CO2") + 0.2
    gas = CoolProp.AbstractState("HEOS", "CO2")
    gas.specify_phase(CoolProp.iphase_gas)

    def slope(p, t):
        gas.update(CoolProp.PT_INPUTS, p, t)
        return (1 / eta - 1 + t * gas.isobaric_expansion_coefficient()) / gas.rhomass() / gas.cpmass()

    t, steps = t1, 1000
    h = (p2 - p1) / steps
    for i in range(steps):
        p = p1 + i * h
        k1 = slope(p, t)
        k2 = slope(p + h / 2, t + h / 2 * k1)
        k3 = slope(p + h / 2, t + h / 2 * k2)
        t += h / 6 * (k1 + 2 * k2 + 2 * k3 + slope(p + h, t + h * k3))

    t2, _, _, history = ThermoEngine().method_suite.method_huntington_rk45(p1, t1, p2, eta, "CarbonDioxide", "coolprop")

    def work(t_out):
        return PropsSI("H", "P", p2, "T", t_out, "CO2") - PropsSI("H", "P", p1, "T", t1, "CO2")

    assert history["converged"]
    assert work(t2) == pytest.approx(work(t), rel=0.001)


# 1.md 9: H2 blends were called rich gas and sent to PR (Z error 4 %), GERG-2008 was never advised
@pytest.mark.parametrize("gas, category", [
    ({"METHANE": 80, "HYDROGEN": 20}, "hydrogen"),
    ({"METHANE": 90, "CARBONDIOXIDE": 10}, "acid"),
    ({"METHANE": 78, "ETHANE": 9, "PROPANE": 8, "BUTANE": 5}, "rich"),
])
def test_eos_advice_names_the_accurate_model(gas, category):
    from kasp.ui.gas_composition_workflow import get_smart_eos_recommendation as desktop_advice

    advice = get_smart_eos_recommendation(gas)
    assert (advice["recommended_eos"], advice["category"]) == ("gerg2008", category)
    assert "GERG-2008" in advice["message"] and "GERG-2008" in desktop_advice(gas)


# 1.md 10: every fallback was called "ideal gaz" although a full EOS had been used
def test_fallback_text_names_the_eos_that_was_used():
    from kasp.ui.design_results_workflow import build_fallback_info_html, build_fallback_summary_lines

    results = {"fallback_used": True, "requested_eos": "coolprop", "effective_eos": "thermopack"}
    for text in (build_fallback_info_html(results), build_fallback_summary_lines(results)[0]):
        assert "thermopack" in text and "deal gaz" not in text
    results["effective_eos"] = "ideal_gas"
    assert "ideal gaz" in build_fallback_info_html(results)


# 1.md 11
def test_dense_liquid_is_not_called_a_healthy_gas():
    solver = ThermodynamicSolver()
    dense = solver.get_properties(500e5, 293.15, thermo_gas({"PROPANE": 100}), "pr")
    assert dense.density > 500
    assert dense.phase != "gas" and dense.raw_props["thermo_health"] != "HEALTHY"
    assert solver.get_properties(80e5, 300, thermo_gas(NG), "pr").phase == "gas"


def test_heat_capacity_cache_is_limited():
    solver = ThermodynamicSolver(max_cache_size=5)
    gas = thermo_gas({"METHANE": 100})
    for i in range(60):
        solver._dispatch(40e5, 300 + i * 0.1, gas, "pr")
    assert len(solver._h_int_cache) <= 2 * 5 + 2


def test_nan_mole_fraction_is_rejected():
    with pytest.raises(Exception, match="sonlu"):
        GasMixtureBuilder.validate_and_normalize({"METHANE": 90, "ETHANE": math.nan})


# Item j
def test_nozzle_area_note_states_its_limit():
    from kasp.integrations.psv.adapter import PSVAdapter

    result = PSVAdapter().calculate({
        "service": "gas", "mass_flow_kgs": 50, "set_pressure_bar": 30, "t_c": 90, "composition": {"PROPANE": 100},
    })
    note = next(w for w in result["warnings"] if "lüle integrali belirledi" in w)
    assert "yoğuşma" in note and "modellenmez" in note


# Item k: the report printed the raw identifiers
def test_report_labels_every_eos():
    from kasp.utils.reporting import ReportGenerator

    name = ReportGenerator._get_eos_display_name
    assert name(None, "ideal_gas") == "İdeal Gaz"
    assert name(None, "gerg2008") == "GERG-2008"


# Item h: a language change blanked the verdict and the efficiencies of the field test
def test_language_change_keeps_the_field_test_results(qapp, monkeypatch):
    from PyQt5.QtWidgets import QLabel, QRadioButton, QWidget

    from kasp.ui.i18n_qt import apply_window_language
    from kasp.ui.performance_workflow import PerformanceResultsPresenter

    language = ["tr"]
    monkeypatch.setattr("kasp.i18n.get_language", lambda: language[0])
    window = QWidget()
    names = ("status", "poly_eff", "isen_eff", "head", "power_gas", "power_shaft", "corrected", "fuel_lbl", "fuel_or_eff")
    for name in names:
        setattr(window, f"perf_res_{name}", QLabel("-", window))
    window.radio_turb_eff = QRadioButton(window)
    window.radio_turb_eff.setChecked(True)
    apply_window_language(window)
    presenter = PerformanceResultsPresenter(window)
    presenter.apply({
        "performance_status": {"status": "Kabul"}, "poly_eff": 81.2, "isen_eff": 79.1, "corrected_power_kw": 5000,
        "uncertainty": {"polytropic_efficiency": {"expanded_uncertainty": 0.012}},
    })
    shown = {name: getattr(window, f"perf_res_{name}").text() for name in names}
    assert shown["poly_eff"] == "%81.20 ± 1.2 puan (k=2)"
    language[0] = "en"
    apply_window_language(window)
    assert window.perf_res_poly_eff.text() == "%81.20 ± 1.2 points (k=2)"
    assert window.perf_res_corrected.text().startswith("Compressor Shaft Power: 5000 kW")
    language[0] = "tr"
    apply_window_language(window)
    assert {name: getattr(window, f"perf_res_{name}").text() for name in names} == shown
    presenter.clear()
    apply_window_language(window)
    assert window.perf_res_poly_eff.text() == "—"


# --- Finding 6.12: air leaving the cooler no warmer than it enters ----------------------

@pytest.mark.parametrize("air_out", [15.0, 10.0])
def test_air_cooler_rejects_air_that_is_not_heated(air_out):
    from kasp.integrations.air_cooler.adapter import AirCoolerAdapter

    with pytest.raises(ValueError, match="Hava çıkış sıcaklığı"):
        AirCoolerAdapter().calculate({
            "composition": {"METHANE": 100}, "mass_flow_kgs": 12, "p_in_bar": 60, "t_in_c": 84, "t_out_c": 45,
            "air_in_c": 15.0, "air_out_c": air_out, "auto_size": False,
        })


# --- New desktop texts exist in English too ---------------------------------------------

def test_new_desktop_texts_are_translated():
    from kasp import i18n
    from kasp.core.properties import ignored_kij_warning
    from kasp.ui.design_results_workflow import build_fallback_info_html
    from kasp.ui.gas_composition_workflow import get_smart_eos_recommendation

    texts = [
        ignored_kij_warning({"METHANE:CARBONDIOXIDE": 0.1}, {"METHANE": 90, "CARBONDIOXIDE": 10}, ["gerg2008"]),
        *(get_smart_eos_recommendation(gas) for gas in (
            {"METHANE": 90, "CARBONDIOXIDE": 10}, {"METHANE": 80, "HYDROGEN": 20}, {"METHANE": 80, "ETHANE": 20})),
        *(build_fallback_info_html({"fallback_used": True, "requested_eos": "coolprop", "effective_eos": eos})
          for eos in ("coolprop", "thermopack", "ideal_gas")),
    ]
    before = i18n.get_language()
    i18n.set_language("en")
    try:
        translated = [i18n.tr(text) for text in texts]
    finally:
        i18n.set_language(before)
    for text in translated:
        assert not set(text) & set("ğışİŞĞ"), text


# --- First PR/SRK calculations of a process, in several threads at once -------------------

# `chemicals` marks its tables as loaded before they are: the other thread failed and the engine changed the EOS.
FIRST_CALCULATIONS = """
import json, sys, threading
from kasp.core.thermo import ThermoEngine

SOURCES = ["kasp", "thermo"] * 4
start, results = threading.Barrier(len(SOURCES)), []

def run(index, source):
    engine = ThermoEngine()
    start.wait()
    result = engine.calculate_design_performance({
        "p_in": 40, "p_in_unit": "bar(a)", "t_in": 20, "t_in_unit": "°C", "p_out": 80, "p_out_unit": "bar(a)",
        "flow": 50, "flow_unit": "kg/s", "poly_eff": 80, "gas_comp": {"METHANE": 90, "ETHANE": 6, "CARBONDIOXIDE": 4},
        "eos_method": "pr" if index % 4 < 2 else "srk", "method": "Metot 1: Ortalama Özellikler", "lhv_source": source,
    })
    results.append([index, result["effective_eos"], result["fallback_used"], result["lhv"]])

threads = [threading.Thread(target=run, args=item) for item in enumerate(SOURCES)]
[t.start() for t in threads]
[t.join() for t in threads]
print("RESULTS" + json.dumps(sorted(results)))
"""


def test_first_calculations_in_several_threads_keep_the_chosen_eos():
    run = subprocess.run([sys.executable, "-c", FIRST_CALCULATIONS], capture_output=True, text=True, timeout=120)
    lines = [line for line in run.stdout.splitlines() if line.startswith("RESULTS")]
    assert lines, run.stderr[-2000:]
    results = json.loads(lines[0][len("RESULTS"):])
    assert [row[1:3] for row in results] == [["pr", False], ["pr", False], ["srk", False], ["srk", False]] * 2
    for source in (0, 1):
        assert len({row[3] for row in results if row[0] % 2 == source}) == 1
