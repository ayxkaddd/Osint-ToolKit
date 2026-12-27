"""debug.log: written only when asked for, and never with keys or people in it."""
import asyncio
import logging
import os
import shutil
import socket
import stat
import subprocess
import sys
import time
from types import SimpleNamespace

import httpx
import pytest

from conftest import REPO
from utils import config, debug_log, launch

SECRETS = {"SHODAN_API_KEY": "sh0danKEYvalue", "DROPBOX_COOKIES": "t=abcdefghij0123456789; lid=ZYXWVUTSRQ9876543210",
           "ROOT_EMAIL": "operator@example.com"}


@pytest.fixture
def debug(tmp_path, monkeypatch):
    """The log switched on, in its own folder: a function that reads the file."""
    env = tmp_path / ".env"
    env.write_text("".join(f"{k}='{v}'\n" for k, v in SECRETS.items()), encoding="utf-8")
    monkeypatch.setattr(config, "ENV_PATH", env)
    monkeypatch.setattr(config, "_cache", {})
    monkeypatch.setattr(config, "_cache_mtime", None)
    path = tmp_path / "debug.log"
    assert debug_log.start(path)
    yield SimpleNamespace(path=path, text=lambda: path.read_text(encoding="utf-8"))
    debug_log.stop()


def test_nothing_is_written_unless_asked(client, monkeypatch):
    monkeypatch.delenv(debug_log.ENV_FLAG, raising=False)
    monkeypatch.setattr(debug_log, "get_setting", lambda key: None)
    assert not debug_log.asked_for() and not debug_log.active()
    client.get("/api/investigations/")
    debug_log.searched("someone")
    assert not debug_log.LOG_PATH.exists() and not debug_log._searched
    monkeypatch.setattr(debug_log, "get_setting", lambda key: "true")
    assert debug_log.asked_for()


@pytest.mark.parametrize("line, gone, kept", [
    ("key sh0danKEYvalue refused", "sh0danKEYvalue", "key [SHODAN_API_KEY] refused"),
    ("sent lid=ZYXWVUTSRQ9876543210", "ZYXWVUTSRQ", "[DROPBOX_COOKIES]"),
    ("by operator@example.com", "operator", "[ROOT_EMAIL]"),
    ("found jane.doe+x@mail.example.org there", "jane", "found [email] there"),
    ("asked for jane%40example.org", "jane", "[email]"),
    ("GET https://user:pw@site.test:8443/u/janedoe?key=abc failed", "janedoe", "GET https://site.test:8443 failed"),
    ("socks5://name:secretpw@10.1.2.3:1080 timed out", "secretpw", "socks5://10.1.2.3:1080 timed out"),
    ("next=https%3A%2F%2Fsite.test%2Fjanedoe", "janedoe", "[address]"),
    ("called +380 (67) 123-45-67 twice", "123", "called [phone] twice"),
    ("called 067 123 45 67 twice", "123", "[phone]"),
    ("user 5012345678 left", "5012345678", "user [number] left"),
    ("Cookie: a=b; session=c", "session", "Cookie: [hidden]"),
    ('{"access_token": "abcdef123"}', "abcdef123", "[hidden]"),
    ("got eyJhbGciOi.eyJzdWIiOi.c2lnbmF0dXJl", "eyJ", "got [token]"),
    ("input_value='janedoe', input_type=str", "janedoe", "input_value=[hidden], input_type=str"),
    ("Check adobe: error (HTTP 403), 120 ms", "", "Check adobe: error (HTTP 403), 120 ms"),
])
def test_what_is_taken_out(debug, line, gone, kept):
    logging.getLogger("services.anything").debug("%s", line)
    written = debug.text()
    assert kept in written and (not gone or gone not in written.split("Packages:")[1])


def test_what_was_searched_is_taken_out(debug):
    debug_log.searched({"username": "Jane_Doe", "limit": 50, "type": "username"})
    debug_log.searched(["John Smith", "Київ", "boss@corp.test"])
    log = logging.getLogger("services.x")
    log.info("jane_doe has a page at https://jane_doe.site.test/, a username of 50")
    log.info("Smith, john smith, київ, John%20Smith and boss; not blacksmith's")
    text = debug.text()
    assert "[searched] has a page at https://[searched].site.test, a username of 50" in text
    assert "[searched], [searched], [searched], [searched] and [searched]; not blacksmith's" in text


def test_a_traceback_is_redacted_too(debug):
    home = os.path.expanduser("~")
    debug_log.searched("janedoe")
    try:
        raise ValueError(f"janedoe: https://site.test/janedoe with sh0danKEYvalue in {home}/x.json for a@b.example")
    except ValueError:
        logging.getLogger("services.x").exception("It failed")
    text = debug.text()
    assert "ValueError: [searched]: https://site.test with [SHODAN_API_KEY] in ~/x.json for [email]" in text
    assert "Traceback" in text and home not in text


