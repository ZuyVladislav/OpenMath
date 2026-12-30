"""Thread-safe Stateful Live Session Manager for OpenMath Studio (REST, WebSocket, SSE, MCP).

Allows live bidirectional synchronization between an open Studio browser/desktop tab,
REST API callers, and MCP clients over WebSocket (`/api/sessions/{id}/ws`) and
Server-Sent Events (`/api/sessions/{id}/events`).
"""

from __future__ import annotations

import asyncio
import copy
import datetime as _dt
import re
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from openmath.batch import apply_inputs
from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet

_MAX_HISTORY = 50
_MAX_SESSIONS = 256
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class SessionSummary(BaseModel):
    """Compact summary of an active live worksheet session."""

    session_id: str
    title: str
    version: int
    regions_count: int
    created_at: str
    updated_at: str
    subscribers: int = 0


class SessionSnapshot(BaseModel):
    """Full live session state returned by REST and MCP endpoints."""

    session_id: str
    version: int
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
    created_at: str = field(default_factory=_utc_now_iso)
    updated_at: str = field(default_factory=_utc_now_iso)
    undo_stack: list[Worksheet] = field(default_factory=list)
    redo_stack: list[Worksheet] = field(default_factory=list)
    subscribers: list[_Subscriber] = field(default_factory=list)


