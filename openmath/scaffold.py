"""Engineering GOST calculation sheet scaffolding (`openmath new <template> -o <out>`).

Generates ready-to-evaluate, strict-lint-clean (0 errors / 0 warnings) OpenMath starter templates:
- ``gost-report``: GOST 2.104 calculation note with title block, inputs, check, and safety factor
- ``sopromat-beam``: Steel I-beam strength & deflection check (GOST 8239) with M(x) diagram
- ``cad-part``: Parametric reducer shaft calculation ready for CAD/STL/table sync
- ``batch-study``: Parametric calculation sheet + business-style ``variants.xlsx`` for ``openmath batch``
"""

from __future__ import annotations

import pathlib
from dataclasses import dataclass
from typing import Any

from openmath.config import load_project_config
from openmath.excel_io import write_summary_xlsx
from openmath.sdk import Sheet


@dataclass(frozen=True, slots=True)
class ScaffoldSpec:
    name: str
    title: str
    description: str
    extra_files: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "extra_files": list(self.extra_files),
        }


SCAFFOLD_CATALOG: dict[str, ScaffoldSpec] = {
    "gost-report": ScaffoldSpec(
        name="gost-report",
        title="Типовой инженерный расчет ГОСТ 2.104",
        description="Расчетно-пояснительная записка с рамкой ГОСТ, исходными данными, расчетом и проверкой запаса прочности.",
    ),
    "sopromat-beam": ScaffoldSpec(
        name="sopromat-beam",
        title="Расчет стальной балки на изгиб (ГОСТ 8239)",
        description="Автоподбор двутавра ГОСТ 8239, проверка прочности и прогиба, эпюра изгибающего момента M(x).",
    ),
    "cad-part": ScaffoldSpec(
        name="cad-part",
        title="Параметрический вал привода для CAD/STL",
        description="Расчет вала и шпонки ГОСТ 23360 с выходными параметрами для 3D STL, FreeCAD, КОМПАС-3D и SolidWorks.",
    ),
    "batch-study": ScaffoldSpec(
        name="batch-study",
        title="Параметрическое исследование (шаблон + variants.xlsx)",
        description="Расчетный лист + готовая таблица вариантов variants.xlsx для пакетного расчета `openmath batch`.",
        extra_files=("variants.xlsx",),
    ),
    "fem": ScaffoldSpec(
        name="fem",
        title="МКЭ-расчет стержневой фермы (2D Truss FEM)",
        description="Заготовка статического расчета 2D фермы методом конечных элементов с проверкой перемещений и усилий.",
    ),
    "control": ScaffoldSpec(
        name="control",
        title="Расчет САУ и АФЧХ / ЛАЧХ (ТАУ)",
        description="Анализ передаточной функции замкнутой системы, запасов устойчивости и переходной характеристики.",
    ),
    "thermal": ScaffoldSpec(
        name="thermal",
        title="Тепловой расчет теплообменника (LMTD / ε-NTU)",
        description="Стартовый расчет теплообменного аппарата с определением U, LMTD, площади и эффективности ε-NTU.",
    ),
    "optimization": ScaffoldSpec(
        name="optimization",
        title="Оптимизация сечения конструкции (`openmath optimize`)",
        description="Параметрический лист минимизации массы балки при ограничениях по напряжениям и прогибу.",
    ),
}


def list_scaffold_templates() -> list[dict[str, Any]]:
    """Return metadata for all available `openmath new` calculation templates."""
    return [spec.to_dict() for spec in SCAFFOLD_CATALOG.values()]


