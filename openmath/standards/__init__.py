"""Open engineering standards library: Eurocode 3, structural materials, GOST machine elements, thermophysics."""

from __future__ import annotations

from typing import Any

from openmath.standards.eurocode3 import (
    eurocode_hea,
    eurocode_heb,
    eurocode_ipe,
    eurocode_pick_ipe,
    eurocode_steel,
)
from openmath.standards.machine_elements import (
    bearing_life_l10h,
    gost_bearing,
    gost_key,
    gost_thread,
)
from openmath.standards.materials import material_prop
from openmath.standards.sections import (
    section_annulus,
    section_box,
    section_circle,
    section_rect,
    section_tbeam,
)
from openmath.standards.thermophysics import air_prop, water_prop


def make_standards_builtins() -> dict[str, Any]:
    """Return all open engineering standards functions ready for OpenMath engine injection."""
    return {
        # Eurocode 3 (EN 1993)
        "eurocode_ipe": eurocode_ipe,
        "eurocode_hea": eurocode_hea,
        "eurocode_heb": eurocode_heb,
        "eurocode_pick_ipe": eurocode_pick_ipe,
        "eurocode_steel": eurocode_steel,
        # Structural materials
        "material_prop": material_prop,
        "материал": material_prop,
        # Machine elements (GOST 8338 / ISO 281 / GOST 24705 / GOST 23360)
        "gost_bearing": gost_bearing,
        "подшипник": gost_bearing,
        "bearing_life_l10h": bearing_life_l10h,
        "bearing_life_l10": bearing_life_l10h,
        "bearing_life": bearing_life_l10h,
        "ресурс_подшипника": bearing_life_l10h,
        "gost_thread": gost_thread,
        "резьба": gost_thread,
        "gost_key": gost_key,
        "шпонка": gost_key,
        # Thermophysics (water & dry air)
        "water_prop": water_prop,
        "вода": water_prop,
        "air_prop": air_prop,
        "воздух": air_prop,
        # Cross-section geometric properties
        "section_rect": section_rect,
        "сечение_прямоуг": section_rect,
        "section_circle": section_circle,
        "сечение_круг": section_circle,
        "section_annulus": section_annulus,
        "сечение_кольцо": section_annulus,
        "section_tbeam": section_tbeam,
        "сечение_тавр": section_tbeam,
        "section_box": section_box,
        "сечение_короб": section_box,
    }


__all__ = [
    "air_prop",
    "bearing_life_l10h",
    "eurocode_hea",
    "eurocode_heb",
    "eurocode_ipe",
    "eurocode_pick_ipe",
    "eurocode_steel",
    "gost_bearing",
    "gost_key",
    "gost_thread",
    "make_standards_builtins",
    "material_prop",
    "section_annulus",
    "section_box",
    "section_circle",
    "section_rect",
    "section_tbeam",
    "water_prop",
]
