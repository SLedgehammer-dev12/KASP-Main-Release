import logging
import math
from .constants import COOLPROP_REF_TEMP_K, COOLPROP_REF_PRESSURE_PA, Z_MIN, Z_MAX

logger = logging.getLogger(__name__)

try:
    import CoolProp.CoolProp as CP
    COOLPROP_AVAILABLE = True
except ImportError:
    COOLPROP_AVAILABLE = False
    logger.warning("CoolProp not available. Mixture property auto-calculation disabled.")

R_J_MOL_K = 8.314462618

_MW_CACHE = {}


def mole_fractions(composition_dict, fraction_type="mole"):
    """Return normalized mole fractions from a composition given as fractions (0 to 1)."""
    if not composition_dict:
        raise ValueError("No composition provided.")

    clean_comp = {}
    for f, v in composition_dict.items():
        name = "Water" if f == "Water (Steam)" else f
        clean_comp[name] = clean_comp.get(name, 0.0) + v

    total_input = sum(clean_comp.values())
    if not abs(total_input - 1.0) <= 1e-3:
        raise ValueError(f"Sum of fractions must be 1.0 (or 100%). Current sum: {total_input*100:.2f}%")

    if fraction_type.lower() == "mass":
        clean_comp = {f: v / _molar_mass(f) for f, v in clean_comp.items()}
        total_input = sum(clean_comp.values())
    return {f: v / total_input for f, v in clean_comp.items()}


def _molar_mass(fluid):
    """Molar mass in kg/mol."""
    if fluid not in _MW_CACHE:
        try:
            _MW_CACHE[fluid] = CP.PropsSI('molar_mass', 'T', COOLPROP_REF_TEMP_K, 'P', COOLPROP_REF_PRESSURE_PA, fluid)
        except Exception as e:
            raise ValueError(f"Could not get properties for {fluid}: {str(e)}")
    return _MW_CACHE[fluid]


def ideal_gas_mw_k(y, t_k):
    """MW (g/mol) and ideal-gas k = cp0 / (cp0 - R) of a gas with mole fractions y.

    The API 520 gas equation takes the ideal-gas k; the real-gas Cp/Cv near the
    relieving state gives an area that is too small.
    """
    mw = 1000.0 * sum(v * _molar_mass(f) for f, v in y.items())
    try:
        # A near-zero density keeps every component in the gas phase.
        cp0 = sum(v * CP.PropsSI('CP0MOLAR', 'T', t_k, 'DMOLAR', 1e-3, f) for f, v in y.items())
    except Exception as e:
        raise ValueError(f"PSV gaz özellikleri hesaplanamadı (T = {t_k - 273.15:.1f} °C): {e}")
    return mw, cp0 / (cp0 - R_J_MOL_K)


def mixture_z(y, t_k, p_pa, warnings=None):
    """Compressibility factor of a gas mixture. Raises when no gas state is found."""
    warnings = warnings if warnings is not None else []
    error = None
    for impose_gas in (False, True):
        try:
            state = CP.AbstractState("HEOS", "&".join(y))
            if len(y) > 1:
                state.set_mole_fractions(list(y.values()))
            if impose_gas:
                state.specify_phase(CP.iphase_gas)
            state.update(CP.PT_INPUTS, p_pa, t_k)
            z = state.compressibility_factor()
            if not (math.isfinite(z) and Z_MIN <= z <= Z_MAX):
                raise ValueError(f"Z = {z}")
            if impose_gas:
                warnings.append("PSV gaz özellikleri: faz hesabı yakınsamadı, Z gaz fazı kabulüyle hesaplandı.")
            # CoolProp labels every single-phase mixture "liquid", so a liquid is told by its low Z.
            elif state.phase() == CP.iphase_twophase or z < 0.3:
                warnings.append(
                    "Tahliye koşulunda akışkan tek fazlı gaz değil (sıvı veya iki faz); gaz denklemi geçerli "
                    "olmayabilir. İki fazlı tahliye (two_phase) hesabı yapın."
                )
            return z
        except Exception as e:
            error = e
            message = str(e).lower()
            if "binary pair" in message or "interaction" in message or "not match" in message:
                z = _kay_mixture_z(y, t_k, p_pa)
                warnings.append(
                    "PSV gaz özellikleri: karışım etkileşim katsayısı yok, Z saf bileşenlerin ağırlıklı "
                    "ortalamasıyla yaklaşık hesaplandı."
                )
                return z
    raise ValueError(
        f"PSV gaz özellikleri hesaplanamadı (T = {t_k - 273.15:.1f} °C, P = {p_pa / 1e5:.2f} bar(a)): {error}. "
        "Z, MW ve k değerlerini elle girin."
    )


def isentropic_mass_flux(y, t_k, p_pa, p_back_pa):
    """Largest ideal-nozzle mass flux (kg/s/m2) of the real gas between p_pa and p_back_pa.

    Follows the HEOS isentrope from the relieving state in small density steps:
    G = rho * sqrt(2 (h0 - h)). Returns None when the equation of state gives no result.
    shortcut: gas phase imposed, condensation in the nozzle is not modelled; use two_phase for that.
    """
    try:
        state = CP.AbstractState("HEOS", "&".join(y))
        if len(y) > 1:
            state.set_mole_fractions(list(y.values()))
        state.specify_phase(CP.iphase_gas)
        state.update(CP.PT_INPUTS, p_pa, t_k)
        rho, h0, s0, molar_mass = state.rhomolar(), state.hmolar(), state.smolar(), state.molar_mass()

        def at(density, t):
            for _ in range(20):
                state.update(CP.DmolarT_INPUTS, density, t)
                step = (state.smolar() - s0) * t / state.cvmolar()
                if abs(step) < 1e-7 * t:
                    return t, state.p(), density * math.sqrt(max(0.0, 2.0 * (h0 - state.hmolar()) * molar_mass))
                t -= step
            raise ValueError("isentrope not converged")

        best = 0.0
        for _ in range(400):
            next_rho = rho * 0.985
            t_next, p, flux = at(next_rho, t_k)
            if p <= p_back_pa:
                low, high = next_rho, rho
                for _ in range(30):
                    middle = 0.5 * (low + high)
                    _, p, flux = at(middle, t_k)
                    low, high = (low, middle) if p > p_back_pa else (middle, high)
                best = max(best, flux)
                break
            if flux <= best:
                break
            best, rho, t_k = flux, next_rho, t_next
        return best if math.isfinite(best) and best > 0 else None
    except Exception as e:
        logger.info("Isentropic nozzle integral not available: %s", e)
        return None


def _kay_mixture_z(y, t_k, p_pa):
    """Linear combination (Kay's rule) for mixtures with missing interaction parameters."""
    z_mix = 0.0
    for fluid, fraction in y.items():
        try:
            # A component that is liquid at mixture P is taken as ideal in the gas mixture.
            liquid = 'liquid' in CP.PhaseSI('T', t_k, 'P', p_pa, fluid).lower()
            z_mix += fraction * (1.0 if liquid else CP.PropsSI('Z', 'T', t_k, 'P', p_pa, fluid))
        except Exception as pure_err:
            raise ValueError(f"Could not calculate pure properties for {fluid} at this state: {pure_err}")
    return z_mix


def get_coolprop_fluids():
    """Return a sorted list of all available CoolProp pure fluids."""
    if not COOLPROP_AVAILABLE:
        return []
    fluids_str = CP.get_global_param_string("FluidsList")
    fluids = sorted(fluids_str.split(","))
    if "Water" in fluids:
        fluids[fluids.index("Water")] = "Water (Steam)"
    return fluids
