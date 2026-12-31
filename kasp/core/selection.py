"""
KASP V4.4 Turbine Selector
Gerekli proses kompresör gücüne en uygun türbini seçmek için
Güç, Isıl Verim ve Tip kriterlerini ağırlıklandırarak (0-100) puanlayan
karar destek motoru.
"""

import math
import logging
from typing import List, Dict, Any, Optional

# V4.4 Data Models & Settings
from kasp.core.constants import API_617_DRIVER_MARGIN_PCT
from kasp.core.models import TurbineRecommendation
from kasp.core.performance_corrections import ISO_PRESSURE_KPA, site_ambient_pressure_pa
from kasp.core.settings import EngineSettings

logger = logging.getLogger(__name__)

class TurbineSelector:
    """Türbinleri güç, verim ve aerodinamik analizlere göre derecelendiren sınıf."""
    
    @staticmethod
    def select_units(required_power_kw: float, site_conditions: Optional[Dict[str, float]], 
                     all_turbines_data: Optional[List[Dict[str, Any]]], limit: int = 5) -> List[TurbineRecommendation]:
        """
        Kayıtlı türbin listesini filtreler, saha düzeltmelerini yapar ve en uygun olanları sıralar.

        required_power_kw marjsız motor gücüdür; API 617 sürücü marjı burada uygulanır.
        """
        selected_recommendations: List[TurbineRecommendation] = []
        
        try:
            req_pwr = float(required_power_kw) if required_power_kw is not None else 0.0
        except (TypeError, ValueError):
            req_pwr = 0.0

        if not math.isfinite(req_pwr) or req_pwr <= 0.0:
            logger.warning(
                f"Gerekli güç geçersiz veya sıfır ({required_power_kw} kW). "
                f"Türbin seçimi yapılamaz."
            )
            return []

        conditions = dict(site_conditions or {})
        ambient_temp = conditions.get('ambient_temp', 15.0)
        altitude = conditions.get('altitude', 0.0)
        ambient_pressure = conditions.get('ambient_pressure', 101.325)
        
        turbines = [t for t in (all_turbines_data or []) if isinstance(t, dict)]
        if not turbines:
            return []

        logger.info(
            f"Ünite seçimi (V4.4) başlatılıyor. Gerekli güç: {req_pwr:.0f} kW | "
            f"Amb: {ambient_temp}°C / {altitude}m / {ambient_pressure} kPa"
        )
        
        for turbine in turbines:
            iso_power = turbine.get('iso_power_kw', 0)
            iso_heat_rate = turbine.get('iso_heat_rate_kj_kwh', 0)
            
            if iso_power <= 0 or iso_heat_rate <= 0:
                continue
                
            # 1. Saha koşullarına göre ISO -> Gerçek performans düzeltmesi
            corr_power, corr_hr, corr_source = TurbineSelector._correct_performance(
                iso_power, iso_heat_rate, ambient_temp, ambient_pressure, altitude, turbine
            )
            
            # 2. Ön Filtre (API 617 sürücü marjını karşılamayan veya aşırı büyük türbinleri ele)
            # Power Margin = (Available - Required) / Required * 100
            power_margin_pct = ((corr_power - req_pwr) / req_pwr) * 100
            
            if power_margin_pct < API_617_DRIVER_MARGIN_PCT or power_margin_pct > EngineSettings.MAX_ALLOWED_OVERSIZE_PCT:
                continue
                
            try:
                max_pr_val = float(turbine.get('max_pressure_ratio')) if turbine.get('max_pressure_ratio') is not None else None
            except (TypeError, ValueError):
                max_pr_val = None
            
            # 3. Ağırlıklı Puanlama Algoritması
            score = TurbineSelector._calculate_turbine_score(
                turbine_type=turbine.get('type', 'Industrial'),
                corrected_heat_rate=corr_hr,
                power_margin_pct=power_margin_pct,
            )
            
            # 4. Recommendation Objesi Oluştur
            rec = TurbineRecommendation(
                turbine_name=f"{turbine.get('manufacturer', 'Bilinmiyor')} {turbine.get('model', 'Bilinmiyor')}",
                manufacturer=turbine.get('manufacturer', 'Bilinmiyor'),
                model=turbine.get('model', 'Bilinmiyor'),
                type_str=turbine.get('type', 'Industrial'),
                iso_power_kw=iso_power,
                available_power_kw=corr_power,
                site_heat_rate=corr_hr,
                power_margin_percent=power_margin_pct,
                selection_score=score,
                efficiency_rating=TurbineSelector._get_efficiency_rating(corr_hr),
                recommendation_level=TurbineSelector._get_recommendation_label(score),
                correction_source=corr_source,
                max_pressure_ratio=max_pr_val,
                iso_heat_rate_kj_kwh=iso_heat_rate,
                performance_correction_data=turbine.get('performance_correction_data') or {},
                correction_warnings=TurbineSelector._curve_range_warnings(
                    ambient_temp, ambient_pressure, altitude, turbine
                ),
            )
            selected_recommendations.append(rec)
            
        # Puan (Azalan) ve Güç Farkı (Artan) sıralaması
        selected_recommendations.sort(
            key=lambda x: (x.selection_score, -abs(x.power_margin_percent - 10.0)),
            reverse=True
        )
        
        return selected_recommendations[:limit]

    @staticmethod
    def _interpolate_curve(points, values, x):
        """Basit dogrusal interpolasyon; aralik disinda uc degerleri sabit tutulur."""
        if not points or not values or len(points) != len(values):
            return None
        try:
            x = float(x)
        except (TypeError, ValueError):
            return None
        if x <= points[0]:
            return values[0]
        if x >= points[-1]:
            return values[-1]
        for i in range(1, len(points)):
            if x <= points[i]:
                x0, x1 = points[i - 1], points[i]
                y0, y1 = values[i - 1], values[i]
                if x1 == x0:
                    return y1
                return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
        return values[-1]

    @staticmethod
    def _site_pressure_ratio(p_amb, alt) -> float:
        """Saha/ISO ortam basıncı oranı; açıkça verilen basınç rakımın yerine geçer (çift sayım yok)."""
        return site_ambient_pressure_pa({"ambient_pressure": p_amb, "altitude": alt}) / (ISO_PRESSURE_KPA * 1000.0)

    @staticmethod
    def _equivalent_altitude_m(pressure_ratio: float) -> float:
        return (1.0 - pressure_ratio ** (1.0 / 5.25588)) / 2.25577e-5

    @staticmethod
    def _curve_range_warnings(t_amb, p_amb, alt, turbine_data) -> List[str]:
        """Düzeltme eğrilerinin aralığı dışında kalan saha koşullarını bildirir."""
        corr_data = (turbine_data or {}).get("performance_correction_data") or {}
        temp_curve = corr_data.get("temperature_correction") or {}
        if not temp_curve.get("power_factor") or not temp_curve.get("hr_factor"):
            return []
        warnings = []
        points = temp_curve.get("points") or []
        temp = float(t_amb if t_amb is not None else 15.0)
        if points and not points[0] <= temp <= points[-1]:
            effect = (
                "gerçek güç listelenenden düşük olabilir" if temp > points[-1] else "güç ve ısı oranı yaklaşıktır"
            )
            warnings.append(
                f"Ortam sıcaklığı {temp:g} °C, türbin düzeltme eğrisinin {points[0]:g}…{points[-1]:g} °C "
                f"aralığı dışında; eğrinin uç değeri kullanıldı, {effect}."
            )
        alt_points = (corr_data.get("altitude_correction") or {}).get("points") or []
        site_alt = TurbineSelector._equivalent_altitude_m(TurbineSelector._site_pressure_ratio(p_amb, alt))
        if alt_points and site_alt > alt_points[-1] + 1.0:
            warnings.append(
                f"Saha rakımı (basınç eşdeğeri {site_alt:.0f} m), türbin rakım eğrisinin {alt_points[-1]:g} m "
                "sınırı üzerinde; güç, eğrinin son değeri ortam basınç oranıyla azaltılarak tahmin edildi. "
                "Üretici verisiyle doğrulayın."
            )
        elif alt_points:
            # Gaz türbini gücü yaklaşık ortam basıncıyla orantılıdır; düşüşün yarısını bile göstermeyen eğri şüphelidir
            loss = 1.0 - TurbineSelector._site_pressure_ratio(p_amb, alt)
            factor = TurbineSelector._interpolate_curve(
                alt_points, corr_data["altitude_correction"].get("power_factor"), site_alt
            )
            if loss > 0.02 and factor is not None and 1.0 - factor < 0.5 * loss:
                warnings.append(
                    f"Türbin rakım eğrisi {site_alt:.0f} m için gücü yalnız %{(1.0 - factor) * 100.0:.1f} azaltıyor; "
                    f"ortam basıncı %{loss * 100.0:.1f} düşük. Güç olduğundan yüksek görünebilir; "
                    "katalog kaydındaki eğriyi üretici verisiyle doğrulayın."
                )
        return warnings

    @staticmethod
    def _correct_performance(iso_power: float, iso_hr: float, t_amb: float, 
                             p_amb: float, alt: float, turbine_data: Dict[str, Any]):
        """Saha düzeltmelerini uygular. OEM egrileri varsa onlari, yoksa genel ISO formülünü kullanir.

        Returns:
            (corr_power, corr_hr, source) — source: 'oem_curve' veya 'generic_formula'
        """
        pressure_ratio = TurbineSelector._site_pressure_ratio(p_amb, alt)
        corr_data = (turbine_data or {}).get("performance_correction_data") or {}
        temp_curve = corr_data.get("temperature_correction") or {}
        power_pf = TurbineSelector._interpolate_curve(
            temp_curve.get("points"), temp_curve.get("power_factor"), t_amb
        )
        hr_pf = TurbineSelector._interpolate_curve(
            temp_curve.get("points"), temp_curve.get("hr_factor"), t_amb
        )
        alt_curve = corr_data.get("altitude_correction") or {}
        alt = TurbineSelector._equivalent_altitude_m(pressure_ratio)
        alt_pf = TurbineSelector._interpolate_curve(
            alt_curve.get("points"), alt_curve.get("power_factor"), alt
        )
        alt_hrf = TurbineSelector._interpolate_curve(
            alt_curve.get("points"), alt_curve.get("hr_factor"), alt
        )

        if alt_pf is not None and alt > alt_curve["points"][-1]:
            # Eğrinin üstünde güç düşmeye devam eder: son katsayı ISA basınç oranıyla azaltılır
            alt_pf *= pressure_ratio / TurbineSelector._site_pressure_ratio(None, alt_curve["points"][-1])

        if power_pf is not None and hr_pf is not None:
            # OEM egrileri mevcut: sicaklik egriden; rakım egrisi yoksa güç ortam basıncıyla orantılıdır
            alt_factor = alt_pf if alt_pf is not None else pressure_ratio
            hr_alt_factor = alt_hrf if alt_hrf is not None else 1.0
            power_factor = power_pf * alt_factor
            hr_factor = hr_pf * hr_alt_factor
            source = "oem_curve"
        else:
            # Egri yok: genel ISO tahmini
            delta_t_c = float(t_amb) - 15.0
            temp_power_factor = max(0.50, min(1.30, 1.0 - 0.0065 * delta_t_c))
            power_factor = temp_power_factor * pressure_ratio
            hr_factor = max(0.92, min(1.25, 1.0 + 0.0015 * delta_t_c))
            source = "generic_formula"

        corr_power = iso_power * power_factor
        corr_hr = iso_hr * hr_factor
        return corr_power, corr_hr, source

    @staticmethod
    def _calculate_turbine_score(turbine_type: str, corrected_heat_rate: float,
                                 power_margin_pct: float) -> float:
        """
        EngineSettings sabitlerini kullanarak 0-100 arasında normalize bir skor üretir.
        """
        # 1. GÜÇ MARJI SKORU (0-100)
        pm = power_margin_pct
        if pm < 0:
             power_score = max(0.0, 50.0 + pm * 5.0)
        elif pm <= EngineSettings.OPTIMAL_OVERSIZE_MIN:
             power_score = 60.0 + pm * 4.0
        elif pm <= EngineSettings.OPTIMAL_OVERSIZE_MAX:
             power_score = 100.0 - (pm - EngineSettings.OPTIMAL_OVERSIZE_MIN) * 1.33
        elif pm <= 35:
             power_score = 80.0 - (pm - EngineSettings.OPTIMAL_OVERSIZE_MAX) * 2.0
        elif pm <= EngineSettings.MAX_ALLOWED_OVERSIZE_PCT:
             power_score = 50.0 - (pm - 35) * 1.5
        else:
             power_score = max(0.0, 25.0 - (pm - 50) * 0.5)

        # 2. ISI ORANI SKORU
        eff_score = max(0.0, (EngineSettings.HR_REF_WORST - corrected_heat_rate) / 
                        (EngineSettings.HR_REF_WORST - EngineSettings.HR_REF_BEST) * 100.0)
        # Referans araligin disinda 100'u asmasin (P1-8)
        eff_score = min(100.0, eff_score)
                        
        # 3. TİP SKORU
        type_score = EngineSettings.get_turbine_type_score(turbine_type)

        # TOTAL AĞIRLIKLANDIRMA
        total_score = (
            power_score * EngineSettings.SCORE_WEIGHT_POWER +
            eff_score   * EngineSettings.SCORE_WEIGHT_EFFICIENCY +
            type_score  * EngineSettings.SCORE_WEIGHT_TYPE
        )
        # Sozlesme: skor 0-100 araliginda normalize (P1-8)
        return round(max(0.0, min(100.0, total_score)), 1)

    @staticmethod
    def _get_efficiency_rating(heat_rate: float) -> str:
        if heat_rate <= 8500: return 'Çok Yüksek'
        elif heat_rate <= 9500: return 'Yüksek'
        elif heat_rate <= 10500: return 'Orta'
        elif heat_rate <= 11500: return 'Düşük'
        else: return 'Çok Düşük'

    @staticmethod
    def _get_recommendation_label(score: float) -> str:
        if score >= 90: return 'Çok Önerilen'
        elif score >= 80: return 'Önerilen'
        elif score >= 70: return 'Kabul Edilebilir'
        elif score >= 60: return 'Sınırda'
        else: return 'Önerilmez'
