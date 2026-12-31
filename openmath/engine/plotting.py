"""2D (multi-curve, dual-Y, markers, log10 decade grid), Quiver (2D vector field),
Polar r(theta), Histogram, 2D FEM Truss, Tornado Sensitivity, Contour, and 3D Surface SVG plots.
"""

from __future__ import annotations

import html
import itertools
import logging
import math
import pathlib
import re
from collections.abc import Callable
from typing import Any

import numpy as np
import pint

from openmath.models import Region
from openmath.units import format_unit_short, get_ureg, parse_unit

_logger = logging.getLogger(__name__)

_SUPERSCRIPT_MAP = str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")
_SAFE_SVG_COLOR_RE = re.compile(
    r"^(?:#[0-9A-Fa-f]{3,8}|rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}(?:\s*,\s*(?:0|1|0?\.\d+))?\s*\)|[A-Za-z]{2,24})$"
)
_SAFE_SVG_DASH_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?(?:\s*,\s*[0-9]+(?:\.[0-9]+)?)*$")


def _sanitize_svg_color(raw: Any, default: str) -> str:
    s = str(raw or "").strip()
    if s and _SAFE_SVG_COLOR_RE.match(s):
        return s
    return default


def _sanitize_svg_dash(raw: Any, default: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    if _SAFE_SVG_DASH_RE.match(s):
        return s
    return default


def _fmt_decade_unicode(exp: int) -> str:
    return f"10{str(int(exp)).translate(_SUPERSCRIPT_MAP)}"


def _fmt_decade_svg(exp: int) -> str:
    return f'10<tspan dy="-3.5" font-size="7.5">{int(exp)}</tspan>'


def _log_ticks(log_min: float, log_max: float) -> tuple[list[float], list[float], float, float]:
    """Generate engineering decade major ticks (10^k) and intermediate minor ticks (2..9) in log10 space."""
    if not math.isfinite(log_min) or not math.isfinite(log_max):
        return [0.0, 1.0], [], 0.0, 1.0
    if log_max < log_min:
        log_min, log_max = log_max, log_min
    e_min = math.floor(log_min + 1e-9)
    e_max = math.ceil(log_max - 1e-9)
    if e_max <= e_min:
        e_max = e_min + 1
    decades = e_max - e_min
    step = 1 if decades <= 8 else max(1, math.ceil(decades / 8))
    major = [float(e) for e in range(e_min, e_max + 1, step)]
    if float(e_max) not in major:
        major.append(float(e_max))

    minor_mults = (2, 3, 4, 5, 6, 7, 8, 9) if decades <= 7 else (2, 5)
    minor: list[float] = []
    for e in range(e_min, e_max):
        for m in minor_mults:
            val = e + math.log10(m)
            if e_min - 1e-9 <= val <= e_max + 1e-9:
                minor.append(val)
    return major, minor, float(e_min), float(e_max)


def _wrap_svg_title(title: str, max_px: float) -> tuple[list[str], float]:
    """Wrap or shrink plot title so it never overflows the SVG width."""
    clean = " ".join((title or "").split())
    if not clean:
        return [], 13.0
    if len(clean) * 7.2 <= max_px:
        return [clean], 13.0
    if len(clean) * 6.1 <= max_px:
        return [clean], 11.5
    # Wrap into up to 2 balanced lines
    font_size = 10.8
    max_chars = max(24, int(max_px / 5.7))
    words = clean.split(" ")
    line1: list[str] = []
    line2: list[str] = []
    cur_len = 0
    for w in words:
        add_len = len(w) + (1 if line1 else 0)
        if not line2 and cur_len + add_len <= max_chars:
            line1.append(w)
            cur_len += add_len
        else:
            line2.append(w)
    if not line1:
        return [clean[:max_chars]], font_size
    out = [" ".join(line1)]
    if line2:
        l2 = " ".join(line2)
        if len(l2) > max_chars + 3:
            l2 = l2[:max_chars] + "…"
        out.append(l2)
    return out, font_size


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
    """Viridis, N. Smith, S. van der Walt и E. Firing (BIDS, CC0)."""
    t = max(0.0, min(1.0, t))
    stops = (
        (0.00, (68, 1, 84)),
        (0.10, (72, 36, 117)),
        (0.20, (65, 68, 135)),
        (0.30, (53, 95, 141)),
        (0.40, (42, 120, 142)),
        (0.50, (33, 145, 140)),
        (0.60, (34, 168, 132)),
        (0.70, (68, 191, 112)),
        (0.80, (122, 209, 81)),
        (0.90, (189, 223, 38)),
        (1.00, (253, 231, 37)),
    )
    for i in range(len(stops) - 1):
        t0, c0 = stops[i]
        t1, c1 = stops[i + 1]
        if t <= t1:
            f = (t - t0) / max(t1 - t0, 1e-9)
            return (
                round(c0[0] + f * (c1[0] - c0[0])),
                round(c0[1] + f * (c1[1] - c0[1])),
                round(c0[2] + f * (c1[2] - c0[2])),
            )
    return stops[-1][1]


def _rgb_hex(rgb: tuple[int, int, int]) -> str:
    return f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"


def detect_curve_extrema(
    series: list[dict[str, Any]],
    *,
    log_x: bool = False,
    log_y: bool = False,
) -> list[dict[str, Any]]:
    """Detect global maximum and minimum points on each curve for vector marker annotation."""
    found: list[dict[str, Any]] = []
    for idx, s in enumerate(series):
        xs = s.get("x", [])
        ys = s.get("y", [])
        valid = [
            (float(xv), float(yv))
            for xv, yv in zip(xs, ys)
            if isinstance(xv, (int, float))
            and isinstance(yv, (int, float))
            and math.isfinite(xv)
            and math.isfinite(yv)
            and (not log_x or xv > 0)
            and (not log_y or yv > 0)
        ]
        if len(valid) < 2:
            continue
        label_base = str(s.get("label") or f"y{idx + 1}")
        p_max = max(valid, key=lambda p: p[1])
        p_min = min(valid, key=lambda p: p[1])
        found.append({"series_index": idx, "label": label_base, "kind": "max", "x": p_max[0], "y": p_max[1]})
        if abs(p_max[1] - p_min[1]) > 1e-12:
            found.append({"series_index": idx, "label": label_base, "kind": "min", "x": p_min[0], "y": p_min[1]})
    return found


def export_plot_svg_file(svg_text: str, out_path: str | pathlib.Path) -> pathlib.Path:
    """Write a standalone vector SVG plot file (UTF-8 XML declaration ensured)."""
    dst = pathlib.Path(out_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    body = (svg_text or "").strip()
    if body and not body.startswith("<?xml"):
        body = '<?xml version="1.0" encoding="UTF-8"?>\n' + body
    dst.write_text(body + "\n", encoding="utf-8")
    return dst


def build_plot_svg(
    series: list[dict[str, Any]],
    title: str = "",
    x_label: str = "x",
    y_label: str = "y",
    width: int = 560,
    height: int = 310,
    log_x: bool = False,
    log_y: bool = False,
    secondary_series: list[dict[str, Any]] | None = None,
    y2_label: str = "",
    markers: list[dict[str, Any]] | None = None,
    annotate_extrema: bool = False,
) -> str:
    """Render a crisp 2D vector SVG plot (multi-curve, dual-Y, markers, log10 grid, extrema)."""
    sec = [s for s in (secondary_series or []) if s.get("x") and s.get("y")]
    has_y2 = len(sec) > 0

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

    # X axis ticks (decade grid for log_x, nice ticks for linear)
    x_minor: list[float] = []
    if log_x:
        xticks, x_minor, xmin_d, xmax_d = _log_ticks(xmin, xmax)
    else:
        if abs(xmax - xmin) < 1e-12:
            xmin -= 1.0
            xmax += 1.0
        xticks = _nice_ticks(xmin, xmax, 6)
        xmin_d, xmax_d = min(xmin, xticks[0]), max(xmax, xticks[-1])

    # Y axis ticks (decade grid for log_y, nice ticks for linear)
    y_minor: list[float] = []
    if log_y:
        yticks, y_minor, ymin_d, ymax_d = _log_ticks(ymin, ymax)
    else:
        if abs(ymax - ymin) < 1e-12:
            pad = abs(ymin) * 0.1 if ymin != 0 else 1.0
            ymin -= pad
            ymax += pad
        else:
            ypad = (ymax - ymin) * 0.06
            ymin = max(0.0, ymin - ypad) if ymin >= 0 else (ymin - ypad)
            ymax += ypad
        yticks = _nice_ticks(ymin, ymax, 5)
        ymin_d, ymax_d = min(ymin, yticks[0]), max(ymax, yticks[-1])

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

    # Dynamic left/right margins so tick labels never collide with axis titles
    y_tick_strs = [_fmt_decade_unicode(round(yt)) if log_y else _fmt_tick(yt) for yt in yticks]
    max_y_chars = max((len(s) for s in y_tick_strs), default=3)
    pad_l = max(64, min(92, int(28 + max_y_chars * 5.8)))

    if has_y2:
        y2_tick_strs = [_fmt_tick(y2t) for y2t in y2_ticks]
        max_y2_chars = max((len(s) for s in y2_tick_strs), default=3)
        pad_r = max(68, min(96, int(30 + max_y2_chars * 5.8)))
    else:
        pad_r = 24

    plot_w = width - pad_l - pad_r

    # Title wrapping and non-overlapping top legend bar (placed above plot frame)
    title_lines, title_fs = _wrap_svg_title(title, width - 28)
    title_block_h = (len(title_lines) * (title_fs + 3.5) + 6) if title_lines else 10

    colors = ["#135D9C", "#9A4E16", "#1E6B3A", "#6C3483", "#A04000"]
    sec_colors = ["#B02A37", "#0D6EFD", "#9C27B0"]
    dash_patterns = ["", "6,3", "2,2", "8,3,2,3", "4,4"]

    def _resolve_dash(raw_dash: Any, default_dash: str) -> str:
        if raw_dash is None:
            return default_dash
        ds = str(raw_dash).strip().lower()
        if ds in ("solid", "none", ""):
            return ""
        if ds == "dashed":
            return "6,3"
        if ds == "dotted":
            return "2,2"
        if ds == "dashdot":
            return "8,3,2,3"
        return _sanitize_svg_dash(raw_dash, default_dash)

    def _resolve_style(s_obj: dict[str, Any], idx_i: int, *, secondary: bool = False) -> tuple[str, str, float, str]:
        st = s_obj.get("style") if isinstance(s_obj.get("style"), dict) else {}
        def_col = sec_colors[idx_i % len(sec_colors)] if secondary else colors[idx_i % len(colors)]
        def_dash = "6,3" if secondary else dash_patterns[idx_i % len(dash_patterns)]
        col_v = _sanitize_svg_color(st.get("color") or s_obj.get("color"), def_col)
        dash_v = _resolve_dash(st.get("dash") if "dash" in st else s_obj.get("dash"), def_dash)
        raw_w = st.get("width") if "width" in st else s_obj.get("width")
        try:
            w_v = max(0.8, min(5.0, float(raw_w))) if raw_w is not None else (1.8 if secondary else 2.1)
        except Exception:
            w_v = 1.8 if secondary else 2.1
        mk_v = str(st.get("marker") or s_obj.get("marker") or "none").strip().lower()
        return col_v, dash_v, w_v, mk_v

    has_custom_label = any(
        isinstance(s.get("style"), dict) and bool(str(s["style"].get("label") or "").strip())
        for s in (series + sec)
    )
    legend_items: list[tuple[str, str, str, str]] = []
    if len(series) + len(sec) > 1 or has_custom_label:
        for idx, s in enumerate(series):
            col_l, dash_l, _, _ = _resolve_style(s, idx, secondary=False)
            lbl = str(s.get("label", f"y{idx+1}"))
            if len(lbl) > 30:
                lbl = lbl[:28] + "…"
            legend_items.append((lbl, col_l, dash_l, "#111111"))
        for idx, s in enumerate(sec):
            col_l, dash_l, _, _ = _resolve_style(s, idx, secondary=True)
            lbl = f"{s.get('label', f'y2_{idx+1}')!s} [Y2]"
            if len(lbl) > 34:
                lbl = lbl[:28] + "… [Y2]"
            legend_items.append((lbl, col_l, dash_l, col_l))

    legend_rows: list[list[tuple[str, str, str, str, float]]] = []
    if legend_items:
        cur_row: list[tuple[str, str, str, str, float]] = []
        cur_w = 0.0
        for lbl, col, dash, txt_col in legend_items:
            item_w = 24.0 + len(lbl) * 5.6 + 14.0
            if cur_row and cur_w + item_w > plot_w:
                legend_rows.append(cur_row)
                cur_row = [(lbl, col, dash, txt_col, item_w)]
                cur_w = item_w
            else:
                cur_row.append((lbl, col, dash, txt_col, item_w))
                cur_w += item_w
        if cur_row:
            legend_rows.append(cur_row)

    legend_block_h = (len(legend_rows) * 15 + 6) if legend_rows else 0
    pad_t = round(title_block_h + legend_block_h + 10)
    pad_b = 48
    eff_height = max(height, pad_t + pad_b + 175)
    plot_h = eff_height - pad_t - pad_b

    def sx(xv: float) -> float:
        return pad_l + (xv - xmin_d) / max(xmax_d - xmin_d, 1e-12) * plot_w

    def sy(yv: float) -> float:
        return pad_t + plot_h - (yv - ymin_d) / max(ymax_d - ymin_d, 1e-12) * plot_h

    def sy2(yv: float) -> float:
        return pad_t + plot_h - (yv - y2_min_d) / max(y2_max_d - y2_min_d, 1e-12) * plot_h

    clip_id = f"om-clip-{abs(hash((title, x_label, y_label, log_x, log_y, len(series)))) % 1000000}"

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {eff_height}" width="{width}" height="{eff_height}">',
        "<defs>",
        f'  <clipPath id="{clip_id}"><rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{plot_h}"/></clipPath>',
        "</defs>",
        f'<rect x="0" y="0" width="{width}" height="{eff_height}" fill="#FFFFFF"/>',
    ]

    # Title
    ty_cur = 17.0
    for tline in title_lines:
        lines.append(
            f'<text x="{width / 2:.1f}" y="{ty_cur:.1f}" text-anchor="middle" '
            f'font-family="Arial, DejaVu Sans, sans-serif" font-size="{title_fs:.1f}" font-weight="bold" fill="#000000">'
            f"{html.escape(tline)}</text>"
        )
        ty_cur += title_fs + 3.5

    # Dedicated top legend bar (zero overlap with curves/frame/markers)
    if legend_rows:
        leg_start_y = title_block_h + 10.0
        for r_idx, row in enumerate(legend_rows):
            row_w = sum(it[4] for it in row) - 14.0
            rx = max(float(pad_l), pad_l + (plot_w - row_w) / 2.0)
            ly = leg_start_y + r_idx * 15.0
            for lbl, col, dash, txt_col, item_w in row:
                dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
                lines.append(
                    f'<line x1="{rx:.1f}" y1="{ly - 3:.1f}" x2="{rx + 18:.1f}" y2="{ly - 3:.1f}" '
                    f'stroke="{col}" stroke-width="1.9"{dash_attr}/>'
                )
                lines.append(
                    f'<text x="{rx + 22:.1f}" y="{ly:.1f}" font-family="Arial, DejaVu Sans, sans-serif" '
                    f'font-size="9.5" fill="{txt_col}">{html.escape(lbl)}</text>'
                )
                rx += item_w

    # Для линейных шкал добавляем деления между основными линиями.
    if not log_x:
        x_minor = [a + (b - a) * k / 4 for a, b in itertools.pairwise(xticks) for k in range(1, 4)]
    if not log_y:
        y_minor = [(a + b) / 2 for a, b in itertools.pairwise(yticks)]
    for xm in x_minor:
        xp = sx(xm)
        if pad_l + 0.5 < xp < pad_l + plot_w - 0.5:
            lines.append(
                f'<line x1="{xp:.1f}" y1="{pad_t}" x2="{xp:.1f}" y2="{pad_t + plot_h}" '
                f'stroke="#E6EBF1" stroke-width="0.65" data-minor-tick="x"/>'
            )
            lines.append(
                f'<line x1="{xp:.1f}" y1="{pad_t + plot_h - 3}" x2="{xp:.1f}" y2="{pad_t + plot_h}" '
                f'stroke="#555555" stroke-width="0.7"/>'
            )

    for ym in y_minor:
        yp = sy(ym)
        if pad_t + 0.5 < yp < pad_t + plot_h - 0.5:
            lines.append(
                f'<line x1="{pad_l}" y1="{yp:.1f}" x2="{pad_l + plot_w}" y2="{yp:.1f}" '
                f'stroke="#E6EBF1" stroke-width="0.65" data-minor-tick="y"/>'
            )
            lines.append(
                f'<line x1="{pad_l}" y1="{yp:.1f}" x2="{pad_l + 3}" y2="{yp:.1f}" '
                f'stroke="#555555" stroke-width="0.7"/>'
            )

    # Major X gridlines & non-overlapping tick labels
    last_x_lbl_right = -1e9
    for xt in xticks:
        xp = sx(xt)
        if pad_l - 0.5 <= xp <= pad_l + plot_w + 0.5:
            lines.append(
                f'<line x1="{xp:.1f}" y1="{pad_t}" x2="{xp:.1f}" y2="{pad_t + plot_h}" '
                f'stroke="#C9D4E1" stroke-width="0.85"/>'
            )
            lines.append(
                f'<line x1="{xp:.1f}" y1="{pad_t + plot_h}" x2="{xp:.1f}" y2="{pad_t + plot_h + 4}" '
                f'stroke="#384B63" stroke-width="1"/>'
            )
            if log_x:
                exp_i = round(xt)
                plain = f"10^{exp_i}"
                est_w = len(plain) * 5.6
                if xp - est_w / 2 >= last_x_lbl_right + 5:
                    lines.append(
                        f'<text x="{xp:.1f}" y="{pad_t + plot_h + 16}" text-anchor="middle" '
                        f'data-decade="10^{exp_i}" font-family="Arial, DejaVu Sans, sans-serif" '
                        f'font-size="11" fill="#35485E">{_fmt_decade_svg(exp_i)}</text>'
                    )
                    last_x_lbl_right = xp + est_w / 2
            else:
                lbl = _fmt_tick(xt)
                est_w = len(lbl) * 5.8
                if xp - est_w / 2 >= last_x_lbl_right + 5:
                    lines.append(
                        f'<text x="{xp:.1f}" y="{pad_t + plot_h + 15}" text-anchor="middle" '
                        f'font-family="Arial, DejaVu Sans, sans-serif" font-size="11" fill="#35485E">{html.escape(lbl)}</text>'
                    )
                    last_x_lbl_right = xp + est_w / 2

    # Major Y gridlines & non-overlapping tick labels
    last_y_lbl_pos = 1e9
    for yt in yticks:
        yp = sy(yt)
        if pad_t - 0.5 <= yp <= pad_t + plot_h + 0.5:
            lines.append(
                f'<line x1="{pad_l}" y1="{yp:.1f}" x2="{pad_l + plot_w}" y2="{yp:.1f}" '
                f'stroke="#C9D4E1" stroke-width="0.85"/>'
            )
            lines.append(
                f'<line x1="{pad_l - 4}" y1="{yp:.1f}" x2="{pad_l}" y2="{yp:.1f}" '
                f'stroke="#384B63" stroke-width="1"/>'
            )
            if abs(last_y_lbl_pos - yp) >= 12.5:
                if log_y:
                    exp_i = round(yt)
                    lines.append(
                        f'<text x="{pad_l - 7}" y="{yp + 3.8:.1f}" text-anchor="end" '
                        f'data-decade="10^{exp_i}" font-family="Arial, DejaVu Sans, sans-serif" '
                        f'font-size="11" fill="#35485E">{_fmt_decade_svg(exp_i)}</text>'
                    )
                else:
                    lbl = _fmt_tick(yt)
                    lines.append(
                        f'<text x="{pad_l - 7}" y="{yp + 3.5:.1f}" text-anchor="end" '
                        f'font-family="Arial, DejaVu Sans, sans-serif" font-size="11" fill="#35485E">{html.escape(lbl)}</text>'
                    )
                last_y_lbl_pos = yp

    # Secondary Y ticks (right side)
    if has_y2:
        last_y2_pos = 1e9
        for y2t in y2_ticks:
            yp = sy2(y2t)
            if pad_t - 0.5 <= yp <= pad_t + plot_h + 0.5:
                lines.append(
                    f'<line x1="{pad_l + plot_w}" y1="{yp:.1f}" x2="{pad_l + plot_w + 4}" y2="{yp:.1f}" '
                    f'stroke="#B02A37" stroke-width="1"/>'
                )
                if abs(last_y2_pos - yp) >= 12.5:
                    lines.append(
                        f'<text x="{pad_l + plot_w + 7}" y="{yp + 3.5:.1f}" text-anchor="start" '
                        f'font-family="Arial, DejaVu Sans, sans-serif" font-size="10" fill="#B02A37">{_fmt_tick(y2t)}</text>'
                    )
                    last_y2_pos = yp

    # Zero axes if inside range (linear mode)
    if not log_y and ymin_d < 0 < ymax_d:
        y0 = sy(0.0)
        lines.append(f'<line x1="{pad_l}" y1="{y0:.1f}" x2="{pad_l + plot_w}" y2="{y0:.1f}" stroke="#777777" stroke-width="1"/>')
    if not log_x and xmin_d < 0 < xmax_d:
        x0 = sx(0.0)
        lines.append(f'<line x1="{x0:.1f}" y1="{pad_t}" x2="{x0:.1f}" y2="{pad_t + plot_h}" stroke="#777777" stroke-width="1"/>')

    # Область данных также служит ориентиром для курсора на листе.
    lines.append(
        f'<rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{plot_h}" '
        f'data-x-min="{xmin_d}" data-x-max="{xmax_d}" fill="none" stroke="#50647C" stroke-width="1"/>'
    )

    # Clipped curves group
    lines.append(f'<g clip-path="url(#{clip_id})">')

    def _emit_markers(pts_xy: list[tuple[float, float]], col_m: str, mk_kind: str) -> None:
        if mk_kind in ("", "none") or not pts_xy:
            return
        step = max(1, len(pts_xy) // 18)
        for mx_p, my_p in pts_xy[::step]:
            if mk_kind == "circle":
                lines.append(
                    f'<circle cx="{mx_p:.2f}" cy="{my_p:.2f}" r="3.0" fill="#FFFFFF" stroke="{col_m}" stroke-width="1.4" data-marker="circle"/>'
                )
            elif mk_kind == "square":
                lines.append(
                    f'<rect x="{mx_p - 2.7:.2f}" y="{my_p - 2.7:.2f}" width="5.4" height="5.4" fill="#FFFFFF" stroke="{col_m}" stroke-width="1.4" data-marker="square"/>'
                )
            elif mk_kind == "triangle":
                lines.append(
                    f'<polygon points="{mx_p:.2f},{my_p - 3.4:.2f} {mx_p - 3.1:.2f},{my_p + 2.6:.2f} {mx_p + 3.1:.2f},{my_p + 2.6:.2f}" fill="#FFFFFF" stroke="{col_m}" stroke-width="1.3" data-marker="triangle"/>'
                )

    # Primary curves
    for idx, s in enumerate(series):
        xs = s.get("x", [])
        ys = s.get("y", [])
        pts_xy = [
            (sx(_tx(xv)), sy(_ty(yv)))
            for xv, yv in zip(xs, ys)
            if math.isfinite(xv) and math.isfinite(yv) and (not log_x or xv > 0) and (not log_y or yv > 0)
        ]
        pts = [f"{px:.2f},{py:.2f}" for px, py in pts_xy]
        if len(pts) >= 2:
            col, dash, sw, mk_kind = _resolve_style(s, idx, secondary=False)
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            if (len(series) == 1 and not has_y2 and not log_x and not log_y
                    and ymin_d <= 0 <= ymax_d and len(pts) == len(xs)
                    and all(x0 < x1 for x0, x1 in itertools.pairwise(xs))):
                lines.append(
                    f'<polygon data-fill="baseline" fill="{col}" fill-opacity="0.095" '
                    f'points="{sx(xs[0]):.2f},{sy(0):.2f} {" ".join(pts)} {sx(xs[-1]):.2f},{sy(0):.2f}"/>'
                )
            lines.append(
                f'<polyline fill="none" stroke="{col}" stroke-width="{sw:.2f}" '
                f'stroke-linejoin="round" stroke-linecap="round"{dash_attr} points="{" ".join(pts)}"/>'
            )
            _emit_markers(pts_xy, col, mk_kind)

    # Secondary curves (right Y-axis)
    for idx, s in enumerate(sec):
        xs = s.get("x", [])
        ys = s.get("y", [])
        pts_xy = [
            (sx(_tx(xv)), sy2(yv))
            for xv, yv in zip(xs, ys)
            if math.isfinite(xv) and math.isfinite(yv) and (not log_x or xv > 0)
        ]
        pts = [f"{px:.2f},{py:.2f}" for px, py in pts_xy]
        if len(pts) >= 2:
            col, dash, sw, mk_kind = _resolve_style(s, idx, secondary=True)
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            lines.append(
                f'<polyline fill="none" stroke="{col}" stroke-width="{sw:.2f}"{dash_attr} points="{" ".join(pts)}"/>'
            )
            _emit_markers(pts_xy, col, mk_kind)

    # Horizontal limit/tolerance markers with collision-free label placement and white halo box
    placed_right_ys: list[float] = []
    placed_left_ys: list[float] = []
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
            lbl_w = min(plot_w * 0.65, len(mk_lbl) * 5.6 + 8.0)
            # Place below line if too close to top border, otherwise above
            ly = (yp + 11.5) if (yp - 14.0 < pad_t) else (yp - 4.5)
            # Keep inside plot vertical bounds
            ly = max(pad_t + 11.0, min(pad_t + plot_h - 3.0, ly))
            use_right = all(abs(ly - py) >= 13.5 for py in placed_right_ys)
            if use_right:
                placed_right_ys.append(ly)
                bx = pad_l + plot_w - lbl_w - 4.0
                tx = pad_l + plot_w - 7.0
                anchor = "end"
            else:
                while any(abs(ly - py) < 13.5 for py in placed_left_ys):
                    ly = ly + 13.5 if ly + 13.5 <= pad_t + plot_h - 3.0 else ly - 13.5
                placed_left_ys.append(ly)
                bx = pad_l + 4.0
                tx = pad_l + 7.0
                anchor = "start"
            lines.append(
                f'<rect x="{bx:.1f}" y="{ly - 9.5:.1f}" width="{lbl_w:.1f}" height="12.5" rx="2" '
                f'fill="#FFFFFF" fill-opacity="0.92" stroke="#E5B4B4" stroke-width="0.5"/>'
            )
            lines.append(
                f'<text x="{tx:.1f}" y="{ly:.1f}" text-anchor="{anchor}" '
                f'font-family="Arial, DejaVu Sans, sans-serif" font-size="9.2" font-weight="bold" fill="#C62828">'
                f"{html.escape(mk_lbl)}</text>"
            )

    lines.append("</g>")
    if annotate_extrema:
        ext_pts = detect_curve_extrema(series, log_x=log_x, log_y=log_y)
        for ex in ext_pts:
            cx = sx(_tx(ex["x"]))
            cy = sy(_ty(ex["y"]))
            if not (pad_l - 2 <= cx <= pad_l + plot_w + 2 and pad_t - 2 <= cy <= pad_t + plot_h + 2):
                continue
            col = colors[ex["series_index"] % len(colors)]
            tag = "max" if ex["kind"] == "max" else "min"
            lbl = f"{tag}  ({_fmt_tick(ex['x'])}, {_fmt_tick(ex['y'])})"
            label_width = len(lbl) * 6.2 + 10
            tx = min(pad_l + plot_w - label_width / 2 - 4, max(pad_l + label_width / 2 + 4, cx))
            if abs(tx - cx) > 1:
                # У крайних точек оставляем свободным выход кривой из маркера.
                tx += math.copysign(min(24, plot_w * 0.07), tx - cx)
            above = (tag == "max" and cy > pad_t + 26) or cy > pad_t + plot_h - 26
            ty = cy + (-15 if above else 15)
            lines.append(
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4" fill="{col}" stroke="#FFFFFF" stroke-width="1.5" '
                f'data-extrema="{tag}"/>'
            )
            lines.append(
                f'<rect x="{tx - label_width / 2:.1f}" y="{ty - 8:.1f}" width="{label_width:.1f}" height="16" '
                f'rx="3" fill="#FFFFFF" fill-opacity="0.94"/>'
            )
            lines.append(
                f'<text x="{tx:.1f}" y="{ty + 3.6:.1f}" text-anchor="middle" '
                f'font-family="Segoe UI, DejaVu Sans, sans-serif" font-size="11" font-weight="600" fill="{col}">'
                f"{html.escape(lbl)}</text>"
            )

    # Axis labels (guaranteed clear of ticks)
    lines.append(
        f'<text x="{pad_l + plot_w / 2:.1f}" y="{eff_height - 10}" text-anchor="middle" '
        f'font-family="Arial, DejaVu Sans, sans-serif" font-size="12" fill="#213951">{html.escape(x_label)}</text>'
    )
    lines.append(
        f'<text x="14" y="{pad_t + plot_h / 2:.1f}" text-anchor="middle" '
        f'transform="rotate(-90 14 {pad_t + plot_h / 2:.1f})" '
        f'font-family="Arial, DejaVu Sans, sans-serif" font-size="12" fill="#213951">{html.escape(y_label)}</text>'
    )
    if has_y2 and y2_label:
        rx = width - 13
        lines.append(
            f'<text x="{rx}" y="{pad_t + plot_h / 2:.1f}" text-anchor="middle" '
            f'transform="rotate(90 {rx} {pad_t + plot_h / 2:.1f})" '
            f'font-family="Arial, DejaVu Sans, sans-serif" font-size="11" fill="#B02A37">{html.escape(y2_label)}</text>'
        )
    lines.append("</svg>")
    return "\n".join(lines)


def build_quiver_svg(
    xs: list[float],
    ys: list[float],
    u_mat: list[list[float]],
    v_mat: list[list[float]],
    mag_mat: list[list[float]],
    title: str = "",
    x_label: str = "x",
    y_label: str = "y",
    v_label: str = "|V|",
    width: int = 560,
    height: int = 340,
) -> str:
    """Render a crisp 2D vector field (quiver) SVG with scaled arrows and magnitude colorbar."""
    finite_mags = [m for row in mag_mat for m in row if math.isfinite(m)]
    if not xs or not ys or not finite_mags:
        return build_plot_svg([], title=title, x_label=x_label, y_label=y_label, width=width, height=height)

    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    xspan = max(xmax - xmin, 1e-12)
    yspan = max(ymax - ymin, 1e-12)
    mag_min = min(finite_mags)
    mag_max = max(finite_mags)
    mag_span = max(mag_max - mag_min, 1e-12)

    yticks = _nice_ticks(ymin, ymax, 5)
    xticks = _nice_ticks(xmin, xmax, 5)
    max_y_chars = max((len(_fmt_tick(yt)) for yt in yticks), default=3)
    pad_l = max(62, min(88, int(28 + max_y_chars * 5.8)))
    pad_r = 92
    title_lines, title_fs = _wrap_svg_title(title, width - 28)
    pad_t = round((len(title_lines) * (title_fs + 3.5) + 24) if title_lines else 26)
    pad_b = 46
    eff_height = max(height, pad_t + pad_b + 190)
    plot_w = width - pad_l - pad_r
    plot_h = eff_height - pad_t - pad_b

    # Slightly expand plotting frame by half a grid cell so edge arrows stay cleanly inside
    dx_cell = xspan / max(len(xs) - 1, 1)
    dy_cell = yspan / max(len(ys) - 1, 1)
    xmin_d, xmax_d = xmin - 0.45 * dx_cell, xmax + 0.45 * dx_cell
    ymin_d, ymax_d = ymin - 0.45 * dy_cell, ymax + 0.45 * dy_cell

    def sx(xv: float) -> float:
        return pad_l + (xv - xmin_d) / max(xmax_d - xmin_d, 1e-12) * plot_w

    def sy(yv: float) -> float:
        return pad_t + plot_h - (yv - ymin_d) / max(ymax_d - ymin_d, 1e-12) * plot_h

    cell_px_x = plot_w / max(len(xs), 1)
    cell_px_y = plot_h / max(len(ys), 1)
    max_arrow_px = 0.86 * min(cell_px_x, cell_px_y)
    clip_id = f"om-qclip-{abs(hash((title, x_label, y_label, len(xs), len(ys)))) % 1000000}"

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {eff_height}" width="{width}" height="{eff_height}">',
        "<defs>",
        f'  <clipPath id="{clip_id}"><rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{plot_h}"/></clipPath>',
        "</defs>",
        f'<rect x="0" y="0" width="{width}" height="{eff_height}" fill="#FFFFFF"/>',
    ]

    ty_cur = 17.0
    for tline in title_lines:
        lines.append(
            f'<text x="{width / 2:.1f}" y="{ty_cur:.1f}" text-anchor="middle" '
            f'font-family="Arial, DejaVu Sans, sans-serif" font-size="{title_fs:.1f}" font-weight="bold" fill="#000000">'
            f"{html.escape(tline)}</text>"
        )
        ty_cur += title_fs + 3.5

    # Light background grid
    for xt in xticks:
        xp = sx(xt)
        if pad_l - 0.5 <= xp <= pad_l + plot_w + 0.5:
            lines.append(f'<line x1="{xp:.1f}" y1="{pad_t}" x2="{xp:.1f}" y2="{pad_t + plot_h}" stroke="#E5E5E5" stroke-width="0.7"/>')
            lines.append(f'<line x1="{xp:.1f}" y1="{pad_t + plot_h}" x2="{xp:.1f}" y2="{pad_t + plot_h + 4}" stroke="#000000" stroke-width="0.9"/>')
            lines.append(
                f'<text x="{xp:.1f}" y="{pad_t + plot_h + 15}" text-anchor="middle" '
                f'font-family="Arial, DejaVu Sans, sans-serif" font-size="10" fill="#111111">{_fmt_tick(xt)}</text>'
            )
    for yt in yticks:
        yp = sy(yt)
        if pad_t - 0.5 <= yp <= pad_t + plot_h + 0.5:
            lines.append(f'<line x1="{pad_l}" y1="{yp:.1f}" x2="{pad_l + plot_w}" y2="{yp:.1f}" stroke="#E5E5E5" stroke-width="0.7"/>')
            lines.append(f'<line x1="{pad_l - 4}" y1="{yp:.1f}" x2="{pad_l}" y2="{yp:.1f}" stroke="#000000" stroke-width="0.9"/>')
            lines.append(
                f'<text x="{pad_l - 7}" y="{yp + 3.5:.1f}" text-anchor="end" '
                f'font-family="Arial, DejaVu Sans, sans-serif" font-size="10" fill="#111111">{_fmt_tick(yt)}</text>'
            )

    # Zero axes
    if ymin_d < 0 < ymax_d:
        y0 = sy(0.0)
        lines.append(f'<line x1="{pad_l}" y1="{y0:.1f}" x2="{pad_l + plot_w}" y2="{y0:.1f}" stroke="#BDBDBD" stroke-width="0.9"/>')
    if xmin_d < 0 < xmax_d:
        x0 = sx(0.0)
        lines.append(f'<line x1="{x0:.1f}" y1="{pad_t}" x2="{x0:.1f}" y2="{pad_t + plot_h}" stroke="#BDBDBD" stroke-width="0.9"/>')

    # Vector arrows clipped to plot box
    lines.append(f'<g clip-path="url(#{clip_id})">')
    for j, yv in enumerate(ys):
        py = sy(yv)
        for i, xv in enumerate(xs):
            uv = u_mat[j][i]
            vv = v_mat[j][i]
            mv = mag_mat[j][i]
            if not (math.isfinite(uv) and math.isfinite(vv) and math.isfinite(mv)):
                continue
            px = sx(xv)
            if mag_max <= 1e-15 or mv <= 1e-15:
                lines.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="1.3" fill="#666666"/>')
                continue

            # Direction in screen coordinates (preserve visual angle on aspect-scaled axes)
            dx_scr = (uv / xspan) * plot_w
            dy_scr = -(vv / yspan) * plot_h
            norm_scr = math.hypot(dx_scr, dy_scr)
            if norm_scr <= 1e-15:
                continue
            ux_s = dx_scr / norm_scr
            uy_s = dy_scr / norm_scr

            rel_mag = mv / mag_max
            arrow_len = max(4.5, max_arrow_px * (0.28 + 0.72 * rel_mag))
            t_col = (mv - mag_min) / mag_span if mag_max > mag_min else 0.5
            col = _rgb_hex(_colormap_engineering(t_col))

            # Center arrow cleanly on grid node (-0.38 L .. +0.62 L)
            x1 = px - 0.38 * arrow_len * ux_s
            y1 = py - 0.38 * arrow_len * uy_s
            tip_x = px + 0.62 * arrow_len * ux_s
            tip_y = py + 0.62 * arrow_len * uy_s

            head_len = max(3.6, min(7.5, arrow_len * 0.34))
            head_half_w = head_len * 0.48
            base_x = tip_x - head_len * ux_s
            base_y = tip_y - head_len * uy_s
            perp_x = -uy_s
            perp_y = ux_s
            hl_x = base_x + head_half_w * perp_x
            hl_y = base_y + head_half_w * perp_y
            hr_x = base_x - head_half_w * perp_x
            hr_y = base_y - head_half_w * perp_y

            lines.append(
                f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{base_x:.2f}" y2="{base_y:.2f}" '
                f'stroke="{col}" stroke-width="1.45" stroke-linecap="round"/>'
            )
            lines.append(
                f'<polygon points="{tip_x:.2f},{tip_y:.2f} {hl_x:.2f},{hl_y:.2f} {hr_x:.2f},{hr_y:.2f}" '
                f'fill="{col}"/>'
            )
    lines.append("</g>")

    # Plot frame
    lines.append(f'<rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{plot_h}" fill="none" stroke="#000000" stroke-width="1.2"/>')

    # Magnitude colorbar on the right
    cb_x = pad_l + plot_w + 16
    cb_w = 14
    steps = 28
    for s_i in range(steps):
        t = s_i / (steps - 1)
        cy = pad_t + plot_h - (s_i + 1) * (plot_h / steps)
        lines.append(
            f'<rect x="{cb_x}" y="{cy:.2f}" width="{cb_w}" height="{plot_h / steps + 0.5:.2f}" '
            f'fill="{_rgb_hex(_colormap_engineering(t))}" fill-opacity="0.92"/>'
        )
    lines.append(f'<rect x="{cb_x}" y="{pad_t}" width="{cb_w}" height="{plot_h}" fill="none" stroke="#000000" stroke-width="0.9"/>')
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        zv = mag_min + frac * (mag_max - mag_min)
        zy = pad_t + plot_h - frac * plot_h
        lines.append(f'<line x1="{cb_x + cb_w}" y1="{zy:.1f}" x2="{cb_x + cb_w + 3}" y2="{zy:.1f}" stroke="#000000" stroke-width="0.8"/>')
        lines.append(
            f'<text x="{cb_x + cb_w + 6}" y="{zy + 3.4:.1f}" font-family="Arial, DejaVu Sans, sans-serif" '
            f'font-size="9.2" fill="#111111">{_fmt_tick(zv)}</text>'
        )
    lines.append(
        f'<text x="{cb_x + cb_w / 2:.1f}" y="{pad_t - 6}" text-anchor="middle" '
        f'font-family="Arial, DejaVu Sans, sans-serif" font-size="9.5" font-weight="bold" fill="#111111">'
        f"{html.escape(v_label)}</text>"
    )

    # Axis labels
    lines.append(
        f'<text x="{pad_l + plot_w / 2:.1f}" y="{eff_height - 10}" text-anchor="middle" '
        f'font-family="Arial, DejaVu Sans, sans-serif" font-size="11" fill="#000000">{html.escape(x_label)}</text>'
    )
    lines.append(
        f'<text x="14" y="{pad_t + plot_h / 2:.1f}" text-anchor="middle" '
        f'transform="rotate(-90 14 {pad_t + plot_h / 2:.1f})" '
        f'font-family="Arial, DejaVu Sans, sans-serif" font-size="11" fill="#000000">{html.escape(y_label)}</text>'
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
    project_contours: bool = False,
) -> str:
    """Ортографическая проекция поверхности с привязкой граней к узлам расчета."""
    finite_z = [z for row in z_mat for z in row if math.isfinite(z)]
    if not xs or not ys or not finite_z:
        return build_plot_svg([], title=title, x_label=x_label, y_label=y_label, width=width, height=height)

    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    zmin, zmax = min(finite_z), max(finite_z)
    zspan = zmax - zmin
    az = math.radians(azimuth)
    el = math.radians(min(90, max(0, elevation)))
    ca, sa, ce, se = math.cos(az), math.sin(az), math.cos(el), math.sin(el)
    # Стороны, дальние от наблюдателя, меняются при вращении.
    fx, fy = (1 if sa >= 0 else -1), (1 if ca >= 0 else -1)
    floor = -0.64 if project_contours and zspan else 0.0
    roof = 1.52
    titles, font = _wrap_svg_title(title, width - 32)
    top = 36 + 16 * max(0, len(titles) - 1) if titles else 18
    bottom = height - 43
    half = abs(ca) + abs(sa)
    side = min((width - 186) / (2 * half), (bottom - top) * 0.56)
    rise = (bottom - top) / (2 * half * se + (roof - floor) * ce)
    center = (width - 34) / 2

    def project(x: float, y: float, z: float) -> tuple[float, float, float]:
        depth = x * sa + y * ca
        return (
            center + (x * ca - y * sa) * side,
            top + ((depth + half) * se + (roof - z) * ce) * rise,
            depth * ce + z * se,
        )

    def unit(value: float, lo: float, hi: float) -> float:
        return (value - lo) / (hi - lo) if hi != lo else 0.5

    def ux(x: float) -> float:
        return 2 * unit(x, xmin, xmax) - 1

    def uy(y: float) -> float:
        return 2 * unit(y, ymin, ymax) - 1

    def xy(p: tuple[float, float, float]) -> str:
        return f"{p[0]:.2f},{p[1]:.2f}"

    def ticks(lo: float, hi: float, count: int) -> list[float]:
        if hi == lo:
            return [lo]
        if count <= 2:
            return [lo, hi]
        gap = (hi - lo) / (2 * count)
        return [lo, *(v for v in _nice_ticks(lo, hi, count) if lo + gap < v < hi - gap), hi]

    lines = [
        (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        'font-family="Segoe UI, DejaVu Sans, sans-serif" font-size="11" fill="#35485E">'),
        f'<rect width="{width}" height="{height}" fill="#FFFFFF"/>',
    ]

    def label(x: float, y: float, text: str, anchor: str = "middle", attrs: str = "") -> None:
        if anchor == "middle":
            half_text = min(width / 2 - 4, 3.5 * len(text))
            x = max(half_text + 3, min(width - half_text - 3, x))
        lines.append(f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" {attrs}>{html.escape(text)}</text>')

    for i, line in enumerate(titles):
        label(width / 2, 19 + i * 16, line, attrs=f'font-size="{font}" font-weight="bold" fill="#172B44"')

    rear = project(-fx, -fy, floor)
    front = project(fx, fy, floor)
    peaks = project(-fx, -fy, roof)
    ends = [(fx, -fy), (-fx, fy)]
    left, right = sorted(ends, key=lambda p: project(*p, floor)[0])
    for i, end in enumerate((left, right)):
        wall = [rear, project(*end, floor), project(*end, roof), peaks]
        color = "#F3F6FA" if i == 0 else "#F8FAFC"
        lines.append(f'<path data-wall="{i}" d="M{" L".join(map(xy, wall))} Z" fill="{color}" '
                     'stroke="#9FAFC1" stroke-width="0.8"/>')
    base = [rear, project(*left, floor), front, project(*right, floor)]
    lines.append(f'<polygon data-wall="base" points="{" ".join(map(xy, base))}" fill="#F5F8FB" '
                 'stroke="#8294AA" stroke-width="0.9"/>')

    def grid(*points: tuple[float, float, float]) -> None:
        lines.append(f'<path d="M{" L".join(map(xy, points))}" fill="none" '
                     'stroke="#8DA4BB" stroke-opacity="0.48" stroke-width="0.72"/>')

    zticks = ticks(zmin, zmax, 6)
    caption = z_label.removesuffix("]").replace(" [", ", ") if z_label.endswith("]") else z_label
    z_corner = project(*left, roof)
    label(z_corner[0], z_corner[1] - 14, z_label, attrs='font-size="12" font-weight="600"')
    last_y = math.inf
    for value in zticks:
        z = roof * unit(value, zmin, zmax)
        a = project(*left, z)
        grid(a, project(-fx, -fy, z), project(*right, z))
        if last_y - a[1] >= 14:
            lines.append(f'<path data-axis="z" d="M{xy(a)} h-4" stroke="#526880"/>')
            label(a[0] - 7, a[1] + 3.6, _fmt_tick(value), "end")
            last_y = a[1]

    for axis, name, lo, hi in (("x", x_label, xmin, xmax), ("y", y_label, ymin, ymax)):
        end = project(*((-fx, fy) if axis == "x" else (fx, -fy)), floor)
        dx, dy = end[0] - front[0], end[1] - front[1]
        length = math.hypot(dx, dy)
        if length < 1:
            continue
        sign = (-1 if ca * sa >= 0 else 1) * (1 if axis == "x" else -1)
        # Нормаль передней грани задает вынос делений наружу.
        nx, ny = -dy * sign / length, abs(dx) / length
        count = max(2, min(6, int(length / 29)))
        for value in ticks(lo, hi, count):
            if axis == "x":
                far, near = (ux(value), -fy), (ux(value), fy)
            else:
                far, near = (-fx, uy(value)), (fx, uy(value))
            pt = project(*near, floor)
            grid(project(*far, roof), project(*far, floor), pt)
            lines.append(f'<path data-axis="{axis}" d="M{xy(pt)} l{nx * 4:.1f},{ny * 4:.1f}" stroke="#526880"/>')
            # Разводим подписи двух шкал в общей вершине.
            inset = 8 if abs(pt[0] - front[0]) < 0.01 and abs(pt[1] - front[1]) < 0.01 else 0
            if length > 26 or inset:
                label(pt[0] + nx * 13 + sign * inset, pt[1] + ny * 13 + 4, _fmt_tick(value))
        label(front[0] + dx / 2 + nx * 32, front[1] + dy / 2 + ny * 32 + 5,
              name, attrs='font-size="12" font-weight="600"')

    if project_contours and zspan:
        # Общий алгоритм с плоской картой изолиний, проекция лежит ниже минимума.
        for k in range(1, 9):
            level = zmin + zspan * k / 9
            segments = _marching_segments(xs, ys, z_mat, level)
            path = " ".join(
                f"M{xy(project(ux(x0), uy(y0), floor))} L{xy(project(ux(x1), uy(y1), floor))}"
                for x0, y0, x1, y1 in segments
            )
            if path:
                color = _rgb_hex(_colormap_engineering(k / 11))
                lines.append(f'<path data-isoline="{level:.8g}" d="{path}" fill="none" stroke="{color}" '
                             'stroke-opacity="0.78" stroke-width="1.05" stroke-linecap="round"/>')

    # Нормаль в центре элемента, рассеянный свет сверху слева.
    quads = []
    for j, (y0, y1) in enumerate(itertools.pairwise(ys)):
        for i, (x0, x1) in enumerate(itertools.pairwise(xs)):
            values = (z_mat[j][i], z_mat[j][i + 1], z_mat[j + 1][i + 1], z_mat[j + 1][i])
            if not all(map(math.isfinite, values)):
                continue
            h = [unit(v, zmin, zmax) for v in values]
            coords = [(ux(x0), uy(y0)), (ux(x1), uy(y0)), (ux(x1), uy(y1)), (ux(x0), uy(y1))]
            pts = [project(x, y, z * roof) for (x, y), z in zip(coords, h)]
            dx, dy = ux(x1) - ux(x0), uy(y1) - uy(y0)
            gx = roof * (h[1] + h[2] - h[0] - h[3]) / (2 * dx) if dx else 0
            gy = roof * (h[2] + h[3] - h[0] - h[1]) / (2 * dy) if dy else 0
            light = (0.8 + 0.6 * (gx * ca - gy * sa)) / math.hypot(gx, gy, 1)
            rgb = _colormap_engineering(sum(h) / 4)
            col = _rgb_hex(tuple(round(c * (0.86 + 0.14 * light)) for c in rgb))
            quads.append((sum(p[2] for p in pts), i, j, " ".join(map(xy, pts)), col))

    for _, i, j, points, col in sorted(quads):
        lines.append(f'<polygon points="{points}" data-grid-x="{i}" data-grid-y="{j}" fill="{col}" '
                     'stroke="#162D46" stroke-opacity="0.55" stroke-width="0.55" stroke-linejoin="round"/>')

    # Цветовая шкала в единицах исходных данных, без затенения.
    cb_x = width - 77
    cb_top, cb_bottom = top + 28, bottom - 18
    label(cb_x + 11, cb_top - 13, caption, attrs='font-size="12" font-weight="600"')
    fill = _rgb_hex(_colormap_engineering(0.5))
    if zspan:
        lines.append('<defs><linearGradient id="om-viridis" x1="0%" x2="0%" y1="100%" y2="0%">')
        for k in range(11):
            col = _rgb_hex(_colormap_engineering(k / 10))
            lines.append(f'<stop offset="{k * 10}%" stop-color="{col}"/>')
        lines.append("</linearGradient></defs>")
        fill = "url(#om-viridis)"
    lines.append(f'<rect x="{cb_x}" y="{cb_top}" width="13" height="{cb_bottom - cb_top}" '
                 f'fill="{fill}" stroke="#35485E" stroke-opacity="0.6" stroke-width="0.6"/>')
    for v in zticks:
        y = cb_bottom - unit(v, zmin, zmax) * (cb_bottom - cb_top)
        lines.append(f'<path data-colorbar-tick="true" d="M{cb_x + 13},{y:.2f} h4" stroke="#526880"/>')
        label(cb_x + 21, y + 4, _fmt_tick(v), "start")
    lines.append("</svg>")
    return "\n".join(lines)


def build_polar_svg(
    curves: list[dict[str, Any]],
    title: str = "",
    r_label: str = "r",
    width: int = 560,
    height: int = 360,
) -> str:
    """Render a crisp engineering polar plot r(theta) with concentric rings and 30-deg spokes."""
    valid_curves = [c for c in curves if c.get("theta_rad") and c.get("r")]
    all_r = [abs(float(rv)) for c in valid_curves for rv in c.get("r", []) if math.isfinite(rv)]
    if not valid_curves or not all_r:
        return build_plot_svg([], title=title, x_label="θ", y_label=r_label, width=width, height=height)

    r_max_raw = max(all_r)
    if r_max_raw <= 1e-12:
        r_max_raw = 1.0
    ring_ticks = [t for t in _nice_ticks(0.0, r_max_raw, 5) if t > 0]
    if not ring_ticks:
        ring_ticks = [r_max_raw * 0.25, r_max_raw * 0.5, r_max_raw * 0.75, r_max_raw]
    r_max = max(r_max_raw, ring_ticks[-1])

    title_lines, title_fs = _wrap_svg_title(title, width - 28)
    title_block_h = (len(title_lines) * (title_fs + 3.5) + 6) if title_lines else 8

    colors = ["#111111", "#1B4F72", "#1E6B3A", "#B02A37", "#6C3483"]
    dash_patterns = ["", "6,3", "2,2", "8,3,2,3", "4,4"]

    legend_items: list[tuple[str, str, str, float]] = []
    if len(valid_curves) > 1:
        for idx, c_item in enumerate(valid_curves):
            lbl = str(c_item.get("label", f"r{idx + 1}(θ)"))
            if len(lbl) > 28:
                lbl = lbl[:26] + "…"
            item_w = 24.0 + len(lbl) * 5.6 + 14.0
            legend_items.append((lbl, colors[idx % len(colors)], dash_patterns[idx % len(dash_patterns)], item_w))

    legend_h = 18 if legend_items else 0
    pad_t = round(title_block_h + legend_h + 18)
    pad_b = 26
    eff_height = max(height, pad_t + pad_b + 260)
    avail_h = eff_height - pad_t - pad_b
    radius = min((width - 110) / 2.0, avail_h / 2.0)
    cx = width / 2.0
    cy = pad_t + avail_h / 2.0

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {eff_height}" width="{width}" height="{eff_height}">',
        f'<rect x="0" y="0" width="{width}" height="{eff_height}" fill="#FFFFFF"/>',
    ]

    ty_cur = 17.0
    for tline in title_lines:
        lines.append(
            f'<text x="{width / 2:.1f}" y="{ty_cur:.1f}" text-anchor="middle" '
            f'font-family="Arial, DejaVu Sans, sans-serif" font-size="{title_fs:.1f}" font-weight="bold" fill="#000000">'
            f"{html.escape(tline)}</text>"
        )
        ty_cur += title_fs + 3.5

    if legend_items:
        row_w = sum(it[3] for it in legend_items) - 14.0
        rx = max(20.0, (width - row_w) / 2.0)
        ly = title_block_h + 12.0
        for lbl, col, dash, item_w in legend_items:
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            lines.append(
                f'<line x1="{rx:.1f}" y1="{ly - 3:.1f}" x2="{rx + 18:.1f}" y2="{ly - 3:.1f}" '
                f'stroke="{col}" stroke-width="1.9"{dash_attr}/>'
            )
            lines.append(
                f'<text x="{rx + 22:.1f}" y="{ly:.1f}" font-family="Arial, DejaVu Sans, sans-serif" '
                f'font-size="9.5" fill="#111111">{html.escape(lbl)}</text>'
            )
            rx += item_w

    # Concentric circles + radius labels along 15 deg ray
    lbl_angle = math.radians(15.0)
    for idx, rt in enumerate(ring_ticks):
        rr = (rt / r_max) * radius
        is_outer = idx == len(ring_ticks) - 1
        stroke_col = "#111111" if is_outer else "#D0D0D0"
        stroke_w = "1.1" if is_outer else "0.75"
        lines.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{rr:.2f}" fill="none" '
            f'stroke="{stroke_col}" stroke-width="{stroke_w}" data-polar-ring="1"/>'
        )
        lx = cx + rr * math.cos(lbl_angle)
        ly = cy - rr * math.sin(lbl_angle)
        lines.append(
            f'<text x="{lx + 3:.1f}" y="{ly - 2:.1f}" font-family="Arial, DejaVu Sans, sans-serif" '
            f'font-size="8.8" fill="#444444">{html.escape(_fmt_tick(rt))}</text>'
        )

    # Radial spokes every 30 degrees with degree labels
    for deg in range(0, 360, 30):
        ang = math.radians(deg)
        x2 = cx + radius * math.cos(ang)
        y2 = cy - radius * math.sin(ang)
        is_cardinal = deg % 90 == 0
        lines.append(
            f'<line x1="{cx:.1f}" y1="{cy:.1f}" x2="{x2:.2f}" y2="{y2:.2f}" '
            f'stroke="{"#999999" if is_cardinal else "#DCDCDC"}" stroke-width="{"0.9" if is_cardinal else "0.7"}" data-polar-spoke="{deg}"/>'
        )
        lx = cx + (radius + 14.0) * math.cos(ang)
        ly = cy - (radius + 14.0) * math.sin(ang) + 3.2
        if deg in (90, 270):
            anchor = "middle"
        elif 90 < deg < 270:
            anchor = "end"
        else:
            anchor = "start"
        lines.append(
            f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="{anchor}" '
            f'font-family="Arial, DejaVu Sans, sans-serif" font-size="9.5" fill="#111111">{deg}°</text>'
        )

    # Polar curves
    for idx, c_item in enumerate(valid_curves):
        thetas = c_item.get("theta_rad", [])
        rs = c_item.get("r", [])
        pts: list[str] = []
        for th, rv in zip(thetas, rs):
            if math.isfinite(th) and math.isfinite(rv):
                px = cx + (rv / r_max) * radius * math.cos(th)
                py = cy - (rv / r_max) * radius * math.sin(th)
                pts.append(f"{px:.2f},{py:.2f}")
        if len(pts) >= 2:
            col = colors[idx % len(colors)]
            dash = dash_patterns[idx % len(dash_patterns)]
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            lines.append(
                f'<polyline fill="none" stroke="{col}" stroke-width="1.9"{dash_attr} points="{" ".join(pts)}"/>'
            )

    if r_label:
        lines.append(
            f'<text x="{width - 14}" y="{eff_height - 10}" text-anchor="end" '
            f'font-family="Arial, DejaVu Sans, sans-serif" font-size="9.5" fill="#444444">'
            f'r_max = {html.escape(_fmt_tick(r_max))} ({html.escape(r_label)})</text>'
        )

    lines.append("</svg>")
    return "\n".join(lines)


