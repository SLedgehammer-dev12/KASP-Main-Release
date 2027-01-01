"""
KASP Pipe Sizing & Natural Gas Flow Calculations Core Module (kasp/core/pipe_sizing.py)
Embedded from Natural Gas Flow Calc project with ASME B36.10M & API 5L Standards:
- ASME B36.10M Dimensions (1/8" to 80" nominal sizes)
- API 5L Pipe Steel Grades & Specified Minimum Yield Strength (SMYS)
- ASME B31.8 / API 5L Barlow's Equation for Minimum Required Wall Thickness
- Churchill (1977) Friction Factor & Colebrook-White correlation
- Lee-Gonzalez-Eakin (1966) Natural Gas Dynamic Viscosity
- API RP 14E Gas Flow Erosion Velocity Limit (v_e = C / sqrt(rho))
- Optimum Commercial Pipe Selector with Weight & Velocity Minimization
"""

import math
from typing import Dict, Any, Callable, List, Optional, Tuple

# Boru Malzemeleri ve SMYS (Specified Minimum Yield Strength - MPa)
PIPE_MATERIALS: Dict[str, float] = {
    "API 5L Grade B": 241.0,
    "API 5L X42": 290.0,
    "API 5L X52": 359.0,
    "API 5L X60": 414.0,
    "API 5L X65": 448.0,
    "API 5L X70": 483.0,
    "API 5L X80": 555.0,
    "ASTM A53 Grade B": 241.0,
    "ASTM A106 Grade B": 241.0,
    "ASTM A312 TP316L": 210.0,
    "ASTM A335 P11": 205.0,
}

# Boru Mutlak Pürüzlülük Değerleri (metre cinsinden - commercial steel eps = 0.0457 mm)
PIPE_ROUGHNESS: Dict[str, float] = {
    "API 5L Grade B": 0.0457e-3,
    "API 5L X42": 0.0457e-3,
    "API 5L X52": 0.0457e-3,
    "API 5L X60": 0.0457e-3,
    "API 5L X65": 0.0457e-3,
    "API 5L X70": 0.0457e-3,
    "API 5L X80": 0.0457e-3,
    "ASTM A53 Grade B": 0.0457e-3,
    "ASTM A106 Grade B": 0.0457e-3,
    "ASTM A312 TP316L": 0.0015e-3,
    "ASTM A335 P11": 0.0457e-3,
}

# Fitting K Direnç Faktörleri
FITTING_K_FACTORS: Dict[str, float] = {
    "90_elbow": 0.30,
    "45_elbow": 0.20,
    "180_return": 0.50,
    "tee_through": 0.40,
    "tee_branch": 1.50,
    "ball_valve_full": 0.05,
    "check_valve": 2.00,
    "gate_valve": 0.15,
}

