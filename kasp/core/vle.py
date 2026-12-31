"""
KASP V4.5 Process Thermodynamics — Vapor-Liquid Equilibrium (VLE) & Knockout Drum
==================================================================================
Bu modül, çok kademeli kompresörlerin ara-soğutucularında (intercoolers) meydana gelen
faz ayrışmasını (yoğuşma / VLE) ve sıvı tutucu drum (liquid knockout drum / scrubber)
davranışını simüle eder.

Termodinamik Temel:
-------------------
1. Wilson K-Değeri Korelasyonu:
   K_i = (P_c,i / P) * exp[5.373 * (1 + omega_i) * (1 - T_c,i / T)]
2. Rachford-Rice Flash Denklemi:
   f(beta) = sum_i [ z_i * (K_i - 1) / (1 + beta * (K_i - 1)) ] = 0
   Monoton azalan ve türevi f'(beta) < 0 olan bu denklem Newton-Raphson ve bisection
   hibrit algoritması ile makine hassasiyetinde çözülür.
3. Kütle ve Mol Dengesi Korunumu:
   n_feed = m_feed / MW_feed
   n_V = beta * n_feed,  n_L = (1 - beta) * n_feed
   m_V = n_V * MW_V,      m_L = n_L * MW_L
   m_V + m_L = m_feed (analitik tam korunum).
"""

from __future__ import annotations

import logging
import math
from typing import Any

from kasp.core.constants import (
    ACENTRIC_FACTORS,
    CRITICAL_PRESS_PA,
    CRITICAL_TEMPS_K,
    MOLAR_MASSES,
    normalize_component,
)

logger = logging.getLogger(__name__)


def calculate_wilson_k_values(
    p_pa: float,
    t_k: float,
    normalized_composition: dict[str, float],
) -> dict[str, float]:
    """
    Wilson bağıntısı ile karışım bileşenlerinin denge K-değerlerini (y_i / x_i) hesaplar.
    """
    if p_pa <= 0.0 or t_k <= 0.0:
        return {comp: 1.0 for comp in normalized_composition}

    k_values: dict[str, float] = {}
    for comp in normalized_composition:
        canonical = normalize_component(comp)
        t_c = CRITICAL_TEMPS_K.get(canonical, 300.0)
        p_c = CRITICAL_PRESS_PA.get(canonical, 45.0e5)
        omega = ACENTRIC_FACTORS.get(canonical, 0.1)

        try:
            # Wilson formülü
            exp_term = 5.373 * (1.0 + omega) * (1.0 - t_c / t_k)
            # Sayısal taşma engelleme
            exp_term = max(-80.0, min(80.0, exp_term))
            k_val = (p_c / p_pa) * math.exp(exp_term)
            k_values[canonical] = max(1e-15, min(1e15, k_val))
        except (OverflowError, ZeroDivisionError, ValueError):
            k_values[canonical] = 1.0

    return k_values


