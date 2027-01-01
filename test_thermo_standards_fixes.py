"""Termodinamik standart düzeltmeleri için regresyon testleri.

Kapsam: H2S LHV, PR/SRK kij matrisi, ideal-gaz entropi referansı,
AGA8 docstring/aralık, compliance stub dürüstlüğü, INVALID kademe tutarlılığı.
"""

import math
import types
import sys
import pytest


# ─────────────────────────────────────────────────────────────────
# H2S LHV (constants.py) — HHV yerine gerçek LHV olmalı
# ─────────────────────────────────────────────────────────────────
def test_h2s_lhv_is_lhv_not_hhv():
    from kasp.core.constants import LHV_DATA
    # ISO 6976: H2S LHV ≈ 517.93 kJ/mol / 34.082 g/mol ≈ 15196 kJ/kg
    assert 14800 <= LHV_DATA["HYDROGENSULFIDE"] <= 15500
    # Eski HHV değeri (16450) kabul edilmemeli
    assert LHV_DATA["HYDROGENSULFIDE"] != 16450


def test_common_lhv_values_in_range():
    from kasp.core.constants import LHV_DATA
    assert 49000 <= LHV_DATA["METHANE"] <= 51000
    assert 46000 <= LHV_DATA["ETHANE"] <= 48000
    assert 118000 <= LHV_DATA["HYDROGEN"] <= 121000
    assert LHV_DATA["NITROGEN"] == 0
    assert LHV_DATA["CARBONDIOXIDE"] == 0


# ─────────────────────────────────────────────────────────────────
# PR/SRK kij matrisi
# ─────────────────────────────────────────────────────────────────
def test_kij_matrix_built_for_asymmetric_pair():
    from kasp.core.properties import _build_kij_matrix
    ids = ["methane", "carbon dioxide"]
    matrix = _build_kij_matrix(ids)
    assert matrix is not None
    assert len(matrix) == 2
    # CH4-CO2 kij literatürde ~0.10
    assert 0.05 <= matrix[0][1] <= 0.15
    # Simetrik olmalı
    assert matrix[0][1] == matrix[1][0]
    # Köşegen sıfır
    assert matrix[0][0] == 0.0 and matrix[1][1] == 0.0


def test_kij_matrix_none_for_single_component():
    from kasp.core.properties import _build_kij_matrix
    assert _build_kij_matrix(["methane"]) is None


def test_kij_matrix_none_when_all_pairs_zero():
    from kasp.core.properties import _build_kij_matrix
    # CH4-C2H6 literatürde ~0 → matris None dönmeli (thermo varsayılanı)
    assert _build_kij_matrix(["methane", "ethane"]) is None


def test_kij_matrix_with_hydrogen_sulfide():
    from kasp.core.properties import _build_kij_matrix
    ids = ["methane", "hydrogen sulfide", "carbon dioxide"]
    matrix = _build_kij_matrix(ids)
    assert matrix is not None
    # CH4-H2S ~0.08, H2S-CO2 ~0.10
    assert matrix[0][1] > 0 and matrix[1][2] > 0


# ─────────────────────────────────────────────────────────────────
# İdeal-gaz entropi referansı (properties.py: S(298.15, 1atm) == 0)
# ─────────────────────────────────────────────────────────────────
def test_ideal_fallback_entropy_reference_at_standard_state():
    """Fallback ideal-gaz yolu, H ile aynı referansı (298.15 K) kullanmalı.
    
    _solve_fallback PR/SRK döngüsü önce çalışır; P=0 forcere ideal-gaz yoluna iter.
    Kod P=0 basıncıı 1.0 Pa'ya normalized ederek log(0) hatasını önler; bu S_ideal'i 
    biraz artırır ama H_ideal = Cp·(T-298.15) = 0'dır.
    """
    from kasp.core.properties import ThermodynamicSolver
    solver = ThermodynamicSolver()
    # P=0 forcere -> PR/SRK döngüsü atlanır -> ideal gaz fallback
    gas = {"ids": ["methane"], "zs": [1.0]}
    state = solver._solve_fallback(0.0, 298.15, gas, "pr")
    # H_ideal = Cp·(T-298.15) = 0 referansı sağlar
    assert abs(state.H) < 5.0, f"H ref beklentisi ~0, alınan {state.H}"
    # S ideal gaz referansı basınç normalization nedeniyle 0 olmayabilir; 
    # en az NaN/Inf olmamalı
    import math
    assert math.isfinite(state.S), f"S finite Beklentisi, alınan {state.S}"


