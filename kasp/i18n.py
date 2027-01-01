"""Lightweight runtime localization helpers for the KASP desktop UI and headless services."""

from __future__ import annotations

from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from PyQt5.QtWidgets import QWidget

from kasp.config_manager import get_config_manager
from release_metadata import APP_VERSION, RELEASE_TAG
ALL_LOGS_LABEL = "ALL LOGS"

_EXACT_TRANSLATIONS = {
    "Yakıt Gazı (mol %):": "Fuel Gas (mol %):",
    "Boş: proses gazı (örn. METHANE 95; ETHANE 5)": "Blank: process gas (e.g. METHANE 95; ETHANE 5)",
    "Türbin yakıtı proses gazından farklıysa bileşimini mol % olarak girin.": "If the turbine fuel differs from the process gas, enter its composition in mol %.",
    "Test Devri [rpm] (Opsiyonel):": "Test Speed [rpm] (Optional):",
    "Tasarım (Garanti) Devri [rpm] (Opsiyonel):": "Design (Guarantee) Speed [rpm] (Optional):",
    "Yük ve gücün karara katılması için iki devir de girilmelidir; boşsa karar yalnızca verime dayanır.": "Enter both speeds to judge head and power; if blank, the verdict uses efficiency only.",
    "Debi (Tek Ünite):": "Flow (One Unit):",
    "Düzeltilmiş Güç / Isı Oranı:": "Corrected Power / Heat Rate:",
    "Performans Durumu": "Performance Status",
    "Performans Durumu:": "Performance Status:",
    "ψ (Basınç katsayısı, varsayım)": "ψ (Head coefficient, assumed)",
    "φ (Debi katsayısı, varsayım)": "φ (Flow coefficient, assumed)",
    "Çark sayısı (tahmin)": "Impeller count (estimate)",
    "H_çark (kJ/kg)": "H_impeller (kJ/kg)",
    "Ns (Balje Özgül Hız, ψ ve φ varsayımından)": "Ns (Balje specific speed, from assumed ψ and φ)",
    "Ds (Balje Özgül Çap, ψ ve φ varsayımından)": "Ds (Balje specific diameter, from assumed ψ and φ)",
    "UYGUN": "ACCEPTABLE",
    "DİKKAT": "ATTENTION",
    "KRİTİK": "CRITICAL",
    "REFERANS YOK": "NO REFERENCE",
    "⚠️ Hesaplama Uyarıları": "⚠️ Calculation Warnings",
    "Tasarım hesaplaması tamamlandı": "Design calculation finished",
    "uyarı var, sonuç paneline bakın": "warning(s), see the results panel",
    "Son etkin yönetici silinemez, pasife alınamaz veya rolü değiştirilemez.": "The last active administrator cannot be deleted, deactivated or given another role.",
    "Kullanıcı güncellenemedi.": "The user could not be updated.",
    f"KASP v{APP_VERSION} - Termodinamik Analiz": f"KASP v{APP_VERSION} - Thermodynamic Analysis",
    f"KASP v{APP_VERSION} Hakkında": f"About KASP v{APP_VERSION}",
    "KASP Güncelleme Notları": "KASP Release Notes",
    f"KASP v{APP_VERSION} - Kompresör Analiz ve Seçim Platformu": f"KASP v{APP_VERSION} - Compressor Analysis and Selection Platform",
    "📊 Tasarım / Simülasyon": "📊 Design / Simulation",
    "📈 Performans Değerlendirme": "📈 Performance Evaluation",
    "📋 Sistem Logları": "📋 System Logs",
    "📁 Dosya": "📁 File",
    "🛠️ Araçlar": "🛠️ Tools",
    "❓ Yardım": "❓ Help",
    "🆕 Yeni Proje": "🆕 New Project",
    "📂 Proje Aç...": "📂 Open Project...",
    "💾 Projeyi Kaydet...": "💾 Save Project...",
    "📤 Sonuçları Dışa Aktar": "📤 Export Results",
    "🚪 Çıkış": "🚪 Exit",
    "📚 Kütüphane Yöneticisi": "📚 Library Manager",
    "🧹 Önbelleği Temizle": "🧹 Clear Cache",
    "📖 Örnekler": "📖 Examples",
    "ℹ️ Hakkında": "ℹ️ About",
    "Kompresör Ekle/Düzenle": "Add/Edit Compressor",
    "Türbin Ekle/Düzenle": "Add/Edit Turbine",
    "Başarılı": "Success",
    "Hata": "Error",
    "Uyarı": "Warning",
    "Örnekler": "Examples",
    "Eksik Bilgi": "Missing Information",
    "TÜM LOGLAR": ALL_LOGS_LABEL,
    f"KASP {RELEASE_TAG}": f"KASP {RELEASE_TAG}",
}

