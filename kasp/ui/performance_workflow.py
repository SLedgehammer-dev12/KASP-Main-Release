"""Performance evaluation helpers and controller for the KASP UI."""

from __future__ import annotations

import logging

from kasp.core.performance_corrections import calculate_site_correction_factors, optional_speed_rpm
from kasp.services.performance_service import compare_with_design, design_unit_reference
from kasp.i18n import set_tr_text, tr
from kasp.ui.design_input_binding import eos_method_from_ui_text, lhv_source_from_ui_text, parse_fuel_gas


def performance_ui_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def performance_eff_to_decimal(value, default=0.0):
    try:
        efficiency = float(value)
    except (TypeError, ValueError):
        return default
    return efficiency / 100.0 if efficiency > 1.0 else efficiency


def performance_pct_deviation(actual, expected):
    if actual is None or expected in (None, 0):
        return None
    return ((actual - expected) / expected) * 100.0


def convert_pressure_delta_to_kpa(value, unit):
    value = performance_ui_float(value, 0.0)
    normalized = str(unit or "kPa").lower()
    if normalized == "pa":
        return value / 1000.0
    if normalized == "kpa":
        return value
    if normalized == "mpa":
        return value * 1000.0
    if normalized in {"bar", "bar(a)", "bar(g)"}:
        return value * 100.0
    if normalized in {"psia", "psig"}:
        return value * 6.89476
    return value


def build_performance_report_inputs(ui_context, inputs, results, *, design_inputs=None):
    ui_context = ui_context or {}
    inputs = inputs or {}
    results = results or {}
    design_inputs = design_inputs or {}
    site_corrections = inputs.get("site_correction_inputs") or {}

    return {
        "unit_name": ui_context.get("unit_name") or "Performans Testi",
        "p_in": performance_ui_float(ui_context.get("p_in"), 0.0),
        "p_in_unit": ui_context.get("p_in_unit", "bar(g)"),
        "t_in": performance_ui_float(ui_context.get("t_in"), 0.0),
        "t_in_unit": ui_context.get("t_in_unit", "degC"),
        "p_out": performance_ui_float(ui_context.get("p_out"), 0.0),
        "p_out_unit": ui_context.get("p_out_unit", "bar(g)"),
        "t_out": performance_ui_float(ui_context.get("t_out"), 0.0),
        "t_out_unit": ui_context.get("t_out_unit", "degC"),
        "flow": performance_ui_float(ui_context.get("flow"), 0.0),
        "flow_unit": ui_context.get("flow_unit", "kg/s"),
        "flow_kgs": performance_ui_float(inputs.get("flow_kgs"), 0.0),
        "p1_pa": performance_ui_float(inputs.get("p1_pa"), 0.0),
        "p2_pa": performance_ui_float(inputs.get("p2_pa"), 0.0),
        "fuel_flow": results.get("fuel_cons_kg_h", 0.0),
        "fuel_flow_unit": "kg/h",
        "ambient_temp": site_corrections.get(
            "ambient_temp_c", design_inputs.get("ambient_temp", performance_ui_float(ui_context.get("t_in"), 0.0))
        ),
        "ambient_pressure": site_corrections.get(
            "ambient_pressure_kpa", design_inputs.get("ambient_pressure", 101.325)
        ),
        "humidity": site_corrections.get("relative_humidity_pct", design_inputs.get("humidity", 60.0)),
        "altitude": site_corrections.get("altitude_m", design_inputs.get("altitude", 0.0)),
        "performance_standard": site_corrections.get("standard", ui_context.get("performance_standard", "ASME PTC 10")),
        "site_correction_inputs": site_corrections,
        "test_speed_rpm": inputs.get("test_speed_rpm"),
        "design_speed_rpm": inputs.get("design_speed_rpm"),
    }