def solve_rachford_rice(
    z: dict[str, float],
    k_values: dict[str, float],
    max_iter: int = 100,
    tolerance: float = 1e-12,
) -> float:
    """
    Rachford-Rice denklemini [0, 1] aralığında Newton-Raphson + Bisection ile çözer.
    Dönen değer: buhar mol kesri beta (0.0: tam sıvı, 1.0: tam buhar).
    """
    comps = list(z.keys())
    z_vals = [z[c] for c in comps]
    k_vals = [k_values.get(c, 1.0) for c in comps]

    # Çiğlenme (dew point) noktası kontrolü: sum(z_i / K_i) <= 1 ise hepsi buhardır.
    sum_z_over_k = sum(zi / max(1e-15, ki) for zi, ki in zip(z_vals, k_vals))
    if sum_z_over_k <= 1.0 + 1e-7:
        return 1.0

    # Kabarcıklanma (bubble point) noktası kontrolü: sum(z_i * K_i) <= 1 ise hepsi sıvıdır.
    sum_z_times_k = sum(zi * ki for zi, ki in zip(z_vals, k_vals))
    if sum_z_times_k <= 1.0 - 1e-7:
        return 0.0

    # İki fazlı bölge: f(0) > 0 ve f(1) < 0
    beta_low = 0.0
    beta_high = 1.0

    # Akıllı başlangıç tahmini
    f0 = sum_z_times_k - 1.0
    f1 = 1.0 - sum_z_over_k
    denom_init = f0 - f1
    beta = f0 / denom_init if denom_init > 0 else 0.5
    beta = max(1e-4, min(1.0 - 1e-4, beta))

    for _ in range(max_iter):
        denoms = [1.0 + beta * (ki - 1.0) for ki in k_vals]
        # Sıfıra bölme emniyeti
        denoms = [d if abs(d) > 1e-15 else (1e-15 if d >= 0 else -1e-15) for d in denoms]

        f = sum(zi * (ki - 1.0) / d for zi, ki, d in zip(z_vals, k_vals, denoms))
        df = -sum(zi * ((ki - 1.0) ** 2) / (d ** 2) for zi, ki, d in zip(z_vals, k_vals, denoms))

        if abs(f) < tolerance or (beta_high - beta_low) < tolerance:
            break

        if f > 0.0:
            beta_low = beta
        else:
            beta_high = beta

        # Newton-Raphson adımı
        if abs(df) > 1e-15:
            beta_new = beta - f / df
        else:
            beta_new = 0.5 * (beta_low + beta_high)

        # Eğer Newton aralık dışına çıkarsa bisection'a düş
        if beta_new <= beta_low or beta_new >= beta_high:
            beta = 0.5 * (beta_low + beta_high)
        else:
            beta = beta_new

    return max(0.0, min(1.0, beta))


