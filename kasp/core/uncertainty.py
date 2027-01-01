"""
ASME PTC 10 Uncertainty Analysis Module

Provides comprehensive uncertainty analysis for compressor performance testing
following ASME PTC 10 (Performance Test Code) Appendix B requirements.

Key Features:
- Standard instrument accuracy database
- RSS (Root-Sum-Square) uncertainty propagation
- Sensitivity coefficient calculation
- Combined and expanded uncertainty
- 95% confidence intervals
"""

import numpy as np
import logging
from typing import Dict, Tuple, Callable, Optional, Any


class InstrumentDatabase:
    """
    Standard instrument accuracies per ASME PTC 10 and industry best practices.
    
    Provides typical uncertainty values for common measurement instruments
    used in compressor performance testing.
    """
    
    # Instrument accuracy specifications
    INSTRUMENTS = {
        # Pressure measurements
        'pressure_transducer_high': {
            'accuracy': 0.0025,  # ±0.25% of full scale
            'unit': '%FS',
            'description': 'High-accuracy pressure transducer'
        },
        'pressure_transducer_standard': {
            'accuracy': 0.005,  # ±0.5% of full scale
            'unit': '%FS',
            'description': 'Standard pressure transducer'
        },
        'pressure_gauge_analog': {
            'accuracy': 0.01,  # ±1.0% of full scale
            'unit': '%FS',
            'description': 'Analog pressure gauge'
        },
        
        # Temperature measurements
        'temperature_rtd_pt100': {
            'accuracy': 0.15,  # ±0.15°C
            'unit': '°C',
            'description': 'RTD Pt100 (Class A)'
        },
        'temperature_rtd_pt100_class_b': {
            'accuracy': 0.30,  # ±0.30°C
            'unit': '°C',
            'description': 'RTD Pt100 (Class B)'
        },
        'temperature_thermocouple_k': {
            'accuracy': 0.75,  # ±0.75°C
            'unit': '°C',
            'description': 'Type K Thermocouple'
        },
        'temperature_thermocouple_t': {
            'accuracy': 0.50,  # ±0.50°C
            'unit': '°C',
            'description': 'Type T Thermocouple'
        },
        
        # Flow measurements
        'flow_orifice': {
            'accuracy': 0.01,  # ±1.0% of reading
            'unit': '%',
            'description': 'Orifice flow meter'
        },
        'flow_turbine': {
            'accuracy': 0.005,  # ±0.5% of reading
            'unit': '%',
            'description': 'Turbine flow meter'
        },
        'flow_venturi': {
            'accuracy': 0.0075,  # ±0.75% of reading
            'unit': '%',
            'description': 'Venturi flow meter'
        },
        'flow_coriolis': {
            'accuracy': 0.001,  # ±0.1% of reading
            'unit': '%',
            'description': 'Coriolis mass flow meter'
        },
        
        # Power/Speed measurements
        'power_meter': {
            'accuracy': 0.002,  # ±0.2% of reading
            'unit': '%',
            'description': 'Digital power meter'
        },
        'speed_tachometer': {
            'accuracy': 0.0001,  # ±0.01% of reading
            'unit': '%',
            'description': 'Optical tachometer'
        },
    }
    
    @classmethod
    def get_instrument_accuracy(cls, instrument_type: str) -> float:
        """
        Get accuracy value for specified instrument type.
        
        Args:
            instrument_type: Instrument identifier (e.g., 'pressure_transducer_high')
        
        Returns:
            Accuracy value (as decimal, e.g., 0.0025 for 0.25%)
        
        Raises:
            KeyError: If instrument type not found in database
        """
        if instrument_type not in cls.INSTRUMENTS:
            raise KeyError(f"Instrument type '{instrument_type}' not found in database")
        
        return cls.INSTRUMENTS[instrument_type]['accuracy']

    @classmethod
    def get_standard_uncertainty(
        cls,
        instrument_type: str,
        distribution: str = "rectangular",
    ) -> float:
        """
        ISO/IEC Guide 98-3 (GUM) standart belirsizliğe (1σ) dönüştürür.
        - 'rectangular': a / sqrt(3)
        - 'normal_95' / 'normal': U_95 / 2.0
        """
        acc = cls.get_instrument_accuracy(instrument_type)
        dist = str(distribution or "rectangular").strip().lower()
        if dist in ("normal_95", "normal", "gaussian"):
            return acc / 2.0
        return acc / float(np.sqrt(3.0))
    
    @classmethod
    def get_instrument_info(cls, instrument_type: str) -> Dict[str, Any]:
        """
        Get complete information for specified instrument.
        
        Args:
            instrument_type: Instrument identifier
        
        Returns:
            Dict with accuracy, unit, and description
        """
        if instrument_type not in cls.INSTRUMENTS:
            raise KeyError(f"Instrument type '{instrument_type}' not found in database")
        
        return cls.INSTRUMENTS[instrument_type].copy()
    
    @classmethod
    def list_instruments(cls, category: Optional[str] = None) -> Dict[str, Dict]:
        """
        List all available instruments, optionally filtered by category.
        
        Args:
            category: Optional category filter ('pressure', 'temperature', 'flow', 'power')
        
        Returns:
            Dict of instrument specifications
        """
        if category is None:
            return cls.INSTRUMENTS.copy()
        
        category_lower = category.lower()
        filtered = {
            k: v for k, v in cls.INSTRUMENTS.items()
            if k.startswith(category_lower)
        }
        
        return filtered