# ASME B36.10M Standard Pipe Dimensions (OD_mm and schedule wall thicknesses in mm)
ASME_B36_10M_DATA: Dict[str, Dict[str, Any]] = {
    "1/8": {"OD_mm": 10.29, "schedules": {"10": 1.24, "30": 1.45, "STD": 1.73, "40": 1.73, "XS": 2.41, "80": 2.41, "160": 3.15, "XXS": 4.83}},
    "1/4": {"OD_mm": 13.72, "schedules": {"10": 1.65, "30": 1.85, "STD": 2.24, "40": 2.24, "XS": 3.02, "80": 3.02, "160": 3.68, "XXS": 6.05}},
    "3/8": {"OD_mm": 17.14, "schedules": {"10": 1.65, "30": 1.85, "STD": 2.31, "40": 2.31, "XS": 3.20, "80": 3.20, "160": 4.01, "XXS": 6.40}},
    "1/2": {"OD_mm": 21.34, "schedules": {"5": 1.65, "10": 2.11, "30": 2.41, "STD": 2.77, "40": 2.77, "XS": 3.73, "80": 3.73, "160": 4.78, "XXS": 7.47}},
    "3/4": {"OD_mm": 26.67, "schedules": {"5": 1.65, "10": 2.11, "30": 2.41, "STD": 2.87, "40": 2.87, "XS": 3.91, "80": 3.91, "160": 5.56, "XXS": 7.82}},
    "1": {"OD_mm": 33.40, "schedules": {"5": 1.65, "10": 2.77, "30": 2.90, "STD": 3.38, "40": 3.38, "XS": 4.55, "80": 4.55, "160": 6.35, "XXS": 9.09}},
    "1 1/4": {"OD_mm": 42.16, "schedules": {"5": 1.65, "10": 2.77, "30": 2.97, "STD": 3.56, "40": 3.56, "XS": 4.85, "80": 4.85, "160": 6.35, "XXS": 9.70}},
    "1 1/2": {"OD_mm": 48.26, "schedules": {"5": 1.65, "10": 2.77, "30": 3.18, "STD": 3.68, "40": 3.68, "XS": 5.08, "80": 5.08, "160": 7.14, "XXS": 10.16}},
    "2": {"OD_mm": 60.32, "schedules": {"5": 1.65, "10": 2.77, "30": 3.18, "STD": 3.91, "40": 3.91, "XS": 5.54, "80": 5.54, "160": 8.74, "XXS": 11.07}},
    "2 1/2": {"OD_mm": 73.02, "schedules": {"5": 2.11, "10": 2.77, "30": 4.78, "STD": 5.16, "40": 5.16, "XS": 7.01, "80": 7.01, "160": 9.52, "XXS": 14.02}},
    "3": {"OD_mm": 88.90, "schedules": {"5": 2.11, "10": 3.05, "30": 4.78, "STD": 5.49, "40": 5.49, "XS": 7.62, "80": 7.62, "160": 11.13, "XXS": 15.24}},
    "3 1/2": {"OD_mm": 101.60, "schedules": {"5": 2.11, "10": 3.05, "30": 4.78, "STD": 5.74, "40": 5.74, "XS": 8.08, "80": 8.08}},
    "4": {"OD_mm": 114.30, "schedules": {"5": 2.11, "10": 3.05, "30": 4.78, "STD": 6.02, "40": 6.02, "XS": 8.56, "80": 8.56, "120": 11.13, "160": 13.49, "XXS": 17.12}},
    "5": {"OD_mm": 141.30, "schedules": {"5": 2.77, "10": 3.40, "STD": 6.55, "40": 6.55, "XS": 9.52, "80": 9.52, "120": 12.70, "160": 15.88, "XXS": 19.05}},
    "6": {"OD_mm": 168.28, "schedules": {"5": 2.77, "10": 3.40, "STD": 7.11, "40": 7.11, "XS": 10.97, "80": 10.97, "120": 14.27, "160": 18.26, "XXS": 21.95}},
    "8": {"OD_mm": 219.08, "schedules": {"5": 2.77, "10": 3.76, "20": 6.35, "30": 7.04, "STD": 8.18, "40": 8.18, "60": 10.31, "XS": 12.70, "80": 12.70, "100": 15.09, "120": 18.26, "140": 20.62, "160": 23.01, "XXS": 22.22}},
    "10": {"OD_mm": 273.00, "schedules": {"5": 3.40, "10": 4.19, "20": 6.35, "30": 7.80, "STD": 9.27, "40": 9.27, "60": 12.70, "XS": 12.70, "80": 15.09, "100": 18.26, "120": 21.44, "140": 25.40, "160": 28.58, "XXS": 25.40}},
    "12": {"OD_mm": 323.80, "schedules": {"5": 3.96, "10": 4.57, "20": 6.35, "30": 8.38, "STD": 9.52, "40": 10.31, "60": 14.27, "XS": 12.70, "80": 17.48, "100": 21.44, "120": 25.40, "140": 28.58, "160": 33.32, "XXS": 25.40}},
    "14": {"OD_mm": 355.60, "schedules": {"5": 3.96, "10": 6.35, "20": 7.92, "30": 9.52, "STD": 9.52, "40": 11.13, "60": 15.09, "XS": 12.70, "80": 19.05, "100": 23.83, "120": 27.79, "140": 31.75, "160": 35.71}},
    "16": {"OD_mm": 406.40, "schedules": {"5": 4.19, "10": 6.35, "20": 7.92, "30": 9.52, "STD": 9.52, "40": 12.70, "60": 16.66, "XS": 12.70, "80": 21.44, "100": 26.19, "120": 30.96, "140": 36.53, "160": 40.49}},
    "18": {"OD_mm": 457.20, "schedules": {"10": 6.35, "20": 7.92, "30": 11.13, "STD": 9.52, "40": 14.27, "60": 19.05, "XS": 12.70, "80": 23.83, "100": 29.36, "120": 34.92, "140": 39.67, "160": 45.24}},
    "20": {"OD_mm": 508.00, "schedules": {"10": 6.35, "20": 9.52, "30": 12.70, "STD": 9.52, "40": 15.09, "60": 20.62, "XS": 12.70, "80": 26.19, "100": 32.54, "120": 38.10, "140": 44.45, "160": 50.01}},
    "22": {"OD_mm": 558.80, "schedules": {"10": 6.35, "20": 9.52, "30": 12.70, "STD": 9.52, "60": 22.22, "XS": 12.70, "80": 28.58, "100": 34.92, "120": 41.28, "140": 47.62, "160": 53.98}},
    "24": {"OD_mm": 609.60, "schedules": {"10": 6.35, "20": 9.52, "30": 14.27, "STD": 9.52, "40": 17.48, "60": 24.61, "XS": 12.70, "80": 30.96, "100": 38.89, "120": 46.02, "140": 52.37, "160": 59.54}},
    "26": {"OD_mm": 660.40, "schedules": {"10": 7.92, "20": 12.70, "STD": 9.52, "XS": 12.70, "30": 15.88, "40": 19.05}},
    "28": {"OD_mm": 711.20, "schedules": {"10": 7.92, "20": 12.70, "30": 15.88, "STD": 9.52, "XS": 12.70, "40": 19.05}},
    "30": {"OD_mm": 762.00, "schedules": {"5": 6.35, "10": 7.92, "20": 12.70, "30": 15.88, "STD": 9.52, "XS": 12.70, "40": 19.05, "60": 25.40}},
    "32": {"OD_mm": 813.00, "schedules": {"10": 7.92, "20": 12.70, "30": 15.88, "40": 17.48, "STD": 9.52, "XS": 12.70, "60": 25.40}},
    "34": {"OD_mm": 864.00, "schedules": {"10": 7.92, "20": 12.70, "30": 15.88, "40": 17.48, "STD": 9.52, "XS": 12.70}},
    "36": {"OD_mm": 914.00, "schedules": {"10": 7.92, "20": 12.70, "30": 14.27, "40": 19.05, "STD": 9.52, "XS": 12.70, "60": 25.40}},
    "38": {"OD_mm": 965.00, "schedules": {"STD": 9.52, "XS": 12.70, "10": 7.92, "20": 14.27, "30": 19.05}},
    "40": {"OD_mm": 1016.00, "schedules": {"STD": 9.52, "XS": 12.70, "10": 8.74, "20": 15.88, "30": 20.62}},
    "42": {"OD_mm": 1067.00, "schedules": {"STD": 9.52, "XS": 12.70, "10": 8.74, "20": 15.88, "30": 22.22}},
    "44": {"OD_mm": 1118.00, "schedules": {"STD": 9.52, "XS": 12.70, "10": 8.74, "20": 15.88, "30": 22.22}},
    "46": {"OD_mm": 1168.00, "schedules": {"STD": 9.52, "XS": 12.70, "10": 9.52, "20": 17.48, "30": 23.83}},
    "48": {"OD_mm": 1219.00, "schedules": {"STD": 9.52, "XS": 12.70, "10": 9.52, "20": 17.48, "30": 22.22, "40": 25.40, "60": 31.75}},
    "52": {"OD_mm": 1321.00, "schedules": {"STD": 9.52, "XS": 12.70, "20": 17.48, "30": 23.83, "40": 28.58}},
    "56": {"OD_mm": 1422.00, "schedules": {"STD": 9.52, "XS": 12.70, "20": 17.48, "30": 25.40, "40": 30.18}},
    "60": {"OD_mm": 1524.00, "schedules": {"STD": 9.52, "XS": 12.70, "20": 19.05, "30": 26.97, "40": 31.75}},
    "64": {"OD_mm": 1626.00, "schedules": {"STD": 9.52, "XS": 12.70, "20": 19.05, "30": 26.97, "40": 31.75}},
    "72": {"OD_mm": 1829.00, "schedules": {"STD": 12.70, "20": 20.62, "30": 28.58, "40": 34.92}},
    "80": {"OD_mm": 2032.00, "schedules": {"STD": 14.27, "20": 22.22, "30": 30.18, "40": 38.10}},
}


