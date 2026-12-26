"""Pure-Python 3D STL mesh exporter (ASCII & Binary) for parametric GOST mechanical parts.

Generates watertight, outward-oriented triangular 3D meshes with unit normals, signed-volume
verification, and automatic Pint unit conversion from computed OpenMath worksheets:
- ``shaft``: 3-step reducer shaft (GOST 6636 / GOST 23360)
- ``ibeam``: hot-rolled steel I-beam extrusion (GOST 8239 / EN 10365 IPE)
- ``flange``: flat welding flange with central bore and bolt hole circle (GOST 33259)
- ``plate``: rectangular mounting plate with 4 through-holes (or solid)

Zero external or GPL dependencies (pure Python ``math`` + ``struct``).
"""

from __future__ import annotations

import math
import pathlib
import struct
from collections.abc import Mapping
from typing import Any

from openmath.cad.base import CadBridgeError, convert_parameter_for_cad
from openmath.cad.sync import extract_worksheet_cad_parameters
from openmath.models import Worksheet

STL_PART_KINDS: tuple[str, ...] = ("shaft", "ibeam", "flange", "plate", "spur_gear", "pressure_vessel")

Vec3 = tuple[float, float, float]
Tri3 = tuple[Vec3, Vec3, Vec3]


def _sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _unit_normal(v0: Vec3, v1: Vec3, v2: Vec3) -> Vec3:
    nx, ny, nz = _cross(_sub(v1, v0), _sub(v2, v0))
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length <= 1e-15:
        return (0.0, 0.0, 0.0)
    return (nx / length, ny / length, nz / length)


def _qkey(v: Vec3) -> tuple[int, int, int]:
    """Quantize vertex coordinates to 1e-5 mm for deterministic manifold edge checking."""
    return (round(v[0] * 100_000), round(v[1] * 100_000), round(v[2] * 100_000))


def validate_stl_mesh(triangles: list[Tri3]) -> dict[str, Any]:
    """Verify STL mesh geometry: signed volume, surface area, bounding box, unit normals, watertightness."""
    if not triangles:
        raise CadBridgeError("STL mesh has zero triangles.")

    signed_vol_6 = 0.0
    surface_area = 0.0
    degenerate_count = 0
    edge_counts: dict[tuple[tuple[int, int, int], tuple[int, int, int]], int] = {}

    xmin = ymin = zmin = float("inf")
    xmax = ymax = zmax = float("-inf")

    for v0, v1, v2 in triangles:
        for vx, vy, vz in (v0, v1, v2):
            if vx < xmin:
                xmin = vx
            if vx > xmax:
                xmax = vx
            if vy < ymin:
                ymin = vy
            if vy > ymax:
                ymax = vy
            if vz < zmin:
                zmin = vz
            if vz > zmax:
                zmax = vz

        signed_vol_6 += _dot(v0, _cross(v1, v2))
        c = _cross(_sub(v1, v0), _sub(v2, v0))
        area = 0.5 * math.sqrt(c[0] * c[0] + c[1] * c[1] + c[2] * c[2])
        surface_area += area
        if area <= 1e-12:
            degenerate_count += 1

        k0, k1, k2 = _qkey(v0), _qkey(v1), _qkey(v2)
        for ea, eb in ((k0, k1), (k1, k2), (k2, k0)):
            edge_counts[(ea, eb)] = edge_counts.get((ea, eb), 0) + 1

    # In a closed orientable 2-manifold, every directed edge (a, b) is paired with (b, a)
    open_edges = 0
    for (ea, eb), cnt in edge_counts.items():
        rev = edge_counts.get((eb, ea), 0)
        if cnt != rev:
            open_edges += abs(cnt - rev)

    volume_mm3 = signed_vol_6 / 6.0
    return {
        "triangle_count": len(triangles),
        "volume_mm3": round(volume_mm3, 4),
        "volume_cm3": round(volume_mm3 / 1000.0, 6),
        "surface_area_mm2": round(surface_area, 4),
        "is_watertight": open_edges == 0,
        "open_edges": open_edges,
        "degenerate_triangles": degenerate_count,
        "bbox_mm": {
            "xmin": round(xmin, 4),
            "xmax": round(xmax, 4),
            "ymin": round(ymin, 4),
            "ymax": round(ymax, 4),
            "zmin": round(zmin, 4),
            "zmax": round(zmax, 4),
        },
    }