class UncertaintyAnalyzer:
    """
    ASME PTC 10 Appendix B compliant uncertainty analysis.
    
    Implements Root-Sum-Square (RSS) method for propagating measurement
    uncertainties through thermodynamic calculations.
    
    Features:
    - Combined uncertainty calculation
    - Sensitivity coefficient calculation (numerical differentiation)
    - Expanded uncertainty with coverage factor (k=2 for 95% confidence)
    - Detailed uncertainty breakdown by parameter
    """
    
    def __init__(self, instrument_db: Optional[InstrumentDatabase] = None):
        """
        Initialize uncertainty analyzer.
        
        Args:
            instrument_db: InstrumentDatabase instance (creates new if None)
        """
        self.logger = logging.getLogger(self.__class__.__name__)
        self.db = instrument_db or InstrumentDatabase()
        self.coverage_factor_95 = 2.0  # k=2 for 95% confidence (normal distribution)
    
    def calculate_combined_uncertainty(
        self,
        measurement_uncertainties: Dict[str, float],
        sensitivities: Dict[str, float]
    ) -> Tuple[float, Dict[str, float]]:
        """
        Calculate combined uncertainty using RSS method.
        
        ASME PTC 10 Equation: σ_combined = sqrt(Σ(S_i × σ_i)²)
        
        where:
            S_i = sensitivity coefficient (∂f/∂x_i)
            σ_i = uncertainty of parameter i
        
        Args:
            measurement_uncertainties: Dict of {parameter: uncertainty_value}
            sensitivities: Dict of {parameter: sensitivity_coefficient}
        
        Returns:
            Tuple of (combined_uncertainty, contributions_dict)
            - combined_uncertainty: Total combined uncertainty
            - contributions_dict: Individual contributions by parameter
        """
        if not measurement_uncertainties:
            self.logger.warning("No measurement uncertainties provided")
            return 0.0, {}
        
        contributions = {}
        sum_of_squares = 0.0
        
        for param, uncertainty in measurement_uncertainties.items():
            if param not in sensitivities:
                self.logger.warning(f"No sensitivity coefficient for parameter '{param}', skipping")
                continue
            
            sensitivity = sensitivities[param]
            contribution = sensitivity * uncertainty
            contributions[param] = abs(contribution)
            sum_of_squares += contribution ** 2
        
        combined_uncertainty = np.sqrt(sum_of_squares)
        
        self.logger.debug(
            f"Combined uncertainty: {combined_uncertainty:.6f} "
            f"from {len(contributions)} parameters"
        )
        
        return combined_uncertainty, contributions
    
    def calculate_expanded_uncertainty(
        self,
        combined_uncertainty: float,
        coverage_factor: Optional[float] = None
    ) -> float:
        """
        Calculate expanded uncertainty for specified confidence level.
        
        Expanded uncertainty: U = k × σ_combined
        
        Args:
            combined_uncertainty: Combined uncertainty value
            coverage_factor: Coverage factor (default: 2.0 for 95% confidence)
        
        Returns:
            Expanded uncertainty
        """
        k = coverage_factor if coverage_factor is not None else self.coverage_factor_95
        return k * combined_uncertainty
    
    def calculate_sensitivity_coefficient(
        self,
        calculation_function: Callable,
        parameter_name: str,
        base_inputs: Dict[str, Any],
        delta_fraction: float = 0.01
    ) -> float:
        """
        Calculate sensitivity coefficient using numerical differentiation.
        
        Sensitivity: S = ∂f/∂x ≈ (f(x + Δx) - f(x)) / Δx
        
        Uses central difference for better accuracy:
        S ≈ (f(x + Δx) - f(x - Δx)) / (2Δx)
        
        Args:
            calculation_function: Function that takes inputs dict and returns result
            parameter_name: Name of parameter to vary
            base_inputs: Base input parameters
            delta_fraction: Fractional change for differentiation (default: 1%)
        
        Returns:
            Sensitivity coefficient (∂result/∂parameter)
        """
        if parameter_name not in base_inputs:
            raise KeyError(f"Parameter '{parameter_name}' not found in base_inputs")
        
        base_value = base_inputs[parameter_name]
        delta = abs(base_value * delta_fraction)
        
        if delta == 0:
            delta = 1e-6  # Fallback for zero values
        
        # Calculate f(x + Δx)
        inputs_plus = base_inputs.copy()
        inputs_plus[parameter_name] = base_value + delta
        
        try:
            result_plus = calculation_function(inputs_plus)
        except Exception as e:
            self.logger.error(f"Error calculating f(x+Δx): {e}")
            raise
        
        # Calculate f(x - Δx)
        inputs_minus = base_inputs.copy()
        inputs_minus[parameter_name] = base_value - delta
        
        try:
            result_minus = calculation_function(inputs_minus)
        except Exception as e:
            self.logger.error(f"Error calculating f(x-Δx): {e}")
            raise
        
        # Central difference
        sensitivity = (result_plus - result_minus) / (2 * delta)
        
        self.logger.debug(
            f"Sensitivity of result to '{parameter_name}': "
            f"{sensitivity:.6e} (Δ={delta:.6e})"
        )
        
        return sensitivity
    
    @staticmethod
    def _relative_step(value: float, standard_uncertainty: float) -> float:
        """Perturb by one standard uncertainty; 1 % of an absolute temperature would leave the valid range."""
        return standard_uncertainty / abs(value) if value and standard_uncertainty > 0 else 0.01

    def analyze_uncertainty(
        self,
        measurement_values: Dict[str, Any],
        instrument_config: Dict[str, Any],
        calculation_function: Callable,
        result_key: str = 'polytropic_efficiency',
        full_scales: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        """
        Perform complete uncertainty analysis for a calculation.
        
        Args:
            measurement_values: Dict of {parameter: measured_value} (or {parameter: {'value': v, 'full_scale': fs}})
            instrument_config: Dict of {parameter: instrument_type} (or {parameter: {'instrument': t, 'full_scale': fs}})
            calculation_function: Function to analyze
            result_key: Key for extracting result from calculation output
            full_scales: Optional dict of {parameter: full_scale_value}
        
        Returns:
            Dict with complete uncertainty analysis:
            - 'combined_uncertainty': Combined uncertainty
            - 'expanded_uncertainty': Expanded uncertainty (95%)
            - 'sensitivities': Sensitivity coefficients
            - 'contributions': Individual contributions
            - 'breakdown_percent': Percentage breakdown
        """
        numeric_measurements: Dict[str, float] = {}
        extracted_full_scales: Dict[str, float] = dict(full_scales or {})
        for k, v in measurement_values.items():
            if isinstance(v, dict):
                numeric_measurements[k] = float(v.get('value', 0.0))
                if v.get('full_scale') is not None:
                    extracted_full_scales[k] = float(v['full_scale'])
            else:
                try:
                    numeric_measurements[k] = float(v)
                except (TypeError, ValueError):
                    continue

        # Get instrument uncertainties
        measurement_uncertainties = {}
        full_scale_assumptions = []
        for param, instrument_spec in instrument_config.items():
            if param not in numeric_measurements:
                continue
            
            fs = extracted_full_scales.get(param)
            if fs is None and f"{param}_full_scale" in numeric_measurements:
                fs = numeric_measurements[f"{param}_full_scale"]

            if isinstance(instrument_spec, dict):
                instrument_type = instrument_spec.get('instrument') or instrument_spec.get('type') or ''
                if fs is None and instrument_spec.get('full_scale') is not None:
                    fs = float(instrument_spec['full_scale'])
            else:
                instrument_type = instrument_spec

            try:
                # Same 1-sigma convention as propagate_performance_uncertainty (accuracy limit / sqrt 3)
                accuracy = self.db.get_standard_uncertainty(instrument_type)
                measured_value = numeric_measurements[param]
                
                # Calculate absolute uncertainty
                instrument_info = self.db.get_instrument_info(instrument_type)
                unit = instrument_info['unit']
                if unit == '%FS':
                    if fs is not None and float(fs) > 0:
                        uncertainty = float(fs) * accuracy
                    else:
                        # Tam olcek (full-scale) bilgisi saglanmadigindan okuma bazli
                        # varsayim yapilir ve bu durum uygunlugu sinirlar (P3-21).
                        uncertainty = measured_value * accuracy
                        full_scale_assumptions.append(param)
                elif unit == '%':
                    uncertainty = measured_value * accuracy
                else:  # Absolute units (e.g., °C)
                    uncertainty = accuracy
                
                measurement_uncertainties[param] = uncertainty
                
            except KeyError as e:
                self.logger.warning(f"Instrument type not found: {e}")
                continue
        
        # Calculate sensitivity coefficients
        sensitivities = {}
        sensitivity_failures = []
        for param in measurement_uncertainties.keys():
            try:
                def wrapped_function(inputs):
                    result = calculation_function(inputs)
                    if isinstance(result, dict):
                        return result.get(result_key, 0.0)
                    return result
                
                sensitivity = self.calculate_sensitivity_coefficient(
                    wrapped_function,
                    param,
                    numeric_measurements,
                    self._relative_step(numeric_measurements[param], measurement_uncertainties[param]),
                )
                sensitivities[param] = sensitivity
                
            except Exception as e:
                self.logger.error(f"Error calculating sensitivity for '{param}': {e}")
                sensitivity_failures.append(param)
                continue
        
        # Calculate combined uncertainty
        combined_unc, contributions = self.calculate_combined_uncertainty(
            measurement_uncertainties,
            sensitivities
        )
        
        # Calculate expanded uncertainty
        expanded_unc = self.calculate_expanded_uncertainty(combined_unc)
        
        # Calculate percentage breakdown (ASME PTC 10 Appendix B / ISO GUM variance fraction)
        sum_sq = combined_unc ** 2
        breakdown_percent = {}
        if sum_sq > 0:
            for param, contrib in contributions.items():
                breakdown_percent[param] = ((contrib ** 2) / sum_sq) * 100.0
        else:
            total_contribution = sum(abs(c) for c in contributions.values())
            if total_contribution > 0:
                for param, contrib in contributions.items():
                    breakdown_percent[param] = (abs(contrib) / total_contribution) * 100.0
        
        analysis = {
            'combined_uncertainty': combined_unc,
            'expanded_uncertainty': expanded_unc,
            'coverage_factor': self.coverage_factor_95,
            'confidence_level': 0.95,
            'sensitivities': sensitivities,
            'contributions': contributions,
            'breakdown_percent': breakdown_percent,
            'measurement_uncertainties': measurement_uncertainties,
            # Uygunluk iddiasi icin seffaflik alanlari (P3-21)
            'sensitivity_failures': sensitivity_failures,
            'full_scale_assumptions': full_scale_assumptions,
            'model_uncertainty_included': False,
            'fully_compliant': (not sensitivity_failures) and (not full_scale_assumptions),
        }
        
        self.logger.info(
            f"Uncertainty analysis complete: "
            f"σ_combined={combined_unc:.4e}, U_95%={expanded_unc:.4e}"
        )
        
        return analysis

    def propagate_performance_uncertainty(
        self,
        measurements: Dict[str, Any],
        calc_fn: Callable[[Dict[str, float]], Any],
        *,
        method: str = "rss",
        n_samples: int = 200,
        seed: int = 42,
        result_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        GUM 1σ RSS veya tohumlanmış Monte Carlo ile (p1, t1, p2, t2, flow ...) ölçüm
        belirsizliklerini performans hesaplama fonksiyonuna yayar.

        Args:
            measurements: {param: {'value': v, 'std_unc': u}} veya
                          {param: {'value': v, 'instrument': name, 'full_scale': fs, 'distribution': d}}
            calc_fn: Tek dict argüman alıp skaler veya dict döndüren fonksiyon
            method: 'rss' veya 'monte_carlo'
            n_samples: Monte Carlo örneklem sayısı
            seed: Deterministik PRNG tohumu
            result_key: calc_fn dict döndürürse çıkarılacak anahtar
        """
        if not measurements:
            return {
                "method": method,
                "nominal_value": 0.0,
                "sigma_1": 0.0,
                "expanded_uncertainty_95": 0.0,
                "contributions_pct": {},
                "std_uncertainties": {},
            }

        def _extract_scalar(res: Any) -> float:
            if isinstance(res, dict):
                if result_key and result_key in res:
                    return float(res[result_key])
                for candidate in ("polytropic_efficiency", "head_kj_kg", "power_kw", "value"):
                    if candidate in res:
                        return float(res[candidate])
                for v in res.values():
                    if isinstance(v, (int, float)):
                        return float(v)
                return 0.0
            return float(res)

        base_values: Dict[str, float] = {}
        std_uncertainties: Dict[str, float] = {}

        for param, spec in measurements.items():
            if isinstance(spec, dict):
                val = float(spec.get("value", 0.0))
                if spec.get("std_unc") is not None:
                    u1 = max(0.0, float(spec["std_unc"]))
                elif spec.get("uncertainty") is not None:
                    dist = str(spec.get("distribution", "rectangular")).strip().lower()
                    raw_u = max(0.0, float(spec["uncertainty"]))
                    u1 = raw_u / 2.0 if dist in ("normal_95", "normal", "gaussian") else raw_u / float(np.sqrt(3.0))
                elif spec.get("instrument"):
                    inst_name = str(spec["instrument"])
                    dist = str(spec.get("distribution", "rectangular"))
                    info = self.db.get_instrument_info(inst_name)
                    u_rel = self.db.get_standard_uncertainty(inst_name, dist)
                    if info["unit"] == "%FS":
                        fs = float(spec.get("full_scale") or abs(val) or 1.0)
                        u1 = fs * u_rel
                    elif info["unit"] == "%":
                        u1 = abs(val) * u_rel
                    else:
                        u1 = u_rel
                else:
                    u1 = 0.0
            else:
                val = float(spec)
                u1 = 0.0
            base_values[param] = val
            std_uncertainties[param] = u1

        nominal = _extract_scalar(calc_fn(dict(base_values)))
        mode = str(method or "rss").strip().lower()

        if mode == "monte_carlo":
            rng = np.random.default_rng(int(seed))
            samples_n = max(20, int(n_samples or 200))
            param_names = list(base_values.keys())
            draws: Dict[str, np.ndarray] = {
                p: rng.normal(loc=base_values[p], scale=std_uncertainties[p], size=samples_n)
                if std_uncertainties[p] > 0.0
                else np.full(samples_n, base_values[p], dtype=float)
                for p in param_names
            }
            y_vals = []
            valid_draws: Dict[str, list] = {p: [] for p in param_names}
            for idx in range(samples_n):
                inp = {p: float(draws[p][idx]) for p in param_names}
                try:
                    yv = _extract_scalar(calc_fn(inp))
                    if np.isfinite(yv):
                        y_vals.append(yv)
                        for p in param_names:
                            valid_draws[p].append(inp[p])
                except Exception:
                    continue

            if len(y_vals) >= 2:
                y_arr = np.asarray(y_vals, dtype=float)
                mean_y = float(np.mean(y_arr))
                sigma_1 = float(np.std(y_arr, ddof=1))
                p025 = float(np.percentile(y_arr, 2.5))
                p975 = float(np.percentile(y_arr, 97.5))
                # Doğrusal korelasyon tabanlı varyans payı (r_i^2)
                raw_weights: Dict[str, float] = {}
                for p in param_names:
                    if std_uncertainties[p] <= 0.0 or sigma_1 <= 0.0:
                        raw_weights[p] = 0.0
                    else:
                        x_arr = np.asarray(valid_draws[p], dtype=float)
                        if float(np.std(x_arr)) <= 0.0:
                            raw_weights[p] = 0.0
                        else:
                            corr = float(np.corrcoef(x_arr, y_arr)[0, 1])
                            raw_weights[p] = (corr ** 2) if np.isfinite(corr) else 0.0
                w_sum = sum(raw_weights.values())
                contributions_pct = {
                    p: round((raw_weights[p] / w_sum) * 100.0, 2) if w_sum > 0 else 0.0
                    for p in param_names
                }
            else:
                mean_y = nominal
                sigma_1 = 0.0
                p025 = nominal
                p975 = nominal
                contributions_pct = {p: 0.0 for p in param_names}

            return {
                "method": "monte_carlo",
                "n_samples": len(y_vals),
                "seed": int(seed),
                "nominal_value": nominal,
                "mean_value": mean_y,
                "sigma_1": sigma_1,
                "expanded_uncertainty_95": 1.96 * sigma_1,
                "ci_95_low": p025,
                "ci_95_high": p975,
                "contributions_pct": contributions_pct,
                "std_uncertainties": std_uncertainties,
            }

        # RSS (GUM 1σ)
        sensitivities: Dict[str, float] = {}
        def _wrapped(inp: Dict[str, float]) -> float:
            return _extract_scalar(calc_fn(inp))

        for p in base_values:
            if std_uncertainties[p] <= 0.0:
                sensitivities[p] = 0.0
                continue
            sensitivities[p] = self.calculate_sensitivity_coefficient(
                _wrapped, p, base_values, self._relative_step(base_values[p], std_uncertainties[p])
            )

        sigma_1, contribs = self.calculate_combined_uncertainty(std_uncertainties, sensitivities)
        sum_sq = sigma_1 ** 2
        contributions_pct = {
            p: round(((contribs.get(p, 0.0) ** 2) / sum_sq) * 100.0, 2) if sum_sq > 0 else 0.0
            for p in base_values
        }
        return {
            "method": "rss",
            "nominal_value": nominal,
            "sigma_1": float(sigma_1),
            "expanded_uncertainty_95": float(self.calculate_expanded_uncertainty(sigma_1, 2.0)),
            "sensitivities": sensitivities,
            "contributions": contribs,
            "contributions_pct": contributions_pct,
            "std_uncertainties": std_uncertainties,
        }
