"""Unit tests for Milestone 42 Round 3 Prime 10 exporter & corpus parity fixes:
- Parenthesized indexed LHS assignment `(tEL1)[i] := ...`
- Outer-parenthesized Solve Block constraints `(lhs = rhs)`
- Mathcad `Seed(n)` stateful previous-seed return and `time(0)` wall-clock seconds
- Prime 10 `.mcdx` writer:
  - `labels="VARIABLE"` without `label-is-contextual="true"` for user variables shadowing built-in constants/units (`e`, `N`, `α`)
  - `labels="SYSTEM"` for built-in system variables (`ORIGIN`, `TOL`, `CTOL`)
  - `<ml:placeholder/>` inside 0-argument calls (`tan()`) so Prime 10 XSD accepts empty template calls
  - Indexed LHS `<ml:apply><ml:indexer/>...` export for `X[i] := ...`
"""

from __future__ import annotations

import math
import time
import zipfile
from pathlib import Path

from lxml import etree

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.validator import validate_mcdx_archive
from openmath.mcdx.writer import write_mcdx
from openmath.models import Region, Worksheet


def test_parenthesized_lhs_indexed_range_assignment() -> None:
    """Mathcad 15 `(arr)[i] := expr` assigns into `arr` (not literal `(arr)`)."""
    ws = Worksheet(
        regions=[
            Region(id="r0", kind="math", x=10, y=10, expression="k := mrange(0, 3)"),
            Region(id="r1", kind="math", x=10, y=25, expression="(tEL)[k] := 2 * k + 1"),
            Region(id="r2", kind="math", x=10, y=40, expression="tEL[2]"),
        ]
    )
    res = evaluate_worksheet(ws)
    assert all(r.result and r.result.ok for r in res.regions), [r.result.error for r in res.regions if r.result and not r.result.ok]
    assert math.isclose(float(res.regions[2].result.value), 5.0, rel_tol=1e-9)


def test_solve_block_outer_parenthesized_constraints() -> None:
    """Constraints wrapped in outer parentheses `(lhs = rhs)` parse and solve cleanly."""
    ws = Worksheet(
        regions=[
            Region(
                id="r0",
                kind="solve",
                x=10,
                y=10,
                solve_mode="find",
                guesses={"x": "1", "y": "1"},
                constraints=[
                    "(2 * x + y = 7)",
                    "((x - y = 2))",
                ],
                targets=["x", "y"],
            )
        ]
    )
    res = evaluate_worksheet(ws)
    sb = res.regions[0].result
    assert sb and sb.ok, sb.error if sb else None
    assert math.isclose(float(sb.solved_variables["x"]["value"]), 3.0, rel_tol=1e-6)
    assert math.isclose(float(sb.solved_variables["y"]["value"]), 1.0, rel_tol=1e-6)


def test_seed_stateful_and_time_builtin() -> None:
    """Seed(n) returns previous seed and updates state; time(0) returns positive epoch seconds."""
    t_before = time.time()
    ws = Worksheet(
        regions=[
            Region(id="r0", kind="math", x=10, y=10, expression="s1 := Seed(7)"),
            Region(id="r1", kind="math", x=10, y=25, expression="s2 := Seed(13)"),
            Region(id="r2", kind="math", x=10, y=40, expression="s3 := Seed(1)"),
            Region(id="r3", kind="math", x=10, y=55, expression="t0 := time(0)"),
        ]
    )
    res = evaluate_worksheet(ws)
    assert all(r.result and r.result.ok for r in res.regions)
    assert float(res.regions[0].result.value) == 1.0
    assert float(res.regions[1].result.value) == 7.0
    assert float(res.regions[2].result.value) == 13.0
    assert float(res.regions[3].result.value) >= t_before - 1.0


def test_mcdx_writer_prime10_labels_system_placeholder_and_indexer(tmp_path: Path) -> None:
    """Verify Prime 10 XSD & label fidelity for ORIGIN, shadowed vars (e, N, α), 0-arg calls, and X[i]."""
    ws = Worksheet(
        regions=[
            Region(id="r0", kind="math", x=10, y=10, expression="ORIGIN := 1"),
            Region(id="r1", kind="math", x=10, y=25, expression="e := matrix([[1], [2]])"),
            Region(id="r2", kind="math", x=10, y=40, expression="α := 1.1"),
            Region(id="r3", kind="math", x=10, y=55, expression="N := matrix([[2, 0], [0, 3]])"),
            Region(id="r4", kind="math", x=10, y=70, expression="r_e := max(e)"),
            Region(id="r5", kind="math", x=10, y=85, expression="r_a := α * 2"),
            Region(id="r6", kind="math", x=10, y=100, expression="r_n := det(N)"),
            Region(id="r7", kind="math", x=10, y=115, expression="tan()"),
            Region(id="r8", kind="math", x=10, y=130, expression="k := mrange(1, 3)"),
            Region(id="r9", kind="math", x=10, y=145, expression="V[k] := k * 10"),
        ]
    )
    out_p = tmp_path / "prime10_labels.mcdx"
    write_mcdx(ws, out_p)

    vrep = validate_mcdx_archive(out_p)
    assert vrep["valid"], vrep["errors"]

    with zipfile.ZipFile(out_p) as z:
        root = etree.fromstring(z.read("mathcad/worksheet.xml"))

    # 1) ORIGIN defined with labels="SYSTEM"
    origin_ids = [el for el in root.xpath(".//*[local-name()='id']") if (el.text or "").strip() == "ORIGIN"]
    assert origin_ids and origin_ids[0].get("labels") == "SYSTEM"

    # 2) References to shadowed user variables e, α, N must NOT have label-is-contextual="true"
    for sym in ("e", "α", "N"):
        refs = [el for el in root.xpath(".//*[local-name()='id']") if (el.text or "").strip() == sym]
        assert len(refs) >= 2
        for el in refs:
            assert el.get("labels") == "VARIABLE"
            assert el.get("label-is-contextual") != "true"

    # 3) 0-arg tan() must emit <ml:placeholder/> as 2nd child of <ml:apply>
    tan_applies = [
        app
        for app in root.xpath(".//*[local-name()='apply']")
        if len(app) >= 1 and (app[0].text or "").strip() == "tan"
    ]
    assert tan_applies and len(tan_applies[0]) == 2
    assert etree.QName(tan_applies[0][1].tag).localname == "placeholder"

    # 4) V[k] := k * 10 emits <ml:apply><ml:indexer/> on LHS and survives round-trip read
    idx_lhs = root.xpath(".//*[local-name()='define']/*[1][local-name()='apply']/*[1][local-name()='indexer']")
    assert len(idx_lhs) == 1
    ws_rt = read_mcdx(out_p)
    exprs_rt = [r.expression for r in ws_rt.regions]
    assert any("ORIGIN := 1" in e for e in exprs_rt)
    assert any("V[k] :=" in e for e in exprs_rt)


def test_symbolic_solve_with_e_const_fast() -> None:
    """Isolated Euler constant `e_const` resolves to sympy.E in symbolic solve without stalling."""
    ws = Worksheet(
        regions=[
            Region(id="r0", kind="math", x=10, y=10, expression="(e_const)**(2 * x) - 5 * (e_const)**(x) + 6 == 0 -> solve, x"),
        ]
    )
    t0 = time.monotonic()
    res = evaluate_worksheet(ws)
    assert (time.monotonic() - t0) < 5.0
    assert res.regions[0].result and res.regions[0].result.ok
    assert math.isclose(float(res.regions[0].result.value), math.log(2.0), rel_tol=1e-4)

