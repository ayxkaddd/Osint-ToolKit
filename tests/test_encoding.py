"""Text is UTF-8 whatever language the system is set to.

Python reads and writes text in the system's encoding unless told otherwise: cp1251 on
a Russian or Ukrainian Windows, cp1252 on most others. The toolkit's files (.env, the
WhatsMyName list, plugin.yaml, case data) are UTF-8, so on those systems the username
search, settings and the setup page failed while every test here passed on Linux.

Two guards: every text open/read/write/subprocess in the code names its encoding
(checked from the source), and the tests below run again in a Python whose system
encoding is ASCII, which fails on any non-ASCII text that goes through the default.
"""
import ast
import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from conftest import REPO

NON_ASCII = "Расследование — Київ 🔍"
CHILD = "OSINT_TESTS_NON_UTF8_CHILD"


# --- Every text file and tool output names its encoding ---

SOURCES = ["main.py", "auth", "models", "routes", "services", "utils", "cli", "tests"]


def _sources():
    from services.pluginkit.constants import BUNDLED
    for root in SOURCES:
        path = REPO / root
        yield from [path] if path.is_file() else sorted(path.rglob("*.py"))
    # the toolkit's own plugins; folders the user added are their code
    yield from sorted((REPO / "plugins").glob("*.py"))
    for plugin_id in sorted(BUNDLED):
        yield from sorted((REPO / "plugins" / plugin_id).rglob("*.py"))


def _kw(call, name):
    return next((k.value for k in call.keywords if k.arg == name), None)


def _arg(call, index, name):
    found = _kw(call, name)
    if found is None and len(call.args) > index:
        found = call.args[index]
    return found


def _is_true(node):
    return node is not None and not (isinstance(node, ast.Constant) and not node.value)


def _mode_is_text(mode, default, text_letter=""):
    """A mode that isn't a plain string counts as text, so it must name an encoding too."""
    if mode is None:
        mode = ast.Constant(default)
    if not isinstance(mode, ast.Constant) or not isinstance(mode.value, str):
        return True
    return text_letter in mode.value if text_letter else "b" not in mode.value


def _needs_encoding(call):
    """Why this call uses the system's encoding when it has no encoding=, or None."""
    func = call.func
    name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
    owner = func.value.id if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) else None
    if name in ("read_text", "write_text", "TextIOWrapper", "getoutput", "getstatusoutput",
                "FileHandler", "RotatingFileHandler", "TimedRotatingFileHandler"):
        return name
    if name == "popen" and owner == "os":
        return "os.popen"
    if name == "open":
        if owner in ("Image", "tarfile", "zipfile", "archive", "webbrowser", "os"):  # binary (a zip's members too), or not files
            return None
        if owner in ("gzip", "bz2", "lzma"):
            return "text mode" if _mode_is_text(_arg(call, 1, "mode"), "rb", "t") else None
        # open(file, mode), io.open / aiofiles.open(file, mode), path.open(mode)
        index = 1 if isinstance(func, ast.Name) or owner in ("io", "aiofiles", "codecs") else 0
        return "text mode" if _mode_is_text(_arg(call, index, "mode"), "r") else None
    if name == "fdopen":
        return "text mode" if _mode_is_text(_arg(call, 1, "mode"), "r") else None
    if name in ("NamedTemporaryFile", "TemporaryFile", "SpooledTemporaryFile"):
        index = 1 if name == "SpooledTemporaryFile" else 0
        return "text mode" if _mode_is_text(_arg(call, index, "mode"), "w+b") else None
    if name in ("run", "Popen", "check_output", "call", "check_call") and (owner == "subprocess" or (
            owner is None and name in ("Popen", "check_output"))):
        if _is_true(_kw(call, "text")) or _is_true(_kw(call, "universal_newlines")):
            return "text=True"
    return None


