"""Thread-safe Stateful Live Session Manager for OpenMath Studio (REST, WebSocket, SSE, MCP).

Allows live bidirectional synchronization between an open Studio browser/desktop tab,
REST API callers, and MCP clients over WebSocket (`/api/sessions/{id}/ws`) and
Server-Sent Events (`/api/sessions/{id}/events`).
"""

from __future__ import annotations

import asyncio
import copy
import datetime as _dt
import json
import os
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from openmath.batch import apply_inputs
from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet

_MAX_HISTORY = 50
_MAX_SESSIONS = 256
_MAX_SESSION_TTL_SEC = 3600.0
_MAX_TOTAL_MEMORY_BYTES = 128 * 1024 * 1024
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _effective_max_sessions() -> int:
    raw = os.environ.get("OPENMATH_MAX_SESSIONS", "").strip()
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    return _MAX_SESSIONS


def _effective_session_ttl_sec() -> float:
    raw = os.environ.get("OPENMATH_SESSION_TTL_SEC", "").strip()
    if raw:
        try:
            return max(0.01, float(raw))
        except ValueError:
            pass
    return _MAX_SESSION_TTL_SEC


def _effective_max_memory_bytes() -> int:
    raw = os.environ.get("OPENMATH_MAX_SESSIONS_MEMORY_BYTES", "").strip()
    if raw:
        try:
            return max(1024 * 1024, int(raw))
        except ValueError:
            pass
    return _MAX_TOTAL_MEMORY_BYTES


class SessionVersionConflictError(ValueError):
    """Raised when an optimistic-concurrency `expected_version` does not match the current session version."""

    def __init__(self, session_id: str, expected_version: int, current_version: int) -> None:
        self.session_id = session_id
        self.expected_version = expected_version
        self.current_version = current_version
        super().__init__(
            f"Version conflict for session '{session_id}': expected v{expected_version}, current is v{current_version}."
        )


class SessionAlreadyExistsError(ValueError):
    """Raised when `create_session` is called with an already active `session_id` (prevents version reset)."""

    def __init__(self, session_id: str, current_version: int) -> None:
        self.session_id = session_id
        self.current_version = current_version
        super().__init__(
            f"Session '{session_id}' already exists (current v{current_version}); refusing to overwrite and reset version."
        )


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _estimate_ws_bytes(ws: Worksheet) -> int:
    try:
        return len(json.dumps(ws.model_dump(mode="json"), ensure_ascii=False).encode("utf-8"))
    except Exception:
        return max(1024, len(ws.regions) * 1024)


def _is_global_scope_region(r: Region) -> bool:
    """Return True if mutating or moving `r` can affect regions positioned ABOVE `r`."""
    if r.operator == "global_define":
        return True
    expr = (r.expression or "").strip()
    return bool(re.match(r"^ORIGIN\s*:=", expr))


def _invalidate_stale_results(ws: Worksheet, from_region_id: str | None = None) -> None:
    """Clear stale cached results when a worksheet is mutated with `evaluate=False`."""
    ordered = ws.sorted_regions()
    if from_region_id is None:
        for r in ordered:
            r.result = None
        return
    clearing = False
    for r in ordered:
        if r.id == from_region_id:
            clearing = True
        if clearing:
            r.result = None
    if not clearing:
        # Region was deleted or not found — invalidate conservatively
        for r in ordered:
            r.result = None


class SessionSummary(BaseModel):
    """Compact summary of an active live worksheet session."""

    session_id: str
    title: str
    version: int
    stale: bool = False
    regions_count: int
    created_at: str
    updated_at: str
    subscribers: int = 0


class SessionSnapshot(BaseModel):
    """Full live session state returned by REST and MCP endpoints."""

    session_id: str
    version: int
    stale: bool = False
    created_at: str
    updated_at: str
    can_undo: bool = False
    can_redo: bool = False
    worksheet: Worksheet


@dataclass
class _Subscriber:
    queue: asyncio.Queue[dict[str, Any]]
    loop: asyncio.AbstractEventLoop | None = None


