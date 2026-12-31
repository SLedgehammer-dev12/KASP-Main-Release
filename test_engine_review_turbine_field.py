"""Engine review task 3: turbine derating, catalogue migration and the field-test verdict."""

import io
import json
from pathlib import Path

import pytest

from kasp.core.selection import TurbineSelector
from kasp.core.thermo import ThermoEngine
from kasp.data.database import UnitDatabase
from kasp.services.calculation_service import execute_design_calculation
from kasp.services.chart_data_builder import build_turbine_derate_chart_data
from kasp.services.performance_service import evaluate_field_performance

ROOT = Path(__file__).resolve().parent
CATALOG = json.loads((ROOT / "kasp/data/turbines.json").read_text(encoding="utf-8"))
GAS = {"METHANE": 85.0, "ETHANE": 7.0, "PROPANE": 4.0, "NITROGEN": 2.0, "CARBONDIOXIDE": 2.0}
DESIGN = {
    "p_in": 40.0, "p_in_unit": "bar(a)", "p_out": 75.0, "p_out_unit": "bar(a)", "t_in": 19.0, "t_in_unit": "°C",
    "flow": 100.0, "flow_unit": "kg/s", "gas_comp": GAS, "eos_model": "pr", "poly_eff": 82.0, "mech_eff": 98.0,
    "therm_eff": 35.0, "num_units": 1, "num_stages": 1, "calc_method": "Metot 6: Schultz 3-Üslü Gerçek Gaz",
    "ambient_temp": 15.0, "altitude": 0, "humidity": 60,
}


@pytest.fixture(scope="module")
def engine():
    return ThermoEngine()


@pytest.fixture(scope="module")
def design(engine):
    return execute_design_calculation(DESIGN, engine=engine)


def _field(design, **changes):
    field = {
        "p_in": design["p_in_bar"], "p_out": design["p_out_bar"], "t_in": design["t_in_c"], "t_out": design["t_out_c"],
        "flow": design["mass_flow_per_unit_kgs"], "flow_unit": "kg/s", "gas_comp": GAS, "eos_model": "pr",
        "mech_eff": 98.0, "therm_eff": 35.0, "ambient_temp": 15.0,
    }
    return {**field, **changes}


def _raw(engine, p_out, t_out, t_in=19.0, flow=100.0, **extra):
    return engine.evaluate_performance({
        "p1_pa": 40e5, "t1_k": t_in + 273.15, "p2_pa": p_out * 1e5, "t2_k": t_out + 273.15, "flow_kgs": flow,
        "mech_eff": 98.0, "driver_mode": "turb_eff", "driver_val": 35.0, "gas_comp": GAS, "eos_method": "pr", **extra,
    })


def _bisect(low, high, too_low):
    for _ in range(25):
        mid = (low + high) / 2
        low, high = (mid, high) if too_low(mid) else (low, mid)
    return low


@pytest.fixture(scope="module")
def healthy_point(engine, design):
    """Discharge state of the unchanged machine (same efficiency) at another speed or suction temperature."""
    eff = design["actual_poly_efficiency"] * 100.0

    def make(speed_ratio=1.0, t_in=19.0):
        head = design["head_kj_kg"] * speed_ratio**2

        def t_out_at(p_out):
            return _bisect(t_in + 5, t_in + 150, lambda t: _raw(engine, p_out, t, t_in)["poly_eff"] > eff)

        p_out = _bisect(45.0, 110.0, lambda p: _raw(engine, p, t_out_at(p), t_in)["poly_head_kj_kg"] < head)
        t_out = t_out_at(p_out)
        rho = _raw(engine, p_out, t_out, t_in)["inlet_density_kgm3"]
        rho_design = _raw(engine, 75.0, design["t_out_c"])["inlet_density_kgm3"]
        return {"p_out": p_out, "t_in": t_in, "t_out": t_out, "flow": 100.0 * speed_ratio * rho / rho_design}

    return make


# --- Finding 36: flat altitude curves -------------------------------------------------------------

def _factors(model, t_amb=15.0, p_amb=101.325, alt=0.0):
    turbine = next(t for t in CATALOG if t["model"] == model)
    return TurbineSelector._correct_performance(1.0, 1.0, t_amb, p_amb, alt, turbine)[:2]


