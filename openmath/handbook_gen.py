"""Automated engineering function reference generator (`openmath handbook` -> `docs/FUNCTION_REFERENCE.md`).

Introspects all registered OpenMath engineering standards, GOST/SP/Eurocode catalogs,
FEM/statistics/control/economics/reliability modules, and core math builtins to build
an always-up-to-date categorized Markdown reference (0 local paths, 0 GPL).
"""

from __future__ import annotations

import inspect
import pathlib
from collections import defaultdict
from typing import Any

from openmath import __version__

_MODULE_SECTIONS: dict[str, tuple[int, str]] = {
    "openmath.engine.gost_catalog": (1, "ГОСТ прокат, болты и стали (GOST 8239/8240/8509/10704/30245/7798)"),
    "openmath.standards.eurocode3": (2, "Eurocode 3 (EN 1993: IPE, HEA, HEB, стали S235–S460)"),
    "openmath.standards.sections": (3, "Геометрические характеристики сечений (прямоугольник, круг, труба, тавр, короб)"),
    "openmath.standards.materials": (4, "Конструкционные материалы (стали, алюминий, титан, медь, полимеры)"),
    "openmath.standards.loads_sp20": (5, "Климатические нагрузки СП 20.13330 (снег, ветер, города РФ)"),
    "openmath.standards.concrete_sp63": (6, "Железобетонные конструкции СП 63.13330 (бетон B15–B60, арматура, балки)"),
    "openmath.standards.seismic_sp14": (7, "Сейсмостойкое строительство СП 14.13330 (спектр, сейсмические силы)"),
    "openmath.standards.geotechnics": (8, "Основания и фундаменты СП 22.13330 (Рэнкин, сопротивление грунта)"),
    "openmath.standards.timber_sp64": (9, "Деревянные конструкции СП 64.13330"),
    "openmath.standards.machine_elements": (10, "Детали машин (подшипники ГОСТ 8338 / ISO 281, резьбы, шпонки)"),
    "openmath.standards.gears_belts": (11, "Приводы и передачи (ГОСТ 21354 зубчатые, ГОСТ 1284 ремни, двигатели АИР)"),
    "openmath.standards.machines_hydraulics": (12, "Валы, шлицы ГОСТ 1139 и гидропривод"),
    "openmath.standards.welds_springs": (13, "Сварные швы СП 16 и винтовые пружины ГОСТ 13765"),
    "openmath.standards.pressure_vessels": (14, "Сосуды под давлением ГОСТ 34233.2 / ASME VIII"),
    "openmath.standards.flanges_gost33259": (15, "Фланцы трубопроводов ГОСТ 33259-2015"),
    "openmath.standards.piping_hvac": (16, "Трубопроводы ГОСТ 32388, теплоизоляция и насосы"),
    "openmath.standards.hvac_ducts": (17, "Вентиляция и воздуховоды СП 60 / ASHRAE"),
    "openmath.standards.thermophysics": (18, "Теплофизические свойства воды и сухого воздуха"),
    "openmath.standards.heat_exchangers": (19, "Теплообменные аппараты (LMTD, ε-NTU, Нуссельт, U)"),
    "openmath.standards.steam_aero": (20, "Насыщенный пар IAPWS-IF97, атмосфера МСА, аэродинамика и космонавтика"),
    "openmath.standards.process_energy": (21, "Химтехнология, нефтегаз (Пенг-Робинсон) и ВИЭ / энергоаудит"),
    "openmath.standards.electrical": (22, "Электротехника, кабели ПУЭ и цепи RLC"),
    "openmath.standards.power_systems": (23, "Электроэнергетика (КРМ, токи КЗ МЭК 60909, трансформаторы)"),
    "openmath.standards.vibration": (24, "Вибрация, виброизоляция и промышленная акустика"),
    "openmath.standards.acoustics_sp51": (25, "Строительная акустика СП 51.13330 (затухание, закон массы, Сэбин)"),
    "openmath.standards.em_geo": (26, "ВЧ/ЭМ, оптика, геодезия WGS-84 и 3D-кинематика"),
    "openmath.engine.fem_plate_2d": (27, "2D континуальный МКЭ (CST плоское НДС и фон Мизес)"),
    "openmath.engine.stats_advanced": (28, "Инженерная статистика, проверка гипотез, PCA и сглаживание датчиков"),
    "openmath.engine.engineering_econ": (29, "Технико-экономический анализ (NPV/IRR/LCOE) и надежность ГОСТ 27.002"),
    "openmath.standards.robotics_mechatronics": (30, "Робототехника, ЧПУ (ШВП) и сервоприводы"),
    "openmath.standards.turbomachinery": (31, "Турбомашины, компрессоры, насосы и цикл Брайтона"),
    "openmath.standards.composites_hvac_pro": (32, "Композиты (CLT), тепловые насосы и регулирующая арматура (Kv/Cv)"),
    "openmath.standards.connections_sp16": (33, "Стальные узлы, болты, опорные плиты и устойчивость колонн СП 16.13330"),
    "openmath.standards.building_mep": (34, "Инженерные сети зданий (освещение СП 52, спринклеры СП 485, каналы Маннинга)"),
    "openmath.standards.fits_and_batteries": (35, "Допуски и посадки ГОСТ 25346 / ISO 286 и проектирование АКБ-сборок"),
    "openmath.standards.manufacturing_cnc": (36, "Технология машиностроения (ЧПУ фрезерование, точение и листовая гибка)"),
    "openmath.standards.civil_infra": (37, "Инфраструктура, подпорные стены Рэнкина, дороги СП 34 и гидроудар Жуковского"),
    "openmath.standards.marine_cryo_shield": (38, "Морская остойчивость, криогеника СПГ и лучистый теплообмен с экранами"),
    "openmath.standards.oil_gas_geo": (39, "Нефтегаз (API 5C3, газопроводы Веймута) и свайные фундаменты СП 24.13330"),
    "openmath.standards.additive_metallurgy": (40, "Аддитивное производство (SLM/FDM) и металлургия/свариваемость (IIW/ASTM E140)"),
    "openmath.standards.optics_photonics": (41, "Оптика, лазерная фотоника (гауссовы пучки) и ВОЛС"),
    "openmath.standards.rail_mining_cranes": (42, "Грузоподъемные краны (ГОСТ 33709), контакт колесо-рельс и тяга поездов"),
    "openmath.engine.image_processing": (43, "Обработка изображений и 2D-спектры (READRGB/READBMP, Canny, Sobel, 2D FFT/DCT)"),
    "openmath.engine.wavelets_dsp": (44, "Вейвлеты и цифровая обработка сигналов (DWT/IDWT, FIR, IIR, Butterworth, Chebyshev, PSD)"),
    "openmath.engine.user_efi": (45, "Пользовательские расширения UserEFI (C/Rust/WebAssembly песочница)"),
}


