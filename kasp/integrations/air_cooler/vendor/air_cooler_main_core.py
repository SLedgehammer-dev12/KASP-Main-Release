import numpy as np
import CoolProp.CoolProp as CP
from CoolProp.CoolProp import AbstractState
from pint import UnitRegistry
import ht
import fluids
from fluids.geometry import AirCooledExchanger
import hashlib
import os
import json
from pathlib import Path
from dataclasses import dataclass, field, fields, is_dataclass, asdict

from kasp.core.properties import ThermodynamicSolver

from air_cooler_neqsim import (
    has_neqsim,
    start_jvm as neqsim_start_jvm,
    NeqSimFluid,
    COOLPROP_TO_NEQSIM,
    NEQSIM_EOS_DISPLAY_TO_MODEL,
    assess_eos_risk,
    recommend_eos,
    get_fallback_eos,
    EOS_RISK_RULES,
)

APP_DISPLAY_NAME = "Air Cooler Main"
APP_VERSION = "5.0.0"
DEFAULT_ATM_PRESSURE_PA = 101325.0
SATURATION_TOLERANCE_K = 0.25


class DictLikeDataclass:
    """Dataclass'ları hem nitelik (`obj.x`) hem sözlük (`obj["x"]`) erişimiyle
    destekler; mevcut dict tabanlı tüketiciler geriye uyumlu kalır."""

    def __getitem__(self, key):
        try:
            return getattr(self, key)
        except AttributeError:
            raise KeyError(key) from None

    def get(self, key, default=None):
        return getattr(self, key, default)

    def keys(self):
        return [f.name for f in fields(self)]

    def items(self):
        return [(f.name, getattr(self, f.name)) for f in fields(self)]

    def __iter__(self):
        return iter(self.keys())

    def __contains__(self, key):
        return key in self.keys()

    def to_dict(self):
        return asdict(self)


@dataclass
class HeatExchangerSegment(DictLikeDataclass):
    """Segmental hesapta tek bir entalpi segmentinin sonucu."""
    index: int
    T_in_C: float
    T_out_C: float
    T_air_in_C: float
    T_air_out_C: float
    Q_kW: float
    U_W_m2K: float
    h_inside_W_m2K: float
    area_m2: float
    two_phase: bool
    Ft: float = 1.0


@dataclass
class PhaseEnvelopeData(DictLikeDataclass):
    """PT faz zarfı sonucu. T_C / P_bar numpy dizileri; diğer alanlar skaler."""
    T_C: np.ndarray
    P_bar: np.ndarray
    T_crit_C: float
    P_crit_bar: float
    cricondentherm_C: float
    cricondenbar_bar: float

def resolve_pitches(pitch_normal_m, angle_deg):
    if angle_deg == 30:
        pitch_parallel = pitch_normal_m * 0.8660254037844386
    else:
        pitch_parallel = pitch_normal_m
    return pitch_normal_m, pitch_parallel

def shah_condensation_nusselt(Re_l, Pr_l, x):
    if Re_l < 1e-6:
        return 4.36
    Nu_l = 0.023 * Re_l**0.8 * Pr_l**0.4
    Nu_tp = Nu_l * ((1 - x)**0.8 + 3.8 * x**0.76 * (1 - x)**0.04 / Pr_l**0.38)
    return max(Nu_tp, 4.36)


def _wilke_phi(mu_i, mu_j, M_i, M_j):
    """Wilke binary interaction parameter Phi_ij (Mason-Saxena eps=1.0)."""
    return (1.0 + (mu_i / mu_j) ** 0.5 * (M_j / M_i) ** 0.25) ** 2 / (
        (8.0 * (1.0 + M_i / M_j)) ** 0.5
    )


def wilke_mixture_viscosity(mol_fractions, viscosities, mol_weights):
    """Wilke correlation for gas-mixture dynamic viscosity [Pa*s].

    mu_mix = sum_i (y_i * mu_i) / sum_j (y_j * Phi_ij)
    """
    n = len(mol_fractions)
    if n == 0:
        return 1.5e-5
    if n == 1:
        return max(viscosities[0], 0.0) or 1.5e-5
    num = 0.0
    for i in range(n):
        denom = 0.0
        for j in range(n):
            if i == j:
                denom += mol_fractions[j]
            else:
                denom += mol_fractions[j] * _wilke_phi(
                    viscosities[i], viscosities[j], mol_weights[i], mol_weights[j]
                )
        if denom > 0:
            num += mol_fractions[i] * viscosities[i] / denom
    return num if num > 0 else 1.5e-5


def mason_saxena_mixture_conductivity(mol_fractions, conductivities, mol_weights):
    """Mason-Saxena correlation for gas-mixture thermal conductivity [W/(m*K)].

    k_mix = sum_i (y_i * k_i) / sum_j (y_j * Phi_ij)
    with Phi_ij identical in form to Wilke (eps_ij ~= 1.0).
    """
    n = len(mol_fractions)
    if n == 0:
        return 0.025
    if n == 1:
        return max(conductivities[0], 0.0) or 0.025
    num = 0.0
    for i in range(n):
        denom = 0.0
        for j in range(n):
            if i == j:
                denom += mol_fractions[j]
            else:
                denom += mol_fractions[j] * _wilke_phi(
                    conductivities[i], conductivities[j], mol_weights[i], mol_weights[j]
                )
        if denom > 0:
            num += mol_fractions[i] * conductivities[i] / denom
    return num if num > 0 else 0.025

def lockhart_martinelli_multiplier(x, rho_v, rho_l, mu_v, mu_l):
    if x <= 0.0 or x >= 1.0:
        return 1.0
    if rho_v <= 0 or rho_l <= 0 or mu_v <= 0 or mu_l <= 0:
        return 1.0
    X = ((1.0 - x) / x)**0.9 * (rho_v / rho_l)**0.5 * (mu_l / mu_v)**0.1
    X = max(X, 1e-6)
    C = 20.0
    phi_l_sq = 1.0 + C / X + 1.0 / (X * X)
    return phi_l_sq

def two_phase_h_inside(m_dot_SI, D_i, A_flow, mu_l, k_l, cp_l, rho_v, mu_v, x_avg):
    G_total = m_dot_SI / A_flow
    G_l = G_total * (1.0 - x_avg)
    Re_l = G_l * D_i / mu_l
    Pr_l = cp_l * mu_l / k_l
    Nu_tp = shah_condensation_nusselt(Re_l, Pr_l, x_avg)
    return Nu_tp * k_l / D_i

def two_phase_dP_multiplier(m_dot_SI, D_i, A_flow, rho_v, rho_l, mu_v, mu_l, x_avg):
    return lockhart_martinelli_multiplier(x_avg, rho_v, rho_l, mu_v, mu_l)


def homogeneous_void_fraction(x, rho_v, rho_l):
    """Homogeneous (no-slip) void fraction."""
    if x <= 0.0 or rho_v <= 0 or rho_l <= 0:
        return 0.0
    if x >= 1.0:
        return 1.0
    return x / rho_v / (x / rho_v + (1.0 - x) / rho_l)


def rouhani_axelsson_void_fraction(x, rho_v, rho_l, G_total, sigma):
    """Rouhani-Axelsson (1970) drift-flux void fraction for horizontal flow.

    alpha = x/rho_v / ( x/rho_v + (1-x)/rho_l + u_gv/G )
    with u_gv = 1.18 * (g*sigma*(rho_l-rho_v)/rho_l^2)^0.25
    """
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    if rho_v <= 0 or rho_l <= 0 or G_total <= 0 or sigma is None or sigma <= 0:
        return homogeneous_void_fraction(x, rho_v, rho_l)
    g = 9.81
    u_gv = 1.18 * (g * sigma * (rho_l - rho_v) / rho_l ** 2) ** 0.25
    denom = x / rho_v + (1.0 - x) / rho_l + u_gv / G_total
    if denom <= 0:
        return homogeneous_void_fraction(x, rho_v, rho_l)
    alpha = x / rho_v / denom
    return min(max(alpha, 0.0), 1.0)


def two_phase_density(x, rho_v, rho_l, G_total, sigma=None):
    """Two-phase mixture density with optional Rouhani-Axelsson slip."""
    alpha = rouhani_axelsson_void_fraction(x, rho_v, rho_l, G_total, sigma)
    return alpha * rho_v + (1.0 - alpha) * rho_l


def silver_bell_ghaly_h(h_c, x, cp_v, h_v, dT_dH):
    """Silver-Bell-Ghaly mass-transfer correction for mixture condensation.

    1/h_eff = 1/h_c + Z,  with Z = x * cp_v * dT_dH / h_v

    Reduces to h_c for pure components (dT_dH -> 0).
    """
    if h_c <= 0 or h_v <= 0:
        return h_c
    Z = max(x, 0.0) * max(cp_v, 0.0) * max(dT_dH, 0.0) / h_v
    return 1.0 / (1.0 / h_c + Z)

def fan_tip_speed(fan_diameter_m, rpm):
    """Fan blade tip speed [m/s] = pi * D * N / 60."""
    if fan_diameter_m <= 0 or rpm <= 0:
        return 0.0
    return np.pi * fan_diameter_m * rpm / 60.0


def estimate_fan_sound_power_level(V_air_m3_s, dP_total_Pa):
    """Screening-level fan sound power level (dB re 1 pW).

    Bies & Hansen style generic axial-fan correlation:
        Lw = 10*log10(V) + 20*log10(dP) + 40
    with V in m³/s and dP in Pa. Approximate only.
    """
    if V_air_m3_s <= 0 or dP_total_Pa <= 0:
        return 0.0
    lw = 10.0 * np.log10(V_air_m3_s) + 20.0 * np.log10(dP_total_Pa) + 40.0
    return max(lw, 0.0)


FIN_TYPE_LIMITS_C = {
    "L-Foot / Double L": 130.0,
    "KL (Knurled L)": 250.0,
    "Embedded (G-Fin)": 400.0,
    "Extruded": 350.0,
}


def fin_type_temperature_limit_C(fin_type):
    """API 661 (Sec 7.1) maximum operating temperature for a fin attachment type."""
    return FIN_TYPE_LIMITS_C.get(fin_type)


# Screening-level ASME Section II-D allowable stresses (MPa) at moderate temps.
TUBE_MATERIAL_GRADES = {
    "Karbon Çelik (SA-179/A214)": {"S_MPa": 110.0, "E": 1.0},
    "Paslanmaz Çelik (SA-213 316L)": {"S_MPa": 115.0, "E": 1.0},
    "Duplex (SA-789 2205)": {"S_MPa": 200.0, "E": 1.0},
}


def required_tube_wall_thickness(P_Pa, D_o_m, S_Pa, E=1.0):
    """ASME VIII Div.1 Appendix 1-1(a) minimum tube wall under internal pressure.

    t = P * Do / (2*S*E + 0.8*P)
    """
    if D_o_m <= 0 or S_Pa <= 0 or E <= 0:
        return 0.0
    return P_Pa * D_o_m / (2.0 * S_Pa * E + 0.8 * P_Pa)


def required_tube_wall_with_ca(P_Pa, D_o_m, S_Pa, E=1.0, CA_m=0.0):
    """Minimum required wall thickness including corrosion allowance [m]."""
    return required_tube_wall_thickness(P_Pa, D_o_m, S_Pa, E) + CA_m


# Screening-level header minor-loss coefficients (K) per API 661 Sec 7.1.6.
HEADER_TYPES = {
    "Tapalı Kollektör (Plug)": 1.5,
    "Kapaklı Kollektör (Cover Plate)": 1.0,
    "Başlıklı Kollektör (Bonnet)": 0.7,
}

NOZZLE_MINOR_K = 1.5


def header_minor_loss_k(header_type):
    return HEADER_TYPES.get(header_type, 1.0)


