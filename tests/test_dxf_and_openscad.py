"""Tests for 2D DXF R12 GOST profile exporter, OpenSCAD bridge, CLI/REST integration, and docs hygiene."""

from __future__ import annotations

import json
import math
import pathlib

import pytest
from fastapi.testclient import TestClient

from openmath.batch import load_template
from openmath.cad import (
    DXF_PROFILE_KINDS,
    CadParameter,
    OpenSCADBridge,
    build_gost_profile_dxf,
    detect_cad_bridge,
    export_gost_profile_dxf,
    generate_openscad_from_worksheet,
    import_cad_to_worksheet,
)
from openmath.cli import main as cli_main
from openmath.server import create_app

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
FLANGE_EXAMPLE = REPO_ROOT / "examples" / "gost_bolt_flange_joint.omath.json"
SHAFT_EXAMPLE = REPO_ROOT / "examples" / "shaft_machine_design.omath.json"


# ---------------------------------------------------------------------------
# 1. 2D DXF R12 GOST Profile Exporter Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kind,profile",
    [
        ("ibeam", "20"),
        ("channel", "16"),
        ("angle", "75x6"),
        ("flange", "100"),
        ("pipe", "108x4"),
        ("box", "100x60x4"),
    ],
)
def test_build_all_gost_dxf_r12_profiles(kind: str, profile: str, tmp_path: pathlib.Path) -> None:
    dxf_text, meta = build_gost_profile_dxf(kind, profile=profile)
    assert meta["kind"] == kind
    assert meta["dxf_version"] == "AC1009"
    assert meta["units"] == "mm"
    assert meta["entity_count"] >= 2

    # Valid DXF R12 structural sections
    assert "$ACADVER\n1\nAC1009" in dxf_text
    assert "0\nSECTION\n2\nHEADER" in dxf_text
    assert "0\nSECTION\n2\nTABLES" in dxf_text
    assert "0\nSECTION\n2\nENTITIES" in dxf_text
    assert dxf_text.rstrip().endswith("0\nEOF")

    out_dxf = tmp_path / f"{kind}.dxf"
    info = export_gost_profile_dxf(kind, out_dxf, profile=profile)
    assert out_dxf.is_file()
    assert info["size_bytes"] > 500


def test_dxf_flange_bolt_holes_and_ibeam_exact_dimensions() -> None:
    dxf_ibeam, meta_ib = build_gost_profile_dxf("ibeam", profile="20", include_axes=False, include_label=False)
    # GOST 8239 I-Beam No.20: h=200 mm, b=100 mm
    assert math.isclose(meta_ib["dimensions_mm"]["h"], 200.0)
    assert math.isclose(meta_ib["dimensions_mm"]["b"], 100.0)
    assert math.isclose(meta_ib["bbox_mm"]["ymax"] - meta_ib["bbox_mm"]["ymin"], 200.0)
    assert math.isclose(meta_ib["bbox_mm"]["xmax"] - meta_ib["bbox_mm"]["xmin"], 100.0)
    assert "0\nPOLYLINE\n" in dxf_ibeam
    assert "0\nSEQEND\n" in dxf_ibeam

    dxf_fl, meta_fl = build_gost_profile_dxf(
        "flange",
        params={"DN": 100, "D_outer": 220, "d_bore": 108, "D_bolt": 180, "d_hole": 18, "n_bolts": 8},
        include_axes=True,
        include_label=False,
    )
    # 2 contour circles (D_outer, d_bore) + 1 bolt pitch circle + 8 bolt holes = 11 CIRCLE entities
    assert dxf_fl.count("\nCIRCLE\n") == 11
    assert meta_fl["dimensions_mm"]["n_bolts"] == 8.0


# ---------------------------------------------------------------------------
# 2. OpenSCAD (.scad) Bridge & Round-Trip Sync Tests
# ---------------------------------------------------------------------------


