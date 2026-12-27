"""Cards: what each lookup said, one card per thing it found (cards.json).

A card is an account on a site, a breach record, a domain's registration, a phone's
carrier, a mention on a page... with the few facts an investigator reads first and the
identifiers found inside that record. The graph draws cards between the identifier that
was looked up and what each record exposed, instead of one box per lookup.

Each module has a reader below (``READERS``) that says where its records are (their JSON
paths) and what to show; which identifiers a record holds comes from extract_entities, so
the noise rules stay in services/entities.py. Plugins return cards already (``items``).

cards.json is {result_id: [card]}, written next to entities.json whenever a result is.
Cards of different lookups that are the same thing (the account OI and the username
search both found, two rows of one breach for one email) have the same ``key``; the
graph merges them.
"""
import hashlib
import re
from functools import lru_cache
from typing import Any, Optional
from urllib.parse import urlparse

from services.entities import entities_from_parameters, extract_entities, make_entity
from utils.json_codec import dumps_index, loads
from utils.whois_privacy import is_private, without_redactions
from .storage import _CARD_CACHE, _file_version, _read_json, _write_json_atomic

CARD_KINDS = {
    "account": "Accounts",
    "breach": "Breaches",
    "person": "People",
    "registration": "Registrations",
    "network": "Networks",
    "place": "Places",
    "mention": "Mentions",
    "document": "Documents",
    "record": "Records",
}

CARD_KIND_ONE = {"account": "Account", "breach": "Breach", "person": "Person", "registration": "Registration",
                 "network": "Network", "place": "Place", "mention": "Mention", "document": "Document",
                 "record": "Record"}

# Facts kept per card, and how long each value may be
FACTS_MAX = 30
FACT_MAX_LEN = 300

# Fields no one reads on a card (paging, quotas, the API's own bookkeeping)
META_LABELS = {"success", "message", "page", "page size", "result limit", "filter id", "plan", "plan type",
               "is plan active", "is authenticated", "left today", "used today", "took ms", "total relation",
               "total", "count", "has more", "next cursor", "status code", "response time", "checked at",
               "extracted from", "request cost", "current balance", "request duration"}

# Where a breach record says which database it came from
BREACH_NAME_LABELS = ("dbname", "database", "db", "breach", "breach name", "leak", "source", "source table")

# Who a breach record is about, for the line under its name
WHO_LABELS = re.compile(r"^(full ?name|name|display ?name|first name|username|login|email)$", re.I)

# Facts that link records when two cards share one (graph: shared facts)
TRAIT_LABELS = (
    ("password", re.compile(r"^(password|pass|passwd|pwd|parol|пароль)$|^(plain|clear)[ _]?password", re.I)),
    ("hash", re.compile(r"hash|salt", re.I)),
    ("address", re.compile(r"^(address|street|address street|addresse?|home address|адрес|адреса)$", re.I)),
    ("dob", re.compile(r"birth|^dob$|^bdate$|^birthday$|дата рождения", re.I)),
    ("city", re.compile(r"^(city|town|locality|hometown|город|місто)$", re.I)),
)
TRAIT_NAMES = {"password": "Password", "hash": "Password hash", "address": "Address", "dob": "Birth date",
               "city": "City", "phone": "Phone", "email": "Email", "card": "Bank card"}

# What a data class or field name says about a breach (shown as a badge)
FLAG_PATTERNS = (
    ("password", re.compile(r"password|passwd|pwd|пароль", re.I)),
    ("hash", re.compile(r"hash", re.I)),
    ("address", re.compile(r"address|street|адрес", re.I)),
    ("dob", re.compile(r"birth|dob", re.I)),
    ("phone", re.compile(r"phone|mobile|телефон", re.I)),
    ("card", re.compile(r"credit|card|iban|bank|cc_", re.I)),
    ("id", re.compile(r"ssn|passport|national[ _]id|inn|snils|tax", re.I)),
)

# Sites whose short name differs from their domain's
SITE_ALIASES = {"t": "telegram", "x": "twitter", "fb": "facebook", "ok": "odnoklassniki", "vkontakte": "vk",
                "youtu": "youtube", "googlemail": "google", "gmail": "google"}

DATE_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})|(\d{2})[./](\d{2})[./](\d{4})|^(\d{4})$")

# Not facts: pictures and links shown on the card itself
PICTURE_KEYS = {"image", "avatar", "avatar_url", "avatar_static", "picture", "photo", "photo_url", "profile_pic",
                "profilepic", "profile_image_url", "profileimageurl", "icon_img", "logo", "logourl", "pic_url"}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _text(value: Any, limit: int = FACT_MAX_LEN) -> str:
    if value is None or isinstance(value, (dict, list)):
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _label(key: str) -> str:
    """profile_data keys and API field names as card labels: "last_login" -> "Last login"."""
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(key)).replace("_", " ").strip()
    return words[:1].upper() + words[1:].lower() if words else ""


def facts_from(pairs, skip: tuple = ()) -> list[list[str]]:
    """[[label, value]] from (label, value) pairs or a dict: empty values, meta fields and
    duplicates left out, at most FACTS_MAX."""
    items = pairs.items() if isinstance(pairs, dict) else pairs
    facts, seen = [], set()
    for label, value in items:
        if isinstance(value, list):
            value = ", ".join(_text(v, 80) for v in value[:10] if _text(v, 80))
        label, text = _label(label) if "_" in str(label) or str(label).islower() else str(label), _text(value)
        low = label.lower()
        if not label or not text or low in META_LABELS or low in skip or (low, text) in seen:
            continue
        seen.add((low, text))
        facts.append([label[:60], text])
        if len(facts) >= FACTS_MAX:
            break
    return facts


def day(value: Any) -> Optional[str]:
    """A date as YYYY-MM-DD (or YYYY), whatever way it was written; None if it isn't one."""
    text = _text(value, 60)
    m = DATE_RE.search(text)
    if not m:
        return None
    if m.group(1):
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    if m.group(6):
        return f"{m.group(6)}-{m.group(5)}-{m.group(4)}"
    return m.group(7)


def host(url: Any) -> str:
    return _host(_text(url, 2000))


# a big case asks for the same addresses and site names thousands of times each time its
# graph is built
@lru_cache(maxsize=16384)
def _host(text: str) -> str:
    if not text:
        return ""
    parsed = urlparse(text if "//" in text else f"http://{text}")
    return (parsed.hostname or "").lower().removeprefix("www.")


def site_id(value: Any) -> str:
    """A site's short name, the same from its domain and its name: github.com, "GitHub"
    and "github" are all "github"."""
    return _site_id(_text(value, 200).lower())


@lru_cache(maxsize=16384)
def _site_id(text: str) -> str:
    if "." in text and " " not in text:
        labels = [p for p in host(text).split(".") if p]
        if len(labels) >= 3 and labels[-2] in ("co", "com", "org", "net", "gov", "ac", "edu"):
            text = labels[-3]
        elif len(labels) >= 2:
            text = labels[-2]
        elif labels:
            text = labels[0]
    text = re.sub(r"[^a-z0-9а-яё]+", "", text)
    return SITE_ALIASES.get(text, text)


def mask(value: str) -> str:
    """A password as shown on the graph: its first and last character."""
    value = str(value)
    return value[:1] + "•" * min(6, max(1, len(value) - 2)) + value[-1:] if len(value) > 2 else "••"


def _digest(kind: str, value: str) -> str:
    return hashlib.sha256(f"{kind}\0{value}".encode()).hexdigest()[:20]


def traits_of(facts: list[list[str]]) -> list[list[str]]:
    """[[kind, id, shown]] for the facts two records can share (a password, an address, a
    birth date, a city). The id is a hash, so no value is in a node id."""
    out, seen = [], set()
    for label, value in facts:
        for kind, pattern in TRAIT_LABELS:
            if pattern.search(label):
                norm = re.sub(r"\s+", " ", value).strip()
                if kind in ("address", "city"):
                    norm = norm.casefold()
                elif kind == "dob":
                    norm = day(value) or ""
                if len(norm) < 3 or norm in ("none", "null", "n/a", "-"):
                    break
                ident = _digest(kind, norm)
                if (kind, ident) not in seen:
                    seen.add((kind, ident))
                    shown = mask(value) if kind == "password" else (value[:10] + "…" if kind == "hash" and
                                                                     len(value) > 12 else value)
                    out.append([kind, ident, shown[:80]])
                break
    return out


def flags_of(labels) -> list[str]:
    found = []
    for label in labels:
        for flag, pattern in FLAG_PATTERNS:
            if flag not in found and pattern.search(str(label)):
                found.append(flag)
    return found


def _who(username: Any, subject: list[str]) -> str:
    """Whose account a card is, for telling apart two cards of one site: the username on
    it, else the identifier that was looked up."""
    name = _text(username, 100).lstrip("@").casefold()
    if name:
        return name
    if subject:
        entity_type, _, value = subject[0].partition(":")
        return value.casefold() if entity_type in ("username", "telegram_username") else subject[0]
    return ""


def _first(mapping: dict, *keys) -> Any:
    for key in keys:
        value = mapping.get(key)
        if value not in (None, "", [], {}):
            return value
    return None


def card(kind: str, paths: list[str], title: Any, **fields) -> dict[str, Any]:
    """One card as a reader returns it (build_cards adds what every card has)."""
    return {"kind": kind, "paths": paths, "title": _text(title, 120) or CARD_KIND_ONE[kind], **fields}


# ---------------------------------------------------------------------------
# Readers: one per module. (result, method, subject keys) -> [card]
# ---------------------------------------------------------------------------

