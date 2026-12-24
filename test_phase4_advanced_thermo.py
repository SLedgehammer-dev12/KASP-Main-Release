"""Phase 4 advanced thermodynamics, PTC 10-2022, uncertainty, B31.8 & AIV tests."""

from __future__ import annotations

import math

import pytest

from kasp.core.aerodynamics import CompressorAerodynamics
from kasp.core.performance_corrections import evaluate_ptc10_similarity_and_conversion
from kasp.core.pipe_sizing import asme_b318_temperature_factor, size_single_pipe
from kasp.core.properties import ThermodynamicSolver
from kasp.core.station_piping_compliance import (
    evaluate_aiv_screening,
    evaluate_station_piping_compliance,
)
from kasp.core.thermo import ThermoEngine
from kasp.core.uncertainty import InstrumentDatabase, UncertaintyAnalyzer
from kasp.core.vle import (
    calculate_isenthalpic_jt_flash,
    calculate_pr_fugacity_k_values,
    calculate_wilson_k_values,
    estimate_hydrate_temperature_c,
    perform_vle_flash,
)
from kasp.services.station_service import calculate_station_process_model


def _natural_gas_comp():
    return {
        "METHANE": 92.0,
        "ETHANE": 4.5,
        "PROPANE": 1.5,
        "NITROGEN": 1.2,
        "CARBONDIOXIDE": 0.8,
    }


def test_jt_flash_hydrate_and_mdmt_screening():
    solver = ThermodynamicSolver()
    comp = _natural_gas_comp()
    # Low pressure hydrate boundary
    assert estimate_hydrate_temperature_c(1.0, 0.60) == -20.0
    t_hyd_60 = estimate_hydrate_temperature_c(60.0, 0.60)
    assert 8.0 <= t_hyd_60 <= 18.0

    # High pressure blowdown: 90 bar -> 2 bar from 30°C => strong JT cooling & MDMT/hydrate check
    res = calculate_isenthalpic_jt_flash(
        p_in_pa=90e5,
        t_in_k=303.15,
        p_out_pa=2e5,
        gas_obj="Methane",
        thermo_solver=solver,
        eos="coolprop",
    )
    assert res["converged"] is True
    assert res["jt_delta_t_c"] < -20.0
    assert res["mu_jt_k_per_bar"] > 0.25
    assert isinstance(res["hydrate_risk"], bool)
    assert isinstance(res["mdmt_risk"], bool)


def test_pr_fugacity_vle_k_values_and_flash():
    rich_gas = {"METHANE": 0.65, "ETHANE": 0.15, "PROPANE": 0.12, "N-BUTANE": 0.08}
    k_wilson = calculate_wilson_k_values(40e5, 260.0, rich_gas)
    k_pr = calculate_pr_fugacity_k_values(40e5, 260.0, rich_gas)
    assert set(k_pr.keys()) == set(k_wilson.keys())
    assert all(math.isfinite(v) and v > 0 for v in k_pr.values())

    flash_w = perform_vle_flash(40e5, 260.0, rich_gas, mass_flow_kgs=10.0, use_eos_fugacity=False)
    flash_pr = perform_vle_flash(40e5, 260.0, rich_gas, mass_flow_kgs=10.0, use_eos_fugacity=True)
    assert flash_w["k_value_method"] == "wilson"
    assert flash_pr["k_value_method"] == "pr_fugacity"
    assert math.isclose(
        flash_pr["vapor_mass_flow_kgs"] + flash_pr["liquid_mass_flow_kgs"],
        10.0,
        rel_tol=1e-6,
    )


