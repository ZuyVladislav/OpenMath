"""Cross-platform bidirectional parametric bridge between OpenMath and OpenSCAD (.scad).

Reads and updates top-level OpenSCAD numeric variables (`name = 45; // comment [mm]`) with
automatic Pint unit conversion, and generates self-contained parametric `.scad` 3D scripts
directly from computed OpenMath worksheets.
"""

from __future__ import annotations

import pathlib
import re
import shutil
import sys
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from openmath.cad.base import (
    CadBridge,
    CadDocumentError,
    CadParameter,
    CadSyncReport,
    convert_parameter_for_cad,
    extract_unit_from_comment,
    normalize_cad_parameters,
)
from openmath.models import Worksheet
from openmath.units import format_unit_short

_SCAD_ASSIGN_RE = re.compile(
    r"^(\s*)([A-Za-z_][A-Za-z0-9_]*)(\s*=\s*)([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)(\s*;)([^\r\n]*)$"
)


def _format_scad_num(val: float) -> str:
    if val == 0.0:
        return "0"
    return f"{float(val):.12g}"


def _build_scad_geometry_snippet(template: str) -> list[str]:
    t = (template or "generic").strip().lower()
    if t == "shaft":
        return [
            "// Parametric reducer shaft 3D geometry (mm)",
            "$fn = 96;",
            "module openmath_shaft() {",
            "    d_main = is_undef(d_std) ? (is_undef(d_shaft) ? 40 : d_shaft) : d_std;",
            "    d_brg  = is_undef(d_bearing) ? d_main * 0.85 : d_bearing;",
            "    L_all  = is_undef(L_total) ? 300 : L_total;",
            "    L_mid  = is_undef(L_hub) ? L_all * 0.4 : L_hub;",
            "    union() {",
            "        cylinder(h = L_all, d = d_brg, center = true);",
            "        cylinder(h = L_mid, d = d_main, center = true);",
            "    }",
            "}",
            "openmath_shaft();",
        ]
    if t == "flange":
        return [
            "// Parametric GOST 33259 flat welding flange 3D geometry (mm)",
            "$fn = 96;",
            "module openmath_flange() {",
            "    d_o = is_undef(D_outer) ? 220 : D_outer;",
            "    d_i = is_undef(d_bore) ? 108 : d_bore;",
            "    d_b = is_undef(D_bolt) ? 180 : D_bolt;",
            "    d_h = is_undef(d_hole) ? 18 : d_hole;",
            "    t_f = is_undef(t_flange) ? 20 : t_flange;",
            "    nb  = is_undef(n_bolts) ? 8 : round(n_bolts);",
            "    difference() {",
            "        cylinder(h = t_f, d = d_o);",
            "        translate([0, 0, -1]) cylinder(h = t_f + 2, d = d_i);",
            "        for (k = [0 : nb - 1]) {",
            "            ang = (k + 0.5) * 360 / nb;",
            "            translate([d_b / 2 * cos(ang), d_b / 2 * sin(ang), -1])",
            "                cylinder(h = t_f + 2, d = d_h);",
            "        }",
            "    }",
            "}",
            "openmath_flange();",
        ]
    if t == "ibeam":
        return [
            "// Parametric GOST 8239 I-beam 3D geometry (mm)",
            "module openmath_ibeam() {",
            "    hh = is_undef(h_beam) ? 200 : h_beam;",
            "    bb = is_undef(b_flange) ? 100 : b_flange;",
            "    sw = is_undef(s_web) ? 5.2 : s_web;",
            "    tf = is_undef(t_flange) ? 8.4 : t_flange;",
            "    ll = is_undef(L_span) ? 1000 : L_span;",
            "    linear_extrude(height = ll)",
            "        polygon(points = [",
            "            [-bb/2, -hh/2], [bb/2, -hh/2], [bb/2, -hh/2 + tf], [sw/2, -hh/2 + tf],",
            "            [sw/2, hh/2 - tf], [bb/2, hh/2 - tf], [bb/2, hh/2], [-bb/2, hh/2],",
            "            [-bb/2, hh/2 - tf], [-sw/2, hh/2 - tf], [-sw/2, -hh/2 + tf], [-bb/2, -hh/2 + tf]",
            "        ]);",
            "}",
            "openmath_ibeam();",
        ]
    if t == "plate":
        return [
            "// Parametric mounting plate with hole pattern (mm)",
            "$fn = 64;",
            "module openmath_plate() {",
            "    lp = is_undef(L_plate) ? 240 : L_plate;",
            "    bp = is_undef(B_plate) ? 160 : B_plate;",
            "    tp = is_undef(t_plate) ? 12 : t_plate;",
            "    dh = is_undef(d_hole) ? 18 : d_hole;",
            "    px = is_undef(pitch_x) ? 140 : pitch_x;",
            "    py = is_undef(pitch_y) ? 90 : pitch_y;",
            "    difference() {",
            "        translate([-lp/2, -bp/2, 0]) cube([lp, bp, tp]);",
            "        for (sx = [-1, 1], sy = [-1, 1])",
            "            translate([sx * px / 2, sy * py / 2, -1]) cylinder(h = tp + 2, d = dh);",
            "    }",
            "}",
            "openmath_plate();",
        ]
    return [
        "// Add your parametric OpenSCAD 3D modules below using the OpenMath variables above.",
    ]


