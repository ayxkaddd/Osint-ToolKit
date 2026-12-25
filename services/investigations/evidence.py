"""What records have in common though none says it whole: the parts of a phone, a masked email, name
or bank card, a place written another way. Facts two records share become nodes of the graph (graph.py),
a part that fits an identifier of the case a link to it; and how much each says about them being one person's."""
import re
from hashlib import sha256
from typing import Any, Optional

from services.geodata import locate
from utils.hints import PhoneHint, hint_fits_email, merge_phone_hints, parse_phone_hint, shared_digits
from .cards import _digest, day

# Masked phones ("+1********43") sites show of an account. Those of one person's accounts are put
# together as the Email accounts page does; between two people's more digits must agree (two are the
# same for one number in a hundred)
PHONE_LABEL = re.compile(r"phone|mobile|whatsapp|\btel\b|\bsms\b|телефон", re.I)
PHONE_ENDS = re.compile(r"\bends? (?:in|with)\b", re.I)
PERSONAL = ("email", "phone", "username", "telegram_username", "telegram_id", "gaia_id", "vk")
PHONE_SHARED_FAR = 4
PHONE_CARDS_SHOWN = 12      # of one number, out of their groups in the first view
PHONES_COMPARED = 500
MASK = re.compile(r"[*•●∗…]")
EMAIL_SEEN_FAR = 3          # letters before the @ a masked email must show to be another person's too
EMAIL_SHARED_FAR = 4
NAME_LABEL = re.compile(r"\bname\b", re.I)
NAME_SEEN_FAR = 5
CARD_LABEL = re.compile(r"\bcards?\b|payment|кар(?:та|тка)", re.I)
BRANDS = r"visa|master ?card|maestro|amex|american express|discover|jcb|diners(?: club)?|union ?pay|mir|elo|hipercard"
CARD_ENDS = re.compile(rf"(?:\b({BRANDS})\b[\s,:·-]*(?:end(?:s|ing) (?:in|with) )?[*•●∗xX.\s-]*|(?:[*•●∗]|x{{2,}}|\.{{2,}})[\s-]*|\bend(?:s|ing) (?:in|with) )(\d{{4}})(?!\d)", re.I)
PLACE_FACT = re.compile(r"^(location|city|town|locality|hometown|place|lives in|город|місто)$", re.I)
JOINED = re.compile(r"^(joined|created(?: at| on)?|member since|registered(?: at| on)?|account created|signed up)$", re.I)

LEVEL_WHY = {
    "password": "The same password in two records is strong evidence, unless it is a common one.",
    "common_password": "This password is one of the most used: on its own this link says little.",
    "hash": "The same password hash means the same password, and usually the same person.",
    "address": "The same street address: the same person, or people who live or work together.",
    "dob": "One person in about 20,000 has the same birth date: look for a second link.",
    "year": "Only the year of birth is the same: on its own this link says little.",
    "city": "Many people live in the same city: on its own this link says little.",
    "phone": "What the sites show of the phone agrees on every digit two of them show: very likely one number, not certain.",
    "email": "What the sites show of the email agrees: probably one address, not certain.",
    "card": "The last 4 digits of a bank card are the same: one card in 10,000 has them, so look for a second link.",
    "name": "The masked name fits, and so do others: on its own this link says little.",
}
COMMON_PASSWORDS = {_digest("password", p) for p in (
    "123456 123456789 12345678 12345 1234567 1234567890 1234 111111 000000 123123 123321 654321 666666 777777 888888 "
    "112233 121212 987654321 555555 7777777 11111111 00000000 159753 147258369 password Password password1 Password1 "
    "password123 Password123 P@ssw0rd passw0rd qwerty Qwerty qwerty123 qwerty1 qwertyuiop qwe123 1q2w3e 1q2w3e4r "
    "1q2w3e4r5t 1qaz2wsx zxcvbnm asdfghjkl asdfgh abc123 abcd1234 a123456 aa123456 iloveyou welcome admin admin123 "
    "letmein monkey dragon football baseball sunshine princess master shadow superman pokemon login secret changeme "
    "test test123 guest user root killer michael jordan23 trustno1 123qwe qazwsx marina natasha samsung").split()}


def _scope(card_id: str, parent: dict[str, Optional[str]]) -> str:
    """Whose record it is, as far as known: the personal identifier it was found by, else itself."""
    owner = parent.get(card_id) or ""
    return owner if owner.startswith("e:") and owner[2:].split(":", 1)[0] in PERSONAL else card_id