def build_boxplot_svg(
    groups: list[dict[str, Any]],
    title: str = "",
    y_label: str = "Значение",
    width: int = 560,
    height: int = 310,
) -> str:
    """Render a crisp engineering Tukey Boxplot SVG (Q1..Q3 box, median, 1.5*IQR whiskers, mean, outliers)."""
    valid_g = [g for g in groups if g.get("n", 0) > 0]
    if not valid_g:
        return build_plot_svg([], title=title, x_label="Группа", y_label=y_label, width=width, height=height)

    all_vals: list[float] = []
    for g in valid_g:
        for k in ("whisker_low", "q1", "median", "q3", "whisker_high", "mean"):
            v = g.get(k)
            if isinstance(v, (int, float)) and math.isfinite(v):
                all_vals.append(float(v))
        for ov in g.get("outliers") or []:
            if isinstance(ov, (int, float)) and math.isfinite(ov):
                all_vals.append(float(ov))

    ymin, ymax = min(all_vals), max(all_vals)
    if abs(ymax - ymin) < 1e-12:
        pad = abs(ymin) * 0.1 if ymin != 0 else 1.0
        ymin -= pad
        ymax += pad
    else:
        ypad = (ymax - ymin) * 0.08
        ymin -= ypad
        ymax += ypad
    yticks = _nice_ticks(ymin, ymax, 5)
    ymin_d, ymax_d = min(ymin, yticks[0]), max(ymax, yticks[-1])

    max_y_chars = max((len(_fmt_tick(yt)) for yt in yticks), default=3)
    pad_l = max(62, min(88, int(28 + max_y_chars * 5.8)))
    pad_r = 22
    title_lines, title_fs = _wrap_svg_title(title, width - 28)
    title_h = (len(title_lines) * (title_fs + 3.5) + 8) if title_lines else 14
    pad_t = round(title_h + 10)
    pad_b = 46
    eff_height = max(height, pad_t + pad_b + 175)
    plot_w = width - pad_l - pad_r
    plot_h = eff_height - pad_t - pad_b

    def sy(yv: float) -> float:
        return pad_t + plot_h - (yv - ymin_d) / max(ymax_d - ymin_d, 1e-12) * plot_h

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {eff_height}" width="{width}" height="{eff_height}" data-plot-type="boxplot">',
        f'<rect x="0" y="0" width="{width}" height="{eff_height}" fill="#FFFFFF"/>',
    ]
    if title_lines:
        for i_t, tl in enumerate(title_lines):
            lines.append(
                f'<text x="{width / 2:.1f}" y="{14 + i_t * (title_fs + 3.5):.1f}" text-anchor="middle" '
                f'font-family="Arial, DejaVu Sans, sans-serif" font-size="{title_fs}" font-weight="bold" fill="#111111">{html.escape(tl)}</text>'
            )

    for yt in yticks:
        yp = sy(yt)
        if pad_t - 0.5 <= yp <= pad_t + plot_h + 0.5:
            lines.append(f'<line x1="{pad_l}" y1="{yp:.1f}" x2="{pad_l + plot_w}" y2="{yp:.1f}" stroke="#D8E0EA" stroke-width="0.8"/>')
            lines.append(
                f'<text x="{pad_l - 7}" y="{yp + 3.5:.1f}" text-anchor="end" '
                f'font-family="Arial, DejaVu Sans, sans-serif" font-size="10.5" fill="#35485E">{html.escape(_fmt_tick(yt))}</text>'
            )

    lines.append(f'<rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{plot_h}" fill="none" stroke="#50647C" stroke-width="1"/>')

    box_colors = ["#135D9C", "#1E6B3A", "#9A4E16", "#6C3483", "#B02A37"]
    n_g = len(valid_g)
    slot_w = plot_w / max(n_g, 1)
    box_w = min(56.0, max(18.0, slot_w * 0.44))

    for i_g, g in enumerate(valid_g):
        cx = pad_l + (i_g + 0.5) * slot_w
        col = _sanitize_svg_color(g.get("color"), box_colors[i_g % len(box_colors)])
        y_q1 = sy(float(g["q1"]))
        y_q3 = sy(float(g["q3"]))
        y_med = sy(float(g["median"]))
        y_wlo = sy(float(g["whisker_low"]))
        y_whi = sy(float(g["whisker_high"]))
        y_mean = sy(float(g["mean"]))

        # Whiskers + caps
        lines.append(f'<line x1="{cx:.2f}" y1="{y_whi:.2f}" x2="{cx:.2f}" y2="{y_q3:.2f}" stroke="{col}" stroke-width="1.3" stroke-dasharray="4,2"/>')
        lines.append(f'<line x1="{cx:.2f}" y1="{y_q1:.2f}" x2="{cx:.2f}" y2="{y_wlo:.2f}" stroke="{col}" stroke-width="1.3" stroke-dasharray="4,2"/>')
        cap_r = box_w * 0.30
        lines.append(f'<line x1="{cx - cap_r:.2f}" y1="{y_whi:.2f}" x2="{cx + cap_r:.2f}" y2="{y_whi:.2f}" stroke="{col}" stroke-width="1.5"/>')
        lines.append(f'<line x1="{cx - cap_r:.2f}" y1="{y_wlo:.2f}" x2="{cx + cap_r:.2f}" y2="{y_wlo:.2f}" stroke="{col}" stroke-width="1.5"/>')

        # IQR Box
        top_b = min(y_q1, y_q3)
        h_b = max(2.0, abs(y_q1 - y_q3))
        lines.append(
            f'<rect x="{cx - box_w / 2:.2f}" y="{top_b:.2f}" width="{box_w:.2f}" height="{h_b:.2f}" '
            f'fill="{col}" fill-opacity="0.16" stroke="{col}" stroke-width="1.6" data-boxplot-box="1"/>'
        )
        # Median line
        lines.append(
            f'<line x1="{cx - box_w / 2:.2f}" y1="{y_med:.2f}" x2="{cx + box_w / 2:.2f}" y2="{y_med:.2f}" '
            f'stroke="#B02A37" stroke-width="2.1"/>'
        )
        # Mean cross marker
        lines.append(
            f'<line x1="{cx - 3.2:.2f}" y1="{y_mean - 3.2:.2f}" x2="{cx + 3.2:.2f}" y2="{y_mean + 3.2:.2f}" stroke="#111111" stroke-width="1.3"/>'
        )
        lines.append(
            f'<line x1="{cx - 3.2:.2f}" y1="{y_mean + 3.2:.2f}" x2="{cx + 3.2:.2f}" y2="{y_mean - 3.2:.2f}" stroke="#111111" stroke-width="1.3"/>'
        )
        # Outliers
        for ov in (g.get("outliers") or [])[:40]:
            yo = sy(float(ov))
            if pad_t <= yo <= pad_t + plot_h:
                lines.append(f'<circle cx="{cx:.2f}" cy="{yo:.2f}" r="2.8" fill="#FFFFFF" stroke="#B02A37" stroke-width="1.3"/>')

        lbl_g = str(g.get("label") or f"G{i_g + 1}")
        if len(lbl_g) > 18:
            lbl_g = lbl_g[:16] + "…"
        lines.append(
            f'<text x="{cx:.1f}" y="{pad_t + plot_h + 16}" text-anchor="middle" '
            f'font-family="Arial, DejaVu Sans, sans-serif" font-size="11" fill="#1F2937">{html.escape(lbl_g)}</text>'
        )

    lines.append(
        f'<text x="15" y="{pad_t + plot_h / 2:.1f}" text-anchor="middle" '
        f'transform="rotate(-90 15 {pad_t + plot_h / 2:.1f})" '
        f'font-family="Arial, DejaVu Sans, sans-serif" font-size="11.5" font-weight="bold" fill="#223244">{html.escape(y_label)}</text>'
    )
    lines.append("</svg>")
    return "\n".join(lines)


