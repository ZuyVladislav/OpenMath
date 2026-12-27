"""Веха 6: регрессионный замок системных фиксов BLIND_105.

Покрывает:
- SolveBlock `Minimize(W, x, y)` с целевой функцией в `guesses` и цепными неравенствами `a < x < b`;
- деструктуризацию результата SolveBlock (`solve_func_name == "matrix"`);
- единицу `rev` (`turn` / `revolution`) и конверсию `rev / min` -> `rad / s`;
- чтение `<ml:id labels="VARIABLE" label-is-contextual="true">g</ml:id>` как константы `g_0` (при сохранении `labels="UNIT"` как грамма).
"""

from __future__ import annotations

import math
import zipfile

import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.models import Region, Worksheet


def test_solve_block_minimize_with_fn_in_guesses_chained_bounds_and_matrix_destructure() -> None:
    ws = Worksheet(
        regions=[
            Region(id="g_mod", kind="math", page=1, x=10, y=10, expression="G := 81 * GPa", operator="define"),
            Region(id="rho", kind="math", page=1, x=10, y=20, expression="rho := 7850 * kg / m**3", operator="define"),
            Region(id="tau_a", kind="math", page=1, x=10, y=30, expression="tau_all := 500 * MPa", operator="define"),
            Region(id="p_load", kind="math", page=1, x=10, y=40, expression="P := 123 * N", operator="define"),
            Region(id="d_req", kind="math", page=1, x=10, y=50, expression="dreq := 12.5 * mm", operator="define"),
            Region(
                id="sb",
                kind="solve",
                page=1,
                x=10,
                y=60,
                solve_mode="minimize",
                solve_func_name="matrix",
                solve_func_params=["[[dw]", "[Dm]", "[N]]"],
                targets=["W", "dw", "Dm", "N"],
                guesses={
                    "dw": "3 * mm",
                    "Dm": "10 * mm",
                    "N": "16",
                    "W(dw, Dm, N)": "(rho * pi**2 * dw**2 * Dm * N) / 4",
                },
                constraints=[
                    "(8 * P * Dm**3 * N) / (G * dw**4) >= dreq",
                    "((((4 * Dm / dw - 1) / (4 * Dm / dw - 4)) + 0.615 / (Dm / dw)) * 8 * P * Dm) / (pi * dw**3) < tau_all",
                    "1 * mm < dw < 5 * mm",
                    "6 * mm < Dm < 20 * mm",
                    "N > 10",
                ],
                objective="",
            ),
            Region(id="out_dw", kind="math", page=1, x=10, y=90, expression="dw", operator="eval", result_unit="mm"),
            Region(id="out_dm", kind="math", page=1, x=10, y=100, expression="Dm", operator="eval", result_unit="mm"),
            Region(id="out_n", kind="math", page=1, x=10, y=110, expression="N", operator="eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["sb"].result.ok, by_id["sb"].result
    assert float(by_id["out_dw"].result.value) == pytest.approx(2.1804, rel=1e-2)
    assert float(by_id["out_dm"].result.value) == pytest.approx(13.2488, rel=1e-2)
    assert float(by_id["out_n"].result.value) == pytest.approx(10.0, rel=1e-2)


def test_rev_unit_conversion_to_rad_per_sec() -> None:
    ws = Worksheet(
        regions=[
            Region(id="n1", kind="math", page=1, x=10, y=10, expression="N := 400 * rev / min", operator="define"),
            Region(id="e1", kind="math", page=1, x=10, y=20, expression="N", operator="eval", result_unit="rad/s"),
        ]
    )
    ev = evaluate_worksheet(ws)
    e1 = ev.regions[-1].result
    assert e1 is not None and e1.ok, e1
    assert float(e1.value) == pytest.approx(400.0 * 2.0 * math.pi / 60.0, rel=1e-4)


def test_mcdx_contextual_g_is_gravity_constant_while_unit_g_is_gram(tmp_path) -> None:
    xml = """<?xml version="1.0" encoding="utf-8"?>
<worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
           xmlns:ml="http://schemas.mathsoft.com/math50">
  <regions>
    <region region-id="1" top="10" left="10" actualWidth="120" actualHeight="24">
      <math>
        <ml:define>
          <ml:id labels="VARIABLE">v0</ml:id>
          <ml:apply><ml:scale/><ml:real>19.6133</ml:real><ml:apply><ml:div/><ml:id labels="UNIT">m</ml:id><ml:id labels="UNIT">s</ml:id></ml:apply></ml:apply>
        </ml:define>
      </math>
    </region>
    <region region-id="2" top="40" left="10" actualWidth="120" actualHeight="24">
      <math>
        <ml:define>
          <ml:id labels="VARIABLE">tmax</ml:id>
          <ml:apply><ml:div/><ml:id labels="VARIABLE">v0</ml:id><ml:id labels="VARIABLE" label-is-contextual="true">g</ml:id></ml:apply>
        </ml:define>
      </math>
    </region>
    <region region-id="3" top="70" left="10" actualWidth="120" actualHeight="24">
      <math><ml:eval><ml:id labels="VARIABLE">tmax</ml:id></ml:eval></math>
    </region>
    <region region-id="4" top="100" left="10" actualWidth="120" actualHeight="24">
      <math>
        <ml:define>
          <ml:id labels="VARIABLE">mass</ml:id>
          <ml:apply><ml:scale/><ml:real>500</ml:real><ml:id labels="UNIT">g</ml:id></ml:apply>
        </ml:define>
      </math>
    </region>
    <region region-id="5" top="130" left="10" actualWidth="120" actualHeight="24">
      <math><ml:eval><ml:id labels="VARIABLE">mass</ml:id></ml:eval></math>
    </region>
  </regions>
</worksheet>
"""
    p = tmp_path / "g_vs_gram.mcdx"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("mathcad/worksheet.xml", xml.encode("utf-8"))
    ws = read_mcdx(p)
    ev = evaluate_worksheet(ws)
    evals = [r for r in ev.regions if r.kind == "math" and r.operator == "eval"]
    assert evals[0].result.ok and float(evals[0].result.value) == pytest.approx(2.0, rel=1e-4)
    assert evals[1].result.ok and float(evals[1].result.value) == pytest.approx(0.5, rel=1e-4)  # 500 g = 0.5 kg
