"""Structured GOST / SP / ESDP engineering handbook API for OpenMath Studio."""

from __future__ import annotations

from typing import Any

from openmath.engine.gost_catalog import (
    _ALUMINUM_GOST,
    _ANGLE_GOST_8509,
    _BENT_CHANNEL_GOST_8278,
    _BOX_GOST_30245,
    _CHANNEL_GOST_8240,
    _CONCRETE_SP63,
    _IBEAM_GOST_8239,
    _PIPE_GOST_10704,
    _REBAR_SP63,
    _STEEL_GOST,
)
from openmath.standards.fits_and_batteries import (
    _hole_deviations_um,
    _shaft_deviations_um,
    iso286_fit,
)
from openmath.standards.machine_elements import (
    _THREADS_FINE_GOST_8724,
    _THREADS_GOST_24705,
)

# Preferred GOST 25347-2013 / ISO 286 fits in hole-basis system
_PREFERRED_FITS: tuple[tuple[str, str, str], ...] = (
    ("H7", "g6", "Скользящая (с малым зазором)"),
    ("H7", "h6", "Плотная (с минимальным зазором)"),
    ("H7", "f7", "Ходовая (с гарантированным зазором)"),
    ("H8", "f7", "Ходовая универсальная"),
    ("H8", "e8", "Легкоходовая (большой зазор)"),
    ("H7", "js6", "Переходная симметричная"),
    ("H7", "k6", "Переходная плотная"),
    ("H7", "m6", "Переходная напряжённая"),
    ("H7", "n6", "Переходная тугая"),
    ("H7", "p6", "С гарантированным натягом (лёгкая прессовая)"),
    ("H7", "r6", "Прессовая средняя"),
    ("H7", "s6", "Горячепрессовая (тяжёлый натяг)"),
)

_FIT_TYPE_RU = {
    "clearance": "с зазором",
    "transition": "переходная",
    "interference": "с натягом",
}


def compute_gost_fit(nominal_mm: float, hole: str = "H7", shaft: str = "g6") -> dict[str, Any]:
    """Compute GOST 25346 / 25347 limit deviations and clearances/interferences with SI snippets."""
    d_val = float(nominal_mm)
    es_h, ei_h = _hole_deviations_um(d_val, hole)
    es_s, ei_s = _shaft_deviations_um(d_val, shaft)
    s_max = round(es_h - ei_s, 3)
    s_min = round(ei_h - es_s, 3)
    n_max = round(es_s - ei_h, 3)
    n_min = round(ei_s - es_h, 3)
    fit_type = str(iso286_fit(d_val, hole, shaft, "fit_type"))
    d_str = f"{d_val:g}"
    if fit_type == "clearance":
        primary_expr = f'S_max := iso286_fit({d_str}*mm, "{hole}", "{shaft}", "S_max")'
        multi = [
            f"d_nom := {d_str}*mm",
            f'ES_h := iso286_fit(d_nom, "{hole}", "{shaft}", "ES")',
            f'ei_s := iso286_fit(d_nom, "{hole}", "{shaft}", "ei")',
            f'S_max := iso286_fit(d_nom, "{hole}", "{shaft}", "S_max")',
            f'S_min := iso286_fit(d_nom, "{hole}", "{shaft}", "S_min")',
        ]
        summary = (
            f"Ø{d_str} мм ({_FIT_TYPE_RU[fit_type]}): "
            f"ES={es_h:+g}/EI={ei_h:+g}, es={es_s:+g}/ei={ei_s:+g} мкм; "
            f"S_max={s_max:g}, S_min={s_min:g} мкм"
        )
    elif fit_type == "interference":
        primary_expr = f'N_max := iso286_fit({d_str}*mm, "{hole}", "{shaft}", "N_max")'
        multi = [
            f"d_nom := {d_str}*mm",
            f'ES_h := iso286_fit(d_nom, "{hole}", "{shaft}", "ES")',
            f'es_s := iso286_fit(d_nom, "{hole}", "{shaft}", "es")',
            f'N_max := iso286_fit(d_nom, "{hole}", "{shaft}", "N_max")',
            f'N_min := iso286_fit(d_nom, "{hole}", "{shaft}", "N_min")',
        ]
        summary = (
            f"Ø{d_str} мм ({_FIT_TYPE_RU[fit_type]}): "
            f"ES={es_h:+g}/EI={ei_h:+g}, es={es_s:+g}/ei={ei_s:+g} мкм; "
            f"N_max={n_max:g}, N_min={n_min:g} мкм"
        )
    else:
        primary_expr = f'S_max := iso286_fit({d_str}*mm, "{hole}", "{shaft}", "S_max")'
        multi = [
            f"d_nom := {d_str}*mm",
            f'ES_h := iso286_fit(d_nom, "{hole}", "{shaft}", "ES")',
            f'es_s := iso286_fit(d_nom, "{hole}", "{shaft}", "es")',
            f'S_max := iso286_fit(d_nom, "{hole}", "{shaft}", "S_max")',
            f'N_max := iso286_fit(d_nom, "{hole}", "{shaft}", "N_max")',
        ]
        summary = (
            f"Ø{d_str} мм ({_FIT_TYPE_RU[fit_type]}): "
            f"ES={es_h:+g}/EI={ei_h:+g}, es={es_s:+g}/ei={ei_s:+g} мкм; "
            f"S_max={s_max:g}, N_max={n_max:g} мкм"
        )

    return {
        "nominal_mm": d_val,
        "hole": hole,
        "shaft": shaft,
        "fit_type": fit_type,
        "fit_type_ru": _FIT_TYPE_RU.get(fit_type, fit_type),
        "ES_um": round(es_h, 3),
        "EI_um": round(ei_h, 3),
        "es_um": round(es_s, 3),
        "ei_um": round(ei_s, 3),
        "S_max_um": s_max,
        "S_min_um": s_min,
        "N_max_um": n_max,
        "N_min_um": n_min,
        "summary": summary,
        "snippet": primary_expr,
        "multi_snippets": multi,
    }


