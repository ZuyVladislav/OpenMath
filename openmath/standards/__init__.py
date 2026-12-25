"""Open engineering standards library: Eurocode 3, structural materials, GOST machine elements, thermophysics."""

from __future__ import annotations

from typing import Any

from openmath.standards.electrical import (
    elec_3ph_current,
    elec_voltage_drop,
    elec_voltage_drop_pct,
    gost_cable_ampacity,
    gost_cable_pick,
    rlc_impedance,
    rlc_resonance,
)
from openmath.standards.eurocode3 import (
    eurocode_hea,
    eurocode_heb,
    eurocode_ipe,
    eurocode_pick_ipe,
    eurocode_steel,
)
from openmath.standards.geotechnics import (
    footing_edge_pressure,
    rankine_ka,
    rankine_kp,
    sp22_m_factors,
    sp22_soil_resistance,
)
from openmath.standards.hvac_ducts import (
    duct_dynamic_pressure,
    duct_equiv_diameter,
    duct_pressure_drop,
    duct_velocity,
    fan_power,
)
from openmath.standards.machine_elements import (
    bearing_life_l10h,
    gost_bearing,
    gost_key,
    gost_thread,
)
from openmath.standards.materials import material_prop
from openmath.standards.piping_hvac import (
    pipe_heat_loss_per_m,
    pipe_insulation_surface_temp,
    pipe_thermal_expansion,
    pipe_wall_thickness,
    pump_npsh_available,
    pump_shaft_power,
)
from openmath.standards.pressure_vessels import (
    vessel_head_thickness,
    vessel_mawp,
    vessel_shell_thickness,
)
from openmath.standards.sections import (
    section_annulus,
    section_box,
    section_circle,
    section_rect,
    section_tbeam,
)
from openmath.standards.thermophysics import air_prop, water_prop
from openmath.standards.timber_sp64 import sp64_timber
from openmath.standards.vibration import (
    db_sum,
    spl_db,
    vib_natural_freq,
    vib_transmissibility,
)
from openmath.standards.welds_springs import (
    spring_natural_freq,
    spring_shear_stress,
    spring_stiffness,
    spring_wahl_factor,
    weld_fillet_capacity,
    weld_fillet_leg,
)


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
        # Electrical engineering (PUE 7th ed. / GOST 31996 / AC RLC)
        "elec_3ph_current": elec_3ph_current,
        "ток_3ф": elec_3ph_current,
        "elec_voltage_drop": elec_voltage_drop,
        "elec_voltage_drop_pct": elec_voltage_drop_pct,
        "потери_напряжения": elec_voltage_drop_pct,
        "gost_cable_ampacity": gost_cable_ampacity,
        "кабель_ток": gost_cable_ampacity,
        "gost_cable_pick": gost_cable_pick,
        "подбор_кабеля": gost_cable_pick,
        "rlc_impedance": rlc_impedance,
        "импеданс_rlc": rlc_impedance,
        "rlc_resonance": rlc_resonance,
        "резонанс_lc": rlc_resonance,
        # Pressure vessels (GOST 34233.2 / ASME VIII)
        "vessel_shell_thickness": vessel_shell_thickness,
        "обечайка_толщина": vessel_shell_thickness,
        "vessel_head_thickness": vessel_head_thickness,
        "днище_толщина": vessel_head_thickness,
        "vessel_mawp": vessel_mawp,
        "сосуд_давление": vessel_mawp,
        # Geotechnics & foundations (SP 22.13330)
        "sp22_m_factors": sp22_m_factors,
        "sp22_soil_resistance": sp22_soil_resistance,
        "сп22_грунт_R": sp22_soil_resistance,
        "rankine_ka": rankine_ka,
        "рэнкин_ka": rankine_ka,
        "rankine_kp": rankine_kp,
        "рэнкин_kp": rankine_kp,
        "footing_edge_pressure": footing_edge_pressure,
        "давление_фундамента": footing_edge_pressure,
        # Vibration & acoustics
        "vib_natural_freq": vib_natural_freq,
        "собств_частота": vib_natural_freq,
        "vib_transmissibility": vib_transmissibility,
        "вибропередача": vib_transmissibility,
        "spl_db": spl_db,
        "уровень_шума": spl_db,
        "db_sum": db_sum,
        "сумма_дб": db_sum,
        # Welds (SP 16.13330) & Helical Springs (GOST 13765)
        "weld_fillet_capacity": weld_fillet_capacity,
        "шов_несущая": weld_fillet_capacity,
        "weld_fillet_leg": weld_fillet_leg,
        "шов_катет": weld_fillet_leg,
        "spring_stiffness": spring_stiffness,
        "пружина_жесткость": spring_stiffness,
        "spring_wahl_factor": spring_wahl_factor,
        "пружина_валь": spring_wahl_factor,
        "spring_shear_stress": spring_shear_stress,
        "пружина_напряжение": spring_shear_stress,
        "spring_natural_freq": spring_natural_freq,
        "пружина_частота": spring_natural_freq,
        # Piping (GOST 32388 / ASME B31.3), thermal insulation, and pumps
        "pipe_wall_thickness": pipe_wall_thickness,
        "труба_толщина": pipe_wall_thickness,
        "pipe_thermal_expansion": pipe_thermal_expansion,
        "труба_удлинение": pipe_thermal_expansion,
        "pipe_heat_loss_per_m": pipe_heat_loss_per_m,
        "теплопотери_трубы": pipe_heat_loss_per_m,
        "pipe_insulation_surface_temp": pipe_insulation_surface_temp,
        "темп_изоляции": pipe_insulation_surface_temp,
        "pump_npsh_available": pump_npsh_available,
        "насос_npsh": pump_npsh_available,
        "pump_shaft_power": pump_shaft_power,
        "насос_мощность": pump_shaft_power,
        # Timber structures (SP 64.13330)
        "sp64_timber": sp64_timber,
        "сп64_древесина": sp64_timber,
        # Ventilation & HVAC ducts (SP 60 / ASHRAE)
        "duct_equiv_diameter": duct_equiv_diameter,
        "воздуховод_dэкв": duct_equiv_diameter,
        "duct_velocity": duct_velocity,
        "воздуховод_скорость": duct_velocity,
        "duct_dynamic_pressure": duct_dynamic_pressure,
        "воздуховод_pдин": duct_dynamic_pressure,
        "duct_pressure_drop": duct_pressure_drop,
        "воздуховод_потери": duct_pressure_drop,
        "fan_power": fan_power,
        "вентилятор_мощность": fan_power,
    }


