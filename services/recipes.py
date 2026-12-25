"""Recipes: lookups that follow one another. Each step looks up what the steps before found
("the usernames of the accounts found"), to the depth the analyst set. Before a step's paid
lookups it stops and asks. A recipe runs in memory: a restart ends it, its results stay."""
import asyncio
import logging
import uuid
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from services.investigation_service import investigation_service
from services.job_manager import job_manager
from services.module_registry import MODULES_BY_ID, module_status

logger = logging.getLogger(__name__)
RUNS_KEPT = 20
USERNAMES = ("username", "telegram_username")

# for: what it starts from. steps: `take` the types looked up (none: what was typed), at most
# `most` of them, the ones most records agree on; with `modules`
RECIPES: list[dict[str, Any]] = [
    {"id": "email", "name": "Email, step by step", "for": ("email",),
     "about": "Its accounts and breaches, then the usernames of those accounts, then the emails and phones their profiles show.",
     "steps": [
         {"name": "Accounts and breaches of the email", "modules": ("email_accounts", "ghunt", "cavalier", "oathnet", "oi")},
         {"name": "Usernames found", "take": USERNAMES, "most": 3, "modules": ("username", "email_finder")},
         {"name": "Emails and phones found", "take": ("email", "phone"), "most": 3,
          "modules": ("email_accounts", "phone_accounts", "phone_info", "cavalier", "oathnet")}]},
    {"id": "username", "name": "Username, step by step", "for": USERNAMES,
     "about": "Its accounts, then the emails and phones in those profiles, then the accounts and breaches of those.",
     "steps": [
         {"name": "Accounts with the username", "modules": ("username", "gitfive", "cavalier", "oathnet")},
         {"name": "Emails and phones found", "take": ("email", "phone"), "most": 3,
          "modules": ("email_accounts", "phone_accounts", "phone_info", "ghunt", "oathnet")},
         {"name": "Other usernames found", "take": USERNAMES, "most": 3, "modules": ("username",)}]},
    {"id": "phone", "name": "Phone, step by step", "for": ("phone",),
     "about": "The number and its accounts, then the emails and usernames they show.",
     "steps": [
         {"name": "The number and its accounts", "modules": ("phone_info", "phone_accounts", "hlr", "oathnet", "oi")},
         {"name": "Emails found", "take": ("email",), "most": 3, "modules": ("email_accounts", "ghunt", "cavalier", "oathnet")},
         {"name": "Usernames found", "take": USERNAMES, "most": 3, "modules": ("username",)}]},
    {"id": "domain", "name": "Domain, step by step", "for": ("domain",),
     "about": "Who runs the site, then its contacts, then the usernames they use.",
     "steps": [
         {"name": "The domain and its website", "modules": ("website", "dns_recon", "whois_history")},
         {"name": "Contacts found", "take": ("email", "phone", "payment_link"), "most": 4,
          "modules": ("email_accounts", "phone_accounts", "ghunt", "payment_link", "cavalier")},
         {"name": "Usernames found", "take": USERNAMES, "most": 3, "modules": ("username",)}]},
]


@dataclass
class Run:
    id: str
    recipe: dict[str, Any]
    investigation_id: str
    type: str
    value: str
    depth: int
    status: str = "running"         # running / asking / done / stopped / failed
    steps: list[dict[str, Any]] = field(default_factory=list)
    asking: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    error: Optional[str] = None
    answer: Optional[asyncio.Future] = None
    task: Optional[asyncio.Task] = None

    def public(self) -> dict[str, Any]:
        steps = []
        for step in self.steps:
            lookups = []
            for lookup in step["lookups"]:
                job = job_manager.get(lookup.get("job_id") or "")
                lookups.append({**lookup, **({"status": job.status, "summary": job.summary, "error": job.error,
                                              "result_id": job.result_id, "page": job.module_page} if job else {})})
            steps.append({**step, "lookups": lookups})
        return {"id": self.id, "name": self.recipe["name"], "investigation_id": self.investigation_id, "type": self.type,
                "value": self.value, "depth": self.depth, "status": self.status, "steps": steps, "asking": self.asking,
                "created_at": self.created_at, "error": self.error}


runs: "OrderedDict[str, Run]" = OrderedDict()


def recipes_for(entity_type: str) -> list[dict[str, Any]]:
    return [{"id": r["id"], "name": r["name"], "about": r["about"], "steps": [s["name"] for s in r["steps"]]}
            for r in RECIPES if entity_type in r["for"]]


def _found(investigation_id: UUID, result_ids: set[str], types: tuple[str, ...], most: int, done: set[str]) -> list[dict[str, Any]]:
    """The identifiers those results found, the ones most records agree on first. Only what a record
    of an account, person or breach holds: not every address on every page."""
    snapshot = investigation_service._cards_snapshot(investigation_id)["raw"]
    said: Counter = Counter()
    for result_id in result_ids:
        for card in snapshot.get(result_id) or []:
            if card.get("kind") in ("account", "person", "breach", "registration"):
                # an account's own username says more than one its profile mentions
                said.update({k: 2 for k in card.get("own") or []})
                said.update(k for k in card.get("exposed") or [])
    for key, entity in investigation_service._entities_snapshot(investigation_id)["raw"].items():
        for source in entity.get("sources") or []:       # accounts' usernames are the card's, not in it
            if source.get("result_id") in result_ids and source.get("role") != "searched" and (key in said or key.startswith(("username:", "telegram_username:"))):
                said[key] += 1
    entities = investigation_service._entities_snapshot(investigation_id)["raw"]
    picked, values = [], set()
    for key, _ in sorted(said.items(), key=lambda s: (-s[1], s[0])):
        entity = entities.get(key)
        if not entity or entity["type"] not in types or key in done or entity.get("status") == "false_positive":
            continue
        value = str(entity["value"])
        if value.casefold() in values or (entity["type"] in USERNAMES and len(value) < 4):
            continue
        values.add(value.casefold())
        picked.append({"type": entity["type"], "value": value, "key": key})
        if len(picked) >= most:
            break
    return picked


