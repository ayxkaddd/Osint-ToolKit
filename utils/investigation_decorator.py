# utils/investigation_decorator.py
"""``@save_investigation`` - record a route's output in the active investigation.

Usage::

    @router.get("/search")
    @save_investigation(service_name="ns", method_name="lookup_ns")
    async def search(...): ...

* Plain results (dicts, lists, Pydantic models, JSONResponse) are saved after the
  handler returns. ``store=`` can shrink the result before it is written.
* Streaming responses (SSE / NDJSON) are *teed*: every chunk reaches the client
  immediately and a copy is collected; when the stream finishes (or the client
  disconnects - saved as ``partial``) the copy is parsed into events and
  ``stream_reducer=`` turns them into the stored result.
* The investigation is taken from an ``investigation_id`` query param / form
  field / ``X-Investigation-ID`` header when it names an existing investigation,
  otherwise the current investigation. Nothing is saved when there is none.
* ``parent_result_id`` (query param or ``X-Parent-Result-ID`` header) attaches
  the result to an earlier one, so follow-up lookups stay grouped.
* A retry goes into the result it retried instead of making another one
  (services/investigations/retries.py): ``retry_of`` (query param) when only what
  couldn't tell is asked again, ``X-Rerun-Of`` (header) when a failed background
  lookup is run again from the start. With a parent, the parent rules apply instead.
* An EventSource can't read headers: with ``retryable=True`` the stream starts with a
  named event, ``saved_result`` ({result_id, investigation_id}), which ``onmessage``
  doesn't get, so the page can name the result to retry.
* ``service_name`` may be a function of the route's arguments (plugins save under
  their own id).
* The response carries ``X-Investigation-Result-ID`` so the client can group
  later follow-ups under this result.
* While a stream is being recorded, ``live_result()`` returns what has arrived
  so far (reduced like the saved result), so a lookup running in the background
  can be opened before it finishes.
"""
import asyncio
import dataclasses
import enum
import inspect
import json
import logging
import threading
import time
from datetime import datetime
from functools import wraps
from typing import Any, Optional, Union, get_origin
from collections.abc import Callable
from uuid import UUID

import anyio
import anyio.to_thread
from fastapi import UploadFile
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse

from services.investigation_service import _new_result_id, find_target, investigation_service
from services.investigations.custody import utc_now
from utils import debug_log
from utils.stream_reducers import parse_stream

logger = logging.getLogger(__name__)

RESULT_ID_HEADER = "X-Investigation-Result-ID"
_REQUEST_PARAM = "_investigation_request"
_RESPONSE_PARAM = "_investigation_response"
_SKIP_PARAMS = {"investigation_id", "parent_result_id", "request", "response", "background_tasks",
                _REQUEST_PARAM, _RESPONSE_PARAM}
_SECRET_PARAM_HINTS = ("password", "token", "secret", "api_key", "auth_key", "apikey")
# Keys stripped from stored *results* (API credentials echoed back by services)
_SECRET_RESULT_KEYS = {"api_key", "apikey", "apiKey", "access_token", "auth_token", "psw", "secret"}

# Streams being recorded: (investigation id, result id) -> chunks so far and how to reduce them
_LIVE: dict[tuple[str, str], dict[str, Any]] = {}
_LIVE_LOCK = threading.Lock()   # a retry handed to a stream that is just being saved
# A stream whose body never started is never finished: forget it after this long
_LIVE_MAX_AGE = 6 * 3600


