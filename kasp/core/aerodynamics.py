"""
KASP V4.4 Compressor Aerodynamics
Kompresör politropik head, efficiency (verim) ve izentropik deşarj sıcaklıklarını
hesaplayan, ayrıca aerodinamik ve mekanik kayıpları içeren modül.
"""

import math
import logging
import numpy as np
import threading
import time

from kasp.core.thermo_support import isentropic_exponent

_local_storage = threading.local()

# Run-bazli iptal sinyalleri: her hesaplama kosusu kendi iptal jetonunu tasir.
# Boylece bir isin iptali, ayni anda calisan diger isleri etkilemez (P4-13).
# Argumansiz cagrilar eski global davranisi korur (geriye uyumluluk).
_cancel_event = threading.Event()
_run_lock = threading.Lock()
_run_events: dict[str, threading.Event] = {}
_thread_run = threading.local()


def begin_calculation_run(run_id: str | None = None) -> str:
    """Yeni bir hesaplama kosusu baslatir ve run-ID dondurur.

    Cagiran thread'in run-ID'sine baglanir; `is_calculation_cancel_requested`
    bu thread'de artik yalnizca bu kosunun jetonunu kontrol eder.
    """
    import uuid

    rid = run_id or f"run-{uuid.uuid4().hex}"
    event = threading.Event()
    with _run_lock:
        _run_events[rid] = event
    _thread_run.run_id = rid
    _thread_run.event = event
    return rid


def end_calculation_run(run_id: str | None = None) -> None:
    """Hesaplama kosusunu kapatir ve jetonunu kayit defterinden siler."""
    rid = run_id or getattr(_thread_run, "run_id", None)
    if rid is None:
        return
    with _run_lock:
        _run_events.pop(rid, None)
    if getattr(_thread_run, "run_id", None) == rid:
        _thread_run.run_id = None
        _thread_run.event = None


def request_calculation_cancel(run_id: str | None = None) -> None:
    """Iptal ister. run_id verilirse yalnizca o kosu iptal edilir.

    run_id verilmezse (eski cagiricilar) global bayrak + tum aktif kosular
    isaretlenir; davranis onceki surumle aynidir.
    """
    if run_id is not None:
        with _run_lock:
            event = _run_events.get(run_id)
        if event is not None:
            event.set()
        return
    _cancel_event.set()
    with _run_lock:
        events = list(_run_events.values())
    for event in events:
        event.set()


def clear_calculation_cancel(run_id: str | None = None) -> None:
    """Iptal bayragini temizler. run_id verilirse yalnizca o kosu temizlenir."""
    if run_id is not None:
        with _run_lock:
            event = _run_events.get(run_id)
        if event is not None:
            event.clear()
        return
    _cancel_event.clear()
    event = getattr(_thread_run, "event", None)
    if event is not None:
        event.clear()


def is_calculation_cancel_requested() -> bool:
    """Cagiran thread'in kosusu (veya global bayrak) iptal istendi mi?"""
    event = getattr(_thread_run, "event", None)
    if event is not None and event.is_set():
        return True
    return _cancel_event.is_set()

def reset_fallback_comparisons():
    _local_storage.comparisons = []
    _local_storage.current_stage = "Performans"

def add_fallback_comparison(comparison):
    if not hasattr(_local_storage, "comparisons"):
        _local_storage.comparisons = []
    _local_storage.comparisons.append(comparison)

def get_fallback_comparisons():
    return getattr(_local_storage, "comparisons", [])

def set_current_stage(stage):
    _local_storage.current_stage = stage

def get_current_stage():
    return getattr(_local_storage, "current_stage", "Performans")

# V4.4 Data Models
from kasp.core.models import ThermodynamicState, EnginePerformanceResult
from kasp.core.settings import EngineSettings

logger = logging.getLogger(__name__)

