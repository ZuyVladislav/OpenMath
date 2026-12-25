"""Parametric GOST/SP 3D CAD template generator (`shaft`, `ibeam`, `flange`, `plate`).

Generates ready-to-use FreeCAD `.FCStd` starter models containing both `Spreadsheet::Sheet`
and `App::VarSet` (or `PartDesign`) parametric tables, plus optional `.FCMacro` scripts
and universal JSON parameter manifests.
"""

from __future__ import annotations

import pathlib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from openmath.cad.base import (
    CadBridgeError,
    CadParameter,
    convert_parameter_for_cad,
    normalize_cad_parameters,
)
from openmath.cad.freecad_bridge import create_fcstd_template, generate_recompute_macro
from openmath.cad.json_bridge import JsonManifestBridge


@dataclass(frozen=True, slots=True)
class CadTemplateSpec:
    """Metadata and default parametric table for a GOST engineering CAD template."""

    kind: str
    title: str
    standard: str
    description: str
    parameters: tuple[CadParameter, ...]


TEMPLATE_CATALOG: dict[str, CadTemplateSpec] = {
    "shaft": CadTemplateSpec(
        kind="shaft",
        title="Вал ступенчатый редуктора",
        standard="ГОСТ 6636-69 / ГОСТ 23360-78",
        description=(
            "Параметрический ступенчатый вал привода (диаметры ступеней из ряда Ra40, "
            "шпоночный паз, фаски, мощность и частота вращения)."
        ),
        parameters=(
            CadParameter(name="d_shaft", value=40.0, unit="mm", comment="Стандартный диаметр вала (Ra40)"),
            CadParameter(name="d_calc", value=36.0, unit="mm", comment="Расчетный диаметр по прочности"),
            CadParameter(name="d_bearing", value=35.0, unit="mm", comment="Посадочный диаметр подшипника"),
            CadParameter(name="L_total", value=320.0, unit="mm", comment="Общая длина вала"),
            CadParameter(name="L_hub", value=65.0, unit="mm", comment="Длина ступицы колеса"),
            CadParameter(name="b_key", value=12.0, unit="mm", comment="Ширина шпоночного паза ГОСТ 23360"),
            CadParameter(name="t_key", value=5.0, unit="mm", comment="Глубина шпоночного паза"),
            CadParameter(name="chamfer_c", value=2.0, unit="mm", comment="Размер фаски"),
            CadParameter(name="chamfer_ang", value=45.0, unit="deg", comment="Угол фаски"),
            CadParameter(name="P", value=18.0, unit="kW", comment="Передаваемая мощность"),
            CadParameter(name="n", value=750.0, unit="rpm", comment="Частота вращения"),
        ),
    ),
    "ibeam": CadTemplateSpec(
        kind="ibeam",
        title="Двутавр стальной горячекатаный",
        standard="ГОСТ 8239-89 / ГОСТ Р 57837-2017",
        description=(
            "Параметрический профиль двутавровой балки (номер профиля, высота, ширина полки, "
            "толщины стенки и полки, радиус сопряжения, длина пролета)."
        ),
        parameters=(
            CadParameter(name="profile_no", value=20.0, unit="", comment="Номер профиля двутавра ГОСТ 8239"),
            CadParameter(name="h_beam", value=200.0, unit="mm", comment="Высота сечения двутавра"),
            CadParameter(name="b_flange", value=100.0, unit="mm", comment="Ширина полки"),
            CadParameter(name="s_web", value=5.2, unit="mm", comment="Толщина стенки"),
            CadParameter(name="t_flange", value=8.4, unit="mm", comment="Средняя толщина полки"),
            CadParameter(name="r_inner", value=9.5, unit="mm", comment="Радиус внутреннего закругления"),
            CadParameter(name="L_span", value=4000.0, unit="mm", comment="Расчетный пролет балки"),
            CadParameter(name="q_load", value=15.0, unit="kN/m", comment="Распределенная нагрузка"),
        ),
    ),
    "flange": CadTemplateSpec(
        kind="flange",
        title="Фланец стальной плоский приварной",
        standard="ГОСТ 33259-2015 (тип 01, PN16)",
        description=(
            "Параметрический плоский приварной фланец трубопровода (условный проход DN, "
            "наружный и болтовой диаметры, толщина, отверстия под болты, условное давление PN)."
        ),
        parameters=(
            CadParameter(name="DN", value=100.0, unit="mm", comment="Условный проход трубопровода"),
            CadParameter(name="D_outer", value=220.0, unit="mm", comment="Наружный диаметр фланца"),
            CadParameter(name="D_bolt", value=180.0, unit="mm", comment="Диаметр окружности центров болтов"),
            CadParameter(name="d_bore", value=108.0, unit="mm", comment="Диаметр расточки под трубу"),
            CadParameter(name="t_flange", value=20.0, unit="mm", comment="Толщина фланца"),
            CadParameter(name="d_hole", value=18.0, unit="mm", comment="Диаметр отверстий под болты"),
            CadParameter(name="n_bolts", value=8.0, unit="", comment="Количество болтовых отверстий"),
            CadParameter(name="PN", value=1.6, unit="MPa", comment="Номинальное давление"),
        ),
    ),
    "plate": CadTemplateSpec(
        kind="plate",
        title="Пластина монтажная с отверстиями",
        standard="СП 16.13330 / ГОСТ 19903-2015",
        description=(
            "Параметрическая стальная пластина/косынка с регулярной сеткой крепежных отверстий "
            "(габариты, толщина, диаметр отверстий, шаги по X/Y, радиус скругления углов)."
        ),
        parameters=(
            CadParameter(name="L_plate", value=240.0, unit="mm", comment="Длина пластины"),
            CadParameter(name="B_plate", value=160.0, unit="mm", comment="Ширина пластины"),
            CadParameter(name="t_plate", value=12.0, unit="mm", comment="Толщина листа"),
            CadParameter(name="d_hole", value=18.0, unit="mm", comment="Диаметр крепежных отверстий"),
            CadParameter(name="n_rows", value=2.0, unit="", comment="Число рядов отверстий"),
            CadParameter(name="n_cols", value=2.0, unit="", comment="Число столбцов отверстий"),
            CadParameter(name="pitch_x", value=140.0, unit="mm", comment="Шаг отверстий по оси X"),
            CadParameter(name="pitch_y", value=90.0, unit="mm", comment="Шаг отверстий по оси Y"),
            CadParameter(name="r_corner", value=10.0, unit="mm", comment="Радиус скругления углов"),
        ),
    ),
}


