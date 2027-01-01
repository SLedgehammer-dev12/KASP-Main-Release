"""Regression tests for the gas property engine findings of the engine review (29, 30, 31, 35, 45, 46)."""

import json
import subprocess
import sys
import warnings

import pytest

from kasp.core.fallback import EosChain, FallbackTracker
from kasp.core.properties import ThermodynamicSolver
from kasp.core.mixture import GasMixtureBuilder
from kasp.core.thermo import ThermoEngine
from kasp.core.vle import perform_vle_flash
from kasp.services.station_service import calculate_station_process_model

RICH = {
    "METHANE": 80, "ETHANE": 9, "PROPANE": 5, "BUTANE": 1.5,
    "ISOBUTANE": 1, "PENTANE": 0.5, "NITROGEN": 1.5, "CARBONDIOXIDE": 1.5,
}
PIPELINE = {
    "METHANE": 90, "ETHANE": 5, "PROPANE": 2, "BUTANE": 0.5,
    "ISOBUTANE": 0.5, "PENTANE": 0.2, "HEXANE": 0.1, "NITROGEN": 1.7,
}
H2_30 = {"METHANE": 65, "HYDROGEN": 30, "ETHANE": 4, "NITROGEN": 1}


def design(gas, eos, engine=None, **changes):
    inputs = {
        "p_in": 40, "p_in_unit": "bar(a)", "t_in": 20, "t_in_unit": "°C",
        "p_out": 80, "p_out_unit": "bar(a)", "flow": 50, "flow_unit": "kg/s",
        "num_units": 1, "num_stages": 1, "gas_comp": dict(gas), "eos_method": eos,
        "method": "Metot 1: Ortalama Özellikler", "poly_eff": 85, "therm_eff": 35, "mech_eff": 98,
    }
    return (engine or ThermoEngine()).calculate_design_performance({**inputs, **changes})


def field(gas, eos, engine=None):
    return (engine or ThermoEngine()).evaluate_performance({
        "p1_pa": 34.1e5, "t1_k": 31.9 + 273.15, "p2_pa": 78.3e5, "t2_k": 108.6 + 273.15,
        "flow_kgs": 10, "driver_mode": "turb_eff", "driver_val": 35, "gas_comp": gas, "eos_method": eos,
    })


def phase_warnings(result):
    return [w for w in result["warnings"] if "tek fazlı gaz değil" in w]


# Finding 29: an unknown component stopped the whole process inside thermopack
CRASH_SCRIPT = """
import json
from test_engine_review_gas_engine import design
out = {}
for gas in ("NEON", "KRYPTON", "XENON", "NITROGEN", "AIR"):
    for eos in ("thermopack", "gerg2008"):
        result = design({"METHANE": 95, gas: 5}, eos)
        out[f"{gas}/{eos}"] = [result["effective_eos"], result["power_gas_per_unit_kw"]]
    for eos in ("pr", "srk", "neqsim"):
        result = design({"METHANE": 95, gas: 5}, eos)
        out[f"{gas}/{eos}"] = [result["effective_eos"], result["power_gas_per_unit_kw"]]
print("\\nRESULT" + json.dumps(out), flush=True)
"""


