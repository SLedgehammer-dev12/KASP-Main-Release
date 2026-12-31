"""Pure-Python Performance (Off-Design / ASME PTC-10) Service for KASP.

Calculates actual compressor efficiency, shaft power, fuel consumption, and
ASME PTC-10 / ISO 5389 site correction factors from field measurements, comparing
them against design baseline values.
"""

from __future__ import annotations

import logging
import math
from typing import Any, Dict, Optional

from kasp.core.constants import MOLAR_MASSES, R_UNIVERSAL_J_MOL_K, normalize_component
from kasp.core.performance_corrections import evaluate_ptc10_similarity_and_conversion, site_ambient_pressure_pa
from kasp.core.thermo import ThermoEngine
from kasp.core.units import UnitSystem
from kasp.services.validation_service import fuel_gas_errors

logger = logging.getLogger(__name__)


_PERF_EOS_ALIASES = {
    "coolprop": "coolprop",
    "heos": "coolprop",
    "pr": "pr",
    "peng-robinson": "pr",
    "bwrs": "gerg2008",
    "srk": "srk",
    "rk": "srk",
    "gerg2008": "gerg2008",
    "gerg-2008": "gerg2008",
    "aga8": "aga8",
    "thermopack": "thermopack",
    "ccp": "ccp",
    "dwsim": "dwsim",
    "neqsim": "neqsim",
}


def _canonical_std_flow_unit(raw_unit: str) -> Optional[str]:
    u_low = raw_unit.strip().lower()
    if u_low in ("sm³/h", "sm3/h", "smâ³/h"):
        return "Sm³/h"
    if u_low in ("nm³/h", "nm3/h", "nmâ³/h"):
        return "Nm³/h"
    if u_low == "mmscfd":
        return "MMSCFD"
    if u_low == "mmscmd":
        return "MMSCMD"
    if u_low in ("kmol/h", "kgmol/h"):
        return "kmol/h"
    return None


def _estimate_mixture_mw_g_mol(gas_comp: Dict[str, Any]) -> float:
    total = 0.0
    weighted = 0.0
    for comp, val in (gas_comp or {}).items():
        try:
            frac = float(val)
        except (TypeError, ValueError):
            continue
        if frac <= 0:
            continue
        canon = normalize_component(comp)
        mw = MOLAR_MASSES.get(canon, MOLAR_MASSES.get(str(comp).upper(), 16.043))
        total += frac
        weighted += frac * mw
    return (weighted / total) if total > 0 else 16.043


def _pct_dev(actual_val: float, ref_val: float) -> float:
    if not math.isfinite(actual_val) or not math.isfinite(ref_val) or abs(ref_val) <= 1e-12:
        return 0.0
    return ((actual_val - ref_val) / ref_val) * 100.0


def _to_percent(val: Any, fallback_pct: Optional[float]) -> Optional[float]:
    try:
        v = float(val)
    except (TypeError, ValueError):
        return fallback_pct
    if not math.isfinite(v) or v <= 0:
        return fallback_pct
    return v * 100.0 if v <= 1.0 else v


def _stage_temperature_c(stage: Dict[str, Any], key_c: str, key_plain: str) -> Optional[float]:
    """Read a stage temperature in °C from the enriched or core stage contract."""
    for key in (key_c, key_plain):
        if key not in stage:
            continue
        try:
            value = float(stage[key])
        except (TypeError, ValueError):
            continue
        if math.isfinite(value):
            return value
    return None


def _resolve_stage_index(raw_index: Any, stages: Any) -> Optional[int]:
    """Return a valid 0-based stage index or None when no explicit section is selected."""
    if raw_index is None or raw_index == "" or not isinstance(stages, list) or not stages:
        return None
    try:
        idx = int(raw_index)
    except (TypeError, ValueError):
        return None
    return idx if 0 <= idx < len(stages) else None


def _is_intercooled_train(stages: Any) -> bool:
    """Detect intercooled multi-section trains (stage N inlet colder than N-1 outlet)."""
    if not isinstance(stages, list) or len(stages) < 2:
        return False
    previous_outlet: Optional[float] = None
    for stage in stages:
        if not isinstance(stage, dict):
            return False
        inlet = _stage_temperature_c(stage, "t_in_c", "t_in")
        if previous_outlet is not None and inlet is not None and inlet < previous_outlet - 0.5:
            return True
        previous_outlet = _stage_temperature_c(stage, "t_out_c", "t_out")
    return False


