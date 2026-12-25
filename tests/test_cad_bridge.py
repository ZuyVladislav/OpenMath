"""Unit and integration tests for OpenMath bidirectional CAD bridges (KOMPAS-3D, FreeCAD, JSON, CLI)."""

from __future__ import annotations

import ast
import json
import math
import pathlib
import zipfile
from typing import Any

import pytest

from openmath.batch import load_template
from openmath.cad import (
    CadDocumentError,
    CadParameter,
    CadUnavailableError,
    CadUnitConversionError,
    FreeCADBridge,
    JsonManifestBridge,
    Kompas3DBridge,
    Win32KompasAdapter,
    convert_parameter_for_cad,
    create_fcstd_template,
    detect_cad_bridge,
    export_worksheet_to_cad,
    extract_unit_from_comment,
    extract_worksheet_cad_parameters,
    generate_recompute_macro,
    import_cad_to_worksheet,
    is_angle_unit,
    is_length_unit,
    normalize_cad_parameters,
)
from openmath.cli import main as cli_main
from openmath.models import Region, Worksheet

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SHAFT_EXAMPLE = REPO_ROOT / "examples" / "shaft_machine_design.omath.json"


# ---------------------------------------------------------------------------
# Fake KOMPAS-3D COM objects (API 7 and API 5) for 100% deterministic CI tests
# ---------------------------------------------------------------------------


class _FakeKompasVar7:
    def __init__(self, name: str, value: float, expression: str = "", note: str = "", external: bool = True):
        self.Name = name
        self.Value = float(value)
        self.Expression = expression or f"{float(value):g}"
        self.Note = note
        self.External = external


class _FakeKompasPart7:
    def __init__(self, variables: list[_FakeKompasVar7]):
        self._variables = variables
        self.rebuilt_count = 0

    def Variables(self, external_only: bool) -> list[_FakeKompasVar7]:
        if external_only:
            return [v for v in self._variables if v.External]
        return list(self._variables)

    def Variable(self, external_only: bool, name: str) -> _FakeKompasVar7 | None:
        for v in self.Variables(external_only):
            if v.Name == name:
                return v
        return None

    def RebuildModel(self, _force: bool = True) -> bool:
        self.rebuilt_count += 1
        return True


class _FakeKompasDoc7:
    def __init__(self, path: str, part: _FakeKompasPart7):
        self.PathName = path
        self.TopPart = part
        self.saved_count = 0
        self.closed_count = 0

    def RebuildDocument(self) -> bool:
        return self.TopPart.RebuildModel(True)

    def Save(self) -> bool:
        self.saved_count += 1
        return True

    def Close(self, _mode: int = 0) -> bool:
        self.closed_count += 1
        return True


class _FakeKompasApp7:
    def __init__(self, parts_by_path: dict[str, _FakeKompasPart7]):
        self._parts = parts_by_path
        self.opened_docs: list[_FakeKompasDoc7] = []
        self.Documents = self

    def Open(self, path: str, visible: bool = False, read_only: bool = False) -> _FakeKompasDoc7:
        part = self._parts[str(pathlib.Path(path).resolve())]
        doc = _FakeKompasDoc7(path, part)
        self.opened_docs.append(doc)
        return doc


class _FakeKompasVar5:
    def __init__(self, name: str, value: float, expression: str = "", note: str = "", external: bool = True):
        self.name = name
        self.value = float(value)
        self.expression = expression or f"{float(value):g}"
        self.note = note
        self.external = external


class _FakeKompasVarCollection5:
    def __init__(self, items: list[_FakeKompasVar5]):
        self._items = items
        self.refreshed = 0

    def refresh(self) -> None:
        self.refreshed += 1

    def GetCount(self) -> int:
        return len(self._items)

    def GetByIndex(self, idx: int) -> _FakeKompasVar5:
        return self._items[idx]

    def GetByName(self, name: str, external: bool, _in_name: bool) -> _FakeKompasVar5 | None:
        for item in self._items:
            if item.name == name and (not external or item.external):
                return item
        return None


