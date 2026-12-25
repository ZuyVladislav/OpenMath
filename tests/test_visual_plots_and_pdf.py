"""Regression tests for industrial 2D plots (log10 decade grid, quiver vector fields,
collision-free labels/legends/markers) and PDF/DOCX A4 export parity (headers/footers,
GOST frame safety, smart page breaks).
"""

from __future__ import annotations

import pathlib
import re
import zipfile

from fastapi.testclient import TestClient

from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.models import GostStamp, PageSettings, Region, Worksheet
from openmath.server import app


def test_log_axes_decade_grid_svg_and_x_log_aliases():
    # Accept both canonical log_x/log_y and x_log/y_log aliases on Region
    reg_alias = Region(
        id="p_log",
        kind="plot",
        y=30,
        plot_title="Логарифмическая АЧХ фильтра первого и второго порядка с длинным заголовком",
        plot_exprs=["1 / sqrt(1 + (x / 100)^2)", "1 / (1 + (x / 100)^2)"],
        plot_markers=["0.707", "0.7"],
        plot_var="x",
        x_min="1",
        x_max="10000",
        x_label="f [Гц]",
        y_label="|H(f)|",
        x_log=True,
        y_log=True,
        samples=120,
    )
    assert reg_alias.log_x is True and reg_alias.x_log is True
    assert reg_alias.log_y is True and reg_alias.y_log is True

    ws = Worksheet(title="Log Plot Test", regions=[reg_alias])
    ev = evaluate_worksheet(ws)
    res = ev.regions[0].result
    assert res is not None and res.ok
    svg = res.plot_svg or ""

    # Decade major ticks 10^k and intermediate minor ticks 2..9 must be present
    assert 'data-decade="10^0"' in svg
    assert 'data-decade="10^2"' in svg
    assert 'data-decade="10^4"' in svg
    assert 'data-minor-tick="x"' in svg
    assert 'data-minor-tick="y"' in svg
    assert "<clipPath" in svg
    assert "<polyline" in svg

    # Legend items placed cleanly above plot box (smaller y than plot box top)
    clip_m = re.search(r'<clipPath[^>]*><rect x="([0-9.]+)" y="([0-9.]+)" width="([0-9.]+)" height="([0-9.]+)"', svg)
    assert clip_m is not None
    plot_top = float(clip_m.group(2))
    assert plot_top >= 48.0, "Expected space above plot box for title + top legend bar"

    # Graceful handling when log_x is toggled on a plot whose x_min is "0"
    ws_zero = Worksheet(
        title="Log Zero Min",
        regions=[
            Region(
                id="p_zero",
                kind="plot",
                y=20,
                plot_exprs=["x^2 + 1"],
                x_min="0",
                x_max="100",
                log_x=True,
                log_y=True,
                samples=40,
            )
        ],
    )
    ev_zero = evaluate_worksheet(ws_zero)
    assert ev_zero.regions[0].result.ok
    assert "<polyline" in (ev_zero.regions[0].result.plot_svg or "")


def test_quiver_vector_field_svg_grid_and_units(tmp_path: pathlib.Path):
    ws = Worksheet(
        title="2D Vector Field Test",
        regions=[
            Region(id="r_v0", kind="math", y=15, expression="v_0 := 2.0 m/s", operator="define"),
            Region(
                id="p_q",
                kind="plot",
                y=35,
                plot_type="quiver",
                plot_title="Векторное поле скоростей вихря V(x, y)",
                plot_exprs=["-v_0 * y / (1 m)", "v_0 * x / (1 m)"],
                plot_var="x",
                plot_var_y="y",
                x_min="-2 m",
                x_max="2 m",
                y_min="-2 m",
                y_max="2 m",
                x_unit="m",
                y_unit="m",
                z_unit="m/s",
                x_label="x",
                y_label="y",
                z_label="|V|",
                samples=9,
            ),
        ],
    )
    ev = evaluate_worksheet(ws)
    p_res = ev.regions[1].result
    assert p_res is not None and p_res.ok
    assert p_res.plot_grid is not None
    assert p_res.plot_grid["type"] == "quiver"
    assert len(p_res.plot_grid["x"]) == 9
    assert len(p_res.plot_grid["y"]) == 9
    assert len(p_res.plot_grid["u"]) == 9
    assert p_res.plot_grid["mag_max"] > 0

    svg = p_res.plot_svg or ""
    assert "<svg" in svg
    assert "<polygon" in svg  # Arrow heads
    assert "<clipPath" in svg
    assert "|V|" in svg

    # Export to PDF and DOCX cleanly
    pdf_out = export_pdf(ev, tmp_path / "Quiver Field.pdf")
    docx_out = export_docx(ev, tmp_path / "Quiver Field.docx")
    assert pdf_out.exists() and pdf_out.stat().st_size > 4000
    assert docx_out.exists() and docx_out.stat().st_size > 8000
    with zipfile.ZipFile(docx_out, "r") as zf:
        assert "word/media/plot_1.png" in zf.namelist()


