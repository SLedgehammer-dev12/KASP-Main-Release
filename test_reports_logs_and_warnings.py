"""Rapor dosya adları, kayıt ekranı erişimi ve akışı, görünür seçim uyarıları, çizim stilleri."""

import asyncio
import json
import logging
import re

import pytest
from fastapi.testclient import TestClient

from kasp.api import auth
from kasp.api.server import app
from kasp.api.v1.logs import stream_logs
from kasp.core.user_manager import UserManager
from kasp.data.database import UnitDatabase
from kasp.services.calculation_service import execute_design_calculation
from kasp.ui.diagram_svg import generate_3layer_diagram_svg
from kasp.utils.logging_handler import get_memory_log_handler

PW = "Baslangic1"
INPUTS = {
    "project_name": "Test", "p_in": 40.0, "p_in_unit": "bar(a)", "p_out": 60.0, "p_out_unit": "bar(a)",
    "t_in": 20.0, "t_in_unit": "°C", "flow": 50.0, "flow_unit": "kg/s", "gas_comp": {"METHANE": 100.0},
    "eos_method": "coolprop", "poly_eff": 85.0, "num_units": 1, "num_stages": 1,
}


@pytest.fixture
def client(tmp_path):
    db = UnitDatabase(str(tmp_path / "kasp.db"))
    manager = UserManager(db)
    manager.create_user("boss", PW, role="admin")
    manager.create_user("eng", PW, role="engineer")
    app.dependency_overrides[auth.get_db] = lambda: db
    yield TestClient(app)
    app.dependency_overrides.pop(auth.get_db)


def _login(client, username):
    """Yalnızca çerezle oturum açar; CSRF belirtecini döner."""
    response = client.post("/api/v1/auth/login", json={"username": username, "password": PW})
    assert response.status_code == 200
    return response.json()["csrf_token"]


@pytest.mark.parametrize("path, suffix", [
    ("performance-pdf", ".pdf"), ("pdf", ".pdf"), ("modules-excel", ".xlsx"),
])
def test_reports_accept_turkish_and_unsafe_file_names(client, path, suffix):
    body = {"inputs": INPUTS, "results": {}, "filename": f'Şırnak "İstasyonu"\r\nX{suffix}'}
    response = client.post(f"/api/v1/reports/{path}", json=body)
    assert response.status_code == 200, response.text
    name = re.fullmatch(r'attachment; filename="([A-Za-z0-9._-]+)"', response.headers["content-disposition"])
    assert name and name[1].endswith(suffix) and name[1].count(suffix) == 1


def test_logs_need_a_login_and_only_admins_clear_them(client):
    assert client.get("/api/v1/logs").status_code == 401
    assert client.get("/api/v1/logs/stream").status_code == 401
    assert client.delete("/api/v1/logs").status_code == 401
    csrf = _login(client, "eng")
    assert client.get("/api/v1/logs").status_code == 200
    assert client.delete("/api/v1/logs", headers={"X-CSRF-Token": csrf}).status_code == 403
    csrf = _login(client, "boss")
    assert client.delete("/api/v1/logs", headers={"X-CSRF-Token": csrf}).status_code == 200


def test_cookie_session_needs_the_csrf_token_to_change_something(client):
    csrf = _login(client, "boss")
    body = {"username": "yeni", "password": PW}
    assert client.post("/api/v1/users", json=body).status_code == 403
    assert client.post("/api/v1/users", json=body, headers={"X-CSRF-Token": "yanlis"}).status_code == 403
    assert client.post("/api/v1/users", json=body, headers={"X-CSRF-Token": csrf}).status_code == 200


def test_bearer_requests_and_expired_cookies_do_not_need_csrf(client):
    token = client.post("/api/v1/auth/login", json={"username": "boss", "password": PW}).json()["token"]
    body = {"username": "yeni", "password": PW}
    assert client.post("/api/v1/users", json=body, headers={"Authorization": f"Bearer {token}"}).status_code == 200
    client.cookies.clear()
    client.cookies.set("kasp_session", "suresi-dolmus")
    assert client.post("/api/v1/auth/login", json={"username": "boss", "password": PW}).status_code == 200


def test_log_stream_continues_when_the_buffer_is_full():
    handler = get_memory_log_handler()
    log = logging.getLogger("kasp.stream-test")
    log.setLevel(logging.INFO)
    for i in range(handler.capacity + 5):
        log.info("dolgu %d", i)

    async def read_next():
        body = (await stream_logs({})).body_iterator
        pending = asyncio.ensure_future(body.__anext__())
        await asyncio.sleep(0.1)
        log.info("yeni kayıt")
        try:
            return await asyncio.wait_for(pending, timeout=3)
        finally:
            await body.aclose()

    entry = json.loads(asyncio.run(read_next()).removeprefix("data: "))
    assert entry["message"] == "yeni kayıt"


class _Db:
    def __init__(self, turbines):
        self.turbines = turbines

    def get_all_turbines_full_data(self):
        if self.turbines is None:
            raise RuntimeError("veritabanı kilitli")
        return self.turbines


def _warnings(db, engine=None):
    result = execute_design_calculation(INPUTS, engine=engine, db=db)
    assert result["selected_units"] == []
    return " ".join(result.get("warnings", []))


def test_turbine_selection_errors_are_visible_in_the_result():
    assert "Türbin seçimi" in _warnings(_Db([{"model": "bozuk", "iso_power_kw": "abc"}]))
    assert "Türbin kataloğu" in _warnings(_Db(None))
    assert "Türbin" not in _warnings(_Db([]))


def test_missing_outlet_temperature_is_visible_in_the_result():
    from kasp.core.thermo import ThermoEngine

    class NoOutletTemperature(ThermoEngine):
        def calculate_design_performance_with_mode(self, inputs):
            result = super().calculate_design_performance_with_mode(inputs)
            result.pop("t_out")
            return result

    assert "65 °C" in _warnings(_Db([]), NoOutletTemperature())
    assert "65 °C" not in _warnings(_Db([]))


def test_architecture_drawing_styles_stay_inside_the_drawing():
    svg = generate_3layer_diagram_svg({})
    style = re.search(r"<style>(.*?)</style>", svg, re.S)[1]
    selectors = [s.strip() for s in re.findall(r"([^{}]+)\{", style)]
    assert selectors and all(s.startswith(".kasp-architecture ") for s in selectors)
    assert 'class="kasp-architecture"' in svg.split(">", 1)[0]


def test_logs_are_collected_from_server_start():
    import subprocess
    import sys

    code = "import logging, kasp.api.v1.logs; print([type(h).__name__ for h in logging.getLogger().handlers])"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert "MemoryRingLogHandler" in out.stdout, out.stderr