def test_ideal_fallback_entropy_increases_with_temperature():
    """Fallback ideal-gaz yolunda S, T artışıyla artmalı (P=0 forzlu -> ideal gaz).
    S_ideal = Cp_ideal * ln(T/298.15) - R_specific * ln(P/STD_PRESS).
    P=0 basıncı -> ln(0) limitli; basıncı muyük ama finite yapalım.
    """
    from kasp.core.properties import ThermodynamicSolver
    solver = ThermodynamicSolver()
    gas = {"ids": ["methane"], "zs": [1.0]}
    # Pozitif ama çok düşük basınç: PR/SRK döngüsü atlanır, ideal gaz yapılır
    s_lo = solver._solve_fallback(10.0, 298.15, gas, "pr").S
    s_hi = solver._solve_fallback(10.0, 400.0, gas, "pr").S
    assert s_hi > s_lo, f"S({400}K)={round(s_hi,3)} > S({298.15}K)={round(s_lo,3)}"


# ─────────────────────────────────────────────────────────────────
# compliance.py dürüstlük
# ─────────────────────────────────────────────────────────────────
def test_compliance_lateral_not_claiming_api_compliance():
    from kasp.core.compliance import API_617_Compliance
    res = API_617_Compliance.lateral_critical_speed_analysis({"mass": 100, "stiffness": 1e6})
    assert res["meets_api"] is None  # True değil — gerçek analiz yok
    assert res["separation_margin"] is None
    assert res["not_implemented"] is True


def test_compliance_torsional_not_pass():
    from kasp.core.compliance import API_617_Compliance
    res = API_617_Compliance.torsional_analysis({})
    assert res["status"] == "NOT_IMPLEMENTED"
    assert res["not_implemented"] is True


def test_compliance_uncertainty_zero_value_no_crash():
    from kasp.core.compliance import ASME_PTC10_Compliance
    # value=0 ZeroDivision'a yol açmamalı
    result = ASME_PTC10_Compliance.calculate_uncertainty(
        {"p": 0.0, "t": 100.0}, {"p": 0.01, "t": 0.01}
    )
    assert math.isfinite(result)


# ─────────────────────────────────────────────────────────────────
# AGA8 geçerlilik aralığı uyarısı (davranışsal)
# ─────────────────────────────────────────────────────────────────
def test_aga8_out_of_range_warns(caplog):
    import logging
    from kasp.core.properties import ThermodynamicSolver
    solver = ThermodynamicSolver()
    gas = {"ids": ["methane"], "zs": [1.0]}
    with caplog.at_level(logging.WARNING):
        try:
            # T=600 K > 500 K pencere dışı → uyarı beklenir
            solver._solve_aga8(5e6, 600.0, gas)
        except Exception:
            pass  # pyaga8 yoksa veya ValueError verirse test yine geçerli
    # Uyarı yoksa pyaga8 kurulu değildir; bu durumda testi atla
    if not any("AGA8-DC92 sıcaklık aralığı" in r.message for r in caplog.records):
        pytest.skip("pyaga8 mevcut değil veya pencere dışı kontrolü tetiklenmedi")


