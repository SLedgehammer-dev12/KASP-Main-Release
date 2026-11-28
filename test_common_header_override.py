"""TDD tests for automatic vs manual common header pipe sizing in station calculations."""

import pytest

from kasp.services.station_service import calculate_station_process_model


BASE_INPUTS = {
    "mass_flow": 120.0,
    "flow": 120.0,
    "flow_unit": "kg/s",
    "p_in": 45.0,
    "p_in_unit": "bar(a)",
    "p_out": 75.0,
    "p_out_unit": "bar(a)",
    "t_in": 20.0,
    "t_in_unit": "°C",
    "max_velocity_ms": 20.0,
    "gas_comp": {"CH4": 94.0, "C2H6": 4.0, "N2": 1.0, "CO2": 1.0},
}


def test_common_header_auto_mode_preserves_governing_header_rule():
    res = calculate_station_process_model(inputs=dict(BASE_INPUTS))
    piping = res["station_piping"]
    lines = piping["lines"]
    rule = piping["header_sizing_rule"]

    assert rule["mode"] == "auto"
    assert rule["user_selected_nominal_size_in"] is None
    auto_nps = rule["auto_nominal_size_in"]
    assert auto_nps == rule["common_nominal_size_in"]
    for key in ("suction_header", "comp_suction_header", "unit_discharge_header", "discharge_header"):
        assert lines[key]["nominal_size_in"] == auto_nps


def test_common_header_manual_override_updates_all_headers_mainlines_and_hydraulics():
    auto_res = calculate_station_process_model(inputs=dict(BASE_INPUTS))
    auto_piping = auto_res["station_piping"]
    auto_nps = auto_piping["header_sizing_rule"]["auto_nominal_size_in"]
    auto_suct = auto_piping["lines"]["suction_header"]

    # Force a significantly smaller common header (12") so ID, velocity, dP, and compliance all change
    manual_inputs = {**BASE_INPUTS, "common_header_pipe_size": "12"}
    manual_res = calculate_station_process_model(inputs=manual_inputs)
    m_piping = manual_res["station_piping"]
    m_lines = m_piping["lines"]
    rule = m_piping["header_sizing_rule"]

    assert rule["mode"] == "manual"
    assert rule["common_nominal_size_in"] == '12"'
    assert rule["user_selected_nominal_size_in"] == '12"'
    assert rule["auto_nominal_size_in"] == auto_nps

    expected_keys = (
        "mainline_inlet",
        "suction_header",
        "comp_suction_header",
        "unit_discharge_header",
        "discharge_header",
        "mainline_outlet",
    )
    for key in expected_keys:
        assert m_lines[key]["nominal_size_in"] == '12"', f"{key} should be overridden to 12\""
        assert m_lines[key]["id_mm"] < auto_suct["id_mm"]

    # Hydraulics & compliance must recalculate using the 12" pipe's actual inner diameter
    m_suct = m_lines["suction_header"]
    assert m_suct["actual_velocity_ms"] > auto_suct["actual_velocity_ms"]
    assert m_suct["pressure_drop_bar_per_100m"] > auto_suct["pressure_drop_bar_per_100m"]
    assert m_suct["meets_min_velocity_diameter"] is False
    assert m_piping["spec_4500_compliance"]["suction_piping"]["header_nps"] == '12"'
    assert m_piping["spec_4500_compliance"]["suction_piping"]["dp_piping_bar"] > (
        auto_piping["spec_4500_compliance"]["suction_piping"]["dp_piping_bar"]
    )
    assert any('12"' in w for w in m_piping["warnings"])

    # Larger manual override (e.g. 36") reduces velocity & pressure drop
    large_res = calculate_station_process_model(inputs={**BASE_INPUTS, "common_header_pipe_size": '36"'})
    l_lines = large_res["station_piping"]["lines"]
    for key in expected_keys:
        assert l_lines[key]["nominal_size_in"] == '36"'
    assert l_lines["suction_header"]["actual_velocity_ms"] < auto_suct["actual_velocity_ms"]
