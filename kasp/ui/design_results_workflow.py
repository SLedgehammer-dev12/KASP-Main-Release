"""Design-results presentation helpers for the KASP UI."""

from __future__ import annotations

import math
from dataclasses import asdict, is_dataclass

from kasp.i18n import set_tr_text, tr


GRAPH_KEY_BY_LABEL = {
    "T-s Diyagramı": "ts_diagram",
    "T-s Diagram": "ts_diagram",
    "P-v Diyagramı": "pv_diagram",
    "P-v Diagram": "pv_diagram",
    "H-S (Mollier)": "hs_mollier",
    "Güç Dağılımı (Sankey)": "power_breakdown",
    "Power Flow (Sankey)": "power_breakdown",
    "k-Z Basınç Yolu": "kz_path",
    "k-Z Pressure Path": "kz_path",
    "Kademe Özeti": "stage_overview",
    "Stage Overview": "stage_overview",
    "Türbin Radarı": "performance_comparison",
    "Turbine Radar": "performance_comparison",
    "Yakınsama Dashboard": "convergence",
    "Convergence Dashboard": "convergence",
    "Cache Performansı": "cache_performance",
    "Cache Performance": "cache_performance",
}


def _fallback_sentence(results):
    """What replaced the chosen EOS; the ideal gas is only the last resort."""
    used = results.get("effective_eos")
    if used == "ideal_gas":
        return "Hiçbir hal denklemi çalışmadığı için ideal gaz yaklaşımı kullanıldı."
    if used and used != results.get("requested_eos"):
        return f"İstenen hal denklemi kullanılamadı; hesaplamada kullanılan: {used}."
    return "Termodinamik kütüphane bazı noktalarda yedek hesap yolu kullandı."


def build_consistency_info_html(results):
    if not results or not results.get("consistency_mode", False):
        return None

    converged_icon = "✓" if results.get("consistency_converged", False) else "⚠️"
    eff_tgt = float(results.get("poly_eff_target", 0.0) or 0.0)
    eff_conv = float(results.get("poly_eff_converged", 0.0) or 0.0)
    act_eff = float(results.get("actual_poly_efficiency", 0.0) or 0.0) * 100.0
    iters = int(results.get("consistency_iterations", 0) or 0)
    residual = float(results.get("final_residual", 0.0) or 0.0)

    info_text = (
        f"<b>Mod:</b> Tutarlı (Self-Consistent) {converged_icon}<br>"
        f"<b>Hedef Verim:</b> {eff_tgt:.2f}%<br>"
        f"<b>Yönteme Verilen Verim:</b> {eff_conv:.2f}%<br>"
        f"<b>Hesaplanan Verim:</b> {act_eff:.2f}%<br>"
        f"<b>İterasyon:</b> {iters}<br>"
        f"<b>Final Residual:</b> {residual:.4f}%"
    )

    if not results.get("consistency_converged", False):
        info_text += "<br><span style='color:orange;'>⚠️ Yakınsamadı; sonuç hedef verimi karşılamıyor!</span>"
    if results.get("fallback_used", False):
        info_text += "<br><span style='color:#b45309;'><b>Fallback:</b> " + _fallback_sentence(results) + "</span>"
    return info_text


def build_fallback_summary_lines(results):
    if not results.get("fallback_used", False):
        return []

    lines = ["Fallback Uyarısı: " + _fallback_sentence(results)]
    if results.get("fallback_stage_numbers"):
        stage_text = ", ".join(str(stage) for stage in results["fallback_stage_numbers"])
        lines.append(f"Etkilenen Kademeler: {stage_text}")
    if results.get("fallback_state_count"):
        lines.append(f"Benzersiz Fallback Durumu: {results['fallback_state_count']}")
    return lines


def build_method_convergence_summary_lines(results):
    convergence = results.get("method_convergence") or []
    if not convergence or results.get("method_converged", True):
        return []

    failed = [item for item in convergence if not item.get("converged", False)]
    if not failed:
        return []

    stage_text = ", ".join(str(item.get("stage")) for item in failed)
    reason_text = ", ".join(
        sorted({str(item.get("termination_reason") or "bilinmiyor") for item in failed})
    )
    return [
        "Metot Yakinsama Uyarisi: En az bir kademede son tahmin kullanildi.",
        f"Yakinsamayan Kademeler: {stage_text}",
        f"Neden: {reason_text}",
    ]


