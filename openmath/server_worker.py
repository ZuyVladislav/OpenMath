"""Isolated subprocess worker pool for multi-user OpenMath Server deployments.

Runs worksheet evaluations in dedicated child processes (`CREATE_NO_WINDOW` on Windows)
with hard wall-clock timeout, memory/iteration limits, Excel sandbox binding, and automatic
restart after timeout or crash so one heavy/faulty worksheet can never stall other users.
"""

from __future__ import annotations

import atexit
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import json
import os
import pathlib
import queue
import subprocess
import sys
import threading
import time
from typing import Any, Iterator

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.excel_io import excel_sandbox_context
from openmath.models import Worksheet

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
_ACTIVE_REQUEST_DEADLINE: ContextVar[float | None] = ContextVar("_ACTIVE_REQUEST_DEADLINE", default=None)


def get_active_request_deadline() -> float | None:
    """Return the active monotonic end-to-end request deadline, if any."""
    return _ACTIVE_REQUEST_DEADLINE.get()


@contextmanager
def request_deadline_context(deadline_monotonic: float | None) -> Iterator[None]:
    """Bind an end-to-end monotonic deadline across concurrency semaphores, batch calls, and worker pools."""
    if deadline_monotonic is None:
        yield
        return
    prev = _ACTIVE_REQUEST_DEADLINE.get()
    eff = min(prev, deadline_monotonic) if prev is not None else deadline_monotonic
    tok = _ACTIVE_REQUEST_DEADLINE.set(eff)
    try:
        yield
    finally:
        _ACTIVE_REQUEST_DEADLINE.reset(tok)


class WorkerTimeoutError(TimeoutError):
    """Raised when an isolated evaluation worker exceeds its configured timeout."""


class WorkerCrashError(RuntimeError):
    """Raised when an isolated evaluation worker exits unexpectedly during evaluation."""


@dataclass
class WorkerConfig:
    """Execution limits and runtime settings for isolated evaluation worker processes."""

    timeout_sec: float = 30.0
    memory_mb: int = 1024
    max_iterations: int = 100_000
    sandbox_root: pathlib.Path | None = None
    pool_size: int = 2

    @classmethod
    def from_env(cls, sandbox_root: pathlib.Path | None = None) -> "WorkerConfig":
        def _flt(name: str, default: float, lo: float) -> float:
            raw = os.environ.get(name, "").strip()
            if not raw:
                return default
            try:
                return max(lo, float(raw))
            except ValueError:
                return default

        def _int(name: str, default: int, lo: int, hi: int) -> int:
            raw = os.environ.get(name, "").strip()
            if not raw:
                return default
            try:
                return max(lo, min(hi, int(raw)))
            except ValueError:
                return default

        return cls(
            timeout_sec=_flt("OPENMATH_EVAL_TIMEOUT_SEC", 30.0, 0.1),
            memory_mb=_int("OPENMATH_WORKER_MEMORY_MB", 1024, 0, 65536),
            max_iterations=_int("OPENMATH_MAX_ITERATIONS", 100_000, 100, 10_000_000),
            sandbox_root=sandbox_root,
            pool_size=_int("OPENMATH_WORKER_POOL_SIZE", 2, 1, 16),
        )


def _worker_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--internal-eval-worker"]
    return [sys.executable, "-m", "openmath.server_worker"]


def _apply_child_limits(memory_mb: int, max_iterations: int) -> None:
    os.environ["OPENMATH_MAX_ITERATIONS"] = str(max_iterations)
    # Apply POSIX virtual memory cap when requested (kept safe for OpenBLAS/NumPy thread arenas)
    if os.name != "nt" and memory_mb > 0:
        try:
            import resource  # type: ignore[import-not-found]

            cap_bytes = max(512, int(memory_mb)) * 1024 * 1024
            soft, hard = resource.getrlimit(resource.RLIMIT_AS)
            target_soft = cap_bytes if hard == resource.RLIM_INFINITY else min(cap_bytes, hard)
            if soft == resource.RLIM_INFINITY or target_soft < soft:
                resource.setrlimit(resource.RLIMIT_AS, (target_soft, hard))
        except Exception:
            pass


