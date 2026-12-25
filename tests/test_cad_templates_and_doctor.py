"""Tests for GOST CAD templates, `openmath cad doctor`, KOMPAS-3D recursive .a3d subassemblies, and Windows portable script."""

from __future__ import annotations

import json
import math
import pathlib
import zipfile
from typing import Any

import pytest

from openmath.cad import (
    TEMPLATE_CATALOG,
    CadBridgeError,
    CadParameter,
    FreeCADBridge,
    Kompas3DBridge,
    format_cad_doctor_text,
    generate_cad_template,
    list_cad_templates,
    run_cad_doctor,
)
from openmath.cli import main as cli_main

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Fake recursive KOMPAS-3D assembly COM fixtures (API 7 & API 5)
# ---------------------------------------------------------------------------


class _FakeVar7:
    def __init__(self, name: str, value: float, note: str = "", external: bool = True):
        self.Name = name
        self.Value = float(value)
        self.Expression = f"{float(value):g}"
        self.Note = note
        self.External = external


class _FakePart7:
    def __init__(self, name: str, variables: list[_FakeVar7], subparts: list["_FakePart7"] | None = None):
        self.Name = name
        self._variables = variables
        self.Parts = list(subparts or [])
        self.rebuilt_count = 0

    def Variables(self, external_only: bool) -> list[_FakeVar7]:
        return [v for v in self._variables if (not external_only or v.External)]

    def RebuildModel(self, _force: bool = True) -> bool:
        self.rebuilt_count += 1
        return True


class _FakeDoc7:
    def __init__(self, top_part: _FakePart7):
        self.TopPart = top_part
        self.saved = 0
        self.closed = 0

    def Save(self) -> bool:
        self.saved += 1
        return True

    def Close(self, _mode: int = 0) -> bool:
        self.closed += 1
        return True


class _FakeApp7:
    def __init__(self, top_part: _FakePart7):
        self._top_part = top_part
        self.Documents = self
        self.last_doc: _FakeDoc7 | None = None

    def Open(self, _path: str, _visible: bool = False, _read_only: bool = False) -> _FakeDoc7:
        self.last_doc = _FakeDoc7(self._top_part)
        return self.last_doc


class _FakeVar5:
    def __init__(self, name: str, value: float, note: str = "", external: bool = True):
        self.name = name
        self.value = float(value)
        self.expression = f"{float(value):g}"
        self.note = note
        self.external = external


class _FakeVarCol5:
    def __init__(self, items: list[_FakeVar5]):
        self._items = items

    def refresh(self) -> None:
        pass

    def GetCount(self) -> int:
        return len(self._items)

    def GetByIndex(self, idx: int) -> _FakeVar5:
        return self._items[idx]


class _FakePart5:
    def __init__(self, name: str, items: list[_FakeVar5]):
        self.name = name
        self._col = _FakeVarCol5(items)
        self.rebuilt = 0

    def VariableCollection(self) -> _FakeVarCol5:
        return self._col

    def RebuildModel(self) -> bool:
        self.rebuilt += 1
        return True


class _FakeDoc5:
    def __init__(self, top: _FakePart5, subparts: list[_FakePart5]):
        self._top = top
        self._subparts = subparts
        self.rebuilt = 0
        self.saved = 0

    def Open(self, _path: str, _read_only: bool = False) -> bool:
        return True

    def GetPart(self, part_type: int) -> _FakePart5 | None:
        if part_type == -1:
            return self._top
        if 0 <= part_type < len(self._subparts):
            return self._subparts[part_type]
        return None

    def RebuildDocument(self) -> bool:
        self.rebuilt += 1
        return True

    def Save(self) -> bool:
        self.saved += 1
        return True

    def close(self) -> None:
        pass


class _FakeApp5:
    def __init__(self, doc: _FakeDoc5):
        self._doc = doc

    def Document3D(self) -> _FakeDoc5:
        return self._doc


