"""
Pilot-operated pressure relief valve sizing (API 520 Part I Section 7).

Preliminary sizing uses the same Kd as spring-loaded valves (gas 0.975,
liquid 0.65); a higher certified Kd needs the manufacturer's data.

Also, pilot valves can operate closer to set pressure and
have lower blowdown (typically 3-5% vs 7-15% for conventional).
"""
import math
from typing import Dict, Optional, Union
from .valve_selection import select_orifice
from .constants import (
    LIQUID_FORMULA_CONSTANT, GAS_SUBCRITICAL_CONSTANT,
    PRELIM_KD_GAS, PRELIM_KD_LIQUID, PRELIM_KD_TWO_PHASE,
)


KD_GAS = PRELIM_KD_GAS
KD_LIQUID = PRELIM_KD_LIQUID
KD_TWO_PHASE = PRELIM_KD_TWO_PHASE


def calculate_pilot_gas_area(
    w_lb_h: float,
    p1_psia: float,
    p2_psia: float,
    t_rankine: float,
    z: float,
    mw: float,
    k: float,
    kc: float = 1.0,
    kb: Optional[float] = None,
    set_pressure_psig: Optional[float] = None,
    num_valves: int = 1,
    overpressure_pct: float = 10.0,
) -> Dict[str, Union[float, str]]:
    """
    Calculate required orifice area for a pilot-operated gas relief valve.

    Uses the preliminary gas Kd. Pilot-operated capacity is
    essentially independent of backpressure, so Kb = 1.0 unless the caller
    supplies an explicit engineering override. In particular the
    subcritical equation (F2 form) already accounts for backpressure and
    takes no Kb term — mirroring the conventional-valve treatment in
    ``core.gas_relief``. ``set_pressure_psig`` / ``overpressure_pct`` are
    accepted for interface compatibility and currently unused.
    """
    from .gas_relief import calculate_c_coefficient, calculate_f2_coefficient

    p_cf = p1_psia * ((2.0 / (k + 1.0)) ** (k / (k - 1.0)))
    flow_type = "CRITICAL" if p2_psia <= p_cf else "SUBCRITICAL"

    kb_eff = 1.0 if kb is None else kb

    if flow_type == "CRITICAL":
        c = calculate_c_coefficient(k)
        term_sqrt = math.sqrt((z * t_rankine) / mw)
        a_req = (w_lb_h / (c * KD_GAS * p1_psia * kb_eff * kc)) * term_sqrt
    else:
        # Subcritical gas relief per API 520 Part I Eq 16:
        # Kb does NOT appear because F2 directly accounts for backpressure
        r = p2_psia / p1_psia
        f2 = calculate_f2_coefficient(k, r)
        term_sqrt = math.sqrt((z * t_rankine) / (mw * p1_psia * (p1_psia - p2_psia)))
        a_req = (w_lb_h / (GAS_SUBCRITICAL_CONSTANT * f2 * KD_GAS * kc)) * term_sqrt

    a_req_per_valve = a_req / num_valves
    letter, selected_area = select_orifice(a_req_per_valve)

    return {
        'Flow_Type': flow_type,
        'Kd': KD_GAS,
        'Kb': kb_eff,
        'Required_Area_sqin': a_req_per_valve,
        'Selected_Orifice_Letter': letter,
        'Selected_Orifice_Area_sqin': selected_area,
        'Num_Valves': num_valves,
    }


def calculate_pilot_liquid_area(
    q_gpm: float,
    p1_psia: float,
    p2_psia: float,
    g: float,
    mu_cp: float,
    kw: float = 1.0,
    num_valves: int = 1,
) -> Dict[str, Union[float, str]]:
    """
    Calculate required orifice area for a pilot-operated liquid relief valve.
    
    Uses the preliminary liquid Kd.
    """
    from .liquid_relief import calculate_reynolds, viscosity_correction_factor, select_orifice as _select

    delta_p = p1_psia - p2_psia
    if delta_p <= 0:
        raise ValueError("Relieving pressure must be greater than back pressure.")

    a_req_no_visc = (q_gpm / (LIQUID_FORMULA_CONSTANT * KD_LIQUID * kw * 1.0)) * math.sqrt(g / delta_p)
    a_req_no_visc_per_valve = a_req_no_visc / num_valves

    letter, selected_area = _select(a_req_no_visc_per_valve)

    if isinstance(selected_area, float):
        re = calculate_reynolds(q_gpm / num_valves, g, mu_cp, selected_area)
        kv, _ = viscosity_correction_factor(re, mu_cp)
        a_req_final = (q_gpm / (LIQUID_FORMULA_CONSTANT * KD_LIQUID * kw * kv)) * math.sqrt(g / delta_p)
        a_req_final_per_valve = a_req_final / num_valves
        final_letter, final_selected_area = _select(a_req_final_per_valve)

        converged = False
        for _ in range(5):
            if isinstance(final_selected_area, float):
                re = calculate_reynolds(q_gpm / num_valves, g, mu_cp, final_selected_area)
                kv, _ = viscosity_correction_factor(re, mu_cp)
                a_req_final = (q_gpm / (LIQUID_FORMULA_CONSTANT * KD_LIQUID * kw * kv)) * math.sqrt(g / delta_p)
                a_req_final_per_valve = a_req_final / num_valves
                new_letter, new_selected_area = _select(a_req_final_per_valve)
                if new_letter == final_letter:
                    converged = True
                    break
                final_letter, final_selected_area = new_letter, new_selected_area
    else:
        kv = 1.0
        re = float('inf')
        a_req_final = a_req_no_visc
        a_req_final_per_valve = a_req_no_visc_per_valve
        final_letter = letter
        final_selected_area = selected_area
        converged = True

    return {
        'Kd': KD_LIQUID,
        'Reynolds_Number': re,
        'Kv': kv,
        'Required_Area_sqin': a_req_final_per_valve,
        'Selected_Orifice_Letter': final_letter,
        'Selected_Orifice_Area_sqin': final_selected_area,
        'Num_Valves': num_valves,
        'Orifice_Iteration_Converged': converged,
    }


__all__ = [
    "calculate_pilot_gas_area",
    "calculate_pilot_liquid_area",
    "KD_GAS",
    "KD_LIQUID",
    "KD_TWO_PHASE",
]