"""Regression tests for engine review findings 40, 53, 57, 65 and 66 (shown as calculated, never calculated)."""
import json
import math
import subprocess
from pathlib import Path

import pytest

from kasp.core.aerodynamics import CompressorAerodynamics
from kasp.core.selection import TurbineSelector
from kasp.core.thermo import ThermoEngine
from kasp.core.uncertainty import UncertaintyAnalyzer
from kasp.services.calculation_service import execute_design_calculation, serialize_turbine_recommendation
from kasp.services.chart_data_builder import (
    build_operating_envelope_data, build_turbine_derate_chart_data, build_turbine_radar_data,
)
from kasp.services.performance_service import evaluate_field_performance
from kasp.services.station_service import calculate_station_process_model

ROOT = Path(__file__).resolve().parent
NG = {"METHANE": 85.0, "ETHANE": 7.0, "PROPANE": 4.0, "NITROGEN": 2.0, "CARBONDIOXIDE": 2.0}
DESIGN = {
    "p_in": 50.66, "p_in_unit": "bar(a)", "p_out": 75.0, "p_out_unit": "bar(a)",
    "t_in": 19.0, "t_in_unit": "°C", "flow": 443.0, "flow_unit": "kg/s", "gas_comp": NG,
    "eos_model": "gerg2008", "calc_method": "Metot 1: Ortalama Özellikler",
    "poly_eff": 90.0, "mech_eff": 98.0, "therm_eff": 35.0, "num_units": 1, "num_stages": 1,
    "ambient_temp": 15.0, "ambient_pressure": 101.325, "altitude": 0.0,
}


