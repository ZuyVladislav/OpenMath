"""Pure-Python 2D DXF R12 (AC1009) exporter for standard GOST structural & mechanical cross-sections.

Produces clean, 100% standard AutoCAD R12 DXF files with zero external or GPL dependencies,
directly importable into KOMPAS-3D, NanoCAD, AutoCAD, FreeCAD, and LibreCAD.

Supported profile kinds:
- `ibeam`   : Hot-rolled steel I-beam (GOST 8239-89)
- `channel` : Hot-rolled steel channel (GOST 8240-97)
- `angle`   : Equal-leg steel angle (GOST 8509-93)
- `flange`  : Flat welding steel pipe flange with bolt holes (GOST 33259-2015)
- `pipe`    : Round steel pipe (GOST 10704-91)
- `box`     : Bent welded rectangular/square hollow section (GOST 30245-2003)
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
        self.entity_count: int = 0

    def _track(self, x: float, y: float) -> None:
        self._xs.append(float(x))
        self._ys.append(float(y))

    def add_line(self, x1: float, y1: float, x2: float, y2: float, *, layer: str = "CONTOUR") -> None:
        self._track(x1, y1)
        self._track(x2, y2)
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
            "70", "4",
            "0", "LAYER", "2", "CONTOUR", "70", "0", "62", "7", "6", "CONTINUOUS",
            "0", "LAYER", "2", "AXES", "70", "0", "62", "1", "6", "CENTER",
            "0", "LAYER", "2", "HOLES", "70", "0", "62", "5", "6", "CONTINUOUS",
            "0", "LAYER", "2", "TEXT", "70", "0", "62", "7", "6", "CONTINUOUS",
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


DXF_PROFILE_KINDS: tuple[str, ...] = ("ibeam", "channel", "angle", "flange", "pipe", "box")


def build_gost_profile_dxf(
    kind: str,
    profile: str | int | float | None = None,
    *,
    params: Mapping[str, float] | None = None,
    include_axes: bool = True,
    include_label: bool = True,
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

    if include_label:
        bb = w.bbox()
        txt_h = max(3.5, (bb["ymax"] - bb["ymin"]) * 0.05)
        w.add_text(bb["xmin"], bb["ymin"] - txt_h * 2.0, label, height=txt_h, layer="TEXT")

    dxf_text = w.render()
    meta = {
        "kind": k,
        "standard": standard,
        "label": label,
        "dxf_version": "AC1009",
        "units": "mm",
        "dimensions_mm": dims,
        "entity_count": w.entity_count,
        "bbox_mm": w.bbox(),
    }
    return dxf_text, meta


def export_gost_profile_dxf(
    kind: str,
    output_path: str | pathlib.Path,
    profile: str | int | float | None = None,
    *,
    params: Mapping[str, float] | None = None,
    include_axes: bool = True,
    include_label: bool = True,
) -> dict[str, Any]:
    """Generate and save a 2D DXF R12 GOST cross-section to disk."""
    dxf_text, meta = build_gost_profile_dxf(
        kind,
        profile=profile,
        params=params,
        include_axes=include_axes,
        include_label=include_label,
    )
    out = pathlib.Path(output_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(dxf_text, encoding="utf-8", newline="\n")
    return {**meta, "output_path": str(out), "size_bytes": len(dxf_text.encode("utf-8"))}
