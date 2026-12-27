"""Incremental dependency-graph evaluator for large OpenMath worksheets (200+ regions).

Builds a lightweight variable dependency graph over worksheet regions in Mathcad evaluation
order (page, y, x, original index). When only a small subset of input regions changes, only
the transitive downstream closure is re-evaluated while unchanged regions reuse cached values
and `EvalResult` payloads. Falls back cleanly to full `evaluate_worksheet` whenever structural
changes, solve blocks, programs, tables, or undefined symbol rebindings require a full pass.

Zero GPL dependencies.
"""

from __future__ import annotations

import copy
import re
import time
import unicodedata
from collections import deque
from typing import Any

from openmath.engine.evaluator import (
    _eval_ast_expr,
    _format_value,
    _make_base_env,
    evaluate_worksheet,
    preprocess_expression,
)
from openmath.engine.latex_parser import expr_to_latex, latex_to_expr
from openmath.models import EvalResult, Region, Worksheet

_IDENT_RE = re.compile(r"[A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*")
_DEF_RE = re.compile(r"^([A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*)\s*:=\s*(.+)$", re.S)
_FN_DEF_RE = re.compile(
    r"^([A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*)\s*\(([^)]*)\)\s*:=\s*(.+)$",
    re.S,
)
_IDX_DEF_RE = re.compile(
    r"^([A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*)\s*\[([^\]]+)\]\s*:=\s*(.+)$",
    re.S,
)


def _norm_id(name: str) -> str:
    return unicodedata.normalize("NFKC", name.strip())


def _sort_regions(regions: list[Region]) -> list[Region]:
    return [
        r
        for _, r in sorted(
            enumerate(regions),
            key=lambda item: (item[1].page, round(item[1].y, 4), round(item[1].x, 2), item[0]),
        )
    ]


def _region_signature(r: Region) -> tuple[Any, ...]:
    return (
        r.id,
        r.kind,
        r.page,
        round(r.x, 2),
        round(r.y, 4),
        r.expression or "",
        r.latex or "",
        r.result_unit or "",
        r.operator or "",
        r.text or "",
    )


def _analyze_math_region(r: Region) -> tuple[set[str], set[str], bool]:
    """Return `(defined_symbols, referenced_symbols, is_simple_scalar_assign)` for a math region."""
    raw = (r.expression or "").strip()
    if not raw and r.latex:
        raw = latex_to_expr(r.latex).strip()
    if not raw:
        return set(), set(), True
    # Symbolic, range, and matrix-destructuring expressions use the full path if modified
    if "->" in raw or r.operator == "symbolic" or ".." in raw or "…" in raw:
        refs = {_norm_id(m) for m in _IDENT_RE.findall(raw)}
        return set(), refs, False

    m_fn = _FN_DEF_RE.match(raw)
    if m_fn:
        fname = _norm_id(m_fn.group(1))
        params = {_norm_id(p) for p in m_fn.group(2).split(",") if p.strip()}
        body = m_fn.group(3)
        refs = {_norm_id(m) for m in _IDENT_RE.findall(body)} - params
        return {fname}, refs, False

    m_idx = _IDX_DEF_RE.match(raw)
    if m_idx:
        aname = _norm_id(m_idx.group(1))
        refs = {_norm_id(m) for m in _IDENT_RE.findall(m_idx.group(2) + " " + m_idx.group(3))}
        return {aname}, refs, False

    m_def = _DEF_RE.match(raw)
    if m_def:
        lhs = _norm_id(m_def.group(1))
        rhs = m_def.group(2)
        if rhs.strip().endswith("="):
            rhs = rhs.strip()[:-1].strip()
        refs = {_norm_id(m) for m in _IDENT_RE.findall(rhs)}
        return {lhs}, refs, True

    eval_s = raw[:-1].strip() if raw.endswith("=") and not raw.endswith("==") else raw
    refs = {_norm_id(m) for m in _IDENT_RE.findall(eval_s)}
    return set(), refs, True


