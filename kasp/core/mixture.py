"""Gas mixture normalization and backend-specific payload builders."""

from __future__ import annotations

import logging
import math
from typing import Any

from kasp.core.constants import MOLAR_MASSES, SUPPORTED_GASES, normalize_component
from kasp.core.exceptions import FluidPropertyError

logger = logging.getLogger(__name__)


# No engine has binary data for air as one component; dry air mole fractions.
DRY_AIR_FRACTIONS = {"NITROGEN": 0.7812, "OXYGEN": 0.2096, "ARGON": 0.0092}


class GasMixtureBuilder:
    """Build gas mixture payloads for CoolProp, Thermo, and NeqSim backends."""

    COMPONENT_MAP = SUPPORTED_GASES

    THERMO_ID_MAP = {
        "METHANE": "methane",
        "ETHANE": "ethane",
        "PROPANE": "propane",
        "ISOBUTANE": "isobutane",
        "BUTANE": "butane",
        "ISOPENTANE": "isopentane",
        "PENTANE": "pentane",
        "HEXANE": "hexane",
        "HEPTANE": "heptane",
        "OCTANE": "octane",
        "NONANE": "nonane",
        "DECANE": "decane",
        "HYDROGEN": "hydrogen",
        "HYDROGENSULFIDE": "hydrogen sulfide",
        "NITROGEN": "nitrogen",
        "CARBONDIOXIDE": "carbon dioxide",
        "WATER": "water",
        "OXYGEN": "oxygen",
        "ARGON": "argon",
        "HELIUM": "helium",
        "NEON": "neon",
        "KRYPTON": "krypton",
        "XENON": "xenon",
        "AIR": "air",
    }

    REVERSE_THERMO_ID_MAP = {v.lower(): k for k, v in THERMO_ID_MAP.items()}

    NEQSIM_COMPONENT_MAP = {
        "METHANE": "methane",
        "ETHANE": "ethane",
        "PROPANE": "propane",
        "ISOBUTANE": "i-butane",
        "BUTANE": "n-butane",
        "ISOPENTANE": "i-pentane",
        "PENTANE": "n-pentane",
        "HEXANE": "n-hexane",
        "HEPTANE": "n-heptane",
        "OCTANE": "n-octane",
        "NONANE": "n-nonane",
        "DECANE": "n-decane",
        "HYDROGEN": "hydrogen",
        "HYDROGENSULFIDE": "H2S",
        "NITROGEN": "nitrogen",
        "CARBONDIOXIDE": "CO2",
        "WATER": "water",
        "OXYGEN": "oxygen",
        "ARGON": "argon",
        "HELIUM": "helium",
        "NEON": "neon",
        "KRYPTON": "krypton",
        "XENON": "xenon",
        "AIR": "air",
    }

    @staticmethod
    def _canonicalize_composition(composition: dict[str, float]) -> dict[str, float]:
        canonical_composition: dict[str, float] = {}
        for component, percentage in composition.items():
            canonical = normalize_component(component)
            try:
                percentage_float = float(percentage)
            except (TypeError, ValueError) as error:
                raise FluidPropertyError(f"Gecersiz bilesen orani: {component}={percentage}") from error
            parts = DRY_AIR_FRACTIONS if canonical == "AIR" else {canonical: 1.0}
            for part, share in parts.items():
                canonical_composition[part] = canonical_composition.get(part, 0.0) + percentage_float * share
        return canonical_composition

    @staticmethod
    def _normalize_percentages(canonical_composition: dict[str, float]) -> dict[str, float]:
        total = sum(canonical_composition.values())
        if not math.isfinite(total):
            raise FluidPropertyError("Gaz bileseni oranlari sonlu sayi olmalidir")
        if total <= 0:
            raise FluidPropertyError("Gaz kompozisyonu toplami pozitif olmalidir")
        # Hem mol fraksiyonu (toplam ~ 1.0) hem yüzde (toplam ~ 100.0) geçerli fiziksel formattır
        is_fraction = abs(total - 1.0) <= 0.01
        is_percentage = abs(total - 100.0) <= 0.1
        if not is_fraction and not is_percentage:
            logger.warning("Gaz kompozisyonu toplami %.2f. Normalize ediliyor...", total)
        if abs(total - 100.0) > 1e-9:
            return {
                component: (percentage / total) * 100.0
                for component, percentage in canonical_composition.items()
            }
        return canonical_composition

    @staticmethod
    def validate_and_normalize(composition: dict[str, float]) -> dict[str, float]:
        if not composition:
            raise FluidPropertyError("Gaz kompozisyonu bos olamaz")

        canonical_composition = GasMixtureBuilder._normalize_percentages(
            GasMixtureBuilder._canonicalize_composition(composition)
        )

        composition_fraction: dict[str, float] = {}
        for component, percentage in canonical_composition.items():
            fraction = percentage / 100.0
            if fraction < 0:
                raise FluidPropertyError(f"Negatif bilesen orani engellendi: {component}")
            if fraction > 1.0 + 1e-9:
                raise FluidPropertyError(f"Hatali bilesen orani (>1.0): {component}")
            if component not in SUPPORTED_GASES:
                raise FluidPropertyError(
                    f"Desteklenmeyen gaz bileseni: '{component}'. "
                    f"Gecerli bilesenler: {sorted(SUPPORTED_GASES.keys())}"
                )
            composition_fraction[component] = min(fraction, 1.0)

        if GasMixtureBuilder.check_phase_stability(composition_fraction):
            logger.warning("Gaz kompozisyonu agir hidrokarbon iceriyor (faz ayrimi riski)")

        return composition_fraction

    @staticmethod
    def calculate_mixture_mw(composition_fraction: dict[str, float]) -> float:
        return sum(
            MOLAR_MASSES.get(component, 0.0) * fraction
            for component, fraction in composition_fraction.items()
        )

    @staticmethod
    def check_phase_stability(composition_fraction: dict[str, float]) -> bool:
        heavy_components = ["HEXANE", "HEPTANE", "OCTANE", "NONANE", "DECANE"]
        heavy_fraction = sum(composition_fraction.get(component, 0.0) for component in heavy_components)
        if heavy_fraction > 0.02:
            return True

        methane_frac = composition_fraction.get("METHANE", 0.0)
        ethane_frac = composition_fraction.get("ETHANE", 0.0)
        if methane_frac + ethane_frac < 0.7 and len(composition_fraction) > 2:
            return True
        return False

    @staticmethod
    def build_coolprop_string(composition_fraction: dict[str, float]) -> str:
        if len(composition_fraction) == 1:
            component, fraction = next(iter(composition_fraction.items()))
            if fraction > 1e-6:
                safe_name = SUPPORTED_GASES.get(normalize_component(component))
                if safe_name:
                    return safe_name
                raise FluidPropertyError(f"CoolProp desteksiz: {component}")

        valid_entries: list[tuple[str, float]] = []
        for component, fraction in composition_fraction.items():
            if fraction <= 1e-6:
                continue
            safe_name = SUPPORTED_GASES.get(normalize_component(component))
            if safe_name:
                valid_entries.append((safe_name, float(fraction)))
            else:
                logger.warning("Bilinmeyen gaz: %s, atlaniyor", component)

        if not valid_entries:
            raise FluidPropertyError("Gecerli CoolProp gaz bileseni bulunamadi")

        if len(valid_entries) == 1:
            return valid_entries[0][0]

        total_frac = sum(frac for _, frac in valid_entries)
        if total_frac <= 0:
            raise FluidPropertyError("Gecerli CoolProp gaz bileseni bulunamadi")

        components = [
            f"{safe_name}[{(frac / total_frac):.8f}]"
            for safe_name, frac in valid_entries
        ]
        return "&".join(components)

    @staticmethod
    def normalize_custom_kij(custom_kij: dict[str, float] | None) -> dict[str, float]:
        if not custom_kij or not isinstance(custom_kij, dict):
            return {}
        normalized: dict[str, float] = {}
        for raw_pair, raw_val in custom_kij.items():
            if raw_val is None:
                continue
            pair_str = str(raw_pair).strip()
            sep = ":" if ":" in pair_str else ("-" if "-" in pair_str else None)
            if not sep:
                continue
            left, right = pair_str.split(sep, 1)
            c1 = normalize_component(left)
            c2 = normalize_component(right)
            if not c1 or not c2 or c1 == c2:
                continue
            try:
                val_f = float(raw_val)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(val_f):
                continue
            key = ":".join(sorted((c1, c2)))
            normalized[key] = max(-1.0, min(1.0, val_f))
        return normalized

    @staticmethod
    def build_thermo_data(
        composition_fraction: dict[str, float],
        custom_kij: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        ids: list[str] = []
        mol_fractions: list[float] = []
        kept_components: list[str] = []

        for component, fraction in composition_fraction.items():
            if fraction <= 1e-6:
                continue

            canonical = normalize_component(component)
            thermo_id = GasMixtureBuilder.THERMO_ID_MAP.get(canonical)
            if thermo_id is None:
                logger.warning("Thermo ID tablosunda bulunamadi: '%s', atlaniyor.", component)
                continue

            ids.append(thermo_id)
            mol_fractions.append(float(fraction))
            kept_components.append(canonical)

        if not ids:
            raise FluidPropertyError("Gecerli Thermo gaz bileseni bulunamadi")

        total_frac = sum(mol_fractions)
        if total_frac > 0 and abs(total_frac - 1.0) > 1e-12:
            mol_fractions = [f / total_frac for f in mol_fractions]

        mixture_mw = sum(
            MOLAR_MASSES.get(comp, 0.0) * frac
            for comp, frac in zip(kept_components, mol_fractions)
        )

        payload: dict[str, Any] = {
            "ids": ids,
            "mol_fractions": mol_fractions,
            "MW": mixture_mw,
        }
        norm_kij = GasMixtureBuilder.normalize_custom_kij(custom_kij)
        if norm_kij:
            payload["custom_kij"] = norm_kij
        return payload

    @staticmethod
    def build_neqsim_input(composition_fraction: dict[str, float]) -> dict[str, float]:
        """
        NeqSim için gaz karışımı girişi oluşturur.
        NeqSim bileşen isimlerini kullanır (örn: 'methane', 'i-butane', 'CO2', 'H2S').
        Mole fraksiyonları döndürür (toplam = 1.0).
        """
        neqsim_comp: dict[str, float] = {}
        total_frac = 0.0

        for component, fraction in composition_fraction.items():
            if fraction <= 1e-12:
                continue
            neqsim_name = GasMixtureBuilder.NEQSIM_COMPONENT_MAP.get(component)
            if neqsim_name is None:
                logger.warning("NeqSim bileşen eşlemesi bulunamadı: '%s', atlanıyor.", component)
                continue
            neqsim_comp[neqsim_name] = neqsim_comp.get(neqsim_name, 0.0) + fraction
            total_frac += fraction

        if not neqsim_comp:
            raise FluidPropertyError("NeqSim için geçerli gaz bileşeni bulunamadı")

        # Normalize to sum = 1.0
        if abs(total_frac - 1.0) > 1e-9:
            for k in neqsim_comp:
                neqsim_comp[k] /= total_frac

        return neqsim_comp