class _FakeKompasPart5:
    def __init__(self, items: list[_FakeKompasVar5]):
        self._col = _FakeKompasVarCollection5(items)
        self.rebuilt = 0

    def VariableCollection(self) -> _FakeKompasVarCollection5:
        return self._col

    def RebuildModel(self) -> bool:
        self.rebuilt += 1
        return True


class _FakeKompasDoc5:
    def __init__(self, parts_by_path: dict[str, _FakeKompasPart5]):
        self._parts = parts_by_path
        self._current: _FakeKompasPart5 | None = None
        self.rebuilt = 0
        self.saved = 0
        self.closed = 0

    def Open(self, path: str, _read_only: bool = False) -> bool:
        key = str(pathlib.Path(path).resolve())
        if key not in self._parts:
            return False
        self._current = self._parts[key]
        return True

    def GetPart(self, part_type: int) -> _FakeKompasPart5 | None:
        assert part_type == -1
        return self._current

    def RebuildDocument(self) -> bool:
        self.rebuilt += 1
        return True

    def Save(self) -> bool:
        self.saved += 1
        return True

    def close(self) -> None:
        self.closed += 1


class _FakeKompasApp5:
    def __init__(self, parts_by_path: dict[str, _FakeKompasPart5]):
        self._parts = parts_by_path
        self.docs: list[_FakeKompasDoc5] = []

    def Document3D(self) -> _FakeKompasDoc5:
        doc = _FakeKompasDoc5(self._parts)
        self.docs.append(doc)
        return doc


# ---------------------------------------------------------------------------
# Fake Native FreeCAD Python API objects
# ---------------------------------------------------------------------------


class _FakeFreeCADSheet:
    TypeId = "Spreadsheet::Sheet"

    def __init__(self, cells: dict[str, str], aliases: dict[str, str]):
        self._cells = dict(cells)
        self.aliases = dict(aliases)

    def getCellFromAlias(self, alias: str) -> str | None:
        return self.aliases.get(alias)

    def getContents(self, addr: str) -> str:
        return self._cells[addr]

    def set(self, addr: str, expr: str) -> None:
        self._cells[addr] = expr


class _FakeFreeCADVarSet:
    TypeId = "App::VarSet"

    def __init__(self, props: dict[str, tuple[str, float, str]]):
        self._meta = dict(props)
        self.PropertiesList = ["Label", *props.keys()]
        self.Label = "VarSet"
        for k, (_, val, _) in props.items():
            setattr(self, k, val)

    def getTypeIdOfProperty(self, name: str) -> str:
        if name == "Label":
            return "App::PropertyString"
        return self._meta[name][0]

    def getDocumentationOfProperty(self, name: str) -> str:
        if name == "Label":
            return ""
        return self._meta[name][2]


class _FakeFreeCADDoc:
    def __init__(self, name: str, objects: list[Any]):
        self.Name = name
        self.Objects = objects
        self.recomputed = 0
        self.saved = 0

    def recompute(self) -> None:
        self.recomputed += 1

    def save(self) -> None:
        self.saved += 1


class _FakeFreeCADModule:
    def __init__(self, docs: dict[str, _FakeFreeCADDoc]):
        self._docs = docs
        self.closed: list[str] = []

    def openDocument(self, path: str) -> _FakeFreeCADDoc:
        return self._docs[str(pathlib.Path(path).resolve())]

    def closeDocument(self, name: str) -> None:
        self.closed.append(name)


# ---------------------------------------------------------------------------
# 1. CadParameter & Pint Unit Conversion Tests
# ---------------------------------------------------------------------------


def test_cad_parameter_pint_unit_conversions() -> None:
    p_len = CadParameter(name="L", value=0.25, unit="m", comment="Длина вала")
    p_mm = p_len.to_unit("мм")
    assert math.isclose(p_mm.value, 250.0, rel_tol=1e-9)
    assert p_mm.unit == "mm"
    assert p_mm.to_openmath_rhs() == "250 mm"

    p_ang = CadParameter(name="alpha", value=math.pi / 6.0, unit="рад")
    p_deg = p_ang.to_unit("град")
    assert math.isclose(p_deg.value, 30.0, rel_tol=1e-9)
    assert p_deg.unit == "deg"

    assert is_length_unit("мм")
    assert is_length_unit("m")
    assert not is_length_unit("deg")
    assert is_angle_unit("град")
    assert is_angle_unit("rad")
    assert not is_angle_unit("mm")
    assert not is_angle_unit("")

    with pytest.raises(CadUnitConversionError):
        p_len.to_unit("MPa")

    with pytest.raises(CadUnitConversionError):
        CadParameter(name="n_bolts", value=6, unit="").to_unit("mm")


