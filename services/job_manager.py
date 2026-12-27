"""Background lookups.

A job calls a module's own API endpoint over loopback HTTP, exactly like the
module page would, so results are saved/grouped by the same decorator and
streamed endpoints report progress as they go. Each job is pinned to the
investigation that was active when it started (X-Investigation-ID), so
switching investigations mid-job can't misfile results.
"""
import asyncio
import json
import logging
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Optional

import httpx

from services.investigation_service import summarize
from services.module_registry import MODULES_BY_ID, Module
from utils import debug_log

logger = logging.getLogger(__name__)

MAX_JOBS_KEPT = 1500       # a pasted list's lookups are all listed until they are done
MAX_RUNNING = 4
RESULT_ID_HEADER = "x-investigation-result-id"


@dataclass
class Job:
    id: str
    module_id: str
    module_name: str
    entity_type: str
    value: str
    investigation_id: str
    parent_result_id: Optional[str] = None
    status: str = "queued"          # queued / running / done / failed / cancelled
    progress: dict[str, Any] = field(default_factory=dict)
    summary: Optional[str] = None
    result_id: Optional[str] = None
    error: Optional[str] = None
    module_page: Optional[str] = None
    batch: Optional[str] = None     # started together: a pasted list, a recipe
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    started_at: Optional[str] = None
    finished_at: Optional[str] = None

    def public(self) -> dict[str, Any]:
        return asdict(self)