# KASP ön kontrol bantları; ASME PTC 10 kabul limiti değildir.
SCREENING_WARN_PCT = 2.0
SCREENING_CRIT_PCT = 5.0
_BAND_NOTE = "±%2 ve ±%5 KASP ön kontrol bantlarıdır, ASME PTC 10 kabul limiti değildir."


def _first_number(source: Dict[str, Any], *keys: str) -> Optional[float]:
    for key in keys:
        try:
            value = float(source.get(key))
        except (TypeError, ValueError):
            continue
        if math.isfinite(value):
            return value
    return None


def design_unit_reference(design: Optional[Dict[str, Any]], stage_index: Any = None) -> Dict[str, Any]:
    """Design values of ONE unit (or one stage of it); an unknown value is None."""
    design = design or {}
    stages = design.get("stages")
    num_units = max(1, int(design.get("num_units", 1) or 1))
    index = _resolve_stage_index(stage_index, stages)
    if index is None and _is_intercooled_train(stages):
        return {"missing_reason": "Ara soğutuculu tren tek kesit olarak karşılaştırılamaz; kademe bazında test gerekir."}

    def per_unit(unit_key, total_key):
        value = _first_number(design, unit_key)
        if value is None:
            total = _first_number(design, total_key)
            value = total / num_units if total is not None else None
        return value

    flow = per_unit("mass_flow_per_unit_kgs", "mass_flow_total_kgs")
    reference = {
        "flow_kgs": flow if flow is not None else _first_number(design, "flow_kgs"),
        "poly_head_kj_kg": _first_number(design, "head_kj_kg", "poly_head_kj_kg"),
        "shaft_power_kw": per_unit("power_shaft_per_unit_kw", "power_shaft_total_kw"),
        "poly_eff": _to_percent(
            _first_number(design, "actual_poly_efficiency", "design_poly_efficiency", "poly_eff"), None
        ),
        "inlet_density_kgm3": _first_number(design.get("inlet_properties") or {}, "rho") or _first_number(design, "rho_in"),
        "t_out_c": _first_number(design, "t_out_c", "t_out"),
    }
    if index is not None:
        stage = stages[index]
        gas_power = _first_number(stage, "power_kw", "power_gas_kw")
        mech_loss = (_first_number(design, "mech_loss_total_kw") or 0.0) / num_units / len(stages)
        stage_flow = _first_number(stage, "mass_flow_kgs")
        reference.update(
            flow_kgs=stage_flow if stage_flow is not None else reference["flow_kgs"],
            poly_head_kj_kg=_first_number(stage, "head_kj_kg"),
            shaft_power_kw=gas_power + mech_loss if gas_power is not None else None,
            poly_eff=_to_percent(_first_number(stage, "poly_eff_diagnostic", "poly_eff"), None),
            t_out_c=_stage_temperature_c(stage, "t_out_c", "t_out"),
        )
        if index > 0:
            reference["inlet_density_kgm3"] = None  # filled in from the stage inlet state when needed
    return reference


def _comparison_row(name, test_val, design_val, unit, *, judged=False, in_kelvin=False) -> Dict[str, Any]:
    """One table row; only judged rows get a verdict, the others are information."""
    dev_pct = dev_k = None
    if design_val is not None:
        if in_kelvin:
            dev_k = round(test_val - design_val, 2)
        elif design_val != 0:
            dev_pct = round(_pct_dev(test_val, design_val), 2)
    status, badge = "INFO", "Bilgi"
    if judged and dev_pct is not None:
        if abs(dev_pct) <= SCREENING_WARN_PCT:
            status, badge = "OK", "✓ Uygun"
        elif abs(dev_pct) <= SCREENING_CRIT_PCT:
            status, badge = "WARNING", "⚠ Dikkat"
        else:
            status, badge = "CRITICAL", "✗ Kritik"
    tolerance = SCREENING_CRIT_PCT if status != "INFO" else None
    test_r = round(test_val, 2)
    design_r = round(design_val, 2) if design_val is not None else None
    return {
        # Canonical / legacy descriptive names
        "parameter": name,
        "test_value": test_r,
        "design_value": design_r,
        "deviation_pct": dev_pct,
        "tolerance_pct": tolerance,
        # Web UI contract aliases (kept in sync with performanceTab.js)
        "name": name,
        "test_val": test_r,
        "design_val": design_r,
        "dev_pct": dev_pct,
        "dev_k": dev_k,
        "tol_crit": tolerance,
        "unit": unit,
        "status": status,
        "badge": badge,
    }