@pytest.mark.parametrize("site", [{"alt": 1500.0}, {"p_amb": 84.556}, {"p_amb": 845.56}, {"alt": 1500.0, "p_amb": 84.556}])
def test_f36_mars_100_dle_at_1500_m(site):
    assert _factors("Mars 100 DLE", **site)[0] == pytest.approx(0.8345, abs=0.01)


def test_f36_f67_whole_catalogue_is_plausible():
    for turbine in CATALOG:
        name = turbine["model"]
        assert TurbineSelector._correct_performance(1.0, 1.0, 15.0, 101.325, 1500.0, turbine)[0] == pytest.approx(0.8345, abs=0.03), name
        assert TurbineSelector._correct_performance(1.0, 1.0, 15.0, 101.325, 0.0, turbine)[:2] == pytest.approx((1.0, 1.0)), name


def test_f36_turbine_short_of_power_at_1500_m_is_rejected():
    turbine = [t for t in CATALOG if t["model"] == "Mars 100 DLE"]
    assert TurbineSelector.select_units(9459.0, {"altitude": 1500.0}, turbine) == []
    assert len(TurbineSelector.select_units(9459.0, {"altitude": 0.0}, turbine)) == 1


# --- Findings 36, 67: existing databases ----------------------------------------------------------

def _shipped_faulty_curves():
    runs = [(1.0, 6), (0.999, 10), (0.998, 10), (0.997, 10), (0.996, 10), (0.995, 10), (0.994, 5)]
    return {
        "temperature_correction": {
            "points": list(range(-10, 41, 5)),
            "power_factor": [1.15, 1.115, 1.08, 1.053, 1.027, 1.0, 0.97, 0.94, 0.91, 0.88, 0.85],
            "hr_factor": [0.925, 0.935, 0.946, 0.954, 0.962, 0.97, 0.979, 0.988, 0.997, 1.006, 1.015],
        },
        "altitude_correction": {
            "points": list(range(0, 3001, 50)),
            "power_factor": [value for value, count in runs for _ in range(count)],
        },
        "humidity_correction": {"points": [0, 20, 40, 60, 80, 100], "power_factor": [1.01, 1.007, 1.003, 1.0, 0.997, 0.993]},
    }


def _rows(path):
    db = UnitDatabase(path)
    try:
        return {r["id"]: tuple(r) for r in db.get_connection().execute("SELECT * FROM Turbines")}
    finally:
        db.close()


@pytest.mark.parametrize("version", [0, 1, 2])
def test_f36_f67_migration_corrects_only_shipped_curves(tmp_path, version):
    path = str(tmp_path / "kasp.db")
    db = UnitDatabase(path)
    ids = {t["model"]: t["id"] for t in db.get_all_turbines_full_data()}
    shipped, own_power, own_curve, broken = (ids[m] for m in ("Mars 100 DLE", "Mars 100", "Titan 130", "Titan 250"))
    faulty = _shipped_faulty_curves()
    edited = _shipped_faulty_curves()
    edited["altitude_correction"]["power_factor"][-1] = 0.9
    conn = db.get_connection()
    for row_id, data in ((shipped, json.dumps(faulty)), (own_power, json.dumps(faulty)), (own_curve, json.dumps(edited)), (broken, "{bozuk")):
        conn.execute(
            "UPDATE Turbines SET performance_correction_data=?, last_updated=datetime(created_date, '+1 day') WHERE id=?",
            (data, row_id),
        )
    conn.execute("UPDATE Turbines SET iso_power_kw=12345 WHERE id=?", (own_power,))
    conn.execute(f"PRAGMA user_version = {version}")
    conn.commit()
    before = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM Turbines")}
    db.close()

    db = UnitDatabase(path)
    after = {r["id"]: dict(r) for r in db.get_connection().execute("SELECT * FROM Turbines")}
    db.close()
    catalogue = next(t for t in CATALOG if t["model"] == "Mars 100 DLE")["performance_correction_data"]
    assert "altitude_correction" not in catalogue and catalogue["temperature_correction"]["hr_factor"][5] == 1.0
    for row_id in (shipped, own_power):
        assert json.loads(after[row_id].pop("performance_correction_data")) == catalogue
        before[row_id].pop("performance_correction_data")
    assert after == before  # every other column and row, the edited and the broken one included
    first = _rows(path)
    assert _rows(path) == first


# --- Finding 67: curve range, chart and ISO heat rate ---------------------------------------------

