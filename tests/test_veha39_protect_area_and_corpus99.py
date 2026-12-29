"""Tests for Milestone 39 PR #2:
- Protect Area cryptography (AES-256-GCM + PBKDF2-HMAC-SHA256) in API, .omath, .mcdx, and <confidentialArea>
- Clean-room Apache-2.0 refrigerant constants (NIST/ASHRAE) & EFI helpers
- Native Mathcad cubic spline coefficient vectors (cspline/lspline/pspline + interp)
- Solve-block positioning at Find() after passthrough definitions & complex residual handling
- Cumulative additive integral cache inside range loops
"""

from __future__ import annotations

import math
import pathlib

import pytest
from fastapi.testclient import TestClient

from openmath.area_crypto import (
    AreaDecryptionError,
    lock_worksheet_area,
    unlock_worksheet_area,
)
from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.writer import write_mcdx
from openmath.models import Region, Worksheet
from openmath.server import app
from openmath.xmcd.reader import _collapse_given_solve_blocks, parse_xmcd_xml


def _sample_area_worksheet() -> Worksheet:
    return Worksheet(
        title="Protect Area Test",
        regions=[
            Region(id="a1", kind="area", page=1, x=15, y=20, width=165, area_title="Секретная методика", area_height_mm=60),
            Region(id="m1", kind="math", page=1, x=20, y=35, width=120, expression="k_secret := 1.42", operator="define"),
            Region(id="m2", kind="math", page=1, x=20, y=50, width=120, expression="F_allow := 100 * k_secret", operator="define_eval"),
            Region(id="m3", kind="math", page=1, x=20, y=100, width=120, expression="outside_val := 7 * 6", operator="define_eval"),
        ],
    )


def test_protect_area_aes256_gcm_lock_unlock_and_wrong_password(tmp_path: pathlib.Path) -> None:
    ws = _sample_area_worksheet()
    locked = lock_worksheet_area(ws, area_id="a1", password="StrongEngineeringPass!2026", iterations=20_000)

    # Child regions inside the area band must be encrypted and removed from plaintext regions
    ids = {r.id for r in locked.regions}
    assert ids == {"a1", "m3"}
    area = next(r for r in locked.regions if r.id == "a1")
    assert area.area_locked is True
    assert area.area_collapsed is True
    assert area.area_protected_count == 2
    assert area.area_encrypted_payload
    assert area.area_kdf_salt
    # Plaintext formulas must not leak in serialized JSON
    raw_json = locked.to_json()
    assert "k_secret" not in raw_json
    assert "F_allow" not in raw_json

    # Wrong password must fail cleanly with AreaDecryptionError
    with pytest.raises(AreaDecryptionError):
        unlock_worksheet_area(locked, area_id="a1", password="WrongPassword")

    # Round-trip through .mcdx archive preserves encrypted payload and decrypts cleanly
    mcdx_path = tmp_path / "protected.mcdx"
    write_mcdx(locked, mcdx_path)
    reloaded = read_mcdx(mcdx_path)
    reloaded_area = next(r for r in reloaded.regions if r.kind == "area")
    assert reloaded_area.area_locked is True
    assert reloaded_area.area_protected_count == 2
    assert reloaded_area.area_encrypted_payload == area.area_encrypted_payload

    # Correct password restores all child regions and evaluates identically
    unlocked = unlock_worksheet_area(locked, area_id="a1", password="StrongEngineeringPass!2026")
    assert {r.id for r in unlocked.regions} == {"a1", "m1", "m2", "m3"}
    ev = evaluate_worksheet(unlocked)
    m2 = next(r for r in ev.regions if r.id == "m2")
    assert m2.result is not None and m2.result.ok
    assert math.isclose(float(m2.result.value), 142.0, rel_tol=1e-9)


def test_protect_area_rest_api_endpoints() -> None:
    client = TestClient(app)
    ws = _sample_area_worksheet()

    resp_lock = client.post(
        "/api/area/lock",
        json={"worksheet": ws.model_dump(mode="json"), "area_id": "a1", "password": "secret-password", "hide_on_export": True},
    )
    assert resp_lock.status_code == 200
    locked_data = resp_lock.json()
    assert len(locked_data["regions"]) == 2
    assert locked_data["regions"][0]["area_locked"] is True

    resp_bad = client.post(
        "/api/area/unlock",
        json={"worksheet": locked_data, "area_id": "a1", "password": "wrong-password"},
    )
    assert resp_bad.status_code == 403

    resp_ok = client.post(
        "/api/area/unlock",
        json={"worksheet": locked_data, "area_id": "a1", "password": "secret-password"},
    )
    assert resp_ok.status_code == 200
    unlocked_data = resp_ok.json()
    assert len(unlocked_data["regions"]) == 4


