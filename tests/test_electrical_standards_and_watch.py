"""Tests for PUE/GOST 31996 electrical engineering module, `openmath watch`, and CLI/API reference docs."""

from __future__ import annotations

import math
import os
import pathlib
import threading
import time
import zipfile

import pytest

from openmath import Sheet
from openmath.cli import main as cli_main
from openmath.standards.electrical import (
    elec_3ph_current,
    elec_voltage_drop,
    elec_voltage_drop_pct,
    gost_cable_ampacity,
    gost_cable_pick,
    rlc_impedance,
    rlc_resonance,
)
from openmath.units import get_ureg
from openmath.watcher import watch_worksheet

ROOT = pathlib.Path(__file__).resolve().parents[1]


class TestElectricalStandards:
    def test_3ph_current_and_voltage_drop(self) -> None:
        ureg = get_ureg()
        # 30 kW, 400 V, cos_phi=0.85 -> I = 30000 / (sqrt(3)*400*0.85) = 50.94 A
        i_load = elec_3ph_current(ureg.Quantity(30, "kW"), ureg.Quantity(400, "V"), 0.85)
        expected_i = 30000.0 / (math.sqrt(3.0) * 400.0 * 0.85)
        assert i_load.to("A").magnitude == pytest.approx(expected_i, rel=1e-5)

        # Pick copper cable in air for ~50.9 A -> 10 mm^2 (ampacity 63 A)
        s_pick = gost_cable_pick(i_load, "Cu", "air")
        assert s_pick.to("mm**2").magnitude == pytest.approx(10.0)
        assert gost_cable_ampacity(s_pick, "Cu", "air").to("A").magnitude == pytest.approx(63.0)
        assert gost_cable_ampacity(16, "Al", "ground").to("A").magnitude == pytest.approx(84.0)

        # Voltage drop over 60 m Cu 10 mm^2 (3-phase)
        du_v = elec_voltage_drop(i_load, ureg.Quantity(60, "m"), s_pick, "Cu", 3)
        expected_du = math.sqrt(3.0) * expected_i * 0.0175 * 60.0 / 10.0
        assert du_v.to("V").magnitude == pytest.approx(expected_du, rel=1e-5)

        du_pct = elec_voltage_drop_pct(i_load, ureg.Quantity(60, "m"), s_pick, "Cu", 3, ureg.Quantity(400, "V"))
        assert du_pct == pytest.approx(100.0 * expected_du / 400.0, rel=1e-5)
        assert du_pct < 5.0

    def test_rlc_impedance_and_resonance(self) -> None:
        ureg = get_ureg()
        # L = 10 mH, C = 10 uF -> f0 = 1 / (2*pi*sqrt(1e-2 * 1e-5)) = 503.292 Hz
        f0 = rlc_resonance(ureg.Quantity(10, "mH"), ureg.Quantity(10, "uF"))
        expected_f0 = 1.0 / (2.0 * math.pi * math.sqrt(10e-3 * 10e-6))
        assert f0.to("Hz").magnitude == pytest.approx(expected_f0, rel=1e-5)

        # At resonance, |Z| == R exactly
        z_res = rlc_impedance(ureg.Quantity(12, "ohm"), ureg.Quantity(10, "mH"), ureg.Quantity(10, "uF"), f0)
        assert z_res.to("ohm").magnitude == pytest.approx(12.0, rel=1e-4)

        # Off-resonance RL circuit (C=0): R=30 ohm, XL=40 ohm -> |Z|=50 ohm
        l_val = 40.0 / (2.0 * math.pi * 50.0)
        z_rl = rlc_impedance(30.0, l_val, 0.0, 50.0)
        assert z_rl.to("ohm").magnitude == pytest.approx(50.0, rel=1e-5)

    def test_electrical_functions_inside_worksheet_formulas(self) -> None:
        s = (
            Sheet("Расчет кабельной линии 0.4 кВ")
            .define("P_load := 45 kW")
            .define("U_l := 400 V")
            .define("L_cab := 80 m")
            .define_eval("I_3ph := elec_3ph_current(P_load, U_l, 0.85)", unit="A")
            .define_eval("S_cab := gost_cable_pick(I_3ph, 'Cu', 'air')", unit="mm^2")
            .define_eval("dU_pct := elec_voltage_drop_pct(I_3ph, L_cab, S_cab, 'Cu', 3, U_l)")
            .define_eval("f_res := rlc_resonance(10 mH, 10 uF)", unit="Hz")
            .evaluate()
        )
        assert s["I_3ph"] == pytest.approx(76.41, rel=1e-2)
        assert s["S_cab"] == pytest.approx(16.0)
        assert 0.5 < s["dU_pct"] < 5.0
        assert s["f_res"] == pytest.approx(503.29, rel=1e-3)
        assert s.lint(strict=True).ok


class TestWatchAutoRebuild:
    def test_cli_watch_once_exports_multiple_targets(self, tmp_path: pathlib.Path) -> None:
        sheet_file = tmp_path / "line.omath.json"
        (
            Sheet("Watch test")
            .define("a := 3 m")
            .define("b := 4 m")
            .define_eval("c := sqrt(a^2 + b^2)", unit="m")
            .to_json(sheet_file)
        )
        out_html = tmp_path / "out.html"
        out_xlsx = tmp_path / "out.xlsx"
        out_pdf = tmp_path / "out.pdf"

        rc = cli_main(
            [
                "watch",
                str(sheet_file),
                "--to",
                str(out_html),
                "--to",
                str(out_xlsx),
                "--to",
                str(out_pdf),
                "--lint",
                "--strict",
                "--once",
            ]
        )
        assert rc == 0
        assert out_html.is_file() and "<math" in out_html.read_text(encoding="utf-8")
        assert out_xlsx.is_file() and zipfile.is_zipfile(out_xlsx)
        assert out_pdf.is_file() and out_pdf.read_bytes().startswith(b"%PDF")

    def test_watch_detects_live_file_modification(self, tmp_path: pathlib.Path) -> None:
        sheet_file = tmp_path / "live.omath.json"
        out_md = tmp_path / "live.md"

        def _write_val(val: float) -> None:
            tmp_file = tmp_path / f"live_{val}.tmp"
            (
                Sheet("Live watch")
                .define(f"x := {val} m")
                .define_eval("y := 2 * x", unit="m")
                .to_json(tmp_file)
            )
            os.replace(tmp_file, sheet_file)

        _write_val(5.0)

        def _mutate() -> None:
            time.sleep(0.12)
            _write_val(12.5)

        t = threading.Thread(target=_mutate, daemon=True)
        t.start()
        events = watch_worksheet(
            sheet_file,
            [out_md],
            interval=0.06,
            max_iterations=8,
            quiet=True,
        )
        t.join(timeout=2.0)

        assert len(events) >= 2
        assert all(ev["ok"] for ev in events)
        assert "25" in out_md.read_text(encoding="utf-8")


def test_cli_and_api_reference_doc_complete() -> None:
    doc = (ROOT / "docs" / "CLI_AND_API_REFERENCE.md").read_text(encoding="utf-8")
    for token in (
        "openmath serve",
        "openmath batch",
        "openmath convert",
        "openmath lint",
        "openmath diff",
        "openmath sign",
        "openmath verify",
        "openmath new",
        "openmath watch",
        "openmath plugins",
        "openmath cad stl",
        "openmath cad table",
        "/api/export/xlsx",
        "/api/cad/stl",
        "/api/cad/table",
        "math_export",
    ):
        assert token in doc, f"Missing '{token}' in docs/CLI_AND_API_REFERENCE.md"