def compare_with_design(test: Dict[str, Any], reference: Dict[str, Any]) -> Dict[str, Any]:
    """Shared web/desktop verdict for one unit.

    test is the output of ThermoEngine.evaluate_performance, reference comes from design_unit_reference.
    Efficiency is always judged; head and power only after conversion to the design speed.
    """
    design_eff = reference.get("poly_eff")
    if design_eff is None:
        reason = reference.get("missing_reason") or "Karşılaştırılacak tasarım noktası yok."
        return {
            "verdict_rows": [],
            "converted": None,
            "warnings": [],
            "performance_status": {
                "status": "REFERANS YOK",
                "color": "gray",
                "description": f"{reason} Uygunluk kararı verilmedi.",
                "recommendation": "Önce tasarım hesabını çalıştırın veya tasarım değerlerini girin.",
            },
        }

    rows = [_comparison_row("Politropik Verim", test["poly_eff"], design_eff, "%", judged=True)]
    warnings = []
    converted = None
    basis = "politropik verim"
    note = "Yük ve güç karara katılmadı: bunun için test devri ve tasarım (garanti) devri birlikte girilmelidir."
    test_rpm, design_rpm = test.get("test_speed_rpm"), test.get("design_speed_rpm")
    if test_rpm and design_rpm:
        rho_test, rho_design = test["inlet_density_kgm3"], reference.get("inlet_density_kgm3")
        conversion = evaluate_ptc10_similarity_and_conversion(
            {
                "speed_rpm": test_rpm,
                "flow_m3s": test["flow_kgs"] / rho_test,
                "head_kj_kg": test["poly_head_kj_kg"],
                "power_kw": test["shaft_power_kw"],
                "poly_eff": test["poly_eff"],
                "density_kgm3": rho_test,
            },
            {"speed_rpm": design_rpm, "density_kgm3": rho_design},
        )
        converted = {
            "speed_ratio": conversion["speed_ratio"],
            "flow_m3s": conversion["converted_flow_m3s"],
            "head_kj_kg": conversion["converted_head_kj_kg"],
            "power_kw": conversion["converted_power_kw"] if rho_design else None,
        }
        judged = []
        if reference.get("poly_head_kj_kg") is not None:
            rows.append(_comparison_row(
                "Politropik Yük (tasarım devrinde)", converted["head_kj_kg"], reference["poly_head_kj_kg"], "kJ/kg", judged=True
            ))
            judged.append("yük")
        if rho_design and reference.get("shaft_power_kw") is not None:
            rows.append(_comparison_row(
                "Mil Gücü (tasarım devri ve yoğunluğunda)", converted["power_kw"], reference["shaft_power_kw"], "kW", judged=True
            ))
            judged.append("güç")
        if rho_design and reference.get("flow_kgs"):
            flow_row = _comparison_row(
                "Emiş Hacimsel Debisi (tasarım devrinde)",
                converted["flow_m3s"] * 3600.0, reference["flow_kgs"] / rho_design * 3600.0, "m³/h",
            )
            rows.append(flow_row)
            if abs(flow_row["dev_pct"]) > SCREENING_CRIT_PCT:
                warnings.append(
                    f"Tasarım devrine dönüştürülmüş debi tasarım debisinden %{flow_row['dev_pct']:+.1f} farklı; yük ve güç "
                    "sapmasının bir kısmı arızadan değil, farklı çalışma noktasından kaynaklanabilir."
                )
        basis = "politropik verim" + (f" ile tasarım devrine dönüştürülmüş {' ve '.join(judged)}" if judged else "")
        missing = [name for name in ("yük", "güç") if name not in judged]
        note = f"Tasarım verisi eksik olduğundan karara katılmayan: {', '.join(missing)}." if missing else ""

    statuses = {row["status"] for row in rows}
    if "CRITICAL" in statuses:
        status = {
            "status": "KRİTİK",
            "color": "red",
            "description": f"Tasarımdan sapma ±%5 bandını aşıyor (karar ölçütü: {basis}).",
            "recommendation": "Kompresör iç sızdırmazlıkları, kirlenme (fouling) ve saha enstrümantasyon kalibrasyonu incelenmelidir.",
        }
    elif "WARNING" in statuses:
        status = {
            "status": "DİKKAT",
            "color": "orange",
            "description": f"Tasarımdan sapma ±%2 bandını aşıyor (karar ölçütü: {basis}).",
            "recommendation": "Performans trend izleme sıklığını artırın ve sınır koşullarını doğrulayın.",
        }
    else:
        status = {
            "status": "UYGUN",
            "color": "green",
            "description": f"Tasarımdan sapma ±%2 bandı içinde (karar ölçütü: {basis}).",
            "recommendation": "Rutin izlemeye devam edin." if converted else (
                "Rutin izlemeye devam edin; yük ve gücün de değerlendirilmesi için test devri ile "
                "tasarım (garanti) devri değerlerini girin."
            ),
        }
    status["description"] = " ".join(filter(None, (status["description"], note, _BAND_NOTE)))
    return {"verdict_rows": rows, "converted": converted, "warnings": warnings, "performance_status": status}