def gnielinski_nusselt(Re, Pr):
    if Re <= 2300:
        return 4.36
    if Re >= 4000:
        f = (0.79 * np.log(Re) - 1.64)**(-2)
        Nu = (f / 8.0) * (Re - 1000.0) * Pr / (1.0 + 12.7 * (f / 8.0)**0.5 * (Pr**(2.0 / 3.0) - 1.0))
        return max(Nu, 4.36)
    Nu_lam = 4.36
    f_turb = (0.79 * np.log(4000.0) - 1.64)**(-2)
    Nu_turb = (f_turb / 8.0) * (4000.0 - 1000.0) * Pr / (1.0 + 12.7 * (f_turb / 8.0)**0.5 * (Pr**(2.0 / 3.0) - 1.0))
    frac = (Re - 2300.0) / (4000.0 - 2300.0)
    return Nu_lam + frac * (Nu_turb - Nu_lam)

ureg = UnitRegistry()
ureg.define("Sm3 = meter**3")
ureg.define("Am3 = meter**3")
ureg.define("scf = foot**3")
ureg.define("MMscf = 1e6 * scf")
ureg.define("MMscfd = MMscf / day")
ureg.define("MMscmd = 1e6 * meter**3 / day")
Q_ = ureg.Quantity

TEMP_UNIT_MAP = {"°C": "degC", "K": "K", "°F": "degF"}

from air_cooler_users import (
    generate_salt,
    hash_password,
    initialize_users_db,
    authenticate_user,
    is_default_password,
    change_password,
    register_user as _register_user,
    delete_user as _delete_user,
    update_user_role as _update_user_role,
    list_users as _list_users,
    update_last_login as _update_last_login,
    validate_password as _validate_password,
)

DEFAULT_PASSWORDS = {"admin123", "user123"}

COOLPROP_COMPONENTS = {
    "METHANE": "Metan (C1)",
    "ETHANE": "Etan (C2)",
    "PROPANE": "Propan (C3)",
    "N-BUTANE": "n-Bütan (nC4)",
    "ISOBUTANE": "i-Bütan (iC4)",
    "N-PENTANE": "n-Pentan (nC5)",
    "ISOPENTANE": "i-Pentan (iC5)",
    "CYCLOPENTANE": "Siklopentan",
    "HEXANE": "Hekzan (C6)",
    "HEPTANE": "Heptan (C7)",
    "OCTANE": "Oktan (C8)",
    "NITROGEN": "Azot (N2)",
    "CARBONDIOXIDE": "Karbondioksit (CO2)",
    "WATER": "Su (H2O)",
    "HYDROGEN": "Hidrojen (H2)",
    "OXYGEN": "Oksijen (O2)",
    "ARGON": "Argon (Ar)",
}

COOLPROP_ALIASES = {
    "I-BUTANE": "ISOBUTANE",
    "I-PENTANE": "ISOPENTANE",
}

def resolve_fluid_name(name):
    return COOLPROP_ALIASES.get(name, name)

ENGINE_EOS = {
    "🔥 CoolProp": {
        "backend": "CoolProp",
        "default_eos": "HEOS",
        "eos": {
            "🏆 HEOS (Yüksek Doğruluk)": "HEOS",
            "⚡ Peng-Robinson": "PR",
            "⚡ Soave-Redlich-Kwong": "SRK",
        },
    },
    "🌍 neqsim": {
        "backend": "neqsim",
        "default_eos": "GERG-2008",
        "eos": {
            "GERG-2008 (ISO Standardı)": "GERG-2008",
            "Peng-Robinson (PR)": "PR",
            "Soave-Redlich-Kwong (SRK)": "SRK",
            "CPA-SRK (Su/CO₂)": "CPA-SRK",
            "BWRS (Yüksek Basınç)": "BWRS",
            "PSRK (Predictive)": "PSRK",
            "PR-MC (Mathias-Copeman)": "PR-MC",
            "SRK-MC (Mathias-Copeman)": "SRK-MC",
            "PR-volcor (Hacim Düz.)": "PR-volcor",
            "SRK-volcor (Hacim Düz.)": "SRK-volcor",
        },
    },
}

def get_engine_keys():
    return list(ENGINE_EOS.keys())

def get_eos_options(engine_key):
    return list(ENGINE_EOS[engine_key]["eos"].keys())

def resolve_engine_eos(engine_key, eos_label):
    info = ENGINE_EOS[engine_key]
    return info["backend"], info["eos"][eos_label]

# Legacy flat EOS options (for backward compat with older code/tests)
def _build_legacy_eos_options():
    d = {}
    for eng_key, eng_info in ENGINE_EOS.items():
        for eos_label, eos_val in eng_info["eos"].items():
            display = f"{eng_key[:2]} {eos_label}"
            if eng_key == "🔥 CoolProp" and eos_val == "HEOS":
                d[f"🏆 Yüksek Doğruluk (HEOS) - Tüm Akışkanlar"] = eos_val
            elif eng_key == "🔥 CoolProp" and eos_val == "PR":
                d[f"⚡ Hızlı Hesaplama (Peng-Robinson)"] = eos_val
            elif eng_key == "🔥 CoolProp" and eos_val == "SRK":
                d[f"⚡ Hızlı Hesaplama (Soave-Redlich-Kwong)"] = eos_val
            elif eng_key == "🌍 neqsim" and eos_val == "GERG-2008":
                d[f"🌍 ISO Standardı (GERG-2008/neqsim)"] = eos_val
            else:
                d[display] = eos_val
    return d

EOS_OPTIONS = _build_legacy_eos_options()

def get_engine_eos_from_label(label):
    """Legacy: resolve EOS_OPTIONS label to (engine, eos) tuple."""
    mapping = {
        "🏆 Yüksek Doğruluk (HEOS) - Tüm Akışkanlar": ("CoolProp", "HEOS"),
        "⚡ Hızlı Hesaplama (Peng-Robinson)": ("CoolProp", "PR"),
        "⚡ Hızlı Hesaplama (Soave-Redlich-Kwong)": ("CoolProp", "SRK"),
        "🔬 Doğalgaz (HEOS/GERG Korelasyonları)": ("CoolProp", "HEOS"),
        "🌍 ISO Standardı (GERG-2008/neqsim)": ("neqsim", "GERG-2008"),
    }
    return mapping.get(label, ("CoolProp", "HEOS"))

def get_engine_eos_from_value(value):
    """Legacy: resolve EOS value string to (engine, eos)."""
    mapping = {
        "HEOS": ("CoolProp", "HEOS"),
        "PR": ("CoolProp", "PR"),
        "SRK": ("CoolProp", "SRK"),
        "GERG-2008": ("neqsim", "GERG-2008"),
    }
    return mapping.get(value, ("CoolProp", value))

UNITS = {
    "Basınç": ["bar(a)", "bar(g)", "psi(a)", "psi(g)", "kPa", "MPa", "atm"],
    "Sıcaklık": ["°C", "K", "°F"],
    "Akış Miktarı": ["Sm3/h", "kg/s", "kg/h", "MMscmd", "MMscfd", "Am3/h"],
}


class AirCoolerError(Exception):
    pass


class AmbiguousTwoPhaseInputError(AirCoolerError):
    pass


class HeatExchangerSizingError(AirCoolerError):
    pass


def get_pressure_type(unit_str):
    if "(g)" in unit_str.lower():
        return "gauge"
    return "absolute"


def clean_pressure_unit(raw_unit):
    return raw_unit.replace("(a)", "").replace("(g)", "").strip()


def clean_temp_unit(raw_unit):
    return TEMP_UNIT_MAP.get(raw_unit.strip(), raw_unit.strip())


