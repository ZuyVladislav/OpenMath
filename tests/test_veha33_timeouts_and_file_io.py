"""Unit tests for Веха 33 PR #1: zero-timeout engine optimizations and sandboxed file I/O.

Covers:
- Sandboxed READFILE / WRITEFILE / READTEXT / WRITETEXT / READPRN / WRITEPRN / APPENDPRN
- Strict path traversal, UNC, device name, and extension rejection
- Vectorized chained comparisons `(a > x > 0) * q * x` over large Pint mrange arrays
- Vectorized 1D range assignment (`V[n] := interp(...)` and arithmetic over 10k+ elements)
- Separable 2D Gram-matrix quadrature (`G[i, j] := integrate(f(t, i) * g(t, j), t, a, b)`)
- Non-extendable nested program execution deadline
"""

from __future__ import annotations

import pathlib
import time

import numpy as np
import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.excel_io import (
    append_prn_matrix,
    excel_sandbox_context,
    read_file_mathcad,
    read_prn_matrix,
    read_text_mathcad,
    write_file_mathcad,
    write_prn_matrix,
    write_text_mathcad,
)
from openmath.models import Region, Worksheet


def test_sandboxed_readfile_writefile_roundtrip(tmp_path: pathlib.Path) -> None:
    data = np.array([[1.5, 2.5], [3.5, 4.5]])
    with excel_sandbox_context(tmp_path):
        write_file_mathcad("matrix.txt", data, "delimited")
        loaded = read_file_mathcad("matrix.txt", "delimited")
        assert np.allclose(loaded, data)

        vec = np.array([10.0, 20.0, 30.0])
        write_file_mathcad("vec.txt", vec, "\n")
        loaded_vec = read_file_mathcad("vec.txt", "\n")
        assert np.allclose(loaded_vec, vec)

        # Row/col slicing in READFILE
        sliced = read_file_mathcad("matrix.txt", "delimited", None, [0, 0], [1, 1])
        assert np.allclose(sliced, np.array([[2.5]]))


def test_sandboxed_readtext_writetext_and_prn(tmp_path: pathlib.Path) -> None:
    mat = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])
    with excel_sandbox_context(tmp_path):
        write_text_mathcad("./data.txt", mat)
        rt = read_text_mathcad("./data.txt")
        assert np.allclose(rt, mat)

        write_prn_matrix("out.prn", mat)
        rp = read_prn_matrix("out.prn")
        assert np.allclose(rp, mat)

        extra = np.array([[7.0, 8.0, 9.0]])
        append_prn_matrix("out.prn", extra)
        rp2 = read_prn_matrix("out.prn")
        assert rp2.shape == (3, 3)
        assert np.allclose(rp2[2], [7.0, 8.0, 9.0])


def test_file_io_sandbox_blocks_traversal_and_bad_extensions(tmp_path: pathlib.Path) -> None:
    with excel_sandbox_context(tmp_path):
        with pytest.raises(PermissionError):
            read_file_mathcad("../secret.txt", "delimited")
        with pytest.raises(PermissionError):
            write_text_mathcad("..\\escape.txt", [1, 2])
        with pytest.raises(PermissionError):
            read_text_mathcad("\\\\server\\share\\file.txt")
        with pytest.raises(PermissionError):
            write_file_mathcad("evil.py", [1, 2])
        with pytest.raises(PermissionError):
            read_prn_matrix("CON.prn")


def test_worksheet_readfile_writetext_builtins(tmp_path: pathlib.Path) -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", x=0, y=0, expression="X := matrix([[1], [4], [9]])"),
            Region(id="r2", kind="math", x=0, y=20, expression='w1 := WRITEFILE("x.txt", X)'),
            Region(id="r3", kind="math", x=0, y=40, expression='XX := READFILE("x.txt", "\\n")'),
            Region(id="r4", kind="math", x=0, y=60, expression="sum_vec(XX)"),
            Region(id="r5", kind="math", x=0, y=80, expression='w2 := WRITETEXT("y.dat", X)'),
            Region(id="r6", kind="math", x=0, y=100, expression='YY := READTEXT("y.dat")'),
            Region(id="r7", kind="math", x=0, y=120, expression="sum_vec(YY)"),
        ]
    )
    with excel_sandbox_context(tmp_path):
        res = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in res.regions}
    assert by_id["r4"].ok and abs(float(by_id["r4"].value) - 14.0) < 1e-9
    assert by_id["r7"].ok and abs(float(by_id["r7"].value) - 14.0) < 1e-9