def test_text_io_names_its_encoding():
    problems = []
    for path in _sources():
        source = path.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(source, str(path))):
            if isinstance(node, ast.Call) and _kw(node, "encoding") is None and (why := _needs_encoding(node)):
                line = ast.get_source_segment(source, node).splitlines()[0]
                problems.append(f"{path.relative_to(REPO)}:{node.lineno}: {why}: {line.strip()}")
    assert not problems, "add encoding=\"utf-8\" (and errors=\"replace\" for tool output):\n" + "\n".join(problems)


@pytest.mark.parametrize("code, flagged", [
    ("open(p)", True),
    ("open(p, 'w')", True),
    ("open(p, 'rb')", False),
    ("open(p, encoding='utf-8')", False),
    ("open(p, mode)", True),
    ("path.open()", True),
    ("path.open('wb')", False),
    ("Image.open(p)", False),
    ("gzip.open(p, 'rb')", False),
    ("gzip.open(p, 'rt')", True),
    ("p.read_text()", True),
    ("p.write_text(s)", True),
    ("p.write_text(s, encoding='utf-8')", False),
    ("tempfile.NamedTemporaryFile(suffix='.zip')", False),
    ("tempfile.NamedTemporaryFile('w', suffix='.txt')", True),
    ("subprocess.run(cmd, capture_output=True)", False),
    ("subprocess.run(cmd, capture_output=True, text=True)", True),
    ("subprocess.run(cmd, text=True, encoding='utf-8', errors='replace')", False),
    ("subprocess.Popen(cmd, universal_newlines=True)", True),
    ("logging.FileHandler('x.log')", True),
])
def test_the_check_finds_the_default_encoding(code, flagged):
    call = ast.parse(code).body[0].value
    assert bool(_kw(call, "encoding") is None and _needs_encoding(call)) == flagged


# --- Non-ASCII text survives the files it goes through ---

def test_settings_keep_non_ascii_values(monkeypatch):
    from utils.config import get_setting, update_env
    # update_env also sets os.environ, which on Linux with an ASCII locale (the child
    # run below) can't hold non-ASCII at all; Windows can. The file is what's tested.
    monkeypatch.setattr(os, "environ", dict(os.environ))
    update_env({"ENCODING_TEST_VALUE": NON_ASCII})
    try:
        assert NON_ASCII.encode("utf-8") in Path(".env").read_bytes()
        assert get_setting("ENCODING_TEST_VALUE") == NON_ASCII
        # and the next save keeps it
        update_env({"ENCODING_TEST_OTHER": "x"})
        assert get_setting("ENCODING_TEST_VALUE") == NON_ASCII
    finally:
        update_env({"ENCODING_TEST_VALUE": None, "ENCODING_TEST_OTHER": None})


def test_whatsmyname_list_with_non_ascii_sites(tmp_path, monkeypatch):
    from services import username_service
    sites = {"sites": [{"name": "ВКонтакте", "cat": "social"}, {"name": "Ⓜ️ Mastodon ✓", "cat": "social"}]}
    text = json.dumps(sites, ensure_ascii=False)
    monkeypatch.setattr(username_service, "proxied_get", lambda url, **kw: httpx.Response(
        200, content=text.encode("utf-8"), headers={"Content-Type": "application/json; charset=utf-8"},
        request=httpx.Request("GET", url)))
    local = tmp_path / "assets" / "wmn-data.json"
    monkeypatch.setattr(username_service.StreamingUsernameSearchService, "WMN_LOCAL", local)

    username_service.StreamingUsernameSearchService().get_metadata()  # downloads and saves it
    assert json.loads(local.read_bytes().decode("utf-8")) == sites
    # read back from the saved copy
    assert username_service.StreamingUsernameSearchService().get_metadata() == sites


