"""2D (multi-curve, dual-Y, markers, log), Contour, and 3D Surface vector SVG plots."""

from __future__ import annotations

import html
import math
from typing import Any, Callable

import numpy as np
import pint

from openmath.models import Region
from openmath.units import format_unit_short, get_ureg, parse_unit


def _nice_ticks(vmin: float, vmax: float, count: int = 6) -> list[float]:
    """Generate clean human-readable engineering axis ticks."""
    if not math.isfinite(vmin) or not math.isfinite(vmax):
        return [0.0, 1.0]
    if abs(vmax - vmin) < 1e-12:
        delta = abs(vmin) * 0.1 if vmin != 0 else 1.0
        vmin -= delta
        vmax += delta
    span = vmax - vmin
    raw_step = span / max(count - 1, 1)
    mag = 10 ** math.floor(math.log10(raw_step))
    norm = raw_step / mag
    if norm <= 1.5:
        step = 1.0 * mag
    elif norm <= 3.0:
        step = 2.0 * mag
    elif norm <= 7.0:
        step = 5.0 * mag
    else:
        step = 10.0 * mag
    start = math.floor(vmin / step) * step
    end = math.ceil(vmax / step) * step
    ticks = []
    cur = start
    guard = 0
    while cur <= end + step * 1e-6 and guard < 40:
        ticks.append(0.0 if abs(cur) < 1e-12 * step else cur)
        cur += step
        guard += 1
    return ticks


def _fmt_tick(v: float) -> str:
    if abs(v) == 0:
        return "0"
    if abs(v) >= 1e4 or (0 < abs(v) < 1e-3):
        return f"{v:.2e}"
    return f"{v:.4g}"


def _colormap_engineering(t: float) -> tuple[int, int, int]:
    """Clean perceptual engineering colormap (deep navy -> teal -> warm amber -> crimson)."""
    t = max(0.0, min(1.0, t))
    stops = [
        (0.00, (32, 74, 135)),
        (0.35, (44, 148, 158)),
        (0.68, (232, 189, 78)),
        (1.00, (186, 44, 44)),
    ]
    for i in range(len(stops) - 1):
        t0, c0 = stops[i]
        t1, c1 = stops[i + 1]
        if t <= t1:
            f = (t - t0) / max(t1 - t0, 1e-9)
            return (
                int(round(c0[0] + f * (c1[0] - c0[0]))),
                int(round(c0[1] + f * (c1[1] - c0[1]))),
                int(round(c0[2] + f * (c1[2] - c0[2]))),
            )
    return stops[-1][1]


def _rgb_hex(rgb: tuple[int, int, int]) -> str:
    return f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"