def build_histogram_svg(
    edges: list[float],
    counts: list[int],
    mean_val: float,
    std_val: float,
    n_total: int,
    title: str = "",
    x_label: str = "x",
    y_label: str = "Частота",
    width: int = 560,
    height: int = 330,
) -> str:
    """Render a crisp engineering histogram SVG with mean/std annotation and mean marker line."""
    if len(edges) < 2 or not counts:
        return build_plot_svg([], title=title, x_label=x_label, y_label=y_label, width=width, height=height)

    xmin, xmax = float(edges[0]), float(edges[-1])
    if abs(xmax - xmin) < 1e-12:
        xmin -= 0.5
        xmax += 0.5
    ymax_raw = max(counts) if counts else 1
    ymax = max(1.0, float(ymax_raw) * 1.14)
    xticks = _nice_ticks(xmin, xmax, 6)
    yticks = _nice_ticks(0.0, ymax, 5)
    yticks = [yt for yt in yticks if yt >= 0]
    ymin_d, ymax_d = 0.0, max(ymax, yticks[-1] if yticks else ymax)
    xmin_d, xmax_d = min(xmin, xticks[0]), max(xmax, xticks[-1])

    max_y_chars = max((len(_fmt_tick(yt)) for yt in yticks), default=2)
    pad_l = max(56, min(84, int(26 + max_y_chars * 5.8)))
    pad_r = 22
    title_lines, title_fs = _wrap_svg_title(title, width - 28)
    pad_t = round((len(title_lines) * (title_fs + 3.5) + 12) if title_lines else 18)
    pad_b = 46
    eff_height = max(height, pad_t + pad_b + 185)
    plot_w = width - pad_l - pad_r
    plot_h = eff_height - pad_t - pad_b

    def sx(xv: float) -> float:
        return pad_l + (xv - xmin_d) / max(xmax_d - xmin_d, 1e-12) * plot_w

    def sy(yv: float) -> float:
        return pad_t + plot_h - (yv - ymin_d) / max(ymax_d - ymin_d, 1e-12) * plot_h

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {eff_height}" width="{width}" height="{eff_height}">',
        f'<rect x="0" y="0" width="{width}" height="{eff_height}" fill="#FFFFFF"/>',
    ]

    ty_cur = 17.0
    for tline in title_lines:
        lines.append(
            f'<text x="{width / 2:.1f}" y="{ty_cur:.1f}" text-anchor="middle" '
            f'font-family="Arial, DejaVu Sans, sans-serif" font-size="{title_fs:.1f}" font-weight="bold" fill="#000000">'
            f"{html.escape(tline)}</text>"
        )
        ty_cur += title_fs + 3.5

    # Gridlines & ticks
    for yt in yticks:
        yp = sy(yt)
        if pad_t - 0.5 <= yp <= pad_t + plot_h + 0.5:
            lines.append(f'<line x1="{pad_l}" y1="{yp:.1f}" x2="{pad_l + plot_w}" y2="{yp:.1f}" stroke="#E4E4E4" stroke-width="0.75"/>')
            lines.append(f'<line x1="{pad_l - 4}" y1="{yp:.1f}" x2="{pad_l}" y2="{yp:.1f}" stroke="#000000" stroke-width="0.9"/>')
            lines.append(
                f'<text x="{pad_l - 7}" y="{yp + 3.5:.1f}" text-anchor="end" '
                f'font-family="Arial, DejaVu Sans, sans-serif" font-size="10" fill="#111111">{_fmt_tick(yt)}</text>'
            )

    last_x_r = -1e9
    for xt in xticks:
        xp = sx(xt)
        if pad_l - 0.5 <= xp <= pad_l + plot_w + 0.5:
            lines.append(f'<line x1="{xp:.1f}" y1="{pad_t}" x2="{xp:.1f}" y2="{pad_t + plot_h}" stroke="#EEEEEE" stroke-width="0.65"/>')
            lines.append(f'<line x1="{xp:.1f}" y1="{pad_t + plot_h}" x2="{xp:.1f}" y2="{pad_t + plot_h + 4}" stroke="#000000" stroke-width="0.9"/>')
            lbl = _fmt_tick(xt)
            est_w = len(lbl) * 5.8
            if xp - est_w / 2 >= last_x_r + 5:
                lines.append(
                    f'<text x="{xp:.1f}" y="{pad_t + plot_h + 15}" text-anchor="middle" '
                    f'font-family="Arial, DejaVu Sans, sans-serif" font-size="10" fill="#111111">{html.escape(lbl)}</text>'
                )
                last_x_r = xp + est_w / 2

    # Histogram bars
    base_y = sy(0.0)
    for i, cnt in enumerate(counts):
        x0 = sx(float(edges[i]))
        x1 = sx(float(edges[i + 1]))
        bw = max(1.0, x1 - x0 - 1.2)
        bx = x0 + 0.6
        by = sy(float(cnt))
        bh = max(0.0, base_y - by)
        lines.append(
            f'<rect x="{bx:.2f}" y="{by:.2f}" width="{bw:.2f}" height="{bh:.2f}" '
            f'fill="#1B4F72" fill-opacity="0.78" stroke="#111111" stroke-width="0.8" data-hist-bar="{i}"/>'
        )

    # Vertical dashed mean line
    if math.isfinite(mean_val) and xmin_d <= mean_val <= xmax_d:
        mx = sx(mean_val)
        lines.append(
            f'<line x1="{mx:.2f}" y1="{pad_t}" x2="{mx:.2f}" y2="{pad_t + plot_h}" '
            f'stroke="#C62828" stroke-width="1.4" stroke-dasharray="5,3" data-hist-mean="1"/>'
        )

    # Outer plot box
    lines.append(f'<rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{plot_h}" fill="none" stroke="#000000" stroke-width="1.2"/>')

    # Clean monochrome stats annotation badge (top-right inside plot)
    stat_lines = [
        f"N = {n_total}",
        f"mean = {_fmt_tick(mean_val)}",
        f"std = {_fmt_tick(std_val)}",
    ]
    box_w = max(len(s) for s in stat_lines) * 6.0 + 16.0
    box_h = len(stat_lines) * 13.5 + 8.0
    bx_s = pad_l + plot_w - box_w - 6.0
    by_s = pad_t + 6.0
    lines.append(
        f'<rect x="{bx_s:.1f}" y="{by_s:.1f}" width="{box_w:.1f}" height="{box_h:.1f}" rx="2" '
        f'fill="#FFFFFF" fill-opacity="0.93" stroke="#333333" stroke-width="0.8"/>'
    )
    for si, stxt in enumerate(stat_lines):
        lines.append(
            f'<text x="{bx_s + 8.0:.1f}" y="{by_s + 13.5 + si * 13.5:.1f}" '
            f'font-family="Consolas, DejaVu Sans Mono, monospace" font-size="9.5" fill="#111111">{html.escape(stxt)}</text>'
        )

    # Axis labels
    lines.append(
        f'<text x="{pad_l + plot_w / 2:.1f}" y="{eff_height - 10}" text-anchor="middle" '
        f'font-family="Arial, DejaVu Sans, sans-serif" font-size="11" fill="#000000">{html.escape(x_label)}</text>'
    )
    lines.append(
        f'<text x="14" y="{pad_t + plot_h / 2:.1f}" text-anchor="middle" '
        f'transform="rotate(-90 14 {pad_t + plot_h / 2:.1f})" '
        f'font-family="Arial, DejaVu Sans, sans-serif" font-size="11" fill="#000000">{html.escape(y_label)}</text>'
    )
    lines.append("</svg>")
    return "\n".join(lines)


