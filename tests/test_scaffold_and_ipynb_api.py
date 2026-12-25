"""Tests for scaffold wizard REST endpoints, Jupyter .ipynb import API, and live FEM truss example."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from openmath.engine.evaluator import evaluate_worksheet
from openmath.linter import lint_worksheet
from openmath.models import Worksheet
from openmath.server import create_app


def test_scaffold_templates_and_create_api():
    client = TestClient(create_app())

    res_list = client.get("/api/scaffold/templates")
    assert res_list.status_code == 200
    tpls = res_list.json()
    names = {t["name"] for t in tpls}
    assert {"gost-report", "sopromat-beam", "cad-part", "batch-study"}.issubset(names)

    res_create = client.post(
        "/api/scaffold/create",
        json={
            "template": "gost-report",
            "title": "Проверка рамы ГОСТ",
            "author": "Инженер",
            "organization": "КБ Расчет",
            "document_code": "КМ-18-01",
        },
    )
    assert res_create.status_code == 200
    ws_data = res_create.json()
    assert ws_data["title"] == "Проверка рамы ГОСТ"
    assert ws_data["page_settings"]["gost_stamp"]["document_code"] == "КМ-18-01"
    assert len(ws_data["regions"]) >= 5
    # All math regions evaluated without errors
    math_errs = [
        r for r in ws_data["regions"] if r["kind"] == "math" and r.get("result") and not r["result"]["ok"]
    ]
    assert math_errs == []

    res_blank = client.post("/api/scaffold/create", json={"template": "blank", "title": "Чистый лист"})
    assert res_blank.status_code == 200
    assert res_blank.json()["title"] == "Чистый лист"


def test_import_ipynb_rest_endpoint():
    client = TestClient(create_app())
    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {},
        "cells": [
            {"cell_type": "markdown", "metadata": {}, "source": ["# Расчёт из Jupyter\n"]},
            {
                "cell_type": "code",
                "execution_count": 1,
                "metadata": {},
                "outputs": [],
                "source": ["F = 24  # [kN]\n", "A = 120  # [mm^2]\n", "sigma = F / A\n"],
            },
        ],
    }
    raw = json.dumps(nb, ensure_ascii=False).encode("utf-8")
    res = client.post(
        "/api/import/ipynb",
        files={"file": ("demo_calc.ipynb", raw, "application/x-ipynb+json")},
    )
    assert res.status_code == 200
    ws = Worksheet.model_validate(res.json())
    assert len(ws.regions) >= 3
    sig_reg = next((r for r in ws.regions if "sigma" in (r.expression or "")), None)
    assert sig_reg is not None and sig_reg.result is not None and sig_reg.result.ok


def test_fem_truss_2d_bridge_example_has_live_truss2d_plot_and_strict_lint_clean():
    ex_path = Path(__file__).resolve().parent.parent / "examples" / "fem_truss_2d_bridge.omath.json"
    ws = evaluate_worksheet(Worksheet.from_json(ex_path.read_text(encoding="utf-8")))
    truss_plot = next((r for r in ws.regions if r.id == "r_plot_truss"), None)
    assert truss_plot is not None
    assert truss_plot.plot_type == "truss2d"
    assert truss_plot.result is not None and truss_plot.result.ok
    svg = truss_plot.result.plot_svg or ""
    assert 'data-truss-bar="12"' in svg  # all 13 steel truss bars rendered
    assert 'data-truss-node="7"' in svg  # all 8 truss nodes rendered
    assert truss_plot.result.plot_grid is not None
    assert len(truss_plot.result.plot_grid["elements"]) == 13

    report = lint_worksheet(ws, strict=True)
    assert report.error_count == 0
    assert report.warning_count == 0