def _design_at(engine, **site):
    return execute_design_calculation({**DESIGN, "p_in": 20.0, "flow": 40.0, **site}, engine=engine)


@pytest.fixture(scope="module")
def cold_design(engine):
    return _design_at(engine, ambient_temp=-20.0)


def test_f67_warns_outside_the_curve_range(cold_design, design):
    assert any("aralığı dışında" in w for w in cold_design["warnings"])
    assert not any("aralığı dışında" in w for w in design["warnings"])
    turbine = [t for t in CATALOG if t["model"] == "Mars 100"]
    high = TurbineSelector.select_units(7000.0, {"altitude": 3000.0}, turbine)[0]
    assert any("2000 m" in w for w in high.correction_warnings)
    edge = TurbineSelector.select_units(7000.0, {"altitude": 2000.0, "ambient_temp": 40.0}, turbine)
    assert not any(r.correction_warnings for r in edge)


def test_f36_power_keeps_falling_above_the_altitude_curve():
    def pressure(alt):
        return (1.0 - 2.25577e-5 * alt) ** 5.25588

    expected = 0.80 * pressure(3000.0) / pressure(2000.0)
    assert _factors("Mars 100", alt=2000.0)[0] == pytest.approx(0.80)
    assert _factors("Mars 100", alt=2001.0)[0] == pytest.approx(0.80, abs=2e-4)  # no jump at the end of the curve
    assert _factors("Mars 100", alt=3000.0)[0] == pytest.approx(expected, rel=1e-4)
    by_pressure = _factors("Mars 100", p_amb=101.325 * pressure(3000.0), alt=0.0)
    assert by_pressure[0] == pytest.approx(expected, rel=1e-3)
    turbine = [t for t in CATALOG if t["model"] == "Mars 100"]
    unit = TurbineSelector.select_units(7000.0, {"altitude": 3000.0}, turbine)[0]
    assert unit.available_power_kw == pytest.approx(turbine[0]["iso_power_kw"] * expected, rel=1e-3)
    warning = next(w for w in unit.correction_warnings if "2000 m" in w)
    assert "basınç oranı" in warning and "uç değeri kullanıldı" not in warning


def test_f67_chart_uses_the_factors_of_the_table(cold_design):
    units = cold_design["selected_units"]
    assert units
    chart = build_turbine_derate_chart_data({"ambient_temp": -20.0}, cold_design, units)
    markers = [trace["y"][0] for trace in chart["data"] if trace["mode"] == "markers"]
    assert markers == pytest.approx([u["available_power_kw"] for u in units[:4]], abs=0.2)


def test_f67_iso_heat_rate_is_serialised(design, engine):
    unit = _design_at(engine)["selected_units"][0]
    iso = next(t["iso_heat_rate_kj_kwh"] for t in CATALOG if t["model"] == unit["model"])
    assert unit["iso_heat_rate_kj_kwh"] == iso
    assert unit["iso_thermal_efficiency_pct"] == pytest.approx(360000.0 / iso, abs=0.01)
    assert unit["site_heat_rate_kj_kwh"] == pytest.approx(iso, abs=0.1)


# --- Finding 37: verdict --------------------------------------------------------------------------

def test_f37_healthy_machine_at_95_percent_speed(engine, design, healthy_point):
    field = _field(design, **healthy_point(speed_ratio=0.95))
    without = evaluate_field_performance(field, design, engine=engine)
    assert without["deviation_power"] == pytest.approx(-14.2, abs=0.5)
    assert without["performance_status"]["status"] == "UYGUN"
    assert "test devri" in without["performance_status"]["description"]
    assert [row["name"] for row in without["verdict_rows"]] == ["Politropik Verim"]
    assert {row["status"] for row in without["comparison"]} == {"INFO"}

    speeds = evaluate_field_performance({**field, "test_speed_rpm": 9500, "design_speed_rpm": 10000}, design, engine=engine)
    assert speeds["performance_status"]["status"] == "UYGUN"
    assert len(speeds["verdict_rows"]) == 4
    assert all(abs(row["dev_pct"]) < 1.0 for row in speeds["verdict_rows"])
    assert speeds["warnings"] == without["warnings"] == []