def _flatten_numeric_samples(val: Any) -> tuple[list[float], pint.Unit | None]:
    """Extract a flat list of finite floats (and optional Pint unit) from arrays/vectors/matrices."""
    unit_obj: pint.Unit | None = None
    raw = val
    if isinstance(val, pint.Quantity):
        unit_obj = val.units
        raw = val.magnitude
    if isinstance(raw, np.ndarray):
        arr = np.ravel(raw)
        out = [float(x) for x in arr if isinstance(x, (int, float, np.number)) and math.isfinite(float(x))]
        return out, unit_obj
    if isinstance(raw, (list, tuple)):
        out: list[float] = []
        for item in raw:
            sub, sub_u = _flatten_numeric_samples(item)
            if unit_obj is None and sub_u is not None:
                unit_obj = sub_u
            if sub_u is not None and unit_obj is not None and sub_u != unit_obj:
                try:
                    q_arr = get_ureg().Quantity(sub, sub_u).to(unit_obj).magnitude
                    out.extend(float(v) for v in q_arr if math.isfinite(float(v)))
                except Exception:
                    _logger.debug("Не удалось привести выборку к общей единице измерения", exc_info=True)
                    out.extend(sub)
            else:
                out.extend(sub)
        return out, unit_obj
    if isinstance(raw, (int, float, np.number)):
        fv = float(raw)
        return ([fv] if math.isfinite(fv) else []), unit_obj
    return [], unit_obj


def _force_color_hex(force_kn: float, max_abs_kn: float) -> str:
    """Color truss members by axial force: blue = compression (<0), red = tension (>0), gray = ~0."""
    if max_abs_kn <= 1e-12 or abs(force_kn) < 0.01 * max_abs_kn:
        return "#6B7280"
    ratio = min(1.0, abs(force_kn) / max_abs_kn)
    if force_kn > 0:
        # Tension: light coral -> deep crimson
        r = round(190 + 20 * ratio)
        g = round(115 - 75 * ratio)
        b = round(115 - 70 * ratio)
        return f"#{r:02X}{g:02X}{b:02X}"
    # Compression: muted slate blue -> deep engineering navy
    r = round(105 - 78 * ratio)
    g = round(145 - 66 * ratio)
    b = round(195 - 55 * ratio)
    return f"#{r:02X}{g:02X}{b:02X}"


def _vm_color_hex(val: float, vmin: float, vmax: float) -> str:
    """Map von Mises stress in [vmin, vmax] to a clean 5-stop engineering colormap (blue->cyan->green->amber->red)."""
    span = max(vmax - vmin, 1e-12)
    t = max(0.0, min(1.0, (val - vmin) / span))
    stops = [
        (0.00, (29, 78, 216)),    # #1D4ED8 deep blue
        (0.25, (14, 165, 233)),   # #0EA5E9 sky/cyan
        (0.50, (16, 185, 129)),   # #10B981 emerald green
        (0.75, (245, 158, 11)),   # #F59E0B amber
        (1.00, (220, 38, 38)),    # #DC2626 crimson red
    ]
    for idx in range(len(stops) - 1):
        t0, c0 = stops[idx]
        t1, c1 = stops[idx + 1]
        if t <= t1:
            u = (t - t0) / max(t1 - t0, 1e-9)
            r = round(c0[0] + u * (c1[0] - c0[0]))
            g = round(c0[1] + u * (c1[1] - c0[1]))
            b = round(c0[2] + u * (c1[2] - c0[2]))
            return f"#{r:02X}{g:02X}{b:02X}"
    return "#DC2626"