_SUBSTRING_TRANSLATIONS = {
    "Turbin Gucu": "Turbine Power",
    "Kompresor Mil Gucu": "Compressor Shaft Power",
    "puan (k=2)": "points (k=2)",
    "Fallback Uyarısı:": "Fallback Warning:",
    "Hiçbir hal denklemi çalışmadığı için ideal gaz yaklaşımı kullanıldı.": "No equation of state worked, so the ideal gas approximation was used.",
    "İstenen hal denklemi kullanılamadı; hesaplamada kullanılan: ": "The selected equation of state could not be used; the calculation used: ",
    "Termodinamik kütüphane bazı noktalarda yedek hesap yolu kullandı.": "The thermodynamic library used a backup calculation path at some points.",
    "Girilen k_ij değerleri": "The entered k_ij values",
    "hesabında kullanılmadı; yalnızca PR, SRK ve CCP bu değerleri kullanır.": "do not apply to this calculation; only PR, SRK and CCP use them.",
    "Yüksek CO₂": "High CO₂",
    "Hidrojen Karışımı": "Hydrogen Mixture",
    "Zengin Gaz": "Rich Gas",
    "En düşük Z sapmasını <b>GERG-2008</b> verir.": "<b>GERG-2008</b> gives the lowest Z deviation.",
    "Tek fazlı gazda en düşük Z sapmasını <b>GERG-2008</b> verir.": "<b>GERG-2008</b> gives the lowest Z deviation for single-phase gas.",
    "Kompresör Analiz ve Seçim Platformu": "Compressor Analysis and Selection Platform",
    "Gelişmiş termodinamik, akışkan dinamiği ve turbomakine hesaplamaları için Python tabanlı platform.": "Python-based platform for advanced thermodynamic, fluid dynamics, and turbomachinery calculations.",
    "V4.6 Yenilikleri: Responsive UI, QScrollArea sol panel, DPI ölçeklendirme.": "V4.6 updates: responsive UI, left-side QScrollArea panel, DPI scaling.",
    "Standartlar": "Standards",
    "Ekipman Kütüphanesi Yönetimi": "Equipment Library Management",
    "Üretici Filtresi:": "Manufacturer Filter:",
    "🚀 Gaz Türbinleri": "🚀 Gas Turbines",
    "💨 Kompresörler": "💨 Compressors",
    "➕ Ekle": "➕ Add",
    "✏️ Düzenle": "✏️ Edit",
    "🗑️ Sil": "🗑️ Delete",
    "🔄 Yenile": "🔄 Refresh",
    "👁️ Detay Göster": "👁️ View Details",
    "Üretici:": "Manufacturer:",
    "Tip:": "Type:",
    "Maks. Basınç Oranı:": "Max Pressure Ratio:",
    "Min. Akış": "Min Flow",
    "Maks. Akış": "Max Flow",
    "Performans Haritası (JSON):": "Performance Map (JSON):",
    "ISO Güç": "ISO Power",
    "ISO Isı Oranı": "ISO Heat Rate",
    "Yakıt Tipi:": "Fuel Type:",
    "Düzeltme Verisi (JSON):": "Correction Data (JSON):",
    "Düzeltme Faktörleri (JSON):": "Correction Factors (JSON):",
    "Hesaplanan Türbin Verimi:": "Calculated Turbine Efficiency:",
    "Hesaplanan Yakıt [kg/h]:": "Calculated Fuel [kg/h]:",
    "Termodinamik Analiz": "Thermodynamic Analysis",
    "⚠️ Geçersiz Girişler": "⚠️ Invalid Inputs",
    "Kütüphanede": "Library contains",
    "türbin ve": "turbines and",
    "kompresör bulundu.": "compressors.",
    "Hesaplama başlatmadan önce lütfen aşağıdaki alanları düzeltiniz:": "Please correct the following fields before starting the calculation:",
    "Geçersiz alanlar kırmızı kenarlık ile işaretlenmiştir.": "Invalid fields are highlighted with a red border.",
    "Giriş Basıncı": "Inlet Pressure",
    "Giriş Sıcaklığı": "Inlet Temperature",
    "Çıkış Basıncı": "Outlet Pressure",
    "Gaz Debisi": "Gas Flow Rate",
    "Birim/Kütüphane Combobox'ları güncelleniyor...": "Refreshing unit/library combo boxes...",
    "Kütüphane yöneticisi kapatıldı.": "Library manager closed.",
    "✅ Termodinamik Özellik Önbelleği temizlendi.": "✅ Thermodynamic property cache cleared.",
    "Örnek projeler ilerleyen versiyonlarda eklenecektir.": "Sample projects will be added in future versions.",
    # ── Permission / role messages (P2-13) ──
    "Yetki Yok": "Permission Denied",
    "Ekipman kütüphanesini yönetme yetkiniz yok.": "You are not authorized to manage the equipment library.",
    "Kompresör ekleme yetkiniz yok.": "You are not authorized to add compressors.",
    "Kompresör silme yetkiniz yok.": "You are not authorized to delete compressors.",
    "Tasarım hesaplaması yapma yetkiniz yok.": "You are not authorized to run design calculations.",
    "Yeni proje oluşturma yetkiniz yok.": "You are not authorized to create a new project.",
    "Proje kaydetme yetkiniz yok.": "You are not authorized to save projects.",
    "Proje açma yetkiniz yok.": "You are not authorized to open projects.",
    "Rapor dışa aktarma yetkiniz yok.": "You are not authorized to export reports.",
    "Sonuç dışa aktarma yetkiniz yok.": "You are not authorized to export results.",
    # ── Update / download (P4-22) ──
    "Indirme Tamamlandi": "Download Complete",
    "Indirme Hatasi": "Download Error",
    "Iptal": "Cancel",
    "Guncelleme indirmesi iptal edildi.": "Update download cancelled.",
    "Guncelleme indiriliyor...": "Downloading update...",
    "Indirme": "Download",
    # ── Password recovery (P2-14) ──
    "🔑 KASP — Şifre Kurtarma": "🔑 KASP — Password Recovery",
    "🛡️ Şifre Kurtarma Sihirbazı": "🛡️ Password Recovery Wizard",
    "Kullanıcı Adı": "Username",
    "Sorgula": "Query",
    "Güvenlik Sorusu": "Security Question",
    "Kurtarma Anahtarı": "Recovery Key",
    "Şifreyi Sıfırla": "Reset Password",
    "Lütfen bir kullanıcı adı giriniz.": "Please enter a username.",
    "Kullanıcı bulunamadı.": "User not found.",
    "Şifre sıfırlanamadı.": "Password could not be reset.",
    # ── Design results / analysis ──
    "Politropik Verim": "Polytropic Efficiency",
    "Politropik Head": "Polytropic Head",
    "Sıkıştırma Oranı": "Compression Ratio",
    "Çıkış Sıcaklığı": "Outlet Temperature",
    "Motor Gücü (Ünite)": "Motor Power (Unit)",
    "Toplam Motor Gücü": "Total Motor Power",
    "Isı Oranı": "Heat Rate",
    "Ünite Yakıt Tüketimi": "Unit Fuel Consumption",
    "Toplam Yakıt Tüketimi": "Total Fuel Consumption",
    "Sıvı": "Liquid",
    "İki Fazlı": "Two-Phase",
    "Süperkritik": "Supercritical",
    "Sağlık": "Health",
    "Faz Durumu": "Phase",
    "Viskozite": "Viscosity",
    "Ses Hızı": "Speed of Sound",
    "Yoğunluk": "Density",
    # ── Input validation & status (Phase 2/3) ──
    "Basınç değeri zorunludur": "Pressure is required",
    "Basınç sonlu bir sayı olmalıdır": "Pressure must be a finite number",
    "Mutlak basınç > 0 olmalıdır": "Absolute pressure must be > 0",
    "Efektif basınç çok düşük": "Gauge pressure too low",
    "Çok yüksek basınç": "Very high pressure",
    "Geçersiz sayı formatı": "Invalid number format",
    "Sıcaklık değeri zorunludur": "Temperature is required",
    "Sıcaklık sonlu bir sayı olmalıdır": "Temperature must be a finite number",
    "Mutlak sıfırın altında!": "Below absolute zero!",
    "⚠️ Çok düşük sıcaklık": "⚠️ Very low temperature",
    "⚠️ Çok yüksek sıcaklık": "⚠️ Very high temperature",
    "Birim dönüşüm hatası": "Unit conversion error",
    "Debi değeri zorunludur": "Flow rate is required",
    "Politropik verim yüzde olarak girilmelidir: %1'den büyük, en fazla %100 (örnek: 80, 0.80 değil).": "Enter polytropic efficiency as a percentage: above 1%, at most 100% (example: 80, not 0.80).",
    "Mekanik verim yüzde olarak girilmelidir: %1'den büyük, en fazla %100 (örnek: 98, 0.98 değil).": "Enter mechanical efficiency as a percentage: above 1%, at most 100% (example: 98, not 0.98).",
    "Isıl verim yüzde olarak girilmelidir: %1'den büyük, en fazla %100 (örnek: 35, 0.35 değil).": "Enter thermal efficiency as a percentage: above 1%, at most 100% (example: 35, not 0.35).",
    "Kademe sayısı tam sayı olmalıdır.": "The number of stages must be a whole number.",
    "Ara soğutucu basınç kaybı %0 ile %50 arasında olmalıdır.": "Intercooler pressure loss must be between 0% and 50%.",
    "Ara soğutucu sıcaklığı -273.15 °C'den büyük, en fazla 200 °C olmalıdır (birim: °C, K, °F veya °R; boşsa °C).": "Intercooler temperature must be above -273.15 °C and at most 200 °C (unit: °C, K, °F or °R; °C if empty).",
    "Debi sonlu bir sayı olmalıdır": "Flow rate must be a finite number",
    "Debi pozitif olmalıdır": "Flow must be positive",
    "⚠️ Çok yüksek debi": "⚠️ Very high flow rate",
    "⚙️ Giriş Doğrulama Durumu": "⚙️ Input Validation Status",
    "✓ Tümü Geçerli": "✓ All Valid",
    "🔧 Tüm Sorunları Düzelt": "🔧 Fix All Issues",
    "Tüm girişler geçerli": "All inputs valid",
    "giriş düzeltilmeli": "input(s) need attention",
    "giriş geçerli": "inputs valid",
    "Performans değerlendirmesi yapma yetkiniz yok.": "You are not authorized to run performance evaluations.",
    "Kullanıcı yönetimi işlemi için yetkiniz yok.": "You are not authorized to manage users.",
    "En az 8 karakter, büyük/küçük harf ve rakam": "At least 8 chars, upper/lowercase and digit",
    # ── Calculation progress steps ──
    "Hesaplama başlatılıyor...": "Initializing calculation...",
    "Girişler doğrulanıyor...": "Validating inputs...",
    "Gaz karışımı oluşturuluyor...": "Creating gas mixture...",
    "Hesaplamalar başlıyor...": "Thermodynamic calculations starting...",
    "Termodinamik özellikler hesaplanıyor...": "Calculating thermodynamic properties...",
    "EOS motoru çalıştırılıyor...": "Running EOS engine...",
    "Güç gereksinimleri hesaplanıyor...": "Calculating power requirements...",
    "Yakıt tüketimi analiz ediliyor...": "Analyzing fuel consumption...",
    "Uygun türbinler aranıyor...": "Searching for suitable turbines...",
    "Uyumlu türbinler filtreleniyor...": "Filtering compatible turbines...",
    "Türbin seçenekleri sıralanıyor...": "Ranking turbine options...",
    "Sonuçlar tamamlanıyor...": "Finalizing results...",
    "Hesaplama tamamlandı!": "Calculation complete!",
}

