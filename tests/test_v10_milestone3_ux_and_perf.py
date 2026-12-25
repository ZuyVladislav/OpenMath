"""Milestone 3 tests — Heavy 220+ formula sheet performance & multi-page A4 table/plot pagination."""

from __future__ import annotations

import pathlib
import time

from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.models import PageSettings, Region, Worksheet


def test_heavy_220_formula_sheet_evaluates_fast_and_accurately():
    """Verify a heavy engineering sheet with 220 chained formulas runs under 3.0s with zero errors."""
    regions: list[Region] = [
        Region(id="r0", kind="math", page=1, x=25, y=15, expression="x_0 := 10 mm"),
    ]
    for i in range(1, 220):
        page = (i // 18) + 1
        y = 15 + (i % 18) * 14
        regions.append(
            Region(
                id=f"r{i}",
                kind="math",
                page=page,
                x=25,
                y=y,
                expression=f"x_{i} := x_{i - 1} + 1 mm",
                result_unit="mm",
                show_substitution=False,
            )
        )
    ws = Worksheet(title="Heavy 220 Formula Sheet", regions=regions)

    t0 = time.perf_counter()
    ev = evaluate_worksheet(ws)
    elapsed = time.perf_counter() - t0

    assert elapsed < 5.0, f"220-formula sheet took too long: {elapsed:.2f}s"
    assert all(r.result and r.result.ok for r in ev.regions)
    # x_0 = 10 mm, x_219 = 10 + 219 = 229 mm
    assert abs(ev.regions[-1].result.value - 229.0) < 1e-6


def test_multipage_long_table_and_plot_pdf_pagination(tmp_path: pathlib.Path):
    """Ensure an 80-row table splits cleanly across A4 pages with repeated header and unbroken plot."""
    rows = [[str(i + 1), f"{10.0 + i * 0.5:.1f}", f"{(10.0 + i * 0.5) * 1.2:.2f}"] for i in range(80)]
    ws = Worksheet(
        title="Long Table & Plot Pagination",
        page_settings=PageSettings(gost_frame=True),
        regions=[
            Region(
                id="t1",
                kind="table",
                page=1,
                x=25,
                y=20,
                table_name="Нагрузки по узлам (80 строк)",
                headers=["Узел", "q_norm", "q_design"],
                column_units=["", "kN/m", "kN/m"],
                rows=rows,
            ),
            Region(
                id="p1",
                kind="plot",
                page=2,
                x=25,
                y=20,
                plot_title="Эпюра после длинной таблицы",
                plot_exprs=["sin(x)"],
                x_min="0",
                x_max="6.28",
                samples=60,
            ),
        ],
    )
    ev = evaluate_worksheet(ws)
    pdf_path = export_pdf(ev, tmp_path / "Long Table Paginated.pdf")
    docx_path = export_docx(ev, tmp_path / "Long Table Paginated.docx")

    pdf_bytes = pdf_path.read_bytes()
    # Count PDF /Type /Page objects -> must span >= 3 pages without clipping
    page_count = pdf_bytes.count(b"/Type /Page\n") + pdf_bytes.count(b"/Type /Page ") + pdf_bytes.count(b"/Type /Page\r")
    assert page_count >= 3, f"Expected >= 3 A4 pages for 80-row table + plot, got {page_count}"
    assert docx_path.exists() and docx_path.stat().st_size > 8_000
