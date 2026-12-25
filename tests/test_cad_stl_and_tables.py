"""Tests for pure-Python 3D STL exporter and commercial CAD tables (SolidWorks, Inventor, T-FLEX)."""

from __future__ import annotations

import json
import math
import pathlib
import struct
import zipfile

import pytest
from fastapi.testclient import TestClient
from lxml import etree

from openmath.cad.commercial_tables import export_commercial_cad_table
from openmath.cad.stl_export import STL_PART_KINDS, build_gost_part_stl
from openmath.cli import main as cli_main
from openmath.engine.excel_io import read_xlsx_rows
from openmath.models import Worksheet
from openmath.server import app

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load_example(name: str) -> Worksheet:
    return Worksheet.model_validate(json.loads((ROOT / "examples" / name).read_text(encoding="utf-8")))


def _parse_binary_stl_normals(data: bytes) -> tuple[int, list[tuple[float, float, float]]]:
    assert len(data) >= 84
    tri_count = struct.unpack_from("<I", data, 80)[0]
    assert len(data) == 84 + 50 * tri_count
    normals: list[tuple[float, float, float]] = []
    offset = 84
    for _ in range(tri_count):
        nx, ny, nz = struct.unpack_from("<3f", data, offset)
        normals.append((nx, ny, nz))
        offset += 50
    return tri_count, normals


class TestStlExport:
    @pytest.mark.parametrize("kind", STL_PART_KINDS)
    def test_all_four_gost_parts_watertight_and_unit_normals(self, kind: str) -> None:
        ascii_bytes, meta_ascii = build_gost_part_stl(kind, binary=False, segments=32)
        bin_bytes, meta_bin = build_gost_part_stl(kind, binary=True, segments=32)

        assert meta_ascii["is_watertight"] is True, f"{kind} has open_edges={meta_ascii['open_edges']}"
        assert meta_ascii["open_edges"] == 0
        assert meta_ascii["degenerate_triangles"] == 0
        assert meta_ascii["volume_mm3"] > 0.0
        assert meta_ascii["surface_area_mm2"] > 0.0

        text = ascii_bytes.decode("ascii")
        assert text.startswith(f"solid openmath_{kind}\n")
        assert text.strip().endswith(f"endsolid openmath_{kind}")
        assert text.count("endfacet") == meta_ascii["triangle_count"]

        tri_count, normals = _parse_binary_stl_normals(bin_bytes)
        assert tri_count == meta_bin["triangle_count"] == meta_ascii["triangle_count"]
        for nx, ny, nz in normals:
            norm = math.sqrt(nx * nx + ny * ny + nz * nz)
            assert norm == pytest.approx(1.0, abs=1e-4)

    def test_analytical_volumes_match_geometry(self) -> None:
        # 1. Stepped shaft: d_shaft=40 (L_hub=100), d_bearing=30 (2 x 50 mm sides -> L_total=200)
        _, m_shaft = build_gost_part_stl(
            "shaft",
            params={"d_shaft": 40.0, "d_bearing": 30.0, "L_total": 200.0, "L_hub": 100.0},
            segments=64,
        )
        v_shaft_exact = math.pi * (20.0**2 * 100.0 + 15.0**2 * 100.0)
        assert m_shaft["volume_mm3"] == pytest.approx(v_shaft_exact, rel=1e-2)

        # 2. I-beam: exact prism volume = (2*b*tf + (h - 2*tf)*sw) * L
        _, m_ibeam = build_gost_part_stl(
            "ibeam",
            params={"h_beam": 200.0, "b_flange": 100.0, "s_web": 5.2, "t_flange": 8.4, "L_span": 500.0},
        )
        v_ibeam_exact = (2 * 100.0 * 8.4 + (200.0 - 16.8) * 5.2) * 500.0
        assert m_ibeam["volume_mm3"] == pytest.approx(v_ibeam_exact, rel=1e-5)

        # 3. Flange with 8 bolt holes: V = t * (pi*(Ro^2 - Ri^2) - 8*pi*Rh^2)
        _, m_flange = build_gost_part_stl(
            "flange",
            params={"D_outer": 220.0, "d_bore": 108.0, "D_bolt": 180.0, "d_hole": 18.0, "t_flange": 20.0, "n_bolts": 8},
            segments=64,
        )
        v_flange_exact = 20.0 * (math.pi * (110.0**2 - 54.0**2) - 8 * math.pi * 9.0**2)
        assert m_flange["volume_mm3"] == pytest.approx(v_flange_exact, rel=1.5e-2)

        # 4. Plate with 4 holes: V = (L*B - 4*pi*Rh^2) * t
        _, m_plate = build_gost_part_stl(
            "plate",
            params={"L_plate": 240.0, "B_plate": 160.0, "t_plate": 12.0, "d_hole": 18.0, "pitch_x": 140.0, "pitch_y": 90.0},
            segments=64,
        )
        v_plate_exact = (240.0 * 160.0 - 4 * math.pi * 9.0**2) * 12.0
        assert m_plate["volume_mm3"] == pytest.approx(v_plate_exact, rel=1.5e-2)

    def test_stl_pulls_dimensions_from_worksheet_with_pint_units(self) -> None:
        flange_ws = _load_example("gost_bolt_flange_joint.omath.json")
        _, meta_f = build_gost_part_stl("flange", worksheet=flange_ws, binary=True)
        assert meta_f["dimensions_mm"]["D_outer"] == pytest.approx(220.0)
        assert meta_f["dimensions_mm"]["d_bore"] == pytest.approx(108.0)
        assert meta_f["dimensions_mm"]["D_bolt"] == pytest.approx(180.0)
        assert meta_f["dimensions_mm"]["n_bolts"] == pytest.approx(8.0)
        assert meta_f["is_watertight"] is True

        # Beam worksheet with L := 5 m -> auto-converted via Pint to 5000 mm, h_beam = 220 mm
        beam_ws = Worksheet.model_validate(
            {
                "title": "Steel I-beam calculation",
                "regions": [
                    {"id": "r1", "kind": "math", "page": 1, "x": 20, "y": 20, "expression": "L := 5 m", "operator": "define", "alias": "L", "alias_role": "input"},
                    {"id": "r2", "kind": "math", "page": 1, "x": 20, "y": 40, "expression": "h_beam := 220 mm", "operator": "define", "alias": "h_beam", "alias_role": "output"},
                    {"id": "r3", "kind": "math", "page": 1, "x": 20, "y": 60, "expression": "f_y := 355 MPa", "operator": "define", "alias": "f_y", "alias_role": "input"},
                    {"id": "r4", "kind": "math", "page": 1, "x": 20, "y": 80, "expression": "util_M := 0.803", "operator": "define", "alias": "util_M", "alias_role": "output"},
                ],
            }
        )
        _, meta_b = build_gost_part_stl("ibeam", worksheet=beam_ws)
        assert meta_b["dimensions_mm"]["L_span"] == pytest.approx(5000.0)
        assert meta_b["dimensions_mm"]["h_beam"] == pytest.approx(220.0)
        assert meta_b["is_watertight"] is True