def resolve_pipe_material(material: str) -> Dict[str, Any]:
    """Grade data shared by line sizing and the stress check; the lower SMYS of the two KASP tables governs."""
    from kasp.integrations.api5l.vendor.database import get_smys_info, normalize_steel_grade

    info = get_smys_info(material)
    info["yield_min_mpa"] = min(
        [info["yield_min_mpa"]]
        + [smys for name, smys in PIPE_MATERIALS.items() if normalize_steel_grade(name) == info["grade"]]
    )
    return info


def nd_sort_key(nd_str: str) -> float:
    """Sort key for nominal pipe size strings (e.g. '1/8', '1 1/2', '48')."""
    try:
        s = nd_str.strip().replace('"', '')
        if " " in s:
            parts = s.split(" ")
            val = float(parts[0])
            if "/" in parts[1]:
                num, den = map(float, parts[1].split("/"))
                val += num / den
        elif "/" in s:
            num, den = map(float, s.split("/"))
            val = num / den
        else:
            val = float(s)
    except (ValueError, IndexError, ZeroDivisionError):
        val = 999.0
    return val


def calculate_pipe_weight_api5l(OD_mm: float, t_mm: float) -> float:
    """Calculates linear weight of steel pipe according to API 5L in kg/m: w = t * (OD - t) * 0.02466"""
    try:
        od = float(OD_mm)
        t = float(t_mm)
    except (TypeError, ValueError):
        return 0.0
    if t <= 0.0 or od <= t:
        return 0.0
    return round(t * (od - t) * 0.0246615, 2)


