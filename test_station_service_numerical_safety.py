import pytest
from kasp.services.station_service import calculate_station_process_model


@pytest.mark.parametrize("inputs", [{"p_in": -5.0, "p_out": 10.0}, {"p_in": 0.0, "p_out": 0.0}])
def test_station_service_negative_and_zero_pressures(inputs):
    """Negative or zero absolute pressures are rejected, not replaced (engine review finding 26)."""
    with pytest.raises(ValueError, match="Emiş basıncı"):
        calculate_station_process_model(inputs)


def test_station_service_extreme_subzero_temperature():
    """A temperature below absolute zero is rejected, not replaced by -100 °C."""
    with pytest.raises(ValueError, match="Emiş sıcaklığı"):
        calculate_station_process_model({"t_in": -300.0})

    # The coldest accepted suction temperature still calculates.
    res_cold = calculate_station_process_model({"t_in": -100.0, "p_in": 5.0, "p_out": 10.0})
    assert res_cold["success"] is True
    assert res_cold["nodes"][0]["temp_c"] == -100.0
    assert res_cold["station_summary"]["suction_density_kgm3"] > 0


@pytest.mark.parametrize("field", ["p_in", "t_in", "mass_flow"])
def test_station_service_invalid_strings(field):
    """Non-numeric strings are rejected, not replaced (engine review finding 54)."""
    with pytest.raises(ValueError, match="geçerli bir sayı"):
        calculate_station_process_model({field: "invalid"})


def test_station_service_zero_design_efficiency():
    """A design result with zero efficiency does not crash the station."""
    res_bad = calculate_station_process_model({}, design_results={"actual_poly_efficiency": 0.0})
    assert res_bad["success"] is True
    assert res_bad["station_summary"]["total_mass_flow_kgs"] >= 0.5
    assert res_bad["station_summary"]["total_power_kw"] > 0