class CompressorAerodynamics:
    """Kompresör sıkıştırma işlemi, verimler ve head hesaplayıcı sınıf"""

    @staticmethod
    def calculate_isentropic_outlet_temp(state_in: ThermodynamicState, p_out: float,
                                         thermo_solver, gas_obj, eos: str) -> float:
        """
        Belirtilen çıkış basıncı (p_out) için Teorik İzentropik Sıcaklığı (T_out_isen) hesaplar.
        """
        try:
            if eos == 'coolprop':
                import CoolProp.CoolProp as CP
                return CP.PropsSI('T', 'P', p_out, 'Smass', state_in.S, gas_obj)
        except Exception as e:
            logger.debug(f"Direct CoolProp flash failed ({e}). Proceeding to fallback.")

        try:
            if eos == 'coolprop':
                import CoolProp.CoolProp as CP
                from CoolProp import AbstractState
                AS = AbstractState("HEOS", gas_obj)
                AS.update(CP.PSmass_INPUTS, p_out, state_in.S)
                return AS.T()
        except Exception as e2:
            logger.debug(f"AbstractState isentropic flash failed ({e2}). Proceeding to Brent solver.")

        if thermo_solver is not None and gas_obj is not None:
            try:
                t_brent, _iters, residual = CompressorAerodynamics.calculate_isentropic_temp_brent(
                    state_in, p_out, thermo_solver, gas_obj, eos
                )
                if math.isfinite(t_brent) and residual < 10.0 and t_brent > 0:
                    return t_brent
            except Exception as e3:
                logger.debug(f"Brent isentropic solver failed ({e3}). Using k-based fallback.")

        k = isentropic_exponent(state_in)
        if k <= 1.0:
            k = 1.3

        p_in = max(1.0, float(state_in.P)) if (state_in and getattr(state_in, 'P', None) is not None) else 1.0
        t_in = max(1.0, float(state_in.T)) if (state_in and getattr(state_in, 'T', None) is not None) else 300.0
        p_out_safe = max(1.0, float(p_out))
        pr = max(1.0001, p_out_safe / p_in)

        n_isen = (k - 1) / k
        t_out_isen = t_in * math.pow(pr, n_isen)

        return t_out_isen

    @staticmethod
    def _specific_volume_m3_kg(state: ThermodynamicState, r_specific: float) -> float:
        """Return specific volume v [m³/kg] from state.density with Z·R·T/P fallback."""
        rho = getattr(state, "density", None)
        if rho is not None:
            try:
                rho_f = float(rho)
                if math.isfinite(rho_f) and rho_f > 0.0:
                    return 1.0 / rho_f
            except (TypeError, ValueError):
                pass
        p_val = max(1.0, float(getattr(state, "P", 101325.0) or 101325.0))
        t_val = max(1.0, float(getattr(state, "T", 300.0) or 300.0))
        z_val = float(getattr(state, "Z", 1.0) or 1.0)
        if not math.isfinite(z_val) or z_val <= 0.0:
            z_val = 1.0
        r_safe = float(r_specific) if (r_specific and math.isfinite(r_specific) and r_specific > 0) else 287.0
        return (z_val * r_safe * t_val) / p_val

    @staticmethod
    def _uncorrected_polytropic_work_j_kg(p1: float, v1: float, p2: float, v2: float) -> float:
        """Uncorrected polytropic head W = (n_v / (n_v - 1)) * (P2*v2 - P1*v1) [J/kg].

        Uses the C^infinity-smooth log-ratio form P1*v1*ln(P2/P1)*((e^u - 1)/u)
        where u = ln((P2*v2)/(P1*v1)), avoiding division-by-zero near P2*v2 == P1*v1.
        """
        if p1 <= 0.0 or p2 <= 0.0 or v1 <= 0.0 or v2 <= 0.0:
            return 0.0
        ln_pr = math.log(p2 / p1)
        if abs(ln_pr) < 1e-12:
            return 0.0
        pv1 = p1 * v1
        pv2 = p2 * v2
        ratio = pv2 / pv1
        if not math.isfinite(ratio) or ratio <= 0.0:
            return pv1 * ln_pr
        u = math.log(ratio)
        if abs(u) < 1e-6:
            phi = 1.0 + 0.5 * u + (u * u) / 6.0
        else:
            phi = (ratio - 1.0) / u
        return pv1 * ln_pr * phi

    @staticmethod
    def real_gas_temperature_exponents(state: ThermodynamicState, poly_eff: float = 1.0) -> tuple[float, float, float]:
        """Compute exact real-gas Schultz temperature exponents via Bridgman's relations.

        Uses (∂v/∂T)_P = [1 / (ρ · a)] · sqrt(Cp · (Cp - Cv) / (T · Cv)), requiring zero
        additional EOS evaluations.

        Returns:
            (m_poly, m_isen, k_temp):
                - m_poly: (∂ ln T / ∂ ln P)_poly = (P·v / (Cp·T)) · (1/η_p + X)
                - m_isen: (∂ ln T / ∂ ln P)_s    = (P·v / (Cp·T)) · (1 + X)
                - k_temp: Schultz isentropic temperature exponent κ_T = 1 / (1 - m_isen)
        """
        eff = max(0.10, min(0.999, float(poly_eff) if (poly_eff and math.isfinite(poly_eff)) else 0.75))
        try:
            rho = float(getattr(state, "density", 0.0) or 0.0)
            a_snd = float(getattr(state, "speed_of_sound", 0.0) or 0.0)
            cp = float(getattr(state, "Cp", 0.0) or 0.0)
            cv = float(getattr(state, "Cv", 0.0) or 0.0)
            t_k = float(getattr(state, "T", 0.0) or 0.0)
            p_pa = float(getattr(state, "P", 0.0) or 0.0)
            if (
                rho > 0.0
                and a_snd > 0.0
                and cp > cv > 0.0
                and t_k > 0.0
                and p_pa > 0.0
                and all(math.isfinite(x) for x in (rho, a_snd, cp, cv, t_k, p_pa))
            ):
                v = 1.0 / rho
                dv_dt = (1.0 / (rho * a_snd)) * math.sqrt(cp * (cp - cv) / (t_k * cv))
                x_schultz = max(-0.85, min(5.0, (t_k / v) * dv_dt - 1.0))
                pref = (p_pa * v) / (cp * t_k)
                m_isen = max(0.01, min(0.65, pref * (1.0 + x_schultz)))
                m_poly = max(0.01, min(0.85, pref * ((1.0 / eff) + x_schultz)))
                k_temp = 1.0 / max(0.15, 1.0 - m_isen)
                return m_poly, m_isen, k_temp
        except Exception:
            pass

        k_fb = isentropic_exponent(state)
        if not math.isfinite(k_fb) or k_fb <= 1.001:
            k_fb = 1.3
        k_fb = min(1.85, k_fb)
        m_isen = (k_fb - 1.0) / k_fb
        m_poly = m_isen / eff
        return m_poly, m_isen, k_fb

    @staticmethod
    def calculate_schultz_factor(state_in: ThermodynamicState, state_out: ThermodynamicState,
                                 p_out: float, thermo_solver, gas_obj, eos: str, R_specific: float) -> float:
        """
        Calculates the Schultz polytropic head correction factor (f_s) per ASME PTC 10 / Schultz (1962) Eq. 26:
            f_s = (h_2s - h_1) / [(n_s / (n_s - 1)) * (P_2 * v_2s - P_1 * v_1)]
        """
        try:
            if not state_in or not state_out or thermo_solver is None:
                return 1.0
            p_in = float(getattr(state_in, 'P', 0.0) or 0.0)
            p_out_val = float(p_out) if p_out is not None else 0.0
            t_in = float(getattr(state_in, 'T', 0.0) or 0.0)
            t_out = float(getattr(state_out, 'T', 0.0) or 0.0)
            if p_in <= 0.0 or p_out_val <= 0.0 or t_in <= 0.0 or t_out <= 0.0:
                return 1.0

            pressure_ratio = p_out_val / p_in
            if abs(pressure_ratio - 1.0) <= 1e-4:
                return 1.0

            t_out_isen = CompressorAerodynamics.calculate_isentropic_temp_fallback(
                state_in, p_out_val, thermo_solver, gas_obj, eos
            )
            state_isen = thermo_solver.get_properties(p_out_val, t_out_isen, gas_obj, eos)
            dh_isen = float(state_isen.H) - float(state_in.H)
            if not math.isfinite(dh_isen) or dh_isen <= 0.0:
                return 1.0

            v1 = CompressorAerodynamics._specific_volume_m3_kg(state_in, R_specific)
            v2s = CompressorAerodynamics._specific_volume_m3_kg(state_isen, R_specific)
            w_isen_uncorrected = CompressorAerodynamics._uncorrected_polytropic_work_j_kg(
                p_in, v1, p_out_val, v2s
            )
            if not math.isfinite(w_isen_uncorrected) or w_isen_uncorrected <= 0.0:
                return 1.0

            f_s = dh_isen / w_isen_uncorrected
            if not math.isfinite(f_s):
                return 1.0

            # Clamp to physical range (typically between 0.85 and 1.15)
            return max(0.85, min(1.15, f_s))
        except Exception as e:
            logger.warning(f"Schultz correction factor calculation failed: {e}. Using 1.0.")
            return 1.0

    @staticmethod
    def calculate_polytropic_efficiency_ptc10_2022(
        state_in: ThermodynamicState,
        state_out: ThermodynamicState,
        R_specific: float,
        thermo_solver=None,
        gas_obj=None,
        eos: str = None,
        n_steps: int = 16,
    ) -> float:
        """
        ASME PTC 10-2022 (Sandberg-Colby çok adımlı yol integrasyonu) ile politropik verim hesabı.
        Herhangi bir çözücü eksikliğinde veya hatada PTC 10-1997 Schultz yöntemine döner.
        """
        if thermo_solver is None or gas_obj is None or eos is None:
            return CompressorAerodynamics.calculate_polytropic_efficiency(
                state_in, state_out, R_specific, standard="ptc10_1997"
            )

        p1 = float(state_in.P)
        p2 = float(state_out.P)
        t1 = float(state_in.T)
        t2 = float(state_out.T)
        h1 = float(state_in.H)
        h2 = float(state_out.H)
        dh_total = h2 - h1

        if p1 <= 0 or p2 <= 0 or t1 <= 0 or t2 <= 0 or abs(p2 - p1) < 1e-5 or not math.isfinite(dh_total) or dh_total <= 0:
            return 0.0

        steps = max(4, min(64, int(n_steps or 16)))
        try:
            # Başlangıç tahmini: PTC 10-1997 Schultz politropik verimi
            eta_p = CompressorAerodynamics.calculate_polytropic_efficiency(
                state_in, state_out, R_specific, thermo_solver, gas_obj, eos, standard="ptc10_1997"
            )
            if not math.isfinite(eta_p) or eta_p <= 0.05:
                eta_p = 0.75

            ln_ratio = math.log(p2 / p1)
            for _ in range(12):
                p_prev = p1
                t_prev = t1
                st_prev = state_in
                v_prev = CompressorAerodynamics._specific_volume_m3_kg(st_prev, R_specific)
                h_path_sum = 0.0

                for i in range(1, steps + 1):
                    p_curr = p1 * math.exp(ln_ratio * (i / steps))
                    dp = p_curr - p_prev
                    cp_prev = float(getattr(st_prev, "Cp", 0.0) or 0.0)
                    if not math.isfinite(cp_prev) or cp_prev <= 100.0:
                        cp_prev = 2200.0
                    # Gerçek gaz politropik yol adımı: dh = v*dP / eta_p
                    # Sabit basınç sıcaklık tahmini (birinci derece)
                    t_curr = t_prev + ((v_prev * dp) / max(0.10, eta_p)) / cp_prev
                    t_curr = max(100.0, min(1000.0, t_curr))
                    st_curr = thermo_solver.get_properties(p_curr, t_curr, gas_obj, eos)
                    v_curr = CompressorAerodynamics._specific_volume_m3_kg(st_curr, R_specific)

                    # Trapezoidal v*dP ve düzeltilmiş T_curr güncellemesi (tek iç adım)
                    v_mid = 0.5 * (v_prev + v_curr)
                    dh_step = (v_mid * dp) / max(0.10, eta_p)
                    h_target_curr = float(st_prev.H) + dh_step
                    cp_mid = 0.5 * (cp_prev + float(getattr(st_curr, "Cp", cp_prev) or cp_prev))
                    if math.isfinite(cp_mid) and cp_mid > 100.0:
                        t_curr_corr = max(100.0, min(1000.0, t_curr + (h_target_curr - float(st_curr.H)) / cp_mid))
                        st_curr = thermo_solver.get_properties(p_curr, t_curr_corr, gas_obj, eos)
                        v_curr = CompressorAerodynamics._specific_volume_m3_kg(st_curr, R_specific)
                        t_curr = t_curr_corr

                    h_path_sum += 0.5 * (v_prev + v_curr) * dp
                    p_prev, t_prev, st_prev, v_prev = p_curr, t_curr, st_curr, v_curr

                if not math.isfinite(h_path_sum) or h_path_sum <= 0.0:
                    break
                eta_new = max(0.05, min(1.0, h_path_sum / dh_total))
                if abs(eta_new - eta_p) < 1e-5:
                    eta_p = eta_new
                    break
                eta_p = eta_p + 0.7 * (eta_new - eta_p)

            return max(0.0, min(1.0, eta_p))
        except Exception as exc:
            logger.warning("PTC 10-2022 polytropic efficiency failed: %s. Falling back to PTC 10-1997.", exc)
            return CompressorAerodynamics.calculate_polytropic_efficiency(
                state_in, state_out, R_specific, thermo_solver, gas_obj, eos, standard="ptc10_1997"
            )

    @staticmethod
    def calculate_polytropic_efficiency(state_in: ThermodynamicState,
                                        state_out: ThermodynamicState,
                                        R_specific: float,
                                        thermo_solver=None,
                                        gas_obj=None,
                                        eos: str = None,
                                        standard: str = "ptc10_1997") -> float:
        """
        Giriş ve Çıkış koşulları (Test/Gerçek) bilindiğinde Politropik Verimi hesaplar.
        standard='ptc10_1997': ASME PTC 10 / Schultz (1962) Eq. 26-27 hacimsel politropik yük formülasyonu.
        standard='ptc10_2022': ASME PTC 10-2022 / Sandberg-Colby çok adımlı yol integrasyonu.
        """
        if str(standard or "").strip().lower() == "ptc10_2022":
            return CompressorAerodynamics.calculate_polytropic_efficiency_ptc10_2022(
                state_in, state_out, R_specific, thermo_solver, gas_obj, eos
            )

        if state_in.P <= 0 or state_out.P <= 0 or state_in.T <= 0 or state_out.T <= 0:
            return 0.0

        if abs(state_out.P - state_in.P) < 1e-5:
            return 0.0  # İş yok

        delta_H = state_out.H - state_in.H
        if not math.isfinite(delta_H) or delta_H <= 0:
            return 0.0  # Kompresör işi pozitiftir

        v1 = CompressorAerodynamics._specific_volume_m3_kg(state_in, R_specific)
        v2 = CompressorAerodynamics._specific_volume_m3_kg(state_out, R_specific)
        poly_head_uncorrected = CompressorAerodynamics._uncorrected_polytropic_work_j_kg(
            float(state_in.P), v1, float(state_out.P), v2
        )
        if not math.isfinite(poly_head_uncorrected) or poly_head_uncorrected <= 0.0:
            return 0.0

        f_s = 1.0
        if thermo_solver is not None and gas_obj is not None and eos is not None:
            f_s = CompressorAerodynamics.calculate_schultz_factor(
                state_in, state_out, state_out.P, thermo_solver, gas_obj, eos, R_specific
            )

        poly_head = f_s * poly_head_uncorrected
        poly_efficiency = poly_head / delta_H
        return max(0.0, min(1.0, poly_efficiency))

    @staticmethod
    def _calculate_z_average_logarithmic(z_in: float, z_out: float) -> float:
        """ASME PTC 10 Logaritmik Sıkıştırılabilirlik Ortalaması"""
        try:
            zi = float(z_in) if z_in is not None else 1.0
            zo = float(z_out) if z_out is not None else 1.0
        except (TypeError, ValueError):
            return 1.0

        if not math.isfinite(zi) or zi <= 0.0 or not math.isfinite(zo) or zo <= 0.0:
            return 1.0

        if abs(zo - zi) < 1e-6:
            return (zi + zo) / 2.0
        try:
            return (zo - zi) / math.log(zo / zi)
        except (ValueError, ZeroDivisionError):
            return (zi + zo) / 2.0

    @staticmethod
    def calculate_mechanical_loss(inlet_vol_flow_m3s: float, reference_power_kw: float = None) -> float:
        """
        Mekanik (Rulman/Conta) kayıp tahmini.
        Ampirik model (ExxonMobil merkezkaç kompresör formülasyonu): 0.65 * (ACMH)^0.45

        Args:
            inlet_vol_flow_m3s: Giriş hacimsel debisi (m³/s)
            reference_power_kw: Tavan için referans güç. Çağrılarda GAZ gücü verilir;
                tavan bu değerin %10'udur (KASP iç tasarım emniyet sınırı: EngineSettings.PTC10_MECHANICAL_LOSS_LIMIT).
                Not: ASME PTC 10 standardı genel bir ampirik kayıp formülü tanımlamaz;
                bu tavan sınırı endüstriyel uygulama ve KASP iç emniyeti amacıyla konulmuştur.

        Limitation: Kayıp, referans gücün %10'unu geçemez; küçük makinelerde taban 10 kW.
        """
        try:
            vol_flow = float(inlet_vol_flow_m3s) if inlet_vol_flow_m3s is not None else 0.0
        except (TypeError, ValueError):
            vol_flow = 0.0

        acmh_unit = max(1.0, vol_flow * 3600.0)  # m3/h'a çevir

        loss_kw = 0.65 * math.pow(acmh_unit, 0.45)
        loss_kw = max(10.0, loss_kw)  # Min kayıp limiti

        limit_pct = EngineSettings.PTC10_MECHANICAL_LOSS_LIMIT / 100.0  # 0.10

        try:
            ref_pwr = float(reference_power_kw) if reference_power_kw is not None else None
        except (TypeError, ValueError):
            ref_pwr = None

        if ref_pwr is not None and math.isfinite(ref_pwr) and ref_pwr > 0.0:
            max_allowed_loss = ref_pwr * limit_pct
            if loss_kw > max_allowed_loss:
                logger.debug(f"Mekanik kayıp sınırlandırıldı: {loss_kw:.1f}x -> {max_allowed_loss:.1f}")
                loss_kw = max_allowed_loss

        return loss_kw

    @staticmethod
    def calculate_thermal_efficiency(heat_rate_kj_kwh: float) -> float:
        """Isıl değerin güce dönüşümü (Temel Termodinami 2.Yasa Verimi)"""
        # 1 kWh = 3600 kJ
        # Verim = 3600 / HeatRate
        try:
            hr = float(heat_rate_kj_kwh) if heat_rate_kj_kwh is not None else 0.0
        except (TypeError, ValueError):
            hr = 0.0

        if not math.isfinite(hr) or hr <= 0.0:
            return 0.0
        therm_eff = 3600.0 / hr
        return max(0.0, min(1.0, therm_eff))

    @staticmethod
    def calculate_dimensionless_coeffs(results, inlet_props, mass_flow_kgs):
        if not results or not isinstance(results, dict) or not inlet_props or not isinstance(inlet_props, dict):
            return None
        try:
            head_total_j_kg = float(results.get("head_kj_kg", 0) or 0) * 1000.0
            if not math.isfinite(head_total_j_kg) or head_total_j_kg <= 0:
                return None

            num_stages = max(
                1,
                int(
                    results.get("num_stages")
                    or len(results.get("stages") or results.get("staged_results") or [])
                    or 1
                ),
            )
            head_stage_j_kg = head_total_j_kg / num_stages

            rho = float(inlet_props.get("rho", 1.2) or 1.2)
            a_sound = float(inlet_props.get("a", 340.0) or 340.0)
            mu = float(inlet_props.get("mu", 1.8e-5) or 1.8e-5)
            if not math.isfinite(rho) or rho <= 0:
                rho = 1.2
            if not math.isfinite(a_sound) or a_sound <= 0:
                a_sound = 340.0
            if not math.isfinite(mu) or mu <= 0:
                mu = 1.8e-5

            try:
                m_flow = float(mass_flow_kgs) if mass_flow_kgs is not None else 0.0
            except (TypeError, ValueError):
                m_flow = 0.0
            m_flow = max(0.0, m_flow)

            Q_m3s = m_flow / rho if rho > 0 else 0.0

            # Santrifüj çark ucu çevresel hızı (kademe başına kafa ve hedef ψ≈0.50 ile)
            psi_target = 0.50
            U_est = max(10.0, (head_stage_j_kg / psi_target) ** 0.5)

            # Dinamik çap tahmini: tipik φ (0.03-0.06) ve U (<=450 m/s) kısıtlarıyla
            if Q_m3s > 0 and U_est > 0:
                phi_target = 0.04  # orta aralık
                D_est = (Q_m3s / (U_est * phi_target)) ** 0.5
                # U kısıtı: tip speed <= 450 m/s (API 617 standart santrifüj çark sınırı)
                if U_est > 450.0:
                    U_est = 450.0
                    D_est = (Q_m3s / (U_est * phi_target)) ** 0.5
                # Çap sınırları: 0.15m - 1.8m (gerçekçi kompresör aralığı)
                D_ref = max(0.15, min(1.8, D_est))
            else:
                D_ref = 0.5  # fallback

            RPM_est = (U_est * 60.0) / (math.pi * D_ref)

            psi = head_stage_j_kg / (U_est ** 2) if U_est > 0 else 0.0
            phi = Q_m3s / (U_est * (D_ref ** 2)) if U_est > 0 and D_ref > 0 else 0.0
            Re = (rho * U_est * D_ref) / mu if mu > 0 else 0.0
            Ma = U_est / a_sound if a_sound > 0 else 0.0

            # Balje / Cordier boyutsuz parametreleri:
            # Ns (Özgül Hız): ω·√Q / H^(3/4)
            # Ds (Özgül Çap): D·H^(1/4) / √Q
            Ns = None
            Ds = None
            if head_stage_j_kg > 0 and Q_m3s > 0 and D_ref > 0:
                omega = (2.0 * U_est) / D_ref  # rad/s
                Ns = round((omega * math.sqrt(Q_m3s)) / (head_stage_j_kg ** 0.75), 3)
                Ds = round((D_ref * (head_stage_j_kg ** 0.25)) / math.sqrt(Q_m3s), 3)

            # Tek çark için API 617 tipik maksimum politropik yük (~45 kJ/kg @ U≈300 m/s, ψ≈0.50)
            max_head_per_impeller_j_kg = psi_target * (300.0 ** 2)
            estimated_impellers = max(num_stages, int(math.ceil(head_total_j_kg / max_head_per_impeller_j_kg)))
            head_per_impeller_j_kg = head_total_j_kg / estimated_impellers
            U_impeller_m_s = min(450.0, max(10.0, math.sqrt(head_per_impeller_j_kg / psi_target)))

            return {
                "psi": round(psi, 4),
                "phi": round(phi, 4),
                "Re": f"{Re:.2e}",
                "Ma": round(Ma, 3),
                "U_est_m_s": round(U_est, 1),
                "RPM_est": str(int(round(RPM_est))),
                "D_ref_m": round(D_ref, 3),
                "Ns": Ns if Ns is not None else "-",
                "Ds": Ds if Ds is not None else "-",
                "head_stage_kj_kg": round(head_stage_j_kg / 1000.0, 2),
                "num_stages": num_stages,
                "estimated_impellers": estimated_impellers,
                "head_per_impeller_kj_kg": round(head_per_impeller_j_kg / 1000.0, 2),
                "U_impeller_m_s": round(U_impeller_m_s, 1),
            }
        except Exception:
            return None

    # ─────────────────────────────────────────────────────────────────────────
    # API 617 APPENDIX C — Sayısal İntegrasyon & İsentropik Fallback
    # ─────────────────────────────────────────────────────────────────────────

    @staticmethod
    def calculate_polytropic_exponent_integral(
        p_in: float, t_in: float, p_out: float,
        poly_eff: float, thermo_solver, gas_obj, eos: str,
        steps: int = 20
    ):
        """
        API 617 Appendix C: Politropik üs sayısal integrasyon ile hesabı.

        PR > EngineSettings.PR_INTEGRATION_THRESHOLD (4.0) olduğunda daha
        doğru sonuç verir; k ve Z değerlerini yol boyunca hesaplar.

        Args:
            p_in, t_in, p_out : Giriş ve çıkış koşulları (Pa, K)
            poly_eff          : Politropik verim (0–1)
            thermo_solver     : ThermodynamicSolver örneği
            gas_obj           : CoolProp string veya Thermo dict
            eos               : 'coolprop', 'pr', 'srk'
            steps             : İntegrasyon adım sayısı (10–50, varsayılan 20)

        Returns:
            tuple: (n_minus_1_over_n, k_integral, analysis_data)
                - n_minus_1_over_n : Entegre politropik üs katsayısı
                - k_integral       : Basınç ağırlıklı ortalama özgül ısı oranı
                - analysis_data    : Tanı verisi (dict)
        """
        steps = max(10, min(50, steps))
        try:
            poly_eff_val = float(poly_eff)
            if not math.isfinite(poly_eff_val):
                poly_eff_val = 0.75
        except (TypeError, ValueError):
            poly_eff_val = 0.75
        if 1.0 < poly_eff_val <= 100.0:
            poly_eff_val = poly_eff_val / 100.0
        poly_eff = max(0.10, min(0.999, poly_eff_val))

        try:
            p_in_val = float(p_in)
            p_out_val = float(p_out)
            t_in_val = float(t_in)
        except (TypeError, ValueError):
            p_in_val, p_out_val, t_in_val = 0.0, 0.0, 0.0

        if (
            p_in_val <= 0.0
            or p_out_val <= 0.0
            or t_in_val <= 0.0
            or not math.isfinite(p_in_val)
            or not math.isfinite(p_out_val)
            or not math.isfinite(t_in_val)
        ):
            k_def = 1.3
            n_def = (k_def - 1.0) / (k_def * poly_eff)
            return n_def, k_def, {
                'pressures': [p_in_val, p_out_val],
                'k_values': [k_def],
                'temperatures': [t_in_val],
                'z_factors': [1.0],
                'k_min': k_def,
                'k_max': k_def,
                'k_range_percent': 0.0,
                'steps_used': 0,
            }

        if abs(p_out_val - p_in_val) < 1e-5:
            try:
                state_single = thermo_solver.get_properties(p_in_val, t_in_val, gas_obj, eos)
                n_single, _, k_single = CompressorAerodynamics.real_gas_temperature_exponents(
                    state_single, poly_eff
                )
                z_single = float(state_single.Z) if getattr(state_single, 'Z', 0) > 0 else 1.0
            except Exception:
                k_single = 1.3
                n_single = (k_single - 1.0) / (k_single * poly_eff)
                z_single = 1.0
            return n_single, k_single, {
                'pressures': [p_in_val, p_out_val],
                'k_values': [k_single],
                'temperatures': [t_in_val],
                'z_factors': [z_single],
                'k_min': k_single,
                'k_max': k_single,
                'k_range_percent': 0.0,
                'steps_used': 0,
            }

        # Geometrik basınç adımları (üstel sıkıştırma için daha uygun)
        pressures = np.geomspace(p_in_val, p_out_val, steps + 1)

        k_values = []
        m_poly_values = []
        temperatures = []
        z_factors = []
        t_current = t_in_val

        for i in range(steps):
            p_start = pressures[i]
            p_end   = pressures[i + 1]
            p_mid   = np.sqrt(p_start * p_end)  # Geometrik orta nokta

            try:
                state_mid = thermo_solver.get_properties(p_mid, t_current, gas_obj, eos)
                n_step, _, k_mid = CompressorAerodynamics.real_gas_temperature_exponents(
                    state_mid, poly_eff
                )
                z_mid = state_mid.Z
            except Exception:
                k_mid = k_values[-1] if k_values else 1.4
                n_step = m_poly_values[-1] if m_poly_values else ((k_mid - 1.0) / (k_mid * poly_eff))
                z_mid = 1.0
                logger.warning(f"İntegral adım {i}: özellik hesabı başarısız, fallback k={k_mid:.4f}")

            k_values.append(k_mid)
            m_poly_values.append(n_step)
            z_factors.append(z_mid)
            temperatures.append(t_current)

            # Sonraki adım için sıcaklığı güncelle
            t_current = t_current * (p_end / p_start) ** n_step

        # Log-basınç adımlarında ortalama politropik sıcaklık üssü
        n_minus_1_over_n = float(np.mean(m_poly_values)) if m_poly_values else ((1.3 - 1.0) / (1.3 * poly_eff))
        pressure_diffs = np.abs(np.diff(pressures))
        diff_sum = float(np.sum(pressure_diffs))
        if diff_sum > 0:
            weights = pressure_diffs / diff_sum
            k_integral = float(np.average(k_values, weights=weights))
        else:
            k_integral = float(np.mean(k_values)) if k_values else 1.3

        k_mean = float(np.mean(k_values)) if k_values else 1.3
        k_range_pct = ((max(k_values) - min(k_values)) / k_mean) * 100.0 if k_mean > 0 else 0.0

        analysis_data = {
            'pressures':      pressures.tolist(),
            'k_values':       k_values,
            'temperatures':   temperatures,
            'z_factors':      z_factors,
            'k_min':          min(k_values),
            'k_max':          max(k_values),
            'k_range_percent': k_range_pct,
            'steps_used':     steps,
        }

        logger.debug(
            f"API 617 İntegral: k_integral={k_integral:.4f}, "
            f"k_range={analysis_data['k_range_percent']:.2f}%, steps={steps}"
        )
        return n_minus_1_over_n, k_integral, analysis_data

    @staticmethod
    def calculate_isentropic_temp_fd_nr(
        state_in: ThermodynamicState, p_out: float,
        thermo_solver, gas_obj, eos: str
    ) -> tuple:
        """Finite Difference Newton-Raphson Solver"""
        S1    = state_in.S
        k_avg = isentropic_exponent(state_in)
        p_in  = max(1.0, float(state_in.P)) if (state_in and getattr(state_in, 'P', None) is not None) else 1.0
        t_in  = max(1.0, float(state_in.T)) if (state_in and getattr(state_in, 'T', None) is not None) else 300.0
        p_out_safe = max(1.0, float(p_out))
        pr = max(1.0001, p_out_safe / p_in)

        # İlk tahmin: politropik ilişki
        n_isen    = (k_avg - 1) / k_avg if k_avg > 1.0 else 0.2308
        t2_guess  = t_in * (pr ** n_isen)

        max_iter          = 25
        tolerance_entropy = 0.01   # J/kg/K
        tolerance_temp    = 1e-3   # K
        t2_prev           = t2_guess
        
        iter_count = 0
        residual = 999.0

        for i in range(max_iter):
            iter_count += 1
            try:
                state2 = thermo_solver.get_properties(p_out, t2_guess, gas_obj, eos)
                S2     = state2.S
            except Exception:
                break

            dS = S2 - S1
            residual = abs(dS)

            if residual < tolerance_entropy:
                break
            if i > 0 and residual < 0.05 and abs(t2_guess - t2_prev) < tolerance_temp:
                break

            t2_prev = t2_guess

            # Sayısal türev (dS/dT) - merkezi fark
            dT = 0.25
            try:
                state2p = thermo_solver.get_properties(p_out, t2_guess + dT, gas_obj, eos)
                state2m = thermo_solver.get_properties(p_out, max(80.0, t2_guess - dT), gas_obj, eos)
                dS_dT   = (state2p.S - state2m.S) / max(1e-6, (t2_guess + dT) - max(80.0, t2_guess - dT))
            except Exception:
                dS_dT = state2.Cp / max(t2_guess, 1.0) if state2.Cp > 0 else 1.0  # Güvenli fallback

            if abs(dS_dT) < 1e-10:
                break

            # Newton adımı ve fiziksel sınırlar
            t2_guess = t2_guess - dS / dS_dT
            t2_guess = max(100.0, min(2000.0, t2_guess))

        return t2_guess, iter_count, residual

    @staticmethod
    def calculate_isentropic_temp_aj_nr(
        state_in: ThermodynamicState, p_out: float,
        thermo_solver, gas_obj, eos: str
    ) -> tuple:
        """Analytical Jacobian Newton-Raphson Solver using (dS/dT)_P = Cp/T"""
        S1    = state_in.S
        k_avg = isentropic_exponent(state_in)
        p_in  = max(1.0, float(state_in.P)) if (state_in and getattr(state_in, 'P', None) is not None) else 1.0
        t_in  = max(1.0, float(state_in.T)) if (state_in and getattr(state_in, 'T', None) is not None) else 300.0
        p_out_safe = max(1.0, float(p_out))
        pr = max(1.0001, p_out_safe / p_in)

        # İlk tahmin: politropik ilişki
        n_isen    = (k_avg - 1) / k_avg if k_avg > 1.0 else 0.2308
        t2_guess  = t_in * (pr ** n_isen)

        max_iter          = 25
        tolerance_entropy = 0.01   # J/kg/K
        tolerance_temp    = 1e-3   # K
        t2_prev           = t2_guess
        
        iter_count = 0
        residual = 999.0

        for i in range(max_iter):
            iter_count += 1
            try:
                state2 = thermo_solver.get_properties(p_out, t2_guess, gas_obj, eos)
                S2     = state2.S
            except Exception:
                break

            dS = S2 - S1
            residual = abs(dS)

            if residual < tolerance_entropy:
                break
            if i > 0 and residual < 0.05 and abs(t2_guess - t2_prev) < tolerance_temp:
                break

            t2_prev = t2_guess

            # Analitik türev: dS_dT = Cp / T (burada Cp J/kg-K cinsindedir)
            dS_dT = state2.Cp / t2_guess if state2.Cp > 0 else 2.0
            if abs(dS_dT) < 1e-10:
                dS_dT = 2.0

            # Newton adımı (stabilite için 0.9 damping faktörü eklendi)
            t2_guess = t2_guess - 0.9 * (dS / dS_dT)
            t2_guess = max(100.0, min(2000.0, t2_guess))

        return t2_guess, iter_count, residual

    @staticmethod
    def calculate_isentropic_temp_brent(
        state_in: ThermodynamicState, p_out: float,
        thermo_solver, gas_obj, eos: str
    ) -> tuple:
        """Brent's Hybrid Root-Finding Solver (using scipy.optimize.brentq with robust physical bracket expansion)"""
        from scipy.optimize import brentq

        S1 = state_in.S
        t_in = state_in.T

        def f(t):
            try:
                state = thermo_solver.get_properties(p_out, t, gas_obj, eos)
                return state.S - S1
            except Exception:
                if t < t_in:
                    return -1e6
                else:
                    return 1e6

        # Başlangıç tahmini (T2 >= T1 için kompresörde a = t_in)
        k_est = isentropic_exponent(state_in)
        n_isen = (k_est - 1.0) / k_est
        pr = max(1.0001, p_out / max(1.0, state_in.P))
        t_est = t_in * (pr ** n_isen)
        a = t_in
        b = min(2500.0, max(t_in + 25.0, t_est * 1.25))
        fa = f(a)
        fb = f(b)

        # Sağlam fiziksel braket genişletme (İşaret değişimi sağlanana kadar)
        for _ in range(8):
            if fa * fb < 0 and abs(fa) < 1e5 and abs(fb) < 1e5:
                break
            if fa >= 0:
                a = max(80.0, a * 0.8)
                fa = f(a)
            if fb <= 0:
                b = min(3500.0, b + max(25.0, (b - t_in) * 0.6))
                fb = f(b)

        # Braket başarıyla bulunduysa C-seviyesi scipy brentq çalıştır
        if fa * fb < 0:
            try:
                root, res = brentq(f, a, b, xtol=1e-4, rtol=1e-4, maxiter=30, full_output=True)
                residual = abs(f(root))
                iter_count = max(1, getattr(res, "iterations", 5))
                return root, iter_count, residual
            except Exception as e:
                logger.warning(f"brentq çözücü hatası: {e}")

        # Braket bulunamadıysa veya brentq başarısız olduysa, AJ-NR kurtarması dene
        try:
            t_aj, iter_aj, res_aj = CompressorAerodynamics.calculate_isentropic_temp_aj_nr(
                state_in, p_out, thermo_solver, gas_obj, eos
            )
            if res_aj is not None and res_aj < 50.0:
                return t_aj, iter_aj, res_aj
        except Exception:
            pass

        # Son çare: İdeal gaz tahmini ve gerçek residual ile dön (SolverChain yakalasın)
        t_fallback = max(t_in, t_est)
        try:
            st = thermo_solver.get_properties(p_out, t_fallback, gas_obj, eos)
            res_fallback = abs(st.S - S1)
        except Exception:
            res_fallback = 999.0
        return t_fallback, 1, res_fallback

    @staticmethod
    def run_isentropic_fallback_comparison(
        state_in: ThermodynamicState, p_out: float,
        thermo_solver, gas_obj, eos: str
    ) -> float:
        """Her üç metodu da koşturarak karşılaştırır ve aralarındaki farkı raporlar."""
        stage = get_current_stage()

        # 1. FD-NR
        t0 = time.perf_counter()
        t_fd, iter_fd, res_fd = CompressorAerodynamics.calculate_isentropic_temp_fd_nr(
            state_in, p_out, thermo_solver, gas_obj, eos
        )
        dt_fd = (time.perf_counter() - t0) * 1000.0

        # 2. AJ-NR
        t0 = time.perf_counter()
        t_aj, iter_aj, res_aj = CompressorAerodynamics.calculate_isentropic_temp_aj_nr(
            state_in, p_out, thermo_solver, gas_obj, eos
        )
        dt_aj = (time.perf_counter() - t0) * 1000.0

        # 3. Brent
        t0 = time.perf_counter()
        t_brent, iter_brent, res_brent = CompressorAerodynamics.calculate_isentropic_temp_brent(
            state_in, p_out, thermo_solver, gas_obj, eos
        )
        dt_brent = (time.perf_counter() - t0) * 1000.0

        # Karşılaştırma verisini kaydet
        comparison = {
            "stage": stage,
            "methods": [
                {
                    "name": "Sonlu Farklar NR (FD-NR)",
                    "temp_k": t_fd,
                    "iterations": iter_fd,
                    "residual": res_fd,
                    "time_ms": dt_fd
                },
                {
                    "name": "Analitik Jacobian NR (AJ-NR)",
                    "temp_k": t_aj,
                    "iterations": iter_aj,
                    "residual": res_aj,
                    "time_ms": dt_aj
                },
                {
                    "name": "Brent Metodu (Brent)",
                    "temp_k": t_brent,
                    "iterations": iter_brent,
                    "residual": res_brent,
                    "time_ms": dt_brent
                }
            ]
        }
        add_fallback_comparison(comparison)

        logger.info(
            f"Fallback Benchmark [{stage}] - "
            f"FD-NR: {t_fd:.2f}K ({iter_fd} iter, {dt_fd:.2f}ms), "
            f"AJ-NR: {t_aj:.2f}K ({iter_aj} iter, {dt_aj:.2f}ms), "
            f"Brent: {t_brent:.2f}K ({iter_brent} iter, {dt_brent:.2f}ms)"
        )

        # En güvenilir ve hızlı olan AJ-NR sonucunu birincil değer olarak dön
        return t_aj

    @staticmethod
    def calculate_isentropic_temp_fallback(
        state_in: ThermodynamicState, p_out: float,
        thermo_solver, gas_obj, eos: str
    ) -> float:
        # Retrieve selected root-finding solver from thread-local context
        has_context = False
        solver_method = "auto"
        if hasattr(thermo_solver, "_run_tracking") and hasattr(thermo_solver._run_tracking, "context") and thermo_solver._run_tracking.context:
            solver_method = thermo_solver._run_tracking.context.get("solver_method", "auto")
            has_context = True

        if solver_method == "benchmark" or not has_context:
            return CompressorAerodynamics.run_isentropic_fallback_comparison(
                state_in, p_out, thermo_solver, gas_obj, eos
            )

        # Tum secimler SolverChain uzerinden gider; boylece artık dogrulanir (P0-3)
        from kasp.core.fallback import SolverChain
        tracker = getattr(thermo_solver, "_fallback_tracker", None)
        if tracker is not None:
            chain = SolverChain(tracker)
            return chain.find_isentropic_temp(
                state_in, p_out, thermo_solver, gas_obj, eos,
                solver_method=solver_method,
            )
        # FallbackTracker yoksa eski benchmark davranisi
        return CompressorAerodynamics.run_isentropic_fallback_comparison(
            state_in, p_out, thermo_solver, gas_obj, eos
        )

