"""Tests for W35: Robotics/mechatronics/CNC ballscrews, 30-domain handbook, 18-case Verification Book, and CNC example."""

from __future__ import annotations

import pathlib

import numpy as np
import pytest

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.handbook_gen import collect_handbook_sections
from openmath.linter import lint_worksheet
from openmath.sdk import Sheet
from openmath.standards.robotics_mechatronics import (
    ballscrew_calc,
    dh_transform,
    robot_fk_2r,
    robot_ik_2r,
    servo_motion_profile,
)
from openmath.verification import run_verification_benchmarks

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"


def test_robotics_2r_kinematics_and_dh_transform():
    # FK -> IK round-trip for both elbow-down and elbow-up
    xy = robot_fk_2r(300.0, 250.0, 30.0, 45.0)
    assert isinstance(xy, list) and len(xy) == 2

    ang_down = robot_ik_2r(300.0, 250.0, xy[0], xy[1], elbow="down")
    assert ang_down[0] == pytest.approx(30.0, abs=1e-2)
    assert ang_down[1] == pytest.approx(45.0, abs=1e-2)

    ang_up = robot_ik_2r(300.0, 250.0, xy[0], xy[1], elbow="up")
    xy_check = robot_fk_2r(300.0, 250.0, ang_up[0], ang_up[1])
    assert xy_check[0] == pytest.approx(xy[0], abs=1e-2)
    assert xy_check[1] == pytest.approx(xy[1], abs=1e-2)

    # Unreachable target raises ValueError
    with pytest.raises(ValueError, match="outside 2R workspace"):
        robot_ik_2r(300.0, 250.0, 700.0, 0.0)

    # Standard DH transform 4x4: rotation part orthogonal, translation [a*cos(th), a*sin(th), d]
    T = dh_transform(0.5, 90.0, 0.2, 90.0)
    assert T.shape == (4, 4)
    assert np.allclose(T[:3, :3].T @ T[:3, :3], np.eye(3), atol=1e-9)
    assert T[0, 3] == pytest.approx(0.0, abs=1e-9)
    assert T[1, 3] == pytest.approx(0.5, abs=1e-9)
    assert T[2, 3] == pytest.approx(0.2, abs=1e-9)


def test_ballscrew_and_servo_motion_profile():
    t_dr = ballscrew_calc(4500, 10, 32, 1800, 0.90, "T_drive").to("N*m").magnitude
    v_lin = ballscrew_calc(4500, 10, 32, 1800, 0.90, "v_lin").to("mm / s").magnitude
    p_dr = ballscrew_calc(4500, 10, 32, 1800, 0.90, "P_drive").to("W").magnitude
    assert t_dr == pytest.approx(7.9577, rel=1e-3)
    assert v_lin == pytest.approx(300.0, rel=1e-4)
    assert p_dr == pytest.approx(1500.0, rel=1e-3)

    alpha = servo_motion_profile(0.0028, 1800, 0.15, t_dr, "alpha").to("rad / s**2").magnitude
    t_acc = servo_motion_profile(0.0028, 1800, 0.15, t_dr, "T_accel").to("N*m").magnitude
    t_pk = servo_motion_profile(0.0028, 1800, 0.15, t_dr, "T_peak").to("N*m").magnitude
    p_pk = servo_motion_profile(0.0028, 1800, 0.15, t_dr, "P_peak").to("W").magnitude
    assert alpha == pytest.approx(1256.637, rel=1e-3)
    assert t_pk == pytest.approx(t_acc + t_dr, rel=1e-3)
    assert 2000.0 < p_pk < 2500.0


def test_handbook_30_domains_and_verification_book_18_cases():
    sections = collect_handbook_sections()
    assert len(sections) >= 30

    rep = run_verification_benchmarks()
    assert rep.ok is True
    assert rep.total_cases >= 18
    assert rep.passed_cases == rep.total_cases
    assert rep.max_rel_error_pct < 0.05

    vb_txt = (REPO_ROOT / "docs" / "VERIFICATION_BOOK.md").read_text(encoding="utf-8")
    assert "VB-16" in vb_txt and "VB-17" in vb_txt and "VB-18" in vb_txt and f"{rep.total_cases}/{rep.total_cases} PASSED" in vb_txt

    hb_txt = (REPO_ROOT / "docs" / "FUNCTION_REFERENCE.md").read_text(encoding="utf-8")
    assert "ballscrew_calc" in hb_txt and "dh_transform" in hb_txt


def test_cnc_ballscrew_servo_drive_example_lint_checks_and_audit():
    fpath = EXAMPLES_DIR / "cnc_ballscrew_servo_drive.omath.json"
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
    assert chk_rep.total_checks >= 4 and chk_rep.ok, f"Design checks failed: {chk_rep.checks}"

    aud_rep = audit_worksheet(ws)
    assert aud_rep.ok is True and aud_rep.grade == "A" and aud_rep.score >= 90
