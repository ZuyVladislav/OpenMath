"""2D plot evaluation and crisp publication-grade vector SVG generation."""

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


def build_plot_svg(
    series: list[dict[str, Any]],
    title: str = "",
    x_label: str = "x",
    y_label: str = "y",
    width: int = 560,
    height: int = 300,
    log_x: bool = False,
    log_y: bool = False,
) -> str:
    """Render a crisp vector SVG plot (supports linear and log10 axes, no gray fills)."""
    pad_l, pad_r, pad_t, pad_b = 64, 24, 34 if title else 18, 46
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    def _tx(v: float) -> float:
        return math.log10(v) if log_x else v

    def _ty(v: float) -> float:
        return math.log10(v) if log_y else v

    all_x = [pt for s in series for pt in s.get("x", []) if math.isfinite(pt) and (not log_x or pt > 0)]
    all_y = [pt for s in series for pt in s.get("y", []) if math.isfinite(pt) and (not log_y or pt > 0)]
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

    colors = ["#111111", "#1B4F72", "#8E1B1B", "#1E6B3A", "#6C3483"]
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

    # Zero axes if inside range (linear mode)
    if not log_y and ymin_d < 0 < ymax_d:
        y0 = sy(0.0)
        lines.append(f'<line x1="{pad_l}" y1="{y0:.1f}" x2="{pad_l + plot_w}" y2="{y0:.1f}" stroke="#777777" stroke-width="1"/>')
    if not log_x and xmin_d < 0 < xmax_d:
        x0 = sx(0.0)
        lines.append(f'<line x1="{x0:.1f}" y1="{pad_t}" x2="{x0:.1f}" y2="{pad_t + plot_h}" stroke="#777777" stroke-width="1"/>')

    # Outer plot box
    lines.append(
        f'<rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{plot_h}" '
        f'fill="none" stroke="#000000" stroke-width="1.2"/>'
    )

    # Curves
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

    # Legend (if multiple series)
    if len(series) > 1:
        leg_x = pad_l + 10
        leg_y = pad_t + 12
        for idx, s in enumerate(series):
            col = colors[idx % len(colors)]
            dash = dash_patterns[idx % len(dash_patterns)]
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            ly = leg_y + idx * 15
            lines.append(
                f'<line x1="{leg_x}" y1="{ly - 3}" x2="{leg_x + 18}" y2="{ly - 3}" '
                f'stroke="{col}" stroke-width="1.8"{dash_attr}/>'
            )
            lines.append(
                f'<text x="{leg_x + 24}" y="{ly}" font-family="Arial, DejaVu Sans, sans-serif" '
                f'font-size="10" fill="#111111">{html.escape(str(s.get("label", f"y{idx+1}")))}</text>'
            )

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
    lines.append("</svg>")
    return "\n".join(lines)


def evaluate_plot_region(
    region: Region,
    eval_expr: Callable[[str, dict[str, Any]], Any],
    env: dict[str, Any],
) -> tuple[list[dict[str, Any]], str]:
    """Sample plot expressions across [x_min, x_max] with full Pint unit handling."""
    x_min_val = eval_expr(region.x_min or "0", env)
    x_max_val = eval_expr(region.x_max or "10", env)

    x_unit_obj = parse_unit(region.x_unit) if region.x_unit else None
    if isinstance(x_min_val, pint.Quantity):
        if x_unit_obj is None:
            x_unit_obj = x_min_val.units
        x0 = float(x_min_val.to(x_unit_obj).magnitude)
    else:
        x0 = float(x_min_val)

    if isinstance(x_max_val, pint.Quantity):
        if x_unit_obj is None:
            x_unit_obj = x_max_val.units
        x1 = float(x_max_val.to(x_unit_obj).magnitude)
    else:
        x1 = float(x_max_val)

    n = max(10, min(int(region.samples or 120), 1000))
    if region.log_x and x0 > 0 and x1 > 0:
        grid = np.geomspace(x0, x1, n)
    else:
        grid = np.linspace(x0, x1, n)

    y_unit_obj = parse_unit(region.y_unit) if region.y_unit else None
    detected_y_unit: pint.Unit | None = y_unit_obj
    series: list[dict[str, Any]] = []

    ureg = get_ureg()
    for expr in region.plot_exprs:
        xs: list[float] = []
        ys: list[float] = []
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
                    xs.append(round(float(xv), 6))
                    ys.append(round(y_num, 6))
            except Exception:
                continue
        series.append({"label": expr, "x": xs, "y": ys})

    x_u_str = format_unit_short(x_unit_obj) if x_unit_obj is not None else ""
    y_u_str = format_unit_short(detected_y_unit) if detected_y_unit is not None else ""
    xl = f"{region.x_label} [{x_u_str}]" if x_u_str and "[" not in region.x_label else region.x_label
    yl = f"{region.y_label} [{y_u_str}]" if y_u_str and "[" not in region.y_label else region.y_label
    svg = build_plot_svg(
        series,
        title=region.plot_title,
        x_label=xl,
        y_label=yl,
        log_x=bool(region.log_x),
        log_y=bool(region.log_y),
    )
    return series, svg