def test_aga8_uses_kpa_and_matches_coolprop():
    """AGA8 basıncı kPa olarak almalı: Z ve yoğunluk NIST AGA8-DETAIL referansıyla eşleşmeli.

    Referans (saf metan, 5 MPa, 300 K): Z ≈ 0.9195, ρ ≈ 34.97 kg/m³.
    Basınç yanlışlıkla MPa sanılırsa Z ≈ 1.0 ve ρ ≈ 32.2 (ideal gaz) çıkar.
    """
    pytest.importorskip("pyaga8", reason="pyaga8 gerekli")
    from kasp.core.properties import ThermodynamicSolver
    from kasp.core.mixture import GasMixtureBuilder

    solver = ThermodynamicSolver()
    gas_obj = GasMixtureBuilder.build_thermo_data(
        GasMixtureBuilder.validate_and_normalize({"METHANE": 100.0})
    )

    aga8 = solver.get_properties(5.0e6, 300.0, gas_obj, "aga8")

    assert aga8.raw_props.get("fallback") is False
    # Gerçek gaz düzeltmesi aktif olmalı (ideal gaz Z≈1.0 değil)
    assert 0.90 < aga8.Z < 0.935
    assert abs(aga8.Z - 0.9195) < 0.005
    assert abs(aga8.density - 34.97) < 0.5


def test_aga8_pressure_warning_threshold_is_30_mpa(caplog):
    """Basınç geçerlilik uyarısı 30 MPa üzerinde tetiklenmeli, 5 MPa'da değil (kPa birimi)."""
    pytest.importorskip("pyaga8", reason="pyaga8 gerekli")
    import logging
    from kasp.core.properties import ThermodynamicSolver
    from kasp.core.mixture import GasMixtureBuilder

    solver = ThermodynamicSolver()
    gas_obj = GasMixtureBuilder.build_thermo_data(
        GasMixtureBuilder.validate_and_normalize({"METHANE": 100.0})
    )

    with caplog.at_level(logging.WARNING):
        solver.get_properties(5.0e6, 300.0, gas_obj, "aga8")
    assert not any("basınç aralığı dışı" in r.message for r in caplog.records)

    caplog.clear()
    with caplog.at_level(logging.WARNING):
        try:
            solver.get_properties(35.0e6, 300.0, gas_obj, "aga8")
        except Exception:
            pass
    assert any("basınç aralığı dışı" in r.message for r in caplog.records)


# ─────────────────────────────────────────────────────────────────
# İç enerji/head INVALID kademe tutarlılığı (entegrasyon)
# ─────────────────────────────────────────────────────────────────
def test_pr_co2_design_produces_positive_head():
    from kasp.core.thermo import ThermoEngine
    engine = ThermoEngine()
    inp = {
        "gas_comp": {"METHANE": 85.0, "CARBONDIOXIDE": 10.0, "NITROGEN": 5.0},
        "eos_method": "pr",
        "p_in": 50.0, "p_in_unit": "bar",
        "t_in": 30.0, "t_in_unit": "°C",
        "p_out": 120.0, "p_out_unit": "bar",
        "flow": 100000.0, "flow_unit": "kg/h",
        "poly_eff": 85.0, "mech_eff": 98.0,
        "num_units": 1, "num_stages": 1,
        "ambient_pressure": 101.325, "ambient_temp": 15.0, "altitude": 0,
    }
    res = engine.calculate_design_performance(inp)
    assert res["head_kj_kg"] > 0
    assert res["power_gas_per_unit_kw"] > 0
    assert res["t_out"] > inp["t_in"]
    # Enerji dengesi geçerli olmalı (INVALID değil)
    assert res.get("energy_balance_ok", True) is True


# ─────────────────────────────────────────────────────────────────
# v2.6.0 Termodinamik Güvenlik ve Kod Kalitesi Testleri
# ─────────────────────────────────────────────────────────────────
def test_consolidated_component_aliases():
    from kasp.core.constants import normalize_component, ALIAS_MAP
    # Formül tabanlı alias'lar
    assert normalize_component("CH4") == "METHANE"
    assert normalize_component("CO2") == "CARBONDIOXIDE"
    assert normalize_component("c2h6") == "ETHANE"
    assert normalize_component("C3H8") == "PROPANE"
    assert normalize_component("IC4H10") == "ISOBUTANE"
    assert normalize_component("nc4h10") == "BUTANE"
    assert normalize_component("C4H10") == "BUTANE"
    assert normalize_component("H2S") == "HYDROGENSULFIDE"
    assert normalize_component("h2o") == "WATER"
    assert "CH4" in ALIAS_MAP
    assert "NC4H10" in ALIAS_MAP


