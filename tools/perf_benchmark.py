"""Performance and scale benchmark for OpenMath core engine, batch engine, and exporters.

Measures:
1. Reactive evaluation of a 250-formula worksheet with Pint physical units.
2. Batch recalculation of 25 variants (+ summary.csv, summary.xlsx, summary.json).
3. Export timings for PDF, DOCX (native OMML), and MCDX (XSD-valid OPC archive).
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import tempfile
import time
from typing import Any

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from openmath.batch import batch_variants, load_template
from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.mcdx.writer import write_mcdx
from openmath.models import Region, Worksheet


def build_synthetic_pint_sheet(n_formulas: int = 250) -> Worksheet:
    """Build a deterministic engineering worksheet with `n_formulas` Pint-unit formulas."""
    regions: list[Region] = [
        Region(id="in_q", kind="math", page=1, x=20, y=15, width=80, expression="q0 := 12 kN/m", operator="define", alias="q0", alias_role="input"),
        Region(id="in_L", kind="math", page=1, x=110, y=15, width=80, expression="L0 := 4.5 m", operator="define", alias="L0", alias_role="input"),
        Region(id="in_W", kind="math", page=1, x=20, y=30, width=80, expression="W0 := 250 cm^3", operator="define", alias="W0", alias_role="input"),
    ]
    remaining = max(1, n_formulas - 3)
    for idx in range(1, remaining + 1):
        page = 1 + idx // 16
        y = 18.0 + (idx % 16) * 14.0
        kind_mod = idx % 3
        if kind_mod == 1:
            expr = f"M_{idx} := (q0 * (1 + {idx % 7} * 0.02)) * L0^2 / 8"
            unit = "kN*m"
        elif kind_mod == 2:
            prev_m = idx - 1
            expr = f"sig_{idx} := M_{prev_m} / W0"
            unit = "MPa"
        else:
            prev_s = idx - 1
            expr = f"k_{idx} := (240 MPa) / sig_{prev_s}"
            unit = ""
        regions.append(
            Region(
                id=f"f_{idx}",
                kind="math",
                page=page,
                x=20.0,
                y=y,
                width=165.0,
                expression=expr,
                operator="define_eval",
                result_unit=unit,
                show_substitution=False,
            )
        )
    return Worksheet(title=f"Performance Benchmark ({n_formulas} Pint formulas)", regions=regions)


def run_perf_benchmark(
    *,
    n_formulas: int = 250,
    n_variants: int = 25,
) -> dict[str, Any]:
    """Run full performance benchmark suite and return structured timings in seconds."""
    # 1. 250-formula Pint evaluation
    ws_big = build_synthetic_pint_sheet(n_formulas)
    t0 = time.perf_counter()
    ws_big_eval = evaluate_worksheet(ws_big)
    eval_sec = time.perf_counter() - t0
    ok_count = sum(1 for r in ws_big_eval.regions if r.result and r.result.ok)

    # 2. 25-variant batch recalculation on real shaft example
    shaft_tpl = _REPO_ROOT / "examples" / "shaft_machine_design.omath.json"
    variants = [
        {"name": f"Вариант {i}", "inputs": {"P": {"value": 10 + i * 1.5, "units": "kW"}}}
        for i in range(1, n_variants + 1)
    ]

    with tempfile.TemporaryDirectory(prefix="openmath_perf_") as tmp:
        tmp_p = pathlib.Path(tmp)

        t1 = time.perf_counter()
        summary = batch_variants(
            template=shaft_tpl,
            variants=variants,
            out_dir=tmp_p / "batch",
            outputs=["d_calc", "d_std", "tau_fact"],
            formats=("omath",),
        )
        batch_sec = time.perf_counter() - t1

        # 3. Single-sheet exports (PDF, DOCX, MCDX)
        ws_ex = evaluate_worksheet(load_template(shaft_tpl))

        t2 = time.perf_counter()
        pdf_path = tmp_p / "shaft.pdf"
        export_pdf(ws_ex, pdf_path)
        pdf_sec = time.perf_counter() - t2

        t3 = time.perf_counter()
        docx_path = tmp_p / "shaft.docx"
        export_docx(ws_ex, docx_path)
        docx_sec = time.perf_counter() - t3

        t4 = time.perf_counter()
        mcdx_path = tmp_p / "shaft.mcdx"
        write_mcdx(ws_ex, mcdx_path)
        mcdx_sec = time.perf_counter() - t4

        return {
            "n_formulas": n_formulas,
            "formulas_ok": ok_count,
            "eval_sec": round(eval_sec, 4),
            "ms_per_formula": round((eval_sec * 1000.0) / max(1, n_formulas), 3),
            "n_variants": n_variants,
            "variants_generated": len(summary),
            "batch_sec": round(batch_sec, 4),
            "export_pdf_sec": round(pdf_sec, 4),
            "export_pdf_bytes": pdf_path.stat().st_size,
            "export_docx_sec": round(docx_sec, 4),
            "export_docx_bytes": docx_path.stat().st_size,
            "export_mcdx_sec": round(mcdx_sec, 4),
            "export_mcdx_bytes": mcdx_path.stat().st_size,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OpenMath performance & scale benchmark")
    parser.add_argument("--formulas", type=int, default=250)
    parser.add_argument("--variants", type=int, default=25)
    parser.add_argument("--json", dest="as_json", action="store_true")
    args = parser.parse_args(argv)

    result = run_perf_benchmark(n_formulas=args.formulas, n_variants=args.variants)
    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(
            f"OpenMath Perf Benchmark:\n"
            f"  Eval {result['n_formulas']} Pint formulas : {result['eval_sec']:.3f}s "
            f"({result['ms_per_formula']:.2f} ms/formula, ok={result['formulas_ok']}/{result['n_formulas']})\n"
            f"  Batch {result['n_variants']} variants       : {result['batch_sec']:.3f}s\n"
            f"  Export PDF                : {result['export_pdf_sec']:.3f}s ({result['export_pdf_bytes']} B)\n"
            f"  Export DOCX (OMML)        : {result['export_docx_sec']:.3f}s ({result['export_docx_bytes']} B)\n"
            f"  Export MCDX               : {result['export_mcdx_sec']:.3f}s ({result['export_mcdx_bytes']} B)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
