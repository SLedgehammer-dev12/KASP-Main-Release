"""
KASP V4.5 Thermo Engine (Facade)
Bu modül eski monolitik (2400+ satırlık) çekirdek sınıfın Facade deseninde
yeniden yazılmış halidir. Arka planda işlemleri şu modüllere devreder:
  - GasMixtureBuilder (mixture.py)
  - ThermodynamicSolver (properties.py)
  - CompressorAerodynamics (aerodynamics.py)
  - TurbineSelector (selection.py)
Arayüz geriye dönük (backward) uyumludur, UI modülleri aynı fonksiyonları aynı argümanlarla çağırır.
"""

import math
import logging
import datetime

# Alt Bileşenler (V4.4 Modular Architecture)
from kasp.core.mixture import GasMixtureBuilder
from kasp.core.contracts import design_range_errors
from kasp.core.properties import THERMO_DATA_LOCK, ThermodynamicSolver, ignored_kij_warning
from kasp.core.aerodynamics import CompressorAerodynamics
from kasp.core.selection import TurbineSelector
from kasp.core.performance_corrections import (
    STANDARD_ASME_PTC10,
    apply_site_corrections,
    optional_speed_rpm,
    site_ambient_pressure_pa,
)
from kasp.core.thermo_design_orchestration import ThermoDesignOrchestrator
from kasp.core.thermo_design_support import (
    apply_fallback_tracking,
    build_design_results_payload,
    build_uncertainty_payload,
    compute_stage_pressure_ratio,
    fuel_not_combustible_warning,
    optimize_stage_pressure_ratios,
    select_design_method_key,
)
from kasp.core.thermo_methods import ThermoMethodSuite
from kasp.core.thermo_support import (
    convert_flow_to_kgs as convert_flow_to_kgs_helper,
    convert_pressure_to_pa as convert_pressure_to_pa_helper,
    convert_result_value as convert_result_value_helper,
    convert_temperature_to_k as convert_temperature_to_k_helper,
    isentropic_exponent as isentropic_exponent_helper,
)

# Eski yardımcılar ve Sabitler
from kasp.core.exceptions import (
    AdvancedThermodynamicError,
    CalculationCancelled,
    InputValidationError,
    UnitConversionError,
)
from kasp.utils.monitoring import PerformanceMonitor
from kasp.core.settings import EngineSettings

from kasp.core.constants import (
    SUPPORTED_GASES, LHV_DATA, MOLAR_MASSES, WATER_PRODUCED,
    R_UNIVERSAL_J_MOL_K, STD_PRESS_PA, NORMAL_TEMP_K, STANDARD_TEMP_K,
    API_617_DRIVER_MARGIN_PCT,
)

# Uncertainty Analysis (Optional)
try:
    from kasp.core.uncertainty import UncertaintyAnalyzer
    UNCERTAINTY_AVAILABLE = True
except ImportError:
    UNCERTAINTY_AVAILABLE = False
    UncertaintyAnalyzer = None