def test_convert_parameter_for_cad_defaults_and_comment_units() -> None:
    p_m = CadParameter(name="d_shaft", value=0.045, unit="m")
    conv_len = convert_parameter_for_cad(p_m)
    assert math.isclose(conv_len.value, 45.0, rel_tol=1e-9)
    assert conv_len.unit == "mm"

    p_rad = CadParameter(name="beta", value=math.pi / 4.0, unit="rad")
    conv_ang = convert_parameter_for_cad(p_rad)
    assert math.isclose(conv_ang.value, 45.0, rel_tol=1e-9)
    assert conv_ang.unit == "deg"

    p_cnt = CadParameter(name="z_teeth", value=24, unit="")
    conv_cnt = convert_parameter_for_cad(p_cnt)
    assert conv_cnt.value == 24.0
    assert conv_cnt.unit == ""

    assert extract_unit_from_comment("Диаметр вала [мм]") == "mm"
    assert extract_unit_from_comment("Угол наклона (град)") == "deg"
    assert extract_unit_from_comment("Длина пролета [м]") == "m"
    assert extract_unit_from_comment("Количество отверстий (шт)") == ""

    norm = normalize_cad_parameters({"d": (45, "mm", "Диаметр"), "z": 12, "alpha": {"value": 30, "unit": "deg"}})
    assert [p.name for p in norm] == ["d", "z", "alpha"]
    assert norm[0].comment == "Диаметр"
    assert norm[2].unit == "deg"


# ---------------------------------------------------------------------------
# 2. KOMPAS-3D COM Bridge Tests (API 7, API 5 fallback, graceful diagnostics)
# ---------------------------------------------------------------------------


def test_kompas3d_bridge_api7_read_write_and_unit_conversion(tmp_path: pathlib.Path) -> None:
    part_path = tmp_path / "shaft.m3d"
    part_path.write_bytes(b"mock-m3d")

    fake_vars = [
        _FakeKompasVar7("d_shaft", 35.0, "35", "Диаметр вала [мм]", external=True),
        _FakeKompasVar7("L_span", 0.5, "0.5", "Длина [м]", external=True),
        _FakeKompasVar7("chamfer_ang", 45.0, "45", "Угол фаски [град]", external=True),
        _FakeKompasVar7("d_derived", 70.0, "d_shaft * 2", "Зависимая", external=True),
        _FakeKompasVar7("internal_tmp", 99.0, "99", "Внутренняя", external=False),
    ]
    part7 = _FakeKompasPart7(fake_vars)
    app7 = _FakeKompasApp7({str(part_path.resolve()): part7})

    def factory(prog_id: str) -> Any:
        if prog_id == "Kompas.Application.7":
            return app7
        raise RuntimeError("not found")

    bridge = Kompas3DBridge(com_client_factory=factory, api_version="7", overwrite_expressions=False)
    assert bridge.is_available() is True

    read_back = bridge.read_variables(part_path)
    names = [p.name for p in read_back]
    assert names == ["d_shaft", "L_span", "chamfer_ang", "d_derived"]
    by_name = {p.name: p for p in read_back}
    assert by_name["d_shaft"].unit == "mm"
    assert by_name["L_span"].unit == "m"
    assert by_name["chamfer_ang"].unit == "deg"
    assert by_name["d_derived"].read_only is True

    report = bridge.write_variables(
        part_path,
        [
            CadParameter(name="d_shaft", value=0.045, unit="m"),  # -> 45 mm
            CadParameter(name="L_span", value=620.0, unit="mm"),  # target note [м] -> 0.62 m
            CadParameter(name="chamfer_ang", value=math.pi / 6.0, unit="rad"),  # -> 30 deg
            CadParameter(name="d_derived", value=100.0, unit="mm"),  # formula protected -> skipped
            CadParameter(name="non_existent", value=10.0, unit="mm"),  # missing
        ],
        rebuild=True,
        save=True,
    )

    assert report.backend == "kompas3d"
    assert report.mode == "com-api-7"
    assert report.updated == ["d_shaft", "L_span", "chamfer_ang"]
    assert report.skipped == ["d_derived"]
    assert report.missing_in_target == ["non_existent"]
    assert report.rebuilt is True
    assert report.saved is True
    assert part7.rebuilt_count == 1
    assert app7.opened_docs[-1].saved_count == 1
    assert app7.opened_docs[-1].closed_count == 1

    assert math.isclose(fake_vars[0].Value, 45.0, rel_tol=1e-9)
    assert math.isclose(fake_vars[1].Value, 0.62, rel_tol=1e-9)
    assert math.isclose(fake_vars[2].Value, 30.0, rel_tol=1e-9)
    assert fake_vars[3].Value == 70.0  # untouched formula


