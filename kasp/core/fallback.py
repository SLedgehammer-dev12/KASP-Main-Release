"""Akilli Fallback Mekanizmasi — EOS, Solver ve Metot katmanlarinda zincirleme fallback.

EosChain:      Kullanici EOS'u → gerg2008 → thermopack → pr → srk → aga8 → ideal gaz
SolverChain:   CoolProp flash → fd_nr → aj_nr → brent → k-tabanli formul
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from kasp.core.mixture import GasMixtureBuilder
from kasp.core.thermo_support import isentropic_exponent

logger = logging.getLogger(__name__)

FALLBACK_EOS_ORDER = ["gerg2008", "thermopack", "neqsim", "pr", "srk", "aga8"]
FALLBACK_SOLVER_ORDER = ["fd_nr", "aj_nr", "brent"]

# Izentropik sicaklik kok cozuculeri icin entropi artigi toleransi (J/kg/K)
ISENTROPIC_RESIDUAL_TOL = 5.0


class FallbackTracker:
    """Run bazinda fallback durumunu izler. begin_run_tracking ile sifirlanir.

    Durum thread-local tutulur: ayni cozucuyu paylasan eszamanli kosular
    birbirinin kirik-EOS listesini silmez/karistirmaz (P4-13). Disaridan
    dogrudan oznitelik erisimi (`tracker._broken_eos` vb.) calismaya devam eder.
    """

    def __init__(self):
        self._local = threading.local()

    def _state(self) -> dict[str, Any]:
        state = getattr(self._local, "state", None)
        if state is None:
            state = {
                "broken_eos": {},
                "broken_solvers": set(),
                "nonconverged_solvers": {},
                "eos_chain_log": [],
                "solver_chain_log": [],
            }
            self._local.state = state
        return state

    @property
    def _broken_eos(self) -> dict[str, str]:
        return self._state()["broken_eos"]

    @_broken_eos.setter
    def _broken_eos(self, value: dict[str, str]) -> None:
        self._state()["broken_eos"] = value

    @property
    def _broken_solvers(self) -> set[str]:
        return self._state()["broken_solvers"]

    @_broken_solvers.setter
    def _broken_solvers(self, value: set[str]) -> None:
        self._state()["broken_solvers"] = value

    @property
    def _nonconverged_solvers(self) -> dict[str, float]:
        return self._state()["nonconverged_solvers"]

    @_nonconverged_solvers.setter
    def _nonconverged_solvers(self, value: dict[str, float]) -> None:
        self._state()["nonconverged_solvers"] = value

    @property
    def eos_chain_log(self) -> list[dict[str, str]]:
        return self._state()["eos_chain_log"]

    @eos_chain_log.setter
    def eos_chain_log(self, value: list[dict[str, str]]) -> None:
        self._state()["eos_chain_log"] = value

    @property
    def solver_chain_log(self) -> list[dict[str, str]]:
        return self._state()["solver_chain_log"]

    @solver_chain_log.setter
    def solver_chain_log(self, value: list[dict[str, str]]) -> None:
        self._state()["solver_chain_log"] = value

    def reset(self):
        """Yalnizca cagiran thread'in durumunu sifirlar."""
        state = self._state()
        state["broken_eos"].clear()
        state["broken_solvers"].clear()
        state["nonconverged_solvers"].clear()
        state["eos_chain_log"].clear()
        state["solver_chain_log"].clear()

    def mark_eos_broken(self, eos: str, reason: str = ""):
        self._broken_eos[eos] = reason

    def is_eos_broken(self, eos: str) -> bool:
        return eos in self._broken_eos

    def eos_broken_reason(self, eos: str) -> str:
        return self._broken_eos.get(eos, "")

    def mark_solver_broken(self, solver: str):
        self._broken_solvers.add(solver)

    def is_solver_broken(self, solver: str) -> bool:
        return solver in self._broken_solvers

    def mark_solver_nonconverged(self, solver: str, residual: float):
        """Tolerans disi artiga ragmen kabul edilen cozuculeri isaretler (P0-3)."""
        self._nonconverged_solvers[solver] = float(residual)

    def solver_nonconverged_info(self) -> dict[str, float]:
        return dict(self._nonconverged_solvers)

    def log_eos_fallback(self, from_eos: str, to_eos: str, reason: str):
        entry = {"from": from_eos, "to": to_eos, "reason": reason}
        if not self.eos_chain_log or self.eos_chain_log[-1] != entry:
            self.eos_chain_log.append(entry)

    def log_solver_fallback(self, from_solver: str, to_solver: str, reason: str):
        entry = {"from": from_solver, "to": to_solver, "reason": reason}
        self.solver_chain_log.append(entry)


