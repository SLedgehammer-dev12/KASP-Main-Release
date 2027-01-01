import logging
import datetime
import os
import sys
import io
import math
from html import escape
from kasp.core.performance_corrections import site_ambient_pressure_pa
from release_metadata import APP_VERSION

try:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import inch
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image, PageBreak
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib import colors
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    REPORTLAB_LOADED = True
except ImportError:
    REPORTLAB_LOADED = False


logger = logging.getLogger(__name__)


def _used_ambient_pressure_kpa(inputs):
    """The pressure the calculation uses: at altitude the sea-level default is not it."""
    entered = _safe_float(inputs.get('ambient_pressure', inputs.get('ambient_press')), 101.325)
    altitude = _safe_float(inputs.get('altitude'), 0.0)
    return site_ambient_pressure_pa({'ambient_pressure': entered, 'altitude': altitude}) / 1000.0


def _safe_float(value, default=0.0):
    """Coerce optional/NaN report inputs without raising on None or empty strings."""
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if math.isfinite(result) else default


def _get_font_path(filename):
    if getattr(sys, "frozen", False):
        return os.path.join(sys._MEIPASS, "resources", "fonts", filename)
    return os.path.join(os.path.dirname(__file__), "..", "..", "resources", "fonts", filename)


DEJAVU_SANS_REGISTERED = False
_FONT_REGULAR = "Helvetica"
_FONT_BOLD = "Helvetica-Bold"


def _register_dejavu_fonts():
    global DEJAVU_SANS_REGISTERED, _FONT_REGULAR, _FONT_BOLD
    DEJAVU_SANS_REGISTERED = False
    _FONT_REGULAR = "Helvetica"
    _FONT_BOLD = "Helvetica-Bold"
    if not REPORTLAB_LOADED:
        return
    regular_ok = False
    bold_ok = False
    try:
        regular = _get_font_path("DejaVuSans.ttf")
        bold = _get_font_path("DejaVuSans-Bold.ttf")
        if os.path.exists(regular):
            pdfmetrics.registerFont(TTFont("DejaVuSans", regular))
            regular_ok = True
        if os.path.exists(bold):
            pdfmetrics.registerFont(TTFont("DejaVuSans-Bold", bold))
            bold_ok = True
    except Exception as e:
        logger.warning(f"DejaVuSans font registration failed: {e}")

    DEJAVU_SANS_REGISTERED = regular_ok
    if regular_ok:
        _FONT_REGULAR = "DejaVuSans"
        _FONT_BOLD = "DejaVuSans-Bold" if bold_ok else "DejaVuSans"
    else:
        logger.info("DejaVuSans font not available — PDF reports will use Helvetica")


def _set_pdf_fonts(styles):
    if DEJAVU_SANS_REGISTERED:
        for style_name in styles.byName:
            styles[style_name].fontName = _FONT_REGULAR


def _is_english():
    try:
        from kasp.i18n import is_english
        return is_english()
    except Exception:
        return False


def _L(tr_text, en_text):
    return en_text if _is_english() else tr_text


_register_dejavu_fonts()


# Task 5: Import GraphGenerator for graph embedding
try:
    from kasp.utils.graphs import GraphGenerator
    GRAPHS_AVAILABLE = True
except ImportError:
    GRAPHS_AVAILABLE = False
    GraphGenerator = None

# Task 5: Import UncertaintyAnalyzer for ASME PTC 10 uncertainty analysis
try:
    from kasp.core.uncertainty import UncertaintyAnalyzer
    UNCERTAINTY_AVAILABLE = True
except ImportError:
    UNCERTAINTY_AVAILABLE = False
    UncertaintyAnalyzer = None