def _to_serializable(obj: Any, strip_secrets: bool = False, removed: Optional[set] = None) -> Any:
    """Convert arbitrary objects (Pydantic models, datetimes, bytes, uploads) to JSON-safe data.
    ``removed`` gets the names of the fields ``strip_secrets`` left out."""
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, UploadFile):
        return {"filename": obj.filename, "content_type": obj.content_type}
    if isinstance(obj, enum.Enum):
        return _to_serializable(obj.value, strip_secrets, removed)
    if hasattr(obj, 'model_dump') and callable(obj.model_dump):
        return _to_serializable(obj.model_dump(mode="json"), strip_secrets, removed)
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return _to_serializable(dataclasses.asdict(obj), strip_secrets, removed)
    if hasattr(obj, 'dict') and callable(obj.dict) and not isinstance(obj, dict):
        return _to_serializable(obj.dict(), strip_secrets, removed)
    if isinstance(obj, dict):
        if strip_secrets and removed is not None:
            removed.update(str(k) for k in obj if str(k) in _SECRET_RESULT_KEYS)
        return {
            str(k): _to_serializable(v, strip_secrets, removed) for k, v in obj.items()
            if not (strip_secrets and str(k) in _SECRET_RESULT_KEYS)
        }
    if isinstance(obj, (list, tuple, set)):
        return [_to_serializable(item, strip_secrets, removed) for item in obj]
    if isinstance(obj, bytes):
        return f"<bytes: {len(obj)} bytes>"
    if hasattr(obj, 'isoformat') and callable(obj.isoformat):
        return obj.isoformat()
    return str(obj)


def _sanitize_params(args: tuple, kwargs: dict) -> dict:
    """Call parameters as stored with the result (secrets masked, plumbing dropped)."""
    save_kwargs = {}
    for k, v in kwargs.items():
        if k in _SKIP_PARAMS or isinstance(v, (Request, Response)):
            continue
        if any(hint in k.lower() for hint in _SECRET_PARAM_HINTS):
            save_kwargs[k] = "••••••••"
        else:
            save_kwargs[k] = _to_serializable(v)
    save_args = [_to_serializable(a) for a in args if not isinstance(a, (Request, Response))]
    return {"args": save_args, "kwargs": save_kwargs}