def perform_vle_flash(
    p_pa: float,
    t_k: float,
    composition: dict[str, float],
    mass_flow_kgs: float = 1.0,
    use_eos_fugacity: bool = False,
    custom_kij: dict[str, float] | None = None,
    _passes_left: int = 5,
) -> dict[str, Any]:
    """
    Belirtilen basınç (P, Pa), sıcaklık (T, K), kompozisyon ve kütle debisi (kg/s) için
    izotermal VLE flash hesabı yapar. PR ile ayrılan buhar kararlı olana kadar yeniden ayrıştırılır;
    su ve hidrokarbon sıvısı birlikte oluşursa sıvı sonuçları ikisinin toplamıdır.

    Returns:
        dict:
            - vapor_fraction: float (0..1)
            - liquid_fraction: float (0..1)
            - liquid_knockout_kg_h: float (ayrıştırılan sıvı debisi, kg/h)
            - liquid_mass_flow_kgs: float (sıvı kütlesel debisi, kg/s)
            - vapor_mass_flow_kgs: float (buhar kütlesel debisi, kg/s)
            - vapor_composition: dict[str, float] (% olarak buhar bileşimi, toplam 100.0)
            - liquid_composition: dict[str, float] (% olarak sıvı bileşimi, toplam 100.0)
            - is_two_phase: bool (yoğuşma olup olmadığı)
            - feed_mw: float (g/mol)
            - vapor_mw: float (g/mol)
            - liquid_mw: float (g/mol)
            - k_value_method: "pr_fugacity" | "wilson" (PR çözülemezse Wilson'a düşer)
    """
    if not composition:
        return {
            "vapor_fraction": 1.0,
            "liquid_fraction": 0.0,
            "liquid_knockout_kg_h": 0.0,
            "liquid_mass_flow_kgs": 0.0,
            "vapor_mass_flow_kgs": mass_flow_kgs,
            "vapor_composition": {},
            "liquid_composition": {},
            "is_two_phase": False,
            "feed_mw": 28.0,
            "vapor_mw": 28.0,
            "liquid_mw": 28.0,
        }

    # 1. Kompozisyonu normalize et (mol kesri z_i)
    raw_total = sum(float(v) for v in composition.values() if float(v or 0.0) > 0.0)
    if raw_total <= 0.0:
        return {
            "vapor_fraction": 1.0,
            "liquid_fraction": 0.0,
            "liquid_knockout_kg_h": 0.0,
            "liquid_mass_flow_kgs": 0.0,
            "vapor_mass_flow_kgs": mass_flow_kgs,
            "vapor_composition": composition,
            "liquid_composition": {},
            "is_two_phase": False,
            "feed_mw": 28.0,
            "vapor_mw": 28.0,
            "liquid_mw": 28.0,
        }

    z: dict[str, float] = {}
    for comp, val in composition.items():
        v = float(val or 0.0)
        if v > 1e-12:
            canonical = normalize_component(comp)
            z[canonical] = z.get(canonical, 0.0) + (v / raw_total)

    # 2. K-değerleri (Wilson veya PRMIX fugacity oranı)
    k_method = "wilson"
    k_values = None
    if use_eos_fugacity:
        try:
            k_values = calculate_pr_fugacity_k_values(p_pa, t_k, z, custom_kij=custom_kij)
            k_method = "pr_fugacity"
        except Exception as exc:
            logger.warning("PR fugacity flash çözülemedi, Wilson K-değerleri kullanılıyor: %s", exc)
    if k_values is None:
        k_values = calculate_wilson_k_values(p_pa, t_k, z)

    # 3. Rachford-Rice buhar kesri beta
    beta = solve_rachford_rice(z, k_values)

    # Feed molar kütlesi
    feed_mw = sum(z[c] * MOLAR_MASSES.get(c, 28.0) for c in z)
    if feed_mw <= 0.0:
        feed_mw = 28.0

    # Tam buhar durumu
    if beta >= 1.0 - 1e-7:
        comp_pct = {c: z[c] * 100.0 for c in z}
        return {
            "vapor_fraction": 1.0,
            "liquid_fraction": 0.0,
            "liquid_knockout_kg_h": 0.0,
            "liquid_mass_flow_kgs": 0.0,
            "vapor_mass_flow_kgs": mass_flow_kgs,
            "vapor_composition": comp_pct,
            "liquid_composition": {},
            "is_two_phase": False,
            "feed_mw": feed_mw,
            "vapor_mw": feed_mw,
            "liquid_mw": feed_mw,
            "k_value_method": k_method,
        }

    # Tam sıvı durumu
    if beta <= 1e-7:
        comp_pct = {c: z[c] * 100.0 for c in z}
        return {
            "vapor_fraction": 0.0,
            "liquid_fraction": 1.0,
            "liquid_knockout_kg_h": mass_flow_kgs * 3600.0,
            "liquid_mass_flow_kgs": mass_flow_kgs,
            "vapor_mass_flow_kgs": 0.0,
            "vapor_composition": {},
            "liquid_composition": comp_pct,
            "is_two_phase": True,
            "feed_mw": feed_mw,
            "vapor_mw": feed_mw,
            "liquid_mw": feed_mw,
            "k_value_method": k_method,
        }

    # 4. İki fazlı ayrışma dengesi (sıfıra bölme emniyetli)
    def _safe_vle_denom(ki: float) -> float:
        d = 1.0 + beta * (ki - 1.0)
        return d if abs(d) > 1e-15 else (1e-15 if d >= 0 else -1e-15)

    y_raw = {c: z[c] * k_values[c] / _safe_vle_denom(k_values[c]) for c in z}
    x_raw = {c: z[c] / _safe_vle_denom(k_values[c]) for c in z}

    tot_y = sum(y_raw.values())
    tot_x = sum(x_raw.values())

    y = {c: max(0.0, y_raw[c] / tot_y) if tot_y > 0 else z[c] for c in z}
    x = {c: max(0.0, x_raw[c] / tot_x) if tot_x > 0 else z[c] for c in z}

    vapor_mw = sum(y[c] * MOLAR_MASSES.get(c, 28.0) for c in y)
    liquid_mw = sum(x[c] * MOLAR_MASSES.get(c, 28.0) for c in x)
    vapor_mw = max(1.0, vapor_mw)
    liquid_mw = max(1.0, liquid_mw)

    # Kütle ve mol dengesi
    # n_feed (mol/s) = mass_flow_kgs * 1000 / feed_mw
    n_feed = (mass_flow_kgs * 1000.0) / feed_mw
    n_vapor = beta * n_feed
    n_liquid = (1.0 - beta) * n_feed

    vapor_mass_flow_kgs = (n_vapor * vapor_mw) / 1000.0
    liquid_mass_flow_kgs = (n_liquid * liquid_mw) / 1000.0

    # Analitik tamamlama (yuvarlama sapmalarını mass_flow_kgs toplamına kilitler)
    if (vapor_mass_flow_kgs + liquid_mass_flow_kgs) > 0:
        ratio = mass_flow_kgs / (vapor_mass_flow_kgs + liquid_mass_flow_kgs)
        vapor_mass_flow_kgs *= ratio
        liquid_mass_flow_kgs *= ratio

    if k_method == "pr_fugacity" and _passes_left > 0:
        rest = perform_vle_flash(
            p_pa, t_k, y, vapor_mass_flow_kgs, use_eos_fugacity=True, custom_kij=custom_kij, _passes_left=_passes_left - 1
        )
        # Sudan ayrılan faz tümüyle sıvı olabilir; hidrokarbon sıvısından ayrılan hafif faz ise buhardır.
        if rest["is_two_phase"] and (rest["vapor_fraction"] > 0.0 or x.get("WATER", 0.0) > 0.5):
            more_liquid = beta * rest["liquid_fraction"]
            liquid = 1.0 - beta + more_liquid
            x = {
                c: ((1.0 - beta) * x[c] + more_liquid * rest["liquid_composition"].get(c, 0.0) / 100.0) / liquid
                for c in x
            }
            y = {c: v / 100.0 for c, v in rest["vapor_composition"].items()}
            liquid_mass_flow_kgs += rest["liquid_mass_flow_kgs"]
            vapor_mass_flow_kgs = rest["vapor_mass_flow_kgs"]
            liquid_mw = ((1.0 - beta) * liquid_mw + more_liquid * rest["liquid_mw"]) / liquid
            vapor_mw = rest["vapor_mw"]
            beta = 1.0 - liquid
            k_method = rest["k_value_method"]

    liquid_knockout_kg_h = liquid_mass_flow_kgs * 3600.0

    vapor_comp_pct = {c: round(y[c] * 100.0, 6) for c in y if y[c] > 1e-9}
    liquid_comp_pct = {c: round(x[c] * 100.0, 6) for c in x if x[c] > 1e-9}

    return {
        "vapor_fraction": beta,
        "liquid_fraction": 1.0 - beta,
        "liquid_knockout_kg_h": liquid_knockout_kg_h,
        "liquid_mass_flow_kgs": liquid_mass_flow_kgs,
        "vapor_mass_flow_kgs": vapor_mass_flow_kgs,
        "vapor_composition": vapor_comp_pct,
        "liquid_composition": liquid_comp_pct,
        "is_two_phase": True,
        "feed_mw": feed_mw,
        "vapor_mw": vapor_mw,
        "liquid_mw": liquid_mw,
        "k_value_method": k_method,
    }


