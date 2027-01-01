"""Gas-composition helpers and controller for the KASP UI."""

from __future__ import annotations

import logging


DEFAULT_NATURAL_GAS_COMPOSITION = {
    "METHANE": 85.0,
    "ETHANE": 7.0,
    "PROPANE": 4.0,
    "NITROGEN": 2.0,
    "CARBONDIOXIDE": 2.0,
}


def standard_composition_for_gas(gas_name):
    """Return a standard composition dict for a selected gas label."""
    normalized = (gas_name or "").casefold()

    if "methane" in normalized:
        return {"METHANE": 100.0}
    if "ethane" in normalized:
        return {"ETHANE": 100.0}
    if "propane" in normalized:
        return {"PROPANE": 100.0}
    if "nitrogen" in normalized:
        return {"NITROGEN": 100.0}
    if "carbon dioxide" in normalized:
        return {"CARBONDIOXIDE": 100.0}
    # H2S kontrolu "hydrogen" kontrolunden ONCE gelmeli (P1-9)
    if "hydrogen sulfide" in normalized or "hydrogen sulphide" in normalized or "h2s" in normalized:
        return {"HYDROGENSULFIDE": 100.0}
    if "hydrogen" in normalized:
        return {"HYDROGEN": 100.0}
    if "water" in normalized or normalized.startswith("su"):
        return {"WATER": 100.0}
    if normalized == "air":
        return {"NITROGEN": 78.0, "OXYGEN": 21.0, "ARGON": 1.0}
    return dict(DEFAULT_NATURAL_GAS_COMPOSITION)


def normalize_percentage_values(values):
    """Normalize percentage values so their sum becomes 100.0."""
    clipped_values = [max(0.0, value) for value in values]
    total = sum(clipped_values)
    if total <= 0:
        raise ValueError("Tüm bileşen yüzdeleri sıfır veya boş. Normalize edilecek değer yok.")
    return [(value / total) * 100.0 for value in clipped_values], total


def build_total_label_state(total):
    """Return text and state for the live composition-total label."""
    diff = abs(total - 100.0)
    if diff < 0.01:
        return (
            f"Toplam: {total:.2f}%  ✔",
            "valid",
        )
    if diff < 1.0:
        return (
            f"Toplam: {total:.2f}%  ⚠ (%100'e yakın)",
            "warning",
        )
    return (
        f"Toplam: {total:.2f}%  ✘ (100.00% olmalı!)",
        "invalid",
    )


