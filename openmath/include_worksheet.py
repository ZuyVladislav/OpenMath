"""Multi-sheet project support (`Include Worksheet`) with cycle and depth protection.

Allows worksheets to reference external `.omath.json` or `.mcdx` sheets via:
- `metadata["includes"]`: list of relative/absolute file paths prepended before sheet regions
- Inline math region directive: `include("path/to/sheet.omath.json")`

Zero GPL dependencies.
"""

from __future__ import annotations

import pathlib
import re
from typing import Any

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.models import Region, Worksheet

_INCLUDE_DIRECTIVE_RE = re.compile(
    r'^\s*include\s*\(\s*["\']([^"\']+)["\']\s*\)\s*$',
    re.IGNORECASE,
)


class CircularIncludeError(ValueError):
    """Raised when a worksheet include graph contains a cycle."""


def _load_any_worksheet(path: pathlib.Path) -> Worksheet:
    suf = path.suffix.lower()
    if suf == ".mcdx":
        return read_mcdx(path)
    return Worksheet.model_validate_json(path.read_text(encoding="utf-8"))


def _resolve_include_path(
    raw_ref: str,
    base_dir: pathlib.Path,
    allowed_root: pathlib.Path | None,
) -> pathlib.Path:
    cand = pathlib.Path(raw_ref)
    resolved = cand.resolve() if cand.is_absolute() else (base_dir / cand).resolve()
    if allowed_root is not None:
        root_r = allowed_root.resolve()
        try:
            resolved.relative_to(root_r)
        except ValueError as exc:
            raise ValueError(f"Include path escapes allowed root: {raw_ref!r}") from exc
    if not resolved.exists():
        raise FileNotFoundError(f"Included worksheet not found: {resolved}")
    return resolved


def resolve_worksheet_includes(
    worksheet: Worksheet,
    base_dir: str | pathlib.Path | None = None,
    *,
    allowed_root: str | pathlib.Path | None = None,
    max_depth: int = 8,
    _stack: tuple[pathlib.Path, ...] = (),
    _depth: int = 0,
    _current_path: pathlib.Path | None = None,
) -> tuple[Worksheet, list[str]]:
    """Expand all worksheet includes in evaluation order, returning `(merged_ws, included_paths)`."""
    if _depth > max_depth:
        raise ValueError(f"Worksheet include depth exceeded max_depth={max_depth}")

    bdir = pathlib.Path(base_dir).resolve() if base_dir is not None else pathlib.Path.cwd().resolve()
    aroot = pathlib.Path(allowed_root).resolve() if allowed_root is not None else None
    stack = _stack + ((_current_path.resolve(),) if _current_path is not None else ())
    included_log: list[str] = []
    merged_regions: list[Region] = []
    inc_seq = 0

    def _expand_ref(ref_str: str, anchor_page: int, anchor_y: float) -> None:
        nonlocal inc_seq
        inc_path = _resolve_include_path(ref_str, bdir, aroot)
        if inc_path in stack:
            chain = " -> ".join(p.name for p in (*stack, inc_path))
            raise CircularIncludeError(f"Circular worksheet include detected: {chain}")
        sub_ws = _load_any_worksheet(inc_path)
        expanded_sub, sub_log = resolve_worksheet_includes(
            sub_ws,
            base_dir=inc_path.parent,
            allowed_root=aroot,
            max_depth=max_depth,
            _stack=stack,
            _depth=_depth + 1,
            _current_path=inc_path,
        )
        included_log.append(str(inc_path))
        included_log.extend(sub_log)
        for j, sr in enumerate(expanded_sub.regions):
            if sr.kind in ("math", "table", "solve", "program"):
                merged_regions.append(
                    sr.model_copy(
                        update={
                            "id": f"inc{inc_seq}_{j}_{sr.id}",
                            "page": anchor_page,
                            "y": round(anchor_y + 0.0001 * (j + 1), 5),
                        }
                    )
                )
        inc_seq += 1

    # 1. Header-level metadata["includes"]
    meta_includes: Any = (worksheet.metadata or {}).get("includes") or []
    if isinstance(meta_includes, list):
        for item in meta_includes:
            if isinstance(item, str) and item.strip():
                _expand_ref(item.strip(), anchor_page=1, anchor_y=0.1)

    # 2. Inline include("...") directives inside math regions
    for reg in worksheet.regions:
        if reg.kind == "math" and reg.expression:
            m = _INCLUDE_DIRECTIVE_RE.match(reg.expression)
            if m:
                _expand_ref(m.group(1), anchor_page=reg.page or 1, anchor_y=reg.y)
                continue
        merged_regions.append(reg)

    meta = dict(worksheet.metadata or {})
    if included_log:
        meta["resolved_includes"] = included_log
    merged = worksheet.model_copy(update={"regions": merged_regions, "metadata": meta})
    return merged, included_log


def evaluate_with_includes(
    source: Worksheet | str | pathlib.Path,
    base_dir: str | pathlib.Path | None = None,
    *,
    allowed_root: str | pathlib.Path | None = None,
    max_depth: int = 8,
) -> tuple[Worksheet, list[str]]:
    """Load (if path), resolve all nested `Include Worksheet` links, and evaluate."""
    if isinstance(source, (str, pathlib.Path)):
        p = pathlib.Path(source).resolve()
        ws = _load_any_worksheet(p)
        merged, inc_log = resolve_worksheet_includes(
            ws,
            base_dir=base_dir or p.parent,
            allowed_root=allowed_root,
            max_depth=max_depth,
            _current_path=p,
        )
    else:
        merged, inc_log = resolve_worksheet_includes(
            source,
            base_dir=base_dir,
            allowed_root=allowed_root,
            max_depth=max_depth,
        )
    return evaluate_worksheet(merged), inc_log