def test_f37_warm_suction_is_corrected_with_density(engine, design, healthy_point):
    field = _field(design, **healthy_point(t_in=35.0), test_speed_rpm=10000, design_speed_rpm=10000)
    result = evaluate_field_performance(field, design, engine=engine)
    assert result["deviation_power"] < -5.0
    assert result["performance_status"]["status"] == "UYGUN"
    t_out = next(row for row in result["comparison"] if row["name"] == "Çıkış Sıcaklığı")
    assert t_out["dev_pct"] is None
    assert t_out["dev_k"] == pytest.approx(field["t_out"] - design["t_out_c"], abs=0.02)


def test_f37_real_faults_are_still_critical(engine, design):
    worn = _field(design, t_out=design["t_out_c"] + 10.0)
    status = evaluate_field_performance(worn, design, engine=engine)["performance_status"]
    assert status["status"] == "KRİTİK"
    assert "ASME PTC 10 kabul limiti değildir" in status["description"]
    # design head reached only at 10000 rpm by a machine guaranteed to reach it at 9000 rpm
    weak = _field(design, test_speed_rpm=10000, design_speed_rpm=9000)
    result = evaluate_field_performance(weak, design, engine=engine)
    assert result["performance_status"]["status"] == "KRİTİK"
    assert any("farklı çalışma noktasından" in w for w in result["warnings"])


@pytest.mark.parametrize("speed", [0, -5, "abc", float("nan")])
def test_f37_invalid_speed_is_rejected(engine, design, speed):
    with pytest.raises(ValueError, match="Test devri"):
        evaluate_field_performance(_field(design, test_speed_rpm=speed), design, engine=engine)


# --- Finding 38: one unit against one unit --------------------------------------------------------

@pytest.mark.parametrize("units,stages,stage_index", [(2, 1, None), (3, 2, 1)])
def test_f38_one_unit_at_its_design_point(engine, units, stages, stage_index):
    result = execute_design_calculation(
        {**DESIGN, "p_in": 20.0, "num_units": units, "num_stages": stages, "intercooler_t": 40.0}, engine=engine
    )
    field = _field(result, test_speed_rpm=9000, design_speed_rpm=9000)
    if stage_index is not None:
        stage = result["stages"][stage_index]
        field.update(
            stage_index=stage_index, p_in=stage["p_in_bar"], p_out=stage["p_out_bar"], t_in=stage["t_in_c"], t_out=stage["t_out_c"]
        )
    check = evaluate_field_performance(field, result, engine=engine)
    deviations = [row["dev_pct"] for row in check["comparison"] + check["verdict_rows"] if row["dev_pct"] is not None]
    assert len(deviations) == 9
    assert max(map(abs, deviations)) < 0.5
    assert check["performance_status"]["status"] == "UYGUN"


def test_f38_desktop_gives_the_same_verdict(engine, design, healthy_point):
    from kasp.ui.performance_workflow import build_performance_report_payload

    point = healthy_point(speed_ratio=0.95)
    speeds = {"test_speed_rpm": 9500.0, "design_speed_rpm": 10000.0}
    web = evaluate_field_performance(_field(design, **point, **speeds), design, engine=engine)
    raw = _raw(engine, point["p_out"], point["t_out"], flow=point["flow"], **speeds)
    _, desktop = build_performance_report_payload({}, raw, design_inputs=DESIGN, design_results=design)
    assert desktop["performance_status"] == web["performance_status"]
    _, empty = build_performance_report_payload({}, raw)
    assert empty["performance_status"]["status"] == "REFERANS YOK"
    assert empty["deviation_power"] is None and empty["deviation_poly_eff"] is None


# --- Finding 39: no reference ---------------------------------------------------------------------

@pytest.mark.parametrize("reference", [None, {}])
def test_f39_no_design_reference_gives_no_verdict(engine, reference):
    result = evaluate_field_performance(
        {"p_in": 40.0, "p_out": 75.0, "t_in": 19.0, "t_out": 129.0, "flow": 100.0, "gas_comp": GAS, "eos_model": "pr"},
        reference, engine=engine,
    )
    assert result["poly_eff"] < 45.0
    assert result["performance_status"]["status"] == "REFERANS YOK"
    assert all(row["design_val"] is None and row["dev_pct"] is None for row in result["comparison"])
    assert result["deviation_poly_eff"] is None and result["expected_power"] is None

    from kasp.utils.reporting import REPORTLAB_LOADED, ReportGenerator
    if REPORTLAB_LOADED:
        assert ReportGenerator(io.BytesIO(), engine).generate_performance_report({}, result) is True


# --- Fix round 1: report rows and recommendation ---------------------------------------------------