def get_smart_eos_recommendation(gas_comp: dict) -> str:
    """
    Gaz kompozisyonuna göre en uygun EoS motoru tavsiyesini belirler.
    gas_comp: {"METHANE": 86.5, "ETHANE": 6.2, ...}
    """
    if not gas_comp:
        return "💡 <b>EoS Önerisi:</b> Gaz kompozisyonu giriniz."

    total_pct = sum(gas_comp.values())
    if total_pct <= 0:
        return "💡 <b>EoS Önerisi:</b> Gaz kompozisyonu giriniz."

    norm_comp = {str(k).upper(): float(v) / total_pct * 100.0 for k, v in gas_comp.items()}

    # 1. Saf akışkan kontrolü (tek bileşen >= %99)
    if len(norm_comp) == 1 or max(norm_comp.values()) >= 99.0:
        main_comp = max(norm_comp, key=norm_comp.get)
        return f"💡 <b>Saf Akışkan ({main_comp}):</b> CoolProp (HEOS) en yüksek teorik hassasiyeti sağlar."

    # 2. Polar / Nemli / Asit Gazı kontrolü
    water_pct = norm_comp.get("WATER", 0.0) + norm_comp.get("H2O", 0.0)
    h2s_pct = norm_comp.get("HYDROGENSULFIDE", 0.0) + norm_comp.get("H2S", 0.0)
    co2_pct = norm_comp.get("CARBONDIOXIDE", 0.0) + norm_comp.get("CO2", 0.0)

    if water_pct > 0.05 or h2s_pct > 0.5 or co2_pct > 5.0:
        if water_pct > 0.05 or h2s_pct > 0.5:
            return "💡 <b>Polar / Asit Gazı:</b> Su/H₂S içeren akışkanlar için <b>Equinor NeqSim (SRK-CPA)</b> önerilir."
        else:
            return f"💡 <b>Yüksek CO₂ (%{co2_pct:.1f}):</b> En düşük Z sapmasını <b>GERG-2008</b> verir."

    h2_pct = norm_comp.get("HYDROGEN", 0.0) + norm_comp.get("H2", 0.0)
    if h2_pct > 5.0:
        return f"💡 <b>Hidrojen Karışımı (%{h2_pct:.1f} H₂):</b> En düşük Z sapmasını <b>GERG-2008</b> verir."

    # 3. Zengin Hidrokarbon / Ağır Fraksiyon kontrolü (C6+ > 0.25% veya C3+ > 10% veya Methane < 85%)
    heavy_c6 = (
        norm_comp.get("HEXANE", 0.0) +
        norm_comp.get("HEPTANE", 0.0) +
        norm_comp.get("OCTANE", 0.0) +
        norm_comp.get("NONANE", 0.0) +
        norm_comp.get("DECANE", 0.0)
    )
    c3_plus = sum(
        v for k, v in norm_comp.items()
        if k in ["PROPANE", "ISOBUTANE", "BUTANE", "ISOPENTANE", "PENTANE", "HEXANE", "HEPTANE", "OCTANE", "NONANE", "DECANE"]
    )
    methane_pct = norm_comp.get("METHANE", 0.0)

    if heavy_c6 > 0.25 or c3_plus > 10.0 or methane_pct < 85.0:
        return "💡 <b>Zengin Gaz (C1–C6+):</b> Tek fazlı gazda en düşük Z sapmasını <b>GERG-2008</b> verir."

    # 4. Kuru Boru Hattı Satış Gazı (Methane >= 85%, C6+ <= 0.25%)
    return "💡 <b>Kuru Satış Gazı:</b> <b>SINTEF thermopack (PR)</b>, <b>CoolProp</b> veya <b>AGA8-DC92</b> uygundur."


def get_smart_method_recommendation(
    gas_comp: dict,
    p_in: float = None,
    p_out: float = None,
    pr: float = None,
) -> str:
    """
    Gaz kompozisyonuna ve proses koşullarına (basınç oranı, sıcaklık) göre en uygun
    Sıkıştırma Yolu Yöntemi (Path Method) tavsiyesini belirler.
    """
    if not gas_comp:
        return "💡 <b>Metot Önerisi:</b> Gaz kompozisyonu giriniz."

    total_pct = sum(gas_comp.values())
    if total_pct <= 0:
        return "💡 <b>Metot Önerisi:</b> Gaz kompozisyonu giriniz."

    norm_comp = {str(k).upper(): float(v) / total_pct * 100.0 for k, v in gas_comp.items()}

    # Basınç oranı (PR) hesapla (verilmişse)
    calc_pr = pr
    if calc_pr is None and p_in is not None and p_out is not None and p_in > 0:
        calc_pr = p_out / p_in

    # 1. Saf akışkan kontrolü (tek bileşen >= %99)
    if len(norm_comp) == 1 or max(norm_comp.values()) >= 99.0:
        return "💡 <b>Saf Akışkan:</b> Hızlı ve tam fiziksel doğruluk için <b>Metot 4 (Doğrudan H-S)</b> veya <b>Metot 5 (Huntington-RK45)</b> önerilir."

    # 2. Polar / Nemli / Asit Gazı kontrolü (H2O, H2S, CO2)
    water_pct = norm_comp.get("WATER", 0.0) + norm_comp.get("H2O", 0.0)
    h2s_pct = norm_comp.get("HYDROGENSULFIDE", 0.0) + norm_comp.get("H2S", 0.0)
    co2_pct = norm_comp.get("CARBONDIOXIDE", 0.0) + norm_comp.get("CO2", 0.0)

    if water_pct > 0.05 or h2s_pct > 0.5 or co2_pct > 5.0:
        return "💡 <b>Polar / Asit Gazı:</b> Entalpi-entropi dengesini doğrudan çözen <b>Metot 4 (Doğrudan H-S)</b> veya <b>Metot 5 (Huntington-RK45)</b> önerilir."

    # 3. Zengin Hidrokarbon / Ağır Fraksiyon kontrolü (C6+ > 0.25% veya C3+ > 10% veya Methane < 85%)
    heavy_c6 = (
        norm_comp.get("HEXANE", 0.0) +
        norm_comp.get("HEPTANE", 0.0) +
        norm_comp.get("OCTANE", 0.0) +
        norm_comp.get("NONANE", 0.0) +
        norm_comp.get("DECANE", 0.0)
    )
    c3_plus = sum(
        v for k, v in norm_comp.items()
        if k in ["PROPANE", "ISOBUTANE", "BUTANE", "ISOPENTANE", "PENTANE", "HEXANE", "HEPTANE", "OCTANE", "NONANE", "DECANE"]
    )
    methane_pct = norm_comp.get("METHANE", 0.0)

    if heavy_c6 > 0.25 or c3_plus > 10.0 or methane_pct < 85.0:
        return "💡 <b>Zengin Gaz (C1–C6+):</b> Sürekli diferansiyel yol için <b>Metot 5 (Huntington-RK45)</b> veya <b>Metot 4 (Doğrudan H-S)</b> önerilir."

    # 4. Yüksek Basınç Oranı (PR >= 2.5)
    if calc_pr is not None and calc_pr >= 2.5:
        return f"💡 <b>Yüksek Basınç Oranı (PR={calc_pr:.2f}):</b> Ayrık durum türevleri için <b>Metot 6 (Schultz 3-Üslü)</b> veya <b>Metot 5 (Huntington-RK45)</b> önerilir."

    # 5. Kuru Boru Hattı Satış Gazı
    return "💡 <b>Kuru Satış Gazı:</b> <b>Metot 5 (Huntington-RK45)</b>, <b>Metot 4 (Doğrudan H-S)</b> veya <b>Metot 6 (Schultz 3-Üslü)</b> önerilir."