def test_ptc10_2022_and_impeller_count_and_method1_hoist():
    solver = ThermodynamicSolver()
    gas_obj = "Methane"
    st_in = solver.get_properties(30e5, 293.15, gas_obj, "coolprop")
    st_out = solver.get_properties(90e5, 395.0, gas_obj, "coolprop")
    r_spec = 8314.462 / st_in.MW

    eta_1997 = CompressorAerodynamics.calculate_polytropic_efficiency(
        st_in, st_out, r_spec, solver, gas_obj, "coolprop", standard="ptc10_1997"
    )
    eta_2022 = CompressorAerodynamics.calculate_polytropic_efficiency(
        st_in, st_out, r_spec, solver, gas_obj, "coolprop", standard="ptc10_2022"
    )
    assert 0.50 < eta_1997 < 0.99
    assert 0.50 < eta_2022 < 0.99
    assert abs(eta_2022 - eta_1997) < 0.05

    dims = CompressorAerodynamics.calculate_dimensionless_coeffs(
        results={"head_kj_kg": 135.0, "num_stages": 1},
        inlet_props={"rho": st_in.density, "a": st_in.speed_of_sound, "mu": 1.2e-5},
        mass_flow_kgs=40.0,
    )
    assert dims is not None
    assert dims["estimated_impellers"] >= 3
    assert dims["head_per_impeller_kj_kg"] <= 46.0
    assert dims["U_impeller_m_s"] > 0.0

    # Method 1 with PR > 4.0 (hoisted integral call) still converges accurately
    engine = ThermoEngine()
    res_m1 = engine.calculate_design_performance(
        {
            "p_in": 20.0,
            "p_in_unit": "bar(a)",
            "p_out": 100.0,
            "p_out_unit": "bar(a)",
            "t_in": 20.0,
            "t_in_unit": "°C",
            "flow": 50.0,
            "flow_unit": "kg/s",
            "gas_comp": _natural_gas_comp(),
            "eos_method": "coolprop",
            "method": "Metot 1: Ortalama Özellikler",
            "poly_eff": 82.0,
            "mech_eff": 98.0,
            "num_units": 1,
        }
    )
    assert res_m1["head_kj_kg"] > 100.0
    assert res_m1["t_out"] > 100.0


def test_ptc10_similarity_type1_and_type2():
    t1 = evaluate_ptc10_similarity_and_conversion(
        test_conditions={
            "volume_ratio": 1.80,
            "mach_number": 0.62,
            "reynolds_number": 2.0e6,
            "speed_rpm": 6000.0,
            "flow_m3s": 2.5,
            "head_kj_kg": 110.0,
            "power_kw": 8500.0,
            "poly_eff": 0.82,
            "density_kgm3": 28.0,
        },
        guarantee_conditions={
            "volume_ratio": 1.82,
            "mach_number": 0.60,
            "reynolds_number": 2.5e6,
            "speed_rpm": 6200.0,
            "density_kgm3": 30.0,
        },
    )
    assert t1["test_type"] == "Type 1"
    assert t1["within_type1_limits"] is True
    assert t1["converted_flow_m3s"] > 2.5
    assert t1["converted_head_kj_kg"] > 110.0
    assert t1["converted_poly_eff"] > 0.82  # higher guarantee Re => higher eff

    t2 = evaluate_ptc10_similarity_and_conversion(
        test_conditions={
            "volume_ratio": 1.50,
            "mach_number": 0.45,
            "reynolds_number": 5.0e5,
            "speed_rpm": 5500.0,
            "flow_m3s": 2.0,
            "head_kj_kg": 95.0,
            "power_kw": 6000.0,
            "poly_eff": 80.0,
            "density_kgm3": 20.0,
        },
        guarantee_conditions={
            "volume_ratio": 2.10,
            "mach_number": 0.72,
            "reynolds_number": 4.0e6,
            "speed_rpm": 6000.0,
            "density_kgm3": 30.0,
        },
    )
    assert t2["test_type"] == "Type 2"
    assert t2["within_type1_limits"] is False


def test_gum_standard_uncertainty_and_monte_carlo():
    raw_acc = InstrumentDatabase.get_instrument_accuracy("temperature_rtd_pt100")
    u_rect = InstrumentDatabase.get_standard_uncertainty("temperature_rtd_pt100", "rectangular")
    u_norm = InstrumentDatabase.get_standard_uncertainty("temperature_rtd_pt100", "normal_95")
    assert math.isclose(u_rect, raw_acc / math.sqrt(3.0), rel_tol=1e-9)
    assert math.isclose(u_norm, raw_acc / 2.0, rel_tol=1e-9)

    analyzer = UncertaintyAnalyzer()

    def eff_proxy(inp):
        p1, t1, p2, t2 = inp["p1"], inp["t1"], inp["p2"], inp["t2"]
        k = 1.29
        return ((p2 / p1) ** ((k - 1.0) / k) - 1.0) / max(1e-4, (t2 / t1) - 1.0)

    meas = {
        "p1": {"value": 40.0, "std_unc": 0.08},
        "t1": {"value": 293.15, "std_unc": 0.15},
        "p2": {"value": 80.0, "std_unc": 0.15},
        "t2": {"value": 365.0, "std_unc": 0.45},
    }
    rss = analyzer.propagate_performance_uncertainty(meas, eff_proxy, method="rss")
    mc = analyzer.propagate_performance_uncertainty(meas, eff_proxy, method="monte_carlo", n_samples=250, seed=42)
    mc_repeat = analyzer.propagate_performance_uncertainty(meas, eff_proxy, method="monte_carlo", n_samples=250, seed=42)

    assert rss["sigma_1"] > 0
    assert math.isclose(rss["expanded_uncertainty_95"], 2.0 * rss["sigma_1"], rel_tol=1e-6)
    assert mc["sigma_1"] > 0
    assert math.isclose(mc["sigma_1"], mc_repeat["sigma_1"], rel_tol=1e-12)
    # T2 dominates uncertainty over T1
    assert rss["contributions_pct"]["t2"] > rss["contributions_pct"]["t1"]
    assert math.isclose(rss["sigma_1"], mc["sigma_1"], rel_tol=0.25)