def test_report_rows_outside_the_verdict_carry_no_verdict_icon(engine, design):
    pytest.importorskip("reportlab")
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Table

    from kasp.utils.reporting import ReportGenerator

    result = evaluate_field_performance(_field(design, fuel_flow_kgh=design["fuel_total_kgh"] * 1.2), design, engine=engine)
    assert result["performance_status"]["status"] == "UYGUN"
    assert abs(result["deviation_therm_eff"]) > 5.0 and abs(result["deviation_heat_rate"]) > 5.0
    story = []
    ReportGenerator(io.BytesIO(), engine)._append_remaining_performance_report_sections(
        story, {}, result, getSampleStyleSheet()
    )
    table = next(item for item in story if isinstance(item, Table))
    status = {row[0].text: row[4] for row in table._cellvalues[1:]}
    assert status.pop("Politropik Verim (%)") == "✓ UYGUN"
    assert {"Isıl Verim (%)", "Isı Oranı (kJ/kWh)", "Mil Gücü, ölçülen koşulda (kW)"} <= set(status)
    assert set(status.values()) == {"Bilgi"}


def test_verdict_without_speeds_asks_for_them(engine, design):
    without = evaluate_field_performance(_field(design), design, engine=engine)["performance_status"]
    assert without["status"] == "UYGUN"
    assert "test devri" in without["recommendation"] and "tasarım (garanti) devri" in without["recommendation"]
    speeds = {"test_speed_rpm": 9000, "design_speed_rpm": 9000}
    with_speeds = evaluate_field_performance(_field(design, **speeds), design, engine=engine)["performance_status"]
    assert with_speeds["recommendation"] == "Rutin izlemeye devam edin."


# --- Findings 64, 68: compressor power basis ------------------------------------------------------

def test_f64_ambient_air_does_not_change_compressor_shaft_power(engine, design):
    hot = evaluate_field_performance(_field(design, ambient_temp=40.0), design, engine=engine)
    assert hot["corrected_power_kw"] == pytest.approx(hot["shaft_power_kw"], abs=0.1)
    raw = _raw(engine, 75.0, 74.0, site_correction_inputs={"standard": "ASME PTC 22", "ambient_temp_c": 40.0})
    assert raw["corrected_power_kw"] == pytest.approx(raw["shaft_power_kw"])
    assert raw["corrected_driver_power_kw"] == pytest.approx(raw["motor_power_kw"] / 0.8375)


def test_f68_mechanical_loss_is_counted_once(engine, design):
    result = evaluate_field_performance(_field(design), design, engine=engine)
    assert result["motor_power_kw"] == pytest.approx(design["power_motor_per_unit_kw"], rel=1e-3)
    assert result["fuel_cons_kg_h"] == pytest.approx(design["fuel_total_kgh"], rel=1e-3)
    assert result["actual_heat_rate"] == pytest.approx(3600.0 / 0.35, rel=1e-4)
    assert result["deviation_heat_rate"] == pytest.approx(0.0, abs=0.05)
    fraction = evaluate_field_performance(_field(design, mech_eff=0.98), design, engine=engine)
    assert fraction["motor_power_kw"] == pytest.approx(result["motor_power_kw"])
    with pytest.raises(ValueError, match="Mekanik verim"):
        evaluate_field_performance(_field(design, mech_eff=0), design, engine=engine)


# --- Final wave: an edited row keeps the published flat altitude curve ----------------------------

@pytest.mark.parametrize("site, count", [
    ({"alt": 1500.0}, 1), ({"p_amb": 84.556}, 1), ({"alt": 0.0}, 0), ({"alt": 3500.0}, 1),
])
def test_flat_altitude_curve_is_reported_once(site, count):
    turbine = {"performance_correction_data": _shipped_faulty_curves()}
    warnings = TurbineSelector._curve_range_warnings(15.0, site.get("p_amb"), site.get("alt", 0.0), turbine)
    assert len(warnings) == count, warnings
    assert all("rakım eğrisi" in w for w in warnings)


def test_a_realistic_altitude_curve_is_not_reported():
    curve = {**_shipped_faulty_curves(), "altitude_correction": {"points": [0, 1000, 2000], "power_factor": [1.0, 0.9, 0.8]}}
    assert TurbineSelector._curve_range_warnings(15.0, None, 1500.0, {"performance_correction_data": curve}) == []