class ReportGenerator:
    def __init__(self, file_path, engine):
        self.file_path = file_path
        self.engine = engine
        self.logger = logging.getLogger(self.__class__.__name__)
        
        # Task 5: Initialize graph generator for embedding
        if GRAPHS_AVAILABLE:
            self.graph_generator = GraphGenerator(engine)
            self.logger.info("Graph embedding enabled for PDF reports")
        else:
            self.graph_generator = None
            self.logger.warning("Graph embedding not available (graphs.py not found)")
        
        # Task 5: Initialize uncertainty analyzer for ASME PTC 10 analysis
        if UNCERTAINTY_AVAILABLE:
            self.uncertainty_analyzer = UncertaintyAnalyzer()
            self.logger.info("ASME PTC 10 uncertainty analysis enabled for PDF reports")
        else:
            self.uncertainty_analyzer = None
            self.logger.warning("Uncertainty analysis not available (uncertainty.py not found)")

    DEFAULT_REPORT_UNITS = {
        "power_unit": "kW",
        "head_unit": "kJ/kg",
        "heat_rate": "kJ/kWh",
        "lhv": "kJ/kg",
        "hhv": "kJ/kg",
        "fuel_unit": "kg/h",
    }

    def generate_design_report(self, inputs, results, selected_units=None, report_units=None):
        """Tasarım raporu oluşturur - GELİŞMİŞ VERSİYON"""
        if not REPORTLAB_LOADED:
            raise ImportError("ReportLab kütüphanesi yüklü değil")

        if selected_units is None:
            selected_units = []
        if report_units is None:
            report_units = dict(self.DEFAULT_REPORT_UNITS)
        else:
            merged_units = dict(self.DEFAULT_REPORT_UNITS)
            merged_units.update(report_units)
            report_units = merged_units

        try:
            doc = SimpleDocTemplate(self.file_path, pagesize=A4)
            story = []
            styles = getSampleStyleSheet()
            _set_pdf_fonts(styles)
            
            # Başlık
            title = Paragraph(
                _L(f"KASP v{APP_VERSION} - Kompresör Tasarım Raporu",
                   f"KASP v{APP_VERSION} - Compressor Design Report") +
                f"<br/>{escape(str(inputs.get('project_name', '')))}", styles['Title'])
            story.append(title)
            story.append(Spacer(1, 12))
            
            # Tarih ve versiyon
            date_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M")
            version_info = Paragraph(
                _L(f"Rapor Tarihi: {date_str} | KASP v{APP_VERSION} | Gelişmiş Termodinamik Motor",
                   f"Report Date: {date_str} | KASP v{APP_VERSION} | Advanced Thermodynamic Engine"),
                styles['Normal'])
            story.append(version_info)
            story.append(Spacer(1, 20))
            
            # 1. PROJE BİLGİLERİ
            story.append(Paragraph(_L("1. PROJE BİLGİLERİ", "1. PROJECT INFORMATION"), styles['Heading2']))
            req_eos = str(
                inputs.get('eos_method')
                or inputs.get('eos_model')
                or results.get('requested_eos')
                or 'coolprop'
            )
            eff_eos = results.get('effective_eos') or results.get('_effective_eos')
            if eff_eos and str(eff_eos).lower() != req_eos.lower():
                eos_display = f"{self._get_eos_display_name(req_eos)} -> {self._get_eos_display_name(str(eff_eos))} (Fallback)"
            else:
                eos_display = self._get_eos_display_name(req_eos)

            calc_method_display = str(
                inputs.get('method')
                or inputs.get('calc_method')
                or results.get('calculation_method')
                or '—'
            )
            amb_temp_val = _safe_float(inputs.get('ambient_temp', inputs.get('t_amb')), 15.0)
            amb_p_val = _used_ambient_pressure_kpa(inputs)
            amb_p_unit = 'kPa'

            project_data = [
                [_L("Parametre", "Parameter"), _L("Değer", "Value"), _L("Birim", "Unit")],
                [_L("Proje Adı", "Project Name"), str(inputs.get('project_name', 'Untitled')), ''],
                [_L("Ünite Sayısı", "Number of Units"), f"{inputs.get('num_units', 1)}", ''],
                [_L("Gaz Kompozisyonu", "Gas Composition"), self._format_composition(inputs.get('gas_comp', {})), ''],
                [_L("EOS Metodu", "EOS Method"), eos_display, ''],
                [_L("Hesaplama Metodu", "Calculation Method"), calc_method_display, ''],
                [_L("Ortam Sıcaklığı", "Ambient Temperature"), f"{amb_temp_val:.1f}", '°C'],
                [_L("Ortam Basıncı", "Ambient Pressure"), f"{amb_p_val:.2f}", amb_p_unit],
                [_L("Rakım", "Altitude"), f"{_safe_float(inputs.get('altitude'), 0.0):.0f}", 'm']
            ]
            
            project_table = Table(project_data, colWidths=[200, 200, 80])
            project_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#2c3e50')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), _FONT_BOLD),
                ('FONTNAME', (0, 1), (-1, -1), _FONT_REGULAR),
                ('FONTSIZE', (0, 0), (-1, 0), 10),
                ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
                ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#ecf0f1')),
                ('GRID', (0, 0), (-1, -1), 1, colors.black)
            ]))
            story.append(project_table)
            story.append(Spacer(1, 20))
            
            # 2. PROSES KOŞULLARI
            story.append(Paragraph(_L("2. PROSES KOŞULLARI", "2. PROCESS CONDITIONS"), styles['Heading2']))
            p_in_unit = str(inputs.get('p_in_unit', 'bar'))
            p_out_unit = str(inputs.get('p_out_unit', p_in_unit))
            if p_in_unit != p_out_unit:
                p_in_cell = f"{inputs.get('p_in', '-')} {p_in_unit}"
                p_out_cell = f"{inputs.get('p_out', '-')} {p_out_unit}"
                p_unit_cell = f"{p_in_unit} / {p_out_unit}"
            else:
                p_in_cell = f"{inputs.get('p_in', '-')}"
                p_out_cell = f"{inputs.get('p_out', '-')}"
                p_unit_cell = p_in_unit

            process_data = [
                [_L("Parametre", "Parameter"), _L("Giriş", "Inlet"), _L("Çıkış", "Outlet"), _L("Birim", "Unit")],
                [_L("Basınç", "Pressure"), p_in_cell, p_out_cell, p_unit_cell],
                [_L("Sıcaklık", "Temperature"), f"{inputs.get('t_in', '-')}", f"{results.get('t_out', 0.0):.1f}" if results.get('t_out') is not None else '-', inputs.get('t_in_unit', '°C')],
                [_L("Sıkıştırma Oranı", "Compression Ratio"), '-', f"{results.get('compression_ratio', 0.0):.2f}" if results.get('compression_ratio') is not None else '-', ''],
                [_L("Politropik Verim", "Polytropic Efficiency"), f"{_safe_float(inputs.get('poly_eff'), 80.0):.1f}", f"{_safe_float(results.get('actual_poly_efficiency'), 0.8)*100:.2f}" if results.get('actual_poly_efficiency') is not None else '-', '%'],
                [_L("Isıl Verim", "Thermal Efficiency"), f"{_safe_float(inputs.get('therm_eff'), 35.0):.1f}", '-', '%'],
                [_L("Mekanik Verim", "Mechanical Efficiency"), f"{_safe_float(inputs.get('mech_eff'), 98.0):.1f}", '-', '%']
            ]
            
            process_table = Table(process_data, colWidths=[120, 80, 80, 60])
            process_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#34495e')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), _FONT_BOLD),
                ('FONTNAME', (0, 1), (-1, -1), _FONT_REGULAR),
                ('FONTSIZE', (0, 0), (-1, 0), 9),
                ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#bdc3c7')),
                ('GRID', (0, 0), (-1, -1), 1, colors.black)
            ]))
            story.append(process_table)
            story.append(Spacer(1, 20))
            
            # 3. DEBİ ve GÜÇ HESAPLAMALARI
            story.append(Paragraph(_L("3. DEBİ ve GÜÇ HESAPLAMALARI", "3. FLOW and POWER CALCULATIONS"), styles['Heading2']))
            
            # Birim dönüşümleri
            power_unit_val = self.engine.convert_result_value(
                results.get('power_unit_kw', 0.0), 'kW', report_units['power_unit'], 'power'
            )
            power_total_val = self.engine.convert_result_value(
                results.get('power_unit_total_kw', 0.0), 'kW', report_units['power_unit'], 'power'
            )
            power_fmt = ".2f" if report_units.get('power_unit') == 'MW' else ".0f"
            
            num_units = int(results.get('num_units', inputs.get('num_units', 1)))
            inlet_vol = _safe_float(results.get('inlet_vol_flow_acmh_per_unit'), 0.0)
            power_data = [
                [_L('Parametre', 'Parameter'), _L('Ünite Başına', 'Per Unit'), _L('Toplam', 'Total'), _L('Birim', 'Unit')],
                [_L('Kütlesel Debi', 'Mass Flow'), 
                 f"{results.get('mass_flow_per_unit_kgs', 0.0):.3f}", 
                 f"{results.get('mass_flow_total_kgs', 0.0):.3f}", 
                 'kg/s'],
                [_L('Hacimsel Debi', 'Volumetric Flow'), 
                 f"{inlet_vol:.0f}", 
                 f"{inlet_vol * num_units:.0f}", 
                 'ACMH'],
                [_L('Gaz Gücü', 'Gas Power'), 
                 f"{results.get('power_gas_per_unit_kw', 0.0):.0f}", 
                 f"{results.get('power_gas_total_kw', 0.0):.0f}", 
                 'kW'],
                [_L('Şaft Gücü', 'Shaft Power'), 
                 f"{results.get('power_shaft_per_unit_kw', 0.0):.0f}", 
                 f"{results.get('power_shaft_total_kw', 0.0):.0f}", 
                 'kW'],
                [_L('Ünite Gücü', 'Unit Power'), 
                 f"{power_unit_val:{power_fmt}}", 
                 f"{power_total_val:{power_fmt}}", 
                 report_units['power_unit']],
                [_L('Mekanik Kayıp', 'Mechanical Loss'), 
                 f"{results.get('mech_loss_per_unit_kw', 0.0):.0f}", 
                 f"{results.get('mech_loss_total_kw', 0.0):.0f}", 
                 'kW']
            ]
            
            power_table = Table(power_data, colWidths=[120, 80, 80, 60])
            power_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#27ae60')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), _FONT_BOLD),
                ('FONTNAME', (0, 1), (-1, -1), _FONT_REGULAR),
                ('FONTSIZE', (0, 0), (-1, 0), 9),
                ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#d5f4e6')),
                ('GRID', (0, 0), (-1, -1), 1, colors.black)
            ]))
            story.append(power_table)
            story.append(Spacer(1, 20))
            
            # 4. TERMODİNAMİK SONUÇLAR
            story.append(Paragraph(_L("4. TERMODİNAMİK SONUÇLAR", "4. THERMODYNAMIC RESULTS"), styles['Heading2']))
            
            head_val = self.engine.convert_result_value(
                results.get('head_kj_kg', 0.0), 'kJ/kg', report_units['head_unit'], 'head'
            )
            hr_val = self.engine.convert_result_value(
                results.get('heat_rate', 0.0), 'kJ/kWh', report_units['heat_rate'], 'heat_rate'
            )
            inlet_props = results.get('inlet_properties') or {}
            
            thermo_data = [
                [_L('Parametre', 'Parameter'), _L('Değer', 'Value'), _L('Birim', 'Unit')],
                [_L('Politropik Head', 'Polytropic Head'), f"{head_val:.1f}", report_units['head_unit']],
                [_L('Isı Oranı', 'Heat Rate'), f"{hr_val:.0f}", report_units['heat_rate']],
                [_L('Çıkış Sıcaklığı', 'Outlet Temperature'), f"{results.get('t_out', 0.0):.1f}", '°C'],
                [_L('Gerçek Politropik Verim', 'Actual Polytropic Efficiency'), f"{_safe_float(results.get('actual_poly_efficiency'), 0.0)*100:.2f}", '%'],
                [_L('Sıkıştırma Oranı', 'Compression Ratio'), f"{results.get('compression_ratio', 1.0):.2f}", ''],
                [_L('İzentropik Üs (k-giriş)', 'Isentropic Exponent (k-inlet)'), f"{float(inlet_props.get('k', 1.4)):.3f}", ''],
                [_L('Sıkıştırılabilirlik (Z-giriş)', 'Compressibility (Z-inlet)'), f"{float(inlet_props.get('Z', 1.0)):.4f}", '']
            ]
            
            thermo_table = Table(thermo_data, colWidths=[150, 100, 80])
            thermo_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e67e22')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), _FONT_BOLD),
                ('FONTNAME', (0, 1), (-1, -1), _FONT_REGULAR),
                ('FONTSIZE', (0, 0), (-1, 0), 9),
                ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#fdebd0')),
                ('GRID', (0, 0), (-1, -1), 1, colors.black)
            ]))
            story.append(thermo_table)
            story.append(Spacer(1, 20))

            # 4A. KADEME BAZLI ANALİZ VE DAĞILIM (Çok Kademeli Kompresörler İçin)
            stages = results.get('stages') or results.get('staged_results') or []
            if stages and len(stages) > 0:
                story.append(Paragraph(_L("4A. KADEME BAZLI ANALİZ VE DAĞILIM", "4A. STAGE-BY-STAGE BREAKDOWN"), styles['Heading2']))
                stage_data = self._build_stage_breakdown_data(stages)
                stage_table = Table(stage_data, colWidths=[35, 48, 48, 38, 48, 48, 58, 55, 40, 55])
                stage_table.setStyle(TableStyle([
                    ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1b4f72')),
                    ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                    ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                    ('FONTNAME', (0, 0), (-1, 0), _FONT_BOLD),
                    ('FONTNAME', (0, 1), (-1, -1), _FONT_REGULAR),
                    ('FONTSIZE', (0, 0), (-1, 0), 8),
                    ('FONTSIZE', (0, 1), (-1, -1), 8),
                    ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.HexColor('#eaf2f8'), colors.white]),
                    ('GRID', (0, 0), (-1, -1), 1, colors.black),
                ]))
                story.append(stage_table)
                story.append(Spacer(1, 20))

            # 5. YAKIT BİLGİLERİ
            story.append(Paragraph(_L("5. YAKIT BİLGİLERİ", "5. FUEL INFORMATION"), styles['Heading2']))
            
            fuel_composition = inputs.get('fuel_gas_comp') or inputs.get('gas_comp') or {}
            eos_for_fuel = inputs.get('eos_method', 'coolprop')
            fuel_gas_obj = self.engine._create_gas_object(fuel_composition, eos_for_fuel)
            lhv_val = self.engine.convert_result_value(
                results.get('lhv', 0.0), 'kJ/kg', report_units['lhv'], 'heating_value', 
                fuel_gas_obj, eos_for_fuel
            )
            hhv_val = self.engine.convert_result_value(
                results.get('hhv', 0.0), 'kJ/kg', report_units['hhv'], 'heating_value',
                fuel_gas_obj, eos_for_fuel
            )
            fuel_unit_text = fuel_total_text = _L('Hesaplanamadı', 'Not calculated')
            if results.get('fuel_unit_kgh') is not None:
                fuel_unit_val = self.engine.convert_result_value(
                    results['fuel_unit_kgh'], 'kg/h', report_units['fuel_unit'], 'fuel_flow',
                    fuel_gas_obj, eos_for_fuel
                )
                fuel_unit_text = f"{fuel_unit_val:.1f}"
                fuel_total_text = f"{results.get('fuel_total_kgh') or 0.0:.1f}"

            fuel_data = [
                [_L('Parametre', 'Parameter'), _L('Değer', 'Value'), _L('Birim', 'Unit')],
                [_L('LHV (Alt Isıl Değer)', 'LHV (Lower Heating Value)'), f"{lhv_val:.0f}", report_units['lhv']],
                [_L('HHV (Üst Isıl Değer)', 'HHV (Higher Heating Value)'), f"{hhv_val:.0f}", report_units['hhv']],
                [_L('Ünite Yakıt Tüketimi', 'Unit Fuel Consumption'), fuel_unit_text, report_units['fuel_unit']],
                [_L('Toplam Yakıt Tüketimi', 'Total Fuel Consumption'), fuel_total_text, 'kg/h'],
                [_L('Isıl Verim', 'Thermal Efficiency'), f"{_safe_float(inputs.get('therm_eff'), 35.0):.1f}", '%']
            ]
            
            fuel_table = Table(fuel_data, colWidths=[150, 100, 80])
            fuel_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#8e44ad')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), _FONT_BOLD),
                ('FONTNAME', (0, 1), (-1, -1), _FONT_REGULAR),
                ('FONTSIZE', (0, 0), (-1, 0), 9),
                ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#e8daef')),
                ('GRID', (0, 0), (-1, -1), 1, colors.black)
            ]))
            story.append(fuel_table)
            
            # Task 5: Embed T-s and P-v diagrams if graph module is available
            if self.graph_generator is not None:
                try:
                    story.append(Spacer(1, 20))
                    story.append(Paragraph("5A. TERMODİNAMİK DİYAGRAMLAR", styles['Heading2']))
                    
                    # Generate T-s diagram — tablo ile aynı fizik: etkin (fallback sonrası) EOS kullanılır
                    diagram_eos = str(eff_eos) if eff_eos else req_eos
                    try:
                        from kasp.utils.graphs import _render_ctx
                        _render_ctx.headless = True
                    except Exception:
                        pass
                    ts_canvas = self.graph_generator.create_ts_diagram(
                        inputs, results, inputs.get('gas_comp', {}), diagram_eos
                    )
                    if ts_canvas is not None:
                        # Save T-s diagram to BytesIO
                        ts_buffer = io.BytesIO()
                        ts_canvas.fig.savefig(ts_buffer, format='png', dpi=150, bbox_inches='tight')
                        ts_buffer.seek(0)
                        
                        # Add T-s diagram to PDF
                        ts_img = Image(ts_buffer, width=5*inch, height=3.5*inch)
                        story.append(Paragraph("T-s (Sıcaklık-Entropi) Diyagramı", styles['Heading3']))
                        story.append(Spacer(1, 6))
                        story.append(ts_img)
                        story.append(Spacer(1, 12))
                        self.logger.info("T-s diagram embedded in PDF report")
                    
                    # Generate P-v diagram — etkin EOS
                    pv_canvas = self.graph_generator.create_pv_diagram(
                        inputs, results, inputs.get('gas_comp', {}), diagram_eos
                    )
                    if pv_canvas is not None:
                        # Save P-v diagram to BytesIO
                        pv_buffer = io.BytesIO()
                        pv_canvas.fig.savefig(pv_buffer, format='png', dpi=150, bbox_inches='tight')
                        pv_buffer.seek(0)
                        
                        # Add P-v diagram to PDF
                        pv_img = Image(pv_buffer, width=5*inch, height=3.5*inch)
                        story.append(Paragraph("P-v (Basınç-Hacim) Diyagramı", styles['Heading3']))
                        story.append(Spacer(1, 6))
                        story.append(pv_img)
                        story.append(Spacer(1, 12))
                        self.logger.info("P-v diagram embedded in PDF report")
                        
                except Exception as e:
                    self.logger.warning(f"Diagram embedding failed: {e}", exc_info=True)
                    # Continue without diagrams - non-critical failure
            
            self._append_remaining_design_report_sections(story, inputs, results, selected_units, report_units, styles)
            self._append_module_results_section(story, results, styles)
            
            doc.build(story)
            target_desc = self.file_path if isinstance(self.file_path, str) else "bellek tamponu (BytesIO)"
            self.logger.info(f"Gelişmiş tasarım raporu oluşturuldu: {target_desc}")
            
        except Exception as e:
            self.logger.error(f"Rapor oluşturma hatası: {e}", exc_info=True)
            raise

    def _append_remaining_design_report_sections(self, story, inputs, results, selected_units, report_units, styles):
        """Kısaltılmış Rapor Bölümlerinin devamı"""
        
        # 6. ÖNERİLEN TÜRBİNLER
        if selected_units:
            story.append(Spacer(1, 20))
            story.append(Paragraph("6. ÖNERİLEN GAZ TÜRBİNLERİ", styles['Heading2']))
            
            unit_data = [
                ['Sıra', 'Türbin Modeli', 'Güç (kW)', 'Isı Oranı', 'Verimlilik', 'Seçim Puanı', 'Öneri']
            ]
            
            for i, unit in enumerate(selected_units[:5], 1):
                unit_details = self._describe_report_unit(unit)
                unit_data.append([
                    str(i),
                    unit_details['name'],
                    f"{unit_details['available_power_kw']:.0f}",
                    f"{unit_details['site_heat_rate']:.0f}",
                    unit_details['efficiency_rating'],
                    f"{unit_details['selection_score']:.0f}",
                    unit_details['recommendation_level']
                ])
            
            unit_table = Table(unit_data, colWidths=[30, 160, 70, 70, 70, 60, 80])
            unit_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#c0392b')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), _FONT_BOLD),
                ('FONTNAME', (0, 1), (-1, -1), _FONT_REGULAR),
                ('FONTSIZE', (0, 0), (-1, 0), 8),
                ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#fadbd8')),
                ('GRID', (0, 0), (-1, -1), 1, colors.black),
                ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f8f9f9')])
            ]))
            story.append(unit_table)
        
        # 7. TERMODİNAMİK ÖZELLİKLER
        story.append(Spacer(1, 20))
        story.append(Paragraph("7. DETAYLI TERMODİNAMİK ÖZELLİKLER", styles['Heading2']))
        
        detailed_thermo_data = self._build_detailed_thermo_data(results)
        
        detailed_thermo_table = Table(detailed_thermo_data, colWidths=[120, 60, 60, 50, 60])
        detailed_thermo_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#16a085')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), _FONT_BOLD),
            ('FONTNAME', (0, 1), (-1, -1), _FONT_REGULAR),
            ('FONTSIZE', (0, 0), (-1, 0), 8),
            ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#d1f2eb')),
            ('GRID', (0, 0), (-1, -1), 1, colors.black)
        ]))
        story.append(detailed_thermo_table)
        
        # 8. SİSTEM PERFORMANS İSTATİSTİKLERİ
        story.append(Spacer(1, 20))
        story.append(Paragraph("8. SİSTEM PERFORMANS İSTATİSTİKLERİ", styles['Heading2']))
        # Önbellek İstatistikleri Dışa Aktarma
        try:
            cache_stats = self.engine.thermo_solver.get_cache_stats() or {}
        except Exception:
            cache_stats = {}
        try:
            perf_stats = self.engine.performance_monitor.get_statistics() or {}
        except Exception:
            perf_stats = {}

        hit_rate = float(cache_stats.get('hit_rate', 0.0))
        cache_size = cache_stats.get('size', 0)
        cache_max = cache_stats.get('max_size', 0)
        total_calc = perf_stats.get('total_calculations', 0)
        avg_time = float(perf_stats.get('avg_calculation_time', 0.0))
        success_rate = float(perf_stats.get('success_rate', 1.0))
        eos_dist = perf_stats.get('eos_method_distribution', {})

        stats_data = [
            ['Metrik', 'Değer'],
            ['Önbellek İsabet Oranı', f"{hit_rate*100:.1f}%"],
            ['Önbellek Boyutu', f"{cache_size}/{cache_max}"],
            ['Toplam Hesaplama', f"{total_calc}"],
            ['Ort. Hesaplama Süresi', f"{avg_time:.3f} s"],
            ['Başarı Oranı', f"{success_rate*100:.1f}%"],
            ['EOS Dağılımı', self._format_eos_distribution(eos_dist)]
        ]
        
        stats_table = Table(stats_data, colWidths=[180, 120])
        stats_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#7f8c8d')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), _FONT_BOLD),
            ('FONTNAME', (0, 1), (-1, -1), _FONT_REGULAR),
            ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#f4f6f6')),
            ('GRID', (0, 0), (-1, -1), 1, colors.black)
        ]))
        story.append(stats_table)
        
        # 9. UYARI ve NOTLAR
        warning_lines = self._build_design_warning_lines(results)
        if warning_lines:
            story.append(Spacer(1, 20))
            story.append(Paragraph("9. UYARILAR ve ÖNERİLER", styles['Heading2']))
            
            story.append(Paragraph(self._build_design_warnings_html(warning_lines), styles['Normal']))
        
        # 10. STANDART UYUMLULUK
        story.append(Spacer(1, 20))
        story.append(Paragraph("10. STANDART UYUMLULUK", styles['Heading2']))
        
        uncertainty_scope = (
            "Belirsizlik analizi yalnızca Tip-B enstrüman katkısını içerir (Tip-A ve model belirsizliği hariç) — KISMİ"
            if (results.get('uncertainty') or {}).get('polytropic_efficiency')
            else "Belirsizlik analizi bu hesapta yapılmamıştır — UYGULANMADI"
        )
        compliance_text = f"""
        <b>Endüstri Standardı Uyumluluk Durumu (referans-temelli, sertifikalı değil):</b><br/>
        • Head/verim hesap metodları ASME PTC-10 §4 yaklaşımlarına dayanır — KISMİ<br/>
        • Saha düzeltmeleri KASP genel faktörleridir; ISO 2314/ASME PTC-22 hesabı veya OEM eğrisi değildir — KISMİ<br/>
        • Türbin seçimi API 616/API 617 marj yaklaşımlarına dayanır; tam uyum doğrulaması yapılmamıştır — KISMİ<br/>
        • Rotordinamik (lateral/torsional) analiz için gerçek FEA yapılmamıştır — UYGULANMADI<br/>
        • {uncertainty_scope}<br/>
        • Bu rapor bir performans kabul/sertifikasyon belgesi DEĞİLDİR.<br/><br/>

        <b>Referans Standartlar:</b><br/>
        • ASME PTC-10: Compressors and Exhausters<br/>
        • ASME PTC-22: Gas Turbines<br/>
        • API 617: Axial and Centrifugal Compressors<br/>
        • API 616: Gas Turbines for Refinery Service<br/>
        • ISO 2314: Gas turbines - Acceptance tests<br/>
        • ISO 3977: Gas turbines - Procurement
        """
        
        compliance_para = Paragraph(compliance_text, styles['Normal'])
        story.append(compliance_para)
        
        # Task 5 Phase 3: ASME PTC 10 Uncertainty Analysis Section
        poly_unc = (results.get('uncertainty') or {}).get('polytropic_efficiency')
        if not poly_unc:
            reason = results.get('uncertainty_unavailable_reason') or 'sonuçta belirsizlik değeri yok'
            story.append(Spacer(1, 20))
            story.append(Paragraph("11. ÖLÇÜM BELİRSİZLİĞİ", styles['Heading2']))
            story.append(Paragraph(f"Belirsizlik hesaplanmadı: {escape(str(reason))}.", styles['Normal']))
        else:
            try:
                story.append(Spacer(1, 20))
                story.append(Paragraph("11. ASME PTC 10 MEASUREMENT UNCERTAINTY ANALYSIS", styles['Heading2']))
                
                # Standard measurement uncertainties per ASME PTC 10
                uncertainty_intro = """
                <b>Ölçüm Belirsizliği Analizi (ASME PTC 10 Appendix B — kısmi):</b><br/>
                Birleşik belirsizlik yalnızca Tip-B enstrüman katkısıyla RSS (Root-Sum-Square) yöntemiyle
                hesaplanır; doğruluk sınırları standart belirsizliğe √3 ile bölünerek çevrilir. Tip-A (tekrarlanabilirlik), akışkan-model (EOS) belirsizliği ve Welch-Satterthwaite
                serbestlik derecesi düzeltmesi DAHİL DEĞİLDİR. Sonuçlar %95 güven aralığı varsayımıyla (k=2) raporlanır.<br/><br/>
                """
                story.append(Paragraph(uncertainty_intro, styles['Normal']))
                story.append(Spacer(1, 10))
                
                # Measurement uncertainties table
                uncertainty_data = [
                    ['Ölçüm Parametresi', 'Enstrüman Tipi', 'Doğruluk Sınırı', 'Birim'],
                    ['Giriş Basıncı', 'Yüksek Doğruluk Basınç', '±0.25%', 'okuma (tam ölçek girilmedi)'],
                    ['Çıkış Basıncı', 'Yüksek Doğruluk Basınç', '±0.25%', 'okuma (tam ölçek girilmedi)'],
                    ['Giriş Sıcaklığı', 'RTD Class A', '±0.15°C', '@ 0°C'],
                    ['Çıkış Sıcaklığı', 'RTD Class A', '±0.15°C', '@ 0°C'],
                ]
                
                unc_table = Table(uncertainty_data, colWidths=[120, 120, 100, 80])
                unc_table.setStyle(TableStyle([
                    ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#2980b9')),
                    ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                    ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                    ('FONTNAME', (0, 0), (-1, 0), _FONT_BOLD),
                    ('FONTNAME', (0, 1), (-1, -1), _FONT_REGULAR),
                    ('FONTSIZE', (0, 0), (-1, 0), 9),
                    ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#d6eaf8')),
                    ('GRID', (0, 0), (-1, -1), 1, colors.black)
                ]))
                story.append(unc_table)
                story.append(Spacer(1, 15))
                
                # Performance parameter uncertainties
                story.append(Paragraph("Hesaplanan Performans Parametresi Belirsizlikleri (%95 Güven Aralığı):", styles['Heading3']))
                story.append(Spacer(1, 8))
                
                perf_unc_data = [
                    ['Performans Parametresi', 'Birleşik Belirsizlik', 'Genişletilmiş (k=2)', 'Güven'],
                    ['Politropik Verim', f"±{poly_unc['combined_uncertainty']:.4f}",
                     f"±{poly_unc['expanded_uncertainty']:.4f}", poly_unc.get('confidence_level', '95%')],
                ]
                
                perf_unc_table = Table(perf_unc_data, colWidths=[140, 100, 100, 80])
                perf_unc_table.setStyle(TableStyle([
                    ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#27ae60')),
                    ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                    ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                    ('FONTNAME', (0, 0), (-1, 0), _FONT_BOLD),
                    ('FONTNAME', (0, 1), (-1, -1), _FONT_REGULAR),
                    ('FONTSIZE', (0, 0), (-1, 0), 9),
                    ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#d5f5e3')),
                    ('GRID', (0, 0), (-1, -1), 1, colors.black)
                ]))
                story.append(perf_unc_table)
                story.append(Spacer(1, 12))
                
                # Uncertainty methodology note
                _unc = results.get('uncertainty') or {}
                _compliant = _unc.get('asme_ptc10_compliant')
                _compliance_line = (
                    "• ASME PTC 10 Appendix B uygunluğu: <b>EVET</b> (ölçüm belirsizlikleri)<br/>"
                    if _compliant
                    else "• ASME PTC 10 Appendix B uygunluğu: <b>HAYIR / KISMİ</b> — "
                         + escape("; ".join(_unc.get('compliance_reasons') or ["gerekçe belirtilmedi"]))
                         + "<br/>"
                )
                methodology_note = (
                    "<b>Belirsizlik Analizi Metodolojisi:</b><br/>"
                    "• RSS (Root-Sum-Square) metodu ile birleşik belirsizlik hesaplanmıştır<br/>"
                    "• Duyarlılık katsayıları sayısal türev ile belirlenmiştir<br/>"
                    "• Kapsama faktörü k=2 kullanılarak %95 güven aralığı sağlanmıştır<br/>"
                    + _compliance_line +
                    "<br/>"
                    "<b>Referans Standart:</b><br/>"
                    "ASME PTC 10-1997: Performance Test Code on Compressors and Exhausters, Appendix B - Measurement Uncertainty"
                )
                story.append(Paragraph(methodology_note, styles['Normal']))
                
                self.logger.info("ASME PTC 10 uncertainty analysis section added to PDF report")
                
            except Exception as e:
                self.logger.warning(f"Uncertainty section embedding failed: {e}", exc_info=True)
                # Continue without uncertainty section - non-critical failure
        
        # Task 5 Phase 4: Industry Benchmarks Comparison Section
        try:
            story.append(Spacer(1, 20))
            story.append(Paragraph("12. INDUSTRY BENCHMARKS COMPARISON", styles['Heading2']))
            
            benchmarks_intro = """
            <b>Tipik Değerlerle Ön Karşılaştırma:</b><br/>
            Aralıklar KASP'ın kullandığı tipik değerlerdir; bir standardın sınırı veya kabul ölçütü değildir.<br/><br/>
            """
            story.append(Paragraph(benchmarks_intro, styles['Normal']))
            story.append(Spacer(1, 10))
            
            # Calculate benchmark ratings
            actual_poly_eff = results['actual_poly_efficiency'] * 100
            
            # Define benchmark rating function
            def get_benchmark_rating(value, param_type):
                if param_type == 'polytropic_eff':
                    if value >= 88.0:
                        return 'Excellent (Mükemmel)', colors.HexColor('#27ae60')
                    elif value >= 85.0:
                        return 'Good (İyi)', colors.HexColor('#2ecc71')
                    elif value >= 80.0:
                        return 'Fair (Orta)', colors.HexColor('#f39c12')
                    else:
                        return 'Below Typical (Tipik Altı)', colors.HexColor('#e74c3c')
                elif param_type == 'mechanical_eff':
                    if value >= 99.0:
                        return 'Excellent (Mükemmel)', colors.HexColor('#27ae60')
                    elif value >= 97.5:
                        return 'Good (İyi)', colors.HexColor('#2ecc71')
                    elif value >= 95.0:
                        return 'Fair (Orta)', colors.HexColor('#f39c12')
                    else:
                        return 'Below Typical (Tipik Altı)', colors.HexColor('#e74c3c')
                return 'N/A', colors.grey
            
            mech_eff = float(inputs.get('mech_eff', 98.0))
            
            poly_rating, poly_color = get_benchmark_rating(actual_poly_eff, 'polytropic_eff')
            mech_rating, mech_color = get_benchmark_rating(mech_eff, 'mechanical_eff')
            
            # Benchmarks table
            benchmark_data = [
                ['Performans Parametresi', 'Tasarım Değeri', 'Tipik Değer', 'Değerlendirme', 'Durum'],
                ['Politropik Verim', f'{actual_poly_eff:.2f}%', '85-88%+', poly_rating, '●'],
                ['Mekanik Verim', f'{mech_eff:.1f}%', '97.5-99%+', mech_rating, '●'],
                ['Sıkıştırma Oranı', f"{results['compression_ratio']:.2f}", '1.05-4.5',
                 'In Range (Aralıkta)' if 1.05 <= results['compression_ratio'] <= 4.5 else 'Out of Range',
                 '✓' if 1.05 <= results['compression_ratio'] <= 4.5 else '✗']
            ]
            
            benchmark_table = Table(benchmark_data, colWidths=[120, 80, 100, 120, 40])
            table_style = [
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e67e22')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), _FONT_BOLD),
                ('FONTNAME', (0, 1), (-1, -1), _FONT_REGULAR),
                ('FONTSIZE', (0, 0), (-1, 0), 9),
                ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#fdebd0')),
                ('GRID', (0, 0), (-1, -1), 1, colors.black),
            ]
            # Color status indicators
            table_style.append(('TEXTCOLOR', (4, 1), (4, 1), poly_color))
            table_style.append(('TEXTCOLOR', (4, 2), (4, 2), mech_color))
            table_style.append(('FONTSIZE', (4, 1), (4, 2), 20))
            
            benchmark_table.setStyle(TableStyle(table_style))
            story.append(benchmark_table)
            story.append(Spacer(1, 12))
            
            # Performance summary
            performance_summary = f"""
            <b>Performans Özeti:</b><br/>
            • Politropik Verim: {poly_rating}<br/>
            • Mekanik Verim: {mech_rating}<br/><br/>
            
            <b>Not:</b> Yukarıdaki karşılaştırmalar tipik endüstri değerlerine göre yapılmıştır. 
            Özel uygulama gereksinimleriniz için lütfen üretici spesifikasyonlarına danışınız.
            """
            story.append(Paragraph(performance_summary, styles['Normal']))
            
            self.logger.info("Industry benchmarks comparison section added to PDF report")
            
        except Exception as e:
            self.logger.warning(f"Benchmarks section embedding failed: {e}", exc_info=True)
            # Continue without benchmarks section - non-critical failure
        
    def _append_module_results_section(self, story, results, styles):
        """Append PSV / API 5L / hydraulics / air-cooler / control-valve summaries."""
        modules = (results or {}).get("module_results") or {}
        station = (results or {}).get("station_data") or {}
        if not modules and not station:
            return

        story.append(Spacer(1, 20))
        story.append(Paragraph("9. ENTEGRE MODÜL SONUÇLARI", styles['Heading2']))
        story.append(Paragraph(
            "PSV (API 520/521), API 5L/BOTAŞ boru et kalınlığı, hidrolik, "
            "fin-fan hava soğutucu (API 661) ve kontrol vanası (IEC 60534) özetleri.",
            styles['Normal']
        ))
        story.append(Spacer(1, 8))

        def _fmt(value, digits=3):
            if value is None:
                return "-"
            if isinstance(value, bool):
                return "Evet" if value else "Hayır"
            try:
                num = float(value)
            except (TypeError, ValueError):
                return str(value)
            if abs(num) >= 1000:
                return f"{num:,.0f}"
            return f"{num:.{digits}f}"

        def _add_table(title, rows):
            if not rows:
                return
            story.append(Paragraph(title, styles['Heading3']))
            data = [[_L("Parametre", "Parameter"), _L("Değer", "Value")]]
            data.extend(rows)
            table = Table(data, colWidths=[230, 250])
            table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#34495e')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('FONTNAME', (0, 0), (-1, 0), _FONT_BOLD),
                ('FONTNAME', (0, 1), (-1, -1), _FONT_REGULAR),
                ('FONTSIZE', (0, 0), (-1, -1), 8),
                ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
                ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#f4f6f7')),
                ('ALIGN', (1, 1), (1, -1), 'RIGHT'),
            ]))
            story.append(table)
            story.append(Spacer(1, 8))

        module = modules.get("psv", {}) if isinstance(modules, dict) else {}
        psv = (module.get("results") if isinstance(module, dict) else None) or {}
        if not psv and station:
            psv = ((station.get("equipment_sizing") or {}).get("safety_relief_and_blowdown") or {}).get("psv_sizing") or {}
        if psv:
            _add_table("9.1 PSV / Emniyet Vanası (API 520/521)", [
                [_L("Gerekli Orifis Alanı", "Required Orifice Area"), f"{_fmt(psv.get('Required_Area_sqin') or psv.get('required_area_sqin'))} in²"],
                [_L("Seçilen Orifis", "Selected Orifice"), f"{psv.get('Selected_Orifice_Letter') or psv.get('selected_orifice') or '-'} / {_fmt(psv.get('Selected_Orifice_Area_sqin') or psv.get('selected_orifice_area_sqin'))} in²"],
                [_L("Orifis Yükü", "Orifice Loading"), f"%{_fmt(psv.get('Orifice_Loading_Pct') or psv.get('orifice_loading_pct'), 1)}"],
                [_L("Akış Tipi", "Flow Type"), str(psv.get('Flow_Type') or psv.get('flow_type') or '-')],
                [_L("Tahliye Çıkışı", "Vent Outlet"), f"{_fmt(psv.get('vent_exit_velocity_ms'), 0)} m/s, {_fmt(psv.get('vent_outlet_pressure_bar'), 1)} bar(a)" + (_L(", boğulmuş", ", choked") if psv.get('vent_exit_choked') else "")],
                [_L("Standart", "Standard"), str((module.get('provenance') or {}).get('standard') or psv.get('standard') or '-')],
            ])

        module = modules.get("api5l", {}) if isinstance(modules, dict) else {}
        api5l = ((module.get("results") or {}).get("recommendation") if isinstance(module, dict) else None) or {}
        if api5l:
            _add_table("9.2 Boru Et Kalınlığı (API 5L / BOTAŞ)", [
                [_L("Nominal Çap", "Nominal Size"), str(api5l.get('nominal_size_in') or '-')],
                [_L("Malzeme", "Material"), str(api5l.get('material_grade') or '-')],
                [_L("Standart / PSL", "Standard / PSL"), f"{api5l.get('standard') or '-'} / {api5l.get('psl_level') or '-'}"],
                [_L("Gerekli Et Kalınlığı", "Required Thickness"), f"{_fmt(api5l.get('required_thickness_mm'), 2)} mm"],
                [_L("Seçilen Nominal", "Selected Nominal"), f"{_fmt(api5l.get('selected_nominal_thickness_mm'), 2)} mm"],
                [_L("BOTAŞ Standart", "BOTAŞ Standard"), f"{_fmt(api5l.get('botas_standard_thickness_mm'), 2)} mm"
                 if api5l.get('botas_standard_thickness_mm') else str(api5l.get('botas_standard_label') or '-')],
                [_L("Uygunluk", "Sufficiency"), _fmt(api5l.get('is_sufficient'))],
            ])

        module = modules.get("pipe_hydraulics", {}) if isinstance(modules, dict) else {}
        hyd = ((module.get("results") or {}).get("recommendation") if isinstance(module, dict) else None) or {}
        if hyd:
            _add_table("9.3 Hat Hidroliği (ASME B36.10M / API RP 14E)", [
                [_L("Seçilen Çap / Schedule", "Selected Size / Schedule"), f"{hyd.get('nominal_size_in') or '-'} / Sch {hyd.get('schedule') or '-'}"],
                [_L("Gaz Hızı", "Gas Velocity"), f"{_fmt(hyd.get('velocity_ms'), 2)} m/s"],
                [_L("Erozyon Oranı", "Erosion Ratio"), f"%{_fmt(hyd.get('erosion_ratio_pct'), 1)}"],
                [_L("Toplam Basınç Düşümü", "Total Pressure Drop"), f"{_fmt(hyd.get('pressure_drop_bar_total'), 3)} bar"],
                [_L("Çıkış Basıncı", "Outlet Pressure"), f"{_fmt(hyd.get('outlet_pressure_bar'), 3)} bar"],
                [_L("Durum", "Status"), str(hyd.get('velocity_status') or '-')],
            ])

        module = modules.get("air_cooler", {}) if isinstance(modules, dict) else {}
        cooler = (module.get("results") if isinstance(module, dict) else None) or {}
        if not cooler and station:
            cooler = ((station.get("equipment_sizing") or {}).get("air_coolers") or {}).get("detailed_design") or {}
        if cooler:
            cooler_status = _L("Yeterli", "Adequate") if cooler.get("design_ok", True) else _L("Başarısız: alan veya gaz ΔP koşulu sağlanmıyor", "Failed: area or gas ΔP requirement not met")
            _add_table("9.4 Fin-Fan Hava Soğutucu (API 661)", [
                [_L("Durum", "Status"), cooler_status],
                [_L("Bay Sayısı", "Number of Bays"), str(cooler.get("bay_count") or "-")],
                [_L("Isıl Yük", "Heat Duty"), f"{_fmt(cooler.get('heat_duty_kw') or cooler.get('Q_kW'), 0)} kW"],
                [_L("Gerekli / Gerçek Alan", "Required / Actual Area"), f"{_fmt(cooler.get('required_area_m2'), 1)} / {_fmt(cooler.get('actual_area_m2'), 1)} m²"],
                [_L("Overdesign", "Overdesign"), f"%{_fmt(cooler.get('overdesign_pct'), 1)}"],
                [_L("Gaz ΔP", "Gas ΔP"), f"{_fmt(cooler.get('gas_pressure_drop_bar') or cooler.get('gas_dP_bar'), 3)} bar"],
                [_L("Fan Gücü", "Fan Power"), f"{_fmt(cooler.get('fan_power_kw') or cooler.get('fan_power_kW'), 1)} kW"],
                [_L("Fan Uç Hızı", "Fan Tip Speed"), f"{_fmt(cooler.get('fan_tip_speed_ms') or cooler.get('fan_tip_speed_m_s'), 1)} m/s"],
            ])

        module = modules.get("control_valve", {}) if isinstance(modules, dict) else {}
        valve = (module.get("results") if isinstance(module, dict) else None) or {}
        if not valve and station:
            eq = station.get("equipment_sizing") or {}
            valve = (
                ((eq.get("turbo_compressors") or {}).get("anti_surge_valve_sizing"))
                or ((eq.get("station_recycle") or {}).get("pcv_sizing"))
                or ((eq.get("air_coolers") or {}).get("cooler_bypass_valve_sizing"))
                or {}
            )
        if valve:
            _add_table("9.5 Kontrol Vanası (IEC 60534)", [
                [_L("Servis / Hat", "Service / Path"), f"{valve.get('service') or '-'} / {valve.get('path') or '-'}"],
                [_L("Gerekli Cv / Kv", "Required Cv / Kv"), f"{_fmt(valve.get('required_cv'), 2)} / {_fmt(valve.get('required_kv'), 2)}"],
                [_L("Seçilen Vana", "Selected Valve"), f"{valve.get('valve_inch') or '-'} (DN{valve.get('valve_dn_mm') or '-'})"],
                [_L("Açıklık", "Opening"), f"%{_fmt(valve.get('opening_percent'), 1)}"],
                [_L("Choked", "Choked"), _fmt(valve.get('is_choked'))],
                [_L("Gürültü", "Noise"), f"{_fmt(valve.get('noise_db'), 1)} dB"],
                [_L("Aktüatör", "Actuator"), str((valve.get('actuator') or {}).get('model') or '-')],
                [_L("Varsayılan Katsayılar", "Assumed Coefficients"), ", ".join(f"{k} = {v}" for k, v in (valve.get('assumed_coefficients') or {}).items()) or '-'],
                [_L("Uyarı", "Warning"), str(valve.get('warning') or '-')],
            ])

        if station:
            sm = station.get("station_summary") or {}
            design_p = (station.get("station_piping") or {}).get("design_pressures")
            choked_lines = ((station.get("station_piping") or {}).get("spec_4500_compliance") or {}).get("choked_lines")
            rows = [
                [_L("Toplam Debi", "Total Flow"), f"{_fmt(sm.get('total_mass_flow_kgs'), 2)} kg/s"],
                [_L("Basınç Oranı", "Pressure Ratio"), f"{_fmt(sm.get('pressure_ratio'), 2)} : 1"],
                [_L("Toplam Güç", "Total Power"), f"{_fmt(sm.get('total_power_mw'), 2)} MW"],
                *([[
                    _L("Güç Hesap Esası", "Power Basis"),
                    _L(
                        f"Siklon + filtre kaybı dahil, emiş {_fmt(sm.get('compressor_inlet_pressure_bar'), 2)} bar(a)",
                        f"Includes cyclone + filter loss, suction {_fmt(sm.get('compressor_inlet_pressure_bar'), 2)} bar(a)",
                    ) if "dahil" in str(sm["power_basis"]) else str(sm["power_basis"]),
                ]] if sm.get("power_basis") else []),
                *([[
                    _L("Tasarım Sekmesi Gücü (kayıpsız)", "Design Tab Power (no losses)"),
                    f"{_fmt(sm['design_basis_power_kw'] / 1000.0, 2)} MW",
                ]] if sm.get("design_basis_power_kw") else []),
                *([[
                    _L("Yakıt / Çıkış Debisi", "Fuel / Export Flow"),
                    f"{_fmt(sm.get('fuel_flow_kgs'), 3)} / {_fmt(sm.get('export_mass_flow_kgs'), 2)} kg/s",
                ]] if sm.get("export_mass_flow_kgs") is not None else []),
                *([[
                    _L("Tasarım Basıncı Emiş / Basma", "Design Pressure Suction / Discharge"),
                    " / ".join(_fmt(design_p[side].get("value_bar_a"), 1) for side in ("suction", "discharge")) + " bar(a)",
                ]] if design_p else []),
                *([[
                    _L("Boğulan Boru Hatları", "Choked Lines"),
                    ", ".join(choked_lines) + " " + _L("bu debiyi taşıyamaz (boğulma)", "cannot carry this flow (choked)"),
                ]] if choked_lines else []),
                [_L("Soğutucu Isıl Yükü", "Cooler Duty"), f"{_fmt(sm.get('cooler_heat_duty_mw'), 2)} MWth"],
                [_L("Boru Standardı", "Pipe Standard"), f"{station.get('station_piping', {}).get('pipe_standard', '-')} / {station.get('station_piping', {}).get('psl_level', '-')}"],
            ]
            _add_table("9.6 İstasyon Özeti", rows)

        # Collector warnings for traceability
        warnings = []
        for module_id, module in (modules or {}).items():
            if isinstance(module, dict):
                warnings.extend(module.get("warnings") or [])
        if station:
            warnings.extend(((station.get("equipment_sizing") or {}).get("air_coolers") or {}).get("design_warnings") or [])
            # First in the list: defaults used, design results not reused, approximate compressor calculation,
            # then relief, blowdown and control valves.
            warnings = [
                w for w in station.get("warnings") or []
                if str(w).startswith(("Girdi:", "Termodinamik:", "PSV", "ESD", "ASV", "PCV", "TCV", "Tasarım Basıncı", "Flanş"))
                or "BOTAŞ matrisi" in str(w) or "AIV" in str(w) or "(boğulma)" in str(w)
            ] + warnings
        if warnings:
            story.append(Paragraph("9.7 Modül Uyarıları", styles['Heading3']))
            for warning in warnings:
                story.append(Paragraph(f"• {escape(str(warning))}", styles['Normal']))

    def generate_performance_report(self, inputs, results):
        """Performans raporu oluşturur - GELİŞTİRİLMİŞ"""
        if not REPORTLAB_LOADED:
            raise ImportError("ReportLab kütüphanesi yüklü değil")
             
        try:
            doc = SimpleDocTemplate(self.file_path, pagesize=A4)
            story = []
            styles = getSampleStyleSheet()
            _set_pdf_fonts(styles)
            
            # Başlık
            title = Paragraph(f"KASP v{APP_VERSION} - Performans Değerlendirme Raporu<br/>{escape(str(inputs.get('unit_name', '')))}", styles['Title'])
            story.append(title)
            story.append(Spacer(1, 12))
            
            # Tarih
            date_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M")
            date_para = Paragraph(f"Rapor Tarihi: {date_str} | KASP v{APP_VERSION}", styles['Normal'])
            story.append(date_para)
            story.append(Spacer(1, 20))
            
            # 1. TEST KOŞULLARI
            story.append(Paragraph("1. TEST KOŞULLARI", styles['Heading2']))
            amb_p_val = _used_ambient_pressure_kpa(inputs)
            amb_p_unit = 'kPa'
            unit_name = inputs.get('unit_name', inputs.get('project_name', 'Performans Testi'))
            fuel_flow_val = inputs.get('fuel_flow', results.get('fuel_cons_kg_h', 0.0))
            if fuel_flow_val is None:
                fuel_flow_val = 'Hesaplanamadı'
            fuel_flow_unit = inputs.get('fuel_flow_unit', 'kg/h')
            test_data = [
                ['Parametre', 'Değer', 'Birim'],
                ['Test Edilen Ünite', str(unit_name), ''],
                ['Giriş Basıncı', f"{inputs.get('p_in', 0.0)}", inputs.get('p_in_unit', 'bar(a)')],
                ['Giriş Sıcaklığı', f"{inputs.get('t_in', 0.0)}", inputs.get('t_in_unit', '°C')],
                ['Çıkış Basıncı', f"{inputs.get('p_out', 0.0)}", inputs.get('p_out_unit', 'bar(a)')],
                ['Çıkış Sıcaklığı', f"{inputs.get('t_out', 0.0)}", inputs.get('t_out_unit', '°C')],
                ['Gaz Debisi', f"{inputs.get('flow', 0.0)}", inputs.get('flow_unit', 'kg/s')],
                *[
                    [label, f"{inputs[key]}", 'rpm']
                    for label, key in (('Test Devri', 'test_speed_rpm'), ('Tasarım Devri', 'design_speed_rpm'))
                    if inputs.get(key)
                ],
                ['Yakıt Tüketimi', f"{fuel_flow_val}", fuel_flow_unit],
                ['Ortam Sıcaklığı', f"{_safe_float(inputs.get('ambient_temp'), 15.0):.1f}", '°C'],
                ['Ortam Basıncı', f"{amb_p_val:.2f}", amb_p_unit],
                ['Nem Oranı', f"{_safe_float(inputs.get('humidity'), 60.0):.1f}", '%'],
                ['Rakım', f"{_safe_float(inputs.get('altitude'), 0.0):.0f}", 'm']
            ]
            
            test_table = Table(test_data, colWidths=[150, 100, 80])
            test_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#2c3e50')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), _FONT_BOLD),
                ('FONTNAME', (0, 1), (-1, -1), _FONT_REGULAR),
                ('FONTSIZE', (0, 0), (-1, 0), 9),
                ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#ecf0f1')),
                ('GRID', (0, 0), (-1, -1), 1, colors.black)
            ]))
            story.append(test_table)
            story.append(Spacer(1, 20))
            
            # 2. PERFORMANS KARŞILAŞTIRMASI
            story.append(Paragraph("2. PERFORMANS KARŞILAŞTIRMASI", styles['Heading2']))
            
            self._append_remaining_performance_report_sections(story, inputs, results, styles)
            
            doc.build(story)
            target_desc = self.file_path if isinstance(self.file_path, str) else "in-memory buffer (BytesIO)"
            self.logger.info(f"Performance report created: {target_desc}")
            return True
            
        except Exception as e:
            self.logger.error(f"Performance report generation error: {e}", exc_info=True)
            raise
    
    def _append_remaining_performance_report_sections(self, story, inputs, results, styles):
        """Append remaining sections to performance report"""
        from reportlab.lib import colors
        from reportlab.platypus import Table, TableStyle, Paragraph, Spacer
        
        def _eff_frac(val):
            v = _safe_float(val, 0.0)
            return v / 100.0 if v > 1.0 else v

        def _row(label, actual, expected, deviation, digits, *, judged=True):
            """Eksik referans '—' olarak yazılır; sıfır sapma gibi gösterilmez."""
            return [
                Paragraph(label, styles['Normal']),
                f"{actual:.{digits}f}" if actual is not None else "Hesaplanamadı",
                f"{_safe_float(expected):.{digits}f}" if expected is not None else "—",
                f"{_safe_float(deviation):.2f}" if deviation is not None else "—",
                self._get_status_icon(_safe_float(deviation)) if judged and deviation is not None else "Bilgi",
            ]

        def _eff_pct(value):
            return _eff_frac(value) * 100 if value is not None else None

        def _dev_text(value):
            return f"{_safe_float(value):.2f}%" if value is not None else "—"

        dev_poly = results.get('deviation_poly_eff')
        dev_therm = results.get('deviation_therm_eff')
        dev_hr = results.get('deviation_heat_rate')
        dev_pwr = results.get('deviation_power')

        # Karar satırları (verdict_rows) ile ham okumalar ayrı gösterilir
        perf_data = [
            ['Parametre', 'Gerçek', 'Tasarım', 'Sapma (%)', 'Durum'],
            _row('Politropik Verim (%)', _eff_pct(results.get('actual_poly_eff', results.get('poly_eff', 0.0))) or 0.0,
                 _eff_pct(results.get('design_poly_eff')), dev_poly, 2),
            *[
                _row(escape(item['name']) + f" ({item['unit']})", item['test_val'], item['design_val'], item['dev_pct'], 1,
                     judged=item['status'] != 'INFO')
                for item in (results.get('verdict_rows') or [])[1:]
            ],
            _row('Isıl Verim (%)', _eff_pct(results.get('actual_therm_eff', results.get('turb_eff', 0.0))),
                 _eff_pct(results.get('expected_therm_eff')), dev_therm, 2, judged=False),
            _row('Isı Oranı (kJ/kWh)', _safe_float(results.get('actual_heat_rate'), None),
                 results.get('expected_heat_rate'), dev_hr, 0, judged=False),
            _row('Mil Gücü, ölçülen koşulda (kW)', _safe_float(results.get('actual_power', results.get('shaft_power_kw')), 0.0),
                 results.get('expected_power'), dev_pwr, 0, judged=False),
        ]
        
        perf_table = Table(perf_data, colWidths=[150, 75, 75, 60, 70])
        table_style = [
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#27ae60')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), _FONT_BOLD),
            ('FONTNAME', (0, 1), (-1, -1), _FONT_REGULAR),
            ('FONTSIZE', (0, 0), (-1, 0), 9),
            ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#d5f4e6')),
            ('GRID', (0, 0), (-1, -1), 1, colors.black)
        ]
        for i in range(1, len(perf_data)):
            if perf_data[i][4] == "Bilgi":
                continue
            deviation = abs(float(perf_data[i][3]))
            if deviation > 5.0:
                table_style.append(('BACKGROUND', (3, i), (3, i), colors.HexColor('#e74c3c')))
                table_style.append(('BACKGROUND', (4, i), (4, i), colors.HexColor('#e74c3c')))
            elif deviation > 2.0:
                table_style.append(('BACKGROUND', (3, i), (3, i), colors.HexColor('#f39c12')))
                table_style.append(('BACKGROUND', (4, i), (4, i), colors.HexColor('#f39c12')))
            else:
                table_style.append(('BACKGROUND', (3, i), (3, i), colors.HexColor('#2ecc71')))
                table_style.append(('BACKGROUND', (4, i), (4, i), colors.HexColor('#2ecc71')))
        
        perf_table.setStyle(TableStyle(table_style))
        story.append(perf_table)
        story.append(Spacer(1, 20))
        
        # 3. PERFORMANS DURUMU
        story.append(Paragraph("3. PERFORMANS DURUMU", styles['Heading2']))
        
        status = results.get('performance_status') or {
            'status': 'REFERANS YOK',
            'color': 'gray',
            'description': 'Tasarım noktasıyla karşılaştırma yapılmadı; uygunluk kararı verilmedi.',
            'recommendation': 'Saha verisini bir tasarım noktasıyla değerlendirin.',
        }
        status_text = f"""
        <b>Performans Durumu:</b> <font color="{status.get('color', 'gray')}">{status.get('status', '—')}</font><br/>
        <b>Açıklama:</b> {status.get('description', '')}<br/>
        <b>Öneri:</b> {status.get('recommendation', '')}<br/><br/>
        
        <b>Detaylı Analiz:</b><br/>
        • Politropik Verim Sapması: {_dev_text(dev_poly)}<br/>
        • Isıl Verim Sapması: {_dev_text(dev_therm)}<br/>
        • Isı Oranı Sapması: {_dev_text(dev_hr)}<br/>
        • Güç Sapması (ölçülen koşulda, bilgi): {_dev_text(dev_pwr)}<br/>
        """
        
        status_para = Paragraph(status_text, styles['Normal'])
        story.append(status_para)
        for warning in results.get('warnings') or []:
            story.append(Paragraph(f"• Uyarı: {escape(str(warning))}", styles['Normal']))
        story.append(Spacer(1, 20))
        
        # 4. TEST KOŞULLARI DETAYI
        story.append(Paragraph("4. TEST KOŞULLARI DETAYI", styles['Heading2']))
        
        raw_isen = results.get(
            'actual_isentropic_eff',
            results.get('isen_eff', 0.0) / 100.0 if results.get('isen_eff', 0.0) > 1.0 else results.get('isen_eff', 0.0),
        )
        tc = results.get('test_conditions') or {}
        tc_mass_flow = float(tc.get('mass_flow', inputs.get('flow_kgs', inputs.get('flow', 0.0))))
        tc_fuel_flow = tc.get('fuel_flow', results.get('fuel_cons_kg_h', inputs.get('fuel_flow', 0.0)))
        tc_cr = float(
            tc.get(
                'compression_ratio',
                float(inputs.get('p2_pa', inputs.get('p_out', 1.0))) / max(float(inputs.get('p1_pa', inputs.get('p_in', 1.0))), 1e-9),
            )
        )
        tc_head = float(tc.get('head', results.get('poly_head_kj_kg', 0.0)))
        poly_unc = (results.get('uncertainty') or {}).get('polytropic_efficiency')
        test_details_data = [
            ['Parametre', 'Değer', 'Birim'],
            ['Kütlesel Debi', f"{tc_mass_flow:.3f}", 'kg/s'],
            ['Yakıt Tüketimi', "Hesaplanamadı" if tc_fuel_flow is None else f"{float(tc_fuel_flow)/3600:.3f}", 'kg/s'],
            ['Sıkıştırma Oranı', f"{tc_cr:.2f}", ''],
            ['Politropik Head', f"{tc_head:.1f}", 'kJ/kg'],
            ['İzentropik Verim', f"{float(raw_isen)*100:.2f}", '%'],
            *([['Politropik Verim Belirsizliği', f"±{poly_unc['expanded_uncertainty'] * 100:.2f}", 'puan (k=2)']] if poly_unc else []),
        ]
        
        test_details_table = Table(test_details_data, colWidths=[120, 100, 80])
        test_details_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#8e44ad')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), _FONT_BOLD),
            ('FONTNAME', (0, 1), (-1, -1), _FONT_REGULAR),
            ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#e8daef')),
            ('GRID', (0, 0), (-1, -1), 1, colors.black)
        ]))
        story.append(test_details_table)
        
        # 5. DÜZELTME FAKTÖRLERİ
        story.append(Spacer(1, 20))
        story.append(Paragraph("5. TÜRBİN SAHA DÜZELTME FAKTÖRLERİ", styles['Heading2']))
        
        factors = (results.get('corrected_values') or results).get('correction_factors') or {}
        factor_inputs = factors.get('inputs', {})
        # Uygulanan (applied_*) faktorler gosterilir; ham faktorler degil (P3-16)
        correction_data = [
            ['Faktör', 'Değer', 'Uygulanan Etki'],
            ['Sıcaklık', f"{factor_inputs.get('ambient_temp_c', 15.0):.1f} °C", f"{(factors.get('applied_temperature_factor', 1.0) - 1) * 100:+.1f}%"],
            ['Basınç', f"{factor_inputs.get('ambient_pressure_kpa', 101.325):.3f} kPa", f"{(factors.get('applied_pressure_factor', 1.0) - 1) * 100:+.1f}%"],
            ['Nem', f"{factor_inputs.get('relative_humidity_pct', 60.0):.1f}%", f"{(factors.get('applied_humidity_factor', 1.0) - 1) * 100:+.1f}%"],
            ['Rakım', f"{factor_inputs.get('altitude_m', 0.0):.0f} m", f"{(factors.get('applied_altitude_factor', 1.0) - 1) * 100:+.1f}%"],
            ['Giriş Kaybı', f"{factor_inputs.get('inlet_pressure_loss_kpa', 0.0):.3f} kPa", f"{(factors.get('applied_inlet_loss_factor', 1.0) - 1) * 100:+.1f}%"],
            ['Egzoz Kaybı', f"{factor_inputs.get('exhaust_pressure_loss_kpa', 0.0):.3f} kPa", f"{(factors.get('applied_exhaust_loss_factor', 1.0) - 1) * 100:+.1f}%"],
            ['Toplam Güç Faktörü', f"{factors.get('power_factor', 1.0):.4f}", ''],
            ['Kompresör Mil Gücü', f"{_safe_float(results.get('corrected_power', results.get('corrected_power_kw'))):.0f} kW", 'Ortam düzeltmesiz'],
            *(
                [['Türbin Gücü (ISO)', f"{_safe_float(results['corrected_driver_power_kw']):.0f} kW", 'ISO/PTC']]
                if results.get('corrected_driver_power_kw') is not None else []
            ),
            ['Düzeltilmiş Isı Oranı', "Hesaplanamadı" if results.get('corrected_heat_rate') is None else f"{results['corrected_heat_rate']:.0f} kJ/kWh", 'ISO/PTC'],
        ]
        
        correction_table = Table(correction_data, colWidths=[120, 80, 100])
        correction_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e67e22')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), _FONT_BOLD),
            ('FONTNAME', (0, 1), (-1, -1), _FONT_REGULAR),
            ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#fdebd0')),
            ('GRID', (0, 0), (-1, -1), 1, colors.black)
        ]))
        story.append(correction_table)

    def _format_composition(self, composition):
        """Gaz kompozisyonunu formatla"""
        components = []
        for comp, frac in (composition or {}).items():
            val = float(frac or 0.0)
            if val > 0:
                if val < 1.0:
                    components.append(f"{comp}: {val:.2f}%")
                else:
                    components.append(f"{comp}: {val:.1f}%")
        return ", ".join(components) if components else "Karışım"

    @staticmethod
    def _build_design_warning_lines(results):
        warning_lines = list(results.get('warnings') or [])
        convergence = results.get('method_convergence') or []
        if convergence and not results.get('method_converged', True):
            failed_stages = ", ".join(
                str(item.get('stage')) for item in convergence if not item.get('converged', False)
            )
            if failed_stages:
                warning_lines.append(
                    f"Hesaplama metodu yakinsamadi; son tahmin kullanildi. Kademeler: {failed_stages}"
                )
        if results.get('fallback_used'):
            if not any("fallback" in str(warning).lower() for warning in warning_lines):
                warning_lines.append(
                    "Termodinamik kutuphane en az bir noktada yedek (fallback) hesap yolu kullandi."
                )
            warning_lines.append(f"Fallback durum sayisi: {results.get('fallback_state_count', 0)}")
            if results.get('fallback_stage_numbers'):
                stage_text = ", ".join(str(stage) for stage in results['fallback_stage_numbers'])
                warning_lines.append(f"Etkilenen kademeler: {stage_text}")
        return warning_lines

    @staticmethod
    def _build_design_warnings_html(warning_lines):
        lines = [str(warning) for warning in warning_lines if warning is not None]
        if not lines:
            return ""

        warning_items = "".join(f"&bull; {escape(line)}<br/>" for line in lines)
        return f"<b>Dikkat Edilmesi Gereken Noktalar:</b><br/>{warning_items}"

    @staticmethod
    def _percent_change_text(inlet_value, outlet_value):
        try:
            inlet = float(inlet_value)
            outlet = float(outlet_value)
        except (TypeError, ValueError):
            return "-"

        if inlet == 0:
            return "-"
        return f"{((outlet - inlet) / inlet * 100):+.1f}"

    @classmethod
    def _build_detailed_thermo_data(cls, results):
        inlet = results.get('inlet_properties') or {}
        outlet = results.get('outlet_properties') or {}

        def _fmt(props, key, factor=1.0, fmt=".3f"):
            val = props.get(key)
            if val is None:
                return "-"
            try:
                return f"{float(val) * factor:{fmt}}"
            except Exception:
                return "-"

        def _pct(k):
            v_in = inlet.get(k)
            v_out = outlet.get(k)
            if v_in is not None and v_out is not None:
                try:
                    return cls._percent_change_text(v_in, v_out)
                except Exception:
                    return "-"
            return "-"

        return [
            ['Özellik', 'Giriş', 'Çıkış', 'Birim', 'Değişim (%)'],
            [
                'Sıkıştırılabilirlik (Z)',
                _fmt(inlet, 'Z', 1.0, ".4f"),
                _fmt(outlet, 'Z', 1.0, ".4f"),
                '',
                _pct('Z'),
            ],
            [
                'Yoğunluk',
                _fmt(inlet, 'rho', 1.0, ".3f"),
                _fmt(outlet, 'rho', 1.0, ".3f"),
                'kg/m³',
                _pct('rho'),
            ],
            [
                'İzentropik Üs (k)',
                _fmt(inlet, 'k', 1.0, ".3f"),
                _fmt(outlet, 'k', 1.0, ".3f"),
                '',
                _pct('k'),
            ],
            [
                'Spesifik Isı (Cp)',
                _fmt(inlet, 'Cp', 0.001, ".3f"),
                _fmt(outlet, 'Cp', 0.001, ".3f"),
                'kJ/kg-K',
                _pct('Cp'),
            ],
            [
                'Viskozite',
                _fmt(inlet, 'mu', 1e6, ".2f"),
                _fmt(outlet, 'mu', 1e6, ".2f"),
                'μPa·s',
                _pct('mu'),
            ],
            [
                'Ses Hızı',
                _fmt(inlet, 'a', 1.0, ".1f"),
                _fmt(outlet, 'a', 1.0, ".1f"),
                'm/s',
                _pct('a'),
            ],
        ]

    @classmethod
    def _build_stage_breakdown_data(cls, stages):
        headers = [
            _L("Kademe", "Stage"),
            _L("P_gir (bar)", "P_in (bar)"),
            _L("P_çık (bar)", "P_out (bar)"),
            _L("PR", "PR"),
            _L("T_gir (°C)", "T_in (°C)"),
            _L("T_çık (°C)", "T_out (°C)"),
            _L("Head (kJ/kg)", "Head (kJ/kg)"),
            _L("Güç (kW)", "Power (kW)"),
            _L("Z_ort", "Z_avg"),
            _L("Sıvı (kg/h)", "Liquid (kg/h)"),
        ]
        rows = [headers]
        for i, s in enumerate(stages, 1):
            stage_idx = s.get("stage", i)
            p_in = float(s.get("p_in", 0.0) or 0.0)
            p_out = float(s.get("p_out", 0.0) or 0.0)
            pr = (p_out / p_in) if p_in > 0 else 0.0

            t_in = float(s.get("t_in", 0.0) or 0.0)
            t_in_c = (t_in - 273.15) if t_in > 100.0 else t_in

            t_out = float(s.get("t_out", 0.0) or 0.0)
            t_out_c = (t_out - 273.15) if t_out > 100.0 else t_out

            head = float(s.get("head_kj_kg", 0.0) or 0.0)
            power = float(s.get("power_gas_kw", 0.0) or 0.0)
            z_avg = s.get("z_avg")
            z_str = f"{float(z_avg):.3f}" if (z_avg is not None and math.isfinite(float(z_avg))) else "-"

            ko = float(s.get("liquid_knockout_kg_h", 0.0) or 0.0)
            ko_str = f"{ko:.2f}" if ko > 0.001 else "-"

            rows.append([
                str(stage_idx),
                f"{p_in / 1e5:.2f}",
                f"{p_out / 1e5:.2f}",
                f"{pr:.2f}",
                f"{t_in_c:.1f}",
                f"{t_out_c:.1f}",
                f"{head:.1f}",
                f"{power:.0f}",
                z_str,
                ko_str,
            ])
        return rows

    @staticmethod
    def _get_unit_value(unit, *keys, default=None):
        if isinstance(unit, dict):
            for key in keys:
                if key in unit:
                    return unit[key]
            return default

        for key in keys:
            if hasattr(unit, key):
                return getattr(unit, key)
        return default

    @classmethod
    def _describe_report_unit(cls, unit):
        manufacturer = cls._get_unit_value(unit, 'manufacturer', default='')
        model = cls._get_unit_value(unit, 'model', default='')
        fallback_name = cls._get_unit_value(unit, 'turbine_name', 'turbine', default='Bilinmiyor')
        name = f"{manufacturer} {model}".strip() or fallback_name
        return {
            'name': name,
            'available_power_kw': float(cls._get_unit_value(unit, 'available_power_kw', default=0.0) or 0.0),
            'site_heat_rate': float(cls._get_unit_value(unit, 'site_heat_rate', 'site_heat_rate_kj_kwh', default=0.0) or 0.0),
            'efficiency_rating': cls._get_unit_value(unit, 'efficiency_rating', default='-'),
            'selection_score': float(cls._get_unit_value(unit, 'selection_score', default=0.0) or 0.0),
            'recommendation_level': cls._get_unit_value(unit, 'recommendation_level', default='-'),
        }

    def _get_eos_display_name(self, eos_method):
        """EOS metodunun görünen adını getir (DejaVuSans uyumlu, emojisiz)"""
        names = {
            'coolprop': 'Yüksek Doğruluk (CoolProp)',
            'pr': 'Peng-Robinson (thermo)',
            'srk': 'SRK (thermo)',
            'thermopack': 'ThermoPack (SINTEF)',
            'aga8': 'AGA8-DC92 (GERG-2008 / Doğal Gaz)',
            'neqsim': 'NeqSim (Equinor)',
            'dwsim': 'DWSIM (Standalone)',
            'ccp': 'CCP (Petrobras)',
            'gerg2008': 'GERG-2008',
            'ideal_gas': _L('İdeal Gaz', 'Ideal Gas'),
        }
        return names.get(str(eos_method).lower(), str(eos_method))

    def _format_eos_distribution(self, distribution):
        """EOS dağılımını formatla"""
        if not distribution:
            return "Veri yok"
        return ", ".join([f"{k}: {v}" for k, v in distribution.items()])

    def _get_status_icon(self, deviation):
        """Sapma değerine göre durum ikonu (DejaVuSans uyumlu)"""
        deviation_abs = abs(deviation)
        if deviation_abs <= 2.0:
            return "✓ UYGUN"
        elif deviation_abs <= 5.0:
            return "! UYARI"
        else:
            return "✗ KRİTİK"

    def generate_summary_report(self, inputs, results, selected_units):
        """Özet rapor oluşturur"""
        try:
            recommended = []
            if selected_units:
                for i, unit in enumerate(selected_units[:3]):
                    unit_info = self._describe_report_unit(unit)
                    recommended.append({
                        'rank': i + 1,
                        'turbine': unit_info['name'],
                        'power': unit_info['available_power_kw'],
                        'efficiency': unit_info['efficiency_rating'],
                        'score': unit_info['selection_score'],
                    })

            summary = {
                'project_name': str(inputs.get('project_name', 'Untitled')),
                'calculation_date': datetime.datetime.now().isoformat(),
                'basic_parameters': {
                    'num_units': inputs.get('num_units', 1),
                    'compression_ratio': results.get('compression_ratio', 0.0),
                    'power_per_unit': results.get('power_unit_kw', 0.0),
                    'total_power': results.get('power_unit_total_kw', 0.0),
                    'outlet_temperature': results.get('t_out', 0.0)
                },
                'efficiency_metrics': {
                    'poly_efficiency': results.get('actual_poly_efficiency', 0.0),
                    'thermal_efficiency': float(inputs.get('therm_eff', 35.0)) / 100.0,
                    'heat_rate': results.get('heat_rate', 0.0)
                },
                'recommended_turbines': recommended,
                'system_performance': self.engine.performance_monitor.get_statistics()
            }
            
            return summary
            
        except Exception as e:
            self.logger.error(f"Özet rapor oluşturma hatası: {e}")
            return {}