def _clean_id(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return None if text in ("", "null", "undefined", "None") else text


def _resolve_investigation(request: Optional[Request], kwargs: dict) -> Optional[UUID]:
    candidates = [kwargs.get("investigation_id")]
    if request is not None:
        candidates += [request.query_params.get("investigation_id"), request.headers.get("X-Investigation-ID")]
    for candidate in candidates:
        candidate = _clean_id(candidate)
        if not candidate:
            continue
        try:
            inv_id = UUID(candidate)
        except ValueError:
            continue
        if investigation_service.get_investigation_info(inv_id):
            return inv_id
    # A stale/invalid id from the client must not silently disable saving
    return investigation_service.get_current_investigation()


def _resolve_parent(request: Optional[Request], kwargs: dict) -> Optional[str]:
    parent = _clean_id(kwargs.get("parent_result_id"))
    if not parent and request is not None:
        parent = _clean_id(request.query_params.get("parent_result_id") or request.headers.get("X-Parent-Result-ID"))
    return parent


def _resolve_retry(request: Optional[Request], inv_id, parent_id: Optional[str]) -> tuple[Optional[str], bool]:
    """(the result this lookup is a retry of, whether all of it is run again)."""
    if request is None or parent_id or inv_id is None:
        return None, False
    retry_of = _clean_id(request.query_params.get("retry_of"))
    whole = not retry_of
    retry_of = retry_of or _clean_id(request.headers.get("X-Rerun-Of"))
    if not retry_of:
        return None, False
    known = (str(inv_id), retry_of) in _LIVE or investigation_service.get_result(inv_id, retry_of) is not None
    return (retry_of, whole) if known else (None, False)


def _response_payload(result: Any) -> Any:
    if isinstance(result, Response):
        body = getattr(result, "body", b"") or b""
        try:
            return json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return body.decode("utf-8", errors="replace")
    return _to_serializable(result)


def _save(inv_id, service_name, method_name, parameters, stored, result_id, parent_id, partial=False,
          retry: tuple[Optional[str], bool] = (None, False), collection: Optional[dict[str, Any]] = None) -> Optional[str]:
    try:
        removed: set[str] = set()
        result = _to_serializable(stored, strip_secrets=True, removed=removed)
        # kept with the original: when, what shortened the answer, which fields were left out
        collection = {**(collection or {}), **({"fields_removed": sorted(removed)} if removed else {})}
        collection.setdefault("finished_at", utc_now())
        retry_of, whole = retry
        if retry_of:
            again = {"service_name": service_name, "method_name": method_name, "parameters": parameters,
                     "result": result, "partial": partial, "whole": whole, "collection": collection}
            with _LIVE_LOCK:
                live = _LIVE.get((str(inv_id), retry_of))
                if live is not None:   # its search still runs: added once that is saved
                    live["retries"].append((again, result_id))
                    return retry_of
            saved = investigation_service.save_retry(inv_id, retry_of, **again, original_id=result_id)
            if saved:
                return saved
        return investigation_service.save_investigation_result(
            investigation_id=inv_id,
            service_name=service_name,
            method_name=method_name,
            parameters=parameters,
            result=result,
            result_id=result_id,
            parent_result_id=parent_id,
            partial=partial,
            collection=collection,
        )
    except Exception:
        logger.exception("Failed to save investigation result for %s.%s", service_name, method_name)
        return None


def _finish_live(live_key: tuple[str, str], inv_id) -> None:
    """The stream is saved: forget it, and add the retries that finished before it did."""
    with _LIVE_LOCK:
        live = _LIVE.pop(live_key, None)
    for again, result_id in (live or {}).get("retries", []):
        _save(inv_id, again["service_name"], again["method_name"], again["parameters"], again["result"],
              result_id, None, partial=again["partial"], retry=(live_key[1], again["whole"]),
              collection=again["collection"])


def _no_answer(inv_id, service_name, method_name, parameters, why: str) -> None:
    """Note in the case's log a lookup that left no result. Never the error's own words:
    they can hold a key."""
    if inv_id is None:
        return
    try:
        investigation_service.log_no_answer(inv_id, service_name, method_name, find_target(parameters), why)
    except Exception:
        logger.exception("A lookup without an answer couldn't be logged")


def _why(error: BaseException) -> str:
    return f"HTTP {error.status_code}" if isinstance(error, HTTPException) else f"failed: {type(error).__name__}"


def live_result(investigation_id, result_id: str) -> Optional[dict[str, Any]]:
    """A result that is still streaming, as a record like a saved one with
    ``running: True`` and the result reduced from the events so far; None if
    there is no such stream."""
    live = _LIVE.get((str(investigation_id), str(result_id)))
    if live is None:
        return None
    text = b"".join(list(live["chunks"])).decode("utf-8", errors="replace")
    events = parse_stream(text, live["media_type"])
    if not isinstance(events, list):
        events = [events]
    try:
        result = live["reducer"](events) if live["reducer"] else events
    except Exception:
        logger.exception("Could not reduce the stream of %s so far", result_id)
        result = None
    return {**live["record"], "result": _to_serializable(result, strip_secrets=True)}


def _tee_stream(response: StreamingResponse, on_complete: Callable[[str, bool], None],
                chunks: Optional[list] = None, first: Optional[str] = None) -> None:
    """Pass every chunk through to the client while keeping a copy for saving
    (in ``chunks`` when given, so live_result can read it meanwhile). ``first`` is sent
    before the stream and not kept."""
    original = response.body_iterator
    chunks = [] if chunks is None else chunks

    async def tee():
        completed = False
        try:
            if first:
                yield first
            async for chunk in original:
                chunks.append(chunk if isinstance(chunk, (bytes, bytearray)) else str(chunk).encode("utf-8"))
                yield chunk
            completed = True
        finally:
            # Shielded: when the client went away, anyio keeps re-raising cancellation
            # inside the cancelled scope, and the stream must still be stopped and saved
            with anyio.CancelScope(shield=True):
                if not completed and hasattr(original, "aclose"):
                    try:
                        await original.aclose()   # stop the producer
                    except Exception:
                        pass
                try:
                    # In a worker thread: saving a large result takes a while (entities,
                    # cards), and the event loop serves every other request meanwhile
                    await anyio.to_thread.run_sync(
                        on_complete, b"".join(chunks).decode("utf-8", errors="replace"), completed)
                except Exception:
                    logger.exception("Failed to save streamed investigation result")

    response.body_iterator = tee()


def save_investigation(
    service_name: Union[str, Callable[[dict], str]],
    method_name: Optional[str] = None,
    store: Optional[Callable[[Any], Any]] = None,
    stream_reducer: Optional[Callable[[list], Any]] = None,
    skip_if: Optional[Callable[[Any], bool]] = None,
    retryable: bool = False,
):
    """Save the decorated route's output to the active investigation (see module doc).

    ``skip_if(result)`` returning True suppresses saving (e.g. empty lookups); for
    streams it gets the reduced result. ``retryable``: the page can retry a part of
    the lookup (see module doc); needs a merger in services/investigations/retries.py.
    """

    def decorator(func: Callable) -> Callable:
        used_method_name = method_name or func.__name__
        signature = inspect.signature(func)

        # Inject Request/Response so headers & query params are readable even
        # when the route itself doesn't declare them. FastAPI fills only one
        # Response parameter per endpoint, so reuse the route's own if it has one.
        def own_param(cls):
            # get_origin: on Python 3.10 list[str] passes isinstance(.., type), but
            # issubclass() refuses it - that stopped the app from starting
            return next((name for name, p in signature.parameters.items()
                         if isinstance(p.annotation, type) and get_origin(p.annotation) is None
                         and issubclass(p.annotation, cls)), None)

        own_request = own_param(Request)
        own_response = own_param(Response)
        extra = []
        if not own_request:
            extra.append(inspect.Parameter(_REQUEST_PARAM, inspect.Parameter.KEYWORD_ONLY, annotation=Request))
        if not own_response:
            extra.append(inspect.Parameter(_RESPONSE_PARAM, inspect.Parameter.KEYWORD_ONLY, annotation=Response))
        params = list(signature.parameters.values())
        var_kw = [p for p in params if p.kind == inspect.Parameter.VAR_KEYWORD]
        params = [p for p in params if p.kind != inspect.Parameter.VAR_KEYWORD] + extra + var_kw
        new_signature = signature.replace(parameters=params)

        def before(kwargs):
            request = kwargs.get(own_request) if own_request else kwargs.pop(_REQUEST_PARAM, None)
            response = kwargs.get(own_response) if own_response else kwargs.pop(_RESPONSE_PARAM, None)
            debug_log.searched(kwargs)
            return request, response

        shortened = getattr(stream_reducer or store, "__name__", None)

        def named(kwargs):
            return service_name(kwargs) if callable(service_name) else service_name

        def finish(result, request, response, args, kwargs, inv_id, parent_id, started):
            """Save (or arrange saving of) the result; returns the value to send, and what is
            to be saved or (a string) why there is nothing to save."""
            parameters = _sanitize_params(args, kwargs)
            service = named(kwargs)
            collection = {"started_at": started, **({"shortened_by": shortened} if shortened else {})}
            result_id = _new_result_id()
            retry = _resolve_retry(request, inv_id, parent_id)
            header_id = parent_id or retry[0] or result_id

            if isinstance(result, StreamingResponse):
                media_type = result.media_type or result.headers.get("content-type")
                chunks: list = []
                live_key = (str(inv_id), result_id)
                # a follow-up or a retry is opened through the result it belongs to
                if not parent_id and not retry[0]:
                    now = time.time()
                    for key in [k for k, v in _LIVE.items() if now - v["started"] > _LIVE_MAX_AGE]:
                        _LIVE.pop(key, None)
                    _LIVE[live_key] = {"chunks": chunks, "media_type": media_type, "reducer": stream_reducer,
                                       "retries": [], "started": now, "record": {
                                           "result_id": result_id, "investigation_id": str(inv_id),
                                           "service_name": service, "method_name": used_method_name,
                                           "parameters": parameters, "partial": True, "running": True,
                                           "children": [], "timestamp": datetime.now().isoformat()}}

                def on_complete(text: str, completed: bool):
                    try:
                        events = parse_stream(text, media_type)
                        if not isinstance(events, list):
                            events = [events]
                        stored = stream_reducer(events) if stream_reducer else events
                        if skip_if is not None and skip_if(stored):
                            _no_answer(inv_id, service, used_method_name, parameters,
                                       "nothing found" if completed else "stopped before an answer")
                            return
                        _save(inv_id, service, used_method_name, parameters, stored,
                              result_id, parent_id, partial=not completed, retry=retry, collection=collection)
                    finally:
                        # Saved first, so the result never seems to vanish in between
                        _finish_live(live_key, inv_id)

                first = json.dumps({"event_type": "saved_result",
                                    "data": {"result_id": header_id, "investigation_id": str(inv_id)}})
                _tee_stream(result, on_complete, chunks,
                            f"event: saved_result\ndata: {first}\n\n" if retryable else None)
                result.headers[RESULT_ID_HEADER] = header_id
                return result, None

            payload = _response_payload(result)
            if isinstance(result, Response) and result.status_code >= 400:
                return result, f"HTTP {result.status_code}"  # don't record failed lookups
            stored = store(payload) if store else payload
            if skip_if is not None and skip_if(stored):
                return result, "nothing found"
            return result, (service, parameters, stored, result_id, parent_id, retry, collection)

        @wraps(func)
        async def async_wrapper(*args, **kwargs):
            request, response = before(kwargs)
            inv_id = _resolve_investigation(request, kwargs)
            parent_id = _resolve_parent(request, kwargs)

            started = utc_now()
            try:
                result = await func(*args, **kwargs)
            except Exception as e:
                await asyncio.to_thread(_no_answer, inv_id, named(kwargs), used_method_name, _sanitize_params(args, kwargs), _why(e))
                raise
            if inv_id is None:
                return result

            result, pending = finish(result, request, response, args, kwargs, inv_id, parent_id, started)
            if isinstance(pending, str):
                await asyncio.to_thread(_no_answer, inv_id, named(kwargs), used_method_name, _sanitize_params(args, kwargs), pending)
            elif pending:
                service, parameters, stored, result_id, parent_id, retry, collection = pending
                saved_id = await asyncio.to_thread(
                    _save, inv_id, service, used_method_name, parameters, stored, result_id, parent_id, retry=retry,
                    collection=collection
                )
                if saved_id:
                    target = result if isinstance(result, Response) else response
                    if target is not None:
                        target.headers[RESULT_ID_HEADER] = saved_id
            return result

        @wraps(func)
        def sync_wrapper(*args, **kwargs):
            request, response = before(kwargs)
            inv_id = _resolve_investigation(request, kwargs)
            parent_id = _resolve_parent(request, kwargs)

            started = utc_now()
            try:
                result = func(*args, **kwargs)
            except Exception as e:
                _no_answer(inv_id, named(kwargs), used_method_name, _sanitize_params(args, kwargs), _why(e))
                raise
            if inv_id is None:
                return result

            result, pending = finish(result, request, response, args, kwargs, inv_id, parent_id, started)
            if isinstance(pending, str):
                _no_answer(inv_id, named(kwargs), used_method_name, _sanitize_params(args, kwargs), pending)
            elif pending:
                service, parameters, stored, result_id, parent_id, retry, collection = pending
                saved_id = _save(inv_id, service, used_method_name, parameters, stored, result_id, parent_id,
                                 retry=retry, collection=collection)
                if saved_id:
                    target = result if isinstance(result, Response) else response
                    if target is not None:
                        target.headers[RESULT_ID_HEADER] = saved_id
            return result

        wrapper = async_wrapper if inspect.iscoroutinefunction(func) else sync_wrapper
        wrapper.__signature__ = new_signature
        return wrapper

    return decorator
