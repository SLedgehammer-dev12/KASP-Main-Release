"""Oturumların hesap durumunu izlemesi, ilk/son yönetici koruması ve kullanıcı silme."""

import pytest
from fastapi.testclient import TestClient

from kasp.api import auth
from kasp.api.server import app
from kasp.core.user_manager import UserManager
from kasp.data.database import UnitDatabase

PW = "Baslangic1"
NEW_PW = "Degisti123"


@pytest.fixture
def db(tmp_path):
    database = UnitDatabase(str(tmp_path / "kasp.db"))
    app.dependency_overrides[auth.get_db] = lambda: database
    yield database
    app.dependency_overrides.pop(auth.get_db)


@pytest.fixture
def mgr(db):
    manager = UserManager(db)
    manager.create_user("boss", PW, role="admin")
    return manager


def _client(host="127.0.0.1"):
    return TestClient(app, client=(host, 50000))


def _login(username, password=PW):
    client = _client()
    response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    return client


def _status(client):
    return client.get("/api/v1/auth/me").status_code


def test_session_ends_when_account_is_disabled(mgr):
    user, _ = mgr.create_user("eng", PW, role="engineer")
    client = _login("eng")
    assert _status(client) == 200
    mgr.update_user(user.id, is_active=0)
    assert _status(client) == 401
    mgr.update_user(user.id, is_active=1)
    assert _status(client) == 401


def test_session_ends_when_account_is_deleted(mgr):
    user, _ = mgr.create_user("eng", PW, role="engineer")
    client = _login("eng")
    mgr.delete_user(user.id)
    assert _status(client) == 401


def test_role_change_applies_to_open_session(mgr):
    second, _ = mgr.create_user("second", PW, role="admin")
    client = _login("second")
    assert client.get("/api/v1/users").status_code == 200
    mgr.update_user(second.id, role="viewer")
    assert client.get("/api/v1/users").status_code == 403


def test_password_reset_ends_open_sessions(mgr):
    user, _ = mgr.create_user("eng", PW, role="engineer")
    client = _login("eng")
    mgr.admin_reset_password(user.id, NEW_PW)
    assert _status(client) == 401


def test_own_password_change_keeps_this_session_and_ends_the_others(mgr):
    user, _ = mgr.create_user("eng", PW, role="engineer")
    mgr.update_user(user.id, must_change_password=1)
    here, elsewhere = _login("eng"), _login("eng")
    response = here.post("/api/v1/auth/change-password", json={"old_password": PW, "new_password": NEW_PW})
    assert response.status_code == 200
    me = here.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["must_change_password"] is False
    assert _status(elsewhere) == 401


def test_web_can_delete_a_user(mgr):
    user, _ = mgr.create_user("eng", PW)
    response = _login("boss").delete(f"/api/v1/users/{user.id}")
    assert response.status_code == 200
    assert mgr.db.get_user_by_id(user.id) is None


def test_deleting_an_unknown_user_is_an_error(mgr):
    assert _login("boss").delete("/api/v1/users/9999").status_code == 400


@pytest.mark.parametrize("change", [{"role": "viewer"}, {"is_active": 0}])
def test_last_active_admin_keeps_access(mgr, change):
    boss = mgr.db.get_user_by_username("boss")
    passive, _ = mgr.create_user("passive", PW, role="admin")
    assert mgr.update_user(passive.id, is_active=0)
    assert not mgr.update_user(boss["id"], **change)
    assert mgr.db.get_user_by_id(boss["id"]) == boss


def test_last_admin_cannot_be_deleted_or_toggled(mgr):
    boss = mgr.db.get_user_by_username("boss")
    assert not mgr.delete_user(boss["id"])
    assert not mgr.toggle_user_active(boss["id"])
    assert mgr.db.get_user_by_id(boss["id"])["is_active"] == 1


def test_web_explains_why_the_last_admin_cannot_be_demoted(mgr):
    boss = mgr.db.get_user_by_username("boss")
    response = _login("boss").put(f"/api/v1/users/{boss['id']}", json={"role": "viewer"})
    assert response.status_code == 400
    assert "yönetici" in response.json()["detail"]


def test_admin_can_be_demoted_while_another_remains(mgr):
    second, _ = mgr.create_user("second", PW, role="admin")
    assert mgr.update_user(second.id, role="viewer")


def test_unknown_role_is_rejected(mgr):
    user, err = mgr.create_user("eng", PW, role="superking")
    assert user is None and "rol" in err.lower()
    boss = _login("boss")
    body = {"username": "eng", "password": PW, "role": "superking"}
    assert boss.post("/api/v1/users", json=body).status_code == 400


def test_web_setup_creates_the_first_admin_once(db):
    client = _client()
    assert client.get("/api/v1/auth/setup").json() == {"needed": True}
    assert client.post("/api/v1/auth/setup", json={"password": "kisa"}).status_code == 400
    assert client.post("/api/v1/auth/setup", json={"password": PW}).status_code == 200
    me = _login("admin").get("/api/v1/auth/me").json()["user"]
    assert me["role"] == "admin" and me["must_change_password"] is False
    assert client.get("/api/v1/auth/setup").json() == {"needed": False}
    assert client.post("/api/v1/auth/setup", json={"password": NEW_PW}).status_code == 409
    _login("admin")


def test_web_setup_is_refused_from_another_computer(db):
    remote = _client("192.168.1.20")
    assert remote.get("/api/v1/auth/setup").json() == {"needed": False}
    assert remote.post("/api/v1/auth/setup", json={"password": PW}).status_code == 403
    assert db.get_user_by_username("admin") is None