def build_performance_report_payload(
    report_inputs,
    raw_results,
    *,
    design_inputs=None,
    design_results=None,
):
    design_inputs = design_inputs or {}
    design_results = design_results or {}

    actual_poly_eff = performance_eff_to_decimal(raw_results.get("poly_eff", 0.0))
    actual_therm_eff = performance_eff_to_decimal(
        raw_results.get("actual_therm_eff", raw_results.get("turb_eff", 0.0)), None
    )
    actual_heat_rate = raw_results.get("actual_heat_rate", 0.0)
    actual_power = raw_results.get("shaft_power_kw", 0.0)
    correction_factors = raw_results.get("correction_factors") or calculate_site_correction_factors(
        report_inputs.get("site_correction_inputs", {})
    )
    corrected_power = raw_results.get("corrected_power_kw", actual_power)
    corrected_heat_rate = raw_results.get("corrected_heat_rate", actual_heat_rate)

    reference = design_unit_reference(design_results)
    verdict = compare_with_design(raw_results, reference)
    design_poly_eff = performance_eff_to_decimal(reference.get("poly_eff"), None)
    expected_therm_eff = performance_eff_to_decimal(design_inputs.get("therm_eff"), None)
    expected_heat_rate = design_results.get("heat_rate")
    expected_power = reference.get("shaft_power_kw")

    test_mass_flow = performance_ui_float(report_inputs.get("flow_kgs", report_inputs.get("flow", 0.0)), 0.0)
    fuel_flow_kgh = report_inputs.get("fuel_flow", 0.0)
    if fuel_flow_kgh is not None:  # None: not calculated, the process gas is not a fuel
        fuel_flow_kgh = performance_ui_float(fuel_flow_kgh, 0.0)
    compression_ratio = (
        performance_ui_float(report_inputs.get("p2_pa", report_inputs.get("p_out", 0.0)), 0.0)
        / max(performance_ui_float(report_inputs.get("p1_pa", report_inputs.get("p_in", 1.0)), 1.0), 1e-9)
    )
    poly_head = raw_results.get("poly_head_kj_kg", 0.0)

    perf_results = {
        "actual_poly_eff": actual_poly_eff,
        "actual_isentropic_eff": performance_eff_to_decimal(
            raw_results.get("actual_isentropic_eff", raw_results.get("isen_eff", 0.0))
        ),
        "design_poly_eff": design_poly_eff,
        "expected_poly_eff": design_poly_eff,
        "deviation_poly_eff": performance_pct_deviation(actual_poly_eff, design_poly_eff),
        "actual_therm_eff": actual_therm_eff,
        "expected_therm_eff": expected_therm_eff,
        "deviation_therm_eff": performance_pct_deviation(actual_therm_eff, expected_therm_eff),
        "actual_heat_rate": actual_heat_rate,
        "expected_heat_rate": expected_heat_rate,
        "deviation_heat_rate": performance_pct_deviation(actual_heat_rate, expected_heat_rate),
        "actual_power": actual_power,
        "expected_power": expected_power,
        "deviation_power": performance_pct_deviation(actual_power, expected_power),
        "corrected_power": corrected_power,
        "corrected_heat_rate": corrected_heat_rate,
        "deviation_corrected_power": performance_pct_deviation(corrected_power, expected_power),
        "deviation_corrected_heat_rate": performance_pct_deviation(corrected_heat_rate, expected_heat_rate),
        "test_conditions": {
            "mass_flow": test_mass_flow,
            "fuel_flow": fuel_flow_kgh,
            "compression_ratio": compression_ratio,
            "head": poly_head,
        },
        "corrected_values": {
            "power": corrected_power,
            "heat_rate": corrected_heat_rate,
            "correction_factors": correction_factors,
        },
        "corrected_driver_power_kw": raw_results.get("corrected_driver_power_kw"),
        "warnings": [*(raw_results.get("warnings") or []), *verdict["warnings"]],
        "uncertainty": raw_results.get("uncertainty"),
        "verdict_rows": verdict["verdict_rows"],
        "performance_status": verdict["performance_status"],
    }

    return report_inputs, perf_results