def _build_rolled_items() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []

    items.append({
        "id": "rolled:pick_ibeam",
        "category": "rolled",
        "subkind": "ibeam",
        "title": "Подбор двутавра по Wx",
        "standard": "ГОСТ 8239-89",
        "summary": "Минимальный номер профиля по требуемому Wx [см³]",
        "snippet": "N_prof := gost_pick_ibeam(210 cm^3)",
        "multi_snippets": [
            "W_req := 210*cm^3",
            "N_prof := gost_pick_ibeam(W_req)",
        ],
        "keywords": "подбор двутавр ibeam wx гост 8239",
    })

    for prof, row in _IBEAM_GOST_8239.items():
        items.append({
            "id": f"rolled:ibeam:{prof}",
            "category": "rolled",
            "subkind": "ibeam",
            "title": f"Двутавр №{prof}",
            "standard": "ГОСТ 8239-89",
            "summary": f"h={row['h']:g} мм, b={row['b']:g} мм, Wx={row['Wx']:g} см³, Ix={row['Ix']:g} см⁴, A={row['A']:g} см², m={row['m']:g} кг/м",
            "snippet": f'W_b := gost_ibeam("{prof}", "Wx")',
            "multi_snippets": [
                f'h_b := gost_ibeam("{prof}", "h")',
                f'A_b := gost_ibeam("{prof}", "A")',
                f'I_x := gost_ibeam("{prof}", "Ix")',
                f'W_x := gost_ibeam("{prof}", "Wx")',
            ],
            "keywords": f"двутавр {prof} ibeam балка прокат гост 8239 wx ix",
        })

    for prof, row in _CHANNEL_GOST_8240.items():
        items.append({
            "id": f"rolled:channel:{prof}",
            "category": "rolled",
            "subkind": "channel",
            "title": f"Швеллер №{prof}П",
            "standard": "ГОСТ 8240-97",
            "summary": f"h={row['h']:g} мм, b={row['b']:g} мм, Wx={row['Wx']:g} см³, Ix={row['Ix']:g} см⁴, m={row['m']:g} кг/м",
            "snippet": f'W_ch := gost_channel("{prof}", "Wx")',
            "multi_snippets": [
                f'h_ch := gost_channel("{prof}", "h")',
                f'A_ch := gost_channel("{prof}", "A")',
                f'I_ch := gost_channel("{prof}", "Ix")',
                f'W_ch := gost_channel("{prof}", "Wx")',
            ],
            "keywords": f"швеллер {prof} channel прокат гост 8240 wx ix",
        })

    for prof, row in _ANGLE_GOST_8509.items():
        disp = prof.replace("x", "×")
        items.append({
            "id": f"rolled:angle:{prof}",
            "category": "rolled",
            "subkind": "angle",
            "title": f"Уголок {disp}",
            "standard": "ГОСТ 8509-93",
            "summary": f"b={row['b']:g} мм, t={row['t']:g} мм, A={row['A']:g} см², Ix={row['Ix']:g} см⁴, m={row['m']:g} кг/м",
            "snippet": f'A_ang := gost_angle("{prof}", "A")',
            "multi_snippets": [
                f'b_ang := gost_angle("{prof}", "b")',
                f'A_ang := gost_angle("{prof}", "A")',
                f'I_ang := gost_angle("{prof}", "Ix")',
                f'i_ang := gost_angle("{prof}", "ix")',
            ],
            "keywords": f"уголок {prof} {disp} angle прокат гост 8509",
        })

    for prof, row in _PIPE_GOST_10704.items():
        disp = prof.replace("x", "×")
        items.append({
            "id": f"rolled:pipe:{prof}",
            "category": "rolled",
            "subkind": "pipe",
            "title": f"Труба Ø{disp}",
            "standard": "ГОСТ 10704-91",
            "summary": f"D={row['D']:g} мм, t={row['t']:g} мм, A={row['A']:g} см², Wx={row['Wx']:g} см³, m={row['m']:g} кг/м",
            "snippet": f'W_pipe := gost_pipe("{prof}", "Wx")',
            "multi_snippets": [
                f'D_p := gost_pipe("{prof}", "D")',
                f't_p := gost_pipe("{prof}", "t")',
                f'A_p := gost_pipe("{prof}", "A")',
                f'W_p := gost_pipe("{prof}", "Wx")',
            ],
            "keywords": f"труба круглая {prof} {disp} pipe прокат гост 10704 8732",
        })

    for prof, row in _BOX_GOST_30245.items():
        disp = prof.replace("x", "×")
        items.append({
            "id": f"rolled:box:{prof}",
            "category": "rolled",
            "subkind": "box",
            "title": f"Труба проф. {disp}",
            "standard": "ГОСТ 30245-2003",
            "summary": f"h×b={row['h']:g}×{row['b']:g} мм, t={row['t']:g} мм, Wx={row['Wx']:g} см³, m={row['m']:g} кг/м",
            "snippet": f'W_box := gost_box("{prof}", "Wx")',
            "multi_snippets": [
                f'A_box := gost_box("{prof}", "A")',
                f'I_box := gost_box("{prof}", "Ix")',
                f'W_box := gost_box("{prof}", "Wx")',
            ],
            "keywords": f"труба профильная квадратная прямоугольная {prof} {disp} box гост 30245",
        })

    for prof, row in _BENT_CHANNEL_GOST_8278.items():
        disp = prof.replace("x", "×")
        items.append({
            "id": f"rolled:bent_channel:{prof}",
            "category": "rolled",
            "subkind": "bent_channel",
            "title": f"Гнутый швеллер {disp}",
            "standard": "ГОСТ 8278-83",
            "summary": f"h={row['h']:g} мм, b={row['b']:g} мм, t={row['t']:g} мм, Wx={row['Wx']:g} см³",
            "snippet": f'W_bch := gost_bent_channel("{prof}", "Wx")',
            "multi_snippets": [
                f'A_bch := gost_bent_channel("{prof}", "A")',
                f'I_bch := gost_bent_channel("{prof}", "Ix")',
                f'W_bch := gost_bent_channel("{prof}", "Wx")',
            ],
            "keywords": f"гнутый швеллер {prof} {disp} гост 8278",
        })

    return items