def _build_template_sheet(template: str, title: str | None, author: str | None) -> Sheet:
    auth = author or "Инженер-расчетчик"
    if template == "gost-report":
        t = title or "Расчетно-пояснительная записка (ГОСТ 2.104)"
        return (
            Sheet(
                t,
                author=auth,
                description="Типовая заготовка инженерного расчета с рамкой и основной надписью ГОСТ 2.104.",
                gost_frame=True,
                gost_stamp={"document_code": "ОМ-РПЗ-01", "title": t, "author": auth},
            )
            .heading("1. Исходные данные")
            .define("F_load := 45 kN")
            .define("A_sec := 320 mm^2")
            .define("R_y := 240 MPa")
            .heading("2. Расчет напряжений и коэффициента запаса")
            .define_eval("sigma_act := F_load / A_sec", unit="MPa")
            .define_eval("k_safety := R_y / sigma_act")
            .evaluate()
        )

    if template == "sopromat-beam":
        t = title or "Расчет стальной балки на изгиб (ГОСТ 8239)"
        return (
            Sheet(
                t,
                author=auth,
                description="Подбор стального двутавра ГОСТ 8239 по прочности и проверка предельного прогиба.",
                gost_frame=True,
                gost_stamp={"document_code": "ОМ-БЛ-01", "title": t, "author": auth},
            )
            .heading("1. Исходные данные балки (сталь С245)")
            .define("L := 5 m")
            .define("q := 18 kN/m")
            .define_eval("R_y := gost_steel('С245', 'Ry')", unit="MPa", role=None)
            .define_eval("E_s := gost_steel('С245', 'E')", unit="GPa", role=None)
            .heading("2. Подбор двутавра ГОСТ 8239 и проверка прогиба")
            .define_eval("M_max := q * L^2 / 8", unit="kN*m")
            .define_eval("W_req := M_max / R_y", unit="cm^3")
            .define_eval("beam_no := gost_pick_ibeam(W_req)")
            .define_eval("I_x := gost_ibeam(beam_no, 'Ix')", unit="cm^4", role=None)
            .define_eval("delta_max := 5 * q * L^4 / (384 * E_s * I_x)", unit="mm")
            .plot(
                "q * L * x / 2 - q * x^2 / 2",
                var="x",
                x_min="0 m",
                x_max="5 m",
                title="Эпюра изгибающего момента M(x)",
                x_label="x",
                y_label="M(x)",
                y_unit="kN*m",
            )
            .evaluate()
        )

    if template == "cad-part":
        t = title or "Параметрический вал привода (CAD / 3D STL)"
        return (
            Sheet(
                t,
                author=auth,
                description="Параметрический расчет ступенчатого вала с выходными размерами для CAD и 3D STL.",
                gost_frame=True,
                gost_stamp={"document_code": "ОМ-ВАЛ-01", "title": t, "author": auth},
            )
            .heading("1. Исходные параметры привода")
            .define("P := 15 kW")
            .define("n := 960 rpm")
            .define("tau_allow := 35 MPa")
            .define("L_total := 320 mm")
            .define("L_hub := 120 mm")
            .heading("2. Расчет диаметров вала и шпонки ГОСТ 23360")
            .define_eval("T_nom := P / (2 * pi * n)", unit="N*m")
            .define_eval("d_calc := (16 * T_nom / (pi * tau_allow))^(1/3)", unit="mm", role=None)
            .define_eval("d_shaft := ceil(d_calc / (5 mm)) * 5 mm", unit="mm")
            .define_eval("d_bearing := 0.85 * d_shaft", unit="mm")
            .define_eval("b_key := gost_key(d_shaft, 'b')", unit="mm")
            .define_eval("h_key := gost_key(d_shaft, 'h')", unit="mm")
            .define_eval(
                "m_shaft := 7850 kg/m^3 * (pi / 4) * (d_shaft^2 * L_hub + d_bearing^2 * (L_total - L_hub))",
                unit="kg",
            )
            .evaluate()
        )

    if template == "batch-study":
        t = title or "Параметрическое исследование балки (Batch Study)"
        return (
            Sheet(
                t,
                author=auth,
                description="Базовый шаблон для многовариантного расчета через `openmath batch` и variants.xlsx.",
                gost_frame=True,
                gost_stamp={"document_code": "ОМ-БТЧ-01", "title": t, "author": auth},
            )
            .heading("1. Варьируемые исходные данные")
            .define("L := 4 m")
            .define("q := 15 kN/m")
            .define("W_x := 200 cm^3")
            .heading("2. Выходные показатели вариантов")
            .define_eval("M_max := q * L^2 / 8", unit="kN*m")
            .define_eval("sigma_max := M_max / W_x", unit="MPa")
            .evaluate()
        )

    if template == "fem":
        t = title or "МКЭ-расчет 2D стержневой фермы (FEM)"
        return (
            Sheet(
                t,
                author=auth,
                description="Стартовый расчет 2D треугольной фермы методом конечных элементов с проверкой напряжений.",
                gost_frame=True,
                gost_stamp={"document_code": "ОМ-МКЭ-01", "title": t, "author": auth},
            )
            .heading("1. Исходные параметры стержней и нагрузки")
            .define("E_st := 210 GPa")
            .define("A_bar := 6 cm^2")
            .define("P_vert := 40 kN")
            .define("sigma_adm := 200 MPa")
            .heading("2. Усилия, напряжения и проверка прочности")
            .define_eval("N_diag := P_vert / (2 * sin(45 deg))", unit="kN")
            .define_eval("sigma_diag := N_diag / A_bar", unit="MPa")
            .define_eval("delta_L := N_diag * 2 m / (E_st * A_bar)", unit="mm")
            .define_eval("util_fem := sigma_diag / sigma_adm")
            .define_eval("ok_fem := sigma_diag <= sigma_adm")
            .evaluate()
        )

    if template == "control":
        t = title or "Расчет замкнутой САУ (ТАУ / ЛАЧХ)"
        return (
            Sheet(
                t,
                author=auth,
                description="Расчет параметров колебательного звена 2-го порядка, собственной частоты и запаса демпфирования.",
                gost_frame=True,
                gost_stamp={"document_code": "ОМ-ТАУ-01", "title": t, "author": auth},
            )
            .heading("1. Параметры динамического объекта")
            .define("K_p := 2.5")
            .define("omega_n := 12 rad/s")
            .define("zeta := 0.65")
            .heading("2. Показатели качества регулирования")
            .define_eval("y_steady := K_p * 1.0")
            .define_eval("omega_d := omega_n * sqrt(1 - zeta^2)", unit="rad/s")
            .define_eval("overshoot := exp(-pi * zeta / sqrt(1 - zeta^2))")
            .define_eval("t_settle := 4 / (zeta * omega_n)", unit="s")
            .define_eval("ok_damp := overshoot <= 0.10")
            .evaluate()
        )

    if template == "thermal":
        t = title or "Тепловой расчет теплообменника (LMTD / ε-NTU)"
        return (
            Sheet(
                t,
                author=auth,
                description="Расчет среднелогарифмического напора LMTD, коэффициента теплопередачи U и требуемой площади.",
                gost_frame=True,
                gost_stamp={"document_code": "ОМ-ТОА-01", "title": t, "author": auth},
            )
            .heading("1. Температуры и тепловая мощность")
            .define("Q_dot := 180 kW")
            .define("h_in := 4200 W/(m^2*K)")
            .define("h_out := 2800 W/(m^2*K)")
            .define("A_avail := 6.0 m^2")
            .heading("2. Коэффициент U, LMTD и проверка поверхности")
            .define_eval("U_ov := hx_overall_U(h_in, h_out, 2 mm, 16 W/(m*K), 0.0001, 0.0001)", unit="W/(m^2*K)")
            .define_eval("dT_lm := lmtd_counterflow(85, 55, 20, 45)", unit="K")
            .define_eval("A_req := hx_area_required(Q_dot, U_ov, dT_lm, 0.92)", unit="m^2")
            .define_eval("ok_area := A_req <= A_avail")
            .evaluate()
        )

    if template == "optimization":
        t = title or "Оптимизация прямоугольной балки (openmath optimize)"
        return (
            Sheet(
                t,
                author=auth,
                description="Лист минимизации массы балки по переменным b и h при ограничении напряжений sigma_max <= 160 MPa.",
                gost_frame=True,
                gost_stamp={"document_code": "ОМ-ОПТ-01", "title": t, "author": auth},
            )
            .heading("1. Варьируемые и фиксированные параметры")
            .define("L := 4 m")
            .define("q := 12 kN/m")
            .define("rho := 7850 kg/m^3")
            .define("b := 120 mm")
            .define("h := 300 mm")
            .heading("2. Целевая функция (масса) и ограничение прочности")
            .define_eval("M_max := q * L^2 / 8", unit="kN*m")
            .define_eval("W_x := b * h^2 / 6", unit="cm^3")
            .define_eval("sigma_max := M_max / W_x", unit="MPa")
            .define_eval("mass := rho * b * h * L", unit="kg")
            .define_eval("ok_stress := sigma_max <= 160 MPa")
            .evaluate()
        )

    raise ValueError(f"Unknown scaffold template '{template}'. Available: {', '.join(SCAFFOLD_CATALOG.keys())}")


