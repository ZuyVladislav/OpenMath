"""Pure-Python 2D DXF R12 (AC1009) exporter for standard GOST structural & mechanical cross-sections.

Produces clean, 100% standard AutoCAD R12 DXF files with zero external or GPL dependencies,
directly importable into KOMPAS-3D, NanoCAD, AutoCAD, FreeCAD, and LibreCAD.

Supported profile & engineering drawing kinds:
- `ibeam`          : Hot-rolled steel I-beam (GOST 8239-89)
- `channel`        : Hot-rolled steel channel (GOST 8240-97)
- `angle`          : Equal-leg steel angle (GOST 8509-93)
- `flange`         : Flat welding steel pipe flange cross-section (GOST 33259-2015)
- `pipe`           : Round steel pipe (GOST 10704-91)
- `box`            : Bent welded rectangular/square hollow section (GOST 30245-2003)
- `flange_drawing` : Parametric GOST 33259 flange 2D drawing with bolt circle, axes, dimensions & leader
- `beam_elevation` : Parametric beam structural scheme (span L, pin/roller supports, load vectors, dimensions)
"""

from __future__ import annotations

import math
import pathlib
from collections.abc import Mapping
from typing import Any

from openmath.cad.base import CadBridgeError
from openmath.engine.gost_catalog import make_gost_builtins


def _fmt(val: float) -> str:
    if abs(val) < 1e-12:
        return "0.0"
    return f"{float(val):.6f}".rstrip("0").rstrip(".") or "0"


def _to_mm(val: Any) -> float:
    if hasattr(val, "to"):
        return float(val.to("mm").magnitude)
    return float(val)


