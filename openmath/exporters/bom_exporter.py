"""Automatic Bill of Materials (BOM) / GOST Specification exporter for OpenMath worksheets.

Extracts engineering bill-of-materials entries from an evaluated ``Worksheet``:
1. Explicit BOM / Specification tables (`table_name` matching BOM / Спецификация / Ведомость)
2. Catalog standard calls in math regions:
   - Rolled profiles (`gost_ibeam`, `gost_channel`, `gost_angle`, `gost_pipe`, `gost_box`, `eurocode_ipe`/`hea`/`heb`)
   - Bearings (`gost_bearing`)
   - Pipeline flanges (`gost_flange`)
   - Electric motors (`motor_air_pick`)
   - Fasteners / bolts (`gost_bolt`, `gost_thread`, `gost_key`)
   - Rebar selections (`sp63_pick_rebar`)
3. Evaluated mass/length summary variables (`m_beam`, `mass`, `m_total`, etc.)

Exports monochrome CSV (UTF-8-SIG, `;`) and strict monochrome XLSX (openpyxl, 0% GPL).
"""

from __future__ import annotations

import csv
import io
import pathlib
import re
import zipfile
from typing import Any

from lxml import etree
from pydantic import BaseModel, Field

from openmath.engine.evaluator import evaluate_worksheet
from openmath.excel_io import _CT_NS, _R_NS, _REL_NS, _SS_NS, _build_business_styles_xml
from openmath.exporters.xlsx_exporter import _build_sheet_xml
from openmath.models import Worksheet

_CALL_RE = re.compile(
    r"\b("
    r"gost_ibeam|двутавр|gost_channel|швеллер|gost_angle|уголок|gost_pipe|труба|"
    r"gost_box|профиль_труба|eurocode_ipe|eurocode_hea|eurocode_heb|"
    r"gost_bearing|подшипник|gost_flange|фланец_гост|motor_air_pick|двигатель_аир|"
    r"gost_bolt|болт|gost_thread|резьба|gost_key|шпонка|sp63_pick_rebar|сп63_подбор_арматуры"
    r")\s*\(([^)]*)\)",
    re.IGNORECASE,
)

_CATALOG_META: dict[str, tuple[str, str]] = {
    "gost_ibeam": ("ГОСТ 8239-89", "Двутавр стальной горячекатаный"),
    "двутавр": ("ГОСТ 8239-89", "Двутавр стальной горячекатаный"),
    "gost_channel": ("ГОСТ 8240-97", "Швеллер стальной горячекатаный"),
    "швеллер": ("ГОСТ 8240-97", "Швеллер стальной горячекатаный"),
    "gost_angle": ("ГОСТ 8509-93", "Уголок стальной равнополочный"),
    "уголок": ("ГОСТ 8509-93", "Уголок стальной равнополочный"),
    "gost_pipe": ("ГОСТ 10704-91", "Труба стальная круглая"),
    "труба": ("ГОСТ 10704-91", "Труба стальная круглая"),
    "gost_box": ("ГОСТ 30245-2003", "Труба стальная профильная"),
    "профиль_труба": ("ГОСТ 30245-2003", "Труба стальная профильная"),
    "eurocode_ipe": ("EN 10365 / Eurocode 3", "Двутавр IPE"),
    "eurocode_hea": ("EN 10365 / Eurocode 3", "Двутавр HEA"),
    "eurocode_heb": ("EN 10365 / Eurocode 3", "Двутавр HEB"),
    "gost_bearing": ("ГОСТ 8338-75", "Подшипник шариковый радиальный"),
    "подшипник": ("ГОСТ 8338-75", "Подшипник шариковый радиальный"),
    "gost_flange": ("ГОСТ 33259-2015", "Фланец стальной"),
    "фланец_гост": ("ГОСТ 33259-2015", "Фланец стальной"),
    "motor_air_pick": ("ГОСТ Р 51689", "Электродвигатель асинхронный АИР"),
    "двигатель_аир": ("ГОСТ Р 51689", "Электродвигатель асинхронный АИР"),
    "gost_bolt": ("ГОСТ 7798-70", "Болт с шестигранной головкой"),
    "болт": ("ГОСТ 7798-70", "Болт с шестигранной головкой"),
    "gost_thread": ("ГОСТ 24705-2004", "Резьбовое соединение метрическое"),
    "резьба": ("ГОСТ 24705-2004", "Резьбовое соединение метрическое"),
    "gost_key": ("ГОСТ 23360-78", "Шпонка призматическая"),
    "шпонка": ("ГОСТ 23360-78", "Шпонка призматическая"),
    "sp63_pick_rebar": ("ГОСТ 34028-2016 / СП 63", "Стержни арматурные продольные"),
    "сп63_подбор_арматуры": ("ГОСТ 34028-2016 / СП 63", "Стержни арматурные продольные"),
}