def _write_batch_variants_xlsx(out_path: pathlib.Path) -> pathlib.Path:
    """Create a starter business-styled `variants.xlsx` compatible with `openmath batch --variants`."""
    summary_rows = [
        {
            "variant": "Вариант 1 (L=4m, q=15)",
            "inputs": {
                "L": {"value": 4.0, "units": "m"},
                "q": {"value": 15.0, "units": "kN/m"},
                "W_x": {"value": 200.0, "units": "cm^3"},
            },
            "outputs": {},
        },
        {
            "variant": "Вариант 2 (L=5m, q=18)",
            "inputs": {
                "L": {"value": 5.0, "units": "m"},
                "q": {"value": 18.0, "units": "kN/m"},
                "W_x": {"value": 250.0, "units": "cm^3"},
            },
            "outputs": {},
        },
        {
            "variant": "Вариант 3 (L=6m, q=22)",
            "inputs": {
                "L": {"value": 6.0, "units": "m"},
                "q": {"value": 22.0, "units": "kN/m"},
                "W_x": {"value": 360.0, "units": "cm^3"},
            },
            "outputs": {},
        },
    ]
    return write_summary_xlsx(out_path, summary_rows, sheet_name="Variants")


def scaffold_project(
    template: str,
    output_path: str | pathlib.Path,
    *,
    title: str | None = None,
    author: str | None = None,
) -> dict[str, Any]:
    """Generate a ready-to-use OpenMath `.omath.json` starter sheet (plus companion files if applicable)."""
    key = str(template).strip().lower()
    if key not in SCAFFOLD_CATALOG:
        raise ValueError(f"Unknown scaffold template '{template}'. Available: {', '.join(SCAFFOLD_CATALOG.keys())}")

    out = pathlib.Path(output_path)
    if out.is_dir() or not out.suffix:
        out_dir = out
        out_dir.mkdir(parents=True, exist_ok=True)
        sheet_path = out_dir / f"{key}.omath.json"
    else:
        sheet_path = out
        sheet_path.parent.mkdir(parents=True, exist_ok=True)
        out_dir = sheet_path.parent

    cfg = load_project_config(out_dir)
    eff_author = author if author is not None else (cfg.author or None)
    sheet = _build_template_sheet(key, title=title, author=eff_author)
    if cfg.source_path:
        sheet.worksheet.page_settings.gost_frame = cfg.gost_frame
        sheet.worksheet.page_settings.include_title_page = cfg.include_title_page
        sheet.worksheet.page_settings.precision = cfg.precision
        if cfg.organization and not sheet.worksheet.page_settings.gost_stamp.organization:
            sheet.worksheet.page_settings.gost_stamp.organization = cfg.organization
        if cfg.checker and not sheet.worksheet.page_settings.gost_stamp.checker:
            sheet.worksheet.page_settings.gost_stamp.checker = cfg.checker
        if cfg.author and not sheet.worksheet.page_settings.gost_stamp.author:
            sheet.worksheet.page_settings.gost_stamp.author = cfg.author
    saved_sheet = sheet.to_json(sheet_path)
    assert isinstance(saved_sheet, pathlib.Path)

    created_files = [str(saved_sheet)]
    variants_path: pathlib.Path | None = None
    if key == "batch-study":
        variants_path = _write_batch_variants_xlsx(out_dir / "variants.xlsx")
        created_files.append(str(variants_path))

    return {
        "template": key,
        "title": sheet.worksheet.title,
        "sheet_path": str(saved_sheet),
        "variants_path": str(variants_path) if variants_path else None,
        "created_files": created_files,
        "region_count": len(sheet.worksheet.regions),
    }