def _revolve_closed_profile(profile_rz: list[tuple[float, float]], segments: int) -> list[Tri3]:
    """Revolve an ordered (r >= 0, z) profile around Z-axis into a watertight outward-oriented mesh.

    The profile must progress from bottom (r=0, z_min) up the outer surface to top (r=0, z_max).
    """
    n = max(12, int(segments))
    angles = [2.0 * math.pi * i / n for i in range(n)]
    cos_a = [math.cos(a) for a in angles]
    sin_a = [math.sin(a) for a in angles]

    rings: list[list[Vec3]] = []
    for r, z in profile_rz:
        if r <= 1e-12:
            rings.append([(0.0, 0.0, z)])
        else:
            rings.append([(r * cos_a[i], r * sin_a[i], z) for i in range(n)])

    tris: list[Tri3] = []
    for idx in range(len(rings) - 1):
        r0 = rings[idx]
        r1 = rings[idx + 1]
        if len(r0) == 1 and len(r1) == 1:
            continue
        if len(r0) == 1 and len(r1) == n:
            center = r0[0]
            for i in range(n):
                j = (i + 1) % n
                # Bottom cap outward normal points -Z: (center, r1[j], r1[i])
                tris.append((center, r1[j], r1[i]))
        elif len(r0) == n and len(r1) == 1:
            center = r1[0]
            for i in range(n):
                j = (i + 1) % n
                # Top cap outward normal points +Z: (center, r0[i], r0[j])
                tris.append((center, r0[i], r0[j]))
        else:
            for i in range(n):
                j = (i + 1) % n
                a0, b0 = r0[i], r0[j]
                a1, b1 = r1[i], r1[j]
                tris.append((a0, b0, b1))
                tris.append((a0, b1, a1))
    return tris


def _build_shaft_mesh(dims: dict[str, float], segments: int) -> list[Tri3]:
    d_shaft = float(dims["d_shaft"])
    d_bearing = float(dims["d_bearing"])
    l_total = float(dims["L_total"])
    l_hub = float(dims["L_hub"])

    if d_shaft <= 0 or d_bearing <= 0 or l_total <= 0:
        raise CadBridgeError("Shaft dimensions (d_shaft, d_bearing, L_total) must be positive.")
    if l_hub <= 0 or l_hub >= l_total:
        l_hub = 0.4 * l_total
    if d_bearing > d_shaft:
        d_bearing = 0.85 * d_shaft

    r_main = 0.5 * d_shaft
    r_brg = 0.5 * d_bearing
    z0 = -0.5 * l_total
    z1 = -0.5 * l_hub
    z2 = 0.5 * l_hub
    z3 = 0.5 * l_total

    if abs(r_main - r_brg) <= 1e-6:
        profile = [(0.0, z0), (r_main, z0), (r_main, z3), (0.0, z3)]
    else:
        profile = [
            (0.0, z0),
            (r_brg, z0),
            (r_brg, z1),
            (r_main, z1),
            (r_main, z2),
            (r_brg, z2),
            (r_brg, z3),
            (0.0, z3),
        ]
    return _revolve_closed_profile(profile, segments=segments)


def _extrude_simple_polygon_2d(
    pts_ccw: list[tuple[float, float]],
    z0: float,
    z1: float,
    cap_triangles_idx: list[tuple[int, int, int]],
) -> list[Tri3]:
    """Extrude a CCW 2D polygon from z0 to z1 using an explicit cap triangulation (0 T-junctions)."""
    n = len(pts_ccw)
    bot = [(x, y, z0) for x, y in pts_ccw]
    top = [(x, y, z1) for x, y in pts_ccw]
    tris: list[Tri3] = []

    # Top cap (+Z) and bottom cap (-Z)
    for i, j, k in cap_triangles_idx:
        tris.append((top[i], top[j], top[k]))
        tris.append((bot[i], bot[k], bot[j]))

    # Side walls (outward normals)
    for i in range(n):
        j = (i + 1) % n
        tris.append((bot[i], bot[j], top[j]))
        tris.append((bot[i], top[j], top[i]))

    return tris