def get_driver_input_mode_state(use_turbine_efficiency, current_turb_eff="", current_fuel_cons=""):
    if use_turbine_efficiency:
        return {
            "turb_eff_enabled": True,
            "fuel_cons_enabled": False,
            "turb_eff_text": (current_turb_eff or "").strip() or "35.0",
            "fuel_cons_text": (current_fuel_cons or "").strip(),
        }
    return {
        "turb_eff_enabled": False,
        "fuel_cons_enabled": True,
        "turb_eff_text": (current_turb_eff or "").strip(),
        "fuel_cons_text": (current_fuel_cons or "").strip() or "500.0",
    }


class PerformanceInputBinder:
    """Collect and normalize performance inputs from the UI."""

    def __init__(self, window, *, engine, message_box_factory=None):
        self.window = window
        self.engine = engine
        self._message_box_factory = message_box_factory or self._qt_message_box

    @staticmethod
    def _qt_message_box():
        from PyQt5.QtWidgets import QMessageBox

        return QMessageBox

    def collect(self):
        eos_method, eos_error = eos_method_from_ui_text(self.window.eos_method_combo.currentText())
        if eos_error:
            self._message_box_factory().critical(self.window, "Hata", eos_error)
            return None, None

        try:
            try:
                gas_comp = self.window._get_gas_composition(strict=True)
            except TypeError:
                # Geriye donuk uyumluluk: strict parametresini bilmeyen cagrilar
                gas_comp = self.window._get_gas_composition()
        except ValueError as comp_err:
            self._message_box_factory().critical(self.window, "Hata", str(comp_err))
            return None, None
        total_percentage = sum(gas_comp.values())
        if abs(total_percentage - 100.0) > 0.01:
            QMessageBox = self._message_box_factory()
            reply = QMessageBox.warning(
                self.window,
                "Uyari",
                (
                    f"Gaz kompozisyonlari toplami %100 degil (su anki: %{total_percentage:.2f}).\n"
                    "Normalizasyon yapilsin mi?"
                ),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if reply == QMessageBox.Yes:
                self.window.normalize_composition()
                gas_comp = self.window._get_gas_composition()
            else:
                return None, None

        gas_obj = self.engine._create_gas_object(gas_comp, eos_method)
        p1_unit = self.window.perf_p1_unit_combo.currentText()
        t1_unit = self.window.perf_t1_unit_combo.currentText()
        p2_unit = self.window.perf_p2_unit_combo.currentText()
        t2_unit = self.window.perf_t2_unit_combo.currentText()
        flow_unit = self.window.perf_flow_unit_combo.currentText()
        ambient_temp_unit = self.window.perf_ambient_temp_unit_combo.currentText()
        ambient_pressure_unit = self.window.perf_ambient_pressure_unit_combo.currentText()
        inlet_loss_unit = self.window.perf_inlet_loss_unit_combo.currentText()
        exhaust_loss_unit = self.window.perf_exhaust_loss_unit_combo.currentText()

        ambient_temp_k = self.engine.convert_temperature_to_k(
            performance_ui_float(self.window.perf_ambient_temp_edit.text(), 15.0),
            ambient_temp_unit,
        )
        ambient_pressure_kpa = (
            self.engine.convert_pressure_to_pa(
                performance_ui_float(self.window.perf_ambient_pressure_edit.text(), 101.325),
                ambient_pressure_unit,
            )
            / 1000.0
        )

        # bar(g)/psig donusumlerinde gercek ortam basinci kullanilir (P1-6)
        ambient_pressure_pa = ambient_pressure_kpa * 1000.0
        fuel_gas_edit = getattr(self.window, "fuel_gas_edit", None)
        inputs = {
            "p1_pa": self.engine.convert_pressure_to_pa(
                float(self.window.perf_p1_edit.text()), p1_unit, ambient_pressure_pa=ambient_pressure_pa
            ),
            "t1_k": self.engine.convert_temperature_to_k(float(self.window.perf_t1_edit.text()), t1_unit),
            "p2_pa": self.engine.convert_pressure_to_pa(
                float(self.window.perf_p2_edit.text()), p2_unit, ambient_pressure_pa=ambient_pressure_pa
            ),
            "t2_k": self.engine.convert_temperature_to_k(float(self.window.perf_t2_edit.text()), t2_unit),
            "flow_kgs": self.engine.convert_flow_to_kgs(
                float(self.window.perf_flow_edit.text()),
                flow_unit,
                gas_obj,
                eos_method,
            ),
            "test_speed_rpm": optional_speed_rpm(self.window.perf_rpm_edit.text(), "Test devri"),
            "design_speed_rpm": optional_speed_rpm(self.window.perf_design_rpm_edit.text(), "Tasarım devri"),
            "mech_eff": float(self.window.perf_mech_eff_edit.text()),
            "driver_mode": "turb_eff" if self.window.radio_turb_eff.isChecked() else "fuel_cons",
            "driver_val": float(
                self.window.perf_turb_eff_edit.text()
                if self.window.radio_turb_eff.isChecked()
                else self.window.perf_fuel_cons_edit.text()
            ),
            "gas_comp": gas_comp,
            "fuel_gas_comp": parse_fuel_gas(fuel_gas_edit.text()) if fuel_gas_edit is not None else {},
            "eos_method": eos_method,
            "lhv_source": lhv_source_from_ui_text(self.window.perf_lhv_source_combo.currentText()),
            "site_correction_inputs": {
                "standard": self.window.perf_standard_combo.currentText(),
                "ambient_temp_c": ambient_temp_k - 273.15,
                "ambient_pressure_kpa": ambient_pressure_kpa,
                "relative_humidity_pct": performance_ui_float(self.window.perf_humidity_edit.text(), 60.0),
                "altitude_m": performance_ui_float(self.window.perf_altitude_edit.text(), 0.0),
                "inlet_pressure_loss_kpa": convert_pressure_delta_to_kpa(
                    self.window.perf_inlet_loss_edit.text(), inlet_loss_unit
                ),
                "exhaust_pressure_loss_kpa": convert_pressure_delta_to_kpa(
                    self.window.perf_exhaust_loss_edit.text(), exhaust_loss_unit
                ),
                "manual_power_factor": performance_ui_float(self.window.perf_manual_power_factor_edit.text(), 1.0),
                "manual_heat_rate_factor": performance_ui_float(
                    self.window.perf_manual_heat_rate_factor_edit.text(), 1.0
                ),
            },
        }
        return inputs, flow_unit


class PerformanceResultsPresenter:
    """Render performance results back to the UI."""

    def __init__(self, window):
        self.window = window

    def clear(self):
        for attr in (
            "perf_res_status",
            "perf_res_poly_eff",
            "perf_res_isen_eff",
            "perf_res_head",
            "perf_res_power_gas",
            "perf_res_power_shaft",
            "perf_res_corrected",
            "perf_res_fuel_or_eff",
        ):
            lbl = getattr(self.window, attr, None)
            if lbl is not None and hasattr(lbl, "setText"):
                lbl.setText("—")

    @staticmethod
    def _fmt(results, key, fmt, prefix="", missing="—"):
        """Sonuc degerini guvenle formatlar; eksik/None/sonlu-olmayan degerde `missing` doner."""
        raw = results.get(key)
        if raw is None:
            return missing
        try:
            value = float(raw)
        except (TypeError, ValueError):
            return missing
        if value != value or value in (float("inf"), float("-inf")):
            return missing
        return f"{prefix}{value:{fmt}}"

    def apply(self, results):
        results = results or {}
        fmt = self._fmt
        if hasattr(self.window, "perf_res_status"):
            set_tr_text(self.window.perf_res_status, (results.get("performance_status") or {}).get("status", "—"))
        poly_eff = fmt(results, "poly_eff", ".2f", "%")
        expanded = ((results.get("uncertainty") or {}).get("polytropic_efficiency") or {}).get("expanded_uncertainty")
        if expanded is not None:
            poly_eff = f"{poly_eff} ± {expanded * 100.0:.1f} puan (k=2)"
        set_tr_text(self.window.perf_res_poly_eff, poly_eff)
        self.window.perf_res_isen_eff.setText(fmt(results, "isen_eff", ".2f", "%"))
        self.window.perf_res_head.setText(fmt(results, "poly_head_kj_kg", ".1f"))
        self.window.perf_res_power_gas.setText(fmt(results, "gas_power_kw", ".0f"))
        self.window.perf_res_power_shaft.setText(
            f"Motor: {fmt(results, 'motor_power_kw', '.0f')} | Saft: {fmt(results, 'shaft_power_kw', '.0f')}"
        )
        if hasattr(self.window, "perf_res_corrected"):
            # Ortam düzeltmesi türbin gücüne uygulanır; PTC 10 seçiliyse yalnızca kompresör mil gücü vardır
            power_label, power_key = (
                ("Turbin Gucu", "corrected_driver_power_kw")
                if results.get("corrected_driver_power_kw") is not None
                else ("Kompresor Mil Gucu", "corrected_power_kw")
            )
            set_tr_text(
                self.window.perf_res_corrected,
                f"{power_label}: {fmt(results, power_key, '.0f')} kW | "
                f"Isi Orani: {fmt(results, 'corrected_heat_rate', '.0f')} kJ/kWh",
            )

        if self.window.radio_turb_eff.isChecked():
            self.window.perf_res_fuel_lbl.setText("Hesaplanan Yakit [kg/h]:")
            self.window.perf_res_fuel_or_eff.setText(fmt(results, "fuel_cons_kg_h", ".1f"))
        else:
            self.window.perf_res_fuel_lbl.setText("Hesaplanan Turbin Verimi:")
            self.window.perf_res_fuel_or_eff.setText(fmt(results, "turb_eff", ".1f", "%"))


class PerformanceEvaluationController:
    """Handle performance evaluation workflow outside the main window class."""

    def __init__(self, window, *, engine):
        self.window = window
        self.engine = engine
        self.logger = logging.getLogger(self.__class__.__name__)
        self.input_binder = PerformanceInputBinder(window, engine=engine)
        self.results_presenter = PerformanceResultsPresenter(window)

    def toggle_driver_inputs(self):
        current_turb = self.window.perf_turb_eff_edit.text() if hasattr(self.window, "perf_turb_eff_edit") else ""
        current_fuel = self.window.perf_fuel_cons_edit.text() if hasattr(self.window, "perf_fuel_cons_edit") else ""
        state = get_driver_input_mode_state(
            self.window.radio_turb_eff.isChecked(),
            current_turb_eff=current_turb,
            current_fuel_cons=current_fuel,
        )
        self.window.perf_turb_eff_edit.setEnabled(state["turb_eff_enabled"])
        self.window.perf_fuel_cons_edit.setEnabled(state["fuel_cons_enabled"])
        self.window.perf_turb_eff_edit.setText(state["turb_eff_text"])
        self.window.perf_fuel_cons_edit.setText(state["fuel_cons_text"])

    @staticmethod
    def _qt_message_box():
        from PyQt5.QtWidgets import QMessageBox

        return QMessageBox

    def _collect_report_context(self, flow_unit):
        return {
            "unit_name": self.window.project_name_edit.text() or "Performans Testi",
            "p_in": self.window.perf_p1_edit.text(),
            "p_in_unit": self.window.perf_p1_unit_combo.currentText(),
            "t_in": self.window.perf_t1_edit.text(),
            "t_in_unit": self.window.perf_t1_unit_combo.currentText(),
            "p_out": self.window.perf_p2_edit.text(),
            "p_out_unit": self.window.perf_p2_unit_combo.currentText(),
            "t_out": self.window.perf_t2_edit.text(),
            "t_out_unit": self.window.perf_t2_unit_combo.currentText(),
            "flow": self.window.perf_flow_edit.text(),
            "flow_unit": flow_unit,
            "performance_standard": self.window.perf_standard_combo.currentText(),
        }

    def build_report_payload(self, report_inputs, raw_results):
        return build_performance_report_payload(
            report_inputs,
            raw_results,
            design_inputs=self.window.last_design_inputs,
            design_results=self.window.last_design_results_raw,
        )

    def _set_perf_btn_enabled(self, enabled):
        btn = getattr(self.window, "verify_perf_btn", None)
        if btn is not None and hasattr(btn, "setEnabled"):
            btn.setEnabled(enabled)

    def run_evaluation(self):
        from kasp.security import Session

        QMessageBox = self._qt_message_box()
        if not Session.authorize("write"):
            QMessageBox.warning(
                self.window,
                "Yetki Yok",
                "Performans değerlendirmesi yapma yetkiniz yok.",
            )
            return

        perf_thread = getattr(self, "_perf_thread", None)
        if perf_thread is not None and hasattr(perf_thread, "isRunning") and perf_thread.isRunning():
            QMessageBox.warning(
                self.window,
                "Uyarı",
                "Zaten bir performans değerlendirmesi çalışıyor. Lütfen bekleyin.",
            )
            return

        try:
            inputs, flow_unit = self.input_binder.collect()
            if inputs is None:
                return

            standard = (inputs.get("site_correction_inputs") or {}).get("standard", "ASME PTC 10")
            self.window.append_log(f"[INFO] Performans degerlendirmesi baslatildi ({standard}).")
            # Hesabi UI thread'i disinda calistir (P3-20)
            self._start_performance_worker(inputs, flow_unit)

        except Exception as exc:
            self.logger.error("Performans degerlendirme UI hatasi: %s", exc)
            QMessageBox.critical(
                self.window,
                "Hata",
                f"Degerlendirme sirasinda hata olustu:\n{exc}",
            )

    def _start_performance_worker(self, inputs, flow_unit):
        from PyQt5.QtCore import QThread
        from kasp.utils.workers import PerformanceWorker

        thread = QThread(self.window)
        worker = PerformanceWorker(self.engine, inputs, self.window)
        worker.moveToThread(thread)
        # Referanslari koru (GC onleme)
        self._perf_thread = thread
        self._perf_worker = worker
        self._set_perf_btn_enabled(False)

        thread.started.connect(worker.run)
        worker.finished.connect(lambda results: self._on_perf_results(results, inputs, flow_unit))
        worker.error.connect(self._on_perf_error)
        worker.cancelled.connect(self._on_perf_cancelled)
        worker.finished.connect(thread.quit)
        worker.error.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.start()

    def _on_perf_results(self, results, inputs, flow_unit):
        self._set_perf_btn_enabled(True)
        try:
            report_inputs = build_performance_report_inputs(
                self._collect_report_context(flow_unit),
                inputs,
                results,
                design_inputs=self.window.last_design_inputs,
            )
            self.window.last_perf_inputs, self.window.last_perf_results = self.build_report_payload(
                report_inputs, results
            )
            status = self.window.last_perf_results["performance_status"]
            self.results_presenter.apply({**results, "performance_status": status})
            self.window.append_log("[SUCCESS] Performans degerlendirmesi basariyla tamamlandi.")
            self.window.append_log(f"[INFO] {tr('Performans Durumu')}: {status['status']} - {status['description']}")
            for warning in self.window.last_perf_results["warnings"]:
                self.window.append_log(f"[WARNING] {warning}")
        except Exception as exc:
            self._on_perf_error(str(exc))

    def _on_perf_error(self, message):
        self._set_perf_btn_enabled(True)
        self.window.last_perf_inputs = None
        self.window.last_perf_results = None
        self.results_presenter.clear()
        self.logger.error("Performans degerlendirme hatasi: %s", message)
        self._qt_message_box().critical(
            self.window,
            "Hata",
            f"Degerlendirme sirasinda hata olustu:\n{message}",
        )

    def _on_perf_cancelled(self):
        self._set_perf_btn_enabled(True)
        self.window.append_log("[INFO] Performans degerlendirmesi kullanici tarafindan durduruldu.")