def node(script):
    storage = "globalThis.localStorage={getItem:()=>null,setItem(){},removeItem(){}};"
    done = subprocess.run(["node", "--input-type=module", "-e", storage + script], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.fixture(scope="module")
def design():
    return execute_design_calculation({**DESIGN, "enable_uncertainty": True}, engine=ThermoEngine())


# --- Finding 40: turbine catalogue flows are not compressor map limits ---

def test_default_design_has_no_surge_margin(design):
    assert design["selected_units"]
    for unit in design["selected_units"]:
        assert unit["surge_margin_pct"] is None and unit["stonewall_margin_pct"] is None
        assert unit["meets_api617_surge"] is None
        assert "surge_flow_kgs" not in unit and "surge_flow_acmh" not in unit
    envelope = build_operating_envelope_data({}, design, design["selected_units"])
    point = envelope["operating_point"]
    assert point["surge_margin_pct"] is None and point["choke_margin_pct"] is None
    text = json.dumps(envelope, ensure_ascii=False)
    for claim in ("Uyumlu", "API 617", "OEM", "Marj", "oem"):
        assert claim not in text


def test_catalogue_flows_do_not_change_the_turbine_ranking():
    turbine = {"manufacturer": "A", "model": "B", "type": "Industrial", "iso_power_kw": 11000, "iso_heat_rate_kj_kwh": 10500}
    site = {"ambient_temp": 15.0, "altitude": 0.0, "ambient_pressure": 101.325, "flow": 25.0}
    plain, with_flows = (
        TurbineSelector.select_units(9500, site, [t])[0].selection_score
        for t in (turbine, {**turbine, "surge_flow": 24.0, "stonewall_flow": 26.0})
    )
    assert plain == with_flows


def test_unknown_surge_margin_is_not_reported_as_met():
    class Rec:
        model, iso_power_kw, available_power_kw = "B", 11000, 11000
    assert serialize_turbine_recommendation(Rec(), 9500)["meets_api617_surge"] is None


def test_web_envelope_ignores_saved_catalogue_flows():
    # Saved projects still carry the turbine's flows and the old margins
    out = node("""
      const { buildUnitOperatingEnvelope } = await import("./kasp/web/src/utils/envelopeBuilder.js");
      const old = { layout: { title: { text: "(API 617 / ASME PTC 10)" } }, title: "API 617",
                    operating_point: { q_acmh: 1000, head_kj_kg: 50, pr: 1.5, surge_margin_pct: 47.1 } };
      const unit = { model: "X", surge_flow_acmh: 100, stonewall_flow_acmh: 480, surge_margin_pct: 900 };
      console.log(JSON.stringify(buildUnitOperatingEnvelope(old, unit, {})));""")
    assert out["operating_point"]["surge_margin_pct"] is None
    text = json.dumps(out, ensure_ascii=False)
    assert "API 617" not in text and "Marj" not in text
    curve = next(t for t in out["data"] if t["name"].startswith("100%"))
    assert curve["x"][0] == pytest.approx(680.0)


# --- Finding 53: speed follows the head per impeller ---

def test_speed_uses_the_head_per_impeller():
    results = {"head_kj_kg": 46.45, "num_stages": 1}
    c = CompressorAerodynamics.calculate_dimensionless_coeffs(results, {"rho": 42.0, "a": 390.0, "mu": 1.2e-5}, 443.0)
    assert c["estimated_impellers"] == 2
    assert c["U_est_m_s"] == pytest.approx(math.sqrt(46450 / 2 / 0.5), abs=0.1)
    omega = 2 * c["U_est_m_s"] / c["D_ref_m"]
    assert int(c["RPM_est"]) == pytest.approx(omega * 30 / math.pi, rel=2e-3)


def test_high_head_keeps_the_assumed_head_coefficient():
    c = CompressorAerodynamics.calculate_dimensionless_coeffs(
        {"head_kj_kg": 229.0, "num_stages": 1}, {"rho": 42.0, "a": 390.0, "mu": 1.2e-5}, 100.0)
    assert c["psi"] == pytest.approx(0.5, abs=1e-3)
    assert c["U_est_m_s"] <= 300.0


# --- Finding 57: constants and echoes are not calculated results or checks ---

@pytest.fixture(scope="module")
def station():
    # Saved projects still send the two removed ESD fields; they must be accepted
    return calculate_station_process_model({**DESIGN, "esd_valve_type": "butterfly", "esd_allowable_dp_bar": 0.05})


def test_station_has_no_check_that_compares_a_value_with_itself(station):
    checks = find(station, "coupling_checks")
    assert "compressor_outlet_equals_cooler_inlet" not in checks
    assert "esd_and_psv_coupled_to_design_ambient" not in checks
    assert "compressor_outlet_coupled" not in station["equipment_sizing"]["air_coolers"]


def test_esd_result_has_no_unused_inputs(station):
    esd = station["equipment_sizing"]["esd_sizing"]
    for part in (esd, esd["suction"], esd["discharge"]):
        assert "allowable_dp_bar" not in part and "valve_type" not in part


def test_station_constants_are_marked_as_assumptions(station):
    matrix = {e["key"]: {p["param"]: p for p in e["parameters"]} for e in find(station, "equipment")}
    cyclone = next(e for k, e in matrix.items() if "cyclone" in k)
    assert cyclone["pressure_drop_bar"]["source"] == "fixed_default"
    ratio = matrix["station_recycle"]["surge_ratio"]
    assert "varsay" in ratio["origin_detail"].lower() and "API 617" not in ratio["origin_detail"]


def test_station_names_the_eos_it_really_used():
    # NeqSim needs Java: where it is missing the engine silently used another model
    result = calculate_station_process_model({**DESIGN, "eos_model": "neqsim"})
    replaced = any("'neqsim' kullanılamadı" in w for w in result["warnings"])
    assert (result["station_summary"]["eos_model"] != "neqsim") == replaced


def find(node_, key):
    if isinstance(node_, dict):
        if key in node_:
            return node_[key]
        node_ = list(node_.values())
    if isinstance(node_, list):
        for item in node_:
            hit = find(item, key)
            if hit is not None:
                return hit
    return None


# --- Finding 65: uncertainty of a measured efficiency ---

def test_design_uncertainty_propagates_the_four_measurements(design):
    eta = design["uncertainty"]["polytropic_efficiency"]
    assert eta["expanded_uncertainty"] * 100 == pytest.approx(1.8, abs=0.3)
    assert set(eta["breakdown"]) == {"p_in", "p_out", "t_in", "t_out"}


def test_field_evaluation_reports_its_uncertainty(design):
    test = {"p_in": 50.66, "p_out": 75.0, "t_in": 19.0, "t_out": design["t_out"], "flow": 443.0,
            "gas_comp": NG, "eos_model": "gerg2008"}
    eta = evaluate_field_performance(test, design, engine=ThermoEngine())["uncertainty"]["polytropic_efficiency"]
    assert eta["expanded_uncertainty"] * 100 == pytest.approx(1.8, abs=0.3)


def test_intercooled_train_has_no_single_uncertainty():
    result = execute_design_calculation(
        {**DESIGN, "p_out": 150.0, "flow": 100.0, "num_stages": 2, "intercooler_t": 40.0, "enable_uncertainty": True},
        engine=ThermoEngine())
    assert result["uncertainty"] is None
    assert any("elirsizlik" in w for w in result["warnings"])


def test_both_uncertainty_functions_use_the_same_sigma():
    analyzer = UncertaintyAnalyzer()
    first = analyzer.analyze_uncertainty({"p": 50.0}, {"p": "pressure_transducer_high"}, lambda x: x["p"])
    second = analyzer.propagate_performance_uncertainty(
        {"p": {"value": 50.0, "instrument": "pressure_transducer_high"}}, lambda x: x["p"])
    assert first["combined_uncertainty"] == pytest.approx(second["sigma_1"], rel=1e-6)


# --- Finding 66: no invented turbines ---

def test_derate_chart_says_that_no_turbine_fits():
    chart = build_turbine_derate_chart_data({}, {"power_unit_kw": 1951.0, "selected_units": []})
    assert [t["name"] for t in chart["data"]] == ["Gereken Güç / Ünite (1,951 kW)"]
    assert chart["no_turbine_fits"] is True


def test_derate_chart_skips_a_unit_without_iso_power():
    chart = build_turbine_derate_chart_data({}, {"power_unit_kw": 1951.0}, [{"model": "X"}])
    assert not any("X" in t["name"] for t in chart["data"])


def test_radar_has_no_surge_axis():
    radar = build_turbine_radar_data([{"model": "X", "power_margin_pct": 10.0, "selection_score": 80.0}])
    assert "Surge Marjı" not in radar["categories"]
    assert len(radar["categories"]) == len(radar["series"][0]["values"])


# --- Review round 1 of findings 40, 57 and 65: claims without a check behind them ---

def pdf_text(results, *, units=(), performance=False):
    """Text of the report sections, read before ReportLab draws them."""
    from kasp.utils.reporting import ReportGenerator
    from reportlab.lib.styles import getSampleStyleSheet

    story = []
    generator = ReportGenerator("unused.pdf", ThermoEngine())
    if performance:
        generator._append_remaining_performance_report_sections(story, DESIGN, results, getSampleStyleSheet())
    else:
        generator._append_remaining_design_report_sections(story, DESIGN, results, list(units), {}, getSampleStyleSheet())
    cells = [getattr(c, "text", c) for f in story for row in getattr(f, "_cellvalues", []) for c in row]
    return "\n".join([getattr(f, "text", "") for f in story] + [str(c) for c in cells])


def test_pdf_without_uncertainty_has_one_line_and_no_method_text():
    result = execute_design_calculation(DESIGN, engine=ThermoEngine())
    text = pdf_text(result)
    assert "Belirsizlik hesaplanmadı: bu hesapta istenmedi" in text
    for claim in ("RSS", "k=2", "RTD Class A", "gerekçe belirtilmedi"):
        assert claim not in text


def test_pdf_benchmarks_use_calculated_values_and_name_no_standard(design):
    text = pdf_text(design, units=design["selected_units"])
    assert "±0.0" in text and "RSS" in text  # the uncertainty section stays when it was calculated
    assert "İzentropik Verim" not in text  # was polytropic efficiency x 0.96
    for claim in ("API 617: 8", "API 617: 9", "API 617: 1", "ISO 2314: 8", "standartlarına göre"):
        assert claim not in text
    assert f"{design['selected_units'][0]['site_heat_rate_kj_kwh']:.0f}" in text


def test_performance_pdf_shows_the_measured_uncertainty(design):
    from kasp.ui.performance_workflow import build_performance_report_payload

    field = {"p_in": 50.66, "p_out": 75.0, "t_in": 19.0, "t_out": design["t_out"], "flow": 443.0,
             "gas_comp": NG, "eos_model": "gerg2008"}
    results = evaluate_field_performance(field, design, engine=ThermoEngine())
    expected = f"±{results['uncertainty']['polytropic_efficiency']['expanded_uncertainty'] * 100:.2f}"
    assert expected in pdf_text(results, performance=True)
    _, desktop = build_performance_report_payload({**field, "flow_kgs": 443.0}, results, design_results=design)
    assert expected in pdf_text(desktop, performance=True)


def test_uncertainty_beyond_full_efficiency_says_so():
    inputs = {**DESIGN, "poly_eff": 99.5, "p_out": 52.0, "enable_uncertainty": True}
    result = execute_design_calculation(inputs, engine=ThermoEngine())
    assert result["uncertainty"] is None
    assert "%100" in result["uncertainty_unavailable_reason"]
    assert any("%100" in w for w in result["warnings"])


class Catalogue:
    def __init__(self, turbines):
        self.turbines = turbines

    def get_all_turbines_full_data(self):
        if isinstance(self.turbines, Exception):
            raise self.turbines
        return self.turbines


@pytest.mark.parametrize("turbines", [OSError("disk"), []])
def test_catalogue_failure_is_not_reported_as_no_fit(turbines):
    result = execute_design_calculation(DESIGN, engine=ThermoEngine(), db=Catalogue(turbines))
    assert result["turbine_selection_failed"] is True
    assert any("Türbin kataloğu" in w for w in result["warnings"])


def test_selection_failure_is_a_warning(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("seçim")

    engine = ThermoEngine()
    monkeypatch.setattr(engine, "select_units", fail)
    result = execute_design_calculation(DESIGN, engine=engine, db=Catalogue([{"model": "B"}]))
    assert result["turbine_selection_failed"] is True
    assert any("Türbin seçimi yapılamadı" in w for w in result["warnings"])


def test_no_fit_is_not_a_failure():
    small = {"manufacturer": "A", "model": "B", "type": "Industrial", "iso_power_kw": 100, "iso_heat_rate_kj_kwh": 10500}
    result = execute_design_calculation(DESIGN, engine=ThermoEngine(), db=Catalogue([small]))
    assert result["selected_units"] == [] and result["turbine_selection_failed"] is False


def test_saved_unit_does_not_bring_back_a_catalogue_margin():
    saved = {"model": "B", "available_power_kw": 11000, "surge_margin_pct": 900.0, "stonewall_margin_pct": -52.0,
             "surge_margin_percent": 900.0, "meets_api617_surge": True}
    unit = serialize_turbine_recommendation(saved, 9500)
    assert 900.0 not in unit.values() and -52.0 not in unit.values()
    assert unit["surge_margin_pct"] is None and unit["meets_api617_surge"] is None


def test_radar_does_not_invent_missing_scores():
    assert build_turbine_radar_data([{"model": "B"}])["series"][0]["values"] == [None] * 4


def test_web_turbine_level_has_the_desktop_words_and_a_matching_colour():
    badge = node("""
      const { turbineLevelBadge } = await import("./kasp/web/src/components/resultsView.js");
      const levels = ["Çok Önerilen", "Önerilen", "Kabul Edilebilir", "Sınırda", "Önerilmez", undefined];
      console.log(JSON.stringify(levels.map((l) => turbineLevelBadge(l, "tr")).concat(turbineLevelBadge("Önerilmez", "en"))));
    """)
    assert [b["cls"] for b in badge] == [
        "badge-success", "badge-success", "badge-info", "badge-warning", "badge-danger", "badge-neutral", "badge-danger"]
    assert [b["text"] for b in badge[:5]] == [
        TurbineSelector._get_recommendation_label(score) for score in (95, 85, 75, 65, 55)]
    assert badge[-1]["text"] == "Not recommended"


def test_station_views_bind_the_header_badge_and_mark_the_assumed_pressure_drop():
    web = ROOT / "kasp/web/src/components"
    view = (web / "station3dView.js").read_text(encoding="utf-8")
    assert "DOĞRULANDI" not in view and "headers_equalized_to_max_nps" in view
    for name in ("station3dView.js", "stationTab.js", "equipmentTeardown.js"):
        assert "pressure_drop_assumed" in (web / name).read_text(encoding="utf-8")