def mailbox_cards(result: dict) -> list[dict[str, Any]]:
    """The mailboxes a username has (username search's email check, Email finder): one
    account card per address, the same card from either."""
    cards = []
    for i, box in enumerate(result.get("mailboxes") or []):
        if not isinstance(box, dict) or not box.get("email"):
            continue
        details = box.get("details") if isinstance(box.get("details"), dict) else {}
        cards.append(card(
            "account", [f"mailboxes[{i}]"], box.get("provider") or host(box["email"].rsplit("@", 1)[-1]),
            key=f"account:{site_id(box['email'].rsplit('@', 1)[-1])}:{box['email'].casefold()}",
            subtitle=_text(box["email"], 80), site=box["email"].rsplit("@", 1)[-1].lower(), category="email",
            picture=_text(details.get("picture"), 2000) or None,
            facts=facts_from([("Mailbox", "exists"), ("Name", details.get("name")),
                              ("Location", details.get("location")), ("Aliases", box.get("aliases"))])))
    return cards


def read_email_finder(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    cards = mailbox_cards(result)
    ya = result.get("yandex") if isinstance(result.get("yandex"), dict) else {}
    login = str(ya.get("login") or "")
    read = [s for s in ya.get("sources") or [] if isinstance(s, dict) and s.get("status") == "read"]
    if login and read:
        music = ya.get("music") if isinstance(ya.get("music"), dict) else {}
        pages = ya.get("pages") if isinstance(ya.get("pages"), dict) else {}
        url = ya.get("url") or f"https://music.yandex.ru/users/{login}/playlists"
        cards.append(card(
            "account", ["yandex"], "Yandex", key=f"account:{site_id('yandex.ru')}:{login.casefold()}",
            subtitle=_text(ya.get("name"), 80) or login, site="yandex.ru", url=url, category="email",
            picture=_text(ya.get("picture"), 2000) or None, own=[("url", url)],
            facts=facts_from([
                ("Name", ya.get("name")), ("UID", ya.get("uid")), ("Public ID", ya.get("public_id")),
                ("Verified", "yes" if ya.get("verified") else None), ("Gender", ya.get("gender")),
                ("Playlists", len(ya.get("playlists") or []) or None),
                ("Liked artists", music.get("liked_artists")),
                ("Reviews", (pages.get("reviews") or {}).get("reviews")),
                ("Read from", ", ".join(s.get("name", "") for s in read)),
            ])))
    return cards


def read_username(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    from services.investigations.graph import profile_picture   # graph imports this module

    root = str(result.get("username") or "")
    cards = []
    for i, site in enumerate(result.get("results") or []):
        if not isinstance(site, dict) or not site.get("url"):
            continue
        profile = site.get("profile_data") if isinstance(site.get("profile_data"), dict) else {}
        searched = str(site.get("searched") or root)
        name = _first(profile, "fullname", "full_name", "name", "display_name", "displayName", "title")
        facts = facts_from([(k, v) for k, v in profile.items()
                            if k.lower() not in PICTURE_KEYS and k.lower() not in ("url", "extracted_from")])
        found = {
            "key": f"account:{site_id(host(site['url']) or site.get('site_name'))}:{searched.casefold()}",
            "subtitle": _text(name, 80) or f"@{searched}", "site": host(site["url"]), "url": site["url"],
            "picture": profile_picture(site), "category": _text(site.get("category"), 60) or "other",
            "facts": facts, "own": [("url", site["url"])],
        }
        if searched and searched.casefold() != root.casefold():
            found["under"] = ("username", searched)
        cards.append(card("account", [f"results[{i}]"], site.get("site_name") or host(site["url"]), **found))
    cards += mailbox_cards(result)
    for i, mention in enumerate(result.get("web_mentions") or []):
        if isinstance(mention, dict) and mention.get("url"):
            cards.append(card("mention", [f"web_mentions[{i}]"], mention.get("title") or host(mention["url"]),
                              key=f"mention:{mention['url']}", subtitle=host(mention["url"]), site=host(mention["url"]),
                              url=mention["url"], own=[("url", mention["url"])]))
    return cards


def read_oi(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    cards = []
    for i, module in enumerate(result.get("modules") or []):
        if not isinstance(module, dict) or module.get("registered") is False:
            continue
        name = str(module.get("module") or module.get("slug") or "")
        fields = [(f.get("label"), f.get("value")) for f in module.get("fields") or [] if isinstance(f, dict)]
        if module.get("breach"):
            breach = module.get("name") or name
            cards.append(card(
                "breach", [f"modules[{i}]"], breach,
                key=f"breach:{site_id(module.get('domain') or breach)}:{_who(None, subject)}",
                subtitle=_text(module.get("domain"), 80) or name, site=host(module.get("domain")) or None,
                date=day(module.get("created")),
                facts=facts_from([("Breached", module.get("created")), ("Website", module.get("website")),
                                  *fields]),
                flags=flags_of([label for label, _ in fields] + [str(v) for _, v in fields])))
            continue
        site = host(module.get("domain") or module.get("website") or "") or None
        username = module.get("username")
        cards.append(card(
            "account", [f"modules[{i}]"], name[:1].upper() + name[1:],
            key=f"account:{site_id(site or name)}:{_who(username, subject)}",
            subtitle=_text(module.get("name") or (f"@{username}" if username else ""), 80) or None,
            site=site, url=_text(module.get("profile_url"), 2000) or None,
            picture=_text(module.get("picture"), 2000) or None,
            category=_text(module.get("category"), 60) or "other",
            date=day(module.get("created")) or day(module.get("last_seen")),
            facts=facts_from([("Name", module.get("name")), ("Username", username), ("Created", module.get("created")),
                              ("Last seen", module.get("last_seen")), ("Location", module.get("location")),
                              ("Bio", module.get("bio")), ("Gender", module.get("gender")), ("Age", module.get("age")),
                              ("Email", module.get("email")), ("Phone", module.get("phone")),
                              ("Account ID", module.get("account_id")), ("Website", module.get("website")), *fields]),
            own=[("url", module.get("profile_url"))]))
    return cards


def _profile_part(profile: dict, name: str) -> dict:
    """GHunt's {"PROFILE": {...}} (or its first container)."""
    part = profile.get(name)
    if not isinstance(part, dict):
        return {}
    inner = part.get("PROFILE") or next(iter(part.values()), None)
    return inner if isinstance(inner, dict) else {}


def read_ghunt(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    container = result.get("PROFILE_CONTAINER")
    if isinstance(container, dict):
        profile = container.get("profile") if isinstance(container.get("profile"), dict) else {}
        gaia = _text(profile.get("personId"), 40)
        photo = _profile_part(profile, "profilePhotos")
        maps = container.get("maps") if isinstance(container.get("maps"), dict) else {}
        guide = maps.get("profile") if isinstance(maps.get("profile"), dict) else {}
        stats = maps.get("stats") if isinstance(maps.get("stats"), dict) else {}
        edited = _profile_part(profile, "sourceIds").get("lastUpdated")
        events = (((container.get("calendar") or {}).get("events") or {}).get("items")
                  if isinstance(container.get("calendar"), dict) else None)
        fullname = _profile_part(profile, "names").get("fullname") or guide.get("name")
        return [card(
            "account", ["PROFILE_CONTAINER"], "Google", key=f"account:google:{gaia or _who(None, subject)}",
            subtitle=_text(fullname, 80) or _text(_profile_part(profile, "emails").get("value"), 80) or None,
            site="google.com", category="google",
            picture=None if photo.get("isDefault") else (_text(photo.get("url"), 2000) or None), date=day(edited),
            facts=facts_from([("Name", fullname), ("Gaia ID", gaia), ("Profile edited", edited),
                              ("Account type", _profile_part(profile, "profileInfos").get("userTypes")),
                              ("Apps", _profile_part(profile, "inAppReachability").get("apps")),
                              ("Local Guide", guide.get("local_guide")), ("Guide points", guide.get("local_guide_points")),
                              *[(f"Maps {k.lower()}", v) for k, v in stats.items() if v],
                              ("Calendar events", len(events) if isinstance(events, list) and events else None)]),
            own=[("gaia_id", gaia)])]
    if method.endswith("geolocate") and (result.get("latitude") or result.get("address")):
        place = result.get("pretty_address") or result.get("address") or f"{result.get('latitude')}, {result.get('longitude')}"
        return [card("place", [""], place, key=f"place:{_text(place, 200).casefold()}", subtitle="Wi-Fi location",
                     facts=facts_from([("Address", result.get("address")), ("Latitude", result.get("latitude")),
                                       ("Longitude", result.get("longitude")), ("Accuracy", result.get("accuracy"))]))]
    cards = []
    for i, user in enumerate(result.get("users") or []):
        if isinstance(user, dict):
            cards.append(card("person", [f"users[{i}]"], user.get("name") or user.get("email_address") or "Drive user",
                              key=f"person:google:{user.get('gaia_id') or user.get('email_address')}",
                              subtitle=_text(user.get("role"), 40) or None, relation="on the file",
                              facts=facts_from([("Email", user.get("email_address")), ("Gaia ID", user.get("gaia_id")),
                                                ("Role", user.get("role"))])))
    for kind in ("sites", "packages"):
        for key, info in (result.get(kind) or {}).items() if isinstance(result.get(kind), dict) else ():
            asset = (info or {}).get("asset") if isinstance(info, dict) else None
            name = (asset or {}).get("site") or (asset or {}).get("package_name") or key
            cards.append(card("mention", [f"{kind}.{key}"], name, key=f"mention:{name}", subtitle="linked by Google",
                              site=host(name) or None, relation="linked"))
    return cards


def read_gitfive(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    username = result.get("username") or _who(None, subject)
    return [card(
        "account", [""], "GitHub", key=f"account:github:{str(username).casefold()}",
        subtitle=_text(result.get("name"), 80) or f"@{username}", site="github.com", category="coding",
        url=f"https://github.com/{username}", picture=None if result.get("is_default_avatar") else
        (_text(result.get("avatar_url"), 2000) or None), date=day(result.get("created_at")),
        facts=facts_from([("Name", result.get("name")), ("Company", result.get("company")),
                          ("Location", result.get("location")), ("Bio", result.get("bio")), ("Blog", result.get("blog")),
                          ("Twitter", result.get("twitter")), ("Created", result.get("created_at")),
                          ("Updated", result.get("updated_at")), ("Followers", result.get("nb_followers")),
                          ("Following", result.get("nb_following")), ("Public repos", result.get("nb_public_repos")),
                          ("Other names", result.get("fullnames")), ("SSH keys", len(result.get("ssh_keys") or []) or None),
                          ("Organisations", [o.get("name") or o.get("handle") for o in result.get("orgs") or []
                                             if isinstance(o, dict)])]),
        own=[("url", f"https://github.com/{username}")])]


def _telegram_user(user: dict, path: str, relation: Optional[str] = None) -> dict[str, Any]:
    name = " ".join(_text(user.get(k), 60) for k in ("first_name", "last_name") if _text(user.get(k), 60)) \
        or _text(user.get("name"), 80)
    found = {
        "key": f"account:telegram:{user.get('id') or user.get('user_id') or str(user.get('username') or '').casefold()}",
        "subtitle": name or (f"@{user['username']}" if user.get("username") else None), "site": "telegram.org",
        "category": "messaging",
        "facts": facts_from([("Name", name), ("Username", f"@{user['username']}" if user.get("username") else None),
                             ("ID", user.get("id") or user.get("user_id")), ("Premium", user.get("has_premium")),
                             ("Bot", user.get("is_bot") or None), ("Active", user.get("is_active")),
                             ("Common groups", user.get("common_groups")), ("Admin", user.get("is_admin") or None)]),
        "own": [("telegram_id", user.get("id") or user.get("user_id"))],
    }
    if relation:
        found["relation"] = relation
    return card("person" if relation else "account", [path], "Telegram", **found)


def _group_messages(messages: list, base: str) -> list[dict[str, Any]]:
    """Messages as one card per chat they were written in."""
    chats: dict[str, dict[str, Any]] = {}
    for i, message in enumerate(messages):
        if not isinstance(message, dict):
            continue
        group = message.get("group") if isinstance(message.get("group"), dict) else {}
        chat_id = str(group.get("id") or group.get("title") or "?")
        entry = chats.setdefault(chat_id, {"group": group, "paths": [], "texts": [], "dates": []})
        entry["paths"].append(f"{base}[{i}]")
        if message.get("text") and len(entry["texts"]) < 3:
            entry["texts"].append(message["text"])
        if day(message.get("date")):
            entry["dates"].append(day(message.get("date")))
    cards = []
    for chat_id, entry in chats.items():
        group, dates = entry["group"], sorted(entry["dates"])
        link = group.get("link") or (f"https://t.me/{group['username']}" if group.get("username") else None)
        cards.append(card(
            "mention", entry["paths"], group.get("title") or "Telegram chat", key=f"mention:telegram:{chat_id}",
            subtitle=f"{len(entry['paths'])} message{'s' if len(entry['paths']) != 1 else ''}", site="telegram.org",
            url=link, date=dates[-1] if dates else None, relation="wrote in",
            facts=facts_from([("Chat", group.get("title")), ("Chat @", group.get("username")),
                              ("Messages", len(entry["paths"])),
                              ("Dates", f"{dates[0]} – {dates[-1]}" if len(dates) > 1 else (dates[0] if dates else None)),
                              *[("Message", text) for text in entry["texts"]]])))
    return cards


def read_funstat(result: Any, method: str, subject: list[str]) -> list[dict[str, Any]]:
    if method == "lookup_user" and isinstance(result, list):
        return [_telegram_user(u, f"[{i}]") for i, u in enumerate(result) if isinstance(u, dict)]
    if not isinstance(result, (dict, list)):
        return []
    if method in ("stats", "stats_min") and isinstance(result, dict):
        chat = result.get("favorite_chat") if isinstance(result.get("favorite_chat"), dict) else {}
        return [card("account", [""], "Telegram", key="@parent", facts=facts_from([
            ("First message", result.get("first_msg_date")), ("Last message", result.get("last_msg_date")),
            ("Messages", result.get("total_msg_count")), ("Groups", result.get("total_groups")),
            ("Admin in", result.get("adm_in_groups")), ("Names used", result.get("names_count")),
            ("Usernames used", result.get("usernames_count")), ("Language", result.get("lang_code")),
            ("Favourite chat", chat.get("title")), ("About", result.get("about")),
            ("Birthday", ".".join(str(result.get(k) or "?") for k in ("birth_day", "birth_month", "birth_year"))
             if any(result.get(k) for k in ("birth_day", "birth_month", "birth_year")) else None),
            ("Personal channel ID", result.get("personal_channel_id"))]))]
    if method == "tme_profile" and isinstance(result, dict) and result.get("exists") is not False:
        return [card("account", [""], "Telegram", key="@parent", picture=_text(result.get("avatar_url"), 2000) or None,
                     facts=facts_from([("Bio", result.get("bio")), ("t.me name", result.get("name"))]))]
    if method in ("names_history", "usernames_history", "names_and_usernames_history") and isinstance(result, list):
        history = [f"{_text(h.get('value') or h.get('name'), 80)} ({day(h.get('date_time')) or '?'})"
                   for h in result if isinstance(h, dict)]
        return [card("account", [""], "Telegram", key="@parent", facts=facts_from([("History", history)]))]
    if method in ("messages", "all_messages") and isinstance(result, dict):
        return _group_messages(result.get("messages") or [], "messages")
    if method == "search_text" and isinstance(result, dict):
        return _group_messages(result.get("results") or [], "results")
    if method == "groups" and isinstance(result, list):
        cards = []
        for i, entry in enumerate(result):
            chat = entry.get("chat") if isinstance(entry, dict) and isinstance(entry.get("chat"), dict) else None
            if chat:
                cards.append(card("mention", [f"[{i}]"], chat.get("title") or "Telegram chat",
                                  key=f"mention:telegram:{chat.get('id') or chat.get('title')}",
                                  subtitle=f"{entry.get('messages_count') or 0} messages", site="telegram.org",
                                  url=f"https://t.me/{chat['username']}" if chat.get("username") else None,
                                  relation="member of", flags=["admin"] if entry.get("is_admin") else [],
                                  facts=facts_from([("Messages", entry.get("messages_count")),
                                                    ("Admin", entry.get("is_admin") or None),
                                                    ("Left", entry.get("is_left") or None)])))
        return cards
    if method == "common_groups_stat" and isinstance(result, list):
        return [_telegram_user(u, f"[{i}]", "shares groups") for i, u in enumerate(result) if isinstance(u, dict)]
    if method == "group_members" and isinstance(result, list):
        return [_telegram_user(u, f"[{i}]", "member") for i, u in enumerate(result) if isinstance(u, dict)]
    if method == "common_groups" and isinstance(result, list):
        return [_telegram_chat(g, f"[{i}]", "shared group") for i, g in enumerate(result) if isinstance(g, dict)]
    if method == "stickers" and isinstance(result, list):
        return [card("record", [f"[{i}]"], p.get("title") or p.get("short_name") or "Sticker pack",
                     key=f"record:telegram-stickers:{p.get('sticker_set_id') or p.get('short_name')}",
                     subtitle="sticker pack they made", site="telegram.org", relation="made",
                     url=f"https://t.me/addstickers/{p['short_name']}" if p.get("short_name") else None,
                     date=day(p.get("min_seen")),
                     facts=facts_from([("Stickers", p.get("stickers_count")), ("Short name", p.get("short_name")),
                                       ("First seen", day(p.get("min_seen"))), ("Last seen", day(p.get("last_seen")))]))
                for i, p in enumerate(result) if isinstance(p, dict)]
    if method == "reputation" and isinstance(result, dict):
        body = result.get("data") if isinstance(result.get("data"), dict) else result
        facts = facts_from([(k, v) for k, v in body.items() if k != "tech" and not isinstance(v, (dict, list))])
        return [card("account", [""], "Telegram", key="@parent", facts=facts)] if facts else []
    if method == "username_usage" and isinstance(result, dict):
        cards = [_telegram_user(u, f"actual_users[{i}]", "has this username")
                 for i, u in enumerate(result.get("actual_users") or []) if isinstance(u, dict)]
        cards += [_telegram_user(u, f"usage_by_users_in_the_past[{i}]", "had this username")
                  for i, u in enumerate(result.get("usage_by_users_in_the_past") or []) if isinstance(u, dict)]
        cards += [_telegram_chat(g, f"actual_groups_or_channels[{i}]", "has this username")
                  for i, g in enumerate(result.get("actual_groups_or_channels") or []) if isinstance(g, dict)]
        cards += [_telegram_chat(g, f"mention_by_channel_or_group_desc[{i}]", "mentions it")
                  for i, g in enumerate(result.get("mention_by_channel_or_group_desc") or []) if isinstance(g, dict)]
        return cards
    return []


def _telegram_chat(chat: dict, path: str, relation: str) -> dict[str, Any]:
    return card("mention", [path], chat.get("title") or "Telegram chat",
                key=f"mention:telegram:{chat.get('id') or chat.get('title')}", subtitle=relation, site="telegram.org",
                url=f"https://t.me/{chat['username']}" if chat.get("username") else None, relation=relation,
                facts=facts_from([("Channel", chat.get("is_channel") or None),
                                  ("Username", f"@{chat['username']}" if chat.get("username") else None),
                                  ("ID", chat.get("id"))]))


def read_vk_profile(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    entries = [e for e in result.get("entries") or [] if isinstance(e, dict)]
    if not entries:
        return []
    latest = max(entries, key=lambda e: str(e.get("year_month") or ""))
    vk_id = next((e.get("vk_id") for e in reversed(entries) if e.get("vk_id")), None)
    names = list(dict.fromkeys(_text(e.get("full_name"), 80) for e in entries if _text(e.get("full_name"), 80)))
    cities = list(dict.fromkeys(_text(e.get("city"), 80) for e in entries if _text(e.get("city"), 80)))
    return [card(
        "account", [""], "VK", key=f"account:vk:{vk_id or _who(None, subject)}",
        subtitle=_text(latest.get("full_name"), 80) or None, site="vk.com", category="social",
        url=_text(latest.get("url"), 2000) or None, picture=_text(latest.get("avatar"), 2000) or None,
        date=day(latest.get("last_visit")) or day(latest.get("last_login")),
        facts=facts_from([("Name", latest.get("full_name")), ("Birth date", latest.get("birth_date")),
                          ("City", latest.get("city")), ("Country", latest.get("country")),
                          ("Hometown", latest.get("hometown")), ("Last visit", latest.get("last_visit")),
                          ("Last login", latest.get("last_login")), ("Device", latest.get("device")),
                          ("Followers", latest.get("followers")), ("University", latest.get("university")),
                          ("Snapshots", len(entries)), ("Names used", names if len(names) > 1 else None),
                          ("Cities", cities if len(cities) > 1 else None)]),
        own=[("vk", vk_id), ("url", latest.get("url"))])]


def read_face_search(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    return [card("person", [f"results[{i}]"], "VK", key=f"account:vk:{r.get('vk_id') or i}",
                 subtitle=_text(r.get("name"), 80) or None, site="vk.com", picture=_text(r.get("image_url"), 2000) or None,
                 relation="face match", facts=facts_from([("Name", r.get("name")), ("City", r.get("city")),
                                                          ("Similarity", f"{r['similarity_rate']}%"
                                                           if r.get("similarity_rate") is not None else None)]),
                 own=[("vk", r.get("vk_id"))])
            for i, r in enumerate(result.get("results") or []) if isinstance(r, dict)]


def _contact_card(contact: dict, path: str, domain: str, roles: Any = None) -> Optional[dict[str, Any]]:
    # a privacy service's details say nothing about who registered it. Asked again here:
    # the flag saved with an older lookup may be wrong
    if is_private(contact):
        return None
    contact = without_redactions(contact)
    who = _first(contact, "name", "organization", "registrant", "email")
    place = ", ".join(_text(contact.get(k), 80) for k in ("street", "city", "state", "postalCode", "country")
                      if _text(contact.get(k), 80))
    return card("registration", [path], who, key=f"registration:{domain}:{_text(who, 120).casefold()}",
                subtitle=_text(roles, 80) or "registrant", relation="registered by",
                date=day(contact.get("first_seen")),
                facts=facts_from([("Name", contact.get("name") or contact.get("registrant")),
                                  ("Organisation", contact.get("organization") or contact.get("org")),
                                  ("Email", contact.get("email")), ("Phone", contact.get("telephone")),
                                  ("Address", place), ("Country", contact.get("country")),
                                  ("Registrar", contact.get("registrar")), ("Created", contact.get("creation_date")),
                                  ("Expires", contact.get("expiration_date")), ("First seen", contact.get("first_seen")),
                                  ("Last seen", contact.get("last_seen"))]))


def read_whois(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    domain = str(result.get("domain") or _who(None, subject))
    from services.whois_service import reanalyzed

    result = reanalyzed(result)
    analysis = result.get("analysis") if isinstance(result.get("analysis"), dict) else {}
    cards = [c for i, contact in enumerate(analysis.get("contacts") or []) if isinstance(contact, dict)
             for c in [_contact_card(contact, f"analysis.contacts[{i}]", domain, contact.get("roles"))] if c]
    if not analysis and isinstance(result, dict) and (result.get("registrant") or result.get("registrar")):
        found = _contact_card(result, "", domain)
        cards += [found] if found else []
    return cards


def read_ns(result: Any, method: str, subject: list[str]) -> list[dict[str, Any]]:
    domains = result.get("domains") if isinstance(result, dict) and isinstance(result.get("domains"), dict) else {}
    cards = []
    for domain, info in domains.items():
        if not isinstance(info, dict) or info.get("error"):
            continue
        path = f"domains.{domain}"
        if method == "whois_analysis":
            found = _contact_card(info, path, domain)
        else:
            found = card("network", [path], info.get("title") or domain, key=f"network:site:{domain}",
                         subtitle=domain, site=domain, url=_text(info.get("final_url") or info.get("url"), 2000) or None,
                         relation="website", facts=facts_from([
                             ("Title", info.get("title")), ("Status", info.get("status")), ("Server", info.get("server")),
                             ("Technologies", info.get("tech")), ("IPs", info.get("ips")), ("CDN", info.get("cdn")),
                             ("Certificate issuer", (info.get("cert") or {}).get("issuer")
                              if isinstance(info.get("cert"), dict) else None)]))
        if found:
            found["under"] = ("domain", domain)
            cards.append(found)
    return cards


def read_dns_recon(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    cards = []
    whois = result.get("whois_info") if isinstance(result.get("whois_info"), dict) else {}
    if whois and not whois.get("error"):
        found = _contact_card({**whois, "name": whois.get("registrant") or whois.get("org")}, "whois_info",
                              str(result.get("domain") or ""))
        cards += [found] if found else []
    for i, sub in enumerate(result.get("subdomains") or []):
        if isinstance(sub, dict) and sub.get("name"):
            http = sub.get("httpx_data") if isinstance(sub.get("httpx_data"), dict) else {}
            title = sub.get("title") or http.get("title")
            cards.append(card(
                "network", [f"subdomains[{i}]"], sub["name"], key=f"network:subdomain:{sub['name']}",
                subtitle=_text(title, 80) or ("alive" if sub.get("is_alive") else "resolves" if sub.get("resolves")
                                              else "doesn't resolve"),
                site=_text(sub["name"], 200).lower(), relation="subdomain",
                url=_text(http.get("url"), 2000) or None,
                facts=facts_from([("IPs", sub.get("ips")), ("Status", sub.get("status_code") or http.get("status_code")),
                                  ("Title", title), ("Server", sub.get("server") or http.get("webserver")),
                                  ("Technologies", sub.get("technologies") or http.get("tech")),
                                  ("Found by", sub.get("sources")), ("First certificate", sub.get("first_cert"))])))
    for i, hosting in enumerate(result.get("hosting") or []):
        if isinstance(hosting, dict):
            cards.append(card("network", [f"hosting[{i}]"], hosting.get("as_name") or hosting.get("asn") or "Hosting",
                              key=f"network:asn:{hosting.get('asn') or hosting.get('as_name')}:{hosting.get('ip')}",
                              subtitle=_text(hosting.get("ip"), 60) or None, relation="hosted at",
                              facts=facts_from([("ASN", hosting.get("asn")), ("Prefix", hosting.get("prefix")),
                                                ("Country", hosting.get("country")), ("Hosts", hosting.get("hosts"))])))
    return cards


def read_ip(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    basic = result.get("basic_info") if isinstance(result.get("basic_info"), dict) else {}
    abuse = result.get("abuse_info") if isinstance(result.get("abuse_info"), dict) else {}
    shodan = result.get("shodan_info") if isinstance(result.get("shodan_info"), dict) else {}
    if not basic and not abuse and not shodan:
        return []
    place = ", ".join(_text(basic.get(k), 60) for k in ("city", "region", "country") if _text(basic.get(k), 60))
    return [card(
        "network", [""], basic.get("org") or abuse.get("isp") or "IP address", key=f"network:ip:{result.get('ip')}",
        subtitle=place or None, relation="network", flags=["tor"] if abuse.get("isTor") else [],
        facts=facts_from([("Location", place), ("Organisation", basic.get("org")), ("ISP", abuse.get("isp")),
                          ("Hostname", basic.get("hostname")), ("Reverse DNS", result.get("reverse_dns")),
                          ("Usage", abuse.get("usageType")), ("Abuse score", abuse.get("abuseConfidenceScore")),
                          ("Reports", abuse.get("totalReports")), ("Tor", abuse.get("isTor") or None),
                          ("Open ports", shodan.get("ports")), ("Vulnerabilities", shodan.get("vulns"))]))]


def read_phone(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    if not isinstance(result, dict) or not (result.get("carrier") or result.get("location") or result.get("region")):
        return []
    return [card("network", [""], result.get("carrier") or "Phone number", key=f"network:phone:{_who(None, subject)}",
                 subtitle=" · ".join(_text(result.get(k), 40) for k in ("line_type", "location") if result.get(k)) or None,
                 relation="carrier",
                 facts=facts_from([("Carrier", result.get("carrier")), ("Line type", result.get("line_type")),
                                   ("Location", result.get("location")), ("Region", result.get("region")),
                                   ("Time zones", result.get("timezones")), ("Valid", result.get("valid")),
                                   ("Note", result.get("note"))]))]


def _hlr_words(value: Any) -> Optional[str]:
    """seven.io's values ("assumed_not_ported", {"roaming_country_code": ...}) in words."""
    if isinstance(value, dict):
        value = ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in value.items() if v not in (None, ""))
    if value is None or value == "":
        return None
    return _text(str(value).replace("_", " "), 80) or None


def read_hlr(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    cards = []
    for i, row in enumerate(result.get("results") or []):
        if isinstance(row, dict) and "ok" in row:   # seven.io
            current = row.get("current_carrier") or {}
            original = row.get("original_carrier") or {}
            if not row.get("ok") or not current.get("name"):
                continue
            found = card("network", [f"results[{i}]"], current["name"], relation="network now",
                         key=f"network:hlr:{row.get('phone')}", subtitle=_text(row.get("country"), 60) or None,
                         facts=facts_from([("Reachable", _hlr_words(row.get("reachable"))),
                                           ("Ported", _hlr_words(row.get("ported"))),
                                           ("Roaming", _hlr_words(row.get("roaming"))),
                                           ("Network code", current.get("network_code")),
                                           ("Network type", current.get("network_type")),
                                           ("Original network", original.get("name")
                                            if original.get("name") != current.get("name") else None)]))
            if row.get("phone"):
                found["under"] = ("phone", row["phone"])
            cards.append(found)
        elif isinstance(row, dict) and row.get("status") == "OK":   # smsc.ru, before seven.io
            found = card("network", [f"results[{i}]"], row.get("operator") or "Network", relation="network now",
                         key=f"network:hlr:{row.get('phone')}", subtitle=_text(row.get("region"), 60) or None,
                         facts=facts_from([("Operator", row.get("operator")), ("Region", row.get("region")),
                                           ("MCC", row.get("mcc")), ("MNC", row.get("mnc")), ("IMSI", row.get("imsi"))]))
            if row.get("phone"):
                found["under"] = ("phone", row["phone"] if str(row["phone"]).startswith("+") else f"+{row['phone']}")
            cards.append(found)
    return cards


def read_cavalier(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    cards = []
    key = "stealers" if isinstance(result.get("stealers"), list) else "data"
    for i, stealer in enumerate(result.get(key) or []):
        if not isinstance(stealer, dict):
            continue
        credentials = stealer.get("credentials") if isinstance(stealer.get("credentials"), list) else []
        cards.append(card(
            "breach", [f"{key}[{i}]"], stealer.get("stealer_family") or "Infostealer",
            key=f"breach:infostealer:{stealer.get('computer_name')}:{day(stealer.get('date_compromised'))}",
            subtitle=_text(stealer.get("computer_name"), 80) or None, date=day(stealer.get("date_compromised")),
            category="infostealer", flags=["password"] if stealer.get("top_passwords") or credentials else [],
            facts=facts_from([("Compromised", stealer.get("date_compromised")), ("Computer", stealer.get("computer_name")),
                              ("System", stealer.get("operating_system")), ("IP", stealer.get("ip")),
                              ("Malware path", stealer.get("malware_path")), ("Antivirus", stealer.get("antiviruses")),
                              ("Logins", stealer.get("top_logins")), ("Passwords", stealer.get("top_passwords")),
                              ("Credentials", len(credentials) or None)])))
    return cards


OATHNET_BREACH_SKIP = {"id", "dbname", "email_domain", "indexed_at", "extra"}
OATHNET_CREDENTIALS_SHOWN = 10


def _oathnet_url(cred: dict) -> Any:
    """Where a login was used: "url" in OathNet's answers, "url_str" in its docs."""
    return cred.get("url") or cred.get("url_str")


def _oathnet_login(cred: dict) -> str:
    site = host(_oathnet_url(cred)) or next(iter(cred.get("domain") or []), "")
    return " · ".join(t for t in (_text(site, 80), _text(cred.get("username"), 80)) if t)


def _oathnet_logins(creds: list[tuple[int, dict]]) -> list[tuple[str, Any]]:
    """A stealer log's saved logins as facts: each site and login, and the passwords (shared
    passwords link records)."""
    facts: list[tuple[str, Any]] = [("Saved logins", len(creds))]
    for _, cred in creds[:OATHNET_CREDENTIALS_SHOWN]:
        facts.append(("Login", _oathnet_login(cred)))
        facts.append(("Password", cred.get("password")))
    return facts


def read_oathnet(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    """Breach records (one card per breach and person, as other modules' breaches), infected
    computers with the logins stolen from each, and the accounts OathNet's smaller lookups found."""
    cards = []
    who = _who(None, subject)
    breaches = result.get("breaches") if isinstance(result.get("breaches"), dict) else {}
    databases = breaches.get("databases") if isinstance(breaches.get("databases"), dict) else {}
    for i, item in enumerate(breaches.get("items") or []):
        if not isinstance(item, dict):
            continue
        db = _text(item.get("dbname"), 120)
        info = databases.get(db) if isinstance(databases.get(db), dict) else {}
        person = _first(item, "full_name", "display_name") or " ".join(
            _text(item.get(k), 60) for k in ("first_name", "last_name") if item.get(k)) or _first(
            item, "username", "email")
        fields = [(k, v) for k, v in item.items() if k not in OATHNET_BREACH_SKIP]
        cards.append(card(
            "breach", [f"breaches.items[{i}]"], info.get("title") or db or "Breach",
            key=f"breach:{site_id(info.get('domain') or db or 'oathnet')}:{who}",
            subtitle=_text(person, 80) or None, site=host(info.get("domain")) or None,
            date=day(info.get("date")),
            facts=facts_from([("Breach", db), ("Breached", info.get("date")), ("Records in breach", info.get("records")),
                              *fields]),
            flags=flags_of([k for k, _ in fields])))

    credentials = result.get("credentials") if isinstance(result.get("credentials"), dict) else {}
    by_log: dict[str, list[tuple[int, dict]]] = {}
    for j, cred in enumerate(credentials.get("items") or []):
        if isinstance(cred, dict):
            by_log.setdefault(_text(cred.get("log_id"), 200), []).append((j, cred))
    victims = result.get("victims") if isinstance(result.get("victims"), dict) else {}
    for i, victim in enumerate(victims.get("items") or []):
        if not isinstance(victim, dict):
            continue
        log_id = _text(victim.get("log_id"), 200)
        creds = by_log.pop(log_id, []) if log_id else []
        users = victim.get("device_users") or []
        place = ", ".join(_text(victim.get(k), 60) for k in ("device_city", "device_country") if victim.get(k)) or \
            ", ".join(_text(victim.get(k), 60) for k in ("geo_city", "geo_country") if victim.get(k))
        cards.append(card(
            "breach", [f"victims.items[{i}]", *[f"credentials.items[{j}]" for j, _ in creds]], "Infected computer",
            key=f"breach:infostealer:oathnet:{log_id or i}", category="infostealer",
            subtitle=" · ".join(t for t in (_text(users[0] if isinstance(users, list) and users else users, 60),
                                            _text(victim.get("device_os"), 60), place) if t) or None,
            date=day(victim.get("pwned_at")), flags=["password"] if creds else [],
            facts=facts_from([("Infected", victim.get("pwned_at")), ("Computer users", users),
                              ("System", victim.get("device_os")), ("Place", place),
                              ("IP", victim.get("victim_ip") or victim.get("device_ips")),
                              ("Emails", victim.get("device_emails")), ("Phones", victim.get("phone_numbers")),
                              ("Discord IDs", victim.get("discord_ids")), ("Steam", victim.get("steam_names")),
                              ("Malware path", victim.get("infection_path")), ("Antivirus", victim.get("antivirus")),
                              ("Files", victim.get("total_docs")),
                              ("Sites with logins", victim.get("service_count") or len(victim.get("domains") or []) or None),
                              ("Log", log_id), *_oathnet_logins(creds)])))
    for log_id, creds in by_log.items():
        if not log_id:
            for j, cred in creds:   # a login with no log: a card of its own
                cards.append(card(
                    "breach", [f"credentials.items[{j}]"], host(_oathnet_url(cred)) or "Stealer log",
                    key=f"breach:infostealer:{site_id(host(_oathnet_url(cred)) or 'oathnet')}:{who}",
                    subtitle=_text(cred.get("username"), 80) or None, category="infostealer",
                    date=day(cred.get("pwned_at")), flags=["password"] if cred.get("password") else [],
                    facts=facts_from([("Stolen", cred.get("pwned_at")), ("Address", _oathnet_url(cred)),
                                      ("Login", cred.get("username")), ("Password", cred.get("password"))])))
            continue
        dates = sorted(d for d in (day(c.get("pwned_at")) for _, c in creds) if d)
        cards.append(card(
            "breach", [f"credentials.items[{j}]" for j, _ in creds], "Stealer log",
            key=f"breach:infostealer:oathnet:{log_id}", category="infostealer",
            subtitle=_text(_oathnet_login(creds[0][1]), 80) or None, date=dates[0] if dates else None,
            flags=["password"] if any(c.get("password") for _, c in creds) else [],
            facts=facts_from([("Stolen", dates[0] if dates else None), ("Log", log_id), *_oathnet_logins(creds)])))

    extras = result.get("extras") if isinstance(result.get("extras"), dict) else {}
    for i, domain in enumerate((extras.get("holehe") or {}).get("domains") or []):
        site = host(domain)
        if site:
            cards.append(card("account", [f"extras.holehe.domains[{i}]"], site, key=f"account:{site_id(site)}:{who}",
                              site=site, category="registered", facts=[["Registered", "yes (Holehe)"]]))
    discord = extras.get("discord") if isinstance(extras.get("discord"), dict) else {}
    history = (extras.get("discord_history") or {}).get("history") or []
    if discord or history:
        url = f"https://discord.com/users/{discord['id']}" if discord.get("id") else None
        cards.append(card(
            "account", ["extras.discord", "extras.discord_history"], "Discord",
            key=f"account:discord:{_who(discord.get('username'), subject)}", site="discord.com", category="social",
            subtitle=_text(discord.get("global_name") or (f"@{discord['username']}" if discord.get("username") else ""),
                           80) or None,
            url=url, picture=_text(discord.get("avatar_url"), 2000) or None, date=day(discord.get("creation_date")),
            facts=facts_from([("Username", discord.get("username")), ("Display name", discord.get("global_name")),
                              ("ID", discord.get("id")), ("Created", discord.get("creation_date")),
                              ("Badges", discord.get("badges")),
                              ("Earlier names", [h.get("name") for h in history if isinstance(h, dict)])]),
            own=[("url", url)]))
    games = (("steam", "Steam", "steamcommunity.com", lambda a: a.get("profile_url")),
             ("xbox", "Xbox", "xbox.com", lambda a: None),
             ("roblox", "Roblox", "roblox.com",
              lambda a: f"https://www.roblox.com/users/{a['id']}/profile" if a.get("id") else None),
             ("minecraft", "Minecraft", "minecraft.net", lambda a: None))
    for name, title, site, url_of in games:
        account = extras.get(name) if isinstance(extras.get(name), dict) else None
        if not account:
            continue
        url = url_of(account)
        names = account.get("history") if name == "minecraft" else None
        cards.append(card(
            "account", [f"extras.{name}"], title, site=site, category="gaming", url=url,
            key=f"account:{name}:{_who(account.get('id') if name == 'steam' else account.get('username'), subject)}",
            subtitle=_text(account.get("display_name") or account.get("username"), 80) or None,
            picture=_text(account.get("avatar"), 2000) or None, date=day(account.get("joined") or account.get("created")),
            facts=facts_from([("Username", account.get("username")), ("ID", account.get("id") or account.get("uuid")),
                              ("Display name", account.get("display_name")), ("Real name", account.get("real_name")),
                              ("Joined", account.get("joined")), ("Location", account.get("location")),
                              ("Country", account.get("country")), ("Bio", account.get("bio")),
                              ("Gamerscore", account.get("gamerscore")), ("Games played", account.get("games_played")),
                              ("Discord", account.get("discord")), ("Earlier usernames", account.get("old_usernames")),
                              ("Earlier names", [h.get("username") for h in names or [] if isinstance(h, dict)])]),
            own=[("url", url)]))
    ghunt = extras.get("ghunt") if isinstance(extras.get("ghunt"), dict) else None
    if ghunt:
        gaia = _text(ghunt.get("gaia_id"), 40)
        cards.append(card(
            "account", ["extras.ghunt"], "Google", key=f"account:google:{gaia or who}", site="google.com",
            category="google", subtitle=_text(ghunt.get("name"), 80) or None,
            picture=_text(ghunt.get("picture"), 2000) or None, date=day(ghunt.get("updated")),
            facts=facts_from([("Name", ghunt.get("name")), ("Gaia ID", gaia), ("Profile edited", ghunt.get("updated"))]),
            own=[("gaia_id", gaia)]))
    ip = extras.get("ip_info") if isinstance(extras.get("ip_info"), dict) else None
    if ip:
        place = ", ".join(_text(ip.get(k), 60) for k in ("city", "regionName", "country") if ip.get(k))
        cards.append(card(
            "network", ["extras.ip_info"], ip.get("org") or ip.get("isp") or "IP address",
            key=f"network:ip:{ip.get('query') or result.get('query')}", subtitle=place or None, relation="network",
            flags=[f for f, on in (("proxy", ip.get("proxy")), ("hosting", ip.get("hosting"))) if on],
            facts=facts_from([("Location", place), ("ISP", ip.get("isp")), ("Organisation", ip.get("org")),
                              ("AS", ip.get("as")), ("Reverse DNS", ip.get("reverse")), ("Mobile", ip.get("mobile")),
                              ("Proxy", ip.get("proxy")), ("Hosting", ip.get("hosting")),
                              ("Time zone", ip.get("timezone"))])))
    return cards


def read_email_accounts(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    """An account card per site the address (or, for Phone accounts, the number) is registered on:
    the same card as username search's or OSINT Industries' when the site says its username
    (Gravatar), else by the address or number."""
    cards = []
    for i, account in enumerate(result.get("accounts") or []):
        if not isinstance(account, dict) or not account.get("site"):
            continue
        details = account.get("details") if isinstance(account.get("details"), dict) else {}
        verified = [f"{a.get('service')}: {a.get('url')}" for a in details.get("Verified accounts") or []
                    if isinstance(a, dict)]
        site = host(account["site"])
        cards.append(card(
            "account", [f"accounts[{i}]"], account.get("name") or site,
            key=f"account:{site_id(site)}:{_who(details.get('Username'), subject)}",
            subtitle=_text(details.get("Name") or details.get("Username") or result.get("email")
                           or result.get("phone"), 80) or None,
            site=site, url=_text(account.get("url"), 2000) or None,
            picture=_text(details.get("Picture"), 2000) or None, category=_text(account.get("category"), 60) or "other",
            facts=facts_from([("Registered", f"yes ({'sign-up' if account.get('method') == 'signup' else 'sign-in'} check)"),
                              *[(k, v) for k, v in details.items() if k not in ("Picture", "Verified accounts")],
                              ("Verified accounts", verified)]),
            own=[("url", account.get("url"))]))
    # the breaches the address is in (XposedOrNot, LeakCheck): the same card as another module's
    # record of that breach for this address
    found = result.get("breaches") if isinstance(result.get("breaches"), dict) else {}
    for i, breach in enumerate(found.get("breaches") or []):
        if not isinstance(breach, dict) or not breach.get("name"):
            continue
        exposed = [str(d) for d in breach.get("data") or []]
        cards.append(card(
            "breach", [f"breaches.breaches[{i}]"], breach["name"],
            key=f"breach:{site_id(breach.get('domain') or breach['name'])}:{_who(None, subject)}",
            subtitle=_text(breach.get("domain"), 80) or None, site=host(breach.get("domain")) or None,
            date=day(str(breach.get("date") or "")[:4]),      # 2026-07 (LeakCheck) or 2026
            facts=facts_from([("Breached", breach.get("date")), ("Exposed", exposed),
                              ("Passwords", breach.get("passwords")), ("Records in breach", breach.get("records")),
                              ("Found by", breach.get("sources"))]),
            flags=flags_of(exposed)))
    return cards


def _merchant_card(m: dict, path: str) -> dict[str, Any]:
    """Who a payment link pays: a person (Revolut, Lydia, a monobank jar) or a business. A Stripe merchant is
    one card per Stripe account, whichever link or site it was found by."""
    kind = "person" if m.get("kind") == "person" else "registration"
    provider = _text(m.get("provider"), 40) or "Payment"
    amount = " ".join(_text(m.get(k), 20) for k in ("amount", "currency") if m.get(k)) if m.get("amount") else None
    return card(kind, [path], m.get("name") or f"{provider} merchant",
                key=f"registration:stripe:{m['account_id']}" if m.get("account_id")
                else f"{kind}:{site_id(provider)}:{m.get('link')}",
                subtitle=f"{provider} · {m.get('link_type') or 'payment link'}", site=host(m.get("link")), url=_text(m.get("link"), 2000) or None,
                relation="paid through", category="payments", own=[("payment_link", m.get("link"))],
                facts=facts_from([("Name", m.get("name")), ("Email", m.get("email")), ("Phone", m.get("phone")),
                                  ("Website", m.get("website")), ("Country", m.get("country")),
                                  ("Statement descriptor", m.get("statement_descriptor")), ("Product", m.get("product")),
                                  ("Amount", amount), ("Goal", m.get("goal")), ("Link", m.get("link_type")),
                                  ("Account holder", m.get("account_holder")), ("IBAN", m.get("iban")),
                                  ("BIC", m.get("bic")), ("Revtag", m.get("username")),
                                  ("Account", m.get("account_type")), ("Plan", m.get("plan")),
                                  ("Stripe account", m.get("account_id")), ("Merchant code", m.get("merchant_code")),
                                  ("Status", "closed" if m.get("closed") else m.get("status")), ("Note", m.get("note"))]))


def read_payment_link(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    return [_merchant_card(result, "")] if result.get("provider") else []


def read_website(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    """The site (its contacts, company and owner IDs), the accounts it links to (the same
    cards as username search's), the Stripe accounts its keys belong to, the merchants of
    its payment links."""
    site = result.get("site") if isinstance(result.get("site"), dict) else None
    if not site:
        return []
    domain = _text(result.get("host") or result.get("domain"), 200)
    cards = [card(
        "record", ["site"], site.get("name") or domain, key=f"record:website:{domain}", subtitle=domain or None,
        site=domain or None, url=_text(result.get("url"), 2000) or None, picture=_text(site.get("image"), 2000) or None,
        relation="website", category="website", own=[("url", result.get("url"))],
        facts=facts_from([("Title", site.get("title")), ("Company", site.get("company")),
                          *[(label, values) for label, values in (site.get("company_ids") or {}).items()],
                          ("Address", site.get("addresses")),
                          ("Emails", [e.get("email") for e in site.get("emails") or [] if isinstance(e, dict)]),
                          ("Phones", [p.get("phone") for p in site.get("phones") or [] if isinstance(p, dict)]),
                          ("Owner IDs", site.get("site_ids")), ("Built with", site.get("platforms")),
                          *[(c.get("label"), c.get("value")) for c in (result.get("github_pages") or {}).get("clues") or []
                            if isinstance(c, dict)],
                          ("About", site.get("description")), ("Pages read", result.get("pages"))]))]
    for i, account in enumerate(result.get("accounts") or []):
        if not isinstance(account, dict) or not account.get("url"):
            continue
        profile = account.get("profile") if isinstance(account.get("profile"), dict) else {}
        name = _first(profile, "fullname", "full_name", "name", "display_name", "displayName", "first_name")
        cards.append(card(
            "account", [f"accounts[{i}]"], account.get("site") or host(account["url"]),
            key=f"account:{site_id(host(account['url']) or account.get('site'))}:{_text(account.get('name'), 100).casefold()}",
            subtitle=_text(name, 80) or f"@{account.get('name')}", site=host(account["url"]), url=account["url"],
            picture=_text(account.get("picture"), 2000) or None,
            # the GitHub account a GitHub Pages site is published from
            **({"relation": "runs the site", "category": "runs the site"} if account.get("runs_site")
               else {"category": "linked from a site"}),
            facts=facts_from([("Runs the site", account.get("runs_site")), ("Repo", account.get("repo")),
                              *[(k, v) for k, v in profile.items() if k.lower() not in PICTURE_KEYS]]),
            own=[("url", account["url"])]))
    for i, account in enumerate(result.get("stripe_accounts") or []):
        if isinstance(account, dict) and account.get("account_id"):
            cards.append(card(
                "registration", [f"stripe_accounts[{i}]"], account.get("name") or "Stripe account",
                key=f"registration:stripe:{account['account_id']}", subtitle=f"Stripe account · {account['account_id']}",
                site="stripe.com", picture=_text(account.get("logo"), 2000) or None, relation="paid through",
                category="payments",
                facts=facts_from([("Business name", account.get("name")), ("Country", account.get("country")),
                                  ("Currency", account.get("currency")), ("Kind of business", account.get("category")),
                                  ("Stripe account", account["account_id"])])))
    cards += [_merchant_card(m, f"merchants[{i}]") for i, m in enumerate(result.get("merchants") or [])
              if isinstance(m, dict) and m.get("provider")]
    return cards


def read_web_search(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    return [card("mention", [f"results[{i}]"], r.get("title") or host(r.get("url")), key=f"mention:{r['url']}",
                 subtitle=host(r["url"]), site=host(r["url"]), url=r["url"], own=[("url", r["url"])],
                 facts=facts_from([("Snippet", r.get("snippet")), ("Engine", r.get("engine")), ("Search", r.get("dork"))]))
            for i, r in enumerate(result.get("results") or []) if isinstance(r, dict) and r.get("url")]


# Sites whose sharer is a person rather than an account there
SHARE_PEOPLE = {"Google", "Notion", "OneDrive", "GitHub", "GitLab", "ChatGPT", "Claude", "LinkedIn", "iCloud",
                "Google Calendar", "Microsoft Teams", "Microsoft Forms", "Microsoft Bookings", "Loom"}


def _share_row(row: dict) -> dict:
    """A reading as share_links.lookup saves it; ShareTrace's ({platform, url, data}) read the same way."""
    if "site" in row or not isinstance(row.get("data"), dict):
        return row
    d = row["data"]
    return {"link": row.get("url") or row.get("link"), "site": str(row.get("platform") or "Link").title(),
            "relation": "shared the link", "username": d.get("username") or d.get("handle"),
            "user_id": d.get("user_id"), "name": d.get("name") or d.get("nickname") or d.get("display_name"),
            "email": d.get("email"), "avatar_url": d.get("avatar_url") or d.get("photo_url"),
            "profile_url": d.get("profile") or d.get("profile_url"), "bio": d.get("signature") or d.get("bio"),
            "date": d.get("shared_at"), "details": {"Country": d.get("country"), "Device": d.get("device"),
                                                    "Followers": d.get("follower_count"),
                                                    "Private": d.get("private_account")}}


def read_share_link(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    """Who shared each link or owns what it points to: an account on the site (TikTok,
    Discord...), else a person (a Google Doc's owner, a commit's author), each under its link."""
    listed = isinstance(result.get("results"), list)
    rows = result["results"] if listed else [result]
    cards = []
    for i, raw in enumerate(rows):
        row = _share_row(raw) if isinstance(raw, dict) else {}
        if not row or row.get("error"):
            continue
        site = str(row.get("site") or "Link")
        username, user_id, name, email = row.get("username"), row.get("user_id"), row.get("name"), row.get("email")
        details = row.get("details") if isinstance(row.get("details"), dict) else {}
        facts = facts_from([("Username", username), ("Name", name), ("Email", email), ("User ID", user_id),
                            ("Country", row.get("country")), ("Bio", row.get("bio")), *details.items(),
                            ("Other people", [o.get("email") or o.get("name") for o in row.get("others") or []
                                              if isinstance(o, dict)]),
                            ("Note", row.get("note"))])
        who = username or user_id
        if not (who or name or email):
            kind, key, title = "record", None, details.get("Workspace") or details.get("Server") or site
        elif site in SHARE_PEOPLE or not who:
            kind, title = "person", name or email or who
            key = f"person:{site_id(site)}:{_text(email or user_id or name, 200).casefold()}"
        else:
            kind, title = "account", site
            key = f"account:{site_id(site)}:{_who(username or user_id, subject)}"
        own = [("email", email)] if email and kind == "person" else []
        if site == "Telegram" and user_id:
            own.append(("telegram_id", user_id))
        cards.append(card(
            kind, [f"results[{i}]" if listed else ""], title, key=key,
            subtitle=_text(name if kind == "account" and name else (f"@{username}" if username else site), 80) or None,
            picture=_text(row.get("avatar_url"), 2000) or None, relation=row.get("relation") or "shared the link",
            site=host(row.get("profile_url")) or None, url=_text(row.get("profile_url"), 2000) or None,
            date=day(row.get("date")), category="social" if kind == "account" else None, facts=facts,
            own=own + [("url", row.get("profile_url"))],
            under=("share_link", row.get("link")) if listed and row.get("link") else None))
    return cards


def read_doxbin(result: Any, method: str, subject: list[str]) -> list[dict[str, Any]]:
    rows = result if isinstance(result, list) else []
    return [card("account", [f"[{i}]"], "Doxbin", key=f"account:doxbin:{row.get('profile_url') or i}",
                 subtitle=_text(", ".join(map(str, row.get("username") or []))
                                if isinstance(row.get("username"), list) else row.get("username"), 80) or None,
                 site="doxbin.com", url=_text(row.get("profile_url"), 2000) or None, category="forum",
                 own=[("url", row.get("profile_url"))])
            for i, row in enumerate(rows) if isinstance(row, dict)]


# Files a browser shows as a picture
PICTURE_EXTS = ("png", "jpg", "jpeg", "gif", "webp", "bmp")


def read_manual(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    items = [f for f in result.get("files") or [] if isinstance(f, dict) and f.get("stored")]
    files = [f.get("name") for f in items]
    # an identifier and nothing else is no record: on the graph it stands for itself
    typed = [v for values in (result.get("entities") or {}).values() for v in values]
    if len(typed) == 1 and not items and not any(result.get(k) for k in ("text", "url", "data", "identifier_lines",
                                                                         "source", "date")):
        return []
    # a file of the case: "file:<its stored name>" (the graph gives its address)
    image = next((f["stored"] for f in items if f["stored"].rsplit(".", 1)[-1] in PICTURE_EXTS), None)
    return [card("document", [""], result.get("title") or "Added by hand", key=None,
                 subtitle=_text(result.get("source"), 80) or None,
                 url=_text(result.get("url"), 2000) or (f"file:{items[0]['stored']}" if len(items) == 1 else None),
                 picture=f"file:{image}" if image else None,
                 date=day(result.get("date")), relation="added",
                 facts=facts_from([("Source", result.get("source")), ("Date", result.get("date")),
                                   ("Files", files), ("Text", result.get("text"))]))]


def _plugin_kind(plugin_id: str, labels: list[str]) -> str:
    try:
        from services.pluginkit import registry
        plugin = registry.get(plugin_id)
        kind = getattr(plugin.manifest, "graph", None) if plugin and plugin.manifest else None
    except Exception:   # a broken plugin folder never stops a result from being saved
        kind = None
    if kind:
        return kind
    low = [label.lower() for label in labels]
    if any(label in BREACH_NAME_LABELS for label in low) or any("password" in label for label in low):
        return "breach"
    return "record"


def read_plugin(result: dict, method: str, subject: list[str]) -> list[dict[str, Any]]:
    """Plugins return cards already: items[] with a title, fields and the identifiers on it."""
    cards = []
    plugin = str(result.get("plugin") or "")
    for i, item in enumerate(result.get("items") or []):
        if not isinstance(item, dict):
            continue
        fields = [(f[0], f[1]) for f in item.get("fields") or [] if isinstance(f, (list, tuple)) and len(f) == 2]
        labels = [str(label) for label, _ in fields]
        # a card may say what it is (a site's contacts beside the accounts it links to)
        kind = item.get("kind") if item.get("kind") in CARD_KINDS else _plugin_kind(plugin, labels)
        title, subtitle = _text(item.get("title"), 120), _text(item.get("subtitle"), 80)
        site = _text(item.get("site"), 200).lower() or None
        if kind == "breach":
            source = next((_text(v, 120) for label, v in fields if label.lower() in BREACH_NAME_LABELS and _text(v, 120)),
                          "")
            breach_name = host(source) if source.startswith("http") else source
            key = f"breach:{site_id(breach_name or site or plugin)}:{_who(None, subject)}"
            # under the breach's name: whose record it is (a name, else a login), not the plugin's
            who = next((_text(v, 80) for label, v in fields if WHO_LABELS.match(str(label)) and _text(v, 80)), "")
            plugin_name = str(result.get("name") or plugin)
            title, subtitle = (breach_name or plugin_name), who or next(
                (t for t in (title, subtitle) if t and t != breach_name and t != plugin_name), "")
        elif kind == "account":
            # the same account as the username search's when its address ends in the username
            url = _text(item.get("url"), 2000)
            name = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1].lstrip("@") if url else ""
            key = f"account:{site_id(host(url) or site or plugin)}:{name.casefold() or _who(None, subject)}"
        else:
            key = f"{kind}:{site_id(site or plugin)}:{item.get('url') or title or i}"
        cards.append(card(kind if kind in CARD_KINDS else "record", [f"items[{i}]"], title or result.get("name") or plugin,
                          key=key, subtitle=subtitle or None, site=site, url=_text(item.get("url"), 2000) or None,
                          picture=_text(item.get("image"), 2000) or None,
                          category=_text(item.get("category"), 60) or None,
                          date=next((day(v) for label, v in fields
                                     if re.search(r"date|created|posted|breach|joined", label, re.I) and day(v)), None),
                          facts=facts_from(fields), flags=flags_of(labels) if kind == "breach" else [],
                          own=[("url", item.get("url"))], optional=True))
    return cards


READERS = {
    "username": read_username, "oi": read_oi, "ghunt": read_ghunt, "gitfive": read_gitfive, "funstat": read_funstat,
    "vk_profile": read_vk_profile, "face_search": read_face_search, "whois": read_whois, "ns": read_ns,
    "dns_recon": read_dns_recon, "ip": read_ip, "phone": read_phone, "hlr": read_hlr, "cavalier": read_cavalier,
    "web_search": read_web_search, "sharetrace": read_share_link, "share_link": read_share_link, "doxbin": read_doxbin, "manual": read_manual,
    "website": read_website, "payment_link": read_payment_link, "email_finder": read_email_finder,
    "oathnet": read_oathnet, "email_accounts": read_email_accounts,
    "phone_accounts": read_email_accounts,
}


# ---------------------------------------------------------------------------
# A saved result -> its cards
# ---------------------------------------------------------------------------

def _prefixes(path: str):
    """``path`` and every path above it: results[3].profile_data.email -> results[3].profile_data,
    results[3], results, "". """
    yield path
    for i in range(len(path) - 1, 0, -1):
        if path[i] in ".[" and path[i - 1] != ".":
            yield path[:i]
    yield ""


def _read(service: str, result: Any, method: str, subject: list[str]) -> list[dict[str, Any]]:
    if isinstance(result, dict) and result.get("kind") == "plugin_result":
        return read_plugin(result, method, subject)
    reader = READERS.get(service)
    if reader is None or result is None:
        return []
    if not isinstance(result, (dict, list)) or (isinstance(result, list) and service not in ("funstat", "doxbin")):
        return []
    try:
        return reader(result, method, subject)
    except (AttributeError, TypeError, ValueError, KeyError):   # an answer shaped unlike the others
        return []


def build_cards(record: dict[str, Any]) -> list[dict[str, Any]]:
    """The cards of one saved result and its follow-ups. Each card lists the identifiers in
    its record (``exposed``) and the ones that are the card itself (``own``: an account's
    address or id), as entity keys; ``subject`` is what the lookup searched."""
    out: list[dict[str, Any]] = []
    parent_card: Optional[dict[str, Any]] = None
    parts = [(None, record)] + [(c.get("child_id"), c) for c in record.get("children") or []]
    for child_id, part in parts:
        service, method = part.get("service_name") or "", part.get("method_name") or ""
        result = part.get("result")
        subject = [e.key for e in entities_from_parameters(part.get("parameters") or {}, service)]
        # what was searched, and the domain of a searched email (found again in every record)
        known = set(subject) | {f"domain:{key.rsplit('@', 1)[1]}" for key in subject if key.startswith("email:")}
        specs = _read(service, result, method, subject)
        sectioner = SECTIONS.get(service)
        sections = sectioner(record, part, result) if sectioner and result is not None else []
        if not specs and not sections:
            continue
        everywhere: list[tuple[str, str]] = []
        extract_entities(result, service, everywhere=everywhere)
        by_path: dict[str, list[int]] = {}
        for index, spec in enumerate(specs):
            for path in spec["paths"]:
                by_path.setdefault(path, []).append(index)
        exposed: list[dict[str, None]] = [{} for _ in specs]
        whole = by_path.get("", [])
        claimed = set()
        for key, path in everywhere:
            for prefix in _prefixes(path):
                if prefix and prefix in by_path:
                    for index in by_path[prefix]:
                        exposed[index][key] = None
                    claimed.add(key)
                    break
        # a card for the whole answer gets what no record in it claimed
        for key, _ in everywhere:
            if key not in claimed:
                for index in whole:
                    exposed[index][key] = None
        made: list[dict[str, Any]] = []
        for index, spec in enumerate(specs):
            own = [e.key for t, v in spec.pop("own", []) if v for e in [make_entity(t, v, typed=True)] if e]
            under = spec.pop("under", None)
            under_entity = make_entity(under[0], under[1], typed=True) if under else None
            keys = [k for k in exposed[index] if k not in known]
            if spec.pop("optional", False) and not (keys or spec.get("url") or spec.get("picture") or spec.get("facts")):
                continue    # a plugin's card about the answer itself (quota, paging), not a record
            found = {k: v for k, v in spec.items() if v not in (None, "", [])}
            found.update(service=service, method=method, timestamp=part.get("timestamp") or record.get("timestamp"),
                         subject=subject, exposed=keys, own=[k for k in own if k in exposed[index] or k in keys],
                         paths=spec["paths"][:50])
            if child_id:
                found["child_id"] = child_id
            if under_entity:
                found["under"] = under_entity.key
            found["traits"] = traits_of(found.get("facts") or [])
            if found.get("key") == "@parent":
                if parent_card is None:
                    continue
                # a follow-up that adds to the card it follows (a Telegram user's stats)
                found["key"] = parent_card["key"]
            if not found.get("key"):
                found["key"] = f"{found['kind']}:{record.get('result_id')}:{child_id or ''}:{index}"
            out.append(found)
            made.append(found)
            if child_id is None and parent_card is None and found["kind"] in ("account", "person"):
                parent_card = found
        out += _sections(sections, everywhere, made, known, part, record, child_id)
    return out


def _sections(sections: list[dict[str, Any]], everywhere: list[tuple[str, str]], cards: list[dict[str, Any]],
              known: set, part: dict[str, Any], record: dict[str, Any], child_id: Optional[str]) -> list[dict[str, Any]]:
    """A result's sections, as on its module's page ({"kind": "section"} entries in cards.json):
    the cards and identifiers in each, by where in the result they are (the longest path that
    matches), or as the section lists them (``domains``)."""
    prefixes: dict[str, int] = {}
    for index, section in enumerate(sections):
        for path in section.get("paths") or []:
            prefixes.setdefault(path, index)

    def section_of(path: str) -> Optional[int]:
        return next((prefixes[p] for p in _prefixes(path) if p and p in prefixes), None)

    members: list[dict[str, None]] = [{} for _ in sections]
    for index, section in enumerate(sections):
        for domain in section.get("domains") or []:
            entity = make_entity("domain", domain, typed=True)
            if entity:
                members[index][entity.key] = None
    listed = {key for m in members for key in m}
    for key, path in everywhere:
        index = section_of(path)
        if index is not None and key not in known and key not in listed:
            members[index][key] = None
    held: list[list[str]] = [[] for _ in sections]
    for card in cards:
        index = section_of(card["paths"][0]) if card.get("paths") else None
        if index is not None:
            held[index].append(card["key"])
    out = []
    for index, section in enumerate(sections):
        if not members[index] and not held[index]:
            continue
        entry = {"kind": "section", "key": section["key"], "label": section["label"], "order": index,
                 "members": list(members[index]), "cards": held[index],
                 "service": part.get("service_name") or "", "method": part.get("method_name") or "",
                 "timestamp": part.get("timestamp") or record.get("timestamp")}
        entry.update({k: section[k] for k in ("reasons", "confidence") if section.get(k)})
        if child_id:
            entry["child_id"] = child_id
        out.append(entry)
    return out


# Results their module's page shows in sections: the graph groups them the same way
def sections_dns_recon(record: dict[str, Any], part: dict[str, Any], result: Any) -> list[dict[str, Any]]:
    if not isinstance(result, dict):
        return []
    return [
        {"key": "who", "label": "Who runs it", "paths": ["whois_info", "intel"]},
        {"key": "nameservers", "label": "Name servers", "paths": ["dns_records.NS", "whois_info.name_servers"]},
        {"key": "hosting", "label": "Hosting", "paths": ["hosting"]},
        {"key": "subdomains", "label": "Subdomains", "paths": ["subdomains"]},
        {"key": "history", "label": "DNS history", "paths": ["dns_history"]},
        {"key": "records", "label": "Current DNS records", "paths": ["dns_records"]},
    ]


def sections_ns(record: dict[str, Any], part: dict[str, Any], result: Any) -> list[dict[str, Any]]:
    """The domains on both name servers: in the groups the NS page finds likely to have one
    owner (from its WHOIS and website follow-ups), then the rest."""
    from services.ns_attribution import build_signals, clusters, parse_whois

    if part.get("method_name") != "lookup_ns" or not isinstance(result, list):
        return []
    children = record.get("children") or []

    def latest(method: str) -> dict[str, Any]:
        child = next((c for c in reversed(children) if c.get("method_name") == method), None)
        answer = (child or {}).get("result")
        domains = answer.get("domains") if isinstance(answer, dict) else None
        return domains if isinstance(domains, dict) else {}

    groups = clusters(build_signals({d: parse_whois(w) for d, w in latest("whois_analysis").items()},
                                    latest("fingerprint")))
    sections = [{"key": f"owner:{g['domains'][0]}", "label": f"Group {i + 1} · {g['confidence']} same owner",
                 "domains": g["domains"], "confidence": g["confidence"],
                 "reasons": [[r["label"], str(r["value"])[:120]] for r in g["reasons"][:12]]}
                for i, g in enumerate(groups)]
    grouped = {d for g in groups for d in g["domains"]}
    rest = [d for d in result if isinstance(d, str) and d not in grouped]
    if rest:
        sections.append({"key": "domains", "label": "Domains", "domains": rest})
    return sections


SECTIONS = {"dns_recon": sections_dns_recon, "ns": sections_ns}


# ---------------------------------------------------------------------------
# cards.json
# ---------------------------------------------------------------------------

class CardsMixin:
    def _cards_file(self, investigation_id):
        return self._inv_dir(investigation_id) / "cards.json"

    def _load_cards(self, investigation_id) -> dict[str, list[dict[str, Any]]]:
        cards = _read_json(self._cards_file(investigation_id), {},
                           rebuild=lambda: self._rebuild_cards(investigation_id))
        return cards if isinstance(cards, dict) else {}

    def get_cards(self, investigation_id) -> dict[str, list[dict[str, Any]]]:
        """{result_id: [card]}: what each result found (to read, never to change)."""
        return self._cards_snapshot(investigation_id)["raw"]

    def _save_cards(self, investigation_id, cards: dict[str, list[dict[str, Any]]]) -> None:
        _write_json_atomic(self._cards_file(investigation_id), cards, compact=True, index=True)

    def _update_cards(self, investigation_id, records: list[dict[str, Any]] = (), removed=()) -> None:
        """Rebuild the cards of ``records`` and drop those of the ``removed`` result ids.
        Called under _STORE_LOCK. Starts from cards.json as parsed in memory (a copy: only
        whole results' lists are replaced) and leaves what it saved there, so the file
        isn't parsed again, here or by the next reader (cards.json of a large case is
        several MB). New cards go through JSON once, to be what reading the file gives."""
        cards = dict(self._cards_snapshot(investigation_id)["raw"])
        for result_id in removed:
            cards.pop(result_id, None)
        for record in records:
            built = build_cards(record)
            if built:
                cards[record["result_id"]] = loads(dumps_index(built))
            else:
                cards.pop(record["result_id"], None)
        self._save_cards(investigation_id, cards)
        path = self._cards_file(investigation_id)
        version = _file_version(path)
        _CARD_CACHE[str(path)] = (version, {"raw": cards, "version": version})

    def _cards_snapshot(self, investigation_id) -> dict[str, Any]:
        """cards.json, parsed once per version of the file (as _entities_snapshot)."""
        path = self._cards_file(investigation_id)
        try:
            stat = path.stat()
        except FileNotFoundError:
            return {"raw": {}, "version": None}
        version = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        cached = _CARD_CACHE.get(str(path))
        if cached is None or cached[0] != version:
            cached = _CARD_CACHE[str(path)] = (version, {"raw": self._load_cards(investigation_id), "version": version})
        return cached[1]