def _build_fit_items(nominal_mm: float) -> list[dict[str, Any]]:
    d_clamped = max(1.0, min(500.0, float(nominal_mm)))
    items: list[dict[str, Any]] = []
    for hole, shaft, desc in _PREFERRED_FITS:
        fit = compute_gost_fit(d_clamped, hole, shaft)
        items.append({
            "id": f"fits:{hole}/{shaft}",
            "category": "fits",
            "subkind": fit["fit_type"],
            "title": f"Посадка {hole}/{shaft} — {desc}",
            "standard": "ГОСТ 25346 / 25347 (ЕСДП)",
            "summary": fit["summary"],
            "snippet": fit["snippet"],
            "multi_snippets": fit["multi_snippets"],
            "keywords": f"посадка допуск есдп {hole}/{shaft} {hole} {shaft} {desc} {fit['fit_type_ru']} гост 25346 25347 iso 286",
            "fit": fit,
        })
    return items


def _build_thread_items() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for code, row in _THREADS_GOST_24705.items():
        items.append({
            "id": f"threads:coarse:{code}",
            "category": "threads",
            "subkind": "coarse",
            "title": f"Резьба {code} (крупный шаг)",
            "standard": "ГОСТ 24705 / 8724",
            "summary": f"P={row['P']:g} мм, d1={row['d1']:g} мм, d2={row['d2']:g} мм, As={row['As']:g} мм²",
            "snippet": f'A_s := gost_thread("{code}", "As")',
            "multi_snippets": [
                f'd_th := gost_thread("{code}", "d")',
                f'P_th := gost_thread("{code}", "P")',
                f'd_1 := gost_thread("{code}", "d1")',
                f'd_2 := gost_thread("{code}", "d2")',
                f'A_s := gost_thread("{code}", "As")',
            ],
            "keywords": f"резьба метрическая {code} {code.lower()} крупный шаг гост 24705 8724 thread",
        })
    for code, row in _THREADS_FINE_GOST_8724.items():
        disp = code.replace("x", "×")
        items.append({
            "id": f"threads:fine:{code}",
            "category": "threads",
            "subkind": "fine",
            "title": f"Резьба {disp} (мелкий шаг)",
            "standard": "ГОСТ 8724 / 24705",
            "summary": f"P={row['P']:g} мм, d1={row['d1']:g} мм, d2={row['d2']:g} мм, As={row['As']:g} мм²",
            "snippet": f'A_s := gost_thread("{code}", "As")',
            "multi_snippets": [
                f'd_th := gost_thread("{code}", "d")',
                f'P_th := gost_thread("{code}", "P")',
                f'd_1 := gost_thread("{code}", "d1")',
                f'd_2 := gost_thread("{code}", "d2")',
                f'A_s := gost_thread("{code}", "As")',
            ],
            "keywords": f"резьба метрическая мелкий шаг {code} {disp} гост 8724 24705 thread",
        })
    return items


