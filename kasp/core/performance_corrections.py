"""Gas-turbine site performance correction helpers.

The model is intentionally transparent: it applies user-entered site
correction factors instead of embedding proprietary OEM/standard curves.
"""

from __future__ import annotations

import math

ISO_TEMPERATURE_C = 15.0
ISO_TEMPERATURE_K = 288.15
ISO_PRESSURE_KPA = 101.325
ISO_RELATIVE_HUMIDITY_PCT = 60.0
EXHAUST_REFERENCE_LOSS_KPA = 0.4903  # approximately 50 mmH2O
STANDARD_ASME_PTC10 = "ASME PTC 10"
STANDARD_ASME_PTC22 = "ASME PTC 22"
STANDARD_ISO_2314 = "ISO 2314"
SUPPORTED_PERFORMANCE_STANDARDS = (STANDARD_ASME_PTC10, STANDARD_ASME_PTC22, STANDARD_ISO_2314)


def coerce_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def optional_speed_rpm(value, label):
    """Parse an optional speed: blank is None, anything but a positive number is an error."""
    if value is None or str(value).strip() == "":
        return None
    try:
        speed = float(value)
    except (TypeError, ValueError):
        speed = 0.0
    if not math.isfinite(speed) or speed <= 0:
        raise ValueError(f"{label} pozitif bir sayı (rpm) olmalıdır: {value}")
    return speed


def clamp(value, lower, upper):
    return max(lower, min(upper, value))


def ambient_pressure_from_altitude_kpa(altitude_m):
    altitude = coerce_float(altitude_m, 0.0)
    if altitude <= 0:
        return ISO_PRESSURE_KPA
    return ISO_PRESSURE_KPA * math.pow(max(0.0, 1.0 - 2.25577e-5 * altitude), 5.25588)


def normalize_correction_inputs(values):
    values = values or {}
    altitude_m = coerce_float(values.get("altitude_m", values.get("altitude", 0.0)), 0.0)
    raw_ambient_pressure = coerce_float(values.get("ambient_pressure_kpa", values.get("ambient_pressure")), 0.0)
    ambient_pressure = raw_ambient_pressure
    if ambient_pressure <= 0 or (altitude_m != 0 and abs(ambient_pressure - ISO_PRESSURE_KPA) < 1e-6):
        ambient_pressure = ambient_pressure_from_altitude_kpa(altitude_m)

    return {
        "standard": values.get("standard", STANDARD_ASME_PTC22),
        "ambient_temp_c": coerce_float(values.get("ambient_temp_c", values.get("ambient_temp")), ISO_TEMPERATURE_C),
        "ambient_pressure_kpa": ambient_pressure,
        "raw_ambient_pressure_kpa": raw_ambient_pressure,
        "relative_humidity_pct": coerce_float(
            values.get("relative_humidity_pct", values.get("humidity")), ISO_RELATIVE_HUMIDITY_PCT
        ),
        "altitude_m": altitude_m,
        "inlet_pressure_loss_kpa": max(0.0, coerce_float(values.get("inlet_pressure_loss_kpa"), 0.0)),
        "exhaust_pressure_loss_kpa": max(0.0, coerce_float(values.get("exhaust_pressure_loss_kpa"), 0.0)),
        "manual_power_factor": coerce_float(values.get("manual_power_factor"), 1.0),
        "manual_heat_rate_factor": coerce_float(values.get("manual_heat_rate_factor"), 1.0),
    }


def site_ambient_pressure_pa(inputs):
    """Local atmospheric pressure (Pa) that turns gauge readings into absolute pressure.

    An explicit ambient pressure wins; the sea-level default yields to the altitude.
    """
    inputs = inputs or {}
    if inputs.get("ambient_pressure_pa") is not None:
        return inputs["ambient_pressure_pa"]
    pressure_kpa = coerce_float(inputs.get("ambient_pressure"), 0.0)
    if pressure_kpa > 200:  # entered as mbar/hPa
        pressure_kpa /= 10.0
    site = normalize_correction_inputs({**inputs, "ambient_pressure": pressure_kpa})
    return site["ambient_pressure_kpa"] * 1000.0