def _build_ibeam_mesh(dims: dict[str, float]) -> list[Tri3]:
    h = float(dims["h_beam"])
    b = float(dims["b_flange"])
    sw = float(dims["s_web"])
    tf = float(dims["t_flange"])
    length = float(dims["L_span"])

    if h <= 0 or b <= 0 or sw <= 0 or tf <= 0 or length <= 0:
        raise CadBridgeError("I-beam dimensions (h_beam, b_flange, s_web, t_flange, L_span) must be positive.")
    if 2.0 * tf >= h or sw >= b:
        raise CadBridgeError(
            f"Invalid I-beam geometry: require 2*t_flange < h_beam and s_web < b_flange "
            f"(got h={h}, b={b}, s={sw}, t={tf})."
        )

    hb = 0.5 * b
    hh = 0.5 * h
    hs = 0.5 * sw

    # 12 CCW vertices of the I-beam section:
    # 0: (-hb, -hh), 1: (hb, -hh), 2: (hb, -hh+tf), 3: (hs, -hh+tf),
    # 4: (hs, hh-tf), 5: (hb, hh-tf), 6: (hb, hh), 7: (-hb, hh),
    # 8: (-hb, hh-tf), 9: (-hs, hh-tf), 10: (-hs, -hh+tf), 11: (-hb, -hh+tf)
    pts: list[tuple[float, float]] = [
        (-hb, -hh),
        (hb, -hh),
        (hb, -hh + tf),
        (hs, -hh + tf),
        (hs, hh - tf),
        (hb, hh - tf),
        (hb, hh),
        (-hb, hh),
        (-hb, hh - tf),
        (-hs, hh - tf),
        (-hs, -hh + tf),
        (-hb, -hh + tf),
    ]
    # Exact 10-triangle CCW ear-triangulation using only the 12 perimeter vertices (0 T-junctions):
    cap_tris: list[tuple[int, int, int]] = [
        # Bottom flange (0, 1, 2, 3, 10, 11)
        (0, 1, 2),
        (0, 2, 3),
        (0, 3, 10),
        (0, 10, 11),
        # Central web (10, 3, 4, 9)
        (10, 3, 4),
        (10, 4, 9),
        # Top flange fan from vertex 6 (hb, hh) across 7 -> 8 -> 9 -> 4 -> 5 (all strictly non-degenerate CCW)
        (6, 7, 8),
        (6, 8, 9),
        (6, 9, 4),
        (6, 4, 5),
    ]
    return _extrude_simple_polygon_2d(pts, z0=0.0, z1=length, cap_triangles_idx=cap_tris)


def _ray_circle_pos_t(ox: float, oy: float, dx: float, dy: float, radius: float) -> list[float]:
    """Positive ray-circle intersection parameters t > 0 for ray O + t*D against x^2 + y^2 = R^2."""
    b = 2.0 * (ox * dx + oy * dy)
    c = ox * ox + oy * oy - radius * radius
    disc = b * b - 4.0 * c
    if disc < 0.0:
        return []
    s = math.sqrt(max(0.0, disc))
    out: list[float] = []
    for t in (0.5 * (-b - s), 0.5 * (-b + s)):
        if t > 1e-9:
            out.append(t)
    return out


def _ray_line_angle_pos_t(ox: float, oy: float, dx: float, dy: float, theta: float) -> float | None:
    """Positive ray parameter t > 0 intersecting ray from origin at angle theta (sin(theta)*x - cos(theta)*y = 0)."""
    nx, ny = math.sin(theta), -math.cos(theta)
    denom = nx * dx + ny * dy
    if abs(denom) <= 1e-12:
        return None
    t = -(nx * ox + ny * oy) / denom
    if t <= 1e-9:
        return None
    px, py = ox + t * dx, oy + t * dy
    if px * math.cos(theta) + py * math.sin(theta) > 0.0:
        return t
    return None