def extract_gas_composition(entries, display_to_key, strict=False):
    """Build a component->percentage dict from UI table entries.

    Ayni bilesen birden fazla satirda girilirse degerler TOPLANIR. Gecersiz
    (sayisal olmayan / negatif) degerler ``strict=True`` ise ValueError ile
    reddedilir; degilse yalnizca atlanir (canli toplam etiketi icin).
    """
    gas_comp = {}
    invalid = []
    for display_name, percentage_text in entries:
        display_name = (display_name or "").strip()
        raw_text = (percentage_text or "").strip().replace(",", ".")
        if not display_name or not raw_text:
            continue

        try:
            percentage = float(raw_text)
        except ValueError:
            invalid.append(f"{display_name}: '{percentage_text}' sayısal değil")
            continue

        if percentage < 0:
            invalid.append(f"{display_name}: negatif değer {percentage}")
            continue

        if percentage == 0:
            continue

        component_key = display_to_key.get(display_name, display_name.upper())
        gas_comp[component_key] = gas_comp.get(component_key, 0.0) + percentage

    if invalid and strict:
        raise ValueError("Geçersiz gaz kompozisyonu girişleri: " + "; ".join(invalid))
    return gas_comp


class GasCompositionController:
    """Handle gas-composition UI workflows outside the main window class."""

    def __init__(self, window):
        self.window = window
        self.logger = logging.getLogger(self.__class__.__name__)

    @staticmethod
    def _qt_widgets():
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QComboBox, QMessageBox, QTableWidgetItem

        return Qt, QComboBox, QMessageBox, QTableWidgetItem

    def _table_entries(self):
        entries = []
        for row in range(self.window.composition_table.rowCount()):
            component_combo = self.window.composition_table.cellWidget(row, 0)
            percentage_item = self.window.composition_table.item(row, 1)
            entries.append(
                (
                    component_combo.currentText() if component_combo else "",
                    percentage_item.text() if percentage_item else "",
                )
            )
        return entries

    def _populate_table(self, composition):
        Qt, QComboBox, _, QTableWidgetItem = self._qt_widgets()
        from PyQt5.QtGui import QFont
        from kasp.ui.responsive import scaled_font_pt

        cell_font = QFont()
        cell_font.setPointSize(scaled_font_pt(10))

        table_font = QFont()
        table_font.setPointSize(scaled_font_pt(11))

        self.window.composition_table.setRowCount(len(composition))
        for row, (component_key, percentage) in enumerate(composition.items()):
            display_name = self.window.COOLPROP_GAS_MAP.get(component_key, component_key)

            combo = QComboBox()
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(8)
            combo.addItems(self.window.COMMON_COMPONENTS_DISPLAY)
            combo.setFont(cell_font)
            if display_name in self.window.COMMON_COMPONENTS_DISPLAY:
                combo.setCurrentText(display_name)
            combo.setToolTip(f"Bileşen: {combo.currentText()}")
            combo.currentIndexChanged.connect(self.update_total_label)
            self.window.composition_table.setCellWidget(row, 0, combo)

            percent_item = QTableWidgetItem(str(percentage))
            percent_item.setTextAlignment(Qt.AlignCenter)
            percent_item.setFont(table_font)
            self.window.composition_table.setItem(row, 1, percent_item)

        self.update_total_label()

    def update_selected_gas_badge(self, gas_name=None):
        """Update the high-visibility badge card for the active gas."""
        if not hasattr(self.window, "selected_gas_badge") or self.window.selected_gas_badge is None:
            return

        if gas_name is None and hasattr(self.window, "gas_combo") and self.window.gas_combo:
            gas_name = self.window.gas_combo.currentText()

        gas_name = gas_name or "Özel Karışım"

        if gas_name == "Özel Karışım":
            badge_text = "🔹 Özel Karışım (Kullanıcı Tanımlı)"
            gas_type = "custom"
        elif gas_name == "Air":
            badge_text = "🔵 Standart Kuru Hava (N₂ %78, O₂ %21, Ar %1)"
            gas_type = "mixture"
        else:
            std_comp = standard_composition_for_gas(gas_name)
            if len(std_comp) == 1 and 100.0 in std_comp.values():
                badge_text = f"🟢 Saf Akışkan: {gas_name} (%100)"
                gas_type = "pure"
            else:
                comp_count = len(std_comp)
                badge_text = f"🔵 Doğal Gaz Karışımı ({comp_count} Bileşen)"
                gas_type = "mixture"

        self.window.selected_gas_badge.setText(badge_text)
        self.window.selected_gas_badge.setProperty("gasType", gas_type)
        if hasattr(self.window.selected_gas_badge, "style"):
            self.window.selected_gas_badge.style().unpolish(self.window.selected_gas_badge)
            self.window.selected_gas_badge.style().polish(self.window.selected_gas_badge)

        if hasattr(self.window, "gas_combo") and self.window.gas_combo:
            self.window.gas_combo.setToolTip(f"Seçili Gaz: {gas_name}")

    def on_gas_selection_changed(self, gas_name):
        if gas_name != "Özel Karışım":
            self.load_standard_gas_composition(gas_name)
        elif hasattr(self.window, "composition_table") and self.window.composition_table.rowCount() <= 1:
            self.load_standard_gas_composition("Doğal Gaz")
        self.update_selected_gas_badge(gas_name)

    def load_standard_gas_composition(self, gas_name):
        self._populate_table(standard_composition_for_gas(gas_name))

    def add_component_row(self):
        Qt, QComboBox, _, QTableWidgetItem = self._qt_widgets()
        from PyQt5.QtGui import QFont
        from kasp.ui.responsive import scaled_font_pt

        cell_font = QFont()
        cell_font.setPointSize(scaled_font_pt(10))

        table_font = QFont()
        table_font.setPointSize(scaled_font_pt(11))

        row_count = self.window.composition_table.rowCount()
        self.window.composition_table.insertRow(row_count)

        combo = QComboBox()
        combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(8)
        combo.addItems(self.window.COMMON_COMPONENTS_DISPLAY)
        combo.setFont(cell_font)
        combo.setToolTip("Bileşen seçiniz")
        combo.currentIndexChanged.connect(self.update_total_label)
        self.window.composition_table.setCellWidget(row_count, 0, combo)

        percent_item = QTableWidgetItem("0")
        percent_item.setTextAlignment(Qt.AlignCenter)
        percent_item.setFont(table_font)
        self.window.composition_table.setItem(row_count, 1, percent_item)
        self.update_total_label()

    def remove_component_row(self):
        current_row = self.window.composition_table.currentRow()
        if current_row >= 0:
            self.window.composition_table.removeRow(current_row)
        self.update_total_label()

    def update_total_label(self, *_args):
        try:
            gas_comp = self.get_gas_composition()
            total = sum(gas_comp.values())
            text, state = build_total_label_state(total)
            self.window.comp_total_label.setText(text)
            self.window.comp_total_label.setProperty("compTotalState", state)
            self.window.comp_total_label.style().unpolish(self.window.comp_total_label)
            self.window.comp_total_label.style().polish(self.window.comp_total_label)

            # Dinamik Akıllı EoS Tavsiye Rozetini Güncelle
            if hasattr(self.window, "eos_recommendation_badge") and self.window.eos_recommendation_badge is not None:
                rec_text = get_smart_eos_recommendation(gas_comp)
                self.window.eos_recommendation_badge.setText(rec_text)

            # Dinamik Akıllı Metot Tavsiye Rozetini Güncelle
            if hasattr(self.window, "method_recommendation_badge") and self.window.method_recommendation_badge is not None:
                p_in_val = None
                p_out_val = None
                try:
                    if hasattr(self.window, "p_in_edit") and self.window.p_in_edit:
                        p_in_val = float((self.window.p_in_edit.text() or "").replace(",", "."))
                    if hasattr(self.window, "p_out_edit") and self.window.p_out_edit:
                        p_out_val = float((self.window.p_out_edit.text() or "").replace(",", "."))
                except Exception:
                    pass
                rec_method_text = get_smart_method_recommendation(gas_comp, p_in=p_in_val, p_out=p_out_val)
                self.window.method_recommendation_badge.setText(rec_method_text)
        except Exception as exc:
            self.window.logger.warning(f"Kompozisyon toplamı veya EoS/Metot tavsiyesi güncellenemedi: {exc}")

    def normalize_composition(self):
        _, _, QMessageBox, QTableWidgetItem = self._qt_widgets()

        try:
            numeric_values = []
            for _, percentage_text in self._table_entries():
                try:
                    numeric_values.append(float((percentage_text or "").replace(",", ".")))
                except ValueError:
                    numeric_values.append(0.0)

            normalized_values, total = normalize_percentage_values(numeric_values)
            for row, normalized_value in enumerate(normalized_values):
                self.window.composition_table.setItem(row, 1, QTableWidgetItem(f"{normalized_value:.4f}"))

            self.update_total_label()
            QMessageBox.information(
                self.window,
                "Başarılı",
                f"Gaz kompozisyonu normalize edildi.\nToplam {total:.2f}% → 100.00%",
            )
        except ValueError as exc:
            QMessageBox.warning(self.window, "Normalize Hatası", str(exc))
        except Exception as exc:
            self.window.logger.error(f"Normalize hatası: {exc}")
            QMessageBox.critical(self.window, "Hata", f"Normalize edilemedi: {exc}")

    def get_gas_composition(self, strict=False):
        entries = self._table_entries()
        seen_keys = set()
        duplicate_names = []
        for display_name, percentage_text in entries:
            display_name = (display_name or "").strip()
            raw_text = (percentage_text or "").strip().replace(",", ".")
            if not display_name or not raw_text:
                continue
            try:
                pct = float(raw_text)
            except ValueError:
                continue
            if pct <= 0:
                continue
            key = self.window.DISPLAY_TO_COOLPROP_KEY.get(display_name, display_name.upper())
            if key in seen_keys and display_name not in duplicate_names:
                duplicate_names.append(display_name)
            seen_keys.add(key)
        if duplicate_names:
            msg = f"Tekrarlanan gaz bileşenleri toplandı: {', '.join(duplicate_names)}"
            self.logger.warning(msg)
            if hasattr(self.window, "statusBar") and callable(self.window.statusBar):
                try:
                    sb = self.window.statusBar()
                    if sb is not None:
                        sb.showMessage(f"⚠ {msg}", 4000)
                except Exception:
                    pass
        return extract_gas_composition(
            entries, self.window.DISPLAY_TO_COOLPROP_KEY, strict=strict
        )