class ThermoEngine:
    """KASP V4.5 — Gelişmiş Termodinamik Motor (Facade Sınıfı)"""

    # Geriye dönük uyumluluk için sınıf değişkenleri
    STD_PRESS_PA = STD_PRESS_PA
    NORMAL_TEMP_K = NORMAL_TEMP_K
    STANDARD_TEMP_K = STANDARD_TEMP_K
    R_UNIVERSAL_J_MOL_K = R_UNIVERSAL_J_MOL_K
    COOLPROP_SAFE_NAMES = list(SUPPORTED_GASES.keys())
    _THERMO_ID_MAP = GasMixtureBuilder.THERMO_ID_MAP
    LHV_DATA = LHV_DATA
    MOLAR_MASSES = MOLAR_MASSES

    def __init__(self):
        self.logger = logging.getLogger(self.__class__.__name__)
        self.performance_monitor = PerformanceMonitor()
        
        # 1. Alt Modüllerin (Sub-systems) İlklendirilmesi
        self.thermo_solver = ThermodynamicSolver(max_cache_size=3000)
        self.method_suite = ThermoMethodSuite(thermo_solver=self.thermo_solver, logger=self.logger)
        self.design_orchestrator = ThermoDesignOrchestrator(
            thermo_solver=self.thermo_solver,
            logger=self.logger,
        )
        
        if UNCERTAINTY_AVAILABLE:
            self.uncertainty_analyzer = UncertaintyAnalyzer()
            self.logger.info("✓ Uncertainty analysis enabled (ASME PTC 10).")
        else:
            self.uncertainty_analyzer = None

        self.logger.info("KASP V4.5 Termodinamik Motoru (Modular Facade) başlatıldı.")

    # -------------------------------------------------------------------------
    # 1. DELEGASYON METOTLARI (Mixture & Properties)
    # -------------------------------------------------------------------------
    def _validate_gas_composition(self, composition):
        """UI testleriyle geriye dönük uyumluluk için GasMixtureBuilder'ı çağırır."""
        return GasMixtureBuilder.validate_and_normalize(composition)
    def _create_gas_object(self, composition, eos_method, custom_kij=None):
        """Gaz objesi oluşturmayı GasMixtureBuilder'a devreder."""
        comp_frac = GasMixtureBuilder.validate_and_normalize(composition)
        if eos_method == 'coolprop':
            return GasMixtureBuilder.build_coolprop_string(comp_frac)
        elif eos_method == 'neqsim':
            return GasMixtureBuilder.build_neqsim_input(comp_frac)
        elif eos_method in ['pr', 'srk', 'aga8', 'gerg2008', 'thermopack', 'ccp', 'dwsim']:
            return GasMixtureBuilder.build_thermo_data(comp_frac, custom_kij=custom_kij)
        else:
            raise ValueError(f"Bilinmeyen EOS metodu: {eos_method}")

    def _get_thermo_properties(self, p_pa, t_k, gas_obj, eos_method):
        """Legacy dictionary bekleyen eski kod kısımları için köprü (Bridge)."""
        state = self.thermo_solver.get_properties(p_pa, t_k, gas_obj, eos_method)
        k_s = isentropic_exponent_helper(state)
        speed_of_sound = state.raw_props.get('speed_of_sound')
        if speed_of_sound is None or not math.isfinite(speed_of_sound) or speed_of_sound <= 0:
            if getattr(state, "speed_of_sound", 0.0) and math.isfinite(state.speed_of_sound) and state.speed_of_sound > 0:
                speed_of_sound = state.speed_of_sound
            else:
                try:
                    if state.density > 0 and p_pa > 0 and k_s > 0:
                        speed_of_sound = math.sqrt(max(k_s * p_pa / state.density, 0.0))
                except Exception:
                    speed_of_sound = None
                if speed_of_sound is None or not math.isfinite(speed_of_sound) or speed_of_sound <= 0:
                    speed_of_sound = math.sqrt(
                        max(1.0, k_s)
                        * (8314.462618 / max(1e-3, state.MW))
                        * max(1.0, state.Z)
                        * max(1.0, t_k)
                    )
        return {
            'H': state.H,
            'S': state.S,
            'Z': state.Z,
            'k': state.k,
            'k_s': k_s,
            'rho': state.density,
            'Cp': state.Cp,
            'Cv': state.Cv,
            'MW': state.MW,
            'M_kg_mol': state.MW / 1000.0,
            'fallback_used': state.raw_props.get('fallback', False),
            'mu': state.raw_props.get('mu', 1.1e-5),
            'a': float(speed_of_sound) if speed_of_sound is not None else 0.0,
            'phase': state.phase,
            # Faz/saglik bilgisi sonuc koprusune tasinir (P0-4)
            'thermo_health': state.raw_props.get('thermo_health', 'HEALTHY'),
            'health_reasons': list(state.raw_props.get('health_reasons', []) or []),
            'fallback': bool(state.raw_props.get('fallback', False)),
            'fallback_layer': state.raw_props.get('fallback_layer'),
            'raw_phase': state.raw_props.get('raw_phase', state.phase),
        }

    def clear_cache(self):
        """Termodinamik ozellik onbellegini temizler (UI 'Onbellegi Temizle' aksiyonu)."""
        solver = self.thermo_solver
        with solver._cache_lock:
            solver._property_cache.clear()
            solver._h_int_cache.clear()
            solver._cache_hits = 0
            solver._cache_misses = 0
        with getattr(solver, "_as_lock", solver._cache_lock):
            solver._package_cache.clear()
        self.logger.info("Termodinamik onbellek temizlendi.")
        return True

    # -------------------------------------------------------------------------
    # 2. BİRİM DÖNÜŞÜM METOTLARI
    # -------------------------------------------------------------------------
    def convert_pressure_to_pa(self, value, unit, ambient_pressure_pa=None, altitude_m=None):
        return convert_pressure_to_pa_helper(value, unit, ambient_pressure_pa=ambient_pressure_pa, altitude_m=altitude_m)

    def convert_temperature_to_k(self, value, unit):
        return convert_temperature_to_k_helper(value, unit)

    def convert_flow_to_kgs(self, value, unit, gas_obj, eos_method):
        return convert_flow_to_kgs_helper(
            value,
            unit,
            gas_obj,
            eos_method,
            thermo_solver=self.thermo_solver,
            logger=self.logger,
            std_press_pa=self.STD_PRESS_PA,
            standard_temp_k=self.STANDARD_TEMP_K,
            normal_temp_k=self.NORMAL_TEMP_K,
        )

    def convert_result_value(
        self,
        value: float,
        from_unit: str,
        to_unit: str,
        quantity_type: str,
        gas_obj=None,
        eos_method=None,
        lhv_kj_kg=None,
    ) -> float:
        return convert_result_value_helper(
            value,
            from_unit,
            to_unit,
            quantity_type,
            gas_obj,
            eos_method,
            lhv_kj_kg,
            thermo_solver=self.thermo_solver,
            logger=self.logger,
            std_press_pa=self.STD_PRESS_PA,
            standard_temp_k=self.STANDARD_TEMP_K,
            normal_temp_k=self.NORMAL_TEMP_K,
        )
    def calculate_fuel_gas_properties(self, composition, source='iso6976'):
        """ISO 6976:2016 standardına uygun gerçek gaz yakıt özellikleri (LHV/HHV, Z0, Wobbe İndeksi).

        Referans Koşulları:
            Ölçüm: 15°C (288.15 K), 101.325 kPa (Standart m³ - Sm³)
            Yanma: 15°C (288.15 K)
        """
        comp_frac = GasMixtureBuilder.validate_and_normalize(composition)

        # 15°C ideal gross / net values in kJ/mol according to ISO 6976:2016 Table 1
        ISO6976_VALUES = {
            'METHANE':        (891.56, 802.62),
            'ETHANE':         (1562.14, 1429.35),
            'PROPANE':        (2221.10, 2044.20),
            'ISOBUTANE':      (2870.58, 2650.88),
            'BUTANE':         (2880.44, 2660.74),
            'ISOPENTANE':     (3531.68, 3270.28),
            'PENTANE':        (3538.60, 3277.20),
            'HEXANE':         (4197.20, 3894.10),
            'HEPTANE':        (4855.80, 4511.00),
            'OCTANE':         (5514.40, 5127.90),
            'NONANE':         (6173.00, 5744.80),
            'DECANE':         (6831.60, 6361.70),
            'HYDROGEN':       (285.83, 241.83),
            'HYDROGENSULFIDE':(561.43, 517.93),
            'NITROGEN':       (0.0, 0.0),
            'CARBONDIOXIDE':  (0.0, 0.0),
            'WATER':          (0.0, 0.0),
            'ARGON':          (0.0, 0.0),
            'HELIUM':         (0.0, 0.0),
            'OXYGEN':         (0.0, 0.0),
            'NEON':           (0.0, 0.0),
            'KRYPTON':        (0.0, 0.0),
            'XENON':          (0.0, 0.0),
            'AIR':            (0.0, 0.0),
        }

        # ISO 6976:2016 Table 2: 15°C için sıkıştırılabilirlik toplamsal faktörleri sqrt(b_i)
        ISO6976_SUMMATION_FACTORS = {
            'METHANE':        0.0447,
            'ETHANE':         0.0922,
            'PROPANE':        0.1338,
            'ISOBUTANE':      0.1764,
            'BUTANE':         0.1871,
            'ISOPENTANE':     0.2280,
            'PENTANE':        0.2510,
            'HEXANE':         0.2950,
            'HEPTANE':        0.3390,
            'OCTANE':         0.3830,
            'NONANE':         0.4270,
            'DECANE':         0.4710,
            'HYDROGEN':       -0.0050,
            'HYDROGENSULFIDE':0.0894,
            'NITROGEN':       0.0173,
            'CARBONDIOXIDE':  0.0748,
            'WATER':          0.0,
            'ARGON':          0.0210,
            'HELIUM':         0.0,
            'OXYGEN':         0.0283,
            'NEON':           0.0,
            'KRYPTON':        0.0,
            'XENON':          0.0,
            'AIR':            0.0197,
        }

        total_lhv_molar = 0.0
        total_hhv_molar = 0.0
        total_mw = 0.0
        sum_sqrt_b = 0.0

        for comp, fraction in comp_frac.items():
            comp_upper = comp.upper()
            mw = MOLAR_MASSES.get(comp_upper, 0.0)
            total_mw += fraction * mw

            hhv_m, lhv_m = ISO6976_VALUES.get(comp_upper, (0.0, 0.0))
            total_hhv_molar += hhv_m * fraction
            total_lhv_molar += lhv_m * fraction

            s_factor = ISO6976_SUMMATION_FACTORS.get(comp_upper, 0.0)
            sum_sqrt_b += fraction * s_factor

        if total_mw <= 0:
            return {
                "lhv_kj_kg": 0.0,
                "hhv_kj_kg": 0.0,
                "lhv_mj_sm3": 0.0,
                "hhv_mj_sm3": 0.0,
                "wobbe_gross_mj_sm3": 0.0,
                "wobbe_net_mj_sm3": 0.0,
                "z_std": 1.0,
                "relative_density": 1.0,
                "mw_g_mol": 0.0,
            }

        avg_molar_mass_kg = total_mw / 1000.0
        lhv_mass = total_lhv_molar / avg_molar_mass_kg
        hhv_mass = total_hhv_molar / avg_molar_mass_kg

        # Gerçek gaz sıkıştırılabilirlik faktörü: Z = 1 - (sum x_i * sqrt(b_i))^2
        z_mix_std = max(0.2, 1.0 - (sum_sqrt_b ** 2))

        # İdeal ve gerçek molar hacim (15°C = 288.15 K, 101.325 kPa)
        # R = 8.314462618 J/(mol*K)
        v_molar_ideal = (8.314462618 * 288.15) / 101325.0
        v_molar_real = z_mix_std * v_molar_ideal

        # Hacimsel Isıl Değerler (MJ/Sm³)
        lhv_vol_mj_sm3 = (total_lhv_molar / (v_molar_real * 1000.0)) if v_molar_real > 0 else 0.0
        hhv_vol_mj_sm3 = (total_hhv_molar / (v_molar_real * 1000.0)) if v_molar_real > 0 else 0.0

        # Bağıl yoğunluk d = (MW_mix / MW_air) * (Z_air / Z_mix)
        mw_air = 28.9626
        z_air = 0.9996
        relative_density = (total_mw / mw_air) * (z_air / z_mix_std) if z_mix_std > 0 else 1.0

        # Wobbe İndeksi (MJ/Sm³)
        sqrt_d = math.sqrt(max(1e-4, relative_density))
        wobbe_gross = hhv_vol_mj_sm3 / sqrt_d
        wobbe_net = lhv_vol_mj_sm3 / sqrt_d

        return {
            "lhv_kj_kg": round(lhv_mass, 2),
            "hhv_kj_kg": round(hhv_mass, 2),
            "lhv_mj_sm3": round(lhv_vol_mj_sm3, 3),
            "hhv_mj_sm3": round(hhv_vol_mj_sm3, 3),
            "wobbe_gross_mj_sm3": round(wobbe_gross, 3),
            "wobbe_net_mj_sm3": round(wobbe_net, 3),
            "z_std": round(z_mix_std, 4),
            "relative_density": round(relative_density, 4),
            "mw_g_mol": round(total_mw, 3),
        }

    def _calculate_heating_values(self, composition, source='kasp', gas_obj=None, eos_method=None):
        comp_frac = GasMixtureBuilder.validate_and_normalize(composition)
        
        # 15°C ideal gross / net values in kJ/mol according to ISO 6976:2016
        ISO6976_VALUES = {
            'METHANE':        (891.56, 802.62),
            'ETHANE':         (1562.14, 1429.35),
            'PROPANE':        (2221.10, 2044.20),
            'ISOBUTANE':      (2870.58, 2650.88),
            'BUTANE':         (2880.44, 2660.74),
            'ISOPENTANE':     (3531.68, 3270.28),
            'PENTANE':        (3538.60, 3277.20),
            'HEXANE':         (4197.20, 3894.10),
            'HEPTANE':        (4855.80, 4511.00),
            'OCTANE':         (5514.40, 5127.90),
            'NONANE':         (6173.00, 5744.80),
            'DECANE':         (6831.60, 6361.70),
            'HYDROGEN':       (285.83, 241.83),
            'HYDROGENSULFIDE':(561.43, 517.93),
            # İnertler yanmaz → 0
            'NITROGEN':       (0.0, 0.0),
            'CARBONDIOXIDE':  (0.0, 0.0),
            'WATER':          (0.0, 0.0),
            'ARGON':          (0.0, 0.0),
            'HELIUM':         (0.0, 0.0),
            'OXYGEN':         (0.0, 0.0),
            'NEON':           (0.0, 0.0),
            'KRYPTON':        (0.0, 0.0),
            'XENON':          (0.0, 0.0),
            'AIR':            (0.0, 0.0),
        }

        total_lhv_energy_kj_per_mole = 0 
        total_hhv_energy_kj_per_mole = 0
        total_molar_mass_mix = 0
        total_water_moles_produced = 0
        
        if source == 'iso6976':
            iso_props = self.calculate_fuel_gas_properties(composition, source='iso6976')
            return iso_props["lhv_kj_kg"], iso_props["hhv_kj_kg"]

        # Diğer kaynaklar (kasp veya thermo)
        for comp, fraction in comp_frac.items():
            comp_upper = comp.upper()
            mw = MOLAR_MASSES.get(comp_upper, 0)
            
            if source == 'thermo':
                try:
                    import thermo
                    from thermo.chemical import Chemical
                    chem_name = comp_upper.lower().capitalize()
                    
                    if chem_name == "Carbondioxide": chem_name = "Carbon dioxide"
                    elif chem_name == "Hydrogensulfide": chem_name = "Hydrogen sulfide"
                    elif chem_name == "Isopentane": chem_name = "Isopentane"
                    elif chem_name == "Isobutane": chem_name = "Isobutane"
                    
                    with THERMO_DATA_LOCK:
                        chem = Chemical(chem_name)
                    if chem.Hc:
                        hhv_kj_kg = abs(chem.Hc) / 1000.0
                        
                        # WATER_PRODUCED is moles of water per mole of fuel. Convert to mass of water per kg of fuel.
                        water_moles_per_mole_fuel = WATER_PRODUCED.get(comp_upper, 0)
                        mw_fuel_kg = mw / 1000.0
                        mass_h2o_per_kg_fuel = (water_moles_per_mole_fuel * 0.018015) / mw_fuel_kg if mw_fuel_kg > 0 else 0
                        
                        lhv_kj_kg = hhv_kj_kg - (mass_h2o_per_kg_fuel * 2441.7)
                        lhv = lhv_kj_kg
                    else:
                        lhv = LHV_DATA.get(comp_upper, 0)
                except Exception as e:
                    self.logger.warning(f"Thermo Hc alinmadi ({comp}): {e}, KASP sabitlerine dönülüyor.")
                    lhv = LHV_DATA.get(comp_upper, 0)
            else:
                lhv = LHV_DATA.get(comp_upper, 0)
            
            total_lhv_energy_kj_per_mole += lhv * (mw/1000.0) * fraction
            total_molar_mass_mix += fraction * mw
            total_water_moles_produced += fraction * WATER_PRODUCED.get(comp_upper, 0)
            
        if total_molar_mass_mix == 0: return 0, 0
        
        avg_molar_mass_kg = total_molar_mass_mix / 1000.0
        lhv_mass_basis = total_lhv_energy_kj_per_mole / avg_molar_mass_kg
        
        mass_h2o_produced = (total_water_moles_produced * MOLAR_MASSES.get('WATER', 18.02)) / total_molar_mass_mix
        hhv_mass_basis = lhv_mass_basis + mass_h2o_produced * 2441.7
        
        return lhv_mass_basis, hhv_mass_basis

    # -------------------------------------------------------------------------
    # 4. ANA TASARIM HESAPLAMA ÇEKİRDEĞİ (Design Performance)
    # -------------------------------------------------------------------------
    def calculate_design_performance_with_mode(self, inputs):
        """
        Wrapper — Mod seçimine göre hesaplama yapar.

        Mode 1 (Hızlı):    calculate_design_performance()       ← inputs['method'] ile seçilen metot
        Mode 2 (Tutarlı):  _calculate_with_consistency()        ← η hedefine iteratif yakınsama

        inputs anahtar değerleri:
            'use_consistency_iteration' : bool  — True → Tutarlılık modu
            'method'                    : str   — Hesaplama metodu (1/2/3)
            'max_consistency_iter'      : int   — Maks. tutarlılık iterasyonu (varsayılan 20)
            'consistency_tolerance'     : float — Yakınsama toleransı % (varsayılan 0.1)
        """
        if inputs.get('use_consistency_iteration', False):
            self.logger.info("🔄 Tutarlılık modu aktif — İteratif hesaplama başlıyor...")
            return self._calculate_with_consistency(inputs)
        else:
            return self.calculate_design_performance(inputs)

    # -------------------------------------------------------------------------
    # 5. TEST VE POLİTROPİK VERİM HESAPLAMA EKRANLARI
    # -------------------------------------------------------------------------
    def calculate_performance_test(self, inputs):
        """Gerçek sahada ölçülen giriş ve çıkış T-P değerlerine göre kompresör performansını inceler."""
        start_time = datetime.datetime.now()
        try:
             # Basic mapping and conversion
             amb_p = inputs.get('ambient_pressure_pa', self.STD_PRESS_PA)
             p_in_pa = self.convert_pressure_to_pa(float(inputs['p_in']), inputs['p_in_unit'], amb_p)
             t_in_k = self.convert_temperature_to_k(float(inputs['t_in']), inputs['t_in_unit'])
             p_out_pa = self.convert_pressure_to_pa(float(inputs['p_out']), inputs['p_out_unit'], amb_p)
             t_out_k = self.convert_temperature_to_k(float(inputs['t_out']), inputs['t_out_unit'])
             
             gas_obj = self._create_gas_object(inputs['gas_comp'], inputs['eos_method'])
             state_in = self.thermo_solver.get_properties(p_in_pa, t_in_k, gas_obj, inputs['eos_method'])
             state_out = self.thermo_solver.get_properties(p_out_pa, t_out_k, gas_obj, inputs['eos_method'])
             
             t_out_isen = CompressorAerodynamics.calculate_isentropic_outlet_temp(
                 state_in, p_out_pa, self.thermo_solver, gas_obj, inputs['eos_method']
             )
             state_isen = self.thermo_solver.get_properties(p_out_pa, t_out_isen, gas_obj, inputs['eos_method'])
             
             actual_head_kj_kg = (state_out.H - state_in.H) / 1000.0
             isen_head_kj_kg = (state_isen.H - state_in.H) / 1000.0
             
             R_sp = R_UNIVERSAL_J_MOL_K / (state_in.MW / 1000.0)
             actual_poly_eff = CompressorAerodynamics.calculate_polytropic_efficiency(
                 state_in, state_out, R_sp,
                 thermo_solver=self.thermo_solver,
                 gas_obj=gas_obj,
                 eos=inputs['eos_method']
             )
             perf_test_warnings = []
             raw_isen_eff = isen_head_kj_kg / actual_head_kj_kg if actual_head_kj_kg > 0 else 0.0
             if isen_head_kj_kg <= 0 or actual_head_kj_kg <= 0 or raw_isen_eff > 1.0 or raw_isen_eff < 0.0:
                 perf_test_warnings.append(
                     f"İzentropik verim fiziksel sınırlar dışında ({raw_isen_eff * 100.0:.1f}%); [0, 100]% aralığına sınırlandırıldı."
                 )
             actual_isen_eff = max(0.0, min(1.0, raw_isen_eff))
             true_poly_head_kj_kg = actual_head_kj_kg * actual_poly_eff
             
             mass_flow_kgs = self.convert_flow_to_kgs(float(inputs['flow']), inputs['flow_unit'], gas_obj, inputs['eos_method'])
             gas_power_kw = mass_flow_kgs * actual_head_kj_kg
             inlet_acmh = (mass_flow_kgs / state_in.density) * 3600.0
             mech_loss_kw = CompressorAerodynamics.calculate_mechanical_loss(inlet_acmh/3600.0, gas_power_kw)
             shaft_power_kw = gas_power_kw + mech_loss_kw
             
             # Status check
             expected_poly_eff = float(inputs.get('design_poly_eff', 0.85))
             dev_poly = ((actual_poly_eff - expected_poly_eff) / expected_poly_eff * 100.0) if expected_poly_eff > 0 else 0.0
             
             # Fallbacks for other deviations
             dev_power = 0; dev_heat_rate = 0; actual_heat_rate = 0; corrected_power = shaft_power_kw
             
             status_obj = self._evaluate_performance_status({
                 'deviation_poly_eff': dev_poly, 'deviation_therm_eff': 0, 
                 'deviation_power': dev_power, 'deviation_heat_rate': dev_heat_rate
             })
             
             return {
                 'actual_poly_eff': min(max(actual_poly_eff, 0.0), 1.0),
                 'expected_poly_eff': expected_poly_eff,
                 'deviation_poly_eff': dev_poly,
                 'actual_isentropic_eff': actual_isen_eff,
                 'actual_power': shaft_power_kw,
                 'expected_power': corrected_power,
                 'deviation_power': dev_power,
                 'actual_heat_rate': actual_heat_rate,
                 'expected_heat_rate': actual_heat_rate,
                 'deviation_heat_rate': dev_heat_rate,
                 'performance_status': status_obj,
                 'actual_therm_eff': 0, 'expected_therm_eff':0, 'deviation_therm_eff':0,
                 'warnings': perf_test_warnings,
             }
        except Exception as e:
             self.logger.error(f"Performans testi hatası: {e}")
             raise

    def evaluate_performance(self, inputs):
        """
        ASME PTC 10 / API 617 standartlarına göre mevcut saha şartları verildiğinde kompresör performansını hesaplar.
        """
        from kasp.core.aerodynamics import (
            clear_calculation_cancel,
            begin_calculation_run,
            end_calculation_run,
            reset_fallback_comparisons,
            set_current_stage,
            get_fallback_comparisons,
        )
        scoped_rid = inputs.get("run_id") if isinstance(inputs, dict) else None
        if scoped_rid:
            begin_calculation_run(scoped_rid)
        else:
            clear_calculation_cancel()
        reset_fallback_comparisons()
        set_current_stage("Performans")
        solver_method = inputs.get("solver_method", "auto")
        self.thermo_solver.begin_run_tracking(solver_method)
        try:
            results = self._run_with_one_eos(
                inputs["gas_comp"], inputs["eos_method"], lambda: self._evaluate_performance_states(inputs)
            )
            results["fallback_comparison"] = get_fallback_comparisons()
            return results
        except Exception as e:
            self.logger.error(f"Performans değerlendirme hatası: {e}")
            raise
        finally:
            if scoped_rid:
                end_calculation_run(scoped_rid)
            self.thermo_solver.end_run_tracking()

    def _run_with_one_eos(self, gas_comp, eos, calculate, custom_kij=None):
        """Run `calculate` with one EOS for all states and name a replaced EOS in the result's warnings.

        Each EOS has its own enthalpy and entropy zero, so when one fails midway everything is recalculated.
        """
        from kasp.core.fallback import EosChain, EosChainBrokenError

        chain = EosChain(
            self.thermo_solver._fallback_tracker, self.thermo_solver, raw_composition=gas_comp, custom_kij=custom_kij
        )
        saved_chain = self.thermo_solver._active_eos_chain
        self.thermo_solver._active_eos_chain = chain
        try:
            while True:
                try:
                    results = calculate()
                except EosChainBrokenError:
                    chain.restart()
                    continue
                if not chain.lock_broken():
                    break
                chain.restart()
        finally:
            self.thermo_solver._active_eos_chain = saved_chain
        used_eos = chain._locked_eos or "ideal_gas"
        results["effective_eos"] = used_eos
        if used_eos != eos:
            results["warnings"].append(
                f"İstenen EOS '{eos}' kullanılamadı; hesaplama '{used_eos}' ile yapıldı."
            )
        return results

    def _evaluate_performance_states(self, inputs):
        p1 = inputs['p1_pa']
        t1 = inputs['t1_k']
        p2 = inputs['p2_pa']
        t2 = inputs['t2_k']
        flow_kgs = inputs['flow_kgs']
        test_speed_rpm = optional_speed_rpm(inputs.get('test_speed_rpm'), 'Test devri')
        design_speed_rpm = optional_speed_rpm(inputs.get('design_speed_rpm'), 'Tasarım devri')
        driver_mode = inputs['driver_mode']
        driver_val = inputs['driver_val']
            
        gas_obj = self._create_gas_object(inputs['gas_comp'], inputs['eos_method'])
        eos = inputs['eos_method']
            
        # 1. Durum Belirleme (Entalpi - Entropi)
        state_in = self.thermo_solver.get_properties(p1, t1, gas_obj, eos)
        state_out_actual = self.thermo_solver.get_properties(p2, t2, gas_obj, eos)
            
        h1 = state_in.H
        s1 = state_in.S
        h2_actual = state_out_actual.H
            
        actual_dh = h2_actual - h1
        if actual_dh <= 0:
            raise ValueError("Hesaplanan entalpi değişimi negatif veya sıfır. Çıkış sıcaklığını (T2) kontrol edin.")
                
        # 2. İzentropik Çıkış Durumu
        t2_s = CompressorAerodynamics.calculate_isentropic_temp_fallback(state_in, p2, self.thermo_solver, gas_obj, eos)
        state_out_isen = self.thermo_solver.get_properties(p2, t2_s, gas_obj, eos)
        h2_isen = state_out_isen.H
            
        isen_dh = h2_isen - h1
            
        # Verim ve Head hesapları (ASME PTC 10 / API 617 Doğrudan oranlama)
        perf_warnings = []
        raw_isen_eff = isen_dh / actual_dh if actual_dh > 0 else 0.0
        if isen_dh <= 0 or actual_dh <= 0 or raw_isen_eff > 1.0 or raw_isen_eff < 0.0:
            perf_warnings.append(
                f"İzentropik verim fiziksel sınırlar dışında ({raw_isen_eff * 100.0:.1f}%); [0, 100]% aralığına sınırlandırıldı."
            )
        isen_eff = max(0.0, min(1.0, raw_isen_eff))
            
        R_sp = R_UNIVERSAL_J_MOL_K / (state_in.MW / 1000.0)
        poly_eff = CompressorAerodynamics.calculate_polytropic_efficiency(
            state_in, state_out_actual, R_sp,
            thermo_solver=self.thermo_solver,
            gas_obj=gas_obj,
            eos=eos
        )
        poly_eff = max(0.0, min(1.0, poly_eff))
        poly_head_j_kg = poly_eff * actual_dh
            
        # 3. Güç Hesapları
        gas_power_w = actual_dh * flow_kgs
        gas_power_kw = gas_power_w / 1000.0
            
        inlet_acmh = (flow_kgs / state_in.density) * 3600.0
        mech_loss_kw = CompressorAerodynamics.calculate_mechanical_loss(inlet_acmh / 3600.0, gas_power_kw)
            
        shaft_power_kw = gas_power_kw + mech_loss_kw
        motor_power_kw = self._driver_power_kw(gas_power_kw, shaft_power_kw, inputs)
            
        # 4. Sürücü (Türbin/Yakıt) Hesapları
        fuel_composition = inputs.get('fuel_gas_comp') or inputs['gas_comp']
        lhv_kj_kg, hhv_kj_kg = self._calculate_heating_values(
            fuel_composition, 
            source=inputs.get('lhv_source', 'kasp'),
            gas_obj=gas_obj,
            eos_method=eos
        )
        fuel_warning = fuel_not_combustible_warning(lhv_kj_kg)
        turb_eff = 0.0
        fuel_kw = 0.0
        fuel_cons_kg_h = None if fuel_warning else 0.0
            
        if driver_mode == 'turb_eff':
            raw_turb_eff = driver_val / 100.0
            if raw_turb_eff > 1.0 or raw_turb_eff < 0.0:
                perf_warnings.append(
                    f"Türbin verimi fiziksel sınırlar dışında ({raw_turb_eff * 100.0:.1f}%); [0, 100]% aralığına sınırlandırıldı."
                )
            turb_eff = max(0.0, min(1.0, raw_turb_eff))
            if fuel_warning:
                perf_warnings.append(fuel_warning)
            if turb_eff > 0:
                fuel_kw = motor_power_kw / turb_eff
                if not fuel_warning:
                    fuel_cons_kg_h = (fuel_kw * 3600.0) / lhv_kj_kg
        else:
            fuel_cons_kg_h = max(0.0, float(driver_val))
            if fuel_cons_kg_h > 0:
                if fuel_warning and not inputs.get('fuel_gas_comp'):
                    lhv_kj_kg = 50000.0  # Dış yakıt gazı belirtilmemişse varsayılan (Metan'a yakın)
                    fuel_warning = None
                    perf_warnings.append(
                        "Proses gazı yakıt olarak kullanılamaz; dış yakıt gazı alt ısıl değeri 50000 kJ/kg varsayıldı."
                    )
                if lhv_kj_kg > 0:
                    if fuel_warning:
                        perf_warnings.append(
                            f"Yakıt gazının alt ısıl değeri {lhv_kj_kg:.0f} kJ/kg, ön kontrol sınırının "
                            f"({EngineSettings.MIN_FUEL_LHV_KJ_KG:.0f} kJ/kg) altında; türbin verimi ölçülen yakıt "
                            "debisinden hesaplandı, yakıt bileşimini kontrol edin."
                        )
                    fuel_kw = (fuel_cons_kg_h * lhv_kj_kg) / 3600.0
                    raw_turb_eff = motor_power_kw / fuel_kw if fuel_kw > 0 else 0.0
                    if raw_turb_eff > 1.0 or raw_turb_eff < 0.0:
                        perf_warnings.append(
                            f"Hesaplanan türbin verimi fiziksel sınırlar dışında ({raw_turb_eff * 100.0:.1f}%); [0, 100]% aralığına sınırlandırıldı."
                        )
                    turb_eff = max(0.0, min(1.0, raw_turb_eff))
                else:
                    turb_eff = None
                    perf_warnings.append(
                        f"Türbin verimi hesaplanamadı: girilen yakıt gazının alt ısıl değeri {lhv_kj_kg:.0f} kJ/kg."
                    )

        actual_heat_rate = fuel_kw * 3600.0 / max(motor_power_kw, 1e-9)
        # Ortam düzeltmesi yalnızca türbine uygulanır; kompresörün çektiği güç ortam havasına bağlı değildir.
        site_inputs = inputs.get("site_correction_inputs") or {}
        corrected = apply_site_corrections(motor_power_kw, actual_heat_rate, site_inputs)
        corrected_shaft = apply_site_corrections(
            shaft_power_kw, actual_heat_rate, {**site_inputs, "standard": STANDARD_ASME_PTC10}
        )
        turbine_corrected = corrected["correction_factors"]["standard"] != STANDARD_ASME_PTC10

        results = {
            'poly_eff': poly_eff * 100.0,
            'isen_eff': isen_eff * 100.0,
            'poly_head_kj_kg': poly_head_j_kg / 1000.0,
            'gas_power_kw': gas_power_kw,
            'shaft_power_kw': shaft_power_kw,
            'flow_kgs': flow_kgs,
            'inlet_density_kgm3': state_in.density,
            'test_speed_rpm': test_speed_rpm,
            'design_speed_rpm': design_speed_rpm,
            'motor_power_kw': motor_power_kw,
            'turb_eff': turb_eff * 100.0 if turb_eff is not None else None,
            'fuel_cons_kg_h': fuel_cons_kg_h,
            'actual_heat_rate': actual_heat_rate if turb_eff is not None else None,
            'corrected_power_kw': corrected_shaft["corrected_power_kw"],
            'corrected_driver_power_kw': corrected["corrected_power_kw"] if turbine_corrected else None,
            'corrected_heat_rate': corrected["corrected_heat_rate_kj_kwh"] if turb_eff is not None else None,
            'correction_factors': corrected["correction_factors"],
            'fuel_gas_properties': self.calculate_fuel_gas_properties(fuel_composition),
            'warnings': perf_warnings,
        }
        self._set_uncertainty(results, poly_eff, p1, t1, p2, t2, inputs['gas_comp'], eos)
        if hasattr(self.thermo_solver, "_fallback_tracker"):
            nonconv = self.thermo_solver._fallback_tracker.solver_nonconverged_info()
            if nonconv:
                details = ", ".join(f"{k} (artık={v:.2f} J/kg·K)" for k, v in nonconv.items())
                results.setdefault("warnings", []).append(
                    f"İzentropik kök çözücü tolerans içinde yakınsamadı: {details}."
                )
        return results

    def calculate_polytropic_efficiency(self, p1_pa, t1_k, p2_pa, t2_k, gas_comp, eos_method):
        """Basit poli verim hesaplayıcı (UI'da bazı alt panellerde doğrudan çağırılır)"""
        try:
            gas_obj = self._create_gas_object(gas_comp, eos_method)
            state_in = self.thermo_solver.get_properties(p1_pa, t1_k, gas_obj, eos_method)
            state_out = self.thermo_solver.get_properties(p2_pa, t2_k, gas_obj, eos_method)
            R_sp = R_UNIVERSAL_J_MOL_K / (state_in.MW / 1000.0)
            return CompressorAerodynamics.calculate_polytropic_efficiency(
                state_in,
                state_out,
                R_sp,
                thermo_solver=self.thermo_solver,
                gas_obj=gas_obj,
                eos=eos_method,
            )
        except Exception as e:
            self.logger.warning(f"Bağımsız politropik verim hesabı hatası: {e}")
            return 0.0

    # -------------------------------------------------------------------------
    # 6. TÜRBİN SEÇİMİ VE ANALİZ METOTLARI
    # -------------------------------------------------------------------------
    def select_units(self, required_power_kw, site_conditions, all_turbines_data, limit=5):
        """TurbineSelector modülüne delegasyon yapar."""
        recommendations = TurbineSelector.select_units(
            required_power_kw, site_conditions, all_turbines_data, limit
        )
        
        return recommendations

    def analyze_operating_envelope(self, compressor_data, operating_conditions):
        try:
            if not compressor_data or not isinstance(compressor_data, dict):
                compressor_data = {}
            if not operating_conditions or not isinstance(operating_conditions, dict):
                operating_conditions = {}

            surge_flow = float(compressor_data.get('surge_flow') or 0.0)
            stonewall_flow = float(compressor_data.get('stonewall_flow') or 0.0)
            op_flow = float(operating_conditions.get('flow') or 0.0)

            # Check placeholder bounds
            if surge_flow in (0.0, 500.0, 1000.0, 9999.0) or surge_flow <= 0.05:
                surge_flow = 0.0
            if stonewall_flow in (0.0, 500.0, 1000.0, 9999.0) or stonewall_flow <= 0.05:
                stonewall_flow = 0.0

            if op_flow <= 0 or (surge_flow <= 0 and stonewall_flow <= 0):
                return {
                    'surge_distance_percent': None,
                    'stonewall_distance_percent': None,
                    'safe_operating_margin': None,
                    'operating_region': 'UNKNOWN',
                    'recommendations': ["ℹ️ Surge/stonewall eğrisi verisi mevcut değil"],
                }

            surge_dist = ((op_flow - surge_flow) / surge_flow * 100.0) if surge_flow > 0 else None
            sw_dist = ((stonewall_flow - op_flow) / op_flow * 100.0) if stonewall_flow > 0 else None

            region = 'SAFE'
            if (surge_dist is not None and surge_dist < 10.0) or (sw_dist is not None and sw_dist < 5.0):
                region = 'CRITICAL'
            elif (surge_dist is not None and surge_dist < 15.0) or (sw_dist is not None and sw_dist < 8.0):
                region = 'WARNING'

            recs = []
            if surge_dist is not None and surge_dist < 10.0:
                recs.append("🚨 SURGE RİSKİ - Debiyi artırın")
            if sw_dist is not None and sw_dist < 5.0:
                recs.append("🚨 STONEWALL RİSKİ - Debiyi düşürün")
            if not recs:
                recs.append("✅ Güvenli çalışma bölgesi")

            available_margins = [m for m in (surge_dist, sw_dist) if m is not None]
            return {
                'surge_distance_percent': surge_dist,
                'stonewall_distance_percent': sw_dist,
                'safe_operating_margin': min(available_margins) if available_margins else None,
                'operating_region': region,
                'recommendations': recs
            }
        except Exception as e:
            return {'error': str(e)}

    def generate_summary_report(self, inputs, results, selected_units):
        try:
             inp = inputs if (inputs and isinstance(inputs, dict)) else {}
             res = results if (results and isinstance(results, dict)) else {}
             units = selected_units if selected_units else []

             def _norm_eff(val_raw, default_pct):
                 try:
                     val = float(val_raw) if val_raw is not None else float(default_pct)
                 except (TypeError, ValueError):
                     val = float(default_pct)
                 return val / 100.0 if val > 1.0 else val

             return {
                 'project_name': inp.get('project_name', 'Bilinmiyor'),
                 'calculation_date': datetime.datetime.now().isoformat(),
                 'basic_parameters': {
                     'num_units': inp.get('num_units', 1),
                     'compression_ratio': res.get('compression_ratio', 1.0),
                     'power_per_unit': res.get('power_unit_kw', 0),
                     'total_power': res.get('power_unit_total_kw', 0),
                     'outlet_temperature': res.get('t_out', 0)
                 },
                 'efficiency_metrics': {
                     'poly_efficiency': _norm_eff(inp.get('poly_eff'), 85),
                     'actual_poly_efficiency': res.get('actual_poly_efficiency', 0),
                     'thermal_efficiency': _norm_eff(inp.get('therm_eff'), 35),
                     'heat_rate': res.get('heat_rate', 0)
                 },
                 'recommended_turbines': [
                     {
                         'rank': i + 1,
                         'turbine': getattr(u, 'turbine_name', u.get('turbine_name', str(u)) if isinstance(u, dict) else str(u)),
                         'power': getattr(u, 'available_power_kw', u.get('available_power_kw', 0) if isinstance(u, dict) else 0),
                         'efficiency': getattr(u, 'efficiency_rating', u.get('efficiency_rating', '') if isinstance(u, dict) else ''),
                         'score': getattr(u, 'selection_score', u.get('selection_score', 0) if isinstance(u, dict) else 0)
                     } for i, u in enumerate(units[:3])
                 ] if units else [],
                 'system_performance': self.performance_monitor.get_statistics()
             }
        except Exception as e:
             self.logger.error(f"Rapor oluşturma hatası: {e}")
             return {}

    def _evaluate_performance_status(self, deviations):
        if not deviations or not isinstance(deviations, dict):
            return {'status': 'UNKNOWN', 'color': 'gray', 'description': 'Bilinmiyor', 'recommendation': 'Sapma verisi yok.'}

        try:
            dev_poly = float(deviations.get('deviation_poly_eff', 0.0) or 0.0)
            dev_therm = float(deviations.get('deviation_therm_eff', 0.0) or 0.0)
            dev_hr = float(deviations.get('deviation_heat_rate', 0.0) or 0.0)
            dev_pwr = float(deviations.get('deviation_power', 0.0) or 0.0)
        except (TypeError, ValueError):
            dev_poly, dev_therm, dev_hr, dev_pwr = 0.0, 0.0, 0.0, 0.0

        max_dev = max(abs(dev_poly), abs(dev_therm), abs(dev_hr), abs(dev_pwr))
                      
        if max_dev <= 2.0:
            return {'status': 'EXCELLENT', 'color': 'green', 'description': 'İdeal', 'recommendation': 'Müdahale gerekmez.'}
        elif max_dev <= 5.0:
            return {'status': 'GOOD', 'color': 'blue', 'description': 'İyi', 'recommendation': 'Gözlemleyin.'}
        elif max_dev <= 10.0:
            return {'status': 'ACCEPTABLE', 'color': 'orange', 'description': 'Kabul edilebilir', 'recommendation': 'Bakım planlayın.'}
        else:
            return {'status': 'POOR', 'color': 'red', 'description': 'Düşük', 'recommendation': 'Acil bakım.'}

    def _method_average_properties(self, p_in, t_in, p_out, poly_eff, gas_obj, eos, max_iter=100, tolerance=0.01):
        return self.method_suite.method_average_properties(
            p_in,
            t_in,
            p_out,
            poly_eff,
            gas_obj,
            eos,
            max_iter=max_iter,
            tolerance=tolerance,
        )

    def _method_endpoint(self, p_in, t_in, p_out, poly_eff, gas_obj, eos, max_iter=100, tolerance=0.01):
        return self.method_suite.method_endpoint(
            p_in,
            t_in,
            p_out,
            poly_eff,
            gas_obj,
            eos,
            max_iter=max_iter,
            tolerance=tolerance,
        )

    def _method_incremental_pressure(self, p_in, t_in, p_out, poly_eff, gas_obj, eos, step_count=10):
        return self.method_suite.method_incremental_pressure(
            p_in,
            t_in,
            p_out,
            poly_eff,
            gas_obj,
            eos,
            step_count=step_count,
        )

    def _method_direct_hs(self, p_in, t_in, p_out, poly_eff, gas_obj, eos):
        return self.method_suite.method_direct_hs(
            p_in,
            t_in,
            p_out,
            poly_eff,
            gas_obj,
            eos,
        )

    def _find_isentropic_temperature(self, p_in, t_in, p_out, S_target, gas_obj, eos, state_in):
        return self.method_suite.find_isentropic_temperature(
            p_in,
            t_in,
            p_out,
            S_target,
            gas_obj,
            eos,
            state_in,
        )

    def _prepare_design_context(self, inputs):
        range_errors = design_range_errors(inputs)
        if range_errors:
            raise InputValidationError("; ".join(error["message"] for error in range_errors))
        ambient_pressure_pa = site_ambient_pressure_pa(inputs)
        p_in_pa = self.convert_pressure_to_pa(float(inputs["p_in"]), inputs["p_in_unit"], ambient_pressure_pa=ambient_pressure_pa)
        t_in_k = self.convert_temperature_to_k(float(inputs["t_in"]), inputs["t_in_unit"])
        p_out_pa = self.convert_pressure_to_pa(float(inputs["p_out"]), inputs["p_out_unit"], ambient_pressure_pa=ambient_pressure_pa)

        if p_out_pa <= p_in_pa:
            raise InputValidationError(f"Cikis basinci ({p_out_pa/1e5:.2f} bar) giristen kucuk/esit olamaz.")

        eos = inputs.get("eos_method") or inputs.get("eos") or "coolprop"
        raw_gas_comp = inputs.get("gas_comp") or inputs.get("gas_composition") or {}
        if raw_gas_comp:
            canonical = GasMixtureBuilder._canonicalize_composition(raw_gas_comp)
            gas_comp = GasMixtureBuilder._normalize_percentages(canonical)
            inputs["gas_comp"] = gas_comp
        else:
            gas_comp = raw_gas_comp
        custom_kij = inputs.get("custom_kij") if isinstance(inputs.get("custom_kij"), dict) else None
        if custom_kij:
            gas_obj = self._create_gas_object(gas_comp, eos, custom_kij=custom_kij)
        else:
            gas_obj = self._create_gas_object(gas_comp, eos)
        total_mass_flow_kgs = self.convert_flow_to_kgs(
            float(inputs["flow"]),
            inputs["flow_unit"],
            gas_obj,
            eos,
        )

        # Akilli EOS fallback zinciri olustur
        from kasp.core.fallback import EosChain
        eos_chain = EosChain(
            self.thermo_solver._fallback_tracker,
            self.thermo_solver,
            raw_composition=gas_comp,
            custom_kij=custom_kij,
        )

        from kasp.core.thermo_design_support import canonical_design_method_label

        num_units = max(1, int(inputs.get("num_units", 1)))
        mass_flow_per_unit = total_mass_flow_kgs / num_units
        raw_method = inputs.get("method") or inputs.get("calc_method") or "Metot 1: Ortalama Ozellikler"
        method = canonical_design_method_label(raw_method, default="Metot 1: Ortalama Ozellikler")
        method_key = select_design_method_key(method)
        num_stages = max(1, int(inputs.get("num_stages", 1)))
        poly_eff_input = float(inputs.get("poly_eff", 85.0)) / 100.0
        # Compression methods work between 10 % and 99 %.
        poly_eff_tgt = max(0.10, min(0.99, poly_eff_input))
        input_warnings = []
        if poly_eff_tgt != poly_eff_input:
            input_warnings.append(
                f"Politropik verim %{poly_eff_input * 100.0:g} girildi; hesap yöntemi sınırı nedeniyle "
                f"%{poly_eff_tgt * 100.0:g} ile hesaplandı."
            )

        intercooler_dp = float(inputs.get("intercooler_dp_pct", 0.0)) / 100.0
        # The intercooler field is labelled °C everywhere, so it never follows the inlet unit.
        ic_t_k = self.convert_temperature_to_k(
            float(inputs.get("intercooler_t", 40.0)), inputs.get("intercooler_t_unit") or "°C"
        )
        pressure_ratio_total = p_out_pa / p_in_pa

        requested_max_iter = int(inputs.get("method_max_iter", 100))
        max_iter = self._limit_design_method_iterations(inputs, eos, requested_max_iter)

        return {
            "p_in_pa": p_in_pa,
            "t_in_k": t_in_k,
            "p_out_pa": p_out_pa,
            "eos": eos,
            "gas_obj": gas_obj,
            "gas_comp": gas_comp,
            "eos_chain": eos_chain,
            "total_mass_flow_kgs": total_mass_flow_kgs,
            "num_units": num_units,
            "mass_flow_per_unit": mass_flow_per_unit,
            "method": method,
            "method_key": method_key,
            "num_stages": num_stages,
            "poly_eff_tgt": poly_eff_tgt,
            "input_warnings": input_warnings,
            "intercooler_dp": intercooler_dp,
            "ic_t_k": ic_t_k,
            "pressure_ratio_total": pressure_ratio_total,
            "stage_pr": compute_stage_pressure_ratio(
                pressure_ratio_total,
                intercooler_dp,
                num_stages,
            ),
            "stage_ratios": (
                optimize_stage_pressure_ratios(
                    p_in_pa=p_in_pa,
                    p_out_pa=p_out_pa,
                    num_stages=num_stages,
                    intercooler_dp=intercooler_dp,
                    t_in_k=t_in_k,
                    ic_t_k=ic_t_k,
                )
                if num_stages > 1 and (
                    inputs.get("stage_pr_mode") == "equal_work"
                    or inputs.get("equal_work_distribution", False)
                    or (abs(t_in_k - ic_t_k) > 1.0 and inputs.get("optimize_stages", False))
                )
                else None
            ),
            "max_iter": max_iter,
            "tolerance": float(inputs.get("method_tolerance", 0.01)),
            "step_count": max(2, int(inputs.get("incremental_steps", 10))),
        }

    def _limit_design_method_iterations(self, inputs, eos, requested_max_iter):
        if eos != "coolprop":
            return requested_max_iter

        if inputs.get("bypass_complex_cap", False):
            return requested_max_iter

        gas_comp = inputs.get("gas_comp") or {}
        active_components = sum(1 for value in gas_comp.values() if float(value or 0.0) > 1e-9)
        if active_components < 8:
            return requested_max_iter

        try:
            from kasp.config_manager import get_config_manager
            from kasp.core.settings import EngineSettings
            config = get_config_manager()
            fallback_cap = getattr(EngineSettings, "DEFAULT_COOLPROP_COMPLEX_MAX_ITER", 10)
            max_complex_iter = int(config.get("coolprop.max_complex_iter", fallback_cap))
        except Exception:
            max_complex_iter = 10

        capped_iter = min(requested_max_iter, max_complex_iter)
        if capped_iter < requested_max_iter:
            self.logger.warning(
                "Kompleks CoolProp karisimi icin metot iterasyonu %s -> %s ile sinirlandi.",
                requested_max_iter,
                capped_iter,
            )
        return capped_iter

    def _add_fuel_standard_density(self, results, fuel_composition, eos):
        saved_chain = self.thermo_solver._active_eos_chain
        try:
            self.thermo_solver._active_eos_chain = None
            fuel_gas_obj = self._create_gas_object(fuel_composition, eos)
            fuel_state_std = self.thermo_solver.get_properties(
                self.STD_PRESS_PA,
                self.STANDARD_TEMP_K,
                fuel_gas_obj,
                eos,
            )
            results["fuel_gas_density_std"] = fuel_state_std.density
        except Exception as error:
            self.logger.debug(f"Fuel standard density hesaplanamadi: {error}")
            results["fuel_gas_density_std"] = None
        finally:
            self.thermo_solver._active_eos_chain = saved_chain

    def _measured_efficiency_uncertainty(self, poly_eff, p1_pa, t1_k, p2_pa, t2_k, gas_comp, eos):
        """Uncertainty of the polytropic efficiency found from measured P1, T1, P2 and T2 (single section)."""
        gas_obj = self._create_gas_object(gas_comp, eos)
        beyond_full = []

        def measured_efficiency(m):
            state_in = self.thermo_solver.get_properties(m["p_in"], m["t_in"], gas_obj, eos)
            state_out = self.thermo_solver.get_properties(m["p_out"], m["t_out"], gas_obj, eos)
            eta = CompressorAerodynamics.calculate_polytropic_efficiency(
                state_in, state_out, R_UNIVERSAL_J_MOL_K / (state_in.MW / 1000.0),
                thermo_solver=self.thermo_solver, gas_obj=gas_obj, eos=eos,
            )
            if eta >= 1.0:
                beyond_full.append(eta)
            if not 0.0 < eta < 1.0:  # 0 and 1 are error and clamp values; they would hide the sensitivity
                raise ValueError("politropik verim fiziksel sınırların dışında")
            return eta

        analysis = self.uncertainty_analyzer.analyze_uncertainty(
            {"p_in": p1_pa, "t_in": t1_k, "p_out": p2_pa, "t_out": t2_k},
            {
                "p_in": "pressure_transducer_high",
                "t_in": "temperature_rtd_pt100",
                "p_out": "pressure_transducer_high",
                "t_out": "temperature_rtd_pt100",
            },
            measured_efficiency,
        )
        if beyond_full:
            raise ValueError("bir ölçüm kendi belirsizliği kadar değişince politropik verim %100'ü aşıyor")
        if analysis["sensitivity_failures"]:
            raise ValueError("duyarlılığı bulunamayan ölçümler: " + ", ".join(analysis["sensitivity_failures"]))
        return build_uncertainty_payload(analysis, poly_eff)

    def _set_uncertainty(self, results, *measurements):
        """Store the efficiency uncertainty, or None and a visible warning when it cannot be found."""
        results["uncertainty"] = None
        results.pop("uncertainty_unavailable_reason", None)
        if not self.uncertainty_analyzer:
            results["uncertainty_unavailable_reason"] = "belirsizlik modülü yüklenemedi"
            return
        try:
            results["uncertainty"] = self._measured_efficiency_uncertainty(*measurements)
        except Exception as error:
            self.logger.warning(f"Belirsizlik modulu basarisiz: {error}")
            results["uncertainty_unavailable_reason"] = str(error)
            results.setdefault("warnings", []).append(f"Politropik verim belirsizliği hesaplanamadı: {error}")

    def _add_uncertainty_result(self, results, inputs, context, eos):
        """The efficiency is a design input, so this is the uncertainty of a test that would measure it."""
        results["uncertainty"] = None
        if not inputs.get("enable_uncertainty", False):
            results["uncertainty_unavailable_reason"] = "bu hesapta istenmedi"
            return
        if context["num_stages"] > 1:
            reason = "ölçülen verim yalnızca tek kesit için tanımlıdır, kademeler ayrı değerlendirilmelidir"
            results["uncertainty_unavailable_reason"] = reason
            results.setdefault("warnings", []).append(f"Belirsizlik hesaplanmadı: {reason}.")
            return
        self._set_uncertainty(
            results, results["actual_poly_efficiency"], context["p_in_pa"], context["t_in_k"],
            context["p_out_pa"], results["t_out"] + 273.15, inputs["gas_comp"], eos,
        )

    def _calculate_design_energy_context(self, inputs, context, stage_loop):
        final_t_out_k = stage_loop["final_t_out_k"]
        total_stage_gas_power_kw = stage_loop["total_stage_gas_power_kw"]
        total_poly_head_kj_kg = stage_loop["total_poly_head_kj_kg"]
        staged_results = stage_loop["staged_results"]

        eos_chain = context.get("eos_chain")
        if eos_chain is not None and context.get("gas_comp"):
            eos_chain.update_composition(context["gas_comp"])

        state_inlet = self.thermo_solver.get_properties(
            context["p_in_pa"],
            context["t_in_k"],
            context["gas_obj"],
            context["eos"],
        )
        inlet_acmh = (
            (context["mass_flow_per_unit"] / state_inlet.density) * 3600.0
            if state_inlet.density > 0
            else 0.0
        )

        mech_loss_kw = CompressorAerodynamics.calculate_mechanical_loss(
            inlet_acmh / 3600.0,
            total_stage_gas_power_kw,
        )
        total_shaft_kw = total_stage_gas_power_kw + mech_loss_kw

        motor_kw = self._driver_power_kw(total_stage_gas_power_kw, total_shaft_kw, inputs)
        unit_kw = motor_kw * (1.0 + API_617_DRIVER_MARGIN_PCT / 100.0)

        fuel_composition = inputs.get("fuel_gas_comp") or inputs.get("gas_comp") or inputs.get("gas_composition") or {}
        saved_chain = self.thermo_solver._active_eos_chain
        try:
            self.thermo_solver._active_eos_chain = None
            fuel_gas_obj = self._create_gas_object(fuel_composition, context.get("eos", "pr"))
            lhv, hhv = self._calculate_heating_values(
                fuel_composition,
                source=inputs.get("lhv_source", "kasp"),
                gas_obj=fuel_gas_obj,
                eos_method=context.get("eos", "pr")
            )
        finally:
            self.thermo_solver._active_eos_chain = saved_chain
        try:
            therm_raw = float(inputs.get("therm_eff", EngineSettings.DEFAULT_THERMAL_EFFICIENCY_PCT) or EngineSettings.DEFAULT_THERMAL_EFFICIENCY_PCT)
        except (TypeError, ValueError):
            therm_raw = float(EngineSettings.DEFAULT_THERMAL_EFFICIENCY_PCT)
        therm_eff = therm_raw / 100.0 if therm_raw > 1.0 else therm_raw

        fuel_kw = motor_kw / therm_eff if therm_eff > 0 else 0.0
        heat_rate = (fuel_kw * 3600.0) / motor_kw if motor_kw > 0 else 0.0
        fuel_warning = fuel_not_combustible_warning(lhv)
        fuel_kgh = None if fuel_warning else (fuel_kw * 3600.0) / lhv

        inlet_props = self._get_thermo_properties(
            context["p_in_pa"],
            context["t_in_k"],
            context["gas_obj"],
            context["eos"],
        )

        final_gas_obj = stage_loop.get("final_gas_obj", context["gas_obj"])
        final_gas_comp = stage_loop.get("final_gas_comp")
        if eos_chain is not None and final_gas_comp:
            eos_chain.update_composition(final_gas_comp)
        outlet_props = self._get_thermo_properties(
            context["p_out_pa"],
            final_t_out_k,
            final_gas_obj,
            context["eos"],
        )
        for props, is_gas in (
            (inlet_props, stage_loop.get("inlet_is_gas")),
            (outlet_props, stage_loop.get("outlet_is_gas")),
        ):
            if is_gas is False and props["phase"] not in ("two-phase", "liquid"):
                props["phase"] = "two-phase"
                props["thermo_health"] = "CRITICAL"
                props["health_reasons"].append("Faz kontrolü (Peng-Robinson) sıvı gösteriyor")

        return {
            "final_t_out_k": final_t_out_k,
            "total_stage_gas_power_kw": total_stage_gas_power_kw,
            "total_poly_head_kj_kg": total_poly_head_kj_kg,
            "staged_results": staged_results,
            "inlet_acmh": inlet_acmh,
            "mech_loss_kw": mech_loss_kw,
            "total_shaft_kw": total_shaft_kw,
            "motor_kw": motor_kw,
            "unit_kw": unit_kw,
            "fuel_composition": fuel_composition,
            "fuel_kgh": fuel_kgh,
            "fuel_warning": fuel_warning,
            "heat_rate": heat_rate,
            "driver_thermal_efficiency_pct": round(therm_eff * 100.0, 2) if therm_eff > 0 else None,
            "lhv": lhv,
            "hhv": hhv,
            "inlet_properties": inlet_props,
            "outlet_properties": outlet_props,
        }

    @staticmethod
    def _driver_power_kw(gas_kw, shaft_kw, inputs):
        """Driver power for one unit; shaft_kw already contains the bearing and seal losses."""
        mech_eff_raw = float(inputs.get("mech_eff", EngineSettings.DEFAULT_MECHANICAL_EFFICIENCY_PCT))
        mech_eff = mech_eff_raw / 100.0 if mech_eff_raw > 1.0 else mech_eff_raw
        if not 0 < mech_eff <= 1.0:
            raise ValueError("Mekanik verim 0'dan büyük ve en fazla %100 olmalıdır.")

        trans_eff_raw = inputs.get("transmission_eff", inputs.get("gearbox_eff"))
        if trans_eff_raw is not None:
            trans_eff = float(trans_eff_raw)
            trans_eff = trans_eff / 100.0 if trans_eff > 1.0 else trans_eff
            return shaft_kw / max(0.50, min(1.0, trans_eff))
        # Avoid double-counting mechanical bearing/seal losses already included in shaft_kw.
        return max(shaft_kw, gas_kw / mech_eff)

    def calculate_design_performance(self, inputs):
        start_time = datetime.datetime.now()
        from kasp.core.aerodynamics import (
            clear_calculation_cancel,
            begin_calculation_run,
            end_calculation_run,
            reset_fallback_comparisons,
            get_fallback_comparisons,
        )
        scoped_rid = inputs.get("run_id") if isinstance(inputs, dict) else None
        if scoped_rid:
            begin_calculation_run(scoped_rid)
        else:
            clear_calculation_cancel()
        reset_fallback_comparisons()
        try:
            fallback_tracking = None
            solver_method = inputs.get("solver_method", "auto")
            self.thermo_solver.begin_run_tracking(solver_method)
            try:
                context = self._prepare_design_context(inputs)

                self.logger.info(
                    f"Hesaplama basliyor | Metot: {context['method']} | "
                    f"PR={context['pressure_ratio_total']:.2f} | "
                    f"Kademe={context['num_stages']} | EOS={context['eos']}"
                )

                stage_loop = self.design_orchestrator.run_stage_loop(
                    p_in_pa=context["p_in_pa"],
                    t_in_k=context["t_in_k"],
                    p_out_pa=context["p_out_pa"],
                    stage_pr=context["stage_pr"],
                    num_stages=context["num_stages"],
                    intercooler_dp=context["intercooler_dp"],
                    ic_t_k=context["ic_t_k"],
                    method_key=context["method_key"],
                    poly_eff_tgt=context["poly_eff_tgt"],
                    gas_obj=context["gas_obj"],
                    eos=context["eos"],
                    max_iter=context["max_iter"],
                    tolerance=context["tolerance"],
                    step_count=context["step_count"],
                    mass_flow_per_unit=context["mass_flow_per_unit"],
                    eos_chain=context.get("eos_chain"),
                    method_average_fn=self.method_suite.method_average_properties,
                    method_endpoint_fn=self.method_suite.method_endpoint,
                    method_incremental_fn=self.method_suite.method_incremental_pressure,
                    method_direct_hs_fn=self.method_suite.method_direct_hs,
                    method_huntington_fn=self.method_suite.method_huntington_rk45,
                    method_schultz_3exp_fn=self.method_suite.method_schultz_3exp,
                    stage_ratios=context.get("stage_ratios"),
                    gas_comp=context.get("gas_comp"),
                )

                # run_stage_loop temizledigi _active_eos_chain'i post-processing icin tekrar aktiflestir
                eos_chain = context.get("eos_chain")
                if eos_chain is not None:
                    self.thermo_solver._active_eos_chain = eos_chain

                try:
                    energy = self._calculate_design_energy_context(inputs, context, stage_loop)
                    staged_results = energy["staged_results"]

                    results = build_design_results_payload(
                        p_in_pa=context["p_in_pa"],
                        t_in_k=context["t_in_k"],
                        p_out_pa=context["p_out_pa"],
                        final_t_out_k=energy["final_t_out_k"],
                        total_poly_head_kj_kg=energy["total_poly_head_kj_kg"],
                        poly_eff_tgt=context["poly_eff_tgt"],
                        total_stage_gas_power_kw=energy["total_stage_gas_power_kw"],
                        total_shaft_kw=energy["total_shaft_kw"],
                        motor_kw=energy["motor_kw"],
                        unit_kw=energy["unit_kw"],
                        mech_loss_kw=energy["mech_loss_kw"],
                        fuel_kgh=energy["fuel_kgh"],
                        mass_flow_per_unit=context["mass_flow_per_unit"],
                        inlet_acmh=energy["inlet_acmh"],
                        num_units=context["num_units"],
                        total_mass_flow_kgs=context["total_mass_flow_kgs"],
                        heat_rate=energy["heat_rate"],
                        lhv=energy["lhv"],
                        hhv=energy["hhv"],
                        inlet_properties=energy["inlet_properties"],
                        outlet_properties=energy["outlet_properties"],
                        num_stages=context["num_stages"],
                        staged_results=staged_results,
                        method=context["method"],
                        driver_thermal_efficiency_pct=energy.get("driver_thermal_efficiency_pct"),
                    )

                    results["warnings"].extend(context["input_warnings"])
                    results["warnings"].extend(stage_loop.get("phase_warnings", []))
                    if energy["fuel_warning"]:
                        results["warnings"].append(energy["fuel_warning"])

                    self._add_fuel_standard_density(results, energy["fuel_composition"], context["eos"])
                    results["fuel_gas_properties"] = self.calculate_fuel_gas_properties(energy["fuel_composition"])
                    self._add_uncertainty_result(
                        results,
                        inputs,
                        context,
                        context["eos"],
                    )
                finally:
                    if eos_chain is not None:
                        self.thermo_solver._active_eos_chain = None
            finally:
                fallback_tracking = self.thermo_solver.end_run_tracking()

            apply_fallback_tracking(
                results,
                fallback_tracking,
                staged_results,
                energy["inlet_properties"],
                energy["outlet_properties"],
            )
            if "solver_nonconverged" not in results and hasattr(self.thermo_solver, "_fallback_tracker"):
                nonconv = self.thermo_solver._fallback_tracker.solver_nonconverged_info()
                if nonconv:
                    results["solver_nonconverged"] = dict(nonconv)
                    details = ", ".join(f"{k} (artık={v:.2f} J/kg·K)" for k, v in nonconv.items())
                    results.setdefault("warnings", []).append(
                        f"İzentropik kök çözücü tolerans içinde yakınsamadı: {details}."
                    )

            self.performance_monitor.log_performance(
                "design_performance",
                (datetime.datetime.now() - start_time).total_seconds(),
            )
            results["fallback_comparison"] = get_fallback_comparisons()
            requested_eos = context.get("eos") if isinstance(context, dict) else None
            if requested_eos:
                results["requested_eos"] = requested_eos
            stage_eos = {s["stage"]: s["eos"] for s in staged_results if s.get("eos")}
            effective_eos = list(stage_eos.values())[-1] if stage_eos else requested_eos
            results["effective_eos"] = results["_effective_eos"] = effective_eos
            if len(set(stage_eos.values())) > 1:
                used = ", ".join(f"Kademe {stage}: {name}" for stage, name in stage_eos.items())
                results.setdefault("warnings", []).append(
                    f"İstenen EOS '{requested_eos}' her kademede kullanılamadı; kademelerin EOS'u: {used}."
                )
            elif requested_eos and effective_eos != requested_eos:
                results.setdefault("warnings", []).append(
                    f"İstenen EOS '{requested_eos}' kullanılamadı; hesaplama '{effective_eos}' ile yapıldı."
                )
            kij_warning = ignored_kij_warning(inputs.get("custom_kij"), context["gas_comp"], stage_eos.values())
            if kij_warning:
                results.setdefault("warnings", []).append(kij_warning)
            return results

        except (CalculationCancelled, InputValidationError, UnitConversionError):
            # Input errors keep their type, so the APIs can answer 422 with the reason.
            raise
        except Exception as error:
            self.logger.error(f"Design performance error: {error}", exc_info=True)
            raise AdvancedThermodynamicError(f"Hesaplama hatasi (V4.5): {error}")
        finally:
            if scoped_rid:
                end_calculation_run(scoped_rid)

    def _calculate_with_consistency(self, inputs):
        start_time = datetime.datetime.now()

        eta_target = float(inputs.get("poly_eff", 85.0))
        eta_min, eta_max = 10.0, 99.0  # Limits of the efficiency input, see design_range_errors
        tolerance = float(inputs.get("consistency_tolerance", 0.1))
        max_iter = max(1, int(inputs.get("max_consistency_iter", EngineSettings.MAX_CONSISTENCY_ITERATIONS)))

        self.logger.info(
            f"Tutarlilik modu | Hedef eta={eta_target:.2f}% | Tol={tolerance}% | Maks. iter={max_iter}"
        )

        history = []
        results = {}
        eta_used = eta_target
        residual = float("inf")
        low = high = previous = None  # (input efficiency, error); low has a negative error, high a positive one
        eta = eta_target

        want_uncertainty = bool(inputs.get("enable_uncertainty", False))
        for iteration in range(max_iter):
            inputs_temp = dict(inputs)
            inputs_temp["poly_eff"] = eta
            # Ara iterasyonlarda 9 katlik belirsizlik hesabini devre disi birak (performans)
            inputs_temp["enable_uncertainty"] = False

            try:
                trial = self.calculate_design_performance(inputs_temp)
            except CalculationCancelled:
                raise
            except Exception as error:
                self.logger.error(f"Tutarlilik iter {iteration + 1} hatasi: {error}")
                if not results:
                    raise
                break

            eta_calculated = trial["actual_poly_efficiency"] * 100.0
            error_pct = eta_calculated - eta_target
            history.append(
                {
                    "iteration": iteration + 1,
                    "eta_used": eta,
                    "eta_calculated": eta_calculated,
                    "residual": abs(error_pct),
                    "t_out": trial.get("t_out", 0),
                    "power_kw": trial.get("power_unit_kw", 0),
                }
            )
            if abs(error_pct) < residual:
                results, eta_used, residual = trial, eta, abs(error_pct)
            if residual < tolerance:
                break

            if error_pct < 0:
                low = (eta, error_pct)
            else:
                high = (eta, error_pct)
            # Secant step; the first one assumes that input and result move together.
            slope = 1.0
            if previous is not None and previous[0] != eta:
                slope = (error_pct - previous[1]) / (eta - previous[0])
            previous = (eta, error_pct)
            step = eta - error_pct / slope if slope > 0 else float("nan")
            if low and high and not min(low[0], high[0]) < step < max(low[0], high[0]):
                step = 0.5 * (low[0] + high[0])
            elif not math.isfinite(step):
                step = eta - error_pct
            step = min(eta_max, max(eta_min, step))
            if step == eta:
                break  # The target lies outside the efficiency range
            eta = step

        converged = residual < tolerance
        eta_calculated = results["actual_poly_efficiency"] * 100.0
        numbers = (
            f"hedef politropik verim %{eta_target:.2f}, ulaşılan %{eta_calculated:.2f} "
            f"(yönteme verilen verim %{eta_used:.2f}, {len(history)} hesap)"
        )
        note = (
            f"Tutarlılık modu: {numbers}."
            if converged
            else f"Tutarlılık modu yakınsamadı: {numbers}. Sonuç hedef verimi karşılamıyor."
        )
        if not converged:
            self.logger.warning(note)
        results.setdefault("warnings", []).append(note)

        results["consistency_mode"] = True
        results["design_poly_efficiency"] = eta_target / 100.0
        results["poly_eff_target"] = eta_target
        results["poly_eff_converged"] = eta_used
        results["consistency_iterations"] = len(history)
        results["consistency_history"] = history
        results["consistency_converged"] = converged
        results["final_residual"] = residual

        # Son yakinasmis cozum icin belirsizlik analizi (eger talep edilmisse)
        if want_uncertainty and results and results.get("uncertainty") is None:
            try:
                final_inputs = dict(inputs)
                final_inputs["poly_eff"] = eta_used
                context = self._prepare_design_context(final_inputs)
                self._add_uncertainty_result(
                    results,
                    final_inputs,
                    context,
                    results.get("effective_eos") or context["eos"],
                )
            except Exception as e:
                self.logger.warning("Tutarlilik sonrasi belirsizlik ekleme hatasi: %s", e)
                results["uncertainty_unavailable_reason"] = str(e)
                results.setdefault("warnings", []).append(f"Politropik verim belirsizliği hesaplanamadı: {e}")

        elapsed = (datetime.datetime.now() - start_time).total_seconds()
        self.logger.info(f"Tutarlilik hesabi tamamlandi: {elapsed:.1f}s, {len(history)} iter")
        return results
