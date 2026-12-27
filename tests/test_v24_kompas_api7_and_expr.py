"""v2.4 tests: KOMPAS-3D expressions/Cyrillic/safe-AST + KompasApi7Adapter contract."""

from __future__ import annotations

import pathlib

import pytest

from openmath.cad.kompas3d import Kompas3DBridge, Win32KompasAdapter
from openmath.cad.kompas_table import (
    export_kompas_variables_table,
    import_kompas_variables_table,
    parse_kompas_variables_csv,
    parse_kompas_variables_xlsx,
)
from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet


def test_kompas_table_preserves_expressions_cyrillic_and_safe_arithmetic() -> None:
    ws = evaluate_worksheet(
        Worksheet(
            title="Вал с кириллическими переменными",
            regions=[
                Region(
                    id="r1",
                    kind="math",
                    expression="диаметр_вала := 40 * mm",
                    operator="define",
                    alias="диаметр_вала",
                    alias_role="input",
                    result_unit="mm",
                    comment="Наружный диаметр вала",
                ),
                Region(
                    id="r2",
                    kind="math",
                    expression="длина_вала := 0.5 * m",
                    operator="define",
                    alias="длина_вала",
                    alias_role="input",
                    result_unit="m",
                    comment="Общая длина",
                ),
                Region(
                    id="r3",
                    kind="math",
                    expression="площадь_сеч := pi * диаметр_вала^2 / 4",
                    operator="define_eval",
                    alias="площадь_сеч",
                    alias_role="output",
                    result_unit="mm^2",
                    comment="Площадь поперечного сечения",
                ),
            ],
        )
    )

    csv_bytes, meta = export_kompas_variables_table(ws, file_format="csv", role="all")
    assert meta["count"] == 3
    text = csv_bytes.decode("utf-8-sig")
    assert "диаметр_вала;40;40;мм;Да;Наружный диаметр вала" in text
    assert "pi * диаметр_вала^2 / 4" in text  # real formula preserved in Выражение column!

    xlsx_bytes, _ = export_kompas_variables_table(ws, file_format="xlsx", role="all")
    xlsx_records = {r["name"]: r for r in parse_kompas_variables_xlsx(xlsx_bytes)}
    assert xlsx_records["длина_вала"]["value"] == pytest.approx(500.0)
    assert xlsx_records["длина_вала"]["unit"] == "mm"
    assert "pi * диаметр_вала^2 / 4" in xlsx_records["площадь_сеч"]["expression"]

    # Import CSV with empty Значение and arithmetic expression in Выражение
    custom_csv = (
        "\ufeffИмя;Выражение;Значение;Ед. изм.;Внешняя;Комментарий\r\n"
        "диаметр_вала;25 * 2 + 10;;мм;Да;Из формулы\r\n"
        "длина_вала;(100 + 200) * 2;;мм;Да;Длина из формулы\r\n"
        "площадь_сеч;__import__('os').system('echo bad');;мм²;Да;Защита\r\n"
    ).encode("utf-8")

    parsed = {r["name"]: r for r in parse_kompas_variables_csv(custom_csv)}
    assert parsed["диаметр_вала"]["value"] == pytest.approx(60.0)
    assert parsed["длина_вала"]["value"] == pytest.approx(600.0)
    # Unsafe expression MUST be rejected!
    assert "площадь_сеч" not in parsed

    ws_out, rep = import_kompas_variables_table(ws, custom_csv, file_format="csv", only_inputs=True)
    assert set(rep["updated"]) == {"диаметр_вала", "длина_вала"}
    by_id = {r.id: r for r in ws_out.regions}
    assert float(by_id["r1"].result.value) == pytest.approx(60.0)
    assert float(by_id["r2"].result.value) == pytest.approx(0.6)
    assert by_id["r1"].comment == "Из формулы"


class _FakeKompasVar7:
    def __init__(self, name: str, value: float, expression: str = "", note: str = "") -> None:
        self.Name = name
        self.Value = value
        self.Expression = expression
        self.Note = note
        self.External = True

    def Update(self) -> None:
        pass


class _FakePart7:
    def __init__(self, vars_list: list[_FakeKompasVar7]) -> None:
        self._vars = vars_list
        self.rebuilt = False

    def Variables(self, external_only: bool) -> list[_FakeKompasVar7]:
        return self._vars if external_only else self._vars

    def RebuildModel(self, _recalculate: bool = True) -> None:
        self.rebuilt = True

    def Update(self) -> None:
        self.rebuilt = True


class _FakeDoc7:
    def __init__(self, part: _FakePart7) -> None:
        self.TopPart = part
        self.saved = False
        self.closed = False

    def RebuildDocument(self) -> None:
        self.TopPart.rebuilt = True

    def Save(self) -> None:
        self.saved = True

    def Close(self, save_mode: int = 0) -> None:
        self.closed = True


class _FakeDocuments7:
    def __init__(self, doc: _FakeDoc7) -> None:
        self._doc = doc

    def Open(self, path: str, visible: bool = False, read_only: bool = False) -> _FakeDoc7:
        return self._doc


class _FakeKompasApp7:
    def __init__(self, doc: _FakeDoc7) -> None:
        self.Documents = _FakeDocuments7(doc)


def test_kompas_api7_adapter_roundtrip_cyrillic_and_units(tmp_path: pathlib.Path) -> None:
    """Contract test for real KompasApi7Adapter using an injected COM API 7 double."""
    model_path = tmp_path / "shaft.m3d"
    model_path.write_bytes(b"KOMPAS-PLACEHOLDER")

    v_d = _FakeKompasVar7("диаметр_вала", 40.0, "40", "Диаметр [мм]")
    v_l = _FakeKompasVar7("длина_вала", 0.5, "0.5", "Длина [м]")
    part = _FakePart7([v_d, v_l])
    doc = _FakeDoc7(part)
    app = _FakeKompasApp7(doc)

    adapter = Win32KompasAdapter(api_version="7", com_client_factory=lambda _prog_id: app)
    bridge = Kompas3DBridge(com_adapter=adapter)

    params = bridge.read_variables(model_path)
    by_name = {p.name: p for p in params}
    assert by_name["диаметр_вала"].value == pytest.approx(40.0)
    assert by_name["диаметр_вала"].unit == "mm"
    assert by_name["длина_вала"].value == pytest.approx(0.5)
    assert by_name["длина_вала"].unit == "m"

    # Write updated values back in different units: adapter must convert using [мм] / [м] from Note!
    from openmath.cad.base import CadParameter

    report = bridge.write_variables(
        model_path,
        [
            CadParameter(name="диаметр_вала", value=0.055, unit="m"),
            CadParameter(name="длина_вала", value=750.0, unit="mm"),
        ],
        rebuild=True,
        save=True,
    )
    assert set(report.updated) == {"диаметр_вала", "длина_вала"}
    assert report.rebuilt is True
    assert report.saved is True
    assert v_d.Value == pytest.approx(55.0)
    assert v_l.Value == pytest.approx(0.75)