def test_loggers_that_name_people_leave_their_values_out(debug):
    logging.getLogger("services.vk_history_service").info("Processing message ID %s: %s...", 7, "private words")
    logging.getLogger("telethon.client").warning("private words")
    logging.getLogger("curl_cffi").info("chatter")
    text = debug.text()
    assert "Processing message ID %s: %s..." in text and "private words" not in text and "chatter" not in text


def test_a_long_message_is_cut_after_it_is_redacted(debug):
    logging.getLogger("services.x").info("x " * (debug_log.TEXT_MAX // 2 - 3) + "sh0danKEYvalue")
    assert "sh0dan" not in debug.text() and "[...]" in debug.text()


def test_the_console_shows_no_more_than_before(tmp_path, capsys):
    console = logging.StreamHandler()
    logging.getLogger().addHandler(console)
    try:
        assert debug_log.start(tmp_path / "debug.log")
        logging.getLogger("services.x").debug("only for the file")
        logging.getLogger("services.x").info("for both")
    finally:
        debug_log.stop()
        logging.getLogger().removeHandler(console)
    said = capsys.readouterr().err
    assert "for both" in said and "only for the file" not in said
    assert console.level == logging.NOTSET and logging.getLogger("services").level == logging.NOTSET


def test_each_run_has_its_own_file_and_one_older_is_kept(tmp_path):
    path = tmp_path / "debug.log"
    for run in ("first", "second", "third"):
        assert debug_log.start(path)
        logging.getLogger("services.x").info("%s run", run)
        debug_log.stop()
    assert "third run" in path.read_text(encoding="utf-8") and path.read_text(encoding="utf-8").startswith("OSINT")
    assert "second run" in (tmp_path / "debug.log.1").read_text(encoding="utf-8")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["debug.log", "debug.log.1"]
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_a_folder_that_cannot_be_written_does_not_stop_the_app(tmp_path):
    assert not debug_log.start(tmp_path / "missing" / "debug.log") and not debug_log.active()


def test_requests_are_logged_by_route(debug, app, client, investigation):
    from fastapi.testclient import TestClient
    logged = TestClient(app, cookies=client.cookies, raise_server_exceptions=False)
    logged.get(f"/api/investigations/{investigation}/results", params={"q": "janedoe"})
    logged.get("/api/nothing/janedoe")
    logging.getLogger("services.x").info("janedoe later")
    text = debug.text()
    assert "GET /api/investigations/{investigation_id}/results 200, " in text
    assert "GET (no such page) 404, " in text
    assert "janedoe" not in text and investigation not in text


def test_a_saved_lookup_marks_what_it_searched(debug, client, monkeypatch):
    """A JSON body is not in the address: the saving decorator knows it."""
    from utils.investigation_decorator import save_investigation

    @save_investigation(service_name="x", method_name="y")
    async def lookup(username: str, deep: bool = False):
        logging.getLogger("services.x").debug("asking about %s", username)
        return {}

    asyncio.run(lookup(username="janedoe"))
    assert "asking about [searched]" in debug.text()


def test_outgoing_requests_say_how_they_ended(debug, monkeypatch):
    async def ask():
        async with httpx.AsyncClient() as client:
            await client.get("http://127.0.0.1:9/u/janedoe?key=abcdef")

    with pytest.raises(httpx.ConnectError):
        asyncio.run(ask())
    with debug_log.outgoing("POST", "https://site.test/janedoe", True) as done:
        done(SimpleNamespace(status_code=403))
    text = debug.text()
    assert "-> GET http://127.0.0.1:9 ConnectError, " in text
    assert "-> POST https://site.test 403, " in text and "ms, proxy" in text and "janedoe" not in text


def test_httpx_is_left_as_it_was(tmp_path):
    before = httpx.AsyncHTTPTransport.handle_async_request
    debug_log.start(tmp_path / "debug.log")
    assert httpx.AsyncHTTPTransport.handle_async_request is not before
    debug_log.stop()
    assert httpx.AsyncHTTPTransport.handle_async_request is before


def test_email_checks_say_what_they_answered(debug):
    from services.email_accounts import _ask
    from services.email_accounts.base import Check, CheckError

    async def refused(email, http):
        raise CheckError(f"The site said no to {email}")

    check = Check("somesite", "Some site", "site.test", "other", "signup", refused)
    answer = asyncio.run(_ask(check, "jane@example.org", None))
    assert answer.reason == "The site said no to jane@example.org"
    assert "Check somesite: error (The site said no to [email]), " in debug.text()


def test_tools_are_logged_without_their_arguments(debug):
    from utils.subprocess_runner import run_command
    asyncio.run(run_command(["true", "janedoe"], timeout=10))
    assert "true ended: exit code 0, " in debug.text() and "janedoe" not in debug.text()


def test_settings_switch_it_while_the_app_runs(client, monkeypatch):
    def shown():
        fields = [f for m in client.get("/api/settings").json()["modules"] for f in m["fields"]]
        return next(f["display"] for f in fields if f["key"] == "DEBUG_LOG")

    def save(value):
        return client.post("/api/settings/update", json={"DEBUG_LOG": value})

    assert shown() == "false"
    try:
        assert save("true").json()["updated"] == ["DEBUG_LOG"] and shown() == "true" and debug_log.asked_for()
        client.get("/api/investigations/", params={"q": "janedoe"})
        text = debug_log.LOG_PATH.read_text(encoding="utf-8")
        assert "Settings set: " in text and "GET /api/investigations/ 200, " in text and "janedoe" not in text
        assert save("false").status_code == 200 and shown() == "false" and not debug_log.asked_for()
        size = debug_log.LOG_PATH.stat().st_size
        client.get("/api/investigations/")
        assert debug_log.LOG_PATH.stat().st_size == size
        # a folder that can't be written: said, and not saved as on
        monkeypatch.setattr(debug_log, "start", lambda: False)
        assert save("true").status_code == 400 and not debug_log.asked_for()
    finally:
        debug_log.stop()
        config.update_env({"DEBUG_LOG": None})
        for left in debug_log.LOG_PATH.parent.glob("debug.log*"):
            left.unlink()


def test_switching_it_off_also_ends_what_the_flag_started(client, monkeypatch, debug):
    monkeypatch.setattr(config, "update_env", None)
    monkeypatch.setattr("routes.settings_routes.update_env", lambda values: None)
    assert client.post("/api/settings/update", json={"DEBUG_LOG": "false"}).status_code == 200
    assert not debug_log.active()


def test_the_setup_is_described_by_name(debug):
    debug_log.describe_setup()
    text = debug.text()
    assert "Settings set: DROPBOX_COOKIES, SHODAN_API_KEY" in text and "ROOT_EMAIL" not in text


@pytest.mark.parametrize("args, flag, address", [
    ([], None, ("127.0.0.1", 8000)), (["--debug"], "true", ("127.0.0.1", 8000)),
    (["--host", "0.0.0.0", "--port", "9000"], None, ("0.0.0.0", 9000))])
def test_the_launcher(monkeypatch, args, flag, address):
    import uvicorn
    started = []
    monkeypatch.setenv(debug_log.ENV_FLAG, "")
    monkeypatch.setattr(uvicorn, "run", lambda app, host, port: started.append((app, host, port)))
    assert launch.run(args) == 0
    assert started == [("main:app", *address)] and (os.environ[debug_log.ENV_FLAG] or None) == flag


def test_it_starts_for_real(tmp_path):
    """python main.py --debug, in a folder of its own."""
    for name in ("static", "templates"):
        (tmp_path / name).symlink_to(REPO / name)
    for name in ("resources.json", ".env", ".setup_complete"):      # the tests' own .env
        shutil.copy(name, tmp_path / name)
    (tmp_path / "plugins").mkdir()
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if k != debug_log.ENV_FLAG}
    server = subprocess.Popen([sys.executable, str(REPO / "main.py"), "--debug", "--port", str(port)], cwd=tmp_path,
                              env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
    try:
        for _ in range(150):
            try:
                answer = httpx.get(f"http://127.0.0.1:{port}/api/search", params={"q": "janedoe"})
                break
            except httpx.TransportError:
                assert server.poll() is None, server.stdout.read()
                time.sleep(0.2)
        assert answer.status_code == 401
    finally:
        server.terminate()
        said, _ = server.communicate(timeout=20)
    text = (tmp_path / "debug.log").read_text(encoding="utf-8")
    assert "Writing a debug log to" in said and "utils.debug_log" not in said
    assert text.count("route groups") == 1 and "Settings set: " in text
    assert "GET (answered before its route) 401, " in text and "janedoe" not in text


def test_info_starts_nothing(monkeypatch, capsys):
    import uvicorn
    monkeypatch.setattr(uvicorn, "run", None)
    assert launch.run(["--info"]) == 0
    said = capsys.readouterr().out
    assert said.startswith("Toolkit: ") and "Python: " in said and "fastapi " in said
