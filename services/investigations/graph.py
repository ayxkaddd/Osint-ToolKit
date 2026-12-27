"""The investigation graph: what was looked up, what each lookup found about it, and
what that exposed.

Built on the server so the browser only draws what is open. Lookups are not drawn: the
cards (cards.py) sit between identifiers, an account or a breach record under the
identifier it was found for, the identifiers in that record under the card. Node ids are
stable across rebuilds (saved positions and hidden marks refer to them):

    e:<entity key>                  an identifier, one per case however many lookups found it
    c:<card key>                    a card: an account, a breach record, a registration... (the same
                                    thing found by several lookups is one card)
    f:<kind>:<hash>                 a fact two cards share (a password, an address, a birth date, a city)
                                    (one that only one record holds is in its card, not a node: see
                                    _keep_in_cards)
    g:<owner id>:<group key>        the children of one kind folded under a node ("Accounts · social")
    more:<group id>:<offset>        the rest of an opened group, past the first page

Edges run identifier -> card ("card": account, in breach...), card -> identifier ("exposes"),
card -> shared fact ("fact"), node -> group ("found"), group -> member ("member"), and from
a lookup's identifier to what it found that no card holds ("found"). Each node hangs under
one parent (``home``); its other links are cross links.
"""
import hashlib
import math
from itertools import pairwise
import re
from functools import lru_cache
import threading
from datetime import datetime
from typing import Annotated, Any, Literal, Optional
from urllib.parse import urljoin, urlparse
from uuid import UUID
from xml.etree import ElementTree

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from services.entities import ENTITY_TYPES, NOISE_DOMAINS, NOISE_EMAIL_LOCALS, Entity, is_noise
from . import evidence
from .cards import CARD_KINDS, TRAIT_NAMES, host, site_id
from .constants import (GRAPH_GROUPS_MAX, GRAPH_INLINE_MAX, GRAPH_NODE_BUDGET, GRAPH_TOP, GRAPH_VERSION, MANUAL_SERVICE,
                        NOTE_IMAGE_NAME)
from .images import process_note_image
from .storage import _GRAPH_CACHE, _SHARED_CACHE, _STORE_LOCK, _read_json, _write_json_atomic

TRIAGE_RANK = {"confirmed": 0, "important": 1, None: 2, "false_positive": 3}

# Leads: identifiers a module can look up that nobody has. How much each type tends to give
# (an email or a phone leads to accounts and breaches, a domain or an IP to infrastructure)
LEAD_WEIGHT = {"payment_link": 3.5, "share_link": 3, "email": 3, "phone": 3, "telegram_id": 2.5, "gaia_id": 2.5, "vk": 2.5, "crypto_btc": 2.5,
               "crypto_eth": 2.5, "username": 2, "telegram_username": 2, "name": 1.5, "domain": 1.5, "ip": 1,
               "bssid": 1}
LEAD_TOP = 10           # the best leads are marked on the graph
LEAD_LIST = 15          # and listed in "What we know"
# A lead only one record holds stays in that record's card unless it promises this much (an
# email or a phone does, one more username or an email's domain doesn't)
LEAD_STANDS = 3
# One of many a lookup listed with nothing more about it (the domains on the same name servers,
# a site's subdomains, old DNS records) is not a lead of its own: the list is
LEAD_BULK = 25
LEAD_LIST_SECTIONS = ("domains", "subdomains", "history", "records", "hosting")
LEAD_GROUP_MAX = 8      # a bigger "likely same owner" group is looked through as one

# How much the same value in two records says about them being one person's: an email or a
# phone belongs to one person; usernames, names and IPs are shared by many
LINK_UNIQUE = {"email", "telegram_id", "gaia_id", "vk", "crypto_btc", "crypto_eth", "payment_link", "site_id"}
LINK_WEAK = {"name", "ip", "text"}
LINK_WHY = {
    "unique": "{what} belongs to one person: the records that hold it are very likely the same person's.",
    "site_id": "A Stripe account or an analytics ID belongs to one owner: sites that share it are very likely run by the same person.",
    "phone": "A phone number belongs to one person at a time, but numbers are given out again: check the records' dates.",
    "username": "The same username on several sites is often, not always, the same person: look for a second link (a picture, a name, an email).",
    "short": "A short or common username is used by many people: on its own this link says little.",
    "domain": "A domain usually has one owner, but hosting and mail domains are shared by many.",
    "weak": "{what} is shared by many people: on its own this link says little.",
}
LINK_LEVELS = ("weak", "fair", "strong")

# The order of a node's cards: accounts first, mentions last
CARD_ORDER = {"account": 0, "person": 1, "breach": 2, "registration": 3, "network": 4, "place": 5, "document": 6,
              "record": 7, "mention": 8}

# What the link from an identifier to its card says
RELATIONS = {"account": "account", "breach": "in breach", "person": "linked", "registration": "registration",
             "network": "network", "place": "place", "mention": "mentioned", "document": "document",
             "record": "found"}

# What a card shows of its facts, the most telling first; the panel has every one
CARD_FACTS = 4
FACT_ORDER = [re.compile(p, re.I) for p in (
    r"\bname\b", r"location|city|country|address|region|hometown", r"birth|\bdob\b|\bage\b|gender",
    r"phone|e-?mail|contact", r"company|employer|work|job|school|occupation|registrant|registrar|organi[sz]ation|\bisp\b",
    r"\bbio\b|about|description|headline", r"created|joined|registered|since", r"last (seen|active|login)|expires|updated",
    r"followers|friends|subscribers|members")]
# Said nowhere on a card's face: IDs, links, file names, secrets (the panel shows them)
FACT_SKIP = re.compile(r"\b(ids?|uuid|guid|hash|token|salt|password|passwd|avatar|image|picture|photo|banner|cover|icon|"
                       r"thumbnail|url|link|href|etag|slug|locale|found by)\b|^breached$", re.I)
FACT_NOISE = re.compile(r"https?://|(?:%[0-9a-f]{2}){2}|^\+?\d{12,}$|^[0-9a-f-]{20,}$|\.(?:jpe?g|png|gif|webp|svg)$"
                        r"|^(?:false|no|none|null|0|unknown|n/a|-)$|^yes\b", re.I)

# Facts on cards that say where someone is (the summary's places)
PLACE_LABEL = re.compile(r"^(location|city|town|hometown|address|address street|country|region|place|locality)$", re.I)

GRAPH_CACHE_MAX = 8

# Where username search finds a profile's picture, and the stand-ins sites show when
# there is none (both as in static/js/services/username.js)
PICTURE_FIELDS = ("profileImageUrl", "profile_image_url", "profilePic", "profile_pic", "image", "avatar",
                  "avatar_static", "avatar_url", "icon_img", "logo", "logoUrl", "pic_url", "photo", "photo_url",
                  "picture")
DEFAULT_PICTURE = re.compile(r"default[_-]?(avatar|profile|user|photo|image|pic)|(avatar|profile|user)[_-]?default"
                             r"|/defaults?/|no[_-]?(avatar|photo|image)|placeholder|blank[_-]?(avatar|profile)", re.I)

# Requests run in threads; the cache's order changes on every read
_GRAPH_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# The saved view (graph.json): what the analyst moved, opened, hid and added
# ---------------------------------------------------------------------------
# Things the analyst can add besides identifiers
MANUAL_NODE_TYPES = ("person", "organisation", "location", "event", "note", "image")