def calculate_site_correction_factors(values):
    inputs = normalize_correction_inputs(values)
    standard = inputs["standard"] if inputs["standard"] in SUPPORTED_PERFORMANCE_STANDARDS else STANDARD_ASME_PTC22
    ambient_temp_k = inputs["ambient_temp_c"] + 273.15
    ambient_pressure = max(inputs["ambient_pressure_kpa"], 1e-9)
    raw_ambient_pressure = inputs.get("raw_ambient_pressure_kpa", 0.0)
    has_explicit_nonstandard_pressure = (
        raw_ambient_pressure > 0 and abs(raw_ambient_pressure - ISO_PRESSURE_KPA) >= 1e-6
    )

    delta_t_c = inputs["ambient_temp_c"] - ISO_TEMPERATURE_C
    # Realistic generic Brayton-cycle gas turbine ambient temperature sensitivity (~ -0.65%/C)
    temperature_factor = clamp(1.0 - 0.0065 * delta_t_c, 0.50, 1.30)
    pressure_factor = ambient_pressure / ISO_PRESSURE_KPA
    altitude_factor = ambient_pressure_from_altitude_kpa(inputs["altitude_m"]) / ISO_PRESSURE_KPA
    inlet_factor = clamp((ambient_pressure - inputs["inlet_pressure_loss_kpa"]) / ambient_pressure, 0.50, 1.0)
    exhaust_factor = clamp(
        1.0 - 0.005 * (inputs["exhaust_pressure_loss_kpa"] / EXHAUST_REFERENCE_LOSS_KPA),
        0.50,
        1.0,
    )
    humidity_factor = clamp(1.0 - 0.0002 * (inputs["relative_humidity_pct"] - ISO_RELATIVE_HUMIDITY_PCT), 0.97, 1.03)
    manual_power_factor = max(inputs["manual_power_factor"], 1e-9)
    manual_heat_rate_factor = max(inputs["manual_heat_rate_factor"], 1e-9)

    if standard == STANDARD_ASME_PTC10:
        # PTC 10 evaluates compressor performance. Gas-turbine ambient/site
        # corrections are not applied unless the user supplies OEM multipliers.
        applied_temperature_factor = 1.0
        applied_pressure_factor = 1.0
        applied_altitude_factor = 1.0
        applied_inlet_factor = 1.0
        applied_exhaust_factor = 1.0
        applied_humidity_factor = 1.0
    else:
        applied_temperature_factor = temperature_factor
        applied_pressure_factor = pressure_factor
        applied_altitude_factor = 1.0 if has_explicit_nonstandard_pressure else altitude_factor
        applied_inlet_factor = inlet_factor
        applied_exhaust_factor = exhaust_factor
        applied_humidity_factor = humidity_factor

    power_factor = (
        applied_temperature_factor
        * applied_pressure_factor
        * applied_inlet_factor
        * applied_exhaust_factor
        * applied_humidity_factor
        * manual_power_factor
    )
    if standard == STANDARD_ASME_PTC10:
        heat_rate_factor = (1.0 / max(power_factor, 1e-9)) * manual_heat_rate_factor
    else:
        # Gas turbine specific heat rate is nearly invariant with barometric pressure / altitude.
        temp_hr_factor = clamp(1.0 + 0.0015 * delta_t_c, 0.92, 1.25)
        inlet_hr_factor = clamp(1.0 + 0.005 * inputs["inlet_pressure_loss_kpa"], 1.0, 1.15)
        exhaust_hr_factor = clamp(1.0 + 0.005 * inputs["exhaust_pressure_loss_kpa"], 1.0, 1.15)
        humidity_hr_factor = clamp(1.0 + 0.0001 * (inputs["relative_humidity_pct"] - ISO_RELATIVE_HUMIDITY_PCT), 0.98, 1.02)
        heat_rate_factor = (
            temp_hr_factor
            * inlet_hr_factor
            * exhaust_hr_factor
            * humidity_hr_factor
            * manual_heat_rate_factor
        )

    return {
        "inputs": inputs,
        "standard": standard,
        "temperature_factor": temperature_factor,
        "pressure_factor": pressure_factor,
        "altitude_factor": altitude_factor,
        "inlet_loss_factor": inlet_factor,
        "exhaust_loss_factor": exhaust_factor,
        "humidity_factor": humidity_factor,
        "applied_temperature_factor": applied_temperature_factor,
        "applied_pressure_factor": applied_pressure_factor,
        "applied_altitude_factor": applied_altitude_factor,
        "applied_inlet_loss_factor": applied_inlet_factor,
        "applied_exhaust_loss_factor": applied_exhaust_factor,
        "applied_humidity_factor": applied_humidity_factor,
        "manual_power_factor": manual_power_factor,
        "manual_heat_rate_factor": manual_heat_rate_factor,
        "power_factor": power_factor,
        "heat_rate_factor": heat_rate_factor,
        "corrected_to": (
            "ASME PTC 10 compressor performance basis"
            if standard == STANDARD_ASME_PTC10
            else f"{standard} reference-style conditions"
        ),
    }