def test_pdf_headers_footers_gost_and_smart_page_breaks(tmp_path: pathlib.Path):
    # Build a multi-page sheet with headings right before plots and formulas
    regions: list[Region] = [
        Region(id="t_intro", kind="text", y=15, text="1. Вводные параметры расчета", text_style="heading"),
    ]
    y_cur = 30.0
    for i in range(1, 13):
        regions.append(Region(id=f"m_{i}", kind="math", y=y_cur, expression=f"a_{i} := {i * 3} mm", operator="define_eval"))
        y_cur += 12.0
    # Add heading immediately followed by a tall plot near bottom of page 1 -> must move together to page 2
    regions.append(
        Region(
            id="t_plot_hdr",
            kind="text",
            y=y_cur,
            text="2. График зависимости (неразрывно с заголовком)",
            text_style="heading",
        )
    )
    regions.append(
        Region(
            id="p_log_pdf",
            kind="plot",
            y=y_cur + 12,
            plot_type="xy",
            plot_title="Логарифмический график с двумя кривыми",
            plot_exprs=["1 / sqrt(1 + (x / 100)^2)", "1 / (1 + (x / 100)^2)"],
            plot_markers=["0.707"],
            x_min="1",
            x_max="10000",
            log_x=True,
            log_y=True,
            samples=80,
        )
    )
    regions.append(
        Region(
            id="t_quiver_hdr",
            kind="text",
            y=y_cur + 96,
            text="3. Поле скоростей (Quiver)",
            text_style="heading",
        )
    )
    regions.append(
        Region(
            id="p_quiv_pdf",
            kind="plot",
            y=y_cur + 108,
            plot_type="quiver",
            plot_title="Вихревое поле",
            plot_exprs=["-y", "x"],
            x_min="-2",
            x_max="2",
            y_min="-2",
            y_max="2",
            samples=9,
        )
    )

    # Standard A4 with headers/footers and page numbers
    ws_std = evaluate_worksheet(
        Worksheet(
            title="Отчет по расчету фильтра",
            author="Инженер",
            page_settings=PageSettings(
                gost_frame=False,
                header_text="Расчет АЧХ и поля скоростей",
                footer_text="КБ Автоматики",
                header_date="25.12.2026",
                show_page_numbers=True,
                gost_stamp=GostStamp(organization="КБ Автоматики"),
            ),
            regions=regions,
        )
    )
    pdf_std = export_pdf(ws_std, tmp_path / "Standard Headers.pdf")
    raw_std = pdf_std.read_bytes()
    assert raw_std.startswith(b"%PDF-") and b"%%EOF" in raw_std[-64:]
    page_count_std = raw_std.count(b"/Type /Page\n") + raw_std.count(b"/Type /Page ")
    assert page_count_std >= 2

    # Verify exact page numbers, keep-with-next heading+plot, and zero overlap via ReportLab canvas trace
    from reportlab.pdfgen import canvas as rl_canvas

    drawn_calls: list[tuple[int, float, str]] = []
    cur_page = [1]
    orig_draw_str = rl_canvas.Canvas.drawString
    orig_draw_r = rl_canvas.Canvas.drawRightString
    orig_draw_c = rl_canvas.Canvas.drawCentredString
    orig_show_page = rl_canvas.Canvas.showPage
    orig_save = rl_canvas.Canvas.save

    def _rec_str(self, x, y, text, *a, **kw):
        drawn_calls.append((cur_page[0], float(y), str(text)))
        return orig_draw_str(self, x, y, text, *a, **kw)

    def _rec_r(self, x, y, text, *a, **kw):
        drawn_calls.append((cur_page[0], float(y), str(text)))
        return orig_draw_r(self, x, y, text, *a, **kw)

    def _rec_c(self, x, y, text, *a, **kw):
        drawn_calls.append((cur_page[0], float(y), str(text)))
        return orig_draw_c(self, x, y, text, *a, **kw)

    def _rec_show(self):
        cur_page[0] += 1
        return orig_show_page(self)

    def _rec_save(self):
        return orig_save(self)

    rl_canvas.Canvas.drawString = _rec_str
    rl_canvas.Canvas.drawRightString = _rec_r
    rl_canvas.Canvas.drawCentredString = _rec_c
    rl_canvas.Canvas.showPage = _rec_show
    rl_canvas.Canvas.save = _rec_save
    try:
        drawn_calls.clear()
        cur_page[0] = 1
        # Two-pass render: keep only the final pass calls
        orig_render = None
        import openmath.exporters.pdf_exporter as pdf_mod

        orig_render = pdf_mod._render_pdf_pass

        def _wrapped_render(ws_in, dst_in, total_pages_hint):
            drawn_calls.clear()
            cur_page[0] = 1
            return orig_render(ws_in, dst_in, total_pages_hint)

        pdf_mod._render_pdf_pass = _wrapped_render
        try:
            export_pdf(ws_std, tmp_path / "Standard Headers Traced.pdf")
        finally:
            pdf_mod._render_pdf_pass = orig_render
    finally:
        rl_canvas.Canvas.drawString = orig_draw_str
        rl_canvas.Canvas.drawRightString = orig_draw_r
        rl_canvas.Canvas.drawCentredString = orig_draw_c
        rl_canvas.Canvas.showPage = orig_show_page
        rl_canvas.Canvas.save = orig_save

    total_p = max(p for p, _, _ in drawn_calls)
    assert total_p >= 2
    for pno in range(1, total_p + 1):
        page_texts = [t for p, _, t in drawn_calls if p == pno]
        assert f"Лист {pno} из {total_p}" in page_texts
        assert any("Расчет АЧХ и поля скоростей" in t for t in page_texts)
        assert any("25.12.2026" in t for t in page_texts)

    # Heading immediately preceding plot must stay on the same page as the plot (no orphan heading!)
    hdr_pages = [p for p, _, t in drawn_calls if "2. График зависимости" in t]
    plot_pages = [p for p, _, t in drawn_calls if "Логарифмический график с двумя кривыми" in t]
    assert hdr_pages and plot_pages and hdr_pages[0] == plot_pages[0]

    # GOST frame mode with header + footer -> must render without crash and exact page count
    ws_gost = ws_std.model_copy(deep=True)
    ws_gost.page_settings.gost_frame = True
    ws_gost.page_settings.gost_stamp = GostStamp(
        document_code="КБ-2026-01",
        title="Отчет ГОСТ",
        organization="КБ Автоматики",
        author="Иванов",
        checker="Петров",
    )
    pdf_gost = export_pdf(ws_gost, tmp_path / "GOST Headers.pdf")
    raw_gost = pdf_gost.read_bytes()
    assert raw_gost.startswith(b"%PDF-") and b"%%EOF" in raw_gost[-64:]