class JobManager:
    def __init__(self):
        self.jobs: OrderedDict[str, Job] = OrderedDict()
        self._tasks: dict[str, asyncio.Task] = {}
        self._global: Optional[asyncio.Semaphore] = None
        self._per_module: dict[str, asyncio.Semaphore] = {}

    def _sem(self, module: Module) -> asyncio.Semaphore:
        if module.id not in self._per_module:
            self._per_module[module.id] = asyncio.Semaphore(module.concurrency)
        return self._per_module[module.id]

    def submit(self, module_id: str, entity_type: str, value: str, investigation_id: str,
               base_url: str, auth_cookie: str, parent_result_id: Optional[str] = None,
               rerun_of: Optional[str] = None, batch: Optional[str] = None,
               transport: Optional[httpx.AsyncBaseTransport] = None) -> Job:
        module = MODULES_BY_ID.get(module_id)
        if module is None:
            raise ValueError(f"Unknown module {module_id}")
        if entity_type not in module.accepts:
            raise ValueError(f"{module.name} can't look up a {entity_type}")
        if self._global is None:
            self._global = asyncio.Semaphore(MAX_RUNNING)

        job = Job(id=uuid.uuid4().hex[:12], module_id=module.id, module_name=module.name,
                  entity_type=entity_type, value=value, investigation_id=investigation_id,
                  parent_result_id=parent_result_id, module_page=module.page, batch=batch)
        self._keep(job)
        debug_log.searched(value)
        self._tasks[job.id] = asyncio.create_task(self._run(job, module, base_url, auth_cookie, rerun_of, transport))
        return job

    def _keep(self, job: Job) -> None:
        self.jobs[job.id] = job
        while len(self.jobs) > MAX_JOBS_KEPT:
            oldest_id, oldest = next(iter(self.jobs.items()))
            if oldest.status in ("queued", "running"):
                break
            self.jobs.pop(oldest_id)

    @asynccontextmanager
    async def tracked(self, module_id: str, entity_type: str, value: str, investigation_id: str,
                      parent_result_id: Optional[str] = None):
        """A lookup the server starts itself (share links found in a result), listed with the
        others and cancellable the same way: the body sets ``summary`` and ``result_id``."""
        module = MODULES_BY_ID[module_id]
        job = Job(id=uuid.uuid4().hex[:12], module_id=module.id, module_name=module.name,
                  entity_type=entity_type, value=value, investigation_id=investigation_id,
                  parent_result_id=parent_result_id, module_page=module.page, status="running",
                  started_at=datetime.now().isoformat())
        self._keep(job)
        task = asyncio.current_task()
        if task is not None:
            self._tasks[job.id] = task
        try:
            yield job
            job.status = "done"
        except asyncio.CancelledError:
            job.status = "cancelled"
            raise
        except Exception as e:
            job.status = "failed"
            job.error = str(e) or type(e).__name__
            raise
        finally:
            job.finished_at = datetime.now().isoformat()
            self._tasks.pop(job.id, None)

    async def wait(self, job_id: str) -> Optional[Job]:
        """The job once it is finished, however it ended."""
        task = self._tasks.get(job_id)
        if task is not None:
            await asyncio.wait({task})
        return self.jobs.get(job_id)

    def list(self, investigation_id: Optional[str] = None, limit: int = 50, batch: Optional[str] = None) -> list[dict[str, Any]]:
        jobs = [j for j in reversed(self.jobs.values()) if (not investigation_id or j.investigation_id == investigation_id)
                and (not batch or j.batch == batch)]
        return [j.public() for j in jobs[:limit]]

    def get(self, job_id: str) -> Optional[Job]:
        return self.jobs.get(job_id)

    def cancel(self, job_id: str) -> bool:
        task = self._tasks.get(job_id)
        job = self.jobs.get(job_id)
        if not task or not job or job.status not in ("queued", "running"):
            return False
        task.cancel()
        return True

    async def _run(self, job: Job, module: Module, base_url: str, auth_cookie: str,
                   rerun_of: Optional[str] = None, transport: Optional[httpx.AsyncBaseTransport] = None) -> None:
        spec = module.accepts[job.entity_type]
        request_args = spec.build(job.value)
        headers = {"X-Investigation-ID": job.investigation_id}
        if job.parent_result_id:
            headers["X-Parent-Result-ID"] = job.parent_result_id
        elif rerun_of:
            headers["X-Rerun-Of"] = rerun_of
        global_sem = self._global or asyncio.Semaphore(MAX_RUNNING)  # created in submit()
        try:
            async with global_sem, self._sem(module):
                job.status = "running"
                job.started_at = datetime.now().isoformat()
                async with httpx.AsyncClient(base_url=base_url, cookies={"access_token": auth_cookie},
                                             transport=transport, timeout=httpx.Timeout(30, read=None)) as client:
                    if spec.stream:
                        await self._run_stream(client, job, spec.method, spec.path, headers, request_args)
                    else:
                        response = await client.request(spec.method, spec.path, headers=headers, **request_args)
                        self._finish(job, response, self._json(response))
        except asyncio.CancelledError:
            job.status = "cancelled"
            job.error = "Cancelled - partial results (if any) were saved"
        except httpx.HTTPError as e:
            job.status = "failed"
            job.error = f"Request failed: {e}"
        except Exception as e:  # never let a job crash silently
            logger.exception("Job %s failed", job.id)
            job.status = "failed"
            job.error = str(e) or type(e).__name__
        finally:
            job.finished_at = datetime.now().isoformat()
            self._tasks.pop(job.id, None)

    @staticmethod
    def _json(response: httpx.Response) -> Any:
        try:
            return response.json()
        except ValueError:
            return None

    def _finish(self, job: Job, response: httpx.Response, payload: Any) -> None:
        job.result_id = response.headers.get(RESULT_ID_HEADER) or job.result_id
        if response.status_code >= 400:
            detail = payload.get("detail") or payload.get("message") if isinstance(payload, dict) else None
            if isinstance(detail, list):
                detail = ", ".join(str(d.get("msg", d)) for d in detail)
            job.status = "failed"
            job.error = str(detail or f"HTTP {response.status_code}")
            return
        job.status = "done"
        job.summary = summarize(payload)

    async def _run_stream(self, client, job: Job, method, path, headers, request_args) -> None:
        found = checked = 0
        last_event: Any = None
        plugin_error = None
        notice = None   # what the VK bot said instead of data (limits, not found)
        async with client.stream(method, path, headers=headers, **request_args) as response:
            job.result_id = response.headers.get(RESULT_ID_HEADER)
            if response.status_code >= 400:
                await response.aread()
                self._finish(job, response, self._json(response))
                return
            async for line in response.aiter_lines():
                line = line.strip()
                if line.startswith("data:"):
                    line = line[5:].strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                last_event = event
                # plugin events are {"event": ...} ("type" there is the looked-up identifier's type)
                kind = None if "event" in event else event.get("event_type") or event.get("type")
                data = event.get("data") if isinstance(event.get("data"), dict) else event
                if kind == "search_started":
                    job.progress["total"] = data.get("total_sites")
                elif kind == "site_result":
                    checked += 1
                    found += data.get("status") == "found"
                    job.progress.update(done=checked, found=found)
                    if (data.get("progress") or {}).get("total"):   # grows as clues are followed
                        job.progress["total"] = data["progress"]["total"]
                elif kind == "domain":
                    job.progress.update(done=data.get("done"), total=data.get("total"))
                elif kind == "search_completed":
                    job.progress.update(done=data.get("total_checked", checked))
                elif event.get("event") in ("item", "entry", "module"):   # plugins, VK history, OSINT Industries
                    found += 1
                    job.progress.update(found=found)
                elif event.get("event") == "notice":
                    notice = notice or event.get("text")
                elif event.get("event") == "error":
                    plugin_error = event.get("detail")
        if plugin_error:
            job.status = "failed"
            job.error = f"{plugin_error} (partial results, if any, were saved)" if found else plugin_error
            return
        if last_event and last_event.get("event") == "done" and "modules" in last_event:   # OSINT Industries
            job.status = "done"
            job.summary = (f"{found} site{'' if found == 1 else 's'} with an account or record" if found
                           else "Nothing found")
            if last_event.get("completed") is False:
                job.summary += " (stopped early)"
            return
        if last_event and last_event.get("event") == "done" and "count" in last_event:
            job.status = "done"
            job.summary = f"{found} result{'' if found == 1 else 's'}" if found else (
                last_event.get("note") or (notice or "")[:120] or "Nothing found")
            if last_event.get("complete") is False:
                job.summary += " (the bot didn't finish in time)"
            return
        job.status = "done"
        if found or checked:
            job.summary = f"{found} found / {checked} checked"
            followed = len(((last_event or {}).get("data") or {}).get("followed") or [])
            if followed:
                job.summary += f" · {followed} username{'' if followed == 1 else 's'} followed"
        else:
            job.summary = summarize(last_event)


job_manager = JobManager()