_EN_TO_TR_SUBSTRINGS = {
    "Initializing calculation...": "Hesaplama başlatılıyor...",
    "Validating inputs...": "Girişler doğrulanıyor...",
    "Creating gas mixture...": "Gaz karışımı oluşturuluyor...",
    "Thermodynamic calculations starting...": "Hesaplamalar başlıyor...",
    "Calculating thermodynamic properties...": "Termodinamik özellikler hesaplanıyor...",
    "Running EOS engine...": "EOS motoru çalıştırılıyor...",
    "Calculating power requirements...": "Güç gereksinimleri hesaplanıyor...",
    "Analyzing fuel consumption...": "Yakıt tüketimi analiz ediliyor...",
    "Searching for suitable turbines...": "Uygun türbinler aranıyor...",
    "Filtering compatible turbines...": "Uyumlu türbinler filtreleniyor...",
    "Ranking turbine options...": "Türbin seçenekleri sıralanıyor...",
    "Finalizing results...": "Sonuçlar tamamlanıyor...",
    "Calculation complete!": "Hesaplama tamamlandı!",
    "Pressure is required": "Basınç değeri zorunludur",
    "Pressure must be a finite number": "Basınç sonlu bir sayı olmalıdır",
    "Absolute pressure must be > 0": "Mutlak basınç > 0 olmalıdır",
    "Gauge pressure too low": "Efektif basınç çok düşük",
    "Very high pressure": "Çok yüksek basınç",
    "Invalid number format": "Geçersiz sayı formatı",
    "Temperature is required": "Sıcaklık değeri zorunludur",
    "Temperature must be a finite number": "Sıcaklık sonlu bir sayı olmalıdır",
    "Below absolute zero!": "Mutlak sıfırın altında!",
    "Very low temperature": "Çok düşük sıcaklık",
    "Very high temperature": "Çok yüksek sıcaklık",
    "Unit conversion error": "Birim dönüşüm hatası",
    "Flow rate is required": "Debi değeri zorunludur",
    "Flow rate must be a finite number": "Debi sonlu bir sayı olmalıdır",
    "Flow must be positive": "Debi pozitif olmalıdır",
    "Very high flow rate": "Çok yüksek debi",
    "Input Validation Status": "Giriş Doğrulama Durumu",
    "Fix All Issues": "Tüm Sorunları Düzelt",
    "All inputs valid": "Tüm girişler geçerli",
    "input(s) need attention": "giriş düzeltilmeli",
    "inputs valid": "giriş geçerli",
}