class _DxfR12Writer:
    """Minimal deterministic DXF R12 (AC1009) ASCII writer."""

    def __init__(self) -> None:
        self._entities: list[str] = []
        self._xs: list[float] = []
        self._ys: list[float] = []
        self._used_layers: set[str] = set()
        self.entity_count: int = 0

    def _track(self, x: float, y: float) -> None:
        self._xs.append(float(x))
        self._ys.append(float(y))

    def _use_layer(self, layer: str) -> str:
        self._used_layers.add(layer)
        return layer

    def add_line(self, x1: float, y1: float, x2: float, y2: float, *, layer: str = "CONTOUR") -> None:
        self._track(x1, y1)
        self._track(x2, y2)
        self._use_layer(layer)
        self.entity_count += 1
        self._entities.append(
            "\n".join(
                [
                    "0", "LINE",
                    "8", layer,
                    "10", _fmt(x1),
                    "20", _fmt(y1),
                    "30", "0.0",
                    "11", _fmt(x2),
                    "21", _fmt(y2),
                    "31", "0.0",
                ]
            )
        )

    def add_circle(self, cx: float, cy: float, radius: float, *, layer: str = "CONTOUR") -> None:
        r = abs(float(radius))
        self._track(cx - r, cy - r)
        self._track(cx + r, cy + r)
        self._use_layer(layer)
        self.entity_count += 1
        self._entities.append(
            "\n".join(
                [
                    "0", "CIRCLE",
                    "8", layer,
                    "10", _fmt(cx),
                    "20", _fmt(cy),
                    "30", "0.0",
                    "40", _fmt(r),
                ]
            )
        )

    def add_closed_polyline(self, points: list[tuple[float, float]], *, layer: str = "CONTOUR") -> None:
        if len(points) < 3:
            return
        self._use_layer(layer)
        lines = [
            "0", "POLYLINE",
            "8", layer,
            "66", "1",
            "10", "0.0",
            "20", "0.0",
            "30", "0.0",
            "70", "1",
        ]
        for x, y in points:
            self._track(x, y)
            lines.extend(
                [
                    "0", "VERTEX",
                    "8", layer,
                    "10", _fmt(x),
                    "20", _fmt(y),
                    "30", "0.0",
                ]
            )
        lines.extend(["0", "SEQEND", "8", layer])
        self.entity_count += 1
        self._entities.append("\n".join(lines))

    def add_text(self, x: float, y: float, text: str, *, height: float = 5.0, layer: str = "TEXT") -> None:
        self._track(x, y)
        self._use_layer(layer)
        self.entity_count += 1
        clean = str(text).replace("\r", " ").replace("\n", " ")
        self._entities.append(
            "\n".join(
                [
                    "0", "TEXT",
                    "8", layer,
                    "10", _fmt(x),
                    "20", _fmt(y),
                    "30", "0.0",
                    "40", _fmt(height),
                    "1", clean,
                ]
            )
        )

    def add_arrow(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        *,
        head_len: float = 10.0,
        layer: str = "DIMENSIONS",
    ) -> None:
        """Draw a straight vector shaft with an engineering arrowhead at (x2, y2)."""
        self.add_line(x1, y1, x2, y2, layer=layer)
        dx, dy = x2 - x1, y2 - y1
        dist = math.hypot(dx, dy)
        if dist < 1e-9:
            return
        ux, uy = dx / dist, dy / dist
        px, py = -uy, ux
        hl = min(abs(head_len), dist * 0.45)
        hw = hl * 0.32
        bx, by = x2 - hl * ux, y2 - hl * uy
        self.add_line(x2, y2, bx + hw * px, by + hw * py, layer=layer)
        self.add_line(x2, y2, bx - hw * px, by - hw * py, layer=layer)

    def add_dimension_linear(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        *,
        offset: float = 20.0,
        label: str = "",
        text_height: float = 5.0,
        dim_layer: str = "DIMENSIONS",
        text_layer: str = "TEXT",
    ) -> None:
        """Draw an engineering linear dimension with extension lines, ticks/arrows, and label."""
        dx, dy = x2 - x1, y2 - y1
        dist = math.hypot(dx, dy)
        if dist < 1e-9:
            return
        ux, uy = dx / dist, dy / dist
        nx, ny = -uy, ux  # Normal direction; positive offset goes in (nx, ny)
        sign = 1.0 if offset >= 0 else -1.0
        ext_over = max(2.0, abs(offset) * 0.14)

        dx1, dy1 = x1 + nx * offset, y1 + ny * offset
        dx2, dy2 = x2 + nx * offset, y2 + ny * offset

        # Extension lines
        self.add_line(x1, y1, dx1 + nx * sign * ext_over, dy1 + ny * sign * ext_over, layer=dim_layer)
        self.add_line(x2, y2, dx2 + nx * sign * ext_over, dy2 + ny * sign * ext_over, layer=dim_layer)
        # Dimension line + arrowheads at both ends
        self.add_line(dx1, dy1, dx2, dy2, layer=dim_layer)
        hl = max(2.5, min(text_height * 1.1, dist * 0.18))
        hw = hl * 0.28
        for (tx, ty), d_sgn in (((dx1, dy1), 1.0), ((dx2, dy2), -1.0)):
            bx, by = tx + d_sgn * hl * ux, ty + d_sgn * hl * uy
            self.add_line(tx, ty, bx + hw * nx, by + hw * ny, layer=dim_layer)
            self.add_line(tx, ty, bx - hw * nx, by - hw * ny, layer=dim_layer)

        if label:
            mx = 0.5 * (dx1 + dx2) - (len(label) * text_height * 0.28) * abs(ux)
            my = 0.5 * (dy1 + dy2) + text_height * 0.35
            self.add_text(mx, my, label, height=text_height, layer=text_layer)

    def add_leader(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        shelf_dx: float,
        label: str,
        *,
        text_height: float = 5.0,
        dim_layer: str = "DIMENSIONS",
        text_layer: str = "TEXT",
    ) -> None:
        """Draw a GOST leader callout: arrow to (x0, y0), angled leg to (x1, y1), horizontal shelf, and text."""
        self.add_arrow(x1, y1, x0, y0, head_len=max(2.5, text_height * 1.1), layer=dim_layer)
        x2 = x1 + shelf_dx
        self.add_line(x1, y1, x2, y1, layer=dim_layer)
        tx = min(x1, x2) + text_height * 0.3
        self.add_text(tx, y1 + text_height * 0.35, label, height=text_height, layer=text_layer)

    def add_gost_frame(
        self,
        *,
        title: str = "Engineering Drawing",
        designation: str = "OM-00.001",
        material: str = "Steel C245",
        author: str = "",
        sheet_format: str = "auto",
    ) -> dict[str, Any]:
        """Wrap current drawing entities inside a GOST 2.104 A4/A3 border (20/5/5/5 mm) and title block on layer FRAME."""
        bb = self.bbox()
        dw = max(bb["xmax"] - bb["xmin"], 10.0)
        dh = max(bb["ymax"] - bb["ymin"], 10.0)

        # Standard GOST 2.301 sheet dimensions (landscape A4: 297x210, A3: 420x297)
        fmt = (sheet_format or "auto").strip().upper()
        if fmt == "A4":
            sheet_w, sheet_h = 297.0, 210.0
        elif fmt == "A3":
            sheet_w, sheet_h = 420.0, 297.0
        else:
            if dw > 240.0 or dh > 165.0:
                fmt, sheet_w, sheet_h = "A3", 420.0, 297.0
            else:
                fmt, sheet_w, sheet_h = "A4", 297.0, 210.0

        # Inner drawing area above title block: margins 20 left, 5 right, 5 top, 5 bottom; title block 185x55
        usable_w = sheet_w - 25.0
        usable_h = sheet_h - 10.0 - 60.0
        raw_scale = max(dw / (usable_w * 0.78), dh / (usable_h * 0.75), 0.1)
        # Pick clean GOST 2.302 scale factor (model units per sheet mm)
        std_scales = (0.1, 0.2, 0.25, 0.5, 1.0, 2.0, 2.5, 4.0, 5.0, 10.0, 20.0, 25.0, 50.0, 100.0, 200.0)
        scale = next((s for s in std_scales if s >= raw_scale), math.ceil(raw_scale / 50.0) * 50.0)
        scale_label = f"1:{_fmt(scale)}" if scale >= 1.0 else f"{_fmt(1.0 / scale)}:1"

        fw = sheet_w * scale
        fh = sheet_h * scale
        m_left = 20.0 * scale
        m_other = 5.0 * scale
        tb_w = 185.0 * scale
        tb_h = 55.0 * scale

        # Center drawing inside usable region above the title block
        cx_d = 0.5 * (bb["xmin"] + bb["xmax"])
        cy_d = 0.5 * (bb["ymin"] + bb["ymax"])
        x0 = cx_d - m_left - 0.5 * (fw - m_left - m_other)
        y0 = cy_d - (m_other + tb_h) - 0.5 * (fh - 2.0 * m_other - tb_h)
        x1, y1 = x0 + fw, y0 + fh

        # Outer cut sheet border & inner GOST 2.104 frame (20/5/5/5 mm)
        self.add_closed_polyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], layer="FRAME")
        ix0, iy0 = x0 + m_left, y0 + m_other
        ix1, iy1 = x1 - m_other, y1 - m_other
        self.add_closed_polyline([(ix0, iy0), (ix1, iy0), (ix1, iy1), (ix0, iy1)], layer="FRAME")

        # GOST 2.104 Form 1 title block (185 x 55 mm at bottom-right of inner frame)
        tx0, ty0 = ix1 - tb_w, iy0
        tx1, ty1 = ix1, iy0 + tb_h
        self.add_closed_polyline([(tx0, ty0), (tx1, ty0), (tx1, ty1), (tx0, ty1)], layer="FRAME")

        # Vertical grid lines inside title block (offsets from tx0 in mm: 7, 17, 40, 55, 65, 135, 150, 167)
        col_x = [tx0 + off * scale for off in (7.0, 17.0, 40.0, 55.0, 65.0, 135.0, 150.0, 167.0)]
        # Full-height separator between left signature block (65 mm) and main fields (120 mm)
        self.add_line(col_x[4], ty0, col_x[4], ty1, layer="FRAME")
        # Left columns (Izm / List / N dokum / Podp / Data)
        for cx in col_x[:4]:
            self.add_line(cx, ty0, cx, ty1, layer="FRAME")
        # Right columns for Lit / Mass / Scale (height 40 mm from ty0)
        for cx in col_x[5:]:
            self.add_line(cx, ty0 + 20.0 * scale, cx, ty0 + 40.0 * scale, layer="FRAME")
        self.add_line(col_x[5], ty0, col_x[5], ty0 + 40.0 * scale, layer="FRAME")

        # Horizontal lines inside title block
        for row_mm in (5.0, 10.0, 15.0, 20.0, 25.0, 30.0, 35.0, 40.0, 45.0, 50.0):
            ry = ty0 + row_mm * scale
            self.add_line(tx0, ry, col_x[4], ry, layer="FRAME")
        # Main right-side horizontal dividers (15 mm material, 40 mm title, 55 mm designation)
        self.add_line(col_x[4], ty0 + 15.0 * scale, col_x[5], ty0 + 15.0 * scale, layer="FRAME")
        self.add_line(col_x[4], ty0 + 40.0 * scale, tx1, ty0 + 40.0 * scale, layer="FRAME")
        self.add_line(col_x[5], ty0 + 20.0 * scale, tx1, ty0 + 20.0 * scale, layer="FRAME")
        self.add_line(col_x[5], ty0 + 35.0 * scale, tx1, ty0 + 35.0 * scale, layer="FRAME")

        # GOST 2.104 labels & values on TEXT layer
        th_sm = 2.5 * scale
        th_md = 3.5 * scale
        th_lg = 4.5 * scale
        self.add_text(tx0 + 1.5 * scale, ty0 + 26.0 * scale, "Разраб.", height=th_sm, layer="TEXT")
        self.add_text(tx0 + 1.5 * scale, ty0 + 21.0 * scale, "Пров.", height=th_sm, layer="TEXT")
        if author:
            self.add_text(col_x[1] + 1.5 * scale, ty0 + 26.0 * scale, str(author)[:18], height=th_sm, layer="TEXT")

        self.add_text(col_x[4] + 3.0 * scale, ty0 + 45.0 * scale, str(designation)[:36], height=th_lg, layer="TEXT")
        self.add_text(col_x[4] + 3.0 * scale, ty0 + 25.0 * scale, str(title)[:34], height=th_md, layer="TEXT")
        self.add_text(col_x[4] + 3.0 * scale, ty0 + 5.5 * scale, str(material)[:34], height=th_sm, layer="TEXT")

        self.add_text(col_x[5] + 2.0 * scale, ty0 + 36.2 * scale, "Лит.", height=th_sm, layer="TEXT")
        self.add_text(col_x[6] + 2.0 * scale, ty0 + 36.2 * scale, "Масса", height=th_sm, layer="TEXT")
        self.add_text(col_x[7] + 1.5 * scale, ty0 + 36.2 * scale, "Масштаб", height=th_sm, layer="TEXT")
        self.add_text(col_x[7] + 2.0 * scale, ty0 + 26.0 * scale, scale_label, height=th_md, layer="TEXT")
        self.add_text(col_x[5] + 2.0 * scale, ty0 + 7.5 * scale, f"Лист 1  ({fmt})", height=th_sm, layer="TEXT")

        return {
            "format": fmt,
            "scale": scale_label,
            "sheet_mm": [sheet_w, sheet_h],
            "margins_mm": {"left": 20, "top": 5, "right": 5, "bottom": 5},
            "designation": designation,
            "title": title,
            "material": material,
            "author": author,
        }

    def bbox(self) -> dict[str, float]:
        if not self._xs or not self._ys:
            return {"xmin": 0.0, "ymin": 0.0, "xmax": 0.0, "ymax": 0.0}
        return {
            "xmin": round(min(self._xs), 4),
            "ymin": round(min(self._ys), 4),
            "xmax": round(max(self._xs), 4),
            "ymax": round(max(self._ys), 4),
        }

    def render(self) -> str:
        bb = self.bbox()
        header = [
            "0", "SECTION",
            "2", "HEADER",
            "9", "$ACADVER",
            "1", "AC1009",
            "9", "$INSUNITS",
            "70", "4",
            "9", "$EXTMIN",
            "10", _fmt(bb["xmin"]),
            "20", _fmt(bb["ymin"]),
            "30", "0.0",
            "9", "$EXTMAX",
            "10", _fmt(bb["xmax"]),
            "20", _fmt(bb["ymax"]),
            "30", "0.0",
            "0", "ENDSEC",
        ]
        tables = [
            "0", "SECTION",
            "2", "TABLES",
            "0", "TABLE",
            "2", "LTYPE",
            "70", "2",
            "0", "LTYPE",
            "2", "CONTINUOUS",
            "70", "0",
            "3", "Solid line",
            "72", "65",
            "73", "0",
            "40", "0.0",
            "0", "LTYPE",
            "2", "CENTER",
            "70", "0",
            "3", "Center ____ _ ____ _ ____",
            "72", "65",
            "73", "4",
            "40", "20.0",
            "49", "12.0",
            "49", "-3.0",
            "49", "2.0",
            "49", "-3.0",
            "0", "ENDTAB",
            "0", "TABLE",
            "2", "LAYER",
            "70", "7",
            "0", "LAYER", "2", "CONTOUR", "70", "0", "62", "7", "6", "CONTINUOUS",
            "0", "LAYER", "2", "AXIS", "70", "0", "62", "1", "6", "CENTER",
            "0", "LAYER", "2", "AXES", "70", "0", "62", "1", "6", "CENTER",
            "0", "LAYER", "2", "DIMENSIONS", "70", "0", "62", "3", "6", "CONTINUOUS",
            "0", "LAYER", "2", "HOLES", "70", "0", "62", "5", "6", "CONTINUOUS",
            "0", "LAYER", "2", "TEXT", "70", "0", "62", "7", "6", "CONTINUOUS",
            "0", "LAYER", "2", "FRAME", "70", "0", "62", "7", "6", "CONTINUOUS",
            "0", "ENDTAB",
            "0", "ENDSEC",
        ]
        entities = [
            "0", "SECTION",
            "2", "ENTITIES",
            *self._entities,
            "0", "ENDSEC",
            "0", "EOF",
            "",
        ]
        return "\n".join(header + tables + entities)