def check_single_phase_gas(
    location: str,
    p_pa: float,
    t_k: float,
    composition: dict[str, float],
    state: Any = None,
    custom_kij: dict[str, float] | None = None,
) -> tuple[bool | None, str | None]:
    """
    Seçilen EOS'tan bağımsız faz kontrolü: (tek fazlı gaz mı, kullanıcı uyarısı). Kontrol yapılamazsa (None, uyarı).
    state verilirse EOS'un kendi sıvı / iki faz sonucu da uyarı sayılır.
    """
    where = f"{location} ({p_pa / 1e5:.1f} bar(a), {t_k - 273.15:.1f} °C)"
    flash = perform_vle_flash(p_pa, t_k, composition, use_eos_fugacity=True, custom_kij=custom_kij)
    if flash["k_value_method"] != "pr_fugacity":
        return None, f"{where}: faz kontrolü yapılamadı; akışın tek fazlı gaz olduğunu ayrıca doğrulayın."
    if flash["is_two_phase"]:
        finding = f"kütlece yaklaşık %{flash['liquid_mass_flow_kgs'] * 100.0:.3g} sıvı (Peng-Robinson faz kontrolü)"
    elif getattr(state, "phase", None) in ("two-phase", "liquid"):
        finding = "seçilen EOS sıvı veya iki faz gösteriyor"
    else:
        return True, None
    return False, (
        f"{where}: akış tek fazlı gaz değil, {finding}. Hesap kuru gaz varsayar; ısıtma veya sıvı ayırma gerekir."
    )