def get_language() -> str:
    return str(get_config_manager().get("app.language", "tr")).lower()


def is_english() -> bool:
    return get_language().startswith("en")


def set_language(lang: str) -> None:
    get_config_manager().set("app.language", lang)


def refresh_all_windows(window: QWidget | None = None) -> None:
    try:
        from kasp.ui.i18n_qt import refresh_all_windows as _refresh
        _refresh(window)
    except ImportError:
        pass


def apply_window_language(widget: QWidget) -> None:
    try:
        from kasp.ui.i18n_qt import apply_window_language as _apply
        _apply(widget)
    except ImportError:
        pass


def set_tr_text(label, text: str) -> None:
    """Show `text` translated and keep it as the source for the next language change."""
    shown = tr(text)
    label.setText(shown)
    if hasattr(label, "setProperty"):
        label.setProperty("tr_text", text)
        label.setProperty("tr_shown", shown)


def tr(text: str) -> str:
    if not text:
        return text
    if not is_english():
        translated_tr = text
        for en_src, tr_dst in _EN_TO_TR_SUBSTRINGS.items():
            if en_src in translated_tr:
                translated_tr = translated_tr.replace(en_src, tr_dst)
        return translated_tr

    translated = _EXACT_TRANSLATIONS.get(text, text)
    for source, target in _SUBSTRING_TRANSLATIONS.items():
        translated = translated.replace(source, target)
    return translated