class IncrementalEvaluator:
    """Caches worksheet evaluation state and incrementally recomputes dirty subgraphs."""

    def __init__(self) -> None:
        self._order_ids: list[str] = []
        self._signatures: dict[str, tuple[Any, ...]] = {}
        self._env_after: dict[str, dict[str, Any]] = {}
        self._env_base: dict[str, Any] = {}
        self._defined_vars: set[str] = set()
        self._results: dict[str, EvalResult] = {}
        self._region_defines: dict[str, set[str]] = {}
        self._region_refs: dict[str, set[str]] = {}
        self._region_simple: dict[str, bool] = {}
        self._sym_producers: dict[str, list[str]] = {}
        self._sym_consumers: dict[str, list[str]] = {}
        self._region_values: dict[str, dict[str, Any]] = {}
        self._ws_meta_sig: tuple[Any, ...] | None = None
        self.last_stats: dict[str, Any] = {}

    def _rebuild_graph(self, ordered: list[Region]) -> None:
        self._order_ids = [r.id for r in ordered]
        self._region_defines.clear()
        self._region_refs.clear()
        self._region_simple.clear()
        self._sym_producers.clear()
        self._sym_consumers.clear()
        for r in ordered:
            if r.kind == "math":
                defs, refs, simple = _analyze_math_region(r)
            else:
                defs, refs, simple = set(), set(), False
            self._region_defines[r.id] = defs
            self._region_refs[r.id] = refs
            self._region_simple[r.id] = simple
            for d in defs:
                self._sym_producers.setdefault(d, []).append(r.id)
            for ref in refs:
                self._sym_consumers.setdefault(ref, []).append(r.id)

    def _full_evaluate(self, ws: Worksheet, ordered: list[Region], t0: float) -> Worksheet:
        precision = ws.page_settings.precision or 4
        origin = int(ws.page_settings.origin or 0)
        si_base_default = (ws.metadata or {}).get("source_format") == "mcdx"
        unit_system = str((ws.metadata or {}).get("unit_system") or "si").lower()

        can_cache_fast = all(r.kind in ("math", "text", "area") and (r.kind != "math" or self._region_simple[r.id]) for r in ordered)

        if can_cache_fast:
            ws_out = copy.deepcopy(ws)
            ordered_out = _sort_regions(ws_out.regions)
            env = _make_base_env(origin=origin)
            defined_vars: set[str] = set()
            self._env_base = dict(env)
            self._region_values.clear()
            self._results.clear()
            self._signatures.clear()

            for region in ordered_out:
                self._signatures[region.id] = _region_signature(region)
                if region.kind == "text":
                    region.result = EvalResult(ok=True, display_value=region.text)
                    self._results[region.id] = region.result.model_copy(deep=True)
                    self._region_values[region.id] = {}
                    continue
                if region.kind == "area":
                    region.result = EvalResult(ok=True, display_value=region.area_title or "Area")
                    self._results[region.id] = region.result.model_copy(deep=True)
                    self._region_values[region.id] = {}
                    continue
                self._eval_simple_math(region, env, defined_vars, precision, si_base_default, unit_system)
                self._results[region.id] = region.result.model_copy(deep=True) if region.result else EvalResult(ok=True)
                self._region_values[region.id] = {k: env[k] for k in self._region_defines[region.id] if k in env}

            self._defined_vars = set(defined_vars)
            self._env_after = env
            self._ws_meta_sig = (precision, origin, si_base_default, unit_system)
            self.last_stats = {
                "mode": "full",
                "evaluated_count": len(ordered_out),
                "skipped_count": 0,
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                "dirty_ids": [r.id for r in ordered_out],
            }
            return ws_out

        # Fallback to full standard evaluator for sheets with plots/solve/program/tables
        ws_out = evaluate_worksheet(ws)
        ordered_out = _sort_regions(ws_out.regions)
        self._signatures = {r.id: _region_signature(r) for r in ordered_out}
        self._results = {r.id: (r.result.model_copy(deep=True) if r.result else EvalResult(ok=True)) for r in ordered_out}
        self._ws_meta_sig = None  # force full path next time
        self.last_stats = {
            "mode": "full_fallback",
            "evaluated_count": len(ordered_out),
            "skipped_count": 0,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            "dirty_ids": [r.id for r in ordered_out],
        }
        return ws_out

    def _eval_simple_math(
        self,
        region: Region,
        env: dict[str, Any],
        defined_vars: set[str],
        precision: int,
        si_base_default: bool,
        unit_system: str,
    ) -> None:
        raw = (region.expression or "").strip()
        if not raw and region.latex:
            raw = latex_to_expr(region.latex).strip()
            region.expression = raw
        if raw and not region.latex:
            region.latex = expr_to_latex(raw)
        if not raw:
            region.result = EvalResult(ok=True)
            return
        try:
            m_def = _DEF_RE.match(raw)
            if m_def:
                lhs = _norm_id(m_def.group(1))
                rhs_raw = m_def.group(2).strip()
                want_eval = rhs_raw.endswith("=") and not rhs_raw.endswith("==")
                rhs = rhs_raw[:-1].strip() if want_eval else rhs_raw
                pre = preprocess_expression(rhs, defined_vars)
                val = _eval_ast_expr(pre, env, defined_vars)
                env[lhs] = val
                defined_vars.add(lhs)
                jval, disp, u_short, res_tex = _format_value(
                    val, region.result_unit, precision, env, si_base_default=si_base_default, unit_system=unit_system
                )
                region.result = EvalResult(
                    ok=True,
                    value=jval,
                    display_value=disp,
                    unit=u_short,
                    latex=res_tex,
                )
            else:
                eval_s = raw[:-1].strip() if (raw.endswith("=") and not raw.endswith("==")) else raw
                pre = preprocess_expression(eval_s, defined_vars)
                val = _eval_ast_expr(pre, env, defined_vars)
                jval, disp, u_short, res_tex = _format_value(
                    val, region.result_unit, precision, env, si_base_default=si_base_default, unit_system=unit_system
                )
                region.result = EvalResult(
                    ok=True,
                    value=jval,
                    display_value=disp,
                    unit=u_short,
                    latex=res_tex,
                )
        except Exception as exc:
            region.result = EvalResult(ok=False, error=str(exc))

    def evaluate(self, ws: Worksheet) -> Worksheet:
        """Evaluate `ws`, using incremental dirty-subgraph recomputation when possible."""
        t0 = time.perf_counter()
        ordered = _sort_regions(ws.regions)
        precision = ws.page_settings.precision or 4
        origin = int(ws.page_settings.origin or 0)
        si_base_default = (ws.metadata or {}).get("source_format") == "mcdx"
        unit_system = str((ws.metadata or {}).get("unit_system") or "si").lower()
        meta_sig = (precision, origin, si_base_default, unit_system)

        new_order_ids = [r.id for r in ordered]
        if self._ws_meta_sig != meta_sig or new_order_ids != self._order_ids:
            self._rebuild_graph(ordered)
            return self._full_evaluate(ws, ordered, t0)

        # Detect changed regions by signature
        changed_ids: list[str] = []
        region_by_id = {r.id: r for r in ordered}
        for r in ordered:
            sig = _region_signature(r)
            if self._signatures.get(r.id) != sig:
                changed_ids.append(r.id)

        if not changed_ids:
            # Zero changes — pure cache hit
            ws_out = copy.copy(ws)
            ws_out.regions = [
                r.model_copy(update={"result": self._results[r.id].model_copy(deep=True)})
                for r in ws.regions
            ]
            self.last_stats = {
                "mode": "cache_hit",
                "evaluated_count": 0,
                "skipped_count": len(ordered),
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                "dirty_ids": [],
            }
            return ws_out

        # Ensure changed regions are still simple scalar math/text/area; otherwise rebuild
        for cid in changed_ids:
            r = region_by_id[cid]
            if r.kind not in ("math", "text", "area"):
                self._rebuild_graph(ordered)
                return self._full_evaluate(ws, ordered, t0)
            if r.kind == "math":
                new_defs, new_refs, new_simple = _analyze_math_region(r)
                if not new_simple or new_defs != self._region_defines.get(cid):
                    self._rebuild_graph(ordered)
                    return self._full_evaluate(ws, ordered, t0)
                if new_refs != self._region_refs.get(cid):
                    # Dependencies changed; rebuild graph & run full once
                    self._rebuild_graph(ordered)
                    return self._full_evaluate(ws, ordered, t0)

        # Compute transitive closure of downstream dirty regions in document order
        order_pos = {rid: idx for idx, rid in enumerate(self._order_ids)}
        dirty_set: set[str] = set(changed_ids)
        queue: deque[str] = deque(changed_ids)
        while queue:
            cur = queue.popleft()
            cur_pos = order_pos[cur]
            for sym in self._region_defines.get(cur, ()):
                for consumer_id in self._sym_consumers.get(sym, ()):
                    if consumer_id not in dirty_set and order_pos[consumer_id] > cur_pos:
                        dirty_set.add(consumer_id)
                        queue.append(consumer_id)

        dirty_ordered = sorted(dirty_set, key=lambda rid: order_pos[rid])

        # Re-evaluate only dirty regions on top of cached environment snapshot
        env = dict(self._env_after)
        defined_vars = set(self._defined_vars)
        updated_regions: dict[str, Region] = {}

        for rid in dirty_ordered:
            r_copy = region_by_id[rid].model_copy(deep=True)
            self._signatures[rid] = _region_signature(r_copy)
            if r_copy.kind == "text":
                r_copy.result = EvalResult(ok=True, display_value=r_copy.text)
            elif r_copy.kind == "area":
                r_copy.result = EvalResult(ok=True, display_value=r_copy.area_title or "Area")
            else:
                self._eval_simple_math(r_copy, env, defined_vars, precision, si_base_default, unit_system)
                self._region_values[rid] = {k: env[k] for k in self._region_defines[rid] if k in env}
            self._results[rid] = r_copy.result.model_copy(deep=True) if r_copy.result else EvalResult(ok=True)
            updated_regions[rid] = r_copy

        self._env_after = env
        self._defined_vars = defined_vars

        ws_out = copy.copy(ws)
        ws_out.regions = [
            updated_regions[r.id]
            if r.id in updated_regions
            else r.model_copy(update={"result": self._results[r.id].model_copy(deep=True)})
            for r in ws.regions
        ]
        self.last_stats = {
            "mode": "incremental",
            "evaluated_count": len(dirty_ordered),
            "skipped_count": len(ordered) - len(dirty_ordered),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            "dirty_ids": dirty_ordered,
        }
        return ws_out