class IsolatedEvalWorker:
    """Single reusable subprocess worker with hard timeout and automatic restart on failure."""

    def __init__(self, config: WorkerConfig) -> None:
        self.config = config
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._stdout_queue: queue.Queue[str | None] = queue.Queue()
        self._reader_thread: threading.Thread | None = None
        self.starts = 0
        self.restarts = 0
        self.completed = 0
        self.timeouts = 0
        self.crashes = 0
        self._closed = False

    @property
    def pid(self) -> int | None:
        proc = self._proc
        if proc is not None and proc.poll() is None:
            return proc.pid
        return None

    @property
    def alive(self) -> bool:
        proc = self._proc
        return proc is not None and proc.poll() is None

    def _drain_stdout(self, proc: subprocess.Popen[str], out_q: queue.Queue[str | None]) -> None:
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                out_q.put(line)
        except Exception:
            pass
        finally:
            out_q.put(None)

    def _ensure_started_locked(self) -> subprocess.Popen[str]:
        if self._closed:
            raise WorkerCrashError("Worker has been shut down")
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        if self.starts > 0:
            self.restarts += 1
        env = os.environ.copy()
        env["OPENMATH_IN_ISOLATED_WORKER"] = "1"
        env["OPENMATH_WORKER_MEMORY_MB"] = str(self.config.memory_mb)
        env["OPENMATH_MAX_ITERATIONS"] = str(self.config.max_iterations)
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        proc = subprocess.Popen(
            _worker_command(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            bufsize=1,
            env=env,
            creationflags=_CREATE_NO_WINDOW,
        )
        out_q: queue.Queue[str | None] = queue.Queue()
        reader = threading.Thread(
            target=self._drain_stdout,
            args=(proc, out_q),
            daemon=True,
            name=f"openmath-worker-reader-{proc.pid}",
        )
        reader.start()
        self._proc = proc
        self._stdout_queue = out_q
        self._reader_thread = reader
        self.starts += 1
        return proc

    def _kill_locked(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except Exception:
            pass
        try:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=2.0)
        except Exception:
            pass
        try:
            if proc.stdout is not None:
                proc.stdout.close()
        except Exception:
            pass

    def _roundtrip_locked(self, request_obj: dict[str, Any], timeout_sec: float | None = None) -> dict[str, Any]:
        raw_t = float(timeout_sec if timeout_sec is not None else self.config.timeout_sec)
        if raw_t <= 0.0:
            self.timeouts += 1
            raise WorkerTimeoutError("Evaluation deadline expired before worker execution could start.")
        eff_timeout = max(0.001, raw_t)
        deadline = time.monotonic() + eff_timeout
        proc = self._ensure_started_locked()
        if deadline - time.monotonic() <= 0.0:
            self.timeouts += 1
            raise WorkerTimeoutError(
                f"Evaluation deadline expired after {eff_timeout:.2f}s before request could be dispatched to worker."
            )
        out_q = self._stdout_queue
        line = json.dumps(request_obj, ensure_ascii=False) + "\n"
        try:
            assert proc.stdin is not None
            proc.stdin.write(line)
            proc.stdin.flush()
        except Exception as exc:
            self.crashes += 1
            self._kill_locked()
            raise WorkerCrashError(f"Failed to send request to evaluation worker: {exc}") from exc

        rem_wait = deadline - time.monotonic()
        if rem_wait <= 0.0:
            self.timeouts += 1
            self._kill_locked()
            raise WorkerTimeoutError(
                f"Evaluation timed out after {eff_timeout:.2f}s; worker process terminated and will restart."
            )
        try:
            raw = out_q.get(timeout=rem_wait)
        except queue.Empty as exc:
            self.timeouts += 1
            self._kill_locked()
            raise WorkerTimeoutError(
                f"Evaluation timed out after {eff_timeout:.2f}s; worker process terminated and will restart."
            ) from exc

        if raw is None or not raw.strip():
            self.crashes += 1
            self._kill_locked()
            raise WorkerCrashError("Evaluation worker exited unexpectedly; process will restart automatically.")

        try:
            resp = json.loads(raw)
        except json.JSONDecodeError as exc:
            self.crashes += 1
            self._kill_locked()
            raise WorkerCrashError(f"Malformed response from evaluation worker: {exc}") from exc

        self.completed += 1
        return resp

    def ping(self, timeout_sec: float = 5.0) -> dict[str, Any]:
        with self._lock:
            return self._roundtrip_locked({"op": "ping"}, timeout_sec=timeout_sec)

    def evaluate(
        self,
        worksheet: Worksheet,
        *,
        sandbox_root: pathlib.Path | None = None,
        timeout_sec: float | None = None,
    ) -> Worksheet:
        eff_root = sandbox_root or self.config.sandbox_root
        payload = {
            "op": "evaluate",
            "worksheet": worksheet.model_dump(mode="json"),
            "sandbox_root": str(eff_root) if eff_root is not None else None,
        }
        with self._lock:
            resp = self._roundtrip_locked(payload, timeout_sec=timeout_sec)
        if not resp.get("ok"):
            raise RuntimeError(str(resp.get("error") or "Worker evaluation failed"))
        return Worksheet.model_validate(resp["worksheet"])

    def evaluate_symbolic(
        self,
        args: dict[str, Any],
        *,
        sandbox_root: pathlib.Path | None = None,
        timeout_sec: float | None = None,
    ) -> dict[str, Any]:
        eff_root = sandbox_root or self.config.sandbox_root
        payload = {
            "op": "symbolic",
            "args": args,
            "sandbox_root": str(eff_root) if eff_root is not None else None,
        }
        with self._lock:
            resp = self._roundtrip_locked(payload, timeout_sec=timeout_sec)
        if not resp.get("ok"):
            raise ValueError(str(resp.get("error") or "Worker symbolic evaluation failed"))
        return dict(resp["result"])

    def stats(self) -> dict[str, Any]:
        return {
            "pid": self.pid,
            "alive": self.alive,
            "starts": self.starts,
            "restarts": self.restarts,
            "completed": self.completed,
            "timeouts": self.timeouts,
            "crashes": self.crashes,
        }

    def shutdown(self) -> None:
        with self._lock:
            self._closed = True
            self._kill_locked()


class IsolatedEvalWorkerPool:
    """Thread-safe pool of isolated evaluation subprocesses with per-request isolation."""

    def __init__(self, config: WorkerConfig | None = None) -> None:
        self.config = config or WorkerConfig.from_env()
        self._workers: list[IsolatedEvalWorker] = [
            IsolatedEvalWorker(self.config) for _ in range(max(1, self.config.pool_size))
        ]
        self._pool: queue.Queue[IsolatedEvalWorker] = queue.Queue()
        for w in self._workers:
            self._pool.put(w)
        self._closed = False
        atexit.register(self.shutdown)

    def _resolve_deadline(self, timeout_sec: float | None) -> tuple[float, float]:
        """Compute `(eff_timeout, deadline)` honoring any outer end-to-end request deadline."""
        cfg_t = float(timeout_sec if timeout_sec is not None else self.config.timeout_sec)
        now = time.monotonic()
        active_dl = _ACTIVE_REQUEST_DEADLINE.get()
        if active_dl is not None:
            rem_outer = active_dl - now
            if rem_outer <= 0.0:
                raise WorkerTimeoutError(
                    f"Evaluation request deadline already expired before worker acquisition (budget {cfg_t:.2f}s)."
                )
            eff = min(max(0.001, cfg_t), rem_outer)
            return eff, now + eff
        eff = max(0.05, cfg_t)
        return eff, now + eff

    def evaluate(
        self,
        worksheet: Worksheet,
        *,
        sandbox_root: pathlib.Path | None = None,
        timeout_sec: float | None = None,
    ) -> Worksheet:
        if self._closed:
            raise WorkerCrashError("Evaluation worker pool is shut down")
        # Single end-to-end wall-clock deadline covering outer semaphore, worker queue wait, AND child execution
        eff_timeout, deadline = self._resolve_deadline(timeout_sec)
        try:
            worker = self._pool.get(timeout=eff_timeout)
        except queue.Empty as exc:
            raise WorkerTimeoutError(
                f"All {len(self._workers)} evaluation workers are busy (waited {eff_timeout:.2f}s)."
            ) from exc
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0.0:
                raise WorkerTimeoutError(
                    f"Evaluation request timed out after {eff_timeout:.2f}s waiting for a worker."
                )
            return worker.evaluate(worksheet, sandbox_root=sandbox_root, timeout_sec=remaining)
        finally:
            if not self._closed:
                self._pool.put(worker)

    def evaluate_symbolic(
        self,
        args: dict[str, Any],
        *,
        sandbox_root: pathlib.Path | None = None,
        timeout_sec: float | None = None,
    ) -> dict[str, Any]:
        if self._closed:
            raise WorkerCrashError("Evaluation worker pool is shut down")
        eff_timeout, deadline = self._resolve_deadline(timeout_sec)
        try:
            worker = self._pool.get(timeout=eff_timeout)
        except queue.Empty as exc:
            raise WorkerTimeoutError(
                f"All {len(self._workers)} evaluation workers are busy (waited {eff_timeout:.2f}s)."
            ) from exc
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0.0:
                raise WorkerTimeoutError(
                    f"Symbolic evaluation request timed out after {eff_timeout:.2f}s waiting for a worker."
                )
            return worker.evaluate_symbolic(args, sandbox_root=sandbox_root, timeout_sec=remaining)
        finally:
            if not self._closed:
                self._pool.put(worker)

    def stats(self) -> dict[str, Any]:
        worker_stats = [w.stats() for w in self._workers]
        return {
            "pool_size": len(self._workers),
            "timeout_sec": self.config.timeout_sec,
            "memory_mb": self.config.memory_mb,
            "max_iterations": self.config.max_iterations,
            "completed": sum(s["completed"] for s in worker_stats),
            "timeouts": sum(s["timeouts"] for s in worker_stats),
            "crashes": sum(s["crashes"] for s in worker_stats),
            "restarts": sum(s["restarts"] for s in worker_stats),
            "workers": worker_stats,
        }

    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        for w in self._workers:
            w.shutdown()


def run_worker_stdio_loop() -> int:
    """Entrypoint executed inside the isolated child worker process."""
    mem_mb = int(os.environ.get("OPENMATH_WORKER_MEMORY_MB", "1024") or "1024")
    max_iter = int(os.environ.get("OPENMATH_MAX_ITERATIONS", "100000") or "100000")
    allow_test_ops = os.environ.get("OPENMATH_WORKER_TEST_OPS", "").strip() == "1"
    _apply_child_limits(mem_mb, max_iter)

    stdin_buf = getattr(sys.stdin, "buffer", None)
    ipc_stdout_buf = getattr(sys.stdout, "buffer", None)
    if stdin_buf is None and hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="strict")
    if ipc_stdout_buf is None and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="strict")
    ipc_stdout_txt = sys.stdout
    sys.stdout = sys.stderr

    def _iter_utf8_lines():
        if stdin_buf is not None:
            for raw_b in stdin_buf:
                yield raw_b.decode("utf-8", errors="strict")
        else:
            for raw_s in sys.stdin:
                yield raw_s

    for raw_line in _iter_utf8_lines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            op = str(req.get("op") or "evaluate")
            if op == "ping":
                resp: dict[str, Any] = {"ok": True, "pid": os.getpid()}
            elif op == "sleep" and allow_test_ops:
                delay = max(0.0, min(30.0, float(req.get("seconds", 1.0))))
                time.sleep(delay)
                resp = {"ok": True, "slept": delay}
            elif op == "crash" and allow_test_ops:
                os._exit(137)
            elif op == "evaluate":
                ws = Worksheet.model_validate(req["worksheet"])
                sb_raw = req.get("sandbox_root")
                sb_path = pathlib.Path(sb_raw).resolve() if sb_raw else None
                if sb_path is not None:
                    with excel_sandbox_context(sb_path):
                        ev = evaluate_worksheet(ws)
                else:
                    ev = evaluate_worksheet(ws)
                resp = {"ok": True, "worksheet": ev.model_dump(mode="json")}
            elif op == "symbolic":
                from openmath.service import symbolic_eval_service

                sym_args = dict(req.get("args") or {})
                sb_raw = req.get("sandbox_root")
                sb_path = pathlib.Path(sb_raw).resolve() if sb_raw else None
                if sb_path is not None:
                    with excel_sandbox_context(sb_path):
                        sym_res = symbolic_eval_service(
                            str(sym_args.get("expression") or ""),
                            modifiers=sym_args.get("modifiers"),
                            variables=sym_args.get("variables"),
                            precision=int(sym_args.get("precision", 6)),
                        )
                else:
                    sym_res = symbolic_eval_service(
                        str(sym_args.get("expression") or ""),
                        modifiers=sym_args.get("modifiers"),
                        variables=sym_args.get("variables"),
                        precision=int(sym_args.get("precision", 6)),
                    )
                resp = {"ok": True, "result": sym_res}
            else:
                resp = {"ok": False, "error": f"Unknown worker op: {op}"}
        except Exception as exc:
            resp = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

        out_str = json.dumps(resp, ensure_ascii=False) + "\n"
        if ipc_stdout_buf is not None:
            ipc_stdout_buf.write(out_str.encode("utf-8"))
            ipc_stdout_buf.flush()
        else:
            ipc_stdout_txt.write(out_str)
            ipc_stdout_txt.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(run_worker_stdio_loop())