class BomItem(BaseModel):
    pos: int
    designation: str = ""
    name: str
    qty: float = 1.0
    unit_mass_kg: float | None = None
    total_mass_kg: float | None = None
    note: str = ""


class BomReport(BaseModel):
    title: str
    total_items: int
    total_mass_kg: float
    items: list[BomItem] = Field(default_factory=list)


def _safe_float(val: Any) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    try:
        return float(str(val).replace(",", ".").strip())
    except Exception:
        return None


def _clean_arg_token(raw: str) -> str:
    return raw.strip().strip("'\"")


def extract_bom(worksheet: Worksheet, *, auto_evaluate: bool = True) -> BomReport:
    """Extract a structured GOST Bill of Materials (Specification) from an OpenMath worksheet."""
    ws = evaluate_worksheet(worksheet) if auto_evaluate else worksheet

    # Pre-collect evaluated scalar aliases for cross-referencing parameters & masses
    eval_map: dict[str, tuple[Any, str]] = {}
    for r in ws.sorted_regions():
        if r.kind == "math" and r.result and r.result.ok:
            key = r.alias or (r.expression.split(":=", 1)[0].strip() if ":=" in (r.expression or "") else "")
            if key:
                eval_map[key] = (r.result.value, r.result.unit or "")

    items: list[BomItem] = []
    seen_keys: set[tuple[str, str]] = set()

    # 1. Explicit BOM / Specification tables
    for r in ws.sorted_regions():
        if r.kind != "table":
            continue
        tname = (r.table_name or "").lower()
        hdrs_low = [h.lower() for h in (r.headers or [])]
        is_bom_table = any(k in tname for k in ("bom", "spec", "специфик", "ведомост", "материал")) or any(
            any(k in h for k in ("наименован", "обозначен", "designation", "part", "item")) for h in hdrs_low
        )
        if not is_bom_table:
            continue
        for row in r.rows or []:
            if not row:
                continue
            name_val = str(row[1] if len(row) > 1 else row[0]).strip()
            des_val = str(row[0]).strip() if len(row) > 1 else ""
            qty_val = _safe_float(row[2]) if len(row) > 2 else 1.0
            umass = _safe_float(row[3]) if len(row) > 3 else None
            tmass = (umass * (qty_val or 1.0)) if umass is not None else None
            note_val = str(row[4]).strip() if len(row) > 4 else f"Таблица: {r.table_name or r.id}"
            items.append(
                BomItem(
                    pos=len(items) + 1,
                    designation=des_val,
                    name=name_val or "Позиция",
                    qty=qty_val if qty_val is not None else 1.0,
                    unit_mass_kg=round(umass, 3) if umass is not None else None,
                    total_mass_kg=round(tmass, 3) if tmass is not None else None,
                    note=note_val,
                )
            )

    # 2. Engineering catalog calls in math regions
    for r in ws.sorted_regions():
        if r.kind != "math" or not r.expression:
            continue
        for m in _CALL_RE.finditer(r.expression):
            fn_raw = m.group(1).lower()
            args_raw = [a.strip() for a in m.group(2).split(",") if a.strip()]
            gost_std, base_label = _CATALOG_META.get(fn_raw, ("ГОСТ", fn_raw))

            first_arg = _clean_arg_token(args_raw[0]) if args_raw else ""
            # Resolve variable name in first argument if evaluated
            if first_arg in eval_map and isinstance(eval_map[first_arg][0], (int, float, str)):
                val_arg, u_arg = eval_map[first_arg]
                if isinstance(val_arg, float) and val_arg.is_integer():
                    first_disp = f"{int(val_arg)} {u_arg}".strip()
                else:
                    first_disp = f"{val_arg} {u_arg}".strip()
            else:
                first_disp = first_arg

            item_name = f"{base_label} {first_disp}".strip()
            qty = 1.0
            unit_mass: float | None = None
            note_parts: list[str] = []

            if fn_raw in ("sp63_pick_rebar", "сп63_подбор_арматуры"):
                if len(args_raw) >= 2:
                    q_parsed = _safe_float(_clean_arg_token(args_raw[1]))
                    if q_parsed:
                        qty = q_parsed
                if r.result and r.result.ok and r.result.unit == "mm":
                    item_name = f"{base_label} Ø{r.result.display_value} мм"
            elif fn_raw in ("gost_flange", "фланец_гост") and len(args_raw) >= 2:
                pn_s = _clean_arg_token(args_raw[1])
                item_name = f"{base_label} DN{first_disp} PN{pn_s}"
            elif fn_raw in ("motor_air_pick", "двигатель_аир"):
                if r.result and r.result.ok and isinstance(r.result.value, str):
                    item_name = f"{base_label} {r.result.value}"
                else:
                    item_name = f"{base_label} ({first_disp})"

            if r.result and r.result.ok:
                u = (r.result.unit or "").lower()
                if u == "kg" and isinstance(r.result.value, (int, float)):
                    unit_mass = float(r.result.value)
                elif u in ("kg/m", "kg / m") and isinstance(r.result.value, (int, float)):
                    note_parts.append(f"m = {r.result.display_value} {r.result.unit}")
                else:
                    note_parts.append(f"{r.alias or r.id} = {r.result.display_value} {r.result.unit}".strip())

            dedup_key = (gost_std, item_name)
            if dedup_key in seen_keys:
                # Update mass/note on existing item if discovered on a second call
                for existing in items:
                    if (existing.designation, existing.name) == dedup_key:
                        if unit_mass is not None and existing.unit_mass_kg is None:
                            existing.unit_mass_kg = round(unit_mass, 3)
                            existing.total_mass_kg = round(unit_mass * existing.qty, 3)
                        if note_parts and note_parts[0] not in existing.note:
                            existing.note = "; ".join(p for p in [existing.note, *note_parts] if p)
                continue

            seen_keys.add(dedup_key)
            items.append(
                BomItem(
                    pos=len(items) + 1,
                    designation=gost_std,
                    name=item_name,
                    qty=qty,
                    unit_mass_kg=round(unit_mass, 3) if unit_mass is not None else None,
                    total_mass_kg=round(unit_mass * qty, 3) if unit_mass is not None else None,
                    note="; ".join(note_parts),
                )
            )

    # 3. Standalone evaluated mass variables (m_beam, mass, m_total, etc.)
    for var_name, (val, unit) in eval_map.items():
        if unit.lower() == "kg" and isinstance(val, (int, float)) and val > 0:
            if any(k in var_name.lower() for k in ("mass", "m_", "weight", "масс")):
                dedup = ("Расчет", f"Расчетная масса ({var_name})")
                if dedup not in seen_keys:
                    seen_keys.add(dedup)
                    items.append(
                        BomItem(
                            pos=len(items) + 1,
                            designation="Расчет",
                            name=f"Расчетная масса ({var_name})",
                            qty=1.0,
                            unit_mass_kg=round(float(val), 3),
                            total_mass_kg=round(float(val), 3),
                            note=f"{var_name} = {round(float(val), 3)} kg",
                        )
                    )

    total_mass = round(sum(it.total_mass_kg or 0.0 for it in items), 3)
    return BomReport(
        title=ws.title or "Спецификация",
        total_items=len(items),
        total_mass_kg=total_mass,
        items=items,
    )