@dataclass
class _SessionEntry:
    session_id: str
    worksheet: Worksheet
    version: int = 1
    stale: bool = False
    created_at: str = field(default_factory=_utc_now_iso)
    updated_at: str = field(default_factory=_utc_now_iso)
    last_access_mono: float = field(default_factory=time.monotonic)
    approx_bytes: int = 0
    undo_stack: list[Worksheet] = field(default_factory=list)
    redo_stack: list[Worksheet] = field(default_factory=list)
    subscribers: list[_Subscriber] = field(default_factory=list)
    lock: threading.RLock = field(default_factory=threading.RLock)


class SessionManager:
    """In-memory thread-safe registry of live OpenMath Studio sessions with pub/sub fan-out."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, _SessionEntry] = {}

    def _get_entry(self, session_id: str) -> _SessionEntry:
        with self._lock:
            self._evict_expired_locked()
            entry = self._sessions.get(session_id)
            if entry is None:
                raise KeyError(f"Session '{session_id}' not found.")
            entry.last_access_mono = time.monotonic()
            return entry

    def _evict_expired_locked(self, protect_sid: str = "") -> None:
        now_m = time.monotonic()
        ttl_sec = _effective_session_ttl_sec()
        expired = [
            sid
            for sid, e in self._sessions.items()
            if sid != protect_sid and not e.subscribers and (now_m - e.last_access_mono) > ttl_sec
        ]
        for sid in expired:
            self._sessions.pop(sid, None)

    def _check_expected_version(self, entry: _SessionEntry, expected_version: int | None) -> None:
        if expected_version is not None and entry.version != expected_version:
            raise SessionVersionConflictError(entry.session_id, expected_version, entry.version)

    def _evict_expired_and_over_budget_locked(self, protect_sid: str = "") -> None:
        self._evict_expired_locked(protect_sid=protect_sid)
        max_sessions = _effective_max_sessions()
        max_mem = _effective_max_memory_bytes()
        while len(self._sessions) >= max_sessions:
            evict_id = next(
                (k for k, e in sorted(self._sessions.items(), key=lambda kv: kv[1].last_access_mono) if k != protect_sid and not e.subscribers),
                None,
            )
            if evict_id is None:
                evict_id = next((k for k in self._sessions if k != protect_sid), None)
            if evict_id is None:
                break
            self._sessions.pop(evict_id, None)
        total_bytes = sum(e.approx_bytes for e in self._sessions.values())
        while total_bytes > max_mem and len(self._sessions) > 1:
            victim = next(
                (k for k, e in sorted(self._sessions.items(), key=lambda kv: kv[1].last_access_mono) if k != protect_sid and not e.subscribers),
                None,
            )
            if victim is None:
                break
            rem = self._sessions.pop(victim, None)
            if rem is not None:
                total_bytes -= rem.approx_bytes

    def _to_snapshot(self, entry: _SessionEntry) -> SessionSnapshot:
        return SessionSnapshot(
            session_id=entry.session_id,
            version=entry.version,
            stale=entry.stale,
            created_at=entry.created_at,
            updated_at=entry.updated_at,
            can_undo=bool(entry.undo_stack),
            can_redo=bool(entry.redo_stack),
            worksheet=copy.deepcopy(entry.worksheet),
        )

    def _to_summary(self, entry: _SessionEntry) -> SessionSummary:
        return SessionSummary(
            session_id=entry.session_id,
            title=entry.worksheet.title,
            version=entry.version,
            stale=entry.stale,
            regions_count=len(entry.worksheet.regions),
            created_at=entry.created_at,
            updated_at=entry.updated_at,
            subscribers=len(entry.subscribers),
        )

    def _broadcast(self, entry: _SessionEntry, event_type: str, extra: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {
            "type": event_type,
            "session_id": entry.session_id,
            "version": entry.version,
            "stale": entry.stale,
            "updated_at": entry.updated_at,
            "worksheet": entry.worksheet.model_dump(mode="json"),
        }
        if extra:
            payload.update(extra)

        dead: list[_Subscriber] = []
        for sub in list(entry.subscribers):
            try:
                if sub.loop is not None and not sub.loop.is_closed():
                    sub.loop.call_soon_threadsafe(self._enqueue_nowait, sub.queue, payload)
                else:
                    self._enqueue_nowait(sub.queue, payload)
            except Exception:
                dead.append(sub)
        for sub in dead:
            if sub in entry.subscribers:
                entry.subscribers.remove(sub)

    @staticmethod
    def _enqueue_nowait(q: asyncio.Queue[dict[str, Any]], item: dict[str, Any]) -> None:
        try:
            q.put_nowait(item)
        except asyncio.QueueFull:
            try:
                q.get_nowait()
                q.put_nowait(item)
            except Exception:
                pass

    def _push_undo(self, entry: _SessionEntry) -> None:
        entry.undo_stack.append(copy.deepcopy(entry.worksheet))
        if len(entry.undo_stack) > _MAX_HISTORY:
            entry.undo_stack.pop(0)
        entry.redo_stack.clear()

    def create_session(
        self,
        *,
        worksheet: Worksheet | None = None,
        title: str = "Live Engineering Session",
        session_id: str | None = None,
        evaluate: bool = True,
    ) -> SessionSnapshot:
        raw_sid = (session_id or "").strip()
        if raw_sid:
            if not _SESSION_ID_RE.match(raw_sid):
                raise ValueError(
                    "Invalid session_id: must be 1..64 characters of [A-Za-z0-9_-] with no path separators."
                )
            sid = raw_sid
        else:
            sid = f"s_{uuid.uuid4().hex[:12]}"
        ws = copy.deepcopy(worksheet) if worksheet is not None else Worksheet(title=title)
        stale = False
        if evaluate and ws.regions:
            ws = evaluate_worksheet(ws)
        elif not evaluate and ws.regions:
            stale = any(r.kind in ("math", "solve", "program", "plot", "table", "control") for r in ws.regions)
            if stale:
                _invalidate_stale_results(ws)
        approx = _estimate_ws_bytes(ws)
        with self._lock:
            self._evict_expired_and_over_budget_locked(protect_sid=sid)
            existing = self._sessions.get(sid)
            if existing is not None:
                raise SessionAlreadyExistsError(sid, existing.version)
            now = _utc_now_iso()
            entry = _SessionEntry(
                session_id=sid,
                worksheet=ws,
                version=1,
                stale=stale,
                created_at=now,
                updated_at=now,
                last_access_mono=time.monotonic(),
                approx_bytes=approx,
            )
            self._sessions[sid] = entry
            return self._to_snapshot(entry)

    def list_sessions(self) -> list[SessionSummary]:
        with self._lock:
            self._evict_expired_locked()
            entries = list(self._sessions.values())
        return [self._to_summary(e) for e in entries]

    def get_session(self, session_id: str) -> SessionSnapshot:
        entry = self._get_entry(session_id)
        with entry.lock:
            return self._to_snapshot(entry)

    def delete_session(self, session_id: str) -> bool:
        with self._lock:
            entry = self._sessions.pop(session_id, None)
        if entry is None:
            return False
        with entry.lock:
            self._broadcast(entry, "session_deleted")
            entry.subscribers.clear()
        return True

    def replace_worksheet(
        self,
        session_id: str,
        worksheet: Worksheet,
        *,
        evaluate: bool = True,
        expected_version: int | None = None,
        source: str = "api",
    ) -> SessionSnapshot:
        entry = self._get_entry(session_id)
        with entry.lock:
            self._check_expected_version(entry, expected_version)
            ws_next = copy.deepcopy(worksheet)
            stale = False
            if evaluate and ws_next.regions:
                ws_next = evaluate_worksheet(ws_next)
            elif not evaluate and ws_next.regions:
                stale = True
                old_ps = entry.worksheet.page_settings
                new_ps = ws_next.page_settings
                old_meta = entry.worksheet.metadata or {}
                new_meta = ws_next.metadata or {}
                eval_settings_changed = (
                    int(old_ps.origin or 0) != int(new_ps.origin or 0)
                    or int(old_ps.precision or 4) != int(new_ps.precision or 4)
                    or str(old_meta.get("unit_system") or "si").lower()
                    != str(new_meta.get("unit_system") or "si").lower()
                    or str(old_meta.get("source_format") or "") != str(new_meta.get("source_format") or "")
                )
                if eval_settings_changed:
                    # Global worksheet parameter changed (e.g. ORIGIN 0 -> 1): invalidate ALL cached results
                    _invalidate_stale_results(ws_next, from_region_id=None)
                else:
                    # Compare regions in Mathcad evaluation order AND reject tampered client-supplied results
                    old_sorted = entry.worksheet.sorted_regions()
                    new_sorted = ws_next.sorted_regions()
                    global_changed = False
                    old_globals = {
                        r.id: r.model_dump(exclude={"result"})
                        for r in old_sorted
                        if _is_global_scope_region(r)
                    }
                    new_globals = {
                        r.id: r.model_dump(exclude={"result"})
                        for r in new_sorted
                        if _is_global_scope_region(r)
                    }
                    if old_globals != new_globals:
                        global_changed = True
                    first_diff_id: str | None = None
                    min_len = min(len(old_sorted), len(new_sorted))
                    for idx_r in range(min_len):
                        prev_r = old_sorted[idx_r]
                        cur_r = new_sorted[idx_r]
                        if (
                            prev_r.id != cur_r.id
                            or prev_r.model_dump(exclude={"result"}) != cur_r.model_dump(exclude={"result"})
                            or (
                                cur_r.result is not None
                                and (
                                    prev_r.result is None
                                    or cur_r.result.model_dump() != prev_r.result.model_dump()
                                )
                            )
                            or (
                                cur_r.result is None
                                and prev_r.result is not None
                                and cur_r.kind in ("math", "solve", "program", "plot", "table", "control")
                            )
                        ):
                            first_diff_id = cur_r.id
                            break
                    if global_changed:
                        _invalidate_stale_results(ws_next, from_region_id=None)
                    elif first_diff_id is not None:
                        _invalidate_stale_results(ws_next, from_region_id=first_diff_id)
                    elif len(new_sorted) > len(old_sorted):
                        _invalidate_stale_results(ws_next, from_region_id=new_sorted[len(old_sorted)].id)
                    elif len(new_sorted) < len(old_sorted):
                        _invalidate_stale_results(ws_next, from_region_id=None)
                    else:
                        stale = entry.stale
            self._push_undo(entry)
            entry.worksheet = ws_next
            entry.stale = stale
            entry.version += 1
            entry.updated_at = _utc_now_iso()
            entry.last_access_mono = time.monotonic()
            entry.approx_bytes = _estimate_ws_bytes(ws_next)
            self._broadcast(entry, "worksheet_replaced", {"source": source})
            return self._to_snapshot(entry)

    def upsert_region(
        self,
        session_id: str,
        region: Region,
        *,
        evaluate: bool = True,
        expected_version: int | None = None,
        source: str = "api",
    ) -> SessionSnapshot:
        entry = self._get_entry(session_id)
        with entry.lock:
            self._check_expected_version(entry, expected_version)
            self._push_undo(entry)
            old_sorted_ids = [r.id for r in entry.worksheet.sorted_regions()]
            old_reg_obj = next((r for r in entry.worksheet.regions if r.id == region.id), None)
            ws_next = copy.deepcopy(entry.worksheet)
            replaced = False
            for idx, existing in enumerate(ws_next.regions):
                if existing.id == region.id:
                    ws_next.regions[idx] = copy.deepcopy(region)
                    replaced = True
                    break
            if not replaced:
                ws_next.regions.append(copy.deepcopy(region))
            if evaluate:
                ws_next = evaluate_worksheet(ws_next)
                entry.stale = False
            else:
                if _is_global_scope_region(region) or (old_reg_obj is not None and _is_global_scope_region(old_reg_obj)):
                    _invalidate_stale_results(ws_next, from_region_id=None)
                else:
                    new_sorted = ws_next.sorted_regions()
                    new_pos = next((i for i, r in enumerate(new_sorted) if r.id == region.id), 0)
                    old_pos = old_sorted_ids.index(region.id) if region.id in old_sorted_ids else new_pos
                    start_idx = min(old_pos, new_pos)
                    from_id = new_sorted[start_idx].id if (new_sorted and start_idx < len(new_sorted)) else None
                    _invalidate_stale_results(ws_next, from_region_id=from_id)
                entry.stale = True
            entry.worksheet = ws_next
            entry.version += 1
            entry.updated_at = _utc_now_iso()
            entry.last_access_mono = time.monotonic()
            entry.approx_bytes = _estimate_ws_bytes(ws_next)
            self._broadcast(
                entry,
                "region_upserted",
                {"region_id": region.id, "created": not replaced, "source": source},
            )
            return self._to_snapshot(entry)

    def patch_region(
        self,
        session_id: str,
        region_id: str,
        patch: dict[str, Any],
        *,
        evaluate: bool = True,
        expected_version: int | None = None,
        source: str = "api",
    ) -> SessionSnapshot:
        entry = self._get_entry(session_id)
        with entry.lock:
            self._check_expected_version(entry, expected_version)
            target = next((r for r in entry.worksheet.regions if r.id == region_id), None)
            if target is None:
                raise KeyError(f"Region '{region_id}' not found in session '{session_id}'.")
            merged_data = target.model_dump(mode="python")
            merged_data.update({k: v for k, v in patch.items() if k != "id"})
            updated_region = Region.model_validate(merged_data)
            return self.upsert_region(
                session_id,
                updated_region,
                evaluate=evaluate,
                expected_version=expected_version,
                source=source,
            )

    def delete_region(
        self,
        session_id: str,
        region_id: str,
        *,
        evaluate: bool = True,
        expected_version: int | None = None,
        source: str = "api",
    ) -> SessionSnapshot:
        entry = self._get_entry(session_id)
        with entry.lock:
            self._check_expected_version(entry, expected_version)
            if not any(r.id == region_id for r in entry.worksheet.regions):
                raise KeyError(f"Region '{region_id}' not found in session '{session_id}'.")
            self._push_undo(entry)
            ws_next = copy.deepcopy(entry.worksheet)
            ws_next.regions = [r for r in ws_next.regions if r.id != region_id]
            if evaluate and ws_next.regions:
                ws_next = evaluate_worksheet(ws_next)
                entry.stale = False
            elif not evaluate and ws_next.regions:
                _invalidate_stale_results(ws_next)
                entry.stale = True
            else:
                entry.stale = False
            entry.worksheet = ws_next
            entry.version += 1
            entry.updated_at = _utc_now_iso()
            entry.last_access_mono = time.monotonic()
            entry.approx_bytes = _estimate_ws_bytes(ws_next)
            self._broadcast(entry, "region_deleted", {"region_id": region_id, "source": source})
            return self._to_snapshot(entry)

    def evaluate_session(
        self,
        session_id: str,
        *,
        inputs: dict[str, Any] | None = None,
        expected_version: int | None = None,
        source: str = "api",
    ) -> SessionSnapshot:
        entry = self._get_entry(session_id)
        with entry.lock:
            self._check_expected_version(entry, expected_version)
            ws_work = copy.deepcopy(entry.worksheet)
            if inputs:
                self._push_undo(entry)
                ws_work = apply_inputs(ws_work, inputs)
            ws_eval = evaluate_worksheet(ws_work)
            entry.worksheet = ws_eval
            entry.stale = False
            entry.version += 1
            entry.updated_at = _utc_now_iso()
            entry.last_access_mono = time.monotonic()
            entry.approx_bytes = _estimate_ws_bytes(ws_eval)
            self._broadcast(entry, "evaluated", {"source": source})
            return self._to_snapshot(entry)

    def trigger_control(
        self,
        session_id: str,
        region_id: str,
        *,
        action: str = "change",
        value: Any = None,
        expected_version: int | None = None,
        source: str = "api",
    ) -> SessionSnapshot:
        from openmath.engine.controls import trigger_control as _trigger_control

        entry = self._get_entry(session_id)
        with entry.lock:
            self._check_expected_version(entry, expected_version)
            ws_next = copy.deepcopy(entry.worksheet)
            target = next((r for r in ws_next.regions if r.id == region_id), None)
            if target is None:
                raise KeyError(f"Region '{region_id}' not found in session '{session_id}'.")
            _trigger_control(target, action=action, value=value)
            self._push_undo(entry)
            ws_eval = evaluate_worksheet(ws_next)
            entry.worksheet = ws_eval
            entry.stale = False
            entry.version += 1
            entry.updated_at = _utc_now_iso()
            entry.last_access_mono = time.monotonic()
            entry.approx_bytes = _estimate_ws_bytes(ws_eval)
            self._broadcast(
                entry,
                "control_triggered",
                {"region_id": region_id, "action": action, "value": target.control_value, "source": source},
            )
            return self._to_snapshot(entry)

    def undo(self, session_id: str, *, evaluate: bool = True, expected_version: int | None = None) -> SessionSnapshot:
        entry = self._get_entry(session_id)
        with entry.lock:
            self._check_expected_version(entry, expected_version)
            if not entry.undo_stack:
                return self._to_snapshot(entry)
            entry.redo_stack.append(copy.deepcopy(entry.worksheet))
            ws_prev = entry.undo_stack.pop()
            if evaluate and ws_prev.regions:
                ws_prev = evaluate_worksheet(ws_prev)
                entry.stale = False
            elif not evaluate and ws_prev.regions:
                _invalidate_stale_results(ws_prev)
                entry.stale = True
            else:
                entry.stale = False
            entry.worksheet = ws_prev
            entry.version += 1
            entry.updated_at = _utc_now_iso()
            entry.last_access_mono = time.monotonic()
            entry.approx_bytes = _estimate_ws_bytes(ws_prev)
            self._broadcast(entry, "undo")
            return self._to_snapshot(entry)

    def redo(self, session_id: str, *, evaluate: bool = True, expected_version: int | None = None) -> SessionSnapshot:
        entry = self._get_entry(session_id)
        with entry.lock:
            self._check_expected_version(entry, expected_version)
            if not entry.redo_stack:
                return self._to_snapshot(entry)
            entry.undo_stack.append(copy.deepcopy(entry.worksheet))
            ws_next = entry.redo_stack.pop()
            if evaluate and ws_next.regions:
                ws_next = evaluate_worksheet(ws_next)
                entry.stale = False
            elif not evaluate and ws_next.regions:
                _invalidate_stale_results(ws_next)
                entry.stale = True
            else:
                entry.stale = False
            entry.worksheet = ws_next
            entry.version += 1
            entry.updated_at = _utc_now_iso()
            entry.last_access_mono = time.monotonic()
            entry.approx_bytes = _estimate_ws_bytes(ws_next)
            self._broadcast(entry, "redo")
            return self._to_snapshot(entry)

    def subscribe(self, session_id: str, loop: asyncio.AbstractEventLoop | None = None) -> tuple[SessionSnapshot, _Subscriber]:
        entry = self._get_entry(session_id)
        with entry.lock:
            sub = _Subscriber(queue=asyncio.Queue(maxsize=64), loop=loop)
            entry.subscribers.append(sub)
            return self._to_snapshot(entry), sub

    def unsubscribe(self, session_id: str, sub: _Subscriber) -> None:
        with self._lock:
            entry = self._sessions.get(session_id)
        if entry is not None:
            with entry.lock:
                if sub in entry.subscribers:
                    entry.subscribers.remove(sub)


# Shared process-wide live session registry used by FastAPI REST/WS/SSE and MCP server
DEFAULT_SESSION_MANAGER = SessionManager()