def build_mesh2d_svg(
    nodes: list[list[float]],
    elements: list[list[int]],
    ux_mm: list[float],
    uy_mm: list[float],
    von_mises_mpa: list[float],
    scale: float,
    u_max_mm: float,
    vm_max_mpa: float,
    title: str = "",
    width: int = 560,
    height: int = 330,
    *,
    field_mode: str = "von_mises",
    t_min_c: float | None = None,
    t_max_c: float | None = None,
    flux_max_wm2: float | None = None,
) -> str:
    """Render a 2D FEM CST continuum mesh colored by von Mises stress (MPa) or temperature (°C)."""
    if len(nodes) < 3 or not elements:
        return build_plot_svg([], title=title, x_label="x [m]", y_label="y [m]", width=width, height=height)

    is_thermal = field_mode == "temperature"
    if is_thermal:
        def_nodes = [[p[0], p[1]] for p in nodes]
    else:
        def_nodes = [
            [
                nodes[i][0] + ((ux_mm[i] * 1e-3) * scale if i < len(ux_mm) else 0.0),
                nodes[i][1] + ((uy_mm[i] * 1e-3) * scale if i < len(uy_mm) else 0.0),
            ]
            for i in range(len(nodes))
        ]
    all_x = [p[0] for p in nodes] + [p[0] for p in def_nodes]
    all_y = [p[1] for p in nodes] + [p[1] for p in def_nodes]
    xmin, xmax = min(all_x), max(all_x)
    ymin, ymax = min(all_y), max(all_y)
    xspan = max(xmax - xmin, 1e-6)
    yspan = max(ymax - ymin, 1e-6)

    title_lines, title_fs = _wrap_svg_title(title, width - 28)
    title_h = (len(title_lines) * (title_fs + 3.5) + 6) if title_lines else 8
    pad_l, pad_r = 36.0, 96.0
    pad_t = title_h + 26.0
    pad_b = 34.0
    eff_height = max(height, round(pad_t + pad_b + 190))
    avail_w = width - pad_l - pad_r
    avail_h = eff_height - pad_t - pad_b

    px_per_m = min(avail_w / (xspan * 1.08), avail_h / (yspan * 1.12))
    cx_m = 0.5 * (xmin + xmax)
    cy_m = 0.5 * (ymin + ymax)
    cx_px = pad_l + avail_w / 2.0
    cy_px = pad_t + avail_h / 2.0

    def sx(xm: float) -> float:
        return cx_px + (xm - cx_m) * px_per_m

    def sy(ym: float) -> float:
        return cy_px - (ym - cy_m) * px_per_m

    finite_vm = [v for v in von_mises_mpa if math.isfinite(v)]
    if is_thermal:
        vmin = float(t_min_c) if t_min_c is not None else (min(finite_vm) if finite_vm else 0.0)
        vmax = float(t_max_c) if t_max_c is not None else (max(finite_vm) if finite_vm else 100.0)
        if vmax - vmin < 1e-6:
            vmin -= 0.5
            vmax += 0.5
    else:
        vmin = min(finite_vm) if finite_vm else 0.0
        vmax = max(finite_vm) if finite_vm else max(vm_max_mpa, 1.0)
        if vmax - vmin < 1e-6:
            vmin = max(0.0, vmax * 0.9)
            if vmax <= 1e-6:
                vmax = 1.0

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {eff_height}" width="{width}" height="{eff_height}" data-mesh2d-field="{html.escape(field_mode)}">',
        f'<rect x="0" y="0" width="{width}" height="{eff_height}" fill="#FFFFFF"/>',
    ]

    ty_cur = 17.0
    for tline in title_lines:
        lines.append(
            f'<text x="{width / 2:.1f}" y="{ty_cur:.1f}" text-anchor="middle" '
            f'font-family="Arial, DejaVu Sans, sans-serif" font-size="{title_fs:.1f}" font-weight="bold" fill="#000000">'
            f"{html.escape(tline)}</text>"
        )
        ty_cur += title_fs + 3.5

    if is_thermal:
        tmax_show = float(t_max_c) if t_max_c is not None else vmax
        tmin_show = float(t_min_c) if t_min_c is not None else vmin
        qmax_show = float(flux_max_wm2) if flux_max_wm2 is not None else 0.0
        sub_txt = (
            f"T_max = {_fmt_tick(tmax_show)} °C · "
            f"T_min = {_fmt_tick(tmin_show)} °C · "
            f"q_max = {_fmt_tick(qmax_show)} W/m²"
        )
    else:
        sub_txt = (
            f"max σ_vm = {_fmt_tick(vm_max_mpa)} MPa · "
            f"max |u| = {_fmt_tick(u_max_mm)} mm · масштаб ×{_fmt_tick(scale)}"
        )
    lines.append(
        f'<text x="{width / 2:.1f}" y="{title_h + 14:.1f}" text-anchor="middle" '
        f'font-family="Arial, DejaVu Sans, sans-serif" font-size="9.5" fill="#444444">{html.escape(sub_txt)}</text>'
    )

    # 1) Undeformed bounding contour (dashed gray) for structural mode
    if not is_thermal:
        ox_min = min(p[0] for p in nodes)
        ox_max = max(p[0] for p in nodes)
        oy_min = min(p[1] for p in nodes)
        oy_max = max(p[1] for p in nodes)
        lines.append(
            f'<rect x="{sx(ox_min):.2f}" y="{sy(oy_max):.2f}" '
            f'width="{max(1.0, sx(ox_max) - sx(ox_min)):.2f}" height="{max(1.0, sy(oy_min) - sy(oy_max)):.2f}" '
            f'fill="none" stroke="#9CA3AF" stroke-width="1.0" stroke-dasharray="4,3" data-mesh2d-orig="1"/>'
        )

    # 2) CST triangles filled by von Mises stress or temperature
    for e_idx, conn in enumerate(elements):
        if len(conn) < 3:
            continue
        i0, i1, i2 = int(conn[0]), int(conn[1]), int(conn[2])
        if not (0 <= i0 < len(def_nodes) and 0 <= i1 < len(def_nodes) and 0 <= i2 < len(def_nodes)):
            continue
        vm = von_mises_mpa[e_idx] if e_idx < len(von_mises_mpa) else 0.0
        col = _vm_color_hex(vm, vmin, vmax)
        pts = (
            f"{sx(def_nodes[i0][0]):.2f},{sy(def_nodes[i0][1]):.2f} "
            f"{sx(def_nodes[i1][0]):.2f},{sy(def_nodes[i1][1]):.2f} "
            f"{sx(def_nodes[i2][0]):.2f},{sy(def_nodes[i2][1]):.2f}"
        )
        lines.append(
            f'<polygon points="{pts}" fill="{col}" fill-opacity="0.92" '
            f'stroke="#1F2937" stroke-width="0.45" data-mesh2d-elem="{e_idx}"/>'
        )

    # 3) Vertical colorbar
    cb_x = width - pad_r + 22.0
    cb_y = pad_t + 12.0
    cb_w = 14.0
    cb_h = max(80.0, avail_h - 24.0)
    n_steps = 24
    seg_h = cb_h / n_steps
    for s_i in range(n_steps):
        frac = 1.0 - (s_i + 0.5) / n_steps
        c_hex = _vm_color_hex(vmin + frac * (vmax - vmin), vmin, vmax)
        lines.append(
            f'<rect x="{cb_x:.1f}" y="{cb_y + s_i * seg_h:.2f}" width="{cb_w:.1f}" height="{seg_h + 0.6:.2f}" fill="{c_hex}"/>'
        )
    lines.append(
        f'<rect x="{cb_x:.1f}" y="{cb_y:.1f}" width="{cb_w:.1f}" height="{cb_h:.1f}" fill="none" stroke="#111111" stroke-width="0.8"/>'
    )
    cb_label = "T [°C]" if is_thermal else "σ_vm [MPa]"
    lines.append(
        f'<text x="{cb_x + cb_w / 2:.1f}" y="{cb_y - 6:.1f}" text-anchor="middle" '
        f'font-family="Arial, DejaVu Sans, sans-serif" font-size="9" font-weight="bold" fill="#111111">{html.escape(cb_label)}</text>'
    )
    for frac, y_pos in ((1.0, cb_y + 4.0), (0.5, cb_y + cb_h / 2.0 + 3.0), (0.0, cb_y + cb_h)):
        val_t = vmin + frac * (vmax - vmin)
        lines.append(
            f'<text x="{cb_x + cb_w + 5:.1f}" y="{y_pos:.1f}" text-anchor="start" '
            f'font-family="Arial, DejaVu Sans, sans-serif" font-size="8.5" fill="#222222">{html.escape(_fmt_tick(val_t))}</text>'
        )

    # Footer mesh statistics
    lines.append(
        f'<text x="{pad_l:.1f}" y="{eff_height - 10:.1f}" text-anchor="start" '
        f'font-family="Arial, DejaVu Sans, sans-serif" font-size="8.5" fill="#555555">'
        f"Узлов: {len(nodes)} · Элементов CST: {len(elements)}</text>"
    )
    lines.append("</svg>")
    return "\n".join(lines)


def build_truss2d_svg(
    nodes: list[list[float]],
    elements: list[list[int]],
    disp: list[list[float]],
    forces_kn: list[float],
    supports: list[list[int]],
    scale: float,
    max_disp_mm: float,
    title: str = "",
    width: int = 560,
    height: int = 340,
) -> str:
    """Render a 2D FEM truss SVG: dashed undeformed shape, scaled deformed mesh colored by axial force."""
    if len(nodes) < 2 or not elements:
        return build_plot_svg([], title=title, x_label="x [m]", y_label="y [m]", width=width, height=height)

    def_nodes = [
        [
            nodes[i][0] + (disp[i][0] * scale if i < len(disp) else 0.0),
            nodes[i][1] + (disp[i][1] * scale if i < len(disp) else 0.0),
        ]
        for i in range(len(nodes))
    ]
    all_x = [p[0] for p in nodes] + [p[0] for p in def_nodes]
    all_y = [p[1] for p in nodes] + [p[1] for p in def_nodes]
    xmin, xmax = min(all_x), max(all_x)
    ymin, ymax = min(all_y), max(all_y)
    xspan = max(xmax - xmin, 1e-6)
    yspan = max(ymax - ymin, 1e-6)

    title_lines, title_fs = _wrap_svg_title(title, width - 28)
    title_h = (len(title_lines) * (title_fs + 3.5) + 6) if title_lines else 8
    pad_l, pad_r = 44.0, 30.0
    pad_t = title_h + 24.0
    pad_b = 58.0
    eff_height = max(height, round(pad_t + pad_b + 200))
    avail_w = width - pad_l - pad_r
    avail_h = eff_height - pad_t - pad_b

    # Uniform isotropic aspect scale so truss angles are geometrically true
    px_per_m = min(avail_w / (xspan * 1.16), avail_h / (yspan * 1.24))
    cx_m = 0.5 * (xmin + xmax)
    cy_m = 0.5 * (ymin + ymax)
    cx_px = pad_l + avail_w / 2.0
    cy_px = pad_t + avail_h / 2.0

    def sx(xm: float) -> float:
        return cx_px + (xm - cx_m) * px_per_m

    def sy(ym: float) -> float:
        return cy_px - (ym - cy_m) * px_per_m

    max_abs_f = max((abs(f) for f in forces_kn if math.isfinite(f)), default=1.0)
    if max_abs_f <= 1e-12:
        max_abs_f = 1.0

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {eff_height}" width="{width}" height="{eff_height}">',
        f'<rect x="0" y="0" width="{width}" height="{eff_height}" fill="#FFFFFF"/>',
    ]

    ty_cur = 17.0
    for tline in title_lines:
        lines.append(
            f'<text x="{width / 2:.1f}" y="{ty_cur:.1f}" text-anchor="middle" '
            f'font-family="Arial, DejaVu Sans, sans-serif" font-size="{title_fs:.1f}" font-weight="bold" fill="#000000">'
            f"{html.escape(tline)}</text>"
        )
        ty_cur += title_fs + 3.5

    # Subtitle with displacement amplification factor and max deflection
    sub_txt = f"max |u| = {_fmt_tick(max_disp_mm)} mm · масштаб деформ. ×{_fmt_tick(scale)}"
    lines.append(
        f'<text x="{width / 2:.1f}" y="{title_h + 13:.1f}" text-anchor="middle" '
        f'font-family="Arial, DejaVu Sans, sans-serif" font-size="9.5" fill="#444444">{html.escape(sub_txt)}</text>'
    )

    # 1) Undeformed geometry (dashed gray)
    for ni, nj in elements:
        if 0 <= ni < len(nodes) and 0 <= nj < len(nodes):
            lines.append(
                f'<line x1="{sx(nodes[ni][0]):.2f}" y1="{sy(nodes[ni][1]):.2f}" '
                f'x2="{sx(nodes[nj][0]):.2f}" y2="{sy(nodes[nj][1]):.2f}" '
                f'stroke="#9CA3AF" stroke-width="1.2" stroke-dasharray="4,3" data-truss-orig="1"/>'
            )

    # 2) Support triangles (pin / roller)
    for sup in supports:
        if len(sup) < 3:
            continue
        ni, fx, fy = int(sup[0]), int(sup[1]), int(sup[2])
        if not (0 <= ni < len(nodes)):
            continue
        px, py = sx(nodes[ni][0]), sy(nodes[ni][1])
        tri_pts = f"{px:.1f},{py + 3:.1f} {px - 8:.1f},{py + 15:.1f} {px + 8:.1f},{py + 15:.1f}"
        lines.append(
            f'<polygon points="{tri_pts}" fill="#FFFFFF" stroke="#111111" stroke-width="1.2" data-truss-support="{ni}"/>'
        )
        if fx and fy:
            # Pin support ground hatch
            lines.append(f'<line x1="{px - 10:.1f}" y1="{py + 15:.1f}" x2="{px + 10:.1f}" y2="{py + 15:.1f}" stroke="#111111" stroke-width="1.2"/>')
        else:
            # Roller circles
            lines.append(f'<circle cx="{px - 4.5:.1f}" cy="{py + 17.5:.1f}" r="2.2" fill="#FFFFFF" stroke="#111111" stroke-width="1"/>')
            lines.append(f'<circle cx="{px + 4.5:.1f}" cy="{py + 17.5:.1f}" r="2.2" fill="#FFFFFF" stroke="#111111" stroke-width="1"/>')

    # 3) Deformed truss bars colored by axial force
    for idx, (ni, nj) in enumerate(elements):
        if not (0 <= ni < len(def_nodes) and 0 <= nj < len(def_nodes)):
            continue
        f_kn = forces_kn[idx] if idx < len(forces_kn) else 0.0
        col = _force_color_hex(f_kn, max_abs_f)
        lw = 1.8 + 2.2 * min(1.0, abs(f_kn) / max_abs_f)
        x1, y1 = sx(def_nodes[ni][0]), sy(def_nodes[ni][1])
        x2, y2 = sx(def_nodes[nj][0]), sy(def_nodes[nj][1])
        lines.append(
            f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
            f'stroke="{col}" stroke-width="{lw:.2f}" stroke-linecap="round" data-truss-bar="{idx}"/>'
        )
        # Compact mid-bar axial force label (for up to 15 bars to avoid clutter)
        if len(elements) <= 15 and math.hypot(x2 - x1, y2 - y1) >= 34:
            mx, my = 0.5 * (x1 + x2), 0.5 * (y1 + y2)
            lbl = f"{f_kn:+.1f}"
            lines.append(
                f'<rect x="{mx - 15:.1f}" y="{my - 6.5:.1f}" width="30" height="11" rx="2" '
                f'fill="#FFFFFF" fill-opacity="0.86"/>'
            )
            lines.append(
                f'<text x="{mx:.1f}" y="{my + 2.2:.1f}" text-anchor="middle" '
                f'font-family="Consolas, DejaVu Sans Mono, monospace" font-size="8.2" font-weight="bold" fill="{col}">{lbl}</text>'
            )

    # 4) Deformed nodes
    for i, (xn, yn) in enumerate(def_nodes):
        px, py = sx(xn), sy(yn)
        lines.append(
            f'<circle cx="{px:.2f}" cy="{py:.2f}" r="3.4" fill="#FFFFFF" stroke="#111111" stroke-width="1.3" data-truss-node="{i}"/>'
        )
        lines.append(
            f'<text x="{px + 5.5:.1f}" y="{py - 4.5:.1f}" font-family="Arial, sans-serif" font-size="8.5" fill="#111111">{i}</text>'
        )

    # 5) Bottom axial force colorbar (Compression blue <- 0 -> Tension red)
    bar_w = 240.0
    bar_x = (width - bar_w) / 2.0
    bar_y = eff_height - 28.0
    bar_h = 9.0
    steps = 24
    for s_i in range(steps):
        frac = -1.0 + 2.0 * (s_i / (steps - 1))
        col = _force_color_hex(frac * max_abs_f, max_abs_f)
        bx = bar_x + s_i * (bar_w / steps)
        lines.append(
            f'<rect x="{bx:.2f}" y="{bar_y:.1f}" width="{bar_w / steps + 0.6:.2f}" height="{bar_h:.1f}" fill="{col}"/>'
        )
    lines.append(f'<rect x="{bar_x:.1f}" y="{bar_y:.1f}" width="{bar_w:.1f}" height="{bar_h:.1f}" fill="none" stroke="#111111" stroke-width="0.8"/>')
    lines.append(
        f'<text x="{bar_x - 6:.1f}" y="{bar_y + 7.5:.1f}" text-anchor="end" font-family="Arial, sans-serif" font-size="9" fill="#1B4F72">'
        f'−{_fmt_tick(max_abs_f)} кН (сжатие)</text>'
    )
    lines.append(
        f'<text x="{bar_x + bar_w / 2:.1f}" y="{bar_y + 20:.1f}" text-anchor="middle" font-family="Arial, sans-serif" font-size="8.8" fill="#444444">0 (N, кН)</text>'
    )
    lines.append(
        f'<text x="{bar_x + bar_w + 6:.1f}" y="{bar_y + 7.5:.1f}" text-anchor="start" font-family="Arial, sans-serif" font-size="9" fill="#B02A37">'
        f'+{_fmt_tick(max_abs_f)} кН (растяжение)</text>'
    )

    lines.append("</svg>")
    return "\n".join(lines)


