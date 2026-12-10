"""The data breaches an email address is in, from two free sources that need no key:
XposedOrNot's breach analytics (each breach's site, date, what it exposed, how the passwords
were kept, and a risk score) and LeakCheck's public API (its breach names with dates, and the
kinds of data leaked across them). Part of Email accounts: one lookup per search, asked only
for what is public, nothing sent to the address.

A source that fails says so ("couldn't check"), never "no breaches".
"""
import json
import re
from typing import Any
from urllib.parse import quote

from utils.browser_client import BrowserClient, RequestError, RequestTimeout
from utils.config import get_setting
from utils.errors import describe

XPOSEDORNOT = "https://api.xposedornot.com/v1/breach-analytics?email={email}"
LEAKCHECK = "https://leakcheck.io/api/public?check={email}"
MAX_BREACHES = 300      # a seeded test address is in 700: keep the newest
PASSWORD_RISK = {"plaintext": "plain text", "easytocrack": "easy to crack", "hardtocrack": "hashed (strong)",
                 "unknown": None}


def enabled() -> bool:
    return str(get_setting("EMAIL_BREACHES") or "true").strip().lower() not in ("false", "0", "no", "off")


def _key(name: Any, domain: Any = None) -> str:
    """One breach as both sources name it: 'Doordash-2026' + doordash.com, 'Doordash.com' -> doordash."""
    text = str(domain or name or "").strip().lower()
    if "." in text and " " not in text:
        text = re.sub(r"^www\.", "", text).rsplit(".", 1)[0].rsplit(".", 1)[-1]
    return re.sub(r"[^a-z0-9]", "", text)


def _json(response) -> Any:
    try:
        return json.loads(response.content)
    except ValueError:
        return None


async def _xposedornot(email: str, http: BrowserClient) -> dict[str, Any]:
    response = await http.request("GET", XPOSEDORNOT.format(email=quote(email, safe="@")))
    data = _json(response)
    if response.status_code == 429:
        raise RuntimeError("rate limited, try again in a minute")
    if response.status_code == 404 or (isinstance(data, dict) and data.get("Error") == "Not found"):
        return {"breaches": []}
    if response.status_code != 200 or not isinstance(data, dict):
        raise RuntimeError(f"unexpected answer (HTTP {response.status_code})")
    exposed = data.get("ExposedBreaches") if isinstance(data.get("ExposedBreaches"), dict) else {}
    breaches = []
    for item in exposed.get("breaches_details") or []:
        if not isinstance(item, dict) or not item.get("breach"):
            continue
        breaches.append({
            "name": str(item["breach"]), "domain": item.get("domain") or None,
            "date": str(item.get("xposed_date") or "") or None,
            "data": [d.strip() for d in str(item.get("xposed_data") or "").split(";") if d.strip()],
            "records": item.get("xposed_records") or None,
            "passwords": PASSWORD_RISK.get(str(item.get("password_risk") or "").lower().replace(" ", ""),
                                           item.get("password_risk") or None),
            "about": str(item.get("details") or "")[:600] or None,
            "verified": str(item.get("verified") or "").lower() == "yes" or None,
        })
    metrics = data.get("BreachMetrics") if isinstance(data.get("BreachMetrics"), dict) else {}
    risk = (metrics.get("risk") or [{}])[0]
    strength = (metrics.get("passwords_strength") or [{}])[0]
    pastes = data.get("PastesSummary") if isinstance(data.get("PastesSummary"), dict) else {}
    return {"breaches": breaches,
            "risk": {"label": risk.get("risk_label"), "score": risk.get("risk_score")} if risk.get("risk_label") else None,
            "passwords": {label: strength.get(k) for k, label in (("PlainText", "plain text"), ("EasyToCrack", "easy to crack"),
                                                                 ("StrongHash", "strongly hashed"), ("Unknown", "unknown"))
                          if strength.get(k)} or None,
            "pastes": pastes.get("cnt") or None}


async def _leakcheck(email: str, http: BrowserClient) -> dict[str, Any]:
    response = await http.request("GET", LEAKCHECK.format(email=quote(email, safe="@")))
    data = _json(response)
    if not isinstance(data, dict):
        raise RuntimeError(f"unexpected answer (HTTP {response.status_code})")
    if data.get("success") is False:
        if str(data.get("error") or "").lower() == "not found":
            return {"breaches": []}
        raise RuntimeError(str(data.get("error") or "refused")[:120])
    breaches = [{"name": str(s["name"]), "date": str(s.get("date") or "") or None}
                for s in data.get("sources") or [] if isinstance(s, dict) and s.get("name")]
    return {"breaches": breaches, "fields": [str(f) for f in data.get("fields") or []] or None,
            "found": data.get("found") or None}


SOURCES = (("XposedOrNot", _xposedornot), ("LeakCheck", _leakcheck))


async def lookup(email: str, http: BrowserClient) -> dict[str, Any]:
    """{breaches: [{name, domain, date, data, records, passwords, about, sources}], risk, passwords,
    fields, found, pastes, checked: [source], problems: [{source, reason}]}."""
    merged: dict[str, dict[str, Any]] = {}
    out: dict[str, Any] = {"checked": [], "problems": []}
    for source, ask in SOURCES:
        try:
            got = await ask(email, http)
        except (RequestError, RequestTimeout, RuntimeError) as e:
            out["problems"].append({"source": source, "reason": describe(e) if not isinstance(e, RuntimeError) else str(e)})
            continue
        out["checked"].append(source)
        for key in ("risk", "passwords", "fields", "found", "pastes"):
            if got.get(key):
                out[key] = got[key]
        for breach in got["breaches"]:
            entry = merged.setdefault(_key(breach["name"], breach.get("domain")), {"sources": []})
            for field, value in breach.items():
                # LeakCheck's month is more precise than XposedOrNot's year
                if value and (not entry.get(field) or (field == "date" and len(str(value)) > len(str(entry[field])))):
                    entry[field] = value
            entry["sources"].append(source)
    breaches = sorted(merged.values(), key=lambda b: str(b.get("date") or ""), reverse=True)
    out["breaches"] = breaches[:MAX_BREACHES]
    if len(breaches) > MAX_BREACHES:
        out["more"] = len(breaches) - MAX_BREACHES
    return out
