"""Reproducible performance & stress benchmark for OpenMath.

Measures:
1. Large dependent worksheet evaluation with Pint physical units (500 and 1000 formulas):
   wall-clock eval time (`eval_ms`) and peak Python heap allocation (`tracemalloc`, MB).
2. Vector PDF and native OMML DOCX export timing on a realistic engineering sheet.
3. Concurrent REST API load (`POST /api/evaluate`, 50 concurrent requests):
   p50/p95 latency (ms) and error rate.

Usage:
    python tools/stress_benchmark.py --json
    python tools/stress_benchmark.py --write-doc docs/PERFORMANCE.md
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import pathlib
import platform
import statistics
import sys
import tempfile
import time
import tracemalloc
from typing import Any

from fastapi.testclient import TestClient

from openmath import __version__
from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.models import PageSettings, Region, Worksheet
from openmath.server import app


def build_dependent_chain_worksheet(n_formulas: int) -> Worksheet:
    """Build a synthetic worksheet with `n_formulas` chained Pint-unit equations."""
    regions: list[Region] = [
        Region(
            id="r_0",
            kind="math",
            page=1,
            x=25.0,
            y=16.0,
            width=160.0,
            expression="v_0 := 10.0 m",
            operator="define",
            alias="v_0",
            alias_role="input",
        ),
        Region(
            id="r_step",
            kind="math",
            page=1,
            x=25.0,
            y=34.0,
            width=160.0,
            expression="dv := 0.25 m",
            operator="define",
            alias="dv",
            alias_role="input",
        ),
    ]
    for i in range(1, max(2, int(n_formulas))):
        slot = i + 1  # slot 0 = v_0 (y=16), slot 1 = dv (y=34), slot 2+ = v_1..
        page = 1 + (slot // 14)
        y = 16.0 + (slot % 14) * 18.0
        if i % 5 == 0:
            expr = f"v_{i} := (v_{i - 1} + dv) * 1.001"
        else:
            expr = f"v_{i} := v_{i - 1} + dv"
        regions.append(
            Region(
                id=f"r_{i}",
                kind="math",
                page=page,
                x=25.0,
                y=y,
                width=160.0,
                expression=expr,
                operator="define_eval",
                result_unit="m",
                alias=f"v_{i}",
                show_substitution=False,
            )
        )
    return Worksheet(
        title=f"Stress Benchmark ({n_formulas} dependent Pint formulas)",
        page_settings=PageSettings(paper_size="A4", orientation="portrait", precision=4),
        regions=regions,
    )


def benchmark_chain(n_formulas: int) -> dict[str, Any]:
    """Run dependent-chain evaluation benchmark and capture eval_ms and tracemalloc peak MB."""
    ws = build_dependent_chain_worksheet(n_formulas)
    tracemalloc.start()
    t0 = time.perf_counter()
    ws_eval = evaluate_worksheet(ws)
    eval_ms = (time.perf_counter() - t0) * 1000.0
    _cur, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    ok_count = sum(1 for r in ws_eval.regions if r.result and r.result.ok)
    err_count = sum(1 for r in ws_eval.regions if r.result and not r.result.ok)
    return {
        "formulas": n_formulas,
        "regions_total": len(ws_eval.regions),
        "ok_count": ok_count,
        "error_count": err_count,
        "eval_ms": round(eval_ms, 2),
        "ms_per_formula": round(eval_ms / max(1, n_formulas), 3),
        "peak_ram_mb": round(peak_bytes / (1024 * 1024), 2),
    }


def benchmark_exports(n_formulas: int = 80) -> dict[str, Any]:
    """Measure PDF and DOCX export wall-clock times on an evaluated multi-page sheet."""
    ws_eval = evaluate_worksheet(build_dependent_chain_worksheet(n_formulas))
    with tempfile.TemporaryDirectory(prefix="openmath_bench_") as tmp:
        tmp_dir = pathlib.Path(tmp)
        pdf_p = tmp_dir / "bench.pdf"
        docx_p = tmp_dir / "bench.docx"

        t0 = time.perf_counter()
        export_pdf(ws_eval, pdf_p)
        pdf_ms = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        export_docx(ws_eval, docx_p)
        docx_ms = (time.perf_counter() - t1) * 1000.0

        return {
            "formulas": n_formulas,
            "pdf_ms": round(pdf_ms, 2),
            "pdf_kb": round(pdf_p.stat().st_size / 1024.0, 1),
            "docx_ms": round(docx_ms, 2),
            "docx_kb": round(docx_p.stat().st_size / 1024.0, 1),
        }


def benchmark_concurrent_api(n_requests: int = 50, workers: int = 8) -> dict[str, Any]:
    """Execute concurrent `POST /api/evaluate` requests against FastAPI app and compute p50/p95."""
    ws_payload = build_dependent_chain_worksheet(25).model_dump()
    client = TestClient(app)
    latencies_ms: list[float] = []
    errors = 0

    def _one_call(_idx: int) -> tuple[bool, float]:
        t0 = time.perf_counter()
        resp = client.post("/api/evaluate", json=ws_payload)
        dt = (time.perf_counter() - t0) * 1000.0
        ok = resp.status_code == 200 and all(
            (r.get("result") or {}).get("ok", True) for r in resp.json().get("regions", [])
        )
        return ok, dt

    t_start = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for ok, dt in pool.map(_one_call, range(n_requests)):
            if not ok:
                errors += 1
            latencies_ms.append(dt)
    wall_ms = (time.perf_counter() - t_start) * 1000.0

    lat_sorted = sorted(latencies_ms)
    p50 = statistics.median(lat_sorted)
    p95_idx = min(len(lat_sorted) - 1, int(round(0.95 * (len(lat_sorted) - 1))))
    p95 = lat_sorted[p95_idx]

    return {
        "requests": n_requests,
        "workers": workers,
        "errors": errors,
        "wall_ms": round(wall_ms, 2),
        "p50_ms": round(p50, 2),
        "p95_ms": round(p95, 2),
        "rps": round(n_requests / max(1e-6, wall_ms / 1000.0), 1),
    }


def run_all_benchmarks(*, quick: bool = False) -> dict[str, Any]:
    sizes = (100,) if quick else (500, 1000)
    api_reqs = 10 if quick else 50
    export_n = 30 if quick else 100

    chains = [benchmark_chain(n) for n in sizes]
    exports = benchmark_exports(export_n)
    api = benchmark_concurrent_api(n_requests=api_reqs, workers=min(8, api_reqs))

    return {
        "openmath_version": __version__,
        "python_version": platform.python_version(),
        "os": f"{platform.system()} {platform.release()}",
        "chains": chains,
        "exports": exports,
        "concurrent_api": api,
    }


def format_performance_markdown(report: dict[str, Any]) -> str:
    lines: list[str] = [
        "# OpenMath Performance & Stress Benchmark",
        "",
        "Reproducible benchmark results generated by `python tools/stress_benchmark.py`.",
        "",
        f"- **OpenMath version:** `{report['openmath_version']}`",
        f"- **Runtime:** Python `{report['python_version']}` on `{report['os']}`",
        "",
        "## 1. Dependent Pint-Unit Formula Chains",
        "",
        "| Formulas | Evaluated OK | Errors | Eval Time (ms) | ms / formula | Peak Heap (MB, tracemalloc) |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    for c in report["chains"]:
        lines.append(
            f"| {c['formulas']} | {c['ok_count']} | {c['error_count']} | "
            f"{c['eval_ms']:.2f} | {c['ms_per_formula']:.3f} | {c['peak_ram_mb']:.2f} |"
        )

    ex = report["exports"]
    lines.extend(
        [
            "",
            "## 2. Document Export Pipeline (Multi-page Vector PDF & Native OMML DOCX)",
            "",
            f"Measured on a {ex['formulas']}-formula evaluated worksheet:",
            "",
            "| Format | Export Time (ms) | Output Size (KB) |",
            "|---|---:|---:|",
            f"| PDF (ReportLab vector) | {ex['pdf_ms']:.2f} | {ex['pdf_kb']:.1f} |",
            f"| DOCX (native OMML) | {ex['docx_ms']:.2f} | {ex['docx_kb']:.1f} |",
        ]
    )

    api = report["concurrent_api"]
    lines.extend(
        [
            "",
            "## 3. Concurrent REST API Load (`POST /api/evaluate`)",
            "",
            "| Requests | Workers | Errors | Wall Time (ms) | p50 (ms) | p95 (ms) | Throughput (req/s) |",
            "|---:|---:|---:|---:|---:|---:|---:|",
            f"| {api['requests']} | {api['workers']} | {api['errors']} | "
            f"{api['wall_ms']:.2f} | {api['p50_ms']:.2f} | {api['p95_ms']:.2f} | {api['rps']:.1f} |",
            "",
            "## Reproducing",
            "",
            "```bash",
            "python tools/stress_benchmark.py --json",
            "python tools/stress_benchmark.py --write-doc docs/PERFORMANCE.md",
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OpenMath stress & performance benchmark")
    parser.add_argument("--quick", action="store_true", help="Run a lightweight benchmark for CI smoke checks")
    parser.add_argument("--json", dest="as_json", action="store_true", help="Print raw JSON metrics")
    parser.add_argument("--write-doc", dest="write_doc", default="", help="Write Markdown report to target path")
    args = parser.parse_args(argv)

    report = run_all_benchmarks(quick=bool(args.quick))
    if args.write_doc:
        dst = pathlib.Path(args.write_doc)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(format_performance_markdown(report), encoding="utf-8", newline="\n")
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_performance_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