class OpenSCADBridge(CadBridge):
    """Cross-platform bidirectional OpenMath <-> OpenSCAD (.scad) bridge."""

    backend_name = "openscad"
    supported_extensions = (".scad",)

    def __init__(
        self,
        *,
        default_length_unit: str = "mm",
        default_angle_unit: str = "deg",
        unit_map: Mapping[str, str] | None = None,
    ) -> None:
        self.default_length_unit = default_length_unit
        self.default_angle_unit = default_angle_unit
        self.unit_map: dict[str, str] = dict(unit_map or {})

    def is_available(self) -> bool:
        return True

    def diagnostics(self) -> dict[str, Any]:
        cli_path = shutil.which("openscad") or shutil.which("openscad.exe")
        info = super().diagnostics()
        info.update(
            {
                "active_mode": "scad-source",
                "openscad_cli_path": cli_path,
                "openscad_cli_available": cli_path is not None,
                "platform": sys.platform,
            }
        )
        return info

    def _validate_doc_path(self, doc_path: str | pathlib.Path) -> pathlib.Path:
        p = pathlib.Path(doc_path).resolve()
        if p.suffix.lower() not in self.supported_extensions:
            raise CadDocumentError(f"Unsupported OpenSCAD extension '{p.suffix}'. Expected '.scad'.")
        return p

    def read_variables(
        self,
        doc_path: str | pathlib.Path,
        *,
        unit_map: Mapping[str, str] | None = None,
    ) -> list[CadParameter]:
        p = self._validate_doc_path(doc_path)
        if not p.is_file():
            raise CadDocumentError(f"OpenSCAD file not found: {p}")

        merged_units = {**self.unit_map, **dict(unit_map or {})}
        params: list[CadParameter] = []
        seen: set[str] = set()
        brace_depth = 0

        for line in p.read_text(encoding="utf-8").splitlines():
            code_part = line.split("//", 1)[0]
            if brace_depth == 0:
                m = _SCAD_ASSIGN_RE.match(line)
                if m:
                    name = m.group(2)
                    if not name.startswith("$") and name not in seen:
                        val = float(m.group(4))
                        tail = m.group(6).strip()
                        comment = tail[2:].strip() if tail.startswith("//") else ""
                        unit = merged_units.get(name, "").strip()
                        if unit:
                            unit = format_unit_short(unit)
                        elif comment:
                            unit = extract_unit_from_comment(comment)
                        seen.add(name)
                        params.append(
                            CadParameter(
                                name=name,
                                value=val,
                                unit=unit,
                                comment=comment,
                                external=True,
                                read_only=False,
                            )
                        )
            brace_depth = max(0, brace_depth + code_part.count("{") - code_part.count("}"))
        return params

    def write_variables(
        self,
        doc_path: str | pathlib.Path,
        params: Sequence[CadParameter] | Mapping[str, Any],
        *,
        rebuild: bool = True,
        save: bool = False,
        unit_map: Mapping[str, str] | None = None,
    ) -> CadSyncReport:
        p = self._validate_doc_path(doc_path)
        merged_units = {**self.unit_map, **dict(unit_map or {})}
        normalized = normalize_cad_parameters(params)

        if not p.is_file():
            converted = [
                convert_parameter_for_cad(
                    param,
                    target_unit=merged_units.get(param.name, "").strip(),
                    default_length_unit=self.default_length_unit,
                    default_angle_unit=self.default_angle_unit,
                )
                for param in normalized
            ]
            saved = False
            if save:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(render_openscad_source(converted), encoding="utf-8", newline="\n")
                saved = True
            return CadSyncReport(
                backend=self.backend_name,
                document=str(p),
                direction="export",
                mode="scad-source",
                updated=[c.name for c in converted],
                rebuilt=False,
                saved=saved,
                parameters=converted,
            )

        lines = p.read_text(encoding="utf-8").splitlines()
        by_name = {param.name: param for param in normalized}
        updated: list[str] = []
        converted_params: list[CadParameter] = []
        brace_depth = 0
        new_lines: list[str] = []

        for line in lines:
            code_part = line.split("//", 1)[0]
            if brace_depth == 0:
                m = _SCAD_ASSIGN_RE.match(line)
                if m and m.group(2) in by_name:
                    name = m.group(2)
                    tail = m.group(6)
                    comment = tail.strip()[2:].strip() if tail.strip().startswith("//") else ""
                    target_u = merged_units.get(name, "").strip() or extract_unit_from_comment(comment)
                    conv = convert_parameter_for_cad(
                        by_name[name],
                        target_unit=target_u,
                        default_length_unit=self.default_length_unit,
                        default_angle_unit=self.default_angle_unit,
                    )
                    new_line = f"{m.group(1)}{name}{m.group(3)}{_format_scad_num(conv.value)}{m.group(5)}{tail}"
                    new_lines.append(new_line)
                    updated.append(name)
                    converted_params.append(conv)
                    brace_depth = max(0, brace_depth + code_part.count("{") - code_part.count("}"))
                    continue
            new_lines.append(line)
            brace_depth = max(0, brace_depth + code_part.count("{") - code_part.count("}"))

        missing = [param.name for param in normalized if param.name not in updated]
        saved = False
        if save and updated:
            p.write_text("\n".join(new_lines) + "\n", encoding="utf-8", newline="\n")
            saved = True

        return CadSyncReport(
            backend=self.backend_name,
            document=str(p),
            direction="export",
            mode="scad-source",
            updated=updated,
            missing_in_target=missing,
            rebuilt=False,
            saved=saved,
            parameters=converted_params,
        )