def build_plot_svg(
    series: list[dict[str, Any]],
    title: str = "",
    x_label: str = "x",
    y_label: str = "y",
    width: int = 560,
    height: int = 300,
    log_x: bool = False,
    log_y: bool = False,
    secondary_series: list[dict[str, Any]] | None = None,
    y2_label: str = "",
    markers: list[dict[str, Any]] | None = None,
) -> str:
    """Render a crisp 2D vector SVG plot (multi-curve, dual-Y axis, markers, log10)."""
    sec = [s for s in (secondary_series or []) if s.get("x") and s.get("y")]
    has_y2 = len(sec) > 0
    pad_l = 64
    pad_r = 66 if has_y2 else 24
    pad_t = 34 if title else 18
    pad_b = 46
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    def _tx(v: float) -> float:
        return math.log10(v) if log_x else v

    def _ty(v: float) -> float:
        return math.log10(v) if log_y else v

    all_x = [
        pt
        for s in (series + sec)
        for pt in s.get("x", [])
        if math.isfinite(pt) and (not log_x or pt > 0)
    ]
    all_y = [pt for s in series for pt in s.get("y", []) if math.isfinite(pt) and (not log_y or pt > 0)]
    for mk in markers or []:
        mv = mk.get("value")
        if isinstance(mv, (int, float)) and math.isfinite(mv) and (not log_y or mv > 0):
            all_y.append(float(mv))

    if not all_x or not all_y:
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">'
            f'<rect x="0" y="0" width="{width}" height="{height}" fill="#FFFFFF" stroke="#000000" stroke-width="1"/>'
            f'<text x="{width/2}" y="{height/2}" text-anchor="middle" font-family="Arial, sans-serif" font-size="13" fill="#333333">No finite plot data</text>'
            "</svg>"
        )

    xmin, xmax = min(_tx(v) for v in all_x), max(_tx(v) for v in all_x)
    ymin, ymax = min(_ty(v) for v in all_y), max(_ty(v) for v in all_y)
    if abs(xmax - xmin) < 1e-12:
        xmin -= 1.0
        xmax += 1.0
    if abs(ymax - ymin) < 1e-12:
        pad = abs(ymin) * 0.1 if ymin != 0 else 1.0
        ymin -= pad
        ymax += pad
    else:
        ypad = (ymax - ymin) * 0.06
        ymin = max(0.0, ymin - ypad) if (not log_y and ymin >= 0) else (ymin - ypad)
        ymax += ypad

    xticks = _nice_ticks(xmin, xmax, 6)
    yticks = _nice_ticks(ymin, ymax, 5)
    xmin_d, xmax_d = min(xmin, xticks[0]), max(xmax, xticks[-1])
    ymin_d, ymax_d = min(ymin, yticks[0]), max(ymax, yticks[-1])

    def sx(xv: float) -> float:
        return pad_l + (xv - xmin_d) / (xmax_d - xmin_d) * plot_w

    def sy(yv: float) -> float:
        return pad_t + plot_h - (yv - ymin_d) / (ymax_d - ymin_d) * plot_h

    # Secondary Y-axis range
    y2_ticks: list[float] = []
    y2_min_d, y2_max_d = 0.0, 1.0
    if has_y2:
        all_y2 = [pt for s in sec for pt in s.get("y", []) if math.isfinite(pt)]
        y2min, y2max = min(all_y2), max(all_y2)
        if abs(y2max - y2min) < 1e-12:
            d2 = abs(y2min) * 0.1 if y2min != 0 else 1.0
            y2min -= d2
            y2max += d2
        else:
            p2 = (y2max - y2min) * 0.06
            y2min = max(0.0, y2min - p2) if y2min >= 0 else (y2min - p2)
            y2max += p2
        y2_ticks = _nice_ticks(y2min, y2max, 5)
        y2_min_d, y2_max_d = min(y2min, y2_ticks[0]), max(y2max, y2_ticks[-1])

    def sy2(yv: float) -> float:
        return pad_t + plot_h - (yv - y2_min_d) / max(y2_max_d - y2_min_d, 1e-12) * plot_h

    colors = ["#111111", "#1B4F72", "#1E6B3A", "#6C3483", "#A04000"]
    sec_colors = ["#B02A37", "#0D6EFD", "#9C27B0"]
    dash_patterns = ["", "6,3", "2,2", "8,3,2,3", "4,4"]

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="#FFFFFF"/>',
    ]

    if title:
        lines.append(
            f'<text x="{pad_l + plot_w / 2:.1f}" y="20" text-anchor="middle" '
            f'font-family="Arial, DejaVu Sans, sans-serif" font-size="13" font-weight="bold" fill="#000000">'
            f"{html.escape(title)}</text>"
        )

    # Fine gridlines
    for xt in xticks:
        xp = sx(xt)
        if pad_l - 0.5 <= xp <= pad_l + plot_w + 0.5:
            lbl = _fmt_tick(10 ** xt) if log_x else _fmt_tick(xt)
            lines.append(
                f'<line x1="{xp:.1f}" y1="{pad_t}" x2="{xp:.1f}" y2="{pad_t + plot_h}" '
                f'stroke="#DCDCDC" stroke-width="0.75"/>'
            )
            lines.append(
                f'<text x="{xp:.1f}" y="{pad_t + plot_h + 15}" text-anchor="middle" '
                f'font-family="Arial, DejaVu Sans, sans-serif" font-size="10" fill="#111111">{lbl}</text>'
            )

    for yt in yticks:
        yp = sy(yt)
        if pad_t - 0.5 <= yp <= pad_t + plot_h + 0.5:
            lbl = _fmt_tick(10 ** yt) if log_y else _fmt_tick(yt)
            lines.append(
                f'<line x1="{pad_l}" y1="{yp:.1f}" x2="{pad_l + plot_w}" y2="{yp:.1f}" '
                f'stroke="#DCDCDC" stroke-width="0.75"/>'
            )
            lines.append(
                f'<text x="{pad_l - 7}" y="{yp + 3.5:.1f}" text-anchor="end" '
                f'font-family="Arial, DejaVu Sans, sans-serif" font-size="10" fill="#111111">{lbl}</text>'
            )

    # Secondary Y ticks (right side)
    if has_y2:
        for y2t in y2_ticks:
            yp = sy2(y2t)
            if pad_t - 0.5 <= yp <= pad_t + plot_h + 0.5:
                lines.append(
                    f'<line x1="{pad_l + plot_w}" y1="{yp:.1f}" x2="{pad_l + plot_w + 4}" y2="{yp:.1f}" '
                    f'stroke="#B02A37" stroke-width="1"/>'
                )
                lines.append(
                    f'<text x="{pad_l + plot_w + 7}" y="{yp + 3.5:.1f}" text-anchor="start" '
                    f'font-family="Arial, DejaVu Sans, sans-serif" font-size="10" fill="#B02A37">{_fmt_tick(y2t)}</text>'
                )

    # Zero axes if inside range (linear mode)
    if not log_y and ymin_d < 0 < ymax_d:
        y0 = sy(0.0)
        lines.append(f'<line x1="{pad_l}" y1="{y0:.1f}" x2="{pad_l + plot_w}" y2="{y0:.1f}" stroke="#777777" stroke-width="1"/>')
    if not log_x and xmin_d < 0 < xmax_d:
        x0 = sx(0.0)
        lines.append(f'<line x1="{x0:.1f}" y1="{pad_t}" x2="{x0:.1f}" y2="{pad_t + plot_h}" stroke="#777777" stroke-width="1"/>')

    # Horizontal limit/tolerance markers
    for mk in markers or []:
        mv = mk.get("value")
        if not isinstance(mv, (int, float)) or not math.isfinite(mv) or (log_y and mv <= 0):
            continue
        yp = sy(_ty(float(mv)))
        if pad_t <= yp <= pad_t + plot_h:
            lines.append(
                f'<line x1="{pad_l}" y1="{yp:.1f}" x2="{pad_l + plot_w}" y2="{yp:.1f}" '
                f'stroke="#C62828" stroke-width="1.2" stroke-dasharray="5,4"/>'
            )
            mk_lbl = str(mk.get("label", _fmt_tick(float(mv))))
            lines.append(
                f'<text x="{pad_l + plot_w - 4}" y="{yp - 4:.1f}" text-anchor="end" '
                f'font-family="Arial, DejaVu Sans, sans-serif" font-size="9.5" font-weight="bold" fill="#C62828">'
                f"{html.escape(mk_lbl)}</text>"
            )

    # Outer plot box
    lines.append(
        f'<rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{plot_h}" '
        f'fill="none" stroke="#000000" stroke-width="1.2"/>'
    )

    # Primary curves
    for idx, s in enumerate(series):
        xs = s.get("x", [])
        ys = s.get("y", [])
        pts = [
            f"{sx(_tx(xv)):.2f},{sy(_ty(yv)):.2f}"
            for xv, yv in zip(xs, ys)
            if math.isfinite(xv) and math.isfinite(yv) and (not log_x or xv > 0) and (not log_y or yv > 0)
        ]
        if len(pts) >= 2:
            col = colors[idx % len(colors)]
            dash = dash_patterns[idx % len(dash_patterns)]
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            lines.append(
                f'<polyline fill="none" stroke="{col}" stroke-width="1.8"{dash_attr} points="{" ".join(pts)}"/>'
            )

    # Secondary curves (right Y-axis)
    for idx, s in enumerate(sec):
        xs = s.get("x", [])
        ys = s.get("y", [])
        pts = [
            f"{sx(_tx(xv)):.2f},{sy2(yv):.2f}"
            for xv, yv in zip(xs, ys)
            if math.isfinite(xv) and math.isfinite(yv) and (not log_x or xv > 0)
        ]
        if len(pts) >= 2:
            col = sec_colors[idx % len(sec_colors)]
            lines.append(
                f'<polyline fill="none" stroke="{col}" stroke-width="1.8" stroke-dasharray="6,3" points="{" ".join(pts)}"/>'
            )

    # Legend (if multiple series or dual Y)
    total_curves = len(series) + len(sec)
    if total_curves > 1:
        leg_x = pad_l + 10
        leg_y = pad_t + 13
        row_i = 0
        for idx, s in enumerate(series):
            col = colors[idx % len(colors)]
            dash = dash_patterns[idx % len(dash_patterns)]
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            ly = leg_y + row_i * 14
            lines.append(
                f'<line x1="{leg_x}" y1="{ly - 3}" x2="{leg_x + 18}" y2="{ly - 3}" '
                f'stroke="{col}" stroke-width="1.8"{dash_attr}/>'
            )
            lines.append(
                f'<text x="{leg_x + 24}" y="{ly}" font-family="Arial, DejaVu Sans, sans-serif" '
                f'font-size="9.5" fill="#111111">{html.escape(str(s.get("label", f"y{idx+1}")))}</text>'
            )
            row_i += 1
        for idx, s in enumerate(sec):
            col = sec_colors[idx % len(sec_colors)]
            ly = leg_y + row_i * 14
            lines.append(
                f'<line x1="{leg_x}" y1="{ly - 3}" x2="{leg_x + 18}" y2="{ly - 3}" '
                f'stroke="{col}" stroke-width="1.8" stroke-dasharray="6,3"/>'
            )
            lines.append(
                f'<text x="{leg_x + 24}" y="{ly}" font-family="Arial, DejaVu Sans, sans-serif" '
                f'font-size="9.5" fill="#B02A37">{html.escape(str(s.get("label", f"y2_{idx+1}")))} [Y2]</text>'
            )
            row_i += 1

    # Axis labels
    lines.append(
        f'<text x="{pad_l + plot_w / 2:.1f}" y="{height - 10}" text-anchor="middle" '
        f'font-family="Arial, DejaVu Sans, sans-serif" font-size="11" fill="#000000">{html.escape(x_label)}</text>'
    )
    lines.append(
        f'<text x="16" y="{pad_t + plot_h / 2:.1f}" text-anchor="middle" '
        f'transform="rotate(-90 16 {pad_t + plot_h / 2:.1f})" '
        f'font-family="Arial, DejaVu Sans, sans-serif" font-size="11" fill="#000000">{html.escape(y_label)}</text>'
    )
    if has_y2 and y2_label:
        rx = width - 14
        lines.append(
            f'<text x="{rx}" y="{pad_t + plot_h / 2:.1f}" text-anchor="middle" '
            f'transform="rotate(90 {rx} {pad_t + plot_h / 2:.1f})" '
            f'font-family="Arial, DejaVu Sans, sans-serif" font-size="11" fill="#B02A37">{html.escape(y2_label)}</text>'
        )
    lines.append("</svg>")
    return "\n".join(lines)


