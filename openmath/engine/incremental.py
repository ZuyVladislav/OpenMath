"""Incremental dependency-graph evaluator for large OpenMath worksheets (200+ regions).

Builds a positional variable dependency graph over worksheet regions in Mathcad evaluation
order (page, y, x, original index). When only a small subset of input regions changes, only
the valid downstream closure (bounded by subsequent variable redefinitions) is re-evaluated
using strict pre-position lexical snapshots so incremental evaluation is 100% equivalent to
full `evaluate_worksheet`:
- Detects in-place mutations on `Region` objects (never skips by object identity).
- Respects variable redefinitions (`x := 1; y := x*2; x := 10; z := x*2`).
- Rejects use-before-definition (never leaks future values from later regions).
- Propagates definition errors to downstream consumers (never reuses stale values).

Zero GPL dependencies.
"""

from __future__ import annotations

import ast
import bisect
import copy
import gc
import os
import re
import time
from collections import ChainMap, deque
from typing import Any

import pint

from openmath.engine.evaluator import (
    _ISOLATED_EVAL_HOOK,
    _RNG_CALL_RE,
    _build_substitution_latex,
    _eval_parsed_ast,
    _format_value,
    _make_base_env,
    canonicalize_expression_unicode,
    canonicalize_identifier,
    evaluate_worksheet,
    extract_canonical_identifiers,
    preprocess_expression,
    split_unicode_definition,
)
from openmath.engine.latex_parser import expr_to_latex, latex_to_expr
from openmath.models import EvalResult, Region, Worksheet
from openmath.units import simplify_quantity


def _norm_id(name: str) -> str:
    return canonicalize_identifier(name)


def _extract_canonical_refs(expr_text: str) -> set[str]:
    """Extract canonicalized UAX-31/PEP-3131 identifier references identically to `evaluator.py`."""
    return extract_canonical_identifiers(expr_text)


def _sort_regions(regions: list[Region]) -> list[Region]:
    return [
        r
        for _, r in sorted(
            enumerate(regions),
            key=lambda item: (
                0 if item[1].operator == "global_define" else 1,
                item[1].page,
                round(item[1].y, 4),
                round(item[1].x, 2),
                item[0],
            ),
        )
    ]


_OBJ_NEW = object.__new__
_OBJ_SETATTR = object.__setattr__
_MUTABLE_TYPES = (list, dict)


def _clone_region_scalar(
    rd0: dict[str, Any],
    fs_r: set[str],
    resd0: dict[str, Any] | None,
    fs_res: set[str] | None,
    _new=_OBJ_NEW,
    _set=_OBJ_SETATTR,
    _Reg=Region,
    _Res=EvalResult,
) -> Region:
    """Fastest isolated clone for cached regions with immutable scalar EvalResult."""
    rn = _new(_Reg)
    rd = rd0.copy()
    if resd0 is not None:
        en = _new(_Res)
        _set(en, "__dict__", resd0.copy())
        _set(en, "__pydantic_fields_set__", fs_res)
        _set(en, "__pydantic_extra__", None)
        _set(en, "__pydantic_private__", None)
        rd["result"] = en
    _set(rn, "__dict__", rd)
    _set(rn, "__pydantic_fields_set__", fs_r)
    _set(rn, "__pydantic_extra__", None)
    _set(rn, "__pydantic_private__", None)
    return rn