def apply_site_corrections(actual_power_kw, actual_heat_rate_kj_kwh, values):
    factors = calculate_site_correction_factors(values)
    power_factor = max(factors["power_factor"], 1e-9)
    heat_rate_factor = max(factors["heat_rate_factor"], 1e-9)
    return {
        "corrected_power_kw": coerce_float(actual_power_kw, 0.0) / power_factor,
        "corrected_heat_rate_kj_kwh": coerce_float(actual_heat_rate_kj_kwh, 0.0) / heat_rate_factor,
        "correction_factors": factors,
    }


def evaluate_ptc10_similarity_and_conversion(
    test_conditions: dict,
    guarantee_conditions: dict,
) -> dict:
    """
    ASME PTC 10 benzerlik değerlendirmesi (Type 1 / Type 2) ve afinite + Reynolds
    düzeltmesi ile test verilerini garanti koşullarına dönüştürür.

    Expected optional keys in both dicts:
        - volume_ratio (v1/v2)
        - mach_number
        - reynolds_number
        - speed_rpm
        - flow_m3s
        - head_kj_kg
        - power_kw
        - poly_eff (0..1 or %)
        - density_kgm3
    """
    t = test_conditions or {}
    g = guarantee_conditions or {}

    vr_t = max(1e-6, coerce_float(t.get("volume_ratio"), 1.0))
    vr_g = max(1e-6, coerce_float(g.get("volume_ratio"), vr_t))
    volume_ratio_ratio = vr_t / vr_g

    ma_t = max(0.0, coerce_float(t.get("mach_number"), 0.5))
    ma_g = max(0.0, coerce_float(g.get("mach_number"), ma_t))
    mach_diff = ma_t - ma_g

    re_t = max(1.0, coerce_float(t.get("reynolds_number"), 1.0e6))
    re_g = max(1.0, coerce_float(g.get("reynolds_number"), re_t))
    re_ratio = re_t / re_g

    within_vol = abs(volume_ratio_ratio - 1.0) <= 0.05
    within_mach = abs(mach_diff) <= 0.05
    within_re = 0.5 <= re_ratio <= 2.0
    within_type1 = bool(within_vol and within_mach and within_re)
    test_type = "Type 1" if within_type1 else "Type 2"

    # ICAAMC / ASME PTC 10 basitleştirilmiş Reynolds verim düzeltmesi:
    # (1 - eta_g) / (1 - eta_t) = 0.3 + 0.7 * (Re_t / Re_g)^0.2
    re_corr_factor = 0.3 + 0.7 * math.pow(max(0.05, min(20.0, re_ratio)), 0.2)

    eta_t = coerce_float(t.get("poly_eff"), 0.80)
    if eta_t > 1.0:
        eta_t /= 100.0
    eta_t = clamp(eta_t, 0.10, 0.99)
    eta_conv = clamp(1.0 - (1.0 - eta_t) * re_corr_factor, 0.10, 0.99)

    n_t = max(1.0, coerce_float(t.get("speed_rpm"), 6000.0))
    n_g = max(1.0, coerce_float(g.get("speed_rpm"), n_t))
    speed_ratio = n_g / n_t

    rho_t = max(1e-4, coerce_float(t.get("density_kgm3"), 10.0))
    rho_g = max(1e-4, coerce_float(g.get("density_kgm3"), rho_t))

    q_t = max(0.0, coerce_float(t.get("flow_m3s"), 0.0))
    h_t = max(0.0, coerce_float(t.get("head_kj_kg"), 0.0))
    p_t = max(0.0, coerce_float(t.get("power_kw"), 0.0))

    q_conv = q_t * speed_ratio
    h_conv = h_t * (speed_ratio ** 2)
    p_conv = p_t * (rho_g / rho_t) * (speed_ratio ** 3) * (eta_t / max(eta_conv, 1e-6))

    return {
        "test_type": test_type,
        "within_type1_limits": within_type1,
        "volume_ratio_ratio": round(volume_ratio_ratio, 4),
        "mach_diff": round(mach_diff, 4),
        "reynolds_ratio": round(re_ratio, 4),
        "reynolds_correction_factor": round(re_corr_factor, 5),
        "speed_ratio": round(speed_ratio, 5),
        "test_poly_eff": round(eta_t, 5),
        "converted_poly_eff": round(eta_conv, 5),
        "converted_flow_m3s": round(q_conv, 4),
        "converted_head_kj_kg": round(h_conv, 3),
        "converted_power_kw": round(p_conv, 2),
        "checks": {
            "volume_ratio_ok": within_vol,
            "mach_number_ok": within_mach,
            "reynolds_number_ok": within_re,
        },
    }
