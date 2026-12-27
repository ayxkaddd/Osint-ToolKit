"""For developing checks: recording answers for the tests, docs/email_modules.md, the command line."""
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

import services.email_accounts
from utils.browser_client import BrowserClient, BrowserResponse

from .base import Check, NOT_REGISTERED, REGISTERED, SELF_TESTING, _path, made_up_address, own_domains, valid_email
from .profiles import ENRICH_DOCS
from .runner import _ask, all_checks, find_checks, search, self_test


def _set_path(target: Any, path: str, value: Any) -> None:
    parts = re.findall(r"[^.\[\]]+|\[\d+\]", path)
    node = target
    for i, part in enumerate(parts):
        last, nxt = i == len(parts) - 1, None if i == len(parts) - 1 else ([] if parts[i + 1].startswith("[") else {})
        if part.startswith("["):
            index = int(part[1:-1])
            node.extend([None] * (index + 1 - len(node)))
            if last:
                node[index] = value
            else:
                node[index] = node[index] if node[index] is not None else nxt
                node = node[index]
        elif last:
            node[part] = value
        else:
            node = node.setdefault(part, nxt)


def pruned_answer(spec: dict[str, Any], status: int, body: str) -> list:
    """[status, body] with only what the check's rules read (no names, usernames or profiles),
    for tests/data/email_check_answers.json."""
    rules = []
    for key in ("registered", "not_registered", "unclear"):
        value = spec.get(key) or []
        rules += [r for r in (value if isinstance(value, list) else [value]) if isinstance(r, dict)]
    top = list(rules)
    rules += [inner for r in rules for inner in r.get("all") or [] if isinstance(inner, dict)]
    try:
        data = json.loads(body) if body.strip()[:1] in ("{", "[") else None
    except ValueError:
        data = None
    # a rule on the text itself that this answer meets, in the order they are tried: keep its texts
    for rule in top:
        parts = [r for r in rule.get("all") or [rule] if isinstance(r, dict)]
        if parts and all("json" not in r and "contains" in r and str(r["contains"]) in body for r in parts):
            return [status, " … ".join(str(r["contains"]) for r in parts)]
    if data is not None and any("json" in r for r in rules):
        out: Any = [] if isinstance(data, list) else {}
        paths = [str(r["json"]) for r in rules if "json" in r]
        for rule in (r for r in rules if "json" in r):
            if "[*]." in str(rule["json"]):
                # a list read item by item: keep each item's read field, as a list
                head, rest = str(rule["json"]).split("[*].", 1)
                items = _path(data, head)
                if isinstance(items, list):
                    kept = _path(out, head) if isinstance(_path(out, head), list) else [{} for _ in items]
                    for item, keep in zip(items, kept, strict=False):
                        if isinstance(item, dict) and _path(item, rest) is not None:
                            _set_path(keep, rest, _path(item, rest))
                    _set_path(out, head, kept)
                continue
            value = _path(data, rule["json"])
            if value not in ([], {}) and any(other.startswith((str(rule["json"]) + ".", str(rule["json"]) + "["))
                                             for other in paths):
                continue    # a deeper rule keeps what is under it
            if value is None:
                continue
            if isinstance(value, (dict, list)) and not ("contains" in rule and isinstance(value, list)
                                                         and all(isinstance(v, str) for v in value)):
                value = ([] if not value else ["x"]) if "empty" in rule else "x"
            elif "exists" in rule:
                value = "x"
            _set_path(out, rule["json"], value[:200] if isinstance(value, str) else value)
        return [status, out]
    for rule in rules:
        if "body" in rule and body.strip() == str(rule["body"]):
            return [status, body.strip()]
    return [status, " … ".join(str(r["contains"]) for r in rules
                               if "contains" in r and "json" not in r and str(r["contains"]) in body)]