def _clone_region_isolated(r: Region) -> Region:
    """Fast isolated clone of `Region` + `EvalResult` (immune to in-place result/field mutation)."""
    r_new = _OBJ_NEW(Region)
    rd = r.__dict__.copy()
    res = rd["result"]
    if res is not None:
        res_new = _OBJ_NEW(EvalResult)
        res_d = res.__dict__.copy()
        v = res_d["value"]
        if type(v) in _MUTABLE_TYPES:
            res_d["value"] = copy.deepcopy(v)
        rv = res_d["raw_value"]
        if type(rv) in _MUTABLE_TYPES:
            res_d["raw_value"] = copy.deepcopy(rv)
        _OBJ_SETATTR(res_new, "__dict__", res_d)
        _OBJ_SETATTR(res_new, "__pydantic_fields_set__", res.__pydantic_fields_set__)
        _OBJ_SETATTR(res_new, "__pydantic_extra__", None)
        _OBJ_SETATTR(res_new, "__pydantic_private__", None)
        rd["result"] = res_new
    _OBJ_SETATTR(r_new, "__dict__", rd)
    _OBJ_SETATTR(r_new, "__pydantic_fields_set__", r.__pydantic_fields_set__)
    _OBJ_SETATTR(r_new, "__pydantic_extra__", None)
    _OBJ_SETATTR(r_new, "__pydantic_private__", None)
    return r_new


def _pack_cache_entry(r: Region) -> tuple[Region, dict[str, Any], set[str], dict[str, Any] | None, set[str] | None, bool]:
    """Store an isolated cache copy plus pre-extracted dicts for fast scalar cloning."""
    iso = _clone_region_isolated(r)
    rd = iso.__dict__
    res = rd["result"]
    if res is None:
        return (iso, rd, iso.__pydantic_fields_set__, None, None, False)
    res_d = res.__dict__
    has_mut = (type(res_d["value"]) in _MUTABLE_TYPES) or (type(res_d["raw_value"]) in _MUTABLE_TYPES)
    return (iso, rd, iso.__pydantic_fields_set__, res_d, res.__pydantic_fields_set__, has_mut)


def _region_signature(r: Region) -> tuple[Any, ...]:
    d = r.__dict__
    expr = d["expression"]
    return (
        d["id"],
        d["kind"],
        d["page"],
        d["x"],
        d["y"],
        expr,
        "" if expr else d["latex"],
        d["result_unit"],
        d["operator"],
        d["text"],
        d["alias"],
        d["alias_role"],
        d["comment"],
        d["text_style"],
        d["width"],
        d["height"],
        d["show_substitution"],
        d["area_title"],
        d["area_collapsed"],
        d["area_locked"],
        d["area_hide_on_export"],
    )


def _analyze_math_region(r: Region) -> tuple[set[str], set[str], bool]:
    """Return `(defined_symbols, referenced_symbols, is_simple_scalar_assign)` for a math region."""
    if r.operator == "global_define":
        return set(), set(), False
    raw = (r.expression or "").strip()
    if not raw and r.latex:
        raw = latex_to_expr(r.latex).strip()
    if not raw:
        return set(), set(), True
    canon_raw = canonicalize_expression_unicode(raw)
    if (
        "->" in canon_raw
        or r.operator == "symbolic"
        or ".." in canon_raw
        or "…" in canon_raw
        or "mrange(" in canon_raw
        or "Seed(" in canon_raw
        or _RNG_CALL_RE.search(canon_raw) is not None
    ):
        refs = _extract_canonical_refs(canon_raw)
        return set(), refs, False

    parsed_def = split_unicode_definition(canon_raw)
    if parsed_def is not None:
        kind_d, lhs_raw_d, extra_d, rhs_d = parsed_def
        if kind_d == "func":
            fname = _norm_id(lhs_raw_d)
            params = {_norm_id(p) for p in extra_d.split(",") if p.strip()}
            refs = _extract_canonical_refs(rhs_d) - params
            return {fname}, refs, False
        if kind_d == "index":
            aname = _norm_id(lhs_raw_d)
            refs = _extract_canonical_refs(extra_d + " " + rhs_d)
            return {aname}, refs, False
        if kind_d == "var":
            lhs = _norm_id(lhs_raw_d)
            if lhs == "ORIGIN":
                return {lhs}, set(), False
            rhs = rhs_d
            if rhs.strip().endswith("="):
                rhs = rhs.strip()[:-1].strip()
            refs = _extract_canonical_refs(rhs)
            return {lhs}, refs, True

    eval_s = canon_raw[:-1].strip() if canon_raw.endswith("=") and not canon_raw.endswith("==") else canon_raw
    refs = _extract_canonical_refs(eval_s)
    return set(), refs, True