class AirFinnedGasCooler:
    def __init__(
        self,
        akiskan_kompozisyon,
        eos_secimi=None,
        raw_p_unit=None,
        atmospheric_pressure_pa=DEFAULT_ATM_PRESSURE_PA,
        logger=None,
        engine=None,
        eos=None,
    ):
        if eos_secimi is not None:
            engine_actual, eos_actual = get_engine_eos_from_value(eos_secimi)
            self.engine = engine_actual
            self.eos = eos_actual
        else:
            self.engine = engine or "CoolProp"
            self.eos = eos or "HEOS"
        self.raw_p_unit = raw_p_unit or "bar(a)"
        self.atmospheric_pressure_pa = atmospheric_pressure_pa
        self.logger = logger or (lambda level, message, exception=None: None)
        self.ara_sonuclar = {}
        self.saturation_fallback_applied = False
        self.saturation_backend = None
        self.saturation_note = ""
        self._cache = {}
        self._cache_max = 4096
        self._saturation = {}  # by pressure
        self._profiles = {}  # by (P, T in, T out)
        self._gas_path = None  # (P, coldest T, state): a full flash found gas here, so every warmer point is gas
        self.kompozisyon_raw = akiskan_kompozisyon.copy()
        raw_total = sum(v["yuzde"] for v in self.kompozisyon_raw.values()) if self.kompozisyon_raw else 0.0
        self.mol_kompozisyon_coolprop = self._kutlesel_mol_cevir(self.kompozisyon_raw)
        if raw_total and abs(raw_total - 100.0) > 0.01:
            self.ara_sonuclar["normalize_edildi"] = True
            self.ara_sonuclar["orijinal_toplam"] = raw_total
        self.bilesen_keys = list(self.mol_kompozisyon_coolprop.keys())
        self.karisim_str_names_only = self._coolprop_karisim_str_olustur(with_concentrations=False)
        self._log("INFO", f"Cooler sınıfı başlatıldı. Engine: {self.engine}, EOS: {self.eos}")

    def _log(self, level, message, exception=None):
        self.logger(level, message, exception)

    def _init_abstract_state(self, backend=None):
        """Create thermodynamic state. backend overrides auto-detect."""
        engine = self.engine
        if backend is not None:
            # Explicit backend override (e.g. from fallback loops)
            eos = backend
            if backend == "HEOS":
                engine = "CoolProp"
            elif self.engine == "neqsim":
                engine = "neqsim"
            else:
                engine = "CoolProp"
        else:
            eos = self.eos
            engine = self.engine

        resolved_keys = [resolve_fluid_name(k) for k in self.bilesen_keys]
        num_components = len(resolved_keys)
        fractions = [self.mol_kompozisyon_coolprop[k] for k in self.bilesen_keys]

        if engine == "neqsim":
            if not has_neqsim():
                self._log("WARNING", "neqsim kullanılamıyor (Java gerekli), HEOS'a düşüldü.")
                return self._init_abstract_state("HEOS")
            try:
                neqsim_start_jvm()
                return NeqSimFluid(eos, resolved_keys, fractions)
            except Exception as exc:
                fallback = get_fallback_eos(eos)
                if fallback:
                    self._log("WARNING", f"neqsim {eos} başarısız, {fallback} deneniyor.", exc)
                    return self._init_abstract_state(fallback)
                self._log("WARNING", f"neqsim {eos} başarısız, HEOS'a düşüldü.", exc)
                return self._init_abstract_state("HEOS")

        try:
            if eos == "HEOS" and num_components == 1:
                return AbstractState("HEOS", resolved_keys[0])

            state = AbstractState(eos, "&".join(resolved_keys))
            state.set_mole_fractions(fractions)
            return state
        except Exception as exc:
            if eos != "HEOS":
                self._log("WARNING", f"{eos} başlatılamadı, HEOS'a düşüldü.", exc)
                return self._init_abstract_state("HEOS")
            raise

    def _kutlesel_mol_cevir(self, kompozisyon):
        if not kompozisyon:
            return {}

        girdi_tipi = list(kompozisyon.values())[0]["tip"]
        if girdi_tipi == "Molar":
            toplam = sum(v["yuzde"] for v in kompozisyon.values())
            return {k: v["yuzde"] / toplam for k, v in kompozisyon.items()}

        self._log("INFO", "Kütlesel yüzde -> mol kesri dönüşümü")
        mol_komp = {}
        toplam_mol = 0.0
        for bilesen, val in kompozisyon.items():
            resolved = resolve_fluid_name(bilesen)
            mol_i = (val["yuzde"] / 100.0) / CP.PropsSI("M", resolved)
            mol_komp[bilesen] = mol_i
            toplam_mol += mol_i

        return {b: n / toplam_mol for b, n in mol_komp.items()}

    def _coolprop_karisim_str_olustur(self, with_concentrations=True):
        if len(self.bilesen_keys) == 1:
            return self.bilesen_keys[0]

        if with_concentrations:
            return "&".join([f"{b}[{self.mol_kompozisyon_coolprop[b]:.8f}]" for b in self.bilesen_keys])
        return "&".join(self.bilesen_keys)

    def _birim_cevir_P_T(self, P_girdi, T_girdi):
        P_SI = P_girdi.to("pascal").m
        if get_pressure_type(self.raw_p_unit) == "gauge":
            P_SI += self.atmospheric_pressure_pa
        T_SI = T_girdi.to("kelvin").m
        return P_SI, T_SI

    def _birim_cevir_m_dot(self, m_dot_val, m_dot_unit, P_giris_SI, T_giris_SI):
        unit = m_dot_unit.lower()
        if "kg/s" in unit:
            return Q_(m_dot_val, "kg/s").to("kg/s").m
        if "kg/h" in unit:
            return Q_(m_dot_val, "kg/h").to("kg/s").m
        if "sm3/h" in unit or "mmscmd" in unit or "mmscfd" in unit:
            if "sm3/h" in unit or "mmscmd" in unit:
                P_ref = 101325.0
                T_ref = Q_(15, "degC").to("kelvin").m
            else:
                P_ref = Q_(14.73, "psi").to("pascal").m
                T_ref = Q_(60, "degF").to("kelvin").m

            state = self._init_abstract_state()
            self._flash_pt(state, P_ref, T_ref)
            d_std = state.rhomass()

            if "sm3/h" in unit:
                vol_s = Q_(m_dot_val, "m**3/h").to("m**3/s").m
            elif "mmscfd" in unit:
                vol_s = Q_(m_dot_val, "MMscfd").to("m**3/s").m
            else:
                vol_s = Q_(m_dot_val, "MMscmd").to("m**3/s").m
            return vol_s * d_std

        if "am3/h" in unit:
            state = self._init_abstract_state()
            self._flash_pt(state, P_giris_SI, T_giris_SI)
            d_act = state.rhomass()
            return Q_(m_dot_val, "m**3/h").to("m**3/s").m * d_act

        raise ValueError(f"Birim {m_dot_unit} desteklenmiyor.")

    def _gercek_faz_belirle(self, state):
        cp_phase_idx = state.phase()
        rho = state.rhomass()
        if cp_phase_idx == CP.iphase_twophase:
            return "İki Faz"

        try:
            z_factor = state.keyed_output(CP.iZ)
        except Exception:
            z_factor = None

        if z_factor is not None and z_factor > 0.6 and rho < 300:
            if cp_phase_idx in [CP.iphase_supercritical, CP.iphase_supercritical_gas]:
                return "Süperkritik Gaz"
            return "Gaz"

        faz_isim = {
            CP.iphase_liquid: "Sıvı",
            CP.iphase_supercritical: "Süperkritik",
            CP.iphase_supercritical_gas: "Süperkritik Gaz",
            CP.iphase_supercritical_liquid: "Süperkritik Sıvı",
            CP.iphase_critical_point: "Kritik Nokta",
            CP.iphase_gas: "Gaz",
            CP.iphase_twophase: "İki Faz",
            CP.iphase_unknown: "Bilinmiyor",
            CP.iphase_not_imposed: "Atanmamış",
        }.get(cp_phase_idx, "Bilinmiyor")

        if cp_phase_idx == CP.iphase_liquid and rho < 300:
            return "Gaz (Yoğun)"
        return faz_isim

    def _get_saturation_properties(self, P_Pa):
        if P_Pa not in self._saturation:
            self._saturation[P_Pa] = self._solve_saturation_properties(P_Pa)
        sat = self._saturation[P_Pa]
        if sat:
            self.saturation_backend = sat["backend"]
            self.saturation_fallback_applied = sat["fallback_applied"]
            self.saturation_note = sat["note"]
        return sat

    def _solve_saturation_properties(self, P_Pa):
        first = "GERG-2008" if self.engine == "neqsim" else self.eos
        resolved_keys = [resolve_fluid_name(k) for k in self.bilesen_keys]
        try:
            tc_max = max(CP.PropsSI("Tcrit", k) for k in resolved_keys)
        except Exception:
            tc_max = 1000.0

        for backend in dict.fromkeys([first, "HEOS"]):
            try:
                state = self._init_abstract_state(backend)
                state.update(CP.PQ_INPUTS, P_Pa, 0.0)
                t_bubble = state.T()
                h_bubble = state.hmass()
                state.update(CP.PQ_INPUTS, P_Pa, 1.0)
                t_dew = state.T()
                h_dew = state.hmass()

                # Thermodynamic sanity checks (reject unphysical cubic solver roots)
                if t_bubble > t_dew or t_dew > (tc_max + 60.0) or t_bubble > (tc_max + 60.0) or t_bubble < 50.0 or t_dew < 50.0:
                    continue

                is_fallback = (self.engine == "neqsim" and backend == "HEOS") or (self.eos != "HEOS" and backend == "HEOS")
                self.saturation_backend = backend
                self.saturation_fallback_applied = is_fallback
                if is_fallback:
                    backend_display = f"CoolProp/{backend}" if backend == "HEOS" else backend
                    self.saturation_note = (
                        f"Doyma sınırları (çiğ/kabarcık noktaları) {backend_display} ile çözümlendi."
                    )
                    self._log("INFO", self.saturation_note)
                else:
                    self.saturation_note = ""
                return {
                    "backend": backend,
                    "T_dew": t_dew,
                    "T_bubble": t_bubble,
                    "H_dew": h_dew,
                    "H_bubble": h_bubble,
                    "fallback_applied": is_fallback,
                    "note": self.saturation_note,
                }
            except Exception:
                continue
        return None

    def _mixture_surface_tension(self, T_K):
        """Mole-fraction weighted pure-component surface tension [N/m].

        Components above their critical temperature at T_K are skipped and the
        remaining fractions re-normalized. Returns None if no component yields
        a value (screening-level estimate).
        """
        sigma_sum = 0.0
        frac_sum = 0.0
        for b, y_frac in self.mol_kompozisyon_coolprop.items():
            resolved_b = resolve_fluid_name(b)
            try:
                s = CP.PropsSI("I", "T", T_K, "Q", 0, resolved_b)
            except Exception:
                continue
            sigma_sum += y_frac * s
            frac_sum += y_frac
        if frac_sum <= 0 or sigma_sum <= 0:
            return None
        return sigma_sum / frac_sum

    def _build_cooling_profile(self, P_Pa, T_in_SI, T_out_SI):
        key = (P_Pa, T_in_SI, T_out_SI)
        if key not in self._profiles:
            self._profiles[key] = self._solve_cooling_profile(*key)
        return self._profiles[key]

    def _solve_cooling_profile(self, P_Pa, T_in_SI, T_out_SI, n_leg=25):
        """Dense (T, H) points along the cooling path, sorted by H ascending."""
        points = []
        sat = self._get_saturation_properties(P_Pa)

        def add_T(start, end, n):
            for T in np.linspace(start, end, n):
                try:
                    points.append((T, self._h_at_pt(P_Pa, T)))
                except Exception:
                    continue

        if not sat:
            add_T(T_in_SI, T_out_SI, n_leg)
        else:
            T_dew = sat["T_dew"]
            T_bubble = sat["T_bubble"]
            if T_in_SI > T_dew:
                add_T(T_in_SI, T_dew, n_leg)
            sat_state = self._init_abstract_state(sat["backend"])
            for q in np.linspace(1.0, 0.0, n_leg):
                try:
                    sat_state.update(CP.PQ_INPUTS, P_Pa, q)
                    points.append((sat_state.T(), sat_state.hmass()))
                except Exception:
                    continue
            if T_out_SI < T_bubble:
                add_T(T_bubble, T_out_SI, n_leg)

        points = sorted(set(points), key=lambda p: p[1])
        return points

    def _compute_segment_areas(
        self,
        m_dot_SI,
        P_avg_SI,
        T_in_SI,
        T_out_SI,
        air_in_SI,
        air_out_SI,
        H_in,
        H_out,
        AC,
        geom_params,
        D_i,
        A_flow_per_pass,
        G_process,
        h_o_actual,
        eta_o,
        N=12,
    ):
        """Segmental (zone-by-zone) area/U/h/dP calculation.

        Divides the duty into N equal-enthalpy segments, tracking the air-side
        temperature profile, and applies Shah condensation + Silver-Bell-Ghaly
        mass-transfer correction within two-phase segments. Returns None if the
        cooling profile cannot be built (caller falls back to single-point).
        """
        Q_total = m_dot_SI * (H_in - H_out)
        profile = self._build_cooling_profile(P_avg_SI, T_in_SI, T_out_SI)
        if Q_total <= 0 or len(profile) < 3:
            return None

        H_pts = np.array([p[1] for p in profile])
        T_pts = np.array([p[0] for p in profile])
        H_pts, idx = np.unique(H_pts, return_index=True)
        T_pts = T_pts[idx]
        if H_pts.size < 3:
            return None

        H_bounds = np.linspace(H_out, H_in, N + 1)
        T_bounds = np.interp(H_bounds, H_pts, T_pts)

        sat = self._get_saturation_properties(P_avg_SI)
        T_dew = sat["T_dew"] if sat else None
        T_bubble = sat["T_bubble"] if sat else None
        H_dew = sat["H_dew"] if sat else None
        H_bubble = sat["H_bubble"] if sat else None

        tube_od = geom_params['tube_od']
        R_wall = (tube_od * np.log(tube_od / D_i) / (2.0 * geom_params['tube_k'])) * AC.A_increase
        R_in_fouling = geom_params['fouling_in'] * (tube_od * AC.A_increase / D_i)
        R_out_fouling = geom_params['fouling_out']
        R_out = 1.0 / h_o_actual  # h_Briggs_Young already contains the fin efficiency

        L_seg = geom_params['tube_length'] * geom_params['tube_passes'] / N
        roughness = 4.5e-5

        K_minor = 1.5 * (geom_params.get('tube_passes', 1) - 1)
        K_header = header_minor_loss_k(geom_params.get('header_type', ''))
        K_nozzle = NOZZLE_MINOR_K
        K_total_minor = K_minor + K_header + K_nozzle

        total_area = 0.0
        u_weighted = 0.0
        hi_weighted = 0.0
        dp_total = 0.0
        seg_list = []

        for i in range(N):
            T_cold = T_bounds[i]
            T_hot = T_bounds[i + 1]
            H_cold = H_bounds[i]
            H_hot = H_bounds[i + 1]
            T_mid = (T_cold + T_hot) / 2.0
            H_mid = (H_cold + H_hot) / 2.0
            Q_seg = m_dot_SI * (H_hot - H_cold)

            T_air_hot = air_out_SI - (air_out_SI - air_in_SI) * (H_in - H_hot) / (H_in - H_out)
            T_air_cold = air_out_SI - (air_out_SI - air_in_SI) * (H_in - H_cold) / (H_in - H_out)

            dT1 = T_hot - T_air_hot
            dT2 = T_cold - T_air_cold
            if dT1 <= 0 or dT2 <= 0:
                lmtd_seg = T_mid - (T_air_hot + T_air_cold) / 2.0
                if lmtd_seg <= 0:
                    continue
            else:
                lmtd_seg = (dT1 - dT2) / np.log(dT1 / dT2) if abs(dT1 - dT2) > 1e-9 else dT1

            props = self.get_mixture_transport_properties(P_avg_SI, T_mid)

            is_tp = (
                T_dew is not None and T_bubble is not None
                and T_bubble <= T_mid <= T_dew
            )

            # Çapraz akış Ft düzeltme faktörü
            if is_tp and abs(T_hot - T_cold) < 0.5:
                Ft_seg = 1.0
            else:
                try:
                    Ft_seg = ht.air_cooler.Ft_aircooler(
                        Thi=T_hot,
                        Tho=T_cold,
                        Tci=T_air_cold,
                        Tco=T_air_hot,
                        Ntp=max(1, int(geom_params.get('tube_passes', 1))),
                        rows=max(1, int(geom_params.get('tube_rows', 4)))
                    )
                    if np.isnan(Ft_seg) or Ft_seg <= 0.0 or Ft_seg > 1.0:
                        Ft_seg = 0.90
                except Exception:
                    Ft_seg = 0.90

            effective_lmtd_seg = Ft_seg * lmtd_seg

            if is_tp and H_dew is not None and H_bubble is not None:
                x = (H_mid - H_bubble) / (H_dew - H_bubble) if H_dew != H_bubble else 0.5
                x = min(max(x, 0.0), 1.0)
                props_liq = self.get_mixture_transport_properties(P_avg_SI, T_bubble - 0.1)
                props_vap = self.get_mixture_transport_properties(P_avg_SI, T_dew + 0.1)
                mu_l = props_liq["viscosity"]
                k_l = props_liq["conductivity"]
                cp_l = props_liq["cp"]
                rho_v = props_vap["density"]
                rho_l = props_liq["density"]
                mu_v = props_vap["viscosity"]
                h_c = two_phase_h_inside(m_dot_SI, D_i, A_flow_per_pass, mu_l, k_l, cp_l, rho_v, mu_v, x)
                G_v = G_process * x
                Re_v = G_v * D_i / mu_v if mu_v > 0 else 0.0
                Pr_v = props_vap["cp"] * mu_v / props_vap["conductivity"] if props_vap["conductivity"] > 0 else 0.0
                h_v = gnielinski_nusselt(Re_v, Pr_v) * props_vap["conductivity"] / D_i
                dT_dH = (T_dew - T_bubble) / (H_dew - H_bubble) if H_dew != H_bubble else 0.0
                h_inside = silver_bell_ghaly_h(h_c, x, props_vap["cp"], h_v, dT_dH)
                phi_l_sq = two_phase_dP_multiplier(m_dot_SI, D_i, A_flow_per_pass, rho_v, rho_l, mu_v, mu_l, x)
                Re_l = G_process * (1.0 - x) * D_i / mu_l if mu_l > 0 else 0.0
                f_l = fluids.friction_factor(Re_l, eD=roughness / D_i)
                v_l = G_process * (1.0 - x) / rho_l if rho_l > 0 else 0.0
                dp_seg = phi_l_sq * f_l * (L_seg / D_i) * (rho_l * v_l**2 / 2.0)
            else:
                Re = G_process * D_i / props["viscosity"] if props["viscosity"] > 0 else 0.0
                Pr = props["cp"] * props["viscosity"] / props["conductivity"] if props["conductivity"] > 0 else 0.0
                Nu = gnielinski_nusselt(Re, Pr)
                h_inside = Nu * props["conductivity"] / D_i
                v = G_process / props["density"] if props["density"] > 0 else 0.0
                f = fluids.friction_factor(Re, eD=roughness / D_i)
                dp_seg = f * (L_seg / D_i) * (props["density"] * v**2 / 2.0)

            R_in_seg = tube_od * AC.A_increase / (D_i * h_inside) if h_inside > 0 else 0.0
            denom = R_in_seg + R_in_fouling + R_wall + R_out_fouling + R_out
            U_seg = 1.0 / denom if denom > 0 else 0.0
            A_seg = Q_seg / (U_seg * effective_lmtd_seg) if (U_seg > 0 and effective_lmtd_seg > 0) else 0.0

            total_area += A_seg
            u_weighted += U_seg * A_seg
            hi_weighted += h_inside * A_seg
            dp_total += dp_seg

            seg_list.append(HeatExchangerSegment(
                index=i,
                T_in_C=T_hot - 273.15,
                T_out_C=T_cold - 273.15,
                T_air_in_C=T_air_hot - 273.15,
                T_air_out_C=T_air_cold - 273.15,
                Q_kW=Q_seg / 1000.0,
                U_W_m2K=U_seg,
                h_inside_W_m2K=h_inside,
                area_m2=A_seg,
                two_phase=is_tp,
                Ft=round(float(Ft_seg), 4),
            ))

        if total_area <= 0:
            return None

        props_ref = self.get_mixture_transport_properties(P_avg_SI, T_in_SI)
        rho_ref = props_ref.get("density", 1.0)
        v_ref = G_process / rho_ref if rho_ref > 0 else 0.0
        dp_minor = K_total_minor * (rho_ref * v_ref**2 / 2.0)
        dp_process_total = dp_total + dp_minor

        return {
            "total_area_m2": total_area,
            "avg_U_W_m2K": u_weighted / total_area,
            "avg_h_inside_W_m2K": hi_weighted / total_area,
            "gas_dP_friction_Pa": dp_total,
            "gas_dP_minor_Pa": dp_minor,
            "gas_dP_Pa": dp_process_total,
            "segments": seg_list,
        }

    def _flash_pt(self, state, P_Pa, T_K):
        """PT flash; where it fails (common with H2 blends), the clearly-gas rule of the core imposes the gas phase."""
        try:
            state.update(CP.PT_INPUTS, P_Pa, T_K)
        except ValueError:
            if not self._is_clearly_gas(P_Pa, T_K):
                raise
            state.specify_phase(CP.iphase_gas)
            try:
                state.update(CP.PT_INPUTS, P_Pa, T_K)
            finally:
                state.unspecify_phase()

    def _is_clearly_gas(self, P_Pa, T_K):
        key = ("G", P_Pa, T_K)
        if key not in self._cache:
            self._cache[key] = ThermodynamicSolver()._is_clearly_gas(self._coolprop_karisim_str_olustur(), P_Pa, T_K)
        return self._cache[key]

    def _update_state_at_pt(self, state, P_Pa, T_K):
        sat = self._get_saturation_properties(P_Pa)
        if sat and sat["T_bubble"] + SATURATION_TOLERANCE_K < T_K < sat["T_dew"] - SATURATION_TOLERANCE_K:
            raise AmbiguousTwoPhaseInputError(
                "Verilen P-T noktası iki faz bölgesine düşüyor. "
                "Bu bölge yalnızca basınç ve sıcaklık ile tekil olarak tanımlanamaz; "
                "ek olarak kalite veya faz oranı gerekir."
            )

        for dT in (0.0, 0.05, -0.05, 0.25, -0.25, 0.5, -0.5):
            try:
                self._flash_pt(state, P_Pa, T_K + dT)
                return
            except Exception:
                continue

        raise ValueError(f"P-T noktası çözülemedi. P={P_Pa:.3f} Pa, T={T_K:.3f} K")

    def _build_state_from_pt(self, P_Pa, T_K):
        try:
            state = self._init_abstract_state()
            self._update_state_at_pt(state, P_Pa, T_K)
            return state
        except Exception:
            if self.eos != "HEOS" and self.engine == "CoolProp":
                try:
                    state = self._init_abstract_state("HEOS")
                    self._update_state_at_pt(state, P_Pa, T_K)
                    return state
                except Exception:
                    pass
            raise

    def _start_gas_path(self, P_Pa, T_coldest_K):
        """Confirm single-phase gas at the cold end; the slow stability test of a mixture flash is then not repeated.

        At constant pressure the two-phase region is one temperature interval, so nothing condenses above a gas point.
        """
        if self.engine != "CoolProp" or self.eos != "HEOS" or len(self.bilesen_keys) < 2:
            return
        if self._gas_path and self._gas_path[0] == P_Pa and self._gas_path[1] <= T_coldest_K:
            return
        self._gas_path = None
        try:
            if self._get_saturation_properties(P_Pa) or self._phase_at_pt(P_Pa, T_coldest_K) not in (
                "Gaz", "Süperkritik Gaz"
            ):
                return
            state = self._init_abstract_state()
            state.specify_phase(CP.iphase_gas)
        except Exception:
            return
        self._gas_path = (P_Pa, T_coldest_K, state)

    def _gas_path_state(self, P_Pa, T_K):
        """State on the confirmed gas path (valid until the next call), or None: use a full flash."""
        if not self._gas_path or self._gas_path[0] != P_Pa or T_K < self._gas_path[1]:
            return None
        try:
            self._gas_path[2].update(CP.PT_INPUTS, P_Pa, T_K)
            return self._gas_path[2]
        except Exception:
            return None

    def _phase_at_pt(self, P_Pa, T_K):
        key = ("F", P_Pa, T_K)
        if key not in self._cache:
            self._cache[key] = self._gercek_faz_belirle(self._build_state_from_pt(P_Pa, T_K))
        return self._cache[key]

    def _h_at_pt(self, P_Pa, T_K):
        key = (round(P_Pa, 0), round(T_K, 3))
        cached = self._cache.get(("H", key))
        if cached is not None:
            return cached
        val = (self._gas_path_state(P_Pa, T_K) or self._build_state_from_pt(P_Pa, T_K)).hmass()
        if len(self._cache) >= self._cache_max:
            self._cache.clear()
        self._cache[("H", key)] = val
        return val

    def _ideal_gas_reference(self, m_dot_SI, T_in_SI, T_out_SI):
        T_avg = (T_in_SI + T_out_SI) / 2.0
        first = "GERG-2008" if self.engine == "neqsim" else self.eos
        for backend in dict.fromkeys(["HEOS", first]):
            try:
                state = self._init_abstract_state(backend)
                state.update(CP.PT_INPUTS, 101325.0, T_avg)
                cp0 = state.cp0mass()
                return m_dot_SI * cp0 * (T_in_SI - T_out_SI), cp0 / 1000.0
            except Exception:
                continue
        return None, None

    def _calculate_lmtd(self, delta_t_1, delta_t_2):
        if delta_t_1 <= 0 or delta_t_2 <= 0:
            raise HeatExchangerSizingError(
                "LMTD hesabı için her iki terminal sıcaklık farkı da pozitif olmalıdır."
            )

        if np.isclose(delta_t_1, delta_t_2, atol=1e-9):
            return float(delta_t_1)

        return float((delta_t_1 - delta_t_2) / np.log(delta_t_1 / delta_t_2))

    def hesapla_esanjor_boyutlandirma(
        self,
        q_watt,
        process_t_in_k,
        process_t_out_k,
        air_t_in_k,
        air_t_out_k,
        overall_u_w_m2k,
        correction_factor,
    ):
        if overall_u_w_m2k <= 0:
            raise HeatExchangerSizingError("Genel ısı transfer katsayısı (U) 0'dan büyük olmalıdır.")

        if correction_factor <= 0 or correction_factor > 1:
            raise HeatExchangerSizingError("Düzeltme faktörü F, 0 ile 1 arasında olmalıdır.")

        if air_t_out_k <= air_t_in_k:
            raise HeatExchangerSizingError("Hava çıkış sıcaklığı hava giriş sıcaklığından büyük olmalıdır.")

        delta_t_hot_end = process_t_in_k - air_t_out_k
        delta_t_cold_end = process_t_out_k - air_t_in_k
        lmtd_k = self._calculate_lmtd(delta_t_hot_end, delta_t_cold_end)
        effective_lmtd_k = correction_factor * lmtd_k

        if effective_lmtd_k <= 0:
            raise HeatExchangerSizingError("Efektif LMTD pozitif olmalıdır.")

        q_abs_watt = abs(q_watt)
        ua_required_w_k = q_abs_watt / effective_lmtd_k
        required_area_m2 = ua_required_w_k / overall_u_w_m2k

        return {
            "air_in_C": air_t_in_k - 273.15,
            "air_out_C": air_t_out_k - 273.15,
            "delta_t_hot_end_K": delta_t_hot_end,
            "delta_t_cold_end_K": delta_t_cold_end,
            "min_terminal_delta_t_K": min(delta_t_hot_end, delta_t_cold_end),
            "lmtd_K": lmtd_k,
            "correction_factor": correction_factor,
            "effective_lmtd_K": effective_lmtd_k,
            "overall_u_W_m2K": overall_u_w_m2k,
            "ua_required_W_K": ua_required_w_k,
            "required_area_m2": required_area_m2,
        }

    def hesapla_sogutma_bolgeleri(self, m_dot_SI, P_in_SI, P_out_SI, T_in_SI, T_out_SI, H_in, H_out):
        P_avg = (P_in_SI + P_out_SI) / 2.0
        Q_total_W = m_dot_SI * (H_in - H_out)
        sat = self._get_saturation_properties(P_avg)

        bolgeler = []
        cooling_curve = []

        def add_curve_segment(T_start, T_end, P_Pa, n=20):
            for temp_k in np.linspace(T_start, T_end, n):
                try:
                    hmass = self._h_at_pt(P_Pa, temp_k)
                except Exception:
                    continue
                cooling_curve.append((temp_k - 273.15, hmass / 1000.0))

        def make_bolge(ad, T_start, T_end, h_start, h_end, renk):
            q_w = m_dot_SI * (h_start - h_end)
            q_frac = q_w / Q_total_W if abs(Q_total_W) > 1e-12 else 0.0
            return {
                "bolge_adi": ad,
                "T_in_C": T_start - 273.15,
                "T_out_C": T_end - 273.15,
                "H_in_kJ_kg": h_start / 1000.0,
                "H_out_kJ_kg": h_end / 1000.0,
                "Q_kW": q_w / 1000.0,
                "Q_frac": q_frac,
                "renk": renk,
            }

        if not sat:
            add_curve_segment(T_in_SI, T_out_SI, P_avg)
            return [make_bolge("🌡️ Tek Bölge Soğutma", T_in_SI, T_out_SI, H_in, H_out, "#3498db")], cooling_curve

        T_dew = sat["T_dew"]
        T_bubble = sat["T_bubble"]
        H_dew = sat["H_dew"]
        H_bubble = sat["H_bubble"]

        if T_bubble + SATURATION_TOLERANCE_K < T_in_SI < T_dew - SATURATION_TOLERANCE_K:
            raise AmbiguousTwoPhaseInputError("Giriş noktası iki faz bölgesinde. Kalite bilgisi olmadan hesap yapılamaz.")
        if T_bubble + SATURATION_TOLERANCE_K < T_out_SI < T_dew - SATURATION_TOLERANCE_K:
            raise AmbiguousTwoPhaseInputError("Çıkış noktası iki faz bölgesinde. Kalite bilgisi olmadan hesap yapılamaz.")

        if T_in_SI >= T_dew - SATURATION_TOLERANCE_K and T_out_SI >= T_dew - SATURATION_TOLERANCE_K:
            add_curve_segment(T_in_SI, T_out_SI, P_avg)
            return [make_bolge("🌬️ Gaz Soğutma", T_in_SI, T_out_SI, H_in, H_out, "#3498db")], cooling_curve

        if T_in_SI <= T_bubble + SATURATION_TOLERANCE_K and T_out_SI <= T_bubble + SATURATION_TOLERANCE_K:
            add_curve_segment(T_in_SI, T_out_SI, P_avg)
            return [make_bolge("🧊 Sıvı Soğutma", T_in_SI, T_out_SI, H_in, H_out, "#27ae60")], cooling_curve

        if T_in_SI > T_dew - SATURATION_TOLERANCE_K and T_out_SI < T_bubble + SATURATION_TOLERANCE_K:
            if T_in_SI > T_dew + SATURATION_TOLERANCE_K:
                add_curve_segment(T_in_SI, T_dew, P_avg)
                bolgeler.append(
                    make_bolge("🌬️ Gaz Soğutma (Desuperheating)", T_in_SI, T_dew, H_in, H_dew, "#3498db")
                )

            sat_state = self._init_abstract_state(sat["backend"])
            for quality in np.linspace(1.0, 0.0, 20):
                try:
                    sat_state.update(CP.PQ_INPUTS, P_avg, quality)
                except Exception:
                    continue
                cooling_curve.append((sat_state.T() - 273.15, sat_state.hmass() / 1000.0))

            bolgeler.append(
                make_bolge("💧 Yoğuşma (Condensing)", T_dew, T_bubble, H_dew, H_bubble, "#e74c3c")
            )

            if T_out_SI < T_bubble - SATURATION_TOLERANCE_K:
                add_curve_segment(T_bubble, T_out_SI, P_avg)
                bolgeler.append(
                    make_bolge("🧊 Sıvı Soğutma (Subcooling)", T_bubble, T_out_SI, H_bubble, H_out, "#27ae60")
                )

            return bolgeler, cooling_curve

        add_curve_segment(T_in_SI, T_out_SI, P_avg)
        self._log("WARNING", "Bölgesel analiz tek bölgeye indirildi; sıcaklık yolu beklenen faz geçiş şablonuna uymuyor.")
        return [make_bolge("🌡️ Tek Bölge Soğutma", T_in_SI, T_out_SI, H_in, H_out, "#3498db")], cooling_curve

    def hesapla_isi_yuku(
        self,
        m_dot_val,
        m_dot_unit,
        P_in_Q,
        P_out_Q,
        T_in_Q,
        T_out_Q,
        air_sizing_inputs=None,
    ):
        self._log("INFO", "--- HESAPLAMA BAŞLATILDI ---")
        P_in_SI, T_in_SI = self._birim_cevir_P_T(P_in_Q, T_in_Q)
        P_out_SI, _ = self._birim_cevir_P_T(P_out_Q, T_in_Q)
        T_out_SI = T_out_Q.to("kelvin").m

        m_dot_SI = self._birim_cevir_m_dot(m_dot_val, m_dot_unit, P_in_SI, T_in_SI)

        inlet_state = self._build_state_from_pt(P_in_SI, T_in_SI)
        outlet_state = self._build_state_from_pt(P_out_SI, T_out_SI)

        H_in = inlet_state.hmass()
        H_out = outlet_state.hmass()
        rho_in = inlet_state.rhomass()
        rho_out = outlet_state.rhomass()
        faz_in = self._gercek_faz_belirle(inlet_state)
        faz_out = self._gercek_faz_belirle(outlet_state)

        Q_watt = m_dot_SI * (H_in - H_out)

        self.ara_sonuclar = {
            "m_dot_kg_s": m_dot_SI,
            "P_in_Pa": P_in_SI,
            "P_out_Pa": P_out_SI,
            "T_in_K": T_in_SI,
            "T_out_K": T_out_SI,
            "H_in_kJ_kg": H_in / 1000.0,
            "H_out_kJ_kg": H_out / 1000.0,
            "rho_in": rho_in,
            "rho_out": rho_out,
            "faz_in": faz_in,
            "faz_out": faz_out,
            "delta_P_bar": (P_in_SI - P_out_SI) / 1e5,
        }

        Q_ideal_watt, cp0_kj_kgk = self._ideal_gas_reference(m_dot_SI, T_in_SI, T_out_SI)
        if cp0_kj_kgk is not None:
            self.ara_sonuclar["Cp_ideal"] = cp0_kj_kgk

        bolgeler, cooling_curve = self.hesapla_sogutma_bolgeleri(
            m_dot_SI, P_in_SI, P_out_SI, T_in_SI, T_out_SI, H_in, H_out
        )
        self.ara_sonuclar["bolgeler"] = bolgeler
        self.ara_sonuclar["cooling_curve"] = cooling_curve
        self.ara_sonuclar["faz_degisimi_var"] = any("Yoğuşma" in b["bolge_adi"] for b in bolgeler)
        self.ara_sonuclar["saturation_backend"] = self.saturation_backend
        self.ara_sonuclar["saturation_fallback_applied"] = self.saturation_fallback_applied
        self.ara_sonuclar["saturation_note"] = self.saturation_note

        if air_sizing_inputs:
            air_t_in_k = air_sizing_inputs["air_in_q"].to("kelvin").m
            air_t_out_k = air_sizing_inputs["air_out_q"].to("kelvin").m
            self.ara_sonuclar["tasarim"] = self.hesapla_esanjor_boyutlandirma(
                q_watt=Q_watt,
                process_t_in_k=T_in_SI,
                process_t_out_k=T_out_SI,
                air_t_in_k=air_t_in_k,
                air_t_out_k=air_t_out_k,
                overall_u_w_m2k=air_sizing_inputs["overall_u_w_m2k"],
                correction_factor=air_sizing_inputs["correction_factor"],
            )

        faz_uyari = None
        if self.ara_sonuclar["faz_degisimi_var"]:
            faz_uyari = f"Yoğuşma tespit edildi! ({faz_in} -> {faz_out})"

        q_ideal_quantity = Q_(Q_ideal_watt, "watt") if Q_ideal_watt is not None else None
        return Q_(Q_watt, "watt"), q_ideal_quantity, faz_uyari

    def get_mixture_transport_properties(self, P_Pa, T_K):
        key = (round(P_Pa, 0), round(T_K, 3))
        cached = self._cache.get(("T", key))
        if cached is not None:
            return cached
        mw_mix = 0.0
        visc_sum = 0.0
        cond_sum = 0.0
        mw_list = []
        visc_list = []
        cond_list = []
        is_liquid = False
        try:
            state = self._gas_path_state(P_Pa, T_K)
            if state is None:
                state = self._init_abstract_state()
                self._flash_pt(state, P_Pa, T_K)
            rho = state.rhomass()
            cp = state.cpmass()
            # A HEOS mixture flash also reports "liquid" for gas; same density limit as _gercek_faz_belirle
            is_liquid = (state.phase() == CP.iphase_liquid and rho >= 300.0) or (rho > 350.0)
        except Exception:
            rho, cp = self._two_phase_density_cp_fallback(P_Pa, T_K)
            is_liquid = (rho > 350.0)

        default_v = 1.0e-4 if is_liquid else 1.5e-5
        default_c = 0.10 if is_liquid else 0.025
        for b, y_frac in self.mol_kompozisyon_coolprop.items():
            resolved_b = resolve_fluid_name(b)
            mw = 0.0
            v = default_v
            c = default_c
            try:
                mw = CP.PropsSI("M", resolved_b)
                v = CP.PropsSI("V", "P", P_Pa, "T", T_K, resolved_b)
                c = CP.PropsSI("L", "P", P_Pa, "T", T_K, resolved_b)
            except Exception:
                try:
                    mw = CP.PropsSI("M", resolved_b)
                except Exception:
                    mw = 0.0
            mw_mix += y_frac * mw
            visc_sum += y_frac * v
            cond_sum += y_frac * c
            mw_list.append(mw)
            visc_list.append(v)
            cond_list.append(c)

        mol_fracs = [self.mol_kompozisyon_coolprop[b] for b in self.mol_kompozisyon_coolprop]
        if is_liquid:
            try:
                log_v = sum(y * np.log(max(vi, 1e-7)) for y, vi in zip(mol_fracs, visc_list))
                visc_mix = float(np.exp(log_v))
            except Exception:
                visc_mix = visc_sum
            cond_mix = cond_sum
        elif len(mol_fracs) >= 2:
            try:
                visc_mix = wilke_mixture_viscosity(mol_fracs, visc_list, mw_list)
                cond_mix = mason_saxena_mixture_conductivity(mol_fracs, cond_list, mw_list)
            except Exception:
                visc_mix = visc_sum
                cond_mix = cond_sum
        else:
            visc_mix = visc_sum
            cond_mix = cond_sum

        result = {
            "viscosity": visc_mix if visc_mix > 0 else default_v,
            "conductivity": cond_mix if cond_mix > 0 else default_c,
            "density": rho,
            "cp": cp,
            "mw": mw_mix
        }
        if len(self._cache) >= self._cache_max:
            self._cache.clear()
        self._cache[("T", key)] = result
        return result

    def _two_phase_density_cp_fallback(self, P_Pa, T_K):
        sat = self._get_saturation_properties(P_Pa)
        if sat and sat["T_dew"] - sat["T_bubble"] > 1e-6:
            try:
                st_l = self._init_abstract_state(sat["backend"])
                st_l.update(CP.PQ_INPUTS, P_Pa, 0.0)
                rho_l = st_l.rhomass()
                cp_l = st_l.cpmass()
                st_v = self._init_abstract_state(sat["backend"])
                st_v.update(CP.PQ_INPUTS, P_Pa, 1.0)
                rho_v = st_v.rhomass()
                cp_v = st_v.cpmass()
                x = (T_K - sat["T_bubble"]) / (sat["T_dew"] - sat["T_bubble"])
                x = min(max(x, 0.0), 1.0)
                if rho_v > 0 and rho_l > 0:
                    rho = 1.0 / (x / rho_v + (1.0 - x) / rho_l)
                else:
                    rho = 1.5
                return rho, x * cp_v + (1.0 - x) * cp_l
            except Exception:
                pass
        return 1.5, 2000.0

    def get_phase_envelope(self):
        """PT phase envelope (CoolProp HEOS mixtures) with critical point.

        Returns dict of T_C / P_bar arrays plus critical/cricondentherm/
        cricondenbar, or None if the envelope cannot be built.
        """
        try:
            state = self._init_abstract_state()
            state.build_phase_envelope("")
            data = state.get_phase_envelope_data()
            T = np.asarray(data.T, dtype=float)
            P = np.asarray(data.p, dtype=float)
            if T.size < 10:
                return None
            icrit = int(data.icrit) if (getattr(data, "icrit", 0) and 0 < getattr(data, "icrit", 0) < T.size - 1) else None
            if icrit is not None and not (0 <= icrit < T.size):
                icrit = None
            return PhaseEnvelopeData(
                T_C=T - 273.15,
                P_bar=P / 1e5,
                T_crit_C=float(T[icrit] - 273.15) if icrit is not None else None,
                P_crit_bar=float(P[icrit] / 1e5) if icrit is not None else None,
                cricondentherm_C=float(T.max() - 273.15),
                cricondenbar_bar=float(P.max() / 1e5),
            )
        except Exception as exc:
            self._log("WARNING", "Faz zarfı oluşturulamadı.", exc)
            return None

    def hesapla_detayli_dizayn(
        self,
        m_dot_val,
        m_dot_unit,
        P_in_Q,
        P_out_Q,
        T_in_Q,
        T_out_Q,
        air_in_Q,
        air_out_Q,
        geom_params,
        p_atm_pa=DEFAULT_ATM_PRESSURE_PA,
    ):
        P_in_SI, T_in_SI = self._birim_cevir_P_T(P_in_Q, T_in_Q)
        P_out_SI, _ = self._birim_cevir_P_T(P_out_Q, T_in_Q)
        T_out_SI = T_out_Q.to("kelvin").m
        m_dot_SI = self._birim_cevir_m_dot(m_dot_val, m_dot_unit, P_in_SI, T_in_SI)
        
        air_in_SI = air_in_Q.to("kelvin").m
        air_out_SI = air_out_Q.to("kelvin").m
        
        T_avg_SI = (T_in_SI + T_out_SI) / 2.0
        P_avg_SI = (P_in_SI + P_out_SI) / 2.0
        
        self._start_gas_path(P_avg_SI, T_out_SI)

        H_in = self._h_at_pt(P_in_SI, T_in_SI)
        H_out = self._h_at_pt(P_out_SI, T_out_SI)
        Q_total_W = m_dot_SI * (H_in - H_out)

        N_tubes_total = geom_params['tube_rows'] * geom_params['tubes_per_row']
        D_i = geom_params['tube_od'] - 2 * geom_params['tube_thickness']
        A_flow_per_pass = (np.pi * D_i**2 / 4.0) * (N_tubes_total / geom_params['tube_passes'])
        G_process = m_dot_SI / A_flow_per_pass

        sat = self._get_saturation_properties(P_avg_SI)
        is_condensing = (
            sat is not None
            and T_in_SI > sat["T_dew"] - SATURATION_TOLERANCE_K
            and T_out_SI < sat["T_bubble"] + SATURATION_TOLERANCE_K
        )
        if is_condensing:
            x_avg = 0.5
            T_sat_liq = sat["T_bubble"] - 0.1
            T_sat_vap = sat["T_dew"] + 0.1
            props_liq = self.get_mixture_transport_properties(P_avg_SI, T_sat_liq)
            props_vap = self.get_mixture_transport_properties(P_avg_SI, T_sat_vap)
            rho_v = props_vap["density"]
            rho_l = props_liq["density"]
            mu_v = props_vap["viscosity"]
            mu_l = props_liq["viscosity"]
            k_l = props_liq["conductivity"]
            cp_l = props_liq["cp"]
            sigma = self._mixture_surface_tension(T_sat_liq)
            rho_tp = two_phase_density(x_avg, rho_v, rho_l, G_process, sigma)
            props_avg = {
                "viscosity": x_avg * mu_v + (1 - x_avg) * mu_l,
                "conductivity": x_avg * props_vap["conductivity"] + (1 - x_avg) * k_l,
                "density": rho_tp,
                "cp": x_avg * props_vap["cp"] + (1 - x_avg) * cp_l,
                "mw": props_vap["mw"]
            }
        else:
            props_avg = self.get_mixture_transport_properties(P_avg_SI, T_avg_SI)
        
        T_air_avg = (air_in_SI + air_out_SI) / 2.0
        rho_air = p_atm_pa / (287.05 * T_air_avg)
        Cp_air = 1007.0
        mu_air = 1.85e-5
        k_air = 0.0263
        
        m_dot_air = Q_total_W / (Cp_air * (air_out_SI - air_in_SI)) if (air_out_SI > air_in_SI) else 0.0
        
        pitch_n, pitch_p = resolve_pitches(geom_params['pitch'], geom_params['angle'])
        AC = AirCooledExchanger(
            tube_rows=geom_params['tube_rows'],
            tube_passes=geom_params['tube_passes'],
            tubes_per_row=geom_params['tubes_per_row'],
            tube_length=geom_params['tube_length'],
            tube_diameter=geom_params['tube_od'],
            fin_thickness=geom_params['fin_thickness'],
            fin_density=geom_params['fin_density'],
            pitch_normal=pitch_n,
            pitch_parallel=pitch_p,
            fin_height=geom_params['fin_height'],
            tube_thickness=geom_params['tube_thickness']
        )
        
        v_process = G_process / props_avg['density']
        
        Re_process = G_process * D_i / props_avg['viscosity']
        Pr_process = props_avg['cp'] * props_avg['viscosity'] / props_avg['conductivity']
        
        if is_condensing:
            h_inside = two_phase_h_inside(m_dot_SI, D_i, A_flow_per_pass,
                                          mu_l, k_l, cp_l, rho_v, mu_v, x_avg)
        else:
            Nu_process = gnielinski_nusselt(Re_process, Pr_process)
            h_inside = Nu_process * props_avg['conductivity'] / D_i
        
        h_o_bare_basis = ht.air_cooler.h_Briggs_Young(
            m=m_dot_air,
            A=AC.A,
            A_min=AC.A_min,
            A_increase=AC.A_increase,
            A_fin=AC.A_fin,
            A_tube_showing=AC.A_tube_showing,
            tube_diameter=AC.tube_diameter,
            fin_diameter=AC.fin_diameter,
            bare_length=AC.bare_length,
            fin_thickness=AC.fin_thickness,
            rho=rho_air,
            Cp=Cp_air,
            mu=mu_air,
            k=k_air,
            k_fin=geom_params['fin_k']
        )
        
        h_o_actual = h_o_bare_basis / AC.A_increase
        
        eta_fin = ht.air_cooler.fin_efficiency_Kern_Kraus(
            Do=geom_params['tube_od'],
            D_fin=AC.fin_diameter,
            t_fin=geom_params['fin_thickness'],
            k_fin=geom_params['fin_k'],
            h=h_o_actual
        )
        
        eta_o = 1.0 - (AC.A_fin / AC.A) * (1.0 - eta_fin)
        
        R_wall = (geom_params['tube_od'] * np.log(geom_params['tube_od'] / D_i) / (2.0 * geom_params['tube_k'])) * AC.A_increase
        R_in = (geom_params['tube_od'] * AC.A_increase / (D_i * h_inside))
        R_in_fouling = geom_params['fouling_in'] * (geom_params['tube_od'] * AC.A_increase / D_i)
        R_out_fouling = geom_params['fouling_out']
        R_out = 1.0 / h_o_actual  # h_Briggs_Young already contains the fin efficiency
        
        U_outside = 1.0 / (R_in + R_in_fouling + R_wall + R_out_fouling + R_out)
        
        seg = self._compute_segment_areas(
            m_dot_SI, P_avg_SI, T_in_SI, T_out_SI,
            air_in_SI, air_out_SI, H_in, H_out,
            AC, geom_params, D_i, A_flow_per_pass, G_process,
            h_o_actual, eta_o
        )
        segmental_applied = seg is not None
        
        try:
            Ft = ht.air_cooler.Ft_aircooler(
                Thi=T_in_SI,
                Tho=T_out_SI,
                Tci=air_in_SI,
                Tco=air_out_SI,
                Ntp=geom_params['tube_passes'],
                rows=geom_params['tube_rows']
            )
            if np.isnan(Ft) or Ft <= 0:
                Ft = 0.90
        except Exception:
            Ft = 0.90
            
        dT_hot = T_in_SI - air_out_SI
        dT_cold = T_out_SI - air_in_SI
        lmtd = self._calculate_lmtd(dT_hot, dT_cold)
        effective_lmtd = Ft * lmtd
        
        UA_required = Q_total_W / effective_lmtd
        if segmental_applied:
            Area_required = seg["total_area_m2"]
            U_outside = seg["avg_U_W_m2K"]
            h_inside = seg["avg_h_inside_W_m2K"]
        else:
            Area_required = UA_required / U_outside
        overdesign = (AC.A - Area_required) / Area_required * 100.0 if Area_required > 0 else 0.0
        
        dP_air = ht.air_cooler.dP_ESDU_high_fin(
            m=m_dot_air,
            A_min=AC.A_min,
            A_increase=AC.A_increase,
            flow_area_contraction_ratio=AC.flow_area_contraction_ratio,
            tube_diameter=AC.tube_diameter,
            pitch_parallel=AC.pitch_parallel,
            pitch_normal=AC.pitch_normal,
            tube_rows=AC.tube_rows,
            rho=rho_air,
            mu=mu_air
        )
        
        V_air_m3_s = m_dot_air / rho_air
        
        draft_type = geom_params.get('draft_type', 'Forced')
        is_induced = str(draft_type).lower().startswith('induced') or 'indü' in str(draft_type).lower()
        T_air_fan = air_out_SI if is_induced else air_in_SI
        rho_air_fan = p_atm_pa / (287.05 * T_air_fan)
        V_air_fan_m3_s = m_dot_air / rho_air_fan
        
        fan_diameter = geom_params.get('fan_diameter', 2.44)
        n_fans = geom_params.get('n_fans', 1)
        fan_rpm = geom_params.get('fan_rpm', 350)
        A_fan = n_fans * np.pi * fan_diameter**2 / 4.0
        v_fan = V_air_fan_m3_s / A_fan if A_fan > 0 else 0.0
        dP_dynamic = 0.5 * rho_air_fan * v_fan**2
        dP_plenum = 0.10 * dP_air
        total_dP_fan = dP_air + dP_dynamic + dP_plenum
        fan_power_W = (V_air_fan_m3_s * total_dP_fan) / geom_params['fan_efficiency']
        v_tip = fan_tip_speed(fan_diameter, fan_rpm)
        fan_Lw = estimate_fan_sound_power_level(V_air_fan_m3_s, total_dP_fan)
        
        K_minor = 1.5 * (geom_params['tube_passes'] - 1)
        K_header = header_minor_loss_k(geom_params.get('header_type', ''))
        K_nozzle = NOZZLE_MINOR_K
        dP_process_minor = (K_minor + K_header + K_nozzle) * (props_avg['density'] * v_process**2 / 2.0)

        if is_condensing:
            phi_l_sq = two_phase_dP_multiplier(m_dot_SI, D_i, A_flow_per_pass,
                                               rho_v, rho_l, mu_v, mu_l, x_avg)
            Re_l = G_process * (1.0 - x_avg) * D_i / mu_l
            roughness = 4.5e-5
            relative_roughness = roughness / D_i
            f_l = fluids.friction_factor(Re_l, eD=relative_roughness)
            v_l = G_process * (1.0 - x_avg) / rho_l
            L_total = geom_params['tube_length'] * geom_params['tube_passes']
            dP_l_friction = f_l * (L_total / D_i) * (rho_l * v_l**2 / 2.0)
            dP_process_friction = phi_l_sq * dP_l_friction
            dP_process_total_Pa = dP_process_friction + dP_process_minor
        else:
            roughness = 4.5e-5
            relative_roughness = roughness / D_i
            f_friction = fluids.friction_factor(Re_process, eD=relative_roughness)
            
            L_total = geom_params['tube_length'] * geom_params['tube_passes']
            dP_process_friction = f_friction * (L_total / D_i) * (props_avg['density'] * v_process**2 / 2.0)
            dP_process_total_Pa = dP_process_friction + dP_process_minor

        if segmental_applied:
            dP_process_friction = seg["gas_dP_friction_Pa"]
            dP_process_minor = seg["gas_dP_minor_Pa"]
            dP_process_total_Pa = seg["gas_dP_Pa"]
        
        return {
            "Q_kW": Q_total_W / 1000.0,
            "U_W_m2K": U_outside,
            "actual_area_m2": AC.A,
            "required_area_m2": Area_required,
            "overdesign_pct": overdesign,
            "lmtd_K": lmtd,
            "Ft": Ft,
            "effective_lmtd_K": effective_lmtd,
            "m_dot_air_kg_s": m_dot_air,
            "V_air_m3_h": V_air_m3_s * 3600.0,
            "dP_air_Pa": dP_air,
            "fan_power_kW": fan_power_W / 1000.0,
            "h_inside_W_m2K": h_inside,
            "h_outside_actual_W_m2K": h_o_actual,
            "fin_efficiency": eta_fin,
            "surface_efficiency": eta_o,
            "gas_velocity_m_s": v_process,
            "gas_Re": Re_process,
            "gas_dP_bar": dP_process_total_Pa / 1e5,
            "gas_dP_friction_bar": dP_process_friction / 1e5,
            "gas_dP_minor_bar": dP_process_minor / 1e5,
            "gas_in_phase": self._phase_at_pt(P_in_SI, T_in_SI),
            "gas_out_phase": self._phase_at_pt(P_out_SI, T_out_SI),
            "condensation_applied": is_condensing,
            "dP_dynamic_Pa": dP_dynamic,
            "dP_plenum_Pa": dP_plenum,
            "total_dP_fan_Pa": total_dP_fan,
            "v_fan_m_s": v_fan,
            "fan_diameter_m": fan_diameter,
            "n_fans": n_fans,
            "fan_rpm": fan_rpm,
            "fan_tip_speed_m_s": v_tip,
            "fan_sound_power_dB": fan_Lw,
            "draft_type": draft_type,
            "segmental_applied": segmental_applied,
            "segments": seg["segments"] if segmental_applied else [],
            "gas_dP_segmental_bar": dP_process_total_Pa / 1e5,
            "saturation_backend": sat.get("backend") if sat else None,
            "saturation_fallback_applied": getattr(self, "saturation_fallback_applied", False),
            "saturation_note": getattr(self, "saturation_note", ""),
        }

    def hesapla_degerlendirme_rating(
        self,
        m_dot_val,
        m_dot_unit,
        P_in_Q,
        P_out_Q,
        T_in_Q,
        air_in_Q,
        V_air_m3_h,
        geom_params,
        p_atm_pa=DEFAULT_ATM_PRESSURE_PA,
    ):
        P_in_SI, T_in_SI = self._birim_cevir_P_T(P_in_Q, T_in_Q)
        P_out_SI, _ = self._birim_cevir_P_T(P_out_Q, T_in_Q)
        P_avg_SI = (P_in_SI + P_out_SI) / 2.0
        m_dot_SI = self._birim_cevir_m_dot(m_dot_val, m_dot_unit, P_in_SI, T_in_SI)
        air_in_SI = air_in_Q.to("kelvin").m

        rho_air_in = p_atm_pa / (287.05 * air_in_SI)
        Cp_air = 1007.0
        mu_air = 1.85e-5
        k_air = 0.0263

        m_dot_air = (V_air_m3_h / 3600.0) * rho_air_in
        C_air = m_dot_air * Cp_air

        pitch_n, pitch_p = resolve_pitches(geom_params['pitch'], geom_params['angle'])
        AC = AirCooledExchanger(
            tube_rows=geom_params['tube_rows'],
            tube_passes=geom_params['tube_passes'],
            tubes_per_row=geom_params['tubes_per_row'],
            tube_length=geom_params['tube_length'],
            tube_diameter=geom_params['tube_od'],
            fin_thickness=geom_params['fin_thickness'],
            fin_density=geom_params['fin_density'],
            pitch_normal=pitch_n,
            pitch_parallel=pitch_p,
            fin_height=geom_params['fin_height'],
            tube_thickness=geom_params['tube_thickness']
        )
        A_actual = AC.A
        N_tubes_total = geom_params['tube_rows'] * geom_params['tubes_per_row']
        D_i = geom_params['tube_od'] - 2 * geom_params['tube_thickness']
        A_flow_per_pass = (np.pi * D_i**2 / 4.0) * (N_tubes_total / geom_params['tube_passes'])
        G_process = m_dot_SI / A_flow_per_pass if A_flow_per_pass > 0 else 0.0

        sat = self._get_saturation_properties(P_avg_SI)
        T_dew = sat["T_dew"] if sat else None
        T_bubble = sat["T_bubble"] if sat else None
        H_dew = sat["H_dew"] if sat else None
        H_bubble = sat["H_bubble"] if sat else None

        # Build dense cooling profile for enthalpy/temperature flash interpolation
        T_curve_min = min(air_in_SI - 2.0, T_in_SI - 5.0)
        profile = self._build_cooling_profile(P_avg_SI, T_in_SI, T_curve_min)
        if profile and len(profile) >= 3:
            H_pts = np.array([p[1] for p in profile])
            T_pts = np.array([p[0] for p in profile])
            H_pts, u_idx = np.unique(H_pts, return_index=True)
            T_pts = T_pts[u_idx]
        else:
            H_in_est = self._h_at_pt(P_avg_SI, T_in_SI)
            H_pts = np.array([H_in_est - 1e6, H_in_est])
            T_pts = np.array([T_curve_min, T_in_SI])

        H_in = self._h_at_pt(P_avg_SI, T_in_SI)
        H_min = float(np.interp(air_in_SI, T_pts, H_pts))
        Q_max_gas = m_dot_SI * (H_in - H_min) if (H_in > H_min and m_dot_SI > 0) else 0.0
        Q_max_air = C_air * (T_in_SI - air_in_SI) if (T_in_SI > air_in_SI and C_air > 0) else 0.0
        Q_max = min(Q_max_gas, Q_max_air) if (Q_max_gas > 0 and Q_max_air > 0) else 0.0

        # Guard against zero flow or no heat transfer possible
        if Q_max <= 0.0 or T_in_SI <= air_in_SI or m_dot_SI <= 0.0 or m_dot_air <= 0.0:
            props_in = self.get_mixture_transport_properties(P_in_SI, T_in_SI)
            v_process = G_process / props_in['density'] if props_in['density'] > 0 else 0.0
            Re_process = G_process * D_i / props_in['viscosity'] if props_in['viscosity'] > 0 else 0.0
            return {
                "Q_kW": 0.0,
                "T_gas_out_C": T_in_SI - 273.15,
                "T_air_out_C": air_in_SI - 273.15,
                "U_W_m2K": 0.0,
                "effectiveness": 0.0,
                "NTU": 0.0,
                "dP_air_Pa": 0.0,
                "gas_dP_bar": 0.0,
                "gas_dP_friction_bar": 0.0,
                "gas_dP_minor_bar": 0.0,
                "gas_velocity_m_s": v_process,
                "gas_Re": Re_process,
                "h_inside_W_m2K": 0.0,
                "h_outside_actual_W_m2K": 0.0,
                "fin_efficiency": 0.0,
                "surface_efficiency": 0.0,
                "gas_out_phase": self._gercek_faz_belirle(self._build_state_from_pt(P_out_SI, T_in_SI)),
                "gas_out_quality": 1.0,
                "condensation_applied": False,
                "segmental_applied": False,
                "segments": [],
                "actual_area_m2": A_actual,
                "required_area_m2": 0.0,
                "margin_pct": 0.0,
                "solver_method": "enthalpy_flash_brent",
            }

        # Precompute saturation liquid and vapor properties if applicable
        props_liq_sat = None
        props_vap_sat = None
        if sat is not None and T_bubble is not None and T_dew is not None:
            try:
                props_liq_sat = self.get_mixture_transport_properties(P_avg_SI, T_bubble - 0.1)
                props_vap_sat = self.get_mixture_transport_properties(P_avg_SI, T_dew + 0.1)
            except Exception:
                props_liq_sat = None
                props_vap_sat = None

        def eval_rating_state(Q_candidate):
            H_out_c = H_in - Q_candidate / m_dot_SI
            T_gas_out_c = float(np.interp(H_out_c, H_pts, T_pts))
            T_air_out_c = air_in_SI + Q_candidate / C_air

            if sat is not None and H_dew is not None and H_bubble is not None and H_dew > H_bubble:
                if H_out_c >= H_dew:
                    x_out_c = 1.0
                elif H_out_c <= H_bubble:
                    x_out_c = 0.0
                else:
                    x_out_c = max(0.0, min(1.0, (H_out_c - H_bubble) / (H_dew - H_bubble)))
                is_cond = (T_in_SI > T_dew - SATURATION_TOLERANCE_K) and (T_gas_out_c < T_dew + SATURATION_TOLERANCE_K)
            else:
                x_out_c = 1.0
                is_cond = False

            dt1 = max(1e-3, T_in_SI - T_air_out_c)
            dt2 = max(1e-3, T_gas_out_c - air_in_SI)

            if abs(dt1 - dt2) < 0.01:
                lmtd = (dt1 + dt2) / 2.0
            else:
                lmtd = (dt1 - dt2) / np.log(dt1 / dt2)

            if is_cond and abs(T_in_SI - T_gas_out_c) < 1.0:
                Ft = 1.0
            else:
                try:
                    Ft = ht.air_cooler.Ft_aircooler(
                        T_in_SI, T_gas_out_c, air_in_SI, T_air_out_c,
                        geom_params['tube_rows'], geom_params['tube_passes']
                    )
                    if np.isnan(Ft) or Ft <= 0:
                        Ft = 1.0
                except Exception:
                    Ft = 1.0

            T_air_avg = (air_in_SI + T_air_out_c) / 2.0
            rho_air_avg = p_atm_pa / (287.05 * T_air_avg)
            h_o_bare = ht.air_cooler.h_Briggs_Young(
                m=m_dot_air,
                A=AC.A,
                A_min=AC.A_min,
                A_increase=AC.A_increase,
                A_fin=AC.A_fin,
                A_tube_showing=AC.A_tube_showing,
                tube_diameter=AC.tube_diameter,
                fin_diameter=AC.fin_diameter,
                bare_length=AC.bare_length,
                fin_thickness=AC.fin_thickness,
                rho=rho_air_avg,
                Cp=Cp_air,
                mu=mu_air,
                k=k_air,
                k_fin=geom_params['fin_k']
            )
            h_o_act = h_o_bare / AC.A_increase
            eta_f = ht.air_cooler.fin_efficiency_Kern_Kraus(
                Do=geom_params['tube_od'],
                D_fin=AC.fin_diameter,
                t_fin=geom_params['fin_thickness'],
                k_fin=geom_params['fin_k'],
                h=h_o_act
            )
            eta_outside = 1.0 - (AC.A_fin / AC.A) * (1.0 - eta_f)

            if is_cond and props_liq_sat is not None and props_vap_sat is not None:
                x_in = 1.0 if H_in >= H_dew else max(0.0, min(1.0, (H_in - H_bubble) / (H_dew - H_bubble)))
                x_avg = max(0.01, min(0.99, (x_in + x_out_c) / 2.0))
                h_in_val = two_phase_h_inside(
                    m_dot_SI, D_i, A_flow_per_pass,
                    props_liq_sat["viscosity"], props_liq_sat["conductivity"], props_liq_sat["cp"],
                    props_vap_sat["density"], props_vap_sat["viscosity"], x_avg
                )
            else:
                T_gas_avg = (T_in_SI + T_gas_out_c) / 2.0
                props_avg = self.get_mixture_transport_properties(P_avg_SI, T_gas_avg)
                Re_p = G_process * D_i / props_avg['viscosity'] if props_avg['viscosity'] > 0 else 0.0
                Pr_p = props_avg['cp'] * props_avg['viscosity'] / props_avg['conductivity'] if props_avg['conductivity'] > 0 else 0.0
                Nu_p = gnielinski_nusselt(Re_p, Pr_p)
                h_in_val = Nu_p * props_avg['conductivity'] / D_i

            R_wall = (geom_params['tube_od'] * np.log(geom_params['tube_od'] / D_i) / (2.0 * geom_params['tube_k'])) * AC.A_increase
            R_in = (geom_params['tube_od'] * AC.A_increase / (D_i * h_in_val)) if (h_in_val > 0 and D_i > 0) else 1e-4
            R_in_fouling = geom_params['fouling_in'] * (geom_params['tube_od'] * AC.A_increase / D_i)
            R_out_fouling = geom_params['fouling_out']
            R_out = 1.0 / h_o_act if h_o_act > 0 else 1e-4

            U_val = 1.0 / (R_in + R_in_fouling + R_wall + R_out_fouling + R_out)
            Q_transfer_val = U_val * A_actual * (Ft * lmtd)
            return Q_transfer_val, T_gas_out_c, T_air_out_c, x_out_c, is_cond, U_val, h_in_val, h_o_act, eta_f, eta_outside

        def residual_fn(q):
            q_tx, *_ = eval_rating_state(q)
            return q - q_tx

        q_low = min(10.0, 0.001 * Q_max)
        q_high = 0.999 * Q_max
        r_low = residual_fn(q_low)
        r_high = residual_fn(q_high)

        if r_high <= 0:
            # Over-designed / pinch-limited: transfers maximum possible duty
            Q_solved = Q_max
        elif r_low >= 0:
            # Zero transfer
            Q_solved = 0.0
        else:
            try:
                from scipy.optimize import brentq
                Q_solved = brentq(residual_fn, q_low, q_high, xtol=1.0, rtol=1e-4)
            except Exception:
                # Bisection fallback
                a_b, b_b = q_low, q_high
                for _ in range(50):
                    mid = 0.5 * (a_b + b_b)
                    r_mid = residual_fn(mid)
                    if abs(r_mid) < 5.0 or (b_b - a_b) < 1.0:
                        break
                    if r_mid < 0:
                        a_b = mid
                    else:
                        b_b = mid
                Q_solved = 0.5 * (a_b + b_b)

        # Final evaluation at converged state
        _, T_gas_out_SI, T_air_out_SI, x_out, is_condensing, U_outside, h_inside, h_o_actual, eta_fin, eta_o = eval_rating_state(Q_solved)
        Q_actual_W = Q_solved
        H_out = H_in - Q_actual_W / m_dot_SI

        # Air-side ESDU dP
        T_air_avg = (air_in_SI + T_air_out_SI) / 2.0
        rho_air_avg = p_atm_pa / (287.05 * T_air_avg)
        dP_air = ht.air_cooler.dP_ESDU_high_fin(
            m=m_dot_air,
            A_min=AC.A_min,
            A_increase=AC.A_increase,
            flow_area_contraction_ratio=AC.flow_area_contraction_ratio,
            tube_diameter=AC.tube_diameter,
            pitch_parallel=AC.pitch_parallel,
            pitch_normal=AC.pitch_normal,
            tube_rows=AC.tube_rows,
            rho=rho_air_avg,
            mu=mu_air
        )

        # Segmental calculations at converged state
        seg_res = None
        try:
            seg_res = self._compute_segment_areas(
                m_dot_SI=m_dot_SI,
                P_avg_SI=P_avg_SI,
                T_in_SI=T_in_SI,
                T_out_SI=T_gas_out_SI,
                air_in_SI=air_in_SI,
                air_out_SI=T_air_out_SI,
                H_in=H_in,
                H_out=H_out,
                AC=AC,
                geom_params=geom_params,
                D_i=D_i,
                A_flow_per_pass=A_flow_per_pass,
                G_process=G_process,
                h_o_actual=h_o_actual,
                eta_o=eta_o,
                N=12
            )
        except Exception:
            seg_res = None

        roughness = 4.5e-5
        relative_roughness = roughness / D_i
        L_total = geom_params['tube_length'] * geom_params['tube_passes']
        K_minor = 1.5 * (geom_params['tube_passes'] - 1)
        K_header = header_minor_loss_k(geom_params.get('header_type', ''))
        K_nozzle = NOZZLE_MINOR_K
        K_total_minor = K_minor + K_header + K_nozzle

        if seg_res is not None:
            gas_dP_friction_Pa = seg_res["gas_dP_friction_Pa"]
            gas_dP_minor_Pa = seg_res["gas_dP_minor_Pa"]
            gas_dP_total_Pa = seg_res["gas_dP_Pa"]
            A_required_m2 = seg_res["total_area_m2"]
            segments = seg_res["segments"]
            segmental_applied = True
            props_in_ref = self.get_mixture_transport_properties(P_avg_SI, T_in_SI)
            v_process = G_process / props_in_ref['density'] if props_in_ref.get('density', 0) > 0 else 0.0
            Re_process = G_process * D_i / props_in_ref['viscosity'] if props_in_ref.get('viscosity', 0) > 0 else 0.0
        else:
            segments = []
            segmental_applied = False
            A_required_m2 = A_actual
            if is_condensing and sat is not None and props_liq_sat is not None and props_vap_sat is not None:
                x_avg = max(0.01, min(0.99, (1.0 + x_out) / 2.0))
                sigma = self._mixture_surface_tension(sat["T_bubble"] - 0.1)
                rho_tp = two_phase_density(x_avg, props_vap_sat["density"], props_liq_sat["density"], G_process, sigma)
                phi_l_sq = two_phase_dP_multiplier(
                    m_dot_SI, D_i, A_flow_per_pass,
                    props_vap_sat["density"], props_liq_sat["density"], props_vap_sat["viscosity"], props_liq_sat["viscosity"], x_avg
                )
                Re_l = G_process * (1.0 - x_avg) * D_i / props_liq_sat["viscosity"]
                f_l = fluids.friction_factor(Re_l, eD=relative_roughness)
                v_l = G_process * (1.0 - x_avg) / props_liq_sat["density"]
                gas_dP_friction_Pa = phi_l_sq * (f_l * (L_total / D_i) * (props_liq_sat["density"] * v_l**2 / 2.0))
                gas_dP_minor_Pa = K_total_minor * (props_liq_sat["density"] * v_l**2 / 2.0)
                gas_dP_total_Pa = gas_dP_friction_Pa + gas_dP_minor_Pa
                v_process = G_process / rho_tp if rho_tp > 0 else 0.0
                Re_process = Re_l
            else:
                T_gas_avg = (T_in_SI + T_gas_out_SI) / 2.0
                props_avg = self.get_mixture_transport_properties(P_avg_SI, T_gas_avg)
                v_process = G_process / props_avg['density'] if props_avg['density'] > 0 else 0.0
                Re_process = G_process * D_i / props_avg['viscosity'] if props_avg['viscosity'] > 0 else 0.0
                f_friction = fluids.friction_factor(Re_process, eD=relative_roughness)
                gas_dP_friction_Pa = f_friction * (L_total / D_i) * (props_avg['density'] * v_process**2 / 2.0)
                gas_dP_minor_Pa = K_total_minor * (props_avg['density'] * v_process**2 / 2.0)
                gas_dP_total_Pa = gas_dP_friction_Pa + gas_dP_minor_Pa

        effectiveness = max(0.0, min(1.0, Q_actual_W / Q_max)) if Q_max > 0 else 0.0
        if is_condensing:
            NTU = U_outside * A_actual / C_air if C_air > 0 else 0.0
        else:
            T_gas_avg = (T_in_SI + T_gas_out_SI) / 2.0
            props_avg = self.get_mixture_transport_properties(P_avg_SI, T_gas_avg)
            C_gas = m_dot_SI * props_avg['cp']
            C_min = min(C_gas, C_air)
            NTU = U_outside * A_actual / C_min if C_min > 0 else 0.0

        margin_pct = ((A_actual - A_required_m2) / A_required_m2 * 100.0) if A_required_m2 > 0 else 0.0

        if is_condensing and 0.0 < x_out < 1.0:
            phase_desc = f"İki Faz (Yoğuşma, x={x_out:.2f})"
        elif x_out <= 0.0:
            phase_desc = "Sıvı"
        else:
            phase_desc = self._gercek_faz_belirle(self._build_state_from_pt(P_out_SI, T_gas_out_SI))

        return {
            "Q_kW": Q_actual_W / 1000.0,
            "T_gas_out_C": T_gas_out_SI - 273.15,
            "T_air_out_C": T_air_out_SI - 273.15,
            "U_W_m2K": U_outside,
            "effectiveness": effectiveness,
            "NTU": NTU,
            "dP_air_Pa": dP_air,
            "gas_dP_bar": gas_dP_total_Pa / 1e5,
            "gas_dP_friction_bar": gas_dP_friction_Pa / 1e5,
            "gas_dP_minor_bar": gas_dP_minor_Pa / 1e5,
            "gas_velocity_m_s": v_process,
            "gas_Re": Re_process,
            "h_inside_W_m2K": h_inside,
            "h_outside_actual_W_m2K": h_o_actual,
            "fin_efficiency": eta_fin,
            "surface_efficiency": eta_o,
            "gas_out_phase": phase_desc,
            "gas_out_quality": x_out,
            "condensation_applied": is_condensing,
            "segmental_applied": segmental_applied,
            "segments": segments,
            "actual_area_m2": A_actual,
            "required_area_m2": A_required_m2,
            "margin_pct": margin_pct,
            "solver_method": "enthalpy_flash_brent",
        }