def test_kompas3d_bridge_api5_fallback(tmp_path: pathlib.Path) -> None:
    asm_path = tmp_path / "gearbox.a3d"
    asm_path.write_bytes(b"mock-a3d")

    vars5 = [
        _FakeKompasVar5("t_wall", 8.0, "8", "Толщина стенки [мм]", external=True),
        _FakeKompasVar5("z_bolts", 6.0, "6", "Число болтов", external=True),
    ]
    part5 = _FakeKompasPart5(vars5)
    app5 = _FakeKompasApp5({str(asm_path.resolve()): part5})

    def factory(prog_id: str) -> Any:
        if prog_id == "Kompas.Application.5":
            return app5
        raise RuntimeError("API 7 unavailable")

    bridge = Kompas3DBridge(com_client_factory=factory, api_version="auto")
    assert bridge.is_available() is True

    read_vars = bridge.read_variables(asm_path)
    assert {v.name: (v.value, v.unit) for v in read_vars} == {
        "t_wall": (8.0, "mm"),
        "z_bolts": (6.0, ""),
    }

    report = bridge.write_variables(
        asm_path,
        {"t_wall": (0.012, "m"), "z_bolts": 8},
        rebuild=True,
        save=False,
    )
    assert report.mode == "com-api-5"
    assert report.updated == ["t_wall", "z_bolts"]
    assert report.rebuilt is True
    assert report.saved is False
    assert math.isclose(vars5[0].value, 12.0, rel_tol=1e-9)
    assert math.isclose(vars5[1].value, 8.0, rel_tol=1e-9)


def test_kompas3d_graceful_diagnostics_when_unavailable(tmp_path: pathlib.Path) -> None:
    part_path = tmp_path / "plate.m3d"
    part_path.write_bytes(b"mock")

    def broken_factory(prog_id: str) -> Any:
        raise CadUnavailableError(f"{prog_id} is not installed")

    bridge = Kompas3DBridge(com_client_factory=broken_factory)
    assert bridge.is_available() is False
    diag = bridge.diagnostics()
    assert diag["backend"] == "kompas3d"
    assert diag["available"] is False

    with pytest.raises(CadUnavailableError):
        bridge.read_variables(part_path)

    with pytest.raises(CadDocumentError):
        bridge.read_variables(tmp_path / "wrong.step")


# ---------------------------------------------------------------------------
# 3. FreeCAD Bridge Tests (Headless .FCStd ZIP + Native API + .FCMacro)
# ---------------------------------------------------------------------------