def test_case_data_keeps_non_ascii_text(client):
    from services.investigation_service import InvestigationService
    response = client.post("/api/investigations/create", data={"name": NON_ASCII, "description": NON_ASCII})
    data = response.json()
    inv = data.get("investigation_id") or data["investigation"]["investigation_id"]
    from routes.investigation_routes import investigation_service
    result_id = investigation_service.save_investigation_result(
        UUID(inv), "whois", "lookup", {"domain": "пример.рф"}, {"registrant": NON_ASCII})
    note = client.post(f"/api/investigations/{inv}/notes",
                       json={"title": NON_ASCII, "content": f"# {NON_ASCII}\n\nтекст заметки"}).json()["note_id"]

    fresh = InvestigationService()  # nothing from memory, all from the files
    assert fresh.get_investigation_info(UUID(inv))["name"] == NON_ASCII
    assert fresh.get_result(UUID(inv), result_id)["result"]["registrant"] == NON_ASCII
    assert fresh.get_note(UUID(inv), UUID(note))["content"].endswith("текст заметки")
    response = client.get(f"/investigations/{inv}/graph")
    assert response.status_code == 200 and NON_ASCII in response.text


def test_plugin_with_non_ascii_text(client):
    from services import plugin_loader
    folder = Path("plugins/encoding_test")
    folder.mkdir()
    (folder / "plugin.yaml").write_bytes(
        (REPO / "plugins/crtsh/plugin.yaml").read_bytes()
        + f"\ndescription: \"{NON_ASCII}\"\n".encode())
    try:
        plugin_loader.refresh(force=True)
        assert plugin_loader.get("encoding_test").manifest.description == NON_ASCII
        plugin_loader.write_trust("encoding_test", "local")
        assert client.get("/api/plugins").status_code == 200
    finally:
        plugin_loader.write_trust("encoding_test", None)
        for path in folder.iterdir():
            path.unlink()
        folder.rmdir()
        plugin_loader.refresh(force=True)


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in tool is a shell script")
def test_tool_output_in_another_encoding(tmp_path, monkeypatch):
    from services import tool_setup
    tool = tmp_path / "go"
    # cp866 Cyrillic and a byte that isn't UTF-8, as a Windows console tool may print
    tool.write_bytes(b"#!/bin/sh\nprintf 'no network \\215\\245\\377\\n'\nexit 1\n")
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    result = tool_setup.install_go_tool("SUBFINDER_PATH")
    assert result["success"] is False and "no network" in result["message"]


def test_a_failed_username_search_tells_the_page(client, monkeypatch):
    from fastapi import HTTPException
    from routes.username_routes import search_service

    def no_list():
        raise HTTPException(status_code=502, detail="Failed to fetch the WhatsMyName site list")

    monkeypatch.setattr(search_service, "get_metadata", no_list)
    response = client.get("/api/username/search/stream", params={"username": "someuser"})
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["event_type"] == "error" and "WhatsMyName" in events[-1]["data"]["message"]

    monkeypatch.setattr(search_service, "get_metadata", lambda: 1 / 0)
    response = client.get("/api/username/search/stream", params={"username": "someuser"})
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["event_type"] == "error" and events[-1]["data"]["message"].startswith("The search failed")


# --- All of the above again, on a system that isn't UTF-8 ---

def test_the_child_runs_on_a_non_utf8_system():
    import locale
    if os.environ.get(CHILD):
        assert locale.getpreferredencoding(False).lower().replace("-", "") not in ("utf8", "utf_8")
        assert not sys.flags.utf8_mode


@pytest.mark.skipif(sys.platform == "darwin", reason="macOS is always UTF-8")
def test_under_a_non_utf8_system_encoding():
    if os.environ.get(CHILD):
        pytest.skip("this is the child")
    # LC_ALL=C makes the system encoding ASCII on Linux (stricter than cp1251: any
    # non-ASCII byte fails); on Windows the system's own code page is used
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LC_", "LANG", "PYTHONUTF8"))}
    env.update({"LC_ALL": "C", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0", CHILD: "1",
                "PYTHONIOENCODING": "utf-8"})
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(Path(__file__)),
         "-W", "ignore::DeprecationWarning"],
        cwd=REPO, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]