def _marching_segments(
    xs: list[float],
    ys: list[float],
    z_mat: list[list[float]],
    level: float,
) -> list[tuple[float, float, float, float]]:
    """Extract isoline segments at `level` via marching squares."""
    segs: list[tuple[float, float, float, float]] = []
    ny = len(ys)
    nx = len(xs)
    for j in range(ny - 1):
        y0, y1 = ys[j], ys[j + 1]
        for i in range(nx - 1):
            x0, x1 = xs[i], xs[i + 1]
            z00 = z_mat[j][i]
            z10 = z_mat[j][i + 1]
            z11 = z_mat[j + 1][i + 1]
            z01 = z_mat[j + 1][i]
            if not (math.isfinite(z00) and math.isfinite(z10) and math.isfinite(z11) and math.isfinite(z01)):
                continue
            pts: list[tuple[float, float]] = []
            # Bottom (z00 -> z10)
            if (z00 < level) != (z10 < level):
                t = (level - z00) / (z10 - z00)
                pts.append((x0 + t * (x1 - x0), y0))
            # Right (z10 -> z11)
            if (z10 < level) != (z11 < level):
                t = (level - z10) / (z11 - z10)
                pts.append((x1, y0 + t * (y1 - y0)))
            # Top (z01 -> z11)
            if (z01 < level) != (z11 < level):
                t = (level - z01) / (z11 - z01)
                pts.append((x0 + t * (x1 - x0), y1))
            # Left (z00 -> z01)
            if (z00 < level) != (z01 < level):
                t = (level - z00) / (z01 - z00)
                pts.append((x0, y0 + t * (y1 - y0)))
            if len(pts) == 2:
                segs.append((pts[0][0], pts[0][1], pts[1][0], pts[1][1]))
            elif len(pts) == 4:
                segs.append((pts[0][0], pts[0][1], pts[1][0], pts[1][1]))
                segs.append((pts[2][0], pts[2][1], pts[3][0], pts[3][1]))
    return segs