def test_openscad_generate_read_write_and_reverse_import(tmp_path: pathlib.Path) -> None:
    ws_fl = load_template(FLANGE_EXAMPLE)
    scad_path = tmp_path / "flange_model.scad"

    info = generate_openscad_from_worksheet(ws_fl, scad_path, template="flange", role="all")
    assert scad_path.is_file()
    assert info["parameter_count"] >= 6
    src = scad_path.read_text(encoding="utf-8")
    assert "module openmath_flange()" in src
    assert "D_outer = 220;" in src
    assert "d_hole = 18;" in src

    # Auto-detection & read_variables
    bridge = detect_cad_bridge(scad_path)
    assert isinstance(bridge, OpenSCADBridge)
    params = {p.name: p for p in bridge.read_variables(scad_path)}
    assert math.isclose(params["D_outer"].value, 220.0)
    assert params["D_outer"].unit == "mm"
    assert math.isclose(params["PN"].value, 1.6)
    assert params["PN"].unit == "MPa"

    # Update variable with Pint unit conversion (0.24 m -> 240 mm) while preserving 3D module body
    report = bridge.write_variables(
        scad_path,
        [
            CadParameter(name="D_outer", value=0.24, unit="m"),
            CadParameter(name="PN", value=3.2, unit="MPa"),
        ],
        save=True,
    )
    assert report.saved is True
    assert set(report.updated) == {"D_outer", "PN"}
    updated_src = scad_path.read_text(encoding="utf-8")
    assert "D_outer = 240;" in updated_src
    assert "PN = 3.2;" in updated_src
    assert "module openmath_flange()" in updated_src  # 3D geometry intact

    # Reverse import modified PN from .scad back into OpenMath Worksheet with recalculation
    ws_recalc, imp_rep = import_cad_to_worksheet(ws_fl, scad_path, names=["PN"], recalculate=True)
    assert imp_rep.backend == "openscad"
    assert imp_rep.updated == ["PN"]
    fb_r = next(r for r in ws_recalc.regions if r.alias == "F_b")
    assert fb_r.result is not None and fb_r.result.ok
    assert float(fb_r.result.value) > 15.0  # ~17.37 kN at 3.2 MPa


# ---------------------------------------------------------------------------
# 3. CLI & REST API Tests for DXF and OpenSCAD
# ---------------------------------------------------------------------------


def test_cli_dxf_and_openscad(tmp_path: pathlib.Path, capsys) -> None:
    dxf_out = tmp_path / "ibeam20.dxf"
    assert cli_main(["cad", "dxf", "ibeam", "--profile", "20", "-o", str(dxf_out)]) == 0
    dxf_info = json.loads(capsys.readouterr().out)
    assert dxf_info["kind"] == "ibeam"
    assert dxf_out.is_file()

    scad_out = tmp_path / "shaft.scad"
    assert cli_main(["cad", "openscad", str(SHAFT_EXAMPLE), "--template", "shaft", "-o", str(scad_out)]) == 0
    scad_info = json.loads(capsys.readouterr().out)
    assert scad_info["template"] == "shaft"
    assert scad_out.is_file()
    assert "module openmath_shaft()" in scad_out.read_text(encoding="utf-8")


def test_rest_api_cad_dxf_and_openscad() -> None:
    client = TestClient(create_app())

    r_dxf = client.post("/api/cad/dxf", json={"kind": "channel", "profile": "16"})
    assert r_dxf.status_code == 200
    assert "$ACADVER\n1\nAC1009" in r_dxf.text

    r_dxf_json = client.post(
        "/api/cad/dxf",
        json={"kind": "flange", "params": {"DN": 100, "n_bolts": 8}, "response_format": "json"},
    )
    assert r_dxf_json.status_code == 200
    assert r_dxf_json.json()["dxf_version"] == "AC1009"

    ws = load_template(SHAFT_EXAMPLE)
    r_scad = client.post(
        "/api/cad/openscad",
        json={"worksheet": ws.model_dump(), "template": "shaft"},
    )
    assert r_scad.status_code == 200
    assert "module openmath_shaft()" in r_scad.text


# ---------------------------------------------------------------------------
# 4. Industrial Docs Existence & Hygiene Check
# ---------------------------------------------------------------------------


def test_industrial_docs_exist_and_have_no_local_paths() -> None:
    import re

    doc_names = (
        "ARCHITECTURE.md",
        "CAD_INTEGRATION.md",
        "LINUX_DEPLOYMENT.md",
        "USER_GUIDE_RU.md",
    )
    win_abs_re = re.compile(r"[A-Za-z]:\\")
    for name in doc_names:
        p = REPO_ROOT / "docs" / name
        assert p.is_file(), f"Missing doc: {p}"
        txt = p.read_text(encoding="utf-8")
        assert len(txt) > 800
        assert win_abs_re.search(txt) is None
    assert len(DXF_PROFILE_KINDS) >= 6