def evaluate_field_performance(
    field_data: Dict[str, Any],
    design_reference: Optional[Dict[str, Any]] = None,
    engine: Optional[ThermoEngine] = None,
) -> Dict[str, Any]:
    """
    Evaluate the test data of one compressor unit and screen it against that unit's design values.

    field_data supports:
    - p_in, p_in_unit (default: 'bar(a)')
    - p_out, p_out_unit (default: 'bar(a)')
    - t_in, t_in_unit (default: '°C')
    - t_out, t_out_unit (default: '°C')
    - flow, flow_unit ('kg/s', 'kg/h', 'Sm³/h', 'Nm³/h', 'MMSCFD', 'MMSCMD', 'm³/h')
    - gas_comp
    - eos_model / eos_method
    - mech_eff (default: 98.0), therm_eff (default: 35.0), fuel_flow_kgh (optional measured fuel)
    - test_speed_rpm, design_speed_rpm (optional; both are needed to judge head and power)
    - ambient_temp / t_amb, ambient_pressure, humidity, altitude
    """
    engine = engine or ThermoEngine()
    design_reference = design_reference or {}

    # ASME PTC-10 evaluates an uncooled compressor section. A multi-stage train with
    # intercooling cannot be collapsed into one polytropic section: doing so compares a
    # single-section head/power against the whole-train design and falsely reports a
    # critical deviation. Require an explicit stage_index in that case.
    stages_list = design_reference.get("stages")
    if _is_intercooled_train(stages_list) and _resolve_stage_index(field_data.get("stage_index"), stages_list) is None:
        raise ValueError(
            "Ara soğutuculu çok kademeli kompresör treni tek bir politropik kesit olarak "
            "değerlendirilemez. ASME PTC-10 gereği her soğutulmuş bölüm ayrı doğrulanmalıdır; "
            "lütfen stage_index ile ilgili kademeyi seçin (0..N-1)."
        )

    p_in_u = str(field_data.get("p_in_unit", "bar(a)"))
    p_out_u = str(field_data.get("p_out_unit", "bar(a)"))
    t_in_u = str(field_data.get("t_in_unit", "°C"))
    t_out_u = str(field_data.get("t_out_unit", "°C"))
    flow_u = str(field_data.get("flow_unit", "kg/s")).strip()

    amb_press = float(
        field_data.get(
            "ambient_pressure",
            design_reference.get("ambient_pressure", 101.325),
        )
    )
    altitude = float(
        field_data.get(
            "altitude",
            design_reference.get("altitude", 0.0),
        )
    )
    site_pa = site_ambient_pressure_pa({"ambient_pressure": amb_press, "altitude": altitude})
    p1_pa = UnitSystem.convert_pressure(float(field_data.get("p_in", 1.0)), p_in_u, "Pa", ambient_pressure_pa=site_pa)
    p2_pa = UnitSystem.convert_pressure(float(field_data.get("p_out", 2.0)), p_out_u, "Pa", ambient_pressure_pa=site_pa)
    p1_bara = p1_pa / 1e5
    p2_bara = p2_pa / 1e5
    t1_k = UnitSystem.convert_temperature(float(field_data.get("t_in", 20.0)), t_in_u, "K")
    t2_k = UnitSystem.convert_temperature(float(field_data.get("t_out", 50.0)), t_out_u, "K")
    t1_c = UnitSystem.convert_temperature(t1_k, "K", "°C")
    t2_c = UnitSystem.convert_temperature(t2_k, "K", "°C")

    if p1_pa <= 0 or p2_pa <= p1_pa:
        raise ValueError("Çıkış mutlak basıncı giriş mutlak basıncından büyük ve pozitif olmalıdır (PR > 1.0).")

    raw_eos = str(
        field_data.get("eos_model")
        or field_data.get("eos_method")
        or design_reference.get("eos_model")
        or design_reference.get("eos_method")
        or "coolprop"
    ).strip().lower()
    eos_method = _PERF_EOS_ALIASES.get(raw_eos, "coolprop")
    gas_comp = field_data.get("gas_comp") or design_reference.get("gas_comp") or {"METHANE": 100.0}
    fuel_errors = fuel_gas_errors(field_data)
    if fuel_errors:
        raise ValueError(" ".join(fuel_errors))
    gas_obj = engine._create_gas_object(gas_comp, eos_method)

    # Real EOS / MW flow conversion to kg/s
    flow_raw = float(field_data.get("flow", 10.0))
    if flow_raw <= 0 or not math.isfinite(flow_raw):
        raise ValueError("Gaz debisi pozitif bir sayı olmalıdır.")

    u_low = flow_u.lower()
    std_canon = _canonical_std_flow_unit(flow_u)
    if u_low == "kg/s":
        flow_kgs = flow_raw
    elif u_low in ("kg/h", "kgh"):
        flow_kgs = flow_raw / 3600.0
    elif u_low in ("m³/h", "m3/h", "acmh"):
        inlet_state = engine.thermo_solver.get_properties(p1_pa, t1_k, gas_obj, eos_method)
        rho_in = float(getattr(inlet_state, "density", 0.0) or 0.0)
        if rho_in <= 0:
            mw_kg = _estimate_mixture_mw_g_mol(gas_comp) / 1000.0
            rho_in = (p1_pa * mw_kg) / (R_UNIVERSAL_J_MOL_K * max(t1_k, 1.0))
        flow_kgs = (flow_raw / 3600.0) * rho_in
    elif std_canon is not None:
        flow_kgs = float(engine.convert_flow_to_kgs(flow_raw, std_canon, gas_obj, eos_method))
    else:
        raise ValueError(f"Desteklenmeyen debi birimi: {flow_u}")

    # Resolve turbine thermal efficiency or measured fuel mass flow (kg/h)
    design_hr = float(design_reference.get("heat_rate", 0.0) or 0.0)
    inferred_design_therm_eff = (3600.0 / design_hr * 100.0) if design_hr > 0 else 35.0
    expected_therm_eff = _to_percent(
        field_data.get("therm_eff", design_reference.get("therm_eff", inferred_design_therm_eff)),
        35.0,
    )

    measured_fuel = field_data.get("fuel_flow_kgh", field_data.get("fuel_flow"))
    raw_driver_mode = str(field_data.get("driver_mode", "")).strip().lower()
    if measured_fuel is not None and float(measured_fuel) > 0:
        driver_mode = "fuel_flow"
        driver_val = float(measured_fuel)
    elif raw_driver_mode in ("fuel_flow", "fuel_kgh") and field_data.get("driver_val") is not None:
        driver_mode = "fuel_flow"
        driver_val = float(field_data.get("driver_val"))
    else:
        driver_mode = "turb_eff"
        driver_val = (
            float(field_data["driver_val"])
            if (raw_driver_mode == "turb_eff" and field_data.get("driver_val") is not None)
            else expected_therm_eff
        )

    amb_temp = float(
        field_data.get(
            "ambient_temp",
            field_data.get("t_amb", design_reference.get("ambient_temp", 15.0)),
        )
    )
    humidity = float(
        field_data.get(
            "humidity",
            design_reference.get("humidity", 60.0),
        )
    )

    perf_inputs = {
        "p1_pa": p1_pa,
        "t1_k": t1_k,
        "p2_pa": p2_pa,
        "t2_k": t2_k,
        "flow_kgs": flow_kgs,
        "gas_comp": gas_comp,
        "eos_method": eos_method,
        "mech_eff": float(field_data.get("mech_eff", design_reference.get("mech_eff", 98.0))),
        "test_speed_rpm": field_data.get("test_speed_rpm"),
        "design_speed_rpm": field_data.get("design_speed_rpm"),
        "driver_mode": driver_mode,
        "driver_val": driver_val,
        "fuel_gas_comp": field_data.get("fuel_gas_comp"),
        "site_correction_inputs": {
            "ambient_temp_c": amb_temp,
            "ambient_pressure_kpa": amb_press,
            "relative_humidity_pct": humidity,
            "altitude_m": altitude,
        },
    }

    raw_results = engine.evaluate_performance(perf_inputs)

    # Reference of one unit: the whole uncooled train, or the selected stage
    reference = design_unit_reference(design_reference, field_data.get("stage_index"))
    active_ref = dict(design_reference)
    stage_idx = _resolve_stage_index(field_data.get("stage_index"), stages_list)
    if stage_idx is not None:
        stage = stages_list[stage_idx]
        active_ref["p_in_bar"] = stage.get("p_in_bar", active_ref.get("p_in_bar"))
        active_ref["p_out_bar"] = stage.get("p_out_bar", active_ref.get("p_out_bar"))
        active_ref["t_in_c"] = _stage_temperature_c(stage, "t_in_c", "t_in")

    # Resolve design reference values in consistent SI/engineering units: bar(a), °C, kg/s, kJ/kg, kW
    if "p_in_bar" in active_ref and active_ref.get("p_in_bar") is not None:
        design_p_in_bara = float(active_ref["p_in_bar"])
    elif "p_in" in active_ref and active_ref.get("p_in") is not None:
        ref_pin_u = str(active_ref.get("p_in_unit", "bar(a)"))
        design_p_in_bara = UnitSystem.convert_pressure(float(active_ref["p_in"]), ref_pin_u, "bar(a)", ambient_pressure_pa=site_ambient_pressure_pa(active_ref))
    else:
        design_p_in_bara = None

    if "p_out_bar" in active_ref and active_ref.get("p_out_bar") is not None:
        design_p_out_bara = float(active_ref["p_out_bar"])
    elif "p_out" in active_ref and active_ref.get("p_out") is not None:
        ref_pout_u = str(active_ref.get("p_out_unit", "bar(a)"))
        design_p_out_bara = UnitSystem.convert_pressure(float(active_ref["p_out"]), ref_pout_u, "bar(a)", ambient_pressure_pa=site_ambient_pressure_pa(active_ref))
    else:
        design_p_out_bara = None

    design_t_in_c = _first_number(active_ref, "t_in_c")
    if (
        reference.get("inlet_density_kgm3") is None
        and raw_results["test_speed_rpm"]
        and raw_results["design_speed_rpm"]
        and design_p_in_bara is not None
        and design_t_in_c is not None
    ):
        design_gas = (
            design_reference.get("gas_comp")
            or (design_reference.get("input_signature") or {}).get("gas_comp")
            or gas_comp
        )
        reference["inlet_density_kgm3"] = engine.thermo_solver.get_properties(
            design_p_in_bara * 1e5, design_t_in_c + 273.15, engine._create_gas_object(design_gas, eos_method), eos_method
        ).density

    actual_head = float(raw_results.get("poly_head_kj_kg", 0.0))
    actual_pwr = float(raw_results.get("shaft_power_kw", 0.0))
    design_pwr = reference.get("shaft_power_kw")

    # Raw readings against the design of one unit: information only, the verdict is in verdict_rows
    comparison_items = [
        _comparison_row("Giriş Basıncı", p1_bara, design_p_in_bara, "bar(a)"),
        _comparison_row("Çıkış Basıncı", p2_bara, design_p_out_bara, "bar(a)"),
        _comparison_row("Çıkış Sıcaklığı", t2_c, reference.get("t_out_c"), "°C", in_kelvin=True),
        _comparison_row("Gaz Debisi", flow_kgs, reference.get("flow_kgs"), "kg/s"),
        _comparison_row("Politropik Yük (Head)", actual_head, reference.get("poly_head_kj_kg"), "kJ/kg"),
        _comparison_row("Mil Gücü", actual_pwr, design_pwr, "kW"),
    ]
    verdict = compare_with_design(raw_results, reference)

    # Efficiency, heat-rate, and power deviations for PDF report & UI KPIs
    actual_poly_eff = float(raw_results.get("poly_eff", 0.0))
    design_poly_eff = reference.get("poly_eff")
    dev_poly_eff = round(_pct_dev(actual_poly_eff, design_poly_eff), 2) if design_poly_eff is not None else None

    # None: the entered fuel has no heating value, so the efficiency and heat rate are unknown
    actual_therm_eff = raw_results["turb_eff"]
    dev_therm_eff = round(_pct_dev(actual_therm_eff, expected_therm_eff), 2) if actual_therm_eff is not None else None

    actual_hr = raw_results["actual_heat_rate"]
    expected_hr = (
        design_hr
        if design_hr > 0
        else ((3600.0 / (expected_therm_eff / 100.0)) if expected_therm_eff > 0 else actual_hr or 0.0)
    )
    dev_hr = round(_pct_dev(actual_hr, expected_hr), 2) if actual_hr is not None else None
    dev_pwr = round(_pct_dev(actual_pwr, design_pwr), 2) if design_pwr else None
    if driver_mode == "turb_eff" and not design_reference:
        # Efficiency was entered, not measured: comparing it with itself says nothing
        dev_therm_eff = dev_hr = None

    raw_results["comparison"] = comparison_items
    raw_results["verdict_rows"] = verdict["verdict_rows"]
    raw_results["converted"] = verdict["converted"]
    raw_results["warnings"] = [*raw_results.get("warnings", []), *verdict["warnings"]]
    raw_results["eos_model"] = eos_method
    raw_results["flow_kgs"] = round(flow_kgs, 4)
    raw_results["p_in_bar"] = round(p1_bara, 3)
    raw_results["p_out_bar"] = round(p2_bara, 3)
    raw_results["t_in_c"] = round(t1_c, 2)
    raw_results["t_out_c"] = round(t2_c, 2)
    raw_results["corrected_power_kw"] = round(float(raw_results.get("corrected_power_kw", actual_pwr)), 1)

    # ReportGenerator.generate_performance_report contract fields
    raw_results["actual_poly_eff"] = round(actual_poly_eff, 2)
    raw_results["design_poly_eff"] = round(design_poly_eff, 2) if design_poly_eff is not None else None
    raw_results["deviation_poly_eff"] = dev_poly_eff
    raw_results["actual_therm_eff"] = round(actual_therm_eff, 2) if actual_therm_eff is not None else None
    raw_results["expected_therm_eff"] = round(expected_therm_eff, 2)
    raw_results["deviation_therm_eff"] = dev_therm_eff
    raw_results["expected_heat_rate"] = round(expected_hr, 1)
    raw_results["deviation_heat_rate"] = dev_hr
    raw_results["actual_power"] = round(actual_pwr, 1)
    raw_results["expected_power"] = round(design_pwr, 1) if design_pwr is not None else None
    raw_results["deviation_power"] = dev_pwr
    raw_results["performance_status"] = verdict["performance_status"]

    return raw_results


def evaluate_ptc10_performance(
    field_data: Optional[Dict[str, Any]] = None,
    design_reference: Optional[Dict[str, Any]] = None,
    *,
    test_data: Optional[Dict[str, Any]] = None,
    design_point: Optional[Dict[str, Any]] = None,
    engine: Optional[ThermoEngine] = None,
) -> Dict[str, Any]:
    """Web API & service adapter accepting both (field_data, design_reference) and (test_data=, design_point=)."""
    actual_field = field_data if field_data is not None else (test_data or {})
    actual_design = design_reference if design_reference is not None else design_point
    return evaluate_field_performance(actual_field, actual_design, engine=engine)