def render_openscad_source(
    params: Sequence[CadParameter],
    *,
    title: str = "OpenMath Parametric Model",
    template: str = "generic",
) -> str:
    """Render a self-contained parametric `.scad` script from CadParameters."""
    lines = [
        f"// {title}",
        "// Parametric variables synchronized from OpenMath (units in brackets)",
        "",
    ]
    for p in params:
        unit_tag = f" [{p.unit}]" if p.unit else ""
        desc = f"{p.comment}{unit_tag}".strip() if p.comment else unit_tag.strip()
        comment = f" // {desc}" if desc else ""
        lines.append(f"{p.name} = {_format_scad_num(p.value)};{comment}")
    lines.append("")
    lines.extend(_build_scad_geometry_snippet(template))
    lines.append("")
    return "\n".join(lines)


def generate_openscad_from_worksheet(
    worksheet: Worksheet,
    output_path: str | pathlib.Path | None = None,
    *,
    template: Literal["generic", "shaft", "flange", "ibeam", "plate"] = "generic",
    names: Sequence[str] | None = None,
    role: Literal["output", "input", "all"] = "all",
    unit_map: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Evaluate an OpenMath Worksheet and generate a parametric OpenSCAD `.scad` script."""
    from openmath.cad.sync import extract_worksheet_cad_parameters

    params = extract_worksheet_cad_parameters(
        worksheet,
        names=names,
        role=role,
        auto_evaluate=True,
        unit_map=unit_map,
        convert_to_cad_units=True,
    )
    scad_text = render_openscad_source(
        params,
        title=worksheet.title or "OpenMath Parametric Model",
        template=template,
    )
    out_str: str | None = None
    if output_path is not None:
        out_p = pathlib.Path(output_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(scad_text, encoding="utf-8", newline="\n")
        out_str = str(out_p)
    return {
        "template": template,
        "output_path": out_str,
        "parameter_count": len(params),
        "parameters": [p.model_dump() for p in params],
        "scad_text": scad_text,
    }