def bom_to_csv(report: BomReport) -> str:
    """Render a ``BomReport`` as UTF-8 CSV (semicolon-delimited for Russian Excel)."""
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\n")
    writer.writerow(["Поз.", "Обозначение / ГОСТ", "Наименование", "Кол-во", "Масса ед., кг", "Масса общ., кг", "Примечание"])
    for it in report.items:
        writer.writerow(
            [
                it.pos,
                it.designation,
                it.name,
                it.qty,
                "" if it.unit_mass_kg is None else it.unit_mass_kg,
                "" if it.total_mass_kg is None else it.total_mass_kg,
                it.note,
            ]
        )
    return buf.getvalue()


def bom_to_xlsx_bytes(report: BomReport) -> bytes:
    """Render a strict monochrome GOST Specification Excel (.xlsx) workbook (pure OOXML, 0 GPL)."""
    rows: list[list[Any]] = [
        ["Поз.", "Обозначение / ГОСТ", "Наименование", "Кол-во", "Масса ед., кг", "Масса общ., кг", "Примечание"]
    ]
    for it in report.items:
        rows.append(
            [
                it.pos,
                it.designation,
                it.name,
                it.qty,
                "" if it.unit_mass_kg is None else it.unit_mass_kg,
                "" if it.total_mass_kg is None else it.total_mass_kg,
                it.note,
            ]
        )
    rows.append(["", "", "Итого масса, кг", "", "", report.total_mass_kg, report.title])

    sheet_xml = _build_sheet_xml(rows, header_row_indices={1, len(rows)}, freeze_top=True, add_autofilter=True)

    wb = etree.Element(f"{{{_SS_NS}}}workbook", nsmap={None: _SS_NS, "r": _R_NS})
    sheets_el = etree.SubElement(wb, f"{{{_SS_NS}}}sheets")
    sh_el = etree.SubElement(sheets_el, f"{{{_SS_NS}}}sheet", name="Спецификация", sheetId="1")
    sh_el.set(f"{{{_R_NS}}}id", "rId1")

    wb_rels = etree.Element(f"{{{_REL_NS}}}Relationships", nsmap={None: _REL_NS})
    etree.SubElement(
        wb_rels,
        f"{{{_REL_NS}}}Relationship",
        Id="rId1",
        Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet",
        Target="worksheets/sheet1.xml",
    )
    etree.SubElement(
        wb_rels,
        f"{{{_REL_NS}}}Relationship",
        Id="rId2",
        Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles",
        Target="styles.xml",
    )

    root_rels = etree.Element(f"{{{_REL_NS}}}Relationships", nsmap={None: _REL_NS})
    etree.SubElement(
        root_rels,
        f"{{{_REL_NS}}}Relationship",
        Id="rId1",
        Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
        Target="xl/workbook.xml",
    )

    ct = etree.Element(f"{{{_CT_NS}}}Types", nsmap={None: _CT_NS})
    etree.SubElement(ct, f"{{{_CT_NS}}}Default", Extension="rels", ContentType="application/vnd.openxmlformats-package.relationships+xml")
    etree.SubElement(ct, f"{{{_CT_NS}}}Default", Extension="xml", ContentType="application/xml")
    etree.SubElement(ct, f"{{{_CT_NS}}}Override", PartName="/xl/workbook.xml", ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml")
    etree.SubElement(ct, f"{{{_CT_NS}}}Override", PartName="/xl/styles.xml", ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml")
    etree.SubElement(ct, f"{{{_CT_NS}}}Override", PartName="/xl/worksheets/sheet1.xml", ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml")

    def _ser(el: etree._Element) -> bytes:
        return etree.tostring(el, xml_declaration=True, encoding="UTF-8", standalone=True)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _ser(ct))
        zf.writestr("_rels/.rels", _ser(root_rels))
        zf.writestr("xl/workbook.xml", _ser(wb))
        zf.writestr("xl/_rels/workbook.xml.rels", _ser(wb_rels))
        zf.writestr("xl/styles.xml", _build_business_styles_xml())
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


def bom_to_docx_bytes(report: BomReport, *, author: str = "") -> bytes:
    """Render a strict monochrome GOST Specification Word (.docx) document (0 shading, Word 365 compliant)."""
    from openmath.exporters.docx_exporter import (
        CT_NS,
        DOC_NSMAP,
        MC_NS,
        REL_NS,
        W_NS,
        _add_blank_line,
        _add_run,
        _add_table,
        _build_app_xml,
        _build_core_xml,
        _build_font_table_xml,
        _build_settings_xml,
        _build_styles_xml,
        _make_p,
        _xml_standalone,
    )

    _W = f"{{{W_NS}}}"
    doc = etree.Element(f"{_W}document", nsmap=DOC_NSMAP)
    doc.set(f"{{{MC_NS}}}Ignorable", "w14")
    body = etree.SubElement(doc, f"{_W}body")

    tp = _make_p(body, jc="center", space_before=0, space_after=160, keep_next=True)
    _add_run(tp, f"СПЕЦИФИКАЦИЯ (ВЕДОМОСТЬ МАТЕРИАЛОВ) — {report.title}", bold=True, size_pt=13.0)

    cap = _make_p(body, jc="left", space_before=80, space_after=60, keep_next=True)
    _add_run(cap, "Таблица 1 — Ведомость материалов и комплектующих (ГОСТ)", bold=True, size_pt=11.5)

    headers = ["Поз.", "Обозначение / ГОСТ", "Наименование", "Кол-во", "Масса ед., кг", "Масса общ., кг", "Примечание"]
    rows: list[list[Any]] = []
    for it in report.items:
        rows.append(
            [
                it.pos,
                it.designation,
                it.name,
                it.qty,
                "" if it.unit_mass_kg is None else it.unit_mass_kg,
                "" if it.total_mass_kg is None else it.total_mass_kg,
                it.note,
            ]
        )
    if not rows:
        rows.append(["—", "—", "Позиции спецификации не обнаружены", "0", "", "", ""])

    _add_table(body, headers, rows)
    _add_blank_line(body)

    sp = _make_p(body, jc="left", space_before=40, space_after=120)
    _add_run(
        sp,
        f"Всего позиций: {report.total_items}. Суммарная расчётная масса: {report.total_mass_kg:.3f} кг.",
        bold=True,
        size_pt=11.5,
    )

    sect = etree.SubElement(body, f"{_W}sectPr")
    pgsz = etree.SubElement(sect, f"{_W}pgSz")
    pgsz.set(f"{_W}w", "11906")
    pgsz.set(f"{_W}h", "16838")
    pgmar = etree.SubElement(sect, f"{_W}pgMar")
    pgmar.set(f"{_W}top", "1134")
    pgmar.set(f"{_W}right", "850")
    pgmar.set(f"{_W}bottom", "1134")
    pgmar.set(f"{_W}left", "1417")
    pgmar.set(f"{_W}header", "708")
    pgmar.set(f"{_W}footer", "708")
    pgmar.set(f"{_W}gutter", "0")
    etree.SubElement(sect, f"{_W}cols").set(f"{_W}space", "720")

    ct_root = etree.Element(f"{{{CT_NS}}}Types", nsmap={None: CT_NS})
    for ext, ctype in (
        ("rels", "application/vnd.openxmlformats-package.relationships+xml"),
        ("xml", "application/xml"),
    ):
        d = etree.SubElement(ct_root, f"{{{CT_NS}}}Default")
        d.set("Extension", ext)
        d.set("ContentType", ctype)
    for part, ctype in (
        ("/word/document.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"),
        ("/word/styles.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"),
        ("/word/settings.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"),
        ("/word/fontTable.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.fontTable+xml"),
        ("/docProps/core.xml", "application/vnd.openxmlformats-package.core-properties+xml"),
        ("/docProps/app.xml", "application/vnd.openxmlformats-officedocument.extended-properties+xml"),
    ):
        ov = etree.SubElement(ct_root, f"{{{CT_NS}}}Override")
        ov.set("PartName", part)
        ov.set("ContentType", ctype)

    pkg_rels = etree.Element(f"{{{REL_NS}}}Relationships", nsmap={None: REL_NS})
    for rid, rtype, tgt in (
        ("rId1", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument", "word/document.xml"),
        ("rId2", "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties", "docProps/core.xml"),
        ("rId3", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties", "docProps/app.xml"),
    ):
        rel = etree.SubElement(pkg_rels, f"{{{REL_NS}}}Relationship")
        rel.set("Id", rid)
        rel.set("Type", rtype)
        rel.set("Target", tgt)

    d_rels = etree.Element(f"{{{REL_NS}}}Relationships", nsmap={None: REL_NS})
    for rid, rtype, tgt in (
        ("rId1", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles", "styles.xml"),
        ("rId2", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings", "settings.xml"),
        ("rId3", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/fontTable", "fontTable.xml"),
    ):
        rel = etree.SubElement(d_rels, f"{{{REL_NS}}}Relationship")
        rel.set("Id", rid)
        rel.set("Type", rtype)
        rel.set("Target", tgt)

    meta_ws = Worksheet(title=f"Спецификация — {report.title}", author=author)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _xml_standalone(ct_root))
        zf.writestr("_rels/.rels", _xml_standalone(pkg_rels))
        zf.writestr("docProps/core.xml", _build_core_xml(meta_ws))
        zf.writestr("docProps/app.xml", _build_app_xml())
        zf.writestr("word/document.xml", _xml_standalone(doc))
        zf.writestr("word/_rels/document.xml.rels", _xml_standalone(d_rels))
        zf.writestr("word/styles.xml", _build_styles_xml())
        zf.writestr("word/settings.xml", _build_settings_xml())
        zf.writestr("word/fontTable.xml", _build_font_table_xml())
    return buf.getvalue()


def export_bom(
    worksheet: Worksheet,
    out_path: str | pathlib.Path,
    *,
    auto_evaluate: bool = True,
) -> tuple[pathlib.Path, BomReport]:
    """Export worksheet BOM to `.csv`, `.xlsx`, `.docx`, or `.json` based on file extension."""
    rep = extract_bom(worksheet, auto_evaluate=auto_evaluate)
    dst = pathlib.Path(out_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    suf = dst.suffix.lower()
    if suf == ".csv":
        dst.write_text("\ufeff" + bom_to_csv(rep), encoding="utf-8", newline="")
    elif suf == ".xlsx":
        dst.write_bytes(bom_to_xlsx_bytes(rep))
    elif suf == ".docx":
        dst.write_bytes(bom_to_docx_bytes(rep, author=worksheet.author or ""))
    elif suf == ".json":
        dst.write_text(rep.model_dump_json(indent=2), encoding="utf-8", newline="\n")
    else:
        raise ValueError(f"Unsupported BOM output format '{suf}'. Expected .csv, .xlsx, .docx, or .json.")
    return dst, rep
