"""The Cloudflare solver bridge: parsing and gating, no network and no binary."""
import os

from services import cloudflare_solver as cf


def test_not_configured_without_binary(monkeypatch):
    monkeypatch.delenv("CLOUDFLARE_SOLVER_BIN", raising=False)
    assert cf.configured() is False


def test_not_configured_when_binary_missing(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_SOLVER_BIN", "/no/such/cf-solve")
    assert cf.configured() is False


def test_configured_when_binary_present(monkeypatch, tmp_path):
    binary = tmp_path / "cf-solve"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    os.chmod(binary, 0o755)
    monkeypatch.setenv("CLOUDFLARE_SOLVER_BIN", str(binary))
    assert cf.configured() is True


def test_parse_clearance_reads_cookie_and_user_agent():
    stdout = (
        "host: www.upwork.com\r\n"
        "user-agent: Mozilla/5.0 (Macintosh) Chrome/158.0.0.0 Safari/537.36\n"
        "accept: text/html\n"
        "cookie: cf_clearance=abc123.def; other=1\n"
    )
    cookie, ua = cf._parse_clearance(stdout)
    assert cookie == "cf_clearance=abc123.def; other=1"
    assert "Chrome/158" in ua


def test_parse_clearance_missing_cookie():
    cookie, ua = cf._parse_clearance("user-agent: x\naccept: */*\n")
    assert cookie is None
    assert ua == "x"


def test_refused_detects_challenge_and_block():
    assert cf._refused("<title>Just a moment...</title>", 403) is True
    assert cf._refused("Attention Required! | Cloudflare", 403) is True
    assert cf._refused('{"taken": true}', 200) is False
    # a 403 that is the origin's own answer (challenge cleared) is not a refusal
    assert cf._refused("<h1>Forbidden</h1> nginx", 403) is False


def test_solver_response_text_decodes():
    r = cf.SolverResponse(status_code=200, content=b'{"ok": true}', headers={})
    assert r.text == '{"ok": true}'
    assert r.status_code == 200