class SessionManager:
    """In-memory thread-safe registry of live OpenMath Studio sessions with pub/sub fan-out."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, _SessionEntry] = {}

    def _to_snapshot(self, entry: _SessionEntry) -> SessionSnapshot:
        return SessionSnapshot(
            session_id=entry.session_id,
            version=entry.version,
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
        if evaluate and ws.regions:
            ws = evaluate_worksheet(ws)
        with self._lock:
            if sid not in self._sessions and len(self._sessions) >= _MAX_SESSIONS:
                # Evict oldest idle session without active WS/SSE subscribers
                evict_id = next(
                    (k for k, e in self._sessions.items() if not e.subscribers),
                    next(iter(self._sessions)),
                )
                self._sessions.pop(evict_id, None)
            now = _utc_now_iso()
            entry = _SessionEntry(session_id=sid, worksheet=ws, version=1, created_at=now, updated_at=now)
            self._sessions[sid] = entry
            return self._to_snapshot(entry)

    def list_sessions(self) -> list[SessionSummary]:
        with self._lock:
            return [self._to_summary(e) for e in self._sessions.values()]

    def get_session(self, session_id: str) -> SessionSnapshot:
        with self._lock:
            entry = self._sessions.get(session_id)
            if entry is None:
                raise KeyError(f"Session '{session_id}' not found.")
            return self._to_snapshot(entry)

    def delete_session(self, session_id: str) -> bool:
        with self._lock:
            entry = self._sessions.pop(session_id, None)
            if entry is None:
                return False
            self._broadcast(entry, "session_deleted")
            entry.subscribers.clear()
            return True

    def replace_worksheet(
        self,
        session_id: str,
        worksheet: Worksheet,
        *,
        evaluate: bool = True,
        source: str = "api",
    ) -> SessionSnapshot:
        ws_next = copy.deepcopy(worksheet)
        if evaluate and ws_next.regions:
            ws_next = evaluate_worksheet(ws_next)
        with self._lock:
            entry = self._sessions.get(session_id)
            if entry is None:
                raise KeyError(f"Session '{session_id}' not found.")
            self._push_undo(entry)
            entry.worksheet = ws_next
            entry.version += 1
            entry.updated_at = _utc_now_iso()
            self._broadcast(entry, "worksheet_replaced", {"source": source})
            return self._to_snapshot(entry)

    def upsert_region(
        self,
        session_id: str,
        region: Region,
        *,
        evaluate: bool = True,
        source: str = "api",
    ) -> SessionSnapshot:
        with self._lock:
            entry = self._sessions.get(session_id)
            if entry is None:
                raise KeyError(f"Session '{session_id}' not found.")
            self._push_undo(entry)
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
            entry.worksheet = ws_next
            entry.version += 1
            entry.updated_at = _utc_now_iso()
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
        source: str = "api",
    ) -> SessionSnapshot:
        with self._lock:
            entry = self._sessions.get(session_id)
            if entry is None:
                raise KeyError(f"Session '{session_id}' not found.")
            target = next((r for r in entry.worksheet.regions if r.id == region_id), None)
            if target is None:
                raise KeyError(f"Region '{region_id}' not found in session '{session_id}'.")
            merged_data = target.model_dump(mode="python")
            merged_data.update({k: v for k, v in patch.items() if k != "id"})
            updated_region = Region.model_validate(merged_data)
            return self.upsert_region(session_id, updated_region, evaluate=evaluate, source=source)

    def delete_region(
        self,
        session_id: str,
        region_id: str,
        *,
        evaluate: bool = True,
        source: str = "api",
    ) -> SessionSnapshot:
        with self._lock:
            entry = self._sessions.get(session_id)
            if entry is None:
                raise KeyError(f"Session '{session_id}' not found.")
            if not any(r.id == region_id for r in entry.worksheet.regions):
                raise KeyError(f"Region '{region_id}' not found in session '{session_id}'.")
            self._push_undo(entry)
            ws_next = copy.deepcopy(entry.worksheet)
            ws_next.regions = [r for r in ws_next.regions if r.id != region_id]
            if evaluate and ws_next.regions:
                ws_next = evaluate_worksheet(ws_next)
            entry.worksheet = ws_next
            entry.version += 1
            entry.updated_at = _utc_now_iso()
            self._broadcast(entry, "region_deleted", {"region_id": region_id, "source": source})
            return self._to_snapshot(entry)

    def evaluate_session(
        self,
        session_id: str,
        *,
        inputs: dict[str, Any] | None = None,
        source: str = "api",
    ) -> SessionSnapshot:
        with self._lock:
            entry = self._sessions.get(session_id)
            if entry is None:
                raise KeyError(f"Session '{session_id}' not found.")
            ws_work = copy.deepcopy(entry.worksheet)
            if inputs:
                self._push_undo(entry)
                ws_work = apply_inputs(ws_work, inputs)
            ws_eval = evaluate_worksheet(ws_work)
            entry.worksheet = ws_eval
            entry.version += 1
            entry.updated_at = _utc_now_iso()
            self._broadcast(entry, "evaluated", {"source": source})
            return self._to_snapshot(entry)

    def trigger_control(
        self,
        session_id: str,
        region_id: str,
        *,
        action: str = "change",
        value: Any = None,
        source: str = "api",
    ) -> SessionSnapshot:
        from openmath.engine.controls import trigger_control as _trigger_control

        with self._lock:
            entry = self._sessions.get(session_id)
            if entry is None:
                raise KeyError(f"Session '{session_id}' not found.")
            ws_next = copy.deepcopy(entry.worksheet)
            target = next((r for r in ws_next.regions if r.id == region_id), None)
            if target is None:
                raise KeyError(f"Region '{region_id}' not found in session '{session_id}'.")
            _trigger_control(target, action=action, value=value)
            self._push_undo(entry)
            ws_eval = evaluate_worksheet(ws_next)
            entry.worksheet = ws_eval
            entry.version += 1
            entry.updated_at = _utc_now_iso()
            self._broadcast(
                entry,
                "control_triggered",
                {"region_id": region_id, "action": action, "value": target.control_value, "source": source},
            )
            return self._to_snapshot(entry)

    def undo(self, session_id: str, *, evaluate: bool = True) -> SessionSnapshot:
        with self._lock:
            entry = self._sessions.get(session_id)
            if entry is None:
                raise KeyError(f"Session '{session_id}' not found.")
            if not entry.undo_stack:
                return self._to_snapshot(entry)
            entry.redo_stack.append(copy.deepcopy(entry.worksheet))
            ws_prev = entry.undo_stack.pop()
            if evaluate and ws_prev.regions:
                ws_prev = evaluate_worksheet(ws_prev)
            entry.worksheet = ws_prev
            entry.version += 1
            entry.updated_at = _utc_now_iso()
            self._broadcast(entry, "undo")
            return self._to_snapshot(entry)

    def redo(self, session_id: str, *, evaluate: bool = True) -> SessionSnapshot:
        with self._lock:
            entry = self._sessions.get(session_id)
            if entry is None:
                raise KeyError(f"Session '{session_id}' not found.")
            if not entry.redo_stack:
                return self._to_snapshot(entry)
            entry.undo_stack.append(copy.deepcopy(entry.worksheet))
            ws_next = entry.redo_stack.pop()
            if evaluate and ws_next.regions:
                ws_next = evaluate_worksheet(ws_next)
            entry.worksheet = ws_next
            entry.version += 1
            entry.updated_at = _utc_now_iso()
            self._broadcast(entry, "redo")
            return self._to_snapshot(entry)

    def subscribe(self, session_id: str, loop: asyncio.AbstractEventLoop | None = None) -> tuple[SessionSnapshot, _Subscriber]:
        with self._lock:
            entry = self._sessions.get(session_id)
            if entry is None:
                raise KeyError(f"Session '{session_id}' not found.")
            sub = _Subscriber(queue=asyncio.Queue(maxsize=64), loop=loop)
            entry.subscribers.append(sub)
            return self._to_snapshot(entry), sub

    def unsubscribe(self, session_id: str, sub: _Subscriber) -> None:
        with self._lock:
            entry = self._sessions.get(session_id)
            if entry is not None and sub in entry.subscribers:
                entry.subscribers.remove(sub)


# Shared process-wide live session registry used by FastAPI REST/WS/SSE and MCP server
DEFAULT_SESSION_MANAGER = SessionManager()