class IncrementalEvaluator:
    """Caches worksheet evaluation state and incrementally recomputes dirty subgraphs with positional accuracy."""

    def __init__(self) -> None:
        self._order_ids: list[str] = []
        self._order_pos: dict[str, int] = {}
        self._input_ids: list[str] = []
        self._signatures: dict[str, tuple[Any, ...]] = {}
        self._env_base: dict[str, Any] = {}
        self._results: dict[str, EvalResult] = {}
        self._cached_regions: dict[str, Region] = {}
        self._cache_entries: dict[
            str, tuple[Region, dict[str, Any], set[str], dict[str, Any] | None, set[str] | None, bool]
        ] = {}
        self._ast_cache: dict[tuple[str, frozenset[str]], ast.Expression] = {}
        self._region_defines: dict[str, set[str]] = {}
        self._region_refs: dict[str, set[str]] = {}
        self._region_simple: dict[str, bool] = {}
        self._sym_producers: dict[str, list[tuple[int, str]]] = {}
        self._sym_producer_positions: dict[str, list[int]] = {}
        self._sym_consumers: dict[str, list[tuple[int, str]]] = {}
        self._region_values: dict[str, dict[str, Any]] = {}
        self._region_errors: dict[str, dict[str, tuple[str, str]]] = {}
        self._ws_meta_sig: tuple[Any, ...] | None = None
        self.last_stats: dict[str, Any] = {}

    def _rebuild_graph(self, ordered: list[Region]) -> None:
        self._order_ids = [r.id for r in ordered]
        self._order_pos = {rid: idx for idx, rid in enumerate(self._order_ids)}
        self._region_defines.clear()
        self._region_refs.clear()
        self._region_simple.clear()
        self._sym_producers.clear()
        self._sym_producer_positions.clear()
        self._sym_consumers.clear()
        for idx, r in enumerate(ordered):
            if r.kind == "math":
                defs, refs, simple = _analyze_math_region(r)
            else:
                defs, refs, simple = set(), set(), False
            self._region_defines[r.id] = defs
            self._region_refs[r.id] = refs
            self._region_simple[r.id] = simple
            for d in defs:
                self._sym_producers.setdefault(d, []).append((idx, r.id))
                self._sym_producer_positions.setdefault(d, []).append(idx)
            for ref in refs:
                self._sym_consumers.setdefault(ref, []).append((idx, r.id))

    def _build_local_env_for_region(self, rid: str, pos: int) -> tuple[Any, set[str]]:
        """Construct an exact pre-position lexical environment for region `rid` at `pos`.

        Only bindings produced strictly BEFORE `pos` are visible (no future leaks, exact redefinition scoping,
        and exact error poisoning).
        """
        local_overrides: dict[str, Any] = {}
        local_defined: set[str] = set()
        local_errored: dict[str, tuple[str, str]] = {}

        for sym in self._region_refs.get(rid, ()):
            positions = self._sym_producer_positions.get(sym)
            if not positions:
                continue
            ins = bisect.bisect_left(positions, pos) - 1
            if ins < 0:
                # Variable is referenced before its first definition -> must stay undefined!
                continue
            _, prod_rid = self._sym_producers[sym][ins]
            prod_errs = self._region_errors.get(prod_rid)
            if prod_errs and sym in prod_errs:
                local_errored[sym] = prod_errs[sym]
                continue
            prod_vals = self._region_values.get(prod_rid)
            if prod_vals and sym in prod_vals:
                local_overrides[sym] = prod_vals[sym]
                local_defined.add(sym)

        local_overrides["__om_errored_vars__"] = local_errored
        return ChainMap(local_overrides, self._env_base), local_defined

    def _eval_simple_math(
        self,
        region: Region,
        env: Any,
        defined_vars: set[str],
        precision: int,
        si_base_default: bool,
        unit_system: str,
    ) -> tuple[dict[str, Any], dict[str, tuple[str, str]]]:
        """Evaluate a simple scalar math region and return `(produced_values, produced_errors)`."""
        raw = (region.expression or "").strip()
        if not raw and region.latex:
            raw = latex_to_expr(region.latex).strip()
            region.expression = raw
        if raw and not region.latex:
            region.latex = expr_to_latex(raw)
        if not raw:
            region.result = EvalResult(ok=True)
            return {}, {}

        canon_raw = canonicalize_expression_unicode(raw)
        parsed_d = split_unicode_definition(canon_raw)
        is_var_def = parsed_d is not None and parsed_d[0] == "var"
        lhs_name = _norm_id(parsed_d[1]) if is_var_def and parsed_d is not None else ""
        try:
            if is_var_def and parsed_d is not None:
                rhs_raw = parsed_d[3].strip()
                want_eval = rhs_raw.endswith("=") and not rhs_raw.endswith("==")
                rhs = rhs_raw[:-1].strip() if want_eval else rhs_raw
                cache_key = (rhs, frozenset(defined_vars))
                tree = self._ast_cache.get(cache_key)
                if tree is None:
                    pre = preprocess_expression(rhs, defined_vars)
                    tree = ast.parse(pre, mode="eval")
                    if len(self._ast_cache) < 4096:
                        self._ast_cache[cache_key] = tree
                val = _eval_parsed_ast(tree, env, defined_vars)
                fmt_target_unit = region.result_unit
                if isinstance(val, pint.Quantity) and region.result_unit:
                    val = simplify_quantity(val, region.result_unit)
                    if region.result_unit.strip() == "g" and val.dimensionless:
                        fmt_target_unit = ""
                jval, disp, u_short, res_tex = _format_value(
                    val, fmt_target_unit, precision, env, si_base_default=si_base_default, unit_system=unit_system
                )
                sub_tex = (
                    _build_substitution_latex(rhs, env, defined_vars - {lhs_name}, precision)
                    if region.show_substitution
                    else ""
                )
                region.result = EvalResult(
                    ok=True,
                    value=jval,
                    display_value=disp,
                    unit=u_short,
                    latex=res_tex,
                    substitution_latex=sub_tex if want_eval or sub_tex else "",
                )
                return {lhs_name: val}, {}
            else:
                eval_s = raw[:-1].strip() if (raw.endswith("=") and not raw.endswith("==")) else raw
                cache_key = (eval_s, frozenset(defined_vars))
                tree = self._ast_cache.get(cache_key)
                if tree is None:
                    pre = preprocess_expression(eval_s, defined_vars)
                    tree = ast.parse(pre, mode="eval")
                    if len(self._ast_cache) < 4096:
                        self._ast_cache[cache_key] = tree
                val = _eval_parsed_ast(tree, env, defined_vars)
                jval, disp, u_short, res_tex = _format_value(
                    val, region.result_unit, precision, env, si_base_default=si_base_default, unit_system=unit_system
                )
                sub_tex = (
                    _build_substitution_latex(eval_s, env, defined_vars, precision)
                    if region.show_substitution
                    else ""
                )
                region.result = EvalResult(
                    ok=True,
                    value=jval,
                    display_value=disp,
                    unit=u_short,
                    latex=res_tex,
                    substitution_latex=sub_tex,
                )
                return {}, {}
        except Exception as exc:
            err_msg = str(exc)
            region.result = EvalResult(ok=False, error=err_msg)
            if lhs_name:
                return {}, {lhs_name: (region.id, err_msg)}
            return {}, {}

    def _full_evaluate(self, ws: Worksheet, ordered: list[Region], t0: float) -> Worksheet:
        precision = ws.page_settings.precision or 4
        origin = int(ws.page_settings.origin or 0)
        si_base_default = (ws.metadata or {}).get("source_format") == "mcdx"
        unit_system = str((ws.metadata or {}).get("unit_system") or "si").lower()

        can_cache_fast = all(
            r.kind in ("math", "text", "area") and (r.kind != "math" or self._region_simple[r.id])
            for r in ordered
        )

        if can_cache_fast:
            ws_out = copy.copy(ws)
            ws_out.regions = [_clone_region_isolated(r) for r in ws.regions]
            ordered_out = _sort_regions(ws_out.regions)
            base_env = _make_base_env(origin=origin)
            self._env_base = dict(base_env)
            env = dict(base_env)
            defined_vars: set[str] = set()
            errored_vars: dict[str, tuple[str, str]] = {}
            env["__om_errored_vars__"] = errored_vars

            self._region_values.clear()
            self._region_errors.clear()
            self._results.clear()
            self._cached_regions.clear()
            self._cache_entries.clear()
            self._signatures.clear()

            for region in ordered_out:
                if region.kind == "text":
                    region.result = EvalResult(ok=True, display_value=region.text)
                    self._signatures[region.id] = _region_signature(region)
                    self._results[region.id] = copy.copy(region.result)
                    entry = _pack_cache_entry(region)
                    self._cached_regions[region.id] = entry[0]
                    self._cache_entries[region.id] = entry
                    self._region_values[region.id] = {}
                    self._region_errors[region.id] = {}
                    continue
                if region.kind == "area":
                    region.result = EvalResult(ok=True, display_value=region.area_title or "Area")
                    self._signatures[region.id] = _region_signature(region)
                    self._results[region.id] = copy.copy(region.result)
                    entry = _pack_cache_entry(region)
                    self._cached_regions[region.id] = entry[0]
                    self._cache_entries[region.id] = entry
                    self._region_values[region.id] = {}
                    self._region_errors[region.id] = {}
                    continue
                prod_vals, prod_errs = self._eval_simple_math(
                    region, env, defined_vars, precision, si_base_default, unit_system
                )
                for k, v in prod_vals.items():
                    env[k] = v
                    defined_vars.add(k)
                    errored_vars.pop(k, None)
                for k, err_info in prod_errs.items():
                    env.pop(k, None)
                    errored_vars[k] = err_info
                self._signatures[region.id] = _region_signature(region)
                self._results[region.id] = copy.copy(region.result) if region.result else EvalResult(ok=True)
                entry = _pack_cache_entry(region)
                self._cached_regions[region.id] = entry[0]
                self._cache_entries[region.id] = entry
                self._region_values[region.id] = prod_vals
                self._region_errors[region.id] = prod_errs

            self._input_ids = [r.id for r in ws.regions]
            self._ws_meta_sig = (precision, origin, si_base_default, unit_system)
            self.last_stats = {
                "mode": "full",
                "evaluated_count": len(ordered_out),
                "skipped_count": 0,
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                "dirty_ids": [r.id for r in ordered_out],
            }
            return ws_out

        # Fallback to full standard evaluator for sheets with plots/solve/program/tables/global_define
        ws_out = evaluate_worksheet(ws)
        ordered_out = _sort_regions(ws_out.regions)
        self._signatures = {r.id: _region_signature(r) for r in ordered_out}
        self._results = {
            r.id: (copy.copy(r.result) if r.result else EvalResult(ok=True)) for r in ordered_out
        }
        self._cached_regions = {r.id: _clone_region_isolated(r) for r in ordered_out}
        self._ws_meta_sig = None  # force full path next time
        self.last_stats = {
            "mode": "full_fallback",
            "evaluated_count": len(ordered_out),
            "skipped_count": 0,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            "dirty_ids": [r.id for r in ordered_out],
        }
        return ws_out

    def evaluate(self, ws: Worksheet) -> Worksheet:
        """Evaluate `ws`, using incremental dirty-subgraph recomputation when possible."""
        if os.environ.get("OPENMATH_IN_ISOLATED_WORKER") != "1":
            hook = _ISOLATED_EVAL_HOOK.get()
            if hook is not None:
                return hook(ws)
        gc_guard = self._ws_meta_sig is not None and len(ws.regions) >= 256 and gc.isenabled()
        if gc_guard:
            gc.disable()
        try:
            return self._evaluate_inner(ws)
        finally:
            if gc_guard:
                gc.enable()

    def _evaluate_inner(self, ws: Worksheet) -> Worksheet:
        t0 = time.perf_counter()
        ordered: list[Region] | None = None
        precision = ws.page_settings.precision or 4
        origin = int(ws.page_settings.origin or 0)
        si_base_default = (ws.metadata or {}).get("source_format") == "mcdx"
        unit_system = str((ws.metadata or {}).get("unit_system") or "si").lower()
        meta_sig = (precision, origin, si_base_default, unit_system)

        # Always compare region content signatures (NEVER skip by object identity, as callers may mutate Region in-place)
        regs_in = ws.regions
        n_in = len(regs_in)
        fast_changed_ids: list[str] | None = None
        region_by_id: dict[str, Region] = {}
        if self._ws_meta_sig == meta_sig and n_in == len(self._input_ids):
            changed_fast: list[str] = []
            layout_ok = True
            sigs_map = self._signatures
            in_ids = self._input_ids
            sig_fn = _region_signature
            for r_cur, exp_id in zip(regs_in, in_ids):
                if r_cur.__dict__["id"] != exp_id:
                    layout_ok = False
                    break
                prev_sig = sigs_map[exp_id]
                cur_sig = sig_fn(r_cur)
                if prev_sig != cur_sig:
                    if prev_sig[2:5] != cur_sig[2:5] or prev_sig[8] != cur_sig[8]:
                        # page/x/y/operator changed -> may affect Mathcad evaluation order
                        layout_ok = False
                        break
                    changed_fast.append(exp_id)
                    region_by_id[exp_id] = r_cur
            if layout_ok:
                fast_changed_ids = changed_fast

        if fast_changed_ids is not None:
            changed_ids = fast_changed_ids
            if not changed_ids:
                ws_out = copy.copy(ws)
                entries_map = self._cache_entries
                cl_sc = _clone_region_scalar
                cl_iso = _clone_region_isolated
                ws_out.regions = [
                    cl_iso(e[0]) if e[5] else cl_sc(e[1], e[2], e[3], e[4])
                    for e in (entries_map[rid] for rid in self._input_ids)
                ]
                self.last_stats = {
                    "mode": "cache_hit",
                    "evaluated_count": 0,
                    "skipped_count": n_in,
                    "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                    "dirty_ids": [],
                }
                return ws_out
            ordered = None
        else:
            ordered = _sort_regions(regs_in)
            new_order_ids = [r.id for r in ordered]
            if self._ws_meta_sig != meta_sig or new_order_ids != self._order_ids:
                self._rebuild_graph(ordered)
                return self._full_evaluate(ws, ordered, t0)

            changed_ids = []
            region_by_id = {r.id: r for r in ordered}
            for r in ordered:
                sig = _region_signature(r)
                if self._signatures.get(r.id) != sig:
                    changed_ids.append(r.id)

            if not changed_ids:
                ws_out = copy.copy(ws)
                cached_map = self._cached_regions
                ws_out.regions = [_clone_region_isolated(cached_map[r.id]) for r in regs_in]
                self.last_stats = {
                    "mode": "cache_hit",
                    "evaluated_count": 0,
                    "skipped_count": len(ordered),
                    "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                    "dirty_ids": [],
                }
                return ws_out

        # Ensure changed regions are still simple scalar math/text/area with unchanged def/ref sets; otherwise rebuild
        for cid in changed_ids:
            r = region_by_id[cid]
            if r.kind not in ("math", "text", "area"):
                ordered = ordered if ordered is not None else _sort_regions(regs_in)
                self._rebuild_graph(ordered)
                return self._full_evaluate(ws, ordered, t0)
            if r.kind == "math":
                new_defs, new_refs, new_simple = _analyze_math_region(r)
                if not new_simple or new_defs != self._region_defines.get(cid) or new_refs != self._region_refs.get(cid):
                    ordered = ordered if ordered is not None else _sort_regions(regs_in)
                    self._rebuild_graph(ordered)
                    return self._full_evaluate(ws, ordered, t0)

        # Compute transitive closure of downstream dirty regions respecting variable redefinition scopes
        order_pos = self._order_pos
        dirty_set: set[str] = set(changed_ids)
        queue: deque[str] = deque(changed_ids)
        while queue:
            cur = queue.popleft()
            cur_pos = order_pos[cur]
            for sym in self._region_defines.get(cur, ()):
                # Find the next redefinition position of `sym` after `cur_pos` (if any)
                prod_positions = self._sym_producer_positions.get(sym, ())
                next_idx = bisect.bisect_right(prod_positions, cur_pos)
                next_redef_pos = prod_positions[next_idx] if next_idx < len(prod_positions) else len(self._order_ids)
                for cons_pos, consumer_id in self._sym_consumers.get(sym, ()):
                    if cur_pos < cons_pos <= next_redef_pos and consumer_id not in dirty_set:
                        dirty_set.add(consumer_id)
                        queue.append(consumer_id)

        dirty_ordered = sorted(dirty_set, key=lambda rid: order_pos[rid])

        # Re-evaluate only dirty regions using exact pre-position lexical snapshots
        updated_regions: dict[str, Region] = {}
        cached_map = self._cached_regions

        for rid in dirty_ordered:
            src_reg = region_by_id.get(rid) or cached_map[rid]
            r_copy = _clone_region_isolated(src_reg)
            pos = order_pos[rid]
            if r_copy.kind == "text":
                r_copy.result = EvalResult(ok=True, display_value=r_copy.text)
                self._region_values[rid] = {}
                self._region_errors[rid] = {}
            elif r_copy.kind == "area":
                r_copy.result = EvalResult(ok=True, display_value=r_copy.area_title or "Area")
                self._region_values[rid] = {}
                self._region_errors[rid] = {}
            else:
                local_env, local_defined = self._build_local_env_for_region(rid, pos)
                prod_vals, prod_errs = self._eval_simple_math(
                    r_copy, local_env, local_defined, precision, si_base_default, unit_system
                )
                self._region_values[rid] = prod_vals
                self._region_errors[rid] = prod_errs
            self._signatures[rid] = _region_signature(r_copy)
            self._results[rid] = copy.copy(r_copy.result) if r_copy.result else EvalResult(ok=True)
            entry = _pack_cache_entry(r_copy)
            cached_map[rid] = entry[0]
            self._cache_entries[rid] = entry
            updated_regions[rid] = r_copy

        ws_out = copy.copy(ws)
        entries_map = self._cache_entries
        cl_sc = _clone_region_scalar
        cl_iso = _clone_region_isolated
        ws_out.regions = [
            updated_regions[rid]
            if rid in updated_regions
            else (
                cl_iso(e[0])
                if e[5]
                else cl_sc(e[1], e[2], e[3], e[4])
            )
            for rid in self._input_ids
            for e in (entries_map[rid],)
        ]
        self.last_stats = {
            "mode": "incremental",
            "evaluated_count": len(dirty_ordered),
            "skipped_count": n_in - len(dirty_ordered),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            "dirty_ids": dirty_ordered,
        }
        return ws_out