def estimate_hydrate_temperature_c(p_bar: float, gas_sg: float = 0.60) -> float:
    """
    Motiee (1991) korelasyonu ile doğal gaz hidrat oluşum sıcaklığını (°C) tahmin eder.
    Düşük basınçta (P <= 1.0 bar) muhafazakâr alt sınır olarak -20.0 °C döner.
    """
    try:
        p = float(p_bar)
        sg = float(gas_sg)
    except (TypeError, ValueError):
        return -20.0

    if not math.isfinite(p) or p <= 1.0:
        return -20.0
    if not math.isfinite(sg) or sg <= 0.0:
        sg = 0.60
    sg = max(0.55, min(1.0, sg))

    p_psia = p * 14.5037738
    log_p = math.log10(max(1.0, p_psia))
    t_h_f = (
        -238.24469
        + 78.99667 * log_p
        - 5.352544 * (log_p ** 2)
        + 349.473877 * sg
        - 150.854675 * (sg ** 2)
        - 27.604065 * sg * log_p
    )
    t_h_c = (t_h_f - 32.0) * (5.0 / 9.0)
    return round(max(-30.0, min(40.0, t_h_c)), 2)


def _pr_lnphis(comps_eos: dict[str, Any], t_k: float, p_pa: float, zs: list[float]) -> tuple[list[float], Any, bool]:
    """PR ln(phi) listesi, EOS nesnesi ve düşük Gibbs enerjili kökün sıvı olup olmadığı."""
    from thermo.eos_mix import PRMIX

    eos = PRMIX(T=t_k, P=p_pa, zs=zs, **comps_eos)
    has_gas, has_liquid = hasattr(eos, "V_g"), hasattr(eos, "V_l")
    use_liquid = has_liquid and (not has_gas or eos.G_dep_l < eos.G_dep_g)
    return (eos.lnphis_l if use_liquid else eos.lnphis_g), eos, use_liquid