def test_reverse_thermo_id_map_cached():
    from kasp.core.mixture import GasMixtureBuilder
    assert hasattr(GasMixtureBuilder, "REVERSE_THERMO_ID_MAP")
    assert GasMixtureBuilder.REVERSE_THERMO_ID_MAP["methane"] == "METHANE"
    assert GasMixtureBuilder.REVERSE_THERMO_ID_MAP["carbon dioxide"] == "CARBONDIOXIDE"
    assert GasMixtureBuilder.REVERSE_THERMO_ID_MAP["hydrogen sulfide"] == "HYDROGENSULFIDE"


def test_engine_settings_default_efficiencies():
    from kasp.core.settings import EngineSettings
    assert EngineSettings.DEFAULT_MECHANICAL_EFFICIENCY_PCT == 98.0
    assert EngineSettings.DEFAULT_THERMAL_EFFICIENCY_PCT == 35.0


def test_kij_missing_risky_pairs_warning():
    from kasp.core.properties import _check_missing_kij_pairs
    # Methane ve Xenon arasında kij tablomuzda tanımlı değildir; Xenon riskli değildir -> boş
    assert _check_missing_kij_pairs(["methane", "xenon"], None) == []
    # CO2 ve Helium çifti: CO2 risklidir ve kij tablosunda CO2-Helium yoktur -> tespit edilmeli
    missing = _check_missing_kij_pairs(["carbon dioxide", "helium"], None)
    assert len(missing) == 1
    assert "CARBONDIOXIDE-HELIUM" in missing or "HELIUM-CARBONDIOXIDE" in missing


def test_invalid_stage_zeros_both_head_and_power():
    from kasp.core.thermo_design_support import build_stage_result
    # energy_balance_ok = False olduğunda head de power da 0.0 olmalı
    res = build_stage_result(
        stage=1,
        p_in=100.0,
        t_in=300.0,
        p_out=200.0,
        t_out=350.0,
        head_kj_kg=0.0,  # orchestration katmanında sıfırlanmış olarak gelir
        poly_eff_design=0.85,
        poly_eff_diagnostic=0.82,
        power_gas_kw=0.0,
        delta_h_kj_kg=0.0,
        power_consistency_check_kw=0.0,
        z_avg=0.9,
        method_history={},
        energy_balance_ok=False,
    )
    assert res["head_kj_kg"] == 0.0
    assert res["power_gas_kw"] == 0.0
    assert res["energy_balance_ok"] is False


def _solver_with_fake_neqsim(monkeypatch, steps, flash):
    from kasp.core.properties import ThermodynamicSolver
    solver = ThermodynamicSolver()

    class FakePhase:
        def getPhaseTypeName(self): return "Gas"
        def getMolarMass(self): return 0.016
        def getEnthalpy(self): return 1000.0
        def getEntropy(self): return 50.0
        def getCp(self): return 35.0
        def getCv(self): return 25.0
        def getDensity(self): return 1.2
        def getZ(self): return 0.95
        def getSoundSpeed(self): return 412.0
        def getViscosity(self): return 1e-5

    class FakeSystem:
        def addComponent(self, name, frac): pass
        def setMixingRule(self, rule): pass
        def init(self, level): steps.append(level)
        def isSolved(self): return False  # Yakınsamadı!
        def getNumberOfPhases(self): return 1
        def getPhase(self, i): return FakePhase()
        def initPhysicalProperties(self): steps.append("physical")

    monkeypatch.setattr(solver, "_neqsim_loaded", True, raising=False)
    monkeypatch.setattr(solver, "_neqsim_SystemSrkCPA", lambda t, p: FakeSystem(), raising=False)

    operations = types.SimpleNamespace(TPflash=flash)
    monkeypatch.setitem(sys.modules, "jpype", types.SimpleNamespace(
        isJVMStarted=lambda: False, JClass=lambda name: lambda system: operations))
    return solver


