"""Helpers for binding design-input widgets to shared KASP contracts."""

from __future__ import annotations

import re

from kasp.core.constants import normalize_component
from kasp.core.contracts import get_design_input_defaults, normalize_design_inputs
from kasp.services.validation_service import fuel_gas_errors


def eos_method_from_ui_text(selected_text):
    """Translate a UI combo label into the engine eos_method code."""
    if not selected_text:
        return "coolprop", None

    raw = str(selected_text).strip()
    upper = raw.upper()

    if "KÜTÜPHANE YOK" in upper or "KUTUPHANE YOK" in upper:
        return None, "EOS Hatası: Geçerli bir EOS metodu seçiniz (Kütüphane yüklü değil)."

    if "NEQSIM" in upper:
        if any(w in upper for w in ("EKSIK", "YOK", "JAVA")):
            return None, "EOS Hatası: NeqSim kullanmak için Java (JRE/JDK) ve jpype1 kurmalı, neqsim.jar eklemelisiniz."
        return "neqsim", None

    if "DWSIM" in upper:
        if any(w in upper for w in ("EKSIK", "YOK")):
            return None, "EOS Hatası: DWSIM kütüphanesini kullanmak için pythonnet kurmalı ve DWSIM DTL DLL dosyasını eklemelisiniz (pip install pythonnet)."
        return "dwsim", None

    if "COOLPROP" in upper or "HEOS" in upper:
        return "coolprop", None
    if "THERMOPACK" in upper:
        return "thermopack", None
    if "GERG" in upper:
        return "gerg2008", None
    if "AGA8" in upper:
        # AGA8-DC92 (ISO 12213-2) boru gazı için referans; kompresör tasarımında dikkatli kullanılmalı
        return "aga8", None
    if "CCP" in upper:
        return "ccp", None
    if "PENG-ROBINSON" in upper or "PENG ROBINSON" in upper or "(PR)" in upper or upper == "PR":
        return "pr", None
    if "SRK" in upper or "SOAVE" in upper:
        return "srk", None

    normalized = raw.lower()
    if normalized in {"coolprop", "pr", "srk", "thermopack", "ccp", "dwsim", "neqsim", "aga8", "gerg2008"}:
        return normalized, None
    return normalized, f"EOS Hatası: Bilinmeyen veya yanlış eşleşen EOS metodu: {selected_text}"


_FUEL_ITEM = re.compile(
    r"\s*([A-Za-z][\w-]*(?: +[A-Za-z][\w-]*)*)(?:\s*[:=]\s*|\s+)(-?\d+(?:[.,]\d+)?)\s*%?\s*(?:[;,\n]|$)"
)


def parse_fuel_gas(text):
    """Read 'METHANE 95; ETHANE 5' into a composition; an empty text means the process gas."""
    text = (text or "").strip()
    fuel = {}
    position = 0
    while position < len(text):
        item = _FUEL_ITEM.match(text, position)
        if not item:
            raise ValueError(f"Yakıt gazı bileşimi okunamadı: '{text[position:].strip()}'. Örnek: METHANE 95; ETHANE 5")
        name = normalize_component(item.group(1))
        fuel[name] = fuel.get(name, 0.0) + float(item.group(2).replace(",", "."))
        position = item.end()
    errors = fuel_gas_errors({"fuel_gas_comp": fuel})
    if errors:
        raise ValueError(" ".join(errors))
    return fuel


def format_fuel_gas(fuel):
    return "; ".join(f"{name} {float(share):.15g}" for name, share in (fuel or {}).items())


def solver_method_from_ui_text(selected_text):
    """Translate a UI combo label into the engine solver_method code."""
    if not selected_text:
        return "auto"
    upper = str(selected_text).upper()
    if "BENCHMARK" in upper and "AUTO" not in upper:
        return "benchmark"
    if "AJ-NR" in upper or "AJ_NR" in upper:
        return "aj_nr"
    if "FD-NR" in upper or "FD_NR" in upper:
        return "fd_nr"
    if "BRENT" in upper:
        return "brent"
    return "auto"


def lhv_source_from_ui_text(selected_text):
    """Translate a UI combo label into the engine lhv source code."""
    if not selected_text:
        return "kasp"
    upper = str(selected_text).upper()
    if "THERMO" in upper:
        return "thermo"
    if "ISO 6976" in upper or "ISO6976" in upper:
        return "iso6976"
    return "kasp"