class EosChainBrokenError(Exception):
    """EosChain lock-in sonrasi kilitli EOS'un calismamasi durumunda firlatilir."""
    pass


class EosChain:
    """Akilli EOS fallback zinciri.

    Zincir: preferred_eos → gerg2008 → thermopack / neqsim → pr → srk → aga8 → ideal_gaz
    - Kirik EOS'lar atlanir (1 kez basarisiz = run boyunca isaretli)
    - Ilk calisan EOS kullanilir, sonrakiler denenmez
    - Stage lock-in: ilk basarili EOS kilitlenir, stage boyunca degismez
    - gas_obj formati her EOS icin otomatik donusturulur
    """

    def __init__(
        self,
        tracker: FallbackTracker,
        thermo_solver,
        *,
        raw_composition: dict[str, float],
        custom_kij: dict[str, float] | None = None,
    ):
        self._tracker = tracker
        self._solver = thermo_solver
        self._raw_composition = dict(raw_composition)
        self._custom_kij = dict(custom_kij) if custom_kij and isinstance(custom_kij, dict) else None
        self._gas_obj_cache: dict[str, Any] = {}
        self._comp_fractions: dict[str, float] | None = None
        self._locked_eos: str | None = None
        self._locked_fallback = False
        self._kept_nonconverged = tracker.solver_nonconverged_info()

    def update_composition(self, new_composition: dict[str, float]):
        """Ara-soğutucu VLE ayrışması sonrası aktif gaz kompozisyonunu günceller."""
        self._raw_composition = dict(new_composition)
        self._comp_fractions = None
        self._gas_obj_cache.clear()

    def _ensure_fractions(self) -> dict[str, float]:
        if self._comp_fractions is None:
            self._comp_fractions = GasMixtureBuilder.validate_and_normalize(
                self._raw_composition
            )
        return self._comp_fractions

    def _build_fallback_chain(self, preferred_eos: str) -> list[str]:
        fractions = self._ensure_fractions()
        water = fractions.get("WATER", 0.0) + fractions.get("H2O", 0.0)
        h2s = fractions.get("HYDROGENSULFIDE", 0.0) + fractions.get("H2S", 0.0)
        co2 = fractions.get("CARBONDIOXIDE", 0.0) + fractions.get("CO2", 0.0)

        is_polar = (water > 0.0005 or h2s > 0.005 or co2 > 0.05)
        if is_polar:
            base_order = ["neqsim", "gerg2008", "thermopack", "pr", "srk", "aga8"]
        else:
            base_order = FALLBACK_EOS_ORDER

        chain = [preferred_eos]
        for eos in base_order:
            if eos != preferred_eos:
                chain.append(eos)
        return chain

    def _build_gas_obj(self, eos: str):
        if eos in self._gas_obj_cache:
            return self._gas_obj_cache[eos]

        fractions = self._ensure_fractions()
        if eos == "coolprop":
            go = GasMixtureBuilder.build_coolprop_string(fractions)
        elif eos == "neqsim":
            go = GasMixtureBuilder.build_neqsim_input(fractions)
        elif eos in ("thermopack", "pr", "srk", "aga8", "gerg2008", "ccp", "dwsim"):
            go = GasMixtureBuilder.build_thermo_data(fractions, custom_kij=self._custom_kij)
        else:
            go = GasMixtureBuilder.build_thermo_data(fractions, custom_kij=self._custom_kij)

        self._gas_obj_cache[eos] = go
        return go

    def lock_broken(self) -> bool:
        """Kilitli EOS bu run içinde kırıldıysa o ana kadarki durumlar yeniden hesaplanmalıdır."""
        return self._locked_eos is not None and self._tracker.is_eos_broken(self._locked_eos)

    def reset_lock(self):
        """Yeni stage baslangicinda EOS kilitini kaldir."""
        self._locked_eos = None
        self._locked_fallback = False
        self._kept_nonconverged = self._tracker.solver_nonconverged_info()

    def restart(self):
        """Kilitli EOS kirildi: denemeyi ve onun yakinsamama kayitlarini at, siradaki EOS ile bastan basla."""
        self._tracker._nonconverged_solvers = self._kept_nonconverged
        self.reset_lock()

    def get_properties(self, P_pa: float, T_k: float, preferred_eos: str):
        # Stage lock-in: kilitli EOS varsa direkt onu kullan
        if self._locked_eos is not None:
            if not self._tracker.is_eos_broken(self._locked_eos):
                go = self._build_gas_obj(self._locked_eos)
                try:
                    state = self._solver._dispatch(P_pa, T_k, go, self._locked_eos)
                    if self._locked_fallback:
                        state.raw_props["fallback"] = True
                        state.raw_props["fallback_layer"] = "eos"
                        state.raw_props["fallback_from"] = preferred_eos
                        state.raw_props["fallback_to"] = self._locked_eos
                    return state
                except Exception as exc:
                    self._tracker.mark_eos_broken(self._locked_eos, str(exc))
                    logger.warning(
                        "⚠️ [EOS fallback] Kilitli EOS (%s) hesaplama sırasında başarısız oldu: %s. EosChainBrokenError tetikleniyor.",
                        self._locked_eos,
                        exc,
                    )
                    raise EosChainBrokenError(
                        f"Kilitli EOS ({self._locked_eos}) calismiyor: {exc}"
                    ) from exc
            # Kilitli EOS kirildi → hata firlat, stage yeniden baslatilsin
            raise EosChainBrokenError(
                f"Kilitli EOS ({self._locked_eos}) calismiyor: "
                f"{self._tracker.eos_broken_reason(self._locked_eos)}"
            )

        chain = self._build_fallback_chain(preferred_eos)

        first_error = None
        for eos in chain:
            if self._tracker.is_eos_broken(eos):
                continue

            gas_obj = self._build_gas_obj(eos)
            try:
                state = self._solver._dispatch(P_pa, T_k, gas_obj, eos)

                # Ilk basarili EOS'u kilitle — stage boyunca degismez
                self._locked_eos = eos
                if eos != preferred_eos:
                    self._locked_fallback = True

                if eos != preferred_eos:
                    reason = str(first_error or self._tracker.eos_broken_reason(preferred_eos) or "")
                    if not self._tracker.eos_chain_log or self._tracker.eos_chain_log[-1].get("to") != eos:
                        logger.warning(
                            "🔄 [EOS fallback] %s → %s: %s kullanilamiyor. Sonraki EOS deneniyor.",
                            preferred_eos,
                            eos,
                            reason or "bilinmeyen hata",
                        )
                    state.raw_props["fallback"] = True
                    state.raw_props["fallback_layer"] = "eos"
                    state.raw_props["fallback_from"] = preferred_eos
                    state.raw_props["fallback_to"] = eos
                    state.raw_props["fallback_reason"] = reason
                    self._tracker.log_eos_fallback(preferred_eos, eos, reason)

                return state

            except Exception as exc:
                first_error = exc
                self._tracker.mark_eos_broken(eos, str(exc))
                logger.debug(
                    "EOS zinciri: %s basarisiz (%s). Sonraki EOS deneniyor.",
                    eos,
                    exc,
                )

        # Tum EOS'lar basarisiz → ideal gaz (son care)
        logger.warning(
            "🔶 [EOS fallback] Tum EOS'lar basarisiz. Son care: Ideal Gaz."
        )
        gas_obj = self._build_gas_obj(preferred_eos)
        # Kirik EOS'lar burada calissa da denenmez: entalpi sifirlari farkli, durumlar karisirdi.
        state = self._solver._solve_fallback(P_pa, T_k, gas_obj, preferred_eos, retry_eos=False)
        state.raw_props["fallback"] = True
        state.raw_props["fallback_layer"] = "eos"
        state.raw_props["fallback_from"] = preferred_eos
        state.raw_props["fallback_to"] = "ideal_gas"
        state.raw_props["fallback_reason"] = str(first_error or "")
        self._tracker.log_eos_fallback(preferred_eos, "ideal_gas", str(first_error or ""))
        return state