def build_contour_svg(
    xs: list[float],
    ys: list[float],
    z_mat: list[list[float]],
    title: str = "",
    x_label: str = "x",
    y_label: str = "y",
    z_label: str = "z",
    width: int = 560,
    height: int = 330,
) -> str:
    """Render a vector SVG contour & filled heatmap plot with colorbar."""
    pad_l, pad_r, pad_t, pad_b = 62, 86, 34 if title else 18, 46
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    finite_z = [z for row in z_mat for z in row if math.isfinite(z)]
    if not xs or not ys or not finite_z:
        return build_plot_svg([], title=title, x_label=x_label, y_label=y_label, width=width, height=height)

    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    zmin, zmax = min(finite_z), max(finite_z)
    zspan = max(zmax - zmin, 1e-12)

    def sx(xv: float) -> float:
        return pad_l + (xv - xmin) / max(xmax - xmin, 1e-12) * plot_w

    def sy(yv: float) -> float:
        return pad_t + plot_h - (yv - ymin) / max(ymax - ymin, 1e-12) * plot_h

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="#FFFFFF"/>',
    ]
    if title:
        lines.append(
            f'<text x="{pad_l + plot_w / 2:.1f}" y="20" text-anchor="middle" '
            f'font-family="Arial, DejaVu Sans, sans-serif" font-size="13" font-weight="bold" fill="#000000">'
            f"{html.escape(title)}</text>"
        )

    # Filled grid cells
    ny, nx = len(ys), len(xs)
    for j in range(ny - 1):
        py_top = sy(ys[j + 1])
        py_bot = sy(ys[j])
        ch = max(0.5, py_bot - py_top + 0.4)
        for i in range(nx - 1):
            zc = 0.25 * (z_mat[j][i] + z_mat[j][i + 1] + z_mat[j + 1][i] + z_mat[j + 1][i + 1])
            if not math.isfinite(zc):
                continue
            px_l = sx(xs[i])
            px_r = sx(xs[i + 1])
            cw = max(0.5, px_r - px_l + 0.4)
            col = _rgb_hex(_colormap_engineering((zc - zmin) / zspan))
            lines.append(
                f'<rect x="{px_l:.2f}" y="{py_top:.2f}" width="{cw:.2f}" height="{ch:.2f}" fill="{col}" fill-opacity="0.82"/>'
            )

    # Contour isolines (9 levels)
    for k in range(1, 10):
        lvl = zmin + zspan * k / 10.0
        for x0, y0, x1, y1 in _marching_segments(xs, ys, z_mat, lvl):
            lines.append(
                f'<line x1="{sx(x0):.2f}" y1="{sy(y0):.2f}" x2="{sx(x1):.2f}" y2="{sy(y1):.2f}" '
                f'stroke="#111111" stroke-width="0.8" stroke-opacity="0.72"/>'
            )

    # Frame & ticks
    lines.append(f'<rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{plot_h}" fill="none" stroke="#000000" stroke-width="1.2"/>')
    for xt in _nice_ticks(xmin, xmax, 5):
        xp = sx(xt)
        if pad_l - 0.5 <= xp <= pad_l + plot_w + 0.5:
            lines.append(f'<line x1="{xp:.1f}" y1="{pad_t + plot_h}" x2="{xp:.1f}" y2="{pad_t + plot_h + 4}" stroke="#000000" stroke-width="1"/>')
            lines.append(f'<text x="{xp:.1f}" y="{pad_t + plot_h + 15}" text-anchor="middle" font-family="Arial, sans-serif" font-size="10" fill="#111111">{_fmt_tick(xt)}</text>')
    for yt in _nice_ticks(ymin, ymax, 5):
        yp = sy(yt)
        if pad_t - 0.5 <= yp <= pad_t + plot_h + 0.5:
            lines.append(f'<line x1="{pad_l - 4}" y1="{yp:.1f}" x2="{pad_l}" y2="{yp:.1f}" stroke="#000000" stroke-width="1"/>')
            lines.append(f'<text x="{pad_l - 7}" y="{yp + 3.5:.1f}" text-anchor="end" font-family="Arial, sans-serif" font-size="10" fill="#111111">{_fmt_tick(yt)}</text>')

    # Colorbar on the right
    cb_x = pad_l + plot_w + 16
    cb_w = 14
    steps = 28
    for s_i in range(steps):
        t = s_i / (steps - 1)
        cy = pad_t + plot_h - (s_i + 1) * (plot_h / steps)
        lines.append(
            f'<rect x="{cb_x}" y="{cy:.2f}" width="{cb_w}" height="{plot_h / steps + 0.5:.2f}" '
            f'fill="{_rgb_hex(_colormap_engineering(t))}" fill-opacity="0.88"/>'
        )
    lines.append(f'<rect x="{cb_x}" y="{pad_t}" width="{cb_w}" height="{plot_h}" fill="none" stroke="#000000" stroke-width="0.9"/>')
    for frac in (0.0, 0.5, 1.0):
        zv = zmin + frac * zspan
        zy = pad_t + plot_h - frac * plot_h
        lines.append(f'<text x="{cb_x + cb_w + 5}" y="{zy + 3.5:.1f}" font-family="Arial, sans-serif" font-size="9.5" fill="#111111">{_fmt_tick(zv)}</text>')
    lines.append(
        f'<text x="{cb_x + cb_w / 2:.1f}" y="{pad_t - 5}" text-anchor="middle" '
        f'font-family="Arial, sans-serif" font-size="9.5" font-weight="bold" fill="#111111">{html.escape(z_label)}</text>'
    )

    lines.append(
        f'<text x="{pad_l + plot_w / 2:.1f}" y="{height - 10}" text-anchor="middle" '
        f'font-family="Arial, sans-serif" font-size="11" fill="#000000">{html.escape(x_label)}</text>'
    )
    lines.append(
        f'<text x="16" y="{pad_t + plot_h / 2:.1f}" text-anchor="middle" '
        f'transform="rotate(-90 16 {pad_t + plot_h / 2:.1f})" '
        f'font-family="Arial, sans-serif" font-size="11" fill="#000000">{html.escape(y_label)}</text>'
    )
    lines.append("</svg>")
    return "\n".join(lines)