DXF_PROFILE_KINDS: tuple[str, ...] = (
    "ibeam",
    "channel",
    "angle",
    "flange",
    "pipe",
    "box",
    "flange_drawing",
    "beam_elevation",
)


def build_gost_profile_dxf(
    kind: str,
    profile: str | int | float | None = None,
    *,
    params: Mapping[str, float] | None = None,
    include_axes: bool = True,
    include_label: bool = True,
    include_gost_frame: bool = False,
    gost_frame_meta: Mapping[str, str] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Generate a 2D DXF R12 cross-section for a GOST structural/mechanical profile.

    Returns `(dxf_text, metadata)`.
    """
    k = (kind or "").strip().lower()
    if k not in DXF_PROFILE_KINDS:
        raise CadBridgeError(f"Unsupported DXF profile kind '{kind}'. Expected one of: {', '.join(DXF_PROFILE_KINDS)}.")

    gost = make_gost_builtins()
    ov = {str(key): float(val) for key, val in (params or {}).items()}
    w = _DxfR12Writer()

    dims: dict[str, float] = {}
    standard = ""
    label = ""

    if k == "ibeam":
        prof = str(profile if profile is not None else "20")
        h = ov.get("h", _to_mm(gost["gost_ibeam"](prof, "h")))
        b = ov.get("b", _to_mm(gost["gost_ibeam"](prof, "b")))
        s = ov.get("s", _to_mm(gost["gost_ibeam"](prof, "s")))
        t = ov.get("t", _to_mm(gost["gost_ibeam"](prof, "t")))
        dims = {"h": h, "b": b, "s": s, "t": t}
        standard = "GOST 8239-89"
        label = f"I-Beam {prof} ({standard})"

        hb, hh, hs = b / 2.0, h / 2.0, s / 2.0
        pts = [
            (-hb, -hh), (hb, -hh), (hb, -hh + t), (hs, -hh + t),
            (hs, hh - t), (hb, hh - t), (hb, hh), (-hb, hh),
            (-hb, hh - t), (-hs, hh - t), (-hs, -hh + t), (-hb, -hh + t),
        ]
        w.add_closed_polyline(pts, layer="CONTOUR")
        if include_axes:
            ext = max(h, b) * 0.12
            w.add_line(-hb - ext, 0.0, hb + ext, 0.0, layer="AXES")
            w.add_line(0.0, -hh - ext, 0.0, hh + ext, layer="AXES")

    elif k == "channel":
        prof = str(profile if profile is not None else "16")
        h = ov.get("h", _to_mm(gost["gost_channel"](prof, "h")))
        b = ov.get("b", _to_mm(gost["gost_channel"](prof, "b")))
        s = ov.get("s", _to_mm(gost["gost_channel"](prof, "s")))
        t = ov.get("t", _to_mm(gost["gost_channel"](prof, "t")))
        dims = {"h": h, "b": b, "s": s, "t": t}
        standard = "GOST 8240-97"
        label = f"Channel {prof} ({standard})"

        hh = h / 2.0
        pts = [
            (0.0, -hh), (b, -hh), (b, -hh + t), (s, -hh + t),
            (s, hh - t), (b, hh - t), (b, hh), (0.0, hh),
        ]
        w.add_closed_polyline(pts, layer="CONTOUR")
        if include_axes:
            ext = max(h, b) * 0.12
            w.add_line(-ext, 0.0, b + ext, 0.0, layer="AXES")

    elif k == "angle":
        prof = str(profile if profile is not None else "75x6")
        b = ov.get("b", _to_mm(gost["gost_angle"](prof, "b")))
        t = ov.get("t", _to_mm(gost["gost_angle"](prof, "t")))
        dims = {"b": b, "t": t}
        standard = "GOST 8509-93"
        label = f"Angle {prof} ({standard})"

        pts = [(0.0, 0.0), (b, 0.0), (b, t), (t, t), (t, b), (0.0, b)]
        w.add_closed_polyline(pts, layer="CONTOUR")
        if include_axes:
            ext = b * 0.12
            w.add_line(-ext, 0.0, b + ext, 0.0, layer="AXES")
            w.add_line(0.0, -ext, 0.0, b + ext, layer="AXES")

    elif k == "flange":
        # Flat welding steel flange (GOST 33259-2015 PN16 defaults for DN100)
        dn = ov.get("DN", float(profile) if profile is not None else 100.0)
        d_outer = ov.get("D_outer", max(dn + 120.0, 220.0 if math.isclose(dn, 100.0) else dn * 2.1))
        d_bore = ov.get("d_bore", dn + 8.0)
        d_bolt = ov.get("D_bolt", d_outer - 40.0)
        d_hole = ov.get("d_hole", 18.0)
        n_bolts = int(round(ov.get("n_bolts", 8.0)))
        dims = {
            "DN": dn,
            "D_outer": d_outer,
            "d_bore": d_bore,
            "D_bolt": d_bolt,
            "d_hole": d_hole,
            "n_bolts": float(n_bolts),
        }
        standard = "GOST 33259-2015"
        label = f"Flange DN{int(round(dn))} ({standard})"

        r_out = d_outer / 2.0
        r_bore = d_bore / 2.0
        r_bolt = d_bolt / 2.0
        r_hole = d_hole / 2.0

        w.add_circle(0.0, 0.0, r_out, layer="CONTOUR")
        w.add_circle(0.0, 0.0, r_bore, layer="CONTOUR")
        if include_axes:
            w.add_circle(0.0, 0.0, r_bolt, layer="AXES")
            ext = r_out * 1.15
            w.add_line(-ext, 0.0, ext, 0.0, layer="AXES")
            w.add_line(0.0, -ext, 0.0, ext, layer="AXES")

        if n_bolts > 0:
            step = 2.0 * math.pi / n_bolts
            offset = step / 2.0  # Standard GOST straddling of principal axes
            for i in range(n_bolts):
                ang = offset + i * step
                w.add_circle(r_bolt * math.cos(ang), r_bolt * math.sin(ang), r_hole, layer="HOLES")

    elif k == "pipe":
        prof = str(profile if profile is not None else "108x4")
        d_ext = ov.get("D", _to_mm(gost["gost_pipe"](prof, "D")))
        t = ov.get("t", _to_mm(gost["gost_pipe"](prof, "t")))
        if d_ext <= 2.0 * t:
            raise CadBridgeError(f"Invalid pipe geometry: D={d_ext} mm must exceed 2*t={2 * t} mm.")
        dims = {"D": d_ext, "t": t}
        standard = "GOST 10704-91"
        label = f"Pipe {prof} ({standard})"

        r_out = d_ext / 2.0
        r_in = r_out - t
        w.add_circle(0.0, 0.0, r_out, layer="CONTOUR")
        w.add_circle(0.0, 0.0, r_in, layer="CONTOUR")
        if include_axes:
            ext = r_out * 1.15
            w.add_line(-ext, 0.0, ext, 0.0, layer="AXES")
            w.add_line(0.0, -ext, 0.0, ext, layer="AXES")

    elif k == "box":
        prof = str(profile if profile is not None else "100x60x4")
        h = ov.get("h", _to_mm(gost["gost_box"](prof, "h")))
        b = ov.get("b", _to_mm(gost["gost_box"](prof, "b")))
        t = ov.get("t", _to_mm(gost["gost_box"](prof, "t")))
        if h <= 2.0 * t or b <= 2.0 * t:
            raise CadBridgeError(f"Invalid box geometry: h={h}, b={b} must exceed 2*t={2 * t}.")
        dims = {"h": h, "b": b, "t": t}
        standard = "GOST 30245-2003"
        label = f"Box {prof} ({standard})"

        hb, hh = b / 2.0, h / 2.0
        w.add_closed_polyline([(-hb, -hh), (hb, -hh), (hb, hh), (-hb, hh)], layer="CONTOUR")
        w.add_closed_polyline(
            [(-hb + t, -hh + t), (hb - t, -hh + t), (hb - t, hh - t), (-hb + t, hh - t)],
            layer="CONTOUR",
        )
        if include_axes:
            ext = max(h, b) * 0.12
            w.add_line(-hb - ext, 0.0, hb + ext, 0.0, layer="AXES")
            w.add_line(0.0, -hh - ext, 0.0, hh + ext, layer="AXES")

    elif k == "flange_drawing":
        # Parametric GOST 33259 flange 2D drawing: outer D, inner d, bolt circle D1, n holes d_hole + dimensions & leader
        d_outer = ov.get("D", ov.get("D_outer", 220.0))
        d_inner = ov.get("d", ov.get("d_bore", ov.get("d_inner", 108.0)))
        d_bolt = ov.get("D1", ov.get("D_bolt", 180.0))
        d_hole = ov.get("d_hole", 18.0)
        n_holes = int(round(ov.get("n", ov.get("n_bolts", 8.0))))
        thickness = ov.get("b", ov.get("thickness", 22.0))

        if d_outer <= 0 or d_inner <= 0 or d_bolt <= 0 or d_hole <= 0:
            raise CadBridgeError("All flange_drawing diameters (D, d, D1, d_hole) must be positive.")
        if not (d_inner < d_bolt < d_outer):
            raise CadBridgeError(
                f"Invalid flange_drawing geometry: expected d ({d_inner}) < D1 ({d_bolt}) < D ({d_outer})."
            )
        if n_holes < 2:
            raise CadBridgeError(f"Invalid flange_drawing bolt count n={n_holes}; expected >= 2.")
        if d_hole >= (d_outer - d_bolt) or d_hole >= (d_bolt - d_inner):
            raise CadBridgeError(
                f"Bolt hole diameter d_hole={d_hole} mm overlaps flange edges (D={d_outer}, D1={d_bolt}, d={d_inner})."
            )

        dims = {
            "D": d_outer,
            "d": d_inner,
            "D1": d_bolt,
            "d_hole": d_hole,
            "n": float(n_holes),
            "b": thickness,
        }
        standard = "GOST 33259-2015"
        label = (
            f"Flange {standard}: D={_fmt(d_outer)} d={_fmt(d_inner)} "
            f"D1={_fmt(d_bolt)} {n_holes}xD{_fmt(d_hole)} (b={_fmt(thickness)} mm)"
        )

        r_out = d_outer / 2.0
        r_in = d_inner / 2.0
        r_bolt = d_bolt / 2.0
        r_hole = d_hole / 2.0
        txt_h = max(4.0, d_outer * 0.032)

        # Contours: outer rim & bore
        w.add_circle(0.0, 0.0, r_out, layer="CONTOUR")
        w.add_circle(0.0, 0.0, r_in, layer="CONTOUR")

        # Axes: bolt pitch circle + principal crosshairs
        if include_axes:
            w.add_circle(0.0, 0.0, r_bolt, layer="AXIS")
            ext = r_out * 1.15
            w.add_line(-ext, 0.0, ext, 0.0, layer="AXIS")
            w.add_line(0.0, -ext, 0.0, ext, layer="AXIS")

        # Bolt holes + individual hole axis crosshairs
        step = 2.0 * math.pi / n_holes
        offset_ang = step / 2.0
        first_hx, first_hy = r_bolt * math.cos(offset_ang), r_bolt * math.sin(offset_ang)
        for i in range(n_holes):
            ang = offset_ang + i * step
            hx, hy = r_bolt * math.cos(ang), r_bolt * math.sin(ang)
            w.add_circle(hx, hy, r_hole, layer="CONTOUR")
            if include_axes:
                hc = r_hole * 1.4
                w.add_line(hx - hc, hy, hx + hc, hy, layer="AXIS")
                w.add_line(hx, hy - hc, hx, hy + hc, layer="AXIS")

        # Engineering linear dimensions (D, D1, d) on DIMENSIONS layer
        w.add_dimension_linear(
            -r_out,
            r_out,
            r_out,
            r_out,
            offset=d_outer * 0.14,
            label=f"D{_fmt(d_outer)}",
            text_height=txt_h,
        )
        w.add_dimension_linear(
            -r_bolt,
            -r_out,
            r_bolt,
            -r_out,
            offset=-d_outer * 0.13,
            label=f"D1={_fmt(d_bolt)}",
            text_height=txt_h,
        )
        w.add_dimension_linear(
            -r_in,
            -r_out,
            r_in,
            -r_out,
            offset=-d_outer * 0.25,
            label=f"d={_fmt(d_inner)}",
            text_height=txt_h,
        )

        # Callout leader pointing to first bolt hole
        ux = first_hx / max(r_bolt, 1e-9)
        uy = first_hy / max(r_bolt, 1e-9)
        px0, py0 = first_hx + r_hole * ux, first_hy + r_hole * uy
        px1, py1 = r_out * 1.18, r_out * 0.72
        w.add_leader(
            px0,
            py0,
            px1,
            py1,
            shelf_dx=d_outer * 0.42,
            label=f"{n_holes} holes D{_fmt(d_hole)}",
            text_height=txt_h,
        )

    elif k == "beam_elevation":
        # Parametric structural beam elevation: span L, depth h, pin & roller supports, load vectors, dimensions
        span_l = ov.get("L", 6000.0)
        depth_h = ov.get("h", max(200.0, round(span_l * 0.06, 1)))
        q_load = ov.get("q", 14.0)
        p_load = ov.get("P", 0.0)
        a_pos = ov.get("a", span_l / 2.0)

        if span_l <= 0 or depth_h <= 0:
            raise CadBridgeError(f"Invalid beam_elevation geometry: L={span_l} and h={depth_h} must be positive.")
        if q_load < 0 or p_load < 0:
            raise CadBridgeError("Beam loads q and P must be non-negative.")

        dims = {"L": span_l, "h": depth_h, "q": q_load, "P": p_load, "a": a_pos}
        standard = "GOST 21.502 / SP 16"
        label = f"Beam Elevation L={_fmt(span_l)} mm, h={_fmt(depth_h)} mm"

        hh = depth_h / 2.0
        txt_h = max(35.0, span_l * 0.028)

        # Beam body contour
        w.add_closed_polyline([(0.0, -hh), (span_l, -hh), (span_l, hh), (0.0, hh)], layer="CONTOUR")

        # Neutral axis + support vertical axes
        if include_axes:
            ext_x = span_l * 0.06
            ext_y = depth_h * 1.3
            w.add_line(-ext_x, 0.0, span_l + ext_x, 0.0, layer="AXIS")
            w.add_line(0.0, -ext_y, 0.0, ext_y, layer="AXIS")
            w.add_line(span_l, -ext_y, span_l, ext_y, layer="AXIS")

        # Left pin support (hinged immovable) at x=0
        sup_h = max(depth_h * 0.85, span_l * 0.045)
        sup_w = sup_h * 0.9
        w.add_closed_polyline(
            [(0.0, -hh), (-sup_w / 2.0, -hh - sup_h), (sup_w / 2.0, -hh - sup_h)],
            layer="CONTOUR",
        )
        base_y_l = -hh - sup_h
        w.add_line(-sup_w * 0.75, base_y_l, sup_w * 0.75, base_y_l, layer="CONTOUR")
        for idx_h in range(-2, 3):
            hx = idx_h * (sup_w * 0.25)
            w.add_line(hx, base_y_l, hx - sup_h * 0.22, base_y_l - sup_h * 0.25, layer="CONTOUR")

        # Right roller support (hinged movable) at x=L
        roller_r = sup_h * 0.16
        tri_y_r = -hh - (sup_h - 2.0 * roller_r)
        w.add_closed_polyline(
            [(span_l, -hh), (span_l - sup_w / 2.0, tri_y_r), (span_l + sup_w / 2.0, tri_y_r)],
            layer="CONTOUR",
        )
        w.add_circle(span_l - sup_w * 0.28, tri_y_r - roller_r, roller_r, layer="CONTOUR")
        w.add_circle(span_l + sup_w * 0.28, tri_y_r - roller_r, roller_r, layer="CONTOUR")
        base_y_r = tri_y_r - 2.0 * roller_r
        w.add_line(span_l - sup_w * 0.75, base_y_r, span_l + sup_w * 0.75, base_y_r, layer="CONTOUR")
        for idx_h in range(-2, 3):
            hx = span_l + idx_h * (sup_w * 0.25)
            w.add_line(hx, base_y_r, hx - sup_h * 0.22, base_y_r - sup_h * 0.25, layer="CONTOUR")

        # Load vectors on DIMENSIONS layer + load annotation on TEXT layer
        arr_h = max(depth_h * 1.4, span_l * 0.085)
        if q_load > 0:
            q_top = hh + arr_h
            w.add_line(0.0, q_top, span_l, q_top, layer="DIMENSIONS")
            n_arrows = 9
            for ia in range(n_arrows):
                ax = span_l * (ia / (n_arrows - 1))
                w.add_arrow(ax, q_top, ax, hh, head_len=arr_h * 0.28, layer="DIMENSIONS")
            w.add_text(span_l * 0.42, q_top + txt_h * 0.45, f"q = {_fmt(q_load)} kN/m", height=txt_h, layer="TEXT")

        if p_load > 0 or q_load == 0:
            p_val = p_load if p_load > 0 else 50.0
            px = max(0.0, min(span_l, a_pos))
            p_top = hh + arr_h * (1.75 if q_load > 0 else 1.15)
            w.add_arrow(px, p_top, px, hh, head_len=arr_h * 0.34, layer="DIMENSIONS")
            w.add_text(px + txt_h * 0.4, p_top - txt_h * 0.5, f"P = {_fmt(p_val)} kN", height=txt_h, layer="TEXT")

        # Span dimension line L below supports + depth callout h at right end
        dim_y_ref = min(base_y_l, base_y_r) - sup_h * 0.35
        w.add_dimension_linear(
            0.0,
            dim_y_ref,
            span_l,
            dim_y_ref,
            offset=-sup_h * 0.75,
            label=f"L = {_fmt(span_l)} mm",
            text_height=txt_h,
        )
        w.add_leader(
            span_l,
            hh,
            span_l + span_l * 0.08,
            hh + depth_h * 0.6,
            shelf_dx=span_l * 0.16,
            label=f"h = {_fmt(depth_h)} mm",
            text_height=txt_h,
        )

    if include_label:
        bb = w.bbox()
        txt_h = max(3.5, (bb["ymax"] - bb["ymin"]) * 0.05)
        w.add_text(bb["xmin"], bb["ymin"] - txt_h * 2.0, label, height=txt_h, layer="TEXT")

    frame_info: dict[str, Any] | None = None
    if include_gost_frame:
        fm = dict(gost_frame_meta or {})
        frame_info = w.add_gost_frame(
            title=fm.get("title") or label,
            designation=fm.get("designation") or f"OM-{k.upper()}-001",
            material=fm.get("material") or "Сталь С245",
            author=fm.get("author") or "",
            sheet_format=fm.get("format") or "auto",
        )

    dxf_text = w.render()
    meta: dict[str, Any] = {
        "kind": k,
        "standard": standard,
        "label": label,
        "dxf_version": "AC1009",
        "units": "mm",
        "dimensions_mm": dims,
        "layers": sorted(w._used_layers),
        "entity_count": w.entity_count,
        "bbox_mm": w.bbox(),
    }
    if frame_info is not None:
        meta["gost_frame"] = frame_info
    return dxf_text, meta


def export_gost_profile_dxf(
    kind: str,
    output_path: str | pathlib.Path,
    profile: str | int | float | None = None,
    *,
    params: Mapping[str, float] | None = None,
    include_axes: bool = True,
    include_label: bool = True,
    include_gost_frame: bool = False,
    gost_frame_meta: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Generate and save a 2D DXF R12 GOST cross-section to disk."""
    dxf_text, meta = build_gost_profile_dxf(
        kind,
        profile=profile,
        params=params,
        include_axes=include_axes,
        include_label=include_label,
        include_gost_frame=include_gost_frame,
        gost_frame_meta=gost_frame_meta,
    )
    out = pathlib.Path(output_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(dxf_text, encoding="utf-8", newline="\n")
    return {**meta, "output_path": str(out), "size_bytes": len(dxf_text.encode("utf-8"))}