def phones(cards: dict[str, dict[str, Any]], order: list[str], entities: dict[str, dict[str, Any]],
           parent: dict[str, Optional[str]]) -> dict[str, Any]:
    """What sites show of a phone, put together: {"facts": the numbers only parts are known of, as
    facts their records share, "fits": {phone in the case: {card: the part it shows}}}."""
    scopes: dict[str, list[tuple[PhoneHint, str]]] = {}
    for card_id in order:
        card = cards[card_id]
        searched = [parse_phone_hint(k[6:]) for k in card["subject"] if k.startswith("phone:")]
        scope = _scope(card_id, parent)
        for label, value in card["facts"]:
            if not PHONE_LABEL.search(label):
                continue
            for part in re.split(r"[,;]\s*", str(value)):
                part = f"*{part}" if PHONE_ENDS.search(label) else part
                if "@" in part or len(part) > 40 or not re.search(r"[*•●∗…]|x{2}|\.{3}", part, re.I):
                    continue
                hint = parse_phone_hint(part)
                # two digits at least; not a part of the number it was found by
                if hint and len(hint.cells) >= 2 and not any(s and shared_digits(hint, s) >= 2 for s in searched):
                    scopes.setdefault(scope, []).append((hint, card_id))
    if not scopes:
        return {"facts": {}, "fits": {}}
    near = [(whole, (scope, parts)) for scope, hints in scopes.items() for whole, parts in merge_phone_hints(hints)]
    numbers = [(key, parse_phone_hint(key[6:])) for key, info in entities.items()
               if key.startswith("phone:") and info["entity"].get("status") != "false_positive"][:PHONES_COMPARED]
    facts: dict[str, dict[str, Any]] = {}
    fits: dict[str, dict[str, str]] = {}
    unknown = []
    for whole, (scope, parts) in near:
        fitting = [key for key, number in numbers if number and shared_digits(whole, number) >= (
            2 if any(parent.get(c) == scope for c in entities[key]["cards"]) else PHONE_SHARED_FAR)]
        if len(fitting) == 1:
            known = fits.setdefault(fitting[0], {})
            for said, card_id in parts:
                if card_id not in entities[fitting[0]]["cards"]:
                    known.setdefault(card_id, said)
        else:
            unknown.append((whole, parts))
    taken: dict[str, int] = {}
    for whole, groups in merge_phone_hints(unknown, PHONE_SHARED_FAR):
        said: dict[str, str] = {}
        for _, parts in groups:
            for text, card_id in parts:
                said.setdefault(card_id, text)
        if len(said) < 2:
            continue        # one site's alone: it is on its card
        owners = sorted(said, key=order.index)
        taken[owners[0]] = at = taken.get(owners[0], -1) + 1
        # named by its first record, so it is the same node when another site adds digits
        ident = sha256(f"{owners[0]}:{at}".encode()).hexdigest()[:16]
        facts[f"f:phone:{ident}"] = {"id": f"f:phone:{ident}", "kind": "phone", "shown": whole.raw, "cards": owners,
                                     "said": said}
    return {"facts": facts, "fits": {key: said for key, said in fits.items() if said}}


def _near(key: str, scope: str, entities: dict, parent: dict) -> bool:
    """Whether a record of the same person holds the identifier, or it is what they were searched by."""
    return scope == f"e:{key}" or any(_scope(c, parent) == scope for c in entities[key]["cards"])


def _known(entities: dict[str, dict[str, Any]], kind: str) -> list[str]:
    return [k for k, info in entities.items() if k.startswith(f"{kind}:")
            and info["entity"].get("status") != "false_positive"][:PHONES_COMPARED]


def _split_email(hint: str) -> tuple[str, str, str]:
    """"jo***e@gmail.com" -> what is seen before and after the mask, and the domain."""
    local, _, domain = hint.casefold().rpartition("@")
    parts = MASK.split(local)
    return parts[0], parts[-1], domain


def _same_email(a: str, b: str) -> int:
    """How many letters before the @ two masked emails share, -1 when they can't be one."""
    (a1, a2, ad), (b1, b2, bd) = _split_email(a), _split_email(b)
    first, last = min(len(a1), len(b1)), min(len(a2), len(b2))
    if ad != bd or a1[:first] != b1[:first] or a2[len(a2) - last:] != b2[len(b2) - last:]:
        return -1
    return first + last