def build_surface3d_svg(
    xs: list[float],
    ys: list[float],
    z_mat: list[list[float]],
    title: str = "",
    x_label: str = "x",
    y_label: str = "y",
    z_label: str = "z",
    azimuth: float = 40.0,
    elevation: float = 28.0,
    width: int = 560,
    height: int = 340,
) -> str:
    """Render a crisp 3D vector surface plot (painter's algorithm polygons + 3D axes)."""
    finite_z = [z for row in z_mat for z in row if math.isfinite(z)]
    if not xs or not ys or not finite_z:
        return build_plot_svg([], title=title, x_label=x_label, y_label=y_label, width=width, height=height)

    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    zmin, zmax = min(finite_z), max(finite_z)
    xspan = max(xmax - xmin, 1e-12)
    yspan = max(ymax - ymin, 1e-12)
    zspan = max(zmax - zmin, 1e-12)

    az = math.radians(azimuth)
    el = math.radians(elevation)
    cos_a, sin_a = math.cos(az), math.sin(az)
    cos_e, sin_e = math.cos(el), math.sin(el)

    cx = width * 0.45
    cy = height * 0.59
    scale = min(width, height) * 0.34

    def proj(nx: float, ny: float, nz: float) -> tuple[float, float, float]:
        # Normalized [-1, 1] coordinates
        xr = nx * cos_a - ny * sin_a
        yr = nx * sin_a + ny * cos_a
        sx_p = cx + xr * scale
        sy_p = cy - (nz * cos_e - yr * sin_e) * scale
        depth = yr * cos_e + nz * sin_e
        return sx_p, sy_p, depth

    def norm_pt(xv: float, yv: float, zv: float) -> tuple[float, float, float]:
        return (
            2.0 * (xv - xmin) / xspan - 1.0,
            2.0 * (yv - ymin) / yspan - 1.0,
            1.4 * (zv - zmin) / zspan - 0.7,
        )

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="#FFFFFF"/>',
    ]
    if title:
        lines.append(
            f'<text x="{width / 2:.1f}" y="20" text-anchor="middle" '
            f'font-family="Arial, DejaVu Sans, sans-serif" font-size="13" font-weight="bold" fill="#000000">'
            f"{html.escape(title)}</text>"
        )

    # Back 3D wireframe box edges (base plane at z=-0.7)
    base_corners = [proj(-1, -1, -0.7), proj(1, -1, -0.7), proj(1, 1, -0.7), proj(-1, 1, -0.7)]
    base_pts = " ".join(f"{p[0]:.1f},{p[1]:.1f}" for p in base_corners)
    lines.append(f'<polygon points="{base_pts}" fill="#FAFAFA" stroke="#BDBDBD" stroke-width="0.9"/>')
    # Vertical z-axis at (-1, -1)
    zb0 = proj(-1, -1, -0.7)
    zb1 = proj(-1, -1, 0.7)
    lines.append(f'<line x1="{zb0[0]:.1f}" y1="{zb0[1]:.1f}" x2="{zb1[0]:.1f}" y2="{zb1[1]:.1f}" stroke="#555555" stroke-width="1"/>')

    # Collect quads & sort back-to-front (painter's algorithm)
    quads: list[tuple[float, str, str]] = []
    ny_len, nx_len = len(ys), len(xs)
    for j in range(ny_len - 1):
        for i in range(nx_len - 1):
            z00 = z_mat[j][i]
            z10 = z_mat[j][i + 1]
            z11 = z_mat[j + 1][i + 1]
            z01 = z_mat[j + 1][i]
            if not (math.isfinite(z00) and math.isfinite(z10) and math.isfinite(z11) and math.isfinite(z01)):
                continue
            p00 = proj(*norm_pt(xs[i], ys[j], z00))
            p10 = proj(*norm_pt(xs[i + 1], ys[j], z10))
            p11 = proj(*norm_pt(xs[i + 1], ys[j + 1], z11))
            p01 = proj(*norm_pt(xs[i], ys[j + 1], z01))
            avg_depth = 0.25 * (p00[2] + p10[2] + p11[2] + p01[2])
            z_avg = 0.25 * (z00 + z10 + z11 + z01)
            col = _rgb_hex(_colormap_engineering((z_avg - zmin) / zspan))
            pts_str = f"{p00[0]:.1f},{p00[1]:.1f} {p10[0]:.1f},{p10[1]:.1f} {p11[0]:.1f},{p11[1]:.1f} {p01[0]:.1f},{p01[1]:.1f}"
            quads.append((avg_depth, pts_str, col))

    quads.sort(key=lambda q: q[0], reverse=True)
    for _d, pts_str, col in quads:
        lines.append(
            f'<polygon points="{pts_str}" fill="{col}" fill-opacity="0.86" stroke="#1A1A1A" stroke-width="0.45"/>'
        )

    # Axis labels
    px_lbl = proj(0.0, -1.25, -0.75)
    py_lbl = proj(1.25, 0.0, -0.75)
    pz_lbl = proj(-1.12, -1.12, 0.82)
    pz_y = max(40.0, pz_lbl[1])
    lines.append(f'<text x="{px_lbl[0]:.1f}" y="{px_lbl[1]:.1f}" text-anchor="middle" font-family="Arial, sans-serif" font-size="10.5" fill="#111111">{html.escape(x_label)} [{_fmt_tick(xmin)}..{_fmt_tick(xmax)}]</text>')
    lines.append(f'<text x="{py_lbl[0]:.1f}" y="{py_lbl[1]:.1f}" text-anchor="middle" font-family="Arial, sans-serif" font-size="10.5" fill="#111111">{html.escape(y_label)} [{_fmt_tick(ymin)}..{_fmt_tick(ymax)}]</text>')
    lines.append(f'<text x="{pz_lbl[0]:.1f}" y="{pz_y:.1f}" text-anchor="middle" font-family="Arial, sans-serif" font-size="10.5" font-weight="bold" fill="#111111">{html.escape(z_label)}</text>')

    # Colorbar on the right
    cb_x = width - 74
    cb_y = 44
    cb_h = height - 88
    cb_w = 13
    steps = 24
    for s_i in range(steps):
        t = s_i / (steps - 1)
        cy_s = cb_y + cb_h - (s_i + 1) * (cb_h / steps)
        lines.append(
            f'<rect x="{cb_x}" y="{cy_s:.2f}" width="{cb_w}" height="{cb_h / steps + 0.5:.2f}" '
            f'fill="{_rgb_hex(_colormap_engineering(t))}" fill-opacity="0.88"/>'
        )
    lines.append(f'<rect x="{cb_x}" y="{cb_y}" width="{cb_w}" height="{cb_h}" fill="none" stroke="#000000" stroke-width="0.9"/>')
    for frac in (0.0, 0.5, 1.0):
        zv = zmin + frac * zspan
        zy = cb_y + cb_h - frac * cb_h
        lines.append(f'<text x="{cb_x + cb_w + 5}" y="{zy + 3.5:.1f}" font-family="Arial, sans-serif" font-size="9.5" fill="#111111">{_fmt_tick(zv)}</text>')

    lines.append("</svg>")
    return "\n".join(lines)