class DesignInputBinder:
    """Centralize widget <-> normalized design input mapping."""

    def __init__(self, window, *, thermo_loaded):
        self.window = window
        self.thermo_loaded = thermo_loaded

    def collect(self):
        """Collect normalized design inputs from the bound window widgets."""
        inputs = {}
        errors = []
        window = self.window

        inputs["project_name"] = window.project_name_edit.text()
        inputs["notes"] = window.project_notes_edit.toPlainText()

        inputs["p_in"] = window.p_in_edit.text()
        inputs["p_in_unit"] = window.p_in_unit_combo.currentText()
        inputs["t_in"] = window.t_in_edit.text()
        inputs["t_in_unit"] = window.t_in_unit_combo.currentText()
        inputs["p_out"] = window.p_out_edit.text()
        inputs["p_out_unit"] = window.p_out_unit_combo.currentText()
        inputs["flow"] = window.flow_edit.text()
        inputs["flow_unit"] = window.flow_unit_combo.currentText()
        inputs["num_units"] = window.num_units_spin.value()
        inputs["num_stages"] = window.num_stages_spin.value()
        inputs["intercooler_dp_pct"] = (
            window.ic_dp_spin.value() if window.num_stages_spin.value() > 1 else 0.0
        )

        try:
            inputs["intercooler_t"] = (
                float(window.ic_temp_edit.text()) if window.num_stages_spin.value() > 1 else 40.0
            )
        except ValueError:
            inputs["intercooler_t"] = 40.0

        eos_method, eos_error = eos_method_from_ui_text(window.eos_method_combo.currentText())
        if eos_error:
            errors.append(eos_error)
        elif eos_method:
            inputs["eos_method"] = eos_method

        inputs["solver_method"] = solver_method_from_ui_text(window.solver_method_combo.currentText())
        inputs["method"] = window.method_combo.currentText()
        inputs["lhv_source"] = lhv_source_from_ui_text(window.lhv_source_combo.currentText())

        try:
            inputs["poly_eff"] = float(window.poly_eff_edit.text())
            inputs["therm_eff"] = float(window.therm_eff_edit.text())
            inputs["mech_eff"] = float(window.mech_eff_edit.text())
        except ValueError:
            errors.append("Verimlilik değerleri (Politropik, Isıl, Mekanik) sayısal olmalıdır.")

        inputs["use_consistency_iteration"] = window.consistency_check.isChecked()
        inputs["max_consistency_iter"] = window.max_consistency_iter.value()
        inputs["consistency_tolerance"] = window.consistency_tolerance.value()

        try:
            try:
                gas_comp = window._get_gas_composition(strict=True)
            except TypeError:
                gas_comp = window._get_gas_composition()
        except ValueError as comp_err:
            errors.append(str(comp_err))
            gas_comp = {}
        total_percentage = sum(gas_comp.values())
        if not gas_comp:
            errors.append("Gaz kompozisyonu tanımlanmalıdır.")
        inputs["gas_comp"] = gas_comp

        fuel_gas_edit = getattr(window, "fuel_gas_edit", None)
        if fuel_gas_edit is not None:
            try:
                inputs["fuel_gas_comp"] = parse_fuel_gas(fuel_gas_edit.text())
            except ValueError as fuel_err:
                errors.append(str(fuel_err))

        # Saha kosullari ayri bir sozlesmedir (P1-6). Ozel ortam alani varsa onu kullan;
        # yoksa standart ISO ortam sicakligi (15.0 °C) varsay.
        from kasp.core.units import UnitSystem
        from kasp.core.exceptions import UnitConversionError

        ambient_temp_edit = getattr(window, "ambient_temp_edit", None)
        if ambient_temp_edit is not None:
            ambient_unit = getattr(window, "ambient_temp_unit_combo", None)
            ambient_unit = ambient_unit.currentText() if ambient_unit is not None else "°C"
            try:
                inputs["ambient_temp"] = UnitSystem.convert_temperature(
                    float(ambient_temp_edit.text()), ambient_unit, "°C"
                )
            except (ValueError, UnitConversionError):
                errors.append("Ortam sıcaklığı geçersiz.")
                inputs["ambient_temp"] = 15.0
        else:
            inputs["ambient_temp"] = 15.0
        inputs["ambient_pressure"] = 101.325
        inputs["altitude"] = 0
        inputs["humidity"] = 60

        if errors:
            raise ValueError("\n".join(errors))

        return normalize_design_inputs(inputs), total_percentage

    def apply(self, inputs):
        """Populate bound widgets from normalized design inputs."""
        normalized = normalize_design_inputs(inputs)
        window = self.window

        window.project_name_edit.setText(str(normalized.get("project_name", "")))
        window.project_notes_edit.setPlainText(normalized.get("notes", ""))
        window.p_in_edit.setText(str(normalized.get("p_in", "")))
        window.p_in_unit_combo.setCurrentText(normalized.get("p_in_unit", "bar(g)"))
        window.t_in_edit.setText(str(normalized.get("t_in", "")))
        window.t_in_unit_combo.setCurrentText(normalized.get("t_in_unit", "°C"))
        window.p_out_edit.setText(str(normalized.get("p_out", "")))
        window.p_out_unit_combo.setCurrentText(normalized.get("p_out_unit", "bar(a)"))
        window.flow_edit.setText(str(normalized.get("flow", "")))
        window.flow_unit_combo.setCurrentText(normalized.get("flow_unit", "Sm³/h"))
        window.num_units_spin.setValue(normalized.get("num_units", 1))
        window.num_stages_spin.setValue(normalized.get("num_stages", 1))
        window.ic_dp_spin.setValue(normalized.get("intercooler_dp_pct", 2.0))
        window.ic_temp_edit.setText(str(normalized.get("intercooler_t", 40.0)))

        self._apply_eos_method(normalized.get("eos_method", "coolprop"))
        self._apply_solver_method(normalized.get("solver_method", "auto"))
        window.method_combo.setCurrentText(normalized.get("method", "Metot 1: Ortalama Özellikler"))

        lhv_src = normalized.get("lhv_source", "kasp")
        if lhv_src == "thermo" and self.thermo_loaded:
            window.lhv_source_combo.setCurrentIndex(1)
        elif lhv_src == "iso6976":
            window.lhv_source_combo.setCurrentIndex(2)
        else:
            window.lhv_source_combo.setCurrentIndex(0)

        window.poly_eff_edit.setText(str(normalized.get("poly_eff", 90.0)))
        window.therm_eff_edit.setText(str(normalized.get("therm_eff", 35.0)))
        window.mech_eff_edit.setText(str(normalized.get("mech_eff", 98.0)))

        window.consistency_check.setChecked(normalized.get("use_consistency_iteration", False))
        window.max_consistency_iter.setValue(normalized.get("max_consistency_iter", 20))
        window.consistency_tolerance.setValue(normalized.get("consistency_tolerance", 0.1))

        self._apply_gas_composition(normalized.get("gas_comp", {}))
        fuel_gas_edit = getattr(window, "fuel_gas_edit", None)
        if fuel_gas_edit is not None:
            fuel_gas_edit.setText(format_fuel_gas(normalized.get("fuel_gas_comp")))
        return normalized

    def reset_to_defaults(self):
        """Reset the form to shared default inputs."""
        return self.apply(get_design_input_defaults())

    def _apply_eos_method(self, eos_method):
        window = self.window
        for index in range(window.eos_method_combo.count()):
            text = window.eos_method_combo.itemText(index)
            mapped, error = eos_method_from_ui_text(text)
            if error:
                continue
            if mapped == eos_method:
                window.eos_method_combo.setCurrentIndex(index)
                return
        if window.eos_method_combo.count():
            window.eos_method_combo.setCurrentIndex(0)

    def _apply_solver_method(self, solver_method):
        window = self.window
        for index in range(window.solver_method_combo.count()):
            text = window.solver_method_combo.itemText(index)
            mapped = solver_method_from_ui_text(text)
            if mapped == solver_method:
                window.solver_method_combo.setCurrentIndex(index)
                return
        if window.solver_method_combo.count():
            window.solver_method_combo.setCurrentIndex(0)

    def _apply_gas_composition(self, gas_comp):
        window = self.window
        window.composition_table.setRowCount(0)
        if not gas_comp:
            gas_comp = {
                "METHANE": 85.0,
                "ETHANE": 7.0,
                "PROPANE": 4.0,
                "NITROGEN": 2.0,
                "CARBONDIOXIDE": 2.0,
            }

        from PyQt5.QtCore import Qt
        from PyQt5.QtGui import QFont
        from PyQt5.QtWidgets import QComboBox, QTableWidgetItem
        from kasp.ui.responsive import scaled_font_pt

        cell_font = QFont()
        cell_font.setPointSize(scaled_font_pt(10))

        table_font = QFont()
        table_font.setPointSize(scaled_font_pt(11))

        for component_key, percentage in gas_comp.items():
            row = window.composition_table.rowCount()
            window.composition_table.insertRow(row)

            combo = QComboBox()
            combo.addItems(window.COMMON_COMPONENTS_DISPLAY)
            combo.setFont(cell_font)
            display_name = window.COOLPROP_GAS_MAP.get(component_key, component_key)
            if display_name in window.COMMON_COMPONENTS_DISPLAY:
                combo.setCurrentText(display_name)
            combo.setToolTip(f"Bileşen: {combo.currentText()}")
            combo.currentIndexChanged.connect(window._update_composition_total_label)

            window.composition_table.setCellWidget(row, 0, combo)

            percent_item = QTableWidgetItem(str(percentage))
            percent_item.setTextAlignment(Qt.AlignCenter)
            percent_item.setFont(table_font)
            window.composition_table.setItem(row, 1, percent_item)

        if hasattr(window, "gas_composition_workflow") and hasattr(window.gas_composition_workflow, "update_selected_gas_badge"):
            window.gas_composition_workflow.update_selected_gas_badge()