NodeId = Annotated[str, StringConstraints(min_length=1, max_length=1000)]
Label = Annotated[str, StringConstraints(max_length=200)]
Name = Annotated[str, StringConstraints(max_length=100)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GraphManualNode(_Strict):
    id: str = Field(pattern=r"^m:[0-9a-f]{32}$")
    type: str
    label: str = Field(min_length=1, max_length=200)
    note: str = Field("", max_length=5000)
    url: Optional[str] = Field(None, max_length=2000)
    image: Optional[str] = Field(None, max_length=60)      # a note image (POST .../note-images)
    color: Optional[str] = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")

    @field_validator("type")
    @classmethod
    def _known_type(cls, value: str) -> str:
        if value not in ENTITY_TYPES and value not in MANUAL_NODE_TYPES:
            raise ValueError("unknown node type")
        return value

    @field_validator("url")
    @classmethod
    def _web_link(cls, value: Optional[str]) -> Optional[str]:
        value = (value or "").strip()
        if value and not re.match(r"https?://\S+$", value, re.I):
            raise ValueError("the link must start with http:// or https://")
        return value or None

    @field_validator("image")
    @classmethod
    def _note_image(cls, value: Optional[str]) -> Optional[str]:
        if value and not NOTE_IMAGE_NAME.fullmatch(value):
            raise ValueError("not an uploaded image")
        return value or None


class GraphManualEdge(_Strict):
    id: str = Field(pattern=r"^l:[0-9a-f]{32}$")
    source: NodeId
    target: NodeId
    label: Label = ""


class GraphViewport(_Strict):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    zoom: float = Field(ge=0.01, le=10)
    x: float = Field(ge=-1e8, le=1e8)
    y: float = Field(ge=-1e8, le=1e8)


class GraphFilters(_Strict):
    kinds: list[Name] = Field(default_factory=list, max_length=20)
    types: list[Name] = Field(default_factory=list, max_length=40)
    modules: list[Name] = Field(default_factory=list, max_length=200)
    triage: list[Name] = Field(default_factory=list, max_length=5)
    date_from: Optional[Name] = None
    date_to: Optional[Name] = None
    shared_only: bool = False
    leaked: bool = False
    linked: bool = False
    noise: bool = False
    leads: bool = False


class GraphOldPlaces(_Strict):
    """Where the analyst's moved nodes were in an older layout (kept, never drawn)."""
    version: Optional[int] = Field(None, ge=0, le=1000)
    positions: dict[NodeId, tuple[float, float]] = Field(default_factory=dict, max_length=5000)
    pinned: list[NodeId] = Field(default_factory=list, max_length=5000)


class GraphState(_Strict):
    """graph.json. Node ids are the graph's (e:..., r:..., g:..., m:...); ids that are no
    longer in the graph are kept, so a deleted and re-run lookup comes back as it was.
    ``positions``: where each node was drawn; ``pinned``: the ones the analyst moved
    (tidying up leaves them). A view saved before ``pinned`` existed has only moved nodes
    in ``positions``. ``pulled``: identifiers the analyst took out of their record's card, as
    nodes of their own."""
    positions: dict[NodeId, tuple[float, float]] = Field(default_factory=dict)
    pinned: Optional[list[NodeId]] = Field(None, max_length=5000)
    # the browser's layout the positions were made for; older positions are dropped once
    version: Optional[int] = Field(None, ge=0, le=1000)
    expanded: list[NodeId] = Field(default_factory=list, max_length=5000)
    collapsed: list[NodeId] = Field(default_factory=list, max_length=5000)
    hidden: list[NodeId] = Field(default_factory=list, max_length=5000)
    removed: list[NodeId] = Field(default_factory=list, max_length=5000)
    manual_nodes: list[GraphManualNode] = Field(default_factory=list, max_length=1000)
    manual_edges: list[GraphManualEdge] = Field(default_factory=list, max_length=2000)
    viewport: Optional[GraphViewport] = None
    filters: Optional[GraphFilters] = None
    layout: Literal["tree", "web"] = "tree"
    # leads the analyst settled by hand: checked some other way, or not worth checking
    leads: dict[NodeId, Literal["done", "dead_end"]] = Field(default_factory=dict)
    pulled: list[NodeId] = Field(default_factory=list, max_length=5000)
    old_places: Optional[GraphOldPlaces] = None

    @field_validator("leads")
    @classmethod
    def _leads(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > 5000:
            raise ValueError("at most 5000 leads")
        return value

    @field_validator("positions")
    @classmethod
    def _positions(cls, value: dict[str, tuple[float, float]]) -> dict[str, tuple[float, float]]:
        if len(value) > 5000:
            raise ValueError("at most 5000 positions")
        if not all(math.isfinite(c) and abs(c) <= 1e7 for point in value.values() for c in point):
            raise ValueError("positions must be numbers")
        return {node: (round(x), round(y)) for node, (x, y) in value.items()}


class GraphConflict(Exception):
    """The editor is based on an older saved view."""


@lru_cache(maxsize=16384)
def _noise_domain(host: str) -> bool:
    return host in NOISE_DOMAINS or any(host.endswith("." + d) for d in NOISE_DOMAINS)


def graph_noise(entity: dict[str, Any]) -> bool:
    """Boilerplate found in results (abuse@ addresses, CDN hosts, mail providers):
    folded out of the graph unless asked for. What was searched is never noise."""
    entity_type, value = entity.get("type"), str(entity.get("value") or "")
    if entity_type == "email":
        local, _, domain = value.partition("@")
        return any(noise in local for noise in NOISE_EMAIL_LOCALS) or _noise_domain(domain)
    if entity_type == "domain" and _noise_domain(value):
        return True
    if entity_type == "url":
        return _noise_domain((urlparse(value).hostname or "").lower())
    return is_noise(Entity(entity_type, value))


def profile_picture(site: dict[str, Any]) -> Optional[str]:
    """The picture of a profile a username search found (as the username page finds it),
    unless it is the site's stand-in for no picture."""
    profile = site.get("profile_data")
    if not isinstance(profile, dict):
        return None
    for field in PICTURE_FIELDS:
        value = profile.get(field)
        if isinstance(value, dict):
            value = value.get("url")
        if isinstance(value, str) and value.strip():
            picture = urljoin(str(site.get("url") or ""), value.strip())
            if urlparse(picture).scheme in ("http", "https") and not DEFAULT_PICTURE.search(picture):
                return picture[:2000]
            return None
    return None


def _card_id(key: str) -> str:
    return f"c:{key}" if len(key) <= 300 else f"c:{hashlib.sha256(key.encode()).hexdigest()[:40]}"


def _lookup_id(result_id: str, child_id: Optional[str] = None) -> str:
    return f"r:{result_id}:{child_id}" if child_id else f"r:{result_id}"


def _edge(source: str, target: str, kind: str, lookup: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    edge = {"id": f"{source}>{target}", "source": source, "target": target, "kind": kind}
    if lookup:
        edge.update(service=lookup["service"], method=lookup["method"], timestamp=lookup["timestamp"])
    return edge


class GraphMixin:
    def _graph_file(self, investigation_id):
        return self._inv_dir(investigation_id) / "graph.json"

    def get_graph_state(self, investigation_id: UUID) -> dict[str, Any]:
        """The saved view (positions, hidden and removed nodes, what the analyst added)."""
        state = _read_json(self._graph_file(investigation_id), {})
        return state if isinstance(state, dict) else {}

    def save_graph_state(self, investigation_id: UUID, state: GraphState, expected: Optional[str] = None) -> dict[str, Any]:
        with _STORE_LOCK:
            if expected is not None and (self.get_graph_state(investigation_id).get("updated_at") or "new") != expected:
                raise GraphConflict
            saved = {**state.model_dump(mode="json", exclude_none=True), "updated_at": datetime.now().isoformat()}
            _write_json_atomic(self._graph_file(investigation_id), saved, compact=True)
        return saved

    # -- the model: everything about the case's graph, rebuilt when its files change --

    def _graph_model(self, investigation_id: UUID, noise: bool = False) -> dict[str, Any]:
        snapshot = self._entities_snapshot(investigation_id)
        cards = self._cards_snapshot(investigation_id)
        shared_index = self._shared_index()
        try:
            stat = self._index_file(investigation_id).stat()
            index_version = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        except FileNotFoundError:
            index_version = None
        cache_key = (str(UUID(str(investigation_id))), noise)
        version = (GRAPH_VERSION, snapshot["version"], cards["version"], index_version, _SHARED_CACHE["versions"])
        asked = self._asked_for(self.get_graph_state(investigation_id))
        with _GRAPH_LOCK:
            cached = _GRAPH_CACHE.get(cache_key)
            # (moving a node that stands on its own anyway changes nothing here)
            if cached and cached[0] == version and asked & cached[1]["could_stay"] == cached[1]["pulled"]:
                _GRAPH_CACHE.move_to_end(cache_key)
                return cached[1]
        model = self._build_graph_model(investigation_id, snapshot["raw"], cards["raw"], shared_index, noise,
                                        asked)
        with _GRAPH_LOCK:
            _GRAPH_CACHE[cache_key] = (version, model)
            while len(_GRAPH_CACHE) > GRAPH_CACHE_MAX:
                _GRAPH_CACHE.popitem(last=False)
        return model

    @staticmethod
    def _asked_for(state: dict[str, Any]) -> frozenset[str]:
        """The identifiers the analyst did something with on the graph: taken out of their card,
        moved, or linked by hand. They are nodes, whatever holds them."""
        pinned = state.get("pinned")
        ids = [*(state.get("pulled") or []), *(state.get("positions") or {} if pinned is None else pinned),
               *(edge.get(end) for edge in state.get("manual_edges") or [] for end in ("source", "target"))]
        return frozenset(i for i in ids if isinstance(i, str) and i.startswith("e:"))

    def _graph_lookups(self, investigation_id: UUID, raw: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
        """Every saved lookup (a result, or a follow-up attached to one). Running a module
        again on the same identifiers is one lookup with several runs, under the id of its
        first run; the latest run stands for it. Returns (lookups, {run id: lookup id})."""
        runs: dict[str, dict[str, Any]] = {}
        for result_id, entry in self._load_index(investigation_id).items():
            run_id = _lookup_id(result_id)
            runs[run_id] = {
                "id": run_id, "result_id": result_id, "child_id": None, "parent": None,
                "service": entry.get("service_name") or "", "method": entry.get("method_name") or "",
                "target": entry.get("target"), "summary": entry.get("summary"),
                "timestamp": entry.get("timestamp"), "triage": (entry.get("triage") or {}).get("status"),
                "partial": bool(entry.get("partial")),
            }
            for child in entry.get("children") or []:
                if child.get("child_id"):
                    child_run = _lookup_id(result_id, child["child_id"])
                    runs[child_run] = {
                        **runs[run_id], "id": child_run, "child_id": child["child_id"],
                        "parent": run_id, "service": child.get("service_name") or "",
                        "method": child.get("method_name") or "", "target": child.get("target"),
                        "summary": child.get("summary"), "timestamp": child.get("timestamp"),
                        "triage": None, "partial": False,
                    }
        run_searched: dict[str, set] = {}
        for key, entity in raw.items():
            for src in entity.get("sources") or []:
                if src.get("role") == "searched":
                    run_searched.setdefault(_lookup_id(src.get("result_id"), src.get("child_id")), set()).add(key)
        merged: dict[str, str] = {}
        lookups: dict[str, dict[str, Any]] = {}
        firsts: dict[tuple, str] = {}
        for run in sorted(runs.values(), key=lambda r: (r["parent"] is not None, r["timestamp"] or "")):
            parent = merged.get(run["parent"]) if run["parent"] else None
            searched = frozenset(run_searched.get(run["id"], ()))
            signature = (run["service"], run["method"], searched or (str(run["target"]), parent),
                         run["id"] if run["service"] == MANUAL_SERVICE else None)
            lookup_id = merged[run["id"]] = firsts.setdefault(signature, run["id"])
            if lookup_id == run["id"]:
                lookups[lookup_id] = {**run, "parent": parent, "runs": [], "searched": [], "found": []}
            lookup = lookups[lookup_id]
            lookup["runs"].insert(0, {k: run[k] for k in ("result_id", "child_id", "timestamp", "partial")})
            lookup.update({k: run[k] for k in ("result_id", "child_id", "target", "summary", "timestamp",
                                               "triage", "partial")})
        return lookups, merged

    def _build_graph_model(self, investigation_id: UUID, raw: dict[str, Any], raw_cards: dict[str, Any],
                           shared_index: dict[str, list[dict[str, Any]]], noise: bool,
                           asked: frozenset[str] = frozenset()) -> dict[str, Any]:
        here = str(investigation_id)
        lookups, merged = self._graph_lookups(investigation_id, raw)

        # -- identifiers --
        entities: dict[str, dict[str, Any]] = {}
        left_out = {"noise": 0, "false_positive": 0}
        for key, entity in raw.items():
            searched_in, found_in = [], []
            for src in entity.get("sources") or []:
                run_id = _lookup_id(src.get("result_id"), src.get("child_id"))
                if run_id in merged:
                    (searched_in if src.get("role") == "searched" else found_in).append(merged[run_id])
            searched_in, found_in = list(dict.fromkeys(searched_in)), list(dict.fromkeys(found_in))
            # Identifiers whose results were all deleted stay only when triaged or noted
            if not searched_in and not found_in and not (entity.get("status") or entity.get("note")):
                continue
            if not noise:
                if entity.get("status") == "false_positive":
                    left_out["false_positive"] += 1
                    continue
                if not searched_in and graph_noise(entity):
                    left_out["noise"] += 1
                    continue
            entities[key] = {"entity": entity, "searched_in": searched_in, "found_in": found_in, "cards": [],
                             "shared": sum(1 for p in shared_index.get(key, []) if p["investigation_id"] != here)}
            for lookup_id in searched_in:
                lookups[lookup_id]["searched"].append(key)
            for lookup_id in found_in:
                lookups[lookup_id]["found"].append(key)

        # -- cards: the same thing found by several lookups is one card --
        cards: dict[str, dict[str, Any]] = {}
        sectioned: dict[str, tuple[str, list[dict[str, Any]]]] = {}   # lookup id -> (run time, its sections)
        rows = [(result_id, found) for result_id, built in raw_cards.items() if isinstance(built, list)
                for found in built]
        for result_id, found in sorted(rows, key=lambda row: (row[1].get("timestamp") or "", row[0])):
                lookup_id = merged.get(_lookup_id(result_id, found.get("child_id")))
                if lookup_id is None or not found.get("key"):
                    continue
                if found.get("kind") == "section":
                    # the latest run's sections stand for the lookup
                    when = found.get("timestamp") or ""
                    if lookup_id not in sectioned or sectioned[lookup_id][0] < when:
                        sectioned[lookup_id] = (when, [])
                    if sectioned[lookup_id][0] == when:
                        sectioned[lookup_id][1].append(found)
                    continue
                card_id = _card_id(found["key"])
                card = cards.get(card_id)
                if card is None:
                    card = cards[card_id] = {
                        "id": card_id, "key": found["key"], "kind": found.get("kind") or "record",
                        "title": found.get("title") or "", "relation": found.get("relation"),
                        "facts": [], "flags": [], "traits": {}, "subject": [], "exposed": [], "own": [],
                        "under": None, "lookups": [], "runs": [], "first": found.get("timestamp") or "",
                    }
                for field in ("subtitle", "site", "url", "picture", "category", "date"):
                    if found.get(field) and not card.get(field):
                        card[field] = found[field]
                        # a file added by hand (read_manual), served by this case
                        if field in ("url", "picture") and str(found[field]).startswith("file:"):
                            card[field] = f"/api/investigations/{here}/files/{found[field][5:]}"
                seen = {(label, value) for label, value in card["facts"]}
                card["facts"] += [f for f in found.get("facts") or [] if (f[0], f[1]) not in seen][:max(0, 40 - len(card["facts"]))]
                card["flags"] += [f for f in found.get("flags") or [] if f not in card["flags"]]
                for kind, ident, shown in found.get("traits") or []:
                    card["traits"].setdefault((kind, ident), shown)
                for field in ("subject", "exposed", "own"):
                    card[field] += [k for k in found.get(field) or [] if k in entities and k not in card[field]]
                if not card["under"] and found.get("under") in entities:
                    card["under"] = found["under"]
                if lookup_id not in card["lookups"]:
                    card["lookups"].append(lookup_id)
                card["runs"].append({"result_id": result_id, "child_id": found.get("child_id"),
                                     "service": found.get("service"), "method": found.get("method"),
                                     "timestamp": found.get("timestamp")})
                card["first"] = min(card["first"], found.get("timestamp") or card["first"])
        order = sorted(cards, key=lambda cid: (cards[cid]["first"], cid))
        for card in cards.values():
            if card["kind"] in ("account", "person") and not card.get("date"):
                card["date"] = evidence.joined(card)
        evidence.read_places(cards, order)

        # An identifier that is the card itself (an account's address, a Google account's
        # Gaia ID) is drawn as the card, unless it was looked up or assessed
        alias: dict[str, str] = {}
        for card_id in order:
            for key in cards[card_id]["own"]:
                info = entities[key]
                if key not in alias and not info["searched_in"] and not info["entity"].get("status") \
                        and not info["entity"].get("note"):
                    alias[key] = card_id
        for card_id in order:
            card = cards[card_id]
            # what it hangs under is not in it too (the domain a WHOIS record is about)
            card["exposed"] = [k for k in card["exposed"] if alias.get(k) != card_id and k != card["under"]
                               and k not in card["subject"]]
            for key in card["exposed"] + card["own"]:
                if card_id not in entities[key]["cards"]:
                    entities[key]["cards"].append(card_id)

        def node_of(key: str) -> str:
            return alias.get(key) or f"e:{key}"

        # -- the tree: what each node hangs under --
        parent: dict[str, Optional[str]] = {}
        via: dict[str, str] = {}                 # identifier node -> the lookup that found it (no card did)

        origins: dict[str, str] = {}
        # something added by hand is one node, not a lookup with a node under it: its record, or
        # the identifier when that is all it is (not the domain read from an email or a link)
        for card_id in order:
            for lookup_id in cards[card_id]["lookups"]:
                if lookups[lookup_id]["service"] == MANUAL_SERVICE:
                    origins.setdefault(lookup_id, card_id)
        for lookup_id, lookup in lookups.items():
            if lookup["service"] == MANUAL_SERVICE and lookup["found"] and lookup_id not in origins:
                origins[lookup_id] = node_of(min(lookup["found"], key=lambda k: k.startswith(("domain:", "ip:"))))

        def origin(lookup_id: str) -> str:
            """Where what a lookup found hangs: what it looked up, or, for a lookup that looked
            up no identifier (a text search, something added by hand), the lookup itself."""
            if lookup_id not in origins:
                node = next((node_of(k) for k in lookups[lookup_id]["searched"]), None)
                if node is None:
                    node = lookup_id
                    parent.setdefault(lookup_id, None)
                origins[lookup_id] = node
            return origins[lookup_id]

        for card_id in order:
            card = cards[card_id]
            owners = [node_of(k) for k in ([card["under"]] if card["under"] else []) + card["subject"]]
            owners.append(origin(card["lookups"][0]))
            parent[card_id] = next((o for o in owners if o != card_id), None)
        def began(lookup_id: str) -> str:
            return lookups[lookup_id]["runs"][-1]["timestamp"] or ""

        # An identifier hangs under where it first appeared. One that was looked up, only under
        # what was found before that: what mentions it later adds a link and never moves it, so
        # what was looked up first stays at the start of the trail
        for key, info in entities.items():
            if key in alias:
                continue
            node = f"e:{key}"
            searched = min((began(lid) for lid in info["searched_in"]), default=None)
            followed = {lookups[lid]["parent"] for lid in info["searched_in"]}     # followed up from there

            def before(when: str, lookup_ids, searched=searched, followed=followed) -> bool:
                return searched is None or when < searched or not followed.isdisjoint(lookup_ids)

            found: list[tuple[str, int, str, str, Optional[str]]] = []     # (when, rank, id, owner, lookup)
            for card_id in info["cards"]:
                card = cards[card_id]
                if key in card["exposed"] and before(card["first"], card["lookups"]):
                    found.append((card["first"], 0, card_id, card_id, None))
            # found by lookups no card of which holds it: under what that lookup searched
            for lookup_id in info["found_in"]:
                if before(began(lookup_id), [lookup_id]):
                    owner = origin(lookup_id)
                    if owner != node:
                        found.append((began(lookup_id), 1, lookup_id, owner, lookup_id))
            parent[node] = None
            if found:
                _, _, _, parent[node], lookup_id = min(found, key=lambda f: f[:3])
                if lookup_id:
                    via[node] = lookup_id
        for lookup_id, lookup in lookups.items():      # for the links from a second finder (_links)
            origins.setdefault(lookup_id, next((node_of(k) for k in lookup["searched"]), lookup_id))
        # never a loop (A's card exposes B, B's card exposes A): what was looked up first is a root
        for start in list(parent):
            seen, node = [start], parent.get(start)
            while node is not None and node not in seen:
                seen.append(node)
                node = parent.get(node)
            if node is not None:
                loop = seen[seen.index(node):]
                searched = [n for n in loop if n.startswith("e:") and entities[n[2:]]["searched_in"]]
                identifiers = [n for n in loop if n.startswith("e:")]
                cut = min(searched or identifiers or loop, key=lambda n: self._node_time(n, entities, cards, lookups))
                parent[cut] = None

        # -- facts two records share: a password, an address, a birth date, a city --
        fact_cards: dict[tuple[str, str], list[str]] = {}
        for card_id in order:
            for trait in cards[card_id]["traits"]:
                fact_cards.setdefault(trait, []).append(card_id)
        facts: dict[str, dict[str, Any]] = {}
        for (kind, ident), owners in fact_cards.items():
            if len(owners) > 1:
                fact_id = f"f:{kind}:{ident}"
                facts[fact_id] = {"id": fact_id, "kind": kind, "shown": cards[owners[0]]["traits"][(kind, ident)],
                                  "cards": owners}
                parent[fact_id] = owners[0]

        # and what they show parts of: phones, emails, names, bank cards (evidence.py)
        phones, emails = (read(cards, order, entities, parent) for read in (evidence.phones, evidence.emails))
        hinted = {**phones["facts"], **emails["facts"], **evidence.bank_cards(cards, order)}
        fits = {**phones["fits"], **emails["fits"], **evidence.names(cards, order, entities, parent)}
        for fact_id, fact in hinted.items():
            facts[fact_id] = fact
            parent[fact_id] = fact["cards"][0]
        for fact in facts.values():
            fact["level"], fact["why"] = evidence.weigh_fact(fact)
        shows: dict[str, dict[str, list[str]]] = {}      # card -> the facts and identifiers it shows a part of
        for what, rows in (("facts", {fid: f["said"] for fid, f in hinted.items()}), ("fits", fits)):
            for node, said in rows.items():
                for card_id in said:
                    shows.setdefault(card_id, {"facts": [], "fits": []})[what].append(node)

        # a lookup's results in the sections of its page (DNS recon, NS): a node each under what it
        # looked up ("g:<owner>:section:<lookup>:<key>", folded at first), what is in it under it
        sections: dict[str, dict[str, Any]] = {}
        for lookup_id, (_, rows) in sectioned.items():
            owner = origins.get(lookup_id)
            for row in sorted(rows, key=lambda r: r.get("order", 0)):
                section_id = f"g:{owner}:section:{lookup_id}:{row['key']}"
                nodes = [_card_id(k) for k in row.get("cards") or []] + [node_of(k) for k in row.get("members") or []
                                                                         if k in entities]
                members = [n for n in dict.fromkeys(nodes) if n in parent and parent[n] == owner]
                if not members or owner not in parent:
                    continue
                sections[section_id] = {"owner": owner, "lookup": lookup_id, "row": row}
                parent[section_id] = owner
                for node in members:
                    parent[node] = section_id

        children: dict[Optional[str], list[str]] = {}
        for node, owner in parent.items():
            children.setdefault(owner, []).append(node)

        # -- what matters: drawn whatever the budget, with the way to it --
        must, extra = set(), []
        for key, info in entities.items():
            if key in alias:
                continue
            entity = info["entity"]
            if info["searched_in"] or entity.get("status") in ("confirmed", "important") or entity.get("note") \
                    or parent.get(f"e:{key}") is None:
                must.add(f"e:{key}")
            elif len(info["cards"]) > 1 or info["shared"]:
                # what links records or cases: drawn while the budget allows, the most linked first
                extra.append(f"e:{key}")
        # what was put together, with the accounts that show a part of it (out of their groups)
        together = [[fid, *fact["cards"][:evidence.PHONE_CARDS_SHOWN]] for fid, fact in hinted.items()]
        together += [[f"e:{key}", *list(said)[:evidence.PHONE_CARDS_SHOWN]] for key, said in fits.items() if key not in alias]
        must.update(node for node, owner in parent.items() if owner is None and not node.startswith("e:"))
        must = self._with_ancestors(must, parent)
        extra.sort(key=lambda n: (-len(entities[n[2:]]["cards"]), -entities[n[2:]]["shared"], n))
        extra = list(dict.fromkeys([n for nodes in together for n in nodes] + extra))

        model = {"lookups": lookups, "runs": merged, "entities": entities, "cards": cards, "facts": facts, "fits": fits, "shows": shows,
                 "alias": alias, "parent": parent, "children": children, "via": via, "origins": origins,
                 "sections": sections,
                 "must": must, "extra": extra,
                 "left_out": left_out, "views": {}}
        self._assess_leads(model)
        self._assess_links(model)
        self._keep_in_cards(model, asked)
        for kids in children.values():
            kids.sort(key=lambda n: self._sibling_order(model, n))
        model["rank"] = {node: i for kids in children.values() for i, node in enumerate(kids)}
        return model

    def _keep_in_cards(self, model: dict[str, Any], asked: frozenset[str]) -> None:
        """An identifier only one record holds, that nothing hangs under, is part of that record:
        its card lists it (``inside``: identifier key -> card) and it is no node. Nodes are what
        was looked up or assessed, what links records or cases, the leads that promise most, and
        what the analyst asked for (``asked``)."""
        extra = set(model["extra"])
        could_stay = set()
        for key in model["entities"]:
            node = f"e:{key}"
            if key in model["alias"] or node in model["must"] or node in extra or model["children"].get(node) \
                    or not (model["parent"].get(node) or "").startswith("c:"):
                continue
            if key in model["lead_top"] and model["lead_info"][key][0] >= LEAD_STANDS:
                continue
            could_stay.add(node)
        pulled = asked & could_stay
        inside = {node[2:]: model["parent"][node] for node in could_stay - pulled}
        for card_id in set(inside.values()):
            model["children"][card_id] = [n for n in model["children"][card_id] if n[2:] not in inside
                                          or not n.startswith("e:")]
        model["must"] = self._with_ancestors(model["must"] | pulled, model["parent"])
        model.update(inside=inside, could_stay=frozenset(could_stay), pulled=pulled)

    @staticmethod
    def _shown_as(model: dict[str, Any], node: str) -> str:
        """The node that shows ``node``: an identifier that is a card, or in one, is that card."""
        if node.startswith("e:"):
            return model["alias"].get(node[2:]) or model["inside"].get(node[2:]) or node
        return node

    # -- leads and links: what to look up next, and how much a link between records says --

    @staticmethod
    def _lookup_types() -> set[str]:
        from services.module_registry import MODULES      # (here: plugins add to it)
        return {t for m in MODULES for t in m.accepts}

    def _assess_leads(self, model: dict[str, Any]) -> None:
        """Each identifier's lead: "open" (a module looks up its type, none has), "done" (looked
        up, something found), "dead_end" (looked up, nothing found). The open ones are ranked
        by what they promise: the type, how many records and modules agree on it, other cases,
        the analyst's assessment; with why, in words."""
        lookup_types = self._lookup_types()
        entities, cards, lookups = model["entities"], model["cards"], model["lookups"]
        bulk = {lid for lid, lookup in lookups.items() if len(lookup["found"]) > LEAD_BULK}

        def listed(key: str) -> bool:
            info = entities[key]
            node = model["parent"].get(f"e:{key}")
            for _ in range(3):      # in a section of a list, itself or its record
                if node in model["sections"]:
                    return model["sections"][node]["row"].get("key") in LEAD_LIST_SECTIONS \
                        or len(model["children"].get(node, [])) > LEAD_GROUP_MAX
                node = model["parent"].get(node) if node else None
            return not info["cards"] and bool(info["found_in"]) and all(lid in bulk for lid in info["found_in"])

        # a site an account or a breach is on (canva.com) is not the subject's: nothing to look up,
        # unless a record of something else has it, another case does, or the analyst marked it
        sites = {cid: {site_id(name) for name in (card.get("site"), host(card.get("url")), card["title"]) if name}
                 for cid, card in cards.items() if card["kind"] in ("account", "breach")}
        every_site = set().union(*sites.values()) if sites else set()

        def only_a_site(info: dict[str, Any]) -> bool:
            entity, name = info["entity"], site_id(info["entity"].get("value"))
            return name in every_site and not (info["shared"] or entity.get("status") or entity.get("note")) \
                and all(name in sites.get(cid, ()) for cid in info["cards"])

        leads: dict[str, str] = {}
        scored: dict[str, tuple[float, list[str]]] = {}
        for key, info in entities.items():
            if key in model["alias"]:
                continue
            entity = info["entity"]
            if info["searched_in"]:
                leads[key] = "done" if model["children"].get(f"e:{key}") else "dead_end"
                continue
            if entity.get("type") not in lookup_types or listed(key):
                continue
            if entity.get("type") == "domain" and only_a_site(info):
                continue
            leads[key] = "open"
            score, why = LEAD_WEIGHT.get(entity.get("type"), 1.0), []
            holders = info["cards"]
            if entity.get("type") == "domain":
                # an email's domain is in every record the email is in: those say nothing more
                at = f"@{entity.get('value')}"
                holders = [cid for cid in holders if not any(
                    k.startswith("email:") and k.endswith(at) for k in cards[cid]["exposed"] + cards[cid]["own"])]
            records = len(holders)
            if records > 1:
                score += 1.5 * min(records - 1, 4)
                why.append(f"in {records} records")
            services = {lookups[lid]["service"] for lid in info["found_in"]}
            services |= {lookups[lid]["service"] for cid in info["cards"] for lid in cards[cid]["lookups"]}
            if len(services) > 1:
                score += min(len(services) - 1, 3)
                why.append(f"found by {len(services)} modules")
            if info["shared"]:
                score += 2.5
                why.append(f"also in {info['shared']} other case{'s' if info['shared'] > 1 else ''}")
            if any("password" in cards[cid]["flags"] for cid in info["cards"]):
                score += 1
                why.append("in a breach that leaked a password")
            if entity.get("status") == "important":
                score += 4
                why.append("marked important")
            elif entity.get("status") == "confirmed":
                score += 3
                why.append("confirmed")
            if entity.get("note"):
                score += 1
                why.append("has a note")
            if entity.get("type") in ("username", "telegram_username") and len(str(entity.get("value") or "")) < 5:
                score -= 1.5
                why.append("a short username: many people have it")
            scored[key] = (round(score, 2), why)
        order = sorted(scored, key=lambda k: (-scored[k][0], k))
        model.update(leads=leads, lead_info=scored, lead_order=order, lead_top=set(order[:LEAD_TOP]))


    @staticmethod
    def _assess_links(model: dict[str, Any]) -> None:
        """How much each identifier in several records says about them being one person's: by
        what it is (an email belongs to one person, a username or a name to many), a step more
        when something else links the same records too."""
        entities, cards = model["entities"], model["cards"]
        links: dict[str, dict[str, Any]] = {}
        for key, info in entities.items():
            if key in model["alias"] or (len(info["cards"]) < 2 and not info["shared"]):
                continue
            entity = info["entity"]
            kind, value = entity.get("type") or "", str(entity.get("value") or "")
            what = ENTITY_TYPES.get(kind, "It")
            if kind == "site_id":
                level, why = "strong", LINK_WHY["site_id"]
            elif kind in LINK_UNIQUE:
                level, why = "strong", LINK_WHY["unique"].format(what=f"An {what.lower()}" if what[0] in "AEIOU"
                                                                 else f"A {what.lower()}")
            elif kind == "phone":
                level, why = "fair", LINK_WHY["phone"]
            elif kind in ("username", "telegram_username"):
                common = len(value.lstrip("@")) < 5 or (value.isalpha() and len(value) < 7)
                level, why = ("weak", LINK_WHY["short"]) if common else ("fair", LINK_WHY["username"])
            elif kind in ("domain", "url"):
                level, why = "fair", LINK_WHY["domain"]
            else:
                level, why = "weak", LINK_WHY["weak"].format(what=what)
            # the same records linked by something else too: an email in both, a shared password
            holders = set(info["cards"])
            also = []
            if len(holders) > 1:
                for card_id in info["cards"]:
                    for other in cards[card_id]["exposed"] + cards[card_id]["own"]:
                        node = model["alias"].get(other) or f"e:{other}"
                        if other != key and node not in also and node not in holders \
                                and len(holders & set(entities[other]["cards"])) > 1:
                            also.append(node)
                also += [fid for fid, fact in model["facts"].items() if fact["level"] != "weak" and not fact.get("said") and len(holders & set(fact["cards"])) > 1]
            if also:
                level = LINK_LEVELS[min(LINK_LEVELS.index(level) + 1, 2)]
            links[key] = {"level": level, "why": why, "also": also[:6]}
        model["links"] = links

    @staticmethod
    def _with_ancestors(nodes: set, parent: dict[str, Optional[str]]) -> set:
        out = set(nodes)
        for node in nodes:
            up = parent.get(node)
            while up is not None and up not in out:
                out.add(up)
                up = parent.get(up)
        return out

    @staticmethod
    def _node_time(node: str, entities, cards, lookups) -> str:
        if node.startswith("c:"):
            return cards[node]["first"]
        if node.startswith("e:"):
            return entities[node[2:]]["entity"].get("first_seen") or ""
        if node in lookups:
            return lookups[node]["runs"][-1]["timestamp"] or ""
        return ""

    @staticmethod
    def _sibling_order(model: dict[str, Any], node: str) -> tuple:
        """A node's place among its siblings: cards (accounts, breaches...) by how much they say,
        identifiers by assessment and how often they were found, then shared facts."""
        if node in model["sections"]:
            return (0, -1, int(model["sections"][node]["row"].get("order") or 0), 0, "", node)
        if node.startswith("c:"):
            card = model["cards"][node]
            leads = sum(1 for k in card["exposed"] if f"e:{k}" in model["must"])
            richness = bool(card.get("picture")) + bool(card.get("subtitle")) + (len(card["facts"]) > 2) \
                + ("password" in card["flags"]) + len(card["lookups"]) - 1
            return (0, CARD_ORDER.get(card["kind"], 9), -leads, -richness, card["title"].casefold(), node)
        if node.startswith("e:"):
            info = model["entities"][node[2:]]
            entity = info["entity"]
            return (1, TRIAGE_RANK.get(entity.get("status"), 2), -len(model["children"].get(node, [])),
                    -len(info["cards"]) - len(info["found_in"]), entity.get("type") or "", entity.get("value") or "")
        if node in model["lookups"]:
            return (3, model["lookups"][node]["runs"][-1]["timestamp"] or "", node)
        return (2, node)

    # -- which children are drawn: one by one, or folded into groups --

    def _group_key(self, model: dict[str, Any], node: str) -> tuple[str, str]:
        if node.startswith("c:"):
            card = model["cards"][node]
            if card["kind"] == "account" and card.get("category"):
                return f"card:account:{card['category']}", f"Accounts · {card['category']}"
            return f"card:{card['kind']}", CARD_KINDS.get(card["kind"], "Records")
        if node.startswith("f:"):
            return "facts", "Shared facts"
        entity_type = model["entities"][node[2:]]["entity"].get("type")
        if node in model["via"]:
            return f"lookup:{model['via'][node]}", ENTITY_TYPES.get(entity_type, "Other")
        return f"type:{entity_type}", ENTITY_TYPES.get(entity_type, "Other")

    @staticmethod
    def _notable(model: dict[str, Any], node: str) -> bool:
        """A record worth seeing before opening its group: one with a picture or a name, a
        breach that leaked a password, or one that links to other records."""
        if not node.startswith("c:"):
            return False
        card = model["cards"][node]
        named = bool(card.get("subtitle")) and not str(card["subtitle"]).startswith("@")
        return bool(card.get("picture")) or ("password" in card["flags"]) or len(card["lookups"]) > 1 \
            or any(len(model["entities"][k]["cards"]) > 1 for k in card["exposed"]) \
            or any(k.startswith("name:") for k in card["exposed"]) \
            or (named and len(card["facts"]) >= 3)

    def _folded_children(self, model: dict[str, Any], owner: str, shown: set,
                         groups: dict[str, dict[str, Any]]) -> list[tuple[str, str]]:
        """The children of ``owner`` not in ``shown``: [(kind, id)], each one when there are
        few, else the most telling records and a group per kind of card or type of
        identifier (a group of one is shown as it is). Adds the groups to ``groups``."""
        kids = [n for n in model["children"].get(owner, []) if n not in shown]
        # a section's results are listed as they are (a page at a time when opened)
        if owner in model["sections"]:
            return [("node", n) for n in kids]
        # sections are groups already: always shown as they are, the others grouped beside them
        out: list[tuple[str, str]] = [("node", n) for n in kids if n in model["sections"]]
        kids = [n for n in kids if n not in model["sections"]]
        if len(kids) <= GRAPH_INLINE_MAX:
            return out + [("node", n) for n in kids]
        top = [n for n in kids if self._notable(model, n)][:GRAPH_TOP]
        keys = {n: self._group_key(model, n) for n in kids if n not in top}
        # many kinds of site: one group of accounts (its records ordered, the best first)
        categories = {key for key, _ in keys.values() if key.startswith("card:account:")}
        if len(categories) > GRAPH_GROUPS_MAX:
            keys = {n: ("card:account", "Accounts") if key.startswith("card:account:") else (key, label)
                    for n, (key, label) in keys.items()}
        found: dict[str, dict[str, Any]] = {}
        for node, (key, label) in keys.items():
            found.setdefault(key, {"id": f"g:{owner}:{key}", "owner": owner, "key": key, "label": label,
                                   "members": []})["members"].append(node)
        out += [("node", n) for n in top]
        for group in found.values():
            if len(group["members"]) > 1:
                groups[group["id"]] = group
                out.append(("group", group["id"]))
            else:
                out.append(("node", group["members"][0]))
        return out

    def _graph_view(self, model: dict[str, Any], budget: int) -> dict[str, Any]:
        """What the first view draws within ``budget`` nodes: what must be drawn, then, from the
        roots down, every node opened while its children fit."""
        view = model["views"].get(budget)
        if view is not None:
            return view
        must = model["must"]
        # the best leads, out of their groups, with the way to them: they say what to do next
        # (a few in a big view: none in a small one)
        for key in model["lead_order"][:min(LEAD_TOP, budget // 25)]:
            if len(must) >= budget * 3 // 4:
                break
            must = self._with_ancestors(must | {self._shown_as(model, f"e:{key}")}, model["parent"])
        # then what links records or cases, with the way to it, while there is room for half the budget
        for node in model["extra"]:
            if len(must) >= budget // 2:
                break
            must = self._with_ancestors(must | {node}, model["parent"])
        drawn = set(must)
        groups: dict[str, dict[str, Any]] = {}
        closed: set = set()
        frontier = [n for n in model["children"].get(None, []) if n in drawn]
        while frontier:
            following = []
            for node in frontier:
                if not model["children"].get(node):
                    continue
                if node in model["sections"]:
                    # folded at first: the analyst opens the sections they want
                    closed.add(node)
                    following += [n for n in model["children"][node] if n in drawn]
                    continue
                entries = self._folded_children(model, node, must, {})
                if len(drawn) + len(entries) <= budget:
                    entries = self._folded_children(model, node, must, groups)
                    drawn.update(child for kind, child in entries if kind == "node")
                    drawn.update(child for kind, child in entries if kind == "group")
                else:
                    closed.add(node)
                following += [n for n in model["children"][node] if n in drawn]
            frontier = following
        view = model["views"][budget] = {"drawn": drawn, "groups": groups, "closed": closed, "pinned": must}
        return view

    # -- what is sent to the browser --

    @staticmethod
    def _identifier_node(model: dict[str, Any], key: str) -> dict[str, Any]:
        info = model["entities"][key]
        entity = info["entity"]
        node = f"e:{key}"
        return {
            "id": node, "kind": "identifier", "key": key, "type": entity.get("type"),
            "value": entity.get("value"), "display": entity.get("display") or entity.get("value"),
            "status": entity.get("status"), "note": entity.get("note"),
            "first_seen": entity.get("first_seen"), "last_seen": entity.get("last_seen"),
            "found_by": len(info["found_in"]), "searched_by": len(info["searched_in"]), "cards": len(info["cards"]),
            "shared": info["shared"], "root": model["parent"].get(node) is None,
            # a username or email shows the picture of its first account
            "image": next((model["cards"][c].get("picture") for c in model["children"].get(node, [])
                           if c.startswith("c:") and model["cards"][c].get("picture")
                           and model["cards"][c]["kind"] == "account"), None)
            if entity.get("type") in ("username", "email", "telegram_username") else None,
            "home": model["parent"].get(node), "rank": model["rank"].get(node, 0),
            "children": len(model["children"].get(node, [])),
            # in two records, or in other cases too
            "linked": len(info["cards"]) > 1 or bool(info["shared"]),
            # how much that link says (weak, fair, strong)
            "link": (model["links"].get(key) or {}).get("level"),
            # still to look up (open), looked up (done), found nothing (dead_end); the best open ones
            "lead": model["leads"].get(key), "lead_top": key in model["lead_top"],
            "lead_why": " · ".join(model["lead_info"].get(key, (0, []))[1]) or None,
        }

    @staticmethod
    def _face_facts(card: dict[str, Any], said: set[str]) -> list[list[str]]:
        """The few facts a card shows: what says something about someone, not IDs, links, file
        names or what the card says already (``said``)."""
        ranked = []
        for at, (label, value) in enumerate(card["facts"]):
            text = str(value).strip()
            if not text or FACT_SKIP.search(label) or FACT_NOISE.search(text) or text.casefold() in said:
                continue
            rank = next((i for i, kind in enumerate(FACT_ORDER) if kind.search(label)), len(FACT_ORDER))
            ranked.append((rank, at, [label, text]))
            said = said | {text.casefold()}
        return [fact for _, _, fact in sorted(ranked, key=lambda r: r[:2])[:CARD_FACTS]]

    @staticmethod
    def _chips(model: dict[str, Any], card_id: str) -> list[dict[str, Any]]:
        """The identifiers a card holds that are not nodes: the best leads first."""
        keys = [k for k in model["cards"][card_id]["exposed"] if model["inside"].get(k) == card_id]
        keys.sort(key=lambda k: -model["lead_info"].get(k, (0, []))[0])
        chips = []
        for key in keys[:40]:
            entity = model["entities"][key]["entity"]
            chips.append({"id": f"e:{key}", "type": entity.get("type"), "value": entity.get("value"),
                          "display": entity.get("display") or entity.get("value"), "status": entity.get("status"),
                          "lead": model["leads"].get(key), "first_seen": entity.get("first_seen")})
        return chips

    @classmethod
    def _card_node(cls, model: dict[str, Any], card_id: str, full: bool = False) -> dict[str, Any]:
        card = model["cards"][card_id]
        lookups = model["lookups"]
        chips = cls._chips(model, card_id)
        said = {str(v).strip().casefold() for v in (card["title"], card.get("subtitle"), card.get("date"),
                                                    *(c[f] for c in chips for f in ("value", "display"))) if v}
        node = {
            "id": card_id, "kind": "card", "card": card["kind"], "title": card["title"],
            "subtitle": card.get("subtitle"), "site": card.get("site"), "url": card.get("url"),
            "picture": card.get("picture"), "category": card.get("category"), "date": card.get("date"),
            "flags": card["flags"], "facts": card["facts"] if full else cls._face_facts(card, said), "chips": chips,
            "relation": card.get("relation") or RELATIONS.get(card["kind"], "found"),
            "services": list(dict.fromkeys(lookups[lid]["service"] for lid in card["lookups"])),
            "result_ids": list(dict.fromkeys(r["result_id"] for r in card["runs"])),
            "found_by": len(card["lookups"]), "exposed": len(card["exposed"]), "shares": sum(
                1 for (kind, ident) in card["traits"] if f"f:{kind}:{ident}" in model["facts"])
            + sum(len(nodes) for nodes in model["shows"].get(card_id, {}).values()),
            "own": [model["entities"][k]["entity"].get("type") + ":" + str(model["entities"][k]["entity"].get("value"))
                    for k in card["own"]][:5],
            "first_seen": card["first"], "home": model["parent"].get(card_id), "rank": model["rank"].get(card_id, 0),
            "root": model["parent"].get(card_id) is None, "children": len(model["children"].get(card_id, [])),
        }
        # found by two lookups, sharing a fact with another record, or holding what another holds
        node["linked"] = node["found_by"] > 1 or node["shares"] > 0 or any(
            len(model["entities"][k]["cards"]) > 1 for k in card["exposed"])
        # results of its own that can be deleted from here (a follow-up goes with its result)
        if card["kind"] == "document" and all(r["service"] == MANUAL_SERVICE and not r["child_id"] for r in card["runs"]):
            node["by_hand"] = True
        if full:
            node["runs"] = sorted(card["runs"], key=lambda r: r["timestamp"] or "", reverse=True)
            node["traits"] = [{"kind": kind, "shown": shown, "id": f"f:{kind}:{ident}",
                               "shared": f"f:{kind}:{ident}" in model["facts"]}
                              for (kind, ident), shown in card["traits"].items()]
        return node

    @staticmethod
    def _fact_node(model: dict[str, Any], fact_id: str) -> dict[str, Any]:
        fact = model["facts"][fact_id]
        parts = {"parts": [{"card": cid, "title": model["cards"][cid]["title"], "text": text}
                           for cid, text in fact["said"].items()]} if fact.get("said") else {}
        return {"id": fact_id, "kind": "fact", "fact": fact["kind"], "label": fact["shown"], **parts,
                "name": TRAIT_NAMES.get(fact["kind"], fact["kind"]), "count": len(fact["cards"]),
                "link": fact["level"], "why": fact["why"],
                "home": model["parent"].get(fact_id), "rank": model["rank"].get(fact_id, 0)}

    def _group_node(self, model: dict[str, Any], group: dict[str, Any]) -> dict[str, Any]:
        node = {"id": group["id"], "kind": "group", "owner": group["owner"], "key": group["key"],
                "label": group["label"], "count": len(group["members"]), "rank": 10_000 + len(group["key"])}
        if group["key"].startswith("card:"):
            node["card"] = group["key"].split(":")[1]
            node["pictures"] = [p for p in (model["cards"][m].get("picture") for m in group["members"]) if p][:3]
        elif group["key"].startswith("lookup:"):
            lookup = model["lookups"][group["key"][7:]]
            node.update(service=lookup["service"], method=lookup["method"])
            node["type"] = model["entities"][group["members"][0][2:]]["entity"].get("type")
        elif group["key"].startswith("type:"):
            node["type"] = group["key"][5:]
        return node

    @staticmethod
    def _section_node(model: dict[str, Any], section_id: str) -> dict[str, Any]:
        """A section of a lookup's page (DNS recon's "Hosting", an NS same-owner group): a group
        that is a node of the tree."""
        section = model["sections"][section_id]
        row = section["row"]
        members = model["children"].get(section_id, [])
        node = {"id": section_id, "kind": "group", "section": True, "owner": section["owner"],
                "key": f"section:{section['lookup']}:{row['key']}", "label": row.get("label") or "Results",
                "count": len(members), "service": row.get("service"), "method": row.get("method"),
                "home": section["owner"], "rank": model["rank"].get(section_id, 0)}
        node.update({k: row[k] for k in ("reasons", "confidence") if row.get(k)})
        kinds = {model["cards"][m]["kind"] for m in members if m.startswith("c:")}
        if len(kinds) == 1 and all(m.startswith("c:") for m in members):
            node["card"] = kinds.pop()
        elif members and members[0].startswith("e:"):
            node["type"] = model["entities"][members[0][2:]]["entity"].get("type")
        return node

    def _node(self, model: dict[str, Any], node: str, full: bool = False) -> dict[str, Any]:
        if node in model["sections"]:
            return self._section_node(model, node)
        if node.startswith("c:"):
            return self._card_node(model, node, full)
        if node.startswith("f:"):
            return self._fact_node(model, node)
        if node in model["lookups"]:
            # a lookup that looked up no identifier: what it found starts from it
            return {**self._lookup_node(model, node), "root": True, "home": None, "rank": model["rank"].get(node, 0),
                    "children": len(model["children"].get(node, []))}
        return self._identifier_node(model, node[2:])

    def _tree_edge(self, model: dict[str, Any], source: str, target: str) -> dict[str, Any]:
        """The link from a node to one of its children, saying what it is."""
        if target in model["sections"]:
            return _edge(source, target, "found")      # the section's name is on it
        if source in model["sections"] and not target.startswith("c:"):
            return _edge(source, target, "member", model["lookups"].get(model["sections"][source]["lookup"]))
        if target.startswith("c:"):
            card = model["cards"][target]
            edge = _edge(source, target, "card")
            edge["label"] = card.get("relation") or RELATIONS.get(card["kind"], "found")
            edge["card"] = card["kind"]
        elif target.startswith("f:"):
            edge = _edge(source, target, "fact")
            fact = model["facts"][target]
            edge["label"] = fact.get("said", {}).get(source) or TRAIT_NAMES.get(fact["kind"], "")
            edge["level"] = fact["level"]
        elif source.startswith("c:"):
            edge = _edge(source, target, "exposes")
            card = model["cards"][source]
            key = target[2:]
            if key in model["links"] and len(model["entities"][key]["cards"]) > 1:
                edge["level"] = model["links"][key]["level"]
            if card["kind"] == "account" and model["entities"][target[2:]]["entity"].get("type") == "username":
                edge["label"] = "named in profile"
        else:
            lookup = model["lookups"].get(model["via"].get(target, ""))
            edge = _edge(source, target, "found", lookup)
        return edge

    def _links(self, model: dict[str, Any], nodes: set, among: Optional[set] = None) -> list[dict[str, Any]]:
        """The links of ``nodes`` with each other (or with ``among``): each node's to its parent,
        and the others (a card that another identifier searched too, an identifier two records
        hold, a shared fact)."""
        parent = model["parent"]
        among = nodes if among is None else among | nodes
        edges: dict[str, dict[str, Any]] = {}

        def add(edge):
            edges.setdefault(edge["id"], edge)

        for node in nodes:
            owner = parent.get(node)
            if owner is not None and owner in among:
                add(self._tree_edge(model, owner, node))
            if node.startswith("e:"):
                key = node[2:]
                info = model["entities"][key]
                for card_id in info["cards"]:
                    if card_id != owner and card_id in among and key in model["cards"][card_id]["exposed"]:
                        add({**self._tree_edge(model, card_id, node), "cross": True})
                for card_id, said in model["fits"].get(key, {}).items():
                    if card_id != owner and card_id in among:
                        add({**_edge(card_id, node, "fact"), "label": said, "level": evidence.weigh_fit(key, said), "cross": True})
                # found by another lookup too, which no card of holds it: from what that one searched
                # (not from what a section it is in hangs under: the section is the way to it)
                held = model["sections"].get(owner, {}).get("owner")
                for lookup_id in info["found_in"]:
                    source = model["origins"].get(lookup_id)
                    if source and source not in (owner, node, held) and source in among \
                            and not any(lookup_id in model["cards"][c]["lookups"] for c in info["cards"]):
                        add({**_edge(source, node, "found", model["lookups"][lookup_id]), "cross": True})
            elif node.startswith("f:"):
                for card_id in model["facts"][node]["cards"]:
                    if card_id != owner and card_id in among:
                        add({**self._tree_edge(model, card_id, node), "cross": True})
            if node.startswith("c:"):
                card = model["cards"][node]
                # (a card found for a username a profile named hangs under that one only)
                for key in card["subject"] if not card["under"] else []:
                    other = model["alias"].get(key) or f"e:{key}"
                    if other != owner and other in among and other != node:
                        add({**self._tree_edge(model, other, node), "cross": True})
                for key in card["exposed"]:
                    target = model["alias"].get(key) or f"e:{key}"
                    if target != node and target in among and parent.get(target) != node:
                        add({**self._tree_edge(model, node, target), "cross": True})
                shared = [f"f:{kind}:{ident}" for kind, ident in card["traits"]]
                shows = model["shows"].get(node, {"facts": [], "fits": []})
                shared += shows["facts"]
                for fact in shared:
                    if fact in among and parent.get(fact) != node:
                        add({**self._tree_edge(model, node, fact), "cross": True})
                for key in shows["fits"]:
                    if f"e:{key}" in among and parent.get(f"e:{key}") != node:
                        said = model["fits"][key][node]
                        add({**_edge(node, f"e:{key}", "fact"), "label": said, "level": evidence.weigh_fit(key, said), "cross": True})
        return list(edges.values())

    def get_graph(self, investigation_id: UUID, noise: Optional[bool] = None,
                  budget: int = GRAPH_NODE_BUDGET) -> dict[str, Any]:
        """The first view: what was looked up, the cards (accounts, breaches...) under it and
        what each exposed, the rest folded into groups. Past ``budget`` nodes the deepest
        branches stay closed."""
        saved = self.get_graph_state(investigation_id)
        if noise is None:
            noise = bool((saved.get("filters") or {}).get("noise"))
        model = self._graph_model(investigation_id, noise)
        view = self._graph_view(model, budget)
        drawn, groups = view["drawn"], view["groups"]
        nodes: dict[str, dict[str, Any]] = {}
        for node in drawn:
            if node.startswith("g:") and node not in model["sections"]:
                nodes[node] = self._group_node(model, groups[node])
            else:
                data = self._node(model, node)
                kids = model["children"].get(node, [])
                shown = sum(1 for k in kids if k in drawn) + sum(
                    len(g["members"]) for g in groups.values() if g["owner"] == node)
                data["hidden"] = len(kids) - shown
                data["open"] = not data["hidden"] and bool(kids)
                nodes[node] = data
        edges = self._links(model, {n for n in drawn if not n.startswith("g:") or n in model["sections"]})
        edges += [{**_edge(g["owner"], gid, "found"), "label": g["label"]} for gid, g in groups.items()
                  if g["owner"] in drawn]
        return {"nodes": list(nodes.values()), "edges": edges,
                "state": self._moved_links(model, saved),
                "stats": self._graph_stats(model, nodes), "case": self._graph_case(investigation_id)}

    def _graph_case(self, investigation_id: UUID) -> dict[str, Any]:
        """The case's name and picture: the node left of several starting points."""
        info = self.get_investigation_info(investigation_id) or {}
        picture = None
        path = self.get_picture_path(investigation_id)
        if path is not None and path.is_file():
            picture = f"/api/investigations/{investigation_id}/picture?v={path.stat().st_mtime_ns}"
        return {"name": info.get("name") or "Investigation", "picture": picture}

    @staticmethod
    def _moved_links(model: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        """Links the analyst drew to a lookup, which is no longer drawn, go to what it looked
        up (saved so when the view is saved next)."""
        for edge in state.get("manual_edges") or []:
            for end in ("source", "target"):
                node = edge.get(end)
                if isinstance(node, str) and node.startswith("r:") and node not in model["parent"]:
                    lookup = model["runs"].get(node, node)
                    edge[end] = model["origins"].get(lookup, node)
        return state

    def _graph_stats(self, model: dict[str, Any], nodes: dict[str, dict[str, Any]]) -> dict[str, Any]:
        per_type: dict[str, int] = {}
        for info in model["entities"].values():
            entity_type = info["entity"].get("type")
            per_type[entity_type] = per_type.get(entity_type, 0) + 1
        per_kind: dict[str, int] = {}
        for card in model["cards"].values():
            per_kind[card["kind"]] = per_kind.get(card["kind"], 0) + 1
        return {
            "nodes": len(nodes), "budget": GRAPH_NODE_BUDGET,
            "identifiers": len(model["entities"]), "cards": len(model["cards"]), "lookups": len(model["lookups"]),
            "shown": sum(1 for n in nodes.values() if n["kind"] == "identifier"),
            "cards_shown": sum(1 for n in nodes.values() if n["kind"] == "card"),
            "groups": sum(1 for n in nodes.values() if n["kind"] == "group"),
            "noise": model["left_out"]["noise"], "false_positive": model["left_out"]["false_positive"],
            "types": per_type, "kinds": per_kind,
        }

    def _lookup_node(self, model: dict[str, Any], lookup_id: str) -> dict[str, Any]:
        """A lookup, for the side panel (lookups are not drawn: cards say who found them)."""
        lookup = model["lookups"][lookup_id]
        return {
            "id": lookup_id, "kind": "lookup", "result_id": lookup["result_id"], "child_id": lookup["child_id"],
            "service": lookup["service"], "method": lookup["method"], "target": lookup["target"],
            "summary": lookup["summary"], "timestamp": lookup["timestamp"], "triage": lookup["triage"],
            "partial": lookup["partial"], "found": len(lookup["found"]),
            # newest first; result_id, child_id and timestamp above are the latest run's
            "runs": lookup["runs"], "rerun": len(lookup["runs"]) > 1,
        }

    @staticmethod
    def _parent_result(model: dict[str, Any], node: str) -> Optional[str]:
        """The result a lookup on ``node`` is attached under: the latest result of the record it
        is in, or of the lookup that found it (as pivot.js parentResultFor does on the graph)."""
        for _ in range(200):
            if node is None:
                return None
            if node in model["cards"]:
                return model["cards"][node]["runs"][-1]["result_id"]
            if node in model["via"]:
                return model["lookups"][model["via"][node]]["result_id"]
            if node in model["lookups"]:
                return model["lookups"][node]["result_id"]
            node = model["parent"].get(node)
        return None

    def _short(self, model: dict[str, Any], node: str) -> dict[str, Any]:
        """A node as a line in a list (the side panel, the summary)."""
        if node.startswith("c:"):
            card = model["cards"][node]
            return {"id": node, "kind": "card", "card": card["kind"], "title": card["title"],
                    "subtitle": card.get("subtitle"), "date": card.get("date"), "flags": card["flags"],
                    "picture": card.get("picture"), "site": card.get("site")}
        if node in model["lookups"]:
            return self._lookup_node(model, node)
        if node.startswith("f:"):
            return self._fact_node(model, node)
        entity = model["entities"][node[2:]]["entity"]
        return {"id": node, "kind": "identifier", "type": entity.get("type"), "value": entity.get("value"),
                "display": entity.get("display") or entity.get("value"), "status": entity.get("status")}

    def graph_node_details(self, investigation_id: UUID, node_id: str,
                           noise: bool = False) -> Optional[dict[str, Any]]:
        """One node for the side panel: an identifier with its cards and the lookups that found
        or looked it up; a card with every fact, what it exposes and its runs; a shared fact
        with its cards; a group with its owner."""
        model = self._graph_model(investigation_id, noise)
        lookups = model["lookups"]
        node_id = model["runs"].get(node_id, node_id)
        if node_id.startswith("e:") and node_id[2:] in model["alias"]:
            node_id = model["alias"][node_id[2:]]
        if node_id.startswith("e:") and node_id[2:] in model["entities"]:
            key = node_id[2:]
            info = model["entities"][key]
            link = model["links"].get(key)
            return {"node": self._identifier_node(model, key),
                    "fits": [{"id": cid, "title": model["cards"][cid]["title"], "text": text}
                             for cid, text in model["fits"].get(key, {}).items()],
                    "link": {**link, "also": [self._short(model, n) for n in link["also"]]} if link else None,
                    "cards": [self._short(model, c) for c in info["cards"]],
                    "found_in": [self._lookup_node(model, lid) for lid in info["found_in"]],
                    "searched_in": [self._lookup_node(model, lid) for lid in info["searched_in"]],
                    "elsewhere": self.investigations_with([key], exclude=investigation_id).get(key, [])}
        if node_id in model["cards"]:
            card = model["cards"][node_id]
            keys = card["own"] + card["exposed"]
            elsewhere = self.investigations_with(card["own"], exclude=investigation_id) if card["own"] else {}
            return {"node": self._card_node(model, node_id, full=True),
                    "subject": [self._short(model, model["alias"].get(k) or f"e:{k}") for k in card["subject"]],
                    "exposed": [self._short(model, f"e:{k}") for k in card["exposed"]],
                    "identifiers": [{"type": model["entities"][k]["entity"].get("type"),
                                     "value": model["entities"][k]["entity"].get("value")} for k in keys],
                    "lookups": [self._lookup_node(model, lid) for lid in card["lookups"]],
                    "elsewhere": next(iter(elsewhere.values()), [])}
        if node_id in model["sections"]:
            members = model["children"].get(node_id, [])
            return {"node": self._section_node(model, node_id),
                    "members": [self._short(model, m) for m in members[:12]],
                    "owner": self._short(model, model["sections"][node_id]["owner"]),
                    "lookup": self._lookup_node(model, model["sections"][node_id]["lookup"])}
        if node_id in model["facts"]:
            fact = model["facts"][node_id]
            return {"node": self._fact_node(model, node_id), "cards": [self._short(model, c) for c in fact["cards"]]}
        if node_id in lookups:
            lookup = lookups[node_id]
            return {"node": self._lookup_node(model, node_id),
                    "parent": self._lookup_node(model, lookup["parent"]) if lookup["parent"] else None}
        if node_id.startswith("g:"):
            group = self._graph_view(model, GRAPH_NODE_BUDGET)["groups"].get(node_id) or self._group_of(model, node_id)
            if group:
                return {"node": self._group_node(model, group),
                        "members": [self._short(model, m) for m in group["members"][:12]],
                        "owner": self._short(model, group["owner"]) if group["owner"] in model["parent"] else None}
        return None

    def _group_of(self, model: dict[str, Any], group_id: str) -> Optional[dict[str, Any]]:
        """A group opened after the first view (its owner was closed in it)."""
        owner = next((o for o in model["children"] if o and group_id.startswith(f"g:{o}:")), None)
        if owner is None:
            return None
        groups: dict[str, dict[str, Any]] = {}
        self._folded_children(model, owner, self._graph_view(model, GRAPH_NODE_BUDGET)["pinned"], groups)
        return groups.get(group_id)

    # -- finding a node, wherever it is folded --

    def _reveal_steps(self, model: dict[str, Any], node: str) -> list[dict[str, Any]]:
        """What to open, from the top, to reach ``node``: [{"open": id} | {"group": id, "offset": n}]."""
        chain = [node]
        while model["parent"].get(chain[-1]) is not None and len(chain) < 200:
            chain.append(model["parent"][chain[-1]])
        chain.reverse()
        pinned = self._graph_view(model, GRAPH_NODE_BUDGET)["pinned"]
        steps = []
        for owner, child in pairwise(chain):
            steps.append({"open": owner})
            if child in pinned:
                continue
            groups: dict[str, dict[str, Any]] = {}
            for kind, entry in self._folded_children(model, owner, pinned, groups):
                if kind == "group" and child in groups[entry]["members"]:
                    steps.append({"group": entry, "offset": groups[entry]["members"].index(child)})
        return steps

    def reveal_graph_node(self, investigation_id: UUID, node_id: str, noise: bool = False) -> Optional[dict[str, Any]]:
        model = self._graph_model(investigation_id, noise)
        shown = self._shown_as(model, node_id)
        if shown not in model["parent"]:
            return None
        # ``chip``: what was asked for is in that card
        return {"id": shown, "steps": self._reveal_steps(model, shown),
                "chip": node_id if node_id[2:] in model["inside"] and node_id.startswith("e:") else None}

    def search_graph(self, investigation_id: UUID, query: str, noise: bool = False, limit: int = 30,
                     budget: int = GRAPH_NODE_BUDGET, offset: int = 0) -> dict[str, Any]:
        """Identifiers and cards with ``query`` in them (a value, a card's title or facts),
        wherever they are folded, with what to open to reach each (``steps``)."""
        model = self._graph_model(investigation_id, noise)
        drawn = self._graph_view(model, budget)["drawn"]
        needle = query.strip().lower()
        if len(needle) < 2:
            return {"matches": [], "total": 0}
        found = []
        for key, info in model["entities"].items():
            if key not in model["alias"] and needle in \
                    f"{info['entity'].get('value') or ''} {info['entity'].get('display') or ''}".lower():
                found.append((0, self._sibling_order(model, f"e:{key}"), f"e:{key}"))
        for card_id, card in model["cards"].items():
            text = " ".join([card["title"], str(card.get("subtitle") or ""), str(card.get("url") or "")]
                            + [str(v) for _, v in card["facts"]]).lower()
            if needle in text:
                found.append((1, self._sibling_order(model, card_id), card_id))
        found.sort()
        matches = []
        for _, _, node in found[offset:offset + limit]:
            match = self._short(model, node)
            shown = self._shown_as(model, node)
            if shown != node:
                match["in"] = shown         # it is in this record's card
            match["steps"] = [] if shown in drawn else self._reveal_steps(model, shown)
            matches.append(match)
        return {"matches": matches, "total": len(found)}

    # -- what we know: the case at a glance --

    def graph_summary(self, investigation_id: UUID, noise: bool = False) -> dict[str, Any]:
        """Everything the cards and identifiers say, counted: names, photos, places, contacts,
        accounts per category, breaches (and how many leaked a password), the dates.
        The cache belongs to the model so eviction releases both. Only lead decisions
        affect the summary, not viewport or layout edits."""
        model = self._graph_model(investigation_id, noise)
        marks = self.get_graph_state(investigation_id).get("leads") or {}
        cached = model.get("summary_cache")
        if cached and cached[0] == marks:
            return cached[1]
        summary = self._build_summary(investigation_id, model, marks)
        model["summary_cache"] = (marks, summary)
        return summary

    def _build_summary(self, investigation_id: UUID, model: dict[str, Any], marks: dict) -> dict[str, Any]:
        entities, cards = model["entities"], model["cards"]

        def ranked(entity_type: str, limit: int = 12) -> list[dict[str, Any]]:
            rows = []
            for key, info in entities.items():
                entity = info["entity"]
                if entity.get("type") == entity_type:
                    rows.append({"id": model["alias"].get(key) or f"e:{key}", "type": entity_type, "value": entity.get("value"),
                                 "display": entity.get("display") or entity.get("value"),
                                 "sources": len(info["cards"]) or len(info["found_in"]),
                                 "searched": bool(info["searched_in"]), "status": entity.get("status")})
            rows.sort(key=lambda r: (TRIAGE_RANK.get(r["status"], 2), not r["searched"], -r["sources"],
                                     str(r["value"])))
            return rows[:limit]

        places: dict[str, dict[str, Any]] = {}
        for card_id, card in cards.items():
            for label, value in card["facts"]:
                # a place has a name ("RU" or "()" says too little)
                if PLACE_LABEL.search(label) and len(re.findall(r"\w", value)) >= 3 and not re.fullmatch(r"[\d\s.,:-]+", value):
                    place = places.setdefault(value.casefold(), {"value": value, "cards": []})
                    if card_id not in place["cards"]:
                        place["cards"].append(card_id)
        photos = [{"id": cid, "url": card["picture"], "title": card["title"], "subtitle": card.get("subtitle")}
                  for cid, card in sorted(cards.items(), key=lambda c: self._sibling_order(model, c[0]))
                  if card.get("picture") and card["kind"] in ("account", "person")]
        accounts: dict[str, int] = {}
        breaches = []
        for card_id, card in cards.items():
            if card["kind"] == "account":
                category = card.get("category") or "other"
                accounts[category] = accounts.get(category, 0) + 1
            elif card["kind"] == "breach":
                breaches.append({**self._short(model, card_id)})
        breaches.sort(key=lambda b: (b["date"] or "", b["title"]), reverse=True)
        dates = sorted(d for d in (card.get("date") for card in cards.values()) if d)
        kinds: dict[str, int] = {}
        for card in cards.values():
            kinds[card["kind"]] = kinds.get(card["kind"], 0) + 1
        return {
            "leads": self._lead_summary(investigation_id, model, marks),
            "names": ranked("name"), "emails": ranked("email"), "phones": ranked("phone"),
            "usernames": ranked("username") + ranked("telegram_username", 6), "domains": ranked("domain", 8),
            "photos": photos[:12],
            "places": sorted(({"value": p["value"], "count": len(p["cards"]), "id": p["cards"][0]}
                              for p in places.values()), key=lambda p: (-p["count"], p["value"]))[:10],
            "accounts": dict(sorted(accounts.items(), key=lambda a: -a[1])),
            "breaches": {"count": len(breaches), "passwords": sum(1 for b in breaches if "password" in b["flags"]),
                         "latest": breaches[:8]},
            "shared_facts": [{**self._fact_node(model, fid), "cards": len(f["cards"])}
                             for fid, f in sorted(model["facts"].items(), key=lambda f: -len(f[1]["cards"]))][:8],
            "dates": {"first": dates[0] if dates else None, "last": dates[-1] if dates else None},
            "counts": {"identifiers": len(entities), "cards": len(cards), "lookups": len(model["lookups"]),
                       "kinds": kinds},
        }

    def graph_times(self, investigation_id: UUID, noise: bool = False) -> dict[str, Any]:
        """When things happened, for the graph's time bar: every record with a date (YYYY, YYYY-MM or
        YYYY-MM-DD), folded ones too, and how many have none."""
        model = self._graph_model(investigation_id, noise)
        today = datetime.now().strftime("%Y-%m-%d")
        events, undated = [], 0
        for card_id, card in model["cards"].items():
            date = evidence.when(card)
            if not date or not "1980" <= date <= today:
                undated += 1
                continue
            events.append({"id": card_id, "kind": card["kind"], "title": card["title"], "subtitle": card.get("subtitle"),
                           "date": date, "home": model["parent"].get(card_id), "password": "password" in card["flags"],
                           "made": card["kind"] == "account" and evidence.joined(card) == date})
        events.sort(key=lambda e: (e["date"], e["title"].casefold(), e["id"]))
        return {"events": events, "undated": undated}

    def _lead_summary(self, investigation_id: UUID, model: dict[str, Any], marks: dict) -> dict[str, Any]:
        """The leads still to look up, the best first (with why and where a lookup is attached),
        and how many are open, done and dead ends; leads the analyst settled by hand count as
        they said."""
        counts = {"open": 0, "done": 0, "dead_end": 0}
        for key, lead in model["leads"].items():
            counts[marks.get(f"e:{key}") or lead] += 1
        rows = []
        for key in model["lead_order"]:
            if f"e:{key}" in marks:
                continue
            entity = model["entities"][key]["entity"]
            score, why = model["lead_info"][key]
            rows.append({"id": f"e:{key}", "type": entity.get("type"), "value": entity.get("value"),
                         "display": entity.get("display") or entity.get("value"), "status": entity.get("status"),
                         "why": why, "score": score, "parent_result": self._parent_result(model, f"e:{key}")})
            if len(rows) >= LEAD_LIST:
                break
        return {"next": rows, **counts}

    # -- exporting and the picture of the graph --

    def export_graph(self, investigation_id: UUID, noise: bool = False) -> dict[str, Any]:
        """The whole graph, nothing folded: every identifier, card and shared fact, the links
        between them, and what the analyst added."""
        model = self._graph_model(investigation_id, noise)
        every = set(model["parent"])
        nodes = [self._node(model, node, full=True) for node in every]
        edges = self._links(model, every)
        state = self.get_graph_state(investigation_id)
        ids = {n["id"] for n in nodes}
        for manual in state.get("manual_nodes") or []:
            nodes.append({**manual, "kind": "manual"})
            ids.add(manual["id"])
        edges += [{**e, "kind": "manual"} for e in state.get("manual_edges") or []
                  if e.get("source") in ids and e.get("target") in ids]
        return {"nodes": nodes, "edges": edges}

    def expand_graph_node(self, investigation_id: UUID, node_id: str, offset: int = 0, limit: int = 40,
                          noise: bool = False, budget: int = GRAPH_NODE_BUDGET) -> Optional[dict[str, Any]]:
        """The children of one identifier, card or group, a page at a time, most relevant
        first. None when the node isn't in the graph."""
        model = self._graph_model(investigation_id, noise)
        view = self._graph_view(model, budget)
        if node_id.startswith("more:"):
            node_id, _, at = node_id[5:].rpartition(":")
            offset = int(at) if at.isdigit() else offset
        node_id = self._shown_as(model, model["runs"].get(node_id, node_id))

        pinned = view["pinned"]
        groups: dict[str, dict[str, Any]] = {}
        group = None
        if node_id in model["parent"]:
            kids = model["children"].get(node_id, [])
            entries = [("node", k) for k in kids if k in pinned] \
                + self._folded_children(model, node_id, pinned, groups)
        elif node_id.startswith("g:"):
            group = view["groups"].get(node_id) or self._group_of(model, node_id)
            if group is None:
                return None
            entries = [("node", m) for m in group["members"]]
        else:
            return None

        page = entries[offset:offset + limit]
        nodes: list[dict[str, Any]] = []
        shown = set()
        for kind, child in page:
            if kind == "group":
                nodes.append(self._group_node(model, groups[child]))
                continue
            data = self._node(model, child)
            kids = model["children"].get(child, [])
            data["hidden"] = sum(1 for k in kids if k not in pinned)
            data["open"] = not data["hidden"] and bool(kids)
            # opened lists are lists: a line each, not a card
            if group or node_id in model["sections"]:
                data["row"] = True
            nodes.append(data)
            shown.add(child)
        edges = self._links(model, shown, among={n for n in model["parent"] if self._shown_as(model, n) == n})
        if group:
            # in a group, its members hang under it
            edges = [e for e in edges if not (e["source"] == group["owner"] and e["target"] in shown)]
            edges += [{**self._tree_edge(model, group["owner"], m), "id": f"{node_id}>{m}", "source": node_id,
                       "kind": "member"} for m in shown]
        edges += [{**_edge(node_id, child, "found"), "label": groups[child]["label"]}
                  for kind, child in page if kind == "group"]
        rest = len(entries) - offset - len(page)
        if rest > 0:
            more_id = f"more:{node_id}:{offset + len(page)}"
            nodes.append({"id": more_id, "kind": "more", "parent": node_id, "offset": offset + len(page),
                          "count": rest, "rank": 1_000_000})
            edges.append(_edge(node_id, more_id, "more"))
        return {"node": node_id, "offset": offset, "total": len(entries), "nodes": nodes, "edges": edges}

    def export_graph_gexf(self, investigation_id: UUID, noise: bool = False) -> str:
        """The whole graph as GEXF 1.3 (opens in Gephi)."""
        graph = self.export_graph(investigation_id, noise)
        name = (self.get_investigation_info(investigation_id) or {}).get("name") or "Investigation"
        def clean(value) -> str:
            # XML can't hold most control characters, even escaped
            return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", str(value))

        root = ElementTree.Element("gexf", {"xmlns": "http://gexf.net/1.3", "version": "1.3"})
        meta = ElementTree.SubElement(root, "meta", {"lastmodifieddate": datetime.now().strftime("%Y-%m-%d")})
        ElementTree.SubElement(meta, "creator").text = "OSINT Toolkit"
        ElementTree.SubElement(meta, "description").text = clean(name)
        body = ElementTree.SubElement(root, "graph", {"defaultedgetype": "directed", "mode": "static"})
        fields = ("kind", "type", "card", "subtitle", "status", "url", "date", "first_seen")
        declared = ElementTree.SubElement(body, "attributes", {"class": "node"})
        for field in fields:
            ElementTree.SubElement(declared, "attribute", {"id": field, "title": field, "type": "string"})
        nodes = ElementTree.SubElement(body, "nodes")
        for node in graph["nodes"]:
            label = node.get("display") or node.get("value") or node.get("title") or node.get("label") or node.get("id")
            element = ElementTree.SubElement(nodes, "node", {"id": clean(node["id"]), "label": clean(label or node["id"])})
            values = ElementTree.SubElement(element, "attvalues")
            for field in fields:
                if node.get(field) not in (None, "") and not isinstance(node.get(field), (list, dict)):
                    ElementTree.SubElement(values, "attvalue", {"for": field, "value": clean(node[field])})
        edges = ElementTree.SubElement(body, "edges")
        for index, edge in enumerate(graph["edges"]):
            ElementTree.SubElement(edges, "edge", {"id": str(index), "source": clean(edge["source"]),
                                                   "target": clean(edge["target"]),
                                                   "label": clean(edge.get("label") or edge.get("kind") or "")})
        return '<?xml version="1.0" encoding="UTF-8"?>\n' + ElementTree.tostring(root, encoding="unicode")

    def _graph_image_file(self, investigation_id):
        return self._inv_dir(investigation_id) / "graph.webp"

    def save_graph_image(self, investigation_id: UUID, data: bytes) -> None:
        """The graph as the analyst left it, for the case report. Decoded and stored again,
        so only pixels are kept."""
        image = process_note_image(data)
        path = self._graph_image_file(investigation_id)
        tmp = path.with_suffix(".webp.tmp")
        tmp.write_bytes(image)
        tmp.replace(path)

    def graph_image(self, investigation_id: UUID) -> Optional[bytes]:
        try:
            return self._graph_image_file(investigation_id).read_bytes()
        except FileNotFoundError:
            return None
