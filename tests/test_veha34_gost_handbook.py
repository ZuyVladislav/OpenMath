"""Tests for extended GOST engineering handbooks (rolled steel, ESDP fits, M3..M64 threads, materials)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from openmath.engine.evaluator import evaluate_worksheet
from openmath.gost_handbook import compute_gost_fit, get_gost_handbook
from openmath.models import Region, Worksheet
from openmath.server import create_app


def _eval_expr(expr: str):
    ws = Worksheet(title="GOST Handbook Test", regions=[Region(id="r1", kind="math", expression=expr)])
    res = evaluate_worksheet(ws).regions[0].result
    assert res is not None and res.ok, f"Failed '{expr}': {res.error if res else 'no result'}"
    return res


def test_metric_threads_m3_to_m64_and_fine_pitch() -> None:
    r_m3 = _eval_expr('gost_thread("M3", "As")')
    assert abs(float(r_m3.value) - 5.03) < 0.02
    assert "mm" in (r_m3.unit or "")

    r_m64 = _eval_expr('gost_thread("M64", "P")')
    assert abs(float(r_m64.value) - 6.0) < 1e-6

    r_m64_as = _eval_expr('gost_thread("M64", "As")')
    assert abs(float(r_m64_as.value) - 2676.0) < 1.0

    r_fine = _eval_expr('gost_thread("М16×1,5", "As")')
    assert abs(float(r_fine.value) - 167.0) < 0.5
    r_fine_d1 = _eval_expr('gost_thread("M16x1.5", "d1")')
    assert abs(float(r_fine_d1.value) - 14.376) < 0.01


def test_materials_steel_aluminum_concrete_with_si_units() -> None:
    r_stainless = _eval_expr('gost_steel("12Х18Н10Т", "Ry")')
    assert abs(float(r_stainless.value) - 200.0) < 1e-6
    assert r_stainless.unit == "MPa"

    r_al = _eval_expr('gost_aluminum("Д16Т", "E")')
    assert abs(float(r_al.value) - 72.0) < 1e-6
    assert r_al.unit == "GPa"

    r_al_ru = _eval_expr('алюминий("АМг6", "rho")')
    assert abs(float(r_al_ru.value) - 2640.0) < 1e-6

    r_conc_rho = _eval_expr('sp_concrete("B25", "rho")')
    assert abs(float(r_conc_rho.value) - 2400.0) < 1e-6

    r_fit_alias = _eval_expr('gost_fit(50*mm, "H7", "g6", "S_max")')
    assert abs(float(r_fit_alias.value) - 50.0) < 1e-6


def test_gost_handbook_api_and_search() -> None:
    client = TestClient(create_app())

    resp = client.get("/api/gost/handbook")
    assert resp.status_code == 200
    data = resp.json()
    cat_ids = [c["id"] for c in data["categories"]]
    assert cat_ids == ["rolled", "fits", "threads", "materials"]

    # Search rolled I-beam
    r_rolled = client.get("/api/gost/handbook", params={"category": "rolled", "q": "двутавр 20"})
    assert r_rolled.status_code == 200
    assert any("Двутавр №20" in it["title"] for it in r_rolled.json()["items"])

    # Search ESDP fits with custom nominal diameter
    r_fits = client.get("/api/gost/handbook", params={"category": "fits", "nominal_mm": 80, "q": "H7/k6"})
    assert r_fits.status_code == 200
    fit_items = r_fits.json()["items"]
    assert len(fit_items) == 1
    assert "Ø80" in fit_items[0]["summary"]
    assert "80*mm" in fit_items[0]["snippet"]

    # Direct /api/gost/fit calculation
    r_fit = client.get("/api/gost/fit", params={"nominal_mm": 50, "hole": "H7", "shaft": "js6"})
    assert r_fit.status_code == 200
    fit_data = r_fit.json()
    assert fit_data["fit_type"] == "transition"
    assert fit_data["ES_um"] == 25.0
    assert fit_data["es_um"] == 8.0 and fit_data["ei_um"] == -8.0

    # Verify all returned snippets across all 4 categories evaluate cleanly with SI units
    for cat in ("rolled", "fits", "threads", "materials"):
        sample = get_gost_handbook(category=cat, nominal_mm=40.0, limit=4)["items"]
        assert sample
        for item in sample:
            res = _eval_expr(item["snippet"])
            assert res.ok and res.unit is not None

    # Direct compute_gost_fit sanity
    f_int = compute_gost_fit(50.0, "H7", "p6")
    assert f_int["fit_type"] == "interference"
    assert f_int["N_min_um"] > 0

    # Substitution LaTeX must escape underscores in function names and string args (zero KaTeX errors)
    ws_sub = Worksheet(
        title="Fit Sub",
        regions=[
            Region(id="d", kind="math", expression="d_nom := 50*mm"),
            Region(id="s", kind="math", expression='S_max := iso286_fit(d_nom, "H7", "g6", "S_max")', show_substitution=True),
        ],
    )
    ev_sub = evaluate_worksheet(ws_sub)
    sub_tex = ev_sub.regions[1].result.substitution_latex
    assert r"iso286\_fit" in sub_tex
    assert r"S\_max" in sub_tex
