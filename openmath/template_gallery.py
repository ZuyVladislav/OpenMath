"""Curated gallery of 16 practical engineering worksheet templates with GOST 2.104 export helpers."""

from __future__ import annotations

import os
import pathlib
import sys
from dataclasses import dataclass
from typing import Any

from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx, validate_docx_ooxml
from openmath.exporters.pdf_exporter import export_pdf
from openmath.models import Worksheet


@dataclass(frozen=True)
class TemplateSpec:
    id: str
    filename: str
    category: str
    title: str
    gost_code: str
    standard_ref: str


INDUSTRIAL_TEMPLATES: tuple[TemplateSpec, ...] = (
    TemplateSpec("beam_sopromat", "beam_bending_sopromat.omath.json", "Балки и рамы", "Расчёт стальной балки на изгиб и прогиб", "ОМ-БЛ-01", "СП 16.13330"),
    TemplateSpec("truss_2d", "fem_truss_2d_bridge.omath.json", "Фермы", "Плоская мостовая ферма (2D МКЭ)", "ОМ-ФР-02", "СП 16.13330"),
    TemplateSpec("shaft_design", "shaft_machine_design.omath.json", "Валы", "Проектный и проверочный расчёт вала", "ОМ-ВЛ-03", "ГОСТ 21354"),
    TemplateSpec("bearing_l10", "bearing_l10_life_gost.omath.json", "Подшипники", "Ресурс шарикоподшипника L10h", "ОМ-ПШ-04", "ГОСТ 8338 / ISO 281"),
    TemplateSpec("gear_gost", "gear_drive_gost21354.omath.json", "Шестерни", "Цилиндрическая зубчатая передача", "ОМ-ЗП-05", "ГОСТ 21354"),
    TemplateSpec("bolt_flange", "gost_bolt_flange_joint.omath.json", "Соединения", "Болтовое фланцевое соединение", "ОМ-СД-06", "СП 16 / ГОСТ Р"),
    TemplateSpec("pressure_vessel", "pressure_vessel_gost34233.omath.json", "Сосуды", "Обечайка сосуда под давлением", "ОМ-СС-07", "ГОСТ 34233.2"),
    TemplateSpec("heat_exchanger", "shell_tube_heat_exchanger.omath.json", "Теплообмен", "Кожухотрубный теплообменник", "ОМ-ТО-08", "ГОСТ 15118"),
    TemplateSpec("hydraulics", "hydraulics_darcy_weisbach.omath.json", "Гидравлика", "Гидравлический расчёт трубопровода", "ОМ-ГД-09", "Дарси-Вейсбах"),
    TemplateSpec("electrical_3ph", "electrical_cable_pue_3ph.omath.json", "Электропривод", "Выбор кабеля 3-фазной сети (ПУЭ)", "ОМ-ЭЛ-10", "ПУЭ-7"),
    TemplateSpec("rc_beam", "rc_beam_sp63_design.omath.json", "Железобетон", "Изгибаемый ЖБ-элемент по прочности", "ОМ-ЖБ-11", "СП 63.13330"),
    TemplateSpec("plate_fem", "fem_plate_2d_von_mises.omath.json", "МКЭ плиты", "Плоская задача МКЭ (Мизес)", "ОМ-МК-12", "Теория упругости"),
    TemplateSpec("frame_3d", "fem_frame_3d_gantry_crane.omath.json", "Рамы 3D", "3D-рама козлового крана", "ОМ-РМ-13", "СП 16 / ГОСТ 32575"),
    TemplateSpec("column_base", "steel_column_baseplate_sp16.omath.json", "Базы колонн", "Опорная плита стальной колонны", "ОМ-БК-14", "СП 16.13330"),
    TemplateSpec("fatigue_shaft", "fatigue_shaft_weibull.omath.json", "Надёжность", "Усталостная долговечность (Вейбулл)", "ОМ-УС-15", "ГОСТ 25.504"),
    TemplateSpec("turbine_lame", "turbine_disk_lame_and_neuber.omath.json", "Роторы", "Вращающийся диск (Ламе и Нейбер)", "ОМ-РТ-16", "ГОСТ 34233"),
)


def _examples_dir() -> pathlib.Path:
    env_root = os.environ.get("OPENMATH_ROOT", "").strip()
    if env_root and (pathlib.Path(env_root) / "examples").is_dir():
        return pathlib.Path(env_root) / "examples"
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        cand = pathlib.Path(getattr(sys, "_MEIPASS")) / "examples"
        if cand.is_dir():
            return cand
    return pathlib.Path(__file__).resolve().parent.parent / "examples"


def list_industrial_templates() -> list[TemplateSpec]:
    """Return the curated list of 16 industrial engineering templates."""
    return list(INDUSTRIAL_TEMPLATES)


def load_industrial_template(template_id: str, *, gost_frame: bool = True) -> Worksheet:
    """Load, apply GOST 2.104 stamp metadata, and evaluate a curated template worksheet."""
    spec = next((s for s in INDUSTRIAL_TEMPLATES if s.id == template_id), None)
    if spec is None:
        raise KeyError(f"Unknown industrial template: {template_id}")
    path = _examples_dir() / spec.filename
    ws = Worksheet.model_validate_json(path.read_text(encoding="utf-8"))
    if gost_frame:
        ws.page_settings.gost_frame = True
        if not ws.page_settings.gost_stamp.document_code:
            ws.page_settings.gost_stamp.document_code = spec.gost_code
        if not ws.page_settings.gost_stamp.title:
            ws.page_settings.gost_stamp.title = spec.title
    return evaluate_worksheet(ws)


def export_template_gost_package(template_id: str, out_dir: str | pathlib.Path) -> dict[str, Any]:
    """Export a curated template to both GOST 2.104 PDF and clean OMML DOCX and audit OOXML."""
    out_p = pathlib.Path(out_dir)
    out_p.mkdir(parents=True, exist_ok=True)
    ws = load_industrial_template(template_id, gost_frame=True)
    pdf_path = out_p / f"{template_id}.pdf"
    docx_path = out_p / f"{template_id}.docx"
    export_pdf(ws, pdf_path)
    export_docx(ws, docx_path)
    audit = validate_docx_ooxml(docx_path)
    eval_errors = [r.id for r in ws.regions if r.result and not r.result.ok]
    return {
        "template_id": template_id,
        "pdf_path": str(pdf_path),
        "pdf_bytes": pdf_path.stat().st_size,
        "docx_path": str(docx_path),
        "docx_bytes": docx_path.stat().st_size,
        "docx_audit": audit,
        "eval_errors": eval_errors,
    }