def _is_cyrillic(name: str) -> bool:
    return any("а" <= ch.lower() <= "я" or ch.lower() == "ё" for ch in name)


def _clean_doc_summary(obj: Any) -> str:
    doc = (getattr(obj, "__doc__", "") or "").strip()
    if not doc:
        return "Встроенная инженерная функция OpenMath."
    first_line = doc.splitlines()[0].strip()
    return first_line.replace("|", "\\|")


def collect_handbook_sections() -> list[dict[str, Any]]:
    """Introspect all OpenMath engineering modules and return ordered handbook sections."""
    from openmath.engine.builtins_mathcad import make_mathcad_builtins
    from openmath.engine.gost_catalog import make_gost_builtins

    combined: dict[str, Any] = {}
    combined.update(make_mathcad_builtins())
    combined.update(make_gost_builtins())

    # Group aliases pointing to the same underlying function object per module
    by_mod_fn: dict[str, dict[int, dict[str, Any]]] = defaultdict(dict)

    for name, obj in sorted(combined.items()):
        if not callable(obj):
            continue
        mod = str(getattr(obj, "__module__", "") or "")
        if mod not in _MODULE_SECTIONS:
            continue
        fid = id(obj)
        entry = by_mod_fn[mod].get(fid)
        if entry is None:
            try:
                sig = str(inspect.signature(obj))
            except Exception:
                sig = "(...)"
            entry = {
                "en_names": [],
                "ru_names": [],
                "signature": sig,
                "doc": _clean_doc_summary(obj),
            }
            by_mod_fn[mod][fid] = entry
        if _is_cyrillic(name):
            entry["ru_names"].append(name)
        else:
            entry["en_names"].append(name)

    sections: list[dict[str, Any]] = []
    for mod, (order, title) in sorted(_MODULE_SECTIONS.items(), key=lambda kv: kv[1][0]):
        entries = by_mod_fn.get(mod)
        if not entries:
            continue
        rows: list[dict[str, Any]] = []
        for info in entries.values():
            primary = info["en_names"][0] if info["en_names"] else info["ru_names"][0]
            other_aliases = info["en_names"][1:] + info["ru_names"]
            rows.append(
                {
                    "name": primary,
                    "signature": f"{primary}{info['signature']}",
                    "aliases": other_aliases,
                    "description": info["doc"],
                }
            )
        rows.sort(key=lambda r: r["name"])
        sections.append({"module": mod, "title": title, "functions": rows})

    return sections


def generate_function_reference_markdown() -> str:
    """Render the complete categorized OpenMath Engineering Function Reference in Markdown."""
    sections = collect_handbook_sections()
    total_fns = sum(len(s["functions"]) for s in sections)

    lines: list[str] = [
        "# OpenMath Engineering Function Reference",
        "",
        "Automatically generated reference of built-in OpenMath engineering standards, GOST/SP/Eurocode "
        "catalogs, physics libraries, 2D FEM, statistics, and reliability functions (`openmath handbook`).",
        "",
        f"- **OpenMath version:** `{__version__}`",
        f"- **Domains covered:** **{len(sections)}**",
        f"- **Canonical engineering functions:** **{total_fns}** (plus Russian aliases, full Pint physical-unit support)",
        "",
        "## Table of Contents",
        "",
    ]

    for idx, sec in enumerate(sections, start=1):
        lines.append(f"{idx}. {sec['title']} ({len(sec['functions'])})")

    lines.append("")
    for idx, sec in enumerate(sections, start=1):
        lines.append(f"## {idx}. {sec['title']}")
        lines.append("")
        lines.append("| Function & Signature | RU / Extra Aliases | Description |")
        lines.append("|---|---|---|")
        for fn in sec["functions"]:
            sig_md = f"`{fn['signature']}`".replace("|", "\\|")
            al_md = ", ".join(f"`{a}`" for a in fn["aliases"]) if fn["aliases"] else "-"
            desc_md = fn["description"]
            lines.append(f"| {sig_md} | {al_md} | {desc_md} |")
        lines.append("")

    lines.extend(
        [
            "## Regenerating",
            "",
            "```bash",
            "openmath handbook --write-doc docs/FUNCTION_REFERENCE.md",
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def write_function_reference(out_path: str | pathlib.Path) -> dict[str, Any]:
    """Generate and write `docs/FUNCTION_REFERENCE.md`, returning summary counts."""
    sections = collect_handbook_sections()
    md = generate_function_reference_markdown()
    dst = pathlib.Path(out_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(md, encoding="utf-8", newline="\n")
    return {
        "path": str(dst.name),
        "sections": len(sections),
        "functions": sum(len(s["functions"]) for s in sections),
    }