__all__ = [
    "air_prop",
    "bearing_life_l10h",
    "db_sum",
    "duct_dynamic_pressure",
    "duct_equiv_diameter",
    "duct_pressure_drop",
    "duct_velocity",
    "elec_3ph_current",
    "elec_voltage_drop",
    "elec_voltage_drop_pct",
    "eurocode_hea",
    "eurocode_heb",
    "eurocode_ipe",
    "eurocode_pick_ipe",
    "eurocode_steel",
    "fan_power",
    "footing_edge_pressure",
    "gost_bearing",
    "gost_cable_ampacity",
    "gost_cable_pick",
    "gost_key",
    "gost_thread",
    "make_standards_builtins",
    "material_prop",
    "pipe_heat_loss_per_m",
    "pipe_insulation_surface_temp",
    "pipe_thermal_expansion",
    "pipe_wall_thickness",
    "pump_npsh_available",
    "pump_shaft_power",
    "rankine_ka",
    "rankine_kp",
    "rlc_impedance",
    "rlc_resonance",
    "section_annulus",
    "section_box",
    "section_circle",
    "section_rect",
    "section_tbeam",
    "sp22_m_factors",
    "sp22_soil_resistance",
    "sp64_timber",
    "spl_db",
    "spring_natural_freq",
    "spring_shear_stress",
    "spring_stiffness",
    "spring_wahl_factor",
    "vessel_head_thickness",
    "vessel_mawp",
    "vessel_shell_thickness",
    "vib_natural_freq",
    "vib_transmissibility",
    "water_prop",
    "weld_fillet_capacity",
    "weld_fillet_leg",
]