async def _run(run: Run, base_url: str, cookie: str) -> None:
    investigation_id = UUID(run.investigation_id)
    done = {f"{run.type}:{run.value}"}
    results: set[str] = set()
    try:
        for index, step in enumerate(run.recipe["steps"][:run.depth]):
            if index == 0:
                targets = [{"type": run.type, "value": run.value}]
            else:
                targets = await asyncio.to_thread(_found, investigation_id, results, step["take"], step["most"], done)
            shown = {"name": step["name"], "lookups": [], "skipped": [], "targets": [t["value"] for t in targets]}
            run.steps.append(shown)
            paid, free = [], []
            for target in targets:
                done.add(f"{target['type']}:{target['value']}")
                earlier = await asyncio.to_thread(investigation_service.previous_lookups, investigation_id, f"{target['type']}:{target['value']}")
                for module_id in step["modules"]:
                    module = MODULES_BY_ID.get(module_id)
                    if module is None or target["type"] not in module.accepts:
                        continue
                    lookup = {"module": module_id, "name": module.name, "type": target["type"], "value": target["value"]}
                    before = next((e for e in reversed(earlier) if e.get("service") == module.service), None)
                    if before:      # it is in the case: read, not asked again
                        results.add(before["result_id"])
                        shown["lookups"].append({**lookup, "status": "done", "summary": "Already in the case", "result_id": before["result_id"],
                                                 "page": module.page})
                        continue
                    status = await module_status(module)
                    if not status["ready"]:
                        if status["name"] not in shown["skipped"]:
                            shown["skipped"].append(status["name"])
                    else:
                        (paid if status["cost"] == "paid" else free).append({**lookup, "paid": status["cost"] == "paid", "cost_note": status.get("cost_note")})
            asked = asyncio.create_task(_ask(run, paid)) if paid else None
            waiting = [_look_up(run, shown, lookup, base_url, cookie) for lookup in free]
            results |= {r for r in await asyncio.gather(*waiting) if r}
            if asked:
                chosen = await asked
                results |= {r for r in await asyncio.gather(*(_look_up(run, shown, lk, base_url, cookie) for lk in chosen)) if r}
        run.status = "done"
    except asyncio.CancelledError:
        run.status = "stopped"
        for step in run.steps:
            for lookup in step["lookups"]:
                if lookup.get("job_id"):
                    job_manager.cancel(lookup["job_id"])
    except Exception as e:
        logger.exception("Recipe %s", run.recipe["id"])
        run.status, run.error = "failed", type(e).__name__
    finally:
        run.asking, run.answer = [], None


async def _ask(run: Run, paid: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The paid lookups the analyst says to run; the recipe waits."""
    run.asking = [{**lookup, "index": i} for i, lookup in enumerate(paid)]
    run.answer = asyncio.get_running_loop().create_future()
    run.status = "asking"
    try:
        chosen = await run.answer
    finally:
        run.asking, run.answer = [], None
    run.status = "running"
    return [lookup for i, lookup in enumerate(paid) if i in chosen]


async def _look_up(run: Run, shown: dict[str, Any], lookup: dict[str, Any], base_url: str, cookie: str) -> Optional[str]:
    job = job_manager.submit(lookup["module"], lookup["type"], lookup["value"], run.investigation_id, base_url, cookie, batch=run.id)
    shown["lookups"].append({**lookup, "job_id": job.id})
    job = await job_manager.wait(job.id) or job
    return job.result_id


def start(recipe_id: str, entity_type: str, value: str, investigation_id: str, depth: int, base_url: str, cookie: str) -> Run:
    recipe = next((r for r in RECIPES if r["id"] == recipe_id and entity_type in r["for"]), None)
    if recipe is None:
        raise ValueError("No such recipe for this")
    run = Run(uuid.uuid4().hex[:12], recipe, investigation_id, entity_type, value, max(1, min(depth, len(recipe["steps"]))))
    runs[run.id] = run
    while len(runs) > RUNS_KEPT:
        old = next((r for r in runs.values() if r.status not in ("running", "asking")), None)
        if old is None:
            break
        runs.pop(old.id)
    run.task = asyncio.create_task(_run(run, base_url, cookie))
    return run


def answer(run_id: str, chosen: list[int]) -> bool:
    run = runs.get(run_id)
    if run is None or run.answer is None or run.answer.done():
        return False
    run.answer.set_result(set(chosen))
    return True


def stop(run_id: str) -> bool:
    run = runs.get(run_id)
    if run is None or run.task is None or run.task.done():
        return False
    run.task.cancel()
    return True