def test_freecad_archive_roundtrip_spreadsheet_and_varset(tmp_path: pathlib.Path) -> None:
    fcstd = tmp_path / "shaft_parametric.FCStd"
    create_fcstd_template(
        fcstd,
        [
            CadParameter(name="d_shaft", value=32.0, unit="mm", comment="Диаметр вала"),
            CadParameter(name="L_total", value=0.4, unit="m", comment="Длина вала"),
            CadParameter(name="alpha", value=30.0, unit="deg", comment="Угол фаски"),
            CadParameter(name="n_keys", value=2, unit="", comment="Число шпонок"),
        ],
        container="both",
    )

    # Add an extra BREP file inside the archive to verify binary preservation during rewrite
    with zipfile.ZipFile(fcstd, "a", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("PartShape.brp", b"DBRep_DrawableShape_MOCK_BINARY")

    bridge = FreeCADBridge(mode="archive")
    assert bridge.is_available() is True
    assert bridge.diagnostics()["active_mode"] == "archive"

    initial = {p.name: p for p in bridge.read_variables(fcstd)}
    assert math.isclose(initial["d_shaft"].value, 32.0, rel_tol=1e-9)
    assert initial["d_shaft"].unit == "mm"
    assert initial["d_shaft"].comment == "Диаметр вала"
    assert math.isclose(initial["L_total"].value, 0.4, rel_tol=1e-9)
    assert initial["L_total"].unit == "m"

    # Dry-run (save=False) must NOT mutate the .FCStd archive on disk
    dry_report = bridge.write_variables(
        fcstd,
        {"d_shaft": (0.05, "m")},
        save=False,
        rebuild=True,
    )
    assert dry_report.saved is False
    assert dry_report.updated == ["d_shaft"]
    after_dry = {p.name: p for p in bridge.read_variables(fcstd)}
    assert math.isclose(after_dry["d_shaft"].value, 32.0, rel_tol=1e-9)

    # Real save + .FCMacro generation
    report = bridge.write_variables(
        fcstd,
        [
            CadParameter(name="d_shaft", value=0.045, unit="m"),  # -> 45 mm
            CadParameter(name="L_total", value=550.0, unit="mm"),  # sheet cell is in 'm' -> 0.55 m; varset in mm -> 550
            CadParameter(name="alpha", value=math.pi / 4.0, unit="rad"),  # -> 45 deg
            CadParameter(name="unknown_var", value=1.0, unit=""),
        ],
        save=True,
        rebuild=True,
        emit_macro=True,
    )
    assert report.mode == "archive"
    assert report.saved is True
    assert report.updated == ["d_shaft", "L_total", "alpha"]
    assert report.missing_in_target == ["unknown_var"]
    assert report.macro_path is not None

    macro_file = pathlib.Path(report.macro_path)
    assert macro_file.is_file()
    macro_src = macro_file.read_text(encoding="utf-8")
    ast.parse(macro_src)  # Must be valid Python syntax
    assert "doc.recompute()" in macro_src
    assert "doc.save()" in macro_src

    # Verify archive preserved binary BREP entry and updated both Spreadsheet and VarSet
    with zipfile.ZipFile(fcstd, "r") as zf:
        assert zf.read("PartShape.brp") == b"DBRep_DrawableShape_MOCK_BINARY"
        doc_xml = zf.read("Document.xml").decode("utf-8")
        assert 'value="550"' in doc_xml  # VarSet PropertyLength stores mm!

    reloaded = {p.name: p for p in bridge.read_variables(fcstd)}
    assert math.isclose(reloaded["d_shaft"].value, 45.0, rel_tol=1e-9)
    assert reloaded["d_shaft"].unit == "mm"
    assert math.isclose(reloaded["L_total"].value, 0.55, rel_tol=1e-9)
    assert reloaded["L_total"].unit == "m"
    assert math.isclose(reloaded["alpha"].value, 45.0, rel_tol=1e-9)
    assert reloaded["alpha"].unit == "deg"


def test_freecad_native_api_mode_with_injected_module(tmp_path: pathlib.Path) -> None:
    fcstd = tmp_path / "bracket.FCStd"
    fcstd.write_bytes(b"mock-fcstd")

    sheet = _FakeFreeCADSheet(cells={"B1": "20 mm"}, aliases={"t_wall": "B1"})
    varset = _FakeFreeCADVarSet(
        {
            "L_arm": ("App::PropertyLength", 120.0, "Длина кронштейна"),
            "alpha": ("App::PropertyAngle", 30.0, "Угол гиба"),
        }
    )
    doc = _FakeFreeCADDoc("bracket", [sheet, varset])
    fc_mod = _FakeFreeCADModule({str(fcstd.resolve()): doc})

    bridge = FreeCADBridge(mode="native", freecad_module=fc_mod)
    assert bridge.is_available() is True
    assert bridge.diagnostics()["active_mode"] == "native"

    read_vars = {p.name: p for p in bridge.read_variables(fcstd)}
    assert math.isclose(read_vars["t_wall"].value, 20.0)
    assert read_vars["t_wall"].unit == "mm"
    assert math.isclose(read_vars["L_arm"].value, 120.0)
    assert read_vars["L_arm"].unit == "mm"
    assert math.isclose(read_vars["alpha"].value, 30.0)
    assert read_vars["alpha"].unit == "deg"

    report = bridge.write_variables(
        fcstd,
        {
            "t_wall": (0.025, "m"),
            "L_arm": (0.18, "m"),
            "alpha": (math.pi / 3.0, "rad"),
        },
        rebuild=True,
        save=True,
    )
    assert report.mode == "native"
    assert report.rebuilt is True
    assert report.saved is True
    assert report.updated == ["t_wall", "L_arm", "alpha"]
    assert sheet.getContents("B1") == "25 mm"
    assert math.isclose(varset.L_arm, 180.0, rel_tol=1e-9)
    assert math.isclose(varset.alpha, 60.0, rel_tol=1e-9)
    assert doc.recomputed == 1
    assert doc.saved == 1
    assert fc_mod.closed == ["bracket", "bracket"]


# ---------------------------------------------------------------------------
# 4. Worksheet <-> CAD Bidirectional Sync & CLI Tests
# ---------------------------------------------------------------------------


def test_worksheet_bidirectional_sync_with_freecad_and_json(tmp_path: pathlib.Path) -> None:
    ws = load_template(SHAFT_EXAMPLE)

    # Extract computed outputs from real shaft engineering example
    out_params = extract_worksheet_cad_parameters(ws, role="output")
    out_map = {p.name: p for p in out_params}
    assert "d_calc" in out_map
    assert "d_std" in out_map
    assert "tau_fact" in out_map
    assert out_map["d_std"].unit == "mm"
    assert out_map["d_std"].value >= out_map["d_calc"].value

    # Create FreeCAD model containing both output geometry and input load parameters
    fcstd = tmp_path / "reducer_shaft.FCStd"
    create_fcstd_template(
        fcstd,
        [
            CadParameter(name="d_shaft", value=30.0, unit="mm", comment="Стандартный диаметр"),
            CadParameter(name="d_calc", value=25.0, unit="mm", comment="Расчетный диаметр"),
            CadParameter(name="P", value=18.0, unit="kW", comment="Мощность"),
            CadParameter(name="n", value=750.0, unit="rpm", comment="Частота вращения"),
        ],
        container="spreadsheet",
    )

    exp_report = export_worksheet_to_cad(
        ws,
        fcstd,
        names=["d_calc", "d_std"],
        name_map={"d_std": "d_shaft"},
        save=True,
    )
    assert exp_report.updated == ["d_calc", "d_shaft"]

    fc_bridge = FreeCADBridge(mode="archive")
    in_cad = {p.name: p for p in fc_bridge.read_variables(fcstd)}
    assert math.isclose(in_cad["d_shaft"].value, out_map["d_std"].value, rel_tol=1e-6)

    # Engineer changes power P from 18 kW to 36 kW in FreeCAD -> import back to OpenMath
    fc_bridge.write_variables(fcstd, {"P": (36.0, "kW")}, save=True, rebuild=False)
    ws_updated, imp_report = import_cad_to_worksheet(ws, fcstd, names=["P"], recalculate=True)
    assert imp_report.direction == "import"
    assert imp_report.updated == ["P"]
    assert imp_report.rebuilt is True

    new_outs = {p.name: p for p in extract_worksheet_cad_parameters(ws_updated, role="output", auto_evaluate=False)}
    assert new_outs["d_calc"].value > out_map["d_calc"].value
    assert new_outs["d_std"].value >= new_outs["d_calc"].value

    # Universal JSON manifest round-trip
    manifest = tmp_path / "shaft.cad.json"
    j_report = export_worksheet_to_cad(ws_updated, manifest, save=True)
    assert j_report.backend == "json"
    assert j_report.saved is True
    j_params = JsonManifestBridge().read_variables(manifest)
    assert any(p.name == "d_std" for p in j_params)


def test_worksheet_import_respects_alias_role_input_and_unit_conversion(tmp_path: pathlib.Path) -> None:
    ws = Worksheet(
        title="Plate Beam Check",
        regions=[
            Region(id="r1", kind="math", x=20, y=20, expression="L := 200 mm", alias="L", alias_role="input"),
            Region(id="r2", kind="math", x=20, y=40, expression="h := 20 mm", alias="h", alias_role="input"),
            Region(
                id="r3",
                kind="math",
                x=20,
                y=60,
                expression="area := L * h",
                operator="define_eval",
                result_unit="cm^2",
                alias="area",
                alias_role="output",
            ),
        ],
    )

    fcstd = tmp_path / "plate.FCStd"
    create_fcstd_template(
        fcstd,
        [
            CadParameter(name="L", value=0.5, unit="m"),  # 500 mm = 50 cm
            CadParameter(name="h", value=40.0, unit="mm"),  # 4 cm
            CadParameter(name="area", value=999.0, unit="cm^2"),  # output -> must NOT overwrite input
        ],
        container="spreadsheet",
    )

    ws_recalc, report = import_cad_to_worksheet(ws, fcstd, only_inputs=True, recalculate=True)
    assert report.updated == ["L", "h"]
    assert report.skipped == ["area"]
    area_r = next(r for r in ws_recalc.regions if r.id == "r3")
    assert area_r.result is not None and area_r.result.ok
    # 50 cm * 4 cm = 200 cm^2
    assert math.isclose(float(area_r.result.value), 200.0, rel_tol=1e-6)


def test_cli_cad_export_inspect_import(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    fcstd = tmp_path / "cli_shaft.FCStd"
    create_fcstd_template(
        fcstd,
        [
            CadParameter(name="d_shaft", value=25.0, unit="mm"),
            CadParameter(name="P", value=24.0, unit="kW"),
        ],
        container="spreadsheet",
    )

    # 1. openmath cad export
    rc = cli_main(
        [
            "cad",
            "export",
            str(SHAFT_EXAMPLE),
            "--target",
            str(fcstd),
            "--vars",
            "d_std",
            "--map",
            "d_std=d_shaft",
            "--emit-macro",
        ]
    )
    assert rc == 0
    exp_out = json.loads(capsys.readouterr().out)
    assert exp_out["updated"] == ["d_shaft"]
    assert exp_out["saved"] is True
    assert exp_out["macro_path"] and pathlib.Path(exp_out["macro_path"]).is_file()

    # 2. openmath cad inspect
    rc = cli_main(["cad", "inspect", str(fcstd)])
    assert rc == 0
    ins_out = json.loads(capsys.readouterr().out)
    assert ins_out["backend"] == "freecad"
    params_by_name = {p["name"]: p for p in ins_out["parameters"]}
    assert params_by_name["d_shaft"]["value"] > 30.0

    # 3. openmath cad import
    out_sheet = tmp_path / "recalc.omath.json"
    rc = cli_main(
        [
            "cad",
            "import",
            str(SHAFT_EXAMPLE),
            "--source",
            str(fcstd),
            "--vars",
            "P",
            "-o",
            str(out_sheet),
        ]
    )
    assert rc == 0
    imp_out = json.loads(capsys.readouterr().out)
    assert imp_out["updated"] == ["P"]
    assert out_sheet.is_file()
    ws_saved = Worksheet.from_json(out_sheet.read_text(encoding="utf-8"))
    r_p = next(r for r in ws_saved.regions if r.alias == "P")
    assert "24 kW" in r_p.expression


def test_detect_cad_bridge_extensions() -> None:
    assert isinstance(detect_cad_bridge("part.m3d"), Kompas3DBridge)
    assert isinstance(detect_cad_bridge("asm.a3d"), Kompas3DBridge)
    assert isinstance(detect_cad_bridge("model.FCStd"), FreeCADBridge)
    assert isinstance(detect_cad_bridge("params.cad.json"), JsonManifestBridge)
    assert isinstance(detect_cad_bridge("any.bin", backend="freecad"), FreeCADBridge)
