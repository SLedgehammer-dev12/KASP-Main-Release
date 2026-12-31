"""PSV / relief valve integration adapter (API 520/521).

Vendored engine: PSV Sizing Suite core (MIT).
The adapter accepts KASP SI inputs (bar, °C, kg/s) and converts them to the
US-unit contract expected by the upstream API 520 engine.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List

from kasp.core.constants import R_UNIVERSAL_J_MOL_K, SUPPORTED_GASES
from kasp.core.mixture import GasMixtureBuilder
from kasp.integrations.base import ModuleManifest, module_response
from kasp.integrations.psv.vendor.core.advanced_sizing import get_water_sat_temp_f
from kasp.integrations.psv.vendor.core.engine import ReliefCase, size_relief_case
from kasp.integrations.psv.vendor.core.engine import STANDARD_EDITION
from kasp.integrations.psv.vendor.core.thermo_props import ideal_gas_mw_k, mole_fractions
from kasp.integrations.psv.vendor.core.valve_selection import API_ORIFICE_AREAS

BAR_TO_PSIA = 14.5037738
KGS_TO_LB_H = 7936.64144
ATM_PSIA = 14.6959488

_API526_OUTLET_ID_IN = {
    "D": 2.067,
    "E": 2.067,
    "F": 2.067,
    "G": 3.068,
    "H": 3.068,
    "J": 4.026,
    "K": 4.026,
    "L": 6.065,
    "M": 6.065,
    "N": 6.065,
    "P": 6.065,
    "Q": 7.981,
    "R": 10.020,
    "T": 10.020,
}


def _coolprop_composition(composition: Dict[str, Any]) -> Dict[str, float]:
    """Convert KASP canonical mol% composition to CoolProp names + mole fractions."""
    if not composition:
        return {}
    amounts = {name: _number(composition, name, 0.0) for name in composition}
    for name, amount in amounts.items():
        if amount < 0:
            raise ValueError(f"PSV gaz bileşimi geçersiz: {name} = {amount:g}. Negatif oran girilemez.")
    total = sum(amounts.values())
    if total <= 0:
        return {}
    result = {}
    for name, amount in amounts.items():
        fraction = amount / total
        if fraction <= 0:
            continue
        canonical = GasMixtureBuilder._canonicalize_composition({name: 1.0})
        key = next(iter(canonical.keys()))
        cp_name = SUPPORTED_GASES.get(key)
        if cp_name:
            result[cp_name] = result.get(cp_name, 0.0) + fraction
    return result


def _number(payload: Dict[str, Any], key: str, default=None):
    """Read an optional number; a value that is present but unusable is an error, not the default."""
    value = payload.get(key)
    if value is None or value == "":
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = math.nan
    if not math.isfinite(number):
        raise ValueError(f"PSV girdisi geçersiz: {key} = {value!r}. Sonlu bir sayı girin.")
    return number


def ideal_gas_k(composition: Dict[str, Any], t_c: float) -> float:
    """Ideal-gas Cp/Cv of a KASP mol% composition."""
    return ideal_gas_mw_k(mole_fractions(_coolprop_composition(composition)), t_c + 273.15)[1]


def vent_exit_state(
    mass_flow_kgs: float, area_m2: float, p_atm_bar: float, t_k: float, mw_g_mol: float, k: float
) -> Dict[str, Any]:
    """Ideal-gas state at an atmospheric vent outlet.

    Continuity at atmospheric pressure gives the velocity until it reaches the speed of
    sound. Above that the outlet is choked: the velocity stays sonic and the outlet
    pressure rises until rho * c * A carries the flow.
    """
    r = R_UNIVERSAL_J_MOL_K / (mw_g_mol * 1e-3)
    rho_atm = p_atm_bar * 1e5 / (r * t_k)
    velocity = mass_flow_kgs / (rho_atm * area_m2)
    sonic = math.sqrt(k * r * t_k)
    return {
        "atm_gas_density_kgm3": round(rho_atm, 4),
        "vent_exit_velocity_ms": round(min(velocity, sonic), 2),
        "vent_exit_choked": velocity > sonic,
        "vent_outlet_pressure_bar": round(p_atm_bar * max(1.0, velocity / sonic), 3),
    }


def vent_choked_warnings(state: Dict[str, Any], back_pressure_bar: float) -> List[str]:
    """Warn when the choked outlet pressure is above the back pressure used for sizing."""
    if not state["vent_exit_choked"] or state["vent_outlet_pressure_bar"] <= back_pressure_bar:
        return []
    return [
        f"Tahliye çıkışı boğuluyor (ön kontrol): çıkış hızı ses hızında ({state['vent_exit_velocity_ms']:.0f} m/s), "
        f"çıkış ağzı basıncı yaklaşık {state['vent_outlet_pressure_bar']:.1f} bar(a), hesapta kullanılan karşı "
        f"basınçtan ({back_pressure_bar:.2f} bar(a)) yüksek. Çıkış hattı çapını ve karşı basıncı kontrol edin."
    ]


class PSVAdapter:
    manifest = ModuleManifest(
        id="psv",
        name="PSV / Relief Valve Sizing",
        version="2.4.0",
        description="API 520 Part I / API 521 preliminary relief valve sizing, fire case and thermal expansion screening.",
        standards=["API 520 Part I (2020)", "API 521 (2020)", "ASME Section XIII"],
        source="PSV Sizing Suite (MIT)",
        capabilities=["gas", "liquid", "steam", "fire_wetted", "fire_unwetted", "thermal_expansion", "two_phase"],
    )

    def input_schema(self) -> Dict[str, Any]:
        return {
            "service": "gas | liquid | steam | fire_wetted | fire_unwetted | thermal_expansion | two_phase",
            "p1_bar": "Relieving pressure, bar(a). If omitted, derived from set_pressure_bar and overpressure_pct.",
            "p2_bar": "Total back pressure, bar(a). Defaults to p_atm_bar (Design Tab atmospheric pressure).",
            "p_atm_bar": "Atmospheric pressure, bar(a). Default 1.01325 (coupled from Design Tab).",
            "ambient_temp_c": "Ambient atmospheric temperature, °C. Default 15.0 (coupled from Design Tab).",
            "set_pressure_bar": "Set pressure, bar(g). Optional.",
            "overpressure_pct": "Default 10.0",
            "mass_flow_kgs": "Gas/steam mass flow, kg/s",
            "t_c": "Relieving temperature, °C (required for gas, steam and fire_wetted; not used for liquid)",
            "composition": "KASP gas composition, mol%",
            "z": "Optional Z override",
            "mw": "Optional MW override, g/mol",
            "k": "Optional ideal-gas Cp/Cv override",
            "a_wetted_sqft, heat_of_vap_btu_lb, f_factor, adequate_drainage": "fire_wetted: wetted area ft², latent heat Btu/lb, environment factor (default 1.0), true only with adequate drainage and firefighting",
            "a_exposed_sqft, t_gas_c, t_wall_c": "fire_unwetted: exposed area ft², gas temperature at relieving pressure °C, wall temperature °C (default 593)",
            "q_gpm": "Liquid flow, US gpm (liquid, thermal_expansion)",
            "g": "Liquid specific gravity (liquid, thermal_expansion)",
            "expansion_coeff_per_f, heat_input_btu_h, cp_btu_lb_f": "thermal_expansion when q_gpm is not given: cubic expansion 1/°F, heat input Btu/h, specific heat Btu/lb°F",
            "valve_type": "conventional | balanced_bellows | pilot",
            "num_valves": "Default 1",
            "pipe_id_in": "Optional inlet pipe ID, inch (API 520 Part II check)",
            "pipe_length_ft": "Optional inlet pipe length, ft",
        }

    def calculate(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        service = str(payload.get("service", "gas")).strip().lower()
        warnings: List[str] = []
        p_atm_bar = _number(payload, "p_atm_bar", ATM_PSIA / BAR_TO_PSIA)
        if p_atm_bar <= 0.05:
            raise ValueError(f"Atmosfer basıncı geçersiz: {p_atm_bar} bar(a).")
        atm_psia = p_atm_bar * BAR_TO_PSIA
        ambient_temp_c = _number(payload, "ambient_temp_c", 15.0)
        p2_bar = _number(payload, "p2_bar", p_atm_bar)
        if p2_bar < 0:
            raise ValueError(f"PSV karşı basıncı negatif olamaz: {p2_bar} bar(a).")
        overpressure = _number(payload, "overpressure_pct", 10.0)
        set_bar_g = _number(payload, "set_pressure_bar_g")
        if set_bar_g is None:
            set_bar_g = _number(payload, "set_pressure_bar")
        p1_bar = _number(payload, "p1_bar")
        set_given = set_bar_g is not None and set_bar_g > 0
        if p1_bar is None and not set_given:
            raise ValueError("PSV basıncı eksik: p1_bar veya set_pressure_bar (sıfırdan büyük) girin.")
        if set_given:
            p1_from_set = set_bar_g * (1.0 + overpressure / 100.0) + p_atm_bar
            if p1_bar is None:
                p1_bar = p1_from_set
            elif abs(p1_bar - p1_from_set) > 0.01 * p1_from_set:
                warnings.append(
                    f"Girilen p1_bar ({p1_bar:.2f} bar(a)) ayar basıncıyla uyuşmuyor: ayar basıncı ve %{overpressure:g} "
                    f"aşırı basınç {p1_from_set:.2f} bar(a) verir. Hesap p1_bar ile yapıldı; girdileri düzeltin."
                )
        if p2_bar >= p1_bar:
            raise ValueError(
                f"PSV karşı basıncı ({p2_bar:.2f} bar(a)) tahliye basıncından ({p1_bar:.2f} bar(a)) küçük olmalı."
            )

        num_valves = max(1, int(_number(payload, "num_valves", 1)))
        common = {
            "p1_psia": p1_bar * BAR_TO_PSIA,
            "p2_psia": p2_bar * BAR_TO_PSIA,
            "set_pressure_psig": (set_bar_g * BAR_TO_PSIA) if set_given else None,
            "overpressure_pct": overpressure,
            "num_valves": num_valves,
            "valve_type": payload.get("valve_type", "conventional"),
            "capacity_certified": bool(payload.get("capacity_certified", True)),
            "atm_psia": atm_psia,
        }

        case_fields: Dict[str, Any] = {"service": service, **common}
        composition = payload.get("composition") or {}
        cp_composition = _coolprop_composition(composition)
        if cp_composition:
            case_fields["composition"] = cp_composition
            case_fields["fraction_type"] = "mole"

        if service in ("gas", "steam"):
            mass_flow = _number(payload, "mass_flow_kgs")
            if mass_flow is not None:
                case_fields["w_lb_h"] = mass_flow * KGS_TO_LB_H
            t_c = _number(payload, "t_c")
            if t_c is None:
                raise ValueError("PSV tahliye sıcaklığı eksik: t_c gerekli (tahliye basıncındaki sıcaklık, °C).")
            case_fields["t_rankine"] = (t_c + 273.15) * 1.8
            if service == "steam":
                case_fields["use_napier"] = bool(payload.get("use_napier", True))
                if p1_bar < 220.6:  # no saturation temperature above the critical pressure
                    t_sat_c = (get_water_sat_temp_f(common["p1_psia"]) - 32.0) / 1.8
                    if t_c < t_sat_c - 1.0:
                        raise ValueError(
                            f"Buhar sıcaklığı ({t_c:g} °C), {p1_bar:.2f} bar(a) tahliye basıncındaki doyma sıcaklığının "
                            f"({t_sat_c:.1f} °C) altında; akışkan buhar değil. Doymuş buhar için doyma sıcaklığını girin."
                        )
            else:
                case_fields["use_napier"] = False
                # Let the core auto-compute z/mw/k from composition when possible.
                if payload.get("z") not in (None, ""):
                    case_fields["z"] = _number(payload, "z")
                if payload.get("mw") not in (None, ""):
                    case_fields["mw"] = _number(payload, "mw")
                if payload.get("k") not in (None, ""):
                    case_fields["k"] = _number(payload, "k")
        elif service == "liquid":
            case_fields["q_gpm"] = _number(payload, "q_gpm")
            case_fields["g"] = _number(payload, "g")
            case_fields["mu_cp"] = _number(payload, "mu_cp", 1.0)
            if payload.get("kw") not in (None, ""):
                case_fields["kw"] = _number(payload, "kw")
        elif service in ("fire_wetted", "fire_unwetted"):
            for key in ("z", "mw", "k"):
                if payload.get(key) not in (None, ""):
                    case_fields[key] = _number(payload, key)
            t_key = "t_c" if service == "fire_wetted" else "t_gas_c"
            t_c = _number(payload, t_key)
            if t_c is None:
                raise ValueError(f"Yangın durumu için {t_key} gerekli.")
            case_fields["t_rankine"] = (t_c + 273.15) * 1.8
            if service == "fire_wetted":
                case_fields["a_wetted_sqft"] = _number(payload, "a_wetted_sqft")
                case_fields["heat_of_vap_btu_lb"] = _number(payload, "heat_of_vap_btu_lb")
                case_fields["f_factor"] = _number(payload, "f_factor", 1.0)
                # Only an explicit true selects the lower heat input.
                case_fields["adequate_drainage"] = payload.get("adequate_drainage") is True
            else:
                case_fields["a_exposed_sqft"] = _number(payload, "a_exposed_sqft")
                t_wall_c = _number(payload, "t_wall_c")
                if t_wall_c is None:
                    t_wall_c = 593.0
                    warnings.append("Cidar sıcaklığı girilmedi; karbon çeliği için 593 °C kullanıldı (ön kontrol).")
                case_fields["t_wall_rankine"] = (t_wall_c + 273.15) * 1.8
        elif service == "thermal_expansion":
            for key in ("q_gpm", "g", "expansion_coeff_per_f", "heat_input_btu_h", "cp_btu_lb_f"):
                case_fields[key] = _number(payload, key)
        elif service == "two_phase":
            case_fields["w_lb_h"] = (_number(payload, "mass_flow_kgs", 0.0) or 0.0) * KGS_TO_LB_H
            case_fields["p0_psia"] = common["p1_psia"]
            case_fields["p_back_psia"] = common["p2_psia"]
            case_fields["v0_ft3_lb"] = _number(payload, "v0_ft3_lb")
            case_fields["omega"] = _number(payload, "omega")
            if payload.get("v9_ft3_lb") not in (None, ""):
                case_fields["v9_ft3_lb"] = _number(payload, "v9_ft3_lb")
        else:
            raise ValueError(f"Desteklenmeyen PSV servisi: {service}")

        # Optional inlet piping screening (API 520 Part II)
        for key in ("pipe_id_in", "pipe_length_ft", "fittings_90deg", "fittings_45deg", "gate_valves", "roughness_in", "piping_density_lb_ft3", "piping_viscosity_cp", "remote_sensing"):
            if payload.get(key) is not None:
                case_fields[key] = payload[key]

        case = ReliefCase(**case_fields)
        raw = size_relief_case(case)
        raw["p_atm_bar"] = round(p_atm_bar, 5)
        raw["atm_psia"] = round(atm_psia, 4)
        raw["ambient_temp_c"] = round(ambient_temp_c, 2)

        if service == "gas":
            # An open valve passes the rated flow of its orifice, not the required flow.
            # Above the T orifice the flow is split over T valves.
            letter = raw["Selected_Orifice_Letter"]
            letter = letter if letter in _API526_OUTLET_ID_IN else "T"
            outlet_id_m = _API526_OUTLET_ID_IN[letter] * 0.0254
            vent = vent_exit_state(
                mass_flow / num_valves * API_ORIFICE_AREAS[letter] / raw["Required_Area_sqin"],
                math.pi * (outlet_id_m / 2.0) ** 2,
                p_atm_bar,
                max(180.0, min(500.0, ambient_temp_c + 273.15)),
                raw["mw_used"],
                raw["k_used"],
            )
            raw.update(vent)
            warnings.extend(vent_choked_warnings(vent, p2_bar))

        warnings.extend(raw["Result_Meta"]["Warnings"])
        return module_response(
            self,
            raw,
            warnings=warnings,
            provenance={
                "standard": STANDARD_EDITION,
                "source": "PSV Sizing Suite core (MIT)",
                "units_in": "bar(a), °C, kg/s",
                "units_engine": "psia, °R, lb/h",
            },
        )