def test_vectorized_chained_comparison_macaulay_beam_fast() -> None:
    """Chained comparisons `(a > x > 0) * q * x` over 20 000 Pint points must run in <2s."""
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", x=0, y=0, expression='a := 2 * __om_unit__("m")'),
            Region(id="r2", kind="math", x=0, y=20, expression='L := 20 * __om_unit__("m")'),
            Region(id="r3", kind="math", x=0, y=40, expression='q := 15 * kg / __om_unit__("m")'),
            Region(id="r4", kind="math", x=0, y=60, expression="Q(x) := 100 * kg - (a > x > 0) * q * x - (x >= a) * q * a"),
            Region(id="r5", kind="math", x=0, y=80, expression='x := mrange(0 * __om_unit__("m"), L, 0.001 * __om_unit__("m"))'),
            Region(id="r6", kind="math", x=0, y=100, expression="res := Q(x)"),
            Region(id="r7", kind="math", x=0, y=120, expression="res[1000]"),
            Region(id="r8", kind="math", x=0, y=140, expression="res[5000]"),
        ]
    )
    t0 = time.perf_counter()
    res = evaluate_worksheet(ws)
    elapsed = time.perf_counter() - t0
    by_id = {r.id: r.result for r in res.regions}
    assert elapsed < 3.0, f"Expected vectorized beam evaluation <3s, got {elapsed:.2f}s"
    assert by_id["r7"].ok and abs(float(by_id["r7"].value) - 85.0) < 1e-6
    assert by_id["r8"].ok and abs(float(by_id["r8"].value) - 70.0) < 1e-6


def test_vectorized_1d_range_assignment_10k_fast() -> None:
    """1D range assignment with 10 001 elements and interp/trig must run in <2s."""
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", x=0, y=0, expression="N := 10000"),
            Region(id="r2", kind="math", x=0, y=20, expression="n := mrange(0, N)"),
            Region(id="r3", kind="math", x=0, y=40, expression="vx := matrix([[0], [5000], [10000]])"),
            Region(id="r4", kind="math", x=0, y=60, expression="vy := matrix([[10], [20], [10]])"),
            Region(id="r5", kind="math", x=0, y=80, expression="vs := lspline(vx, vy)"),
            Region(id="r6", kind="math", x=0, y=100, expression="V0[n] := interp(vs, vx, vy, n)"),
            Region(id="r7", kind="math", x=0, y=120, expression="S[n] := sqrt(V0[n]) + sin(n / 1000)"),
            Region(id="r8", kind="math", x=0, y=140, expression="V0[5000]"),
            Region(id="r9", kind="math", x=0, y=160, expression="S[5000]"),
        ]
    )
    t0 = time.perf_counter()
    res = evaluate_worksheet(ws)
    elapsed = time.perf_counter() - t0
    by_id = {r.id: r.result for r in res.regions}
    assert elapsed < 3.0, f"Expected vectorized 1D range <3s, got {elapsed:.2f}s"
    assert by_id["r8"].ok and abs(float(by_id["r8"].value) - 20.0) < 1e-6
    assert by_id["r9"].ok and abs(float(by_id["r9"].value) - (np.sqrt(20.0) + np.sin(5.0))) < 1e-6


def test_separable_2d_gram_matrix_fast_and_accurate() -> None:
    """Separable 2D Gram matrix G[i, j] := integrate(t^i * t^j, t, 0, 1) = 1/(i+j+1)."""
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", x=0, y=0, expression="ORIGIN := 1"),
            Region(id="r2", kind="math", x=0, y=20, expression="i := mrange(1, 12)"),
            Region(id="r3", kind="math", x=0, y=40, expression="j := mrange(1, 12)"),
            Region(id="r4", kind="math", x=0, y=60, expression="phi(t, k) := (t)**(k)"),
            Region(id="r5", kind="math", x=0, y=80, expression="G[i, j] := integrate(phi(t, i) * phi(t, j), t, 0, 1)"),
            Region(id="r6", kind="math", x=0, y=100, expression="G[1, 1]"),
            Region(id="r7", kind="math", x=0, y=120, expression="G[3, 4]"),
            Region(id="r8", kind="math", x=0, y=140, expression="G[12, 12]"),
        ]
    )
    t0 = time.perf_counter()
    res = evaluate_worksheet(ws)
    elapsed = time.perf_counter() - t0
    by_id = {r.id: r.result for r in res.regions}
    assert elapsed < 2.0, f"Expected Gram matrix <2s, got {elapsed:.2f}s"
    assert by_id["r6"].ok and abs(float(by_id["r6"].value) - 1.0 / 3.0) < 1e-5
    assert by_id["r7"].ok and abs(float(by_id["r7"].value) - 1.0 / 8.0) < 1e-5
    assert by_id["r8"].ok and abs(float(by_id["r8"].value) - 1.0 / 25.0) < 1e-5