async def record(ids: list[str]) -> dict[str, Any]:
    """Each data check's answer for its known address and a made-up one, pruned."""
    SELF_TESTING.set(True)
    out: dict[str, Any] = {}
    for check in [c for c in find_checks(ids) if c.spec]:
        row: dict[str, Any] = {}
        at = own_domains(check.spec)[:1] or ["gmail.com"]
        for label, address in ((REGISTERED, (check.known or [f"test@{at[0]}"])[0]),
                               (NOT_REGISTERED, made_up_address().split("@")[0] + "@" + at[0])):
            seen: list[BrowserResponse] = []
            async with BrowserClient(timeout=15, sticky=True) as http:
                asked = http.request

                async def keep(*a, asked=asked, seen=seen, **k):
                    response = await asked(*a, **k)
                    seen.append(response)
                    return response
                http.request = keep     # type: ignore[method-assign]
                answer = await _ask(Check(**{**check.__dict__, "steps": False}), address, http)
            if answer.status != label or not seen:
                row = {"problem": f"{label}: {answer.status} {answer.reason or ''}".strip()}
                break
            # a registered answer with a control question after it: the answer is the one before
            said = seen[-2] if label == REGISTERED and check.spec.get("control") and len(seen) > 1 else seen[-1]
            row[label] = pruned_answer(check.spec, said.status_code, said.text)
        out[check.id] = row
    return out


DOCS_FILE = Path(__file__).parents[2] / "docs" / "email_modules.md"
ASKS = {"signup": "Sign-up form", "signin": "Sign-in step", "recovery_options": "Recovery options (send-free)",
        "firebase": "Firebase sign-in",
        "clerk": "Clerk sign-in", "cognito": "AWS Cognito sign-in", "vtex": "VTEX checkout",
        "okta": "Okta sign-in (identify)", "keycloak": "Keycloak registration form",
        "ips": "Invision registration form", "xenforo": "XenForo registration form"}


def _cell(text: Any) -> str:
    return str(text or "").replace("|", "\\|").replace("\n", " ").strip()


def docs() -> str:
    """docs/email_modules.md: every check, how it asks and what it returns (``docs`` on the command line
    writes it; a test keeps it in step with the checks)."""
    checks = sorted(all_checks(), key=lambda c: (c.category, c.name.lower()))
    rows: dict[str, list[str]] = {}
    sessions = []
    for c in checks:
        spec = c.spec or {}
        if c.spec:
            fields = list(spec.get("details") or {})
            returns = ", ".join(fields) if fields else "Registered or not"
            if spec.get("profile"):
                returns += ", link to the account"
            needs = ""
            if spec.get("enrich") in ENRICH_DOCS:
                extra, needs = ENRICH_DOCS[spec["enrich"]]
                returns += "; then " + extra
            asks = ASKS.get(spec.get("provider") or c.method, c.method)
        else:
            returns, needs = c.returns or "Registered or not", c.needs
            asks = f"Code ({ASKS.get(c.method, c.method).lower()})"
        if needs:
            sessions.append(f"- **{c.name}** (`{c.id}`): {needs}")
        note = "; ".join(x for x in (c.note, f"needs {needs}" if needs else "",
                                     "only addresses at " + ", ".join(own_domains(spec)) if own_domains(spec) else "")
                         if x)
        rows.setdefault(c.category, []).append(
            f"| [{_cell(c.name)}](https://{c.site}) | `{c.id}` | {asks} | {_cell(returns)} | {_cell(note)} |")
    out = [
        "# Email modules",
        "",
        "<!-- Made by `python -m services.email_accounts docs` from services/email_checks.yaml and the",
        "     code checks in services/email_accounts/. Don't edit by hand: a test fails when it's out of step. -->",
        "",
        f"The Email accounts module (`/email-accounts`) asks {len(checks)} sites whether an address is registered "
        "there, through sign-up, sign-in, read-only recovery options or contact matching. No verification "
        "code, password reset, password attempt or target account sign-up is requested. Contact matching "
        "may suggest the session's account to the owner; use throwaways. Each answer is registered, "
        "not registered, couldn't tell (with why) or not asked. A full search also lists the data breaches the "
        "address is in (XposedOrNot and LeakCheck, free, no key; `EMAIL_BREACHES` turns it off).",
        "",
        "**Returns** is what a registered answer adds besides \"registered\". \"Signs in with\" is how the "
        "account signs in (password, Google, Apple, a code...). Firebase, Clerk and AWS Cognito sites are "
        "asked through those services' own sign-in first step, with the site's public key; Okta sites through "
        "its identify step, which names an account before the password. VTEX stores "
        "are asked through their checkout's first step, which fills in a buyer's profile from the address "
        "(masked).",
        "",
        "## Checks that use your sessions or keys",
        "",
        "Credentials are never sent through the proxy pool. These checks are never used by the background self-test.",
        "",
        *sessions,
        "",
        "## By category",
    ]
    for category in sorted(rows):
        title = {"osint": "OSINT and security", "underground": "Hacking and fraud forums"}.get(category, category.capitalize())
        out += ["", f"### {title} ({len(rows[category])})", "",
                "| Site | ID | Asks | Returns | Note |", "|---|---|---|---|---|", *rows[category]]
    return "\n".join(out) + "\n"


