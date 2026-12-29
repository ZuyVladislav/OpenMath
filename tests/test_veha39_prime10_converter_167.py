"""Regression tests for Milestone 39 PR #1:
- XSD-valid .xmcd -> .mcdx solveblock export (Odesolve/Pdesolve, zero empty <ml:sequence/>)
- Top-level relational splitting in solveblock constraints (preserving nested `=` inside calls)
- Exact rational fractional unit powers (m^(2/3), m⁰⋅⁶⁶⁶⁶⁶⁷ -> power 2/3 round-trip in Pint & MCDX)
"""

from __future__ import annotations

import pathlib
import zipfile

from lxml import etree

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.writer import _build_unit_monomial, write_mcdx
from openmath.models import Region, Worksheet
from openmath.units import format_unit_short, get_ureg, normalize_unit_expr, parse_unit
from openmath.xmcd.reader import _collapse_given_solve_blocks, _extract_target_list


def test_extract_target_list_handles_odesolve_and_pdesolve() -> None:
    mode, targets = _extract_target_list("θ := Odesolve(t, 10)")
    assert mode == "odesolve"
    assert targets == ["t", "10"]

    mode2, targets2 = _extract_target_list("u := Pdesolve(u, x, [0, 1], t, [0, 5])")
    assert mode2 == "pdesolve"
    assert targets2[0] == "u"


def test_collapse_given_odesolve_keeps_mode_and_skips_bogus_guesses() -> None:
    regions = [
        Region(id="r1", kind="math", x=10, y=10, expression="Given", operator="eval"),
        Region(id="r2", kind="math", x=10, y=20, expression="y_p(t) == -2 * y(t)", operator="eval"),
        Region(id="r3", kind="math", x=10, y=30, expression="y(0) == 1", operator="eval"),
        Region(id="r4", kind="math", x=10, y=40, expression="y := Odesolve(t, 10)", operator="define"),
    ]
    out = _collapse_given_solve_blocks(regions)
    assert len(out) == 1
    sb = out[0]
    assert sb.kind == "solve"
    assert sb.solve_mode == "odesolve"
    assert sb.alias == "y"
    assert sb.targets == ["t", "10"]
    assert sb.guesses == {}


def test_writer_never_emits_empty_ml_sequence_in_solveblock(tmp_path: pathlib.Path) -> None:
    ws = Worksheet(
        title="SolveBlock Empty Targets & Odesolve Test",
        regions=[
            Region(
                id="s1",
                kind="solve",
                x=15,
                y=15,
                solve_mode="find",
                guesses={},
                constraints=["solve((t)**(2) = 4 * t - 5, t)", "x + 1 = 3"],
                targets=[],
            ),
            Region(
                id="s2",
                kind="solve",
                x=15,
                y=90,
                solve_mode="odesolve",
                alias="y",
                guesses={},
                constraints=["y_p(t) = -2 * y(t)", "y(0) = 1"],
                targets=["t", "10"],
            ),
        ],
    )
    out_mcdx = tmp_path / "solve_valid.mcdx"
    write_mcdx(ws, out_mcdx)

    with zipfile.ZipFile(out_mcdx) as zf:
        ws_xml = zf.read("mathcad/worksheet.xml").decode("utf-8")

    # Prime 10 rejects empty <ml:sequence/> with Open returned null
    assert "<ml:sequence/>" not in ws_xml
    assert "<ml:sequence />" not in ws_xml

    root = etree.fromstring(ws_xml.encode("utf-8"))
    ns = {"ws": "http://schemas.mathsoft.com/worksheet50", "ml": "http://schemas.mathsoft.com/math50"}
    seqs = root.xpath(".//ml:sequence", namespaces=ns)
    for seq in seqs:
        assert len(seq) >= 2

    # Ensure nested `=` inside `solve((t)**(2) = 4 * t - 5, t)` was NOT split into bogus variable ids
    ids = [el.text for el in root.xpath(".//ml:id", namespaces=ns) if el.text]
    assert not any("solve((" in t for t in ids)
    assert "odesolve" in ids


def test_fractional_unit_power_two_thirds_exact_roundtrip() -> None:
    ureg = get_ureg()
    q = 110.0 * (ureg.m ** (2 / 3))
    short = format_unit_short(q.units)
    assert short == "m^(2/3)"

    # Both exact `m^(2/3)` and legacy 6-digit superscript `m⁰⋅⁶⁶⁶⁶⁶⁷` must convert cleanly in Pint
    u_exact = parse_unit(short)
    u_legacy = parse_unit("m⁰⋅⁶⁶⁶⁶⁶⁷")
    u_dec = parse_unit("m**(0.666667)")
    assert normalize_unit_expr("m⁰⋅⁶⁶⁶⁶⁶⁷") == "m**(2/3)"
    assert ureg.Quantity(110.0, u_exact).to(u_legacy).magnitude == 110.0
    assert ureg.Quantity(110.0, u_dec).to(u_exact).magnitude == 110.0

    # Evaluator preserves exact fractional unit string
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", x=10, y=10, expression="CP_Floc := 110 * m**(2/3)", operator="define_eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result is not None
    assert ev.regions[0].result.ok
    assert ev.regions[0].result.unit == "m^(2/3)"

    # MCDX unitMonomial writes exact numerator=2, denominator=3
    um = _build_unit_monomial("m^(2/3)")
    assert um is not None
    ur = um[0]
    assert ur.get("unit") == "meter"
    assert ur.get("power-numerator") == "2"
    assert ur.get("power-denominator") == "3"