def _build_flange_mesh(dims: dict[str, float], segments: int) -> list[Tri3]:
    d_outer = float(dims["D_outer"])
    d_bore = float(dims["d_bore"])
    d_bolt = float(dims["D_bolt"])
    d_hole = float(dims["d_hole"])
    t_flange = float(dims["t_flange"])
    n_bolts = max(0, round(float(dims["n_bolts"])))

    if d_outer <= 0 or d_bore <= 0 or t_flange <= 0 or d_bore >= d_outer:
        raise CadBridgeError(
            f"Invalid flange dimensions: require 0 < d_bore < D_outer and t_flange > 0 "
            f"(got D_outer={d_outer}, d_bore={d_bore}, t_flange={t_flange})."
        )

    r_o = 0.5 * d_outer
    r_i = 0.5 * d_bore
    r_b = 0.5 * d_bolt
    r_h = 0.5 * d_hole

    # Validate bolt hole clearance; fall back to clean hollow ring if n_bolts == 0 or holes don't fit
    use_holes = (
        n_bolts >= 3
        and r_h > 0.2
        and (r_i + r_h + 0.5) < r_b < (r_o - r_h - 0.5)
        and (r_b * math.sin(math.pi / n_bolts) > r_h + 0.5)
    )
    if not use_holes:
        n = max(24, int(segments))
        angles = [2.0 * math.pi * i / n for i in range(n)]
        tris: list[Tri3] = []
        for i in range(n):
            j = (i + 1) % n
            co0, so0 = math.cos(angles[i]), math.sin(angles[i])
            co1, so1 = math.cos(angles[j]), math.sin(angles[j])
            oi0, oi1 = (r_i * co0, r_i * so0, 0.0), (r_i * co1, r_i * so1, 0.0)
            oo0, oo1 = (r_o * co0, r_o * so0, 0.0), (r_o * co1, r_o * so1, 0.0)
            ti0, ti1 = (r_i * co0, r_i * so0, t_flange), (r_i * co1, r_i * so1, t_flange)
            to0, to1 = (r_o * co0, r_o * so0, t_flange), (r_o * co1, r_o * so1, t_flange)
            # Top (+Z), Bottom (-Z), Outer (+r), Inner (-r)
            tris.extend([
                (ti0, to0, to1), (ti0, to1, ti1),
                (oi0, oo1, oo0), (oi0, oi1, oo1),
                (oo0, oo1, to1), (oo0, to1, to0),
                (oi0, ti1, oi1), (oi0, ti0, ti1),
            ])
        return tris

    # Star-shaped sector decomposition around each bolt hole center (R_bolt, 0) in local sector [-alpha, +alpha]
    alpha = math.pi / n_bolts
    # Symmetric ray angles around 0 guarantee 1-to-1 matching vertices on sector seams (+/-alpha)!
    # Include exact corner rays pointing to the 4 sector corners so outer/inner/seam segments are exact.
    c_pos_o = (r_o * math.cos(alpha), r_o * math.sin(alpha))
    c_neg_o = (r_o * math.cos(alpha), -r_o * math.sin(alpha))
    c_pos_i = (r_i * math.cos(alpha), r_i * math.sin(alpha))
    c_neg_i = (r_i * math.cos(alpha), -r_i * math.sin(alpha))

    def _ang_from_bolt(pt: tuple[float, float]) -> float:
        return math.atan2(pt[1], pt[0] - r_b)

    phi_co_pos = _ang_from_bolt(c_pos_o)  # > 0
    phi_ci_pos = _ang_from_bolt(c_pos_i)  # in (phi_co_pos, pi)

    m_arc = max(4, segments // 8)
    m_seam = max(2, segments // 16)

    def _linspace(a: float, b: float, count: int) -> list[float]:
        return [a + (b - a) * k / count for k in range(count)]

    # Build strictly increasing symmetric rays in [0, pi], then mirror to (-pi, 0)
    pos_rays: list[float] = []
    pos_rays.extend(_linspace(0.0, phi_co_pos, m_arc))          # outer arc upper half
    pos_rays.extend(_linspace(phi_co_pos, phi_ci_pos, m_seam))  # upper seam
    pos_rays.extend(_linspace(phi_ci_pos, math.pi, m_arc))      # inner arc upper half
    pos_rays.append(math.pi)

    # Mirror strictly in (-pi, 0) for exact symmetry across X-axis
    neg_rays = [-phi for phi in reversed(pos_rays[1:-1])]
    rays = neg_rays + pos_rays  # CCW from -pi (excl) through 0 to +pi (incl)

    # Classify each ray and compute exact outer boundary point + boundary tag
    # Tags: "outer", "inner", "seam_pos", "seam_neg"
    n_rays = len(rays)
    local_in: list[tuple[float, float]] = []
    local_out: list[tuple[float, float]] = []
    ray_zone: list[str] = []

    for phi in rays:
        dx, dy = math.cos(phi), math.sin(phi)
        local_in.append((r_b + r_h * dx, r_h * dy))

        # Exact analytical boundary intersection depending on angular zone
        eps = 1e-11
        if abs(phi - phi_co_pos) < eps:
            local_out.append(c_pos_o)
            ray_zone.append("corner_pos_o")
        elif abs(phi - phi_ci_pos) < eps:
            local_out.append(c_pos_i)
            ray_zone.append("corner_pos_i")
        elif abs(phi + phi_co_pos) < eps:
            local_out.append(c_neg_o)
            ray_zone.append("corner_neg_o")
        elif abs(phi + phi_ci_pos) < eps:
            local_out.append(c_neg_i)
            ray_zone.append("corner_neg_i")
        elif -phi_co_pos < phi < phi_co_pos:
            ts = _ray_circle_pos_t(r_b, 0.0, dx, dy, r_o)
            t = min(ts)
            local_out.append((r_b + t * dx, t * dy))
            ray_zone.append("outer")
        elif phi_co_pos < phi < phi_ci_pos:
            t = _ray_line_angle_pos_t(r_b, 0.0, dx, dy, alpha)
            assert t is not None
            local_out.append((r_b + t * dx, t * dy))
            ray_zone.append("seam_pos")
        elif -phi_ci_pos < phi < -phi_co_pos:
            t = _ray_line_angle_pos_t(r_b, 0.0, dx, dy, -alpha)
            assert t is not None
            local_out.append((r_b + t * dx, t * dy))
            ray_zone.append("seam_neg")
        else:
            ts = _ray_circle_pos_t(r_b, 0.0, dx, dy, r_i)
            t = min(ts)
            local_out.append((r_b + t * dx, t * dy))
            ray_zone.append("inner")

    def _is_seam_segment(z_a: str, z_b: str) -> bool:
        pos_seam = {"seam_pos", "corner_pos_o", "corner_pos_i"}
        neg_seam = {"seam_neg", "corner_neg_o", "corner_neg_i"}
        return (z_a in pos_seam and z_b in pos_seam) or (z_a in neg_seam and z_b in neg_seam)

    tris = []
    for k in range(n_bolts):
        rot = 2.0 * math.pi * k / n_bolts
        cr, sr = math.cos(rot), math.sin(rot)

        def _rot(pt: tuple[float, float], z: float) -> Vec3:
            return (pt[0] * cr - pt[1] * sr, pt[0] * sr + pt[1] * cr, z)

        in_bot = [_rot(p, 0.0) for p in local_in]
        in_top = [_rot(p, t_flange) for p in local_in]
        out_bot = [_rot(p, 0.0) for p in local_out]
        out_top = [_rot(p, t_flange) for p in local_out]

        for i in range(n_rays):
            j = (i + 1) % n_rays
            # Top cap (+Z)
            tris.append((in_top[i], out_top[i], out_top[j]))
            tris.append((in_top[i], out_top[j], in_top[j]))
            # Bottom cap (-Z)
            tris.append((in_bot[i], out_bot[j], out_bot[i]))
            tris.append((in_bot[i], in_bot[j], out_bot[j]))
            # Bolt hole inner wall (outward normal points INTO the bolt hole, i.e., toward bolt center)
            tris.append((in_bot[i], in_top[j], in_bot[j]))
            tris.append((in_bot[i], in_top[i], in_top[j]))
            # Outer boundary walls (ONLY on outer cylinder and inner bore, NOT on internal sector seams!)
            if not _is_seam_segment(ray_zone[i], ray_zone[j]):
                tris.append((out_bot[i], out_bot[j], out_top[j]))
                tris.append((out_bot[i], out_top[j], out_top[i]))

    return tris


def _build_plate_mesh(dims: dict[str, float], segments: int) -> list[Tri3]:
    lp = float(dims["L_plate"])
    bp = float(dims["B_plate"])
    tp = float(dims["t_plate"])
    d_hole = float(dims["d_hole"])
    px = float(dims["pitch_x"])
    py = float(dims["pitch_y"])

    if lp <= 0 or bp <= 0 or tp <= 0:
        raise CadBridgeError("Plate dimensions (L_plate, B_plate, t_plate) must be positive.")

    hl, hb = 0.5 * lp, 0.5 * bp
    cx, cy = 0.5 * px, 0.5 * py
    rh = 0.5 * d_hole

    # Check if 4 holes fit strictly inside each of the 4 quadrants
    use_holes = (
        rh > 0.2
        and cx > rh + 0.5
        and cy > rh + 0.5
        and (hl - cx) > rh + 0.5
        and (hb - cy) > rh + 0.5
    )

    if not use_holes:
        pts = [(-hl, -hb), (hl, -hb), (hl, hb), (-hl, hb)]
        return _extrude_simple_polygon_2d(pts, z0=0.0, z1=tp, cap_triangles_idx=[(0, 1, 2), (0, 2, 3)])

    # Partition plate into 4 symmetric quadrants [0, hl] x [0, hb] mirrored to (+/-, +/-).
    # Build perimeter points of quadrant (+, +) with deterministic subdivisions so seams x=0 & y=0 match 1-to-1!
    m = max(3, segments // 8)
    perim: list[tuple[float, float]] = []
    # Edge 0 (seam y=0): (0, 0) -> (hl, 0)
    for i in range(m):
        perim.append((hl * i / m, 0.0))
    # Edge 1 (outer x=hl): (hl, 0) -> (hl, hb)
    for i in range(m):
        perim.append((hl, hb * i / m))
    # Edge 2 (outer y=hb): (hl, hb) -> (0, hb)
    for i in range(m):
        perim.append((hl * (1.0 - i / m), hb))
    # Edge 3 (seam x=0): (0, hb) -> (0, 0)
    for i in range(m):
        perim.append((0.0, hb * (1.0 - i / m)))

    n_p = len(perim)
    hole_pts: list[tuple[float, float]] = []
    for ox, oy in perim:
        ang = math.atan2(oy - cy, ox - cx)
        hole_pts.append((cx + rh * math.cos(ang), cy + rh * math.sin(ang)))

    # Segment i -> (i+1)%n_p is internal seam if both endpoints lie on x=0 or both lie on y=0
    def _is_quad_seam(p0: tuple[float, float], p1: tuple[float, float]) -> bool:
        return (abs(p0[0]) < 1e-9 and abs(p1[0]) < 1e-9) or (abs(p0[1]) < 1e-9 and abs(p1[1]) < 1e-9)

    tris: list[Tri3] = []
    for sx, sy in ((1.0, 1.0), (-1.0, 1.0), (-1.0, -1.0), (1.0, -1.0)):
        flip = (sx * sy) < 0.0
        q_out_b = [(sx * x, sy * y, 0.0) for x, y in perim]
        q_out_t = [(sx * x, sy * y, tp) for x, y in perim]
        q_in_b = [(sx * x, sy * y, 0.0) for x, y in hole_pts]
        q_in_t = [(sx * x, sy * y, tp) for x, y in hole_pts]

        for i in range(n_p):
            j = (i + 1) % n_p
            a, b = (j, i) if flip else (i, j)
            # Top cap (+Z)
            tris.append((q_in_t[a], q_out_t[a], q_out_t[b]))
            tris.append((q_in_t[a], q_out_t[b], q_in_t[b]))
            # Bottom cap (-Z)
            tris.append((q_in_b[a], q_out_b[b], q_out_b[a]))
            tris.append((q_in_b[a], q_in_b[b], q_out_b[b]))
            # Inner hole wall
            tris.append((q_in_b[a], q_in_t[b], q_in_b[b]))
            tris.append((q_in_b[a], q_in_t[a], q_in_t[b]))
            # Outer walls only (skip x=0 and y=0 seams)
            if not _is_quad_seam(perim[i], perim[j]):
                tris.append((q_out_b[a], q_out_b[b], q_out_t[b]))
                tris.append((q_out_b[a], q_out_t[b], q_out_t[a]))

    return tris


def _build_spur_gear_mesh(dims: dict[str, float]) -> list[Tri3]:
    """Build a watertight 3D spur gear with involute-approximated teeth and central bore."""
    m = float(dims["m"])
    z = max(6, round(float(dims["z"])))
    b_w = float(dims["b_w"])
    d_bore = float(dims["d_bore"])

    if m <= 0 or b_w <= 0 or d_bore <= 0:
        raise CadBridgeError("Spur gear dimensions (m, b_w, d_bore) must be strictly positive.")

    r_root = 0.5 * m * max(2.0, z - 2.5)
    r_tip = 0.5 * m * (z + 2.0)
    r_bore = 0.5 * d_bore

    if r_bore >= r_root - 0.5:
        raise CadBridgeError(
            f"Spur gear bore radius ({r_bore:.2f} mm) must be smaller than root radius ({r_root:.2f} mm)."
        )

    # 4 perimeter vertices per tooth -> 1-to-1 radial pairing with bore vertices (0 T-junctions, 100% watertight)
    step = 2.0 * math.pi / z
    # Symmetric tooth profile fractions within [0, step): root -> tip_start -> tip_end -> root_end
    tooth_pattern = (
        (0.14, r_root),
        (0.32, r_tip),
        (0.68, r_tip),
        (0.86, r_root),
    )

    outer_xy: list[tuple[float, float]] = []
    inner_xy: list[tuple[float, float]] = []
    for k in range(z):
        base_ang = k * step
        for frac, rad in tooth_pattern:
            ang = base_ang + frac * step
            ca, sa = math.cos(ang), math.sin(ang)
            outer_xy.append((rad * ca, rad * sa))
            inner_xy.append((r_bore * ca, r_bore * sa))

    n_pts = len(outer_xy)
    bo = [(x, y, 0.0) for x, y in outer_xy]
    to = [(x, y, b_w) for x, y in outer_xy]
    bi = [(x, y, 0.0) for x, y in inner_xy]
    ti = [(x, y, b_w) for x, y in inner_xy]

    tris: list[Tri3] = []
    for i in range(n_pts):
        j = (i + 1) % n_pts
        # Top face (+Z)
        tris.append((ti[i], to[i], to[j]))
        tris.append((ti[i], to[j], ti[j]))
        # Bottom face (-Z)
        tris.append((bi[i], bo[j], bo[i]))
        tris.append((bi[i], bi[j], bo[j]))
        # Outer tooth contour (outward)
        tris.append((bo[i], bo[j], to[j]))
        tris.append((bo[i], to[j], to[i]))
        # Inner bore wall (inward toward Z-axis)
        tris.append((bi[i], ti[j], bi[j]))
        tris.append((bi[i], ti[i], ti[j]))
    return tris


def _build_pressure_vessel_mesh(dims: dict[str, float], segments: int) -> list[Tri3]:
    """Build a watertight 3D horizontal/vertical cylindrical pressure vessel with 2:1 elliptical heads (GOST 6533)."""
    d_in = float(dims["D_in"])
    l_cyl = float(dims["L_cyl"])
    s_wall = float(dims["s_wall"])

    if d_in <= 0 or l_cyl <= 0 or s_wall <= 0:
        raise CadBridgeError("Pressure vessel dimensions (D_in, L_cyl, s_wall) must be strictly positive.")

    r_out = 0.5 * d_in + s_wall
    h_head = 0.25 * d_in + s_wall  # Standard 2:1 ellipsoidal head (GOST 6533 / ASME VIII)
    z_bot = -0.5 * l_cyl
    z_top = 0.5 * l_cyl
    n_head = max(8, int(segments) // 3)

    profile: list[tuple[float, float]] = [(0.0, z_bot - h_head)]
    # Bottom elliptical head from pole (-pi/2) to equator (0)
    for k in range(1, n_head + 1):
        th = -0.5 * math.pi + (0.5 * math.pi) * (k / n_head)
        profile.append((r_out * math.cos(th), z_bot + h_head * math.sin(th)))
    # Top elliptical head from equator (0) to pole (+pi/2)
    for k in range(0, n_head):
        th = (0.5 * math.pi) * (k / n_head)
        profile.append((r_out * math.cos(th), z_top + h_head * math.sin(th)))
    profile.append((0.0, z_top + h_head))

    return _revolve_closed_profile(profile, segments=segments)


def serialize_stl_ascii(triangles: list[Tri3], solid_name: str = "openmath_part") -> bytes:
    """Serialize triangles to standard ASCII STL with computed outward unit normals."""
    safe_name = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in (solid_name or "openmath_part"))
    lines = [f"solid {safe_name}"]
    for v0, v1, v2 in triangles:
        nx, ny, nz = _unit_normal(v0, v1, v2)
        lines.append(f"  facet normal {nx:.6e} {ny:.6e} {nz:.6e}")
        lines.append("    outer loop")
        lines.append(f"      vertex {v0[0]:.6e} {v0[1]:.6e} {v0[2]:.6e}")
        lines.append(f"      vertex {v1[0]:.6e} {v1[1]:.6e} {v1[2]:.6e}")
        lines.append(f"      vertex {v2[0]:.6e} {v2[1]:.6e} {v2[2]:.6e}")
        lines.append("    endloop")
        lines.append("  endfacet")
    lines.append(f"endsolid {safe_name}")
    return ("\n".join(lines) + "\n").encode("ascii")


def serialize_stl_binary(triangles: list[Tri3], header_text: str = "OpenMath Parametric STL (mm)") -> bytes:
    """Serialize triangles to standard 80+4+50*N byte Binary STL (little-endian IEEE 754)."""
    header = header_text.encode("ascii", errors="replace")[:80].ljust(80, b" ")
    chunks = [header, struct.pack("<I", len(triangles))]
    pack_tri = struct.Struct("<12fH").pack
    for v0, v1, v2 in triangles:
        nx, ny, nz = _unit_normal(v0, v1, v2)
        chunks.append(
            pack_tri(
                nx, ny, nz,
                v0[0], v0[1], v0[2],
                v1[0], v1[1], v1[2],
                v2[0], v2[1], v2[2],
                0,
            )
        )
    return b"".join(chunks)


_PART_DEFAULTS: dict[str, dict[str, float]] = {
    "shaft": {"d_shaft": 40.0, "d_bearing": 34.0, "L_total": 320.0, "L_hub": 120.0},
    "ibeam": {"h_beam": 200.0, "b_flange": 100.0, "s_web": 5.2, "t_flange": 8.4, "L_span": 1000.0},
    "flange": {"D_outer": 220.0, "d_bore": 108.0, "D_bolt": 180.0, "d_hole": 18.0, "t_flange": 20.0, "n_bolts": 8.0},
    "plate": {"L_plate": 240.0, "B_plate": 160.0, "t_plate": 12.0, "d_hole": 18.0, "pitch_x": 140.0, "pitch_y": 90.0},
    "spur_gear": {"m": 4.0, "z": 24.0, "b_w": 30.0, "d_bore": 28.0},
    "pressure_vessel": {"D_in": 1000.0, "L_cyl": 2000.0, "s_wall": 14.0},
}

_PARAM_ALIASES: dict[str, dict[str, tuple[str, ...]]] = {
    "shaft": {
        "d_shaft": ("d_shaft", "d_std", "d_calc", "d"),
        "d_bearing": ("d_bearing", "d_brg"),
        "L_total": ("L_total", "L_shaft", "L"),
        "L_hub": ("L_hub", "l_hub", "l_key"),
    },
    "ibeam": {
        "h_beam": ("h_beam", "h_ipe", "h"),
        "b_flange": ("b_flange", "b"),
        "s_web": ("s_web", "tw", "s"),
        "t_flange": ("t_flange", "tf", "t"),
        "L_span": ("L_span", "L"),
    },
    "flange": {
        "D_outer": ("D_outer", "D_flange"),
        "d_bore": ("d_bore", "DN", "d_inner"),
        "D_bolt": ("D_bolt", "D_b"),
        "d_hole": ("d_hole", "d_bolt_hole"),
        "t_flange": ("t_flange", "t_f", "delta_f"),
        "n_bolts": ("n_bolts", "z_bolts"),
    },
    "plate": {
        "L_plate": ("L_plate", "L"),
        "B_plate": ("B_plate", "B", "W_plate"),
        "t_plate": ("t_plate", "t"),
        "d_hole": ("d_hole",),
        "pitch_x": ("pitch_x", "px"),
        "pitch_y": ("pitch_y", "py"),
    },
    "spur_gear": {
        "m": ("m", "m_n", "module"),
        "z": ("z", "z_1", "z_2", "z_teeth"),
        "b_w": ("b_w", "b_gear", "b"),
        "d_bore": ("d_bore", "d_shaft", "d_hub"),
    },
    "pressure_vessel": {
        "D_in": ("D_in", "D_i", "D_vessel", "D"),
        "L_cyl": ("L_cyl", "L_vessel", "L"),
        "s_wall": ("s_wall", "s_shell", "s_calc", "s"),
    },
}


def resolve_stl_dimensions(
    kind: str,
    *,
    worksheet: Worksheet | None = None,
    params: Mapping[str, float] | None = None,
) -> dict[str, float]:
    """Resolve part dimensions in mm from defaults -> evaluated Worksheet (with Pint -> mm) -> explicit overrides."""
    k = str(kind).strip().lower()
    if k not in _PART_DEFAULTS:
        raise CadBridgeError(f"Unsupported STL part kind '{kind}'. Available: {', '.join(STL_PART_KINDS)}")

    dims = dict(_PART_DEFAULTS[k])
    ws_values_mm: dict[str, float] = {}

    if worksheet is not None:
        cad_params = extract_worksheet_cad_parameters(worksheet, role="all")
        for cp in cad_params:
            conv = convert_parameter_for_cad(cp, default_length_unit="mm", default_angle_unit="deg")
            ws_values_mm[cp.name] = float(conv.value)

        for target_key, aliases in _PARAM_ALIASES[k].items():
            for alias in aliases:
                if alias in ws_values_mm:
                    dims[target_key] = ws_values_mm[alias]
                    break
        # Keep shaft bearing diameter proportional if d_shaft was overridden from worksheet without d_bearing
        if k == "shaft" and "d_bearing" not in ws_values_mm and "d_brg" not in ws_values_mm:
            if dims["d_bearing"] >= dims["d_shaft"]:
                dims["d_bearing"] = round(0.85 * dims["d_shaft"], 3)

    if params:
        for pk, pv in params.items():
            if pk in dims:
                dims[pk] = float(pv)
            else:
                for target_key, aliases in _PARAM_ALIASES[k].items():
                    if pk in aliases:
                        dims[target_key] = float(pv)
                        break

    return dims


def build_gost_part_stl(
    kind: str,
    *,
    worksheet: Worksheet | None = None,
    params: Mapping[str, float] | None = None,
    binary: bool = False,
    segments: int = 32,
) -> tuple[bytes, dict[str, Any]]:
    """Build a watertight 3D STL mesh (ASCII or Binary) for a parametric GOST part."""
    k = str(kind).strip().lower()
    if k not in STL_PART_KINDS:
        raise CadBridgeError(f"Unsupported STL part kind '{kind}'. Available: {', '.join(STL_PART_KINDS)}")

    dims = resolve_stl_dimensions(k, worksheet=worksheet, params=params)
    if k == "shaft":
        tris = _build_shaft_mesh(dims, segments=segments)
    elif k == "ibeam":
        tris = _build_ibeam_mesh(dims)
    elif k == "flange":
        tris = _build_flange_mesh(dims, segments=segments)
    elif k == "spur_gear":
        tris = _build_spur_gear_mesh(dims)
    elif k == "pressure_vessel":
        tris = _build_pressure_vessel_mesh(dims, segments=segments)
    else:
        tris = _build_plate_mesh(dims, segments=segments)

    metrics = validate_stl_mesh(tris)
    if metrics["volume_mm3"] <= 0:
        raise CadBridgeError(f"STL mesh orientation error: non-positive volume ({metrics['volume_mm3']}).")

    stl_bytes = (
        serialize_stl_binary(tris, header_text=f"OpenMath {k} STL (units: mm)")
        if binary
        else serialize_stl_ascii(tris, solid_name=f"openmath_{k}")
    )
    meta: dict[str, Any] = {
        "kind": k,
        "format": "binary" if binary else "ascii",
        "units": "mm",
        "dimensions_mm": dims,
        "bytes": len(stl_bytes),
        **metrics,
    }
    return stl_bytes, meta


def export_gost_part_stl(
    kind: str,
    output_path: str | pathlib.Path,
    *,
    worksheet: Worksheet | None = None,
    params: Mapping[str, float] | None = None,
    binary: bool = False,
    segments: int = 32,
) -> dict[str, Any]:
    """Generate and save a 3D STL file for a parametric GOST part."""
    stl_bytes, meta = build_gost_part_stl(
        kind,
        worksheet=worksheet,
        params=params,
        binary=binary,
        segments=segments,
    )
    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(stl_bytes)
    meta["output_path"] = str(out.resolve())
    return meta