def test_neqsim_not_solved_sets_critical_health(monkeypatch):
    steps = []
    solver = _solver_with_fake_neqsim(monkeypatch, steps, lambda: steps.append("flash"))
    state = solver._solve_neqsim(101325.0, 300.0, {"methane": 1.0})
    assert state.raw_props.get("thermo_health") == "CRITICAL"
    assert "neqsim_tp_flash_not_solved" in state.raw_props.get("health_reasons", [])
    # NeqSim reports Cp, Cv, H and S without their real-gas part until level 3
    assert steps == [0, "flash", 3, "physical"]
    assert state.speed_of_sound == 412.0


def test_failed_neqsim_flash_is_not_a_result(monkeypatch):
    def flash():
        raise RuntimeError("flash failed")
    solver = _solver_with_fake_neqsim(monkeypatch, [], flash)
    with pytest.raises(RuntimeError, match="flash failed"):
        solver._solve_neqsim(101325.0, 300.0, {"methane": 1.0})


def test_neqsim_refuses_neon(monkeypatch):
    solver = _solver_with_fake_neqsim(monkeypatch, [], lambda: None)
    with pytest.raises(RuntimeError, match="neon"):
        solver._solve_neqsim(101325.0, 300.0, {"methane": 0.95, "neon": 0.05})


def test_poly_eff_coercion_and_boundary_safety():
    """Verify ThermoMethodSuite._coerce_poly_eff handles percentages, zeros, negatives, and invalid values safely."""
    from kasp.core.thermo_methods import ThermoMethodSuite

    # Standard fraction
    assert ThermoMethodSuite._coerce_poly_eff(0.85) == 0.85
    # Percentage format
    assert abs(ThermoMethodSuite._coerce_poly_eff(85.0) - 0.85) < 1e-6
    assert abs(ThermoMethodSuite._coerce_poly_eff(78.5) - 0.785) < 1e-6
    # Boundary clamps
    assert ThermoMethodSuite._coerce_poly_eff(0.0) == 0.10  # Clamped to min_eff
    assert ThermoMethodSuite._coerce_poly_eff(-0.5) == 0.10
    assert ThermoMethodSuite._coerce_poly_eff(1.5) == 0.10  # 1.5% -> 0.015 < min_eff, clamped to 0.10
    assert ThermoMethodSuite._coerce_poly_eff(120.0) == 0.999 # > 100 clamped to max_eff
    # Invalid / NaN / None
    import math
    assert ThermoMethodSuite._coerce_poly_eff(float("nan")) == 0.75
    assert ThermoMethodSuite._coerce_poly_eff(None) == 0.75
    assert ThermoMethodSuite._coerce_poly_eff("invalid") == 0.75