# ---------------------------------------------------------------------------
# 1. GOST Parametric 3D CAD Templates Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["shaft", "ibeam", "flange", "plate"])
def test_generate_all_gost_fcstd_templates_roundtrip(kind: str, tmp_path: pathlib.Path) -> None:
    out_file = tmp_path / f"{kind}.FCStd"
    info = generate_cad_template(kind, out_file, container="both", emit_macro=True)

    assert info["kind"] == kind
    assert out_file.is_file()
    assert info["macro_path"] and pathlib.Path(info["macro_path"]).is_file()
    assert info["parameter_count"] == len(TEMPLATE_CATALOG[kind].parameters)

    # Verify archive contains both Spreadsheet::Sheet and App::VarSet
    with zipfile.ZipFile(out_file, "r") as zf:
        xml_txt = zf.read("Document.xml").decode("utf-8")
        assert 'type="Spreadsheet::Sheet"' in xml_txt
        assert 'type="App::VarSet"' in xml_txt

    # Read back through headless FreeCADBridge
    bridge = FreeCADBridge(mode="archive")
    read_params = bridge.read_variables(out_file)
    expected_names = {p.name for p in TEMPLATE_CATALOG[kind].parameters}
    assert {p.name for p in read_params} == expected_names


def test_template_overrides_pint_conversion_and_cli(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    # List templates via CLI
    assert cli_main(["cad", "template", "--list"]) == 0
    catalog = json.loads(capsys.readouterr().out)
    assert {item["kind"] for item in catalog} == {"shaft", "ibeam", "flange", "plate"}
    assert len(list_cad_templates()) == 4

    # Generate shaft template with unit-converted override (0.05 m -> 50 mm) via CLI
    out_fcstd = tmp_path / "custom_shaft.FCStd"
    rc = cli_main(
        [
            "cad",
            "template",
            "shaft",
            "-o",
            str(out_fcstd),
            "--set",
            "d_shaft=0.05 m,L_total=420",
            "--emit-macro",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["kind"] == "shaft"
    assert out_fcstd.is_file()
    assert pathlib.Path(payload["macro_path"]).is_file()

    by_name = {p.name: p for p in FreeCADBridge(mode="archive").read_variables(out_fcstd)}
    assert math.isclose(by_name["d_shaft"].value, 50.0, rel_tol=1e-9)
    assert by_name["d_shaft"].unit == "mm"
    assert math.isclose(by_name["L_total"].value, 420.0, rel_tol=1e-9)

    # JSON manifest output works as well
    out_json = tmp_path / "flange.cad.json"
    info_json = generate_cad_template("flange", out_json, overrides={"DN": (150, "mm")})
    assert info_json["format"] == "json"
    assert out_json.is_file()

    with pytest.raises(CadBridgeError):
        generate_cad_template("unknown_part", tmp_path / "bad.FCStd")


# ---------------------------------------------------------------------------
# 2. CAD Doctor Tests
# ---------------------------------------------------------------------------


def test_cad_doctor_api_and_cli(capsys: pytest.CaptureFixture[str]) -> None:
    report = run_cad_doctor()
    assert report["status"] == "ready"
    assert report["pint"]["ok"] is True
    assert report["lxml"]["available"] is True
    assert report["freecad"]["archive_engine_available"] is True
    assert "kompas3d" in report
    assert "pywin32" in report

    text = format_cad_doctor_text(report)
    assert "OpenMath CAD Doctor [READY]" in text
    assert "Headless .FCStd : OK" in text

    assert cli_main(["cad", "doctor", "--json"]) == 0
    cli_json = json.loads(capsys.readouterr().out)
    assert cli_json["status"] == "ready"
    assert cli_json["pint"]["ok"] is True

    assert cli_main(["cad", "doctor"]) == 0
    cli_text = capsys.readouterr().out
    assert "OpenMath CAD Doctor" in cli_text


# ---------------------------------------------------------------------------
# 3. KOMPAS-3D Recursive Subassembly (.a3d) Tests (API 7 & API 5)
# ---------------------------------------------------------------------------


def test_kompas3d_recursive_subassembly_api7(tmp_path: pathlib.Path) -> None:
    asm_path = tmp_path / "reducer.a3d"
    asm_path.write_bytes(b"mock-a3d")

    shaft_var = _FakeVar7("d_shaft", 38.0, "Диаметр вала [мм]")
    gear_var = _FakeVar7("m_mod", 3.0, "Модуль зуба [мм]")
    housing_var = _FakeVar7("center_dist", 160.0, "Межосевое расстояние [мм]")

    shaft_part = _FakePart7("Shaft", [shaft_var])
    gear_sub = _FakePart7("GearUnit", [gear_var], subparts=[shaft_part])
    top_asm = _FakePart7("Reducer", [housing_var], subparts=[gear_sub])
    app7 = _FakeApp7(top_asm)

    bridge = Kompas3DBridge(
        com_client_factory=lambda prog_id: app7 if prog_id == "Kompas.Application.7" else None,
        api_version="7",
        recursive=True,
    )

    vars_read = {p.name: p for p in bridge.read_variables(asm_path)}
    assert set(vars_read.keys()) == {"center_dist", "GearUnit.m_mod", "GearUnit/Shaft.d_shaft"}
    assert math.isclose(vars_read["GearUnit/Shaft.d_shaft"].value, 38.0)
    assert vars_read["GearUnit/Shaft.d_shaft"].unit == "mm"

    # Non-recursive override returns only TopPart variables
    top_only = bridge.read_variables(asm_path, recursive=False)
    assert [p.name for p in top_only] == ["center_dist"]

    # Update top assembly + deeply nested subpart variable with m -> mm conversion
    report = bridge.write_variables(
        asm_path,
        [
            CadParameter(name="center_dist", value=0.18, unit="m"),
            CadParameter(name="GearUnit/Shaft.d_shaft", value=0.045, unit="m"),
            CadParameter(name="GearUnit.m_mod", value=4.0, unit="mm"),
        ],
        rebuild=True,
        save=True,
    )
    assert report.updated == ["center_dist", "GearUnit/Shaft.d_shaft", "GearUnit.m_mod"]
    assert report.rebuilt is True
    assert report.saved is True
    assert math.isclose(housing_var.Value, 180.0, rel_tol=1e-9)
    assert math.isclose(shaft_var.Value, 45.0, rel_tol=1e-9)
    assert math.isclose(gear_var.Value, 4.0, rel_tol=1e-9)
    assert shaft_part.rebuilt_count == 1
    assert gear_sub.rebuilt_count == 1
    assert top_asm.rebuilt_count == 1


def test_kompas3d_recursive_subassembly_api5(tmp_path: pathlib.Path) -> None:
    asm_path = tmp_path / "coupling.a3d"
    asm_path.write_bytes(b"mock-a3d")

    v_top = _FakeVar5("L_asm", 200.0, "Длина сборки [мм]")
    v_sub = _FakeVar5("d_hub", 42.0, "Диаметр ступицы [мм]")

    top = _FakePart5("Coupling", [v_top])
    hub = _FakePart5("Hub", [v_sub])
    doc5 = _FakeDoc5(top, [hub])
    app5 = _FakeApp5(doc5)

    bridge = Kompas3DBridge(
        com_client_factory=lambda prog_id: app5 if prog_id == "Kompas.Application.5" else (_ for _ in ()).throw(RuntimeError("no api7")),
        api_version="auto",
        recursive=True,
    )

    vars_read = {p.name: p for p in bridge.read_variables(asm_path)}
    assert set(vars_read.keys()) == {"L_asm", "Hub.d_hub"}

    report = bridge.write_variables(
        asm_path,
        {"L_asm": (0.25, "m"), "Hub.d_hub": (50.0, "mm")},
        rebuild=True,
        save=True,
    )
    assert report.mode == "com-api-5"
    assert report.updated == ["L_asm", "Hub.d_hub"]
    assert math.isclose(v_top.value, 250.0, rel_tol=1e-9)
    assert math.isclose(v_sub.value, 50.0, rel_tol=1e-9)
    assert hub.rebuilt == 1
    assert top.rebuilt == 1
    assert doc5.rebuilt == 1


# ---------------------------------------------------------------------------
# 4. Windows Portable Packaging Script Hygiene Check
# ---------------------------------------------------------------------------


def test_windows_portable_script_is_parameterized_and_clean() -> None:
    script = REPO_ROOT / "packaging" / "windows" / "build_windows_portable.ps1"
    assert script.is_file()
    txt = script.read_text(encoding="utf-8")
    assert "[string]$RepoRoot" in txt
    assert "[string]$OutDir" in txt
    assert "[string]$CacheDir" in txt
    assert "OpenMath-Windows-x64.zip" in txt
    assert "SHA256SUMS.txt" in txt
    # No hardcoded user/drive paths
    assert "C:\\Users" not in txt
    assert "F:\\OpenMath" not in txt
