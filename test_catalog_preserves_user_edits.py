"""Katalogdaki kullanıcı düzenlemeleri örnek veri yüklemesiyle silinmemeli."""

import pytest

from kasp.data.database import UnitDatabase


@pytest.fixture
def path(tmp_path):
    return str(tmp_path / "kasp.db")


def _open(path):
    return UnitDatabase(path)


def _by_model(db, model):
    return next((t for t in db.get_all_turbines_full_data() if t["model"] == model), None)


def _make_legacy(db):
    """Sürüm damgası olmayan, 166'dan az türbinli eski veritabanı."""
    conn = db.get_connection()
    conn.execute("PRAGMA user_version = 0")
    conn.commit()


def test_new_database_gets_the_full_catalog(path):
    db = _open(path)
    assert len(db.get_all_turbines_full_data()) >= 166
    assert len(db.get_all_compressors_full_data()) >= 32


def test_deleted_and_edited_turbines_survive_reopening(path):
    db = _open(path)
    deleted, edited = db.get_all_turbines_full_data()[:2]
    db.delete_turbine(deleted["id"])
    db.update_turbine(edited["id"], {"iso_power_kw": 12345.0})
    again = _open(path)
    assert _by_model(again, deleted["model"]) is None
    assert again.get_turbine_by_id(edited["id"])["iso_power_kw"] == 12345.0


def test_own_turbine_without_flow_limits_does_not_reset_the_catalog(path):
    db = _open(path)
    edited = db.get_all_turbines_full_data()[0]
    db.update_turbine(edited["id"], {"iso_power_kw": 12345.0})
    db.add_turbine({"manufacturer": "Biz", "model": "Yeni", "type": "Industrial", "iso_power_kw": 5000, "iso_heat_rate_kj_kwh": 11000})
    assert _open(path).get_turbine_by_id(edited["id"])["iso_power_kw"] == 12345.0


def test_deleted_and_edited_compressors_survive_reopening(path):
    db = _open(path)
    rows = db.get_all_compressors_full_data()
    c33 = next(c for c in rows if c["model"] == "C33")
    edited = next(c for c in rows if c["model"] != "C33")
    db.delete_compressor(c33["id"])
    db.update_compressor(edited["id"], {"max_pressure_ratio": 9.87})
    after = {c["model"]: c for c in _open(path).get_all_compressors_full_data()}
    assert "C33" not in after
    assert after[edited["model"]]["max_pressure_ratio"] == 9.87


def test_legacy_upgrade_adds_missing_models_and_keeps_user_edits(path):
    db = _open(path)
    missing, stale, edited = db.get_all_turbines_full_data()[:3]
    conn = db.get_connection()
    conn.execute("DELETE FROM Turbines WHERE id=?", (missing["id"],))
    conn.execute("UPDATE Turbines SET iso_power_kw=1, last_updated=created_date WHERE id=?", (stale["id"],))
    conn.execute("UPDATE Turbines SET iso_power_kw=12345, last_updated=datetime(created_date, '+1 day') WHERE id=?", (edited["id"],))
    compressor = db.get_all_compressors_full_data()[0]
    conn.execute("UPDATE Compressors SET max_pressure_ratio=9.87 WHERE id=?", (compressor["id"],))
    _make_legacy(db)
    again = _open(path)
    assert _by_model(again, missing["model"]) is not None
    assert again.get_turbine_by_id(stale["id"])["iso_power_kw"] == stale["iso_power_kw"]
    assert again.get_turbine_by_id(edited["id"])["iso_power_kw"] == 12345.0
    kept = next(c for c in again.get_all_compressors_full_data() if c["id"] == compressor["id"])
    assert kept["max_pressure_ratio"] == 9.87


def test_failed_load_is_retried_on_next_start(path, monkeypatch):
    import kasp.data.database as module

    real = module.validate_sample_data
    monkeypatch.setattr(module, "validate_sample_data", lambda *a: ([], ["bozuk"]))
    assert _open(path).get_all_turbines_full_data() == []
    monkeypatch.setattr(module, "validate_sample_data", real)
    assert len(_open(path).get_all_turbines_full_data()) >= 166
