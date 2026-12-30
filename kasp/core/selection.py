"""
KASP V4.4 Turbine Selector
Gerekli proses kompresör gücüne en uygun türbini seçmek için API 617 tabanlı
Güç, Isıl Verim, Surge ve Tip kriterlerini ağırlıklandırarak (0-100) puanlayan 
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
                
            # 3. Aerodinamik Güvenlik Marjları (Surge / Stonewall)
            aero_margins = TurbineSelector._calculate_aero_margins(turbine, conditions.get('flow'))
            sm_pct = aero_margins['surge_margin_pct']
            sw_pct = aero_margins['stonewall_margin_pct']

            raw_surge = turbine.get('surge_flow')
            raw_stonewall = turbine.get('stonewall_flow')
            raw_min_f = turbine.get('min_flow_kgs')
            raw_max_f = turbine.get('max_flow_kgs')
            has_valid_bounds = not (
                TurbineSelector._is_placeholder_bounds(raw_surge, raw_stonewall)
                or (
                    raw_min_f is not None
                    and raw_max_f is not None
                    and TurbineSelector._is_placeholder_bounds(raw_min_f, raw_max_f)
                )
            )
            try:
                surge_val = float(raw_surge) if (has_valid_bounds and raw_surge is not None and float(raw_surge) > 0.05) else None
            except (TypeError, ValueError):
                surge_val = None
            try:
                stonewall_val = (
                    float(raw_stonewall)
                    if (has_valid_bounds and raw_stonewall is not None and float(raw_stonewall) > 0.05 and float(raw_stonewall) not in (500.0, 1000.0, 9999.0))
                    else None
                )
            except (TypeError, ValueError):
                stonewall_val = None
            try:
                max_pr_val = float(turbine.get('max_pressure_ratio')) if turbine.get('max_pressure_ratio') is not None else None
            except (TypeError, ValueError):
                max_pr_val = None
            
            # 4. Ağırlıklı Puanlama Algoritması
            score = TurbineSelector._calculate_turbine_score(
                turbine_type=turbine.get('type', 'Industrial'),
                corrected_heat_rate=corr_hr,
                power_margin_pct=power_margin_pct,
                surge_margin_pct=sm_pct,
                stonewall_margin_pct=sw_pct
            )
            
            # 5. Emniyet (API 617 Mins) — marj hesaplanamadiysa "bilinmiyor" (None) doner, sifir varsayilmaz
            if sm_pct is None or sw_pct is None:
                meets_api617 = None
            else:
                meets_api617 = (sm_pct >= EngineSettings.API617_MIN_SURGE_MARGIN and 
                                sw_pct >= EngineSettings.API617_MIN_STONEWALL_MARGIN)
                            
            # 6. Recommendation Objesi Oluştur
            rec = TurbineRecommendation(
                turbine_name=f"{turbine.get('manufacturer', 'Bilinmiyor')} {turbine.get('model', 'Bilinmiyor')}",
                manufacturer=turbine.get('manufacturer', 'Bilinmiyor'),
                model=turbine.get('model', 'Bilinmiyor'),
                type_str=turbine.get('type', 'Industrial'),
                iso_power_kw=iso_power,
                available_power_kw=corr_power,
                site_heat_rate=corr_hr,
                power_margin_percent=power_margin_pct,
                surge_margin_percent=sm_pct,
                stonewall_margin_percent=sw_pct,
                meets_api617_surge=meets_api617,
                selection_score=score,
                efficiency_rating=TurbineSelector._get_efficiency_rating(corr_hr),
                recommendation_level=TurbineSelector._get_recommendation_label(score),
                correction_source=corr_source,
                surge_flow_kgs=surge_val,
                stonewall_flow_kgs=stonewall_val,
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
    def _is_placeholder_bounds(min_val, max_val) -> bool:
        try:
            mn = float(min_val or 0.0)
            mx = float(max_val or 0.0)
        except (TypeError, ValueError):
            return True
        if mx <= 0:
            return True
        return mn == 0.0 and mx in (500.0, 1000.0, 9999.0)

    @staticmethod
    def _calculate_aero_margins(turbine: Dict, op_flow: float) -> Dict[str, float]:
        """API 617 Surge ve Choke oranlarını hesaplar.

        Debi veya surge verisi yoksa (veya placeholder 0/1000/9999 ise) marj hesaplanamaz;
        sifir varsaymak yerine None dondurulur (P1-7).
        """
        surge_flow = turbine.get('surge_flow', 0)
        stonewall_flow = turbine.get('stonewall_flow', 0)
        min_flow = turbine.get('min_flow_kgs')
        max_flow = turbine.get('max_flow_kgs')

        if TurbineSelector._is_placeholder_bounds(surge_flow, stonewall_flow):
            surge_flow = 0
            stonewall_flow = 0
        if min_flow is not None and max_flow is not None:
            if TurbineSelector._is_placeholder_bounds(min_flow, max_flow):
                min_flow = 0
                max_flow = 0
                surge_flow = 0
                stonewall_flow = 0

        # Mikro-ölçek veya geçersiz debi kontrolü
        if surge_flow and surge_flow <= 0.05:
            surge_flow = 0
        if stonewall_flow and stonewall_flow <= 0.05:
            stonewall_flow = 0

        if not op_flow or op_flow <= 0 or not surge_flow or surge_flow <= 0:
            return {'surge_margin_pct': None, 'stonewall_margin_pct': None, 'available': False}

        # Eğer işletme debisi boğulma debisinin (stonewall) aşırı üzerindeyse veri uyumsuzdur
        if stonewall_flow and stonewall_flow > 0 and op_flow > 2.0 * stonewall_flow:
            return {'surge_margin_pct': None, 'stonewall_margin_pct': None, 'available': False}

        surge_margin = ((op_flow - surge_flow) / surge_flow) * 100.0
        # Standart dışı aşırı sapmalarda (örn. > 500%) marjı geçersiz kıl
        if surge_margin > 500.0:
            surge_margin = None

        stonewall_margin = (
            ((stonewall_flow - op_flow) / op_flow * 100.0)
            if (stonewall_flow and stonewall_flow > 0 and stonewall_flow not in (500, 1000, 9999))
            else None
        )

        return {
            'surge_margin_pct': surge_margin, 
            'stonewall_margin_pct': stonewall_margin,
            'available': (surge_margin is not None and stonewall_margin is not None),
        }

    @staticmethod
    def _calculate_turbine_score(turbine_type: str, corrected_heat_rate: float,
                                 power_margin_pct: float, surge_margin_pct: float, 
                                 stonewall_margin_pct: float) -> float:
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
                        
        # 3. SURGE SKORU (marj hesaplanamadiysa notr skor)
        if surge_margin_pct is None:
            surge_score = 60.0
        else:
            sm = max(0.0, surge_margin_pct)
            if sm >= 20.0:
                surge_score = 100.0
            elif sm >= 10.0:
                surge_score = 80.0 + (sm - 10.0) * 2.0
            elif sm > 0:
                surge_score = sm * 8.0
            else:
                surge_score = 0.0
            
        sw = stonewall_margin_pct
        if sw is not None and sw < 5.0:
            stonewall_penalty = (5.0 - sw) * 4.0
            surge_score = max(0.0, surge_score - stonewall_penalty)

        # 4. TİP SKORU
        type_score = EngineSettings.get_turbine_type_score(turbine_type)

        # TOTAL AĞIRLIKLANDIRMA
        total_score = (
            power_score * EngineSettings.SCORE_WEIGHT_POWER +
            eff_score   * EngineSettings.SCORE_WEIGHT_EFFICIENCY +
            surge_score * EngineSettings.SCORE_WEIGHT_SURGE +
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