def _build_material_items() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for grade, row in _STEEL_GOST.items():
        std = "ГОСТ 5632" if grade == "12Х18Н10Т" else ("ГОСТ 4543" if grade in ("40Х", "30ХГСА") else "ГОСТ 27772 / 380")
        items.append({
            "id": f"materials:steel:{grade}",
            "category": "materials",
            "subkind": "steel",
            "title": f"Сталь {grade}",
            "standard": std,
            "summary": f"Ry={row['Ry']:g} МПа, Ru={row['Ru']:g} МПа, E={row['E']:g} ГПа, ρ={row['rho']:g} кг/м³, ν={row['nu']:g}",
            "snippet": f'R_y := gost_steel("{grade}", "Ry")',
            "multi_snippets": [
                f'R_y := gost_steel("{grade}", "Ry")',
                f'R_u := gost_steel("{grade}", "Ru")',
                f'E_st := gost_steel("{grade}", "E")',
                f'rho_st := gost_steel("{grade}", "rho")',
            ],
            "keywords": f"сталь {grade} steel металл прочность гост {std}",
        })

    for grade, row in _ALUMINUM_GOST.items():
        items.append({
            "id": f"materials:aluminum:{grade}",
            "category": "materials",
            "subkind": "aluminum",
            "title": f"Алюминий {grade}",
            "standard": "ГОСТ 4784 / СП 128",
            "summary": f"Ry={row['Ry']:g} МПа, Ru={row['Ru']:g} МПа, E={row['E']:g} ГПа, ρ={row['rho']:g} кг/м³, ν={row['nu']:g}",
            "snippet": f'R_y := gost_aluminum("{grade}", "Ry")',
            "multi_snippets": [
                f'R_y := gost_aluminum("{grade}", "Ry")',
                f'R_u := gost_aluminum("{grade}", "Ru")',
                f'E_al := gost_aluminum("{grade}", "E")',
                f'rho_al := gost_aluminum("{grade}", "rho")',
            ],
            "keywords": f"алюминий сплав {grade} aluminum дюраль гост 4784 сп 128",
        })

    for grade, row in _CONCRETE_SP63.items():
        items.append({
            "id": f"materials:concrete:{grade}",
            "category": "materials",
            "subkind": "concrete",
            "title": f"Бетон {grade}",
            "standard": "СП 63.13330.2018",
            "summary": f"Rb={row['Rb']:g} МПа, Rbt={row['Rbt']:g} МПа, Eb={row['Eb']:g} МПа, ρ={row['rho']:g} кг/м³",
            "snippet": f'R_b := sp_concrete("{grade}", "Rb")',
            "multi_snippets": [
                f'R_b := sp_concrete("{grade}", "Rb")',
                f'R_bt := sp_concrete("{grade}", "Rbt")',
                f'E_b := sp_concrete("{grade}", "Eb")',
            ],
            "keywords": f"бетон {grade} {grade.replace('B', 'В')} concrete жб сп 63",
        })

    for grade, row in _REBAR_SP63.items():
        items.append({
            "id": f"materials:rebar:{grade}",
            "category": "materials",
            "subkind": "rebar",
            "title": f"Арматура {grade}",
            "standard": "СП 63.13330.2018",
            "summary": f"Rs={row['Rs']:g} МПа, Rsc={row['Rsc']:g} МПа, Es={row['Es']:g} МПа",
            "snippet": f'R_s := sp_rebar("{grade}", "Rs")',
            "multi_snippets": [
                f'R_s := sp_rebar("{grade}", "Rs")',
                f'R_sc := sp_rebar("{grade}", "Rsc")',
                f'E_s := sp_rebar("{grade}", "Es")',
            ],
            "keywords": f"арматура {grade} {grade.replace('A', 'А')} rebar жб сп 63",
        })

    return items


