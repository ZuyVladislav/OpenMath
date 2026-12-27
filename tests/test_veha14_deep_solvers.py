"""Веха 14: глубокие инженерные решатели.

Проверяются:
1. Нелинейный упруго-пластический 2D МКЭ (J2 фон Мизеса, билинейное изотропное упрочнение,
   Ньютон-Рафсон + точное возвратное отображение Simo & Taylor).
2. Жёсткие системы ОДУ (`Radau` / `BDF`) с настраиваемыми `rtol`/`atol`:
   классическая система Робертсона и осциллятор Ван дер Поля (mu = 1000).
3. Solve-blocks с нелинейными ограничениями и физическими единицами Pint (`Find` / `Minimize`).
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.fem_plate_2d import make_fem_plate_2d_builtins
from openmath.engine.ode_signals_pro import ode_solve_ivp
from openmath.models import Region, Worksheet
from openmath.sdk import Sheet
from openmath.units import get_ureg


def test_elastoplastic_fem_elastic_regime_matches_linear():
    ureg = get_ureg()
    b = make_fem_plate_2d_builtins(origin=0)
    mesh = b["fem_rect_mesh"](200 * ureg.mm, 50 * ureg.mm, 6, 2)
    nd = b["fem_mesh_nodes"](mesh)
    el = b["fem_mesh_elements"](mesh)
    supports = [["left", 1, 0], [0, 1, 1]]
    # Нагрузка 50 кН на сечение 50 x 10 = 500 мм2 -> sigma = 100 МПа < sigma_y = 250 МПа
    loads = [["right", 50 * ureg.kN, 0 * ureg.kN]]

    lin = b["fem_plane_stress"](nd, el, 210 * ureg.GPa, 0.3, 10 * ureg.mm, supports, loads)
    nl = b["fem_plane_stress_nl"](
        nd, el, 210 * ureg.GPa, 0.3, 10 * ureg.mm, supports, loads, sigma_y=250 * ureg.MPa, H_hard=5 * ureg.GPa, n_steps=5
    )

    assert nl["converged"] is True
    assert nl["yielded_elements"] == 0
    assert nl["max_eq_plastic_strain"] == 0.0
    assert nl["u_max"] == pytest.approx(lin["u_max"], rel=1e-5)
    assert nl["vm_max"] == pytest.approx(lin["vm_max"], rel=1e-5)


def test_elastoplastic_fem_uniaxial_bilinear_hardening_analytical():
    """Одноосное растяжение пластины за пределом текучести с билинейным упрочнением H."""
    s = (
        Sheet("VEHA14_EP_UNIAX")
        .define("E := 210 GPa")
        .define("sy := 250 MPa")
        .define("H := 21 GPa")
        .define("L := 200 mm")
        .define("W := 50 mm")
        .define("t := 10 mm")
        .define("F_ax := 175 kN")  # sigma = 175e3 / 500 = 350 MPa (> 250 MPa)
        .define_eval("msh := fem_rect_mesh(L, W, 6, 2)")
        .define_eval("nd := fem_mesh_nodes(msh)")
        .define_eval("el := fem_mesh_elements(msh)")
        .define_eval(
            "nl := fem_plane_stress_nl(nd, el, E, 0.3, t, [['left', 1, 0], [0, 1, 1]], [['right', F_ax, 0 kN]], sy, H, 10)"
        )
        .define_eval("umax := fem_plate_max_disp(nl)", unit="mm")
        .define_eval("vmmax := fem_plate_max_vm(nl)", unit="MPa")
        .define_eval("epmax := fem_plate_max_pstrain(nl)")
    )
    s.evaluate()

    # Аналитическое решение: sigma_xx = 350 МПа, ep = (350 - 250)/21000
    sig_ax = 350.0  # MPa
    ep_exp = (sig_ax - 250.0) / 21000.0
    eps_x_exp = sig_ax / 210000.0 + ep_exp
    u_x_exp = eps_x_exp * 200.0  # mm
    # Поперечная деформация в упруго-пластическом одноосном растяжении: eps_y = -0.3 * sig/E - 0.5 * ep
    u_y_exp = (-0.3 * sig_ax / 210000.0 - 0.5 * ep_exp) * 50.0
    u_res_exp = math.hypot(u_x_exp, u_y_exp)

    assert float(s["vmmax"]) == pytest.approx(sig_ax, rel=5e-3)
    assert float(s["epmax"]) == pytest.approx(ep_exp, rel=5e-3)
    assert float(s["umax"]) == pytest.approx(u_res_exp, rel=1e-2)


def test_elastoplastic_fem_plate_hole_stress_redistribution():
    """Пластина с отверстием (Кирш): упруго-пластический расчёт снижает концентрацию напряжений."""
    ureg = get_ureg()
    b = make_fem_plate_2d_builtins(origin=0)
    mesh = b["fem_plate_hole_mesh"](60 * ureg.mm, 60 * ureg.mm, 12 * ureg.mm, 6, 12)
    nd = b["fem_mesh_nodes"](mesh)
    el = b["fem_mesh_elements"](mesh)
    supports = [["left", "roller_x"], ["bottom", "roller_y"]]
    loads = [["right", 80 * ureg.kN, 0 * ureg.kN]]

    lin = b["fem_plane_stress"](nd, el, 210 * ureg.GPa, 0.3, 10 * ureg.mm, supports, loads)
    nl = b["fem_plane_stress_nl"](
        nd, el, 210 * ureg.GPa, 0.3, 10 * ureg.mm, supports, loads, sigma_y=220 * ureg.MPa, H_hard=5 * ureg.GPa, n_steps=12
    )

    assert nl["converged"] is True
    assert nl["yielded_elements"] > 0
    assert nl["max_eq_plastic_strain"] > 0.0
    assert lin["vm_max"] > 220.0
    assert nl["vm_max"] < lin["vm_max"]
    assert len(nl["load_history"]) == 12
    # Монотонный рост максимального перемещения с фактором нагрузки
    u_hist = [h["u_max_mm"] for h in nl["load_history"]]
    assert all(u_hist[i] <= u_hist[i + 1] + 1e-9 for i in range(len(u_hist) - 1))


def test_stiff_ode_robertson_and_van_der_pol():
    # 1. Классическая жёсткая система Робертсона (stiffness ratio ~ 1e9)
    def robertson(_t, y):
        y1, y2, y3 = y
        return np.array(
            [
                -0.04 * y1 + 1.0e4 * y2 * y3,
                0.04 * y1 - 1.0e4 * y2 * y3 - 3.0e7 * y2 * y2,
                3.0e7 * y2 * y2,
            ]
        )

    res_radau = ode_solve_ivp(robertson, [1.0, 0.0, 0.0], 0.0, 1000.0, method="Radau", n_points=50, rtol=1e-7, atol=1e-11)
    assert res_radau.shape == (50, 4)
    assert np.all(np.isfinite(res_radau))
    # Закон сохранения суммы концентраций y1 + y2 + y3 == 1
    sums = np.sum(res_radau[:, 1:], axis=1)
    assert np.max(np.abs(sums - 1.0)) < 1e-6

    # 2. Жёсткий осциллятор Ван дер Поля (mu = 1000)
    mu = 1000.0

    def vdp(_t, y):
        return np.array([y[1], mu * (1.0 - y[0] ** 2) * y[1] - y[0]])

    v_radau = ode_solve_ivp(vdp, [2.0, 0.0], 0.0, 50.0, method="Radau", n_points=40, rtol=1e-6, atol=1e-9)
    v_bdf = ode_solve_ivp(vdp, [2.0, 0.0], 0.0, 50.0, method="BDF", n_points=40, rtol=1e-6, atol=1e-9)
    assert np.all(np.isfinite(v_radau))
    assert np.all(np.isfinite(v_bdf))
    assert float(v_radau[-1, 1]) == pytest.approx(float(v_bdf[-1, 1]), rel=5e-3, abs=1e-2)


def test_nonlinear_solve_blocks_with_units():
    # Оптимизация цилиндрического бака: минимум площади поверхности при V = 1 м^3
    ws_opt = Worksheet(
        title="VEHA14_OPT_TANK",
        regions=[
            Region(id="r1", kind="math", x=10, y=10, expression="V_req := 1 m^3"),
            Region(
                id="r2",
                kind="solve",
                x=10,
                y=40,
                guesses={"r": "0.8 m", "h": "1.0 m"},
                constraints=["pi * r^2 * h = V_req", "r >= 0.2 m", "h >= 0.2 m"],
                solve_mode="minimize",
                objective="2 * pi * r^2 + 2 * pi * r * h",
                targets=["r", "h"],
                target_units={"r": "m", "h": "m"},
            ),
        ],
    )
    res_opt = evaluate_worksheet(ws_opt)
    sb_opt = next(r for r in res_opt.regions if r.id == "r2")
    assert sb_opt.result is not None and sb_opt.result.ok, sb_opt.result.error if sb_opt.result else "no result"
    r_exp = (1.0 / (2.0 * math.pi)) ** (1.0 / 3.0)
    h_exp = 2.0 * r_exp
    assert float(sb_opt.result.value["r"]["value"]) == pytest.approx(r_exp, rel=1e-3)
    assert float(sb_opt.result.value["h"]["value"]) == pytest.approx(h_exp, rel=1e-3)

    # Нелинейная система (окружность + sin) через Find
    ws_find = Worksheet(
        title="VEHA14_NL_FIND",
        regions=[
            Region(
                id="r1",
                kind="solve",
                x=10,
                y=10,
                guesses={"x": "0.7", "y": "0.7"},
                constraints=["x^2 + y^2 = 1", "y = sin(x)"],
                solve_mode="find",
                targets=["x", "y"],
            )
        ],
    )
    res_find = evaluate_worksheet(ws_find)
    sb_find = res_find.regions[0]
    assert sb_find.result is not None and sb_find.result.ok, sb_find.result.error if sb_find.result else "no result"
    x_v = float(sb_find.result.value["x"]["value"])
    y_v = float(sb_find.result.value["y"]["value"])
    assert x_v ** 2 + y_v ** 2 == pytest.approx(1.0, abs=1e-3)
    assert y_v == pytest.approx(math.sin(x_v), abs=1e-3)
