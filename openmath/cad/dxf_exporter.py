"""Parametric 2D DXF R12 (AC1009) engineering drawings exporter with standard CAD layers.

Provides layered 2D CAD drawings (`CONTOUR`, `AXIS`, `DIMENSIONS`, `TEXT`) compatible with
AutoCAD, nanoCAD, KOMPAS-Graphic, FreeCAD, and LibreCAD. Pure Python, zero GPL dependencies.

Drawings & profiles:
- `flange_drawing` : Parametric GOST 33259 flange (D, d, D1, n holes d_hole, axes, dimensions & leader)
- `beam_elevation` : Parametric beam structural elevation (span L, depth h, supports, load vectors, dimensions)
- Standard GOST cross-sections: `ibeam`, `channel`, `angle`, `flange`, `pipe`, `box`
"""

from __future__ import annotations

import pathlib
from collections.abc import Mapping
from typing import Any

from openmath.cad.dxf_profile import (
    DXF_PROFILE_KINDS,
    build_gost_profile_dxf,
    export_gost_profile_dxf,
)

DXF_STANDARD_LAYERS: tuple[str, ...] = ("CONTOUR", "AXIS", "DIMENSIONS", "TEXT")
DXF_FRAME_LAYER = "FRAME"


def build_flange_drawing_dxf(
    *,
    D: float = 220.0,
    d: float = 108.0,
    D1: float = 180.0,
    n: int = 8,
    d_hole: float = 18.0,
    b: float = 22.0,
    include_axes: bool = True,
    include_label: bool = True,
    include_gost_frame: bool = False,
    gost_frame_meta: Mapping[str, str] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Build a layered DXF R12 drawing of a GOST 33259 flange with bolt circle, dimensions, and leader."""
    return build_gost_profile_dxf(
        "flange_drawing",
        params={"D": D, "d": d, "D1": D1, "n": float(n), "d_hole": d_hole, "b": b},
        include_axes=include_axes,
        include_label=include_label,
        include_gost_frame=include_gost_frame,
        gost_frame_meta=gost_frame_meta,
    )


def export_flange_drawing_dxf(
    output_path: str | pathlib.Path,
    *,
    D: float = 220.0,
    d: float = 108.0,
    D1: float = 180.0,
    n: int = 8,
    d_hole: float = 18.0,
    b: float = 22.0,
    include_axes: bool = True,
    include_label: bool = True,
    include_gost_frame: bool = False,
    gost_frame_meta: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Generate and save a GOST 33259 layered 2D flange drawing `.dxf` file."""
    return export_gost_profile_dxf(
        "flange_drawing",
        output_path,
        params={"D": D, "d": d, "D1": D1, "n": float(n), "d_hole": d_hole, "b": b},
        include_axes=include_axes,
        include_label=include_label,
        include_gost_frame=include_gost_frame,
        gost_frame_meta=gost_frame_meta,
    )


def build_beam_elevation_dxf(
    *,
    L: float = 6000.0,
    h: float | None = None,
    q: float = 14.0,
    P: float = 0.0,
    a: float | None = None,
    include_axes: bool = True,
    include_label: bool = True,
    include_gost_frame: bool = False,
    gost_frame_meta: Mapping[str, str] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Build a layered DXF R12 structural scheme drawing for a simply supported beam."""
    params: dict[str, float] = {"L": L, "q": q, "P": P}
    if h is not None:
        params["h"] = h
    if a is not None:
        params["a"] = a
    return build_gost_profile_dxf(
        "beam_elevation",
        params=params,
        include_axes=include_axes,
        include_label=include_label,
        include_gost_frame=include_gost_frame,
        gost_frame_meta=gost_frame_meta,
    )


def export_beam_elevation_dxf(
    output_path: str | pathlib.Path,
    *,
    L: float = 6000.0,
    h: float | None = None,
    q: float = 14.0,
    P: float = 0.0,
    a: float | None = None,
    include_axes: bool = True,
    include_label: bool = True,
    include_gost_frame: bool = False,
    gost_frame_meta: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Generate and save a layered 2D beam elevation `.dxf` file."""
    params: dict[str, float] = {"L": L, "q": q, "P": P}
    if h is not None:
        params["h"] = h
    if a is not None:
        params["a"] = a
    return export_gost_profile_dxf(
        "beam_elevation",
        output_path,
        params=params,
        include_axes=include_axes,
        include_label=include_label,
        include_gost_frame=include_gost_frame,
        gost_frame_meta=gost_frame_meta,
    )


def list_dxf_layers(dxf_text: str) -> set[str]:
    """Parse layer names referenced by ENTITIES (group code `8`) in a DXF R12 ASCII string."""
    lines = [ln.strip() for ln in dxf_text.splitlines()]
    in_entities = False
    layers: set[str] = set()
    i = 0
    while i + 1 < len(lines):
        code, val = lines[i], lines[i + 1]
        if code == "2" and val == "ENTITIES":
            in_entities = True
        elif in_entities and code == "0" and val == "ENDSEC":
            break
        elif in_entities and code == "8" and val:
            layers.add(val)
        i += 2
    return layers


def build_dxf_drawing(
    kind: str,
    *,
    profile: str | int | float | None = None,
    params: Mapping[str, float] | None = None,
    include_axes: bool = True,
    include_label: bool = True,
    include_gost_frame: bool = False,
    gost_frame_meta: Mapping[str, str] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Unified entry point for generating any supported 2D DXF R12 profile or engineering drawing."""
    return build_gost_profile_dxf(
        kind,
        profile=profile,
        params=params,
        include_axes=include_axes,
        include_label=include_label,
        include_gost_frame=include_gost_frame,
        gost_frame_meta=gost_frame_meta,
    )


__all__ = [
    "DXF_FRAME_LAYER",
    "DXF_PROFILE_KINDS",
    "DXF_STANDARD_LAYERS",
    "build_beam_elevation_dxf",
    "build_dxf_drawing",
    "build_flange_drawing_dxf",
    "build_gost_profile_dxf",
    "export_beam_elevation_dxf",
    "export_flange_drawing_dxf",
    "export_gost_profile_dxf",
    "list_dxf_layers",
]