def calculate_pr_fugacity_k_values(
    p_pa: float,
    t_k: float,
    normalized_composition: dict[str, float],
    max_iter: int = 200,
    tolerance: float = 1e-6,
    custom_kij: dict[str, float] | None = None,
) -> dict[str, float]:
    """
    Peng-Robinson fugacity katsayılarıyla K-değerleri; kij matrisi PR motorununkiyle aynıdır.

    Önce Michelsen teğet düzlem kararlılık testi yapılır. Karışım kararlıysa tek fazdır ve tüm
    K-değerleri 1'den büyük (gaz) veya küçük (sıvı) tek bir sabittir; kararsızsa ardışık yerine
    koyma ile denge K-değerleri çözülür. Hesap yapılamazsa ValueError / kütüphane hatası yükselir.
    """
    from kasp.core.properties import _build_kij_matrix

    if p_pa <= 0.0 or t_k <= 0.0:
        raise ValueError(f"Geçersiz basınç veya sıcaklık: P={p_pa}, T={t_k}")
    z: dict[str, float] = {}
    for comp, val in normalized_composition.items():
        if float(val or 0.0) > 1e-12:
            canonical = normalize_component(comp)
            z[canonical] = z.get(canonical, 0.0) + float(val)
    if not z:
        raise ValueError("Gaz kompozisyonu boş.")
    total_z = sum(z.values())
    comps = list(z)
    zs = [z[c] / total_z for c in comps]
    n = range(len(comps))

    data = {
        "Tcs": [CRITICAL_TEMPS_K.get(c, 300.0) for c in comps],
        "Pcs": [CRITICAL_PRESS_PA.get(c, 45.0e5) for c in comps],
        "omegas": [ACENTRIC_FACTORS.get(c, 0.1) for c in comps],
        "kijs": _build_kij_matrix(comps, custom_kij=custom_kij),
    }
    t_k, p_pa = float(t_k), float(p_pa)
    lnphi_z, eos_z, feed_is_liquid = _pr_lnphis(data, t_k, p_pa, zs)
    d = [math.log(zs[i]) + lnphi_z[i] for i in n]
    wilson = calculate_wilson_k_values(p_pa, t_k, z)

    # Kararlılık: buhar benzeri ve sıvı benzeri deneme fazları (ayrıca ağır uçlar için saf bileşen)
    k_curr = None
    heaviest = max(n, key=lambda i: (comps[i] != "WATER", data["Tcs"][i]))
    trials = [
        (True, [zs[i] * wilson[comps[i]] for i in n]),
        (False, [1e-9 if comps[i] == "WATER" else zs[i] / wilson[comps[i]] for i in n]),
        (False, [1.0 if i == heaviest else 1e-6 for i in n]),
    ]
    if "WATER" in comps:
        # Önce su: hidrokarbon sıvısı önce ayrılırsa sudan sonra buharlaşacak kısmı geri dönemez.
        trials.insert(0, (False, [1.0 if c == "WATER" else 1e-6 for c in comps]))
    for vapour_like, w in trials:
        for _ in range(max_iter):
            total_w = sum(w)
            lnphi_w, _eos, _liq = _pr_lnphis(data, t_k, p_pa, [v / total_w for v in w])
            w_next = [math.exp(max(-200.0, min(200.0, d[i] - lnphi_w[i]))) for i in n]
            change = max(abs(math.log(max(w_next[i], 1e-90) / max(w[i], 1e-90))) for i in n)
            w = w_next
            if change < tolerance:
                break
        total_w = sum(w)
        trivial = all(abs(w[i] / total_w / zs[i] - 1.0) < 1e-3 for i in n)
        if total_w > 1.0 + 1e-6 and not trivial:
            k_curr = {c: (w[i] / zs[i] if vapour_like else zs[i] / w[i]) for i, c in enumerate(comps)}
            break

    if k_curr is None:
        # Tek kök varsa Pedersen ölçütü (V/b < 1.75) yalnızca psödo-kritik sıcaklığın altında sıvı sayılır.
        if not (hasattr(eos_z, "V_g") and hasattr(eos_z, "V_l")):
            t_pc = sum(zs[i] * data["Tcs"][i] for i in n)
            volume = eos_z.V_l if feed_is_liquid else eos_z.V_g
            feed_is_liquid = t_k < t_pc and volume / eos_z.b < 1.75
        return {c: (0.5 if feed_is_liquid else 2.0) for c in comps}

    step_prev = None
    for iteration in range(1, 5 * max_iter + 1):
        beta = solve_rachford_rice(z={c: zs[i] for i, c in enumerate(comps)}, k_values=k_curr)
        x = [zs[i] / (1.0 + beta * (k_curr[c] - 1.0)) for i, c in enumerate(comps)]
        y = [x[i] * k_curr[c] for i, c in enumerate(comps)]
        lnphi_l, _eos, _liq = _pr_lnphis(data, t_k, p_pa, [v / sum(x) for v in x])
        lnphi_v, _eos, _liq = _pr_lnphis(data, t_k, p_pa, [v / sum(y) for v in y])
        k_next = {
            c: math.exp(max(-80.0, min(80.0, lnphi_l[i] - lnphi_v[i]))) for i, c in enumerate(comps)
        }
        step = [math.log(k_next[c] / k_curr[c]) for c in comps]
        k_curr = k_next
        if max(abs(v) for v in step) < tolerance:
            return k_curr
        if step_prev and iteration % 10 == 0:
            # Kritik nokta yakınında yakınsama çok yavaştır: baskın özdeğerle (Orbey-Vera) ileri atla.
            dot = sum(a * b for a, b in zip(step, step_prev))
            ratio = dot / sum(b * b for b in step_prev)
            # Yalnızca ardışık adımlar aynı doğrultudaysa; aksi halde atlama hedefi aşar ve salınır.
            if 0.0 < ratio < 1.0 and dot * ratio > 0.9999 * sum(a * a for a in step):
                jump = min(ratio / (1.0 - ratio), 100.0)
                k_curr = {c: k_curr[c] * math.exp(jump * step[i]) for i, c in enumerate(comps)}
        step_prev = step
    raise ValueError(f"PR flash {5 * max_iter} adımda yakınsamadı.")