def list_cad_templates() -> list[dict[str, Any]]:
    """Return catalog metadata for all built-in GOST parametric CAD templates."""
    items: list[dict[str, Any]] = []
    for spec in TEMPLATE_CATALOG.values():
        items.append(
            {
                "kind": spec.kind,
                "title": spec.title,
                "standard": spec.standard,
                "description": spec.description,
                "parameter_count": len(spec.parameters),
                "parameters": [p.model_dump() for p in spec.parameters],
            }
        )
    return items


def get_template_parameters(
    kind: str,
    *,
    overrides: Mapping[str, Any] | None = None,
) -> list[CadParameter]:
    """Return parametric table for a template kind with optional Pint-aware overrides."""
    key = (kind or "").strip().lower()
    if key not in TEMPLATE_CATALOG:
        supported = ", ".join(sorted(TEMPLATE_CATALOG.keys()))
        raise CadBridgeError(f"Unknown CAD template kind '{kind}'. Supported: {supported}.")

    spec = TEMPLATE_CATALOG[key]
    params = [p.model_copy() for p in spec.parameters]
    if not overrides:
        return params

    override_list = normalize_cad_parameters(overrides)
    ov_by_name = {p.name: p for p in override_list}

    updated: list[CadParameter] = []
    seen: set[str] = set()
    for base_p in params:
        if base_p.name in ov_by_name:
            ov = ov_by_name[base_p.name]
            conv = convert_parameter_for_cad(ov, target_unit=base_p.unit)
            updated.append(
                base_p.model_copy(
                    update={
                        "value": conv.value,
                        "unit": conv.unit or base_p.unit,
                        "comment": ov.comment or base_p.comment,
                    }
                )
            )
            seen.add(base_p.name)
        else:
            updated.append(base_p)

    # Append any custom extra parameters requested by the user
    for ov in override_list:
        if ov.name not in seen:
            updated.append(ov)
    return updated


def generate_cad_template(
    kind: str,
    output_path: str | pathlib.Path,
    *,
    container: Literal["both", "spreadsheet", "varset", "partdesign"] = "both",
    overrides: Mapping[str, Any] | None = None,
    emit_macro: bool = False,
) -> dict[str, Any]:
    """Generate a parametric GOST `.FCStd` starter model (or `.json` manifest) on disk."""
    key = (kind or "").strip().lower()
    if key not in TEMPLATE_CATALOG:
        supported = ", ".join(sorted(TEMPLATE_CATALOG.keys()))
        raise CadBridgeError(f"Unknown CAD template kind '{kind}'. Supported: {supported}.")

    spec = TEMPLATE_CATALOG[key]
    params = get_template_parameters(key, overrides=overrides)
    out_p = pathlib.Path(output_path).resolve()
    ext = out_p.suffix.lower()

    macro_path: str | None = None
    if ext == ".json":
        JsonManifestBridge().write_variables(out_p, params, save=True)
        fmt = "json"
    elif ext == ".fcstd" or not ext:
        if not ext:
            out_p = out_p.with_suffix(".FCStd")
        create_fcstd_template(
            out_p,
            params,
            container=container,
            sheet_name="Params",
            varset_name="VarSet",
        )
        fmt = f"fcstd:{container}"
        if emit_macro:
            macro_path = str(generate_recompute_macro(out_p, save=True))
    else:
        raise CadBridgeError(
            f"Unsupported template output extension '{ext}'. Expected '.FCStd' or '.json'."
        )

    return {
        "kind": spec.kind,
        "title": spec.title,
        "standard": spec.standard,
        "format": fmt,
        "output_path": str(out_p),
        "macro_path": macro_path,
        "parameter_count": len(params),
        "parameters": [p.model_dump() for p in params],
    }