def build_truss3d_svg(
    nodes: list[list[float]],
    members: list[list[int]],
    ux_mm: list[float],
    uy_mm: list[float],
    uz_mm: list[float],
    forces_kn: list[float],
    scale: float,
    u_max_mm: float,
    sigma_max_mpa: float,
    title: str = "",
    azimuth: float = 38.0,
    elevation: float = 24.0,
    width: int = 560,
    height: int = 360,
    support_nodes: list[int] | None = None,
) -> str:
    """Render an isometric 3D space-truss SVG with axes (X, Y, Z), dashed undeformed geometry,
    scaled deformed bars colored by axial force N [kN], and max |u| / max |σ| metrics."""
    if len(nodes) < 2 or not members:
        return build_plot_svg([], title=title, x_label="x [m]", y_label="y [m]", width=width, height=height)

    def_nodes = [
        [
            float(nodes[i][0]) + (float(ux_mm[i]) * 1e-3 * scale if i < len(ux_mm) else 0.0),
            float(nodes[i][1]) + (float(uy_mm[i]) * 1e-3 * scale if i < len(uy_mm) else 0.0),
            float(nodes[i][2]) + (float(uz_mm[i]) * 1e-3 * scale if i < len(uz_mm) else 0.0),
        ]
        for i in range(len(nodes))
    ]

    az = math.radians(azimuth)
    el = math.radians(elevation)
    cos_a, sin_a = math.cos(az), math.sin(az)
    cos_e, sin_e = math.cos(el), math.sin(el)

    def _raw_proj(pt: list[float]) -> tuple[float, float, float]:
        x, y, z = float(pt[0]), float(pt[1]), float(pt[2])
        xr = x * cos_a - y * sin_a
        yr = x * sin_a + y * cos_a
        yp = z * cos_e - yr * sin_e
        depth = yr * cos_e + z * sin_e  # larger = closer to viewer
        return xr, yp, depth

    all_pts = [list(p) for p in nodes] + def_nodes
    raw_all = [_raw_proj(p) for p in all_pts]
    rx_min = min(p[0] for p in raw_all)
    rx_max = max(p[0] for p in raw_all)
    ry_min = min(p[1] for p in raw_all)
    ry_max = max(p[1] for p in raw_all)
    rx_span = max(rx_max - rx_min, 1e-6)
    ry_span = max(ry_max - ry_min, 1e-6)

    title_lines, title_fs = _wrap_svg_title(title, width - 28)
    title_h = (len(title_lines) * (title_fs + 3.5) + 6) if title_lines else 8
    pad_l, pad_r = 48.0, 34.0
    pad_t = title_h + 24.0
    pad_b = 62.0
    eff_height = max(height, round(pad_t + pad_b + 220))
    avail_w = width - pad_l - pad_r
    avail_h = eff_height - pad_t - pad_b

    px_per_m = min(avail_w / (rx_span * 1.18), avail_h / (ry_span * 1.22))
    rx_mid = 0.5 * (rx_min + rx_max)
    ry_mid = 0.5 * (ry_min + ry_max)
    cx_px = pad_l + avail_w * 0.52
    cy_px = pad_t + avail_h * 0.50

    def proj(pt: list[float]) -> tuple[float, float, float]:
        xr, yp, depth = _raw_proj(pt)
        return cx_px + (xr - rx_mid) * px_per_m, cy_px - (yp - ry_mid) * px_per_m, depth

    max_abs_f = max((abs(float(f)) for f in forces_kn if math.isfinite(float(f))), default=1.0)
    if max_abs_f <= 1e-12:
        max_abs_f = 1.0

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {eff_height}" width="{width}" height="{eff_height}">',
        f'<rect x="0" y="0" width="{width}" height="{eff_height}" fill="#FFFFFF"/>',
    ]

    # Title and engineering metrics subtitle
    ty_cur = 17.0
    for tline in title_lines:
        lines.append(
            f'<text x="{width / 2:.1f}" y="{ty_cur:.1f}" text-anchor="middle" '
            f'font-family="Arial, DejaVu Sans, sans-serif" font-size="{title_fs:.1f}" font-weight="bold" fill="#000000">'
            f"{html.escape(tline)}</text>"
        )
        ty_cur += title_fs + 3.5

    sub_txt = (
        f"max |u| = {_fmt_tick(u_max_mm)} mm · max |σ| = {_fmt_tick(sigma_max_mpa)} MPa · "
        f"масштаб деформ. ×{_fmt_tick(scale)}"
    )
    lines.append(
        f'<text x="{width / 2:.1f}" y="{title_h + 13:.1f}" text-anchor="middle" '
        f'font-family="Arial, DejaVu Sans, sans-serif" font-size="9.3" fill="#444444">{html.escape(sub_txt)}</text>'
    )

    # Subtle ground plane footprint at z = z_min
    xs_0 = [float(p[0]) for p in nodes]
    ys_0 = [float(p[1]) for p in nodes]
    zs_0 = [float(p[2]) for p in nodes]
    x0_min, x0_max = min(xs_0), max(xs_0)
    y0_min, y0_max = min(ys_0), max(ys_0)
    z0_min = min(zs_0)
    if (x0_max - x0_min) > 1e-6 and (y0_max - y0_min) > 1e-6:
        gp_pts = [
            proj([x0_min, y0_min, z0_min]),
            proj([x0_max, y0_min, z0_min]),
            proj([x0_max, y0_max, z0_min]),
            proj([x0_min, y0_max, z0_min]),
        ]
        gp_str = " ".join(f"{p[0]:.1f},{p[1]:.1f}" for p in gp_pts)
        lines.append(
            f'<polygon points="{gp_str}" fill="none" stroke="#D1D5DB" stroke-width="0.9" stroke-dasharray="3,3"/>'
        )

    # 1) Undeformed 3D wireframe (dashed gray)
    for idx, mem in enumerate(members):
        if len(mem) < 2:
            continue
        ni, nj = int(mem[0]), int(mem[1])
        if 0 <= ni < len(nodes) and 0 <= nj < len(nodes):
            p1 = proj(nodes[ni])
            p2 = proj(nodes[nj])
            lines.append(
                f'<line x1="{p1[0]:.2f}" y1="{p1[1]:.2f}" x2="{p2[0]:.2f}" y2="{p2[1]:.2f}" '
                f'stroke="#9CA3AF" stroke-width="1.15" stroke-dasharray="4,3" data-truss3d-orig="{idx}"/>'
            )

    # 2) Deformed 3D bars sorted back-to-front (painter's algorithm)
    bars_render: list[tuple[float, int, tuple[float, float, float], tuple[float, float, float], float]] = []
    for idx, mem in enumerate(members):
        if len(mem) < 2:
            continue
        ni, nj = int(mem[0]), int(mem[1])
        if not (0 <= ni < len(def_nodes) and 0 <= nj < len(def_nodes)):
            continue
        p1 = proj(def_nodes[ni])
        p2 = proj(def_nodes[nj])
        avg_d = 0.5 * (p1[2] + p2[2])
        f_kn = float(forces_kn[idx]) if idx < len(forces_kn) else 0.0
        bars_render.append((avg_d, idx, p1, p2, f_kn))

    bars_render.sort(key=lambda item: item[0])
    for _avg_d, idx, p1, p2, f_kn in bars_render:
        col = _force_color_hex(f_kn, max_abs_f)
        lw = 1.9 + 2.3 * min(1.0, abs(f_kn) / max_abs_f)
        lines.append(
            f'<line x1="{p1[0]:.2f}" y1="{p1[1]:.2f}" x2="{p2[0]:.2f}" y2="{p2[1]:.2f}" '
            f'stroke="{col}" stroke-width="{lw:.2f}" stroke-linecap="round" data-truss3d-mem="{idx}"/>'
        )
        if len(members) <= 16 and math.hypot(p2[0] - p1[0], p2[1] - p1[1]) >= 42.0:
            mx, my = 0.5 * (p1[0] + p2[0]), 0.5 * (p1[1] + p2[1])
            lbl = f"{f_kn:+.1f}"
            lines.append(
                f'<rect x="{mx - 15:.1f}" y="{my - 6.2:.1f}" width="30" height="10.8" rx="2" '
                f'fill="#FFFFFF" fill-opacity="0.88"/>'
            )
            lines.append(
                f'<text x="{mx:.1f}" y="{my + 2.1:.1f}" text-anchor="middle" '
                f'font-family="Consolas, DejaVu Sans Mono, monospace" font-size="8.0" font-weight="bold" fill="{col}">{lbl}</text>'
            )

    # 3) Deformed nodes and support markers (sorted back-to-front)
    sup_set: set[int] = set(support_nodes or [])
    if not sup_set:
        for i in range(len(nodes)):
            ux_v = abs(float(ux_mm[i])) if i < len(ux_mm) else 0.0
            uy_v = abs(float(uy_mm[i])) if i < len(uy_mm) else 0.0
            uz_v = abs(float(uz_mm[i])) if i < len(uz_mm) else 0.0
            if ux_v <= 1e-9 and uy_v <= 1e-9 and uz_v <= 1e-9:
                sup_set.add(i)

    node_render = [(proj(def_nodes[i])[2], i, proj(def_nodes[i])) for i in range(len(def_nodes))]
    node_render.sort(key=lambda item: item[0])
    for _d, i, p_n in node_render:
        px, py = p_n[0], p_n[1]
        if i in sup_set:
            tri = f"{px:.1f},{py + 3.2:.1f} {px - 6.5:.1f},{py + 12.2:.1f} {px + 6.5:.1f},{py + 12.2:.1f}"
            lines.append(
                f'<polygon points="{tri}" fill="#FFFFFF" stroke="#111111" stroke-width="1.15" data-truss3d-support="{i}"/>'
            )
        lines.append(
            f'<circle cx="{px:.2f}" cy="{py:.2f}" r="3.3" fill="#FFFFFF" stroke="#111111" stroke-width="1.3" data-truss3d-node="{i}"/>'
        )
        lines.append(
            f'<text x="{px + 5.5:.1f}" y="{py - 4.0:.1f}" font-family="Arial, sans-serif" font-size="8.5" fill="#111111">{i}</text>'
        )

    # 4) Compact 3D orientation triad (X, Y, Z) in bottom-left corner
    ax_ox = 42.0
    ax_oy = eff_height - pad_b - 12.0
    ax_len = 24.0
    axes_spec = [
        ("X", cos_a, sin_a * sin_e, "#111111"),
        ("Y", -sin_a, cos_a * sin_e, "#374151"),
        ("Z", 0.0, -cos_e, "#111111"),
    ]
    lines.append('<g data-truss3d-axes="1">')
    for lbl, dx_u, dy_u, col_a in axes_spec:
        ex = ax_ox + dx_u * ax_len
        ey = ax_oy + dy_u * ax_len
        lines.append(
            f'<line x1="{ax_ox:.1f}" y1="{ax_oy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" '
            f'stroke="{col_a}" stroke-width="1.3" stroke-linecap="round"/>'
        )
        lx = ax_ox + dx_u * (ax_len + 9.0)
        ly = ax_oy + dy_u * (ax_len + 9.0) + 3.0
        lines.append(
            f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="middle" '
            f'font-family="Arial, DejaVu Sans, sans-serif" font-size="9" font-weight="bold" fill="{col_a}">{lbl}</text>'
        )
    lines.append("</g>")

    # 5) Bottom axial-force legend N [kN] (Compression blue <- 0 -> Tension red)
    bar_w = 230.0
    bar_x = (width - bar_w) / 2.0
    bar_y = eff_height - 32.0
    bar_h = 9.0
    steps = 24
    for s_i in range(steps):
        frac = -1.0 + 2.0 * (s_i / (steps - 1))
        col = _force_color_hex(frac * max_abs_f, max_abs_f)
        bx = bar_x + s_i * (bar_w / steps)
        lines.append(
            f'<rect x="{bx:.2f}" y="{bar_y:.1f}" width="{bar_w / steps + 0.6:.2f}" height="{bar_h:.1f}" fill="{col}"/>'
        )
    lines.append(
        f'<rect x="{bar_x:.1f}" y="{bar_y:.1f}" width="{bar_w:.1f}" height="{bar_h:.1f}" fill="none" stroke="#111111" stroke-width="0.8"/>'
    )
    lines.append(
        f'<text x="{bar_x - 6:.1f}" y="{bar_y + 7.5:.1f}" text-anchor="end" font-family="Arial, sans-serif" font-size="8.8" fill="#1B4F72">'
        f"−{_fmt_tick(max_abs_f)} кН (сжатие)</text>"
    )
    lines.append(
        f'<text x="{bar_x + bar_w / 2:.1f}" y="{bar_y + 20:.1f}" text-anchor="middle" font-family="Arial, sans-serif" font-size="8.6" fill="#444444">'
        f"N [kN] · Узлов: {len(nodes)} · Стержней: {len(members)}</text>"
    )
    lines.append(
        f'<text x="{bar_x + bar_w + 6:.1f}" y="{bar_y + 7.5:.1f}" text-anchor="start" font-family="Arial, sans-serif" font-size="8.8" fill="#B02A37">'
        f"+{_fmt_tick(max_abs_f)} кН (растяжение)</text>"
    )

    lines.append("</svg>")
    return "\n".join(lines)