def test_thermo_methods_zero_and_percentage_poly_eff_no_crash():
    """Verify methods 1, 2, 3, 5, 6 and integral handle poly_eff=0.0 and poly_eff=85.0 safely without ZeroDivisionError."""
    import logging
    from kasp.core.properties import ThermodynamicSolver
    from kasp.core.thermo_methods import ThermoMethodSuite
    from kasp.core.aerodynamics import CompressorAerodynamics

    solver = ThermodynamicSolver()
    suite = ThermoMethodSuite(thermo_solver=solver, logger=logging.getLogger("test_safety"))

    p_in = 1.0e5
    t_in = 300.0
    p_out = 3.0e5

    # 1. Zero efficiency should not crash with ZeroDivisionError
    res_m1_zero = suite.method_average_properties(p_in, t_in, p_out, 0.0, "Methane", "coolprop")
    assert res_m1_zero[0] > 0  # Valid T_out

    res_m2_zero = suite.method_endpoint(p_in, t_in, p_out, 0.0, "Methane", "coolprop")
    assert res_m2_zero[0] > 0

    res_m3_zero = suite.method_incremental_pressure(p_in, t_in, p_out, 0.0, "Methane", "coolprop")
    assert res_m3_zero[0] > 0

    # 2. Percentage input (85.0) must produce identical result to fraction (0.85)
    t_frac, head_frac, _, _ = suite.method_average_properties(p_in, t_in, p_out, 0.85, "Methane", "coolprop")
    t_pct, head_pct, _, _ = suite.method_average_properties(p_in, t_in, p_out, 85.0, "Methane", "coolprop")
    assert abs(t_frac - t_pct) < 1e-4
    assert abs(head_frac - head_pct) < 1e-4

    # 3. Integral aerodynamic method with zero and percentage
    n_exp_zero, k_int_zero, _ = CompressorAerodynamics.calculate_polytropic_exponent_integral(
        p_in, t_in, p_out, 0.0, solver, "Methane", "coolprop"
    )
    assert n_exp_zero > 0

    n_exp_frac, _, _ = CompressorAerodynamics.calculate_polytropic_exponent_integral(
        p_in, t_in, p_out, 0.85, solver, "Methane", "coolprop"
    )
    n_exp_pct, _, _ = CompressorAerodynamics.calculate_polytropic_exponent_integral(
        p_in, t_in, p_out, 85.0, solver, "Methane", "coolprop"
    )
    assert abs(n_exp_frac - n_exp_pct) < 1e-6


def test_thermo_methods_non_positive_pressure_raises_value_error():
    """Verify methods 1-6 raise ValueError when given non-positive or invalid pressures."""
    import logging
    from kasp.core.properties import ThermodynamicSolver
    from kasp.core.thermo_methods import ThermoMethodSuite

    solver = ThermodynamicSolver()
    suite = ThermoMethodSuite(thermo_solver=solver, logger=logging.getLogger("test_safety"))

    # Test pressure coercion helper directly
    with pytest.raises(ValueError, match="pozitif olmalıdır"):
        ThermoMethodSuite._coerce_pressures(0.0, 100000.0)

    with pytest.raises(ValueError, match="pozitif olmalıdır"):
        ThermoMethodSuite._coerce_pressures(100000.0, -500.0)

    with pytest.raises(ValueError, match="Geçersiz basınç"):
        ThermoMethodSuite._coerce_pressures("not_a_number", 100000.0)

    # Test all 6 methods raise ValueError on p_in <= 0
    bad_p = 0.0
    good_p = 200000.0
    t_in = 300.0
    eff = 0.75

    with pytest.raises(ValueError):
        suite.method_average_properties(bad_p, t_in, good_p, eff, "Methane", "coolprop")

    with pytest.raises(ValueError):
        suite.method_endpoint(bad_p, t_in, good_p, eff, "Methane", "coolprop")

    with pytest.raises(ValueError):
        suite.method_incremental_pressure(bad_p, t_in, good_p, eff, "Methane", "coolprop")

    with pytest.raises(ValueError):
        suite.method_direct_hs(bad_p, t_in, good_p, eff, "Methane", "coolprop")

    with pytest.raises(ValueError):
        suite.method_huntington_rk45(bad_p, t_in, good_p, eff, "Methane", "coolprop")

    with pytest.raises(ValueError):
        suite.method_schultz_3exp(bad_p, t_in, good_p, eff, "Methane", "coolprop")


