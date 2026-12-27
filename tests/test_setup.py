"""First start (one page: the login), and what Settings took over from the old wizard:
checking keys and installing the Go tools."""
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from routes import setup_routes
from services import key_checks, tool_setup
from utils import config

FORM = {"email": "admin@example.com", "password": "long enough words"}


@pytest.fixture
def fresh(app, tmp_path, monkeypatch):
    """A toolkit that was never set up: its own .env, on this computer."""
    for key in ("ROOT_EMAIL", "ROOT_PASSWORD", "JWT_SECRET", "GITFIVE_VENV_PATH", "GITFIVE_SCRIPT_PATH"):
        monkeypatch.setenv(key, "")         # put back afterwards: update_env changes them
    monkeypatch.setattr(config, "ENV_PATH", tmp_path / ".env")
    monkeypatch.setattr(config, "_cache", {})
    monkeypatch.setattr(config, "_cache_mtime", None)
    monkeypatch.setattr(setup_routes, "CONFIG_PATH", tmp_path / ".env")
    monkeypatch.setattr(setup_routes, "SETUP_COMPLETE_FLAG", tmp_path / ".setup_complete")
    monkeypatch.setattr(setup_routes, "gitfive_settings", dict)
    return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 5000), follow_redirects=False)


def test_one_form_and_you_are_in(fresh, tmp_path):
    (tmp_path / ".env").write_text("# my notes\nSERPAPI_KEY=kept\n", encoding="utf-8")
    assert fresh.get("/").headers["location"] == "/setup"
    page = fresh.get("/setup").text
    assert 'name="email"' in page and 'name="password"' in page and "/dashboard" not in page
    assert fresh.post("/setup/admin", data=FORM).json() == {"success": True}
    # what the page does next: no restart, no second typing
    assert fresh.post("/login", json=FORM).status_code == 200
    assert fresh.get("/dashboard").status_code == 200
    saved = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "# my notes\nSERPAPI_KEY=kept\n" in saved and FORM["password"] not in saved


def test_setup_can_not_be_done_twice(fresh):
    assert fresh.post("/setup/admin", data=FORM).status_code == 200
    other = {"email": "other@example.com", "password": "another password"}
    assert fresh.post("/setup/admin", data=other).status_code == 401
    fresh.post("/login", json=FORM)
    assert fresh.post("/setup/admin", data=other).status_code == 409
    assert fresh.get("/setup").headers["location"] == "/"
    assert fresh.get("/setup/status").json() == {"setup_complete": True}


@pytest.mark.parametrize("change, says", [
    ({"email": "not an email"}, "email address"), ({"password": "short"}, "at least 10 characters"),
    ({"password": "x" * 73}, "too long"), ({"password": "пароль" * 7}, "too long")])
def test_a_wrong_field_is_said_plainly(fresh, change, says):
    response = fresh.post("/setup/admin", data={**FORM, **change})
    assert response.status_code == 400 and says in response.json()["detail"]
    assert "validation error" not in response.text and not setup_routes.check_setup_complete()


@pytest.mark.parametrize("password", ["x" * 72, "пароль" * 6])
def test_the_longest_password_works_whole(fresh, password):
    form = {**FORM, "password": password}
    assert fresh.post("/setup/admin", data=form).json() == {"success": True}
    assert fresh.post("/login", json={**form, "password": password[:-1]}).status_code == 401
    assert fresh.post("/login", json=form).status_code == 200


def test_a_longer_password_from_before_still_logs_in():
    import bcrypt
    from auth.auth_handler import AuthHandler
    saved = bcrypt.hashpw(b"x" * 72, bcrypt.gensalt(rounds=4)).decode()     # how setup cut it
    assert AuthHandler().verify_password("x" * 90, saved)


def test_setup_error_keeps_details_in_the_log(fresh, monkeypatch, caplog):
    def fail(config):
        raise OSError("[Errno 13] Permission denied: '/srv/secret/.env'")

    monkeypatch.setattr(setup_routes, "save_env_config", fail)
    response = fresh.post("/setup/admin", data=FORM)
    assert response.status_code == 500
    assert "/srv/secret" not in response.text and "server log" in response.json()["detail"]
    assert "/srv/secret" in caplog.text and not setup_routes.check_setup_complete()