def build_fallback_info_html(results):
    if not results.get("fallback_used", False):
        return None

    html_lines = [
        "<b>Fallback Uyarısı:</b> " + _fallback_sentence(results)
    ]
    if results.get("fallback_stage_numbers"):
        stage_text = ", ".join(str(stage) for stage in results["fallback_stage_numbers"])
        html_lines.append(f"<b>Etkilenen Kademeler:</b> {stage_text}")
    if results.get("fallback_state_count"):
        html_lines.append(f"<b>Benzersiz Fallback Durumu:</b> {results['fallback_state_count']}")

    preview_states = results.get("fallback_states") or []
    if preview_states:
        preview_parts = []
        for state in preview_states[:3]:
            preview_parts.append(
                f"{state['pressure_bar_a']:.2f} bar(a) / {state['temperature_c']:.1f}°C"
            )
        html_lines.append(f"<b>Örnek Durumlar:</b> {'; '.join(preview_parts)}")

    return "<br>".join(html_lines)


def build_design_summary_text(summary, results):
    summary = summary or {}
    results = results or {}
    recommended_turbines = summary.get("recommended_turbines") or []
    recommended_turbine = recommended_turbines[0]["turbine"] if recommended_turbines else "Yok"
    fallback_lines = build_fallback_summary_lines(results)
    method_lines = build_method_convergence_summary_lines(results)
    proj_name = summary.get("project_name", "İsimsiz Proje")
    basic = summary.get("basic_parameters", {})
    cr = float(basic.get("compression_ratio", 0.0) or 0.0)
    tot_power = float(basic.get("total_power", 0.0) or 0.0)
    num_u = int(basic.get("num_units", 1) or 1)

    if results.get("consistency_mode", False):
        converged_text = "✓ Yakınsadı" if results.get("consistency_converged") else "⚠️ Yakınsamadı"
        eff_tgt = float(results.get("poly_eff_target", 0.0) or 0.0)
        eff_conv = float(results.get("poly_eff_converged", 0.0) or 0.0)
        iters = int(results.get("consistency_iterations", 0) or 0)
        summary_text = (
            "🔄 Mod: Tutarlı (Self-Consistent)\n"
            f"Proje: {proj_name}\n"
            f"Hedef Verim: {eff_tgt:.1f}% → "
            f"Yakınsanan: {eff_conv:.1f}% "
            f"({converged_text}, {iters} iter)\n"
            f"Sıkıştırma Oranı: {cr:.2f}\n"
            f"Toplam Güç: {tot_power:.0f} kW "
            f"({num_u} Ünite)\n"
            f"Önerilen Türbin: {recommended_turbine}"
        )
        extra_lines = fallback_lines + method_lines
        if extra_lines:
            summary_text += "\n" + "\n".join(extra_lines)
        return summary_text

    eff_metrics = summary.get("efficiency_metrics", {})
    poly_eff_inp = float(eff_metrics.get("poly_efficiency", 0.0) or 0.0) * 100.0
    summary_text = (
        "⚡ Mod: Hızlı\n"
        f"Proje: {proj_name}\n"
        f"Sıkıştırma Oranı: {cr:.2f}\n"
        f"Politropik Verim (Girdi): {poly_eff_inp:.1f}%\n"
        f"Toplam Güç İhtiyacı: {tot_power:.0f} kW "
        f"({num_u} Ünite)\n"
        f"Önerilen Türbin: {recommended_turbine}"
    )
    extra_lines = fallback_lines + method_lines
    if extra_lines:
        summary_text += "\n" + "\n".join(extra_lines)
    return summary_text


def get_selected_unit_value(unit, *keys, default=None):
    if isinstance(unit, dict):
        for key in keys:
            if key in unit:
                return unit[key]
        return default

    for key in keys:
        if hasattr(unit, key):
            return getattr(unit, key)
    return default


def describe_selected_turbine(unit):
    return {
        "turbine_name": get_selected_unit_value(unit, "turbine_name", "turbine", default="Bilinmiyor"),
        "available_power": get_selected_unit_value(unit, "available_power_kw", default=0.0),
        "iso_power": get_selected_unit_value(unit, "iso_power_kw", "iso_power", default=0.0),
        "site_heat_rate": get_selected_unit_value(unit, "site_heat_rate", default=0.0),
        "efficiency_rating": get_selected_unit_value(unit, "efficiency_rating", default="-"),
        "power_margin": get_selected_unit_value(unit, "power_margin_percent", default=0.0),
        "recommendation": get_selected_unit_value(unit, "recommendation_level", default="-"),
    }