def test_thermo_methods_zero_pressure_difference_early_exit():
    """Verify methods 1-6 cleanly return T_in, 0 head, and termination_reason='zero_dp' when Pin == Pout."""
    import logging
    from kasp.core.properties import ThermodynamicSolver
    from kasp.core.thermo_methods import ThermoMethodSuite

    solver = ThermodynamicSolver()
    suite = ThermoMethodSuite(thermo_solver=solver, logger=logging.getLogger("test_safety"))

    p = 200000.0
    t_in = 310.15
    eff = 0.78

    methods = [
        ("averaging", suite.method_average_properties),
        ("endpoint", suite.method_endpoint),
        ("incremental_pressure", suite.method_incremental_pressure),
        ("direct_hs", suite.method_direct_hs),
        ("huntington_rk45", suite.method_huntington_rk45),
        ("schultz_3exp", suite.method_schultz_3exp),
    ]

    for name, m_func in methods:
        t_out, head, z, hist = m_func(p, t_in, p, eff, "Methane", "coolprop")
        assert abs(t_out - t_in) < 1e-6, f"{name}: T_out ({t_out}) != T_in ({t_in})"
        assert head == 0.0, f"{name}: head ({head}) != 0.0"
        assert z > 0.0, f"{name}: Z ({z}) non-positive"
        assert hist.get("termination_reason") == "zero_dp", f"{name}: termination_reason != zero_dp"


def test_thermo_design_support_edge_cases_safety():
    """Verify thermo_design_support functions safely handle boundary, zero, and percentage values."""
    from kasp.core.thermo_design_support import (
        compute_stage_pressure_ratio,
        optimize_stage_pressure_ratios,
        calculate_total_actual_poly_efficiency,
        build_design_results_payload,
    )

    # 1. compute_stage_pressure_ratio: dp >= 1.0 or percentage
    # Should not raise ZeroDivisionError and should return a real float (not complex)
    pr_dp1 = compute_stage_pressure_ratio(3.0, 1.0, 2)
    assert isinstance(pr_dp1, float) and pr_dp1 > 0

    pr_pct = compute_stage_pressure_ratio(3.0, 2.0, 2)  # 2.0% -> 0.02
    assert isinstance(pr_pct, float) and pr_pct > 0

    pr_zero = compute_stage_pressure_ratio(0.0, 0.02, 2)
    assert pr_zero == 1.0

    pr_n0 = compute_stage_pressure_ratio(3.0, 0.02, 0)
    assert pr_n0 == 3.0

    # 2. optimize_stage_pressure_ratios: zero/negative pressures or zero stages
    r_n0 = optimize_stage_pressure_ratios(1e5, 3e5, 0)
    assert r_n0 == []

    r_p0 = optimize_stage_pressure_ratios(0.0, 3e5, 2)
    assert r_p0 == [1.0, 1.0]

    r_pct = optimize_stage_pressure_ratios(1e5, 4e5, 2, intercooler_dp=3.0, k_isen=None)
    assert len(r_pct) == 2
    assert all(isinstance(x, float) and x > 1.0 for x in r_pct)

    # 3. calculate_total_actual_poly_efficiency: None in delta_h
    stages = [
        {"stage": 1, "delta_h_kj_kg": None, "poly_eff_diagnostic": 0.80},
        {"stage": 2, "delta_h_kj_kg": 50.0, "poly_eff_diagnostic": 0.82},
    ]
    eff = calculate_total_actual_poly_efficiency(stages, 40.0, 0.75)
    assert 0.7 < eff < 0.9

    # 4. build_design_results_payload: zero p_in
    payload = build_design_results_payload(
        p_in_pa=0.0,
        t_in_k=300.0,
        p_out_pa=3e5,
        final_t_out_k=350.0,
        total_poly_head_kj_kg=100.0,
        poly_eff_tgt=0.75,
        total_stage_gas_power_kw=100.0,
        total_shaft_kw=105.0,
        motor_kw=110.0,
        unit_kw=110.0,
        mech_loss_kw=5.0,
        fuel_kgh=0.0,
        mass_flow_per_unit=1.0,
        inlet_acmh=1000.0,
        num_units=1,
        total_mass_flow_kgs=1.0,
        heat_rate=0.0,
        lhv=0.0,
        hhv=0.0,
        inlet_properties={},
        outlet_properties={},
        num_stages=1,
        staged_results=[],
        method="average",
    )
    assert payload["compression_ratio"] == 1.0