class SolverChain:
    """Akilli cozucu fallback zinciri.

    Zincir: fd_nr → aj_nr → brent → k-tabanli formul
    - "auto" modda sirali dene
    - Kullanici secimi varsa sadece o denenir
    - Kirik cozuculer atlanir
    """

    def __init__(self, tracker: FallbackTracker):
        self._tracker = tracker

    def find_isentropic_temp(
        self,
        state_in,
        p_out: float,
        thermo_solver,
        gas_obj,
        eos: str,
        *,
        solver_method: str = "auto",
    ):
        from kasp.core.aerodynamics import CompressorAerodynamics

        if solver_method != "auto":
            # Kullanici secimi: yalnizca o cozucu denenir, ancak artigi dogrulanir
            T, residual = self._run_single(
                state_in, p_out, thermo_solver, gas_obj, eos, solver_method
            )
            self._validate_residual(solver_method, residual, preferred=solver_method)
            return T

        first_error = None
        candidates: list[tuple[float, str, float]] = []  # (residual, method, T)
        for method in FALLBACK_SOLVER_ORDER:
            if self._tracker.is_solver_broken(method):
                continue

            try:
                T, residual = self._run_single(
                    state_in, p_out, thermo_solver, gas_obj, eos, method
                )
                candidates.append((abs(residual), method, T))

                if abs(residual) <= ISENTROPIC_RESIDUAL_TOL:
                    if method != FALLBACK_SOLVER_ORDER[0]:
                        logger.warning(
                            "🔄 [Solver fallback] %s → %s: izentropik cozucu tolerans disi. Sonraki kabul edildi.",
                            FALLBACK_SOLVER_ORDER[0],
                            method,
                        )
                    return T
            except EosChainBrokenError:
                # The EOS failed, not the solver: the caller restarts with the next EOS.
                raise
            except Exception as exc:
                first_error = exc
                self._tracker.mark_solver_broken(method)
                logger.debug(
                    "Solver zinciri: %s basarisiz (%s). Sonraki deneniyor.",
                    method,
                    exc,
                )

        if candidates:
            # Hicbir cozucu toleransi saglamadi: en kucuk artiga sahip olani isaretleyerek dondur
            candidates.sort(key=lambda item: item[0])
            residual, method, T = candidates[0]
            self._tracker.mark_solver_nonconverged(method, residual)
            logger.warning(
                "⚠️ [Solver] Hicbir cozucu tolerans icinde yakinsamadi. En iyi sonuc %s (artık=%.3f J/kg/K) isaretlendi.",
                method,
                residual,
            )
            return T

        logger.warning(
            "🔶 [Solver fallback] Tum cozuculer basarisiz. Son care: k-tabanli formul."
        )
        self._tracker.log_solver_fallback("all", "k_formula", str(first_error or ""))
        return self._k_based_fallback(state_in, p_out)

    def _validate_residual(self, method: str, residual, *, preferred: str):
        if residual is None:
            return
        if abs(residual) > ISENTROPIC_RESIDUAL_TOL:
            self._tracker.mark_solver_nonconverged(method, abs(residual))
            logger.warning(
                "⚠️ [Solver] %s tolerans disi artık (%.3f J/kg/K > %.1f) kabul edildi (isaretlendi).",
                method,
                abs(residual),
                ISENTROPIC_RESIDUAL_TOL,
            )

    def _run_single(
        self, state_in, p_out: float, thermo_solver, gas_obj, eos: str, method: str
    ) -> tuple[float, float]:
        from kasp.core.aerodynamics import CompressorAerodynamics

        if method == "fd_nr":
            T, _, residual = CompressorAerodynamics.calculate_isentropic_temp_fd_nr(
                state_in, p_out, thermo_solver, gas_obj, eos
            )
        elif method == "aj_nr":
            T, _, residual = CompressorAerodynamics.calculate_isentropic_temp_aj_nr(
                state_in, p_out, thermo_solver, gas_obj, eos
            )
        elif method == "brent":
            T, _, residual = CompressorAerodynamics.calculate_isentropic_temp_brent(
                state_in, p_out, thermo_solver, gas_obj, eos
            )
        else:
            raise ValueError(f"Bilinmeyen cozucu: {method}")

        return T, residual

    def _k_based_fallback(self, state_in, p_out: float) -> float:
        k = max(1.001, isentropic_exponent(state_in))
        p_in = max(1.0, float(getattr(state_in, "P", 1.0) or 1.0))
        p_out_safe = max(p_in, float(p_out or p_in))
        pr = max(1.0, p_out_safe / p_in)
        n_isen = (k - 1.0) / k
        t_in = max(1.0, float(getattr(state_in, "T", 288.15) or 288.15))
        return t_in * (pr**n_isen)