def build_selected_turbine_labels(details):
    return {
        "turbine_name": str(details["turbine_name"]),
        "power": f"{details['available_power']:.0f} kW (ISO: {details['iso_power']:.0f} kW)",
        "efficiency": f"Isi Orani: {details['site_heat_rate']:.0f} kJ/kWh ({details['efficiency_rating']})",
        "margin": f"Guc: {details['power_margin']:.1f}%",
        "recommendation": str(details["recommendation"]),
    }


def serialize_selected_units(selected_units):
    serialized = []
    for unit in selected_units or []:
        if isinstance(unit, dict):
            serialized.append(unit)
        elif is_dataclass(unit):
            serialized.append(asdict(unit))
        else:
            serialized.append({"repr": str(unit)})
    return serialized


class DesignResultsPresenter:
    """Render design calculation results and related result views."""

    get_selected_unit_value = staticmethod(get_selected_unit_value)
    serialize_selected_units = staticmethod(serialize_selected_units)
    describe_selected_turbine = staticmethod(describe_selected_turbine)
    build_selected_turbine_labels = staticmethod(build_selected_turbine_labels)

    def __init__(self, window, *, engine, graph_manager):
        self.window = window
        self.engine = engine
        self.graph_manager = graph_manager

    @staticmethod
    def _qt_table_widget_item():
        from PyQt5.QtWidgets import QTableWidgetItem

        return QTableWidgetItem

    @staticmethod
    def _format_static_result(key, value):
        if key == "compression_ratio":
            return f"{value:.2f}"
        if key == "actual_poly_efficiency":
            return f"{value * 100:.2f}"
        return f"{value:.1f}"

    def apply_results(self, results, selected_units):
        if not results:
            return

        self.window.last_raw_results = results

        consistency_html = build_consistency_info_html(results)
        if consistency_html:
            self.window.consistency_info_group.setVisible(True)
            set_tr_text(self.window.consistency_info_label, consistency_html)
        else:
            self.window.consistency_info_group.setVisible(False)

        fallback_html = build_fallback_info_html(results)
        fallback_group = getattr(self.window, "fallback_info_group", None)
        fallback_label = getattr(self.window, "fallback_info_label", None)
        if fallback_group is not None and fallback_label is not None:
            if fallback_html:
                fallback_group.setVisible(True)
                set_tr_text(fallback_label, fallback_html)
            else:
                fallback_group.setVisible(False)

        warnings_group = getattr(self.window, "warnings_info_group", None)
        if warnings_group is not None:
            warnings_text = "\n".join(f"• {warning}" for warning in results.get("warnings") or [])
            self.window.warnings_info_label.setText(warnings_text)
            # Dil yenilemesi etiketi bu özellikten yeniden yazar; boş kalırsa uyarılar silinir
            self.window.warnings_info_label.setProperty("tr_text", warnings_text)
            warnings_group.setVisible(bool(warnings_text))

        for key, label in self.window.result_labels.items():
            if key not in results:
                continue
            value = results[key]
            if key in self.window.result_unit_combos:
                current_unit = self.window.result_unit_combos[key].currentText()
                self.update_single_result_unit(key, current_unit)
            else:
                label.setText(self._format_static_result(key, value))

        summary = self.engine.generate_summary_report(self.window.last_design_inputs, results, selected_units)
        self.window.summary_text.setText(build_design_summary_text(summary, results))

        self.populate_detailed_tables(results)
        self.populate_turbine_table(selected_units)
        # Grafik uretimi worker thread'de (P3-20)
        self._start_graph_generation(results, selected_units)

    def clear_results_ui(self):
        self.window.last_raw_results = None
        self.window.last_design_results_raw = {}
        self.window.last_selected_units = []
        self.window._graph_error = None

        for label in getattr(self.window, "result_labels", {}).values():
            if label is not None and hasattr(label, "setText"):
                label.setText("—")

        if hasattr(self.window, "summary_text") and self.window.summary_text is not None:
            self.window.summary_text.clear()

        for group_attr in ("consistency_info_group", "fallback_info_group", "warnings_info_group"):
            group = getattr(self.window, group_attr, None)
            if group is not None and hasattr(group, "setVisible"):
                group.setVisible(False)

        for table_attr in (
            "turbine_table",
            "thermo_table",
            "power_table",
            "fuel_table",
            "fallback_table",
            "dimless_table",
            "uncertainty_table",
        ):
            table = getattr(self.window, table_attr, None)
            if table is not None and hasattr(table, "setRowCount"):
                table.setRowCount(0)

        for label_attr in (
            "selected_turbine_label",
            "turbine_power_label",
            "turbine_efficiency_label",
            "turbine_margin_label",
            "turbine_recommendation_label",
        ):
            lbl = getattr(self.window, label_attr, None)
            if lbl is not None and hasattr(lbl, "setText"):
                lbl.setText("—")

        self._dispose_current_graphs()
        if hasattr(self.graph_manager, "clear_graphs"):
            try:
                self.graph_manager.clear_graphs()
            except Exception:
                self.graph_manager.current_graphs = {}
        elif hasattr(self.graph_manager, "current_graphs"):
            self.graph_manager.current_graphs = {}

        if hasattr(self.window, "graph_layout") and hasattr(self.window, "default_graph_label"):
            self.refresh_current_graph()

    def _dispose_current_graphs(self):
        old_graphs = getattr(self.graph_manager, "current_graphs", None) or {}
        for canvas in list(old_graphs.values()):
            if canvas is None:
                continue
            toolbar = getattr(canvas, "_toolbar", None)
            if toolbar is not None:
                try:
                    toolbar.setParent(None)
                    toolbar.deleteLater()
                except Exception:
                    pass
            try:
                canvas.setParent(None)
                if hasattr(canvas, "deleteLater"):
                    canvas.deleteLater()
            except Exception:
                pass

    def _start_graph_generation(self, results, selected_units):
        from PyQt5.QtCore import QThread
        from kasp.utils.workers import GraphGenerationWorker

        thread = QThread(self.window)
        worker = GraphGenerationWorker(
            self.graph_manager,
            self.window.last_design_inputs,
            results,
            selected_units,
            self.window,
        )
        worker.moveToThread(thread)
        self._graph_thread = thread
        self._graph_worker = worker
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_graphs_ready)
        worker.error.connect(self._on_graphs_error)
        worker.finished.connect(thread.quit)
        worker.error.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.start()

    def _on_graphs_ready(self, headless_graphs):
        try:
            self._dispose_current_graphs()
            wrapped = self.graph_manager.wrap_headless_graphs(
                headless_graphs, parent=getattr(self.window, "graph_widget", None)
            )
            if wrapped:
                self.graph_manager.current_graphs = wrapped
        except Exception as exc:
            self.window._graph_error = f"Grafik canvas hatasi: {exc}"
        self.window._graph_error = getattr(self.graph_manager, "_graph_error", None)
        self.refresh_current_graph()

    def _on_graphs_error(self, message):
        self.window._graph_error = message
        try:
            self.refresh_current_graph()
        except Exception:
            pass

    def update_single_result_unit(self, key, new_unit):
        if not getattr(self.window, "last_raw_results", None):
            return

        results = self.window.last_raw_results
        if key not in results or key not in self.window.result_labels:
            return

        value = results.get(key, 0)

        if key in ["power_unit_kw", "power_unit_total_kw"]:
            converted = self.engine.convert_result_value(value, "kW", new_unit, "power")
            self.window.result_labels[key].setText(f"{converted:.0f}")
            return

        if key == "head_kj_kg":
            converted = self.engine.convert_result_value(value, "kJ/kg", new_unit, "head")
            self.window.result_labels[key].setText(f"{converted:.2f}")
            return

        if key == "heat_rate":
            converted = self.engine.convert_result_value(value, "kJ/kWh", new_unit, "heat_rate")
            self.window.result_labels[key].setText(f"{converted:.0f}")
            return

        if key == "t_out":
            converted = self.engine.convert_result_value(value, "°C", new_unit, "temperature")
            self.window.result_labels[key].setText(f"{converted:.1f}")
            return

        if key in ["fuel_total_kgh", "fuel_unit_kgh"]:
            if value is None:
                self.window.result_labels[key].setText("-")
                return
            try:
                inputs = self.window.last_design_inputs or {}
                gas_comp = inputs.get("fuel_gas_comp") or inputs.get("gas_comp")
                eos_method = (self.window.last_design_inputs or {}).get("eos_method")
                fuel_gas_obj = None
                if gas_comp and eos_method:
                    fuel_gas_obj = self.engine._create_gas_object(gas_comp, eos_method)

                converted = self.engine.convert_result_value(
                    value,
                    "kg/h",
                    new_unit,
                    "fuel_flow",
                    fuel_gas_obj,
                    eos_method,
                    results.get("lhv"),
                )
                if new_unit in {"J/h", "cal/h"}:
                    self.window.result_labels[key].setText(f"{converted:.2e}")
                elif new_unit in {"Sm³/h", "Nm³/h"}:
                    self.window.result_labels[key].setText(f"{converted:.1f}")
                else:
                    self.window.result_labels[key].setText(f"{converted:.0f}")
            except Exception:
                self.window.result_labels[key].setText("N/A")

    def populate_turbine_table(self, selected_units):
        QTableWidgetItem = self._qt_table_widget_item()

        self.window.turbine_table.setRowCount(len(selected_units))
        for row, unit in enumerate(selected_units):
            details = describe_selected_turbine(unit)
            score = get_selected_unit_value(unit, "selection_score", default=0.0)
            self.window.turbine_table.setItem(row, 0, QTableWidgetItem(str(row + 1)))
            self.window.turbine_table.setItem(row, 1, QTableWidgetItem(str(details["turbine_name"])))
            self.window.turbine_table.setItem(row, 2, QTableWidgetItem(f"{details['available_power']:.0f}"))
            self.window.turbine_table.setItem(row, 3, QTableWidgetItem(f"{details['site_heat_rate']:.0f}"))
            self.window.turbine_table.setItem(row, 4, QTableWidgetItem(str(details["efficiency_rating"])))
            self.window.turbine_table.setItem(row, 5, QTableWidgetItem(f"{score:.1f}"))
            self.window.turbine_table.setItem(row, 6, QTableWidgetItem(str(details["recommendation"])))

    def populate_detailed_tables(self, results):
        QTableWidgetItem = self._qt_table_widget_item()

        thermo_props = ["Z", "rho", "k", "Cp", "Cv", "H", "S", "phase", "mu", "a"]
        units = ["-", "kg/m³", "-", "J/kg-K", "J/kg-K", "J/kg", "J/kg-K", "-", "Pa-s", "m/s"]
        display_names = ["Z Faktörü", "Yoğunluk", "İz. Üs (k)", "Cp (Özgül Isı)", "Cv (Özgül Isı)", "Entalpi (H)", "Entropi (S)", "Faz Durumu", "Viskozite", "Ses Hızı"]

        self.window.thermo_table.setRowCount(len(thermo_props))

        in_props = results.get("inlet_properties") or {}
        out_props = results.get("outlet_properties") or {}

        for index, (prop, unit, name) in enumerate(zip(thermo_props, units, display_names)):
            val_in = in_props.get(prop, 0)
            val_out = out_props.get(prop, 0)
            
            is_numeric = isinstance(val_in, (int, float)) and isinstance(val_out, (int, float)) and not isinstance(val_in, bool)
            if is_numeric:
                change = ((val_out - val_in) / val_in) * 100 if val_in != 0 else 0
                change_str = f"{change:+.1f}%"
                val_in_str = f"{val_in:.4e}" if prop in ["mu", "rho", "Cp", "Cv", "H", "S"] else f"{val_in:.3f}"
                val_out_str = f"{val_out:.4e}" if prop in ["mu", "rho", "Cp", "Cv", "H", "S"] else f"{val_out:.3f}"
            else:
                change_str = "-"
                val_in_str = str(val_in)
                val_out_str = str(val_out)

            self.window.thermo_table.setItem(index, 0, QTableWidgetItem(name))
            self.window.thermo_table.setItem(index, 1, QTableWidgetItem(val_in_str))
            self.window.thermo_table.setItem(index, 2, QTableWidgetItem(val_out_str))
            self.window.thermo_table.setItem(index, 3, QTableWidgetItem(unit))
            self.window.thermo_table.setItem(index, 4, QTableWidgetItem(change_str))

        self.window.power_table.setRowCount(4)
        power_data = [
            ("Gaz Gücü", results.get("power_gas_per_unit_kw", 0.0), results.get("power_gas_total_kw", 0.0)),
            ("Şaft Gücü", results.get("power_shaft_per_unit_kw", 0.0), results.get("power_shaft_total_kw", 0.0)),
            ("Motor Gücü (Gerekli)", results.get("power_unit_kw", 0.0), results.get("power_unit_total_kw", 0.0)),
            ("Mekanik Kayıp", results.get("mech_loss_per_unit_kw", 0.0), results.get("mech_loss_total_kw", 0.0)),
        ]

        for index, (name, per_unit, total) in enumerate(power_data):
            p_u = float(per_unit or 0.0)
            p_t = float(total or 0.0)
            self.window.power_table.setItem(index, 0, QTableWidgetItem(name))
            self.window.power_table.setItem(index, 1, QTableWidgetItem(f"{p_u:.0f} kW"))
            self.window.power_table.setItem(index, 2, QTableWidgetItem(f"{p_t:.0f} kW"))

        self.window.fuel_table.setRowCount(3)
        lhv_val = results.get("lhv")
        hhv_val = results.get("hhv")
        fuel_tot = results.get("fuel_total_kgh")

        lhv_str = f"{float(lhv_val):.0f} kJ/kg" if (lhv_val is not None and math.isfinite(float(lhv_val or 0.0))) else "-"
        hhv_str = f"{float(hhv_val):.0f} kJ/kg" if (hhv_val is not None and math.isfinite(float(hhv_val or 0.0))) else "-"
        fuel_str = f"{float(fuel_tot):.1f} kg/h" if (fuel_tot is not None and math.isfinite(float(fuel_tot or 0.0))) else "-"

        self.window.fuel_table.setItem(0, 0, QTableWidgetItem("LHV"))
        self.window.fuel_table.setItem(0, 1, QTableWidgetItem(lhv_str))
        self.window.fuel_table.setItem(1, 0, QTableWidgetItem("HHV"))
        self.window.fuel_table.setItem(1, 1, QTableWidgetItem(hhv_str))
        self.window.fuel_table.setItem(2, 0, QTableWidgetItem("Toplam Yakıt Akışı"))
        self.window.fuel_table.setItem(2, 1, QTableWidgetItem(fuel_str))

        # Fallback Karşılaştırması Tablosunu Doldur
        comparisons = results.get("fallback_comparison", [])
        if comparisons:
            self.window.fallback_table.setRowCount(len(comparisons) * 3)
            row_idx = 0
            for comp in comparisons:
                stage_name = comp.get("stage", "Performans")
                for method in comp.get("methods", []):
                    self.window.fallback_table.setItem(row_idx, 0, QTableWidgetItem(stage_name))
                    self.window.fallback_table.setItem(row_idx, 1, QTableWidgetItem(method["name"]))
                    self.window.fallback_table.setItem(row_idx, 2, QTableWidgetItem(f"{method['temp_k']:.2f} K ({method['temp_k']-273.15:.2f} °C)"))
                    self.window.fallback_table.setItem(row_idx, 3, QTableWidgetItem(str(method["iterations"])))
                    self.window.fallback_table.setItem(row_idx, 4, QTableWidgetItem(f"{method['residual']:.4f}"))
                    self.window.fallback_table.setItem(row_idx, 5, QTableWidgetItem(f"{method['time_ms']:.2f} ms"))
                    row_idx += 1
        else:
            self.window.fallback_table.setRowCount(1)
            self.window.fallback_table.setItem(0, 0, QTableWidgetItem("-"))
            self.window.fallback_table.setItem(0, 1, QTableWidgetItem("Fallback mekanizmasına düşülmedi."))

        # Boyutsuz Katsayılar
        dimless = None
        try:
            from kasp.core.aerodynamics import CompressorAerodynamics
            mass_flow = results.get("mass_flow_per_unit_kgs", 0)
            inlet_props = results.get("inlet_properties", {})
            dimless = CompressorAerodynamics.calculate_dimensionless_coeffs(results, inlet_props, mass_flow)
        except Exception:
            pass

        if dimless:
            dim_data = [
                (tr("ψ (Basınç katsayısı, varsayım)"), str(dimless["psi"])),
                (tr("φ (Debi katsayısı, varsayım)"), str(dimless["phi"])),
                ("Re (Reynolds sayısı)", str(dimless["Re"])),
                ("Ma (Çark ucu Mach)", str(dimless["Ma"])),
                (tr("Çark sayısı (tahmin)"), str(dimless["estimated_impellers"])),
                (tr("H_çark (kJ/kg)"), str(dimless["head_per_impeller_kj_kg"])),
                ("U_tahmini (m/s)", str(dimless["U_est_m_s"])),
                ("RPM_tahmini", str(dimless["RPM_est"])),
                ("D_ref (m)", str(dimless.get("D_ref_m", "-"))),
                (tr("Ns (Balje Özgül Hız, ψ ve φ varsayımından)"), str(dimless.get("Ns", "-"))),
                (tr("Ds (Balje Özgül Çap, ψ ve φ varsayımından)"), str(dimless.get("Ds", "-"))),
                ("H_kademe (kJ/kg)", str(dimless.get("head_stage_kj_kg", "-"))),
            ]
        else:
            dim_data = [("—", "Hesaplanamadı")]

        self.window.dimless_table.setRowCount(len(dim_data))
        for idx, (label, value) in enumerate(dim_data):
            self.window.dimless_table.setItem(idx, 0, QTableWidgetItem(label))
            self.window.dimless_table.setItem(idx, 1, QTableWidgetItem(value))

        # Belirsizlik Analizi
        uncertainty = results.get("uncertainty") or {}
        poly_unc = uncertainty.get("polytropic_efficiency", {})
        if poly_unc and poly_unc.get("value"):
            unc_data = [
                ("Politropik Verim", f"{poly_unc.get('value', 0):.4f} ± {poly_unc.get('expanded_uncertainty', 0):.4f} (%95 GA)"),
                ("Birleşik Belirsizlik (σ)", f"{poly_unc.get('combined_uncertainty', 0):.4f}"),
            ]
            breakdown = poly_unc.get("breakdown", {})
            for param, pct in sorted(breakdown.items(), key=lambda x: -x[1]):
                unc_data.append((f"  ↳ {param} katkısı", f"{pct:.1f}%"))
        else:
            reason = results.get("uncertainty_unavailable_reason") or "sonuçta belirsizlik değeri yok"
            unc_data = [("Belirsizlik", f"Hesaplanmadı: {reason}")]

        self.window.uncertainty_table.setRowCount(len(unc_data))
        for idx, (label, value) in enumerate(unc_data):
            self.window.uncertainty_table.setItem(idx, 0, QTableWidgetItem(label))
            self.window.uncertainty_table.setItem(idx, 1, QTableWidgetItem(value))

    def _get_current_graph_label(self):
        bg = getattr(self.window, "graph_button_group", None)
        if bg and bg.checkedButton():
            return bg.checkedButton().text()
        combo = getattr(self.window, "graph_combo", None)
        if combo:
            return combo.currentText()
        return "T-s Diyagramı"

    def refresh_current_graph(self, graph_label=None):
        current_graph_name = graph_label or self._get_current_graph_label()
        active_graphs = set((getattr(self.graph_manager, "current_graphs", None) or {}).values())
        active_toolbars = {getattr(c, "_toolbar", None) for c in active_graphs} - {None}

        for index in reversed(range(self.window.graph_layout.count())):
            item = self.window.graph_layout.takeAt(index)
            widget = item.widget()
            if widget:
                widget.setParent(None)
                if (
                    widget is not self.window.default_graph_label
                    and widget not in active_graphs
                    and widget not in active_toolbars
                    and hasattr(widget, "deleteLater")
                ):
                    widget.deleteLater()

        self.window.default_graph_label.setParent(self.window.graph_widget)
        self.window.default_graph_label.setVisible(True)

        if self.window.last_design_results_raw and self.graph_manager.current_graphs:
            graph_key = GRAPH_KEY_BY_LABEL.get(current_graph_name)
            canvas = self.graph_manager.current_graphs.get(graph_key)

            if canvas:
                canvas.setParent(self.window.graph_widget)
                self.window.default_graph_label.setVisible(False)
                toolbar = getattr(canvas, "get_toolbar", lambda p: None)(self.window.graph_widget)
                if toolbar is not None:
                    toolbar.setParent(self.window.graph_widget)
                    self.window.graph_layout.addWidget(toolbar)
                    toolbar.show()
                self.window.graph_layout.addWidget(canvas)
                if hasattr(canvas, "draw_idle"):
                    canvas.draw_idle()
                canvas.show()
                self._set_graph_description(current_graph_name)
            else:
                err = getattr(self.window, "_graph_error", None)
                msg = f"'{current_graph_name}' grafiği oluşturulamadı."
                if err:
                    msg += f"\nSebep: {err}"
                self.window.default_graph_label.setText(msg)
                self.window.graph_layout.addWidget(self.window.default_graph_label)
                self.window.default_graph_label.setVisible(True)
        else:
            err = getattr(self.window, "_graph_error", None)
            msg = "Henüz hesaplama yapılmadı."
            if err:
                msg += f"\nSebep: {err}"
            self.window.default_graph_label.setText(msg)
            self.window.graph_layout.addWidget(self.window.default_graph_label)

    def _set_graph_description(self, label):
        try:
            from kasp.i18n import is_english
        except ImportError:
            is_english = lambda: False
        en = is_english()
        desc_map = {
            "T-s Diyagramı": (
                "Sıkıştırma prosesini sıcaklık-entropi düzleminde gösterir. İzentropik (dikey) ve gerçek proses karşılaştırması.",
                "Shows the compression process on the temperature-entropy plane. Compares isentropic (vertical) vs actual process."
            ),
            "P-v Diyagramı": (
                "Basınç-özgül hacim düzleminde politropik ve izentropik sıkıştırma eğrileri. Gölgeli alan = sıkıştırma işi.",
                "Polytropic and isentropic compression curves on the pressure-specific volume plane. Shaded area = compression work."
            ),
            "H-S (Mollier)": (
                "Endüstri standardı Mollier diyagramı. ΔH_isen ve ΔH_actual oklarıyla entalpi farklarını gösterir.",
                "Industry-standard Mollier diagram. Shows enthalpy differences with ΔH_isen and ΔH_actual arrows."
            ),
            "Güç Dağılımı (Sankey)": (
                "Yakıt girişinden gaz gücüne enerji akışı. Her kayıp kademesi oransal olarak gösterilir.",
                "Energy flow from fuel input to gas power. Each loss stage is shown proportionally."
            ),
            "k-Z Basınç Yolu": (
                "Sıkıştırma boyunca k (Cp/Cv) ve Z (sıkıştırılabilirlik) değişimi. API 617 integral metodu referansı.",
                "Evolution of k (Cp/Cv) and Z (compressibility) along the compression path. API 617 integral method reference."
            ),
            "Kademe Özeti": (
                "Her kademe için P, T, η_poly, Head değerlerini karşılaştırmalı bar chart olarak sunar.",
                "Comparative bar charts of P, T, η_poly, Head values for each stage."
            ),
            "Türbin Radarı": (
                "3 eksenli radar grafik: Güç uygunluğu, Isıl verim, Tip skoru.",
                "3-axis radar chart: Power fitness, Thermal efficiency, Type score."
            ),
            "Yakınsama Dashboard": (
                "3 panelli: η yakınsaması, T çıkış sıcaklığı, logaritmik kalıntı (residual).",
                "3-panel dashboard: η convergence, T outlet temperature, logarithmic residual."
            ),
            "Cache Performansı": (
                "Termodinamik özellik önbelleği (LRU cache) isabet/ıskalama oranları ve bellek kullanım istatistikleri.",
                "Thermodynamic property cache (LRU) hit/miss ratios and memory utilization statistics."
            ),
        }
        # EN label fallback
        en_labels = {
            "T-s Diagram": "T-s Diyagramı", "P-v Diagram": "P-v Diyagramı",
            "Power Flow (Sankey)": "Güç Dağılımı (Sankey)", "k-Z Pressure Path": "k-Z Basınç Yolu",
            "Stage Overview": "Kademe Özeti", "Turbine Radar": "Türbin Radarı",
            "Convergence Dashboard": "Yakınsama Dashboard",
            "Cache Performance": "Cache Performansı",
        }
        tr_key = en_labels.get(label, label)
        pair = desc_map.get(tr_key)
        desc = pair[1] if (en and pair) else (pair[0] if pair else "")
        lbl = getattr(self.window, "graph_desc_label", None)
        if lbl and desc:
            lbl.setText(desc)

    def apply_selected_turbine_selection(self, selected_rows, selected_units):
        if not selected_rows or not selected_units:
            return

        row = selected_rows[0].row()
        if row >= len(selected_units):
            return

        details = describe_selected_turbine(selected_units[row])
        labels = build_selected_turbine_labels(details)
        self.window.selected_turbine_label.setText(labels["turbine_name"])
        self.window.turbine_power_label.setText(labels["power"])
        self.window.turbine_efficiency_label.setText(labels["efficiency"])
        self.window.turbine_margin_label.setText(labels["margin"])
        self.window.turbine_recommendation_label.setText(labels["recommendation"])
