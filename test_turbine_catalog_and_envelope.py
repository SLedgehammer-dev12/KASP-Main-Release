"""Tests for OEM-verified turbine/compressor catalog and unit-selectable API 617 operating envelope."""

from __future__ import annotations

from pathlib import Path

import pytest

from kasp.core.selection import TurbineSelector
from kasp.data.database import (
    UnitDatabase,
    _validate_compressor_record,
    _validate_turbine_record,
    validate_sample_data,
)
from kasp.services.chart_data_builder import build_operating_envelope_data

REPO_ROOT = Path(__file__).resolve().parent


def test_turbines_and_compressors_catalog_verified_and_placeholder_free():
    turbines, t_errors = validate_sample_data(
        str(REPO_ROOT / "kasp/data/turbines.json"), _validate_turbine_record
    )
    compressors, c_errors = validate_sample_data(
        str(REPO_ROOT / "kasp/data/compressors.json"), _validate_compressor_record
    )

    assert t_errors == []
    assert c_errors == []
    assert len(turbines) >= 166
    assert len(compressors) >= 32

    for idx, t in enumerate(turbines):
        assert _validate_turbine_record(t, idx) == []

    db = UnitDatabase()
    try:
        db_turbines = db.get_all_turbines_full_data()
        db_compressors = db.get_all_compressors_full_data()
        assert len(db_turbines) >= 166
        assert len(db_compressors) >= 32
        assert all(
            not (t.get("min_flow_kgs") == 0 and t.get("max_flow_kgs") in (500, 1000, 9999))
            for t in db_turbines
        )
    finally:
        db.close()


def test_oem_turbine_corrections_and_obsolete_pruned():
    turbines, _ = validate_sample_data(
        str(REPO_ROOT / "kasp/data/turbines.json"), _validate_turbine_record
    )
    by_key = {(t["manufacturer"], t["model"]): t for t in turbines}

    assert by_key[("Solar Turbines", "Titan 130")]["iso_power_kw"] == 17500.0
    assert by_key[("Solar Turbines", "Titan 130")]["iso_heat_rate_kj_kwh"] == 9620.0
    assert by_key[("Solar Turbines", "Titan 350 (52.5K)")]["iso_power_kw"] == 39000.0
    assert by_key[("Siemens Energy", "SGT-A30 RB")]["iso_power_kw"] == 32000.0
    assert by_key[("Siemens Energy", "SGT-A20")]["iso_power_kw"] == 14700.0
    assert by_key[("Baker Hughes (GE)", "LM2500+G4")]["iso_power_kw"] == 33700.0
    assert by_key[("Baker Hughes (GE)", "LM9000")]["iso_power_kw"] == 73100.0
    assert by_key[("Rolls-Royce", "Coberra 6761")]["iso_power_kw"] == 33200.0
    assert by_key[("Mitsubishi Power", "FT4000 SWIFTPAC")]["iso_power_kw"] == 71000.0

    for removed in (
        ("Solar Turbines", "SoLoNOx"),
        ("Solar Turbines", "Taurus 110"),
        ("Siemens Energy", "SGT-850"),
        ("Mitsubishi Power", "M1A-13D"),
        ("Mitsubishi Power", "M7A-03D"),
    ):
        assert removed not in by_key


def test_turbine_selector_returns_real_oem_surge_and_envelope_bounds():
    turbines, _ = validate_sample_data(
        str(REPO_ROOT / "kasp/data/turbines.json"), _validate_turbine_record
    )
    recs = TurbineSelector.select_units(
        required_power_kw=15000.0,
        site_conditions={"ambient_temp": 15.0, "altitude": 0.0, "ambient_pressure": 101.325, "flow": 18.0},
        all_turbines_data=turbines,
        limit=10,
    )
    assert len(recs) > 0
    assert any(
        r.surge_margin_percent is not None
        and r.stonewall_margin_percent is not None
        and r.surge_flow_kgs is not None
        and r.stonewall_flow_kgs is not None
        and r.max_pressure_ratio is not None
        for r in recs
    )


def test_operating_envelope_calibrates_to_selected_unit():
    unit_a = {
        "manufacturer": "Solar Turbines",
        "model": "Titan 250",
        "surge_flow_kgs": 6.0,
        "stonewall_flow_kgs": 40.0,
        "surge_margin_pct": 233.3,
        "stonewall_margin_pct": 100.0,
    }
    unit_b = {
        "manufacturer": "Baker Hughes (GE)",
        "model": "LM2500+G4",
        "surge_flow_kgs": 10.0,
        "stonewall_flow_kgs": 65.0,
        "surge_margin_pct": 100.0,
        "stonewall_margin_pct": 225.0,
    }
    results = {
        "inlet_vol_flow_acmh_per_unit": 2000.0,
        "rho_in": 36.0,
        "mass_flow_per_unit_kgs": 20.0,
        "head_kj_kg": 60.0,
    }

    env_a = build_operating_envelope_data({}, results, [unit_a, unit_b], selected_unit=unit_a)
    env_b = build_operating_envelope_data({}, results, [unit_a, unit_b], selected_unit=unit_b)

    assert env_a["operating_point"]["basis"] == "oem"
    assert env_b["operating_point"]["basis"] == "oem"
    assert env_a["operating_point"]["turbine_model"] == "Titan 250"
    assert env_b["operating_point"]["turbine_model"] == "LM2500+G4"
    assert env_b["operating_point"]["surge_margin_pct"] == pytest.approx(100.0, abs=0.2)
    assert env_a["operating_point"]["surge_margin_pct"] == pytest.approx(233.3, abs=0.3)
    assert env_a["operating_point"]["surge_flow_acmh"] != env_b["operating_point"]["surge_flow_acmh"]


def test_web_ui_unit_selectable_envelope_wiring():
    env_js = (REPO_ROOT / "kasp/web/src/utils/envelopeBuilder.js").read_text(encoding="utf-8")
    store_js = (REPO_ROOT / "kasp/web/src/store/projectStore.js").read_text(encoding="utf-8")
    res_js = (REPO_ROOT / "kasp/web/src/components/resultsView.js").read_text(encoding="utf-8")
    charts_js = (REPO_ROOT / "kasp/web/src/components/chartsView.js").read_text(encoding="utf-8")

    assert "export function buildUnitOperatingEnvelope" in env_js
    assert "export function setSelectedTurbineUnit" in store_js
    assert "export function getActiveTurbineUnit" in store_js
    assert 'id="select-envelope-unit"' in res_js
    assert "turbine-select-unit-btn" in res_js
    assert "buildUnitOperatingEnvelope" in res_js
    assert "buildUnitOperatingEnvelope" in charts_js
    assert "|| 47.1" not in charts_js