def build_tornado_svg(
    items: list[dict[str, Any]],
    base_val: float,
    title: str = "",
    x_label: str = "Значение отклика",
    unit: str = "",
    width: int = 560,
    height: int = 320,
) -> str:
    """Render a classic two-sided horizontal sensitivity Tornado chart sorted by impact."""
    if not items:
        return build_plot_svg([], title=title, x_label=x_label, y_label="", width=width, height=height)

    all_vals = [base_val]
    for it in items:
        all_vals.append(float(it["low"]))
        all_vals.append(float(it["high"]))
    xmin_raw, xmax_raw = min(all_vals), max(all_vals)
    span = max(xmax_raw - xmin_raw, abs(base_val) * 0.1, 1e-6)
    xmin_d = xmin_raw - span * 0.12
    xmax_d = xmax_raw + span * 0.12
    xticks = _nice_ticks(xmin_d, xmax_d, 6)
    xmin_d = min(xmin_d, xticks[0])
    xmax_d = max(xmax_d, xticks[-1])

    max_lbl = max((len(str(it["name"])) for it in items), default=6)
    pad_l = max(86, min(145, int(20 + max_lbl * 6.0)))
    pad_r = 66
    title_lines, title_fs = _wrap_svg_title(title, width - 28)
    title_h = (len(title_lines) * (title_fs + 3.5) + 6) if title_lines else 8
    pad_t = round(title_h + 20)
    pad_b = 46
    row_h = max(24, min(38, int(200 / max(len(items), 1))))
    eff_height = max(height, pad_t + pad_b + len(items) * row_h + 16)
    plot_w = width - pad_l - pad_r
    plot_h = eff_height - pad_t - pad_b

    def sx(v: float) -> float:
        return pad_l + (v - xmin_d) / max(xmax_d - xmin_d, 1e-12) * plot_w

    base_x = sx(base_val)
    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {eff_height}" width="{width}" height="{eff_height}">',
        f'<rect x="0" y="0" width="{width}" height="{eff_height}" fill="#FFFFFF"/>',
    ]

    ty_cur = 17.0
    for tline in title_lines:
        lines.append(
            f'<text x="{width / 2:.1f}" y="{ty_cur:.1f}" text-anchor="middle" '
            f'font-family="Arial, DejaVu Sans, sans-serif" font-size="{title_fs:.1f}" font-weight="bold" fill="#000000">'
            f"{html.escape(tline)}</text>"
        )
        ty_cur += title_fs + 3.5

    # Compact legend above plot frame
    leg_y = title_h + 12.0
    lines.append(f'<rect x="{pad_l}" y="{leg_y - 7:.1f}" width="11" height="8" fill="#1B4F72"/>')
    lines.append(f'<text x="{pad_l + 15}" y="{leg_y:.1f}" font-family="Arial, sans-serif" font-size="9.2" fill="#111111">−Δ (нижн.)</text>')
    lines.append(f'<rect x="{pad_l + 82}" y="{leg_y - 7:.1f}" width="11" height="8" fill="#B02A37"/>')
    lines.append(f'<text x="{pad_l + 97}" y="{leg_y:.1f}" font-family="Arial, sans-serif" font-size="9.2" fill="#111111">+Δ (верхн.)</text>')
    base_str = f"База = {_fmt_tick(base_val)}{(' ' + unit) if unit else ''}"
    lines.append(
        f'<text x="{pad_l + plot_w:.1f}" y="{leg_y:.1f}" text-anchor="end" '
        f'font-family="Arial, sans-serif" font-size="9.2" fill="#333333">{html.escape(base_str)}</text>'
    )

    # Vertical grid & x ticks
    last_x_r = -1e9
    for xt in xticks:
        xp = sx(xt)
        if pad_l - 0.5 <= xp <= pad_l + plot_w + 0.5:
            lines.append(f'<line x1="{xp:.1f}" y1="{pad_t}" x2="{xp:.1f}" y2="{pad_t + plot_h}" stroke="#E5E5E5" stroke-width="0.75"/>')
            lines.append(f'<line x1="{xp:.1f}" y1="{pad_t + plot_h}" x2="{xp:.1f}" y2="{pad_t + plot_h + 4}" stroke="#000000" stroke-width="0.9"/>')
            lbl = _fmt_tick(xt)
            est_w = len(lbl) * 5.6
            if xp - est_w / 2 >= last_x_r + 5:
                lines.append(
                    f'<text x="{xp:.1f}" y="{pad_t + plot_h + 15}" text-anchor="middle" '
                    f'font-family="Arial, sans-serif" font-size="9.8" fill="#111111">{html.escape(lbl)}</text>'
                )
                last_x_r = xp + est_w / 2

    # Horizontal bars per parameter
    step_y = plot_h / max(len(items), 1)
    bar_h = min(22.0, step_y * 0.62)
    for idx, it in enumerate(items):
        cy = pad_t + (idx + 0.5) * step_y
        by = cy - bar_h / 2.0
        lo = float(it["low"])
        hi = float(it["high"])
        x_lo = sx(lo)
        x_hi = sx(hi)

        # Left side (below base -> blue) & Right side (above base -> red)
        lo_x0, lo_x1 = min(x_lo, base_x), max(x_lo, base_x)
        hi_x0, hi_x1 = min(x_hi, base_x), max(x_hi, base_x)
        if lo_x1 - lo_x0 > 0.5:
            lines.append(
                f'<rect x="{lo_x0:.2f}" y="{by:.2f}" width="{lo_x1 - lo_x0:.2f}" height="{bar_h:.2f}" '
                f'fill="#1B4F72" fill-opacity="0.82" stroke="#111111" stroke-width="0.7" data-tornado-bar="{idx}"/>'
            )
        if hi_x1 - hi_x0 > 0.5:
            lines.append(
                f'<rect x="{hi_x0:.2f}" y="{by:.2f}" width="{hi_x1 - hi_x0:.2f}" height="{bar_h:.2f}" '
                f'fill="#B02A37" fill-opacity="0.82" stroke="#111111" stroke-width="0.7" data-tornado-bar="{idx}"/>'
            )

        name_txt = str(it["name"])
        if len(name_txt) > 20:
            name_txt = name_txt[:18] + "…"
        lines.append(
            f'<text x="{pad_l - 7:.1f}" y="{cy + 3.5:.1f}" text-anchor="end" '
            f'font-family="Arial, DejaVu Sans, sans-serif" font-size="10" font-weight="bold" fill="#111111">{html.escape(name_txt)}</text>'
        )
        pct = float(it.get("impact_pct", 0.0))
        lines.append(
            f'<text x="{pad_l + plot_w + 6:.1f}" y="{cy + 3.5:.1f}" text-anchor="start" '
            f'font-family="Consolas, DejaVu Sans Mono, monospace" font-size="9.5" fill="#111111">{pct:.1f}%</text>'
        )

    # Vertical baseline
    lines.append(
        f'<line x1="{base_x:.2f}" y1="{pad_t}" x2="{base_x:.2f}" y2="{pad_t + plot_h}" '
        f'stroke="#111111" stroke-width="1.35" stroke-dasharray="4,2" data-tornado-base="1"/>'
    )
    lines.append(f'<rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{plot_h}" fill="none" stroke="#000000" stroke-width="1.1"/>')
    xl_full = f"{x_label} [{unit}]" if unit and "[" not in x_label else x_label
    lines.append(
        f'<text x="{pad_l + plot_w / 2:.1f}" y="{eff_height - 10}" text-anchor="middle" '
        f'font-family="Arial, DejaVu Sans, sans-serif" font-size="11" fill="#000000">{html.escape(xl_full)}</text>'
    )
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
    """Sample 2D XY (multi-curve + dual-Y + markers + log10), Quiver, Polar, Histogram, Contour, or 3D Surface plots."""
    import unicodedata as _ud

    ptype = region.plot_type or "xy"
    errored_map = env.get("__om_errored_vars__")
    if isinstance(errored_map, dict) and errored_map:
        bound_plot_vars = {
            _ud.normalize("NFKC", (region.plot_var or "x").strip()),
        }
        if ptype in ("contour", "surface3d", "quiver"):
            bound_plot_vars.add(_ud.normalize("NFKC", (region.plot_var_y or "y").strip()))
        probe_exprs = [
            *(region.plot_exprs or []),
            *(region.plot_secondary_exprs or []),
            *(region.plot_markers or []),
            region.x_min or "",
            region.x_max or "",
        ]
        for p_ex in probe_exprs:
            for tok in re.findall(r"[^\W\d_]\w*", _ud.normalize("NFKC", p_ex)):
                if tok not in bound_plot_vars and tok in errored_map:
                    src_rid, src_err = errored_map[tok]
                    raise RuntimeError(
                        f"Variable '{tok}' is invalid due to an earlier error in region '{src_rid}': {src_err}"
                    )

    ureg = get_ureg()
    sample_error_logged = False

    # --- 2D FEM Continuum Mesh plot (von Mises stress OR steady-state temperature field) ---
    if ptype == "mesh2d":
        exprs = [e.strip() for e in (region.plot_exprs or []) if e and e.strip()]
        res_obj: dict[str, Any] | None = None
        for ex in exprs:
            try:
                val = eval_expr(ex, env)
            except Exception:
                _logger.debug("Не удалось вычислить данные плоской сетки", exc_info=True)
                continue
            if isinstance(val, dict) and "nodes" in val and "elements" in val and (
                "von_mises" in val or "temperature" in val
            ):
                res_obj = val
                break
        if res_obj is None:
            for v in env.values():
                if isinstance(v, dict) and v.get("kind") in ("fem_plane_stress", "fem_thermal_2d"):
                    res_obj = v
                    break

        if res_obj is not None and (res_obj.get("kind") == "fem_thermal_2d" or ("temperature" in res_obj and "von_mises" not in res_obj)):
            nodes_m = [[float(p[0]), float(p[1])] for p in res_obj.get("nodes", [])]
            elems_idx = [[int(e[0]), int(e[1]), int(e[2])] for e in res_obj.get("elements", [])]
            node_t = [float(v) for v in res_obj.get("temperature", [])]
            elem_t = [float(v) for v in res_obj.get("elem_temp", [])]
            if not elem_t and node_t:
                for conn in elems_idx:
                    vals_c = [node_t[i] for i in conn if 0 <= i < len(node_t)]
                    elem_t.append(sum(vals_c) / len(vals_c) if vals_c else 0.0)
            t_min_v = float(res_obj.get("t_min", min(node_t, default=0.0)))
            t_max_v = float(res_obj.get("t_max", max(node_t, default=0.0)))
            q_max_v = float(res_obj.get("flux_max", max((float(q) for q in res_obj.get("flux_mag", [])), default=0.0)))
            svg = build_mesh2d_svg(
                nodes_m,
                elems_idx,
                [0.0] * len(nodes_m),
                [0.0] * len(nodes_m),
                elem_t,
                scale=0.0,
                u_max_mm=0.0,
                vm_max_mpa=t_max_v,
                title=region.plot_title or "2D МКЭ: температурное поле T [°C]",
                field_mode="temperature",
                t_min_c=t_min_v,
                t_max_c=t_max_v,
                flux_max_wm2=q_max_v,
            )
            grid_payload = {
                "type": "mesh2d",
                "field": "temperature",
                "n_nodes": len(nodes_m),
                "n_elems": len(elems_idx),
                "t_min_c": round(t_min_v, 3),
                "t_max_c": round(t_max_v, 3),
                "flux_max_wm2": round(q_max_v, 3),
            }
            return [], svg, grid_payload

        if res_obj is not None:
            nodes_m = [[float(p[0]), float(p[1])] for p in res_obj.get("nodes", [])]
            elems_idx = [[int(e[0]), int(e[1]), int(e[2])] for e in res_obj.get("elements", [])]
            ux_mm = [float(v) for v in res_obj.get("ux", [])]
            uy_mm = [float(v) for v in res_obj.get("uy", [])]
            vm_mpa = [float(v) for v in res_obj.get("von_mises", [])]
            u_max_mm = float(res_obj.get("u_max", max((math.hypot(a, b) for a, b in zip(ux_mm, uy_mm)), default=0.0)))
            vm_max_mpa = float(res_obj.get("vm_max", max(vm_mpa, default=0.0)))
        else:
            # Built-in demo 2D plate when user adds mesh2d plot before running fem_plane_stress
            nodes_m = [[0.0, 0.0], [0.2, 0.0], [0.2, 0.05], [0.0, 0.05]]
            elems_idx = [[0, 1, 2], [0, 2, 3]]
            ux_mm = [0.0, 0.095, 0.095, 0.0]
            uy_mm = [0.0, 0.0, -0.007, -0.007]
            vm_mpa = [100.0, 100.0]
            u_max_mm = 0.095
            vm_max_mpa = 100.0

        xs_n = [p[0] for p in nodes_m]
        ys_n = [p[1] for p in nodes_m]
        char_len = max(max(xs_n) - min(xs_n), max(ys_n) - min(ys_n), 1e-3)
        u_max_m = u_max_mm * 1e-3
        scale_eff = (0.12 * char_len / u_max_m) if u_max_m > 1e-12 else 1.0
        if scale_eff > 10.0:
            scale_eff = round(scale_eff / 10.0) * 10.0
        elif scale_eff > 1.0:
            scale_eff = round(scale_eff, 1)
        else:
            scale_eff = round(scale_eff, 2)

        svg = build_mesh2d_svg(
            nodes_m,
            elems_idx,
            ux_mm,
            uy_mm,
            vm_mpa,
            scale=scale_eff,
            u_max_mm=u_max_mm,
            vm_max_mpa=vm_max_mpa,
            title=region.plot_title or "2D МКЭ: эквивалентные напряжения фон Мизеса σ_vm [MPa]",
        )
        grid_payload = {
            "type": "mesh2d",
            "n_nodes": len(nodes_m),
            "n_elems": len(elems_idx),
            "scale": scale_eff,
            "u_max_mm": round(u_max_mm, 4),
            "vm_max_mpa": round(vm_max_mpa, 3),
        }
        return [], svg, grid_payload

    # --- 3D FEM Space Truss / Space Frame plot (isometric undeformed + scaled deformed colored by N [kN]) ---
    if ptype == "truss3d":
        exprs = [e.strip() for e in (region.plot_exprs or []) if e and e.strip()]
        res_obj_3d: dict[str, Any] | None = None
        for ex in exprs:
            try:
                val = eval_expr(ex, env)
            except Exception:
                _logger.debug("Не удалось вычислить данные пространственной фермы", exc_info=True)
                continue
            if isinstance(val, dict) and val.get("kind") in ("fem_truss_3d", "fem_frame_3d"):
                res_obj_3d = val
                break
        if res_obj_3d is None:
            for v in env.values():
                if isinstance(v, dict) and v.get("kind") in ("fem_truss_3d", "fem_frame_3d"):
                    res_obj_3d = v
                    break

        if res_obj_3d is not None:
            nodes_3d = [[float(p[0]), float(p[1]), float(p[2])] for p in res_obj_3d.get("nodes", [])]
            members_3d = [[int(m[0]), int(m[1])] for m in res_obj_3d.get("members", [])]
            ux_mm = [float(v) for v in res_obj_3d.get("ux", [])]
            uy_mm = [float(v) for v in res_obj_3d.get("uy", [])]
            uz_mm = [float(v) for v in res_obj_3d.get("uz", [])]
            forces_kn = [float(v) for v in res_obj_3d.get("N_members", [])]
            u_max_mm = float(
                res_obj_3d.get(
                    "u_max",
                    max((math.sqrt(a * a + b * b + c * c) for a, b, c in zip(ux_mm, uy_mm, uz_mm)), default=0.0),
                )
            )
            sigma_max_mpa = float(
                res_obj_3d.get(
                    "sigma_max",
                    max((abs(float(s)) for s in res_obj_3d.get("sigma_members", [])), default=0.0),
                )
            )
        else:
            # Built-in demo 3D tripod truss when user adds truss3d plot before defining fem_truss_3d
            nodes_3d = [
                [0.0, 0.0, 0.0],
                [2.0, 0.0, 0.0],
                [1.0, 1.732, 0.0],
                [1.0, 0.577, 2.2],
            ]
            members_3d = [[0, 3], [1, 3], [2, 3]]
            ux_mm = [0.0, 0.0, 0.0, 0.42]
            uy_mm = [0.0, 0.0, 0.0, 0.12]
            uz_mm = [0.0, 0.0, 0.0, -0.85]
            forces_kn = [-24.5, -18.2, -16.8]
            u_max_mm = 0.96
            sigma_max_mpa = 24.5

        xs_n = [p[0] for p in nodes_3d]
        ys_n = [p[1] for p in nodes_3d]
        zs_n = [p[2] for p in nodes_3d]
        char_len = max(
            (max(xs_n) - min(xs_n)) if xs_n else 1.0,
            (max(ys_n) - min(ys_n)) if ys_n else 1.0,
            (max(zs_n) - min(zs_n)) if zs_n else 1.0,
            1e-3,
        )
        u_max_m = u_max_mm * 1e-3
        scale_eff = (0.12 * char_len / u_max_m) if u_max_m > 1e-12 else 1.0
        if scale_eff > 10.0:
            scale_eff = round(scale_eff / 10.0) * 10.0
        elif scale_eff > 1.0:
            scale_eff = round(scale_eff, 1)
        else:
            scale_eff = round(scale_eff, 2)

        az_eff = float(region.azimuth) if region.azimuth is not None else 38.0
        el_eff = float(region.elevation) if region.elevation is not None else 24.0

        svg = build_truss3d_svg(
            nodes_3d,
            members_3d,
            ux_mm,
            uy_mm,
            uz_mm,
            forces_kn,
            scale=scale_eff,
            u_max_mm=u_max_mm,
            sigma_max_mpa=sigma_max_mpa,
            title=region.plot_title or "3D МКЭ: пространственная ферма (осевые силы N [kN])",
            azimuth=az_eff,
            elevation=el_eff,
        )
        grid_payload = {
            "type": "truss3d",
            "n_nodes": len(nodes_3d),
            "n_members": len(members_3d),
            "scale": scale_eff,
            "u_max_mm": round(u_max_mm, 4),
            "sigma_max_mpa": round(sigma_max_mpa, 3),
            "max_force_kn": round(max((abs(f) for f in forces_kn), default=0.0), 3),
            "azimuth": az_eff,
            "elevation": el_eff,
        }
        return [], svg, grid_payload

    # --- 2D FEM Truss plot (undeformed + scaled deformed + axial force colors) ---
    if ptype == "truss2d":
        def _to_float_rows(obj: Any, unit_si: str | None = None) -> list[list[float]]:
            if obj is None:
                return []
            if isinstance(obj, pint.Quantity):
                arr = np.asarray(obj.to(unit_si).magnitude if unit_si else obj.magnitude, dtype=float)
            else:
                arr = np.asarray(obj, dtype=object)
            if arr.ndim == 1:
                arr = arr.reshape(1, -1)
            out_r: list[list[float]] = []
            for row in arr:
                r_f: list[float] = []
                for cell in row:
                    if isinstance(cell, pint.Quantity):
                        r_f.append(float(cell.to(unit_si).magnitude if unit_si else cell.magnitude))
                    else:
                        r_f.append(float(cell))
                out_r.append(r_f)
            return out_r

        exprs = [e.strip() for e in (region.plot_exprs or []) if e and e.strip()]
        res_obj: dict[str, Any] | None = None
        nodes_raw: Any = None
        elems_raw: Any = None
        sup_raw: Any = None

        for e_idx, ex in enumerate(exprs):
            try:
                val = eval_expr(ex, env)
            except Exception:
                _logger.debug("Не удалось вычислить данные плоской фермы", exc_info=True)
                continue
            if isinstance(val, dict) and ("disp" in val or "forces" in val or "nodes" in val):
                res_obj = val
            elif e_idx == 1 and nodes_raw is None:
                nodes_raw = val
            elif e_idx == 2 and elems_raw is None:
                elems_raw = val
            elif e_idx == 3 and sup_raw is None:
                sup_raw = val

        # Fallback: auto-discover fem_truss_2d result & geometry variables in worksheet env
        if res_obj is None:
            for v in env.values():
                if isinstance(v, dict) and v.get("kind") == "fem_truss_2d":
                    res_obj = v
                    break
        if res_obj is not None:
            if nodes_raw is None:
                nodes_raw = res_obj.get("nodes") or env.get("nodes") or env.get("Nodes") or env.get("N_coords")
            if elems_raw is None:
                elems_raw = res_obj.get("elements") or env.get("elements") or env.get("elems") or env.get("Elements") or env.get("bars")
            if sup_raw is None:
                sup_raw = res_obj.get("supports") or env.get("supports") or env.get("sup") or env.get("Supports")

        nodes_m: list[list[float]] = []
        elems_idx: list[list[int]] = []
        disp_m: list[list[float]] = []
        forces_kn: list[float] = []
        supports_list: list[list[int]] = []

        if res_obj is not None and nodes_raw is not None and elems_raw is not None:
            try:
                nodes_m = [[r[0], r[1]] for r in _to_float_rows(nodes_raw, "m") if len(r) >= 2]
                raw_el = _to_float_rows(elems_raw)
                origin_shift = 1 if (raw_el and min(min(round(r[0]), round(r[1])) for r in raw_el) >= 1 and max(max(round(r[0]), round(r[1])) for r in raw_el) == len(nodes_m)) else 0
                elems_idx = [[round(r[0]) - origin_shift, round(r[1]) - origin_shift] for r in raw_el if len(r) >= 2]
                disp_m = [[r[0], r[1]] for r in _to_float_rows(res_obj.get("disp"), "m") if len(r) >= 2]
                raw_f = res_obj.get("forces") or []
                forces_kn = [
                    (float(f.to("kN").magnitude) if isinstance(f, pint.Quantity) else float(f) / 1000.0)
                    for f in raw_f
                ]
                if sup_raw is not None:
                    for row in np.asarray(sup_raw, dtype=object).tolist():
                        if isinstance(row, list) and len(row) >= 2:
                            ni = round(float(row[0])) - origin_shift
                            if len(row) >= 3 and not isinstance(row[1], str):
                                supports_list.append([ni, int(bool(row[1])), int(bool(row[2]))])
                            else:
                                mode = str(row[1]).lower()
                                supports_list.append([ni, 1 if mode in ("pin", "fixed", "roller_x") else 0, 1 if mode in ("pin", "fixed", "roller_y") else 0])
                elif res_obj.get("reactions"):
                    for ni, rpair in enumerate(res_obj["reactions"]):
                        rx = abs(float(rpair[0])) > 1e-6
                        ry = abs(float(rpair[1])) > 1e-6
                        if rx or ry:
                            supports_list.append([ni, int(rx), int(ry)])
            except Exception:
                _logger.debug("Не удалось разобрать узлы и опоры фермы", exc_info=True)
                nodes_m = []

        # Built-in engineering demo truss when user clicks "+ FEM Truss" before defining variables
        if len(nodes_m) < 2 or not elems_idx:
            nodes_m = [
                [0.0, 0.0],
                [3.0, 0.0],
                [6.0, 0.0],
                [1.5, 2.0],
                [4.5, 2.0],
            ]
            elems_idx = [[0, 1], [1, 2], [3, 4], [0, 3], [3, 1], [1, 4], [4, 2]]
            disp_m = [
                [0.0, 0.0],
                [0.0006, -0.0042],
                [0.0012, 0.0],
                [0.0009, -0.0031],
                [0.0003, -0.0031],
            ]
            forces_kn = [37.5, 37.5, -75.0, -62.5, 62.5, 62.5, -62.5]
            supports_list = [[0, 1, 1], [2, 0, 1]]

        max_d_m = max((math.hypot(d[0], d[1]) for d in disp_m), default=0.0)
        xs_n = [p[0] for p in nodes_m]
        ys_n = [p[1] for p in nodes_m]
        char_len = max(max(xs_n) - min(xs_n), max(ys_n) - min(ys_n), 1.0)
        scale_eff = (0.11 * char_len / max_d_m) if max_d_m > 1e-12 else 1.0
        # Round scale to a clean engineering multiplier
        if scale_eff > 10:
            scale_eff = round(scale_eff / 10.0) * 10.0
        else:
            scale_eff = round(scale_eff, 1)

        svg = build_truss2d_svg(
            nodes_m,
            elems_idx,
            disp_m,
            forces_kn,
            supports_list,
            scale=scale_eff,
            max_disp_mm=max_d_m * 1000.0,
            title=region.plot_title or "Деформированная схема 2D МКЭ-фермы",
        )
        grid_payload = {
            "type": "truss2d",
            "nodes": nodes_m,
            "elements": elems_idx,
            "disp": disp_m,
            "forces_kn": [round(f, 3) for f in forces_kn],
            "supports": supports_list,
            "scale": scale_eff,
            "max_disp_mm": round(max_d_m * 1000.0, 4),
            "max_force_kn": round(max((abs(f) for f in forces_kn), default=0.0), 3),
        }
        return [], svg, grid_payload

    # --- Tornado sensitivity chart ---
    if ptype == "tornado":
        expr = (region.plot_exprs[0] if region.plot_exprs else "").strip()
        tornado_items: list[dict[str, Any]] = []
        detected_u: pint.Unit | None = parse_unit(region.x_unit) if region.x_unit else None

        if expr:
            try:
                raw_val = eval_expr(expr, env)
                rows_raw = raw_val.tolist() if isinstance(raw_val, np.ndarray) else raw_val
                if isinstance(rows_raw, (list, tuple)):
                    for row in rows_raw:
                        if not isinstance(row, (list, tuple)) or len(row) < 3:
                            continue
                        name_s = str(row[0])
                        lo_r, hi_r = row[1], row[2]
                        if isinstance(lo_r, pint.Quantity):
                            if detected_u is None:
                                detected_u = lo_r.units
                            lo_v = float(lo_r.to(detected_u).magnitude)
                        else:
                            lo_v = float(lo_r)
                        if isinstance(hi_r, pint.Quantity):
                            if detected_u is None:
                                detected_u = hi_r.units
                            hi_v = float(hi_r.to(detected_u).magnitude)
                        else:
                            hi_v = float(hi_r)
                        swing_v = abs(hi_v - lo_v)
                        pct_v = float(row[4]) if len(row) >= 5 else None
                        if math.isfinite(lo_v) and math.isfinite(hi_v):
                            tornado_items.append(
                                {
                                    "name": name_s,
                                    "low": lo_v,
                                    "high": hi_v,
                                    "swing": swing_v,
                                    "impact_pct": pct_v,
                                }
                            )
            except Exception:
                _logger.debug("Не удалось вычислить параметры диаграммы чувствительности", exc_info=True)
                tornado_items = []

        if not tornado_items:
            # Clean engineering sensitivity preset (±10% parameter impact on beam stress sigma)
            tornado_items = [
                {"name": "Пролёт L (±10%)", "low": 123.7, "high": 184.8, "swing": 61.1, "impact_pct": 50.0},
                {"name": "Нагрузка q (±10%)", "low": 137.4, "high": 168.0, "swing": 30.6, "impact_pct": 25.0},
                {"name": "Момент сопр. Wx (±10%)", "low": 169.7, "high": 138.8, "swing": 30.9, "impact_pct": 25.0},
            ]

        tot_swing = sum(it["swing"] for it in tornado_items) or 1.0
        for it in tornado_items:
            if it["impact_pct"] is None or not math.isfinite(float(it["impact_pct"])):
                it["impact_pct"] = round(100.0 * it["swing"] / tot_swing, 2)
        tornado_items.sort(key=lambda it: float(it["swing"]), reverse=True)

        base_v = float(np.mean([0.5 * (it["low"] + it["high"]) for it in tornado_items]))
        u_str = format_unit_short(detected_u) if detected_u is not None else (region.x_unit or "")
        xl = region.x_label if (region.x_label and region.x_label != "x") else "Отклик"
        svg = build_tornado_svg(
            tornado_items,
            base_val=base_v,
            title=region.plot_title or "Торнадо-диаграмма чувствительности",
            x_label=xl,
            unit=u_str,
        )
        grid_payload = {
            "type": "tornado",
            "base": round(base_v, 6),
            "items": tornado_items,
            "unit": u_str,
            "x_label": xl,
        }
        return [], svg, grid_payload

    # --- Polar plot r(theta) ---
    if ptype == "polar":
        th_min_expr = region.x_min if (region.x_min and region.x_min.strip()) else "0"
        th_max_expr = region.x_max if (region.x_max and region.x_max.strip()) else "2*pi"
        t0, t1, t_unit_obj = _extract_range(th_min_expr, th_max_expr, region.x_unit, eval_expr, env)
        x_u_raw = (region.x_unit or "").strip().lower()
        is_deg = (
            x_u_raw in ("deg", "degree", "degrees", "°")
            or (t_unit_obj is not None and str(t_unit_obj) == "degree")
            or (abs(t1 - t0) > 25.0 and x_u_raw not in ("rad", "radian", "radians"))
        )
        n_pts = max(48, min(int(region.samples or 180), 1000))
        thetas_input = np.linspace(t0, t1, n_pts)
        exprs = [e.strip() for e in (region.plot_exprs or []) if e and e.strip()]
        if not exprs:
            exprs = ["1 + 0.5 * cos(3 * theta)"]

        r_unit_obj = parse_unit(region.y_unit) if region.y_unit else None
        detected_r_unit = r_unit_obj
        var_name = region.plot_var or "theta"
        curves: list[dict[str, Any]] = []

        for expr in exprs:
            th_rad_list: list[float] = []
            r_list: list[float] = []
            for tv in thetas_input:
                th_rad = math.radians(float(tv)) if is_deg else float(tv)
                th_arg = ureg.Quantity(float(tv), ureg.deg) if is_deg else float(tv)
                local_env = dict(env)
                local_env[var_name] = th_arg
                local_env.setdefault("theta", th_arg)
                local_env.setdefault("phi", th_arg)
                local_env.setdefault("x", th_arg)
                try:
                    rv = eval_expr(expr, local_env)
                    if isinstance(rv, pint.Quantity):
                        if detected_r_unit is None:
                            detected_r_unit = rv.units
                        r_num = float(rv.to(detected_r_unit).magnitude)
                    else:
                        r_num = float(rv)
                    if math.isfinite(r_num):
                        th_rad_list.append(round(th_rad, 6))
                        r_list.append(round(r_num, 6))
                except Exception:
                    if not sample_error_logged:
                        sample_error_logged = True
                        _logger.debug("Пропущена точка полярного графика", exc_info=True)
                    continue
            curves.append({"label": expr, "theta_rad": th_rad_list, "r": r_list})

        r_u_str = format_unit_short(detected_r_unit) if detected_r_unit is not None else ""
        rl_base = region.y_label if (region.y_label and region.y_label != "y") else "r"
        rl = f"{rl_base} [{r_u_str}]" if r_u_str and "[" not in rl_base else rl_base
        svg = build_polar_svg(curves, title=region.plot_title, r_label=rl)
        all_r = [abs(v) for c in curves for v in c.get("r", []) if math.isfinite(v)]
        grid_payload = {
            "type": "polar",
            "curves": curves,
            "r_max": max(all_r) if all_r else 1.0,
            "r_unit": r_u_str,
            "r_label": rl,
            "angle_unit": "deg" if is_deg else "rad",
        }
        return [], svg, grid_payload

    # --- Boxplot (Tukey Q1..Q3, whiskers, median, mean, outliers) ---
    if ptype == "boxplot":
        exprs = [e.strip() for e in (region.plot_exprs or []) if e and e.strip()] or ["x"]
        y_unit_obj = parse_unit(region.y_unit) if region.y_unit else None
        detected_u = y_unit_obj
        styles_bp = list(region.plot_series_styles or [])
        groups: list[dict[str, Any]] = []

        for idx_g, expr in enumerate(exprs):
            vals_g: list[float] = []
            try:
                direct_v = eval_expr(expr, env)
                raw_arr = direct_v.magnitude if isinstance(direct_v, pint.Quantity) else direct_v
                if isinstance(direct_v, pint.Quantity) and detected_u is None:
                    detected_u = direct_v.units
                if isinstance(raw_arr, (np.ndarray, list, tuple)):
                    flat = np.asarray(raw_arr, dtype=object).ravel()
                    for item in flat:
                        if isinstance(item, pint.Quantity):
                            if detected_u is None:
                                detected_u = item.units
                            fv = float(item.to(detected_u).magnitude)
                        else:
                            fv = float(item)
                        if math.isfinite(fv):
                            vals_g.append(fv)
            except Exception:
                pass

            if not vals_g:
                # Sample expression as f(x) over [x_min, x_max]
                x0, x1, x_u_obj = _extract_range(region.x_min or "0", region.x_max or "10", region.x_unit, eval_expr, env)
                n_s = max(20, min(int(region.samples or 80), 400))
                for xv in np.linspace(x0, x1, n_s):
                    loc_e = dict(env)
                    loc_e[region.plot_var or "x"] = ureg.Quantity(float(xv), x_u_obj) if x_u_obj is not None else float(xv)
                    try:
                        yv = eval_expr(expr, loc_e)
                        if isinstance(yv, pint.Quantity):
                            if detected_u is None:
                                detected_u = yv.units
                            fv = float(yv.to(detected_u).magnitude)
                        else:
                            fv = float(yv)
                        if math.isfinite(fv):
                            vals_g.append(fv)
                    except Exception:
                        continue

            if vals_g:
                arr_g = np.asarray(vals_g, dtype=float)
                q1, med, q3 = (float(v) for v in np.percentile(arr_g, [25, 50, 75]))
                iqr = q3 - q1
                lo_fence = q1 - 1.5 * iqr
                hi_fence = q3 + 1.5 * iqr
                inliers = arr_g[(arr_g >= lo_fence) & (arr_g <= hi_fence)]
                w_lo = float(np.min(inliers)) if inliers.size else float(np.min(arr_g))
                w_hi = float(np.max(inliers)) if inliers.size else float(np.max(arr_g))
                outliers = [round(float(v), 6) for v in arr_g[(arr_g < lo_fence) | (arr_g > hi_fence)].tolist()]
                st_g = styles_bp[idx_g] if idx_g < len(styles_bp) and isinstance(styles_bp[idx_g], dict) else {}
                lbl_g = str(st_g.get("label") or "").strip() or expr
                groups.append(
                    {
                        "label": lbl_g,
                        "color": str(st_g.get("color") or "").strip(),
                        "n": int(arr_g.size),
                        "q1": round(q1, 6),
                        "median": round(med, 6),
                        "q3": round(q3, 6),
                        "iqr": round(iqr, 6),
                        "whisker_low": round(w_lo, 6),
                        "whisker_high": round(w_hi, 6),
                        "mean": round(float(np.mean(arr_g)), 6),
                        "outliers": outliers,
                    }
                )

        y_u_str = format_unit_short(detected_u) if detected_u is not None else ""
        yl_base = region.y_label or "Значение"
        yl = f"{yl_base} [{y_u_str}]" if y_u_str and "[" not in yl_base else yl_base
        svg = build_boxplot_svg(groups, title=region.plot_title, y_label=yl)
        return [], svg, {"type": "boxplot", "groups": groups, "y_unit": y_u_str, "y_label": yl}

    # --- Histogram plot ---
    if ptype == "histogram":
        expr = (region.plot_exprs[0] if region.plot_exprs else "").strip()
        samples_list: list[float] = []
        detected_u: pint.Unit | None = parse_unit(region.x_unit) if region.x_unit else None

        # 1) Try evaluating expression directly as a vector/matrix/list in env
        if expr:
            try:
                direct_val = eval_expr(expr, env)
                direct_nums, direct_u = _flatten_numeric_samples(direct_val)
                if len(direct_nums) >= 2:
                    if detected_u is not None and direct_u is not None and direct_u != detected_u:
                        q_conv = ureg.Quantity(direct_nums, direct_u).to(detected_u).magnitude
                        samples_list = [float(v) for v in q_conv if math.isfinite(float(v))]
                    else:
                        if detected_u is None:
                            detected_u = direct_u
                        samples_list = direct_nums
            except Exception:
                _logger.debug("Прямое вычисление выборки недоступно, используется сетка", exc_info=True)
                samples_list = []

        # 2) Fallback: sample expression as f(x) across [x_min, x_max]
        if len(samples_list) < 2:
            expr_eff = expr or "sin(x) + 0.35 * cos(3 * x)"
            x0, x1, x_u_obj = _extract_range(region.x_min or "0", region.x_max or "10", region.x_unit, eval_expr, env)
            n_sample = 240
            grid = np.linspace(x0, x1, n_sample)
            var_name = region.plot_var or "x"
            for xv in grid:
                local_env = dict(env)
                local_env[var_name] = ureg.Quantity(float(xv), x_u_obj) if x_u_obj is not None else float(xv)
                try:
                    yv = eval_expr(expr_eff, local_env)
                    if isinstance(yv, pint.Quantity):
                        if detected_u is None:
                            detected_u = yv.units
                        num = float(yv.to(detected_u).magnitude)
                    else:
                        num = float(yv)
                    if math.isfinite(num):
                        samples_list.append(num)
                except Exception:
                    if not sample_error_logged:
                        sample_error_logged = True
                        _logger.debug("Пропущено значение выборки", exc_info=True)
                    continue

        if not samples_list:
            svg = build_histogram_svg([], [], 0.0, 0.0, 0, title=region.plot_title, x_label=region.x_label or "x")
            return [], svg, {"type": "histogram", "edges": [], "counts": [], "mean": 0.0, "std": 0.0, "n": 0}

        arr = np.asarray(samples_list, dtype=float)
        n_tot = int(arr.size)
        mean_val = float(np.mean(arr))
        std_val = float(np.std(arr, ddof=1)) if n_tot > 1 else 0.0

        # Auto bins via Sturges rule unless user explicitly picked 3..45 bins in region.samples
        raw_bins = int(region.samples or 0)
        if 3 <= raw_bins <= 45:
            bins_n = raw_bins
        else:
            bins_n = max(5, min(28, round(1.0 + 3.322 * math.log10(max(n_tot, 2)))))

        counts_arr, edges_arr = np.histogram(arr, bins=bins_n)
        counts = [int(c) for c in counts_arr.tolist()]
        edges = [round(float(e), 6) for e in edges_arr.tolist()]

        x_u_str = format_unit_short(detected_u) if detected_u is not None else ""
        xl_base = region.x_label or "Значение"
        xl = f"{xl_base} [{x_u_str}]" if x_u_str and "[" not in xl_base else xl_base
        yl = region.y_label if (region.y_label and region.y_label != "y") else "Частота"

        svg = build_histogram_svg(
            edges,
            counts,
            mean_val,
            std_val,
            n_tot,
            title=region.plot_title,
            x_label=xl,
            y_label=yl,
        )
        grid_payload = {
            "type": "histogram",
            "edges": edges,
            "counts": counts,
            "mean": round(mean_val, 6),
            "std": round(std_val, 6),
            "n": n_tot,
            "bins": bins_n,
            "x_unit": x_u_str,
            "x_label": xl,
            "y_label": yl,
        }
        return [], svg, grid_payload

    # --- 2D Vector field / Quiver plot (u(x, y), v(x, y)) ---
    if ptype == "quiver":
        x0, x1, x_unit_obj = _extract_range(region.x_min or "-3", region.x_max or "3", region.x_unit, eval_expr, env)
        y0, y1, y_unit_obj = _extract_range(region.y_min or "-3", region.y_max or "3", region.y_unit, eval_expr, env)
        raw_n = int(region.samples or 13)
        grid_n = 13 if raw_n > 28 else max(5, min(raw_n, 24))
        xs = [round(float(v), 6) for v in np.linspace(x0, x1, grid_n)]
        ys = [round(float(v), 6) for v in np.linspace(y0, y1, grid_n)]

        exprs = [e.strip() for e in (region.plot_exprs or []) if e and e.strip()]
        if len(exprs) == 1 and ";" in exprs[0]:
            parts = [p.strip() for p in exprs[0].split(";") if p.strip()]
            exprs = parts
        u_expr = exprs[0] if len(exprs) >= 1 else "-y"
        v_expr = exprs[1] if len(exprs) >= 2 else "x"

        v_unit_obj = parse_unit(region.z_unit) if region.z_unit else None
        detected_v_unit = v_unit_obj
        u_mat: list[list[float]] = []
        v_mat: list[list[float]] = []
        mag_mat: list[list[float]] = []

        vx = region.plot_var or "x"
        vy = region.plot_var_y or "y"
        for yv in ys:
            row_u: list[float] = []
            row_v: list[float] = []
            row_m: list[float] = []
            for xv in xs:
                local_env = dict(env)
                local_env[vx] = ureg.Quantity(float(xv), x_unit_obj) if x_unit_obj is not None else float(xv)
                local_env[vy] = ureg.Quantity(float(yv), y_unit_obj) if y_unit_obj is not None else float(yv)
                try:
                    u_raw = eval_expr(u_expr, local_env)
                    v_raw = eval_expr(v_expr, local_env)
                    if isinstance(u_raw, pint.Quantity):
                        if detected_v_unit is None:
                            detected_v_unit = u_raw.units
                        u_num = float(u_raw.to(detected_v_unit).magnitude)
                    else:
                        u_num = float(u_raw)
                    if isinstance(v_raw, pint.Quantity):
                        if detected_v_unit is None:
                            detected_v_unit = v_raw.units
                        v_num = float(v_raw.to(detected_v_unit).magnitude)
                    else:
                        v_num = float(v_raw)
                    if math.isfinite(u_num) and math.isfinite(v_num):
                        row_u.append(round(u_num, 6))
                        row_v.append(round(v_num, 6))
                        row_m.append(round(math.hypot(u_num, v_num), 6))
                    else:
                        row_u.append(float("nan"))
                        row_v.append(float("nan"))
                        row_m.append(float("nan"))
                except Exception:
                    if not sample_error_logged:
                        sample_error_logged = True
                        _logger.debug("Пропущена точка векторного поля", exc_info=True)
                    row_u.append(float("nan"))
                    row_v.append(float("nan"))
                    row_m.append(float("nan"))
            u_mat.append(row_u)
            v_mat.append(row_v)
            mag_mat.append(row_m)

        x_u = format_unit_short(x_unit_obj) if x_unit_obj is not None else ""
        y_u = format_unit_short(y_unit_obj) if y_unit_obj is not None else ""
        v_u = format_unit_short(detected_v_unit) if detected_v_unit is not None else ""
        xl = f"{region.x_label} [{x_u}]" if x_u and "[" not in region.x_label else region.x_label
        yl = f"{region.y_label} [{y_u}]" if y_u and "[" not in region.y_label else region.y_label
        base_vl = region.z_label if (region.z_label and region.z_label != "z") else "|V|"
        vl = f"{base_vl} [{v_u}]" if v_u and "[" not in base_vl else base_vl

        svg = build_quiver_svg(
            xs,
            ys,
            u_mat,
            v_mat,
            mag_mat,
            title=region.plot_title,
            x_label=xl,
            y_label=yl,
            v_label=vl,
        )
        finite_m = [m for row in mag_mat for m in row if math.isfinite(m)]
        grid_payload = {
            "type": "quiver",
            "x": xs,
            "y": ys,
            "u": [[None if not math.isfinite(val) else val for val in row] for row in u_mat],
            "v": [[None if not math.isfinite(val) else val for val in row] for row in v_mat],
            "mag": [[None if not math.isfinite(val) else val for val in row] for row in mag_mat],
            "x_unit": x_u,
            "y_unit": y_u,
            "v_unit": v_u,
            "v_label": vl,
            "u_expr": u_expr,
            "v_expr": v_expr,
            "mag_min": min(finite_m) if finite_m else 0.0,
            "mag_max": max(finite_m) if finite_m else 0.0,
        }
        return [], svg, grid_payload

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
                    if not sample_error_logged:
                        sample_error_logged = True
                        _logger.debug("Пропущена точка поверхности", exc_info=True)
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
                project_contours=region.project_contours,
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

    # --- Standard 2D XY plot (multi-curve + optional dual-Y + markers + log10) ---
    x0, x1, x_unit_obj = _extract_range(region.x_min or "0", region.x_max or "10", region.x_unit, eval_expr, env)
    n = max(10, min(int(region.samples or 120), 1000))
    if region.log_x:
        if x1 > 0:
            x0_eff = x0 if x0 > 0 else max(x1 * 1e-4, 1e-6)
            if x0_eff >= x1:
                x0_eff = x1 * 0.01
            grid = np.geomspace(x0_eff, x1, n)
        else:
            grid = np.linspace(x0, x1, n)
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
                if not sample_error_logged:
                    sample_error_logged = True
                    _logger.debug("Пропущена точка основной кривой", exc_info=True)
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
                if not sample_error_logged:
                    sample_error_logged = True
                    _logger.debug("Пропущена точка дополнительной кривой", exc_info=True)
                continue
        sec_series.append({"label": expr, "x": xs_c, "y": ys_c, "axis": "y2"})

    # Horizontal markers (tolerance / allowable limits)
    marker_objs: list[dict[str, Any]] = []
    for mk_expr in region.plot_markers:
        try:
            mv = eval_expr(mk_expr, env)
            if isinstance(mv, pint.Quantity):
                m_unit = detected_y_unit if detected_y_unit is not None else mv.units
                m_num = float(mv.to(m_unit).magnitude)
                u_txt = format_unit_short(m_unit)
            else:
                m_num = float(mv)
                u_txt = format_unit_short(detected_y_unit) if detected_y_unit is not None else ""
            if math.isfinite(m_num):
                lbl = f"{mk_expr} = {_fmt_tick(m_num)} {u_txt}".strip()
                marker_objs.append({"label": lbl, "value": round(m_num, 6), "unit": u_txt})
        except Exception:
            _logger.debug("Пропущена отметка оси", exc_info=True)
            continue

    x_u_str = format_unit_short(x_unit_obj) if x_unit_obj is not None else ""
    y_u_str = format_unit_short(detected_y_unit) if detected_y_unit is not None else ""
    y2_u_str = format_unit_short(detected_y2_unit) if detected_y2_unit is not None else ""

    styles_all = list(region.plot_series_styles or [])
    for idx_s, s_item in enumerate(series):
        s_item["x_unit"] = x_u_str
        s_item["y_unit"] = y_u_str
        if idx_s < len(styles_all) and isinstance(styles_all[idx_s], dict):
            st_i = dict(styles_all[idx_s])
            s_item["style"] = st_i
            if str(st_i.get("label") or "").strip():
                s_item["label"] = str(st_i["label"]).strip()
    base_sec = len(series)
    for idx_s, s_item in enumerate(sec_series):
        s_item["x_unit"] = x_u_str
        s_item["y_unit"] = y2_u_str
        st_idx = base_sec + idx_s
        if st_idx < len(styles_all) and isinstance(styles_all[st_idx], dict):
            st_i = dict(styles_all[st_idx])
            s_item["style"] = st_i
            if str(st_i.get("label") or "").strip():
                s_item["label"] = str(st_i["label"]).strip()

    def _fmt_axis_label(lbl: str, u_str: str) -> str:
        if not u_str or not lbl:
            return lbl
        # Avoid duplicate unit suffix when label already has `[...]` or explicit GOST `, <unit>`
        if "[" in lbl or ", " in lbl:
            return lbl
        return f"{lbl} [{u_str}]"

    xl = _fmt_axis_label(region.x_label, x_u_str)
    yl = _fmt_axis_label(region.y_label, y_u_str)
    y2l_base = region.y2_label or (region.plot_secondary_exprs[0] if region.plot_secondary_exprs else "")
    y2l = _fmt_axis_label(y2l_base, y2_u_str)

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
        annotate_extrema=region.annotate_extrema,
    )
    all_series = series + sec_series
    if marker_objs and all_series:
        all_series[0]["markers"] = marker_objs
    return all_series, svg, None