def calculate_isenthalpic_jt_flash(
    p_in_pa: float,
    t_in_k: float,
    p_out_pa: float,
    gas_obj: Any,
    thermo_solver: Any,
    eos: str = "coolprop",
    max_iter: int = 20,
    mdmt_limit_c: float = -29.0,
) -> dict[str, Any]:
    """
    İzentalpik Joule-Thomson (JT) genleşme flash hesabı (H(P_out, T_out) = H(P_in, T_in)).
    Newton-Raphson ile dT = -(H - H_target) / Cp adımı atar; hidrat ve MDMT risklerini tarar.
    """
    p_in = max(1e3, float(p_in_pa))
    t_in = max(110.0, min(900.0, float(t_in_k)))
    p_out = max(1e3, float(p_out_pa))
    t_in_c = t_in - 273.15

    state_in = thermo_solver.get_properties(p_in, t_in, gas_obj, eos)
    h_target = float(state_in.H)
    mw = float(getattr(state_in, "MW", 0.0) or 17.4)
    gas_sg = max(0.55, min(1.0, mw / 28.9625))

    t_out = t_in
    converged = False

    if abs(p_out - p_in) < 1.0:
        converged = True
    else:
        for _ in range(max(1, int(max_iter))):
            state_out = thermo_solver.get_properties(p_out, t_out, gas_obj, eos)
            dh = float(state_out.H) - h_target
            cp = float(getattr(state_out, "Cp", 0.0) or 0.0)
            if not math.isfinite(cp) or cp <= 100.0:
                cp = 2200.0

            if abs(dh) < 25.0:
                converged = True
                break

            dt = -dh / cp
            dt = max(-50.0, min(50.0, dt))
            t_next = max(110.0, min(900.0, t_out + dt))

            if abs(t_next - t_out) < 0.02:
                t_out = t_next
                converged = True
                break
            t_out = t_next

    t_out_c = t_out - 273.15
    jt_delta_t_c = t_out_c - t_in_c
    dp_bar = (p_in - p_out) / 1e5
    mu_jt = ((t_in_c - t_out_c) / dp_bar) if abs(dp_bar) > 1e-6 else 0.0

    hydrate_temp_c = estimate_hydrate_temperature_c(p_out / 1e5, gas_sg)
    hydrate_risk = bool(t_out_c <= hydrate_temp_c)
    mdmt_risk = bool(t_out_c <= float(mdmt_limit_c))

    return {
        "t_in_c": round(t_in_c, 2),
        "t_out_c": round(t_out_c, 2),
        "jt_delta_t_c": round(jt_delta_t_c, 2),
        "mu_jt_k_per_bar": round(mu_jt, 4),
        "hydrate_temp_c": hydrate_temp_c,
        "hydrate_risk": hydrate_risk,
        "mdmt_risk": mdmt_risk,
        "converged": converged,
    }