def _group_emails(rows: list[tuple[str, list]], least: int) -> list[tuple[str, list]]:
    """The masked emails that can only be the same put together; one that fits two that differ stays alone."""
    near = [[j for j in range(len(rows)) if j != i and _same_email(rows[i][0], rows[j][0]) >= least] for i in range(len(rows))]
    unsure = {i for i, js in enumerate(near) if any(_same_email(rows[p][0], rows[q][0]) < 0 for p in js for q in js if p != q)}
    out, seen = [], set()
    for i, (text, parts) in enumerate(rows):
        if i in seen:
            continue
        seen.add(i)
        group = [i]
        for at in group if i not in unsure else ():
            for j in near[at]:
                if j not in seen and j not in unsure and all(_same_email(rows[g][0], rows[j][0]) >= 0 for g in group):
                    seen.add(j)
                    group.append(j)
        if len(group) > 1:
            split = [_split_email(rows[g][0]) for g in group]
            text = f"{max((s[0] for s in split), key=len)}***{max((s[1] for s in split), key=len)}@{split[0][2]}"
            parts = [p for g in group for p in rows[g][1]]
        out.append((text, parts))
    return out


def _fact(kind: str, shown: str, said: dict[str, str], order: dict[str, int], taken: dict[str, int], **more) -> dict[str, Any]:
    owners = sorted(said, key=order.__getitem__)
    taken[owners[0]] = at = taken.get(owners[0], -1) + 1
    # named by its first record, so it is the same node when another site shows more
    ident = sha256(f"{kind}:{owners[0]}:{at}".encode()).hexdigest()[:16]
    return {"id": f"f:{kind}:{ident}", "kind": kind, "shown": shown, "cards": owners, "said": said, **more}


def emails(cards: dict, order: list[str], entities: dict, parent: dict) -> dict[str, Any]:
    """Masked emails ("j***@gmail.com"): linked to the one email of the case they fit, else put together."""
    known = _known(entities, "email")
    fits: dict[str, dict[str, str]] = {}
    scopes: dict[str, dict[str, list]] = {}
    for card_id in order:
        card = cards[card_id]
        own = [k[6:] for k in card["subject"] + card["exposed"] + card["own"] if k.startswith("email:")]
        for _, value in card["facts"]:
            if "@" not in value or not MASK.search(value):
                continue
            for hint in re.split(r"[,;\s]+", value):
                if not re.fullmatch(r"[^\s@]*[*•●∗…][^\s@]*@[^\s@]+\.[^\s@]+", hint):
                    continue
                first, last, domain = _split_email(hint)
                seen = len(first + last)
                # the one it was searched by, or has in full
                if not seen or any(hint_fits_email(hint, e) for e in own):
                    continue
                scope = _scope(card_id, parent)
                least = 2 if MASK.search(domain) else 1
                fitting = [k for k in known if hint_fits_email(hint, k[6:])
                           and seen >= (least if _near(k, scope, entities, parent) else EMAIL_SEEN_FAR + least - 1)]
                if len(fitting) == 1:
                    fits.setdefault(fitting[0], {}).setdefault(card_id, hint)
                elif not fitting and not MASK.search(domain):
                    scopes.setdefault(scope, {}).setdefault(hint.casefold(), []).append((hint, card_id))
    near = [row for hints in scopes.values() for row in _group_emails(list(hints.items()), 1)]
    rows: dict[str, list] = {}
    apart = []
    for text, parts in near:
        first, last, _ = _split_email(text)
        if len(first + last) >= EMAIL_SHARED_FAR:
            rows.setdefault(text, []).extend(parts)
        else:
            apart.append((text, parts))
    facts, taken, places = {}, {}, {c: i for i, c in enumerate(order)}
    for text, parts in _group_emails(list(rows.items()), EMAIL_SHARED_FAR) + apart:
        said: dict[str, str] = {}
        for hint, card_id in parts:
            said.setdefault(card_id, hint)
        if len(said) > 1:
            first, last, _ = _split_email(text)
            fact = _fact("email", text if len({t.casefold() for t in said.values()}) > 1 else next(iter(said.values())),
                         said, places, taken, level="fair" if len(first + last) >= EMAIL_SEEN_FAR else "weak")
            facts[fact["id"]] = fact
    return {"facts": facts, "fits": fits}


def names(cards: dict, order: list[str], entities: dict, parent: dict) -> dict[str, dict[str, str]]:
    """Masked names ("J*** D**") that fit one full name of the case: {name: {card: as masked}}."""
    known = [(k, str(entities[k]["entity"].get("value") or k[5:]).casefold().split()) for k in _known(entities, "name")]
    fits: dict[str, dict[str, str]] = {}
    for card_id in order:
        card = cards[card_id]
        for label, value in card["facts"] if known else ():
            if not NAME_LABEL.search(label) or "@" in value or not MASK.search(value) or len(value) > 80:
                continue
            words = re.split(r"[\s,]+", value.casefold().strip())
            seen = len(re.findall(r"[^\W\d_]", value))
            if len(words) < 2 or seen < 2:
                continue
            patterns = [re.compile(".*".join(re.escape(p) for p in re.split(r"[*•●∗…]+", w))) for w in words]
            scope = _scope(card_id, parent)
            fitting = [k for k, full in known if len(full) == len(words) and k not in card["exposed"] + card["own"]
                       and all(p.fullmatch(w) for p, w in zip(patterns, full, strict=True))
                       and (seen >= NAME_SEEN_FAR or _near(k, scope, entities, parent))]
            if len(fitting) == 1:
                fits.setdefault(fitting[0], {}).setdefault(card_id, value)
    return fits