class TestCommercialCadTables:
    def test_solidworks_txt_and_xlsx(self, tmp_path: pathlib.Path) -> None:
        ws = _load_example("gost_bolt_flange_joint.omath.json")
        txt_path = tmp_path / "flange_sw.txt"
        raw_txt, meta_txt = export_commercial_cad_table(
            ws,
            cad_format="solidworks",
            output_path=txt_path,
            names=["DN", "D_bolt", "D_outer", "n_bolts"],
            variants=[{"name": "DN150", "values": {"DN": 150, "D_bolt": 240, "D_outer": 285, "n_bolts": 8}}],
        )
        lines = raw_txt.decode("utf-8").strip().splitlines()
        assert len(lines) == 3  # Header + Default + DN150
        assert "\t" in lines[0]
        assert "Configuration" in lines[0]
        assert "D_outer [mm]" in lines[0]
        assert lines[1].startswith("Default\t")
        assert lines[2].startswith("DN150\t")
        assert meta_txt["file_format"] == "txt"

        xlsx_path = tmp_path / "flange_sw.xlsx"
        raw_xlsx, meta_xlsx = export_commercial_cad_table(
            ws,
            cad_format="solidworks",
            output_path=xlsx_path,
            names=["DN", "D_bolt", "D_outer", "n_bolts"],
        )
        assert meta_xlsx["file_format"] == "xlsx"
        assert zipfile.is_zipfile(xlsx_path)
        assert len(raw_xlsx) > 500
        rows = read_xlsx_rows(xlsx_path)
        assert rows[0][0] == "Configuration"
        assert "D_outer [mm]" in rows[0]
        assert rows[1][0] == "Default"

    def test_inventor_parameters_xml(self, tmp_path: pathlib.Path) -> None:
        ws = Worksheet.model_validate(
            {
                "title": "Steel I-beam calculation",
                "regions": [
                    {"id": "r1", "kind": "math", "page": 1, "x": 20, "y": 20, "expression": "L := 5 m", "operator": "define", "alias": "L", "alias_role": "input"},
                    {"id": "r2", "kind": "math", "page": 1, "x": 20, "y": 40, "expression": "h_beam := 220 mm", "operator": "define", "alias": "h_beam", "alias_role": "output"},
                    {"id": "r3", "kind": "math", "page": 1, "x": 20, "y": 60, "expression": "f_y := 355 MPa", "operator": "define", "alias": "f_y", "alias_role": "input"},
                    {"id": "r4", "kind": "math", "page": 1, "x": 20, "y": 80, "expression": "util_M := 0.803", "operator": "define", "alias": "util_M", "alias_role": "output"},
                ],
            }
        )
        xml_path = tmp_path / "beam_inventor.xml"
        raw_xml, meta = export_commercial_cad_table(
            ws,
            cad_format="inventor",
            output_path=xml_path,
            names=["L", "h_beam", "f_y", "util_M"],
        )
        assert meta["file_format"] == "xml"
        root = etree.fromstring(raw_xml)
        assert root.tag == "ParamWithValueList"
        items = {el.findtext("name"): (el.findtext("typeCode"), el.findtext("value")) for el in root.findall(".//ParamWithValue")}
        # L := 5 m -> converted to 5000 mm
        assert items["L"] == ("Length", "5000 mm")
        assert items["h_beam"] == ("Length", "220 mm")
        assert items["f_y"][0] == "Pressure"
        assert items["util_M"][0] == "ul"

    def test_tflex_variables_txt(self, tmp_path: pathlib.Path) -> None:
        ws = Worksheet.model_validate(
            {
                "title": "Steel I-beam calculation",
                "regions": [
                    {"id": "r1", "kind": "math", "page": 1, "x": 20, "y": 20, "expression": "L := 5 m", "operator": "define", "alias": "L", "alias_role": "input"},
                    {"id": "r2", "kind": "math", "page": 1, "x": 20, "y": 40, "expression": "h_beam := 220 mm", "operator": "define", "alias": "h_beam", "alias_role": "output"},
                    {"id": "r3", "kind": "math", "page": 1, "x": 20, "y": 60, "expression": "util_M := 0.803", "operator": "define", "alias": "util_M", "alias_role": "output"},
                ],
            }
        )
        out_path = tmp_path / "beam_tflex.txt"
        raw_txt, meta = export_commercial_cad_table(
            ws,
            cad_format="tflex",
            output_path=out_path,
            names=["L", "h_beam", "util_M"],
        )
        text = raw_txt.decode("utf-8")
        assert meta["file_format"] == "txt"
        assert "T-FLEX CAD" in text
        assert "L = 5000 // [mm]" in text
        assert "h_beam = 220 // [mm]" in text