def churchill_friction_factor(Re: float, relative_roughness: float) -> float:
    """
    Computes Churchill (1977) friction factor valid across laminar, critical, and turbulent regimes.
    """
    if Re <= 0:
        return 0.02
    if Re < 2000.0:
        f_lam = 64.0 / max(640.0, float(Re)) if Re < 640.0 else 64.0 / Re
        return min(0.10, max(0.005, f_lam))
    try:
        rel_rough = max(0.0, float(relative_roughness))
        A = (2.457 * math.log(1.0 / ((7.0 / Re) ** 0.9 + 0.27 * rel_rough))) ** 16
        B = (37530.0 / Re) ** 16
        f = 8.0 * ((8.0 / Re) ** 12.0 + 1.0 / (A + B) ** 1.5) ** (1.0 / 12.0)
        return min(0.10, max(0.005, f))
    except (ValueError, OverflowError, ZeroDivisionError):
        return 0.015


def lee_gonzalez_eakin_viscosity(T_K: float, density_kg_m3: float, MW_g_mol: float) -> float:
    """
    Computes natural gas dynamic viscosity (Pa*s) using Lee, Gonzalez & Eakin (1966) correlation.
    """
    if density_kg_m3 <= 0 or T_K <= 0:
        return 1.1e-5
    T_R = T_K * 1.8
    rho_gcc = density_kg_m3 / 1000.0
    X = 3.5 + 986.0 / T_R + 0.01 * MW_g_mol
    Y = max(0.1, 2.4 - 0.2 * X)
    K = ((9.4 + 0.02 * MW_g_mol) * (T_R ** 1.5)) / (209.0 + 19.0 * MW_g_mol + T_R)
    try:
        visc_micropoise = K * math.exp(X * (rho_gcc ** Y))
        return visc_micropoise * 1e-7  # convert micropoise to Pa*s (1 P = 0.1 Pa*s, 1 uP = 1e-7 Pa*s)
    except (OverflowError, ValueError):
        return 1.2e-5


def calculate_erosion_velocity(density_kg_m3: float, C_empirical: float = 122.0) -> float:
    """
    API RP 14E Erosion Velocity limit: v_e = C / sqrt(rho)
    C = 122 for continuous solids-free gas service (or 100 for conservative design).
    """
    c_val = float(C_empirical) if C_empirical is not None and float(C_empirical) > 0 else 122.0
    if density_kg_m3 <= 0:
        return 25.0
    return round(c_val / math.sqrt(density_kg_m3), 2)


def asme_b318_temperature_factor(temp_c: float) -> float:
    """
    ASME B31.8 Tablo 841.1.8-1 Sıcaklık Azaltma Faktörü (T).
    <=121°C: 1.000 | 149°C: 0.967 | 177°C: 0.933 | 204°C: 0.900 | >=232°C: 0.867
    Ara değerler doğrusal interpolasyonla hesaplanır.
    """
    try:
        t = float(temp_c)
    except (TypeError, ValueError):
        return 1.0
    if not math.isfinite(t) or t <= 121.0:
        return 1.0
    breakpoints = (
        (121.0, 1.000),
        (149.0, 0.967),
        (177.0, 0.933),
        (204.0, 0.900),
        (232.0, 0.867),
    )
    if t >= breakpoints[-1][0]:
        return breakpoints[-1][1]
    for (t0, f0), (t1, f1) in zip(breakpoints, breakpoints[1:]):
        if t0 <= t <= t1:
            return round(f0 + (f1 - f0) * ((t - t0) / (t1 - t0)), 4)
    return 1.0


def _wall_schedules(nominal: str) -> Dict[str, float]:
    """Schedules of the sizing table, continued with the thicker walls that only the API 5L module table lists."""
    from kasp.integrations.api5l.vendor.database import ASME_B36_10_TABLE

    schedules = ASME_B36_10M_DATA[nominal]["schedules"]
    thickest = max(schedules.values()) + 0.05
    module_walls = ASME_B36_10_TABLE.get(nominal) or ASME_B36_10_TABLE.get(f'{nominal}"') or []
    return {**schedules, **{f"{t:g} mm": t for t in module_walls if t > thickest}}


