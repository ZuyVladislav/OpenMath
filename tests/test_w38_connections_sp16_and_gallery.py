"""Tests for W38: SP 16.13330 steel connections/column stability, offline HTML gallery CLI, and steel column example."""

from __future__ import annotations

import json
import pathlib
import shutil

import pytest

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.cli import main as cli_main
from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.gallery_exporter import build_gallery_html
from openmath.handbook_gen import collect_handbook_sections
from openmath.linter import lint_worksheet
from openmath.sdk import Sheet
from openmath.standards.connections_sp16 import (
    column_baseplate_check,
    sp16_bolt_group_check,
    sp16_buckling_phi,
    sp16_column_stability,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"


def test_sp16_bolt_group_baseplate_and_buckling_curves():
    # 4 x M20 class 8.8 single shear, t_min=12 mm, S245 (Ry=240 MPa), N_shear=180 kN
    n_bs = sp16_bolt_group_check(180, 4, 20, "8.8", 12, 240, 1, "N_bs").to("kN").magnitude
    n_bp = sp16_bolt_group_check(180, 4, 20, "8.8", 12, 240, 1, "N_bp").to("kN").magnitude
    u_bolt = sp16_bolt_group_check(180, 4, 20, "8.8", 12, 240, 1, "util")
    ok_bolt = sp16_bolt_group_check(180, 4, 20, "8.8", 12, 240, 1, "ok")
    assert n_bs == pytest.approx(361.9115, rel=1e-3)
    assert n_bp == pytest.approx(414.72, rel=1e-3)
    assert u_bolt == pytest.approx(180.0 / n_bs, rel=1e-3)
    assert ok_bolt is True

    # Baseplate: N=1200 kN, M=65 kN*m, 460x560 mm, B25 concrete, Ry=240 MPa
    sig_max = column_baseplate_check(1200, 65, 460, 560, "B25", 240, "sigma_max").to("MPa").magnitude
    rb_loc = column_baseplate_check(1200, 65, 460, 560, "B25", 240, "R_b_loc").to("MPa").magnitude
    t_req = column_baseplate_check(1200, 65, 460, 560, "B25", 240, "t_req").to("mm").magnitude
    u_pl = column_baseplate_check(1200, 65, 460, 560, "B25", 240, "util")
    assert rb_loc == pytest.approx(17.4, rel=1e-3)
    assert 6.0 < sig_max < 12.0
    assert 20.0 < t_req < 60.0
    assert u_pl == pytest.approx(sig_max / rb_loc, rel=1e-3) and u_pl < 1.0

    # SP 16.13330 Table D.1 buckling curves a > b > c
    phi_a2 = sp16_buckling_phi(2.0, "a")
    phi_b2 = sp16_buckling_phi(2.0, "b")
    phi_c2 = sp16_buckling_phi(2.0, "c")
    assert phi_a2 == pytest.approx(0.875, abs=0.003)
    assert phi_b2 == pytest.approx(0.826, abs=0.003)
    assert phi_c2 == pytest.approx(0.744, abs=0.003)
    assert phi_a2 > phi_b2 > phi_c2
    assert sp16_buckling_phi(0.3, "b") == 1.0
    assert sp16_buckling_phi(4.0, "b") == pytest.approx(0.453, abs=0.003)

    # Column stability check with Pint units & RU aliases
    s = (
        Sheet("SP16 Steel Column")
        .define_eval("lb := сп16_колонна(1200 kN, 108 cm^2, 7.4 cm, 4.8 m, 240 MPa, 'b', 206000 MPa, 'lambda_bar')")
        .define_eval("ph := сп16_фи(lb, 'b')")
        .define_eval("uc := сп16_колонна(1200 kN, 108 cm^2, 7.4 cm, 4.8 m, 240 MPa, 'b', 206000 MPa, 'util')")
        .define_eval("ub := сп16_болты(180 kN, 4, 20 mm, '8.8', 12 mm, 240 MPa, 1, 'util')")
        .define_eval("up := база_колонны(1200 kN, 65 kN*m, 460 mm, 560 mm, 'B25', 240 MPa, 'util')")
        .evaluate()
    )
    assert 2.0 < s["lb"] < 2.5
    assert 0.70 < s["ph"] < 0.85
    assert 0.5 < s["uc"] < 0.75
    assert s["ub"] == pytest.approx(u_bolt, rel=1e-3)
    assert s["up"] == pytest.approx(u_pl, rel=1e-3)


def test_gallery_exporter_and_cli_offline_html(tmp_path: pathlib.Path, capsys):
    sample_dir = tmp_path / "sheets"
    sample_dir.mkdir()
    for name in (
        "beam_bending_sopromat.omath.json",
        "cfrp_composite_wing_spar.omath.json",
        "steel_column_baseplate_sp16.omath.json",
    ):
        shutil.copy2(EXAMPLES_DIR / name, sample_dir / name)

    out_html = tmp_path / "portal.html"
    info = build_gallery_html(sample_dir, out_html, title="Test Engineering Portal")
    assert info["ok"] is True
    assert info["total_sheets"] == 3
    assert info["grade_a_count"] >= 2
    assert info["plots_count"] == 3
    assert out_html.is_file()

    html_txt = out_html.read_text(encoding="utf-8")
    assert "Test Engineering Portal" in html_txt
    assert "<svg" in html_txt
    assert "steel_column_baseplate_sp16.omath.json" in html_txt
    assert "cdn.jsdelivr.net" not in html_txt and "unpkg.com" not in html_txt and "fonts.googleapis.com" not in html_txt

    # CLI `openmath gallery <dir> -o <out> --json`
    cli_out = tmp_path / "cli_portal.html"
    rc = cli_main(["gallery", str(sample_dir), "-o", str(cli_out), "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["total_sheets"] == 3 and cli_out.is_file()


def test_handbook_33_domains_and_steel_column_example_grade_a():
    sections = collect_handbook_sections()
    assert len(sections) >= 33
    mods = {s["module"] for s in sections}
    assert "openmath.standards.connections_sp16" in mods

    fpath = EXAMPLES_DIR / "steel_column_baseplate_sp16.omath.json"
    assert fpath.is_file()
    ws = evaluate_worksheet(Sheet.from_file(fpath).worksheet)

    for r in ws.regions:
        if r.kind in ("math", "plot"):
            assert r.result is not None and r.result.ok, (
                f"Region {r.id} ({r.expression}) failed: {r.result.error if r.result else 'no result'}"
            )

    plots = [r for r in ws.regions if r.kind == "plot"]
    assert len(plots) == 1 and plots[0].result is not None and plots[0].result.plot_svg

    lint_rep = lint_worksheet(ws, source=fpath.name, strict=True)
    assert lint_rep.ok, f"Strict lint issues: {lint_rep.issues}"

    chk_rep = extract_design_checks(ws, auto_evaluate=False)
    assert chk_rep.total_checks >= 3 and chk_rep.ok, f"Design checks failed: {chk_rep.checks}"

    aud_rep = audit_worksheet(ws)
    assert aud_rep.ok is True and aud_rep.grade == "A" and aud_rep.score >= 95