def test_components_unknown_to_thermopack_do_not_kill_the_process():
    run = subprocess.run([sys.executable, "-c", CRASH_SCRIPT], capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stdout[-300:] + run.stderr[-300:]
    out = json.loads(run.stdout.split("RESULT")[1].splitlines()[0])
    for gas in ("NEON", "KRYPTON", "XENON"):
        for eos in ("thermopack", "gerg2008"):
            used, power = out[f"{gas}/{eos}"]
            assert used in ("pr", "neqsim")  # NeqSim comes first where Java is installed
            # SRK is already 2.4 % above PR here; this catches a dropped component, not model differences
            assert power == pytest.approx(out[f"{gas}/pr"][1], rel=0.10), out
    if out["NITROGEN/neqsim"][0] == "neqsim":
        powers = {key: round(power) for key, (_, power) in out.items() if key.split("/")[1] in ("pr", "srk", "neqsim")}
        warnings.warn(f"NeqSim against PR and SRK, kW: {powers}")
    # Air is a mixture every engine can solve
    assert out["AIR/thermopack"][0] == "thermopack"
    assert out["AIR/gerg2008"][0] == "gerg2008"
    assert out["AIR/thermopack"][1] == pytest.approx(out["AIR/gerg2008"][1], rel=0.05)


def test_air_becomes_nitrogen_oxygen_argon():
    fractions = GasMixtureBuilder.validate_and_normalize({"METHANE": 95, "NITROGEN": 1, "AIR": 4})
    assert "AIR" not in fractions
    assert sum(fractions.values()) == pytest.approx(1.0)
    assert fractions["NITROGEN"] == pytest.approx(0.01 + 0.04 * 0.7812)
    assert GasMixtureBuilder.calculate_mixture_mw(
        GasMixtureBuilder.validate_and_normalize({"AIR": 100})
    ) == pytest.approx(28.96, abs=0.01)


# Finding 30: Wilson K-values condensed gas that is single phase
def test_intercooler_keeps_single_phase_pipeline_gas_dry():
    result = design(PIPELINE, "gerg2008", p_out=250, num_stages=2, intercooler_t=35)
    assert result["stages"][0]["p_out"] / 1e5 == pytest.approx(100, abs=3)
    assert result["liquid_knockout_total_kg_h"] == 0.0
    assert result["stages"][0]["knockout_method"] == "pr_fugacity"


@pytest.mark.parametrize("t_c, p_bar", [(40, 80), (40, 120), (20, 60)])
def test_rich_gas_is_single_phase_where_heos_says_so(t_c, p_bar):
    flash = perform_vle_flash(p_bar * 1e5, t_c + 273.15, RICH, use_eos_fugacity=True)
    assert flash["is_two_phase"] is False
    assert flash["k_value_method"] == "pr_fugacity"


def test_two_phase_intercooler_still_gives_liquid_and_names_the_method():
    associated = {
        "METHANE": 70, "ETHANE": 12, "PROPANE": 9, "BUTANE": 4,
        "PENTANE": 2, "HEXANE": 1, "NITROGEN": 1, "CARBONDIOXIDE": 1,
    }
    # HEOS: 10.4 mass % at 40 °C, 60 bar; Wilson gave 24.0
    flash = perform_vle_flash(60e5, 313.15, associated, use_eos_fugacity=True)
    assert flash["liquid_mass_flow_kgs"] * 100 == pytest.approx(10.4, abs=1.5)
    result = design(associated, "gerg2008", p_in=20, t_in=60, p_out=180, num_stages=2, intercooler_t=40)
    assert result["liquid_knockout_total_kg_h"] > 1000
    assert result["stages"][1]["mass_flow_kgs"] < 50
    assert any("Knockout" in w and "Peng-Robinson" in w for w in result["warnings"])


def test_water_drops_out_only_above_saturation():
    # Saturation at 30 °C, 60 bar is about 0.08 mol % water
    assert perform_vle_flash(60e5, 303.15, {"METHANE": 99.8, "WATER": 0.2}, use_eos_fugacity=True)["is_two_phase"]
    assert not perform_vle_flash(60e5, 303.15, {"METHANE": 99.96, "WATER": 0.04}, use_eos_fugacity=True)["is_two_phase"]


def test_pr_flash_uses_the_custom_kij():
    gas = {"METHANE": 60, "CARBONDIOXIDE": 40}
    plain = perform_vle_flash(50e5, 215.0, gas, use_eos_fugacity=True)
    custom = perform_vle_flash(50e5, 215.0, gas, use_eos_fugacity=True, custom_kij={"METHANE:CARBONDIOXIDE": 0.0})
    assert plain["vapor_fraction"] != pytest.approx(custom["vapor_fraction"], abs=1e-3)


# Finding 31: "No density solutions" for H2 blends
def test_h2_design_with_coolprop_matches_gerg():
    reference = design(H2_30, "gerg2008")
    for method in ("Metot 1: Ortalama Özellikler", "Metot 4: Doğrudan H-S", "Metot 6: Schultz 3-Üslü"):
        result = design(H2_30, "coolprop", method=method)
        assert result["effective_eos"] == "coolprop"
        assert result["power_gas_per_unit_kw"] == pytest.approx(reference["power_gas_per_unit_kw"], rel=0.003)


def test_coolprop_solves_a_half_hydrogen_gas():
    # CoolProp words the same failure as "One stationary point (not good)" here
    fractions = GasMixtureBuilder.validate_and_normalize({"METHANE": 50, "HYDROGEN": 50})
    solver = ThermodynamicSolver()
    state = solver._solve_coolprop(60e5, 313.15, GasMixtureBuilder.build_coolprop_string(fractions))
    gerg = solver._solve_aga8(60e5, 313.15, GasMixtureBuilder.build_thermo_data(fractions), "gerg2008")
    assert state.density == pytest.approx(gerg.density, rel=0.002)


def test_h2_field_test_uses_one_eos():
    result = field({"METHANE": 80, "HYDROGEN": 20}, "coolprop")
    assert result["poly_eff"] == pytest.approx(88.5, abs=0.3)
    assert result["effective_eos"] == "coolprop"
    assert result["warnings"] == []


def test_field_test_recalculates_everything_when_the_eos_fails_midway(monkeypatch):
    gas = {"METHANE": 80, "HYDROGEN": 20}
    engine = ThermoEngine()
    solve = engine.thermo_solver._solve_coolprop

    def failing(p_pa, t_k, gas_obj):
        if p_pa > 50e5:
            raise ValueError("No density solutions")
        return solve(p_pa, t_k, gas_obj)

    monkeypatch.setattr(engine.thermo_solver, "_solve_coolprop", failing)
    result = field(gas, "coolprop", engine)
    assert result["effective_eos"] == "gerg2008"
    assert result["poly_eff"] == pytest.approx(field(gas, "gerg2008")["poly_eff"], abs=1e-6)
    assert any("'coolprop' kullanılamadı" in w and "gerg2008" in w for w in result["warnings"])


class _NoDensity:
    """AbstractState stand-in whose PT update fails until the gas phase is imposed."""

    def __init__(self, inner):
        self.inner, self.imposed = inner, False

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def specify_phase(self, phase):
        self.imposed = True
        self.inner.specify_phase(phase)

    def update(self, *args):
        if not self.imposed:
            raise ValueError("No density solutions for T, p")
        self.inner.update(*args)


@pytest.mark.parametrize("t_c, imposed", [(60, True), (0, False)])
def test_gas_phase_is_never_imposed_on_a_two_phase_state(monkeypatch, t_c, imposed):
    # Rich gas at 40 bar: single phase at 60 °C, two-phase at 0 °C
    solver = ThermodynamicSolver()
    text = GasMixtureBuilder.build_coolprop_string(GasMixtureBuilder.validate_and_normalize(RICH))
    fake = _NoDensity(solver._get_coolprop_abstract_state(text))
    monkeypatch.setattr(solver, "_get_coolprop_abstract_state", lambda _text: fake)
    if imposed:
        state = solver._solve_coolprop(40e5, t_c + 273.15, text)
        assert state.phase == "gas"
        assert state.raw_props["gas_phase_imposed"] is True
    else:
        # The error reaches the EOS chain, which reports the replacement
        with pytest.raises(ValueError):
            solver._solve_coolprop(40e5, t_c + 273.15, text)
    assert fake.imposed is imposed


def test_gerg_comes_before_the_cubic_equations():
    for gas in ({"METHANE": 100.0}, {"METHANE": 80.0, "HYDROGENSULFIDE": 5.0, "CARBONDIOXIDE": 15.0}):
        order = EosChain(FallbackTracker(), None, raw_composition=gas)._build_fallback_chain("coolprop")
        assert order.index("gerg2008") < min(order.index(eos) for eos in ("thermopack", "pr", "srk"))


# Finding 35: every NeqSim composition had the same cache key
def test_neqsim_composition_is_part_of_the_cache_key(monkeypatch):
    solver = ThermodynamicSolver()

    def fake_neqsim(p_pa, t_k, gas):
        fractions = solver._parse_composition_from_gas_obj(gas)
        return solver._solve_thermo_eos(p_pa, t_k, GasMixtureBuilder.build_thermo_data(fractions), "pr")

    monkeypatch.setattr(solver, "_solve_neqsim", fake_neqsim)
    pure = solver.get_properties(40e5, 293.15, GasMixtureBuilder.build_neqsim_input({"METHANE": 1.0}), "neqsim")
    sour = solver.get_properties(
        40e5, 293.15,
        GasMixtureBuilder.build_neqsim_input({"METHANE": 0.85, "CARBONDIOXIDE": 0.10, "HYDROGENSULFIDE": 0.05}),
        "neqsim",
    )
    assert pure.MW == pytest.approx(16.04, abs=0.01)
    assert sour.MW == pytest.approx(19.74, abs=0.01)


# Finding 45: only CoolProp noticed a two-phase suction, and nobody warned
def test_two_phase_suction_warns_with_any_eos():
    result = design(RICH, "gerg2008", t_in=0)
    assert any("Kompresör emişi (40.0 bar(a), 0.0 °C)" in w for w in phase_warnings(result))
    assert result["inlet_properties"]["phase"] == "two-phase"
    assert result["inlet_properties"]["thermo_health"] == "CRITICAL"
    assert result["outlet_properties"]["phase"] == "gas"


@pytest.mark.parametrize("gas", [PIPELINE, {"METHANE": 85, "ETHANE": 7, "PROPANE": 4, "NITROGEN": 2, "CARBONDIOXIDE": 2}])
def test_ordinary_gas_gets_no_phase_warning(gas):
    result = design(gas, "gerg2008", num_stages=2, p_out=120)
    assert phase_warnings(result) == []
    assert result["inlet_properties"]["phase"] == "gas"


def test_station_warns_about_liquid_after_the_gas_cooler():
    wet = {"METHANE": 99.5, "WATER": 0.5}
    station = calculate_station_process_model(
        {"p_in": 25, "p_out": 75, "t_in": 45, "flow": 50, "flow_unit": "kg/s", "gas_comp": wet, "eos_model": "gerg2008"}
    )
    assert any("Gaz soğutucu çıkışı" in w for w in phase_warnings(station))
    dry = calculate_station_process_model({"eos_model": "gerg2008"})
    assert phase_warnings(dry) == []


# Finding 46: pyaga8's PanicException is not an Exception, so no fallback ran
@pytest.mark.parametrize("method", ["Metot 1: Ortalama Özellikler", "Metot 4: Doğrudan H-S"])
def test_aga8_failure_falls_back(method):
    with pytest.raises(ValueError):
        ThermodynamicSolver()._solve_aga8(20e5, 293.15, GasMixtureBuilder.build_thermo_data({"PROPANE": 1.0}))
    result = design({"PROPANE": 100}, "aga8", p_in=20, p_out=50, method=method)
    assert result["effective_eos"] != "aga8"
    assert any("'aga8' kullanılamadı" in w for w in result["warnings"])
    assert phase_warnings(result)


# Fix round 1. Associated gas with water: water and hydrocarbon liquid leave together
ASSOCIATED = {
    "METHANE": 70, "ETHANE": 12, "PROPANE": 9, "BUTANE": 4,
    "PENTANE": 2, "HEXANE": 1, "NITROGEN": 1, "CARBONDIOXIDE": 1,
}


# Expected liquid: three-phase split with thermopack PR fugacities and the engine's kij
@pytest.mark.parametrize("water, t_c, p_bar, liquid_pct", [(0.5, 10, 60, 28.52), (1.0, 30, 60, 16.04)])
def test_wet_rich_gas_also_drops_its_hydrocarbon_liquid(water, t_c, p_bar, liquid_pct):
    state = (p_bar * 1e5, t_c + 273.15)
    flash = perform_vle_flash(*state, {**ASSOCIATED, "WATER": water}, use_eos_fugacity=True)
    assert flash["liquid_mass_flow_kgs"] * 100 == pytest.approx(liquid_pct, abs=0.5)
    assert flash["liquid_composition"]["WATER"] > 1
    assert flash["liquid_composition"]["HEXANE"] > 1
    assert sum(flash["liquid_composition"].values()) == pytest.approx(100, abs=1e-3)
    assert flash["vapor_mass_flow_kgs"] + flash["liquid_mass_flow_kgs"] == pytest.approx(1.0)
    assert flash["vapor_fraction"] + flash["liquid_fraction"] == pytest.approx(1.0)
    no_flow = perform_vle_flash(*state, {**ASSOCIATED, "WATER": water}, 0.0, use_eos_fugacity=True)
    assert no_flow["liquid_mw"] == pytest.approx(flash["liquid_mw"])
    again = perform_vle_flash(*state, flash["vapor_composition"], use_eos_fugacity=True)
    assert again["liquid_mass_flow_kgs"] < 1e-4


def test_wet_associated_gas_design_reports_the_hydrocarbon_knockout():
    case = {"p_in": 20, "t_in": 60, "p_out": 180, "num_stages": 2, "intercooler_t": 10}
    dry = design(ASSOCIATED, "gerg2008", **case)
    wet = design({**ASSOCIATED, "WATER": 0.5}, "gerg2008", **case)
    assert dry["liquid_knockout_total_kg_h"] > 50000
    assert wet["liquid_knockout_total_kg_h"] == pytest.approx(dry["liquid_knockout_total_kg_h"], rel=0.03)


def test_flash_converges_close_to_the_critical_point():
    # 200 plain substitutions stopped at 0.229
    flash = perform_vle_flash(116e5, 4 + 273.15, ASSOCIATED, use_eos_fugacity=True)
    assert flash["vapor_fraction"] == pytest.approx(0.598, abs=1e-3)


def engine_with_broken_eos(broken, above_bar):
    """Engine whose listed EOS fail above the given pressure (bar)."""
    engine = ThermoEngine()
    solve = engine.thermo_solver._dispatch

    def dispatch(p_pa, t_k, gas_obj, eos):
        if eos in broken and p_pa > above_bar * 1e5:
            raise ValueError("No density solutions")
        return solve(p_pa, t_k, gas_obj, eos)

    engine.thermo_solver._dispatch = dispatch
    return engine


LEAN = {"METHANE": 95, "ETHANE": 3, "PROPANE": 0.5, "NITROGEN": 1, "CARBONDIOXIDE": 0.5}
METHODS = [
    "Metot 1: Ortalama Özellikler", "Metot 2: Uç Nokta", "Metot 3: Artımlı Basınç",
    "Metot 4: Doğrudan H-S", "Metot 5: Huntington-RK45", "Metot 6: Schultz 3-Üslü",
]


@pytest.mark.parametrize("method", METHODS)
def test_stage_restarts_until_an_eos_works(method):
    engine = engine_with_broken_eos(("gerg2008", "thermopack", "neqsim", "pr"), 70)
    result = design(LEAN, "gerg2008", engine=engine, method=method)
    assert result["effective_eos"] == "srk"
    assert result["power_gas_per_unit_kw"] == pytest.approx(design(LEAN, "srk", method=method)["power_gas_per_unit_kw"], rel=1e-6)
    assert "fallback_from_method" not in result["stages"][0]["method_history"]
    # The 999 residual belongs to the discarded attempts
    assert not [w for w in result["warnings"] if "yakınsamadı" in w]


EVERY_EOS = ("gerg2008", "thermopack", "neqsim", "pr", "srk", "aga8", "coolprop")


def test_result_says_ideal_gas_when_every_eos_fails():
    result = design(LEAN, "gerg2008", engine=engine_with_broken_eos(EVERY_EOS, 70))
    assert result["effective_eos"] == "ideal_gas"
    assert any("'ideal_gas' ile yapıldı" in w for w in result["warnings"])
    # The inlet must be ideal gas too, although every EOS still works there
    ideal = design(LEAN, "gerg2008", engine=engine_with_broken_eos(EVERY_EOS, 0))
    assert result["power_gas_per_unit_kw"] == pytest.approx(ideal["power_gas_per_unit_kw"])


def test_field_test_on_ideal_gas_does_not_mix_in_a_real_gas_inlet():
    result, ideal = (field(LEAN, "gerg2008", engine_with_broken_eos(EVERY_EOS, bar)) for bar in (70, 0))
    assert result["effective_eos"] == ideal["effective_eos"] == "ideal_gas"
    assert result["poly_eff"] == pytest.approx(ideal["poly_eff"])


def test_water_leaves_before_the_hydrocarbon_split():
    # Dense phase: only the water condenses. The hydrocarbon split first gave 35 % liquid.
    flash = perform_vle_flash(120e5, 5 + 273.15, {**ASSOCIATED, "WATER": 1.0}, use_eos_fugacity=True)
    assert flash["liquid_mass_flow_kgs"] * 100 == pytest.approx(0.72, abs=0.05)


def test_warning_names_the_eos_of_each_stage():
    engine = engine_with_broken_eos(("gerg2008",), 90)
    result = design(LEAN, "gerg2008", engine=engine, p_out=160, num_stages=2, intercooler_t=35)
    assert [stage["eos"] for stage in result["stages"]] == ["gerg2008", "thermopack"]
    assert any("Kademe 1: gerg2008, Kademe 2: thermopack" in w for w in result["warnings"])


def test_field_test_drops_the_residual_of_a_discarded_attempt():
    engine = ThermoEngine()
    solve = engine.thermo_solver._dispatch

    def dispatch(p_pa, t_k, gas_obj, eos):
        if eos == "gerg2008" and p_pa > 70e5 and t_k < 381:
            raise ValueError("No density solutions")
        return solve(p_pa, t_k, gas_obj, eos)

    engine.thermo_solver._dispatch = dispatch
    result = field(LEAN, "gerg2008", engine)
    assert result["effective_eos"] == "thermopack"
    assert not [w for w in result["warnings"] if "yakınsamadı" in w]


def test_cooler_duty_never_mixes_two_eos(monkeypatch):
    inputs = {"p_in": 25, "p_out": 75, "t_in": 25, "flow": 50, "flow_unit": "kg/s", "eos_model": "gerg2008"}
    expected = calculate_station_process_model(dict(inputs))["station_summary"]["cooler_heat_duty_mw"]
    solve = ThermodynamicSolver._dispatch

    def dispatch(self, p_pa, t_k, gas_obj, eos):
        if eos == "gerg2008" and 73e5 < p_pa < 74.8e5:  # cooler outlet only
            raise ValueError("No density solutions")
        return solve(self, p_pa, t_k, gas_obj, eos)

    monkeypatch.setattr(ThermodynamicSolver, "_dispatch", dispatch)
    result = calculate_station_process_model(dict(inputs))
    assert result["station_summary"]["cooler_heat_duty_mw"] == pytest.approx(expected, rel=0.05)
    assert any("Hava Soğutucu" in w and "'gerg2008' kullanılamadı" in w for w in result["warnings"])


def test_station_reports_the_hydrocarbon_liquid_of_a_wet_rich_gas():
    result = calculate_station_process_model({
        "p_in": 30, "p_out": 60.4, "t_in": 60, "flow": 50, "flow_unit": "kg/s", "eos_model": "gerg2008",
        "gas_comp": {**ASSOCIATED, "WATER": 1.0}, "cooler_max_outlet_temp_c": 30, "ambient_temp": 10,
    })
    warning = next(w for w in result["warnings"] if "Gaz soğutucu çıkışı" in w)
    liquid_pct = float(warning.split("yaklaşık %")[1].split()[0])
    assert liquid_pct > 10  # water alone is 0.66 %