def get_sorted_pipes(
    P_design_pa: float,
    SMYS_mpa: float = 483.0,
    F: float = 0.50,
    E: float = 1.0,
    T: float = 1.0,
    wall_ok: Optional[Callable[[str, float, float], bool]] = None,
) -> List[Dict[str, Any]]:
    """
    Evaluates ASME B36.10M pipes and filters schedules that satisfy Barlow's minimum wall thickness:
    t_required = (P_design * OD) / (2 * SMYS * F * E * T)
    `wall_ok(nominal, t_mm, t_required_mm)` can add a further acceptance rule.
    """
    smys_safe = max(50.0, float(SMYS_mpa)) if (SMYS_mpa is not None and float(SMYS_mpa) > 0) else 483.0
    F_safe = max(0.10, min(1.0, float(F))) if (F is not None and float(F) > 0) else 0.50
    E_safe = max(0.50, min(1.0, float(E))) if (E is not None and float(E) > 0) else 1.0
    T_safe = max(0.50, min(1.0, float(T))) if (T is not None and float(T) > 0) else 1.0

    SMYS_pa = smys_safe * 1e6
    denom = 2.0 * SMYS_pa * F_safe * E_safe * T_safe
    p_des = max(0.0, float(P_design_pa)) if P_design_pa is not None else 1e5
    valid_pipes = []

    for nominal, data in ASME_B36_10M_DATA.items():
        OD_mm = data["OD_mm"]
        OD_m = OD_mm / 1000.0
        t_req_mm = (p_des * OD_m / denom) * 1000.0

        for schedule, t_mm in _wall_schedules(nominal).items():
            if t_mm >= t_req_mm and (wall_ok is None or wall_ok(nominal, t_mm, t_req_mm)):
                D_inner_mm = OD_mm - 2.0 * t_mm
                if D_inner_mm > 0:
                    valid_pipes.append({
                        "nominal": nominal,
                        "nominal_float": nd_sort_key(nominal),
                        "OD_mm": OD_mm,
                        "schedule": "-" if schedule.endswith(" mm") else schedule,
                        "t_mm": t_mm,
                        "D_inner_mm": round(D_inner_mm, 2),
                        "t_required_mm": round(t_req_mm, 2),
                        "weight_kg_m": calculate_pipe_weight_api5l(OD_mm, t_mm),
                    })

    valid_pipes.sort(key=lambda p: (p["nominal_float"], p["t_mm"]))
    return valid_pipes


def default_design_pressure_bar(p_bar: float) -> float:
    """Design pressure used when none is entered: 1.15 x operating, at least 10 bar above it."""
    return max(p_bar * 1.15, p_bar + 10.0)