def _pop_proxies(args: list[str]) -> tuple[list[str], str | None]:
    """Pull out ``--proxies [file]``. Returns (remaining args, path): None = not given, "" = use the
    toolkit's own list (assets/proxies.txt), otherwise the file path to load proxies from."""
    if "--proxies" not in args:
        return args, None
    i = args.index("--proxies")
    nxt = args[i + 1] if i + 1 < len(args) else None
    # a following token is the file only if it names one (not another flag or a site filter)
    if nxt and not nxt.startswith("-") and (os.path.exists(nxt) or nxt.endswith(".txt") or "/" in nxt):
        return args[:i] + args[i + 2:], nxt
    return args[:i] + args[i + 1:], ""


async def _prime_proxies(path: str) -> None:
    """Turn the proxy pool on for this CLI run and fill it from the operator's list (or ``path``),
    the same pool the running app uses. No public proxies are fetched - only the given list."""
    from services import proxy_pool
    os.environ["PROXY_ENABLED"] = "true"
    os.environ["PROXY_FETCH_PUBLIC"] = "false"
    if path:
        proxy_pool.PROXY_FILE = Path(path)
    await proxy_pool.pool.refresh(force=True)
    healthy = proxy_pool.pool.status()["healthy"]
    where = path or str(proxy_pool.PROXY_FILE)
    print(f"proxy pool: {healthy} healthy from {where}"
          + ("" if healthy else " - running direct"), file=sys.stderr)


async def _cli(args: list[str]) -> None:
    args, proxy_path = _pop_proxies(args)
    if proxy_path is not None:
        await _prime_proxies(proxy_path)
    if args[:1] == ["check"] and len(args) > 1 and valid_email(args[1]):
        async for event in search(args[1], args[2:] or None):
            if event["event_type"] == "site_result":
                d = event["data"]
                print(f"{d['name']:22} {d['status']:15} {d.get('reason') or ''} {d.get('details') or ''}")
    elif args[:1] == ["record"] and len(args) > 1:
        print(json.dumps(await record(args[1:]), ensure_ascii=False, indent=1))
    elif args[:1] == ["docs"]:
        DOCS_FILE.parent.mkdir(exist_ok=True)
        DOCS_FILE.write_text(docs(), encoding="utf-8")
        print(f"Wrote {DOCS_FILE}")
    elif args[:1] == ["selftest"]:
        for check_id, entry in sorted((await self_test(args[1:] or None)).items()):
            print(f"{check_id:14} {entry['status']:10} {entry.get('detail') or ''}")
    else:
        print((services.email_accounts.__doc__ or "").split("Run from the command line:")[1])