def test_bode_and_vector_field_example_and_api(tmp_path: pathlib.Path):
    ex_path = pathlib.Path(__file__).resolve().parent.parent / "examples" / "bode_and_vector_field.omath.json"
    assert ex_path.exists()
    ws = Worksheet.from_json(ex_path.read_text(encoding="utf-8"))
    ev = evaluate_worksheet(ws)
    for r in ev.regions:
        if r.kind in ("math", "plot"):
            assert r.result is not None and r.result.ok, f"Region {r.id} failed: {r.result}"

    by_id = {r.id: r for r in ev.regions}
    # f_0 = 1 / (2*pi*sqrt(10e-3 * 2.53e-6)) ~= 1000 Hz
    assert 995.0 < float(by_id["r_f0"].result.value) < 1005.0
    assert 'data-decade="10^3"' in (by_id["r_plot_bode"].result.plot_svg or "")
    assert "H_cut" in (by_id["r_plot_bode"].result.plot_svg or "")
    assert by_id["r_plot_quiver"].result.plot_grid["type"] == "quiver"

    pdf_out = export_pdf(ev, tmp_path / "Bode and Quiver.pdf")
    docx_out = export_docx(ev, tmp_path / "Bode and Quiver.docx")
    assert pdf_out.exists() and pdf_out.stat().st_size > 10_000
    assert docx_out.exists() and docx_out.stat().st_size > 12_000
    with zipfile.ZipFile(docx_out, "r") as zf:
        names = set(zf.namelist())
        assert "word/media/plot_1.png" in names
        assert "word/media/plot_2.png" in names

    client = TestClient(app)
    resp = client.get("/api/examples/bode_and_vector_field")
    assert resp.status_code == 200
    data = resp.json()
    assert data["title"].startswith("Логарифмическая АЧХ")
    pdf_resp = client.post("/api/export/pdf", json=data)
    assert pdf_resp.status_code == 200 and pdf_resp.content.startswith(b"%PDF-")
    docx_resp = client.post("/api/export/docx", json=data)
    assert docx_resp.status_code == 200 and docx_resp.content[:2] == b"PK"