def test_a_gitfive_on_this_computer_is_used(tmp_path, monkeypatch):
    gitfive = tmp_path / "GitFive"
    (gitfive / "venv" / "bin").mkdir(parents=True)
    (gitfive / "venv" / "bin" / "python").touch()
    (gitfive / "main.py").touch()
    # found as ../GitFive from the working directory
    (tmp_path / "app").mkdir()
    monkeypatch.chdir(tmp_path / "app")
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(tool_setup.subprocess, "run", fake_run)
    monkeypatch.setattr(tool_setup, "get_setting", lambda key: None)
    found = tool_setup.gitfive_settings()
    assert Path(found["GITFIVE_SCRIPT_PATH"]).is_absolute() and Path(found["GITFIVE_SCRIPT_PATH"]).samefile(gitfive / "main.py")
    assert Path(found["GITFIVE_VENV_PATH"]).is_absolute()
    # by GitFive's own packages, not GHunt's
    assert calls[0][-1] == tool_setup.GITFIVE_IMPORT_CHECK and "trio" in calls[0][-1]
    monkeypatch.setattr(tool_setup, "get_setting", lambda key: "/mine/main.py")
    assert tool_setup.gitfive_settings() == {}


# --- the Go tools ---

def test_go_install_stops_after_the_timeout(monkeypatch):
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(kw)
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])

    monkeypatch.setattr(tool_setup.shutil, "which", lambda cmd: f"/usr/bin/{cmd}")
    monkeypatch.setattr(tool_setup.subprocess, "run", fake_run)
    result = tool_setup.install_go_tool("SUBFINDER_PATH")
    assert seen["timeout"] == tool_setup.GO_INSTALL_TIMEOUT
    assert result["success"] is False and "took longer than" in result["message"]


def test_an_installed_tool_is_gos_own_and_its_path_is_saved(client, tmp_path, monkeypatch):
    from routes import settings_routes
    program = tmp_path / "bin" / "httpx"
    program.parent.mkdir()
    program.write_text("#!/bin/sh\n", encoding="utf-8")
    program.chmod(0o755)
    real = tool_setup.shutil.which
    # Python's httpx is a command of the same name, first on PATH
    monkeypatch.setattr(tool_setup.shutil, "which",
                        lambda cmd: {"go": "/usr/bin/go", "httpx": "/venv/bin/httpx"}.get(cmd) or real(cmd))
    monkeypatch.setattr(tool_setup.subprocess, "run", lambda cmd, **kw: SimpleNamespace(
        returncode=0, stdout=f"\n{tmp_path}\n" if cmd[1] == "env" else ""))
    saved = {}
    monkeypatch.setattr(settings_routes, "update_env", saved.update)
    answer = client.post("/api/settings/install-tool", json={"key": "HTTPX_PATH"}).json()
    assert answer["success"] and saved == {"HTTPX_PATH": str(program)}
    assert client.post("/api/settings/install-tool", json={"key": "JWT_SECRET"}).status_code == 400


@pytest.mark.parametrize("go, offer", [("/usr/bin/go", "go"), (None, "needs_go")])
def test_settings_offer_a_missing_tool(client, monkeypatch, go, offer):
    from routes import settings_routes
    monkeypatch.setattr(tool_setup, "tool_missing", lambda key: key == "HTTPX_PATH")
    monkeypatch.setattr(settings_routes.shutil, "which", lambda cmd: go)
    fields = {f["key"]: f for m in client.get("/api/settings").json()["modules"] for f in m["fields"]}
    assert fields["HTTPX_PATH"]["install"] == offer and "install" not in fields["SUBFINDER_PATH"]


# --- checking keys ---

def test_a_key_is_checked_typed_or_saved(client, monkeypatch):
    from routes import settings_routes
    asked = []
    monkeypatch.setitem(key_checks.CHECKS, "SEVEN_API_KEY",
                        lambda key: asked.append(key) or {"valid": True, "message": "ok"})
    monkeypatch.setattr(settings_routes, "get_setting", lambda key, default=None: "saved-key")
    for value in (" typed-key ", ""):
        assert client.post("/api/settings/check", json={"key": "SEVEN_API_KEY", "value": value}).json()["valid"]
    assert asked == ["typed-key", "saved-key"]
    assert client.post("/api/settings/check", json={"key": "JWT_SECRET", "value": "x"}).status_code == 400
    monkeypatch.setattr(settings_routes, "get_setting", lambda key, default=None: None)
    assert client.post("/api/settings/check", json={"key": "SEVEN_API_KEY"}).json()["valid"] is False


def test_every_checked_key_and_tool_is_in_settings(client):
    fields = {f["key"]: f for m in client.get("/api/settings").json()["modules"] for f in m["fields"]}
    assert all(fields[key].get("check") for key in key_checks.CHECKS)
    assert set(tool_setup.GO_TOOLS) <= set(fields)