def size_single_pipe(
    flow_kgs: float,
    p_bar: float,
    t_c: float,
    mw: float = 18.2,
    max_velocity_ms: float = 20.0,
    p_design_bar: Optional[float] = None,
    material: str = "API 5L X70",
    design_factor_F: float = 0.50,
    c_erosion: float = 122.0,
    preferred_nominal: Optional[str] = None,
    density_kgm3: Optional[float] = None,
    viscosity_pa_s: Optional[float] = None,
    z_factor: Optional[float] = None,
    length_m: Optional[float] = None,
    fitting_k_total: float = 0.0,
    elevation_m: float = 0.0,
    enforce_preferred_nominal: bool = False,
    wall_ok: Optional[Callable[[float, str, float, float], bool]] = None,
    eos_state_fn: Optional[Callable[[float, float], Dict[str, Optional[float]]]] = None,
    wall_standard: str = "ASME B31.8",
    line_tag: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Finds the optimum commercial pipe (ASME B36.10M / API 5L) for a given natural gas flow condition.
    Checks:
    1. Barlow's formula: t >= t_req at design pressure
       (plus `wall_ok(p_design_bar, nominal, t_mm, t_required_mm)` when given)
    2. Gas velocity: v <= max_velocity_ms (default 20.0 m/s)
    3. API RP 14E erosion velocity: v <= v_erosion
    4. Pressure gradient & weight minimization
    """
    flow_kgs = max(0.1, float(flow_kgs))
    p_bar = float(p_bar)
    if p_bar <= 0.0:
        raise ValueError(f"Hat basıncı ({p_bar:g} bar(a)) sıfırdan büyük olmalıdır.")
    p_pa = p_bar * 1e5
    try:
        max_velocity_ms = max(0.5, float(max_velocity_ms if max_velocity_ms is not None else 20.0))
    except (TypeError, ValueError):
        max_velocity_ms = 20.0
    try:
        t_val = float(t_c) if t_c is not None else 20.0
    except (TypeError, ValueError):
        t_val = 20.0
    t_k = max(50.0, t_val + 273.15)

    # Design pressure (typically 1.1x operating pressure or minimum 10 bar margin)
    if p_design_bar is None:
        p_design_bar = default_design_pressure_bar(p_bar)
    elif p_design_bar <= p_bar:
        raise ValueError(
            f"Boru tasarım basıncı ({p_design_bar:g} bar(a)) işletme basıncından ({p_bar:g} bar(a)) büyük olmalıdır."
        )
    p_design_pa = p_design_bar * 1e5

    # Gas compressibility & density estimate (approx PR / real gas)
    mw_safe = max(1.0, float(mw or 18.2))
    R_gas = 8314.462 / mw_safe  # J/(kg*K)
    Z = max(0.75, min(0.96, 1.0 - (p_bar / 120.0) * 0.12))
    if z_factor is not None and z_factor > 0:
        Z = float(z_factor)
    rho = max(0.01, p_pa / (Z * R_gas * t_k))  # kg/m3
    if density_kgm3 is not None and density_kgm3 > 0:
        rho = float(density_kgm3)

    # Dynamic viscosity (Lee-Gonzalez-Eakin)
    viscosity = lee_gonzalez_eakin_viscosity(t_k, rho, mw_safe)
    if viscosity_pa_s is not None and viscosity_pa_s > 0:
        viscosity = float(viscosity_pa_s)

    # API RP 14E Erosion Velocity
    v_erosion = calculate_erosion_velocity(rho, c_erosion)

    # SMYS
    SMYS_mpa = resolve_pipe_material(material)["yield_min_mpa"]
    roughness = PIPE_ROUGHNESS.get(material, 0.0457e-3)

    # ASME B31.8 Table 841.1.8-1 temperature derating factor
    temp_factor_T = asme_b318_temperature_factor(t_val) if t_val > 121.0 else 1.0

    # Get valid candidates from ASME B36.10M
    candidates = get_sorted_pipes(
        P_design_pa=p_design_pa,
        SMYS_mpa=SMYS_mpa,
        F=design_factor_F,
        E=1.0,
        T=temp_factor_T,
        wall_ok=None if wall_ok is None else (lambda *wall: wall_ok(p_design_bar, *wall)),
    )

    if not candidates:
        raise ValueError(f"ASME B36.10M kataloğunda {p_design_bar} bar tasarım basıncına uygun boru bulunamadı.")

    # Group by nominal size
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for cand in candidates:
        nd = cand["nominal"]
        if nd not in grouped:
            grouped[nd] = []
        grouped[nd].append(cand)

    sorted_nds = sorted(grouped.keys(), key=nd_sort_key)

    # Evaluate every commercial nominal diameter against Barlow, max_velocity_ms, and API RP 14E
    acceptable_nominals: List[str] = []
    optimum_nominals: List[str] = []
    acceptable_details: List[Dict[str, Any]] = []
    velocity_min_pipe: Optional[Dict[str, Any]] = None

    for nd in sorted_nds:
        cand = grouped[nd][0]  # Thinnest schedule meeting Barlow's formula
        d_m = cand["D_inner_mm"] / 1000.0
        area = math.pi * (d_m ** 2) / 4.0
        v_cand = flow_kgs / (rho * area)
        if v_cand <= max_velocity_ms and v_cand <= v_erosion:
            nps_str = f'{nd}"'
            acceptable_nominals.append(nps_str)
            in_opt = v_cand >= 3.0
            if in_opt:
                optimum_nominals.append(nps_str)
            if velocity_min_pipe is None:
                velocity_min_pipe = cand
            if len(acceptable_details) < 8:
                acceptable_details.append({
                    "nominal_size_in": nps_str,
                    "nominal_key": nd,
                    "schedule": cand["schedule"],
                    "od_mm": cand["OD_mm"],
                    "wall_thickness_mm": cand["t_mm"],
                    "actual_velocity_ms": round(v_cand, 2),
                    "in_optimum_band": in_opt,
                })

    if velocity_min_pipe is None:
        fallback_cand = grouped[sorted_nds[-1]][0]
        velocity_min_pipe = fallback_cand
        fb_nps = f'{fallback_cand["nominal"]}"'
        acceptable_nominals.append(fb_nps)
        d_fb = fallback_cand["D_inner_mm"] / 1000.0
        v_fb = flow_kgs / (rho * (math.pi * (d_fb ** 2) / 4.0))
        acceptable_details.append({
            "nominal_size_in": fb_nps,
            "nominal_key": fallback_cand["nominal"],
            "schedule": fallback_cand["schedule"],
            "od_mm": fallback_cand["OD_mm"],
            "wall_thickness_mm": fallback_cand["t_mm"],
            "actual_velocity_ms": round(v_fb, 2),
            "in_optimum_band": False,
        })

    # If preferred nominal is requested, check if it's feasible (or force-evaluate when caller requests exact size check)
    pref_key: Optional[str] = None
    if preferred_nominal is not None:
        cleaned_pref = str(preferred_nominal).replace('"', "").strip()
        if cleaned_pref and cleaned_pref.lower() not in {"auto", "otomatik", "none", "null"}:
            pref_key = cleaned_pref
    if pref_key and enforce_preferred_nominal and pref_key not in grouped:
        if pref_key not in ASME_B36_10M_DATA:
            raise ValueError(f'İstenen {pref_key}" çap ASME B36.10M kataloğunda yok.')
        t_needed = p_design_pa * ASME_B36_10M_DATA[pref_key]["OD_mm"] / (
            2e6 * SMYS_mpa * design_factor_F * temp_factor_T
        )
        tolerance_note = " (imalat toleransı hariç)"
        if wall_ok is not None:
            # The selected standard adds tolerance and its own stress limit: find the nominal wall it accepts.
            low, high = t_needed, 5.0 * t_needed
            while high - low > 0.01:
                middle = 0.5 * (low + high)
                low, high = (low, middle) if wall_ok(p_design_bar, pref_key, middle, t_needed) else (middle, high)
            t_needed, tolerance_note = high, " (imalat toleransı dahil)"
            if wall_ok(p_design_bar, pref_key, low, 0.0):  # the standard alone accepts the refused wall
                wall_standard = "ASME B31.8 çember gerilmesi sınırı"
        raise ValueError(
            f'{f"{line_tag}: " if line_tag else ""}İstenen {pref_key}" çap uygulanamaz: {material}, '
            f"{p_design_bar:.1f} bar(a) tasarım basıncı için {wall_standard} en az "
            f"{t_needed:.2f} mm{tolerance_note} et ister, katalogdaki en kalın et "
            f"{max(_wall_schedules(pref_key).values()):.2f} mm. Daha küçük çap veya daha yüksek dayanımlı malzeme seçin."
        )

    selected_pipe = None
    if pref_key and pref_key in grouped:
        pref_cand = grouped[pref_key][0]  # Thinnest valid schedule
        d_m = pref_cand["D_inner_mm"] / 1000.0
        area = math.pi * (d_m ** 2) / 4.0
        v_pref = flow_kgs / (rho * area)
        if enforce_preferred_nominal or (v_pref <= max_velocity_ms * 1.25 and v_pref <= v_erosion):
            selected_pipe = pref_cand

    # If no preferred or preferred doesn't meet criteria, pick minimum acceptable velocity size
    if not selected_pipe:
        selected_pipe = velocity_min_pipe

    # Calculate final hydrodynamics for selected pipe
    od_mm = selected_pipe["OD_mm"]
    id_mm = selected_pipe["D_inner_mm"]
    t_mm = selected_pipe["t_mm"]
    t_req_mm = selected_pipe["t_required_mm"]
    schedule = selected_pipe["schedule"]
    nominal = selected_pipe["nominal"]

    d_inner_m = id_mm / 1000.0
    area_m2 = math.pi * (d_inner_m ** 2) / 4.0
    v_actual = round(flow_kgs / (rho * area_m2), 2)
    evr_pct = round((v_actual / v_erosion) * 100.0, 1) if v_erosion > 0 else 0.0
    v_outlet = None
    v_worst, v_erosion_worst = v_actual, v_erosion

    reynolds = round((rho * v_actual * d_inner_m) / viscosity, 0) if viscosity > 0 else 0
    rel_rough = roughness / d_inner_m
    f_churchill = round(churchill_friction_factor(reynolds, rel_rough), 5)

    # Darcy-Weisbach pressure drop per 100 meters (Pa -> bar)
    # dp = f * (L / D) * (rho * v^2 / 2)
    dp_100m_pa = f_churchill * (100.0 / d_inner_m) * (rho * (v_actual ** 2) / 2.0)
    dp_100m_bar = round(dp_100m_pa / 1e5, 4)

    # Total hydraulic pressure drop for the requested line length, fittings and elevation.
    hydraulic_length_m = float(length_m) if length_m is not None and float(length_m) > 0 else 100.0
    velocity_head_pa = rho * (v_actual ** 2) / 2.0
    friction_dp_pa = f_churchill * (hydraulic_length_m / d_inner_m) * velocity_head_pa
    fittings_dp_pa = max(0.0, float(fitting_k_total or 0.0)) * velocity_head_pa
    elevation_dp_pa = rho * 9.80665 * float(elevation_m or 0.0)
    total_dp_pa = friction_dp_pa + fittings_dp_pa + elevation_dp_pa
    total_dp_bar = round(total_dp_pa / 1e5, 4)
    if length_m is not None and float(length_m) > 0:
        # The gas expands along the line, so the loss of an entered length is integrated along it.
        # shortcut: fittings and elevation use the inlet density, integrate them with the friction if they get large
        from kasp.core.station_piping_compliance import calculate_compressible_pipe_dp

        def _state_along_line(p_segment_bar: float, _t_c: float) -> Dict[str, Optional[float]]:
            if eos_state_fn is not None:
                return eos_state_fn(p_segment_bar, _t_c)
            z_segment = 1.0 - (1.0 - Z) * p_segment_bar / p_bar  # linear from the inlet Z to an ideal gas
            rho_segment = rho * (p_segment_bar / p_bar) * (Z / z_segment)
            return {"density_kgm3": rho_segment, "viscosity_pa_s": viscosity, "z_factor": z_segment}

        line = calculate_compressible_pipe_dp(
            flow_kgs, p_bar, t_val, id_mm, hydraulic_length_m, mw_safe, roughness * 1000.0,
            eos_state_fn=_state_along_line,
        )
        if not line["choked"]:
            friction_dp_pa = line["dp_total_bar"] * 1e5
            total_dp_bar = round((friction_dp_pa + fittings_dp_pa + elevation_dp_pa) / 1e5, 4)
        if line["choked"] or p_bar - total_dp_bar <= min(1.01325, 0.5 * p_bar):
            raise ValueError(
                f"Bu debi hatta taşınamaz: {flow_kgs:g} kg/s için {p_bar:g} bar(a) giriş basıncı, {hydraulic_length_m:g} m "
                f"hat sonuna yetmiyor ({nominal}\"). Çapı büyütün, debiyi veya uzunluğu azaltın."
            )
        # The gas is fastest where its density is lowest, normally at the outlet.
        rho_out = _state_along_line(p_bar - total_dp_bar, t_val).get("density_kgm3") or line["rho_outlet_kgm3"]
        v_outlet = round(flow_kgs / (rho_out * area_m2), 2)
        if v_outlet > v_actual:
            v_worst, v_erosion_worst = v_outlet, calculate_erosion_velocity(rho_out, c_erosion)
            evr_pct = round(v_worst / v_erosion_worst * 100.0, 1)
    outlet_pressure_bar = round(max(0.0, p_bar - total_dp_bar), 3)

    weight_kgm = selected_pipe["weight_kg_m"]

    # Status check
    if v_worst > v_erosion_worst:
        vel_status = "Erozyon Limiti Aşıldı (Kritik)"
    elif v_worst > max_velocity_ms:
        vel_status = "Tasarım Hızı Üzerinde"
    elif v_actual < 3.0:
        vel_status = "Düşük Hız (Geniş Çap)"
    else:
        vel_status = "Optimum (API RP 14E & ASME B31.8 Uygun)"

    vel_min_key = velocity_min_pipe["nominal"]
    vel_min_nps = f'{vel_min_key}"'
    vel_min_d_m = velocity_min_pipe["D_inner_mm"] / 1000.0
    vel_min_v = round(flow_kgs / (rho * (math.pi * (vel_min_d_m ** 2) / 4.0)), 2)
    meets_min_vel_diam = bool(
        v_worst <= max_velocity_ms
        and v_worst <= v_erosion_worst
        and nd_sort_key(nominal) >= nd_sort_key(vel_min_key)
    )
    preview_list = optimum_nominals[:5] if optimum_nominals else acceptable_nominals[:5]
    more_suffix = f" (+{len(acceptable_nominals) - len(preview_list)})" if len(acceptable_nominals) > len(preview_list) else ""
    acceptable_summary = (
        f"Min: {vel_min_nps} ({vel_min_v} m/s) • Uygun (≤{round(max_velocity_ms, 1)} m/s): "
        f"{', '.join(preview_list)}{more_suffix}"
    )

    return {
        "nominal_size_in": f"{nominal}\"",
        "nominal_key": nominal,
        "velocity_min_nominal_in": vel_min_nps,
        "velocity_min_key": vel_min_key,
        "min_required_nominal_in": vel_min_nps,
        "min_required_od_mm": velocity_min_pipe["OD_mm"],
        "velocity_at_min_nominal_ms": vel_min_v,
        "preferred_nominal_requested": pref_key,
        "meets_min_velocity_diameter": meets_min_vel_diam,
        "acceptable_nominals": acceptable_nominals,
        "optimum_nominals": optimum_nominals,
        "acceptable_diameters_detail": acceptable_details,
        "acceptable_diameters_summary": acceptable_summary,
        "schedule": schedule,
        "od_mm": od_mm,
        "id_mm": id_mm,
        "wall_thickness_mm": t_mm,
        "min_required_thickness_mm": t_req_mm,
        "actual_velocity_ms": v_actual,
        "outlet_velocity_ms": v_outlet,
        "max_design_velocity_ms": max_velocity_ms,
        "erosion_velocity_ms": v_erosion,
        "erosion_ratio_pct": evr_pct,
        "reynolds_number": int(reynolds),
        "friction_factor": f_churchill,
        "pressure_drop_bar_per_100m": dp_100m_bar,
        "length_m": round(hydraulic_length_m, 2),
        "fitting_k_total": round(float(fitting_k_total or 0.0), 3),
        "elevation_m": round(float(elevation_m or 0.0), 3),
        "pressure_drop_friction_bar": round(friction_dp_pa / 1e5, 4),
        "pressure_drop_fittings_bar": round(fittings_dp_pa / 1e5, 4),
        "pressure_drop_elevation_bar": round(elevation_dp_pa / 1e5, 4),
        "pressure_drop_bar_total": total_dp_bar,
        "outlet_pressure_bar": outlet_pressure_bar,
        "pipe_weight_kg_m": weight_kgm,
        "gas_density_kgm3": round(rho, 2),
        "gas_viscosity_pa_s": round(viscosity, 7),
        "z_factor": round(Z, 4),
        "design_pressure_bar": p_design_bar,
        "pipe_material": material,
        "smys_mpa": SMYS_mpa,
        "design_factor_F": design_factor_F,
        "temperature_factor_T": round(temp_factor_T, 4),
        "velocity_status": vel_status,
        "design_standard": "ASME B31.8 / API 5L / API RP 14E",
    }