def bank_cards(cards: dict, order: list[str]) -> dict[str, dict[str, Any]]:
    """Saved bank cards with the same last 4 digits (and brand, when both say it), as shared facts."""
    ends: dict[str, list[tuple[str, str]]] = {}
    for card_id in order:
        for label, value in cards[card_id]["facts"]:
            if not CARD_LABEL.search(label):
                continue
            for match in CARD_ENDS.finditer(value):
                brand = re.sub(r"\s", "", (match[1] or "").casefold())
                ends.setdefault(match[2], []).append((brand, card_id))
    facts, taken, places = {}, {}, {c: i for i, c in enumerate(order)}
    for digits, rows in ends.items():
        brands = sorted({b for b, _ in rows if b})
        # of two brands: each its own, and one that doesn't say which stays out
        for brand in brands or [""]:
            holders = list(dict.fromkeys(c for b, c in rows if b == brand or (not b and len(brands) < 2)))
            if len(holders) > 1:
                shown = f"{brand.capitalize()} •••• {digits}".strip()
                fact = _fact("card", shown, dict.fromkeys(holders, f"•••• {digits}"), places, taken)
                facts[fact["id"]] = fact
    return facts


def read_places(cards: dict, order: list[str]) -> None:
    """The city each record names, the same however it is written ("Київ", "Kyiv, Ukraine"): one trait."""
    first: dict[str, tuple[str, str]] = {}
    for card_id in order:
        traits = cards[card_id]["traits"]
        old = {shown.casefold(): (kind, ident) for (kind, ident), shown in traits.items() if kind == "city"}
        for label, value in cards[card_id]["facts"]:
            if not PLACE_FACT.match(label.strip()):
                continue
            place = locate(value)
            if not place or place["guess"] or place["precision"] != "city":
                continue        # as it is written, if at all
            before = old.pop(value[:80].casefold(), None)
            if before:
                traits.pop(before, None)
            known = first.setdefault(f"{place['name']}|{place['country']}",
                                     (before[1] if before else _digest("city", place["name"].casefold()), place["name"].split(",")[0]))
            traits.setdefault(("city", known[0]), known[1])


def joined(card: dict[str, Any]) -> Optional[str]:
    """When the account was made, from what the site says of it."""
    return next((day(value) for label, value in card["facts"] if JOINED.match(label.strip()) and day(value)), None)


def when(card: dict[str, Any]) -> Optional[str]:
    """The record's date as exactly as it is known: a breach's month when it says it, not only the year."""
    date = card.get("date")
    if date and len(date) == 4 and card["kind"] == "breach":
        said = next((str(v) for label, v in card["facts"] if label.casefold() == "breached"), "")
        exact = re.match(rf"{date}-(?:0[1-9]|1[0-2])(?:-\d{{2}})?(?!\d)", said)
        return exact[0] if exact else date
    return date


def weigh_fact(fact: dict[str, Any]) -> tuple[str, str]:
    """(weak / fair / strong, why): what a fact two records share says about them being one person's."""
    kind = fact["kind"]
    if kind == "password" and fact["id"].rsplit(":", 1)[-1] in COMMON_PASSWORDS:
        return "weak", LEVEL_WHY["common_password"]
    if kind == "dob" and len(day(fact["shown"]) or "") <= 4:
        return "weak", LEVEL_WHY["year"]
    if kind == "phone":
        return "strong" if len(re.findall(r"\d", fact["shown"])) >= 7 else "fair", LEVEL_WHY["phone"]
    level = fact.get("level") or {"password": "strong", "hash": "strong", "address": "strong", "dob": "fair",
                                  "card": "fair"}.get(kind, "weak")
    return level, LEVEL_WHY.get(kind, "")


def weigh_fit(key: str, said: str) -> str:
    """The same for a masked part that fits an identifier of the case."""
    if key.startswith("phone:"):
        return "strong" if len(re.findall(r"\d", said)) >= 7 else "fair"
    if key.startswith("email:"):
        first, last, _ = _split_email(said)
        return "fair" if len(first + last) >= EMAIL_SEEN_FAR else "weak"
    return "weak"