def test_b318_temperature_factor_and_aiv_screening():
    assert asme_b318_temperature_factor(80.0) == 1.0
    assert asme_b318_temperature_factor(121.0) == 1.0
    assert math.isclose(asme_b318_temperature_factor(149.0), 0.967, abs_tol=1e-3)
    assert math.isclose(asme_b318_temperature_factor(177.0), 0.933, abs_tol=1e-3)
    assert math.isclose(asme_b318_temperature_factor(204.0), 0.900, abs_tol=1e-3)
    assert math.isclose(asme_b318_temperature_factor(232.0), 0.867, abs_tol=1e-3)

    cold_pipe = size_single_pipe(flow_kgs=40.0, p_bar=80.0, t_c=40.0, p_design_bar=100.0)
    hot_pipe = size_single_pipe(flow_kgs=40.0, p_bar=80.0, t_c=204.0, p_design_bar=100.0)
    assert cold_pipe["temperature_factor_T"] == 1.0
    assert math.isclose(hot_pipe["temperature_factor_T"], 0.900, abs_tol=1e-3)
    assert hot_pipe["min_required_thickness_mm"] > cold_pipe["min_required_thickness_mm"]

    aiv = evaluate_aiv_screening(
        [
            {
                "tag": "BDV-HIGH",
                "mass_flow_kgs": 45.0,
                "p_in_bar": 90.0,
                "p_out_bar": 2.0,
                "t_in_c": 40.0,
                "mw_g_mol": 17.5,
            }
        ]
    )
    assert aiv["method"] == "Carucci-Mueller (1982)"
    assert aiv["max_pwl_db"] >= 165.0
    assert aiv["governing_tag"] == "BDV-HIGH"

    report, _ = evaluate_station_piping_compliance(
        lines={
            "suction_header": {"tag": "SUC", "od_mm": 609.6, "id_mm": 574.6, "wall_thickness_mm": 17.5, "actual_velocity_ms": 10.0, "density_kgm3": 30.0},
            "unit_discharge_header": {"tag": "DIS-H", "od_mm": 508.0, "id_mm": 470.0, "wall_thickness_mm": 19.0, "actual_velocity_ms": 12.0, "density_kgm3": 45.0},
            "discharge_header": {"tag": "DIS-C", "od_mm": 508.0, "id_mm": 470.0, "wall_thickness_mm": 19.0, "actual_velocity_ms": 10.0, "density_kgm3": 55.0},
        },
        mass_flow_kgs=80.0,
        p_in_bar=40.0,
        p_out_bar=80.0,
        p_cooled_bar=79.0,
        t_in_c=20.0,
        t_discharge_c=95.0,
        t_cooled_c=40.0,
        gas_mw=17.5,
        pipe_material="API 5L X70",
        design_factor_F=0.50,
    )
    assert "aiv_screening" in report
    assert report["aiv_screening"]["max_pwl_db"] > 0.0


def test_station_service_suction_dp_and_jt_screening():
    res = calculate_station_process_model(
        inputs={
            "p_in": 42.0,
            "p_out": 86.0,
            "t_in": 18.0,
            "flow": 120.0,
            "flow_unit": "kg/s",
            "eos_method": "coolprop",
            "gas_comp": _natural_gas_comp(),
            "poly_eff": 82.0,
            "mech_eff": 98.0,
        },
        design_results={},
    )
    assert res["success"] is True
    summ = res["station_summary"]
    assert "suction_dp_total_bar" in summ
    assert summ["suction_dp_total_bar"] > 0.0
    assert "jt_cooling_screening" in summ
    jt = summ["jt_cooling_screening"]
    assert "asv_recycle" in jt and "hp_blowdown" in jt
    assert jt["asv_recycle"]["jt_delta_t_c"] < 0.0
    assert jt["hp_blowdown"]["jt_delta_t_c"] < jt["asv_recycle"]["jt_delta_t_c"]