def _extract_range(
    expr_min: str,
    expr_max: str,
    unit_override: str,
    eval_expr: Callable[[str, dict[str, Any]], Any],
    env: dict[str, Any],
) -> tuple[float, float, pint.Unit | None]:
    v0 = eval_expr(expr_min or "0", env)
    v1 = eval_expr(expr_max or "10", env)
    u_obj = parse_unit(unit_override) if unit_override else None
    if isinstance(v0, pint.Quantity):
        if u_obj is None:
            u_obj = v0.units
        f0 = float(v0.to(u_obj).magnitude)
    else:
        f0 = float(v0)
    if isinstance(v1, pint.Quantity):
        if u_obj is None:
            u_obj = v1.units
        f1 = float(v1.to(u_obj).magnitude)
    else:
        f1 = float(v1)
    return f0, f1, u_obj


def evaluate_plot_region(
    region: Region,
    eval_expr: Callable[[str, dict[str, Any]], Any],
    env: dict[str, Any],
) -> tuple[list[dict[str, Any]], str, dict[str, Any] | None]:
    """Sample 2D XY (multi-curve + dual-Y + markers), Contour, or 3D Surface plots."""
    ureg = get_ureg()
    ptype = region.plot_type or "xy"

    # --- Contour & 3D Surface plots z = f(x, y) ---
    if ptype in ("contour", "surface3d"):
        x0, x1, x_unit_obj = _extract_range(region.x_min or "-3", region.x_max or "3", region.x_unit, eval_expr, env)
        y0, y1, y_unit_obj = _extract_range(region.y_min or "-3", region.y_max or "3", region.y_unit, eval_expr, env)
        grid_n = max(12, min(int(region.samples or 24), 36))
        if grid_n > 36:
            grid_n = 28
        xs = [round(float(v), 6) for v in np.linspace(x0, x1, grid_n)]
        ys = [round(float(v), 6) for v in np.linspace(y0, y1, grid_n)]

        expr = (region.plot_exprs[0] if region.plot_exprs else "sin(x)*cos(y)").strip()
        z_unit_obj = parse_unit(region.z_unit) if region.z_unit else None
        detected_z_unit = z_unit_obj
        z_mat: list[list[float]] = []

        vx = region.plot_var or "x"
        vy = region.plot_var_y or "y"
        for yv in ys:
            row_z: list[float] = []
            for xv in xs:
                local_env = dict(env)
                local_env[vx] = ureg.Quantity(float(xv), x_unit_obj) if x_unit_obj is not None else float(xv)
                local_env[vy] = ureg.Quantity(float(yv), y_unit_obj) if y_unit_obj is not None else float(yv)
                try:
                    zv = eval_expr(expr, local_env)
                    if isinstance(zv, pint.Quantity):
                        if detected_z_unit is None:
                            detected_z_unit = zv.units
                        z_num = float(zv.to(detected_z_unit).magnitude)
                    else:
                        z_num = float(zv)
                    row_z.append(round(z_num, 6) if math.isfinite(z_num) else float("nan"))
                except Exception:
                    row_z.append(float("nan"))
            z_mat.append(row_z)

        x_u = format_unit_short(x_unit_obj) if x_unit_obj is not None else ""
        y_u = format_unit_short(y_unit_obj) if y_unit_obj is not None else ""
        z_u = format_unit_short(detected_z_unit) if detected_z_unit is not None else ""
        xl = f"{region.x_label} [{x_u}]" if x_u and "[" not in region.x_label else region.x_label
        yl = f"{region.y_label} [{y_u}]" if y_u and "[" not in region.y_label else region.y_label
        zl = f"{region.z_label} [{z_u}]" if z_u and "[" not in region.z_label else region.z_label

        if ptype == "contour":
            svg = build_contour_svg(xs, ys, z_mat, title=region.plot_title, x_label=xl, y_label=yl, z_label=zl)
        else:
            svg = build_surface3d_svg(
                xs,
                ys,
                z_mat,
                title=region.plot_title,
                x_label=xl,
                y_label=yl,
                z_label=zl,
                azimuth=float(region.azimuth),
                elevation=float(region.elevation),
            )
        finite_z = [z for row in z_mat for z in row if math.isfinite(z)]
        grid_payload = {
            "type": ptype,
            "x": xs,
            "y": ys,
            "z": [[None if not math.isfinite(z) else z for z in row] for row in z_mat],
            "x_unit": x_u,
            "y_unit": y_u,
            "z_unit": z_u,
            "z_min": min(finite_z) if finite_z else 0.0,
            "z_max": max(finite_z) if finite_z else 0.0,
        }
        return [], svg, grid_payload

    # --- Standard 2D XY plot (multi-curve + optional dual-Y + markers) ---
    x0, x1, x_unit_obj = _extract_range(region.x_min or "0", region.x_max or "10", region.x_unit, eval_expr, env)
    n = max(10, min(int(region.samples or 120), 1000))
    if region.log_x and x0 > 0 and x1 > 0:
        grid = np.geomspace(x0, x1, n)
    else:
        grid = np.linspace(x0, x1, n)

    y_unit_obj = parse_unit(region.y_unit) if region.y_unit else None
    detected_y_unit: pint.Unit | None = y_unit_obj
    series: list[dict[str, Any]] = []

    for expr in region.plot_exprs:
        xs_c: list[float] = []
        ys_c: list[float] = []
        for xv in grid:
            local_env = dict(env)
            local_env[region.plot_var or "x"] = (
                ureg.Quantity(float(xv), x_unit_obj) if x_unit_obj is not None else float(xv)
            )
            try:
                yv = eval_expr(expr, local_env)
                if isinstance(yv, pint.Quantity):
                    if detected_y_unit is None:
                        detected_y_unit = yv.units
                    y_num = float(yv.to(detected_y_unit).magnitude)
                else:
                    y_num = float(yv)
                if math.isfinite(y_num):
                    xs_c.append(round(float(xv), 6))
                    ys_c.append(round(y_num, 6))
            except Exception:
                continue
        series.append({"label": expr, "x": xs_c, "y": ys_c, "axis": "y1"})

    # Secondary Y-axis series
    y2_unit_obj = parse_unit(region.y2_unit) if region.y2_unit else None
    detected_y2_unit: pint.Unit | None = y2_unit_obj
    sec_series: list[dict[str, Any]] = []
    for expr in region.plot_secondary_exprs:
        xs_c = []
        ys_c = []
        for xv in grid:
            local_env = dict(env)
            local_env[region.plot_var or "x"] = (
                ureg.Quantity(float(xv), x_unit_obj) if x_unit_obj is not None else float(xv)
            )
            try:
                yv = eval_expr(expr, local_env)
                if isinstance(yv, pint.Quantity):
                    if detected_y2_unit is None:
                        detected_y2_unit = yv.units
                    y_num = float(yv.to(detected_y2_unit).magnitude)
                else:
                    y_num = float(yv)
                if math.isfinite(y_num):
                    xs_c.append(round(float(xv), 6))
                    ys_c.append(round(y_num, 6))
            except Exception:
                continue
        sec_series.append({"label": expr, "x": xs_c, "y": ys_c, "axis": "y2"})

    # Horizontal markers (tolerance / allowable limits)
    marker_objs: list[dict[str, Any]] = []
    for mk_expr in region.plot_markers:
        try:
            mv = eval_expr(mk_expr, env)
            if isinstance(mv, pint.Quantity):
                m_num = float(mv.to(detected_y_unit).magnitude) if detected_y_unit is not None else float(mv.magnitude)
            else:
                m_num = float(mv)
            if math.isfinite(m_num):
                u_txt = format_unit_short(detected_y_unit) if detected_y_unit is not None else ""
                lbl = f"{mk_expr} = {_fmt_tick(m_num)} {u_txt}".strip()
                marker_objs.append({"label": lbl, "value": round(m_num, 6)})
        except Exception:
            continue

    x_u_str = format_unit_short(x_unit_obj) if x_unit_obj is not None else ""
    y_u_str = format_unit_short(detected_y_unit) if detected_y_unit is not None else ""
    y2_u_str = format_unit_short(detected_y2_unit) if detected_y2_unit is not None else ""
    xl = f"{region.x_label} [{x_u_str}]" if x_u_str and "[" not in region.x_label else region.x_label
    yl = f"{region.y_label} [{y_u_str}]" if y_u_str and "[" not in region.y_label else region.y_label
    y2l_base = region.y2_label or (region.plot_secondary_exprs[0] if region.plot_secondary_exprs else "")
    y2l = f"{y2l_base} [{y2_u_str}]" if y2_u_str and y2l_base and "[" not in y2l_base else y2l_base

    svg = build_plot_svg(
        series,
        title=region.plot_title,
        x_label=xl,
        y_label=yl,
        log_x=bool(region.log_x),
        log_y=bool(region.log_y),
        secondary_series=sec_series,
        y2_label=y2l,
        markers=marker_objs,
    )
    all_series = series + sec_series
    return all_series, svg, None