def get_gost_handbook(
    *,
    category: str = "",
    q: str = "",
    nominal_mm: float = 50.0,
    limit: int = 120,
) -> dict[str, Any]:
    """Return searchable GOST engineering handbook categories and items with SI formula snippets."""
    cat = str(category or "").strip().lower()
    query = str(q or "").strip().lower()

    all_rolled = _build_rolled_items()
    all_fits = _build_fit_items(nominal_mm)
    all_threads = _build_thread_items()
    all_materials = _build_material_items()

    by_cat = {
        "rolled": all_rolled,
        "fits": all_fits,
        "threads": all_threads,
        "materials": all_materials,
    }

    if cat and cat in by_cat:
        pool = list(by_cat[cat])
    else:
        pool = all_rolled + all_fits + all_threads + all_materials

    if query:
        tokens = [tok for tok in query.replace("×", "x").split() if tok]
        filtered: list[dict[str, Any]] = []
        for item in pool:
            hay = " ".join((item["title"], item["standard"], item["summary"], item["keywords"])).lower()
            hay_norm = hay.replace("×", "x")
            if all(tok in hay_norm for tok in tokens):
                filtered.append(item)
        pool = filtered

    total_matched = len(pool)
    if limit > 0:
        pool = pool[:limit]

    return {
        "nominal_mm": max(1.0, min(500.0, float(nominal_mm))),
        "categories": [
            {"id": "rolled", "label": "Прокат", "standard": "ГОСТ 8239 / 8240 / 8509 / 10704 / 30245", "count": len(all_rolled)},
            {"id": "fits", "label": "Посадки", "standard": "ГОСТ 25346 / 25347 (ЕСДП)", "count": len(all_fits)},
            {"id": "threads", "label": "Резьбы", "standard": "ГОСТ 24705 / 8724 (M3..M64)", "count": len(all_threads)},
            {"id": "materials", "label": "Материалы", "standard": "Стали / Алюминий / Бетон / Арматура", "count": len(all_materials)},
        ],
        "total": total_matched,
        "items": pool,
    }