def test_xmcd_confidential_area_parsing() -> None:
    xmcd_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <worksheet xmlns="http://schemas.mathsoft.com/worksheet30" xmlns:ml="http://schemas.mathsoft.com/math30">
      <regions>
        <region region-id="1" left="20" top="30" width="200" height="20">
          <confidentialArea name="Proprietary Tables" is-locked="true"/>
        </region>
        <region region-id="2" left="20" top="120" width="100" height="20">
          <math><ml:eval><ml:real>42</ml:real></ml:eval></math>
        </region>
      </regions>
    </worksheet>
    """
    ws = parse_xmcd_xml(xmcd_xml, title="ConfidentialTest")
    areas = [r for r in ws.regions if r.kind == "area"]
    assert len(areas) == 1
    assert areas[0].area_locked is True
    assert areas[0].area_title == "Proprietary Tables"
    assert ws.metadata["confidential_areas"][0]["locked"] is True


def test_cspline_lspline_pspline_mathcad_vector_format_and_interp() -> None:
    ws = Worksheet(
        regions=[
            Region(id="x", kind="math", x=10, y=10, expression="vx := [0, 1, 2, 3]", operator="define"),
            Region(id="y", kind="math", x=10, y=20, expression="vy := [0, 1, 4, 9]", operator="define"),
            Region(id="c", kind="math", x=10, y=30, expression="c := cspline(vx, vy)", operator="define_eval"),
            Region(id="l", kind="math", x=10, y=40, expression="l := lspline(vx, vy)", operator="define_eval"),
            Region(id="p", kind="math", x=10, y=50, expression="p := pspline(vx, vy)", operator="define_eval"),
            Region(id="q", kind="math", x=10, y=60, expression="val := interp(c, vx, vy, 1.5)", operator="define_eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    c_val = ev.regions[2].result.value
    l_val = ev.regions[3].result.value
    p_val = ev.regions[4].result.value
    q_val = float(ev.regions[5].result.value)

    assert isinstance(c_val, list) and len(c_val) == 7
    assert c_val[0] == 0.0 and c_val[1] == 3.0 and c_val[2] == 1.0
    # For y = x^2, exact second derivative is 2.0 at every knot
    assert all(math.isclose(v, 2.0, abs_tol=1e-6) for v in c_val[3:])
    assert l_val[0] == 1.0 and math.isclose(l_val[3], 0.0, abs_tol=1e-6) and math.isclose(l_val[-1], 0.0, abs_tol=1e-6)
    assert p_val[0] == 2.0 and math.isclose(p_val[3], p_val[4], abs_tol=1e-6)
    assert math.isclose(q_val, 2.25, rel_tol=1e-6)


def test_clean_room_refrigerant_and_efi_compat_functions() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", x=10, y=10, expression="n1 := name_i(1)", operator="define_eval"),
            Region(id="r2", kind="math", x=10, y=20, expression="n2 := name_i(2)", operator="define_eval"),
            Region(id="r3", kind="math", x=10, y=30, expression="n3 := name_i(3)", operator="define_eval"),
            Region(id="r4", kind="math", x=10, y=40, expression="m1 := μ_i(1)", operator="define_eval"),
            Region(id="r5", kind="math", x=10, y=50, expression="tc1 := T_c_i(1)", operator="define_eval"),
            Region(id="r6", kind="math", x=10, y=60, expression="zc1 := z_c_i(1)", operator="define_eval"),
            Region(id="r7", kind="math", x=10, y=70, expression="s1 := cppsum(10, 2j)", operator="define_eval"),
            Region(id="r8", kind="math", x=10, y=80, expression="e1 := csecho(\"echo\")", operator="define_eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result.value == "R22"
    assert ev.regions[1].result.value == "R12"
    assert ev.regions[2].result.value == "not defined"
    assert math.isclose(float(ev.regions[3].result.value), 86.468, rel_tol=1e-6)
    assert math.isclose(float(ev.regions[4].result.value), 369.295, rel_tol=1e-6)
    assert math.isclose(float(ev.regions[5].result.value), 0.2682535, rel_tol=1e-5)
    assert ev.regions[7].result.value == "echo"


def test_given_solve_block_positions_at_solver_after_passthrough_defs() -> None:
    regions = [
        Region(id="g1", kind="math", x=10, y=10, expression="Given", operator="eval"),
        Region(id="d1", kind="math", x=10, y=20, expression="f(x) := x**2 - 9", operator="define"),
        Region(id="c1", kind="math", x=10, y=30, expression="f(x) == 0", operator="eval"),
        Region(id="s1", kind="math", x=10, y=40, expression="x_sol := Find(x)", operator="define"),
    ]
    out = _collapse_given_solve_blocks(regions)
    ws = Worksheet(regions=out)
    ordered = ws.sorted_regions()
    # Passthrough definition `f(x)` at y=20 MUST come before solve block positioned at y=40!
    assert ordered[0].id == "d1"
    assert ordered[1].kind == "solve"
    ev = evaluate_worksheet(ws)
    sol_r = next(r for r in ev.regions if r.kind == "solve")
    assert sol_r.result is not None and sol_r.result.ok
    assert math.isclose(abs(float(sol_r.result.solved_variables["x"]["value"])), 3.0, rel_tol=1e-5)


def test_cumulative_integral_cache_accuracy_in_range_loop() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", x=10, y=10, expression="i := mrange(1, 50)", operator="define"),
            Region(id="r2", kind="math", x=10, y=20, expression="F[i] := integrate(sin(x), x, 0, i * 0.05)", operator="define"),
            Region(id="r3", kind="math", x=10, y=30, expression="F[50]", operator="eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    got = float(ev.regions[2].result.value)
    expected = 1.0 - math.cos(2.5)
    assert math.isclose(got, expected, rel_tol=1e-6)