class TestCadStlAndTableCliAndApi:
    def test_cli_stl_and_table(self, tmp_path: pathlib.Path) -> None:
        sheet = str(ROOT / "examples" / "gost_bolt_flange_joint.omath.json")
        stl_out = tmp_path / "flange.stl"
        rc_stl = cli_main(["cad", "stl", "flange", "--sheet", sheet, "--binary", "-o", str(stl_out)])
        assert rc_stl == 0
        tri_count, _ = _parse_binary_stl_normals(stl_out.read_bytes())
        assert tri_count > 100

        inv_out = tmp_path / "flange_inv.xml"
        rc_tbl = cli_main(["cad", "table", sheet, "--format", "inventor", "-o", str(inv_out)])
        assert rc_tbl == 0
        assert etree.fromstring(inv_out.read_bytes()).tag == "ParamWithValueList"

    def test_rest_api_stl_and_table(self) -> None:
        client = TestClient(app)
        ws_dict = json.loads((ROOT / "examples" / "gost_bolt_flange_joint.omath.json").read_text(encoding="utf-8"))

        # Binary STL download
        r_stl = client.post("/api/cad/stl", json={"kind": "flange", "worksheet": ws_dict, "binary": True})
        assert r_stl.status_code == 200
        tri_count, _ = _parse_binary_stl_normals(r_stl.content)
        assert tri_count > 100

        # JSON STL metadata
        r_stl_json = client.post(
            "/api/cad/stl",
            json={"kind": "shaft", "params": {"d_shaft": 50, "L_total": 300}, "response_format": "json"},
        )
        assert r_stl_json.status_code == 200
        body = r_stl_json.json()
        assert body["is_watertight"] is True
        assert body["volume_mm3"] > 0

        # SolidWorks .xlsx table download
        r_sw = client.post(
            "/api/cad/table",
            json={"worksheet": ws_dict, "format": "solidworks", "file_format": "xlsx", "names": ["DN", "D_outer"]},
        )
        assert r_sw.status_code == 200
        assert r_sw.content[:2] == b"PK"

        # Inventor XML JSON response
        r_inv = client.post(
            "/api/cad/table",
            json={"worksheet": ws_dict, "format": "inventor", "response_format": "json"},
        )
        assert r_inv.status_code == 200
        assert "<ParamWithValueList" in r_inv.json()["content_text"]

        # T-FLEX text download
        r_tf = client.post(
            "/api/cad/table",
            json={"worksheet": ws_dict, "format": "tflex", "names": ["DN", "D_outer"]},
        )
        assert r_tf.status_code == 200
        assert "D_outer = 220" in r_tf.text
